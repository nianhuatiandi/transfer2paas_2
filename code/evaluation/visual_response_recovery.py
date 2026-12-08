"""Portable copy of the format/upload recovery used by the December 6 pilot.

The observation prompts, media and adjudication policy are unchanged. Original
failed responses are retained, and schema-only retries have their own paths.
"""
import json
import base64
import io
import math
import os
import re
import shutil
import threading
import time
import traceback
from PIL import Image

import run_batch
import visual_vote
from runtime.io_utils import file_hash, parse_completed_model_json, read_json, write_json

execute = visual_vote.execute
review_dispute = visual_vote.review_dispute
one = run_batch.one
post = run_batch.ORIGINAL_POST
OPENAI_LOCK = threading.Lock()
OPENAI_NEXT_START = 0.0


def send_with_long_upload(*args, **kwargs):
    global OPENAI_NEXT_START
    # Smooth image-heavy requests below the account's 1M TPM limit. This is
    # dispatch pacing only; it does not alter prompts, media or inference settings.
    url = args[0] if args else kwargs.get('url', '')
    if str(url).startswith('https://api.openai.com/'):
        content = kwargs.get('data', b'')
        estimated = 200000
        if isinstance(content, bytes):
            count = content.count(b'"type": "image_url"')
            first = re.search(rb'data:image/jpeg;base64,([A-Za-z0-9+/=]+)', content)
            if first and count:
                with Image.open(io.BytesIO(base64.b64decode(first[1]))) as image:
                    patches = min(2500, math.ceil(image.width / 32) * math.ceil(image.height / 32))
                estimated = count * (patches * 1.25 + 10) + 13300
        spacing = max(float(os.getenv('OPENAI_REVIEW_MIN_INTERVAL', '0')), estimated * 60 / 850000)
        with OPENAI_LOCK:
            delay = max(0., OPENAI_NEXT_START - time.monotonic())
            if delay and run_batch.STOP.wait(delay):
                raise RuntimeError('Batch checkpoint stop requested')
            OPENAI_NEXT_START = time.monotonic() + spacing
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
    reply_folder = (folder.parent / resolution['response_path']).parent
    accepted = reply_folder / 'accepted_transport_attempt.json'
    if accepted.is_file():
        resolution['response_path'] = (reply_folder / read_json(accepted)['relative_path'] / 'response.txt').relative_to(folder.parent).as_posix()
    return resolution


def execute_rate_limited(folder, descriptor, prompt, media, provider, get_key, validate):
    """Keep rejected requests; replay the identical request after a rate-limit wait."""
    # The inherited Qwen guard was 80 MiB. OpenAI documents 512 MB total image
    # payloads. Raise only the local transport guard; keep every original byte,
    # frame, timestamp and inference parameter. This is outside the signature.
    provider = {**provider, 'max_request_bytes': 512_000_000}
    write_json(folder / 'transport_budget.json', {'max_request_bytes': 512_000_000,
               'source': 'https://developers.openai.com/api/docs/guides/images-vision',
               'frames_resized_or_reencoded': False, 'inference_signature': descriptor['signature']})
    for attempt in range(9):
        target = folder if attempt == 0 else folder / f'rate_retry_{attempt:02}'
        metadata = target / 'metadata.json'
        prior = read_json(metadata) if metadata.is_file() else {}
        if (not prior.get('api_call_made') and 'above configured cap' in prior.get('error', '')
                and not (target / 'preflight_failure.json').exists()):
            write_json(target / 'preflight_failure.json', prior)
        if prior.get('signature') not in (None, descriptor['signature']):
            raise ValueError('Transport retry signature changed')
        rejected = prior.get('http_status') == 429 and 'rate_limit_exceeded' in prior.get('error', '')
        if not rejected:
            try:
                result = execute(target, descriptor, prompt, media, provider, get_key, validate)
                if attempt:
                    write_json(folder / 'accepted_transport_attempt.json', {'relative_path': target.name,
                               'same_signature': descriptor['signature'], 'reason': 'HTTP 429 rate limit'})
                return result
            except RuntimeError:
                prior = read_json(metadata) if metadata.is_file() else {}
                if prior.get('http_status') != 429 or 'rate_limit_exceeded' not in prior.get('error', ''):
                    raise
        next_path = folder / f'rate_retry_{attempt + 1:02}' / 'metadata.json'
        if next_path.is_file():
            continue
        match = re.search(r'try again in ([0-9.]+)(ms|s)', prior.get('error', ''), re.I)
        delay = float(match[1]) * (.001 if match[2] == 'ms' else 1) if match else 30
        delay = max(15, delay + 2)
        print(f'OpenAI rate limit: {folder.name}, waiting {delay:.1f}s before identical retry', flush=True)
        if run_batch.STOP.wait(delay):
            raise RuntimeError('Batch checkpoint stop requested')
    raise RuntimeError('OpenAI rate limit retry budget exhausted')


def retry_invalid_vote(folder, descriptor, prompt, media, provider, get_key, validate):
    if descriptor['stage'] == 'visual_dispute' and provider.get('api_style') == 'openai_chat':
        return execute_rate_limited(folder, descriptor, prompt, media, provider, get_key, validate)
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
