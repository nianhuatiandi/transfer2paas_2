import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'evaluation'))
from batch_console import calculate_eta,recover_interrupted,read,write

class HandoffTests(unittest.TestCase):
    def test_eta_excludes_previous_session_work(self):
        base={'completed_seconds':20,'complete_windows':2}
        current={'total_seconds':100,'completed_seconds':20,'complete_windows':2}
        self.assertIsNone(calculate_eta(current,base,600))
        current.update(completed_seconds=50,complete_windows=4)
        self.assertEqual(calculate_eta(current,base,60),100)
    def test_archives_interrupted_requests_without_losing_completed_result(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);window=root/'HD70_0001/W001'
            first=window/'C001/inventory/attempt1';first.mkdir(parents=True)
            write(first/'request.json',{'signature':'test'})
            (first/'response.partial.txt').write_text('unfinished','utf8');(first/'RUNNING.lock').touch()
            good=window/'C002/inventory/attempt1';write(good/'metadata.json',{'status':'complete'})
            (good/'result.json').write_text('{}','utf8');(good/'RUNNING.lock').touch()
            stopped=window/'audio/listen/attempt1'
            write(stopped/'metadata.json',{'status':'failed','error':'Batch checkpoint stop requested'})
            audit=recover_interrupted(root)
            self.assertEqual(len(audit),3)
            self.assertFalse(first.exists());self.assertFalse(stopped.exists())
            self.assertTrue((good/'result.json').exists());self.assertFalse((good/'RUNNING.lock').exists())
            backups=list(window.glob('interrupted/**/response.partial.txt'))
            self.assertEqual(len(backups),1);self.assertEqual(backups[0].read_text('utf8'),'unfinished')
            self.assertTrue(read(backups[0].with_name('metadata.json'))['request_may_have_been_billed'])
            self.assertEqual(recover_interrupted(root),[])

if __name__=='__main__':unittest.main()
