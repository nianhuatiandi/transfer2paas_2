"""Model-proposed terminology, event validation and source-clock/ID mapping."""
import copy
import json
from .config import PROMPTS
from .validation import visual_events,audio_events,english
TEMPLATES=PROMPTS/"sequence"

def check_candidate_terms(value):
    if not isinstance(value,dict) or not isinstance(value.get('terms'),list):
        raise ValueError('Terminology response requires a terms list')
    terms=value['terms']
    domains=value.get('domains')
    if not isinstance(domains,list) or any(not isinstance(d,str) or not d.strip() for d in domains):
        raise ValueError('Terminology response requires a domains list')
    if terms and not domains:raise ValueError('Nonempty terminology requires an identified domain')
    labels=set()
    for term in terms:
        if not isinstance(term,dict):raise ValueError('Terminology candidate must be an object')
        for field in ('term','term_zh','definition'):
            if not isinstance(term.get(field),str) or not term[field].strip():
                raise ValueError('Terminology candidate requires '+field)
        if term.get('level') not in ('action','phase','state'):
            raise ValueError('Terminology level must be action, phase or state')
        if 'visual_evidence' in term:raise ValueError('Reference terminology must not assert observed evidence')
        label=term['term'].strip().casefold()
        if label in labels:raise ValueError('Duplicate terminology candidate: '+term['term'])
        labels.add(label)
    return terms


def candidate_terms_prompt(value):
    if value is None:return ''
    terms=check_candidate_terms(value)
    if not terms:return ''
    payload=[{key:term[key] for key in ('term','level','definition')} for term in terms]
    return ('\nBroad domain reference vocabulary generated from general knowledge. '
            'Most listed techniques may not occur anywhere in this video. These names and '
            'definitions may be wrong. Use this only as optional naming support after '
            'independently observing the physical motion. Never add an event, repetition, '
            'mechanic or boundary to cover the glossary. A phase or state is not an extra '
            'peer action; apply the common segmentation rules. Ordinary descriptions remain '
            'valid when a specific term is unsupported.\n'
            'Reference terms (not observed events): '+json.dumps(payload,ensure_ascii=False))


def source_events(observations):
    """Keep shot-local identities and explicit concurrency while translating clock and IDs."""
    cast=[];events=[];pairs=[];uncertainties=[];offset=0
    for shot,result in observations:
        prefix=shot['id']+'-'
        cast.extend({**p,'id':prefix+p['id']} for p in result['people'])
        mapping={r['id']:f'V{len(events)+i+1:04}' for i,r in enumerate(result['events'])}
        for raw in result['events']:
            e=copy.deepcopy(raw);e['id']=mapping[e['id']]
            if e['actor_id'] not in ('screen','unknown'):e['actor_id']=prefix+e['actor_id']
            if isinstance(e.get('sequence_group'),int):e['sequence_group']+=offset
            e['shot_id']=shot['id']
            if isinstance(e.get('execution_time'),(int,float)):
                e['execution_time']=round(e['execution_time']+shot['start'],5)
            for row in (e,*e.get('phases',[])):
                row['start']=row['start']+shot['start']
                row['end']=row['end']+shot['start']
            for ev in e.get('evidence_frames',[]):ev['time']=round(ev['time']+shot['start'],5)
            events.append(e)
        pairs.extend({**p,'left_id':mapping[p['left_id']],'right_id':mapping[p['right_id']]} for p in result.get('concurrent_pairs',[]))
        offset=max((e['sequence_group'] for e in events if isinstance(e.get('sequence_group'),int)),default=offset)
        uncertainties.extend(result.get('uncertainties',[]))
    return cast,{'events':events,'concurrent_pairs':pairs,'uncertainties':uncertainties}
def template(name):return (TEMPLATES/(name+'.txt')).read_text('utf8')


def visual_check(obj,duration,cast):
    rows=visual_events(obj,duration,cast,strict=False)
    raw=rows;ids=[e.get('id') for e in raw]
    if len(set(ids))!=len(ids) or any(not isinstance(k,str) or not k.startswith('V') for k in ids):raise ValueError('Unique V-prefixed event IDs required')
    for e in raw:
        if e.get('sequence_group') is not None and (not isinstance(e['sequence_group'],int) or e['sequence_group']<1):raise ValueError('Sequence group must be positive or explicitly unresolved')
        if e['kind']=='title_card' and not e.get('visible_text'):raise ValueError('Title cards require exact visible_text')
    for pair in obj.get('concurrent_pairs',[]):
        if pair.get('left_id') not in ids or pair.get('right_id') not in ids or pair['left_id']==pair['right_id']:raise ValueError('Concurrency must reference two distinct supplied events')
    return rows


def audio_check(obj,length):
    rows=audio_events(obj,length)
    for r in rows:
        if r['kind']=='speech' and not english(r.get('english')):raise ValueError('Speech needs a faithful English translation as well as its original text')
    return rows
