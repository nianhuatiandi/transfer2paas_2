"""Restored v4 audio processing, independent of visual naming/granularity.

Only imports and explicit request injection differ from the archived functions.
"""
from concurrent.futures import ThreadPoolExecutor
import json, re
from .io_utils import write_json
from .media import reference, wav_slice
from . import media as prepare
from .annotations import audio_check, template
from .audio_context import shot_scopes
from . import audio_energy as energy, audio_transients as transients, audio_sparse, audio_layers

def listen(root,src,wav,duration,refs,jobs,*,request):
    if wav is None:return {'events':[]}
    audio_refs=[reference('audio',wav)]
    clock=f'\nRecording length: {duration:.4f} seconds.'
    base=template('audio')
    whole=request(root/'audio_whole','listen',base+clock,audio_refs,lambda x:audio_check(x,duration))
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
        result=request(folder,'listen',prompt,[reference('audio',clip)],lambda x:audio_check(x,hi-lo))
        return {'source_range':[lo,hi],'events':[{**r,'start':round(lo+r['start'],4),'end':round(lo+r['end'],4)} for r in audio_check(result,hi-lo)]}
    with ThreadPoolExecutor(min(2,jobs)) as pool:observations=list(pool.map(one,chunks))
    msg=base+'\n'+template('audio_reconcile')+clock+'\nWhole observation:\n'+json.dumps(whole,ensure_ascii=False)+'\nCrop observations on the full recording clock:\n'+json.dumps(observations,ensure_ascii=False)
    frames=[r for r in refs if r['kind']=='image'];step=max(1,len(frames)//12)
    joint=frames[::step][:12]+audio_refs
    result=request(root/'audio_reconcile','listen',msg,joint,lambda x:audio_check(x,duration))
    write_json(root/'audio_observations.json',{'whole':whole,'crops':observations,'reconciled':result})
    result=speech_turns(root,src,wav,duration,result,jobs,request=request)
    refined=audio_sparse.inspect(root/'short_speech',src,wav,
        audio_check(result,duration),duration,request,minimum_length=.8)
    result={'events':refined}
    write_json(root/'audio_turns_refined.json',result)
    result=discover_foreground_sounds(root,wav,duration,result,jobs,request=request)
    result=audio_layers.refine(root,wav,duration,result,jobs,request=request)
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
        prompt=template('audio')+'\n'+template('speech_turns')
        prompt+=f'\nCrop length: {hi-lo:.4f}. Approximate target speech interval: [{e["start"]-lo:.4f}, {e["end"]-lo:.4f}].'
        clues=energy.valleys(wav,lo,hi)
        write_json(folder/'low_energy_candidates.json',clues)
        prompt+=energy.prompt(clues)
        cuts=sorted({round(s['shot_start']-lo,5) for s in shots if lo<s['shot_start']<hi})
        prompt+='\nCandidate camera-cut times on the same excerpt clock: '+json.dumps(cuts)+'. These are context clues, never mandatory utterance boundaries. Re-listen on both sides of an acoustic pause when a completed call is followed by a new address.'
        prompt+='\nListening hypothesis: '+json.dumps(e,ensure_ascii=False)
        def check(obj):
            parsed=audio_check(obj,hi-lo)
            if not parsed or any(r['kind']!='speech' for r in parsed):raise ValueError('Return the audible target speech turns only')
            if transcript_key(''.join(r['text'] for r in parsed))!=transcript_key(e['text']):
                raise ValueError('Segmentation must conserve every supplied transcript word in order; change punctuation only')
        frames=views[1:];step=max(1,len(frames)//12)
        observed=request(folder,'listen',prompt,views[:1]+frames[::step][:12]+[reference('audio',clip)],check)
        return i,[{**r,'start':round(r['start']+lo,5),'end':round(r['end']+lo,5)} for r in audio_check(observed,hi-lo)]
    with ThreadPoolExecutor(min(2,jobs)) as pool:replacements=dict(pool.map(one,speech))
    final={'events':[r for i,e in enumerate(rows) for r in replacements.get(i,[e])]}
    write_json(root/'audio_turns.json',final)
    return final


def transcript_key(text):
    return re.sub(r'[^\w]+','',text.casefold(),flags=re.UNICODE)
