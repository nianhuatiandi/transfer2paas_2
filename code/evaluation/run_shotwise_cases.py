"""Run five cases with automatic terminology and audiovisual captioning."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import getpass
from html import escape
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from urllib.parse import quote

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'code/pipeline'))
from runtime.io_utils import file_hash,read_json,write_json

ENTRY=ROOT/'code/pipeline/8_shotwise_caption.py'
spec=importlib.util.spec_from_file_location('shotwise_entry',ENTRY)
entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)



def ready(case, folder, terminology_mode='domain', visual_granularity='operation'):
    if not (folder/'status.json').exists():return False
    status=read_json(folder/'status.json')
    if status.get('status')!='complete':return False
    prior=read_json(folder/'experiment.json')
    if not entry.compatible_experiment(prior,case['video'],terminology_mode,visual_granularity):
        raise ValueError('Completed case has different source, model inputs or pipeline; use another output folder')
    for name in ['caption_zh.txt','caption_en.txt','cost.json','visual_global.json','audio_global.json','candidate_terms.json',
                 'av_alignment.json','av_alignment_audit.json']:
        if not (folder/name).is_file():raise ValueError('Incomplete saved case: '+name)
    if status.get('candidate_terms_sha256')!=file_hash(folder/'candidate_terms.json'):
        raise ValueError('Candidate terminology changed after caption generation')
    return True


def report(out,cases):
    records=[];billed_total=0.;new_spend=0.
    for case in cases:
        folder=out/case['case_id']
        attempt=read_json(folder/'batch_case_status.json') if (folder/'batch_case_status.json').exists() else {}
        status=read_json(folder/'status.json') if (folder/'status.json').exists() else attempt
        cost=read_json(folder/'cost.json') if (folder/'cost.json').exists() else {}
        exp=read_json(folder/'experiment.json') if (folder/'experiment.json').exists() else {}
        row={**case,'status':status,'batch':attempt,'cost':cost,'duration':exp.get('duration'),
             'shot_count':len(exp.get('shots',[])),'clip_count':len(exp.get('processing_clips',[])),
             'clips':exp.get('processing_clips',[]),'model_stages':exp.get('model_stages',[]),
             'terminology_mode':exp.get('terminology_mode','unknown'),'visual_granularity':exp.get('visual_granularity','unknown')}
        row['video_url']=quote(os.path.relpath(case['video'],out).replace('\\','/'),safe='/.:')
        for language in ['zh','en']:
            source=folder/f'caption_{language}.txt'
            row[language]=source.read_text('utf8') if source.exists() else '此案例尚未完成。'
        terms=read_json(folder/'candidate_terms.json').get('terms',[]) if (folder/'candidate_terms.json').exists() else []
        row['candidate_terms']=terms
        records.append(row)
        billed_total+=cost.get('estimated_total_cny',0)
        if not attempt.get('reused_completed_case',False):new_spend+=cost.get('new_api_spend_cny',0)
    summary={'cases':[{k:r[k] for k in ('case_id','name','duration','shot_count','clip_count','status','batch','terminology_mode','visual_granularity')}
                       | {'cost_cny':r['cost'].get('estimated_total_cny'),'candidate_terms':r['candidate_terms']} for r in records],
             'five_case_equivalent_cny':billed_total,'new_api_spend_cny':new_spend,
             'complete_count':sum(r['status'].get('status')=='complete' for r in records),
             'robustness_needs_review_count':sum(r['status'].get('robustness_needs_review',False) for r in records),
             'case_count':len(cases),
             'cost_is_usage_estimate_not_invoice':True,'model':'qwen3.8-omni-flash',
             'stages_by_case':{r['case_id']:r['model_stages'] for r in records},
             'audio_review_enabled':True,'visual_review_enabled':False}
    write_json(out/'batch_summary.json',summary)
    write_json(out/'review_data.json',records)
    payload=json.dumps(records,ensure_ascii=False).replace('</','<\\/')
    rows=''.join('<tr><td>'+escape(r['name'])+'</td><td>'+f'{r["duration"]:.2f} s'+'</td><td>'+
                 str(r['shot_count'])+' → '+str(r['clip_count'])+'</td><td>'+str(r['status'].get('visual_events','—'))+
                 '</td><td>'+str(r['status'].get('audio_events','—'))+'</td><td>'+f'{r["cost"].get("estimated_total_cny",0):.4f}'+'</td></tr>'
                 for r in records if r['duration'] is not None)
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>五条视频：自动术语与音视频 caption</title><style>
body{font:16px/1.8 system-ui,"Microsoft YaHei",sans-serif;color:#19344b;background:#f3f6fa;max-width:1320px;margin:auto;padding:20px}h1{font-size:26px}h2{font-size:21px}aside,article,.controls{background:white;border:1px solid #d8e2eb;padding:18px;border-radius:8px;margin:15px 0}select{font:inherit;padding:7px;max-width:100%}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}video{width:100%;max-height:480px;background:#111}a{color:#006fa9}table{border-collapse:collapse;width:100%;font-size:15px}td,th{text-align:left;padding:8px;border-bottom:1px solid #dce4ed}.table{overflow-x:auto}.controls{display:flex;gap:18px;align-items:center;flex-wrap:wrap}.notice{color:#705426}details{margin:14px 0}@media(max-width:650px){body{padding:10px}aside,article{padding:12px}h1{font-size:23px}}
</style><h1>五条视频：视觉、音频与联合 caption</h1>
<aside>全部使用 Qwen3.8-Omni-Flash；术语模式和动作粒度记录在各案例 experiment.json 中。视觉按镜头切分，短于 3 秒的片段并入相邻段；每段输入无声视频，API 设置 fps=10，不在本地降帧或缩小分辨率。音频保留旧版 v4 的完整处理分支。最后输入完整带音频视频和两份结果进行整合，API 同样设置 fps=10。服务端实际采样未独立验证。
<p>音频包含整段及重叠片段识别、语音分段、短促声音检测和局部复听，以及背景声处理。视觉没有另加复核。联合阶段在同次响应中先输出音画关系表，再据此生成故事线及中文展示稿。关系表可在单条视频页查看。支持领域词表或关闭术语输入，以及操作级或原子动作级标注。</p>
<p class="notice">结果是模型候选。动作、声音及对应关系尚未人工确认；ID/时间格式检查不等于事实正确。若中文与英文有差异，请以英文原始输出追溯。每条问题见下方阅读记录。</p>
<div class="table"><table><thead><tr><th>视频</th><th>时长</th><th>镜头 → 处理段</th><th>视觉记录</th><th>音频记录</th><th>估算费用/元</th></tr></thead><tbody>ROWS</tbody></table></div>
<p><a href="batch_summary.json">完整汇总与费用</a> · <a href="observations_zh.txt">结果阅读记录</a></p></aside>
<div class="controls"><label>案例 <select id="case"></select></label><label>语言 <select id="language"><option value="zh">中文展示</option><option value="en">英文原文</option></select></label></div>
<video id="video" controls preload="metadata"></video><article><h2 id="title"></h2><p id="links"></p><p id="checks" class="notice"></p><pre id="caption"></pre></article>
<script id="data" type="application/json">PAYLOAD</script><script>
const D=JSON.parse(document.getElementById('data').textContent),$=id=>document.getElementById(id);
for(const c of D){const o=document.createElement('option');o.value=c.case_id;o.textContent=c.name;$('case').appendChild(o)}
function link(label,path){const a=document.createElement('a');a.textContent=label;a.href=path;return a}
function show(changeVideo=true){const c=D.find(x=>x.case_id===$('case').value);if(!c)return;if(changeVideo)$('video').src=c.video_url;
$('title').textContent=c.name+' · '+($('language').value==='zh'?'完整中文结果':'完整英文结果');$('caption').textContent=c[$('language').value];
$('links').replaceChildren(link('中文文本',c.case_id+'/caption_zh.txt'),document.createTextNode(' · '),link('英文原文',c.case_id+'/caption_en.txt'),document.createTextNode(' · '),link('领域参考术语',c.case_id+'/candidate_terms_zh.txt'),document.createTextNode(' · '),link('术语定义与层级',c.case_id+'/candidate_terms.json'),document.createTextNode(' · '),link('视觉分支',c.case_id+'/visual_global.json'),document.createTextNode(' · '),link('音频分支',c.case_id+'/audio_global.json'),document.createTextNode(' · '),link('单条视频页',c.case_id+'/review.html'));
$('checks').textContent=c.status.status==='complete'?(c.status.fusion_format_passed&&c.status.av_alignment_passed===true?'已生成；格式及关系相容性检查通过，事实与翻译仍需人工检查。':c.status.av_alignment_passed===false?'已生成；音画关系检查未通过，请查看该案例的 av_alignment_audit.json。':c.status.fusion_format_passed?'已生成；格式检查通过，本次记录未包含新版关系检查。':'已生成；格式检查发现缺项，请查看该案例的 fusion_audit.json。'):'未完成：'+(c.batch.error||c.status.error||'正在生成');}
$('case').onchange=()=>{history.replaceState(null,'','#'+$('case').value);show()};$('language').onchange=()=>show(false);
if(D.some(c=>c.case_id===location.hash.slice(1)))$('case').value=location.hash.slice(1);show();
</script></html>'''
    page=page.replace('五条视频',str(len(cases))+' 条视频')
    page=page.replace("o.textContent=c.name;","o.textContent=c.case_id+' · '+c.name;")
    page=page.replace("$('case').onchange=", "const priorShow=show;show=function(changeVideo=true){priorShow(changeVideo);const c=D.find(x=>x.case_id===$('case').value);if(c.status.robustness_needs_review){$('checks').append(document.createTextNode(' 本条有容错后保留的待审内容。 '),link('容错记录',c.case_id+'/robustness_audit.json'));}};\n$('case').onchange=")
    (out/'review.html').write_text(page.replace('ROWS',rows).replace('PAYLOAD',payload),encoding='utf8')
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,default=ROOT/'code/config/test_cases.json')
    parser.add_argument('--out',type=Path,default=ROOT/'output/test/shotwise_restored_audio_batch')
    parser.add_argument('--case-jobs',type=int,default=2)
    parser.add_argument('--terminology-mode',choices=('domain','none'),default='domain')
    parser.add_argument('--visual-granularity',choices=('operation','atomic'),default='operation')
    parser.add_argument('--reuse-observations-from',type=Path,
                        help='Previous batch root: reuse exact matching visual/audio requests per case; regenerate fusion')
    parser.add_argument('--report-only',action='store_true')
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    cases=[{k:c[k] for k in ('case_id','name','video')} for c in read_json(args.manifest)['cases']]
    for case in cases:
        source=Path(case['video'])
        case['video']=str(source.resolve() if source.is_absolute() else (ROOT/source).resolve())
    if args.report_only:print(json.dumps(report(args.out,cases),ensure_ascii=False));return
    pending=[case for case in cases if not ready(case,args.out/case['case_id'],args.terminology_mode,args.visual_granularity)]
    if pending:os.environ['QWEN_API_KEY']=os.getenv('QWEN_API_KEY') or getpass.getpass('Qwen credential (hidden): ')
    experiment={'source_manifest':str(args.manifest),'pipeline_sha256':file_hash(ENTRY),'cases':cases,
                'model':'qwen3.8-omni-flash','minimum_seconds':3.0,'audio_review_enabled':True,'visual_review_enabled':False,
                'terminology_mode':args.terminology_mode,'visual_granularity':args.visual_granularity,
                'reuse_observations_from':str(args.reuse_observations_from.resolve()) if args.reuse_observations_from else None,
                'batch_script_sha256':file_hash(Path(__file__))}
    write_json(args.out/'batch_experiment.json',experiment)
    shutil.copy2(__file__,args.out/'batch_runner_snapshot.py')
    def one(case):
        cid=case['case_id'];folder=args.out/cid;folder.mkdir(exist_ok=True)
        print('START '+cid,flush=True)
        try:
            reused=ready(case,folder,args.terminology_mode,args.visual_granularity)
            if not reused:
                prior=args.reuse_observations_from/cid if args.reuse_observations_from else None
                entry.run(SimpleNamespace(video=Path(case['video']),out=folder,minimum=3.0,
                          prepare_only=False,reuse_initial_from=prior,terminology_mode=args.terminology_mode,
                          visual_granularity=args.visual_granularity,reuse_audio_from=[prior] if prior else None))
                entry.cost_report(folder)
            page=folder/'review.html'
            if page.exists():
                text=page.read_text('utf8').replace('<h1>视频：分镜头标注后整合</h1>',
                                                   '<h1>'+escape(case['name'])+'：分镜头标注后整合</h1>')
                page.write_text(text,encoding='utf8')
            before=read_json(folder/'batch_case_status.json') if (folder/'batch_case_status.json').exists() else {}
            status={'case_id':cid,'status':'complete',
                    'reused_completed_case':before.get('reused_completed_case',reused) if before.get('status')=='complete' else reused,
                    'checkpoint_reused_this_invocation':reused}
        except Exception as exc:
            entry.cost_report(folder)
            message=str(exc);key=os.getenv('QWEN_API_KEY')
            status={'case_id':cid,'status':'failed','error':message.replace(key,'[REDACTED]') if key else message}
        write_json(folder/'batch_case_status.json',status);print(json.dumps(status,ensure_ascii=False),flush=True)
        return status
    with ThreadPoolExecutor(args.case_jobs) as pool:
        futures=[pool.submit(one,c) for c in cases]
        results=[f.result() for f in as_completed(futures)]
    write_json(args.out/'batch_status.json',results)
    summary=report(args.out,cases)
    print('COMPLETE '+str(summary['complete_count'])+'/'+str(len(cases)),flush=True)
    if summary['complete_count']!=len(cases):sys.exit(1)


if __name__=='__main__':main()
