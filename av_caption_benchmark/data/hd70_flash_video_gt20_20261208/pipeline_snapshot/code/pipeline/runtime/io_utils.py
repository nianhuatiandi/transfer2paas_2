"""JSON and content hashes for current pipeline checkpoints."""
import hashlib
import json
from pathlib import Path

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def object_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def parse_model_json(text):
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[-1].strip() != "```":
            raise ValueError("Unclosed JSON code fence")
        text = "\n".join(lines[1:-1])
    # Do not repair incomplete responses or silently change model values.
    return json.loads(text, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))


def parse_completed_model_json(text, finish_reason):
    """Allow only one missing terminal object brace after a completed container.

    Strict parsing remains the default elsewhere. No values, rows or strings are
    repaired, and a transport/token-truncated response can never use this path.
    The caller must persist the returned syntax audit alongside the raw response.
    """
    if finish_reason != 'stop':
        raise ValueError('Incomplete transport response cannot be normalized')
    try:
        return parse_model_json(text), None
    except json.JSONDecodeError as error:
        body=text.strip()
        if body.startswith('```') and body.splitlines()[-1].strip()=='```':
            body='\n'.join(body.splitlines()[1:-1]).strip()
        if not (body.startswith('{') and body.endswith((']', '}')) and error.pos==len(body)):
            raise
        result=parse_model_json(body+'}')
        return result, {'operation':'append_one_terminal_object_brace','appended_text':'}',
            'finish_reason':finish_reason,'original_response_preserved':True,
            'scope':'syntax_only_no_event_or_field_values_changed'}
