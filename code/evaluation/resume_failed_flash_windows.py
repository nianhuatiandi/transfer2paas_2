"""Resume explicit, inactive failed windows while another batch handles other cases.

Keeps the frozen request policy and writes only selected window directories. Shared
batch reports are rebuilt after both runners finish. One additional HTTP request
at a time is permitted; existing successful checkpoints are reused exactly.
"""
import argparse
import contextlib
import getpass
import os
from pathlib import Path
import shutil
import threading
import time
from types import SimpleNamespace
import run_final_pipeline as final
import run_batch as batch
from av_review_resume import review_with_coverage_recovery
from runtime import api
from runtime.io_utils import read_json,write_json,file_hash
from recover_grouped_frame_times import normalize


def preserve_incomplete_transports(out):
    """Retain paid partial replies before the existing exact-input transport retry."""
    for metadata in list(out.rglob('metadata.json')):
        if any(part.startswith('transport_failure_') for part in metadata.parts):continue
        meta=read_json(metadata)
        if (meta.get('status')!='failed' or meta.get('finish_reason')=='stop' or
                'Read timed out' not in meta.get('error','') or not meta.get('api_call_made')):continue
        folder=metadata.parent
        archived=[read_json(p).get('response_id') for p in folder.glob('transport_failure_*/metadata.json')]
        if meta.get('response_id') in archived:continue
        dest=folder/f'transport_failure_{len(archived)+1:02}';dest.mkdir()
        for name in ('metadata.json','request.json','prompt.txt','response.partial.txt'):
            if (folder/name).is_file():shutil.copy2(folder/name,dest/name)
        write_json(dest/'retry_reason.json',{'reason':'Incomplete HTTP 200 stream; identical input will be retried',
                   'original_response_preserved':True,'usage_unknown':not bool(meta.get('usage'))})


def install_frame_reference_normalization():
    """Same offline format recovery for newly returned replies; model policy unchanged."""
    from runtime import grouped_visual_review
    execute=grouped_visual_review.execute
    def normalized_execute(folder,descriptor,prompt,media,provider,get_key,validator):
        if any(item['kind']!='image' for item in media):
            return execute(folder,descriptor,prompt,media,provider,get_key,validator)
        def check(value):
            result,changes=normalize(value,media)
            validator(result)
            if changes:
                write_json(folder/'evidence_time_normalization.json',{'changes':changes,
                    'maximum_tolerance_seconds':.025,'unambiguous_nearest_supplied_frame_only':True,
                    'raw_response_preserved':True,'event_boundaries_and_descriptions_changed':False,'model_calls':0})
                value.clear();value.update(result)
        return execute(folder,descriptor,prompt,media,provider,get_key,check)
    grouped_visual_review.execute=normalized_execute


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--batch',type=Path,required=True)
    p.add_argument('--cases',nargs='+',required=True)
    p.add_argument('--windows',nargs='+',help='Only these explicit inactive windows; other windows may still be active')
    p.add_argument('--check-only',action='store_true');a=p.parse_args()
    root=a.batch.resolve();final.run_whole_audio_batch.configure_audio();final.visual_response_recovery.configure()
    final.configure_reviewer(False,True);batch.OUT=root
    batch.entry.normalize_stage_format=batch.normalize;batch.entry.single_json=batch.ORIGINAL_SINGLE
    batch.entry.review_events=review_with_coverage_recovery
    protocol=read_json(root/'dataset_experiment.json')
    if batch.entry.implementation_hashes(True,True)!=protocol['implementation_hashes']:
        raise ValueError('Frozen implementation changed; do not resume these windows')
    if batch.entry.active_prompt_hashes(True,True)!=protocol['prompt_hashes']:
        raise ValueError('Frozen prompts changed')
    selected=[]
    for cid in a.cases:
        for window in read_json(root/cid/'window_plan.json')['windows']:
            if a.windows and window['id'] not in a.windows:continue
            out=root/cid/window['id'];state=read_json(out/'batch_case_status.json')
            if state.get('status')=='complete':continue
            if state.get('status')!='failed' or list(out.rglob('RUNNING.lock')):
                raise ValueError('Refusing active/not-failed window: '+str(out))
            if not batch.entry.compatible_experiment(read_json(out/'experiment.json'),Path(window['video']),
                                                     'none','atomic',True,True):raise ValueError('Window protocol changed')
            selected.append((out,window))
    if a.windows:selected.sort(key=lambda item:a.windows.index(item[1]['id']))
    print('Inactive failed windows: '+', '.join(str(out.relative_to(root)) for out,_ in selected),flush=True)
    if a.check_only:return
    install_frame_reference_normalization()
    os.environ['QWEN_FLASH_API_KEY']=os.getenv('QWEN_FLASH_API_KEY') or getpass.getpass('Flash Token Plan credential (hidden): ')
    os.environ['QWEN_API_KEY']=os.getenv('QWEN_API_KEY') or getpass.getpass('Qwen credential (hidden): ')
    batch.NETWORK=threading.BoundedSemaphore(1);batch.NETWORK_STATS['limit']=1;api.requests.post=batch.guarded_post
    record=root/'execution_runs'/f'failed_windows_resume_{int(time.time())}';record.mkdir(parents=True)
    write_json(record/'run.json',{'pid':os.getpid(),'helper_sha256':file_hash(__file__),
               'selected_windows':[str(out.relative_to(root)) for out,_ in selected],
               'additional_http_concurrency':1,'main_runner_http_concurrency':protocol['maximum_active_http_requests'],
               'model_and_prompt_policy_unchanged':True,'frame_reference_normalization_seconds':.025,
               'shared_reports_written':False})
    failed=[]
    with (record/'stages.log').open('a',encoding='utf8',buffering=1) as log:
        for out,window in selected:
            print('RESUME '+str(out.relative_to(root)),flush=True)
            preserve_incomplete_transports(out)
            write_json(out/'batch_case_status.json',{'status':'running','pid':os.getpid(),'resume_record':str(record)})
            try:
                with contextlib.redirect_stdout(log):
                    batch.entry.run(SimpleNamespace(video=Path(window['video']),out=out,minimum=3.,prepare_only=False,
                       reuse_initial_from=None,terminology_mode='none',visual_granularity='atomic',reuse_audio_from=None,
                       review_av_english=True,visual_vote_review=True))
                state={'status':'complete','resume_record':str(record)}
            except Exception as exc:
                state={'status':'failed','error':batch.clean(exc),'resume_record':str(record)};failed.append(str(out))
            batch.entry.cost_report(out);write_json(out/'batch_case_status.json',state)
            print(str(out.relative_to(root))+' '+state['status']+' '+state.get('error',''),flush=True)
    write_json(record/'complete.json',{'failed_windows':failed,'shared_reports_need_refresh':True})
    if failed:raise SystemExit(1)


if __name__=='__main__':main()
