"""Tests for tools/build_skill_refs.py, which splits skill/.../SKILL.md into one reference file per section: the file
naming rule (slug), what build() produces, and that the committed references/ folder is in step with SKILL.md.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They only read SKILL.md and references/. The script is run only with --check, which writes nothing, so the rulebook
and its mirror are never touched. If test_references_are_up_to_date fails, SKILL.md was edited without regenerating:
run `python3 tools/build_skill_refs.py`.
"""
import os, subprocess, sys, unittest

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


class InStepWithSkill(unittest.TestCase):
    def test_references_are_up_to_date(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'build_skill_refs.py'), '--check'],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('up to date', r.stdout)


if __name__ == '__main__':
    unittest.main()
