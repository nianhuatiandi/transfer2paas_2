"""Offline integrity/coverage checks and portable caption export; no model calls."""
from pathlib import Path
import hashlib
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))

OUT=None
def read(p,d=None):return json.loads(p.read_text('utf-8-sig')) if p.exists() else d
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),'utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main(out):
    global OUT
    OUT=Path(out).resolve()
    english_only=read(OUT/'dataset_experiment.json',{}).get('caption_language')=='en'
    protocol=read(OUT/'dataset_experiment.json',{})
    cases=read(OUT/'cases.json')['cases'];errors=[];checks=[];rows=[];unique={};unmetered=[]
    for case in cases:
        folder=OUT/case['case_id'];plan=read(folder/'window_plan.json');state=read(folder/'dataset_case_status.json',{})
        if not plan:
            checks.append({'case_id':case['case_id'],'status':'not_prepared'});continue
        if sha(Path(case['video']))!=plan['source_sha256']:errors.append(case['case_id']+': source hash mismatch')
        edge=0.;completed=0;visual_requests=0;fusion_requests=0
        for w in plan['windows']:
            if abs(w['start']-edge)>.002 or w['end']<=w['start'] or w['end']-w['start']>30.1:errors.append(case['case_id']+'/'+w['id']+': coverage')
            edge=w['end'];sub=folder/w['id'];s=read(sub/'status.json',{})
            if s.get('status')=='complete':
                completed+=1
                required=('caption_en_raw.txt','av_event_review.json') if english_only else ('caption_zh.txt','caption_bilingual_raw.txt')
                for filename in (*required,'caption_en.txt','visual_global.json','audio_global.json','fusion_audit.json','av_alignment_audit.json'):
                    p=sub/filename
                    if not p.exists() or not p.stat().st_size:errors.append(str(p.relative_to(OUT))+': missing')
            for p in [*sub.glob('C*/**/inventory/attempt*/request.json'),sub/'fusion/request.json']:
                if not p.exists():continue
                request=read(p);attachments=request.get('attachments',[])
                expected=protocol.get('fusion_model','qwen3.8-omni-flash') if 'fusion' in p.parts else protocol.get('visual_observation_model','qwen3.8-omni-flash')
                if request['inference']['model']!=expected:errors.append(str(p.relative_to(OUT))+': wrong model')
                if len(attachments)!=1 or attachments[0].get('kind')!='video' or attachments[0].get('fps')!=10:errors.append(str(p.relative_to(OUT))+': video/fps mismatch')
                if 'fusion' in p.parts:fusion_requests+=1
                else:visual_requests+=1
            for p in sub.rglob('metadata.json'):
                if 'implementation_snapshot' in p.parts:continue
                m=read(p,{})
                if m.get('request_may_have_been_billed'):
                    unmetered.append(str(p.relative_to(OUT)));continue
                if not m.get('api_call_made'):continue
                if m.get('response_id') and m.get('usage'):unique[m['response_id']]={'path':str(p.relative_to(OUT)),'usage':m['usage']}
                elif m.get('status')=='failed':unmetered.append(str(p.relative_to(OUT)))
        if abs(edge-plan['duration'])>.002:errors.append(case['case_id']+': last edge')
        checks.append({'case_id':case['case_id'],'status':state.get('status'),'completed_windows':completed,'expected_windows':len(plan['windows']),'visual_requests':visual_requests,'fusion_requests':fusion_requests,'format_passed':state.get('format_passed'),'alignment_passed':state.get('alignment_passed'),'robustness_review_windows':state.get('robustness_review_windows',[]),'seam_review_required':len(plan['windows'])>1})
        if state.get('status')=='complete':
            rows.append({**case,'source_sha256':plan['source_sha256'],'duration':plan['duration'],'caption_en':(folder/'caption_en.txt').read_text('utf8'),'visual_observations':read(folder/'visual_global.json'),'audio_observations':read(folder/'audio_global.json'),'window_plan':plan,'status':state,'human_verified':False})
            if not english_only:rows[-1]['caption_zh']=(folder/'caption_zh.txt').read_text('utf8')
    pt=ot=vt=cost=0
    for m in unique.values():
        u=m['usage'];a=u.get('prompt_tokens',0);b=u.get('completion_tokens',0);d=u.get('prompt_tokens_details') or {};cached=d.get('cached_tokens',0)
        pt+=a;ot+=b;vt+=d.get('video_tokens',0);cost+=((a-cached)*.8+cached*.1+b*2.7)/1e6
    from runtime.billing import cost_report
    billing=cost_report(OUT);cost=billing['new_api_spend_cny']
    usage={'new_api_responses_with_usage':len(unique),'input_tokens':pt,'video_tokens':vt,'output_tokens':ot,'estimated_cny':cost,
           'token_plan_payg_equivalent_cny':billing['token_plan_payg_equivalent_cny'],
           'token_plan_actual_credits':None,'billing_details':'cost.json','historical_rates_not_invoice':True,'unmetered_failed_metadata':unmetered,'responses':unique}
    write(OUT/'usage_summary.json',usage)
    with (OUT/'captions.jsonl').open('w',encoding='utf8') as f:
        for row in rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    report={'source_count':len(cases),'completed_cases':len(rows),'completed_windows':sum(c.get('completed_windows',0) for c in checks),'expected_windows':sum(c.get('expected_windows',0) for c in checks),'integrity_errors':errors,'integrity_passed':not errors,'all_cases_complete':len(rows)==len(cases),'human_factual_accuracy_verified':False,'cases':checks,'estimated_cny':cost,'model_calls_made_by_verifier':0}
    write(OUT/'validation.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},ensure_ascii=False))
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);a=p.parse_args();main(a.out)
