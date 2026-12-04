import importlib.util,unittest
from pathlib import Path
SPEC=importlib.util.spec_from_file_location('dataset_runner',Path(__file__).resolve().parents[1]/'evaluation/run_dataset.py')
runner=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(runner)
class DatasetWindowsTests(unittest.TestCase):
    def info(self,duration):return {'duration':duration,'source_frames':[{'time':i/30} for i in range(int(duration*30))]}
    def test_complete_cover_and_no_small_tail(self):
        for duration in (30.1,41.78,42.01,63.1,69.48,71.53,72.,180.):
            ranges=runner.window_ranges(self.info(duration),[])
            self.assertEqual(ranges[0][0],0);self.assertEqual(ranges[-1][1],duration)
            self.assertAlmostEqual(sum(b-a for a,b in ranges),duration)
            self.assertTrue(all(3<b-a<=28.1 for a,b in ranges))
            self.assertTrue(all(a[1]==b[0] for a,b in zip(ranges,ranges[1:])))
    def test_prefer_nearby_shot(self):
        ranges=runner.window_ranges(self.info(42),[{'start':20}])
        self.assertEqual(ranges,[(0.,20),(20,42)])
    def test_short_source_unchanged(self):self.assertEqual(runner.window_ranges(self.info(24),[]),[(0.,24)])
    def test_offset_ids_and_source_text(self):
        text='00:01.125 - 00:06.000 [V0001, A0010] 2 people move 3 steps.'
        self.assertEqual(runner.shift_caption(text,59.5,'W002'),'01:00.625 - 01:05.500 [W002_V0001, W002_A0010] 2 people move 3 steps.')
if __name__=='__main__':unittest.main()
