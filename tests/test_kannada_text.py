"""Tests for the text-splitting helpers in engine/kannada_text.py: clusters, reveal, runs and has_kannada.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and Pillow (what kannada_text.py already imports): no fonts are opened and nothing is rendered.
clusters() has two code paths, the `regex` package's \\X when it is installed and a plain fallback when it is not, so
the cluster tests run once for each; a machine without `regex` simply runs the fallback twice.
"""
import os, sys, unittest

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


if __name__ == '__main__':
    unittest.main()
