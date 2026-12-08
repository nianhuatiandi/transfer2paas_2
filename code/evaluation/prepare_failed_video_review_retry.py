"""Archive failed video-review validation before one explicit identical retry.

No model calls or factual edits. Only named inactive failed processing windows
are eligible. Follow with resume_failed_flash_windows.py for the same selection.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def prepare(batch, cases, windows, apply=False):
    batch = batch.resolve()
    selected = []
    for cid in cases:
        for wid in windows:
            out = (batch / cid / wid).resolve()
            out.relative_to(batch)
            if read(out / 'batch_case_status.json').get('status') != 'failed' or list(out.rglob('RUNNING.lock')):
                raise ValueError('Selected processing window is not inactive/failed: ' + str(out))
            for p in sorted((out / 'visual_vote/grouped_reviews').glob('G*/metadata.json')):
                meta = read(p)
                if meta.get('status') == 'complete':
                    continue
                if meta.get('finish_reason') != 'stop' or meta.get('http_status') != 200:
                    raise ValueError('Not a completed validation failure: ' + str(p))
                folder = p.parent
                request = read(folder / 'request.json')
                if request['stage'] != 'grouped_visual_dispute' or len(request['attachments']) != 1 or any(
                    a['kind'] != 'video' or a['fps'] != 10 for a in request['attachments']):
                    raise ValueError('Not a native 10 FPS video review')
                if list(folder.glob('validation_failure_*')):
                    raise ValueError('An explicit validation retry was already used: ' + str(folder))
                selected.append((folder, meta, request))
    for folder, meta, request in selected:
        print(json.dumps({'window': folder.relative_to(batch).as_posix(), 'error': meta.get('error'),
                          'same_request_signature': request['signature'], 'apply': apply}))
        if not apply:
            continue
        dest = folder / 'validation_failure_01'
        dest.mkdir()
        for p in sorted(folder.iterdir()):
            if p.is_file() and p.name != 'metadata.json' and p.suffix in ('.json', '.txt'):
                shutil.copy2(p, dest / p.name)
        record = {'reason': 'Completed response failed schema/time-bounds validation; retry exact prompt and media once',
                  'original_error': meta.get('error'), 'original_response_id': meta.get('response_id'),
                  'request_signature': request['signature'], 'factual_edits': False,
                  'original_response_preserved': True, 'additional_model_calls_allowed': 1,
                  'helper_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        (dest / 'retry_reason.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf8')
        # Only the failed metadata marker is relocated. Input files and cached
        # successful reviews remain untouched; the resume runner checks hashes.
        (folder / 'metadata.json').rename(dest / 'metadata.json')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--batch', type=Path, required=True)
    p.add_argument('--cases', nargs='+', required=True)
    p.add_argument('--windows', nargs='+', required=True)
    p.add_argument('--apply', action='store_true')
    a = p.parse_args()
    prepare(a.batch, a.cases, a.windows, a.apply)
