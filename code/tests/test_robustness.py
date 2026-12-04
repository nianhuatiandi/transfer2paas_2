import copy
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'code/pipeline'))
from runtime import robustness as r, validation, audio_pipeline, audio_requests


def speech(text, start=0, end=1, **extra):
    return dict(id='A1',kind='speech',actor='a voice',label='Speech',text=text,
                english=text,layer='foreground',start=start,end=end,**extra)


class RobustnessTests(unittest.TestCase):
    def test_numbering_preserves_partial_order_and_concurrency(self):
        rows=[{'id':str(i),'sequence_group':g} for i,g in enumerate([2,0,2,9])]
        r.normalize_groups(rows)
        self.assertEqual([e['sequence_group'] for e in rows],[2,1,2,3])

    def test_missing_order_is_not_guessed(self):
        rows=[{'sequence_group':1},{'sequence_group':None}];before=copy.deepcopy(rows)
        self.assertEqual(r.normalize_groups(rows),[])
        self.assertEqual(rows,before)

    def test_quoted_source_language_is_not_non_english_prose(self):
        self.assertTrue(validation.english("The sign reads '入口'.",['入口']))
        self.assertFalse(validation.english('人物向左走。',['入口']))
        self.assertFalse(validation.english('The sign 入口 is visible.',['入口']))

    def test_contractions_without_changing_words(self):
        selected,audit=r.select_target_turns([speech("I'm gonna move.")],speech('I am going to move.'))
        self.assertEqual(audit['status'],'accepted')
        self.assertEqual(selected[0]['text'],"I'm gonna move.")

    def test_number_negation_and_action_changes_not_accepted(self):
        for target,candidate in [('one','two'),('do not move','do move'),('turn left','turn right'),('involves','involved')]:
            with self.subTest(target=target):
                selected,audit=r.select_target_turns([speech(candidate)],speech(target))
                self.assertIsNone(selected)
                self.assertEqual(audit['status'],'needs_review')

    def test_repeated_counts_not_collapsed(self):
        self.assertIsNone(r.select_target_turns([speech('one')],speech('one one'))[0])

    def test_neighbor_and_non_speech_are_audited(self):
        rows=[speech('Ready?',0,1),speech('One, two.',1,2),{**speech('A click',2,2.1),'kind':'sound'}]
        selected,audit=r.select_target_turns(rows,speech('one two'))
        self.assertEqual([e['text'] for e in selected],['One, two.'])
        self.assertEqual(len(audit['excluded_events']),2)

    def test_ambiguous_repeated_target_not_arbitrarily_assigned(self):
        self.assertIsNone(r.select_target_turns([speech('one',0,1),speech('one',2,3)],speech('one'))[0])

    def test_explicit_final_fragment_is_preserved(self):
        selected,audit=r.select_target_turns([speech('Lunge.')],speech('Lung-'))
        self.assertEqual(selected[0]['text'],'Lung-')
        self.assertEqual(selected[0]['english'],'Lung-')
        self.assertEqual(selected[0]['model_transcript_before_normalization'],'Lunge.')
        self.assertIsNone(r.select_target_turns([speech('Lunge')],speech('Lung'))[0])

    def test_unintelligible_description_not_treated_as_words(self):
        old=speech('Unintelligible counting by a distant voice.')
        self.assertIsNone(r.select_target_turns([speech('one two')],old)[0])
        retained=r.retained_speech(old,'unresolved')
        self.assertEqual(retained['text'],'[unintelligible speech]')
        self.assertTrue(retained['requires_human_review'])
        self.assertEqual(old['text'],'Unintelligible counting by a distant voice.')

    def test_chinese_target_can_be_split_without_added_spaces(self):
        selected,audit=r.select_target_turns([speech('一个',0,1),speech('两个',2,3)],speech('一个，两个'))
        self.assertEqual(audit['status'],'accepted')
        self.assertEqual(len(selected),2)

    def test_layer_can_be_unknown_but_timestamps_are_not_invented(self):
        row=speech('one');row.pop('layer')
        self.assertEqual(validation.audio_events({'events':[row]},2)[0]['layer'],'unknown')
        row.pop('start')
        result=validation.audio_events({'events':[row]},2)[0]
        self.assertEqual(result['timing_status'],'unknown_model_boundaries_observation_window_only')
        self.assertIsNone(result['model_time_fields']['start'])
        self.assertEqual(result['model_time_fields']['end'],row['end'])
        self.assertEqual(result['observation_window_local'],[0,2])
        self.assertTrue(result['requires_human_review'])

    def test_optional_failure_preserves_previous_observation_with_warning(self):
        previous={'events':[speech('one')]}
        def fail():raise RuntimeError('invalid result')
        with tempfile.TemporaryDirectory() as d:
            result=audio_pipeline.optional_refinement(Path(d),'example',previous,fail)
        self.assertEqual(result['events'][0]['text'],'one')
        self.assertTrue(result['events'][0]['requires_human_review'])
        self.assertNotIn('requires_human_review',previous['events'][0])

    def test_auth_failure_is_not_downgraded(self):
        def fail():raise RuntimeError('HTTP 401')
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):
                audio_pipeline.optional_refinement(Path(d),'example',{'events':[]},fail)

    def test_provider_rejection_not_repeated(self):
        with tempfile.TemporaryDirectory() as d,patch.object(audio_requests,'execute',side_effect=RuntimeError('data_inspection_failed')) as execute:
            with self.assertRaises(RuntimeError):
                audio_requests.requester(Path(d))(Path(d)/'x','listen','Listen.',[],lambda value:None)
            self.assertEqual(execute.call_count,1)


if __name__=='__main__':unittest.main()
