"""Tests for the spec check at the top of tools/dm_doc.js (the DM document renderer): a spec it cannot draw must stop with one
line naming the spec file and the field, not a stack trace from the docx library, and must not write the .docx.

Run from the repo root:
    python3 -m unittest discover -s tests -v

dm_doc.js is a Node script, so each test runs it as a program with `node`. They need node and the `docx` package (./setup.sh installs
it) and are skipped without them; Pillow makes the watermark PNG the script wants. Covered: the table's `widths`, the one-line keys and the table cells.
"""
import json, os, shutil, subprocess, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOOLS = os.path.join(ROOT, 'tools')
SCRIPT = os.path.join(TOOLS, 'dm_doc.js')


def _have_docx():
    """True when node can load the docx package from tools/, where dm_doc.js lives (the same check tools/doctor.py makes)."""
    if not shutil.which('node'): return False
    return subprocess.run(['node', '-e', "require('docx')"], cwd=TOOLS, capture_output=True).returncode == 0


@unittest.skipUnless(_have_docx(), 'needs node and the docx package')
class TableWidths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        from PIL import Image
        self.wm = os.path.join(self.dir, 'wm.png'); Image.new('RGBA', (16, 16), (0, 0, 0, 0)).save(self.wm)
        self.out = os.path.join(self.dir, 'out.docx')

    def run_spec(self, table):
        spec = {'title': 'T', 'sections': [{'heading': 'H', 'table': table}]}
        path = os.path.join(self.dir, 'spec.json')
        with open(path, 'w', encoding='utf-8') as f: json.dump(spec, f)
        return subprocess.run(['node', SCRIPT, path, self.wm, self.out], capture_output=True, text=True), path

    def table(self, **extra):
        return {'header': ['a', 'b', 'c'], 'rows': [['1', '2', '3']], **extra}

    def test_a_table_without_widths_or_with_one_width_per_column_is_written(self):
        for extra in ({}, {'widths': None}, {'widths': [2000, 3000, 4000]}, {'widths': [2000.5, 3000, 4000]}):
            with self.subTest(extra=extra):
                r, _ = self.run_spec(self.table(**extra))
                self.assertEqual(r.returncode, 0, r.stderr); self.assertTrue(os.path.getsize(self.out) > 0)
                os.remove(self.out)

    def test_widths_that_do_not_fit_the_header_are_one_line_naming_the_spec_and_nothing_is_written(self):
        for bad in ([3000, 3000], [3000] * 4, '100', 100, {}, [], ['a', 'b', 'c'], [-5, 3000, 3000], [0, 3000, 3000], [3000, 3000, None]):
            with self.subTest(widths=bad):
                r, path = self.run_spec(self.table(widths=bad))
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr.strip(), f'dm_doc.js: spec {path}: sections[0].table.widths must be one number above 0 (in dxa, 1/20 pt) for each of the 3 header columns')
                self.assertFalse(os.path.exists(self.out))


@unittest.skipUnless(_have_docx(), 'needs node and the docx package')
class OtherKeys(unittest.TestCase):
    """The one-line keys (subtitle, checked, brand, handle, disclaimer) and the table cells: a wrong type used to be left out of the
    document, or printed as the word "null" or "[object Object]", and the DM was sent anyway."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        from PIL import Image
        self.wm = os.path.join(self.dir, 'wm.png'); Image.new('RGBA', (16, 16), (0, 0, 0, 0)).save(self.wm)
        self.out = os.path.join(self.dir, 'out.docx')

    def run_spec(self, **keys):
        spec = {'title': 'T', 'sections': [{'heading': 'H', 'paragraphs': ['p']}], **keys}
        path = os.path.join(self.dir, 'spec.json')
        with open(path, 'w', encoding='utf-8') as f: json.dump(spec, f)
        return subprocess.run(['node', SCRIPT, path, self.wm, self.out], capture_output=True, text=True), path

    def test_the_one_line_keys_must_be_text_when_they_are_given(self):
        for key in ('subtitle', 'checked', 'brand', 'handle', 'disclaimer'):
            for bad in (5, ['a', 'b'], {'k': 1}, True):
                with self.subTest(key=key, value=bad):
                    r, path = self.run_spec(**{key: bad})
                    self.assertEqual(r.returncode, 1)
                    self.assertEqual(r.stderr.strip(), f'dm_doc.js: spec {path}: "{key}" must be text')
                    self.assertFalse(os.path.exists(self.out))

    def test_the_one_line_keys_may_be_left_out_empty_or_null(self):
        for extra in ({}, {'subtitle': None, 'brand': None}, {'subtitle': '', 'handle': '@aiwithrakshith', 'disclaimer': 'Not advice.'}):
            with self.subTest(extra=extra):
                r, _ = self.run_spec(**extra)
                self.assertEqual(r.returncode, 0, r.stderr); self.assertTrue(os.path.getsize(self.out) > 0); os.remove(self.out)

    def test_a_table_cell_must_be_text_or_a_number(self):
        for table in ({'header': ['a', None], 'rows': [['x', 'y']]}, {'header': ['a', 'b'], 'rows': [['x', None]]},
                      {'header': ['a', 'b'], 'rows': [['x', {'k': 1}]]}, {'header': ['a', 'b'], 'rows': [['x', ['y']]]}, {'header': ['a', 'b'], 'rows': [[True, 'y']]}):
            with self.subTest(table=table):
                r, path = self.run_spec(sections=[{'heading': 'H', 'table': table}])
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr.strip(), f'dm_doc.js: spec {path}: sections[0].table cells must be text or numbers')
                self.assertFalse(os.path.exists(self.out))

    def test_numbers_in_cells_are_still_written(self):
        r, _ = self.run_spec(sections=[{'heading': 'H', 'table': {'header': ['step', 'minutes'], 'rows': [['one', 5], ['two', 7.5], ['short row']]}}])
        self.assertEqual(r.returncode, 0, r.stderr); self.assertTrue(os.path.getsize(self.out) > 0)


if __name__ == '__main__':
    unittest.main()
