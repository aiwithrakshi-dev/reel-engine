"""Tests for the small functions in engine/audio.py that need no music, no ffmpeg and no librosa: sh, env, sine_sweep, lp, hp, the
sound effects s_impact, s_glitch, s_tick, s_blip, s_boom and s_pop, and place().

Run from the repo root:
    python3 -m unittest discover -s tests -v

audio.py is a script: importing it does the whole Day 4 audio job (it reads the per-reel folder, loads the music with librosa, runs
ffmpeg and writes the WAV files). So the tests take only those functions out of the file with `ast` (the way tests/test_batch_audit.py
does for batch_audit.py) and run them with the sample rate SR and a seeded random generator `rng` given here. They need NumPy and SciPy
and write nothing. The effects that go through librosa's STFT (bandsweep, s_zap, s_whoosh, s_riser, s_swish) are tested in LibrosaEffects,
which is skipped when librosa is not installed (librosa is imported only there, so the other tests do not wait for it).

The random effects are checked for what has to hold for any seed (length, bounds, which part is fixed, which frequencies can come
up), so a change of NumPy's random stream does not break them.
"""
from __future__ import annotations
import ast, math, os, subprocess, unittest

import numpy as np
try: from scipy import signal
except ImportError: signal = None

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SR = 48000
NAMES = ('sh', 'env', 'sine_sweep', 'lp', 'hp', 's_impact', 's_glitch', 's_tick', 's_blip', 's_boom', 's_pop', 'place',
         'bandsweep', 's_zap', 's_whoosh', 's_riser', 's_swish')


def _functions():
    path = os.path.join(ROOT, 'engine', 'audio.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    return path, [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in NAMES]


def load(seed=3, librosa=None):
    """The functions, in a fresh namespace with SR and a generator seeded `seed` (audio.py seeds its own with 3). `librosa` is the module
    the STFT effects (bandsweep and what is built on it) call; the other functions do not use it."""
    path, keep = _functions()
    ns = {'np': np, 'signal': signal, 'subprocess': subprocess, 'math': math, 'SR': SR, 'rng': np.random.default_rng(seed), 'librosa': librosa}
    exec(compile(ast.Module(keep, []), path, 'exec'), ns)
    return ns


def rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


def crossings(x):
    return int(np.sum(np.signbit(x[1:]) != np.signbit(x[:-1])))


def tone(freq, secs=1.0):
    return np.sin(2 * np.pi * freq * np.arange(int(secs * SR)) / SR)


def peak_hz(x):
    return np.abs(np.fft.rfft(x)).argmax() * SR / len(x)


def centroid(x):
    """Where the energy of `x` sits: its spectral centroid in Hz."""
    s = np.abs(np.fft.rfft(x)); return float((s * np.fft.rfftfreq(len(x), 1 / SR)).sum() / s.sum())


@unittest.skipIf(signal is None, 'SciPy is needed for the filters')
class Base(unittest.TestCase):
    def setUp(self):
        self.ns = load()


class Shell(Base):
    def test_a_command_that_succeeds_returns_its_result(self):
        self.assertEqual(self.ns['sh']('exit 0').returncode, 0)

    def test_a_command_that_fails_raises_calledprocesserror(self):
        with self.assertRaises(subprocess.CalledProcessError) as cm: self.ns['sh']('exit 3')
        self.assertEqual(cm.exception.returncode, 3)


class Envelope(Base):
    def test_it_starts_at_zero_peaks_at_the_end_of_the_attack_and_decays_with_the_time_constant(self):
        e = self.ns['env'](SR, 0.002, 0.2); a = int(0.002 * SR)
        self.assertEqual(len(e), SR); self.assertEqual(e[0], 0.0)
        self.assertEqual(int(e.argmax()), a)
        self.assertAlmostEqual(float(e[a]), math.exp(-0.002 / 0.2), places=9)
        self.assertAlmostEqual(float(e[a + int(0.2 * SR)] / e[a]), math.exp(-1), places=6)       # one time constant later: 1/e of the peak
        self.assertTrue(np.all(np.diff(e[a:]) < 0))

    def test_the_attack_is_a_straight_line(self):
        e = self.ns['env'](SR, 0.01, 1e9); a = int(0.01 * SR)           # a huge time constant: no decay to speak of
        np.testing.assert_allclose(e[:a], np.arange(a) / (0.01 * SR), atol=1e-6)

    def test_an_attack_of_zero_is_a_tenth_of_a_millisecond_not_a_division_by_zero(self):
        e = self.ns['env'](1000, 0, 0.2)
        np.testing.assert_array_equal(e, self.ns['env'](1000, 1e-4, 0.2))
        self.assertEqual(e[0], 0.0); self.assertAlmostEqual(float(e[4]), (4 / SR) / 1e-4 * math.exp(-(4 / SR) / 0.2), places=9)
        self.assertGreater(float(e[5]), 0.99)                   # 5 samples are 0.104 ms: the ramp is done


class SineSweep(Base):
    def test_a_sweep_that_stays_put_is_a_pure_tone(self):
        x = self.ns['sine_sweep'](SR, 440, 440)
        self.assertAlmostEqual(peak_hz(x), 440, delta=1); self.assertLessEqual(float(np.abs(x).max()), 1.0)
        self.assertLess(abs(float(x[0])), 0.1)                  # a sine, not a cosine: it starts near zero

    def test_the_frequency_moves_from_f0_to_f1(self):
        up = self.ns['sine_sweep'](SR, 200, 2000); down = self.ns['sine_sweep'](SR, 2000, 200); tenth = SR // 10
        self.assertGreater(crossings(up[-tenth:]), 5 * crossings(up[:tenth]))
        self.assertGreater(crossings(down[:tenth]), 5 * crossings(down[-tenth:]))
        self.assertEqual(len(up), SR)

    def test_the_sweep_is_exponential_so_the_middle_is_at_the_geometric_mean(self):
        up = self.ns['sine_sweep'](SR, 200, 2000)              # sqrt(200 * 2000) = 632 Hz in the middle, where a straight line would give 1100
        middle = up[int(0.45 * SR):int(0.55 * SR)]             # 0.1 s of it crosses zero about 2 * 632 * 0.1 = 126 times
        self.assertAlmostEqual(crossings(middle), 126, delta=8)


class Filters(Base):
    def gain(self, fn, freq, fc):
        x = tone(freq); y = self.ns[fn](x, fc)
        return rms(y[SR // 10:]) / rms(x[SR // 10:])          # leave out the first 0.1 s, where the filter is still settling

    def test_lowpass_is_3_db_down_at_the_cut_off_and_passes_low_and_blocks_high(self):
        for fc in (500, 2000):
            with self.subTest(fc=fc):
                self.assertAlmostEqual(self.gain('lp', fc, fc), math.sqrt(0.5), delta=0.01)
                self.assertGreater(self.gain('lp', fc / 10, fc), 0.99)
                self.assertLess(self.gain('lp', fc * 10, fc), 0.03)
        self.assertTrue(0.005 < self.gain('lp', 5000, 500) < 0.02)       # a decade up: -40 dB, which is what 2nd order means (1st would be -20, 3rd -60)

    def test_highpass_is_3_db_down_at_the_cut_off_and_passes_high_and_blocks_low(self):
        for fc in (500, 2000):
            with self.subTest(fc=fc):
                self.assertAlmostEqual(self.gain('hp', fc, fc), math.sqrt(0.5), delta=0.01)
                self.assertGreater(self.gain('hp', fc * 10, fc), 0.99)
                self.assertTrue(0.005 < self.gain('hp', fc / 10, fc) < 0.02)         # a decade down: -40 dB, 2nd order


class Effects(Base):
    def test_lengths_follow_the_docstrings(self):
        ns = self.ns
        self.assertEqual(len(ns['s_impact']()), int(SR * 0.9)); self.assertEqual(len(ns['s_impact'](1.0)), int(SR * 0.9))
        self.assertEqual(len(ns['s_impact'](1.2)), int(SR * 1.5)); self.assertEqual(len(ns['s_impact'](1.6)), int(SR * 1.5))
        for L in (0.09, 0.25, 0.5): self.assertEqual(len(ns['s_glitch'](L)), int(SR * L))
        self.assertEqual(len(ns['s_tick']()), int(SR * 0.012)); self.assertEqual(len(ns['s_blip']()), int(SR * 0.05))
        self.assertEqual(len(ns['s_boom']()), int(SR * 0.6)); self.assertEqual(len(ns['s_pop']()), int(SR * 0.09))

    def test_every_effect_is_finite_and_starts_silent(self):
        ns = self.ns
        for name, sound in (('impact', ns['s_impact'](1.2)), ('glitch', ns['s_glitch']()), ('tick', ns['s_tick']()), ('blip', ns['s_blip']()),
                            ('boom', ns['s_boom']())):
            with self.subTest(effect=name):
                self.assertTrue(np.all(np.isfinite(sound))); self.assertEqual(sound[0], 0.0)      # no click at the start: each one fades in from zero
        self.assertTrue(np.all(np.isfinite(ns['s_pop']())))

    def test_impact_is_saturated_below_0_9_and_dies_away(self):
        for seed in range(3):
            with self.subTest(seed=seed):
                x = load(seed)['s_impact'](1.2)
                self.assertLess(float(np.abs(x).max()), 0.9)
                self.assertLess(rms(x[-len(x) // 4:]), 0.5 * rms(x[:len(x) // 4]))

    def test_glitch_fades_out_on_average(self):
        first, last = [], []
        for seed in range(10):
            x = load(seed)['s_glitch'](0.5); q = len(x) // 4; first.append(rms(x[:q])); last.append(rms(x[-q:]))
        self.assertLess(float(np.mean(last)), float(np.mean(first)))

    def test_blip_is_a_square_wave_at_one_of_four_pitches_and_never_louder_than_0_25(self):
        seen = set()
        for seed in range(40):
            x = load(seed)['s_blip'](); seen.add(round(peak_hz(x) / 100) * 100); self.assertLessEqual(float(np.abs(x).max()), 0.25)
        self.assertEqual(seen, {1200, 1500, 1800, 2400})

    def test_boom_is_a_low_sine_sweep_and_the_same_every_time(self):
        x = self.ns['s_boom'](); y = load(99)['s_boom']()
        np.testing.assert_array_equal(x, y)                    # no random numbers in it
        self.assertTrue(30 < peak_hz(x) < 70, peak_hz(x)); self.assertLessEqual(float(np.abs(x).max()), 0.75)

    def test_only_the_first_60_samples_of_a_pop_are_random(self):
        a, b = load(1)['s_pop'](), load(2)['s_pop']()
        np.testing.assert_array_equal(a[60:], b[60:])
        self.assertFalse(np.array_equal(a[:10], b[:10])); self.assertFalse(np.array_equal(a[50:60], b[50:60]))


@unittest.skipIf(signal is None, 'SciPy is needed for the filters')
class LibrosaEffects(unittest.TestCase):
    """The effects that go through librosa's STFT. Their noise is random, so each check is one that holds for any seed (three are tried)."""
    SEEDS = (1, 2, 3)

    @classmethod
    def setUpClass(cls):
        try: import librosa
        except ImportError: raise unittest.SkipTest('librosa is needed for the STFT effects')
        cls.librosa = librosa

    def fns(self, seed=3):
        return load(seed, self.librosa)

    def test_bandsweep_has_the_length_asked_for_and_its_peak_is_1(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                y = self.fns(seed)['bandsweep'](24000, 400, 7000, 0.5)
                self.assertEqual(len(y), 24000); self.assertTrue(np.all(np.isfinite(y)))
                self.assertTrue(0.999 < float(np.abs(y).max()) <= 1.0)          # divided by its own peak (plus 1e-9)

    def test_bandsweep_moves_its_band_from_f0_to_f1_in_either_direction(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                ns = self.fns(seed); n = 24000; t = n // 3
                up = ns['bandsweep'](n, 400, 7000, 0.5); down = ns['bandsweep'](n, 7000, 400, 0.5)
                a, b, c = (centroid(up[i * t:(i + 1) * t]) for i in range(3))
                self.assertTrue(a < b < c and a < 2500 and c > 4500, (a, b, c))
                a, b, c = (centroid(down[i * t:(i + 1) * t]) for i in range(3))
                self.assertTrue(a > b > c and a > 4500 and c < 2500, (a, b, c))

    def test_bandsweep_with_f0_equal_to_f1_stays_near_that_frequency(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                ns = self.fns(seed)
                low, high = centroid(ns['bandsweep'](SR, 500, 500, 0.3)), centroid(ns['bandsweep'](SR, 4000, 4000, 0.3))
                self.assertLess(low, 1000); self.assertTrue(3500 < high < 5500, high)

    def test_the_noise_is_the_same_for_the_same_seed_and_not_for_another(self):
        np.testing.assert_array_equal(self.fns(3)['bandsweep'](4800, 400, 7000), self.fns(3)['bandsweep'](4800, 400, 7000))
        self.assertFalse(np.array_equal(self.fns(3)['bandsweep'](4800, 400, 7000), self.fns(4)['bandsweep'](4800, 400, 7000)))

    def test_lengths_follow_the_docstrings(self):
        ns = self.fns()
        self.assertEqual(len(ns['s_zap']()), int(SR * 0.42)); self.assertEqual(len(ns['s_swish']()), int(SR * 0.16))
        for L in (0.3, 0.38): self.assertEqual(len(ns['s_whoosh'](L)), int(SR * L))
        for L in (0.5, 1.0): self.assertEqual(len(ns['s_riser'](L)), int(SR * L))
        self.assertEqual(len(ns['s_whoosh']()), int(SR * 0.38))             # the default length

    def test_zap_whoosh_and_swish_are_bounded_and_fade_in_and_out(self):
        for seed in self.SEEDS:
            ns = self.fns(seed)
            for name, x, ceiling in (('zap', ns['s_zap'](), 0.6), ('whoosh', ns['s_whoosh'](), 0.6), ('swish', ns['s_swish'](), 0.4)):
                with self.subTest(seed=seed, effect=name):
                    n = len(x); mid = rms(x[2 * n // 5:3 * n // 5])
                    self.assertTrue(np.all(np.isfinite(x))); self.assertLess(float(np.abs(x).max()), ceiling)
                    self.assertLess(abs(float(x[0])), 1e-3); self.assertLess(abs(float(x[-1])), 1e-3)
                    self.assertLess(rms(x[:n // 10]), 0.3 * mid)                # a sine window: quiet at both ends, loudest in the middle
                    self.assertLess(rms(x[-n // 10:]), 0.3 * mid)

    def test_the_whoosh_is_the_250_to_3500_hz_sweep_under_a_sine_squared_window_at_0_6(self):
        n = int(SR * 0.3)                                       # the same seed gives the same noise, so the whole sound can be rebuilt
        expect = self.fns(3)['bandsweep'](n, 250, 3500, 0.7) * np.sin(np.linspace(0, np.pi, n)) ** 2 * 0.6
        np.testing.assert_allclose(self.fns(3)['s_whoosh'](0.3), expect, atol=1e-12)

    def test_the_swish_sits_higher_in_the_spectrum_than_the_whoosh(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                ns = self.fns(seed)
                whoosh, swish = centroid(ns['s_whoosh']()), centroid(ns['s_swish']())
                self.assertTrue(1200 < whoosh < 3500, whoosh); self.assertTrue(3500 < swish < 6000, swish)

    def test_the_riser_gets_louder_every_quarter_and_stays_under_0_65(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                x = self.fns(seed)['s_riser'](1.0); q = len(x) // 4
                loud = [rms(x[i * q:(i + 1) * q]) for i in range(4)]
                self.assertTrue(loud[0] < loud[1] < loud[2] < loud[3], loud); self.assertGreater(loud[3], 10 * loud[0])
                self.assertTrue(np.all(np.isfinite(x))); self.assertLess(float(np.abs(x).max()), 0.65)     # at most 0.5 of noise plus 0.15 of sine


class Place(Base):
    def buf(self, n=1000):
        return np.zeros((n, 2))

    def test_pan_minus_1_is_left_only_and_plus_1_is_right_only(self):
        buf = self.buf(); self.ns['place'](buf, 0.0, np.ones(10), 0.0, -1.0)
        self.assertAlmostEqual(buf[0, 0], 1.414); self.assertEqual(buf[0, 1], 0.0); self.assertEqual(buf[10, 0], 0.0)
        buf = self.buf(); self.ns['place'](buf, 0.0, np.ones(10), 0.0, 1.0)
        self.assertAlmostEqual(buf[0, 1], 1.414); self.assertAlmostEqual(buf[0, 0], 0.0)

    def test_the_pan_keeps_the_power_constant_and_the_centre_has_unit_gain_per_side(self):
        for pan in (-1, -0.5, 0, 0.3, 1):
            with self.subTest(pan=pan):
                buf = self.buf(); self.ns['place'](buf, 0.0, np.ones(10), 0.0, pan)
                self.assertAlmostEqual(float(buf[0, 0] ** 2 + buf[0, 1] ** 2), 2.0, delta=0.01)
        buf = self.buf(); self.ns['place'](buf, 0.0, np.ones(10))
        np.testing.assert_allclose(buf[0], [1.0, 1.0], atol=1e-3)

    def test_db_scales_the_level(self):
        a, b = self.buf(), self.buf()
        self.ns['place'](a, 0.0, np.ones(10), 0.0, 0.0); self.ns['place'](b, 0.0, np.ones(10), -20.0, 0.0)
        self.assertAlmostEqual(float(b[0, 0] / a[0, 0]), 0.1, places=9)

    def test_sounds_are_added_to_what_is_already_there_and_start_at_t_seconds(self):
        buf = self.buf(30000); x = np.ones(10)
        self.ns['place'](buf, 0.25, x); self.ns['place'](buf, 0.25, x)
        self.assertEqual(int(np.flatnonzero(buf[:, 0])[0]), 12000); self.assertEqual(int(np.count_nonzero(buf[:, 0])), 10)
        self.assertAlmostEqual(float(buf[12000, 0]), 2 * 0.99985, places=4); self.assertAlmostEqual(float(buf[12000, 1]), 2 * 0.99985, places=4)

    def test_a_sound_that_runs_past_the_end_is_cut_and_one_that_starts_outside_is_skipped(self):
        buf = self.buf(12005); self.ns['place'](buf, 0.25, np.ones(10))         # 0.25 s is sample 12000: 5 samples fit
        self.assertEqual(int(np.count_nonzero(buf[:, 0])), 5); self.assertEqual(buf[11999, 0], 0.0); self.assertNotEqual(buf[12004, 0], 0.0)
        for size, t in ((12000, 0.25), (11995, 0.25), (12000, 0.5), (12000, -0.5)):      # at the end, 5 past it, far past it, before the start
            with self.subTest(size=size, t=t):
                buf = self.buf(size); self.assertIsNone(self.ns['place'](buf, t, np.ones(10)))
                self.assertEqual(float(np.abs(buf).sum()), 0.0)


if __name__ == '__main__':
    unittest.main()
