import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import tempfile

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('shotwise_caption',ROOT/'code/pipeline/8_shotwise_caption.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)


def shots(lengths):
    result=[];t=0
    for i,length in enumerate(lengths):
        result.append({'id':f'S{i+1:02}','start':t,'end':t+length});t+=length
    return result


class ShotwiseTests(unittest.TestCase):
    def test_disabled_terminology_makes_no_discovery_call(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(mod,'discover_terms') as call:
            out=Path(folder)
            result=mod.prepare_terms(out/'unused.mp4',out,'none')
            call.assert_not_called()
            self.assertEqual(result,{'domains':[],'terms':[]})
            status=json.loads((out/'terminology_status.json').read_text('utf8'))
            self.assertFalse(status['api_call_made'])
            self.assertFalse((out/'terminology').exists())

    def test_atomic_mode_uses_plain_action_prompt_without_glossary(self):
        group={'id':'C001','start':0,'end':4,'internal_cuts_local':[]}
        refs=[{'kind':'video','fps':10}]
        with patch.object(mod,'single_json',return_value={'people':[],'events':[]}) as call,patch.object(mod,'write_json'):
            mod.observe_visual(group,Path('unused'),refs,{'domains':[],'terms':[]},granularity='atomic')
        prompt=call.call_args.args[2]
        self.assertIn('smallest independently distinguishable visual action',prompt)
        self.assertIn('Permit overlapping intervals',prompt)
        self.assertNotIn('Reference terms',prompt)
        self.assertNotIn('Badminton',prompt)
        self.assertEqual(call.call_args.args[3],refs)

    def test_cached_modes_cannot_be_interchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.mp4';source.write_bytes(b'fixture')
            prior={'schema':mod.EXPERIMENT_SCHEMA,
                   'source_sha256':mod.file_hash(source),'terminology_mode':'none','visual_granularity':'atomic',
                   'script_sha256':mod.file_hash(Path(mod.__file__)),
                   'implementation_hashes':mod.implementation_hashes(),'prompt_hashes':mod.active_prompt_hashes()}
            self.assertTrue(mod.compatible_experiment(prior,source,'none','atomic'))
            self.assertFalse(mod.compatible_experiment(prior,source,'domain','atomic'))
            self.assertFalse(mod.compatible_experiment(prior,source,'none','operation'))
            prior['schema']='shotwise-caption/7-explicit-av-relations'
            self.assertFalse(mod.compatible_experiment(prior,source,'none','atomic'))

    def test_empty_candidates_are_valid_and_do_not_change_visual_prompt(self):
        self.assertEqual(mod.annotations.check_candidate_terms({'domains':[],'terms':[]}),[])
        self.assertEqual(mod.annotations.candidate_terms_prompt({'domains':[],'terms':[]}), '')
        self.assertEqual(mod.annotations.candidate_terms_prompt(None), '')

    def test_visual_receives_only_optional_names_and_definitions(self):
        candidate={'term':'example technique','term_zh':'名称',
                   'definition':'Visible physical mechanics.',
                   'level':'action','note':'PRELIMINARY_OBSERVATION_SENTINEL'}
        text=mod.annotations.candidate_terms_prompt({'domains':['example activity'],'terms':[candidate]})
        self.assertIn('example technique',text)
        self.assertIn('Visible physical mechanics.',text)
        self.assertIn('may be wrong',text)
        self.assertNotIn('PRELIMINARY_OBSERVATION_SENTINEL',text)
        group={'id':'C001','start':0,'end':4,'internal_cuts_local':[]}
        refs=[{'kind':'video','fps':10}]
        with patch.object(mod,'single_json',return_value={'people':[],'events':[]}) as call,patch.object(mod,'write_json'):
            mod.observe_visual(group,Path('unused'),refs,{'domains':['example activity'],'terms':[candidate]})
        self.assertIn(text,call.call_args.args[2])
        self.assertEqual(call.call_args.args[3],refs)

    def test_discovery_uses_full_native_video_once(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);video=out/'source.mp4';video.write_bytes(b'native video fixture')
            with patch.object(mod,'single_json',return_value={'domains':[],'terms':[]}) as call:
                result=mod.discover_terms(video,out)
            self.assertEqual(result,{'domains':[],'terms':[]})
            self.assertEqual(call.call_count,1)
            self.assertEqual(call.call_args.args[1],'terminology')
            refs=call.call_args.args[3]
            self.assertEqual(len(refs),1)
            self.assertEqual(refs[0]['kind'],'video')
            self.assertEqual(Path(refs[0]['path']),video)
            self.assertEqual(refs[0]['fps'],10)
            self.assertEqual(call.call_args.kwargs['provider']['max_tokens'],12288)
            self.assertEqual(json.loads((out/'candidate_terms.json').read_text('utf8')),result)

    def test_changed_candidates_change_visual_request_signature(self):
        candidate={'term':'example technique','term_zh':'名称','definition':'First definition.',
                   'level':'action'}
        before=mod.describe_request('inventory',mod.annotations.candidate_terms_prompt({'domains':['example activity'],'terms':[candidate]}),[],mod.CFG,{})
        candidate['definition']='Different definition.'
        after=mod.describe_request('inventory',mod.annotations.candidate_terms_prompt({'domains':['example activity'],'terms':[candidate]}),[],mod.CFG,{})
        self.assertNotEqual(before['signature'],after['signature'])

    def test_incomplete_and_duplicate_candidates_rejected(self):
        candidate={'term':'example technique','term_zh':'名称','definition':'Mechanics.',
                   'level':'action'}
        for value in ({}, {'terms':None}, {'terms':[{'term':'incomplete'}]},
                      {'domains':['example activity'],'terms':[candidate,{**candidate,'term':'EXAMPLE TECHNIQUE'}]}):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):mod.annotations.check_candidate_terms(value)

    def test_reference_vocabulary_can_exceed_twelve_without_visual_evidence(self):
        terms=[{'term':f'Technique {i}','term_zh':f'术语 {i}','level':'action',
                'definition':'Distinguishing mechanics.'} for i in range(50)]
        value={'domains':['example domain'],'terms':terms}
        self.assertEqual(len(mod.annotations.check_candidate_terms(value)),50)
        text=mod.annotations.candidate_terms_prompt(value)
        self.assertIn('Technique 49',text)
        self.assertIn('Most listed techniques may not occur anywhere',text)
        self.assertIn('not observed events',text)

    def test_phase_level_retained_and_observation_claim_rejected(self):
        phase={'term':'follow-through','term_zh':'随动','definition':'Motion continues after the main execution.',
               'level':'phase'}
        value={'domains':['example domain'],'terms':[phase]}
        self.assertIn('"level": "phase"',mod.annotations.candidate_terms_prompt(value))
        phase['visual_evidence']='An unsupported claim about this recording.'
        with self.assertRaises(ValueError):mod.annotations.check_candidate_terms(value)

    def test_id_normalization_preserves_concurrency_and_source_text(self):
        value={'events':[{'id':'E1','detail':'First action.'},{'id':'E2','detail':'Second action.'}],
               'concurrent_pairs':[{'left_id':'E1','right_id':'E2'}]}
        fixed,audit=mod.normalize_stage_format(value,'inventory',4)
        self.assertEqual([r['id'] for r in fixed['events']],['V0001','V0002'])
        self.assertEqual(fixed['concurrent_pairs'][0],{'left_id':'V0001','right_id':'V0002'})
        self.assertEqual(fixed['events'][0]['detail'],value['events'][0]['detail'])
        self.assertEqual(value['events'][0]['id'],'E1')

    def test_missing_audio_time_is_explicitly_unknown_not_measured(self):
        value={'events':[{'id':'A1','kind':'speech','text':'Words.'}]}
        fixed,audit=mod.normalize_stage_format(value,'listen',6)
        row=fixed['events'][0]
        self.assertEqual(row['timing_status'],'unknown_model_boundaries_observation_window_only')
        self.assertEqual(row['model_time_fields'],{'start':None,'end':None})
        self.assertEqual(row['observation_window_local'],[0,6])
        self.assertIn('NOT speech or sound boundaries',row['timing_note'])

    def test_existing_audio_times_unchanged(self):
        value={'events':[{'id':'A1','kind':'speech','text':'Words.','layer':'foreground','start':1.2,'end':2.3}]}
        fixed,audit=mod.normalize_stage_format(value,'listen',6)
        self.assertEqual(fixed,value);self.assertEqual(audit,[])

    def test_visual_branch_uses_one_observation_without_review(self):
        group={'id':'C001','start':0,'end':4,'internal_cuts_local':[]}
        refs=[{'kind':'video','fps':10}]
        with tempfile.TemporaryDirectory() as folder, patch.object(mod,'single_json',return_value={'people':[],'events':[]}) as call:
            mod.observe_visual(group,Path(folder),refs,None)
            self.assertEqual(call.call_count,1)
            self.assertEqual(call.call_args.args[1],'inventory')
            self.assertEqual(call.call_args.args[3],refs)

    def test_audio_branch_runs_full_recording_pipeline(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(mod.audio_pipeline,'listen',return_value={'events':[]}) as call,patch.object(mod.prepare,'detail_media',return_value=([{'kind':'image'}],[])):
            out=Path(folder);wav=out/'full.wav';wav.write_bytes(b'fixture')
            video=out/'source.mp4';video.write_bytes(b'fixture video')
            result=mod.observe_restored_audio(video,out,wav,8)
            self.assertEqual(call.call_count,1)
            self.assertEqual(call.call_args.args[1:4],(video,wav,8))
            self.assertEqual(result['profile'],'restored_v4_with_minor_error_tolerance')

    def test_trailing_short_shot_keeps_internal_edit(self):
        source=shots([3.87,3.76,.37]);before=copy.deepcopy(source)
        groups=mod.merge_short_shots(source)
        self.assertEqual([(g['start'],g['end']) for g in groups],[(0,3.87),(3.87,8.0)])
        self.assertAlmostEqual(groups[1]['internal_cuts_local'][0],3.76)
        self.assertEqual(source,before)

    def test_initial_short_shots_merge_forward(self):
        groups=mod.merge_short_shots(shots([.2,.5,3.1,4]))
        self.assertEqual([len(g['shots']) for g in groups],[3,1])

    def test_exact_minimum_stays_separate(self):
        self.assertEqual(len(mod.merge_short_shots(shots([3,3]))),2)

    def test_short_entire_video_kept(self):
        self.assertEqual(len(mod.merge_short_shots(shots([.5,.5]))),1)

    def test_noncontiguous_partition_rejected(self):
        data=shots([3,3]);data[1]['start']=3.1
        with self.assertRaises(ValueError):mod.merge_short_shots(data)

    def test_audio_source_clock_and_separate_calls(self):
        event=lambda text,start,end:{'id':'A1','kind':'speech','actor':'voice','label':'call','text':text,
                                     'english':'a call','layer':'foreground','start':start,'end':end,'evidence':'heard'}
        data=[({'id':'C1','start':0,'end':4},{'events':[event('one',3,3.5)]}),
              ({'id':'C2','start':4,'end':8},{'events':[event('two',0,1)]})]
        result=mod.global_audio(data)['events']
        self.assertEqual([r['start'] for r in result],[3,4])
        self.assertEqual([r['text'] for r in result],['one','two'])
        self.assertEqual(len({r['id'] for r in result}),2)

    def test_summary_only_mention_does_not_pass_detail_coverage(self):
        text='## Storyline\nV0001\n## Action Details\n\n## Audio Events\nA0001\n## Reconciliation Notes\n'
        check=mod.fusion_audit(text,{'events':[{'id':'V0001'}]},{'events':[{'id':'A0001'}]},8)
        self.assertFalse(check['passed'])
        self.assertEqual(check['missing_visual_ids'],['V0001'])


if __name__=='__main__':unittest.main()
