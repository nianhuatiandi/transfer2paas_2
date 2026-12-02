"""Request-scoped reuse of audio checkpoints, never copying an old final caption."""
import os
import shutil
from .api import describe_request, execute
from .config import CFG
from .io_utils import read_json, write_json


def requester(root, reuse_roots=()):
    checkpoints = {}
    for reuse_root in reuse_roots:
        for path in sorted(reuse_root.rglob('request.json')):
            meta = path.with_name('metadata.json')
            if not meta.exists():
                continue
            request, status = read_json(path), read_json(meta)
            if ((status.get('status') == 'complete' and path.with_name('result.json').exists()) or
                (status.get('status') == 'failed' and status.get('finish_reason') == 'stop' and path.with_name('response.txt').exists())):
                checkpoints.setdefault(request['signature'], path.parent)

    def ask(folder, stage, prompt, refs, validator):
        original_folder=folder
        initial=describe_request(stage,prompt,refs,CFG,{'attempt':1})
        if (folder/stage/'attempt1/request.json').exists() and read_json(folder/stage/'attempt1/request.json')['signature']!=initial['signature']:
            folder=folder/'revisions'/initial['signature'][:20]
        prior='';fresh=0
        # As in the original v4 request wrapper: preserve failed attempts, include
        # the validation error in the next prompt, allow at most three new calls.
        for attempt in range(1,100):
            msg=prompt if not prior else prompt+'\nReturn the complete JSON again. Fix this validation error: '+prior
            spec=describe_request(stage,msg,refs,CFG,{'attempt':attempt})
            dest=folder/stage/f'attempt{attempt}'
            source=checkpoints.get(spec['signature'])
            if source is not None and not dest.exists():
                shutil.copytree(source,dest)
                write_json(dest/'reused_response.json',{
                    'source':str(source.resolve()),'signature':spec['signature'],
                    'reason':'Identical prompt, inference settings, media bytes and timestamp metadata; audio logic executed again.'})
            write_json(original_folder/(stage+'_active_request.json'),{
                'stage_directory':dest.parent.relative_to(original_folder).as_posix()})
            meta=read_json(dest/'metadata.json') if (dest/'metadata.json').exists() else {}
            if meta and meta.get('signature')!=spec['signature']:
                raise ValueError('Audio checkpoint inputs changed')
            if meta.get('status')=='failed':
                prior=meta.get('error','invalid')[:400]
                if any(word in prior.lower() for word in ('http 401','http 403','quota','balance')):
                    raise RuntimeError(prior)
                continue
            cached=(dest/'result.json').exists()
            if not cached:
                if fresh>=3:raise RuntimeError(f'{folder.name}/{stage}: {prior}')
                fresh+=1
            print('Audio: '+dest.relative_to(root).as_posix()+(' [cached]' if cached else ' [request]'),flush=True)
            try:
                return execute(dest,spec,msg,refs,CFG,lambda:os.environ['QWEN_API_KEY'],validator)
            except RuntimeError as exc:
                prior=str(exc)[:400]
                if any(word in prior.lower() for word in ('http 401','http 403','quota','balance')):raise
        raise RuntimeError('Audio checkpoint repair chain exceeded supported length')
    return ask
