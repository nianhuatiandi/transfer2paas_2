"""Offline regressions for video-only input, source clock and API FPS placement."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import av

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('native_visual_entry',ROOT/'code/pipeline/8_shotwise_caption.py')
entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)
from runtime.api import make_payload
from runtime import validation, av_alignment

def stream_digest(path):
    digest=hashlib.sha256()
    with av.open(str(path)) as container:
        for packet in container.demux(container.streams.video[0]):
            digest.update(bytes(packet))
    return digest.hexdigest()

class NativeVisualMediaTests(unittest.TestCase):
    def test_invalid_concurrency_does_not_discard_or_invent_actions(self):
        value={'events':[{'id':'V0001','sequence_group':1},{'id':'V0002','sequence_group':None}],
               'concurrent_pairs':[{'left_id':'V0001','right_id':'V0002','evidence':'Overlap.'},
                                   {'left_id':'V0002','right_id':'V0002','evidence':'Invalid self-link.'}]}
        result,audit=entry.normalize_stage_format(value,'inventory',4)
        self.assertEqual(result['events'],value['events'])
        self.assertEqual(len(result['concurrent_pairs']),1)
        self.assertEqual(result['unresolved_concurrent_pairs'],value['concurrent_pairs'][1:])
        self.assertTrue(audit[-1]['requires_human_review'])

    def test_missing_order_is_retained_without_cross_clip_ordinal_invention(self):
        cast=[{'id':'P1','appearance':'a person'}]
        row={'id':'V0001','actor_id':'P1','actor':'a person','kind':'state','activity':'waiting',
             'label':'stands','brief':'The person stands.','detail':'The person remains upright.',
             'start':0.,'end':2.,'sequence_group':None}
        obj={'events':[row],'people':cast}
        obj['events']=entry.annotations.visual_check(obj,2,cast)
        self.assertIsNone(obj['events'][0]['sequence_group'])
        self.assertTrue(obj['events'][0]['requires_human_review'])
        _,global_result=entry.annotations.source_events([({'id':'C001','start':3},obj)])
        self.assertIsNone(global_result['events'][0]['sequence_group'])
        self.assertEqual(global_result['events'][0]['start'],3)

    def test_missing_audio_boundaries_are_not_claimed_as_measured_times(self):
        raw={'kind':'speech','actor':'a speaker','label':'speech','text':'A spoken instruction.',
             'english':'A spoken instruction.'}
        result=validation.audio_events({'events':[raw]},5)[0]
        self.assertEqual(result['text'],raw['text'])
        self.assertEqual(result['model_time_fields'],{'start':None,'end':None})
        self.assertEqual(result['observation_window_local'],[0,5])
        self.assertEqual(result['timing_status'],'unknown_model_boundaries_observation_window_only')
        self.assertTrue(result['requires_human_review'])
        self.assertEqual(av_alignment.clock_relation(result,{'start':1,'end':2}),'uncertain')

    def test_translated_relation_duplicate_preserves_prose_and_rejects_changed_ids(self):
        base={'audio_links':[{'audio_id':'A0001','matches':[],'unmatched_reason':'Scene ambience.'}]}
        other={'audio_links':[{'audio_id':'A0001','matches':[],'unmatched_reason':'场景环境声。'}]}
        def text(value):return '<av_alignment>'+json.dumps(base)+'</av_alignment>\n## Storyline\nOriginal prose.\n## Chinese Display\n<av_alignment>'+json.dumps(value)+'</av_alignment>\n中文正文。'
        value,prose,errors=av_alignment.extract(text(other))
        self.assertFalse(errors)
        self.assertEqual(value['audio_links'],base['audio_links'])
        self.assertIn('Original prose.',prose);self.assertIn('中文正文。',prose)
        self.assertNotIn('<av_alignment>',prose)
        other['audio_links'][0]['audio_id']='A0002'
        value,prose,errors=av_alignment.extract(text(other))
        self.assertIsNone(value);self.assertTrue(errors)

    def test_visual_video_preserves_frames_removes_audio_and_requests_api_fps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source.mp4'
            entry.run_ffmpeg(entry.ffmpeg_path(),'-v','error','-f','lavfi','-i',
                'testsrc=size=160x120:rate=15:duration=2','-f','lavfi','-i',
                'sine=frequency=440:duration=2','-c:v','libx264','-pix_fmt','yuv420p',
                '-c:a','aac','-shortest','-y',source)
            original=entry.inspect_source(source)
            group={'id':'C001','start':0.,'end':2.,'internal_cuts_local':[]}
            folder,clip,wav,refs=entry.segment_media(source,group,root/'full',None,original)
            self.assertEqual(entry.file_hash(source),entry.file_hash(clip))
            self.assertEqual(len(refs),1)
            silent=Path(refs[0]['path']);info=entry.inspect_source(silent)
            self.assertFalse(info['audio']['present'])
            self.assertEqual(info['nominal_fps'],15)
            self.assertEqual(info['source_frames'],original['source_frames'])
            self.assertEqual(stream_digest(source),stream_digest(silent))
            payload=json.loads(make_payload('Observe motion.',refs,entry.CFG))
            media=payload['messages'][0]['content'][:-1]
            self.assertEqual(len(media),1)
            self.assertEqual(media[0]['type'],'video_url')
            self.assertEqual(media[0]['fps'],10)
            self.assertNotIn('fps',media[0]['video_url'])
            self.assertEqual(entry.read_json(folder/'segment.json')['jpeg_count'],0)
            # A non-keyframe-aligned excerpt starts at its own local zero.
            group={'id':'C002','start':.4,'end':1.4,'internal_cuts_local':[]}
            folder,clip,wav,refs=entry.segment_media(source,group,root/'partial',None,original)
            info=entry.inspect_source(Path(refs[0]['path']))
            self.assertFalse(info['audio']['present'])
            self.assertAlmostEqual(info['source_frames'][0]['time'],0.,places=5)
            self.assertAlmostEqual(info['duration'],1.,delta=1/15)
            self.assertEqual((info['width'],info['height']),(160,120))

if __name__=='__main__':unittest.main()
