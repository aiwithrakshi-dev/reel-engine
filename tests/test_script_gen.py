"""Tests for the pure helpers in tools/script_gen.py that turn a transcript into the draft edit plan: speech islands and
source -> reel time, token cleaning, sentence splitting, topic energy, the hook log reader and headline labels.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need what script_gen.py imports (NumPy, Pillow and OpenCV, through engine/captions.py and engine/hooks.py): no
fonts, media, models or ffmpeg. Nothing is rendered, and files are only written to a temporary folder.
"""
import json, os, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from script_gen import load_islands, to_reel, clean, sentences, detect_energy, recent_hooks, label_for

DAY4_ISLANDS = os.path.join(ROOT, 'examples', 'day4_android_studio', 'islands_day4.py')


def words(*spec):
    """words('Claude', 0.0, 0.3, 'is', 0.35, 0.5) -> [['Claude', 0.0, 0.3], ['is', 0.35, 0.5]] (word, start, end)."""
    return [list(spec[i:i + 3]) for i in range(0, len(spec), 3)]


def texts(sents):
    return [[w[0] for w in s] for s in sents]


class TempDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name

    def path(self, name, text):
        p = os.path.join(self.dir, name)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p


class Islands(TempDir):
    def test_edges_snap_outward_to_the_0_04_s_grid_and_reel_time_runs_on(self):
        isl = load_islands(self.path('isl.json', json.dumps([[1.01, 2.0], [3.5, 4.23]])))
        self.assertEqual(len(isl), 2)
        expected = [(1.00, 2.00, 0.00, 1.00), (3.48, 4.24, 1.00, 1.76)]
        for got, want in zip(isl, expected):
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w, places=6)

    def test_python_file_with_isl_reads_the_same_as_json(self):
        py = load_islands(self.path('isl.py', 'ISL = [(1.01, 2.0), (3.5, 4.23)]\n'))
        js = load_islands(self.path('isl.json', '[[1.01, 2.0], [3.5, 4.23]]'))
        self.assertEqual(py, js)

    def test_the_day4_example_islands_file_loads(self):
        isl = load_islands(DAY4_ISLANDS)
        self.assertEqual(len(isl), 11)
        self.assertEqual(isl[0][2], 0.0)
        for (a, b, r0, r1), nxt in zip(isl, isl[1:] + [None]):
            self.assertAlmostEqual(r1 - r0, b - a, places=6)          # an island keeps its length on the reel
            if nxt: self.assertAlmostEqual(nxt[2], r1, places=6)      # islands are butted: no gap on the reel

    def test_no_islands_file(self):
        self.assertIsNone(load_islands(None))
        self.assertIsNone(load_islands(''))


class ToReel(unittest.TestCase):
    ISL = [(1.0, 2.0, 0.0, 1.0), (3.48, 4.24, 1.0, 1.76)]

    def test_source_time_inside_an_island_maps_onto_the_reel(self):
        self.assertAlmostEqual(to_reel(1.5, self.ISL), 0.5)
        self.assertAlmostEqual(to_reel(3.6, self.ISL), 1.12)

    def test_island_edges_belong_to_the_island(self):
        self.assertAlmostEqual(to_reel(1.0, self.ISL), 0.0)
        self.assertAlmostEqual(to_reel(4.24, self.ISL), 1.76)

    def test_time_in_a_cut_pause_is_not_on_the_reel(self):
        self.assertIsNone(to_reel(3.0, self.ISL))
        self.assertIsNone(to_reel(0.5, self.ISL))
        self.assertIsNone(to_reel(9.0, self.ISL))

    def test_without_islands_time_is_unchanged(self):
        self.assertEqual(to_reel(7.25, None), 7.25)


class Clean(unittest.TestCase):
    def test_strips_punctuation_but_keeps_numbers_money_and_versions(self):
        self.assertEqual(clean('Studio,'), 'Studio')
        self.assertEqual(clean('"40%"'), '40%')
        self.assertEqual(clean('$20.'), '$20')
        self.assertEqual(clean('₹500!'), '₹500')
        self.assertEqual(clean('GPT-5.'), 'GPT-5')
        self.assertEqual(clean('C++'), 'C++')
        self.assertEqual(clean('4.0'), '4.0')

    def test_apostrophes_go(self):
        self.assertEqual(clean("it's"), 'its')


class Sentences(unittest.TestCase):
    W = words('Claude', 0.0, 0.3, 'is', 0.35, 0.5, 'here.', 0.55, 0.9,
              'Now', 1.0, 1.2, 'it', 1.25, 1.4, 'codes', 1.45, 1.8, 'fast', 2.5, 2.8)

    def test_split_on_end_punctuation_and_on_a_pause_over_0_45_s(self):
        self.assertEqual(texts(sentences(self.W, [])), [['Claude', 'is', 'here.'], ['Now', 'it', 'codes'], ['fast']])

    def test_a_jump_cut_between_two_words_ends_the_sentence(self):
        self.assertEqual(texts(sentences(self.W, [1.5])), [['Claude', 'is', 'here.'], ['Now', 'it'], ['codes'], ['fast']])

    def test_a_jump_cut_after_the_first_word_does_not_leave_it_alone(self):
        self.assertEqual(texts(sentences(self.W, [1.22])), texts(sentences(self.W, [])))

    def test_comment_and_its_keyword_stay_together_across_a_pause(self):
        w = words('Just', 0.0, 0.2, 'comment', 0.25, 0.5, 'BUILD', 1.2, 1.5)
        self.assertEqual(texts(sentences(w, [])), [['Just', 'comment', 'BUILD']])
        w[1][0] = 'say'
        self.assertEqual(texts(sentences(w, [])), [['Just', 'say'], ['BUILD']])

    def test_a_long_run_without_punctuation_is_cut_at_12_words(self):
        w = [[f'w{i}', i * 0.2, i * 0.2 + 0.15] for i in range(15)]
        self.assertEqual([len(s) for s in sentences(w, [])], [12, 3])

    def test_kannada_phrase_mode_ignores_jump_cuts_inside_a_phrase(self):
        self.assertEqual(texts(sentences(self.W, [1.5], phrase_mode=True)), [['Claude', 'is', 'here.'], ['Now', 'it', 'codes'], ['fast']])


class DetectEnergy(unittest.TestCase):
    def energy(self, *tokens):
        return detect_energy([[t, 0.0, 0.1] for t in tokens])

    def test_launch_words_mean_high(self):
        self.assertEqual(self.energy('Google', 'just', 'launched', 'it'), 'high')

    def test_how_to_words_mean_medium(self):
        self.assertEqual(self.energy('first', 'click', 'settings'), 'medium')

    def test_story_words_mean_calm(self):
        self.assertEqual(self.energy('remember', 'the', 'story'), 'calm')

    def test_default_is_medium(self):
        self.assertEqual(self.energy('hello', 'everyone'), 'medium')

    def test_only_the_first_40_words_count(self):
        self.assertEqual(self.energy(*(['hello'] * 40 + ['just', 'launched'])), 'medium')


class RecentHooks(TempDir):
    LOG = ('| date | reel | hook |\n|---|---|---|\n'
           '| 2026-12-01 | a | `strip_slam` |\n'
           '| 2026-11-30 | b | `not_a_hook` |\n'
           '| 2026-11-29 | c | `neg_flash`, then `red_wipe` |\n'
           'a line outside the table with `zoom_punch`\n'
           '| 2026-11-28 | d | `zoom_punch` |\n| 2026-11-27 | e | `rgb_converge` |\n'
           '| 2026-11-26 | f | `halftone_iris` |\n| 2026-11-25 | g | `slice_glitch` |\n')

    def test_newest_five_known_hooks_first_hook_per_row(self):
        log = self.path('hook_log.md', self.LOG)
        self.assertEqual(recent_hooks(log), ['strip_slam', 'neg_flash', 'zoom_punch', 'rgb_converge', 'halftone_iris'])
        self.assertEqual(recent_hooks(log, n=2), ['strip_slam', 'neg_flash'])

    def test_no_log_means_no_recent_hooks(self):
        self.assertEqual(recent_hooks(None), [])
        self.assertEqual(recent_hooks(os.path.join(tempfile.gettempdir(), 'no_such_hook_log.md')), [])


class LabelFor(unittest.TestCase):
    S = words('bring', 0, 1, 'Claude', 1, 2, 'and', 2, 3, 'Codex,', 3, 4, 'inside', 4, 5, 'Android', 5, 6, 'Studio', 6, 7)

    def test_label_is_the_four_words_before_the_keyword_in_lower_case(self):
        self.assertEqual(label_for(self.S, 5, 6), 'claude and codex inside')

    def test_keyword_at_the_start_takes_the_words_after_it(self):
        self.assertEqual(label_for(self.S, 0, 0), 'claude and codex')

    def test_label_is_at_most_28_characters(self):
        s = words('supercalifragilistic', 0, 1, 'expialidocious', 1, 2, 'word', 2, 3, 'KEY', 3, 4)
        self.assertEqual(label_for(s, 3, 3), 'supercalifragilistic expiali')


if __name__ == '__main__':
    unittest.main()
