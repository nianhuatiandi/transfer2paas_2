"""Deterministic schema/clock normalization; no API calls or factual review."""
import math
import re
from .robustness import english_with_quotes, normalize_groups
POSTURES={"standing","seated","moving","lying","unclear"}
ORDINAL = re.compile(
    r'\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|'
    r'eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|'
    r'eighteenth|nineteenth|twentieth|\d+(?:st|nd|rd|th))\s+'
    r'(?=(?:[a-z-]+\s+){0,3}(?:action|movement|repetition|cycle|stroke|lift|swing|'
    r'jump|hop|throw|feed|hit|strike|cut|press|tap|beat|bounce|kick|punch|serve|'
    r'attempt|pull|push|recovery)\b)', re.I)

def interval(item):
    a,b=item.get('start'),item.get('end')
    return all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in (a,b)) and a<b


def phase_timing(event,length):
    row={**event}
    phases=row.get('phases',[]) or []
    notes=list(row.get('normalization_notes',[]))
    unresolved=list(row.get('unresolved_input_phases',[]))
    usable=[]
    for phase in phases:
        if isinstance(phase,dict) and phase.get('label') and interval(phase) and 0<=phase['start']<phase['end']<=length+.15:
            usable.append(phase)
        else:
            unresolved.append({'phase':phase,'reason':'Missing or invalid phase timing; original excerpt clock.'})
    # This is only a candidate search range, never a verified motion boundary.
    if ('start' not in row or 'end' not in row) and usable:
        row.setdefault('start',min(p['start'] for p in usable))
        row.setdefault('end',max(p['end'] for p in usable))
        notes.append('Missing parent time proposed from phase envelope; must be independently localized.')
    retained=[]
    for phase in usable:
        if interval(row) and row['start']<=phase['start']<phase['end']<=row['end']:
            retained.append(phase)
        else:
            unresolved.append({'phase':phase,'reason':'Phase is outside its parent; do not clip or widen intervals to hide the conflict.'})
    if unresolved:notes.append('Unresolved input phase observations retained separately for reinspection.')
    numbered=[]
    for phase in phases:
        match=re.fullmatch(r'(.+?)[_ -](\d+)',str(phase.get('label',''))) if isinstance(phase,dict) else None
        if match:numbered.append(match.group(1).lower())
    if len(numbered)>len(set(numbered)):
        notes.append('Numbered repeated phase labels may describe distinct operations; review their granularity.')
    row['phases']=retained
    if notes:row['normalization_notes']=list(dict.fromkeys(notes))
    if unresolved:row['unresolved_input_phases']=unresolved
    return row
def neutralize_ordinals(row):
    """Execution numbers are not model-authored facts; keep their original prose."""
    if row.get('kind') not in ('motion', 'gesture'):
        return
    for key in ('label', 'brief', 'detail'):
        value = row.get(key)
        if not isinstance(value, str):
            continue
        def replace(hit):
            following = value[hit.end():].split()[:4]
            if any(w.strip('.,').lower() in ('finger', 'toe', 'digit', 'rib') for w in following):
                return hit.group()
            return ''
        clean = ORDINAL.sub(replace, value)
        clean = re.sub(r'\ba (?=underarm\b|upward\b|overarm\b)', 'an ', clean)
        if clean != value:
            row.setdefault('model_ordinal_claims', {}).setdefault(key, value)
            row[key] = clean
def events(obj, mode, length, *, communication=False):
    rows = obj.get("events") if isinstance(obj,dict) else obj
    if not isinstance(rows,list):
        raise ValueError("events must be an array")
    kinds = ("motion","gesture","state") if mode=="visual" else ("speech","sound","music","ambience")
    if communication and mode=="visual":
        kinds+=("visible_speech","title_card")
    result = []
    for i, e in enumerate(rows):
        if not isinstance(e,dict) or e.get("kind") not in kinds:
            raise ValueError(f"events[{i}].kind must be one of {kinds}")
        required = ("actor","label","brief","detail") if mode=="visual" else ("actor","text","layer")
        for k in required:
            if not isinstance(e.get(k),str) or not e[k].strip():
                raise ValueError(f"events[{i}].{k} must be a nonempty string")
        if mode=="audio" and e["layer"] not in ("foreground","background","unknown"):
            raise ValueError(f"events[{i}].layer must be foreground, background or unknown")
        a,b = float(e["start"]),float(e["end"])
        if not (-.1 <= a < b <= length+.15 and b>0 and a<length):
            raise ValueError(f"events[{i}] range must be within 0 to {length:.3f}")
        row = {**e,"start":max(0,a),"end":min(length,b)}
        if mode=="visual":
            phases=[]
            for p in e.get("phases",[]) or []:
                if not isinstance(p,dict) or not isinstance(p.get("label"),str):
                    raise ValueError(f"events[{i}].phases must contain labelled intervals")
                low, high = float(p["start"]),float(p["end"])
                if not a-.15 <= low < high <= b+.15 or min(row["end"],high)<=max(row["start"],low):
                    raise ValueError(f"events[{i}].phases must lie inside parent")
                phase=dict(label=p["label"],start=max(row["start"],low),end=min(row["end"],high))
                if communication:
                    phase.update({key:p[key] for key in ("detail","frame_evidence","source_event_id","source_actor_id") if key in p})
                phases.append(phase)
            row["phases"] = phases
        result.append(row)
    return result
def english(value, visible_quotes=()):
    return english_with_quotes(value, visible_quotes)


def frame_evidence(row, frames):
    evidence = row.get("frame_evidence") or []
    valid = {}
    for item in evidence:
        if not isinstance(item, dict) or not english(item.get("observation")):
            continue
        index = str(item.get("frame_index"))
        if index in frames and row["start"] - .3 <= frames[index] <= row["end"] + .3:
            valid.setdefault(int(index), {"frame_index": int(index), "time": frames[index],
                                          "observation": item["observation"]})
    return [valid[key] for key in sorted(valid)]


def visual_events(obj, length, cast, *, strict=False, frames=None):
    roster={p["id"]:p["appearance"] for p in cast}
    rows=obj.get("events") if isinstance(obj,dict) else obj
    if not isinstance(rows,list):
        raise ValueError("Provide an events array.")
    def clock(raw):
        e=raw.copy()
        for field in ("start","end"):
            if field not in e and field+"_time" in e:
                e[field]=e.pop(field+"_time")
        return e
    normalized=[]
    for item in rows:
        e=clock(item)
        if not isinstance(e.get('sequence_group'),int) or isinstance(e.get('sequence_group'),bool):
            e.setdefault('source_sequence_group',e.get('sequence_group'))
            e['sequence_group']=None
            e['sequence_status']='unknown_order_group_not_inferred'
            e['requires_human_review']=True
            note='Sequence group was not supplied as an integer; the observation is retained without inventing an order.'
            if note not in e.setdefault('review_flags',[]):e['review_flags'].append(note)
        if not e.get("actor_id") or e["actor_id"] not in roster:
            desc=str(e.get("actor") or "")
            ids=set(re.findall(r"\bP[1-3]\b",desc+" "+str(e.get("label",""))))
            ids.update(k for k,s in roster.items() if s.lower() in desc.lower())
            e["actor_id"]=next(iter(ids)) if len(ids)==1 and ids.issubset(roster) else "unknown"
        if not isinstance(e.get("actor"),str) or not e["actor"].strip():
            e["actor"]=roster.get(e.get("actor_id"),"unidentified participant")
        if not e.get("activity"):
            e["activity"]="On-camera communication" if e.get("kind") in ("gesture","visible_speech") else "Physical activity"
        if e.get("kind") == "title_card":
            e.update(actor_id="screen", actor="on-screen title card", activity="Instructional presentation")
        if not strict and not e.get("brief") and e.get("label"):
            e["brief"]=e["label"]
        if e.get("kind")=="visible_speech" and not strict:
            if e.get("posture") not in POSTURES:
                e["posture"]="unclear"
            if isinstance(e.get("evidence"),list):
                e["evidence"]="; ".join(str(x) for x in e["evidence"] if isinstance(x,str))
            if not e.get("evidence"):
                e["evidence"]="No separate facial evidence supplied in this proposal."
            if e.get("label") in roster or not e.get("label"):
                e["label"]="Speak on camera"
        phases=[clock(p) for p in e.get("phases",[]) or [] if isinstance(p,dict)]
        e["phases"]=[p for p in phases if p.get("label") and "start" in p and "end" in p]
        if len(e["phases"])!=len(item.get("phases",[]) or []):
            e["phase_note"]="Incomplete phase data withheld"
        e=phase_timing(e,length)
        normalized.append(e)
    changes=normalize_groups(normalized)
    for row in normalized:
        if any(c['id']==row.get('id') for c in changes):
            row.setdefault('normalization_notes',[]).append('Sequence group labels normalized; relative order and equality preserved.')
    result=events(normalized,"visual",length,communication=True)
    quoted_text=[e.get('visible_text') for e in rows if e.get('visible_text')]
    frame_times = {str(ref["index"]): ref["time"] for ref in frames or [] if ref["kind"] == "image"}
    for row in result:
        for key in ("activity","actor","label","brief","detail"):
            if not english(row.get(key),quoted_text):
                raise ValueError(f"Provide {key} in English for every visual event.")
        allowed = {p["id"] for p in cast}|{"unknown"}
        if row["kind"] == "title_card":
            allowed.add("screen")
            if not isinstance(row.get("visible_text"), str) or not row["visible_text"].strip():
                raise ValueError("A title card needs its visible_text.")
        if row.get("actor_id") not in allowed:
            raise ValueError("Use an actor_id from the roster or unknown.")
        if any(not english(p["label"],quoted_text) for p in row["phases"]):
            raise ValueError("Write phase labels in English.")
        if frames is not None:
            for key in ("body_parts", "movement_roles"):
                value = row.get(key)
                row[key] = list(dict.fromkeys(x for x in value if english(x))) if isinstance(value, list) else []
            for item in [row, *row["phases"]]:
                item["frame_evidence"] = frame_evidence(item, frame_times)
        if row["kind"]=="visible_speech" and (row.get("posture") not in POSTURES or not english(row.get("evidence"))):
            raise ValueError("Visible speech requires posture and English facial evidence.")
        neutralize_ordinals(row)
    return result


def audio_events(obj, length):
    raw=obj.get("events") if isinstance(obj,dict) else obj
    if not isinstance(raw,list):
        raise ValueError("Provide an events array.")
    prepared=[]
    for v in raw:
        e=v.copy()
        for key,alias in (("actor","speaker"),("kind","type"),("start","start_time"),("end","end_time"),("text","transcript")):
            if key not in e and alias in e:
                e[key]=e[alias]
        if e.get('start') is None or e.get('end') is None:
            e.setdefault('model_time_fields',{k:e.get(k) for k in ('start','end')})
            e['start']=0.;e['end']=length
            e['observation_window_local']=[0.,length]
            e['timing_status']='unknown_model_boundaries_observation_window_only'
            e['timing_note']='Start/end bound the observation window only, not measured speech or sound boundaries.'
            e['requires_human_review']=True
            note='Audio event boundaries were not supplied; timing remains unknown within the observation window.'
            if note not in e.setdefault('review_flags',[]):e['review_flags'].append(note)
        if not e.get("actor"):
            e["actor"]="unidentified voice" if e.get("kind")=="speech" else "unidentified source"
        e.setdefault("label",e.get("kind"))
        if not e.get('layer'):
            e['layer']='unknown'
            e['layer_status']='not_supplied_by_model'
            e.setdefault('review_flags',[]).append('Foreground/background layer was not supplied; retained as unknown.')
        if e.get('kind') in ('music','sound','ambience') and not english(e.get('text')) and english(e.get('label')):
            if e.get('text'):
                e['original_non_speech_text']=e['text']
                e.setdefault('review_flags',[]).append('Source-language text retained separately from the acoustic description.')
            e['text']=e['label']
            e['english']=e['label']
        if not e.get("text") and e.get("kind") in ("music","sound","ambience"):
            e["text"]=e["label"] or e["kind"]
        prepared.append(e)
    rows=events(prepared,"audio",length)
    for e in rows:
        if not english(e["actor"]) or not english(e.get("label")) or (e["kind"]!="speech" and not english(e["text"])):
            raise ValueError("Use English for audio descriptors. Only verbatim speech uses the original language.")
    return rows
