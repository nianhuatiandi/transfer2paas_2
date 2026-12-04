"""Portable manifest -> scheduling -> export, using offline stage fixtures."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch

EVAL=Path(__file__).resolve().parents[1]/'evaluation'
sys.path.insert(0,str(EVAL))
spec=importlib.util.spec_from_file_location('portable_batch_test',EVAL/'run_batch.py')
batch=importlib.util.module_from_spec(spec);spec.loader.exec_module(batch)

class PortableBatchTests(unittest.TestCase):
    def test_relative_input_exports_and_resumes_without_api(self):
        previous_signal=signal.getsignal(signal.SIGINT)
        self.addCleanup(signal.signal,signal.SIGINT,previous_signal)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);video=root/'input.mp4';video.write_bytes(b'offline fixture: no media decoding in this test')
            manifest=root/'manifest.json';out=root/'results'
            batch.write_json(manifest,{'cases':[{'case_id':'example','video':'input.mp4','duration_seconds':2}]})
            def prepare(case,dest):
                folder=dest/case['case_id'];folder.mkdir(exist_ok=True)
                plan={'source_sha256':batch.file_hash(video),'duration':2,'windows':[{'id':'W001','start':0,'end':2,'video':str(video),'sha256':batch.file_hash(video)}]}
                batch.write_json(folder/'window_plan.json',plan);return plan
            def infer(args):
                for lang in ('en','zh'):(args.out/f'caption_{lang}.txt').write_text('offline caption '+lang,'utf8')
                (args.out/'caption_bilingual_raw.txt').write_text('offline source response','utf8')
                for kind in ('visual','audio'):batch.write_json(args.out/f'{kind}_global.json',{'events':[]})
                for kind in ('fusion','av_alignment'):batch.write_json(args.out/f'{kind}_audit.json',{'passed':True})
                batch.write_json(args.out/'experiment.json',{'offline_fixture':True})
                batch.write_json(args.out/'status.json',{'status':'complete','fusion_format_passed':True,'av_alignment_passed':True})
            argv=['run_batch.py','--manifest',str(manifest),'--video-root',str(root),'--out',str(out),'--jobs','2','--api-concurrency','3']
            with patch.object(sys,'argv',argv),patch.dict(os.environ,{'QWEN_API_KEY':'offline-test'}),patch.object(batch.dataset,'prepare_case',side_effect=prepare),patch.object(batch.entry,'run',side_effect=infer) as stage,patch.object(batch.entry,'compatible_experiment',return_value=True),patch.object(batch.entry,'single_json'),patch.object(batch.entry,'normalize_stage_format'),patch.object(batch.api.requests,'post'),patch.object(batch,'ORIGINAL_POST',side_effect=AssertionError('Network forbidden')),contextlib.redirect_stdout(io.StringIO()):
                batch.main()
                stage.assert_called_once()
                batch.main()
                stage.assert_called_once()
            rows=[json.loads(line) for line in (out/'captions.jsonl').read_text('utf8').splitlines()]
            self.assertEqual(rows[0]['case_id'],'example')
            self.assertEqual(rows[0]['caption_en'],'offline caption en')
            result=batch.read_json(out/'validation.json')
            self.assertTrue(result['all_cases_complete']);self.assertTrue(result['integrity_passed'])
            self.assertEqual(batch.read_json(out/'progress_live.json')['network']['limit'],3)

if __name__=='__main__':unittest.main()
