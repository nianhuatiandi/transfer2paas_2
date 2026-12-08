"""Full-video terminology -> shot-wise visual/audio observations -> AV fusion.

An independent short-video experiment. Keeps all stage responses; never reads GT.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import getpass
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime.api import execute_text, describe_request, execute
from runtime.io_utils import file_hash, object_hash, read_json, write_json, parse_completed_model_json
from runtime.config import CFG, ACTIVE_PROMPTS
from runtime.execution import run_lock
from runtime.media import reference, wav_slice, inspect_source, detect_shots, ffmpeg_path, run_ffmpeg
from runtime import media as prepare
from runtime import annotations, visual_profile
from runtime import audio_pipeline
from runtime import av_alignment
from runtime import robustness
from runtime.audio_requests import requester as audio_requester
from av_event_review import REVIEW_PROMPT, audit_independent_audio, review_events, reviewed_fusion_prompt
import visual_vote
PROMPTS = ROOT/'code/prompt/shotwise_caption'
OFFICIAL = ROOT/'code/prompt/baselines/qwen38_official_caption.txt'
TERMINOLOGY_PROMPT=ROOT/'code/prompt/terminology/discover.txt'
EXPERIMENT_SCHEMA='shotwise-caption/8-native-silent-visual'


def active_prompt_hashes(review_av_english=False, visual_vote_review=False):
    paths = list(ACTIVE_PROMPTS)
    if review_av_english:
        paths.append(REVIEW_PROMPT)
    if visual_vote_review:
        paths.extend((visual_vote.VOTE_PROMPT, visual_vote.DISPUTE_PROMPT))
        if visual_profile.provider():
            paths.append(visual_vote.grouped_visual_review.active_prompt(visual_profile.provider()))
    return {str(p.relative_to(ROOT)):file_hash(p) for p in paths}


def implementation_hashes(review_av_english=False, visual_vote_review=False):
    paths=[Path(__file__),*Path(__file__).with_name('runtime').glob('*.py'),
           ROOT/'code/config/provider.json', ROOT/'code/config/audio_restore_source.json']
    if review_av_english:
        paths.append(Path(__file__).with_name('av_event_review.py'))
    if visual_vote_review:
        paths.append(Path(visual_vote.__file__))
    if visual_profile.provider():
        paths.append(visual_profile.CONFIG)
    return {str(p.relative_to(ROOT)):file_hash(p) for p in paths}


def compatible_experiment(prior, video, terminology_mode='domain', visual_granularity='operation',
                          review_av_english=False, visual_vote_review=False):
    """Reuse only results with the same source and current automatic-term pipeline."""
    if prior.get('source_sha256')!=file_hash(video):return False
    return (prior.get('schema')==EXPERIMENT_SCHEMA
            and prior.get('terminology_mode')==terminology_mode
            and prior.get('visual_granularity')==visual_granularity
            and prior.get('script_sha256')==file_hash(Path(__file__))
            and prior.get('review_av_english', False)==review_av_english
            and prior.get('visual_vote_review', False)==visual_vote_review
            and prior.get('implementation_hashes')==implementation_hashes(review_av_english, visual_vote_review)
            and prior.get('prompt_hashes')==active_prompt_hashes(review_av_english, visual_vote_review))


def normalize_stage_format(value, stage, length):
    """Normalize serialization only; never infer missing audible word boundaries."""
    obj=copy.deepcopy(value);audit=[]
    rows=obj.get('events',[]) if isinstance(obj,dict) else []
    if stage=='inventory' and rows:
        groups=robustness.normalize_groups(rows)
        if groups:audit.append({'type':'sequence_group_numbering','changes':groups,'relative_order_and_concurrency_preserved':True})
        ids=[r.get('id') for r in rows]
        if all(isinstance(i,str) and i for i in ids) and len(set(ids))==len(ids) and any(not i.startswith('V') for i in ids):
            mapping={old:f'V{i+1:04}' for i,old in enumerate(ids)}
            for row in rows:
                row['source_model_id']=row['id'];row['id']=mapping[row['id']]
            for pair in obj.get('concurrent_pairs',[]):
                for key in ('left_id','right_id'):pair[key]=mapping.get(pair.get(key),pair.get(key))
            audit.append({'type':'event_id_prefix_normalization','mapping':mapping,'descriptions_changed':False})
        ids={r.get('id') for r in rows}
        pairs=obj.get('concurrent_pairs',[])
        if isinstance(pairs,list):
            valid=[];unresolved=[]
            for pair in pairs:
                if (isinstance(pair,dict) and pair.get('left_id') in ids and pair.get('right_id') in ids
                        and pair['left_id']!=pair['right_id']):valid.append(pair)
                else:unresolved.append(pair)
            if unresolved:
                obj['concurrent_pairs']=valid
                obj.setdefault('unresolved_concurrent_pairs',[]).extend(unresolved)
                obj.setdefault('uncertainties',[]).append('Some proposed concurrent pairs had invalid or self-referencing IDs; no replacement relation was inferred.')
                audit.append({'type':'invalid_concurrency_retained_as_unresolved','original_pairs':unresolved,
                              'requires_human_review':True,'events_removed':False})
    if stage=='listen':
        for row in rows:
            missing=[k for k in ('start','end') if row.get(k) is None]
            if missing:
                row['model_time_fields']={k:row.get(k) for k in ('start','end')}
                row['observation_window_local']=[0.0,length]
                row['start']=0.0;row['end']=length
                row['timing_status']='unknown_model_boundaries_observation_window_only'
                row['timing_note']='Start/end bound the audio observation window only; they are NOT speech or sound boundaries. Determine actual timing from the full source during joint captioning, or retain uncertainty.'
                audit.append({'id':row.get('id'),'type':'missing_boundaries_retained_as_unknown','missing':missing})
            if not row.get('layer') and row.get('kind') in ('speech','music','ambience'):
                row['layer']='foreground' if row['kind']=='speech' else 'background'
                row['layer_status']='schema_default_from_kind_not_independently_observed'
                audit.append({'id':row.get('id'),'type':'provisional_layer_default','value':row['layer']})
    return obj,audit


def merge_short_shots(shots, minimum=3.0):
    """Merge a short shot backward; a short initial group absorbs following shots."""
    if minimum <= 0 or not shots:
        raise ValueError('Positive minimum and nonempty ordered shots required')
    groups = []
    last = shots[0]['start']
    for shot in shots:
        if abs(shot['start']-last) > 1e-5 or shot['end'] <= shot['start']:
            raise ValueError('Shots must form a continuous positive-length partition')
        last = shot['end']
        short = shot['end']-shot['start'] < minimum-1e-8
        if groups and (short or groups[-1]['end']-groups[-1]['start'] < minimum-1e-8):
            groups[-1]['end'] = shot['end']
            groups[-1]['shots'].append(copy.deepcopy(shot))
        else:
            groups.append({'start':shot['start'], 'end':shot['end'], 'shots':[copy.deepcopy(shot)]})
    for i, group in enumerate(groups):
        group['id'] = f'C{i+1:03}'
        group['internal_cuts_local'] = [s['start']-group['start'] for s in group['shots'][1:]]
    return groups


def global_audio(observations):
    rows = []
    for group, result in observations:
        length = group['end']-group['start']
        for local in annotations.audio_check(result, length):
            row = copy.deepcopy(local)
            row['source_event_id'] = row.get('id')
            row['source_clip_id'] = group['id']
            row['source_local_range'] = [row['start'], row['end']]
            row['start'] = round(row['start']+group['start'], 6)
            row['end'] = round(row['end']+group['start'], 6)
            rows.append(row)
    rows.sort(key=lambda e:(e['start'], e['end']))
    for i, row in enumerate(rows):
        row['id'] = f'A{i+1:04}'
    return {'events':rows, 'timing_status':'model_estimates_on_original_clock',
            'cross_clip_speech_policy':'Not automatically concatenated; full-video fusion checks continuity.'}


def fusion_audit(text, visual, audio, duration):
    sections = ['## Storyline', '## Action Details', '## Audio Events', '## Reconciliation Notes']
    positions = [text.find(s) for s in sections]
    def entries(start, end):
        return set(re.findall(r'\b[VA]\d{4}\b', text[start:end])) if start >= 0 and end >= 0 else set()
    v_found = entries(positions[1], positions[2])
    a_found = entries(positions[2], positions[3])
    wanted_v = {e['id'] for e in visual['events']}
    wanted_a = {e['id'] for e in audio['events']}
    stamps = re.findall(r'(?<!\d)(\d{1,2}):(\d{2})\.(\d{3})(?!\d)', text)
    out_of_bounds = [f'{m}:{s}.{ms}' for m,s,ms in stamps if int(m)*60+int(s)+int(ms)/1000 > duration+.001]
    result = {'missing_sections':[s for s,p in zip(sections,positions) if p<0],
              'missing_visual_ids':sorted(wanted_v-v_found), 'missing_audio_ids':sorted(wanted_a-a_found),
              'unknown_source_ids':sorted((v_found|a_found)-(wanted_v|wanted_a)),
              'out_of_bounds_timestamps':out_of_bounds,
              'validation_scope':'section/ID/clock coverage only; not factual correctness or detail preservation'}
    result['passed'] = all(not result[k] for k in ('missing_sections','missing_visual_ids','missing_audio_ids',
                                                  'unknown_source_ids','out_of_bounds_timestamps')) and positions == sorted(positions)
    return result


def cost_report(out):
    used = {}; without_usage = []
    for path in out.rglob('metadata.json'):
        m = read_json(path)
        if not m.get('api_call_made'): continue
        if not m.get('usage'):
            without_usage.append(path.relative_to(out).as_posix()); continue
        key = m.get('response_id') or path.relative_to(out).as_posix()
        if key in used: continue
        u = m['usage']; cached = u.get('prompt_tokens_details',{}).get('cached_tokens',0)
        cost = ((u['prompt_tokens']-cached)*.8+cached*.1+u['completion_tokens']*2.7)/1e6
        used[key] = {'stage':path.relative_to(out).as_posix(), 'usage':u, 'estimated_cny':cost,
                     'status':m.get('status'), 'response_id':m.get('response_id')}
    rows = list(used.values())
    reused_stages = []
    for path in out.rglob('reused_response.json'):
        reused_stages.append(path.parent.relative_to(out).as_posix()+'/')
    for row in rows:
        row['reused'] = any(row['stage'].startswith(prefix) for prefix in reused_stages)
    translation = sum(r['estimated_cny'] for r in rows if r['stage'].startswith('translation/'))
    result = {'estimated_total_cny':sum(r['estimated_cny'] for r in rows), 'translation_cny':translation,
              'annotation_cny':sum(r['estimated_cny'] for r in rows)-translation,
              'new_api_spend_cny':sum(r['estimated_cny'] for r in rows if not r['reused']),
              'new_api_response_count':sum(not r['reused'] for r in rows),
              'reused_response_count':sum(r['reused'] for r in rows),
              'billed_response_count':len(rows), 'usage_missing_attempts':without_usage,
              'rates_cny_per_million':{'input':.8,'cached_input':.1,'output':2.7},
              'rate_source':'https://platform.qianwenai.com/docs/models/qwen3-8-omni-flash',
              'rate_basis':'Reuse rates verified for the earlier 2026-12-02 experiment; usage estimate, not an invoice.',
              'attempts':rows}
    write_json(out/'cost.json',result)
    return result


def stage_text(folder, name, prompt, refs, key, provenance, sections):
    provider = {**CFG, 'max_tokens':16384, 'transport':'requests', 'request_timeout_seconds':300}
    spec = describe_request(name,prompt,refs,provider,provenance)
    return execute_text(folder,(spec,prompt,refs),provider,lambda:key,sections)


def segment_media(video, group, out, full_wav, source_info=None):
    folder = out/group['id']; folder.mkdir(parents=True,exist_ok=True)
    clip = folder/'clip.mp4'; lo,hi = group['start'],group['end']
    if not clip.exists():
        if source_info is not None and abs(lo)<1e-8 and abs(hi-source_info['duration'])<1e-8:
            shutil.copy2(video,clip)
        else:
            run_ffmpeg(ffmpeg_path(),'-v','error','-i',video,'-ss',f'{lo:.9f}','-t',f'{hi-lo:.9f}',
                       '-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','fast','-crf','18',
                       '-c:a','aac','-b:a','192k','-movflags','+faststart','-y',clip)
    info = inspect_source(clip)
    if abs(info['duration']-(hi-lo)) > 1/max(1,info['nominal_fps'])+.002:
        raise ValueError('Cut video duration does not match source span')
    wav = folder/'audio.wav' if full_wav else None
    if wav and not wav.exists(): wav_slice(full_wav,wav,lo,hi)
    # Preserve the excerpt video stream; remove audio without local resampling.
    refs = prepare.native_visual_media(folder/'visual_media',clip,fps=10)
    write_json(folder/'segment.json',{**group,'source_sha256':file_hash(video),
                                    'clip_sha256':file_hash(clip),'jpeg_count':0,
                                    'visual_input':'native_silent_video','visual_api_fps':10,
                                    'visual_video_sha256':refs[0]['sha256'],
                                    'local_frame_resampling':False,
                                    'service_actual_sampling_independently_verified':False,
                                    'audio_from_original_pcm':wav is not None})
    return folder,clip,wav,refs


def single_json(folder, stage, prompt, refs, validator, reuse_root=None, length=None, provider=None):
    """No model review, semantic repair or second observation. Reuse exact requests only."""
    provider=provider or CFG
    descriptor=describe_request(stage,prompt,refs,provider,{'attempt':1})
    dest=folder/stage/'attempt1'
    if reuse_root is not None and not dest.exists():
        source=reuse_root/stage/'attempt1'
        if (source/'request.json').exists() and (source/'metadata.json').exists():
            prior=read_json(source/'request.json');meta=read_json(source/'metadata.json')
            reusable=(meta.get('status')=='complete' or (meta.get('finish_reason')=='stop' and (source/'response.txt').exists()))
            if prior['signature']==descriptor['signature'] and reusable:
                shutil.copytree(source,dest)
                write_json(dest/'reused_response.json',{'source':str(source),'signature':descriptor['signature'],
                          'reason':'Identical request; completed raw replies may be revalidated by the current serialization policy.'})
    def normalized_validator(value):
        normalized,audit=normalize_stage_format(value,stage,length)
        validator(normalized)
        if audit:
            write_json(dest/'format_normalization.json',{'changes':audit,'model_review_added':False,
                       'source_response_sha256':file_hash(dest/'response.txt') if (dest/'response.txt').exists() else None})
        value.clear();value.update(normalized)
    # A complete raw answer that previously failed serialization checks can be
    # recovered without another API request. Preserve its original metadata.
    meta_path=dest/'metadata.json';raw_path=dest/'response.txt'
    if meta_path.exists() and raw_path.exists():
        old=read_json(meta_path)
        if old.get('status')=='failed' and old.get('finish_reason')=='stop' and old.get('signature')==descriptor['signature']:
            value,_=parse_completed_model_json(raw_path.read_text('utf8'),'stop')
            normalized_validator(value)
            archive=dest/'original_validation_failure';archive.mkdir(exist_ok=True)
            if not (archive/'metadata.json').exists():shutil.copy2(meta_path,archive/'metadata.json')
            write_json(dest/'result.json',value)
            updated={**old,'status':'complete','result_sha256':file_hash(dest/'result.json'),
                     'recovered_without_api_call':True,'original_validation_error':old.get('error')}
            updated.pop('error',None);write_json(meta_path,updated)
    return execute(dest,descriptor,prompt,refs,provider,
                   lambda:os.environ[provider.get('api_key_env','QWEN_API_KEY')],normalized_validator)


def discover_terms(video,out):
    result=single_json(out,'terminology',TERMINOLOGY_PROMPT.read_text('utf8'),
                       [reference('video',video,fps=10)],annotations.check_candidate_terms,
                       provider={**CFG,'max_tokens':12288})
    write_json(out/'candidate_terms.json',result)
    levels={'action':'动作技术','phase':'子阶段','state':'状态'}
    header='领域：'+', '.join(result['domains'])+'\n以下为领域参考词表，包含视频未出现的技术，不是已观察事件清单。\n\n'
    display=header+('\n'.join('['+levels[t['level']]+'] '+t['term_zh']+' / '+t['term'] for t in result['terms']) or '没有可用的专业领域词表；后续使用普通动作描述。')
    (out/'candidate_terms_zh.txt').write_text(display+'\n',encoding='utf8')
    print('Terminology complete: '+str(len(result['terms']))+' candidates',flush=True)
    return result


def prepare_terms(video,out,mode):
    if mode=='domain':return discover_terms(video,out)
    if mode!='none':raise ValueError('Unknown terminology mode: '+mode)
    result={'domains':[],'terms':[]}
    write_json(out/'candidate_terms.json',result)
    write_json(out/'terminology_status.json',{'mode':'none','api_call_made':False,
               'reason':'Terminology generation disabled for this experiment; empty list is not a model response.'})
    (out/'candidate_terms_zh.txt').write_text('本轮关闭专业术语生成及词表输入；此空列表由程序设置，不是模型提取结果。\n',encoding='utf8')
    print('Terminology disabled: no model call',flush=True)
    return result


def observe_visual(group, folder, refs, candidate_terms, reuse_root=None, granularity='operation'):
    length = group['end']-group['start']
    if granularity not in ('operation','atomic'):raise ValueError('Unknown visual granularity')
    template='atomic_inventory' if granularity=='atomic' else 'shot_inventory'
    common = annotations.candidate_terms_prompt(candidate_terms)+'\n'+annotations.template(template)
    common += '\n'+(PROMPTS/'segment_context.txt').read_text('utf8')
    common += '\nExcerpt metadata: '+json.dumps({'duration':length,'internal_cut_times':group['internal_cuts_local']})
    def check(obj):
        if not isinstance(obj.get('people'),list): raise ValueError('people roster required')
        ids = [p['id'] for p in obj['people']]
        if len(ids)!=len(set(ids)): raise ValueError('Duplicate person IDs')
        annotations.visual_check(obj,length,obj['people'])
    if len(refs)!=1 or refs[0].get('kind')!='video' or refs[0].get('fps')!=10:
        raise ValueError('Visual observation requires one native silent video with API fps=10')
    final = single_json(folder,'inventory',common,refs,check,reuse_root,length=length,
                        provider=visual_profile.provider())
    final['events'] = annotations.visual_check(final,length,final['people'])
    write_json(folder/'visual_result.json',final)
    print(group['id']+': visual complete, '+str(len(final['events']))+' events',flush=True)
    return group,final


def observe_restored_audio(video, out, wav, duration, reuse_root=None):
    folder=out/'audio_legacy';folder.mkdir(parents=True,exist_ok=True)
    reuse_roots=[] if reuse_root is None else ([reuse_root] if isinstance(reuse_root,Path) else reuse_root)
    for reuse_root in reuse_roots:
        protocol=next((p for p in (reuse_root/'release_protocol.json',reuse_root/'experiment.json',
                                   reuse_root.parent/'experiment.json') if p.exists()),None)
        if protocol is None or read_json(protocol).get('source_sha256')!=file_hash(video):
            raise ValueError('Audio checkpoint reuse requires the same source video hash')
    if wav is None:
        result={'events':[]}
    else:
        refs,_=prepare.detail_media(folder/'w00000/media',video,wav,0,duration)
        result=audio_pipeline.listen(folder,video,wav,duration,refs,2,
                                    request=audio_requester(folder,reuse_roots))
    write_json(folder/'audio_result.json',result)
    audio=global_audio([({'id':'FULL_AUDIO','start':0,'end':duration},result)])
    audio['profile']='restored_v4_with_minor_error_tolerance'
    audio['cross_clip_speech_policy']='Original v4 acoustic segmentation retained; visual processing cuts do not set utterance boundaries.'
    write_json(folder/'profile.json',{'profile':audio['profile'],'source_sha256':file_hash(video),
               'original_prompt_bytes_preserved':False,'robustness_policy':robustness.POLICY,'expected_impact_count':None,
               'visual_action_annotations_supplied':False,'has_audio':wav is not None})
    print('Restored audio complete: '+str(len(audio['events']))+' events',flush=True)
    return audio


def render_page(out, video, groups):
    def link(path): return quote(os.path.relpath(path,out).replace('\\','/'),safe='/.:')
    english = (out/'caption_en.txt').read_text('utf8')
    chinese = (out/'caption_zh.txt').read_text('utf8') if (out/'caption_zh.txt').exists() else '中文译稿尚未生成。'
    experiment=read_json(out/'experiment.json')
    mode_note=('已关闭专业术语提取及词表输入。' if experiment['terminology_mode']=='none' else '先生成领域参考词表，允许包含本视频未出现的技术。')
    mode_note+=('视觉按一个最小可独立辨认的动作一条记录拆分。' if experiment['visual_granularity']=='atomic' else '视觉按连续、有独立意义的操作拆分。')
    quality=read_json(out/'robustness_audit.json') if (out/'robustness_audit.json').exists() else {}
    if quality.get('requires_human_review'):
        mode_note+=' 本条使用了保留上一步候选的容错处理，仍有未解决的观察或语音分段；请查看容错记录。'
    relations=read_json(out/'av_alignment.json') if (out/'av_alignment.json').exists() else None
    relation_table=av_alignment.render_table(relations)
    clips = ''.join(f'<p>{escape(g["id"])}：{g["start"]:.3f}–{g["end"]:.3f} 秒 · '
                    f'<a href="{link(out/g["id"]/"clip.mp4")}">播放片段</a></p>' for g in groups)
    document = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>按镜头切片：视觉与音频分支后整合</title><style>body{max-width:1250px;margin:24px auto;padding:0 18px;font:16px/1.8 system-ui,"Microsoft YaHei",sans-serif;color:#183149;background:#f3f6fa}article,aside{background:white;padding:20px;border:1px solid #dae1e9;border-radius:8px;margin:16px 0}video{width:100%;max-height:480px;background:#111}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}a{color:#076aa0}h1{font-size:25px}</style>
<h1>视频：分镜头标注后整合</h1><aside>Qwen3.8-Omni-Flash。切镜后合并不足 3 秒的片段；视觉、音频分别标注，再输入完整带音频视频和两份结果进行整合。
<p>MODE_NOTE 视觉按处理段输入无声原生视频，API 设置 fps=10；不再发送逐帧图片，也不在本地降低帧率或分辨率。音频恢复旧版 v4 的整段及重叠片段识别、语音分段、短促声音检测与局部复听、背景声处理。最后一次联合输入生成英文和中文展示稿。时间及音画关系尚未人工核准。</p>
<p><a href="candidate_terms_zh.txt">领域参考术语</a> · <a href="candidate_terms.json">术语定义与层级</a></p>CLIPS
<a href="caption_zh.txt">中文全文</a> · <a href="caption_en.txt">英文原文</a> · <a href="visual_global.json">整合前视觉</a> · <a href="audio_global.json">整合前音频</a> · <a href="robustness_audit.json">容错及待审记录</a> · <a href="cost.json">用量费用</a></aside>
<video controls preload="metadata" src="VIDEO"></video>
<p>故事线中的联合引用由模型关系表补齐，正文措辞不改。<a href="caption_bilingual_raw.txt">模型原始回复</a> · <a href="av_alignment_raw_audit.json">原始输出检查</a> · <a href="caption_render_audit.json">展示整理记录</a></p>
<details open><summary>音画关系：先确定对应，再写故事线</summary><article>RELATION_TABLE<p><a href="av_alignment.json">关系原文及证据</a> · <a href="av_alignment_audit.json">关系检查</a></p></article></details>
<article><h2>完整中文结果</h2><pre>CHINESE</pre></article>
<details><summary>完整英文原始结果</summary><article><pre>ENGLISH</pre></article></details></html>'''
    document = document.replace('MODE_NOTE',escape(mode_note)).replace('CLIPS',clips).replace('VIDEO',link(video)).replace('RELATION_TABLE',relation_table).replace('CHINESE',escape(chinese)).replace('ENGLISH',escape(english))
    (out/'review.html').write_text(document,encoding='utf8')


def run(args):
    video = args.video.resolve(); out = args.out.resolve(); out.mkdir(parents=True,exist_ok=True)
    terminology_mode=getattr(args,'terminology_mode','domain')
    visual_granularity=getattr(args,'visual_granularity','operation')
    review_av_english = getattr(args, 'review_av_english', False)
    visual_vote_review = getattr(args, 'visual_vote_review', False)
    if visual_vote_review and args.reuse_initial_from:
        raise ValueError('A single reused visual response cannot stand in for independent votes.')
    if terminology_mode not in ('domain','none') or visual_granularity not in ('operation','atomic'):
        raise ValueError('Unsupported terminology or granularity mode')
    info = inspect_source(video)
    if info['duration']>30: raise ValueError('This pilot is limited to videos <=30 seconds')
    shots,audit = detect_shots(video,info,{'scene_threshold':.12},ffmpeg_path())
    groups = merge_short_shots(shots,args.minimum)
    manifest = {'schema':EXPERIMENT_SCHEMA,'video':str(video),'source_sha256':file_hash(video),
                'duration':info['duration'],'shots':shots,'cut_detection':audit,'processing_clips':groups,
                'minimum_seconds':args.minimum,'model':'qwen3.8-omni-flash','gt_supplied':False,
                'previous_caption_supplied':False,'original_video_supplied_at_fusion':True,
                'model_stages':(['full_video_terminology'] if terminology_mode=='domain' else [])+['single_visual_per_clip','restored_v4_audio_pipeline','single_av_fusion'],
                'independent_review_enabled':True,'audio_review_enabled':True,'visual_review_enabled':False,
                'audio_profile':'restored_v4_with_minor_error_tolerance','translation_in_fusion_call':True,
                'visual_input':'native_silent_video','visual_api_fps':10,'visual_image_attachments':0,
                'visual_local_frame_resampling':False,'service_actual_sampling_independently_verified':False,
                'robustness_policy':robustness.POLICY,
                'alignment_profile':'explicit_relations_then_storyline_in_same_fusion_call',
                'reuse_initial_from':str(args.reuse_initial_from.resolve()) if args.reuse_initial_from else None,
                'reuse_audio_from':[str(p.resolve()) for p in getattr(args,'reuse_audio_from',None) or []],
                'terminology_mode':terminology_mode,'visual_granularity':visual_granularity,
                'script_sha256':file_hash(Path(__file__)),
                'implementation_hashes':implementation_hashes(review_av_english, visual_vote_review),
                'prompt_hashes':active_prompt_hashes(review_av_english, visual_vote_review)}
    if review_av_english:
        manifest['review_av_english'] = True
        manifest['model_stages'].insert(-1, 'per_audio_event_av_review')
    if visual_vote_review:
        manifest['visual_vote_review'] = True
        visual_index = manifest['model_stages'].index('single_visual_per_clip')
        manifest['model_stages'][visual_index] = 'two_visual_observations_and_review'
    if visual_profile.provider():
        profile=visual_profile.provider()
        manifest.update(visual_observation_model=profile['model'],visual_dispute_model=profile['model'],
                        visual_review_enabled=True,visual_review_input=profile['review_input'],
                        visual_review_max_seconds=profile['review_max_seconds'],
                        visual_credentials_env=profile['api_key_env'],
                        audio_av_fusion_model=CFG['model'])
    previous = out/'experiment.json'
    if previous.exists() and object_hash(read_json(previous))!=object_hash(manifest):
        raise ValueError('Experiment changed; use a fresh output directory')
    write_json(previous,manifest)
    snap = out/'implementation_snapshot';snap.mkdir(exist_ok=True)
    shutil.copy2(__file__,snap/Path(__file__).name)
    for relative in manifest['implementation_hashes']:
        p=ROOT/relative;target=snap/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
    for p in [ROOT / relative for relative in manifest['prompt_hashes']]:
        target=snap/p.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
    shutil.copy2(OFFICIAL,snap/'official_prompt.txt')
    full_wav = out/'full.wav' if info['audio']['present'] else None
    if full_wav and not full_wav.exists():
        run_ffmpeg(ffmpeg_path(),'-v','error','-copyts','-start_at_zero','-i',video,'-map','0:a:0','-vn',
                   '-af','aresample=16000:async=1:first_pts=0','-ac','1','-ar','16000','-c:a','pcm_s16le','-y',full_wav)
    prepared = [(g,*segment_media(video,g,out,full_wav,info)) for g in groups]
    print('Source shots:',len(shots),'Processing clips:',[(g['start'],g['end']) for g in groups],flush=True)
    if args.prepare_only: return
    key = os.environ.get('QWEN_API_KEY') or getpass.getpass('Qwen credential: ')
    os.environ['QWEN_API_KEY'] = key
    CFG.update(model='qwen3.8-omni-flash',max_tokens=16384,request_timeout_seconds=300,transport='requests',max_validation_repairs=0)
    CFG['extra_body'] = {**CFG.get('extra_body',{}),'enable_thinking':False}
    with run_lock(out):
        candidate_terms=prepare_terms(video,out,terminology_mode)
        with ThreadPoolExecutor(4) as pool:
            if visual_vote_review:
                af = pool.submit(observe_restored_audio,video,out,full_wav,info['duration'],getattr(args,'reuse_audio_from',None))
                visual_votes = [[pool.submit(visual_vote.collect_visual_trial, observe_visual, g,
                                             folder/'visual_votes'/f'trial_{trial:02}', refs, candidate_terms, None,
                                             visual_granularity) for g,folder,clip,wav,refs in prepared]
                                for trial in range(1, visual_vote.VISUAL_RUNS + 1)]
                observations = [[request.result() for request in trial] for trial in visual_votes]
                cast,visual = visual_vote.vote_and_resolve(out, video, info['duration'], observations, CFG, key)
            else:
                vf = [pool.submit(observe_visual,g,folder,refs,candidate_terms,
                        args.reuse_initial_from/g['id'] if args.reuse_initial_from else None,visual_granularity) for g,folder,clip,wav,refs in prepared]
                af = pool.submit(observe_restored_audio,video,out,full_wav,info['duration'],getattr(args,'reuse_audio_from',None))
                cast,visual = annotations.source_events([f.result() for f in vf])
            audio = af.result()
        visual['people']=cast
        visual['identity_policy']='Keep processing-clip-local identities; no separate identity or continuity model call.'
        write_json(out/'visual_global.json',visual);write_json(out/'audio_global.json',audio)
        repair_records=[]
        for p in sorted(out.rglob('*_robustness.json')):
            if 'implementation_snapshot' not in p.parts:
                repair_records.append({'path':p.relative_to(out).as_posix(),'audit':read_json(p)})
        format_repairs=[{'path':p.relative_to(out).as_posix(),'audit':read_json(p)}
                        for p in sorted(out.glob('C*/inventory/attempt*/format_normalization.json'))]
        flagged_audio=[e['id'] for e in audio['events'] if e.get('requires_human_review') or e.get('review_flags')]
        flagged_visual=[e['id'] for e in visual['events'] if e.get('requires_human_review') or e.get('review_flags')]
        format_review=any(c.get('requires_human_review') for r in format_repairs for c in r['audit'].get('changes',[]))
        quality={'policy':robustness.POLICY,'requires_human_review':bool(flagged_audio or flagged_visual or format_review) or any(
                   r['audit'].get('requires_human_review') for r in repair_records),
                 'flagged_audio_ids':flagged_audio,'flagged_visual_ids':flagged_visual,'stage_audits':repair_records,'format_repairs':format_repairs,
                 'automatic_repair_is_not_factual_verification':True}
        write_json(out/'robustness_audit.json',quality)
        context={'source_duration':info['duration'],'source_shots':shots,'processing_clips':groups,
                 'visual_observations':visual,'audio_observations':audio,'timing_status':'approximate, not human calibrated'}
        context['observation_reliability']={k:quality[k] for k in ('policy','requires_human_review','flagged_audio_ids','flagged_visual_ids')}
        candidates=av_alignment.interval_candidates(visual,audio)
        write_json(out/'av_interval_candidates.json',candidates)
        context['recorded_interval_candidates']=candidates
        prompt = OFFICIAL.read_text('utf8')+'\n\n'+(PROMPTS/'official_merge_adapter.txt').read_text('utf8')
        if visual_granularity=='atomic':prompt+='\n\n'+(PROMPTS/'atomic_merge_adapter.txt').read_text('utf8')
        prompt += '\n\nFALLIBLE ANNOTATION DATA:\n'+json.dumps(context,ensure_ascii=False)
        contract = (PROMPTS/'av_alignment.txt').read_text('utf8')
        refs=[reference('video',video,fps=10)]
        provenance={'source_sha256':file_hash(video),'gt_supplied':False,'input':'original native video including original audio',
                    'official_prompt_sha256':file_hash(OFFICIAL),'adapted_output_and_observation_reconciliation':True}
        if review_av_english:
            review = review_events(out, visual, audio, info['duration'], shots, refs, CFG, key)
            prompt = reviewed_fusion_prompt(prompt, contract, review, english_only=True)
            provenance['review_sha256'] = object_hash(review)
        else:
            prompt += '\n\nEND OF OBSERVATION DATA. OUTPUT CONTRACT:\n' + contract
        combined=stage_text(out/'fusion','official_av_merge',prompt,refs,key,provenance,
                       ['<av_alignment>','</av_alignment>','## Storyline','## Action Details','## Audio Events','## Reconciliation Notes'])
        raw_filename = 'caption_en_raw.txt' if review_av_english else 'caption_bilingual_raw.txt'
        (out/raw_filename).write_text(combined,encoding='utf8')
        relations,prose,alignment_errors=av_alignment.extract(combined)
        write_json(out/'av_alignment_raw.json',relations)
        relations,phase_changes=av_alignment.normalize_uncertain_phases(relations)
        write_json(out/'av_alignment.json',relations)
        marker='## Chinese Display'
        if marker in prose:
            raw,zh=prose.split(marker,1);raw=raw.strip();zh=zh.strip()
        else:
            raw=prose;zh='本次联合输出缺少中文展示部分。请查看英文原文。'
        if review_av_english:
            zh = ''
            alignment_errors += audit_independent_audio(relations, review, raw, '')
        raw_checks=av_alignment.audit(read_json(out/'av_alignment_raw.json'),visual,audio,raw,alignment_errors)
        write_json(out/'av_alignment_raw_audit.json',raw_checks)
        raw,en_changes=av_alignment.render_references(raw,relations)
        zh,zh_changes=av_alignment.render_references(zh,relations)
        write_json(out/'caption_render_audit.json',{'phase_normalization':phase_changes,
                    'english_reference_expansions':en_changes,'chinese_reference_expansions':zh_changes,
                    'prose_words_changed':False,'event_times_changed':False,
                    'scope':'Serialization and table-derived citation rendering only; no semantic repair or new model call.'})
        alignment_checks=av_alignment.audit(relations,visual,audio,raw,alignment_errors)
        write_json(out/'av_alignment_audit.json',alignment_checks)
        checks=fusion_audit(raw,visual,audio,info['duration'])
        (out/'caption_en.txt').write_text(raw,encoding='utf8')
        write_json(out/'fusion_audit.json',checks)
        token_pattern=r'(?<!\d)\d{1,2}:\d{2}\.\d{3}(?!\d)|\b(?:NA|N|V|A)\d{3,4}\b'
        if not review_av_english:
            (out/'caption_zh.txt').write_text(zh,encoding='utf8')
            write_json(out/'translation_audit.json',{'timestamp_and_id_sequence_preserved':re.findall(token_pattern,raw)==re.findall(token_pattern,zh),
                        'chinese_display_present':marker in combined,'generated_in_same_fusion_call':True,
                        'semantic_fidelity_human_verified':False})
            render_page(out,video,groups)
        write_json(out/'status.json',{'status':'complete','visual_events':len(visual['events']),
                    'robustness_policy':robustness.POLICY,'robustness_needs_review':quality['requires_human_review'],
                    'robustness_flagged_audio_ids':flagged_audio,
                    'candidate_term_count':len(candidate_terms['terms']),
                    'candidate_terms_sha256':file_hash(out/'candidate_terms.json'),
                    'audio_events':len(audio['events']),'fusion_format_passed':checks['passed'],
                    'av_alignment_passed':alignment_checks['passed'],
                    'human_accuracy_evaluated':False,'english_characters':len(raw),'chinese_characters':len(zh),
                    **({'caption_language':'en'} if review_av_english else {})})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',type=Path,default=ROOT/'video/test/badminton_lift_31679122798_first8s.mp4')
    p.add_argument('--out',type=Path,default=ROOT/'output/test/shotwise_restored_audio_20261202_v01/single')
    p.add_argument('--reuse-initial-from',type=Path,help='Reuse exact matching visual requests only')
    p.add_argument('--reuse-audio-from',type=Path,nargs='+',help='Reuse exact matching audio request checkpoints from the same source, while executing the restored audio logic')
    p.add_argument('--minimum',type=float,default=3.0)
    p.add_argument('--terminology-mode',choices=('domain','none'),default='domain')
    p.add_argument('--visual-granularity',choices=('operation','atomic'),default='operation')
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--review-av-english',action='store_true',help='Review each audio event before English-only fusion')
    p.add_argument('--visual-vote-review',action='store_true',help='Run two visual passes and review unmatched actions and disputes individually')
    args=p.parse_args()
    try:run(args)
    finally:
        if args.out.exists():cost_report(args.out)


if __name__=='__main__': main()
