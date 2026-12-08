"""Ensure display translations retain structured inputs and literal identifiers."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
from translate_report_prompts import document, digest, protect, restore, apply, inventory


class PromptTranslationTests(unittest.TestCase):
    def test_instructions_before_and_after_json_and_numeric_data_survive(self):
        source = 'Inspect every action.\n\nDATA:\n{"events":[{"id":"V0001","kind":"motion","start":1.25,"label":"cartwheel"}]}\n\nReturn only JSON.'
        seen = []
        def translate(text):
            seen.append(text)
            return '译文：' + text
        result = document(source, translate)
        self.assertIn('cartwheel', seen)
        self.assertTrue(any('Inspect every action.' in s for s in seen))
        self.assertTrue(any('Return only JSON.' in s for s in seen))
        self.assertNotIn('motion', seen)
        self.assertNotIn('V0001', seen)
        self.assertIn('"start": 1.25', result)
        protected, _ = protect('Use V0001 at 00:01.250; keep_event=true.')
        self.assertEqual(restore('译文：' + protected, 'Use V0001 at 00:01.250; keep_event=true.'),
                         '译文：Use V0001 at 00:01.250; keep_event=true.')
        with self.assertRaises(ValueError):
            restore('译文：' + protected.replace('__KEEP_0000__', ''), 'Use V0001 at 00:01.250; keep_event=true.')
        self.assertEqual(restore('<element>: <appearance>', '<element>: <appearance>'), '<element>: <appearance>')
        self.assertEqual(restore('试验 __KEEP_0001__ 报告在 __KEEP_0000__ 结束。',
                                 'Ends at 8.5 as trial 2 reports.'), '试验 2 报告在 8.5 结束。')

    def test_html_is_escaped_and_repeated_apply_preserves_english_once(self):
        with tempfile.TemporaryDirectory() as temp:
            site = Path(temp)
            source = 'Inspect <video> & keep IDs.'
            chinese = '检查 <video>，保留 ID。'
            page = '<header></header><details><summary>Prompt</summary><pre>Inspect &lt;video&gt; &amp; keep IDs.</pre></details>'
            (site / 'HD70_0001.html').write_text(page, encoding='utf8')
            (site / 'index.html').write_text('<header></header>', encoding='utf8')
            catalog = {'prompts': {digest(source): {'english_sha256': digest(source), 'zh': chinese,
                                                  'chinese_sha256': digest(chinese)}}}
            self.assertEqual(apply(site, catalog), 1)
            first = (site / 'HD70_0001.html').read_bytes()
            self.assertEqual(apply(site, catalog), 1)
            self.assertEqual(first, (site / 'HD70_0001.html').read_bytes())
            self.assertEqual(inventory(site)[0], {digest(source): source})
            self.assertIn('检查 &lt;video&gt;', first.decode('utf8'))


if __name__ == '__main__':
    unittest.main()
