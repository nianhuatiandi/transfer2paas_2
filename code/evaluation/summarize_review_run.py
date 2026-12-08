"""Build an auditable cost and review comparison alongside the existing stage report."""
import argparse
from collections import Counter, defaultdict
from html import escape
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from runtime.billing import cost_report, SOURCES
from runtime.io_utils import read_json, write_json


def summarize(batch, source):
    billing = cost_report(batch)
    cases = read_json(batch / 'cases.json')['cases']
    by_case = {case['case_id']: {'case_id': case['case_id'], 'usd': 0., 'cny': 0.,
                               'reviewed': 0, 'keep_changed': 0, 'unresolved': 0, 'dropped': 0} for case in cases}
    by_model = defaultdict(lambda: {'new_responses': 0, 'reused_responses': 0, 'new_cost': 0., 'reused_cost': 0.,
                                    'prompt_tokens': 0, 'completion_tokens': 0, 'cache_read_tokens': 0, 'cache_write_tokens': 0})
    for row in billing['attempts']:
        group = by_model[row['model']]
        group['currency'] = row['currency']
        if row['reused']:
            group['reused_responses'] += 1
            group['reused_cost'] += row['estimated_cost']
        else:
            group['new_responses'] += 1
            group['new_cost'] += row['estimated_cost']
            for field in ('prompt_tokens', 'completion_tokens'):
                group[field] += row['usage'][field]
            details = row['usage'].get('prompt_tokens_details') or {}
            group['cache_read_tokens'] += details.get('cached_tokens', 0)
            group['cache_write_tokens'] += details.get('cache_write_tokens', 0)
            cid = next((part for part in Path(row['stage']).parts if part in by_case), None)
            if cid:
                by_case[cid][row['currency'].lower()] += row['estimated_cost']
    comparisons = []
    for path in sorted(batch.glob('HD70_*/W*/visual_vote/adjudication.json')):
        current = read_json(path)['resolutions']
        original = read_json(source / path.relative_to(batch))['resolutions']
        old = {row['folder']: row for row in original}
        case = by_case[path.relative_to(batch).parts[0]]
        for row in current:
            prior = old[row['folder']]
            item = {'case_id': case['case_id'], 'window': path.parent.parent.name, 'folder': row['folder'],
                    'event_id': row['event_id'], 'review_type': row['review_type'],
                    'old_keep': prior['keep_event'], 'new_keep': row['keep_event'],
                    'old_status': prior['status'], 'new_status': row['status'],
                    'old_observation': prior['final_observation'], 'new_observation': row['final_observation'],
                    'new_evidence': row['evidence']}
            comparisons.append(item)
            case['reviewed'] += 1
            case['keep_changed'] += prior['keep_event'] != row['keep_event']
            case['unresolved'] += row['status'] == 'unresolved'
            case['dropped'] += not row['keep_event']
    completed = [p for p in batch.glob('HD70_*/W*/status.json') if read_json(p).get('status') == 'complete']
    output_flags = []
    for status in completed:
        for name in ('fusion_audit.json', 'av_alignment_audit.json'):
            record = read_json(status.parent / name)
            if not record['passed']:
                output_flags.append({'path': (status.parent / name).relative_to(batch).as_posix(),
                                     'errors': record.get('errors', [])})
    rejected, not_dispatched, unknown = [], [], []
    for relative in billing['usage_missing_attempts']:
        meta = read_json(batch / relative)
        if meta.get('http_status') == 429:
            rejected.append(relative)
        elif meta.get('error') == 'Batch checkpoint stop requested' and not meta.get('http_status'):
            not_dispatched.append(relative)
        else:
            unknown.append(relative)
    summary = {'new_spend_by_currency': billing['new_spend_by_currency'],
               'represented_stage_cost_by_currency': billing['totals_by_currency'],
               'models': dict(by_model), 'cases': list(by_case.values()), 'completed_windows': len(completed),
               'review_count': len(comparisons), 'keep_decision_changes': sum(c['keep_changed'] for c in by_case.values()),
               'final_output_flags': output_flags,
               'usage_missing_attempts': unknown, 'rate_limit_rejections_without_inference': rejected,
               'not_dispatched_due_to_checkpoint_stop': not_dispatched,
               'estimate_not_invoice': True, 'full_fresh_run_note': 'Represented-stage cost adds historical imported observations '
                   'at their recorded usage/cache rates. A fresh run can differ in tokens, caches and retries.',
               'price_sources': SOURCES}
    write_json(batch / 'cost_summary.json', summary)
    write_json(batch / 'review_comparison.json', comparisons)
    rows = ''.join(f'<tr><td><a href="site/{c["case_id"]}.html">{c["case_id"]}</a></td><td>{c["reviewed"]}</td>'
                   f'<td>{c["keep_changed"]}</td><td>{c["unresolved"]}</td><td>${c["usd"]:.4f}</td><td>¥{c["cny"]:.4f}</td></tr>'
                   for c in by_case.values())
    details = ''.join('<details><summary>' + escape(c['case_id'] + '/' + c['window'] + '/' + c['folder'])
                      + (' · 保留决定改变' if c['old_keep'] != c['new_keep'] else '') + '</summary><p>Qwen：'
                      + escape(c['old_observation'] or '未保留') + '</p><p>GPT：'
                      + escape(c['new_observation'] or '未保留') + '</p><p>GPT 证据：' + escape(c['new_evidence'])
                      + '</p></details>' for c in comparisons)
    new = summary['new_spend_by_currency']; represented = summary['represented_stage_cost_by_currency']
    html = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>GPT 视觉复核成本</title><style>body{font:16px/1.65 system-ui;max-width:1150px;margin:40px auto;padding:20px;background:#f3f6fa;color:#183046}'
            'table{width:100%;border-collapse:collapse}td,th{padding:10px;border-bottom:1px solid #ccd5df;text-align:left}'
            'details{background:white;padding:12px;margin:8px 0}summary{cursor:pointer}pre{white-space:pre-wrap}a{color:#006b9b}</style>'
            '<h1>GPT-6.1 Sol 视觉复核：成本与对比</h1><p><a href="site/index.html">打开全部视频与最终联合成稿</a></p>'
            f'<p>完成 {len(completed)} 个窗口；{len(comparisons)} 条视觉复核。原来的两次视觉观察、整段音频识别和文本匹配复用；'
            '视觉争议复核、音画复核、联合成稿及页面翻译重新调用。</p>'
            f'<p><b>本次新增费用：${new["USD"]:.4f} + ¥{new["CNY"]:.4f}</b>。美元和人民币分别列示。</p>'
            f'<p>加上复用阶段历史用量后，当前管道各阶段对应费用：${represented["USD"]:.4f} + ¥{represented["CNY"]:.4f}。'
            '这不是重新从零运行的实测账单；缓存、输出长度、重试次数都会影响下次费用。</p>'
            '<p>按 API 实际返回用量及公开单价估算，非账户扣款凭证。缓存写入单独计价；推理 token 已含在输出中；重复 response ID 只计算一次。</p>'
            '<table><tr><th>视频</th><th>复核数</th><th>保留决定改变</th><th>未解决</th><th>OpenAI 新增</th><th>Qwen 新增（含翻译）</th></tr>'
            + rows + '</table><p>“保留决定改变”只统计 keep_event 布尔值变化，不代表事实正确率；措辞变化也不自动算纠错。</p>'
            + f'<p>最终输出有 {len(output_flags)} 份检查记录需要核验。<a href="review_run_audit.json">完整输入/采样/替换与输出检查</a>。'
            + '复核按原流程替换保留决定及动作描述，未重新校准动作起止时间。</p>'
            + '<details><summary>最终成稿检查提示</summary><pre>' + escape(json.dumps(output_flags, ensure_ascii=False, indent=2)) + '</pre></details>'
            '<details><summary>模型用量明细</summary><pre>' + escape(json.dumps(dict(by_model), ensure_ascii=False, indent=2))
            + '</pre></details><h2>逐条结果对比</h2>' + details
            + '<p><a href="cost_summary.json">汇总 JSON</a> · <a href="cost.json">逐次计费明细</a> · '
            '<a href="review_comparison.json">复核对比 JSON</a></p><p>'
            + ' · '.join(f'<a href="{url}">{escape(model)} 单价</a>' for model, url in SOURCES.items()) + '</p></html>')
    (batch / 'cost_summary.html').write_text(html, encoding='utf8')
    (batch / 'index.html').write_text('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=site/index.html"><a href="site/index.html">打开结果</a>', encoding='utf8')
    print(json.dumps({k: summary[k] for k in ('new_spend_by_currency', 'review_count', 'completed_windows', 'keep_decision_changes')}, ensure_ascii=False))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch', type=Path, required=True)
    parser.add_argument('--source', type=Path, required=True)
    args = parser.parse_args()
    summarize(args.batch.resolve(), args.source.resolve())
