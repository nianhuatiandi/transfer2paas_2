"""Shared per-audio-event review and evidence rules for fusion."""

import json
import math
from pathlib import Path
import re

from runtime.api import describe_request, execute
from runtime.io_utils import object_hash, write_json


REVIEW_PROMPT = Path(__file__).resolve().parents[1] / 'prompt/shotwise_caption/av_event_review.txt'
OUTPUT_CONTRACT = '\n\nEND OF OBSERVATION DATA. OUTPUT CONTRACT:\n'
ASSOCIATION_STATUSES = ('action_linked', 'scene_context', 'standalone', 'unresolved')

# The original merge prompts assume the soundtrack relates to the scene.
# Keep their output format and replace that premise for this pilot.
ORIGINAL_AUDIO_PREMISES = (
    'Task premise: the audio is relevant',
    "For this task, assume the recording's audio is relevant",
    'Use the dataset premise and combined audiovisual context',
    '- Apply the related-audio premise',
)


def validate_review(result, audio_ids, visual_ids, duration):
    rows = result.get('audio_reviews') if isinstance(result, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('audio_reviews must be a list of objects')
    found = [row.get('audio_id') for row in rows]
    if any(not isinstance(aid, str) for aid in found) or len(found) != len(audio_ids) or set(found) != audio_ids:
        raise ValueError('Every supplied audio ID must appear exactly once')

    for row in rows:
        aid = row['audio_id']
        evidence = row.get('evidence')
        association = row.get('association_status')
        if association not in ASSOCIATION_STATUSES:
            raise ValueError(f'{aid}: invalid association_status')
        if row.get('source_status') not in ('visible', 'offscreen', 'unresolved'):
            raise ValueError(f'{aid}: invalid source_status')
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError(f'{aid}: evidence is required')
        actions = row.get('actions')
        if not isinstance(actions, list):
            raise ValueError(f'{aid}: actions must be a list')
        if bool(actions) != (association == 'action_linked'):
            raise ValueError(f'{aid}: only action_linked events must have actions')
        for action in actions:
            if not isinstance(action, dict) or 'visual_id' not in action:
                raise ValueError(f'{aid}: action must include a visual_id or null')
            vid = action['visual_id']
            if vid is not None and (not isinstance(vid, str) or vid not in visual_ids):
                raise ValueError(f'{aid}: unknown visual ID {vid!r}')
            start, end = action.get('start'), action.get('end')
            if any(type(value) not in (int, float) or not math.isfinite(value) for value in (start, end)):
                raise ValueError(f'{aid}: action times must be finite seconds')
            if not 0 <= start <= end <= duration + 0.001:
                raise ValueError(f'{aid}: action time outside the clip')
            description = action.get('action')
            if not isinstance(description, str) or not description.strip():
                raise ValueError(f'{aid}: visible action description is required')
            if action.get('role') not in ('sound_source', 'concurrent', 'response'):
                raise ValueError(f'{aid}: invalid action role')
            if not isinstance(action.get('timing_conflict'), bool):
                raise ValueError(f'{aid}: timing_conflict must be boolean')


def reviewed_fusion_prompt(before_contract, contract, review, *, english_only=False):
    def remove_original_premise(text):
        return ''.join(line for line in text.splitlines(keepends=True)
                       if not line.startswith(ORIGINAL_AUDIO_PREMISES)).replace(
            'describe its relevant scene role', 'describe the sound and any scene role supported by evidence')

    context = '\n\nPER-AUDIO EVENT REVIEW (fallible observations from the original source):\n'
    context += json.dumps(review, ensure_ascii=False, allow_nan=False)
    context += (
        '\nEach sound may be independent of both the picture and the scene. Preserve every supplied audio ID, '
        'time range and transcript in all cases. For scene_context, standalone and unresolved, return an empty '
        'matches list, state the reason, and keep any Storyline citation for that sound audio-only in both '
        'languages. State a scene role only when evidenced. Keep any nearby visual action in its own clause '
        'with its own citation. For action_linked, use audiovisual evidence to distinguish sound sources, '
        'meaningful concurrent actions and responses. Preserve timing uncertainty for any match with a '
        'material timing conflict. A plausible candidate or shared timing alone leaves the link unsupported.'
    )
    prompt = remove_original_premise(before_contract) + context + OUTPUT_CONTRACT + remove_original_premise(contract)
    if english_only:
        prompt = ''.join(line for line in prompt.splitlines(keepends=True) if not line.startswith((
            'CHINESE DISPLAY WITHIN', 'After the complete four English sections',)))
        replacements = {
            'an audio-only citation in both languages': 'an audio-only citation',
            'audio-only in both languages': 'audio-only',
            ' and their Chinese display as requested': '',
            ' Do not translate or repeat its JSON in Chinese Display.': '',
            ' and Chinese Storyline': ' Storyline',
            ' or their Chinese equivalents': '',
            ' The Chinese display preserves asserted relations and keeps standalone audio standalone.': '',
            '; then ## Chinese Display with their faithful translations': '',
            'Preserve that same bracket group in Chinese. ': '',
            ' Keep the same ordinary-language policy in the Chinese display.': '',
        }
        for original, replacement in replacements.items():
            prompt = prompt.replace(original, replacement)
        prompt += '\nWrite only the JSON relation block and the four English sections. Keep verbatim speech and screen text in their original language.\n'
    return prompt


def audit_independent_audio(relations, review, english, chinese):
    independent = {row['audio_id'] for row in review['audio_reviews']
                   if row['association_status'] != 'action_linked'}
    rows = relations.get('audio_links', []) if isinstance(relations, dict) else []
    errors = []
    if isinstance(rows, list):
        for row in rows:
            aid = row.get('audio_id') if isinstance(row, dict) else None
            if isinstance(aid, str) and aid in independent and row.get('matches'):
                errors.append(f'{aid}: audio without an established link has visual matches')
    for language, caption in (('English', english), ('Chinese', chinese)):
        sections = re.split(r'^## [^\n]+\n', caption, maxsplit=2, flags=re.M)
        storyline = sections[1] if len(sections) > 1 else ''
        for bracket in re.findall(r'\[([^\]]+)\]', storyline):
            if re.search(r'\bV\d{4}\b', bracket):
                paired = independent.intersection(re.findall(r'\bA\d{4}\b', bracket))
                errors.extend(f'{aid}: audio without an established link has a paired {language} citation'
                              for aid in sorted(paired))
    return errors


def review_events(out, visual, audio, duration, shots, media, provider, key):
    audio_ids = {event['id'] for event in audio['events']}
    visual_ids = {event['id'] for event in visual['events']}
    if audio_ids:
        observations = {'duration_seconds': duration, 'shots': shots,
                        'audio_events': audio['events'], 'visual_events': visual['events']}
        prompt = REVIEW_PROMPT.read_text(encoding='utf-8') + '\nSOURCE OBSERVATIONS:\n'
        prompt += json.dumps(observations, ensure_ascii=False, allow_nan=False)
        provenance = {'source_sha256': media[0]['sha256'], 'observations_sha256': object_hash(observations)}
        descriptor = describe_request('av_event_review', prompt, media, provider, provenance)
        print(f'Joint review: {len(audio_ids)} audio events', flush=True)
        review = execute(out / 'av_event_review', descriptor, prompt, media, provider, lambda: key,
                         lambda result: validate_review(result, audio_ids, visual_ids, duration))
    else:
        review = {'audio_reviews': []}
    write_json(out / 'av_event_review.json', review)
    return review
