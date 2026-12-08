"""Restored acoustic-island relistening with transcript conservation."""
from concurrent.futures import ThreadPoolExecutor
from .io_utils import write_json
from .audio_speech_support import norm
from . import audio_speech_support as speech, audio_context as media, audio_energy as energy

def spans(row,clues,minimum_length=2.):
    length=row['end']-row['start']
    # This selects candidates for listening; text length never supplies a timestamp.
    if length<minimum_length or len(norm(row['text']))>max(12,3*length):return []
    cuts=sorted({(a+b)/2 for a,b in clues['intervals'] if b-a>=.2 and .25<(a+b)/2<length-.25})
    if not cuts or len(cuts)>7:return []
    bounds=[0,*cuts,length]
    return [(row['start']+a,row['start']+b) for a,b in zip(bounds,bounds[1:]) if b-a>=.2]


def inspect(root,src,wav,rows,duration,request,minimum_length=2.):
    if src is None:return rows
    output=[];audit=[]
    for index,row in enumerate(rows):
        if row['kind']!='speech':output.append(row);continue
        if row.get('segmentation_status')=='unresolved_prior_observation_retained':
            output.append(row)
            audit.append({'original':row,'accepted':False,'skipped':'Unresolved parent transcript; do not repeatedly repartition it.'})
            continue
        row.setdefault('review_flags',[])
        clue=energy.valleys(wav,row['start'],row['end']);pieces=spans(row,clue,minimum_length)
        if not pieces:output.append(row);continue
        def listen(task):
            n,(start,end)=task;lo=max(0,start-.08);hi=min(duration,end+.08)
            folder=root/f'speech_sparse{index:05}'/f'piece{n:03}'
            refs=media.media_refs(folder/'media',src,wav,lo,hi)
            prompt=(speech.template('speech_bursts')+media.context_prompt([],lo,hi)+
                f'\nExcerpt length {hi-lo:.4f} seconds. This is a candidate acoustic island, not a known speech segment. '
                'Transcribe only words audible in this recording. Return no utterances for a non-speech impact or silence. '
                'No previous transcript is supplied; do not invent missing neighboring words.')
            obj=request(folder,'listen',prompt,refs,lambda x:speech.utterances(x,hi-lo))
            found=[]
            for r in speech.utterances(obj,hi-lo):
                a,b=round(lo+float(r['start']),4),round(min(hi,lo+float(r['end'])),4)
                if not start<=(a+b)/2<=end:continue
                found.append(dict(actor=r['actor'],kind='speech',layer='foreground',label='Speech',
                    text=r['text'],english=r['english'],start=a,end=b,sources=[folder.relative_to(root).as_posix()+'/sparse_reinspection'],
                    review_flags=['Visual context timing unresolved; speech retained without stretching its interval'] if r.get('unresolved_visual_context') else [],
                    visual_context=media.source_context(r,lo,a,b),
                    unresolved_visual_context=[{**c,'excerpt_clock_origin':lo} for c in r.get('unresolved_visual_context',[])],
                    timing_evidence=dict(method='qwen_acoustic_island_reinspection',qwen_range=[a,b],
                        input_modalities=['video','audio'],auditory_evidence=r['evidence'],
                        superseded_parent_transcript=row['text'])))
            return found
        try:
            with ThreadPoolExecutor(2) as pool:
                found=[r for group in pool.map(listen,enumerate(pieces)) for r in group]
            found.sort(key=lambda r:(r['start'],r['end']))
            same_text=norm(''.join(r['text'] for r in found))==norm(row['text'])
            distinct=all(left['end']<=right['start']+.02 for left,right in zip(found,found[1:]))
            accepted=len(found)>=2 and same_text and distinct
            error=None
        except RuntimeError as exc:
            if any(x in str(exc).lower() for x in ('http 401','http 403','quota','balance')):raise
            found=[];accepted=False;error=str(exc)
        audit.append(dict(original=row,low_energy=clue,reinspected=found,accepted=accepted,error=error))
        if accepted:output.extend(found)
        else:
            row['review_flags'].append('Sparse speech contains acoustic gaps; independent segmentation not resolved')
            output.append(row)
    write_json(root/'sparse_speech_audit.json',{'method':'acoustic_islands_with_independent_transcription_and_text_conservation','checks':audit})
    return output
