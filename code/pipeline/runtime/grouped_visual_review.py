"""Group visual disputes into <=10s video/image windows with exact issue coverage."""
import copy
import json
import math
from pathlib import Path
import av
from .api import describe_request, execute
from .io_utils import file_hash, object_hash, read_json, write_json
from .media import reference
from .review_video import prepare_video

PROMPT = Path(__file__).resolve().parents[2] / 'prompt/shotwise_caption/visual_grouped_dispute.txt'
VIDEO_PROMPT = PROMPT.with_name('visual_grouped_video_dispute.txt')


def active_prompt(provider):
    mode=provider['review_input']
    if mode not in ('native_silent_video','timestamped_images'):raise ValueError('Unknown grouped review input')
    return VIDEO_PROMPT if mode=='native_silent_video' else PROMPT


def make_plan(issues, duration, maximum=10., overlap=3.):
    if duration <= 0 or not 0 <= overlap < maximum:
        raise ValueError('Invalid review window settings')
    windows=[]; start=0.
    while True:
        end=min(duration,start+maximum)
        windows.append({'id':f'G{len(windows)+1:03}','start':round(start,6),'end':round(end,6),'issues':[]})
        if end>=duration-1e-6:break
        start+=maximum-overlap
    coverage=[]
    for issue in issues:
        lo,hi=issue['disputed_point']['start'],issue['disputed_point']['end']
        if not 0<=lo<hi<=duration+.001:raise ValueError('Invalid dispute interval')
        # Long events are checked throughout; no single midpoint is substituted for them.
        spans=[]; cursor=lo
        while cursor<hi-1e-6:
            spans.append((cursor,min(hi,cursor+maximum)));cursor=spans[-1][1]
        for n,(a,b) in enumerate(spans,1):
            eligible=[w for w in windows if w['start']<=a+1e-6 and w['end']>=b-1e-6]
            if not eligible:
                left=max(0.,min(duration-maximum,(a+b-maximum)/2))
                window={'id':f'G{len(windows)+1:03}','start':round(left,6),
                        'end':round(min(duration,left+maximum),6),'issues':[]}
                windows.append(window);eligible=[window]
            padded=(max(0.,a-3),min(duration,b+3))
            def rank(w):
                return (max(0.,min(w['end'],padded[1])-max(w['start'],padded[0])),
                        -abs(w['start']+w['end']-a-b),-w['start'])
            owner=max(eligible,key=rank);piece=copy.deepcopy(issue)
            piece['review_scope']={'start':a,'end':b}
            if len(spans)>1:
                piece.update(issue_id=f'{issue["issue_id"]}__part{n:02}',fragment_of=issue['issue_id'])
                piece['disputed_point'].update(start=a,end=b)
            owner['issues'].append(piece)
            coverage.append({'issue_id':issue['issue_id'],'fragment_id':piece['issue_id'],
                             'window_id':owner['id'],'review_scope':[a,b],
                             'missing_left_context_seconds':max(0.,owner['start']-padded[0]),
                             'missing_right_context_seconds':max(0.,padded[1]-owner['end'])})
    return [w for w in windows if w['issues']],coverage


def sample(video, folder, duration, fps):
    frames=[]
    with av.open(str(video)) as container:
        stream=container.streams.video[0]
        origin=float(stream.start_time*stream.time_base) if stream.start_time is not None else 0.
        for index,frame in enumerate(container.decode(stream)):
            if frame.pts is None:raise ValueError('Missing source-frame timestamp')
            stamp=float(frame.pts*frame.time_base)-origin
            if stamp>=duration-1e-6:break
            if stamp+1e-6<len(frames)/fps:continue
            path=folder/'frames'/f'{index:06}.jpg';path.parent.mkdir(parents=True,exist_ok=True)
            if not path.exists():
                temp=path.with_suffix('.part.jpg');frame.to_image().save(temp,quality=94,subsampling=0);temp.replace(path)
            frames.append(reference('image',path,index=index,time=round(stamp,6),source_time=round(stamp,6),
                                    shot_id='processing_video',width=frame.width,height=frame.height))
    if not frames:raise ValueError('No visual review frames')
    return frames


def validate(value, task, frames=None):
    if not isinstance(value,dict) or value.get('window_id')!=task['window_id']:
        raise ValueError('Wrong review window ID')
    expected={i['issue_id']:i for i in task['issues']};seen=set();rows=value.get('resolutions')
    if not isinstance(rows,list) or len(rows)!=len(expected):raise ValueError('Review issue coverage mismatch')
    for row in rows:
        identifier=row.get('issue_id') if isinstance(row,dict) else None
        if identifier not in expected or identifier in seen:raise ValueError('Unknown/duplicate review issue')
        seen.add(identifier);issue=expected[identifier];keep=row.get('keep_event')
        if row.get('event_id')!=issue['event_id'] or row.get('status') not in ('resolved','unresolved'):
            raise ValueError('Invalid review identity/status')
        if type(keep) is not bool or (issue['review_type']=='detail' and not keep):raise ValueError('Invalid keep decision')
        if issue['review_type']=='presence' and keep and row['status']!='resolved':raise ValueError('Presence must be confirmed')
        for field in ('final_label','final_observation','evidence'):
            text=row.get(field)
            if not isinstance(text,str) or ((keep or field=='evidence') and not text.strip()):raise ValueError('Missing review wording')
            if not keep and field!='evidence' and text:raise ValueError('Excluded action has replacement wording')
            if any('\u4e00'<=c<='\u9fff' for c in text):raise ValueError('Review must use English')
        stamps=row.get('evidence_times')
        if not isinstance(stamps,list) or len(stamps)>6:raise ValueError('Invalid evidence timestamps')
        for t in stamps:
            if type(t) not in (int,float) or not math.isfinite(t):
                raise ValueError('Invalid evidence timestamp')
            if frames is None:
                lo,hi=task['video_clock']['evidence_time_bounds']
                if not lo<=t<hi:raise ValueError('Evidence must use the processing clock inside the supplied video')
            elif not frames or min(abs(t-f['time']) for f in frames)>.001:
                raise ValueError('Evidence must cite supplied frame timestamps')


def normalize_evidence_times(value, frames):
    """Canonicalize only unambiguous frame references within 25ms at 10 FPS."""
    result=copy.deepcopy(value);changes=[];times=[f['time'] for f in frames]
    if not isinstance(result,dict) or not isinstance(result.get('resolutions'),list) or not times:
        return result,changes
    for row in result['resolutions']:
        if not isinstance(row,dict) or not isinstance(row.get('evidence_times'),list):continue
        for index,stamp in enumerate(row['evidence_times']):
            if type(stamp) not in (int,float) or not math.isfinite(stamp):continue
            nearest=sorted(times,key=lambda t:abs(t-stamp));distance=abs(nearest[0]-stamp)
            # At most one quarter of a 10 FPS interval. Ambiguous references stay invalid.
            if .001<distance<=.025 and (len(nearest)==1 or abs(nearest[1]-stamp)>.025):
                row['evidence_times'][index]=nearest[0]
                changes.append({'issue_id':row.get('issue_id'),'field':f'evidence_times[{index}]',
                                'raw_time':stamp,'supplied_frame_time':nearest[0],'difference_seconds':distance})
    return result,changes


def validate_with_frame_references(value, task, frames, folder):
    normalized,changes=normalize_evidence_times(value,frames)
    validate(normalized,task,frames)
    if changes:
        write_json(folder/'evidence_time_normalization.json',{'changes':changes,
                   'maximum_tolerance_seconds':.025,'unambiguous_nearest_supplied_frame_only':True,
                   'raw_response_preserved':True,'event_boundaries_and_descriptions_changed':False,
                   'model_calls':0,'normalizer_sha256':file_hash(__file__)})
        value.clear();value.update(normalized)


def combine(issue, parts):
    detail=issue['review_type']=='detail'
    keep=detail or all(p['keep_event'] and p['status']=='resolved' for p in parts)
    resolved=all(p['status']=='resolved' for p in parts)
    return {'event_id':issue['event_id'],'status':'resolved' if resolved else 'unresolved','keep_event':keep,
            'final_label':parts[0]['final_label'] if keep else '',
            'final_observation':' '.join(dict.fromkeys(p['final_observation'] for p in parts)) if keep else '',
            'evidence':' '.join(dict.fromkeys(p['evidence'] for p in parts)),
            'evidence_times':sorted({t for p in parts for t in p['evidence_times']}),
            'fragment_policy':'A long presence claim is retained only if every reviewed portion is confirmed.'}


def review(folder, video, events, pending, duration, provider, key, narrative_rows):
    issues=[]
    for event,dispute,path in pending:
        target={k:event[k] for k in ('id','actor_id','actor','kind','start','end')}
        if dispute['review_type']=='presence':target['proposed_action']=event['brief']
        issues.append({'issue_id':path.name,'event_id':event['id'],'actor_id':event['actor_id'],
                       'review_type':dispute['review_type'],'target_event':target,
                       'disputed_point':{k:dispute[k] for k in ('question','start','end')}})
    plan,coverage=make_plan(issues,duration,provider['review_max_seconds'],provider['review_overlap_seconds'])
    prompt_path=active_prompt(provider);video_input=provider['review_input']=='native_silent_video'
    root=folder/'grouped_reviews'
    frames=[] if video_input else sample(video,root,duration,provider['review_fps'])
    write_json(root/'plan.json',{'model':provider['model'],'source_sha256':file_hash(video),'duration':duration,
               'max_seconds':provider['review_max_seconds'],'fps':provider['review_fps'],
               'overlap_seconds':provider['review_overlap_seconds'],'windows':plan,'coverage':coverage,
               'issue_count':len(issues),'request_count':len(plan),'prior_verdicts_supplied':False,
               'input':provider['review_input'],
               'timestamp_basis':'processing_video_seconds','all_pending_issues_included':True})
    collected={i['issue_id']:[] for i in issues};locations={i['issue_id']:[] for i in issues}
    for window in plan:
        selected={i['event_id'] for i in window['issues']}
        task={'window_id':window['id'],'source_window_start':window['start'],'source_window_end':window['end'],
              'issues':window['issues'],'timestamp_basis':'processing_video_seconds',
              'nearby_actions':narrative_rows([e for e in events if e['id'] not in selected
                                and e['start']<window['end'] and e['end']>window['start']])}
        dest=root/window['id']
        if video_input:
            media,video_record=prepare_video(dest/'video_media',video,window['start'],window['end'],provider['review_fps'])
            task['video_clock']={k:video_record[k] for k in ('video_time_zero_on_processing_clock',
                                                          'video_duration_seconds','evidence_time_bounds')}
            write_json(dest/'video_manifest.json',video_record)
        else:
            media=[f for f in frames if window['start']-1e-6<=f['time']<window['end']-1e-6]
            if not media or len(media)>101 or window['end']-window['start']>10.000001:
                raise ValueError('Invalid grouped-review media bounds')
        prompt=prompt_path.read_text('utf8')+'\nSOURCE OBSERVATIONS:\n'+json.dumps(task)
        descriptor=describe_request('grouped_visual_dispute',prompt,media,provider,{'task_sha256':object_hash(task)})
        write_json(dest/'task.json',task)
        if not video_input:write_json(dest/'frame_manifest.json',{'model':provider['model'],'context_fps':provider['review_fps'],
                   'context_count':len(media),'detail_count':0,'source_window_seconds':[window['start'],window['end']],
                   'frames':descriptor['attachments'],'timestamp_basis':'processing_video_seconds'})
        input_note='one silent video, API 10 FPS' if video_input else f'{len(media)} frames'
        print(f'Grouped visual review {window["id"]}: {len(task["issues"])} issues, {input_note}',flush=True)
        # A failed request is retained. No hidden model retry or factual rewriting.
        meta=read_json(dest/'metadata.json') if (dest/'metadata.json').exists() else {}
        if meta and meta.get('status')!='complete':raise RuntimeError('Prior grouped review failed: '+str(dest))
        validator=(lambda x:validate(x,task)) if video_input else (lambda x:validate_with_frame_references(x,task,media,dest))
        result=execute(dest,descriptor,prompt,media,provider,lambda:key,validator)
        lookup={i['issue_id']:i for i in task['issues']}
        for row in result['resolutions']:
            parent=lookup[row['issue_id']].get('fragment_of',row['issue_id'])
            collected[parent].append(row)
            locations[parent].append({'window_id':window['id'],'source_window_seconds':[window['start'],window['end']],
                                      'input':provider['review_input'],
                                      'response_path':(dest/'response.txt').relative_to(folder).as_posix()})
    answers=[]
    for issue,(_,dispute,path) in zip(issues,pending):
        parts=collected[issue['issue_id']]
        if not parts:raise ValueError('Unreviewed issue')
        answer=combine(issue,parts)
        bounds=locations[issue['issue_id']]
        answer.update(review_type=issue['review_type'],dispute=dispute,folder=path.name,
                      source_window_seconds=[min(w['source_window_seconds'][0] for w in bounds),
                                             max(w['source_window_seconds'][1] for w in bounds)],
                      grouped_windows=bounds,review_fragments=parts,
                      response_path=bounds[0]['response_path'],response_path_base='visual_vote',
                      nearby_action_ids=[])
        write_json(path/'resolution.json',answer);answers.append(answer)
    return answers
