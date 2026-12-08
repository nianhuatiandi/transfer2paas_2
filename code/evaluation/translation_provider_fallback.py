"""Explicit, logged display-only Qwen fallback for a reviewed benign text group.

The English input is unchanged. No encoding, masking, or factual rewriting is
used. Generation GT and its pipeline are untouched.
"""
import argparse
import getpass
import hashlib
import json
from pathlib import Path
import build_final_report as final

report = final.report


def digest(entries):
    return hashlib.sha256(json.dumps(entries, ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()


def install():
    normal = final.translate_with_coverage
    def translate(folder, entries, key, *, strict_anchors=False):
        marker = folder.parent / 'display_fallback.json'
        if marker.exists():
            record = report.read_json(marker)
            if record['english_entries_sha256'] != digest(entries):
                raise ValueError('Display fallback English input changed')
            if record['translations_sha256'] != digest(record['translations']):
                raise ValueError('Display fallback translation cache changed')
            return record['translations']
        return normal(folder, entries, key, strict_anchors=strict_anchors)
    report.translate_group = translate
    original_build = report.build
    def build(batch, site, jobs):
        original_build(batch, site, jobs)
        from runtime.billing import price, request_model
        usage = report.read_json(site / 'translation_usage.json')
        seen, models, amount = set(), {}, 0.
        for p in sorted((site / 'translations').rglob('metadata.json')):
            meta = report.read_json(p)
            rid = meta.get('response_id')
            if not meta.get('usage') or rid in seen:
                continue
            seen.add(rid)
            model = request_model(p, site)
            currency, value = price(meta['usage'], model)
            if currency != 'CNY':
                raise ValueError('Unexpected translation currency')
            amount += value
            models[model] = models.get(model, 0) + 1
        usage.update(estimated_cny=amount, models=models, responses_with_usage=len(seen),
                     model='qwen-flash; explicit qwen3.8-omni-flash display fallback')
        report.write_json(site / 'translation_usage.json', usage)
        markers = sorted((site / 'translations').rglob('display_fallback.json'))
        for page in [site / 'index.html', *site.glob('HD*.html')]:
            relevant = [p for p in markers if page.name == 'index.html' or page.stem in p.parts]
            if not relevant:
                continue
            text = page.read_text(encoding='utf8')
            note = '<p class="quiet">翻译说明：少量普通体操描述被 qwen-flash 接口拒绝后，改用 qwen3.8-omni-flash 翻译同一英文原文；各次请求均保留在翻译 Prompt 中。英文 GT 不变。</p>'
            page.write_text(text.replace('</header>', '</header>' + note, 1), encoding='utf8')
        report.write_json(site / 'display_fallback_summary.json', {
            'fallback_groups': [p.relative_to(site).as_posix() for p in markers],
            'primary_translation_model': 'qwen-flash', 'fallback_model': 'qwen3.8-omni-flash',
            'english_gt_changed': False})
    report.build = build


def prepare(group):
    prompt = (group / 'attempt1/prompt.txt').read_text(encoding='utf8')
    entries = {r['id']: r['text'] for r in json.loads(prompt.split('ENTRIES:\n', 1)[1])}
    metadata = report.read_json(group / 'attempt1/metadata.json')
    if 'data_inspection_failed' not in metadata.get('error', ''):
        raise ValueError('Expected recorded provider rejection for the explicitly selected group')
    # This process only handles this named group; no shared threaded provider
    # mutation occurs in the running report or GT pipeline.
    report.PROVIDER = {**report.PROVIDER, 'model': 'qwen3.8-omni-flash'}
    key = getpass.getpass('Qwen credential (hidden): ')
    translated = final.translate_with_coverage(group / 'qwen_omni_fallback', entries, key)
    if set(translated) != set(entries):
        raise ValueError('Incomplete fallback translation')
    report.write_json(group / 'display_fallback.json', {
        'english_entries_sha256': digest(entries), 'model': 'qwen3.8-omni-flash',
        'translations_sha256': digest(translated),
        'original_english_unchanged': True, 'reason': 'Provider rejected benign gymnastics translation group',
        'translations': translated})
    print('Saved display-only fallback for ' + str(group), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--group', type=Path, required=True)
    a = p.parse_args()
    prepare(a.group.resolve())
