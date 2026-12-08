"""Restored v4 signal proposals, two contexts and disagreement relistening."""
import array, math, json, copy, statistics, wave
from concurrent.futures import ThreadPoolExecutor
from .io_utils import write_json
from .media import reference, wav_slice
from .config import PROMPTS
from .validation import english

def proposals(wav):
    """10 ms first-difference RMS proposals, not sound-type classifications."""
    with wave.open(str(wav),'rb') as handle:
        if handle.getnchannels()!=1 or handle.getsampwidth()!=2:
            raise ValueError('Transient proposals require prepared mono PCM16 audio')
        rate=handle.getframerate();samples=array.array('h',handle.readframes(handle.getnframes()))
    step=max(1,round(rate*.01))
    envelope=[math.sqrt(sum((samples[j]-samples[j-1])**2 for j in range(max(1,i),min(len(samples),i+step)))/step)/32768
              for i in range(0,len(samples),step)]
    if not envelope:return []
    threshold=max(.008,statistics.median(envelope)*2.5)
    chosen=[]
    for i in sorted(range(len(envelope)),key=lambda i:envelope[i],reverse=True):
        if envelope[i]<threshold:break
        if any(abs(i-j)<22 for j in chosen):continue
        local=envelope[max(0,i-20):i]+envelope[i+1:i+21]
        if local and envelope[i]<max(.008,statistics.median(local)*2):continue
        chosen.append(i)
    duration=len(samples)/rate
    return [{'peak_time':round((i+.5)*step/rate,5),'strength':envelope[i],
             'start':max(0,round((i-2)*step/rate,5)),
             'end':min(duration,round((i+9)*step/rate,5))} for i in sorted(chosen)]


def verify(root,wav,duration,jobs=2,*,request):
    prompt=(PROMPTS/'sequence/transient_probe.txt').read_text('utf8')
    proposed=proposals(wav)
    def check(obj):
        if obj.get('classification') not in ('isolated_non_speech','speech','music','continuous_noise','uncertain'):
            raise ValueError('Classify the centered transient with one allowed label')
        for k in ('description','evidence'):
            if not english(obj.get(k)):raise ValueError('Supply English '+k)
    def listen(item,width,stage):
        lo=max(0,item['peak_time']-width);hi=min(duration,item['peak_time']+width)
        folder=root/'transient_probes'/f'peak_{item["peak_time"]:.5f}'/stage
        folder.mkdir(parents=True,exist_ok=True);clip=folder/'audio.wav';wav_slice(wav,clip,lo,hi)
        msg=prompt+f'\nExcerpt duration {hi-lo:.5f} s. Target waveform peak at {item["peak_time"]-lo:.5f} s on this excerpt-local clock. This is a signal proposal, not proof of an event.'
        result=request(folder,'listen',msg,[reference('audio',clip)],check)
        return {'source_range':[lo,hi],**result}
    def one(item):
        first=listen(item,.55,'local')
        second=listen(item,1.0,'context')
        positive=lambda r:r['classification']=='isolated_non_speech'
        third=listen(item,.3,'disagreement') if positive(first)!=positive(second) else None
        votes=sum(positive(r) for r in (first,second,third) if r is not None)
        return {**item,'local':first,'context':second,'disagreement':third,
                'positive_votes':votes,'accepted':votes>=2}
    with ThreadPoolExecutor(min(2,jobs)) as pool:
        decisions=list(pool.map(one,proposed))
    events=[]
    for item in decisions:
        if not item['accepted']:continue
        supported=[r for r in (item['context'],item['local'],item['disagreement'])
                   if r is not None and r['classification']=='isolated_non_speech']
        detail=supported[0]['description']
        events.append({'id':f'A{len(events)+1:04}','kind':'sound','actor':'unassigned sound source',
            'label':'Audible transient contact or impact','text':detail,'english':detail,'layer':'foreground',
            'start':item['start'],'end':item['end'],'evidence':supported[0]['evidence'],
            'signal_peak_time':item['peak_time'],'timing_status':'signal_peak_proposal_with_audio_only_model_support'})
    audit={'method':'waveform_proposals_two_contexts_and_independent_disagreement_relisten','expected_count':None,
           'visual_information_supplied':False,'decisions':decisions,'events':events}
    write_json(root/'audio_transient_audit.json',audit)
    return audit


def reconcile_previous(root,wav,duration,previous,verified,*,request):
    """Account for coarse proposals without letting whole-clip rewriting erase local evidence."""
    old=[{**e,'proposal_id':f'OLD{i+1:04}'} for i,e in enumerate(previous)]
    if not old:return verified
    prompt=(PROMPTS/'sequence/transient_reconcile.txt').read_text('utf8')
    prompt+=f'\nRecording duration: {duration:.5f} s.\nPrevious coarse proposals:\n'+json.dumps(old,ensure_ascii=False)
    prompt+='\nLocally verified transient proposals:\n'+json.dumps(verified,ensure_ascii=False)
    expected={e['proposal_id'] for e in old};known={e['id'] for e in verified}
    def check(obj):
        checks=obj.get('checks',[]);ids=[r.get('proposal_id') for r in checks]
        if len(ids)!=len(set(ids)) or set(ids)!=expected:raise ValueError('Account for every previous proposal exactly once')
        for r in checks:
            if r.get('status') not in ('duplicate','distinct_audible','unresolved'):raise ValueError('Use an allowed proposal status')
            if not set(r.get('transient_ids',[]))<=known:raise ValueError('Reference only supplied transient IDs')
            if r['status']=='duplicate' and not r.get('transient_ids'):raise ValueError('A duplicate needs its matching transient')
    result=request(root/'transient_reconcile','listen',prompt,[reference('audio',wav)],check)
    keep={r['proposal_id'] for r in result['checks'] if r['status']=='distinct_audible'}
    events=[*copy.deepcopy(verified),*[{k:v for k,v in e.items() if k!='proposal_id'} for e in old if e['proposal_id'] in keep]]
    events=sorted(events,key=lambda e:(e['start'],e['end']))
    for i,e in enumerate(events,1):e['id']=f'A{i:04}'
    write_json(root/'audio_transient_reconciliation.json',{'previous':old,'verified_transients':verified,
        'decisions':result,'events':events,'unresolved_proposals':[e for e in old if any(r['proposal_id']==e['proposal_id'] and r['status']=='unresolved' for r in result['checks'])]})
    return events
