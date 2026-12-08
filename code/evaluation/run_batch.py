"""Frozen native-10-FPS three-stage HD70 run. No GT or other model captions.

Resumes exact checkpoints; a failed visual response gets at most one identical
request retry in a separate folder. Audio retains the historical retry logic.
"""
import argparse
import contextlib
import concurrent.futures
from datetime import datetime
import getpass
import importlib.util
import json
import os
import re
import math
import signal
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2]
OUT=None
REUSE_OBSERVATIONS=None
REVIEW_PROFILE={}
sys.path.insert(0,str(ROOT/'code/pipeline'))
spec=importlib.util.spec_from_file_location('frozen_dataset',ROOT/'code/evaluation/run_dataset.py')
dataset=importlib.util.module_from_spec(spec);spec.loader.exec_module(dataset)
entry=dataset.entry
from runtime import api,annotations,robustness
from runtime.io_utils import read_json,write_json,file_hash
from runtime.execution import run_lock
from batch_console import Monitor,recover_interrupted

STOP=threading.Event()
REPORT_LOCK=threading.Lock()
ORIGINAL_SINGLE=entry.single_json
ORIGINAL_NORMALIZE=entry.normalize_stage_format
ORIGINAL_POST=api.requests.post
NETWORK=threading.BoundedSemaphore(6)
NETWORK_LOCK=threading.Lock()
NETWORK_STATS={'active':0,'limit':6,'started':0}

def clean(exc):
    value=str(exc)
    for name in ('QWEN_API_KEY', 'QWEN_FLASH_API_KEY', 'OPENAI_API_KEY'):
        key=os.getenv(name,'')
        if key:value=value.replace(key,'[REDACTED]')
    return value

def normalize(value,stage,length):
    obj,audit=ORIGINAL_NORMALIZE(value,stage,length)
    if stage=='inventory':
        for row in obj.get('events',[]):
            if row.get('kind')=='locomotion':
                row['source_kind']='locomotion';row['kind']='motion'
                audit.append({'type':'exact_kind_alias','id':row.get('id'),'from':'locomotion','to':'motion','description_changed':False})
    return obj,audit

def guarded_post(*args,**kwargs):
    if STOP.is_set():raise RuntimeError('Batch checkpoint stop requested')
    NETWORK.acquire()
    if STOP.is_set():NETWORK.release();raise RuntimeError('Batch checkpoint stop requested')
    with NETWORK_LOCK:NETWORK_STATS['active']+=1;NETWORK_STATS['started']+=1
    try:response=ORIGINAL_POST(*args,**kwargs)
    except Exception:
        with NETWORK_LOCK:NETWORK_STATS['active']-=1
        NETWORK.release();raise
    close=response.close;released=False
    def release():
        nonlocal released
        try:return close()
        finally:
            if not released:
                released=True
                with NETWORK_LOCK:NETWORK_STATS['active']-=1
                NETWORK.release()
    response.close=release
    return response

def single_with_one_retry(folder,stage,*args,**kwargs):
    first=Path(folder)/stage/'attempt1/metadata.json'
    retry=Path(folder)/'batch_retry_once'
    retry_meta=retry/stage/'attempt1/metadata.json'
    if retry_meta.exists():
        return ORIGINAL_SINGLE(retry,stage,*args,**kwargs)
    try:return ORIGINAL_SINGLE(folder,stage,*args,**kwargs)
    except Exception as exc:
        if robustness.fatal_request_error(exc):STOP.set();raise
        if robustness.provider_rejection(exc):raise
        if not first.exists():raise
        meta=read_json(first)
        if not meta.get('api_call_made'):raise
        retry.mkdir(parents=True,exist_ok=True)
        write_json(retry/'retry_policy.json',{'original_error':clean(exc),'same_prompt_and_media':True,'max_additional_calls':1,'first_metadata':str(first),'factual_correction':False})
        print('VISUAL IDENTICAL RETRY '+str(folder.relative_to(OUT)),flush=True)
        return ORIGINAL_SINGLE(retry,stage,*args,**kwargs)


def single_with_visual_response_recovery(folder,stage,*args,**kwargs):
    retry = Path(folder) / 'batch_retry_once' / stage / 'attempt1' / 'metadata.json'
    if retry.exists() and 'Aborted degenerate response' in read_json(retry).get('error',''):
        recovery = Path(folder) / 'batch_retry_concise'
        prompt, *rest = args
        prompt += ('\nUse short, concrete sentences for each field. Keep every individual free-text field under '
                   '350 characters. Describe each distinct visible occurrence once. Close the JSON object '
                   'as soon as the observations are complete.')
        write_json(recovery / 'retry_policy.json', {'reason':'repeated degenerate JSON string',
                   'same_source_video_and_model':True, 'description_length_instruction_added':True})
        return ORIGINAL_SINGLE(recovery,stage,prompt,*rest,**kwargs)
    return single_with_one_retry(folder,stage,*args,**kwargs)


def refresh(cases, review_av_english=False):
    with REPORT_LOCK:
        summary=dataset.report(OUT,cases,english_only=review_av_english)
        p=OUT/'review.html'
        title='Qwen 10 FPS 音画复审管道' if review_av_english else 'Qwen 10 FPS 三阶段管道'
        text=p.read_text('utf8').replace('Qwen 鲁棒管道',title)
        text=text.replace('视觉、音频分别观察，随后联合输入生成中英结果。','视觉输入无声原生视频，API fps=10；独立音频分支之后，带原声视频以10 FPS联合成稿。不增加后续视觉复核或放大。')
        text=re.sub(r'<a href="\.\./hd70_models_zh_20261203/review.html">.*?</a> · ', '', text)
        p.write_text(text,'utf8')
        write_json(OUT/'live_status.json',{'updated_epoch':time.time(),'pid':os.getpid(),'halted':STOP.is_set(),'complete_cases':summary['complete_count'],'total_cases':len(cases),'completed_windows':summary['completed_windows'],'total_known_windows':summary['total_windows'],'new_recorded_cost_cny':summary['new_api_spend_cny']})
        return summary

def one(case,cases,prepare_only,review_av_english=False,visual_vote_review=False):
    cid=case['case_id'];folder=OUT/cid
    if STOP.is_set():return
    print('START '+cid,flush=True)
    try:
        plan=dataset.prepare_case(case,OUT)
        if REUSE_OBSERVATIONS:
            from reuse_observations import seed
            seed(REUSE_OBSERVATIONS, folder, plan)
    except Exception as exc:
        folder.mkdir(exist_ok=True);write_json(folder/'prepare_failure.json',{'error':clean(exc)})
        print('PREPARE FAILED '+cid+' '+clean(exc)[:200],flush=True);return
    refresh(cases,review_av_english)
    if prepare_only:return
    for w in plan['windows']:
        if STOP.is_set():break
        sub=folder/w['id'];sub.mkdir(exist_ok=True)
        prior=read_json(sub/'status.json') if (sub/'status.json').exists() else {}
        try:
            if prior.get('status')=='complete':
                if not entry.compatible_experiment(read_json(sub/'experiment.json'),Path(w['video']),'none','atomic',review_av_english,visual_vote_review):raise ValueError('Completed window incompatible')
            else:
                write_json(sub/'batch_case_status.json',{'status':'running','pid':os.getpid(),'started_epoch':time.time()})
                entry.run(SimpleNamespace(video=Path(w['video']),out=sub,minimum=3.,prepare_only=False,reuse_initial_from=None,terminology_mode='none',visual_granularity='atomic',reuse_audio_from=None,review_av_english=review_av_english,visual_vote_review=visual_vote_review))
            state={'status':'complete'}
        except Exception as exc:
            state={'status':'failed','error':clean(exc),'provider_rejection':robustness.provider_rejection(exc),'fatal':robustness.fatal_request_error(exc)}
            if state['fatal']:STOP.set()
        entry.cost_report(sub);write_json(sub/'batch_case_status.json',state)
        print(cid+'/'+w['id']+' '+state['status']+' '+state.get('error','')[:220],flush=True)
        refresh(cases,review_av_english)
    print('FINISHED '+cid,flush=True)

def main():
    global NETWORK, OUT, REUSE_OBSERVATIONS
    p=argparse.ArgumentParser(description='HD70: resume the frozen Qwen native 10 FPS three-stage pipeline with live progress and ETA.')
    p.add_argument('--manifest',type=Path,default=ROOT/'code/config/hd70.json')
    p.add_argument('--out',type=Path,default=ROOT/'output/test/hd70_native10')
    p.add_argument('--video-root',type=Path,default=ROOT,help='Base directory for relative video paths')
    p.add_argument('--jobs',type=int,default=8,help='Concurrent videos (default: 8)')
    p.add_argument('--api-concurrency',type=int,default=12,help='Maximum simultaneous HTTP requests (default: 12)')
    p.add_argument('--progress-every',type=int,default=15,help='Seconds between progress/ETA lines')
    p.add_argument('--verbose',action='store_true',help='Show all stage logs in the terminal')
    p.add_argument('--prepare-only',action='store_true');p.add_argument('--report-only',action='store_true')
    p.add_argument('--check-only',action='store_true',help='Validate resume compatibility and print progress without API calls')
    p.add_argument('--reuse-observations-from',type=Path,help='Reuse exact two-pass observations, whole audio and text matching, then rerun reviews/fusion')
    p.add_argument('--review-av-english',action='store_true',help='Review each audio event before English-only fusion')
    p.add_argument('--visual-vote-review',action='store_true',help='Run two visual passes and review unmatched actions and disputes individually')
    p.add_argument('--cases',nargs='*');a=p.parse_args()
    if min(a.jobs,a.api_concurrency,a.progress_every)<1:p.error('jobs, api-concurrency and progress-every must be positive')
    NETWORK=threading.BoundedSemaphore(a.api_concurrency);NETWORK_STATS['limit']=a.api_concurrency
    OUT=a.out.resolve();OUT.mkdir(parents=True,exist_ok=True)
    REUSE_OBSERVATIONS=a.reuse_observations_from.resolve() if a.reuse_observations_from else None
    if REUSE_OBSERVATIONS == OUT:p.error('Reuse source must differ from output directory')
    control=OUT/'batch_control';control.mkdir(exist_ok=True)
    with run_lock(control):run_locked(a)

def run_locked(a):
    manifest=read_json(a.manifest.resolve())
    raw=manifest.get('cases')
    if not isinstance(raw,list) or not raw:raise ValueError('Manifest requires a nonempty cases list')
    cases=[];durations={};ids=set()
    for item in raw:
        c=dict(item);cid=c.get('case_id','')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',cid) or cid in ids:
            raise ValueError('Case IDs must be unique safe directory names')
        ids.add(cid);video=Path(c['video'])
        if not video.is_absolute():video=a.video_root.resolve()/video
        video=video.resolve()
        if not video.is_file():raise FileNotFoundError('Missing input video: '+str(video))
        c['video']=str(video);c.setdefault('name',cid)
        if c.get('source_sha256') and file_hash(video)!=c['source_sha256']:
            raise ValueError('Source video hash mismatch: '+cid)
        measured=c.get('duration_seconds')
        if measured is None:measured=entry.inspect_source(video)['duration']
        if isinstance(measured,bool) or not isinstance(measured,(int,float)) or not math.isfinite(measured) or measured<=0:
            raise ValueError('duration_seconds must be a positive finite number: '+cid)
        durations[cid]=float(measured);cases.append(c)
    selected=[c for c in cases if not a.cases or c['case_id'] in a.cases]
    if a.cases and len(selected)!=len(set(a.cases)):raise ValueError('Unknown requested case ID')
    cases_path=OUT/'cases.json';value={'cases':cases}
    if cases_path.exists() and read_json(cases_path)!=value:raise ValueError('Input manifest changed; use a new output directory')
    if not cases_path.exists():write_json(cases_path,value)
    console=sys.stdout
    if a.report_only:print(json.dumps(refresh(cases,a.review_av_english),ensure_ascii=False));return
    entry.normalize_stage_format=normalize;entry.single_json=single_with_one_retry;api.requests.post=guarded_post
    protocol={'source_manifest_sha256':file_hash(OUT/'cases.json'),'runner_sha256':file_hash(__file__),'model':'qwen3.8-omni-flash','terminology_mode':'none','visual_granularity':'atomic','model_stages':['shotwise_native_silent_visual','historical_independent_audio','native_av_fusion'],'visual_api_fps':10,'fusion_api_fps':10,'visual_review_enabled':False,'zoom_enabled':False,'default_pixel_budget':True,'prompt_hashes':entry.active_prompt_hashes(),'implementation_hashes':entry.implementation_hashes(),'batch_parser_alias':'locomotion -> motion, original retained, no prose/time edits','visual_retry':'one identical retry; no content-inspection or fatal-account retry','audio_retry':'unchanged historical per-stage rules','maximum_active_http_requests':a.api_concurrency,'source_data_supplied_to_model':'video/audio only; no GT, other model caption, or category answer supplied','window_policy':'unchanged up-to-28s-balanced-shot-preferred-windows-v1','cross_window_global_model_fusion':False,'case_count':len(cases)}
    if a.review_av_english:
        from av_review_resume import review_with_coverage_recovery
        entry.review_events = review_with_coverage_recovery
        entry.single_json = single_with_visual_response_recovery
        protocol['model_stages'].insert(-1,'per_audio_event_av_review')
        protocol.update(caption_language='en',prompt_hashes=entry.active_prompt_hashes(True),
                        implementation_hashes=entry.implementation_hashes(True))
    if a.visual_vote_review:
        entry.single_json = ORIGINAL_SINGLE
        protocol['model_stages'][0] = 'two_visual_observations_and_review'
        protocol.update(visual_vote_review=True, prompt_hashes=entry.active_prompt_hashes(a.review_av_english, True),
                        implementation_hashes=entry.implementation_hashes(a.review_av_english, True))
    protocol.update(REVIEW_PROFILE)
    protocol['observation_reuse_source'] = str(REUSE_OBSERVATIONS) if REUSE_OBSERVATIONS else None
    prior=OUT/'dataset_experiment.json'
    # Scheduling/logging changes do not invalidate model checkpoints. Model,
    # media/prompt policy, parser policy and frozen core hashes remain strict.
    scheduling={'runner_sha256','maximum_active_http_requests'}
    core=lambda x:{k:v for k,v in x.items() if k not in scheduling}
    if prior.exists() and core(read_json(prior))!=core(protocol):raise ValueError('Model protocol changed; use a new output folder')
    if not prior.exists():write_json(prior,protocol)
    recovered=recover_interrupted(OUT)
    if recovered:print(f'已归档 {len(recovered)} 个中断记录；完整阶段保留复用。',file=console,flush=True)
    monitor=Monitor(OUT,selected,durations,console,lambda:dict(NETWORK_STATS),a.progress_every)
    if a.check_only:
        refresh(cases,a.review_av_english);monitor.show();print('检查通过；没有调用模型。',file=console,flush=True);return
    if not a.prepare_only:
        os.environ['QWEN_API_KEY']=os.getenv('QWEN_API_KEY') or getpass.getpass('Qwen credential (hidden): ')
        if not os.environ['QWEN_API_KEY'].strip():raise ValueError('Empty API credential')
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S');runfolder=OUT/'execution_runs'/stamp;runfolder.mkdir(parents=True,exist_ok=True)
    write_json(runfolder/'run.json',{'pid':os.getpid(),'started_epoch':time.time(),'runner_sha256':file_hash(__file__),
        'console_helper_sha256':file_hash(Path(__file__).with_name('batch_console.py')),'jobs':a.jobs,'api_concurrency':a.api_concurrency,
        'progress_every':a.progress_every,'selected_cases':[c['case_id'] for c in selected],'model_protocol_unchanged':True})
    def interrupt(signum,frame):
        STOP.set();print('\n已请求停止新任务，等待正在返回的请求保存。之后可用原命令继续。',file=console,flush=True)
    signal.signal(signal.SIGINT,interrupt)
    print(f'开始/续跑：{len(selected)} 条，视频并发 {a.jobs}，API 并发上限 {a.api_concurrency}。',file=console,flush=True)
    print('阶段日志：'+str(runfolder/'stages.log'),file=console,flush=True)
    refresh(cases,a.review_av_english);monitor.start()
    try:
        with (runfolder/'stages.log').open('a',encoding='utf8',buffering=1) as log:
            with contextlib.nullcontext() if a.verbose else contextlib.redirect_stdout(log):
                with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
                    futures={pool.submit(one,c,cases,a.prepare_only,a.review_av_english,a.visual_vote_review):c['case_id'] for c in selected}
                    for f in concurrent.futures.as_completed(futures):
                        try:f.result()
                        except Exception as exc:
                            print('WORKER ERROR '+futures[f]+' '+clean(exc)[:300],flush=True)
                            print('[任务异常] '+futures[f]+' '+clean(exc)[:160],file=console,flush=True)
                            if robustness.fatal_request_error(exc):STOP.set()
        summary=refresh(cases,a.review_av_english)
        write_json(OUT/'execution_end.json',{'ended_epoch':time.time(),'complete_cases':summary['complete_count'],'case_count':len(cases),'halted':STOP.is_set(),'prepare_only':a.prepare_only})
        if not a.prepare_only:
            import batch_export
            with (runfolder/'finalize.log').open('w',encoding='utf8') as final_log:
                with contextlib.redirect_stdout(final_log):batch_export.main(OUT)
    finally:monitor.finish()
    print('完成 '+str(summary['complete_count'])+'/'+str(len(cases))+'；网页：'+str(OUT/'review.html'),file=console,flush=True)
    if not a.prepare_only and any(not (OUT/c['case_id']/'dataset_case_status.json').exists() or read_json(OUT/c['case_id']/'dataset_case_status.json').get('status')!='complete' for c in selected):sys.exit(1)
if __name__=='__main__':main()
