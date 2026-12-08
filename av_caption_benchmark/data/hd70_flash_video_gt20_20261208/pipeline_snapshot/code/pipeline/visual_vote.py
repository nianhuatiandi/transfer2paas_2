"""Match two visual inventories and individually verify their unmatched observations and disputes."""

from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
from pathlib import Path

import av

from runtime import annotations, visual_reviewer, visual_profile, grouped_visual_review
from runtime.api import describe_request, execute
from runtime.config import PROMPTS
from runtime.io_utils import file_hash, object_hash, parse_completed_model_json, read_json, write_json
from runtime.media import ffmpeg_path, reference, run_ffmpeg
from runtime.validation import interval


VOTE_PROMPT = PROMPTS / 'shotwise_caption/visual_vote.txt'
DISPUTE_PROMPT = PROMPTS / 'shotwise_caption/visual_dispute.txt'
PADDING_SECONDS = 3.0
VISUAL_RUNS = 2


def collect_visual_trial(observe, group, folder, refs, terms, reuse, granularity):
    """Keep the two complete visual runs independently, without another full-video retry."""
    return observe(group, folder / 'try_01', refs, terms, reuse, granularity)


def narrative_rows(events):
    fields = ('id', 'actor_id', 'actor', 'shot_id', 'kind', 'start', 'end', 'label', 'brief', 'detail',
              'visible_text', 'posture', 'evidence')
    return [{field: event[field] for field in fields if field in event} for event in events]


def vote_rows(result):
    return result.get('events') if isinstance(result, dict) else result


def support_pairs(row):
    return [(group[0], identifier) for group in row['support'] for identifier in group[1:]]


def verify_vote(result, trials, duration):
    rows = vote_rows(result)
    if not isinstance(rows, list):
        raise ValueError('Visual voting requires an events list.')
    trial_events = {(t['trial'], event['id']): event for t in trials for event in t['events']}
    cast = {person['id']: person for person in trials[0]['people']}
    used = set()
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not interval(row) or not 0 <= row['start'] < row['end'] <= duration + .001:
            raise ValueError('Voted events must have valid source-clock intervals.')
        support = row.get('support')
        if not isinstance(support, list) or not support or any(not isinstance(group, list) or len(group) < 2
                                               or type(group[0]) is not int or any(not isinstance(item, str) for item in group[1:])
                                               for group in support):
            raise ValueError('Voting support must contain [trial number, event ID] pairs.')
        pairs = support_pairs(row)
        if len(set(pairs)) != len(pairs) or any(pair not in trial_events for pair in pairs):
            raise ValueError('Use unique, existing visual event references.')
        events = [trial_events[pair] for pair in pairs]
        if (len({event['shot_id'] for event in events}) != 1 or row.get('shot_id') != events[0]['shot_id']
                or row['start'] < min(event['start'] for event in events) - .001
                or row['end'] > max(event['end'] for event in events) + .001):
            raise ValueError('A voted event must use its supporting shot and time span.')
        actor = row.get('actor_id')
        if not isinstance(actor, str) or (actor not in cast and actor not in ('unknown', 'screen')):
            raise ValueError('Use a known cast ID or an explicit unknown actor.')
        # Reject exact duplicates without merging genuinely separate phases in a compound source row.
        identity = (actor, row['start'], row['end'], str(row.get('label', '')).casefold())
        if identity in used:
            raise ValueError('The same visual observation was listed twice.')
        used.add(identity)
        disputes = row.get('disputes')
        if not isinstance(disputes, list):
            raise ValueError('Each event needs a disputes list.')
        for dispute in disputes:
            if (not isinstance(dispute, dict) or not interval(dispute)
                    or not 0 <= dispute['start'] < dispute['end'] <= duration + .001
                    or not isinstance(dispute.get('question'), str) or not dispute['question'].strip()):
                raise ValueError('Each dispute needs a question and a valid source interval.')
            options = dispute.get('alternatives')
            if not isinstance(options, list) or not options or any(not isinstance(option, str) or not option.strip() for option in options):
                raise ValueError('Provide the reported description of the disputed detail.')
        normalized = {**row, 'id': f'V{number:04}', 'actor': cast.get(actor, {}).get('appearance', actor)}
        annotations.visual_check({'events': [normalized]}, duration, list(cast.values()))


def candidates_including_unmatched(result, trials):
    rows = list(vote_rows(result))
    covered = {pair for row in rows for pair in support_pairs(row)}
    cast = {person['id']:person['appearance'] for person in trials[0]['people']}
    for trial in trials:
        number = trial['trial']
        for event in trial['events']:
            if (number, event['id']) in covered:
                continue
            actor = event['actor_id']
            if number != 1 and cast.get(actor) != event.get('actor') and actor != 'screen':
                actor = 'unknown'
            rows.append({**event,'actor_id':actor,'support':[[number,event['id']]],'disputes':[]})
    return rows


def review_window(dispute, duration):
    return max(0.0, round(dispute['start'] - PADDING_SECONDS, 6)), min(duration, round(dispute['end'] + PADDING_SECONDS, 6))


def detail_frames(video, folder, dispute, start, end):
    first = max(start, dispute['start'] - .1)
    last = min(end, dispute['end'] + .4)
    spacing = max(1/30, (last-first)/39)
    next_time = first
    frames = []
    with av.open(str(video)) as container:
        starts = [float(stream.start_time*stream.time_base) for stream in container.streams if stream.start_time is not None]
        origin = container.start_time/av.time_base if container.start_time is not None else min(starts, default=0.0)
        for number, frame in enumerate(container.decode(video=0)):
            if frame.time is None:
                continue
            time = frame.time-origin
            if time > last+.0001:
                break
            if time+.0001 < next_time:
                continue
            image = folder / 'frames' / f'{number:06}.jpg'
            image.parent.mkdir(exist_ok=True)
            if not image.is_file():
                temporary = image.with_name(image.stem+'.part.jpg')
                frame.to_image().save(temporary, quality=94, subsampling=0)
                temporary.replace(image)
            frames.append(reference('image', image, index=number, time=round(time-start,6), shot_id='dispute'))
            next_time = time+spacing
    return frames


def review_dispute(folder, video, event, dispute, events, duration, provider, key):
    start, end = review_window(dispute, duration)
    folder.mkdir(parents=True, exist_ok=True)
    excerpt = folder / 'excerpt.mp4'
    if not excerpt.is_file():
        temporary = folder / 'excerpt.part.mp4'
        run_ffmpeg(ffmpeg_path(), '-v', 'error', '-ss', f'{start:.6f}', '-i', video, '-t', f'{end-start:.6f}',
                   '-map', '0:v:0', '-an', '-c:v', 'libx264', '-threads', '2', '-preset', 'fast', '-crf', '17',
                   '-movflags', '+faststart', '-y', temporary)
        temporary.replace(excerpt)
    nearby = [row for row in events if row['id'] != event['id'] and row['end'] > start and row['start'] < end]
    target = {field:event[field] for field in ('id', 'actor_id', 'kind', 'start', 'end')}
    if 'actor' in event:
        target['actor'] = event['actor']
    point = {field:dispute[field] for field in ('question','start','end')}
    review_type = dispute.get('review_type','detail')
    if review_type == 'presence':
        target['proposed_action'] = event['brief']
    task = {'event_id': event['id'], 'actor_id': event['actor_id'], 'target_event': target, 'review_type':review_type,
            'disputed_point': point, 'source_window_start': start, 'source_window_end': end,
            'nearby_actions': narrative_rows(nearby)}
    prompt = DISPUTE_PROMPT.read_text(encoding='utf-8') + '\nSOURCE OBSERVATIONS:\n' + json.dumps(task, ensure_ascii=False)
    media = [reference('video', excerpt, fps=10), *detail_frames(video, folder, dispute, start, end)]
    if visual_reviewer.provider() is not None:
        prompt, media, provider = visual_reviewer.adapt(folder, excerpt, media[1:], task, prompt)
        key = os.environ[provider['api_key_env']]
    descriptor = describe_request('visual_dispute', prompt, media, provider, {'input_sha256': object_hash(task)})

    def validate(value):
        if not isinstance(value, dict) or value.get('event_id') != event['id'] or value.get('status') not in ('resolved', 'unresolved'):
            raise ValueError('Dispute response must identify the target and its resolution status.')
        keep = value.get('keep_event')
        if not isinstance(keep, bool) or (review_type == 'detail' and not keep):
            raise ValueError('A detail review keeps the shared action; a presence review must decide whether to keep it.')
        if review_type == 'presence' and keep and value['status'] != 'resolved':
            raise ValueError('An observation reported by only one trial requires a confirmed presence review.')
        required = ('final_label','final_observation','evidence') if keep else ('evidence',)
        if any(not isinstance(value.get(field), str) or not value[field].strip() for field in required):
            raise ValueError('Provide evidence and final wording for retained observations.')

    print(f'Visual review {folder.name}: {start:.3f}–{end:.3f} s', flush=True)
    try:
        resolution = execute(folder, descriptor, prompt, media, provider, lambda: key, validate)
        reply = folder
    except RuntimeError:
        checkpoint = folder / 'metadata.json'
        prior = read_json(checkpoint) if checkpoint.is_file() else {}
        if (prior.get('signature') != descriptor['signature'] or prior.get('http_status') != 200
                or prior.get('finish_reason') != 'stop' or prior.get('status') != 'failed'):
            raise
        reply = folder / 'retry_once'
        retry_prompt = prompt + f'\nFor this response the only permitted event_id is {event["id"]}. Copy this exact ID from the target.\n'
        retry = describe_request('visual_dispute', retry_prompt, media, provider, {'input_sha256': object_hash(task)})
        resolution = execute(reply, retry, retry_prompt, media, provider, lambda: key, validate)
    return {**resolution, 'review_type':review_type, 'dispute': dispute, 'source_window_seconds': [start, end],
            'nearby_action_ids': [row['id'] for row in nearby], 'folder': folder.name,
            'response_path': reply.relative_to(folder.parent).as_posix()+'/response.txt'}


def recover_vote_serialization(folder, descriptor, validate):
    metadata = folder / 'metadata.json'
    raw = folder / 'response.txt'
    if not metadata.is_file() or not raw.is_file():
        return
    prior = read_json(metadata)
    if prior.get('status') != 'failed' or prior.get('finish_reason') != 'stop' or prior.get('signature') != descriptor['signature']:
        return
    try:
        value, _ = parse_completed_model_json(raw.read_text(encoding='utf-8'), 'stop')
        validate(value)
    except ValueError:
        return
    write_json(folder / 'original_validation_failure.json', prior)
    write_json(folder / 'result.json', value)
    recovered = {**prior, 'status':'complete', 'revalidated_completed_response':True,
                 'result_sha256':file_hash(folder / 'result.json')}
    recovered.pop('error', None)
    write_json(metadata, recovered)


def vote_and_resolve(out, video, duration, observations, provider, key):
    if len(observations) != VISUAL_RUNS:
        raise ValueError('Visual voting needs two complete observations.')
    if visual_profile.provider():
        provider=visual_profile.provider()
        key=os.environ[provider['api_key_env']]
    trials = []
    for index, observation in enumerate(observations, 1):
        people, visual = annotations.source_events(observation)
        trials.append({'trial': index, 'people': people, 'events': narrative_rows(visual['events'])})
    folder = out / 'visual_vote'
    prompt = VOTE_PROMPT.read_text(encoding='utf-8') + '\nSOURCE OBSERVATIONS:\n' + json.dumps(trials, ensure_ascii=False)
    vote_provider = {**provider, 'extra_body': {**provider['extra_body'], 'temperature': 0.0}}
    descriptor = describe_request('visual_vote', prompt, [], vote_provider, {'trials_sha256': object_hash(trials)})
    def validate(result):
        verify_vote(result, trials, duration)

    recover_vote_serialization(folder, descriptor, validate)
    decision = execute(folder, descriptor, prompt, [], vote_provider, lambda: key, validate)

    cast = trials[0]['people']
    actors = {person['id']:person['appearance'] for person in cast}
    events = []
    pending = []
    rows = candidates_including_unmatched(decision, trials)
    for number, row in enumerate(sorted(rows, key=lambda item: item['start']), 1):
        event = {**row, 'id': f'V{number:04}', 'actor': actors.get(row['actor_id'], row.get('actor',row['actor_id']))}
        disputes = [{**dispute, 'review_type':'detail'} for dispute in event.pop('disputes')]
        events.append(event)
        if len({trial for trial, _ in support_pairs(row)}) == 1:
            disputes = [{'review_type':'presence','question':'Does the proposed visual action occur in this interval?',
                         'start':event['start'],'end':event['end']}]
        for index, dispute in enumerate(disputes, 1):
            pending.append((event, dispute, folder / 'disputes' / f'{event["id"]}_{index:02}'))

    resolutions = []
    if pending and visual_profile.provider():
        resolutions=grouped_visual_review.review(folder,video,events,pending,duration,
                                                 visual_profile.provider(),key,narrative_rows)
    elif pending:
        with ThreadPoolExecutor(max_workers=min(4, len(pending))) as pool:
            resolutions = list(pool.map(lambda item: review_dispute(item[2], video, item[0], item[1], events,
                                                                     duration, vote_provider, key), pending))
    final_events = copy.deepcopy(events)
    by_id = {event['id']:event for event in final_events}
    resolved_text = {}
    for resolution in resolutions:
        if resolution['keep_event']:
            resolved_text.setdefault(resolution['event_id'], []).append(resolution)
    for event_id, replacements in resolved_text.items():
        current = by_id[event_id]
        current['label'] = replacements[0]['final_label']
        current['brief'] = replacements[0]['final_observation']
        current['detail'] = ' '.join(dict.fromkeys(row['final_observation'] for row in replacements))
    excluded = {resolution['event_id'] for resolution in resolutions if not resolution['keep_event']}
    final_events = [event for event in final_events if event['id'] not in excluded]
    write_json(folder / 'adjudication.json', {'visual_runs':VISUAL_RUNS, 'padding_seconds': PADDING_SECONDS,
                                             'review_mode':'grouped_10s' if visual_profile.provider() else 'individual_padded',
                                             'review_model':provider['model'] if visual_profile.provider() else (visual_reviewer.provider() or provider)['model'],
                                             'reviewed_count': len(resolutions), 'excluded_event_ids': sorted(excluded),
                                             'resolutions': resolutions})
    return cast, {'events': final_events, 'concurrent_pairs': [], 'uncertainties': [row['final_observation'] for row in resolutions
                                                                                  if row['keep_event'] and row['status'] == 'unresolved']}
