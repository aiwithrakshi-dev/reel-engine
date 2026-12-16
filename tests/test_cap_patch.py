"""Tests for the three small functions in engine/cap_patch.py that decide which frames of the A-roll have a flipped cap crown:
redscore (how much of the cap region is red), whitescore (how much of the crown is white logo) and nearest_clean (which clean
frame to paste the crown from).

Run from the repo root:
    python3 -m unittest discover -s tests -v

cap_patch.py is a script: importing it reads aroll_tight30.mp4 and starts ffmpeg. So the tests take only the three definitions
out of the file with `ast` and run those, on synthetic 1080x1920 BGR frames and a made-up list of clean and bad frames. They need
numpy only; nothing is read from or written to disk.
"""
import ast, os, unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load(**names):
    """redscore, whitescore and nearest_clean from engine/cap_patch.py, run in a namespace that also holds `names` (what the
    script has defined by the time nearest_clean runs: N, the frame count, and good(), which tells a clean frame)."""
    path = os.path.join(ROOT, 'engine', 'cap_patch.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('redscore', 'whitescore', 'nearest_clean')]
    ns = {'np': np, **names}
    exec(compile(ast.Module(keep, []), path, 'exec'), ns)
    return ns


NS = _load()
redscore, whitescore = NS['redscore'], NS['whitescore']


def frame(value=(0, 0, 0)):
    return np.full((1920, 1080, 3), value, np.uint8)


class RedScore(unittest.TestCase):
    def test_a_frame_with_no_red_scores_0_and_a_red_cap_region_scores_1(self):
        self.assertEqual(redscore(frame((40, 40, 40))), 0.0)
        f = frame(); f[500:720, 340:740] = (0, 0, 200)                 # BGR red
        self.assertEqual(redscore(f), 1.0)

    def test_it_is_the_share_of_the_region_that_is_red(self):
        f = frame(); f[500:720, 340:540] = (0, 0, 200)                 # the left half of the 400 px wide region
        self.assertAlmostEqual(redscore(f), 0.5)

    def test_red_outside_the_cap_region_is_ignored(self):
        f = frame(); f[0:500, :] = (0, 0, 200); f[720:, :] = (0, 0, 200); f[500:720, :340] = (0, 0, 200); f[500:720, 740:] = (0, 0, 200)
        self.assertEqual(redscore(f), 0.0)

    def test_red_has_to_be_above_120_and_1_8_times_both_other_channels(self):
        for bgr, want in (((0, 0, 121), 1.0), ((0, 0, 120), 0.0),             # red above 120
                          ((111, 111, 200), 1.0), ((112, 111, 200), 0.0),       # 200 > 1.8 * 111 = 199.8, but not 1.8 * 112 = 201.6 (blue)
                          ((111, 112, 200), 0.0)):                              # ... or green
            f = frame(); f[500:720, 340:740] = bgr
            with self.subTest(bgr=bgr): self.assertEqual(redscore(f), want)


class WhiteScore(unittest.TestCase):
    def test_a_white_crown_region_scores_1_and_a_dark_one_0(self):
        self.assertEqual(whitescore(frame((30, 30, 30))), 0.0)
        f = frame(); f[470:600, 380:690] = 255
        self.assertEqual(whitescore(f), 1.0)

    def test_every_channel_has_to_be_above_190(self):
        for bgr, want in (((191, 191, 191), 1.0), ((190, 191, 191), 0.0), ((191, 190, 191), 0.0), ((191, 191, 190), 0.0)):
            f = frame(); f[470:600, 380:690] = bgr
            with self.subTest(bgr=bgr): self.assertEqual(whitescore(f), want)

    def test_it_is_the_share_of_the_region_and_white_outside_it_is_ignored(self):
        f = frame(); f[470:535, 380:690] = 255                         # the top half of the 130 px high region
        self.assertAlmostEqual(whitescore(f), 0.5)
        g = frame(); g[:470] = 255; g[600:] = 255; g[:, :380] = 255; g[:, 690:] = 255
        self.assertEqual(whitescore(g), 0.0)


class NearestClean(unittest.TestCase):
    @staticmethod
    def pick(i, clean, N=200):
        return _load(N=N, good=lambda j: j in clean)['nearest_clean'](i)

    def test_the_closest_clean_frame_wins_either_side(self):
        self.assertEqual(self.pick(50, {47}), 47)
        self.assertEqual(self.pick(50, {53}), 53)
        self.assertEqual(self.pick(50, {45, 52}), 52)

    def test_at_equal_distance_the_later_frame_is_taken(self):
        self.assertEqual(self.pick(50, {48, 52}), 52)

    def test_it_looks_up_to_39_frames_away_and_no_further(self):
        self.assertEqual(self.pick(100, {61}), 61); self.assertEqual(self.pick(100, {139}), 139)
        self.assertIsNone(self.pick(100, {60})); self.assertIsNone(self.pick(100, {140}))

    def test_frames_before_the_first_and_after_the_last_are_not_looked_at(self):
        self.assertEqual(self.pick(2, {0}), 0)
        self.assertIsNone(self.pick(2, {-1}))
        self.assertEqual(self.pick(197, {199}, N=200), 199)
        self.assertIsNone(self.pick(197, {200}, N=200))

    def test_with_no_clean_frame_at_all_the_answer_is_none(self):
        self.assertIsNone(self.pick(50, set()))


if __name__ == '__main__':
    unittest.main()
