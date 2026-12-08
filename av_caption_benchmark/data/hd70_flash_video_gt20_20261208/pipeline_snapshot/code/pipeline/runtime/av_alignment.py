"""Separate interval relations, joint occurrence evidence and physical sources."""
import copy
import json
import re
from html import escape

PHASES={'preparation','execution','follow_through','recovery','whole_action','not_applicable','uncertain'}


def clock_relation(audio, visual):
    if (audio.get('timing_status')=='unknown_model_boundaries_observation_window_only' or
        visual.get('timing_status')=='unknown_model_boundaries_observation_window_only'):
        return 'uncertain'
    if audio['end']<=visual['start']:return 'audio_before'
    if audio['start']>=visual['end']:return 'audio_after'
    return 'overlap'


def interval_candidates(visual,audio):
    rows=[]
    for a in audio['events']:
        candidates=[]
        for v in visual['events']:
            relation=clock_relation(a,v)
            gap=max(v['start']-a['end'],a['start']-v['end'],0)
            if relation=='overlap' or gap<=.5:
                candidates.append({'visual_id':v['id'],'recorded_relation':relation,
                                   'gap_seconds':round(gap,6)})
        rows.append({'audio_id':a['id'],'candidates':candidates})
    return {'status':'interval arithmetic only; not verified correspondence or causation','rows':rows}


def extract(text):
    blocks=list(re.finditer(r'<av_alignment>\s*(.*?)\s*</av_alignment>',text,re.S))
    if len(blocks)>1 and '## Chinese Display' in text:
        split=text.index('## Chinese Display')
        originals=[b for b in blocks if b.start()<split]
        translations=[b for b in blocks if b.start()>split]
        if len(originals)==1 and len(translations)==len(blocks)-1:
            def structure(value):
                if isinstance(value,dict):return {k:structure(v) for k,v in value.items() if k not in ('evidence','unmatched_reason')}
                if isinstance(value,list):return [structure(v) for v in value]
                return value
            try:
                first=json.loads(originals[0].group(1))
                copies=[json.loads(b.group(1)) for b in translations]
            except ValueError:
                return None,text,['Malformed duplicated alignment JSON']
            if any(structure(v)!=structure(first) for v in copies):
                return None,text,['Translated alignment block conflicts with the original relation structure']
            clean=text
            for b in reversed(blocks):clean=clean[:b.start()]+clean[b.end():]
            first['_serialization_notes']=['Repeated relation JSON in Chinese Display omitted from rendered prose; original response retained. Relation IDs, fields and status values agree; translated evidence was not semantically verified.']
            errors=[]
            if text.find('## Storyline')<originals[0].start():errors.append('Alignment table must precede Storyline')
            return first,clean.strip(),errors
    if len(blocks)!=1:
        return None,text,['Expected exactly one av_alignment block']
    block=blocks[0]
    clean=(text[:block.start()]+text[block.end():]).strip()
    errors=[]
    if text.find('## Storyline')<block.start():errors.append('Alignment table must precede Storyline')
    try:
        value=json.loads(block.group(1))
    except ValueError as exc:
        return None,clean,['Malformed alignment JSON: '+str(exc)]
    return value,clean,errors


def normalize_uncertain_phases(value):
    """Retain a tentative phase as provenance without promoting its certainty."""
    result=copy.deepcopy(value);changes=[]
    if not isinstance(result,dict) or not isinstance(result.get('audio_links'),list):return result,changes
    for row in result.get('audio_links',[]):
        if not isinstance(row,dict) or not isinstance(row.get('matches'),list):continue
        for match in row.get('matches',[]):
            if (isinstance(match,dict) and match.get('phase_status')=='uncertain'
                    and match.get('phase') in PHASES-{'uncertain','not_applicable'}):
                old=match['phase'];match['model_proposed_phase']=old;match['phase']='uncertain'
                changes.append({'audio_id':row.get('audio_id'),'visual_id':match.get('visual_id'),
                                'type':'retain_tentative_phase_as_provenance','old_phase':old,
                                'phase_status_unchanged':'uncertain'})
    return result,changes


def render_references(prose,value):
    """Expand audio-only citations from model links, without rewriting prose.

    Rendering is NOT evidence of semantic consistency. The raw model response
    stays separate; factual/narrative order still needs independent inspection.
    """
    if not isinstance(value,dict) or not isinstance(value.get('audio_links'),list):return prose,[]
    links={}
    for row in value.get('audio_links',[]):
        if not isinstance(row,dict) or not isinstance(row.get('matches'),list):continue
        links[row.get('audio_id')]=[m['visual_id'] for m in row.get('matches',[])
            if isinstance(m,dict) and re.fullmatch(r'V\d{4}',str(m.get('visual_id','')))
            and m.get('temporal_relation')=='overlap' and m.get('occurrence_status')=='supported']
    headings=list(re.finditer(r'^## [^\n]+\n',prose,re.M))
    if len(headings)<2:return prose,[]
    lo,hi=headings[0].end(),headings[1].start();changes=[]
    def expand(match):
        ids=re.findall(r'[VA]\d{4}',match.group())
        if any(i.startswith('V') for i in ids):return match.group()
        vids=list(dict.fromkeys(v for aid in ids for v in links.get(aid,[])))
        if not vids:return match.group()
        rendered='['+', '.join(vids+ids)+']'
        changes.append({'type':'table_derived_reference','original':match.group(),'rendered':rendered})
        return rendered
    body=re.sub(r'\[\s*[VA]\d{4}(?:\s*,\s*[VA]\d{4})*\s*\]',expand,prose[lo:hi])
    return prose[:lo]+body+prose[hi:],changes


def audit(value,visual,audio,english,initial_errors=()):
    errors=list(initial_errors);warnings=[];checks=[]
    av={e['id']:e for e in audio['events']};vv={e['id']:e for e in visual['events']}
    rows=value.get('audio_links') if isinstance(value,dict) else None
    if not isinstance(rows,list):
        return {'passed':False,'errors':errors+['audio_links must be a list'],'warnings':[],
                'scope':'Schema and recorded interval consistency only; not ground-truth validation.'}
    ids=[r.get('audio_id') for r in rows if isinstance(r,dict)]
    if len(ids)!=len(rows) or len(ids)!=len(set(ids)) or set(ids)!=set(av):
        errors.append('Every supplied audio ID must occur exactly once')
    story=english.split('## Storyline',1)[-1].split('## Action Details',1)[0]
    coupled=[set(re.findall(r'\b[VA]\d{4}\b',b)) for b in re.findall(r'\[([^\]]+)\]',story)]
    for row in rows:
        if not isinstance(row,dict) or row.get('audio_id') not in av:continue
        aid=row['audio_id'];matches=row.get('matches')
        if not isinstance(matches,list):errors.append(aid+': matches must be a list');continue
        if not matches and not str(row.get('unmatched_reason','')).strip():
            errors.append(aid+': unmatched event needs a reason')
        seen=set()
        for match in matches:
            if not isinstance(match,dict):errors.append(aid+': match must be an object');continue
            vid=match.get('visual_id');label=f'{aid}/{vid}'
            if vid not in vv or vid in seen:
                errors.append(label+': unknown or duplicate visual ID');continue
            seen.add(vid)
            relation=match.get('temporal_relation');conflict=match.get('timing_conflict')
            if relation not in ('overlap','audio_before','audio_after','uncertain'):
                errors.append(label+': unsupported temporal relation')
            if not isinstance(conflict,bool):errors.append(label+': timing_conflict must be boolean')
            if conflict and relation!='uncertain':errors.append(label+': timing conflict must remain uncertain')
            recorded=clock_relation(av[aid],vv[vid])
            if relation!='uncertain' and relation!=recorded:
                errors.append(label+': temporal relation contradicts supplied intervals')
            for field,allowed in [('occurrence_status',{'supported','uncertain'}),
                                  ('phase_status',{'supported','uncertain','not_applicable'}),
                                  ('source_status',{'supported','unresolved','not_applicable'}),
                                  ('phase',PHASES)]:
                if match.get(field) not in allowed:errors.append(label+': invalid '+field)
            if match.get('phase_status')=='uncertain' and match.get('phase')!='uncertain':
                errors.append(label+': uncertain phase must not assert a named phase')
            if match.get('phase')=='uncertain' and match.get('phase_status')!='uncertain':
                errors.append(label+': unknown phase cannot be marked supported')
            if not isinstance(match.get('evidence'),str) or not match['evidence'].strip():
                errors.append(label+': source evidence required')
            paired=any({aid,vid}<=group for group in coupled)
            if relation=='overlap' and match.get('occurrence_status')=='supported' and not paired:
                warnings.append(label+': supported overlap has no coupled Storyline reference')
            checks.append({'audio_id':aid,'visual_id':vid,'recorded_relation':recorded,
                           'model_relation':relation,'coupled_storyline_reference':paired})
    return {'passed':not errors and not warnings,'errors':errors,'warnings':warnings,'pairs':checks,
            'scope':'Schema, recorded interval consistency and coupled references only; prose order, phase and causation require semantic review.'}


def render_table(value):
    if not isinstance(value,dict) or not isinstance(value.get('audio_links'),list):
        return '<p>音画关系表未成功生成，请检查 av_alignment_audit.json。</p>'
    labels={'overlap':'时间重叠','audio_before':'声音在动作之前','audio_after':'声音在动作之后',
            'uncertain':'未确定','supported':'模型支持','unresolved':'未确定','not_applicable':'不适用',
            'preparation':'准备阶段','execution':'执行阶段','follow_through':'后续运动',
            'recovery':'恢复阶段','whole_action':'整个动作过程'}
    rows=[]
    for item in value['audio_links']:
        if not isinstance(item,dict):continue
        aid=str(item.get('audio_id','?'))
        if not item.get('matches'):
            rows.append('<tr><td>'+escape(aid)+'</td><td colspan="5">未设置动作关联：'+escape(str(item.get('unmatched_reason','')))+'</td></tr>')
        for m in item.get('matches',[]):
            if not isinstance(m,dict):continue
            fields=[aid,m.get('visual_id','?'),m.get('temporal_relation','?'),
                    m.get('occurrence_status','?'),m.get('phase','?'),m.get('source_status','?')]
            rows.append('<tr>'+''.join('<td>'+escape(labels.get(str(x),str(x)))+'</td>' for x in fields)+'</tr>')
    return ('<p>音频可以独立保留，空的动作关联不代表漏标。时间关系、动作实例和声源分别判断；“模型支持”不等于人工确认。</p>'
            '<div style="overflow-x:auto"><table style="width:100%;text-align:left;border-spacing:10px">'
            '<tr><th>音频</th><th>视觉</th><th>时间关系</th><th>实例对应</th><th>阶段</th><th>物理声源</th></tr>'
            +''.join(rows)+'</table></div>')
