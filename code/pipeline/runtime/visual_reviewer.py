"""Adapt the unchanged single-dispute task to timestamped OpenAI images."""
from pathlib import Path

import av

from .io_utils import file_hash, read_json, write_json
from .media import reference


CONFIG = Path(__file__).resolve().parents[2] / 'config/visual_reviewer.json'
_provider = None


def configure(enabled=True):
    global _provider
    _provider = read_json(CONFIG) if enabled else None


def provider():
    return _provider


def context_frames(video, folder, duration, source_start, fps=10):
    """Sample by presentation timestamps, retaining complete frames at native size."""
    frames = []
    target = 0.0
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        origin = float(stream.start_time * stream.time_base) if stream.start_time is not None else 0.0
        for number, frame in enumerate(container.decode(stream)):
            if frame.pts is None:
                continue
            local = float(frame.pts * frame.time_base) - origin
            if local + 1e-6 < target or local >= duration - 1e-6:
                continue
            path = folder / 'context_frames' / f'{len(frames):04}.jpg'
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                temporary = path.with_suffix('.part.jpg')
                frame.to_image().save(temporary, quality=94, subsampling=0)
                temporary.replace(path)
            frames.append(reference('image', path, index=number, time=round(local, 6),
                                    shot_id='context_10fps', source_time=round(source_start + local, 6)))
            target = len(frames) / fps
    if not frames:
        raise ValueError('Empty dispute context video')
    return frames


def adapt(folder, excerpt, details, task, prompt):
    config = dict(_provider)
    start, end = task['source_window_start'], task['source_window_end']
    frames = context_frames(excerpt, folder, end - start, start, config['context_fps'])
    prompt = prompt.replace(
        'The attached silent source-video excerpt includes the dispute interval and surrounding context.',
        'The silent source-video excerpt is supplied as ordered frames sampled at 10 FPS, covering the '
        'dispute interval and surrounding context. These are followed by the separately supplied original detail frames.')
    schema = {'type': 'object', 'properties': {
        'event_id': {'type': 'string', 'enum': [task['event_id']]},
        'status': {'type': 'string', 'enum': ['resolved', 'unresolved']},
        'keep_event': {'type': 'boolean'},
        'final_label': {'type': 'string'}, 'final_observation': {'type': 'string'}, 'evidence': {'type': 'string'}},
        'required': ['event_id', 'status', 'keep_event', 'final_label', 'final_observation', 'evidence'],
        'additionalProperties': False}
    config['extra_body'] = {**config['extra_body'], 'response_format': {
        'type': 'json_schema', 'json_schema': {'name': 'visual_dispute', 'strict': True, 'schema': schema}}}
    manifest = {'model': config['model'], 'context_fps': config['context_fps'], 'image_detail': config['image_detail'],
                'source_window_seconds': [start, end], 'excerpt_sha256': file_hash(excerpt),
                'context_count': len(frames), 'detail_count': len(details), 'prior_verdict_provided': False,
                'frames': [{k: v for k, v in item.items() if k != 'path'} for item in frames + details]}
    saved = folder / 'frame_manifest.json'
    if saved.exists() and read_json(saved) != manifest:
        raise ValueError('Dispute frame inputs changed; use a new output directory')
    write_json(saved, manifest)
    return prompt, frames + details, config
