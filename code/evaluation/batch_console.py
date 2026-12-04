"""Local progress/ETA and interrupted-checkpoint bookkeeping. No model calls."""
from pathlib import Path
from datetime import datetime
import json
import math
import shutil
import threading
import time

def read(path,default=None):
    try:return json.loads(path.read_text('utf-8-sig'))
    except (OSError,ValueError):return default

def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8');tmp.replace(path)

def duration(seconds):
    seconds=max(0,int(seconds));return f'{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}'

def snapshot(out,cases,durations):
    result={'complete_cases':0,'complete_windows':0,'total_windows':0,'failed_windows':0,'active_cases':0,'completed_seconds':0.,'total_seconds':sum(durations[c['case_id']] for c in cases),'estimated_window_count':False}
    for c in cases:
        cid=c['case_id'];folder=out/cid;plan=read(folder/'window_plan.json')
        if not plan:
            result['total_windows']+=1 if durations[cid]<=30 else math.ceil(durations[cid]/28)
            result['estimated_window_count']=True;continue
        result['total_windows']+=len(plan['windows']);done=0;active=False
        for w in plan['windows']:
            sub=folder/w['id'];state=read(sub/'batch_case_status.json',{})
            if read(sub/'status.json',{}).get('status')=='complete':
                done+=1;result['complete_windows']+=1;result['completed_seconds']+=w['end']-w['start']
            elif state.get('status')=='failed':result['failed_windows']+=1
            elif state.get('status')=='running':active=True
        result['complete_cases']+=done==len(plan['windows'])
        result['active_cases']+=active
    return result

def calculate_eta(state,baseline,elapsed):
    remaining=max(0,state['total_seconds']-state['completed_seconds'])
    if remaining<.05:return 0.
    gained=state['completed_seconds']-baseline['completed_seconds']
    if state['complete_windows']-baseline['complete_windows']<2 or elapsed<20 or gained<=0:return None
    return remaining*elapsed/gained

class Monitor:
    def __init__(self,out,cases,durations,console,network,interval=15):
        self.out=out;self.cases=cases;self.durations=durations;self.console=console;self.network=network
        self.interval=interval;self.stop=threading.Event();self.started=time.monotonic()
        self.baseline=snapshot(out,cases,durations);self.thread=None
    def show(self,final=False):
        state=snapshot(self.out,self.cases,self.durations);elapsed=time.monotonic()-self.started
        eta=calculate_eta(state,self.baseline,elapsed);net=self.network()
        remaining='采样中（完成2个新窗口后估算）' if eta is None else duration(eta)
        if final and state['complete_cases']<len(self.cases):remaining='已停止；未完成项可续跑'
        message=(f"[进度] 视频 {state['complete_cases']}/{len(self.cases)} | 窗口 {state['complete_windows']}/{state['total_windows']}"
                 f" | 处理中 {state['active_cases']} | API {net['active']}/{net['limit']}"
                 f" | 已用 {duration(elapsed)} | 剩余约 {remaining} | 失败窗口 {state['failed_windows']}")
        print(message,file=self.console,flush=True)
        write(self.out/'progress_live.json',{**state,'elapsed_seconds_this_run':elapsed,'estimated_remaining_seconds':eta,
            'eta_basis':'Current-session throughput of completed source seconds, after two new complete windows. Variable audio work, retries and partially cached windows can skew the estimate.',
            'network':net,'updated_at':datetime.now().astimezone().isoformat(),'final':final})
    def start(self):
        self.show()
        def loop():
            while not self.stop.wait(self.interval):
                try:self.show()
                except Exception as exc:print('[进度显示] '+type(exc).__name__,file=self.console,flush=True)
        self.thread=threading.Thread(target=loop,daemon=True);self.thread.start()
    def finish(self):
        self.stop.set()
        if self.thread:self.thread.join()
        self.show(final=True)

def recover_interrupted(out):
    """Caller must hold the exclusive batch lock and confirm no old worker lives.

    Preserve incomplete responses in a per-window archive, then retry the same
    request; no unfinished model answer is accepted as a caption.
    """
    out=out.resolve();stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');audit=[]
    stages={lock.parent for lock in out.glob('*/W*/**/RUNNING.lock') if 'interrupted' not in lock.relative_to(out).parts}
    for p in out.glob('*/W*/**/metadata.json'):
        if 'interrupted' not in p.relative_to(out).parts and read(p,{}).get('error')=='Batch checkpoint stop requested':stages.add(p.parent)
    for stage in sorted(stages):
        lock=stage/'RUNNING.lock';rel=stage.relative_to(out);window=out/rel.parts[0]/rel.parts[1]
        meta=read(stage/'metadata.json',{})
        if meta.get('status')=='complete':
            target=window/'interrupted'/stamp/'released_locks'/Path(*rel.parts[2:])/'RUNNING.lock'
            target.parent.mkdir(parents=True,exist_ok=True)
            assert lock.resolve().is_relative_to(out) and target.resolve().is_relative_to(out)
            shutil.move(str(lock),str(target));audit.append({'stage':str(rel),'operation':'archive_stale_lock_only'});continue
        if not meta:
            req=read(stage/'request.json',{})
            write(stage/'metadata.json',{'status':'interrupted','signature':req.get('signature'),'api_call_made':None,
                'request_may_have_been_billed':True,'error':'Worker stopped before final metadata; dispatch/completion/usage unknown. Incomplete response is not accepted.'})
        target=window/'interrupted'/stamp/Path(*rel.parts[2:]);target.parent.mkdir(parents=True,exist_ok=True)
        assert stage.resolve().is_relative_to(out) and target.resolve().is_relative_to(out)
        shutil.move(str(stage),str(target));audit.append({'stage':str(rel),'operation':'archive_incomplete_attempt','archive':str(target.relative_to(out))})
    for partial in out.glob('*/W*/fusion/attempts/*/response.partial.txt'):
        stage=partial.parent
        if not (stage/'metadata.json').exists():
            write(stage/'metadata.json',{'status':'interrupted','api_call_made':None,'request_may_have_been_billed':True,
                'error':'Streaming fusion interrupted before completion/usage; raw partial preserved, not used.'})
            audit.append({'stage':str(stage.relative_to(out)),'operation':'retain_interrupted_fusion_attempt'})
    for p in out.glob('*/W*/batch_case_status.json'):
        state=read(p,{})
        if state.get('status')=='running':
            done=read(p.parent/'status.json',{}).get('status')=='complete'
            write(p,{'status':'complete' if done else 'interrupted','previous_state':state,'reason':'Previous batch process exited; ready for exact-checkpoint resume.'})
    if audit:write(out/'handoff_recovery'/f'{stamp}.json',audit)
    return audit
