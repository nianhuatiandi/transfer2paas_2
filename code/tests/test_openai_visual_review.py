import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from runtime.api import make_payload
from runtime.billing import cost_report, price
from runtime.io_utils import write_json
from runtime.media import reference
from runtime.visual_reviewer import context_frames


class OpenAIReviewTests(unittest.TestCase):
    def test_rate_limit_retry_preserves_rejection_and_reuses_success(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
        import visual_response_recovery as recovery
        with TemporaryDirectory() as d:
            folder = Path(d)
            write_json(folder / 'metadata.json', {'signature': 'same', 'status': 'failed',
                       'http_status': 429, 'error': 'rate_limit_exceeded try again in 1s'})
            def execute(target, descriptor, *args):
                self.assertEqual(target, folder / 'rate_retry_01')
                self.assertEqual(descriptor['signature'], 'same')
                return {'event_id': 'V0001'}
            with patch.object(recovery, 'execute', side_effect=execute) as call, \
                    patch.object(recovery.run_batch.STOP, 'wait', return_value=False):
                answer = recovery.execute_rate_limited(folder, {'signature': 'same'}, 'prompt', [], {}, lambda: '', lambda x: x)
            self.assertEqual(answer['event_id'], 'V0001')
            self.assertEqual(json.loads((folder / 'metadata.json').read_text())['http_status'], 429)
            self.assertEqual(json.loads((folder / 'accepted_transport_attempt.json').read_text())['relative_path'], 'rate_retry_01')
            call.assert_called_once()

    def test_openai_transport_does_not_silently_drop_native_audio(self):
        with TemporaryDirectory() as d:
            path = Path(d) / 'audio.wav'; path.write_bytes(b'audio')
            with self.assertRaisesRegex(ValueError, 'not native video/audio'):
                make_payload('Listen', [reference('audio', path)], {'api_style': 'openai_chat'})

    def test_openai_images_use_high_detail_and_completion_limit(self):
        with TemporaryDirectory() as d:
            path = Path(d) / 'image.jpg'; path.write_bytes(b'image')
            item = reference('image', path, index=3, time=.1, shot_id='context')
            config = {'model': 'gpt-6.1-sol', 'max_tokens': 8192, 'api_style': 'openai_chat',
                      'extra_body': {'reasoning_effort': 'medium'}}
            payload = json.loads(make_payload('Review', [item], config))
            self.assertNotIn('modalities', payload)
            self.assertNotIn('max_tokens', payload)
            self.assertEqual(payload['max_completion_tokens'], 8192)
            self.assertEqual(payload['messages'][0]['content'][1]['image_url']['detail'], 'high')

    def test_cache_writes_replace_uncached_tokens_and_reasoning_is_not_added_twice(self):
        usage = {'prompt_tokens': 109974, 'completion_tokens': 311,
                 'prompt_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 109971},
                 'completion_tokens_details': {'reasoning_tokens': 113}}
        currency, amount = price(usage, 'gpt-6.1-sol')
        self.assertEqual(currency, 'USD')
        self.assertAlmostEqual(amount, .2780435)
        self.assertEqual(price({'prompt_tokens': 272001, 'completion_tokens': 100}, 'gpt-6.1-sol'),
                         ('USD', (272001 * 4 + 100 * 15) / 1e6))

    def test_new_review_under_imported_vote_folder_is_billed_and_summaries_deduplicate(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / 'visual_vote/reused_response.json', {'response_ids': ['old']})
            for name, identity, model in [('visual_vote', 'old', 'qwen3.8-omni-flash'),
                                          ('visual_vote/disputes/V0001_01', 'new', 'gpt-6.1-sol')]:
                write_json(root / name / 'request.json', {'inference': {'model': model}})
                meta = {'api_call_made': True, 'status': 'complete', 'response_id': identity,
                        'usage': {'prompt_tokens': 1000, 'completion_tokens': 100}}
                write_json(root / name / 'metadata.json', meta)
                if identity == 'new':write_json(root / name / 'attempts/01/metadata.json', meta)
            result = cost_report(root)
            self.assertEqual(result['new_api_response_count'], 1)
            self.assertEqual(result['reused_response_count'], 1)
            self.assertAlmostEqual(result['new_api_spend_usd'], .003)
            self.assertEqual(result['new_api_spend_cny'], 0)


if __name__ == '__main__':
    unittest.main()
