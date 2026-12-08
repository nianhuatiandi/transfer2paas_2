"""Offline audit and cost page for the complete Flash video/grouped-review batch."""
import argparse
from html import escape
import json
from pathlib import Path
import sys
import av
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from runtime.io_utils import read_json,write_json,file_hash
from runtime.billing import cost_report
from runtime.grouped_visual_review import validate
from visual_vote import candidates_including_unmatched,support_pairs


def audit(batch):
    errors=[];counts={'cases':0,'windows':0,'visual_observations':0,'issues':0,'review_requests':0,'submitted_frames':0,'submitted_videos':0}
    checked=set();checked_videos=set();case_rows=[];unreported_models=set();alignment_errors=[]
    def check(condition,message):
        if not condition:errors.append(message)
    for case in read_json(batch/'cases.json')['cases']:
        cid=case['case_id'];root=batch/cid
        if not (root/'window_plan.json').exists():errors.append(cid+': no plan');continue
        plan=read_json(root/'window_plan.json');counts['cases']+=1;case_issues=case_requests=0
        check(file_hash(case['video'])==plan['source_sha256'],cid+': changed source')
        for window in plan['windows']:
            out=root/window['id'];prefix=cid+'/'+window['id'];counts['windows']+=1
            status=read_json(out/'status.json') if (out/'status.json').exists() else {}
            check(status.get('status')=='complete',prefix+': incomplete')
            check((out/'fusion_audit.json').exists() and read_json(out/'fusion_audit.json').get('passed'),prefix+': fusion format')
            check((out/'av_alignment_audit.json').exists(),prefix+': missing AV alignment audit')
            if (out/'av_alignment_audit.json').exists() and not read_json(out/'av_alignment_audit.json').get('passed'):
                alignment_errors.append({'window':prefix,'errors':read_json(out/'av_alignment_audit.json').get('errors',[])})
            for group in read_json(out/'experiment.json')['processing_clips']:
                trial_ids=[];trial_prompts=[]
                for trial in (1,2):
                    folder=out/group['id']/'visual_votes'/f'trial_{trial:02}'/'try_01'
                    check((folder/'visual_result.json').exists(),prefix+': missing independent trial')
                    request=read_json(folder/'inventory/attempt1/request.json')
                    meta=read_json(folder/'inventory/attempt1/metadata.json')
                    check(meta.get('status')=='complete' and meta.get('returned_model')=='qwen3.8-flash',prefix+': observation model/status')
                    trial_ids.append(meta.get('response_id'));trial_prompts.append(request['prompt_sha256'])
                    media=request['attachments']
                    check(len(media)==1 and media[0]['kind']=='video' and media[0]['fps']==10,prefix+': native video input')
                    check('token-plan.' in request['inference']['base_url'],prefix+': wrong Flash endpoint')
                    counts['visual_observations']+=1
                check(len(set(trial_ids))==2 and None not in trial_ids,prefix+': observations must be distinct responses')
                check(len(set(trial_prompts))==1,prefix+': observation prompts differ')
            for metadata in out.rglob('metadata.json'):
                if 'implementation_snapshot' in metadata.parts:continue
                relative=metadata.relative_to(out)
                if relative.parts[0] in ('audio_legacy','av_event_review','av_event_review_recovery','fusion'):
                    meta=read_json(metadata)
                    if meta.get('status')=='complete':
                        request_dir=metadata.parent
                        while request_dir!=out and not (request_dir/'request.json').exists():
                            request_dir=request_dir.parent
                        check((request_dir/'request.json').exists() and
                              read_json(request_dir/'request.json')['inference']['model']=='qwen3.8-omni-flash',
                              prefix+': audio/AV/fusion configured provider changed')
                        if meta.get('returned_model'):
                            check(meta['returned_model']=='qwen3.8-omni-flash',prefix+': audio/AV returned provider changed')
                        else:
                            # The existing text-generation adapter does not record response model names.
                            unreported_models.add(meta.get('response_id',str(metadata.relative_to(batch))))
            vote=out/'visual_vote';trials=json.loads((vote/'prompt.txt').read_text('utf8').split('SOURCE OBSERVATIONS:\n',1)[1])
            # A schema retry may be the accepted matching response; the base result is used when present.
            decision_path=vote/'result.json'
            if not decision_path.exists():decision_path=vote/'schema_retry_01/result.json'
            candidates=candidates_including_unmatched(read_json(decision_path),trials)
            expected={}
            for n,row in enumerate(sorted(candidates,key=lambda x:x['start']),1):
                disputes=row['disputes']
                if len({trial for trial,_ in support_pairs(row)})==1:disputes=[{'start':row['start'],'end':row['end']}]
                for i,d in enumerate(disputes,1):expected[f'V{n:04}_{i:02}']=[d['start'],d['end']]
            adjudication=read_json(vote/'adjudication.json');resolutions=adjudication['resolutions']
            check({r['folder'] for r in resolutions}==set(expected),prefix+': missing/extra adjudication')
            counts['issues']+=len(expected);case_issues+=len(expected)
            visual={e['id']:e for e in read_json(out/'visual_global.json')['events']}
            for r in resolutions:
                if r['keep_event']:
                    check(r['event_id'] in visual and r['final_observation'] in visual[r['event_id']]['detail'],prefix+': replacement missing')
                else:check(r['event_id'] not in visual,prefix+': rejected observation retained')
            if expected:
                gp=read_json(vote/'grouped_reviews/plan.json')
                check({r['issue_id'] for r in gp['coverage']}==set(expected),prefix+': grouped coverage mismatch')
                for identifier,(a,b) in expected.items():
                    spans=sorted(r['review_scope'] for r in gp['coverage'] if r['issue_id']==identifier);edge=a
                    for lo,hi in spans:
                        check(abs(lo-edge)<1e-5,prefix+': uncovered target fragment');edge=hi
                    check(abs(edge-b)<1e-5,prefix+': truncated target coverage')
                for w in gp['windows']:
                    stage=vote/'grouped_reviews'/w['id'];request=read_json(stage/'request.json');meta=read_json(stage/'metadata.json')
                    media=request['attachments'];task=read_json(stage/'task.json')
                    check(w['end']-w['start']<=10.000001,prefix+': review window too long')
                    check(meta.get('status')=='complete' and meta.get('returned_model')=='qwen3.8-flash',prefix+': review model/status')
                    if gp.get('input')=='native_silent_video':
                        check(len(media)==1 and media[0]['kind']=='video' and media[0]['fps']==10,prefix+': review video input invalid')
                        v=read_json(stage/'video_manifest.json');path=Path(v['video_path'])
                        check(file_hash(path)==v['video_sha256']==media[0]['sha256'],prefix+': changed review video')
                        check(0<v['video_duration_seconds']<=10.000001 and
                              w['start']-1e-6<=v['evidence_time_bounds'][0]<v['evidence_time_bounds'][1]<=w['end']+1e-6,
                              prefix+': invalid video clock')
                        check(all(task['video_clock'][k]==v[k] for k in task['video_clock']),prefix+': mismatched video clock')
                        with av.open(str(path)) as container:
                            check(len(container.streams.video)==1 and not container.streams.audio,prefix+': review must be silent')
                            stream=container.streams.video[0]
                            check(abs(float(stream.duration*stream.time_base)-v['video_duration_seconds'])<.000002,prefix+': video duration changed')
                        validate(read_json(stage/'result.json'),task)
                        checked_videos.add(path);counts['submitted_videos']+=1
                    else:
                        check(all(f['kind']=='image' and w['start']-1e-6<=f['time']<w['end'] for f in media),prefix+': review frames invalid')
                        validate(read_json(stage/'result.json'),task,media)
                        for frame in media:
                            path=vote/'grouped_reviews/frames'/f'{frame["index"]:06}.jpg'
                            if path not in checked:
                                check(file_hash(path)==frame['sha256'],prefix+': changed input JPEG');checked.add(path)
                        counts['submitted_frames']+=len(media)
                    counts['review_requests']+=1;case_requests+=1
        c=cost_report(root);case_rows.append({'case_id':cid,'name':case['name'],'issues':case_issues,'review_requests':case_requests,
                                            'payg_cny':c['new_api_spend_cny'],'token_plan_equivalent_cny':c['token_plan_payg_equivalent_cny']})
    cost=cost_report(batch)
    counts['review_responses_with_usage']=sum('/grouped_reviews/' in r['stage'] for r in cost['attempts'])
    result={'passed':not errors and not alignment_errors,'integrity_passed':not errors,
            'av_alignment_passed':not alignment_errors,'av_alignment_errors':alignment_errors,
            'counts':counts,'unique_frame_hashes_checked':len(checked),'unique_video_hashes_checked':len(checked_videos),'errors':errors,
            'completed_responses_without_recorded_returned_model':len(unreported_models),
            'unreported_model_note':'Configured request model checked; the existing fusion text adapter omits response model names.',
            'human_factual_accuracy_verified':False,'cost':cost,'cases':case_rows}
    write_json(batch/'flash_grouped_audit.json',result)
    body='<h1>Flash 视频初看 + 10 秒窗口复核</h1><p><a href="site/index.html">返回完整阶段网页</a></p>'
    body+=f'<p>完成 {counts["cases"]} 个视频、{counts["windows"]} 个处理窗口；{counts["visual_observations"]} 次完整视觉观察；{counts["issues"]} 个争议合并成 {counts["review_requests"]} 个复核窗口，含格式重试共 {counts["review_responses_with_usage"]} 次有用量记录的复核调用。</p>'
    body+='<p>视觉 qwen3.8-flash 使用 Token Plan；音频、音画复核、成稿与中文翻译使用原按量接口。</p>'
    body+=f'<p>按量费用估算：¥{cost["new_api_spend_cny"]:.6f}。套餐视觉调用的按量等价参考：¥{cost["token_plan_payg_equivalent_cny"]:.6f}，不是新增现金扣费。实际 Credits 请以平台用量为准。</p>'
    if cost['usage_missing_attempts']:
        body+=f'<p>另有 {len(cost["usage_missing_attempts"])} 次调用没有返回用量，未计入上述估算；原始失败响应已保留，不能按零消耗处理。</p>'
    body+='<table><tr><th>Case</th><th>争议数</th><th>复核请求</th><th>音频/AV 按量估算</th><th>视觉套餐按量等价参考</th></tr>'
    for row in case_rows:
        body+=f'<tr><td>{escape(row["case_id"]+" · "+row["name"])}</td><td>{row["issues"]}</td><td>{row["review_requests"]}</td><td>¥{row["payg_cny"]:.6f}</td><td>¥{row["token_plan_equivalent_cny"]:.6f}</td></tr>'
    body+='</table><p>总按量费用含网页翻译；逐视频行仅含管道费用。按量等价基于返回 tokens 与公开单价，不代表订阅抵扣的实际 Credits。</p>'
    body+=f'<p>输入、覆盖、模型、裁决替换与成稿结构核查：{"通过" if not errors else "有错误"}。此核查不等于事实准确率评测。</p>'
    if alignment_errors:
        body+='<p>音画关联一致性检查未通过：'+escape('、'.join(r['window'] for r in alignment_errors))+'。保留模型原始结果，具体时间关系及引用冲突见各视频联合成稿的检查记录。</p>'
    body+='<p><a href="flash_grouped_audit.json">完整核查</a> · <a href="cost.json">全部用量明细</a></p>'
    (batch/'cost_summary.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>费用与复核统计</title><style>body{max-width:1100px;margin:36px auto;padding:20px;font:16px/1.8 system-ui}table{border-collapse:collapse;width:100%}td,th{padding:10px;border:1px solid #ccc;text-align:left}</style>'+body+'</html>',encoding='utf8')
    print(json.dumps({'passed':result['passed'],'integrity_passed':not errors,'av_alignment_errors':alignment_errors,
                      'counts':counts,'errors':errors,'payg_cny':cost['new_api_spend_cny'],
                      'token_plan_equivalent_cny':cost['token_plan_payg_equivalent_cny']}),flush=True)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--batch',type=Path,required=True);a=p.parse_args()
    if not audit(a.batch.resolve())['passed']:raise SystemExit(1)
