import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import visual_vote


class VisualVoteTests(unittest.TestCase):
    def test_each_dispute_sends_only_its_question_and_overlapping_actions(self):
        target = {'id': 'V0002', 'actor_id': 'C001-P1', 'kind': 'motion', 'start': 4.5, 'end': 5.0,
                  'brief': 'The player swings.'}
        events = [{'id': 'V0001', 'start': 0.0, 'end': 1.7, 'brief': 'The player steps forward.'}, target,
                  {'id': 'V0003', 'start': 8.0, 'end': 9.0, 'brief': 'The player looks back.'}]
        dispute = {'question': 'Where does the ball land?', 'start': 4.7, 'end': 5.3,
                   'alternatives': ['Near the player.', 'On the opposite side.']}

        def cut(_binary, *args):
            self.assertEqual(args[args.index('-ss')+1], '1.700000')
            self.assertEqual(args[args.index('-t')+1], '6.600000')
            Path(args[-1]).write_bytes(b'clip')

        def execute(_folder, _descriptor, prompt, media, _provider, _key, validate):
            data = json.loads(prompt.split('SOURCE OBSERVATIONS:\n', 1)[1])
            self.assertEqual(data['disputed_point'], {k:dispute[k] for k in ('question','start','end')})
            self.assertEqual([row['id'] for row in data['nearby_actions']], ['V0003'])
            self.assertEqual(media[0]['fps'], 10)
            result = {'event_id':'V0002', 'status':'resolved', 'keep_event':True,
                      'final_label':'Ball lands nearby', 'final_observation':'It lands near the player.',
                      'evidence':'The ball is visible on the ground beside her.'}
            validate(result)
            return result

        provider = {'base_url':'https://example.com', 'model':'offline', 'max_tokens':100}
        with TemporaryDirectory() as folder, patch.object(visual_vote,'ffmpeg_path',return_value='ffmpeg'), \
                patch.object(visual_vote,'detail_frames',return_value=[]), \
                patch.object(visual_vote,'run_ffmpeg',side_effect=cut), patch.object(visual_vote,'execute',side_effect=execute):
            answer = visual_vote.review_dispute(Path(folder), Path('source.mp4'), target, dispute, events, 10, provider, 'offline')
        self.assertEqual(answer['source_window_seconds'], [1.7, 8.3])
        self.assertEqual(answer['final_observation'], 'It lands near the player.')

    def test_window_clamps_at_source_boundaries(self):
        self.assertEqual(visual_vote.review_window({'start': 0.3,'end': 1.2}, 9), (0.0, 4.2))
        self.assertEqual(visual_vote.review_window({'start': 8.0,'end': 8.9}, 9), (5.0, 9))

    def test_duplicate_support_from_one_trial_cannot_pass(self):
        event = {'id':'V0001','shot_id':'C001','start':1,'end':2}
        trial = {'trial':1,'people':[], 'events':[event]}
        row = {**event, 'support':[[1,'V0001'],[1,'V0001']]}
        with self.assertRaisesRegex(ValueError, 'unique, existing visual event references'):
            visual_vote.verify_vote({'events':[row]}, [trial], 10)

    def test_unmatched_actions_from_either_run_are_reviewed_before_inclusion(self):
        actor = {'id':'C001-P1','appearance':'The player'}

        def event(identifier, label, start, end):
            return {'id':identifier,'actor_id':actor['id'],'actor':actor['appearance'],'shot_id':'C001',
                    'kind':'motion','label':label,'brief':label,'detail':label,'start':start,'end':end}

        common = event('V0001','Player swings',2,3)
        first_only = event('V0002','Player steps sideways',4,5)
        second_only = event('V0002','Player stoops to retrieve the ball',6,7)
        observations = [[common,first_only],[common,second_only]]
        decision = {'events':[{**common,'support':[[1,'V0001'],[2,'V0001']],'disputes':[]},
                              {**first_only,'support':[[1,'V0002']],'disputes':[]}]}
        reviewed = []

        def vote(_folder,_request,_prompt,_media,_provider,_key,validate):
            validate(decision)
            return decision

        def review(folder,_video,target,dispute,_events,_duration,_provider,_key):
            self.assertEqual(dispute['review_type'],'presence')
            reviewed.append(target['brief'])
            return {'event_id':target['id'],'status':'resolved','keep_event':target['start']==6,
                    'final_label':'Picks up the ball','final_observation':'The player picks up the ball.',
                    'folder':folder.name,'review_type':'presence'}

        provider = {'base_url':'https://example.com','model':'offline','max_tokens':100,'extra_body':{}}
        with TemporaryDirectory() as folder, patch.object(visual_vote.annotations,'source_events',
                side_effect=lambda rows: ([actor],{'events':rows})), patch.object(visual_vote,'execute',side_effect=vote), \
                patch.object(visual_vote,'review_dispute',side_effect=review):
            _, final = visual_vote.vote_and_resolve(Path(folder),Path('source.mp4'),10,observations,provider,'offline')
        self.assertCountEqual(reviewed,[first_only['brief'],second_only['brief']])
        self.assertEqual([row['label'] for row in final['events']],['Player swings','Picks up the ball'])
