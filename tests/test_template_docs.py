"""Tests for tools/template_docs.py, which writes templates/README.md and one templates/temp-N/TEMPLATE.md per template from
engine/templates.py: what its options do, and that a run reproduces the committed docs exactly (test_templates.py only
compares each page's title line and the index row, so a stale look, palette or hook would pass there).

Run from the repo root:
    python3 -m unittest discover -s tests -v

The script writes into the folder above its own, so each test runs a copy of it, with a copy of engine/templates.py, inside a
temporary tree: the committed templates/ is only read. They need Python and nothing else. If
test_a_run_reproduces_the_committed_docs fails, engine/templates.py changed: run `python3 tools/template_docs.py` and commit
the result.
"""
import os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
from templates import TEMPLATES


def read(path):
    with open(path, encoding='utf-8') as f: return f.read()


def tree(folder):
    """{path relative to folder: text} of every file under folder."""
    return {os.path.relpath(os.path.join(d, n), folder): read(os.path.join(d, n)) for d, _, names in os.walk(folder) for n in names}


class TemplateDocs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root = tmp.name
        os.makedirs(os.path.join(self.root, 'tools')); os.makedirs(os.path.join(self.root, 'engine'))
        shutil.copy(os.path.join(ROOT, 'tools', 'template_docs.py'), os.path.join(self.root, 'tools'))
        shutil.copy(os.path.join(ROOT, 'engine', 'templates.py'), os.path.join(self.root, 'engine'))
        self.docs = os.path.join(self.root, 'templates')

    def run_script(self, *args):
        return subprocess.run([sys.executable, '-B', os.path.join(self.root, 'tools', 'template_docs.py'), *args], capture_output=True, text=True,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))

    def test_help_prints_the_description_and_writes_nothing(self):
        r = self.run_script('--help')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('templates/temp-N/TEMPLATE.md', r.stdout)
        self.assertFalse(os.path.exists(self.docs))

    def test_an_unknown_argument_is_refused_and_writes_nothing(self):
        for args in (('--bogus',), ('extra',)):
            with self.subTest(args=args):
                r = self.run_script(*args)
                self.assertEqual(r.returncode, 2)
                self.assertIn('unrecognized arguments', r.stderr)
                self.assertFalse(os.path.exists(self.docs))

    def test_a_run_writes_the_index_and_one_page_per_template(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('templates docs written', r.stdout)
        self.assertEqual(sorted(tree(self.docs)), sorted(['README.md'] + [os.path.join(f'temp-{n}', 'TEMPLATE.md') for n in TEMPLATES]))

    def test_a_run_reproduces_the_committed_docs(self):
        self.assertEqual(self.run_script().returncode, 0)
        made, committed = tree(self.docs), tree(os.path.join(ROOT, 'templates'))
        self.assertEqual(sorted(made), sorted(committed), 'a page is missing or left over in templates/')
        for name in made:
            self.assertEqual(made[name], committed[name], f'templates/{name} is stale: run python3 tools/template_docs.py')


if __name__ == '__main__':
    unittest.main()
