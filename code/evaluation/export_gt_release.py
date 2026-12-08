"""Publish a completed batch as portable GT records, full-stage pages and traces.

Offline only. Model text is preserved; top-level event times and AV references
are converted to the source-video clock. Raw nested observations remain local.
"""
import argparse
from copy import deepcopy
import hashlib
from html import escape, unescape
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
SECRET = re.compile(r'(?<![A-Za-z0-9])sk-(?:proj-|ws-|sp-)?[A-Za-z0-9_.-]{18,}')
ATTR = re.compile(r'\b(href|src)="([^"]*)"')


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf8'))


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(part)
    return digest.hexdigest()


def global_events(data, multiple):
    result = []
    for event in data['events']:
        local = event['local_observation']
        # Raw nested fields, evidence prose and whole_source_interval are not
        # recursively shifted: some already use source times.
        row = {k: deepcopy(local[k]) for k in
               ('kind', 'label', 'brief', 'detail', 'text', 'english', 'actor',
                'layer', 'source_status', 'evidence', 'support') if k in local}
        row.update({k: event[k] for k in ('id', 'start', 'end', 'window_id', 'source_event_id')})
        row['caption_reference_id'] = event['id'] if multiple else event['source_event_id']
        row['time_basis'] = 'source_video_seconds'
        row['raw_observation'] = deepcopy(local)
        row['raw_observation_time_basis'] = 'processing_window_seconds; whole_source_interval uses source seconds'
        result.append(row)
    return result


def global_av(value, window):
    result = deepcopy(value)
    for row in result.get('audio_reviews', result.get('audio_links', [])):
        row['audio_id'] = window['id'] + '_' + row['audio_id']
        row['window_id'] = window['id']
        for action in row.get('actions', row.get('matches', [])):
            if action.get('visual_id'):
                action['visual_id'] = window['id'] + '_' + action['visual_id']
            for field in ('start', 'end'):
                if field in action:
                    action[field] = round(action[field] + window['start'], 6)
    return result


def gt_record(batch, case):
    folder = batch / case['case_id']
    plan = read(folder / 'window_plan.json')
    state = read(folder / 'dataset_case_status.json')
    if state['status'] != 'complete':
        raise ValueError('Incomplete case: ' + case['case_id'])
    video = Path(case['video'])
    if sha(video) != plan['source_sha256']:
        raise ValueError('Source hash mismatch: ' + case['case_id'])
    multiple = len(plan['windows']) > 1
    row = dict(schema_version='1.0', case_id=case['case_id'], name=case['name'],
               video=video.relative_to(ROOT).as_posix(),
               video_path_basis='repository_root', source_sha256=plan['source_sha256'],
               duration_seconds=plan['duration'], reference_type='model_generated_gt',
               human_verified=False, language='en', time_basis='source_video_seconds',
               caption_en=(folder / 'caption_en.txt').read_text(encoding='utf8'),
               visual_events=global_events(read(folder / 'visual_global.json'), multiple),
               audio_events=global_events(read(folder / 'audio_global.json'), multiple),
               av_reviews=[], av_alignment=[], windows=[],
               cross_window_event_merging=False,
               quality_flags={'fusion_format_passed': state['format_passed'],
                              'av_alignment_passed': state['alignment_passed'],
                              'seam_review_required': multiple,
                              'robustness_review_windows': state['robustness_review_windows']})
    for w in plan['windows']:
        sub = folder / w['id']
        row['av_reviews'].extend(global_av(read(sub / 'av_event_review.json'), w)['audio_reviews'])
        row['av_alignment'].extend(global_av(read(sub / 'av_alignment.json'), w)['audio_links'])
        row['windows'].append({k: w[k] for k in ('id', 'start', 'end', 'sha256')})
    ids = [e['id'] for field in ('visual_events', 'audio_events') for e in row[field]]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate event IDs: ' + case['case_id'])
    row['quality_flags']['event_time_warnings'] = [e['id']
        for field in ('visual_events', 'audio_events') for e in row[field]
        if not all(math.isfinite(e[k]) for k in ('start', 'end'))
        or not 0 <= e['start'] < e['end'] <= plan['duration'] + .002]
    row['quality_flags']['caption_timestamp_format_warnings'] = sorted(set(
        re.findall(r'\b\d{2}:\d{2}\.\d{3}\.\d{3}\b', row['caption_en'])))
    return row


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = []

    def handle_starttag(self, tag, attrs):
        self.values.extend(v for k, v in attrs if k in ('href', 'src') and v)


def export(batch, destination):
    batch, destination = batch.resolve(), destination.resolve()
    destination.relative_to(ROOT)
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('Use an empty publication directory; frozen releases are not overwritten')
    validation = read(batch / 'validation.json')
    audit = read(batch / 'flash_grouped_audit.json')
    translation = read(batch / 'site/translation_usage.json')
    if not (validation['all_cases_complete'] and validation['integrity_passed'] and audit['integrity_passed']):
        raise ValueError('Complete batch and passing structural integrity audit required')
    if translation['translated_windows'] != validation['completed_windows'] or translation['entries_displayed_in_english']:
        raise ValueError('Chinese stage report is incomplete')
    cases = read(batch / 'cases.json')['cases']
    records = [gt_record(batch, case) for case in cases]
    destination.mkdir(parents=True, exist_ok=True)
    # Request/response hashes describe exact bytes, including original line
    # endings. A checkout on another OS must not normalize those bytes.
    (destination / '.gitattributes').write_text('* -text\n', encoding='utf8')
    source_manifest = ROOT / 'av_caption_benchmark/data/motion_life_hd70_20261203/manifest.json'
    if source_manifest.is_file():
        source_rows = {r['case_id']: r for r in read(source_manifest)['videos']}
        selected_sources = [source_rows[r['case_id']] for r in records if r['case_id'] in source_rows]
        if any(source_rows[r['case_id']]['clip_sha256'] != r['source_sha256'] for r in records
               if r['case_id'] in source_rows):
            raise ValueError('Source provenance does not match GT video')
        write(destination / 'source_provenance.json', {'videos': selected_sources})
        (destination / 'holdout_source_ids.txt').write_bytes(''.join(
            r['youtube_id'] + '\n' for r in selected_sources).encode('utf8'))
    baselines = source_manifest.parent / 'annotations/all.jsonl'
    paired = []
    if baselines.is_file():
        by_id = {r['case_id']: r for r in records}
        for number, line in enumerate(baselines.read_text(encoding='utf8').splitlines(), 1):
            prediction = json.loads(line)
            cid = prediction['case_id']
            if cid not in by_id:
                continue
            if prediction['source_video_sha256'] != by_id[cid]['source_sha256']:
                raise ValueError('Baseline input video differs from GT: ' + cid)
            paired.append({k: prediction[k] for k in ('case_id', 'model', 'requested_fps', 'actual_fps',
                                                      'finish_reason', 'source_video_sha256', 'caption_sha256')})
            paired[-1].update(predictions_file=baselines.relative_to(ROOT).as_posix(),
                              predictions_line_1based=number, gt_file='gt.jsonl', gt_caption_field='caption_en')
        with (destination / 'baseline_pairs.jsonl').open('w', encoding='utf8', newline='\n') as stream:
            for row in paired:
                stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        write(destination / 'baseline_pairing.json', {'paired_predictions': len(paired),
            'predictions_file': baselines.relative_to(ROOT).as_posix(),
            'predictions_file_sha256_lf': hashlib.sha256(baselines.read_text(encoding='utf8').encode('utf8')).hexdigest(),
            'predictions_file_hash_basis': 'UTF-8 text with CRLF/CR normalized to LF for cross-platform checkouts',
            'input_video_hashes_match_gt': True, 'scores_computed': False,
            'predictions_supplied_to_gt_generation': False})
    originals, copied_sources = {}, {}

    def copy(source, target=None):
        source = source.resolve()
        if target is None:
            target = destination / 'trace' / source.relative_to(batch)
        relative = target.relative_to(destination).as_posix()
        if relative in originals:
            if copied_sources[relative] != source:
                raise ValueError('Two sources map to one publication path: ' + relative)
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix.lower() in ('.json', '.jsonl', '.txt', '.html', '.md', '.log', '.py'):
            if SECRET.search(source.read_text(encoding='utf-8-sig')):
                raise ValueError('Potential credential in ' + str(source))
        shutil.copy2(source, target)
        originals[relative] = sha(source)
        copied_sources[relative] = source
        return target

    # Request/response records are byte-for-byte originals. Repeated model
    # snapshots and media caches are omitted; linked review clips are included.
    first_case = batch / cases[0]['case_id']
    first_window = read(first_case / 'window_plan.json')['windows'][0]['id']
    snapshot = first_case / first_window / 'implementation_snapshot'
    frozen = read(first_case / first_window / 'experiment.json')
    for p in sorted(snapshot.rglob('*')):
        if p.is_file():
            copy(p, destination / 'pipeline_snapshot' / p.relative_to(snapshot))
    for relative, expected in {**frozen['implementation_hashes'], **frozen['prompt_hashes']}.items():
        if sha(destination / 'pipeline_snapshot' / relative) != expected:
            raise ValueError('Frozen pipeline snapshot hash mismatch: ' + relative)
    for case in cases:
        for p in sorted((batch / case['case_id']).rglob('*')):
            if p.is_file() and p.suffix in ('.json', '.txt') and 'implementation_snapshot' not in p.parts:
                copy(p)
    for p in sorted((batch / 'site/translations').rglob('*')):
        if p.is_file() and p.suffix in ('.json', '.txt'):
            copy(p)
    prompt_cache = batch / 'site/prompt_translations'
    for p in sorted(prompt_cache.rglob('*')):
        if p.is_file() and p.suffix in ('.json', '.txt'):
            copy(p, destination / 'site/prompt_translations' / p.relative_to(prompt_cache))
    for p in sorted((batch / 'execution_runs').rglob('*')):
        if p.is_file() and p.suffix in ('.json', '.log', '.py'):
            copy(p)
    for name in ('cases.json', 'input_manifest.json', 'dataset_experiment.json', 'batch_summary.json',
                 'validation.json', 'flash_grouped_audit.json', 'cost.json', 'usage_summary.json',
                 'execution_end.json'):
        copy(batch / name)
    copy(batch / 'site/translation_usage.json')
    if (batch / 'site/display_fallback_summary.json').exists():
        copy(batch / 'site/display_fallback_summary.json')
    for name in ('finalization.json', 'post_run_parser_validation.json'):
        if (batch / name).exists():
            copy(batch / name)
    for p in sorted((batch / 'site/media').glob('*.jpg')):
        copy(p, destination / 'site/media' / p.name)

    sources = {Path(c['video']).resolve() for c in cases}

    def publish_page(source, target):
        def rewrite(match):
            attr, raw = match.groups()
            link = urlsplit(unescape(raw))
            if link.scheme or link.netloc or not link.path:
                return match[0]
            original = (source.parent / unquote(link.path)).resolve()
            if original in sources:
                resolved = original
            elif original.is_relative_to(batch / 'site') and original.suffix in ('.html', '.jpg'):
                resolved = destination / 'site' / original.relative_to(batch / 'site')
            elif original == batch / 'cost_summary.html':
                resolved = destination / 'cost_summary.html'
            elif original.is_relative_to(batch) and original.is_file():
                resolved = copy(original)
            else:
                raise ValueError('Unresolved publication link: ' + str(original))
            url = quote(os.path.relpath(resolved, target.parent).replace('\\', '/'), safe='/._-')
            if link.query:
                url += '?' + link.query
            if link.fragment:
                url += '#' + link.fragment
            return attr + '="' + escape(url, quote=True) + '"'
        body = ATTR.sub(rewrite, source.read_text(encoding='utf8'))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding='utf8')

    for p in sorted((batch / 'site').glob('*.html')):
        if '.tmp.' not in p.name:
            publish_page(p, destination / 'site' / p.name)
    publish_page(batch / 'cost_summary.html', destination / 'cost_summary.html')
    with (destination / 'gt.jsonl').open('w', encoding='utf8', newline='\n') as stream:
        for row in records:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    write(destination / 'manifest.json', {'schema_version': '1.0', 'reference_type': 'model_generated_gt',
        'gt_version': destination.name, 'gt_file': 'gt.jsonl', 'gt_sha256': sha(destination / 'gt.jsonl'),
        'human_verified': False, 'case_count': len(records), 'window_count': validation['completed_windows'],
        'duration_seconds': sum(row['duration_seconds'] for row in records),
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_batch': batch.relative_to(ROOT).as_posix(), 'exporter_sha256': sha(Path(__file__)),
        'cases': [{k: row[k] for k in ('case_id', 'name', 'video', 'source_sha256', 'duration_seconds', 'quality_flags')}
                  for row in records],
        'raw_trace_files_unchanged': True, 'raw_trace_paths_are_historical': True,
        'omitted_media': 'Repeated processing videos, silent observation copies and waveform WAVs; original videos are already in this repository. Linked review clips and one exact pipeline snapshot are included.',
        'pipeline_snapshot': 'pipeline_snapshot/',
        'frozen_protocol': 'trace/dataset_experiment.json', 'provenance_hashes': 'trace_original_hashes.json'})
    write(destination / 'trace_original_hashes.json', originals)
    flagged = [r['case_id'] for r in records if not r['quality_flags']['av_alignment_passed']]
    cost = read(batch / 'cost.json')
    lines = [f'# HD70 前 {len(records)} 条：Flash 视频复核管道 GT', '',
        '按本轮约定，将当前管道生成的英文联合成稿作为测试开源模型的参考 GT。'
        '本批为模型生成标注，`human_verified=false`；保留全部 case 及检查标记。', '',
        '- [完整阶段网页](site/index.html)：中文展示、英文原文、两次视觉观察、争议复核、音频、音画复审、联合成稿及可折叠 prompt。',
        '- [GT JSONL](gt.jsonl)：每行一个原视频，使用英文结果评测。',
        '- [视频与质量标记清单](manifest.json) · [用量与费用](cost_summary.html) · [导出检查](publication_validation.json)',
        '- [原视频来源与截取区间](source_provenance.json) · [训练时应隔离的原视频 ID](holdout_source_ids.txt)',
        '- [已有开源模型输出的配对索引](baseline_pairs.jsonl) · [输入视频匹配检查](baseline_pairing.json)',
        '- [冻结运行配置与代码/prompt 哈希](trace/dataset_experiment.json) · [管道检查](trace/flash_grouped_audit.json)', '',
        f'共 {len(records)} 个视频、{validation["completed_windows"]} 个处理窗口；'
        f'原视频总时长 {sum(r["duration_seconds"] for r in records):.3f} 秒。'
        '原视频沿用仓库中 HD70 数据集，未重新上传副本。下载或克隆完整仓库后打开网页即可播放。', '',
        '## 管道', '',
        '视觉初看和匹配采用 qwen3.8-flash：无声视频、API fps=10、独立观察两次。'
        '不同时出现在两次观察中的事件，以及细节分歧，合并到最长 10 秒的窗口复核；'
        '复核同样上传无声视频并设置 API fps=10，窗口重叠 3 秒。', '',
        '音频沿用整段原声加波形候选时间，qwen3.8-omni-flash 提取事件；'
        '逐音频事件的音画复审和英文联合成稿也保持 qwen3.8-omni-flash。'
        '最后仅网页展示使用 qwen-flash 翻译为中文。未向生成模型提供其他开源模型的 caption。', '',
        '个别普通体操描述被 qwen-flash 翻译接口拒绝后，使用 qwen3.8-omni-flash 翻译同一份英文原文；'
        '该显示层例外已在网页注明，拒绝与替代翻译的请求均保留。英文 GT 不变。', '',
        '## 评分时读取哪些字段', '',
        '| 字段 | 用途 |', '| --- | --- |',
        '| `case_id`, `video`, `source_sha256` | 按 ID 对齐模型预测；video 相对于仓库根目录，哈希核对输入视频。 |',
        '| `caption_en` | 最终英文联合成稿，保持管道原文，用于整篇 caption 对比。 |',
        '| `visual_events`, `audio_events` | 视觉复核后的事件与独立音频事件；不是从成稿重新抽取的事实。 |',
        '| `av_reviews`, `av_alignment` | 音画复审及成稿关联；独立声音和不确定关系原样保留。 |',
        '| `quality_flags` | 音画一致性、接缝、格式及时间边界检查结果。 |', '',
        '顶层事件和动作的 start/end 都是原视频秒数；ID 统一加 W001_ 等窗口前缀。'
        '`caption_reference_id` 对应成稿中的实际引用：单窗口成稿保留 V0001/A0001，'
        '多窗口成稿使用 W001_V0001/W001_A0001。`raw_observation` 保留原始窗口时间，'
        '其中 `whole_source_interval` 本来就是原视频时间，不要再次加偏移。'
        '原始文字中的时间与窗口内 prompt 不做改写。长视频逐窗口独立推理，未跨窗口合并人物或重复事件。', '',
        '部分原始成稿可能包含 `00:00.001.200` 一类异常时间戳写法，'
        '在 `quality_flags.caption_timestamp_format_warnings` 中单独列出并保持原文。'
        '时间定位任务可读取结构化事件的 start/end；不要把异常文字时间戳当成已校准的时间。', '',
        f'已按 case_id 和输入视频 SHA-256 配对现有 {len(paired)} 条开源模型输出，'
        '包含 AVoCaDO、Avowed、DiaDem、TimeChat 的 2/5/10 FPS 结果。'
        '配对索引指向原始预测文件的行号，未重跑开源模型或计算分数。比较时请分别统计模型与 FPS，'
        '保留原有 finish_reason 和采样尺寸差异。', '',
        '```python', 'import json', 'from pathlib import Path',
        'release = Path(__file__).parent  # or this release directory',
        'gt = {r["case_id"]: r for r in map(json.loads, (release / "gt.jsonl").read_text(encoding="utf8").splitlines())}',
        'reference = gt["HD70_0001"]["caption_en"]', '```', '',
        '音画一致性标记未通过的 case：' + ('、'.join(flagged) if flagged else '无') + '。'
        '它们仍包含在 GT 中；标记及具体检查错误均保留，未通过修改模型事实来消除错误。', '',
        '## 用量与可追溯性', '',
        f'按量接口费用估算 ¥{cost["new_api_spend_cny"]:.6f}；'
        f'Flash 套餐调用的按量等价参考 ¥{cost["token_plan_payg_equivalent_cny"]:.6f}，'
        '后者不是新增现金费用，实际 Credits 以服务商账单为准。', '',
        '`trace/` 保留原始 prompt、请求摘要、模型响应、接受的 JSON 与校验记录；'
        '这些文件逐字节保持不变，因此内部历史绝对路径仍指向生成机器。'
        '可移植入口是本目录网页与 GT JSONL。网页链接的实际 10 秒复核片段已包含；'
        '其他重复中间视频、WAV 未重复打包；`pipeline_snapshot/` 保存一份本次实际使用的代码与 prompt，已逐项核对原始哈希。'
        '`trace_original_hashes.json` 记录原始文件哈希，`SHA256SUMS` 记录整个发布包。', '',
        '复核响应若仅将视频真实首帧时间舍入到边界之前、偏差不超过 5 毫秒，'
        '可离线恢复到该首帧时间；不改判断、文字或事件区间。'
        '本批该类校正及原始响应均有独立记录，最终检查会从原响应重现接受的 JSON。', '',
        '个别成稿出现 JSON 缺少闭合符号或详情段缺少事件 ID 时，只对成稿步骤执行一次相同输入重试；'
        '原始失败版本和请求保留在 `trace/execution_runs/fusion_format_retry_01/`，视觉、音频和复核结果复用。'
        '中文翻译的两处 JSON 缺失引号仅在解析副本中补齐，未改译文，原始响应及恢复记录均保留。', '',
        '复现运行配置、原视频来源和视频权利说明见 [HD70 数据集](../motion_life_hd70_20261203/README.md)'
        ' 与 [管道代码](../../../code/README.md)。', '']
    (destination / 'README.md').write_text('\n'.join(lines), encoding='utf8')
    errors = []
    for p in destination.rglob('*.html'):
        parser = Links()
        parser.feed(p.read_text(encoding='utf8'))
        for value in parser.values:
            link = urlsplit(value)
            if not link.scheme and not link.netloc and link.path:
                resolved = (p.parent / unquote(link.path)).resolve()
                if not resolved.is_file():
                    errors.append(str(p.relative_to(destination)) + ': ' + value)
    if errors:
        raise ValueError('Broken HTML links: ' + repr(errors[:10]))
    files = [p for p in destination.rglob('*') if p.is_file()]
    write(destination / 'publication_validation.json', {'passed': True, 'case_count': len(records),
          'window_count': validation['completed_windows'], 'local_html_links_checked': True,
          'raw_trace_hashes_verified': all(sha(destination / p) == h for p, h in originals.items()),
          'credential_scan_passed': True, 'model_calls_by_exporter': 0,
          'files_before_publication_validation_and_checksums': len(files),
          'bytes_before_publication_validation_and_checksums': sum(p.stat().st_size for p in files),
          'av_alignment_flagged_cases': [r['case_id'] for r in records if not r['quality_flags']['av_alignment_passed']],
          'human_factual_accuracy_verified': False})
    (destination / 'SHA256SUMS').write_bytes(''.join(
        sha(p) + '  ' + p.relative_to(destination).as_posix() + '\n'
        for p in sorted(destination.rglob('*')) if p.is_file() and p.name != 'SHA256SUMS').encode('utf8'))
    print(json.dumps({'destination': str(destination), 'cases': len(records),
                      'files': len(files), 'size_mb': round(sum(p.stat().st_size for p in files) / 1e6, 2)}))


def refresh_prompt_translations(batch, destination):
    """Update a published display layer, checking that GT and original traces stay identical."""
    from translate_report_prompts import apply, inventory
    batch, destination = batch.resolve(), destination.resolve()
    destination.relative_to(ROOT)
    cache = batch / 'site/prompt_translations'
    validation = read(cache / 'validation.json')
    if not validation['passed'] or not validation['all_displayed_prompts_translated']:
        raise ValueError('Complete prompt translations required')
    catalog = read(cache / 'prompts.json')
    before = dict(line.split('  ', 1)[::-1] for line in (destination / 'SHA256SUMS').read_text('utf8').splitlines())
    if sha(destination / 'gt.jsonl') != read(destination / 'manifest.json')['gt_sha256']:
        raise ValueError('Published GT changed')
    prompts, _, occurrences = inventory(destination / 'site')
    if set(prompts) != set(catalog['prompts']) or occurrences != validation['prompt_occurrences']:
        raise ValueError('Published prompts do not match translated inputs')
    modified = {'README.md', 'cost_summary.html', 'publication_validation.json'}
    modified.update(p.relative_to(destination).as_posix() for p in (destination / 'site').glob('*.html'))
    target_cache = destination / 'site/prompt_translations'
    for source in sorted(cache.rglob('*')):
        if not source.is_file() or source.suffix not in ('.json', '.txt'):
            continue
        if SECRET.search(source.read_text(encoding='utf-8-sig')):
            raise ValueError('Potential credential in ' + str(source))
        target = target_cache / source.relative_to(cache)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        modified.add(target.relative_to(destination).as_posix())
    if apply(destination / 'site', catalog) != occurrences:
        raise ValueError('Incomplete translated prompt display')
    readme = destination / 'README.md'
    marker = '## Prompt 中文译文'
    body = readme.read_text('utf8').split(marker, 1)[0].rstrip()
    body += ('\n\n' + marker + '\n\n'
        f'20 条视频的 {occurrences} 处 Prompt 展示已补齐中文译文，共 {validation["unique_prompts"]} 份不同请求。'
        '在各阶段的“请求与 Prompt”中展开对应请求，再查看“Prompt · 中文译文”；英文原文同时保留。'
        '译文覆盖完整任务说明、输入描述和输出约束，JSON 字段、状态值、ID 与数字保留。\n\n'
        '本次仅更新展示，英文 GT 和原始生成记录未变。追加翻译模型：'
        + '、'.join(validation.get('translation_models', ['qwen-flash'])) + '，按量费用估算 '
        f'¥{validation["new_api_spend_cny"]:.6f}；[完整性与费用记录](site/prompt_translations/validation.json)'
        '及翻译请求、响应保存在 `site/prompt_translations/`。\n')
    readme.write_bytes(body.encode('utf8'))
    cost_page = destination / 'cost_summary.html'
    body = cost_page.read_text('utf8')
    note = ('<p id="prompt-translation-cost">追加 Prompt 中文翻译：'
            + escape('、'.join(validation.get('translation_models', ['qwen-flash'])))
            + f'，估算 ¥{validation["new_api_spend_cny"]:.6f}。'
            '此费用另计，原始管道费用表保持本轮生成时的记录。'
            '<a href="site/prompt_translations/cost.json">翻译用量明细</a></p>')
    body = re.sub(r'<p id="prompt-translation-cost">.*?</p>', '', body, flags=re.S)
    cost_page.write_bytes(body.replace('</html>', note + '</html>').encode('utf8'))
    hashes = {p.relative_to(destination).as_posix(): sha(p) for p in sorted(destination.rglob('*'))
              if p.is_file() and p.name != 'SHA256SUMS'}
    if any(hashes.get(name) != value for name, value in before.items() if name not in modified):
        raise ValueError('Non-display artifact changed during prompt publication')
    publication = read(destination / 'publication_validation.json')
    publication['prompt_translation_update'] = {**validation, 'gt_and_original_traces_unchanged': True,
                                               'published_prompt_occurrences': occurrences}
    write(destination / 'publication_validation.json', publication)
    hashes['publication_validation.json'] = sha(destination / 'publication_validation.json')
    (destination / 'SHA256SUMS').write_bytes(''.join(hashes[p] + '  ' + p + '\n' for p in sorted(hashes)).encode('utf8'))
    print(json.dumps({'prompt_translation_update': 'complete', 'occurrences': occurrences,
                      'gt_sha256': hashes['gt.jsonl'], 'new_api_spend_cny': validation['new_api_spend_cny']}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--batch', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--refresh-prompts', action='store_true', help='Update only published prompt translations and display metadata')
    a = p.parse_args()
    if a.refresh_prompts:
        refresh_prompt_translations(a.batch, a.out)
    else:
        export(a.batch, a.out)
