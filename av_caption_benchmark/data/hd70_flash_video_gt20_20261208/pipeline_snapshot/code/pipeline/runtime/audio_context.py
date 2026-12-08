"""Restored source-synchronized context used only by the audio branch."""
import math, json, re
from .media import detail_media, ffmpeg_path, run_ffmpeg
from .validation import english

def audio_context_refs(visual,audio):
    """Retain native video, with sparse identity/cut anchors instead of duplicate dense frames."""
    if not any(r['kind']=='video' for r in visual):return visual+audio
    videos=[r for r in visual if r['kind']=='video']
    frames=[r for r in visual if r['kind']=='image']
    chosen=[];last=-1.
    step=max(.5,(frames[-1]['time']-frames[0]['time'])/31) if len(frames)>1 else .5
    for frame in frames:
        if frame['time']-last>=step-1e-6:
            chosen.append(frame);last=frame['time']
    return videos+chosen[:32]+audio
def shot_scopes(src,duration):
    log=run_ffmpeg(ffmpeg_path(),"-v","info","-i",src,"-an","-vf",
        "scale=320:-2,select='gt(scene,0.12)',showinfo","-vsync","vfr","-f","null","-")
    cuts=[0.]
    for hit in re.findall(r"pts_time:([-0-9.e+]+)",log):
        t=float(hit)
        if t-cuts[-1]>=.25 and duration-t>=.25:
            cuts.append(t)
    cuts.append(duration)
    scopes=[]
    for shot_index,(lo,hi) in enumerate(zip(cuts,cuts[1:]),1):
        count=max(1,math.ceil((hi-lo)/12))
        for i in range(count):
            a,b=lo+i*(hi-lo)/count,lo+(i+1)*(hi-lo)/count
            scopes.append({"n":len(scopes),"shot_id":f'S{shot_index:04}',
                           "shot_start":round(lo,5),"shot_end":round(hi,5),
                           "core":[round(a,5),round(b,5)],
                           "span":[round(max(0,a-.7),5),round(min(duration,b+.7),5)]})
    return scopes

def media_refs(folder, src, wav, lo, hi):
    visual, audio = detail_media(folder, src, wav, lo, hi)
    # Short clips use timestamped frames; longer clips also retain native video.
    return audio_context_refs(visual if hi-lo>=1 else visual[1:],audio)


def context_prompt(shots, lo, hi):
    local = [dict(shot_id=s['id'], start=round(max(lo,s['start'])-lo,5),
                  end=round(min(hi,s['end'])-lo,5))
             for s in shots if max(lo,s['start']) < min(hi,s['end'])]
    return ('\nVideo/frames and audio cover the same excerpt and share timestamp zero. '
            'The following shot intervals are detector candidates, not verified boundaries. '
            'A long-shot processing window is not a cut. Check the actual images.\n'
            'Candidate shot intervals on this excerpt clock: '+json.dumps(local)+
            '\nFor every utterance include visual_context: an array of {start, end, description}. '
            'Describe what is visibly happening during each portion in English, including a change '
            'of shot or scene when visible. Use excerpt-local times within the utterance; '
            'return [] if the visual context is unavailable. Do not duplicate or split the transcript '
            'merely to express these visual portions. Do not guess which individual word falls at a cut. '
            'Visual context describes co-occurrence, not speech meaning, speaker identity or causation.')


def check_context(row):
    context = row.get('visual_context', [])
    if not isinstance(context, list):
        raise ValueError('visual_context must be an array.')
    for item in context:
        if not isinstance(item, dict):
            raise ValueError('Each visual_context item needs start, end and description.')
        a,b = item.get('start'),item.get('end')
        if any(not isinstance(x,(int,float)) or isinstance(x,bool) or not math.isfinite(x) for x in (a,b)):
            raise ValueError('Visual context timestamps must be finite numbers.')
        if not float(row['start'])-.06 <= a < b <= float(row['end'])+.06:
            raise ValueError('Visual context must fall within its parent utterance.')
        if not english(item.get('description')):
            raise ValueError('Describe visual context in English.')
    return context


def source_context(row, offset, lo, hi):
    return [dict(start=round(max(lo,offset+c['start']),4), end=round(min(hi,offset+c['end']),4),
                 description=c['description'], evidence='joint_model_observation')
            for c in check_context(row) if max(lo,offset+c['start']) < min(hi,offset+c['end'])]


def quarantine_context_bounds(row):
    """A bad optional visual span must not erase valid speech or stretch its timing."""
    context=row.get('visual_context',[])
    if not isinstance(context,list):
        check_context(row)
    kept=[]
    for item in context:
        try:
            check_context({**row,'visual_context':[item]})
        except ValueError as exc:
            if str(exc)!='Visual context must fall within its parent utterance.':raise
            row.setdefault('unresolved_visual_context',[]).append({'original_context':item,'reason':str(exc)})
        else:kept.append(item)
    row['visual_context']=kept
    return kept
