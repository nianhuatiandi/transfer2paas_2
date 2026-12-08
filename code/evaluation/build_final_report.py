"""Build the batch report while recovering omissions in completed translator replies."""
from collections import Counter
import json
import re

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
    except (RuntimeError, ValueError) as exc:
        if strict_anchors and str(exc).startswith('Translation changed event IDs or timestamps:'):
            return translate_with_ordered_anchors(folder/'ordered_anchor_retry',entries,key)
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


def translate_with_ordered_anchors(folder, entries, key):
    payload=[{'id':identifier,'text':text,'required_anchor_sequence':report.ANCHORS.findall(text)}
             for identifier,text in entries.items()]
    prompt=(report.TRANSLATE_INSTRUCTIONS+
            '\nTranslate each sentence in its original order. Do not rearrange clauses across citations. '
            'Copy every timestamp and event reference at its original location. The complete ordered '
            'sequence of anchors in the translated text must exactly equal required_anchor_sequence; '
            'do not add the sequence itself to the translation. Preserve all factual content.\n'+
            json.dumps(payload,ensure_ascii=False))
    descriptor=report.describe_request('report_translation',prompt,[],report.PROVIDER,{'language':'zh-Hans'})
    def check(value):
        rows=value.get('translations') if isinstance(value,dict) else None
        if not isinstance(rows,list) or len(rows)!=len(entries):raise ValueError('Translation coverage mismatch')
        seen=set()
        for row in rows:
            identifier=row.get('id');text=row.get('text')
            if identifier not in entries or identifier in seen:raise ValueError('Translation ID missing, unknown or duplicate')
            if not isinstance(text,str) or not text.strip():raise ValueError('Empty translation')
            if report.ANCHORS.findall(text)!=report.ANCHORS.findall(entries[identifier]):
                raise ValueError('Translation changed event IDs or timestamps: '+identifier)
            seen.add(identifier)
    try:
        result=report.execute(folder,descriptor,prompt,[],report.PROVIDER,lambda:key,check)
    except RuntimeError as exc:
        if not str(exc).startswith('Translation changed event IDs or timestamps:'):raise
        return translate_with_protected_anchors(folder/'protected_anchors',entries,key)
    return {row['id']:row['text'] for row in result['translations']}


def translate_with_protected_anchors(folder, entries, key):
    mappings={};payload=[]
    for identifier,text in entries.items():
        mapping={}
        def protect(match):
            token=f'__COPY_{len(mapping):04}__';mapping[token]=match[0];return token
        payload.append({'id':identifier,'text':report.ANCHORS.sub(protect,text)})
        mappings[identifier]=mapping
    prompt=(report.TRANSLATE_INSTRUCTIONS+
            '\nEvery __COPY_0000__ style token is protected literal text. Copy every token exactly once '
            'in its original order and location. Never merge or delete these tokens, even when adjacent '
            'clauses seem repetitive. Translate the surrounding language without combining clauses.\n'+
            json.dumps(payload,ensure_ascii=False))
    descriptor=report.describe_request('report_translation',prompt,[],report.PROVIDER,{'language':'zh-Hans'})
    tokens=re.compile(r'__COPY_[0-9]{4}__')
    def check(value):
        rows=value.get('translations') if isinstance(value,dict) else None
        if not isinstance(rows,list) or len(rows)!=len(entries):raise ValueError('Translation coverage mismatch')
        seen=set()
        for row in rows:
            identifier=row.get('id');text=row.get('text')
            if identifier not in entries or identifier in seen:raise ValueError('Translation ID missing, unknown or duplicate')
            if not isinstance(text,str) or tokens.findall(text)!=list(mappings[identifier]):
                raise ValueError('Translation changed protected tokens')
            restored=tokens.sub(lambda m:mappings[identifier][m[0]],text)
            if report.ANCHORS.findall(restored)!=report.ANCHORS.findall(entries[identifier]):
                raise ValueError('Translation changed event IDs or timestamps: '+identifier)
            seen.add(identifier)
    result=report.execute(folder,descriptor,prompt,[],report.PROVIDER,lambda:key,check)
    restored={row['id']:tokens.sub(lambda m:mappings[row['id']][m[0]],row['text']) for row in result['translations']}
    report.write_json(folder/'protected_anchor_mapping.json',mappings)
    report.write_json(folder/'restored_translations.json',restored)
    return restored


if __name__ == '__main__':
    report.translate_group = translate_with_coverage
    report.main()
