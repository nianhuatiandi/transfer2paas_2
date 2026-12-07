"""Run the current short-video pipeline over complete longer source videos.

Each window uses the unchanged three-stage model workflow. Window concatenation
does not claim cross-window identity, deduplication or global inference.
"""
import argparse,concurrent.futures,getpass,importlib.util,json,math,os,re,shutil,sys,threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'code/pipeline'))
from runtime.io_utils import read_json,write_json,file_hash
from runtime.media import inspect_source,detect_shots,ffmpeg_path,run_ffmpeg,nearest_index
spec=importlib.util.spec_from_file_location('entry',ROOT/'code/pipeline/8_shotwise_caption.py')
entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)

def window_ranges(info,shots,maximum=28.0):
    duration=info['duration']
    if duration<=30:return [(0.,duration)]
    count=math.ceil(duration/maximum);times=[f['time'] for f in info['source_frames']]
    cuts=[s['start'] for s in shots if 0<s['start']<duration]
    edges=[0.]
    for i in range(1,count):
        target=duration*i/count
        # Bound the chosen cut so all remaining windows can stay below the cap.
        lo=max(edges[-1]+3,duration-(count-i)*maximum);hi=min(edges[-1]+maximum,duration-3*(count-i))
        near=[c for c in cuts if lo<=c<=hi and abs(c-target)<=3]
        chosen=min(near,key=lambda c:abs(c-target)) if near else times[nearest_index(times,max(lo,min(hi,target)))]
        edges.append(chosen)
    edges.append(duration)
    result=list(zip(edges,edges[1:]))
    if any(b<=a or b-a>maximum+.1 for a,b in result):raise ValueError('Invalid full coverage partition')
    return result

def shift_caption(text,offset,prefix):
    def stamp(m):
        value=round((int(m[1])*60+int(m[2])+int(m[3])/1000+offset)*1000)
        return f'{value//60000:02}:{value//1000%60:02}.{value%1000:03}'
    text=re.sub(r'(?<!\d)(\d{1,2}):(\d{2})\.(\d{3})(?!\d)',stamp,text)
    return re.sub(r'\b([VA]\d{4})\b',lambda m:prefix+'_'+m[1],text)

def export_case(out,case,english_only=False):
    folder=out/case['case_id'];plan=read_json(folder/'window_plan.json');windows=plan['windows'];finished=[];failure=[]
    texts={'en':[]} if english_only else {'en':[],'zh':[]}
    visual=[];audio=[];reviews=[];cost=0.;format_ok=True;alignment_ok=True
    for w in windows:
        sub=folder/w['id'];state=read_json(sub/'batch_case_status.json') if (sub/'batch_case_status.json').exists() else {'status':'pending'}
        cost+=read_json(sub/'cost.json').get('new_api_spend_cny',0) if (sub/'cost.json').exists() else 0
        if state.get('status')!='complete':
            failure.append({**w,**state});continue
        status=read_json(sub/'status.json');finished.append(w)
        if status.get('robustness_needs_review'):reviews.append(w['id'])
        format_ok &= bool(status.get('fusion_format_passed'));alignment_ok &= status.get('av_alignment_passed') is True
        for lang in texts:
            text=(sub/f'caption_{lang}.txt').read_text('utf8')
            if len(windows)>1:
                heading=(f'分段 {w["id"]}：原视频 {w["start"]:.3f}–{w["end"]:.3f} 秒' if lang=='zh' else f'Window {w["id"]}: source {w["start"]:.3f}–{w["end"]:.3f} seconds')
                text=heading+'\n\n'+shift_caption(text,w['start'],w['id'])
            texts[lang].append(text)
        for kind,target in [('visual',visual),('audio',audio)]:
            for row in read_json(sub/f'{kind}_global.json')['events']:
                target.append({'id':w['id']+'_'+row['id'],'start':round(w['start']+row['start'],6),
                    'end':round(w['start']+row['end'],6),'window_id':w['id'],'source_event_id':row['id'],
                    'local_observation':row,'nested_timestamps_are_window_local':True})
    for lang,values in texts.items():
        if len(windows)>1:
            note=('长视频按连续片段独立推理；下文时间戳已恢复为原视频时间。片段接缝可能切开动作或语音，跨段事件未自动合并。\n\n' if lang=='zh' else 'Independent contiguous-window inference. Printed timestamps are on the source clock. Events or speech can cross seams; cross-window events are not automatically merged.\n\n')
        else:note=''
        if failure:note+=('【尚未完整生成，缺失分段：'+', '.join(w['id'] for w in failure)+'】\n\n' if lang=='zh' else 'INCOMPLETE WINDOWS: '+', '.join(w['id'] for w in failure)+'\n\n')
        (folder/f'caption_{lang}.txt').write_text(note+'\n\n'.join(values),'utf8')
    for kind,rows in [('visual',visual),('audio',audio)]:write_json(folder/f'{kind}_global.json',{'events':rows,'cross_window_event_merging':False})
    status={'status':'complete' if not failure else 'partial' if finished else 'pending_or_failed',
        'completed_windows':len(finished),'total_windows':len(windows),'pending_or_failed_windows':failure,
        'robustness_review_windows':reviews,'seam_review_required':len(windows)>1,'format_passed':format_ok if finished else False,
        'alignment_passed':alignment_ok if finished else False,'new_api_spend_cny':cost,'factually_verified':False}
    write_json(folder/'dataset_case_status.json',status)
    return {**case,**status,'windows':windows,'zh':'' if english_only else (folder/'caption_zh.txt').read_text('utf8'),'en':(folder/'caption_en.txt').read_text('utf8')}

def report(out,cases,english_only=False):
    records=[]
    for c in cases:
        folder=out/c['case_id']
        if (folder/'window_plan.json').exists():r=export_case(out,c,english_only=english_only)
        else:r={**c,'status':'pending','windows':[],'zh':'正在准备。','en':'Preparing.'}
        r['video_url']=quote(os.path.relpath(c['video'],out).replace('\\','/'),safe='/.:');records.append(r)
    write_json(out/'review_data.json',records)
    summary={'cases':[{k:v for k,v in r.items() if k not in ('zh','en','windows','video_url')} for r in records],
        'complete_count':sum(r['status']=='complete' for r in records),'case_count':len(records),
        'completed_windows':sum(r.get('completed_windows',0) for r in records),
        'total_windows':sum(r.get('total_windows',0) for r in records),
        'new_api_spend_cny':sum(r.get('new_api_spend_cny',0) for r in records),'cost_is_estimate_not_invoice':True}
    write_json(out/'batch_summary.json',summary)
    payload=json.dumps(records,ensure_ascii=False).replace('</','<\\/')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>70 条视频 · 鲁棒管道结果</title><style>body{max-width:1400px;margin:24px auto;padding:0 20px;background:#f3f5f5;color:#19333c;font:16px/1.8 system-ui,"Microsoft YaHei",sans-serif}select{font:inherit;padding:7px;max-width:90vw}video{width:100%;height:400px;background:#15262c}article,aside{background:white;border:1px solid #d9e3e7;padding:20px;margin:18px 0;border-radius:8px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}a{color:#006781}.notice{color:#81500d}h1{font-size:26px}button{font:inherit;padding:5px 12px}</style><h1>70 条视频：Qwen 鲁棒管道</h1><aside><p id="summary"></p><p>Qwen3.8-Omni-Flash；不输入其他模型 caption。视觉、音频分别观察，随后联合输入生成中英结果。小格式错误可修复；未解决内容保留待审标记。</p><p>超过 30 秒的视频分为连续窗口，优先靠近镜头边界。每个窗口都跑完整管道；展示稿恢复到原视频时间，跨窗口语音、动作和人物尚未自动合并。原始窗口结果可逐个查看。</p><a href="../hd70_models_zh_20261203/review.html">已有模型与 FPS 对比</a> · <a href="batch_summary.json">运行汇总</a> · <a href="dataset_experiment.json">本次协议</a></aside><p><select id="case"></select> <select id="lang"><option value="zh">中文</option><option value="en">英文</option></select> <button onclick="location.reload()">刷新进度</button></p><video id="video" controls preload="metadata"></video><article><h2 id="title"></h2><p id="status" class="notice"></p><p id="links"></p><div id="windows"></div><pre id="text"></pre></article><script type="application/json" id="data">PAYLOAD</script><script>const D=JSON.parse(document.getElementById('data').textContent),$=id=>document.getElementById(id);for(const c of D){const o=document.createElement('option');o.value=c.case_id;o.textContent=c.case_id+' · '+c.name+' · '+c.status;$('case').append(o)}$('summary').textContent='完整生成 '+D.filter(c=>c.status==='complete').length+' / '+D.length+' 条（生成完成不代表已验收）。';function link(t,p){const a=document.createElement('a');a.textContent=t;a.href=p;return a}function show(change=true){const c=D.find(c=>c.case_id===$('case').value);if(!c)return;if(change)$('video').src=c.video_url;history.replaceState(null,'','#'+c.case_id);$('title').textContent=c.name;$('text').textContent=c[$('lang').value];$('status').textContent='分段完成 '+(c.completed_windows||0)+' / '+(c.total_windows||0)+(c.robustness_review_windows?.length?'；容错后待审分段：'+c.robustness_review_windows.join(', '):'')+(c.seam_review_required?'；需检查跨段接缝。':'');$('links').replaceChildren(link('中文全文',c.case_id+'/caption_zh.txt'),document.createTextNode(' · '),link('英文全文',c.case_id+'/caption_en.txt'),document.createTextNode(' · '),link('状态与失败详情',c.case_id+'/dataset_case_status.json'));$('windows').replaceChildren();for(const w of c.windows){const p=document.createElement('p');p.append(link(w.id+' · '+w.start.toFixed(3)+'–'+w.end.toFixed(3)+' 秒',c.case_id+'/'+w.id+'/review.html'),document.createTextNode(' · '),link('容错记录',c.case_id+'/'+w.id+'/robustness_audit.json'));$('windows').append(p)}}$('case').onchange=()=>show();$('lang').onchange=()=>show(false);if(D.some(c=>c.case_id===location.hash.slice(1)))$('case').value=location.hash.slice(1);show();</script></html>'''
    page=page.replace('70 条视频',f'{len(cases)} 条视频')
    page=page.replace('视觉、音频分别观察，随后联合输入生成中英结果。',
                      '视觉输入无声原生视频并设置 API fps=10；音频分支独立观察，随后输入带音频原视频生成中英结果。')
    if english_only:
        page=page.replace('生成中英结果','逐条复审音画关联并生成英文稿')
        page=page.replace('<option value="zh">中文</option>','')
        page=page.replace("link('中文全文',c.case_id+'/caption_zh.txt'),document.createTextNode(' · '),",'')
        page=page.replace("c.case_id+'/'+w.id+'/review.html'","c.case_id+'/'+w.id+'/caption_en.txt'")
    temp=out/'review.tmp.html';temp.write_text(page.replace('PAYLOAD',payload),'utf8');temp.replace(out/'review.html')
    return summary

def prepare_case(case,out):
    source=Path(case['video']);folder=out/case['case_id'];folder.mkdir(parents=True,exist_ok=True)
    if (folder/'window_plan.json').exists():
        plan=read_json(folder/'window_plan.json')
        if plan['source_sha256']!=file_hash(source):raise ValueError('Source changed')
        return plan
    info=inspect_source(source)
    shots,_=detect_shots(source,info,{'scene_threshold':.12},ffmpeg_path()) if info['duration']>30 else ([],{})
    ranges=window_ranges(info,shots);windows=[]
    for i,(lo,hi) in enumerate(ranges,1):
        wid=f'W{i:03}';target=source
        if len(ranges)>1:
            target=folder/'inputs'/f'{wid}.mp4';target.parent.mkdir(exist_ok=True)
            run_ffmpeg(ffmpeg_path(),'-v','error','-i',source,'-ss',f'{lo:.9f}','-t',f'{hi-lo:.9f}',
                '-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','fast','-crf','18',
                '-threads','2','-c:a','aac','-b:a','192k','-movflags','+faststart','-y',target)
            measured=inspect_source(target)
            if abs(measured['duration']-(hi-lo))>1/info['nominal_fps']+.003:raise ValueError('Window media duration mismatch')
        windows.append({'id':wid,'start':lo,'end':hi,'video':str(target),'sha256':file_hash(target)})
    plan={'source':str(source),'source_sha256':file_hash(source),'duration':info['duration'],'windows':windows,
        'coverage':'continuous nonoverlapping complete source interval','cross_window_inference':False,
        'seam_review_required':len(windows)>1,'policy':'up-to-28s-balanced-shot-preferred-windows-v1'}
    write_json(folder/'window_plan.json',plan);return plan

def main():
    p=argparse.ArgumentParser();p.add_argument('--manifest',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--case-jobs',type=int,default=4);p.add_argument('--prepare-only',action='store_true');p.add_argument('--report-only',action='store_true');args=p.parse_args()
    args.out=args.out.resolve();args.out.mkdir(parents=True,exist_ok=True)
    cases=read_json(args.manifest)['cases']
    for c in cases:c['video']=str((ROOT/c['video']).resolve())
    if args.report_only:print(json.dumps(report(args.out,cases),ensure_ascii=False));return
    experiment={'manifest_sha256':file_hash(args.manifest),'runner_sha256':file_hash(__file__),
        'implementation_hashes':entry.implementation_hashes(),'prompt_hashes':entry.active_prompt_hashes(),
        'model':'qwen3.8-omni-flash','terminology_mode':'none','visual_granularity':'atomic',
        'visual_input':'native_silent_video','visual_api_fps':10,'visual_image_attachments':0,
        'other_model_captions_supplied':False,'maximum_window_seconds':28,'single_pass_maximum_seconds':30,
        'cross_window_global_model_fusion':False,'case_count':len(cases)}
    if (args.out/'dataset_experiment.json').exists() and read_json(args.out/'dataset_experiment.json')!=experiment:raise ValueError('Dataset experiment changed; use a new output folder')
    write_json(args.out/'dataset_experiment.json',experiment);shutil.copy2(__file__,args.out/'dataset_runner_snapshot.py')
    if not args.prepare_only:os.environ['QWEN_API_KEY']=os.getenv('QWEN_API_KEY') or getpass.getpass('Qwen credential (hidden): ')
    lock=threading.Lock()
    def one(case):
        cid=case['case_id'];print('START '+cid,flush=True)
        try:plan=prepare_case(case,args.out)
        except Exception as exc:
            write_json(args.out/cid/'prepare_failure.json',{'error':str(exc)});print('PREPARE FAILED '+cid+' '+str(exc),flush=True);return
        if args.prepare_only:return
        for w in plan['windows']:
            sub=args.out/cid/w['id'];sub.mkdir(exist_ok=True)
            try:
                prior=read_json(sub/'status.json') if (sub/'status.json').exists() else {}
                if prior.get('status')!='complete':
                    entry.run(SimpleNamespace(video=Path(w['video']),out=sub,minimum=3.,prepare_only=False,reuse_initial_from=None,
                        terminology_mode='none',visual_granularity='atomic',reuse_audio_from=None))
                elif not entry.compatible_experiment(read_json(sub/'experiment.json'),Path(w['video']),'none','atomic'):raise ValueError('Completed window incompatible')
                state={'status':'complete'}
            except Exception as exc:
                key=os.getenv('QWEN_API_KEY','');state={'status':'failed','error':str(exc).replace(key,'[REDACTED]') if key else str(exc)}
            entry.cost_report(sub);write_json(sub/'batch_case_status.json',state)
            print(cid+'/'+w['id']+' '+state['status']+' '+state.get('error','')[:240],flush=True)
            with lock:report(args.out,cases)
        print('FINISHED '+cid,flush=True)
    with concurrent.futures.ThreadPoolExecutor(args.case_jobs) as pool:list(pool.map(one,cases))
    summary=report(args.out,cases);print('COMPLETE '+str(summary['complete_count'])+'/'+str(len(cases)),flush=True)
    if not args.prepare_only and summary['complete_count']!=len(cases):sys.exit(1)
if __name__=='__main__':main()
