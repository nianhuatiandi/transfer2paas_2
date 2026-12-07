"""Portable copy of the format/upload recovery used by the December 6 pilot.

The observation prompts, media and adjudication policy are unchanged. Original
failed responses are retained, and schema-only retries have their own paths.
"""
import json
import os
import re
import shutil
import traceback

import run_batch
import visual_vote
from runtime.io_utils import file_hash, parse_completed_model_json, read_json, write_json

execute = visual_vote.execute
review_dispute = visual_vote.review_dispute
one = run_batch.one
post = run_batch.ORIGINAL_POST


def send_with_long_upload(*args, **kwargs):
    content = kwargs.get('data')
    timeout = kwargs.get('timeout')
    if isinstance(content, bytes) and len(content) >= 1024 * 1024 and isinstance(timeout, tuple):
        upload_seconds = int(os.environ.get('HD70_RESUME_UPLOAD_SECONDS', '180'))
        kwargs['timeout'] = (max(upload_seconds, timeout[0]), timeout[1])
    return post(*args, **kwargs)


def preserve_failed_upload(folder, descriptor):
    metadata = folder / 'metadata.json'
    original = read_json(metadata) if metadata.is_file() else {}
    if (original.get('signature') != descriptor['signature'] or original.get('status') != 'failed'
            or 'write operation timed out' not in original.get('error', '')):
        return
    archive = folder / 'failed_upload'
    archive.mkdir(exist_ok=True)
    for name in ('metadata.json', 'response.partial.txt', 'prompt.txt', 'request.json'):
        source = folder / name
        if source.is_file() and not (archive / name).exists():
            shutil.copy2(source, archive / name)


def recover_dispute_id(folder, descriptor, prompt, validate):
    metadata = folder / 'metadata.json'
    response = folder / 'response.txt'
    if folder.name != 'retry_once' or not metadata.is_file() or not response.is_file():
        return
    original = read_json(metadata)
    if (original.get('signature') != descriptor['signature'] or original.get('status') != 'failed'
            or original.get('finish_reason') != 'stop'
            or original.get('error') != 'Dispute response must identify the target and its resolution status.'):
        return
    task = json.JSONDecoder().raw_decode(prompt.split('SOURCE OBSERVATIONS:\n', 1)[1])[0]
    target = task['event_id']
    raw, _ = parse_completed_model_json(response.read_text(encoding='utf8'), 'stop')
    returned = raw.get('event_id') if isinstance(raw, dict) else None
    if not isinstance(returned, str) or not re.fullmatch(r'V[0-9]{1,4}', returned):
        return
    if f'V{int(returned[1:]):04}' != target or returned == target:
        return
    corrected = {**raw, 'event_id': target}
    validate(corrected)
    audit = {'field': 'event_id', 'returned': returned, 'canonical': target,
             'scope': 'restore leading zeros only', 'raw_response_preserved': True}
    write_json(folder / 'validation_normalization.json', audit)
    write_json(folder / 'original_validation_failure.json', original)
    result = folder / 'result.json'
    write_json(result, corrected)
    new = {**original, 'status': 'complete', 'result_sha256': file_hash(result), 'normalization': audit}
    new.pop('error')
    write_json(metadata, new)


def review_with_attempt_path(folder, *args, **kwargs):
    resolution = review_dispute(folder, *args, **kwargs)
    corrected = folder / 'retry_once' / 'explicit_target' / 'metadata.json'
    if corrected.is_file() and read_json(corrected).get('status') == 'complete':
        resolution['response_path'] = corrected.with_name('response.txt').relative_to(folder.parent).as_posix()
    return resolution


def retry_invalid_vote(folder, descriptor, prompt, media, provider, get_key, validate):
    preserve_failed_upload(folder, descriptor)
    if descriptor['stage'] == 'visual_dispute':
        recover_dispute_id(folder, descriptor, prompt, validate)
    try:
        return execute(folder, descriptor, prompt, media, provider, get_key, validate)
    except RuntimeError:
        metadata = folder / 'metadata.json'
        original = read_json(metadata) if metadata.is_file() else {}
        if not (original.get('signature') == descriptor['signature']
                and original.get('status') == 'failed'
                and original.get('http_status') == 200
                and original.get('finish_reason') == 'stop'):
            raise
        if descriptor['stage'] == 'visual_dispute' and folder.name == 'retry_once':
            instruction, data = prompt.split('SOURCE OBSERVATIONS:\n', 1)
            task = json.JSONDecoder().raw_decode(data)[0]
            for action in task['nearby_actions']:
                action.pop('id', None)
            contract = json.dumps({'event_id': task['event_id'], 'status': 'resolved or unresolved',
                                   'keep_event': True, 'final_label': '', 'final_observation': '', 'evidence': ''})
            retry_prompt = (f'The output event_id is fixed to {task["event_id"]}. '
                            'Make a judgment about the target question and interval only. '
                            'Use this JSON structure, copying event_id exactly and deciding the other values.\n'
                            + contract + '\n\n' + instruction
                            + 'SOURCE OBSERVATIONS:\n' + json.dumps(task, ensure_ascii=False))
            retry = visual_vote.describe_request('visual_dispute', retry_prompt, media, provider, descriptor['provenance'])
            return execute(folder / 'explicit_target', retry, retry_prompt, media, provider, get_key, validate)
        if descriptor['stage'] != 'visual_vote':
            raise
        retry_prompt = prompt + (
            '\nBefore submitting, check that every event and every dispute has all required fields. '
            'A title_card must include visible_text copied from a supporting observation. '
            'Keep kind, shot_id and supporting IDs faithful to the input. '
            'Keep the interval inside its supporting shot and the reported time span. '
            'Check that every referenced ID exists in its named trial. '
            'Return the complete JSON in the requested schema.'
        )
        retry = visual_vote.describe_request('visual_vote', retry_prompt, media, provider, descriptor['provenance'])
        return execute(folder / 'schema_retry_01', retry, retry_prompt, media, provider, get_key, validate)


def traced_case(*args, **kwargs):
    try:
        return one(*args, **kwargs)
    except Exception:
        traceback.print_exc()
        raise


def configure():
    visual_vote.execute = retry_invalid_vote
    visual_vote.review_dispute = review_with_attempt_path
    run_batch.ORIGINAL_POST = send_with_long_upload
    run_batch.one = traced_case
