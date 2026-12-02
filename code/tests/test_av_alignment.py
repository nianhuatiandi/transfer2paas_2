import copy
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from runtime import av_alignment as align


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.visual={'events':[{'id':'V0001','start':1,'end':3},{'id':'V0002','start':2,'end':4}]}
        self.audio={'events':[{'id':'A0001','start':2.1,'end':2.2}]}
        self.match={'visual_id':'V0001','temporal_relation':'overlap','occurrence_status':'supported',
                    'phase':'uncertain','phase_status':'uncertain','source_status':'unresolved',
                    'timing_conflict':False,'evidence':'A brief sound occurs during the visible movement.'}
        self.data={'audio_links':[{'audio_id':'A0001','matches':[self.match],'unmatched_reason':''}]}
        self.story='## Storyline\nA sound occurs during the movement [V0001, A0001].\n## Action Details\n'

    def test_overlap_does_not_require_physical_source_confirmation(self):
        self.assertTrue(align.audit(self.data,self.visual,self.audio,self.story)['passed'])

    def test_cannot_say_audio_precedes_an_overlapping_whole_action(self):
        self.match['temporal_relation']='audio_before'
        result=align.audit(self.data,self.visual,self.audio,self.story)
        self.assertFalse(result['passed'])
        self.assertTrue(any('contradicts' in e for e in result['errors']))

    def test_many_to_many_and_unknown_source_are_supported(self):
        self.data['audio_links'][0]['matches'].append({**self.match,'visual_id':'V0002'})
        story=self.story.replace('[V0001, A0001]','[V0001, V0002, A0001]')
        self.assertTrue(align.audit(self.data,self.visual,self.audio,story)['passed'])

    def test_unmatched_audio_needs_an_explicit_reason(self):
        row=self.data['audio_links'][0];row['matches']=[]
        self.assertFalse(align.audit(self.data,self.visual,self.audio,self.story)['passed'])
        row['unmatched_reason']='No visible activity can be linked reliably.'
        self.assertTrue(align.audit(self.data,self.visual,self.audio,self.story)['passed'])

    def test_timing_conflict_preserves_uncertainty_not_adjusted_timestamps(self):
        before=copy.deepcopy(self.audio)
        self.match.update(temporal_relation='uncertain',occurrence_status='uncertain',timing_conflict=True)
        self.assertTrue(align.audit(self.data,self.visual,self.audio,self.story)['passed'])
        self.assertEqual(self.audio,before)

    def test_supported_overlap_requires_coupled_narrative_reference(self):
        story='## Storyline\nA sound [A0001]. Then a movement [V0001].\n## Action Details'
        self.assertFalse(align.audit(self.data,self.visual,self.audio,story)['passed'])

    def test_duplicate_and_unknown_ids_are_rejected(self):
        self.data['audio_links'].append(copy.deepcopy(self.data['audio_links'][0]))
        self.assertFalse(align.audit(self.data,self.visual,self.audio,self.story)['passed'])
        self.data['audio_links'].pop();self.match['visual_id']='V9999'
        self.assertFalse(align.audit(self.data,self.visual,self.audio,self.story)['passed'])

    def test_extract_keeps_original_caption_prose(self):
        original='<av_alignment>\n'+json.dumps(self.data)+'\n</av_alignment>\n'+self.story
        data,prose,errors=align.extract(original)
        self.assertEqual(data,self.data);self.assertEqual(prose,self.story.strip());self.assertFalse(errors)

    def test_candidates_do_not_turn_interval_overlap_into_confirmed_relation(self):
        candidates=align.interval_candidates(self.visual,self.audio)
        self.assertIn('not verified',candidates['status'])
        self.assertEqual(len(candidates['rows'][0]['candidates']),2)
        self.assertNotIn('occurrence_status',str(candidates))

    def test_uncertain_phase_is_not_promoted_and_raw_proposal_survives(self):
        self.match['phase']='recovery';original=copy.deepcopy(self.data)
        normalized,changes=align.normalize_uncertain_phases(self.data)
        match=normalized['audio_links'][0]['matches'][0]
        self.assertEqual(self.data,original)
        self.assertEqual((match['phase'],match['phase_status']),('uncertain','uncertain'))
        self.assertEqual(match['model_proposed_phase'],'recovery');self.assertEqual(len(changes),1)

    def test_reference_rendering_changes_no_prose_and_leaves_detail_sections_alone(self):
        text='## Storyline\nThe movement [V0001] overlaps a click [A0001].\n## Action Details\nOriginal [A0001].'
        rendered,changes=align.render_references(text,self.data)
        self.assertEqual(rendered,text.replace('click [A0001]','click [V0001, A0001]'))
        self.assertEqual(len(changes),1)
        self.assertEqual(align.render_references(rendered,self.data),(rendered,[]))

    def test_citation_rendering_is_not_semantic_repair_or_uncertain_link_promotion(self):
        text='## Storyline\nA click [A0001]. Then a movement [V0001].\n## Action Details\n'
        rendered,_=align.render_references(text,self.data)
        self.assertIn('Then a movement',rendered)
        self.assertIn('semantic review',align.audit(self.data,self.visual,self.audio,rendered)['scope'])
        self.match['occurrence_status']='uncertain'
        self.assertEqual(align.render_references(text,self.data),(text,[]))


if __name__=='__main__':unittest.main()
