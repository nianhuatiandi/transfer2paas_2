"""Recover incomplete AV review coverage while preserving the original attempts."""

from collections import Counter
import re

from av_event_review import review_events, validate_review
from runtime.io_utils import parse_completed_model_json, read_json, write_json


def completed_rows(folder, wanted, visual_ids, duration):
    stage = folder / 'av_event_review'
    metadata = stage / 'metadata.json'
    response = stage / 'response.txt'
    if not metadata.is_file() or not response.is_file():
        return None, []
    record = read_json(metadata)
    if record.get('http_status') != 200 or record.get('finish_reason') != 'stop':
        return None, []
    try:
        parsed, _ = parse_completed_model_json(response.read_text(encoding='utf-8'), 'stop')
    except ValueError:
        return {}, []
    if not isinstance(parsed, dict) or not isinstance(parsed.get('audio_reviews'), list):
        return {}, []

    candidates = []
    for row in parsed['audio_reviews']:
        identifier = row.get('audio_id') if isinstance(row, dict) else None
        if not isinstance(identifier, str) or not re.fullmatch(r'A\d{1,4}', identifier):
            continue
        canonical = f'A{int(identifier[1:]):04}'
        if canonical in wanted:
            candidates.append((canonical, identifier, row))
    counts = Counter(canonical for canonical, _, _ in candidates)
    rows = {}
    repairs = []
    for canonical, identifier, row in candidates:
        if counts[canonical] != 1:
            continue
        restored = {**row, 'audio_id': canonical}
        try:
            validate_review({'audio_reviews': [restored]}, {canonical}, visual_ids, duration)
        except ValueError:
            continue
        rows[canonical] = restored
        if canonical != identifier:
            repairs.append({'returned_id': identifier, 'canonical_id': canonical})
    return rows, repairs


def review_with_coverage_recovery(out, visual, audio, duration, shots, media, provider, key):
    try:
        return review_events(out, visual, audio, duration, shots, media, provider, key)
    except RuntimeError:
        wanted = {event['id']: event for event in audio['events']}
        visual_ids = {event['id'] for event in visual['events']}
        rows, normalized = completed_rows(out, wanted, visual_ids, duration)
        if rows is None:
            raise

    missing = [identifier for identifier in wanted if identifier not in rows]
    if missing:
        print(f'{out.parent.name}/{out.name}: completing AV review for {", ".join(missing)}', flush=True)
        for offset in range(0, len(missing), 6):
            ids = missing[offset:offset + 6]
            target = out / 'av_event_review_recovery' / f'group_{offset // 6 + 1:02}'
            try:
                result = review_events(target, visual, {**audio, 'events': [wanted[identifier] for identifier in ids]},
                                       duration, shots, media, provider, key)
                rows.update((row['audio_id'], row) for row in result['audio_reviews'])
            except RuntimeError:
                recovered, repaired = completed_rows(target, ids, visual_ids, duration)
                if recovered is None or set(recovered) != set(ids):
                    raise
                rows.update(recovered)
                normalized.extend(repaired)

    review = {'audio_reviews': [rows[identifier] for identifier in wanted]}
    validate_review(review, set(wanted), visual_ids, duration)
    write_json(out / 'av_event_review.json', review)
    write_json(out / 'av_event_review_recovery' / 'coverage_audit.json',
               {'retried_audio_ids': missing, 'normalized_audio_ids': normalized,
                'source_attempt': 'av_event_review/response.txt'})
    return review
