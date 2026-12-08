"""Explicit retry archives retain billed failures and reject active windows."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
from prepare_failed_video_review_retry import prepare


class VideoReviewRetryTests(unittest.TestCase):
    def fixture(self, root):
        out = root / 'HD70_0001/W001'
        stage = out / 'visual_vote/grouped_reviews/G001'
        stage.mkdir(parents=True)
        (out / 'batch_case_status.json').write_text('{"status":"failed"}', encoding='utf8')
        (stage / 'metadata.json').write_text(json.dumps({'status': 'failed', 'finish_reason': 'stop',
            'http_status': 200, 'response_id': 'paid-original', 'usage': {'completion_tokens': 20},
            'error': 'Evidence must use the processing clock inside the supplied video'}), encoding='utf8')
        (stage / 'request.json').write_text(json.dumps({'stage': 'grouped_visual_dispute',
            'signature': 'frozen-signature', 'attachments': [{'kind': 'video', 'fps': 10}]}), encoding='utf8')
        (stage / 'response.txt').write_text('Original unmodified model response.', encoding='utf8')
        return out, stage

    def test_original_response_and_usage_retained_only_one_retry_allowed(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            root = Path(tmp)
            out, stage = self.fixture(root)
            original = (stage / 'metadata.json').read_bytes()
            prepare(root, ['HD70_0001'], ['W001'], apply=True)
            archive = stage / 'validation_failure_01'
            self.assertFalse((stage / 'metadata.json').exists())
            self.assertEqual((archive / 'metadata.json').read_bytes(), original)
            self.assertEqual((archive / 'response.txt').read_bytes(), (stage / 'response.txt').read_bytes())
            (stage / 'metadata.json').write_bytes(original)
            with self.assertRaisesRegex(ValueError, 'already used'):
                prepare(root, ['HD70_0001'], ['W001'], apply=True)

    def test_running_stage_is_not_touched(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            root = Path(tmp)
            out, stage = self.fixture(root)
            (stage / 'RUNNING.lock').write_text('in progress', encoding='utf8')
            with self.assertRaisesRegex(ValueError, 'not inactive'):
                prepare(root, ['HD70_0001'], ['W001'], apply=True)
            self.assertTrue((stage / 'metadata.json').is_file())
            self.assertFalse((stage / 'validation_failure_01').exists())


if __name__ == '__main__':
    unittest.main()
