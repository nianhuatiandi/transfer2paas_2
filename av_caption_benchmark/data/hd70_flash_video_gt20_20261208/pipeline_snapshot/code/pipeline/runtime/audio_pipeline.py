"""Restored v4 audio processing, independent of visual naming/granularity.

The archived audio framework now includes audited minor-format tolerance and
local fallback for optional refinements; model evidence is never fabricated.
"""
from concurrent.futures import ThreadPoolExecutor
import copy, json, re
from .io_utils import write_json
from .media import reference, wav_slice
from . import media as prepare
from .annotations import audio_check, template
from .audio_context import shot_scopes
from . import audio_energy as energy, audio_transients as transients, audio_sparse, audio_layers
from .robustness import POLICY, fatal_request_error, select_target_turns, retained_speech


def retain_stage(previous, reason):
    result=copy.deepcopy(previous)
    for row in result.get('events',[]):
        row['requires_human_review']=True
        row.setdefault('review_flags',[]).append(reason)
    return result


def optional_refinement(root, name, previous, operation):
    """A failed enrichment cannot erase already available observations."""
    try:
        return operation()
    except (RuntimeError, ValueError, KeyError, TypeError) as exc:
        if fatal_request_error(exc):raise
        reason=f'{name} unavailable: {exc}'
        write_json(root/(name+'_robustness.json'),{'policy':POLICY,'requires_human_review':True,
                   'fallback':'retained_previous_observations','error':str(exc)})
        return retain_stage(previous,reason)

def listen(root,src,wav,duration,refs,jobs,*,request):
    if wav is None:return {'events':[]}
    audio_refs=[reference('audio',wav)]
    clock=f'\nRecording length: {duration:.4f} seconds.'
    base=template('audio')
    whole=request(root/'audio_whole','listen',base+clock,audio_refs,lambda x:audio_check(x,duration))
    whole={'events':audio_check(whole,duration)}
    chunks=[]
    # Crop hypotheses provide independent coverage; ownership never removes their words.
    for n,start in enumerate(range(0,int(duration)+1,4)):
        if start>=duration:continue
        lo=max(0,start-.5);hi=min(duration,start+4.5);folder=root/f'audio_crop{n:03}';folder.mkdir(exist_ok=True)
        clip=folder/'audio.wav';wav_slice(wav,clip,lo,hi)
        chunks.append((folder,lo,hi,clip))
    def one(task):
        folder,lo,hi,clip=task
        prompt=base+f'\nThis is an overlapping crop, length {hi-lo:.4f} seconds. Local zero is this crop start. Preserve actual edge-truncated fragments; do not finish a phrase from context.'
        try:
            result=request(folder,'listen',prompt,[reference('audio',clip)],lambda x:audio_check(x,hi-lo))
            return {'source_range':[lo,hi],'events':[{**r,'start':round(lo+r['start'],4),'end':round(lo+r['end'],4)} for r in audio_check(result,hi-lo)]}
        except (RuntimeError,ValueError,KeyError,TypeError) as exc:
            if fatal_request_error(exc):raise
            audit={'policy':POLICY,'source_range':[lo,hi],'events':[], 'available':False,
                   'error':str(exc),'requires_human_review':True,
                   'fallback':'Full-recording observation is retained; this crop supplies no validated events.'}
            write_json(folder/'crop_robustness.json',audit)
            return audit
    with ThreadPoolExecutor(min(2,jobs)) as pool:observations=list(pool.map(one,chunks))
    msg=base+'\n'+template('audio_reconcile')+clock+'\nWhole observation:\n'+json.dumps(whole,ensure_ascii=False)+'\nCrop observations on the full recording clock:\n'+json.dumps(observations,ensure_ascii=False)
    frames=[r for r in refs if r['kind']=='image'];step=max(1,len(frames)//12)
    joint=frames[::step][:12]+audio_refs
    result=optional_refinement(root,'audio_reconcile',whole,
        lambda:request(root/'audio_reconcile','listen',msg,joint,lambda x:audio_check(x,duration)))
    result={'events':audio_check(result,duration)}
    write_json(root/'audio_observations.json',{'whole':whole,'crops':observations,'reconciled':result})
    result=speech_turns(root,src,wav,duration,result,jobs,request=request)
    result=optional_refinement(root,'sparse_speech',result,lambda:{'events':audio_sparse.inspect(
        root/'short_speech',src,wav,audio_check(result,duration),duration,request,minimum_length=.8)})
    write_json(root/'audio_turns_refined.json',result)
    result=optional_refinement(root,'foreground_refinement',result,
        lambda:discover_foreground_sounds(root,wav,duration,result,jobs,request=request))
    result=optional_refinement(root,'layer_refinement',result,
        lambda:audio_layers.refine(root,wav,duration,result,jobs,request=request))
    if any(o.get('available') is False for o in observations):
        result=retain_stage(result,'One or more overlapping audio crops were unavailable; full-recording audio remains the source.')
    return result


def discover_foreground_sounds(root,wav,duration,result,jobs,*,request):
    rows=audio_check(result,duration)
    targets=[e for e in rows if e['kind']=='sound' and e['layer']=='foreground']
    # Sparse contact-sound recordings benefit from a shorter auditory coverage pass.
    if not targets or any(e['kind']=='music' for e in rows):return result
    detected=transients.verify(root,wav,duration,jobs,request=request)
    verified=transients.reconcile_previous(root,wav,duration,targets,detected['events'],request=request)
    final={'events':[e for e in rows if not (e['kind']=='sound' and e['layer']=='foreground')]+verified}
    write_json(root/'audio_sound_audit.json',{'method':'signal_proposed_two_context_audio_only_verification',
        'previous_foreground_proposals':targets,'verified_foreground':verified,'events':final['events']})
    return final


def speech_turns(root,src,wav,duration,result,jobs,*,request):
    rows=audio_check(result,duration)
    speech=[(i,e) for i,e in enumerate(rows) if e['kind']=='speech']
    shots=shot_scopes(src,duration)
    def one(item):
        i,e=item;lo=max(0,e['start']-1.5);hi=min(duration,e['end']+1.5)
        # Neighbor speech is context, never a source of duplicate target words.
        folder=root/f'speech_turn{i:03}';folder.mkdir(exist_ok=True)
        clip=folder/'audio.wav';wav_slice(wav,clip,lo,hi)
        views,_=prepare.detail_media(folder/'visual_context',src,None,lo,hi,fps=10)
        # Dedicated scope: the whole-recording ALL-sounds prompt conflicts with
        # the target-utterance-only task and must not be prepended here.
        prompt=template('speech_turns')
        prompt+=f'\nCrop length: {hi-lo:.4f}. Approximate target speech interval: [{e["start"]-lo:.4f}, {e["end"]-lo:.4f}].'
        clues=energy.valleys(wav,lo,hi)
        write_json(folder/'low_energy_candidates.json',clues)
        prompt+=energy.prompt(clues)
        cuts=sorted({round(s['shot_start']-lo,5) for s in shots if lo<s['shot_start']<hi})
        prompt+='\nCandidate camera-cut times on the same excerpt clock: '+json.dumps(cuts)+'. These are context clues, never mandatory utterance boundaries. Re-listen on both sides of an acoustic pause when a completed call is followed by a new address.'
        prompt+='\nListening hypothesis: '+json.dumps(e,ensure_ascii=False)
        def check(obj):
            saved=obj.get('partition_audit',{})
            if saved.get('policy')==POLICY and saved.get('target_text')==e['text']:
                audio_check(obj,hi-lo)
                return
            candidates=obj.get('events')
            if not isinstance(candidates,list):raise ValueError('Return an events list for this speech excerpt')
            speech_rows=[r for r in candidates if isinstance(r,dict) and r.get('kind')=='speech']
            parsed=audio_check({'events':speech_rows},hi-lo)
            selected,audit=select_target_turns(parsed,e)
            audit['non_speech_extras']=[r for r in candidates if r not in speech_rows]
            obj.clear();obj.update(events=selected or [],partition_audit=audit)
        frames=views[1:];step=max(1,len(frames)//12)
        try:
            observed=request(folder,'listen',prompt,views[:1]+frames[::step][:12]+[reference('audio',clip)],check)
            check(observed)
            audit=observed['partition_audit']
        except (RuntimeError,ValueError,KeyError,TypeError) as exc:
            if fatal_request_error(exc):raise
            audit={'policy':POLICY,'status':'needs_review','target_text':e['text'],'reason':str(exc)}
            observed={'events':[]}
        audit.update(source_range=[lo,hi],source_event_id=e.get('id'),
                     requires_human_review=audit['status']!='accepted')
        write_json(folder/'speech_partition_robustness.json',audit)
        if audit['status']!='accepted':
            return i,[retained_speech(e,audit['reason'])]
        rows=[{**r,'start':round(r['start']+lo,5),'end':round(r['end']+lo,5),
               'segmentation_status':'accepted_minor_normalization' if audit['changes'] else 'accepted',
               'source_transcript_before_partition':e['text']} for r in audio_check(observed,hi-lo)]
        return i,rows
    with ThreadPoolExecutor(min(2,jobs)) as pool:replacements=dict(pool.map(one,speech))
    final={'events':[r for i,e in enumerate(rows) for r in replacements.get(i,[e])]}
    write_json(root/'audio_turns.json',final)
    return final


def transcript_key(text):
    return re.sub(r'[^\w]+','',text.casefold(),flags=re.UNICODE)
