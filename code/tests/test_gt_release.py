"""Protect source-clock GT export and unchanged raw model evidence."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
from export_gt_release import global_av, global_events, Links, SECRET


class GTReleaseTests(unittest.TestCase):
    def test_source_times_do_not_shift_nested_source_intervals_again(self):
        data = {'events': [{'id': 'W002_A0001', 'start': 21.5, 'end': 22.0,
            'window_id': 'W002', 'source_event_id': 'A0001',
            'local_observation': {'id': 'A0001', 'start': .5, 'end': 1.,
                'text': 'A single impact.', 'whole_source_interval': [21.5, 22.]}}]}
        before = deepcopy(data)
        event = global_events(data, True)[0]
        self.assertEqual((event['start'], event['end']), (21.5, 22.))
        self.assertEqual(event['raw_observation']['start'], .5)
        self.assertEqual(event['raw_observation']['whole_source_interval'], [21.5, 22.])
        self.assertEqual(event['caption_reference_id'], 'W002_A0001')
        self.assertEqual(data, before)
        self.assertEqual(global_events(data, False)[0]['caption_reference_id'], 'A0001')

    def test_av_references_and_action_times_share_source_clock(self):
        value = {'audio_reviews': [{'audio_id': 'A0002', 'evidence': 'Uncertain at 1.0 seconds.',
            'actions': [{'visual_id': 'V0003', 'start': 1., 'end': 1.8, 'timing_conflict': True}]}]}
        before = deepcopy(value)
        result = global_av(value, {'id': 'W002', 'start': 21.})['audio_reviews'][0]
        self.assertEqual(result['audio_id'], 'W002_A0002')
        self.assertEqual(result['actions'][0], {'visual_id': 'W002_V0003', 'start': 22.,
                                               'end': 22.8, 'timing_conflict': True})
        self.assertEqual(result['evidence'], before['audio_reviews'][0]['evidence'])
        self.assertEqual(value, before)

    def test_independent_sounds_stay_independent(self):
        value = {'audio_links': [{'audio_id': 'A0001', 'matches': [], 'unmatched_reason': 'standalone'}]}
        result = global_av(value, {'id': 'W003', 'start': 40.})['audio_links'][0]
        self.assertEqual(result['matches'], [])
        self.assertEqual(result['unmatched_reason'], 'standalone')
        self.assertEqual(result['audio_id'], 'W003_A0001')

    def test_markup_in_escaped_model_text_is_not_a_link(self):
        parser = Links()
        parser.feed('<video src="../video.mp4"></video><pre>&lt;a href="not-a-link"&gt;</pre>')
        self.assertEqual(parser.values, ['../video.mp4'])
        self.assertTrue(SECRET.search('credential: sk-proj-' + 'x' * 24))
        self.assertIsNone(SECRET.search('api_key_env: QWEN_FLASH_API_KEY'))


if __name__ == '__main__':
    unittest.main()
