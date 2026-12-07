"""Run the existing HD70 workflow with one whole-source audio observation per case."""
import json
from pathlib import Path
import shutil

import run_batch
from runtime.annotations import audio_check
from runtime.audio_requests import requester
from runtime.audio_transients import proposals
from runtime.io_utils import file_hash, read_json, write_json
from runtime.media import ffmpeg_path, reference, run_ffmpeg


PROFILE = 'whole_source_audio_with_waveform_candidates'
RECOGNITION_PROMPT = """Listen to the entire original soundtrack and annotate the audible events on the recording clock.
Write event labels, sound descriptions, evidence and speech translations in English. Transcribe intelligible speech verbatim in its original language.

Use one event per distinguishable audible onset and decay. Listen specifically for separate hits, footsteps, taps, chirps, scrapes and comparable foreground sounds. Keep overlapping sounds separate when they are acoustically distinguishable. A note about a repeated series may go in notes when individual occurrences cannot be resolved. Retain continuous music and ambience as sustained layers. Keep a continuous utterance together and separate clearly restarted speech, even for very short calls.

The candidate times are local waveform measurements from this complete recording. They can be parts of speech, beats in music, echoes, background noise or independent sounds. Use each time as a place to listen. Require distinct audible evidence for a separate event. Annotate independently audible events beyond the candidate list as well.
Estimate onset and offset from the actual acoustic attack and decay. Use a candidate peak as a reference for checking the interval. Choose duration independently for each event, according to what you hear. When a precise boundary is uncertain, supply a reasonable audible interval and describe its uncertainty in evidence. When the source cannot be established from the recording, describe the sound itself in neutral acoustic terms and set source_status to uncertain. Treat nouns mentioned in speech as spoken content.

Return complete JSON with events and notes arrays. Each event must include:
{"id":"A0001","kind":"sound","actor":"unidentified source","label":"short English label","text":"English acoustic description or verbatim original-language speech","english":"English description or faithful speech translation","layer":"foreground","start":0.0,"end":1.0,"source_status":"uncertain","candidate_id":null,"evidence":"brief English auditory evidence, including boundary uncertainty if present"}
Use kind speech, sound, music or ambience; use layer foreground or background. Use source_status supported or uncertain. Set candidate_id to the matching P-number where justified, or null. Start and end are numeric seconds relative to the full soundtrack. Keep an empty events array only when the soundtrack has no audible content. Return JSON only."""


def source_context(video, out, duration):
    plan_path = out.parent / 'window_plan.json'
    if plan_path.is_file():
        plan = read_json(plan_path)
        window = next((item for item in plan['windows'] if item['id'] == out.name), None)
        if window and Path(window['video']).resolve() == video:
            return (Path(plan['source']), plan['duration'], out.parent / plan['windows'][0]['id'],
                    window['start'], window['end'])
    return video, duration, out, 0.0, duration


def prepare_full_audio(video, anchor, wav, current):
    if anchor == current and video == Path(read_json(current / 'experiment.json')['video']):
        return wav
    target = anchor / 'audio_legacy' / 'full_source.wav'
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name('full_source.part.wav')
        run_ffmpeg(ffmpeg_path(), '-v', 'error', '-copyts', '-start_at_zero', '-i', video, '-map', '0:a:0',
                   '-vn', '-af', 'aresample=16000:async=1:first_pts=0', '-ac', '1', '-ar', '16000',
                   '-c:a', 'pcm_s16le', '-y', temporary)
        temporary.replace(target)
    return target


def project_to_window(events, start, end, duration):
    result = []
    for row in events:
        lo, hi = max(row['start'], start), min(row['end'], end)
        if lo >= hi:
            continue
        local_start = round(lo - start, 6)
        local_end = round(min(hi - start, duration), 6)
        if local_start >= local_end:
            continue
        span = [row['start'], row['end']]
        event = {**row, 'start':local_start, 'end':local_end, 'whole_source_interval':span}
        if lo != row['start'] or hi != row['end']:
            event['crosses_window_boundary'] = True
            if event['kind'] == 'speech':
                event['timing_note'] = 'The transcript is for the full utterance spanning a window seam.'
        result.append(event)
    return result


def validate_audio(result, duration, candidate_ids):
    for row in audio_check(result, duration):
        if row.get('model_time_fields'):
            raise ValueError('Return a numeric onset and offset for every audio event.')
        candidate = row.get('candidate_id')
        if candidate is not None and (not isinstance(candidate, str) or candidate not in candidate_ids):
            raise ValueError('candidate_id must be a supplied P-number or null.')


def observe_whole_audio(video, out, wav, duration, reuse_root=None):
    folder = out / 'audio_legacy'
    folder.mkdir(exist_ok=True)
    video = Path(video).resolve()
    source, length, anchor, start, end = source_context(video, out, duration)
    result = {'events': []}
    if wav is not None:
        audio_file = prepare_full_audio(source, anchor, wav, out)
        anchor_folder = anchor / 'audio_legacy'
        waveform = anchor_folder / 'waveform_candidates.json'
        media = [reference('audio', audio_file)]
        audio_hash = media[0]['sha256']
        if waveform.is_file() and (saved := read_json(waveform))['sha256'] == audio_hash:
            candidates = saved['candidates']
        else:
            candidates = [{'candidate_id': f'P{index:03}', 'peak_seconds': row['peak_time']}
                          for index, row in enumerate(proposals(audio_file), 1)]
            write_json(waveform, {'sha256': audio_hash, 'candidates': candidates})
        prompt = (RECOGNITION_PROMPT + f'\n\nFull soundtrack duration: {length:.6f} seconds.\n'
                  + 'WAVEFORM PEAK CANDIDATES:\n' + json.dumps(candidates))
        source_stage = anchor_folder / 'whole_source'
        candidate_ids = {row['candidate_id'] for row in candidates}
        reply = requester(anchor_folder)(source_stage, 'listen', prompt, media,
                                         lambda value: validate_audio(value, length, candidate_ids))
        events = audio_check(reply, length)
        whole = {'events':events, 'notes':reply.get('notes', []) if isinstance(reply, dict) else []}
        write_json(anchor_folder / 'full_source_events.json', whole)
        if folder != anchor_folder:
            window_stage = folder / 'whole_source'
            shutil.copytree(source_stage, window_stage, dirs_exist_ok=True)
            write_json(window_stage / 'reused_response.json', {'source':str(source_stage), 'same_audio_sha256':audio_hash})
        result = {'events':project_to_window(events, start, end, duration), 'notes':whole['notes']}
    write_json(folder / 'audio_result.json', result)
    audio = run_batch.entry.global_audio([({'id':'FULL_SOURCE_AUDIO', 'start':0, 'end':duration}, result)])
    audio['profile'] = PROFILE
    audio['cross_clip_speech_policy'] = 'Audio is observed on the complete source; existing window bounds only project its event table.'
    write_json(folder / 'profile.json', {
        'profile':PROFILE, 'original_video':str(source), 'window_source_interval':[start, end],
        'full_source_observation':str(anchor / 'audio_legacy' / 'full_source_events.json'),
        'uses_intact_audio':True, 'candidate_source':'whole-source waveform',
        'recognition_prompt_language':'en', 'visual_action_annotations_supplied':False,
        'has_audio':wav is not None,
    })
    print(f'Whole-source audio {out.parent.name}/{out.name}: {len(audio["events"])} events', flush=True)
    return audio


def configure_audio():
    entry = run_batch.entry
    original_hashes = entry.implementation_hashes

    def implementation_hashes(*args, **kwargs):
        path = Path(__file__).resolve()
        return {**original_hashes(*args, **kwargs), str(path.relative_to(run_batch.ROOT)):file_hash(path)}

    entry.observe_restored_audio = observe_whole_audio
    entry.implementation_hashes = implementation_hashes


if __name__ == '__main__':
    configure_audio()
    run_batch.main()
