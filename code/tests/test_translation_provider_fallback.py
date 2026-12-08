"""A display fallback must never be silently reused for changed English text."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
import translation_provider_fallback as fallback


class TranslationFallbackTests(unittest.TestCase):
    def test_exact_source_required_and_translation_tampering_rejected(self):
        entries = {'fusion_001': 'An athlete jumps [V0001].'}
        translations = {'fusion_001': '运动员跳起 [V0001]。'}
        with tempfile.TemporaryDirectory() as tmp:
            group = Path(tmp)
            marker = group / 'display_fallback.json'
            value = {'english_entries_sha256': fallback.digest(entries),
                     'translations_sha256': fallback.digest(translations), 'translations': translations}
            marker.write_text(json.dumps(value), encoding='utf8')
            with patch.object(fallback.report, 'build'), patch.object(fallback.report, 'translate_group'), \
                 patch.object(fallback.final, 'translate_with_coverage', side_effect=AssertionError('Unexpected API path')):
                fallback.install()
                self.assertEqual(fallback.report.translate_group(group / 'attempt1', entries, ''), translations)
                with self.assertRaisesRegex(ValueError, 'English input changed'):
                    fallback.report.translate_group(group / 'attempt1', {'fusion_001': 'Different action.'}, '')
                value['translations']['fusion_001'] = 'Incorrect replacement.'
                marker.write_text(json.dumps(value), encoding='utf8')
                with self.assertRaisesRegex(ValueError, 'translation cache changed'):
                    fallback.report.translate_group(group / 'attempt1', entries, '')


if __name__ == '__main__':
    unittest.main()
