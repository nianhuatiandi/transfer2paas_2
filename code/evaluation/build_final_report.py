"""Build the batch report while recovering omissions in completed translator replies."""
from collections import Counter

import build_av_report as report


translate = report.translate_group
COVERAGE_ERRORS = ('Translation coverage mismatch', 'Translation ID missing, unknown or duplicate')


def completed_translations(folder, entries):
    metadata = folder / 'metadata.json'
    response = folder / 'response.txt'
    if not metadata.is_file() or not response.is_file():
        return {}
    if report.read_json(metadata).get('finish_reason') != 'stop':
        return {}
    try:
        payload, _ = report.parse_completed_model_json(response.read_text(encoding='utf8'), 'stop')
    except ValueError:
        return {}
    rows = payload.get('translations') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}
    items = [row for row in rows if isinstance(row, dict) and isinstance(row.get('id'), str)]
    counts = Counter(row['id'] for row in items)
    done = {}
    for row in items:
        key, value = row['id'], row.get('text')
        if (key in entries and counts[key] == 1 and isinstance(value, str) and value.strip()
                and report.ANCHORS.findall(value) == report.ANCHORS.findall(entries[key])):
            done[key] = value
    return done


def translate_with_coverage(folder, entries, key, *, strict_anchors=False):
    try:
        return translate(folder, entries, key, strict_anchors=strict_anchors)
    except RuntimeError as exc:
        if strict_anchors or not str(exc).startswith(COVERAGE_ERRORS):
            raise
    result = completed_translations(folder, entries)
    if folder.name == 'attempt1':
        result.update(completed_translations(folder.with_name('attempt2'),
                                             {i:t for i,t in entries.items() if i not in result}))
    missing = [i for i in entries if i not in result]
    if not result and len(entries) == 1:
        raise RuntimeError('Translation coverage mismatch for ' + missing[0])
    size = min(8, max(1, len(entries) // 2))
    for start in range(0, len(missing), size):
        subset = {i:entries[i] for i in missing[start:start + size]}
        target = folder / 'missing' / f'{start//size + 1:02}'
        result.update(translate_with_coverage(target, subset, key))
    report.write_json(folder / 'coverage_recovery.json',
                      {'retranslated_ids': missing, 'original_response_preserved': True})
    return result


if __name__ == '__main__':
    report.translate_group = translate_with_coverage
    report.main()
