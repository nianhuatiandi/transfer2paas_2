from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
from recover_video_boundary_rounding import normalize


class VideoBoundaryRoundingTests(unittest.TestCase):
    def test_only_verified_first_frame_decimal_rounding_changes(self):
        value = {'resolutions': [{'issue_id': 'V0001_01', 'keep_event': True,
            'final_observation': 'Unchanged action at 12.8 seconds.',
            'evidence_times': [12.81, 14., 22.8]}]}
        original = deepcopy(value)
        result, changes = normalize(value, 12.8128)
        self.assertEqual(result['resolutions'][0]['evidence_times'], [12.8128, 14., 22.8])
        self.assertEqual(result['resolutions'][0]['final_observation'], original['resolutions'][0]['final_observation'])
        self.assertEqual(value, original)
        self.assertEqual(len(changes), 1)

    def test_no_general_time_snapping_or_large_tolerance(self):
        value = {'resolutions': [{'issue_id': 'V0001_01', 'evidence_times': [12.8, 12.809, 12.813, 22.8]}]}
        result, changes = normalize(value, 12.8128)
        self.assertEqual(result, value)
        self.assertEqual(changes, [])


if __name__ == '__main__':
    unittest.main()
