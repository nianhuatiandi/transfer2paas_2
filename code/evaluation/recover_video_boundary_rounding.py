"""Offline recovery of an evidence time rounded just before a video's first frame.

Only exact 2/3-decimal rounding of the verified lower bound within 5 ms is
eligible. Upper bounds, other times, prose, decisions and event spans are not
changed. The raw model response and failed metadata are retained.
"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from runtime.grouped_visual_review import validate
from runtime.io_utils import read_json, write_json, file_hash, parse_completed_model_json


def normalize(value, lower):
    result = deepcopy(value)
    changes = []
    for row in result['resolutions']:
        for index, time in enumerate(row['evidence_times']):
            if (isinstance(time, (int, float)) and not isinstance(time, bool) and time < lower
                    and 0 < lower - time <= .005000001
                    and any(abs(time - round(lower, places)) < 1e-10 for places in (2, 3))):
                row['evidence_times'][index] = lower
                changes.append({'issue_id': row['issue_id'], 'from': time, 'to': lower,
                                'reason': 'Exact decimal rounding of actual first-frame timestamp'})
    return result, changes


def recover(stage):
    stage = stage.resolve()
    out = stage.parents[2]
    if read_json(out / 'batch_case_status.json').get('status') != 'failed' or list(out.rglob('RUNNING.lock')):
        raise ValueError('Processing window must be inactive and failed')
    metadata = read_json(stage / 'metadata.json')
    if (metadata.get('status') != 'failed' or metadata.get('finish_reason') != 'stop' or
            metadata.get('error') != 'Evidence must use the processing clock inside the supplied video'):
        raise ValueError('Not the supported completed validation failure')
    task = read_json(stage / 'task.json')
    manifest = read_json(stage / 'video_manifest.json')
    request = read_json(stage / 'request.json')
    lower = manifest['video_time_zero_on_processing_clock']
    if lower != task['video_clock']['evidence_time_bounds'][0]:
        raise ValueError('Clock mismatch')
    if file_hash(Path(manifest['video_path'])) != manifest['video_sha256'] or request['attachments'][0]['sha256'] != manifest['video_sha256']:
        raise ValueError('Review video changed')
    raw, _ = parse_completed_model_json((stage / 'response.txt').read_text(encoding='utf8'), 'stop')
    result, changes = normalize(raw, lower)
    if not changes:
        raise ValueError('No eligible lower-bound rounding')
    validate(result, task)  # Reject all remaining schema/time errors before writing.
    saved = stage / 'metadata_before_boundary_recovery.json'
    if saved.exists():
        raise ValueError('Recovery already recorded')
    saved.write_bytes((stage / 'metadata.json').read_bytes())
    write_json(stage / 'result.json', result)
    write_json(stage / 'video_boundary_rounding_recovery.json', {
        'changes': changes, 'max_seconds': .005, 'raw_response_sha256': file_hash(stage / 'response.txt'),
        'raw_response_unchanged': True, 'decisions_prose_event_spans_unchanged': True,
        'model_calls': 0, 'helper_sha256': file_hash(Path(__file__))})
    metadata.update(status='complete', recovered_error=metadata.pop('error'),
                    result_sha256=file_hash(stage / 'result.json'),
                    format_recovery='video_boundary_rounding_recovery.json')
    write_json(stage / 'metadata.json', metadata)
    print(json.dumps({'stage': str(stage), 'changes': changes, 'model_calls': 0}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stage', type=Path, required=True)
    recover(p.parse_args().stage)
