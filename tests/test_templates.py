"""Tests for engine/templates.py, the single source of truth for the reel templates: every spec is complete and
consistent, get() accepts the ways a template is named, and the generated docs under templates/ are not stale.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They only read: engine/templates.py, engine/hooks.py (for the hook names) and the generated templates/ docs. Nothing is
rendered and nothing is written. If test_docs_match_the_specs fails, run `python3 tools/template_docs.py` to regenerate.
"""
import os, re, sys, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import captions, hooks, templates
from templates import TEMPLATES

FIELDS = ('key', 'name', 'ref', 'best_for', 'energy', 'look', 'grade', 'fonts', 'palette', 'headline', 'captions',
          'scenes', 'transitions', 'hook', 'pace', 'music', 'renderer')
HEX = re.compile(r'#[0-9A-Fa-f]{6}$')


def colours(value):
    """Every colour string inside a palette value: a string, a (from, to) pair, or a list of pairs."""
    if isinstance(value, str):
        yield value
    else:
        for item in value:
            yield from colours(item)


class Specs(unittest.TestCase):
    def test_templates_are_numbered_from_1_with_no_gaps(self):
        self.assertEqual(sorted(TEMPLATES), list(range(1, len(TEMPLATES) + 1)))

    def test_every_template_has_every_field(self):
        for n, t in TEMPLATES.items():
            self.assertEqual([f for f in FIELDS if f not in t], [], f'/temp-{n}')

    def test_keys_and_names_are_unique(self):
        for field in ('key', 'name'):
            values = [t[field] for t in TEMPLATES.values()]
            self.assertEqual(len(values), len(set(values)), field)

    def test_energy_is_one_the_hook_picker_understands(self):
        known = {v[2] for v in hooks.HOOKS.values()}
        for n, t in TEMPLATES.items():
            self.assertIn(t['energy'], known, f'/temp-{n}')

    def test_every_palette_has_an_accent_and_only_real_hex_colours(self):
        for n, t in TEMPLATES.items():
            self.assertIn('accent', t['palette'], f'/temp-{n}')
            for name, value in t['palette'].items():
                for c in colours(value):
                    self.assertRegex(c, HEX, f'/temp-{n} palette {name}')

    def test_hook_names_a_real_hook_except_template_1_which_takes_any_unused_one(self):
        # tools/template_docs.py turns the first word of this field into the hook of the job-file example
        for n, t in TEMPLATES.items():
            if n == 1:
                continue
            self.assertIn(t['hook'].split()[0], hooks.HOOKS, f'/temp-{n}: {t["hook"]!r}')

    def test_the_renderer_file_exists(self):
        for n, t in TEMPLATES.items():
            self.assertTrue(os.path.isfile(os.path.join(ROOT, t['renderer'])), f'/temp-{n}: {t["renderer"]}')

    def test_caption_font_is_a_positive_size(self):
        for n, t in TEMPLATES.items():
            self.assertGreater(t['captions']['font_px'], 0, f'/temp-{n}')

    def test_the_safe_box_is_the_rulebooks_and_the_caption_engines(self):
        self.assertEqual(templates.SAFE, (65, 270, 960, 1250))
        self.assertEqual(templates.SAFE, captions.SAFE)


class Get(unittest.TestCase):
    def test_get_takes_a_number_or_any_way_of_writing_the_name(self):
        for ref in (3, '3', 'temp-3', '/temp-3'):
            self.assertIs(templates.get(ref), TEMPLATES[3], ref)

    def test_an_unknown_template_raises_keyerror(self):
        with self.assertRaises(KeyError):
            templates.get(99)
        with self.assertRaises(KeyError):
            templates.get('/temp-99')

    def test_text_that_is_not_a_template_number_raises_valueerror(self):
        with self.assertRaises(ValueError):
            templates.get('temp-three')


class GeneratedDocs(unittest.TestCase):
    def test_docs_match_the_specs(self):
        with open(os.path.join(ROOT, 'templates', 'README.md'), encoding='utf-8') as f:
            index = f.read()
        for n, t in TEMPLATES.items():
            path = os.path.join(ROOT, 'templates', f'temp-{n}', 'TEMPLATE.md')
            self.assertTrue(os.path.isfile(path), f'{path} is missing: run tools/template_docs.py')
            with open(path, encoding='utf-8') as f:
                self.assertEqual(f.readline().rstrip('\n'), f"# /temp-{n} — {t['name']}", f'/temp-{n} doc is stale')
            self.assertIn(f"[/temp-{n}](temp-{n}/TEMPLATE.md) | {t['name']} |", index, f'/temp-{n} missing from templates/README.md')


if __name__ == '__main__':
    unittest.main()
