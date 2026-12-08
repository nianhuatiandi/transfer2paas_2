import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import av

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from runtime import grouped_visual_review as grouped
from runtime.api import make_payload
from runtime.io_utils import read_json
from runtime.media import ffmpeg_path, run_ffmpeg
from runtime.review_video import prepare_video


class VideoReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=TemporaryDirectory();cls.root=Path(cls.temp.name);cls.source=cls.root/'source.mp4'
        run_ffmpeg(ffmpeg_path(),'-v','error','-f','lavfi','-i','testsrc2=size=96x64:rate=24000/1001',
                   '-f','lavfi','-i','sine=frequency=440:sample_rate=16000','-t','12',
                   '-c:v','libx264','-threads','1','-c:a','aac','-y',cls.source)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_native_cadence_clock_and_ten_second_cap(self):
        for start,end in [(0.,10.),(7.03,10.5)]:
            media,record=prepare_video(self.root/'excerpts',self.source,start,end)
            self.assertEqual(len(media),1);self.assertEqual(media[0]['fps'],10)
            self.assertLessEqual(record['video_duration_seconds'],10.000001)
            self.assertGreaterEqual(record['video_time_zero_on_processing_clock'],start-1e-6)
            self.assertLessEqual(record['evidence_time_bounds'][1],end+1e-6)
            with av.open(media[0]['path']) as container:
                self.assertFalse(container.streams.audio)
                frames=list(container.decode(video=0))
            self.assertEqual((frames[0].width,frames[0].height),(96,64))
            self.assertAlmostEqual(float(frames[1].pts*frames[1].time_base),1001/24000,places=5)
            self.assertEqual(len(frames),record['frame_count'])
            self.assertEqual(prepare_video(self.root/'excerpts',self.source,start,end)[1],record)
        with self.assertRaises(ValueError):prepare_video(self.root/'bad',self.source,0,10.1)

    def test_grouped_pipeline_sends_only_video_and_rejects_local_clock_answers(self):
        provider=read_json(Path(__file__).resolve().parents[1]/'config/visual_flash.json')
        folder=self.root/'review';events=[];pending=[];calls=[]
        for i,(start,end) in enumerate([(0.5,1.),(9.,10.)],1):
            event={'id':f'V{i:04}','actor_id':'P1','actor':'person','kind':'action',
                   'start':start,'end':end,'brief':'Raises an arm.'}
            point={'review_type':'presence','question':'Does the arm rise?','start':start,'end':end}
            events.append(event);pending.append((event,point,folder/'disputes'/f'{event["id"]}_01'))
        def execute(stage,descriptor,prompt,media,cfg,get_key,validator):
            task=read_json(stage/'task.json');calls.append((stage,descriptor,task))
            payload=json.loads(make_payload(prompt,media,cfg))
            parts=payload['messages'][0]['content']
            self.assertEqual([p['type'] for p in parts],['video_url','text'])
            self.assertEqual(parts[0]['fps'],10)
            self.assertEqual(descriptor['image_count'],0)
            self.assertIn('PROCESSING-VIDEO clock',prompt)
            t=task['video_clock']['video_time_zero_on_processing_clock']+.2
            result={'window_id':task['window_id'],'resolutions':[
                {'issue_id':item['issue_id'],'event_id':item['event_id'],'status':'resolved',
                 'keep_event':True,'final_label':'Test fixture','final_observation':'Test fixture.',
                 'evidence':'Test fixture.','evidence_times':[t]} for item in task['issues']]}
            validator(result)
            if t>7:
                wrong=copy.deepcopy(result);wrong['resolutions'][0]['evidence_times']=[.2]
                with self.assertRaisesRegex(ValueError,'processing clock'):validator(wrong)
            return result
        with patch.object(grouped,'execute',execute),patch.object(grouped,'sample',side_effect=AssertionError('Image sampling called')):
            results=grouped.review(folder,self.source,events,pending,12.,provider,'unused',lambda rows:rows)
        self.assertEqual(len(results),2);self.assertEqual(len(calls),2)
        self.assertTrue(any(task['source_window_start']>0 for _,_,task in calls))
        self.assertFalse(list(folder.rglob('*.jpg')))
        self.assertTrue(all((stage/'video_manifest.json').exists() for stage,_,_ in calls))


if __name__=='__main__':unittest.main()
