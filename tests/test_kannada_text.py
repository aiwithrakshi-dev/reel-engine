"""Tests for engine/kannada_text.py: the text-splitting helpers (clusters, reveal, runs, has_kannada), the font lookup and
cache, and the layer render_text() builds.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and Pillow (what kannada_text.py already imports): no font files are opened; render_text() draws with
Pillow's built-in font.
clusters() has two code paths, the `regex` package's \\X when it is installed and a plain fallback when it is not, so
the cluster tests run once for each; a machine without `regex` simply runs the fallback twice.
"""
import os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import kannada_text as kt

KSHA = 'ಕ್ಷ'          # ಕ + virama + ಷ : one conjunct, must never be cut in the middle
NANNADA = 'ಕನ್ನಡ'      # ಕ  ನ್ನ  ಡ


class ClusterCases:
    """The cluster expectations; mixed into one TestCase per code path below."""
    use_regex = True

    def setUp(self):
        self._saved = kt.regex
        if self.use_regex and self._saved is None:   # without the module this class would run the fallback and pass for the wrong reason
            self.skipTest('the regex module is not installed (pip install regex): ClustersWithRegex tests the grapheme-cluster path')
        if not self.use_regex:
            kt.regex = None

    def tearDown(self):
        kt.regex = self._saved

    def test_a_conjunct_is_one_cluster(self):
        self.assertEqual(kt.clusters(KSHA), [KSHA])
        self.assertEqual(kt.clusters(NANNADA), ['ಕ', 'ನ್ನ', 'ಡ'])

    def test_a_vowel_sign_stays_with_its_consonant(self):
        self.assertEqual(kt.clusters('ಸ್ಟೇಟ್'), ['ಸ್ಟೇ', 'ಟ್'])
        self.assertEqual(kt.clusters('ಕ್ಷೇತ್ರ'), ['ಕ್ಷೇ', 'ತ್ರ'])

    def test_latin_letters_and_spaces_are_single_clusters(self):
        self.assertEqual(kt.clusters('Codex ಈಗ'), list('Codex ') + ['ಈ', 'ಗ'])
        self.assertEqual(kt.clusters('ಹೊಸ AI'), ['ಹೊ', 'ಸ', ' ', 'A', 'I'])

    def test_empty_text_has_no_clusters(self):
        self.assertEqual(kt.clusters(''), [])

    def test_clusters_always_add_up_to_the_text(self):
        for s in (KSHA, NANNADA, 'ಸ್ಟೇಟ್', 'Codex ಈಗ', 'ಹೊಸ AI', ''):
            self.assertEqual(''.join(kt.clusters(s)), s)

    def test_reveal_types_on_one_cluster_per_step(self):
        steps = [kt.reveal(NANNADA, n) for n in range(4)]
        self.assertEqual(steps, ['', 'ಕ', 'ಕನ್ನ', NANNADA])

    def test_reveal_past_the_end_gives_the_whole_text(self):
        self.assertEqual(kt.reveal(NANNADA, 99), NANNADA)
        self.assertEqual(kt.reveal('', 3), '')

    def test_reveal_never_stops_inside_a_conjunct(self):
        # One step in is the whole conjunct, not ಕ + virama, which would draw a broken glyph for a frame.
        self.assertEqual(kt.reveal(KSHA + 'ಡ', 1), KSHA)


class ClustersWithRegex(ClusterCases, unittest.TestCase):
    use_regex = True


class ClustersWithoutRegex(ClusterCases, unittest.TestCase):
    use_regex = False


class Runs(unittest.TestCase):
    def test_kannada_then_latin(self):
        self.assertEqual(kt.runs('ಹೊಸ AI'), [('kn', 'ಹೊಸ '), ('lat', 'AI')])

    def test_latin_then_kannada(self):
        self.assertEqual(kt.runs('Codex ಈಗ'), [('lat', 'Codex '), ('kn', 'ಈಗ')])

    def test_digits_and_punctuation_count_as_latin(self):
        self.assertEqual(kt.runs('ನಾನು 4.0'), [('kn', 'ನಾನು '), ('lat', '4.0')])

    def test_a_single_script_is_a_single_run(self):
        self.assertEqual(kt.runs('Android Studio'), [('lat', 'Android Studio')])
        self.assertEqual(kt.runs(NANNADA), [('kn', NANNADA)])

    def test_empty_text_has_no_runs(self):
        self.assertEqual(kt.runs(''), [])

    def test_runs_always_add_up_to_the_text(self):
        for s in ('ಹೊಸ AI', 'Codex ಈಗ', 'ನಾನು 4.0', 'a b  c', NANNADA):
            self.assertEqual(''.join(t for _, t in kt.runs(s)), s)


class HasKannada(unittest.TestCase):
    def test_detects_kannada_anywhere_in_the_text(self):
        self.assertTrue(kt.has_kannada('ಕ'))
        self.assertTrue(kt.has_kannada('Codex ಈಗ'))

    def test_plain_latin_and_empty_text_are_not_kannada(self):
        self.assertFalse(kt.has_kannada('abc 123'))
        self.assertFalse(kt.has_kannada(''))


class FindFont(unittest.TestCase):
    def test_first_folder_with_the_file_wins(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for d in (a, b):
                open(os.path.join(d, 'F.ttf'), 'w').close()
            open(os.path.join(b, 'Only_b.ttf'), 'w').close()
            with mock.patch.object(kt, 'FONT_DIRS', [a, b]):
                self.assertEqual(kt._find('F.ttf'), os.path.join(a, 'F.ttf'))
                self.assertEqual(kt._find('Only_b.ttf'), os.path.join(b, 'Only_b.ttf'))

    def test_an_empty_folder_entry_is_not_the_current_folder(self):
        # an unset folder (such as a missing environment variable) is '' in FONT_DIRS; joined with the file name it would
        # find a font that happens to sit in the working folder
        with tempfile.TemporaryDirectory() as here, tempfile.TemporaryDirectory() as a:
            open(os.path.join(here, 'F.ttf'), 'w').close()
            open(os.path.join(a, 'F.ttf'), 'w').close()
            old = os.getcwd(); self.addCleanup(os.chdir, old); os.chdir(here)
            with mock.patch.object(kt, 'FONT_DIRS', ['', a]):
                self.assertEqual(kt._find('F.ttf'), os.path.join(a, 'F.ttf'))

    def test_a_missing_font_names_the_file_and_says_which_fonts_to_add(self):
        with tempfile.TemporaryDirectory() as a, mock.patch.object(kt, 'FONT_DIRS', [a]):
            with self.assertRaises(FileNotFoundError) as cm:
                kt._find('Nope.ttf')
        msg = str(cm.exception)
        self.assertIn('Nope.ttf', msg)
        self.assertIn('NotoSansKannada', msg)
        self.assertIn('InterTight', msg)


class RenderText(unittest.TestCase):
    """render_text(): the layer's size, colour, outline and slant. _font is replaced by Pillow's built-in font, so no font
    file is read and only the layout is checked, not Kannada shaping."""
    def setUp(self):
        self.asked = []
        def fake(kind, size, weight):
            self.asked.append((kind, size, weight))
            return kt.ImageFont.load_default(size)
        patch = mock.patch.object(kt, '_font', fake); patch.start(); self.addCleanup(patch.stop)

    def box(self, text, size, pad):
        """(height, width) of an unsheared layer for `text`: the font's line height and the run widths, plus `pad` all round."""
        f = kt.ImageFont.load_default(size)
        asc, desc = f.getmetrics()
        return asc + desc + 2 * pad, int(f.getlength(text)) + 2 * pad

    def test_the_layer_is_the_text_plus_half_the_size_of_padding_on_every_side(self):
        lay = kt.render_text('Codex', size=60, shear=0)
        self.assertEqual(lay.dtype.name, 'float32')
        self.assertEqual(lay.shape, self.box('Codex', 60, 30) + (4,))
        self.assertTrue(0 <= lay.min() and lay.max() <= 1)

    def test_an_outline_adds_its_width_to_the_padding(self):
        self.assertEqual(kt.render_text('Codex', size=60, shear=0, stroke=4).shape[:2], self.box('Codex', 60, 34))

    def test_the_slant_widens_the_layer_and_keeps_its_height(self):
        upright, slanted = kt.render_text('Codex', shear=0), kt.render_text('Codex')
        self.assertEqual(slanted.shape[0], upright.shape[0])
        self.assertGreater(slanted.shape[1], upright.shape[1])

    def test_without_a_shadow_every_painted_pixel_has_the_text_colour(self):
        lay = kt.render_text('HH', color=(255, 0, 0), shadow=False, shear=0)
        solid = lay[lay[..., 3] > 0.99]
        self.assertTrue(len(solid))
        self.assertTrue((solid[:, :3] == (1, 0, 0)).all())

    def test_the_shadow_adds_dark_pixels_around_the_text(self):
        plain = kt.render_text('HH', shadow=False, shear=0)
        shaded = kt.render_text('HH', shear=0)
        self.assertGreater(int((shaded[..., 3] > 0).sum()), int((plain[..., 3] > 0).sum()))

    def test_a_kannada_run_is_asked_for_two_percent_larger_and_100_heavier(self):
        kt.render_text('AI ' + NANNADA, size=100, weight=500)
        self.assertEqual(self.asked, [('lat', 100, 500), ('kn', 102, 600)])


class FontCache(unittest.TestCase):
    """_font: which file each script uses, which variable-font axes it sets, and that a font is opened once. PIL is
    stubbed, so no font file is read."""
    def setUp(self):
        for p in (mock.patch.dict(kt._fc, clear=True),
                  mock.patch.object(kt, '_find', side_effect=lambda name: '/fonts/' + name),
                  mock.patch.object(kt.ImageFont, 'truetype', side_effect=lambda *a, **k: mock.MagicMock(name='font'))):
            self.addCleanup(p.stop)
            p.start()
        self.truetype = kt.ImageFont.truetype

    def test_kannada_uses_noto_with_the_weight_and_a_width_pinned_to_100(self):
        f = kt._font('kn', 52, 600)
        self.truetype.assert_called_once_with('/fonts/NotoSansKannada%5Bwdth,wght%5D.ttf', 52, layout_engine=kt.RAQM)
        f.set_variation_by_axes.assert_called_once_with([600, 100])

    def test_anything_else_uses_inter_tight_italic_with_only_the_weight(self):
        f = kt._font('lat', 40, 500)
        self.truetype.assert_called_once_with('/fonts/InterTight-Italic%5Bwght%5D.ttf', 40, layout_engine=kt.RAQM)
        f.set_variation_by_axes.assert_called_once_with([500])

    def test_the_same_font_is_opened_once_and_another_size_or_weight_is_a_new_one(self):
        a = kt._font('kn', 52, 600)
        self.assertIs(kt._font('kn', 52, 600), a)
        self.assertEqual(self.truetype.call_count, 1)
        self.assertIsNot(kt._font('kn', 52, 700), a)
        self.assertIsNot(kt._font('kn', 53, 600), a)
        self.assertEqual(self.truetype.call_count, 3)

    def test_a_font_file_without_variation_axes_is_used_as_it_is(self):
        font = mock.MagicMock(); font.set_variation_by_axes.side_effect = OSError('no axes')
        self.truetype.side_effect = lambda *a, **k: font
        self.assertIs(kt._font('lat', 40, 500), font)


if __name__ == '__main__':
    unittest.main()
