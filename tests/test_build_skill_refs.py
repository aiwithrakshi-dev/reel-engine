"""Tests for tools/build_skill_refs.py, which splits skill/.../SKILL.md into one reference file per section: the file
naming rule (slug), what build() produces, how main handles its options (always against a temporary folder), and that
the committed references/ folder is in step with SKILL.md.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They only read SKILL.md and references/. The real script is run only with --check, which writes nothing, and main is
called only with its output folder (OUT) pointed at a temporary one, so the rulebook and its mirror are never touched. If test_references_are_up_to_date fails, SKILL.md was edited without regenerating:
run `python3 tools/build_skill_refs.py`.
"""
import contextlib, io, os, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import build_skill_refs as bsr


class Slug(unittest.TestCase):
    def test_a_numbered_section_keeps_its_number_zero_padded(self):
        self.assertEqual(bsr.slug('0. Non-negotiables'), '00-non-negotiables.md')
        self.assertEqual(bsr.slug('10. Audit loop (repeat until zero failures)'), '10-audit-loop-repeat-until-zero.md')

    def test_a_lettered_section_pads_the_number_and_keeps_the_letter(self):
        self.assertTrue(bsr.slug('9b. Hook library').startswith('09b-'))

    def test_small_words_are_dropped_and_at_most_five_words_are_kept(self):
        self.assertEqual(bsr.slug('9b. Hook library — a unique opener for every reel (`engine/hooks.py`)'),
                         '09b-hook-library-unique-opener-reel.md')

    def test_punctuation_splits_words_so_paths_do_not_leak_into_the_name(self):
        self.assertEqual(bsr.slug('9e. Reference-reel devices (`engine/ref_devices.py`)'),
                         '09e-reference-reel-devices-engine-ref_devices-py.md')

    def test_a_section_without_a_number_sorts_first_as_00x(self):
        self.assertEqual(bsr.slug('Quick start'), '00x-quick-start.md')

    def test_a_slug_is_always_a_plain_markdown_file_name(self):
        for title in ('0. Non-negotiables', '8. Frame layout (responsive, measured per video)', 'Quick start'):
            s = bsr.slug(title)
            self.assertTrue(s.endswith('.md'), s)
            self.assertNotIn('/', s)
            self.assertNotIn(' ', s)


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = bsr.build()

    def test_one_file_per_section_plus_an_index(self):
        with open(bsr.SRC, encoding='utf-8') as f:
            sections = [l for l in f.read().splitlines() if l.startswith('## ')]
        # equal counts also mean no two sections were given the same file name (one would overwrite the other)
        self.assertEqual(len(self.files), len(sections) + 1)
        self.assertIn('README.md', self.files)

    def test_every_generated_file_says_it_is_generated_and_starts_with_its_title(self):
        for name, text in self.files.items():
            self.assertTrue(text.startswith(bsr.NOTE), name)
        for name, text in self.files.items():
            if name != 'README.md':
                self.assertTrue(text.split('\n\n')[1].startswith('# '), name)

    def test_the_index_links_every_file_and_the_hand_maintained_ones(self):
        index = self.files['README.md']
        for name in self.files:
            if name != 'README.md':
                self.assertIn(f'[`{name}`]({name})', index)
        for kept in bsr.KEEP:
            self.assertIn(f'[`{kept}`]({kept})', index)

    def test_the_hand_maintained_files_are_never_generated(self):
        self.assertFalse(bsr.KEEP & set(self.files))

    def test_building_twice_gives_the_same_files(self):
        self.assertEqual(self.files, bsr.build())


class MainOptions(unittest.TestCase):
    """main with OUT pointed at a temporary folder: the real references/ is never written."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.out = os.path.join(tmp.name, 'references')

    def run_main(self, *args):
        """(exit code or None, stdout, stderr) of main with the command-line `args`."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(bsr, 'OUT', self.out), mock.patch.object(sys, 'argv', ['build_skill_refs.py', *args]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try: bsr.main(); code = None
            except SystemExit as e: code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_an_unknown_option_is_refused_and_writes_nothing(self):
        for args in (('--chek',), ('bogus',), ('--check', '--force')):
            with self.subTest(args=args):
                code, _, err = self.run_main(*args)
                self.assertEqual(code, 2); self.assertIn('unrecognized arguments', err)
                self.assertFalse(os.path.exists(self.out))

    def test_help_prints_the_usage_and_writes_nothing(self):
        code, out, _ = self.run_main('--help')
        self.assertEqual(code, 0); self.assertIn('--check', out)
        self.assertFalse(os.path.exists(self.out))

    def test_a_plain_run_writes_every_file_and_check_then_passes(self):
        code, out, _ = self.run_main()
        self.assertIsNone(code); self.assertIn(f'wrote {len(bsr.build())} files', out)
        self.assertEqual(sorted(os.listdir(self.out)), sorted(bsr.build()))
        code, out, _ = self.run_main('--check')
        self.assertEqual(code, 0); self.assertIn('references up to date', out)

    def test_check_reports_a_missing_file_and_changes_nothing(self):
        self.run_main()
        victim = os.path.join(self.out, sorted(bsr.build())[0]); os.remove(victim)
        code, out, _ = self.run_main('--check')
        self.assertEqual(code, 1); self.assertIn('out of date', out)
        self.assertFalse(os.path.exists(victim))   # --check does not repair

    def test_check_with_no_references_folder_reports_out_of_date_and_does_not_create_it(self):
        code, out, _ = self.run_main('--check')
        self.assertEqual(code, 1); self.assertIn('out of date', out)
        self.assertFalse(os.path.exists(self.out))   # --check writes nothing, not even the empty folder

    def test_a_plain_run_deletes_a_stale_generated_file_but_keeps_the_hand_maintained_ones(self):
        os.makedirs(self.out)
        for name in ('zz-gone-section.md', *bsr.KEEP):
            with open(os.path.join(self.out, name), 'w', encoding='utf-8') as f: f.write('x')
        self.run_main()
        self.assertFalse(os.path.exists(os.path.join(self.out, 'zz-gone-section.md')))
        for name in bsr.KEEP: self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)


class InStepWithSkill(unittest.TestCase):
    def test_references_are_up_to_date(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'build_skill_refs.py'), '--check'],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('up to date', r.stdout)


if __name__ == '__main__':
    unittest.main()
