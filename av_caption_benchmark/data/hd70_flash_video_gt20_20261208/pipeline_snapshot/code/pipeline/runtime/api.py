"""Logged Qwen JSON/text calls and exact-signature cache reuse."""
import base64
import json
import time
from pathlib import Path
import requests
from .io_utils import file_hash,object_hash,read_json,write_json,parse_completed_model_json

class JSONStreamGuard:
    """Stop a degenerate unbounded string while retaining the partial response."""
    def __init__(self, limit=2048):
        self.limit, self.in_string, self.escaped, self.length = limit, False, False, 0

    def feed(self, chunk):
        for char in chunk:
            if self.in_string:
                if self.escaped:
                    self.escaped = False
                elif char == "\\":
                    self.escaped = True
                elif char == '"':
                    self.in_string = False
                    continue
                self.length += 1
                if self.length > self.limit:
                    raise ValueError("Aborted degenerate response: JSON string exceeds configured character limit")
            elif char == '"':
                self.in_string, self.length = True, 0


def describe_request(stage, prompt, media, provider, provenance):
    reserved = {"model", "messages", "stream", "stream_options", "max_tokens", "modalities", "api_key", "headers"}
    if reserved.intersection(provider.get("extra_body", {})):
        raise ValueError("Reserved key in provider.extra_body")
    attachments = [{k: v for k, v in item.items() if k != "path"} for item in media]
    inference = {k: provider[k] for k in ("base_url", "model", "max_tokens")}
    inference["extra_body"] = provider.get("extra_body", {})
    inference["api_style"] = provider.get("api_style", "qwen_chat")
    inference["image_detail"] = provider.get("image_detail", "auto")
    inference["transport"] = provider.get("transport", "requests")
    signature = object_hash({"stage": stage, "prompt": prompt, "attachments": attachments,
                             "inference": inference, "provenance": provenance})
    return {"stage": stage, "signature": signature, "inference": inference,
            "prompt_sha256": object_hash(prompt), "attachments": attachments,
            "image_count": sum(x["kind"] == "image" for x in media),
            "audio_count": sum(x["kind"] == "audio" for x in media),
            "estimated_media_base64_bytes": sum(4 * ((Path(x["path"]).stat().st_size + 2) // 3) for x in media),
            "provenance": provenance, "api_call_made": False}


def save_request(stage_dir, descriptor, prompt):
    stage_dir = Path(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)
    old = stage_dir / "request.json"
    if old.exists() and read_json(old)["signature"] != descriptor["signature"]:
        raise ValueError(f"Stage inputs changed: {stage_dir}. Use a new --run-dir.")
    write_json(old, descriptor)
    (stage_dir / "prompt.txt").write_text(prompt, encoding="utf-8")


def make_payload(prompt, media, provider):
    openai = provider.get('api_style') == 'openai_chat'
    parts = []
    for item in media:
        if openai and item['kind'] != 'image':
            raise ValueError('This OpenAI adapter accepts timestamped images, not native video/audio')
        if file_hash(item["path"]) != item["sha256"]:
            raise ValueError("Input attachment changed: " + str(item["path"]))
        encoded = base64.b64encode(Path(item["path"]).read_bytes()).decode("ascii")
        if item["kind"] == "image":
            image_url = {"url": "data:image/jpeg;base64," + encoded}
            if openai:
                image_url['detail'] = provider.get('image_detail', 'high')
            parts += [{"type": "text", "text": f"Source frame {item['index']}, clip time {item['time']:.6f} s, logical shot {item['shot_id']}."},
                      {"type": "image_url", "image_url": image_url}]
        elif item["kind"]=="video":
            parts.append({"type":"video_url","video_url":{"url":"data:video/mp4;base64,"+encoded},
                          "fps":item["fps"]})
        else:
            parts += [{"type": "text", "text": "Original audio on the same global clip clock; audio zero equals clip zero."},
                      {"type": "input_audio", "input_audio": {"data": "data:audio/wav;base64," + encoded, "format": "wav"}}]
    parts.append({"type": "text", "text": prompt})
    payload = {"model": provider["model"], "messages": [{"role": "user", "content": parts}],
               "modalities": ["text"], "max_tokens": provider["max_tokens"], "stream": True,
               "stream_options": {"include_usage": True}, **provider.get("extra_body", {})}
    if openai:
        payload.pop('modalities')
        payload['max_completion_tokens'] = payload.pop('max_tokens')
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(body) > provider.get("max_request_bytes", 80 * 1024 * 1024):
        raise ValueError(f"Request is {len(body)} bytes, above configured cap; reduce window/frame size explicitly")
    return body


def _execute_once(stage_dir, descriptor, prompt, media, provider, get_key, validator):
    stage_dir = Path(stage_dir)
    save_request(stage_dir, descriptor, prompt)
    for attachment in media:
        if file_hash(attachment["path"]) != attachment["sha256"]:
            raise ValueError("Input attachment changed before checkpoint reuse")
    metadata_path = stage_dir / "metadata.json"
    result_path = stage_dir / "result.json"
    if metadata_path.exists() and read_json(metadata_path).get("status") == "complete":
        meta = read_json(metadata_path)
        if meta["signature"] != descriptor["signature"] or file_hash(result_path) != meta["result_sha256"]:
            raise ValueError("Completed checkpoint changed; refusing stale/corrupt reuse")
        result = read_json(result_path)
        validator(result)
        return result
    lock = stage_dir / "RUNNING.lock"
    try:
        with lock.open("x", encoding="utf-8") as handle:
            handle.write("Stage in progress. If a process crashed, verify it has stopped before removing this lock.\n")
    except FileExistsError as exc:
        raise RuntimeError(f"Another/stale stage lock exists: {lock}") from exc
    start = time.monotonic()
    key = ""
    meta = {"signature": descriptor["signature"], "status": "failed", "api_call_made": False}
    try:
        body = make_payload(prompt, media, provider)
        key = get_key().strip()
        if not key:
            raise ValueError("API key is empty")
        finish = None
        text = ""
        guard = JSONStreamGuard(provider.get("max_json_string_characters", 2048))
        meta["api_call_made"] = True
        # No implicit retries: a dropped stream may already have incurred cost.
        url = provider["base_url"].rstrip("/") + "/chat/completions"
        connection = requests.post(url, data=body,
                          headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                          stream=True, timeout=(provider.get("connect_timeout_seconds", 20),
                                                provider.get("request_timeout_seconds", 240)))
        with connection as response:
            meta["http_status"] = response.status_code
            if response.status_code != 200:
                raise RuntimeError(f"HTTP {response.status_code}: " + response.text.replace(key, "[REDACTED]")[:1200])
            with (stage_dir / "response.partial.txt").open("w", encoding="utf-8") as handle:
                for line in response.iter_lines():
                    if not line.startswith(b"data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == b"[DONE]":
                        break
                    chunk = json.loads(raw)
                    if chunk.get("error"):
                        raise RuntimeError(json.dumps(chunk["error"]))
                    if chunk.get("id"):
                        meta["response_id"] = chunk["id"]
                    if chunk.get('model'):
                        meta['returned_model'] = chunk['model']
                    if chunk.get("usage"):
                        meta["usage"] = chunk["usage"]
                    for choice in chunk.get("choices", []):
                        finish = choice.get("finish_reason") or finish
                        content = choice.get("delta", {}).get("content")
                        if content:
                            text += content
                            handle.write(content)
                            handle.flush()
                            guard.feed(content)
        meta["finish_reason"] = finish
        if finish != "stop":
            raise RuntimeError(f"Incomplete response: finish_reason={finish}")
        (stage_dir / "response.txt").write_text(text, encoding="utf-8")
        result, syntax_audit = parse_completed_model_json(text, finish)
        if syntax_audit:
            write_json(stage_dir / 'syntax_normalization.json', syntax_audit)
            meta['syntax_normalization'] = syntax_audit
        validator(result)
        write_json(result_path, result)
        meta.update({"status": "complete", "result_sha256": file_hash(result_path)})
        return result
    except Exception as exc:
        meta["error"] = str(exc).replace(key, "[REDACTED]") if key else str(exc)
        raise RuntimeError(meta["error"]) from None
    finally:
        meta["elapsed_seconds"] = round(time.monotonic() - start, 3)
        write_json(metadata_path, meta)
        lock.unlink(missing_ok=True)


def execute(stage_dir, descriptor, prompt, media, provider, get_key, validator):
    """One JSON observation, with no model review or schema-repair request."""
    stage_dir=Path(stage_dir)
    save_request(stage_dir,descriptor,prompt)
    meta=read_json(stage_dir/'metadata.json') if (stage_dir/'metadata.json').exists() else {}
    if meta.get('status')=='failed' and meta.get('http_status')==200 and meta.get('finish_reason')=='stop' and (stage_dir/'response.txt').exists():
        raise RuntimeError(meta.get('error','Invalid completed response'))
    return _execute_once(stage_dir,descriptor,prompt,media,provider,get_key,validator)
def execute_text(folder, spec, provider, get_key, sections):
    """Keep every attempt. Allow one transport retry; never repair timestamps."""
    folder = Path(folder)
    descriptor, prompt, media = spec
    save_request(folder, descriptor, prompt)
    for item in media:
        if file_hash(item['path']) != item['sha256']:
            raise ValueError('Changed media attachment')
    metadata = folder/'metadata.json'
    if metadata.exists() and read_json(metadata).get('status') == 'complete':
        old = read_json(metadata)
        if old['signature'] != descriptor['signature'] or file_hash(folder/'response.txt') != old['response_sha256']:
            raise ValueError('Changed completed caption checkpoint')
        return (folder/'response.txt').read_text(encoding='utf-8')
    body = make_payload(prompt, media, provider)
    key = get_key().strip()
    if not key:
        raise ValueError('Empty API key')
    last_error = None
    for attempt in range(2):
        number = len(list((folder/'attempts').glob('*'))) + 1
        dest = folder/'attempts'/f'{number:02d}'
        dest.mkdir(parents=True)
        started = time.monotonic()
        meta = {'signature':descriptor['signature'], 'status':'failed', 'api_call_made':True}
        answer, finish = '', None
        print(f'{folder.name}: API attempt {number}', flush=True)
        try:
            with requests.post(provider['base_url'].rstrip('/')+'/chat/completions', data=body,
                               headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},
                               stream=True, timeout=(provider.get('connect_timeout_seconds',20),provider.get('request_timeout_seconds',240))) as response:
                meta['http_status']=response.status_code
                if response.status_code != 200:
                    raise RuntimeError(f'HTTP {response.status_code}: '+response.text.replace(key,'[REDACTED]')[:800])
                with (dest/'response.partial.txt').open('w',encoding='utf-8') as handle:
                    for line in response.iter_lines():
                        if not line.startswith(b'data:'): continue
                        raw=line[5:].strip()
                        if raw == b'[DONE]': break
                        event=json.loads(raw)
                        if event.get('error'): raise RuntimeError(json.dumps(event['error']))
                        if event.get('id'): meta['response_id']=event['id']
                        if event.get('usage'): meta['usage']=event['usage']
                        for choice in event.get('choices',[]):
                            finish=choice.get('finish_reason') or finish
                            content=choice.get('delta',{}).get('content')
                            if content:
                                answer+=content
                                handle.write(content)
                                handle.flush()
                                if len(answer)>100000: raise ValueError('Response exceeds text safety limit')
            meta['finish_reason']=finish
            if finish != 'stop': raise ValueError(f'Incomplete response: {finish}')
            if not answer.strip(): raise ValueError('Empty response')
            (dest/'response.txt').write_text(answer,encoding='utf-8')
            (folder/'response.txt').write_text(answer,encoding='utf-8')
            meta.update(status='complete', response_sha256=file_hash(folder/'response.txt'),
                        missing_sections=[h for h in sections if h not in answer],
                        human_review_required=True, accepted_attempt=number,
                        accepted_response_path=f'attempts/{number:02d}/response.txt')
            print(f'{folder.name}: complete ({len(answer)} characters)',flush=True)
            return answer
        except Exception as error:
            meta['error']=str(error).replace(key,'[REDACTED]')
            last_error=RuntimeError(meta['error'])
            print(f'{folder.name}: {meta["error"]}',flush=True)
            retryable=isinstance(error,requests.RequestException) or meta.get('http_status') in {429,500,502,503,504}
            if not retryable or attempt==1: raise last_error from None
        finally:
            meta['elapsed_seconds']=round(time.monotonic()-started,3)
            write_json(dest/'metadata.json',meta)
            write_json(metadata,meta)
    raise last_error
