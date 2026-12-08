"""Source-clock decoding, shot detection, PCM slices and timestamped JPEGs."""
import bisect
import math
import re
import shutil
import subprocess
import wave
from pathlib import Path
import av
from .io_utils import file_hash,object_hash,write_json
MAX_DETAIL_FRAMES=120

def ffmpeg_path(setting=None):
    if setting and not Path(setting).is_file():
        raise FileNotFoundError("Configured FFmpeg binary does not exist: " + str(setting))
    candidates = [setting, shutil.which("ffmpeg"), "C:/Program Files (x86)/FormatFactory/ffmpeg.exe"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise FileNotFoundError("FFmpeg not found; set media.ffmpeg in config")


def run_ffmpeg(binary, *args):
    proc = subprocess.run([binary, "-hide_banner", "-nostdin", *map(str, args)], capture_output=True, timeout=300)
    log = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode:
        raise RuntimeError("FFmpeg failed: " + log[-2000:])
    return log


def inspect_source(source):
    with av.open(str(source)) as container:
        if not container.streams.video:
            raise ValueError("No video stream")
        video = container.streams.video[0]
        starts = [float(s.start_time * s.time_base) for s in container.streams if s.start_time is not None]
        origin = container.start_time / av.time_base if container.start_time is not None else min(starts, default=0.0)
        audio = container.streams.audio[0] if container.streams.audio else None
        audio_info = {"present": audio is not None}
        if audio is not None:
            audio_start = float(audio.start_time * audio.time_base) - origin if audio.start_time is not None else 0.0
            audio_duration = float(audio.duration * audio.time_base) if audio.duration is not None else None
            audio_info.update({"source_start": audio_start, "source_duration": audio_duration,
                               "source_rate": audio.codec_context.sample_rate,
                               "source_channels": audio.codec_context.channels})
        rate = float(video.average_rate) if video.average_rate else None
        info = {"width": video.codec_context.width, "height": video.codec_context.height,
                "nominal_fps": rate, "timeline_origin_pts_seconds": origin, "audio": audio_info}
        rows = []
        for i, frame in enumerate(container.decode(video)):
            if frame.pts is None:
                raise ValueError("Missing frame PTS; timing requires explicit remediation")
            pts = float(frame.pts * frame.time_base)
            t = pts - origin
            if t < -1e-5 or (rows and t <= rows[-1]["time"]):
                raise ValueError("Non-monotonic/negative decoded presentation timestamps")
            duration = float(frame.duration * frame.time_base) if getattr(frame, "duration", 0) else None
            rows.append({"index": i, "pts_seconds": pts, "time": max(0.0, t), "duration": duration})
        if not rows:
            raise ValueError("No decoded video frames")
        fallback = (rows[-1]["time"] - rows[-2]["time"]) if len(rows) > 1 else 1 / (rate or 25)
        duration = rows[-1]["time"] + (rows[-1]["duration"] or fallback)
        for i, row in enumerate(rows):
            row["end"] = rows[i + 1]["time"] if i + 1 < len(rows) else duration
        info.update({"duration": duration, "frame_count": len(rows), "source_frames": rows,
                     "duration_basis": "last decoded video PTS plus frame exposure"})
        if audio is not None:
            # Stream.duration is often missing (e.g. Matroska). Decode timestamps
            # to distinguish real audio from the silence later added for alignment.
            audio_first, audio_last = None, None
            with av.open(str(source)) as audio_container:
                for frame in audio_container.decode(audio=0):
                    if frame.pts is None:
                        raise ValueError("Missing audio PTS")
                    onset = float(frame.pts * frame.time_base) - origin
                    audio_first = onset if audio_first is None else min(audio_first, onset)
                    offset = onset + frame.samples / frame.sample_rate
                    audio_last = offset if audio_last is None else max(audio_last, offset)
            if audio_first is None:
                raise ValueError("Audio stream exists but has no decodable samples")
            audio_info.update({"source_start": audio_first, "source_duration": audio_last - audio_first})
            start = max(0.0, audio_first)
            end = min(duration, audio_last)
            audio_info["valid_span"] = [start, max(start, end)]
        return info


def nearest_index(times, t):
    i = bisect.bisect_left(times, t)
    return min({max(0, i - 1), min(len(times) - 1, i)}, key=lambda n: (abs(times[n] - t), n))


def detect_shots(source, info, settings, binary, cuts=None):
    times = [f["time"] for f in info["source_frames"]]
    if cuts is None:
        threshold = settings.get("scene_threshold", 0.12)
        log = run_ffmpeg(binary, "-v", "info", "-copyts", "-i", source, "-an", "-vf",
                         f"select=gt(scene\\,{threshold}),showinfo", "-fps_mode", "vfr", "-f", "null", "-")
        cuts = [float(t) - info["timeline_origin_pts_seconds"] for t in re.findall(r"pts_time:([-0-9.e+]+)", log)]
        method = "ffmpeg_scene_candidates"
    else:
        method = "provided_cut_list"
        if not all(math.isfinite(t) and 0 <= t <= info["duration"] + 1e-5 for t in cuts):
            raise ValueError("Supplied cut lies outside this clip or is non-finite")
    # Snap cuts to real frame boundaries. Never coalesce logical shots by duration.
    cut_indices = sorted({nearest_index(times, t) for t in cuts if 0 < t < info["duration"]})
    cut_indices = [i for i in cut_indices if 0 < i < len(times)]
    boundaries = [0] + cut_indices + [len(times)]
    shots = []
    for i, (first, stop) in enumerate(zip(boundaries, boundaries[1:]), 1):
        shots.append({"id": f"S{i:02d}", "start": times[first] if first else 0.0,
                      "end": times[stop] if stop < len(times) else info["duration"],
                      "first_frame": first, "end_frame_exclusive": stop})
    return shots, {"method": method, "raw_candidates_seconds": cuts,
                   "status": "candidate_cuts_require_review", "logical_shots_preserved": True}
def reference(kind, path, **fields):
    return dict(kind=kind, path=str(path), sha256=file_hash(path), **fields)


def wav_slice(src, target, low, high):
    with wave.open(str(src),"rb") as inp:
        rate = inp.getframerate()
        first, last = round(low*rate), round(high*rate)
        inp.setpos(min(first,inp.getnframes()))
        data = inp.readframes(last-first)
        with wave.open(str(target),"wb") as out:
            out.setparams(inp.getparams())
            out.writeframes(data.ljust((last-first)*inp.getsampwidth()*inp.getnchannels(), b"\0"))


def media_cache_scope(folder,source,audio,lo,hi,**profile):
    """Bind cached pixels and audio to source bytes, crop boundaries and sampling settings."""
    identity={'source_sha256':file_hash(source),'audio_sha256':file_hash(audio) if audio is not None else None,
              'start':lo,'end':hi,'profile':profile}
    scoped=folder/('clip_'+object_hash(identity)[:20])
    scoped.mkdir(parents=True,exist_ok=True)
    write_json(scoped/'input_scope.json',identity)
    return scoped


def native_visual_media(folder, source, *, fps=10):
    """One silent native video; sampling is requested through the API, not FFmpeg."""
    if fps <= 0:
        raise ValueError('Video request FPS must be positive')
    folder=media_cache_scope(folder,source,None,0,None,api_fps=fps,profile='native_silent_video_v1')
    target=folder/'silent.mp4'
    if not target.exists():
        temporary=folder/'silent.part.mp4'
        run_ffmpeg(ffmpeg_path(),'-v','error','-i',source,'-map','0:v:0','-c:v','copy',
                   '-an','-sn','-dn','-movflags','+faststart','-y',temporary)
        temporary.replace(target)
    with av.open(str(target)) as container:
        if len(container.streams.video)!=1 or container.streams.audio:
            raise ValueError('Visual input must contain exactly one video stream and no audio')
    return [reference('video',target,fps=fps)]


def media(folder, source, audio, lo, hi):
    folder=media_cache_scope(folder,source,audio,lo,hi,proxy_fps=10,width=768,profile='proxy_v1')
    folder.mkdir(parents=True,exist_ok=True)
    v = folder/"silent.mp4"
    if not v.exists():
        tmp = folder/"silent.part.mp4"
        run_ffmpeg(ffmpeg_path(), "-v","error","-ss",f"{lo:.6f}","-i",source,"-t",f"{hi-lo:.6f}",
                   "-map","0:v:0","-an","-vf","fps=10,scale=w='min(768,iw)':h=-2",
                   "-c:v","libx264","-preset","veryfast","-crf","18","-y",tmp)
        tmp.replace(v)
    visual = [reference("video",v,fps=10)]
    with av.open(str(v)) as container:
        for frame in container.decode(video=0):
            time = float(frame.pts*frame.time_base)
            if round(10*time)%5:
                continue
            jpg = folder/f"f{round(10*time):06d}.jpg"
            if not jpg.exists():
                img = frame.to_image()
                img.thumbnail((640,420))
                img.save(jpg, quality=82)
            visual.append(reference("image",jpg,time=time,index=round(time*10),shot_id="window"))
    aud = []
    if audio is not None:
        wav = folder/"audio.wav"
        wav_slice(audio,wav,lo,hi)
        aud = [reference("audio",wav)]
    return visual, aud
def detail_media(folder, src, wav, lo, hi, *, fps=10):
    """Attach clear source JPEGs with excerpt-local presentation timestamps."""
    folder=media_cache_scope(folder,src,wav,lo,hi,detail_fps=fps,max_frames=MAX_DETAIL_FRAMES,
                             profile='source_jpeg_v2')
    visual, audio = media(folder, src, wav, lo, hi)
    frames = []
    frame_dir = folder / "source_frames"
    frame_dir.mkdir(exist_ok=True)
    step = max(1 / fps, (hi - lo) / MAX_DETAIL_FRAMES)
    target = lo
    with av.open(str(src)) as container:
        origin = (container.start_time or 0) / av.time_base
        container.seek(max(0, round((origin + lo) * av.time_base)))
        for frame in container.decode(video=0):
            time = float(frame.pts * frame.time_base) - origin
            if time >= hi or len(frames) == MAX_DETAIL_FRAMES:
                break
            if time + 0.00001 < target:
                continue
            index = len(frames)
            path = frame_dir / f"frame_{index:04}.jpg"
            if not path.is_file():
                image = frame.to_image()
                image.thumbnail((1280, 960))
                image.save(path, quality=90)
            frames.append(reference("image", path, index=index, time=round(max(0, time - lo), 6), shot_id="excerpt"))
            while target <= time + 0.00001:
                target += step
    return [visual[0], *frames] if frames else visual, audio
