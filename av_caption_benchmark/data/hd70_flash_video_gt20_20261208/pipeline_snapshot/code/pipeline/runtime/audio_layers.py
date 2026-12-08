"""Restored sustained layer review; protected speech and impacts are retained."""
import copy, json
from concurrent.futures import ThreadPoolExecutor
from .io_utils import write_json
from .media import reference, wav_slice
from .validation import audio_events
from .annotations import audio_check, template

def apply_review(previous, review, duration):
    originals = audio_events(previous, duration)
    background = [e for e in originals if e['kind'] in ('music', 'ambience')]
    layers = {e['id']: e for e in background}
    if len(layers) != len(background):
        raise ValueError('Sustained layers require distinct IDs within this review.')
    updates = review.get('layers', [])
    if len(updates) != len(layers) or {e.get('id') for e in updates} != set(layers):
        raise ValueError('Return each supplied sustained-layer ID once; do not delete an existing layer.')
    normalized = audio_events({'events': updates}, duration)
    for e in normalized:
        if e['kind'] != layers[e['id']]['kind']:
            raise ValueError('Retain the existing sustained-layer kind.')
    added = audio_events({'events': review.get('additional_sounds', [])}, duration)
    if any(e['kind'] != 'sound' or e['layer'] != 'foreground' for e in added):
        raise ValueError('Additional events must be distinct foreground non-speech sounds, not speech or musical beats.')
    # The acoustic description is required and validated above. A separate
    # evidence paraphrase is useful but is not independent verification; missing
    # that redundant field must not discard an otherwise valid audio response.
    replacements = {e['id']: e for e in normalized}
    # Independent speech-turn requests may reuse the same local A-number as a
    # background layer. IDs are finalized only at export, so never replace a
    # protected speech/foreground record merely because its local ID collides.
    result = [copy.deepcopy(replacements[e['id']] if e['kind'] in ('music', 'ambience') else e)
              for e in originals]
    used = {e['id'] for e in result}
    for i, e in enumerate(added, 1):
        key = f'AL{i:04}'
        while key in used:
            key += '_new'
        result.append({**copy.deepcopy(e), 'id': key}); used.add(key)
    return {'events': result}


def refine(root, wav, duration, previous, jobs, *, request):
    rows = audio_check(previous, duration)
    layers = [e for e in rows if e['kind'] in ('music', 'ambience')]
    if not layers:
        return previous
    root = root / 'audio_layers'
    root.mkdir(parents=True, exist_ok=True)
    base = template('audio') + '\n' + template('audio_layers')
    def local(index):
        lo = max(0., duration * index / 3 - .35)
        hi = min(duration, duration * (index + 1) / 3 + .35)
        folder = root / f'part{index:02}'
        folder.mkdir(exist_ok=True)
        clip = folder / 'audio.wav'
        wav_slice(wav, clip, lo, hi)
        msg = base + f'\nIndependent audio-only excerpt, duration {hi-lo:.6f} seconds. Use LOCAL timestamps. Return non-speech events only. A crop boundary does not establish an acoustic onset or offset.'
        def check(obj):
            parsed = audio_check(obj, hi-lo)
            if any(e['kind'] == 'speech' for e in parsed):
                raise ValueError('This pass covers non-speech audio only.')
        observed = request(folder, 'listen', msg, [reference('audio', clip)], check)
        return {'source_range': [lo, hi], 'events': [
            {**e, 'start': round(e['start']+lo, 5), 'end': round(e['end']+lo, 5)}
            for e in audio_check(observed, hi-lo)]}
    with ThreadPoolExecutor(min(2, jobs)) as pool:
        observations = list(pool.map(local, range(3)))
    msg = template('audio_layers') + f'\nThis is the COMPLETE audio recording, duration {duration:.6f} seconds, with SOURCE timestamps.'
    msg += '\nRe-listen to consolidate the independent, fallible excerpt observations below. Preserve one record per sustained layer, describing its internal acoustic evolution in text. Repeated descriptions from overlapping crops are not repeated sounds. Existing foreground events are separately verified and must not be duplicated or rewritten. Speech is immutable in this pass. Do not infer onset/offset from a crop boundary.'
    msg += '\nReturn every existing music/ambience ID exactly once in layers, keeping its ID and kind. additional_sounds contains only distinct foreground sounds missing from the protected events, otherwise []. No speech records. In each layer use text and english for the same full acoustic description, not just a genre label. Uncertain source causes must remain uncertain. The evidence field is REQUIRED for every returned record: describe the heard acoustic observations, not the JSON schema.'
    msg += '\nExisting sustained layers:\n' + json.dumps(layers, ensure_ascii=False)
    msg += '\nProtected foreground non-speech events:\n' + json.dumps([e for e in rows if e['kind']=='sound'], ensure_ascii=False)
    msg += '\nIndependent observations:\n' + json.dumps(observations, ensure_ascii=False)
    msg += '\nRequired JSON format (replace the placeholders using the recording; all fields shown are required):\n'+json.dumps({
        'layers':[{'id':'existing layer ID','kind':'music or ambience','actor':'unassigned sound source',
                   'label':'English acoustic label','text':'Complete English description of the heard progression',
                   'english':'Same complete English description','layer':'background','start':0.,'end':duration,
                   'evidence':'Specific audible textures and changes supporting the description'}],
        'additional_sounds':[]})
    review = request(root, 'reconcile', msg, [reference('audio', wav)],
                           lambda obj: apply_review(previous, obj, duration))
    result = apply_review(previous, review, duration)
    write_json(root.parent / 'audio_layer_audit.json', {
        'method': 'three_independent_audio_excerpts_and_whole_recording_relisten',
        'speech_and_previous_foreground_immutable': True,
        'previous_layers': layers, 'independent_observations': observations,
        'review': review, 'events': result['events']})
    return result
