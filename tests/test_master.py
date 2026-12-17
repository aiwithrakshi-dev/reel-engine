"""Tests for the two functions of engine/master.py: tp() (true peak in dBTP) and limit() (the look-ahead true-peak limiter).

Run from the repo root:
    python3 -m unittest discover -s tests -v

master.py is a script: importing it would master a file (it reads mix_pre.wav, needs soundfile and pyloudnorm, and writes
mix_final.wav). So the tests take only tp and limit out of the file with `ast` and run those on synthetic sound, with the
module-level sample rate `sr` that limit() reads set here. They need NumPy and SciPy, nothing else, and write nothing.

The tests pass the ceiling to limit() themselves instead of relying on its default, so they say nothing about which default is right.
"""
import ast, math, os, unittest

import numpy as np
try: from scipy import signal
except ImportError: signal = None

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SR = 48000


def _load():
    path = os.path.join(ROOT, 'engine', 'master.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('tp', 'limit')]
    ns = {'np': np, 'signal': signal, 'sr': SR}
    exec(compile(ast.Module(keep, []), path, 'exec'), ns)
    return ns


def sine(freq, amp, secs=0.5, phase=0.0, sr=SR):
    t = np.arange(int(secs * sr)) / sr
    return amp * np.sin(2 * np.pi * freq * t + phase)


def stereo(x):
    return np.stack([x, x], axis=1)


@unittest.skipIf(signal is None, 'SciPy is needed to oversample')
class Base(unittest.TestCase):
    def setUp(self):
        self.ns = _load(); self.tp = self.ns['tp']; self.limit = self.ns['limit']


class TruePeak(Base):
    def test_silence_is_minus_240_dbtp(self):
        self.assertAlmostEqual(self.tp(np.zeros((1000, 2))), -240.0, places=6)

    def test_a_half_scale_sine_peaks_at_minus_6_db(self):
        self.assertAlmostEqual(self.tp(stereo(sine(1000, 0.5))), -6.02, delta=0.05)
        self.assertAlmostEqual(self.tp(stereo(sine(1000, 1.0))), 0.0, delta=0.05)

    def test_it_finds_the_peak_between_samples_that_the_samples_miss(self):
        x = stereo(sine(SR / 4, 1.0, phase=math.pi / 4))        # every sample is +-0.707, the wave between them reaches 1.0
        self.assertAlmostEqual(20 * math.log10(np.abs(x).max()), -3.01, delta=0.01)
        self.assertAlmostEqual(self.tp(x), 0.0, delta=0.3)

    def test_it_oversamples_by_4_not_less(self):
        x = stereo(sine(SR / 4, 1.0, phase=3 * math.pi / 8))     # the top of the wave falls a quarter of a sample off the sample grid
        self.assertAlmostEqual(20 * math.log10(np.abs(x).max()), -0.69, delta=0.01)
        self.assertAlmostEqual(self.tp(x), 0.0, delta=0.3)       # at 2x oversampling the highest point checked would still be at -0.69

    def test_the_loudest_channel_and_either_polarity_count(self):
        x = np.stack([sine(1000, 0.1), sine(1000, 0.5)], axis=1)
        self.assertAlmostEqual(self.tp(x), self.tp(stereo(sine(1000, 0.5))), places=9)
        self.assertAlmostEqual(self.tp(-x), self.tp(x), places=9)
        dip = np.zeros((2000, 2)); dip[1000] = -0.5              # only a downward spike: sine waves go up as far as down and would not show this
        self.assertAlmostEqual(self.tp(dip), -6.02, delta=0.1)

    def test_doubling_the_level_adds_6_02_db(self):
        x = stereo(sine(1000, 0.2))
        self.assertAlmostEqual(self.tp(2 * x) - self.tp(x), 20 * math.log10(2), places=6)


class Limit(Base):
    def gain(self, y, out, i):
        return out[i, 0] / y[i, 0]

    def test_a_signal_under_the_ceiling_comes_back_unchanged(self):
        y = stereo(sine(1000, 0.3))                            # -10.5 dBTP, ceiling -2.9
        out = self.limit(y, -2.9)
        np.testing.assert_array_equal(out, y)

    def test_the_true_peak_ends_at_or_under_the_ceiling(self):
        for ceil in (-1.0, -2.9, -6.0):
            with self.subTest(ceil=ceil):
                y = stereo(sine(1000, 1.0))
                self.assertLessEqual(self.tp(self.limit(y, ceil)), ceil + 0.05)
                self.assertGreater(self.tp(self.limit(y, ceil)), ceil - 0.5)       # and it is not turned down much further than that

    def test_it_limits_the_peak_between_samples_not_just_the_sample_peak(self):
        y = stereo(sine(SR / 4, 1.0, phase=math.pi / 4))        # sample peak -3.01 dB, true peak about 0 dB
        self.assertLessEqual(self.tp(self.limit(y, -3.5)), -3.4)      # a limiter that only looked at the samples would leave it near -0.5

    def test_it_only_turns_the_sound_down_and_keeps_the_sign_and_shape(self):
        y = stereo(sine(1000, 1.0)); y_before = y.copy()
        out = self.limit(y, -6.0)
        self.assertEqual(out.shape, y.shape)
        self.assertTrue(np.all(np.abs(out) <= np.abs(y) + 1e-12)); self.assertTrue(np.all(out * y >= 0))
        np.testing.assert_array_equal(y, y_before)             # the input is not changed

    def test_both_channels_get_the_same_gain_and_the_louder_one_sets_it(self):
        for left, right in ((1.0, 0.25), (0.25, 1.0)):
            with self.subTest(left=left, right=right):
                y = np.stack([sine(1000, left), sine(1000, right)], axis=1)
                out = self.limit(y, -6.0); loud = np.abs(y).min(axis=1) > 0.1
                np.testing.assert_allclose(out[loud, 0] / y[loud, 0], out[loud, 1] / y[loud, 1], rtol=1e-9)
                self.assertLess(self.tp(out), -5.9)             # the quiet channel is turned down together with the loud one

    def spike(self, sr=SR):
        self.ns['sr'] = sr
        y = np.full((sr, 2), 0.1); p = sr // 4; y[p] = 1.0
        return y, self.limit(y, -6.0), p

    def test_the_gain_is_already_down_3_ms_before_the_peak(self):
        for sr in (48000, 24000):                              # limit() reads the module-level sample rate
            with self.subTest(sr=sr):
                y, out, p = self.spike(sr); la = int(0.003 * sr)
                self.assertEqual(self.gain(y, out, p - la - 2), 1.0)
                self.assertLess(self.gain(y, out, p - la), 0.51)
                self.assertLess(self.gain(y, out, p), 0.51)

    def test_the_gain_comes_back_with_a_60_ms_time_constant(self):
        for sr in (48000, 24000):
            with self.subTest(sr=sr):
                y, out, p = self.spike(sr); la = int(0.003 * sr); k = int(0.06 * sr)
                dip = 1 - self.gain(y, out, p + la)            # the gain is held at its lowest until 3 ms after the peak
                self.assertAlmostEqual((1 - self.gain(y, out, p + la + k)) / dip, math.exp(-1), places=6)
                self.assertGreater(self.gain(y, out, p + la + 5 * k), 1 - dip * 0.01)       # five time constants on: back within 1 % of the dip


if __name__ == '__main__':
    unittest.main()
