"""Usage-based estimates; distinct currencies, response deduplication and cache imports."""
from .io_utils import read_json, write_json


SOURCES = {
    'gpt-6.1-sol': 'https://developers.openai.com/api/docs/models/gpt-6.1-sol',
    'qwen3.8-omni-flash': 'https://platform.qianwenai.com/docs/models/qwen3-8-omni-flash',
    'qwen-flash': 'https://platform.qianwenai.com/docs/models/qwen-flash',
    'qwen3.8-flash': 'https://platform.qianwenai.com/docs/models/qwen3-8-flash',
}


def price(usage, model):
    prompt = usage['prompt_tokens']
    output = usage['completion_tokens']
    details = usage.get('prompt_tokens_details') or {}
    cached = details.get('cached_tokens', 0)
    writes = details.get('cache_write_tokens', 0)
    plain = prompt - cached - writes
    if plain < 0:
        raise ValueError('Cache token counts exceed total prompt tokens')
    if model == 'gpt-6.1-sol':
        long = prompt > 272000
        value = (plain * 2 + cached * .1 + writes * 2.5) * (2 if long else 1)
        value += output * (15 if long else 10)
        return 'USD', value / 1e6
    if model == 'qwen3.8-omni-flash':
        return 'CNY', ((prompt - cached) * .8 + cached * .1 + output * 2.7) / 1e6
    if model == 'qwen3.8-flash':
        return 'CNY', (plain*.8+cached*.1+writes*1.25+output*2.7)/1e6
    if model == 'qwen-flash':
        return 'CNY', ((prompt - cached) * .15 + cached * .03 + output * 1.5) / 1e6
    raise ValueError('No verified price for model ' + model)


def request_model(path, root):
    for parent in (path.parent, *path.parents):
        request = parent / 'request.json'
        if request.is_file():
            record = read_json(request)
            model = record.get('inference', {}).get('model') or record.get('model')
            if model:
                return model
        if parent == root:
            break
    raise ValueError('No request model recorded for ' + str(path))


def cost_report(out):
    reused = [(p.parent, read_json(p).get('response_ids')) for p in out.rglob('reused_response.json')
              if 'implementation_snapshot' not in p.parts]
    rows, missing, seen = [], [], set()
    # Leaf attempt records precede duplicated parent summaries.
    paths = sorted(out.rglob('metadata.json'), key=lambda p: (-len(p.parts), str(p)))
    for path in paths:
        if 'implementation_snapshot' in path.parts:
            continue
        meta = read_json(path)
        if not meta.get('api_call_made'):
            continue
        if not meta.get('usage'):
            missing.append(path.relative_to(out).as_posix())
            continue
        identity = meta.get('response_id') or path.relative_to(out).as_posix()
        if identity in seen:
            continue
        seen.add(identity)
        model = request_model(path, out)
        currency, amount = price(meta['usage'], model)
        request=read_json(path.parent/'request.json') if (path.parent/'request.json').exists() else {}
        token_plan='token-plan.' in request.get('inference',{}).get('base_url','')
        rows.append({'stage': path.relative_to(out).as_posix(), 'model': model, 'usage': meta['usage'],
                     'currency': currency, 'estimated_cost': amount,
                     'billing_mode':'token_plan' if token_plan else 'pay_as_you_go',
                     'amount_is_payg_equivalent_only':token_plan,
                     'estimated_' + currency.lower(): amount, 'status': meta.get('status'),
                     'response_id': meta.get('response_id'),
                     'reused': any(path.is_relative_to(folder) and (ids is None or identity in ids) for folder, ids in reused)})
    totals = {currency: sum(row['estimated_cost'] for row in rows if row['currency'] == currency and row['billing_mode']=='pay_as_you_go')
              for currency in ('USD', 'CNY')}
    new = {currency: sum(row['estimated_cost'] for row in rows if row['currency'] == currency and not row['reused'] and row['billing_mode']=='pay_as_you_go')
           for currency in ('USD', 'CNY')}
    result = {'estimated_total_cny': totals['CNY'], 'estimated_total_usd': totals['USD'],
              'token_plan_payg_equivalent_cny':sum(r['estimated_cost'] for r in rows if r['billing_mode']=='token_plan' and not r['reused']),
              'token_plan_response_count':sum(r['billing_mode']=='token_plan' and not r['reused'] for r in rows),
              'token_plan_actual_credits':None,
              'token_plan_note':'Token Plan consumes subscription Credits. PAYG-equivalent CNY is a reference only, not extra cash spend; actual Credits require provider account usage.',
              'new_api_spend_cny': new['CNY'], 'new_api_spend_usd': new['USD'],
              'totals_by_currency': totals, 'new_spend_by_currency': new,
              'new_api_response_count': sum(not row['reused'] for row in rows),
              'reused_response_count': sum(row['reused'] for row in rows), 'billed_response_count': len(rows),
              'usage_missing_attempts': missing, 'attempts': rows, 'price_sources': SOURCES,
              'estimate_not_invoice': True, 'prices_verified_date': '2026-12-07',
              'currency_note': 'USD and CNY are separate subtotals, never added without an exchange rate.',
              'openai_rate_basis': 'Standard, 30-minute/default cache writes; no 12-hour caching requested. '
                                   'Cache writes are removed from ordinary input. Reasoning is included in completion tokens. '
                                   'Above 272000 input tokens: 2x input/cache, 1.5x output.',
              'reuse_note': 'Imported responses count toward represented-stage cost but not this run spend.'}
    write_json(out / 'cost.json', result)
    return result
