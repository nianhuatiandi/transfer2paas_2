"""Offline final checks and publication export for this frozen 20-case batch."""
import json
from pathlib import Path
import sys
import time

BATCH = Path(__file__).resolve().parents[1]
ROOT = BATCH.parents[2]
sys.path.insert(0, str(ROOT / 'code/evaluation'))
sys.path.insert(0, str(ROOT / 'code/pipeline'))
import requests
def no_network(*args, **kwargs):
    raise AssertionError('Finalization must not make model or network calls')
requests.sessions.Session.request = no_network
import run_dataset
import batch_export
import audit_flash_grouped_run
import export_gt_release
from recover_video_boundary_rounding import normalize
from runtime.io_utils import read_json, write_json, parse_completed_model_json, file_hash

cases = read_json(BATCH / 'cases.json')['cases']
assert len(cases) == 20
for case in cases:
    for w in read_json(BATCH / case['case_id'] / 'window_plan.json')['windows']:
        assert read_json(BATCH / case['case_id'] / w['id'] / 'status.json')['status'] == 'complete'
translation = read_json(BATCH / 'site/translation_usage.json')
assert translation['translated_windows'] == 30 and not translation['entries_displayed_in_english']
summary = run_dataset.report(BATCH, cases, english_only=True)
assert summary['complete_count'] == 20 and summary['completed_windows'] == 30
batch_export.main(BATCH)
audit = audit_flash_grouped_run.audit(BATCH)
assert audit['integrity_passed'], audit['errors']
fusion_verified = []
for response in sorted(BATCH.glob('HD*/W*/fusion/response.txt')):
    meta = read_json(response.parent / 'metadata.json')
    assert file_hash(response) == meta['response_sha256']
    assert file_hash(response) == file_hash(response.parent / meta['accepted_response_path'])
    assert response.read_text(encoding='utf8') == (response.parent.parent / 'caption_en_raw.txt').read_text(encoding='utf8')
    assert meta['status'] == 'complete' and meta['finish_reason'] == 'stop'
    fusion_verified.append(response.parent.parent.relative_to(BATCH).as_posix())
for cid, wid in [('HD70_0015', 'W002'), ('HD70_0018', 'W001')]:
    old = BATCH / 'execution_runs/fusion_format_retry_01' / cid / wid / 'fusion_request.json'
    assert read_json(old) == read_json(BATCH / cid / wid / 'fusion/request.json')
reproduced, rounded = [], []
for p in sorted(BATCH.glob('HD*/W*/visual_vote/grouped_reviews/G*/result.json')):
    raw, _ = parse_completed_model_json((p.parent / 'response.txt').read_text(encoding='utf8'), 'stop')
    recovery = p.parent / 'video_boundary_rounding_recovery.json'
    if recovery.exists():
        lower = read_json(p.parent / 'video_manifest.json')['video_time_zero_on_processing_clock']
        raw, changes = normalize(raw, lower)
        assert changes == read_json(recovery)['changes']
        rounded.append(p.parent.relative_to(BATCH).as_posix())
    assert raw == read_json(p), 'Accepted review differs from raw response and recorded format recovery: ' + str(p)
    reproduced.append(p.parent.relative_to(BATCH).as_posix())
translation_repairs = []
for record in sorted((BATCH / 'site/translations').rglob('translation_json_format_recovery.json')):
    repair = read_json(record)
    raw = (record.parent / 'response.txt').read_text(encoding='utf8')
    index = repair['text_character_offset']
    assert json.loads(raw[:index] + repair['inserted_text'] + raw[index:]) == read_json(record.parent / 'result.json')
    translation_repairs.append(record.relative_to(BATCH).as_posix())
write_json(BATCH / 'post_run_parser_validation.json', {
    'passed': True, 'accepted_grouped_responses_reproduced': len(reproduced),
    'boundary_rounding_recoveries': rounded, 'raw_responses_unchanged': True,
    'translation_json_repairs_reproduced': translation_repairs,
    'accepted_fusion_responses_and_raw_captions_verified': fusion_verified,
    'fusion_format_retries_identical_inputs_verified': ['HD70_0015/W002', 'HD70_0018/W001'],
    'model_calls': 0, 'verified_stages': reproduced})
write_json(BATCH / 'finalization.json', {
    'status': 'complete_with_quality_flags', 'complete_cases': 20, 'complete_windows': 30,
    'translated_windows': 30, 'structural_integrity_passed': True,
    'av_alignment_flagged_windows': len(audit['av_alignment_errors']),
    'human_verified': False, 'finalized_epoch': time.time(), 'model_calls_by_finalizer': 0})
write_json(BATCH / 'live_status.json', {
    'status': 'complete', 'complete_cases': 20, 'total_cases': 20,
    'completed_windows': 30, 'total_known_windows': 30, 'active_cases': 0,
    'updated_epoch': time.time(), 'halted': False})
(BATCH / 'review.html').write_text('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=site/index.html"><a href="site/index.html">Complete stage report</a>', encoding='utf8')
export_gt_release.export(BATCH, ROOT / 'av_caption_benchmark/data/hd70_flash_video_gt20_20261208')
