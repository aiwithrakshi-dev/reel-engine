"""Tests for the hook library in engine/hooks.py: the HOOKS table, apply_hook() and pick_hook().

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and OpenCV (what hooks.py already imports): the frames are synthetic noise, no media, fonts or
ffmpeg. They check how the hooks are wired together, not how any hook looks, so adding or retuning a hook does not
break them. The rule behind pick_hook is the one in the skill: a reel never repeats a recent hook.
"""
import os, random, sys, unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import hooks

ENERGIES = {'high', 'medium', 'calm'}


def noise_frame(seed=0):
    """A 1080 x 1920 float32 frame of seeded noise (0..255), the shape and range the hooks work on."""
    return np.random.RandomState(seed).uniform(0, 255, (hooks.H, hooks.W, 3)).astype(np.float32)


class HooksTable(unittest.TestCase):
    def test_every_entry_is_function_frames_energy_sfx(self):
        for name, (fn, frames, energy, sfx) in hooks.HOOKS.items():
            self.assertTrue(callable(fn), name)
            self.assertIsInstance(frames, int, name)
            self.assertGreater(frames, 0, name)
            self.assertIn(energy, ENERGIES, name)
            self.assertTrue(sfx.strip(), f'{name} has no paired SFX')

    def test_a_hook_is_filed_under_its_function_name(self):
        for name, (fn, _, _, _) in hooks.HOOKS.items():
            self.assertEqual(fn.__name__, name)

    def test_every_energy_has_at_least_one_hook(self):
        for energy in ENERGIES:
            self.assertTrue([k for k, v in hooks.HOOKS.items() if v[2] == energy], energy)


class ApplyHook(unittest.TestCase):
    def test_every_hook_changes_its_first_frame(self):
        base = noise_frame()
        for name in hooks.HOOKS:
            c = base.copy()
            hooks.apply_hook(name, c, 0)
            self.assertFalse(np.array_equal(c, base), f'{name} left frame 0 untouched')

    def test_nothing_is_drawn_before_the_start_or_after_the_last_frame(self):
        base = noise_frame(1)
        for name, (_, frames, _, _) in hooks.HOOKS.items():
            for g in (-1, frames, frames + 30):
                c = base.copy()
                hooks.apply_hook(name, c, g)
                self.assertTrue(np.array_equal(c, base), f'{name} changed frame {g}')

    def test_the_same_frame_gives_the_same_picture(self):
        base = noise_frame(2)
        for name in hooks.HOOKS:
            a, b = base.copy(), base.copy()
            hooks.apply_hook(name, a, 2)
            hooks.apply_hook(name, b, 2)
            self.assertTrue(np.array_equal(a, b), f'{name} is not repeatable')

    def test_the_canvas_is_changed_in_place_and_keeps_its_shape(self):
        c = noise_frame(3)
        before = c.shape
        hooks.apply_hook('red_wipe', c, 0)
        self.assertEqual(c.shape, before)
        self.assertEqual(c.dtype, np.float32)

    def test_an_unknown_hook_name_raises_keyerror(self):
        with self.assertRaises(KeyError):
            hooks.apply_hook('no_such_hook', noise_frame(), 0)


class PickHook(unittest.TestCase):
    def test_never_picks_a_recent_hook(self):
        names = sorted(hooks.HOOKS)
        for energy in ENERGIES:
            for seed in range(20):
                recent = names[seed % 4: seed % 4 + 3]
                self.assertNotIn(hooks.pick_hook(energy, recent, seed), recent)

    def test_picks_the_requested_energy_when_one_is_free(self):
        for energy in ENERGIES:
            for seed in range(10):
                self.assertEqual(hooks.HOOKS[hooks.pick_hook(energy, [], seed)][2], energy)

    def test_same_seed_same_hook_and_seeds_can_differ(self):
        self.assertEqual(hooks.pick_hook('high', [], 5), hooks.pick_hook('high', [], 5))
        self.assertGreater(len({hooks.pick_hook('high', [], s) for s in range(30)}), 1)

    def test_falls_back_to_the_next_energy_when_all_of_one_are_recent(self):
        high = [k for k, v in hooks.HOOKS.items() if v[2] == 'high']
        for seed in range(10):
            pick = hooks.pick_hook('high', high, seed)
            self.assertEqual(hooks.HOOKS[pick][2], 'medium')

    def test_a_hook_of_another_energy_is_used_before_a_recent_one_is_repeated(self):
        recent = [k for k, v in hooks.HOOKS.items() if v[2] in ('calm', 'medium')][:5]      # the five hooks 'calm' can fall back on
        self.assertEqual(len(recent), 5)
        for seed in range(20):
            self.assertNotIn(hooks.pick_hook('calm', recent, seed), recent)

    def test_when_every_hook_is_recent_only_the_newest_is_avoided(self):
        recent = sorted(hooks.HOOKS)
        for seed in range(10):
            self.assertNotEqual(hooks.pick_hook('calm', recent, seed), recent[-1])

    def test_an_unknown_energy_raises_keyerror(self):
        with self.assertRaises(KeyError):
            hooks.pick_hook('wild', [])


class Blocks(unittest.TestCase):
    """hooks._blocks: the solid squares that the mosaic and glitch hooks scatter. Same seed, same squares."""

    def blank(self):
        return np.zeros((hooks.H, hooks.W, 3), np.float32)

    def test_a_seed_repeats_the_blocks_and_another_seed_moves_them(self):
        a, b, c = self.blank(), self.blank(), self.blank()
        hooks._blocks(a, random.Random(5), 6, 120, 900, 320, 1200)
        hooks._blocks(b, random.Random(5), 6, 120, 900, 320, 1200)
        hooks._blocks(c, random.Random(6), 6, 120, 900, 320, 1200)
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))

    def test_zero_blocks_leave_the_frame_alone(self):
        f = noise_frame(1); before = f.copy()
        hooks._blocks(f, random.Random(0), 0, 120, 900, 320, 1200)
        self.assertTrue(np.array_equal(f, before))

    def test_one_block_is_one_square_of_the_listed_size_and_colour_on_the_6_px_grid(self):
        for side in (18, 30):
            for seed in range(10):
                f = self.blank()
                hooks._blocks(f, random.Random(seed), 1, 120, 900, 320, 1200, sizes=(side,), cols=[(10, 20, 30)])
                ys, xs = np.nonzero(f.any(axis=2))
                self.assertEqual((ys.max() - ys.min() + 1, xs.max() - xs.min() + 1), (side, side), (side, seed))
                self.assertEqual((ys.min() % 6, xs.min() % 6), (0, 0), (side, seed))
                self.assertEqual(np.unique(f[ys, xs], axis=0).tolist(), [[10, 20, 30]], (side, seed))

    def test_squares_start_inside_the_box_and_use_only_the_listed_colours(self):
        f = self.blank()
        hooks._blocks(f, random.Random(2), 40, 120, 900, 320, 1200)
        ys, xs = np.nonzero(f.any(axis=2))
        self.assertGreaterEqual(xs.min(), 120); self.assertGreaterEqual(ys.min(), 318)
        self.assertLessEqual(xs.max(), 900 + 42); self.assertLessEqual(ys.max(), 1200 + 42)
        used = {tuple(int(v) for v in px) for px in np.unique(f[ys, xs], axis=0)}
        self.assertTrue(used <= {tuple(c) for c in hooks.BLOCKS}, used)


class Scale(unittest.TestCase):
    """hooks._scale: a copy of the frame zoomed about a point."""

    def test_scale_one_is_a_copy_with_the_same_pixels(self):
        f = noise_frame(2); before = f.copy()
        out = hooks._scale(f, 1.0)
        self.assertTrue(np.array_equal(out, f))
        self.assertIsNot(out, f)
        self.assertTrue(np.array_equal(f, before))

    def test_the_input_is_not_changed_and_the_shape_and_type_are_kept(self):
        f = noise_frame(3); before = f.copy()
        for s, blur in ((0.92, 0), (1.06, 4)):
            out = hooks._scale(f, s, blur=blur)
            self.assertEqual((out.shape, out.dtype), (f.shape, f.dtype))
            self.assertTrue(np.array_equal(f, before))

    def test_the_centre_point_stays_where_it_is(self):
        f = noise_frame(4)
        for cx, cy in ((540, 960), (300, 700)):
            out = hooks._scale(f, 2.0, cx, cy)
            self.assertTrue(np.allclose(out[cy, cx], f[cy, cx]), (cx, cy))
        self.assertFalse(np.array_equal(hooks._scale(f, 2.0), f))

    def test_a_flat_frame_stays_flat_even_where_the_border_is_repeated_and_blurred(self):
        flat = np.full((hooks.H, hooks.W, 3), 77.0, np.float32)
        self.assertTrue(np.allclose(hooks._scale(flat, 0.9, blur=5), 77.0))

    def test_blur_smooths_a_noisy_frame(self):
        f = noise_frame(5)
        self.assertLess(hooks._scale(f, 1.0, blur=3).std(), f.std() / 2)


class DocumentedFrames(unittest.TestCase):
    """What the hook docstrings promise for particular frames, checked on the pixels (not how the hook looks): the colour of the squares
    in neg_flash, the shifts in rgb_converge and the red frame in face_punch. Frames are seeded noise, so exact colours cannot occur by chance."""
    CYAN = np.array(hooks.CYAN, np.float32); RED = np.array(hooks.RED, np.float32)

    def painted(self, c, colour):
        return int((c == colour).all(2).sum())

    def test_neg_flash_draws_two_48_px_squares_cyan_for_the_first_two_steps_and_red_for_the_third(self):
        for g in range(0, 6):
            with self.subTest(frame=g):
                c = noise_frame(); hooks.neg_flash(c, g)
                cyan, red = self.painted(c, self.CYAN), self.painted(c, self.RED)
                mine, other = (cyan, red) if g < 4 else (red, cyan)
                self.assertTrue(48 * 48 <= mine <= 2 * 48 * 48, (g, mine)); self.assertEqual(other, 0)

    def test_neg_flash_draws_no_squares_from_frame_6_on_and_nothing_after_frame_11(self):
        for g in (6, 9, 11):
            c = noise_frame(); hooks.neg_flash(c, g); self.assertEqual(self.painted(c, self.CYAN) + self.painted(c, self.RED), 0)
        c = noise_frame(); hooks.neg_flash(c, 12); self.assertTrue(np.array_equal(c, noise_frame()))

    def test_rgb_converge_shifts_red_right_blue_left_and_green_down_by_half_as_much(self):
        shifts = [90, 60, 34, 16, 6]
        o = noise_frame()
        for k, s in enumerate(shifts):
            for g in (2 * k, 2 * k + 1):
                with self.subTest(frame=g, shift=s):
                    c = o.copy(); hooks.rgb_converge(c, g)
                    y = 3                                                         # rows 0-1 of every 6 are the darkened ones; 3 is not
                    self.assertTrue(np.array_equal(c[y, s:, 0], o[y, :-s, 0]))     # red moved right by s
                    self.assertTrue(np.array_equal(c[y, :-s, 2], o[y, s:, 2]))     # blue moved left by s
                    self.assertTrue(np.array_equal(c[51, :, 1], o[51 - s // 2, :, 1]))   # green moved down by s // 2 (row 51 is not darkened)

    def test_rgb_converge_darkens_two_rows_in_every_six_and_the_last_step_gives_the_frame_back_unchanged(self):
        c = noise_frame(); hooks.rgb_converge(c, 0)
        self.assertTrue(np.all(c[0:2] <= 255 * 0.65 + 1e-3))                    # the first step darkens those rows by 35 %
        o = noise_frame(); c = o.copy(); hooks.rgb_converge(c, 10); self.assertTrue(np.array_equal(c, o))
        c = o.copy(); hooks.rgb_converge(c, 11); self.assertTrue(np.array_equal(c, o))

    def test_face_punch_draws_a_14_px_red_frame_on_the_third_step_only(self):
        for g in range(0, 14):
            with self.subTest(frame=g):
                c = noise_frame(); hooks.face_punch(c, g)
                edge = [c[:14], c[-14:], c[:, :14], c[:, -14:]]
                self.assertEqual(all(bool((e == self.RED).all()) for e in edge), g // 2 == 2)
        c = noise_frame(); hooks.face_punch(c, 4)
        self.assertFalse(bool((c[14, 540] == self.RED).all()))                  # only the edge, not the picture


if __name__ == '__main__':
    unittest.main()
