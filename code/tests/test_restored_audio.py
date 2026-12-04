import array
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from runtime import audio_transients as transients, audio_pipeline, audio_layers, audio_sparse
from runtime import audio_requests
from runtime.config import PROMPTS
from runtime.io_utils import file_hash


class RestoredAudioTests(unittest.TestCase):
    def test_original_validation_repair_prompt_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch.object(audio_requests,'execute',side_effect=[RuntimeError('Supply English evidence'),{'classification':'isolated_non_speech'}]) as execute:
                result=audio_requests.requester(root)(root/'probe','listen','Listen.',[],lambda value:None)
            self.assertEqual(result['classification'],'isolated_non_speech')
            self.assertEqual(execute.call_args_list[1].args[2],
                             'Listen.\nReturn the complete JSON again. Fix this validation error: Supply English evidence')
            self.assertEqual(execute.call_args_list[1].args[1]['provenance']['attempt'],2)

    def test_audio_repair_does_not_repeat_quota_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch.object(audio_requests,'execute',side_effect=RuntimeError('quota exhausted')) as execute:
                with self.assertRaisesRegex(RuntimeError,'quota'):
                    audio_requests.requester(root)(root/'probe','listen','Listen.',[],lambda value:None)
            self.assertEqual(execute.call_count,1)

    def test_current_audio_prompt_bytes_match_version_manifest(self):
        source=json.loads((PROMPTS.parent/'config/audio_restore_source.json').read_text('utf8'))
        for item in source['prompts']:
            self.assertEqual(file_hash(PROMPTS/'sequence'/Path(item['destination']).name),item['sha256'])

    def test_waveform_only_proposals_and_disagreement_listening(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);wav=root/'source.wav';samples=array.array('h',[0]*32000)
            samples[8000]=20000;samples[24000]=20000
            with wave.open(str(wav),'wb') as h:
                h.setparams((1,2,16000,0,'NONE','not compressed'));h.writeframes(samples.tobytes())
            proposed=transients.proposals(wav)
            self.assertEqual(len(proposed),2)
            calls=[]
            def request(folder,stage,prompt,refs,validate):
                calls.append((folder,refs))
                first='peak_0.' in str(folder)
                positive=first and folder.name!='context'
                value={'classification':'isolated_non_speech' if positive else 'speech',
                       'description':'A brief click.' if positive else 'A voice.', 'evidence':'Auditory evidence.'}
                validate(value);return value
            result=transients.verify(root,wav,2,request=request)
            self.assertEqual([r['accepted'] for r in result['decisions']],[True,False])
            self.assertEqual(len(calls),5)
            self.assertIsNone(result['expected_count'])
            self.assertFalse(result['visual_information_supplied'])
            self.assertTrue(all([r['kind'] for r in refs]==['audio'] for _,refs in calls))

    def test_reconciliation_does_not_erase_verified_transient(self):
        previous=[{'id':'A1','kind':'sound','start':0,'end':2}]
        verified=[{'id':'A1','kind':'sound','start':.5,'end':.6,'text':'Click.'}]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);wav=root/'source.wav';wav.write_bytes(b'fixture')
            def request(folder,stage,prompt,refs,validate):
                value={'checks':[{'proposal_id':'OLD0001','status':'duplicate','transient_ids':['A1']}]}
                validate(value);return value
            result=transients.reconcile_previous(root,wav,2,previous,verified,request=request)
            self.assertEqual(len(result),1);self.assertEqual(result[0]['text'],'Click.')

    def test_original_music_gate_preserved(self):
        result={'events':[{'id':'A1','kind':'music','actor':'unassigned source','label':'Music',
                          'text':'A sustained melody.','layer':'background','start':0,'end':2}]}
        with patch.object(transients,'verify') as verify:
            self.assertEqual(audio_pipeline.discover_foreground_sounds(Path('.'),None,2,result,2,request=None),result)
            verify.assert_not_called()

    def test_layer_review_preserves_speech_with_colliding_local_id(self):
        speech={'id':'A1','kind':'speech','actor':'male voice','label':'Call','text':'one',
                'english':'one','layer':'foreground','start':0,'end':1}
        layer={'id':'A1','kind':'ambience','actor':'unassigned source','label':'Room tone',
               'text':'A low hum.','english':'A low hum.','layer':'background','start':0,'end':2}
        result=audio_layers.apply_review({'events':[speech,layer]},
                                        {'layers':[{**layer,'text':'A changing hum.'}],'additional_sounds':[]},2)
        self.assertEqual(result['events'][0]['text'],'one')
        self.assertEqual(result['events'][1]['text'],'A changing hum.')


if __name__=='__main__':unittest.main()
