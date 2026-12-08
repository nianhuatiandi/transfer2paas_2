import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from runtime.grouped_visual_review import make_plan,combine,validate,validate_with_frame_references
from runtime.billing import cost_report
from runtime.io_utils import write_json


def issue(identifier,start,end,kind='presence'):
    return {'issue_id':identifier,'event_id':'V0001','review_type':kind,
            'disputed_point':{'start':start,'end':end,'question':'Does this action occur?'}}


class GroupedReviewTests(unittest.TestCase):
    def test_frame_normalization_does_not_accept_missing_evidence(self):
        task={'window_id':'G001','issues':[issue('a',0,1)]};frames=[{'time':.12}]
        row={'issue_id':'a','event_id':'V0001','keep_event':True,'status':'resolved',
             'final_label':'Walks','final_observation':'He walks.','evidence_times':[.1]}
        with TemporaryDirectory() as d:
            value={'window_id':'G001','resolutions':[row]}
            with self.assertRaisesRegex(ValueError,'Missing review wording'):
                validate_with_frame_references(value,task,frames,Path(d))
            self.assertEqual(row['evidence_times'],[.1])
            self.assertFalse((Path(d)/'evidence_time_normalization.json').exists())
            row['evidence']='Visible steps.'
            validate_with_frame_references(value,task,frames,Path(d))
            self.assertEqual(value['resolutions'][0]['evidence_times'],[.12])
            self.assertTrue((Path(d)/'evidence_time_normalization.json').exists())

    def test_frame_reference_recovery_preserves_prose_and_does_not_snap_large_or_ambiguous_errors(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'evaluation'))
        from recover_grouped_frame_times import normalize
        raw={'resolutions':[{'issue_id':'x','final_observation':'He raises his hand.',
                             'evidence_times':[6.5,9.0]}]}
        result,changes=normalize(raw,[{'time':6.5065},{'time':6.61},{'time':9.04}])
        self.assertEqual(raw['resolutions'][0]['evidence_times'],[6.5,9.0])
        self.assertEqual(result['resolutions'][0]['evidence_times'],[6.5065,9.0])
        self.assertEqual(result['resolutions'][0]['final_observation'],'He raises his hand.')
        self.assertEqual(len(changes),1)
        result,changes=normalize(raw,[{'time':6.495},{'time':6.505},{'time':9.04}])
        self.assertFalse(changes)
        rounded={'resolutions':[{'issue_id':'x','evidence_times':[13.5]}]}
        result,changes=normalize(rounded,[{'time':13.4},{'time':13.52}])
        self.assertEqual(result['resolutions'][0]['evidence_times'],[13.52])
        self.assertEqual(len(changes),1)

    def test_cross_boundary_and_long_disputes_are_fully_covered_with_bounded_windows(self):
        issues=[issue('short',6.5,10.5),issue('long',1.,24.),issue('edge',23.5,24.)]
        plan,coverage=make_plan(issues,24.)
        self.assertTrue(all(0<=w['start']<w['end']<=24 and w['end']-w['start']<=10.000001 for w in plan))
        self.assertEqual({r['issue_id'] for r in coverage},{'short','long','edge'})
        for original in issues:
            spans=sorted(r['review_scope'] for r in coverage if r['issue_id']==original['issue_id'])
            edge=original['disputed_point']['start']
            for a,b in spans:self.assertAlmostEqual(edge,a);edge=b
            self.assertAlmostEqual(edge,original['disputed_point']['end'])
        for window in plan:
            for row in window['issues']:
                self.assertLessEqual(window['start'],row['review_scope']['start']+1e-6)
                self.assertGreaterEqual(window['end'],row['review_scope']['end']-1e-6)

    def test_one_positive_fragment_cannot_confirm_an_entire_long_action(self):
        yes={'keep_event':True,'status':'resolved','final_label':'Walks','final_observation':'He walks.',
             'evidence':'Visible steps.','evidence_times':[1.]}
        unknown={**yes,'keep_event':False,'status':'unresolved','final_label':'','final_observation':''}
        self.assertFalse(combine(issue('long',0,20),[yes,unknown])['keep_event'])
        self.assertTrue(combine(issue('long',0,20,'detail'),[yes,{**yes,'status':'unresolved'}])['keep_event'])

    def test_missing_duplicate_and_unsupplied_evidence_rejected(self):
        task={'window_id':'G001','issues':[issue('a',0,1)]};frames=[{'time':0.}]
        row={'issue_id':'a','event_id':'V0001','keep_event':True,'status':'resolved','final_label':'Walks',
             'final_observation':'He walks.','evidence':'Steps.','evidence_times':[0.]}
        validate({'window_id':'G001','resolutions':[row]},task,frames)
        for rows in ([],[row,row],[{**row,'evidence_times':[.7]}]):
            with self.assertRaises(ValueError):validate({'window_id':'G001','resolutions':rows},task,frames)

    def test_subscription_equivalent_is_not_reported_as_cash_spend(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            for name,model,url in [('visual','qwen3.8-flash','https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1'),
                                   ('audio','qwen3.8-omni-flash','https://maas.qianwenaiapi.com/compatible-mode/v1')]:
                write_json(root/name/'request.json',{'inference':{'model':model,'base_url':url}})
                write_json(root/name/'metadata.json',{'api_call_made':True,'response_id':name,'status':'complete',
                           'usage':{'prompt_tokens':1000,'completion_tokens':100}})
            result=cost_report(root)
            self.assertAlmostEqual(result['new_api_spend_cny'],.00107)
            self.assertAlmostEqual(result['token_plan_payg_equivalent_cny'],.00107)
            self.assertEqual(result['token_plan_response_count'],1)
            self.assertIsNone(result['token_plan_actual_credits'])


if __name__=='__main__':unittest.main()
