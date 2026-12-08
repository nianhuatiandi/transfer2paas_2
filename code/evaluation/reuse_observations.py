"""Import exact observations/vote matching, excluding all review and fusion outputs."""
from pathlib import Path
import shutil

from runtime.io_utils import file_hash, read_json, write_json


def copy_once(source, target):
    if target.exists():
        if file_hash(source) != file_hash(target):
            raise ValueError('Conflicting imported checkpoint: ' + str(target))
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def seed(source_root, case_folder, plan):
    source = source_root / case_folder.name
    old = read_json(source / 'window_plan.json')
    if old['source_sha256'] != plan['source_sha256']:
        raise ValueError('Observation source video differs')
    old_windows = {w['id']: w for w in old['windows']}
    for window in plan['windows']:
        original = old_windows[window['id']]
        if any(original[field] != window[field] for field in ('start', 'end', 'sha256')):
            raise ValueError('Observation source window differs: ' + window['id'])
        src, dst = source / window['id'], case_folder / window['id']
        marker = dst / 'observation_import.json'
        specification = {'source': str(src.resolve()), 'source_sha256': window['sha256'],
                         'scope': 'two original visual passes, whole audio, text vote matching; no prior review verdicts'}
        if marker.exists():
            if read_json(marker) != specification:
                raise ValueError('Observation import changed')
            continue
        groups = [*sorted(src.glob('C[0-9][0-9][0-9]')), src / 'audio_legacy', src / 'visual_vote']
        for group in groups:
            if not group.is_dir():
                continue
            for path in group.rglob('*'):
                relative = path.relative_to(group)
                if group.name == 'visual_vote' and (relative.parts[0] == 'disputes' or relative.name == 'adjudication.json'):
                    continue
                if path.is_file() and path.name not in ('RUNNING.lock', '.run.lock', 'reused_response.json'):
                    copy_once(path, dst / group.name / relative)
            imported_ids = [read_json(p).get('response_id') for p in (dst / group.name).rglob('metadata.json')]
            write_json(dst / group.name / 'reused_response.json', {'source': str(group.resolve()),
                       'response_ids': [identifier for identifier in imported_ids if identifier],
                       'scope': 'only listed original responses are reused; new child requests are billed'})
        if (src / 'full.wav').exists():
            copy_once(src / 'full.wav', dst / 'full.wav')
        write_json(marker, specification)
