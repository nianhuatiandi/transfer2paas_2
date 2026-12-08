"""Silent native-rate review excerpts with an explicit processing-video clock."""
import math
from pathlib import Path
import av
from .io_utils import file_hash, read_json, write_json
from .media import ffmpeg_path, media_cache_scope, reference, run_ffmpeg


def prepare_video(folder, source, start, end, fps=10):
    if not 0<=start<end or end-start>10.000001 or fps!=10:
        raise ValueError('Visual review requires a <=10s interval and API fps=10')
    scoped=media_cache_scope(folder,source,None,start,end,api_fps=fps,
                             profile='native_grouped_review_video_v1')
    target=scoped/'silent.mp4';manifest=scoped/'video_manifest.json'
    if manifest.exists():
        record=read_json(manifest)
        if not target.exists() or file_hash(target)!=record['video_sha256']:
            raise ValueError('Cached review video changed')
        return [reference('video',target,fps=fps)],record
    selected=[]
    with av.open(str(source)) as container:
        origin=(container.start_time or 0)/av.time_base
        stream=container.streams.video[0]
        for index,frame in enumerate(container.decode(stream)):
            if frame.pts is None:raise ValueError('Missing source frame timestamp')
            stamp=float(frame.pts*frame.time_base)-origin
            if stamp>=end-1e-7:break
            if stamp+1e-7>=start:selected.append((index,stamp))
    if not selected:raise ValueError('Empty review video interval')
    first=selected[0][1];limit=end-first
    encoded=scoped/'encoded.part.mp4';temporary=scoped/'silent.part.mp4'
    # Frame-index trimming avoids seek/keyframe drift. Keep source timing and resolution.
    run_ffmpeg(ffmpeg_path(),'-v','error','-i',source,'-map','0:v:0','-an','-sn','-dn',
               '-vf',f'trim=start_frame={selected[0][0]}:end_frame={selected[-1][0]+1},setpts=PTS-STARTPTS',
               '-fps_mode','passthrough','-c:v','libx264','-bf','0','-threads','2',
               '-preset','fast','-crf','17','-enc_time_base','1:1000000',
               '-video_track_timescale','1000000','-y',encoded)
    # Bound the last frame's display duration; 23.976/29.97 FPS must not turn 10s into 10.01s.
    with av.open(str(encoded)) as inp, av.open(str(temporary),'w') as out:
        stream=out.add_stream_from_template(inp.streams.video[0])
        for packet in inp.demux(video=0):
            if packet.pts is None:continue
            remaining=math.floor((limit-float(packet.pts*packet.time_base))/float(packet.time_base)+1e-6)
            if remaining<=0:raise ValueError('Encoded frame is outside review interval')
            packet.duration=min(packet.duration or remaining,remaining)
            packet.stream=stream;out.mux(packet)
    with av.open(str(temporary)) as container:
        if len(container.streams.video)!=1 or container.streams.audio:
            raise ValueError('Review video must be silent')
        stream=container.streams.video[0]
        measured=float(stream.duration*stream.time_base)
        times=[float(f.pts*f.time_base) for f in container.decode(stream)]
        width,height=stream.codec_context.width,stream.codec_context.height
    if not 0<measured<=min(10.,limit)+.000002:
        raise ValueError('Encoded review exceeds its window')
    if len(times)!=len(selected) or any(abs(t-(original-first))>.000002 for t,(_,original) in zip(times,selected)):
        raise ValueError('Review video changed source frame timing')
    temporary.replace(target)
    encoded.unlink()
    record={'input':'native_silent_video','source_sha256':file_hash(source),
            'requested_source_window_seconds':[start,end],'api_fps':fps,
            'video_time_zero_on_processing_clock':first,'video_duration_seconds':measured,
            'evidence_time_bounds':[first,first+measured],
            'source_frame_indices':[selected[0][0],selected[-1][0]],'frame_count':len(selected),
            'width':width,'height':height,'audio_present':False,'local_frame_resampling':False,
            'service_actual_sampling_independently_verified':False,
            'video_path':str(target.resolve()),'video_sha256':file_hash(target)}
    write_json(manifest,record)
    return [reference('video',target,fps=fps)],record
