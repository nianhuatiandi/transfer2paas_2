"""Refresh only changed translation groups after the explicit fusion retry."""
import getpass
import json
import os
from pathlib import Path
import shutil
import sys

BATCH = Path(__file__).resolve().parents[1]
ROOT = BATCH.parents[2]
sys.path.insert(0, str(ROOT / 'code/evaluation'))
import build_final_report as final
import translation_provider_fallback
report = final.report
translation_provider_fallback.install()
changed = []
for cid, wid in [('HD70_0015', 'W002'), ('HD70_0018', 'W001')]:
    folder = BATCH / cid / wid
    assert report.read_json(folder / 'batch_case_status.json')['status'] == 'complete'
    assert report.read_json(folder / 'fusion_audit.json')['passed']
    assert isinstance(report.read_json(folder / 'av_alignment.json'), dict)
    plan = report.read_json(BATCH / cid / 'window_plan.json')['windows']
    window = next(w for w in plan if w['id'] == wid)
    entries, _, _ = report.translated_entries(folder, window, len(plan) > 1)
    groups = {f'{i:02}': value for i, value in enumerate(report.translation_groups(entries), 1)}
    cache = BATCH / 'site/translations' / cid / wid
    for group in sorted(cache.iterdir()):
        if not group.is_dir() or not group.name.isdigit():
            continue
        prompt = (group / 'attempt1/prompt.txt').read_text(encoding='utf8')
        previous = {r['id']: r['text'] for r in json.loads(prompt.split('ENTRIES:\n', 1)[1])}
        if previous == groups.get(group.name):
            continue
        target = cache / 'previous_fusion_attempt' / group.name
        group.resolve().relative_to(BATCH)
        target.resolve().relative_to(BATCH)
        assert not target.exists()
        target.parent.mkdir(exist_ok=True)
        shutil.move(str(group), str(target))
        changed.append(group.relative_to(BATCH).as_posix())
report.write_json(BATCH / 'execution_runs/fusion_format_retry_01/changed_translation_groups.json', {
    'changed_groups': changed, 'old_requests_preserved': True,
    'unchanged_groups_reused': True})
print('Changed translation groups: ' + ', '.join(changed), flush=True)
os.environ['QWEN_API_KEY'] = getpass.getpass('Qwen credential (hidden): ')
with report.run_lock(BATCH / 'site'):
    report.build(BATCH, BATCH / 'site', jobs=4)
