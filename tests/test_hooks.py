"""Tests for the hook library in engine/hooks.py: the HOOKS table, apply_hook() and pick_hook().

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and OpenCV (what hooks.py already imports): the frames are synthetic noise, no media, fonts or
ffmpeg. Most of them check how the hooks are wired together, not how any hook looks, so adding or retuning a hook does not
break them; DocumentedFrames is the exception and pins, for every hook, the numbers its docstring states (so retuning a hook
means changing its docstring and that test together). The rule behind pick_hook is the one in the skill: a reel never repeats
a recent hook.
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


def grey_noise_frame(seed=0):
    """noise_frame with the same value in all three channels, so that a colour channel that has been moved sideways shows up as
    one channel equal to another one shifted."""
    return np.repeat(noise_frame(seed)[..., :1], 3, axis=2)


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
    in neg_flash, the shifts in rgb_converge, the strips of strip_slam, the bars of letterbox_open, the blinds of shutter_blinds, the
    red frame in face_punch, and for the other five hooks the cells and red mix of pixel_assemble, the slanted band of red_wipe, the
    zoom and colour split of zoom_punch, the disc of halftone_iris and the shifted, tinted slices of slice_glitch. Frames are
    seeded noise, so exact colours cannot occur by chance."""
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

    def test_strip_slam_cuts_five_strips_and_the_first_two_sit_194_px_right_and_594_px_left_of_home_on_the_third_step(self):
        o = noise_frame(); c = o.copy(); hooks.strip_slam(c, 4); hh = hooks.H // 5
        s0, s1, s2, rest = slice(0, hh), slice(hh, 2 * hh), slice(2 * hh, 3 * hh), slice(3 * hh, None)
        self.assertTrue(np.array_equal(c[s0, 200:], o[s0, 6:hooks.W - 194]))                  # strip 0 (from the right) has moved 194 px in, left of it is black and a 12 px red edge sits at x 188
        self.assertTrue(bool((c[s0, :188] == 0).all())); self.assertTrue(bool((c[s0, 188:200] == self.RED).all()))
        self.assertTrue(np.array_equal(c[s1, :480], o[s1, 594:1074]))                         # strip 1 (from the left) is shifted 594 px left of home: its right end is at x 486, the red edge 480-492
        self.assertTrue(bool((c[s1, 480:492] == self.RED).all())); self.assertTrue(bool((c[s1, 492:] == 0).all()))
        self.assertTrue(bool((c[s2, :1074] == 0).all())); self.assertTrue(bool((c[s2, 1074:] == self.RED).all()))   # strip 2 is just starting: off screen, only its red leading edge shows
        self.assertTrue(bool((c[rest] == 0).all()))                                           # strips 3 and 4 have not started: black

    def test_strip_slam_overshoots_by_4_percent_of_the_width_and_gives_the_frame_back_at_the_end(self):
        o = noise_frame(); c = o.copy(); hooks.strip_slam(c, 6); hh = hooks.H // 5          # step 3: strip 0 is 43 px (4 % of 1080) past home, with no red edge any more
        self.assertTrue(np.array_equal(c[:hh, :hooks.W - 43], o[:hh, 43:])); self.assertTrue(bool((c[:hh, hooks.W - 43:] == 0).all()))
        for g in (16, 17, 18):
            c = o.copy(); hooks.strip_slam(c, g); self.assertTrue(np.array_equal(c, o), g)

    def test_letterbox_open_opens_the_bars_from_the_face_line_by_0_8_25_50_75_92_and_100_percent_of_1100_px(self):
        o = noise_frame(); cy = 760
        for k, half in enumerate((0, 88, 275, 550, 825, 1012, 1100)):
            with self.subTest(step=k):
                top, bot = max(0, cy - half), min(hooks.H, cy + half); c = o.copy(); hooks.letterbox_open(c, 2 * k)
                self.assertTrue(bool((c[:max(0, top - 3)] == 0).all())); self.assertTrue(bool((c[bot + 3:] == 0).all()))   # black beyond the 6 px edge lines
                for y in (top, bot):
                    edge = c[max(0, y - 3):min(hooks.H, y + 3)]
                    if k >= 2: self.assertTrue(bool((edge == self.RED).all()))                # red 6 px line on both bar edges
                if k >= 2: self.assertTrue(np.array_equal(c[top + 3:bot - 3], o[top + 3:bot - 3]))   # the picture between the bars is untouched
        c = o.copy(); hooks.letterbox_open(c, 14); self.assertTrue(np.array_equal(c, o))    # after the last step nothing is drawn

    def test_letterbox_open_draws_the_4_px_white_centre_line_on_the_first_two_steps_only(self):
        for k in range(7):
            with self.subTest(step=k):
                c = noise_frame(); hooks.letterbox_open(c, 2 * k)
                self.assertEqual(bool((c[758:762] == 255).all()), k < 2)

    def test_shutter_blinds_start_from_the_middle_and_the_others_follow_one_step_later_for_every_two_blinds_out(self):
        red_edges = lambda c: [i for i in range(12) if bool((c[:, i * 90:i * 90 + 3] == self.RED).all())]
        for k, red in ((0, [5, 6, 7]), (1, list(range(3, 10))), (2, list(range(1, 12))), (3, [0, 1, 2, 3, 4, 8, 9, 10, 11])):
            with self.subTest(step=k):
                c = noise_frame(); hooks.shutter_blinds(c, 2 * k); self.assertEqual(red_edges(c), red)   # a 3 px red line at the left edge of a blind in its first three steps

    def test_shutter_blinds_sit_on_a_dark_background_and_open_from_their_centres_to_30_70_and_100_percent_of_90_px(self):
        dark = np.array((14, 6, 8), np.float32); o = noise_frame()
        c = o.copy(); hooks.shutter_blinds(c, 0)
        self.assertTrue(bool((c[:, :450] == dark).all())); self.assertTrue(bool((c[:, 453:540] == dark).all()))    # every blind is closed in its first step
        for k, share in ((1, 0.3), (2, 0.7)):                                                 # blind 6 lies in x 540-630; its red edge is x 540-543
            c = o.copy(); hooks.shutter_blinds(c, 2 * k)
            cols = np.where((c[:, 543:630] != dark).any(2).any(0))[0] + 543; width = int(cols.max() - cols.min()) + 1
            self.assertLessEqual(abs(width - share * 90), 1, k)                               # int(90 * 0.7) is 62 in floating point: one px short of 63 is allowed
            self.assertAlmostEqual((int(cols.min()) + int(cols.max())) / 2, 584.5, delta=1, msg=k)
            self.assertTrue(np.array_equal(c[:, cols.min():cols.max() + 1], o[:, cols.min():cols.max() + 1]), k)   # the picture shows through unchanged
        c = o.copy(); hooks.shutter_blinds(c, 6); self.assertTrue(np.array_equal(c[:, 540:630], o[:, 540:630]))    # step 3: fully open, and no red edge any more
        for g in (16, 17, 18):
            c = o.copy(); hooks.shutter_blinds(c, g); self.assertTrue(np.array_equal(c, o), g)   # the last blind has opened: the frame is whole again

    # ---- pixel_assemble, red_wipe, zoom_punch, halftone_iris and slice_glitch ----

    def test_pixel_assemble_mixes_in_red_at_55_40_25_12_5_and_0_percent_on_both_frames_of_a_step(self):
        for k, share in enumerate((0.55, 0.40, 0.25, 0.12, 0.05, 0)):
            for g in (2 * k, 2 * k + 1):
                with self.subTest(frame=g):
                    c = np.zeros((hooks.H, hooks.W, 3), np.float32); hooks.pixel_assemble(c, g)
                    np.testing.assert_allclose(c[0, 0], self.RED * share, atol=1e-3)     # the corner lies outside the box the blocks are drawn in

    def test_pixel_assemble_cuts_the_frame_into_one_colour_cells_of_about_144_96_64_40_24_and_12_px(self):
        # W // size columns and H // size rows, so the first step has 7 x 13 cells of about 154 x 148 px, not exactly 144
        runs = lambda line: int((np.diff(line, axis=0) != 0).any(1).sum()) + 1            # stretches of one colour along a row or column
        for k, size in enumerate((144, 96, 64, 40, 24, 12)):
            with self.subTest(size=size):
                c = noise_frame(); hooks.pixel_assemble(c, 2 * k)
                self.assertEqual(runs(c[100]), hooks.W // size)                            # row 100 and column 50 are outside the blocks' box
                self.assertEqual(runs(c[:, 50]), hooks.H // size)

    def test_pixel_assemble_scatters_at_most_10_8_6_4_3_and_2_blocks_of_the_block_colours_inside_x_120_900_and_y_320_1200(self):
        blocks_colours = {tuple(int(v) for v in col) for col in hooks.BLOCKS}
        for k, (n, share) in enumerate(zip((10, 8, 6, 4, 3, 2), (0.55, 0.40, 0.25, 0.12, 0.05, 0))):
            with self.subTest(step=k):
                c = np.zeros((hooks.H, hooks.W, 3), np.float32); hooks.pixel_assemble(c, 2 * k)
                drawn = np.abs(c - self.RED * share).max(2) > 0.01                        # everything that is not the tinted mosaic
                ys, xs = np.nonzero(drawn)
                self.assertGreater(len(xs), 0)
                self.assertLessEqual(len(xs), n * 42 * 42)                                # n squares of at most 42 px
                self.assertGreaterEqual(xs.min(), 120); self.assertLess(xs.max(), 900 + 42)
                self.assertGreaterEqual(ys.min(), 320 - 6); self.assertLess(ys.max(), 1200 + 42)   # the 6 px grid can put a corner up to 5 px before the box
                self.assertLessEqual({tuple(int(v) for v in px) for px in c[drawn]}, blocks_colours)

    def first_black(self, c, y):
        hit = np.nonzero((c[y] == 0).all(1))[0]
        return int(hit[0]) if len(hit) else None

    def test_red_wipe_keeps_the_frame_behind_the_band_and_is_black_ahead_of_it(self):
        o = noise_frame(); seen = 0
        for g in range(14):
            c = o.copy(); hooks.red_wipe(c, g)
            for y in (100, 960, 1800):
                front = self.first_black(c, y)
                if front is None: continue                                                # the front of this row is not on the frame yet or any more
                seen += 1
                with self.subTest(frame=g, row=y):
                    self.assertTrue(bool((c[y, front:] == 0).all()))
                    self.assertTrue(np.array_equal(c[y, :max(0, front - 150)], o[y, :max(0, front - 150)]))   # the band is under 150 px deep
        self.assertGreaterEqual(seen, 20)

    def test_red_wipe_is_slanted_by_0_35_px_per_row_and_has_a_white_core_70_px_behind_its_front(self):
        c = noise_frame(); hooks.red_wipe(c, 4)
        core = lambda y: int(c[y].min(1).argmax())                                         # the whitest pixel of a row
        for y in (100, 960, 1800):
            self.assertGreater(float(c[y, core(y)].min()), 245)
            self.assertAlmostEqual(self.first_black(c, y) - core(y), 70, delta=3)
        self.assertAlmostEqual(core(100) - core(1800), 0.35 * 1700, delta=2)
        self.assertAlmostEqual(self.first_black(c, 100) - self.first_black(c, 1800), 0.35 * 1700, delta=2)

    def test_red_wipe_sweeps_left_to_right_and_slows_down_as_it_goes(self):
        fronts = []
        for g in range(1, 7):                                                              # frames 0 and 7 on, the front of row 960 is off the frame
            c = noise_frame(); hooks.red_wipe(c, g); fronts.append(self.first_black(c, 960))
        steps = np.diff(fronts)
        self.assertTrue(bool((steps > 0).all()), fronts)
        self.assertTrue(bool((np.diff(steps) < 0).all()), fronts)                          # every step shorter than the one before

    def test_red_wipe_has_left_the_frame_by_its_last_two_frames(self):
        o = noise_frame()
        for g in (14, 15, 16, 30):
            c = o.copy(); hooks.red_wipe(c, g); self.assertTrue(np.array_equal(c, o), g)

    def red_blue_shift(self, c):
        """How far the red channel of `c` sits right of the green one and the blue one left of it (`c` came from a grey frame)."""
        for s in range(60, 0, -1):
            if np.array_equal(c[:, s:, 0], c[:, :-s, 1]) and np.array_equal(c[:, :-s, 2], c[:, s:, 1]): return s
        return 0

    def test_zoom_punch_pushes_red_right_and_blue_left_by_up_to_26_px_closing_to_0(self):
        shifts = []
        for g in range(14):
            c = grey_noise_frame(); hooks.zoom_punch(c, g); shifts.append(self.red_blue_shift(c))
        self.assertEqual((shifts[0], shifts[-1]), (26, 0))
        self.assertEqual(shifts, sorted(shifts, reverse=True))
        for g, s in enumerate(shifts):
            self.assertLessEqual(abs(s - 26 * (1 - g / 13)), 1, g)                        # int() cuts 26 * (1 - 10 / 13) = 5.999... to 5

    def test_zoom_punch_mixes_the_first_two_frames_50_percent_with_white(self):
        for g, expected in ((0, 127.5), (1, 127.5), (2, 0.0)):
            c = np.zeros((hooks.H, hooks.W, 3), np.float32); hooks.zoom_punch(c, g)
            self.assertTrue(bool((c == expected).all()), g)

    def test_zoom_punch_zooms_about_the_face_from_about_135_percent_and_is_back_at_100_percent_on_the_last_frame(self):
        def gap(g, face):                                                                  # where a marker drawn 100 px right of the face ends up
            c = np.zeros((hooks.H, hooks.W, 3), np.float32); cx, cy = face
            c[cy - 2:cy + 3, cx + 98:cx + 103] = 255
            hooks.zoom_punch(c, g, face)                                                   # frames 0 and 1 are mixed with white: the black around the marker is 127.5
            return float(np.nonzero(c[..., 1] > (140 if g < 2 else 40))[1].mean()) - cx
        for face in ((540, 760), (300, 500)):
            with self.subTest(face=face):
                gaps = [gap(g, face) for g in range(14)]
                self.assertTrue(135 < gaps[0] < 142, gaps[0])                              # 135 % (the three samples of the zoom blur add a little)
                self.assertAlmostEqual(gaps[-1], 100, delta=0.6)
                self.assertTrue(all(b <= a + 0.6 for a, b in zip(gaps, gaps[1:])), gaps)    # it closes in (the marker's mean moves by whole pixels)
                self.assertGreater(gaps[0] - gaps[7], 3 * (gaps[7] - gaps[-1]))            # an ease-out: most of the closing comes first
        o = noise_frame(); c = o.copy(); hooks.zoom_punch(c, 13)
        self.assertTrue(np.allclose(c, o, atol=1e-3))                                      # the last frame gives the picture back

    def disc_of(self, o, c, face):
        """(the largest distance from `face` of a pixel that hook left as it was, the mean x and y of those pixels): the disc."""
        yy, xx = np.mgrid[0:hooks.H, 0:hooks.W]; same = (c == o).all(2)
        return float(np.hypot(xx - face[0], yy - face[1])[same].max()), (float(xx[same].mean()), float(yy[same].mean()))

    def test_halftone_iris_opens_a_disc_centred_on_the_face(self):
        o = noise_frame()
        for face, g in (((540, 760), 0), ((540, 760), 1), ((540, 760), 2), ((300, 500), 0)):
            with self.subTest(face=face, frame=g):
                c = o.copy(); hooks.halftone_iris(c, g, face)
                _, (mx, my) = self.disc_of(o, c, face)
                self.assertAlmostEqual(mx, face[0], delta=1.5); self.assertAlmostEqual(my, face[1], delta=1.5)

    def test_halftone_iris_grows_every_frame_with_an_ease_out_and_its_last_frame_is_1540_px_wide(self):
        o = noise_frame(); radii = []
        for g in range(8):                                                                 # until the disc reaches the corner farthest from the face
            c = o.copy(); hooks.halftone_iris(c, g); radii.append(self.disc_of(o, c, (540, 760))[0])
        self.assertGreater(radii[0], 40)
        self.assertTrue(bool((np.diff(radii) > 0).all()), radii)
        self.assertTrue(bool((np.diff(np.diff(radii)) < 0).all()), radii)                 # each step smaller than the one before
        c = o.copy(); hooks.halftone_iris(c, 15, (300, 500))                               # from this face the far corner is 1619 px away, beyond the disc
        self.assertAlmostEqual(self.disc_of(o, c, (300, 500))[0], 1540, delta=15)

    def test_halftone_iris_is_black_outside_a_ring_of_red_dots_that_hugs_the_edge_of_the_disc(self):
        o = noise_frame(); yy, xx = np.mgrid[0:hooks.H, 0:hooks.W]; d = np.hypot(xx - 540, yy - 760)
        for g in range(8):
            with self.subTest(frame=g):
                c = o.copy(); hooks.halftone_iris(c, g); r = self.disc_of(o, c, (540, 760))[0]
                self.assertTrue(bool((c[d > r + 170] == 0).all()))
                red = (c == self.RED).all(2)
                self.assertGreater(int(red.sum()), 1000)
                self.assertGreater(float(d[red].min()), r - 40); self.assertLess(float(d[red].max()), r + 170)

    def test_halftone_iris_gives_the_whole_frame_back_once_the_disc_covers_it(self):
        o = noise_frame()
        for g in (8, 12, 15, 16, 30):
            c = o.copy(); hooks.halftone_iris(c, g); self.assertTrue(np.array_equal(c, o), g)

    def slice_rows(self, o, c):
        """(shift, kind) of every row of `c` against the same row of `o`. The shift is how far the row was moved right (the peak of the
        circular cross-correlation of the green channel); the kind is 'white', 'plain' (exactly that moved row), 'cyan' or 'red' (that
        row mixed 60/40 with the colour) or '?'."""
        a = o[..., 1] - o[..., 1].mean(1, keepdims=True); b = c[..., 1] - c[..., 1].mean(1, keepdims=True)
        peak = np.fft.irfft(np.fft.rfft(b, axis=1) * np.conj(np.fft.rfft(a, axis=1)), n=hooks.W, axis=1).argmax(1)
        shifts = np.where(peak > hooks.W // 2, peak - hooks.W, peak); kinds = []
        for y in range(hooks.H):
            moved = np.roll(o[y], int(shifts[y]), axis=0)
            if bool((c[y] == 255).all()): kinds.append('white')
            elif np.array_equal(c[y], moved): kinds.append('plain')
            else:
                tint = (c[y] - 0.6 * moved) / 0.4
                kinds.append('cyan' if np.allclose(tint, self.CYAN, atol=0.02) else 'red' if np.allclose(tint, self.RED, atol=0.02) else '?')
        return shifts, kinds

    def test_slice_glitch_turns_every_row_into_a_sideways_move_of_itself_white_or_mixed_with_cyan_or_red(self):
        o = noise_frame(); seen = set()
        for k in range(6):
            c = o.copy(); hooks.slice_glitch(c, 2 * k); kinds = self.slice_rows(o, c)[1]
            with self.subTest(step=k):
                self.assertNotIn('?', kinds)
            seen |= set(kinds)
        self.assertEqual(seen, {'plain', 'white', 'cyan', 'red'})

    def test_slice_glitch_moves_slices_by_up_to_260_180_120_70_30_and_10_px_and_does_not_move_at_all_in_the_last_step(self):
        o = noise_frame()
        for k, amp in enumerate((260, 180, 120, 70, 30, 10)):
            with self.subTest(step=k):
                c = o.copy(); hooks.slice_glitch(c, 2 * k); far = int(np.abs(self.slice_rows(o, c)[0]).max())
                self.assertLessEqual(far, amp); self.assertGreater(far, amp / 2)
        for g in (12, 13, 14, 20):
            c = o.copy(); hooks.slice_glitch(c, g); self.assertTrue(np.array_equal(c, o), g)   # step 6 has amplitude 0, no tint and no lines

    def test_slice_glitch_holds_each_step_for_two_frames(self):
        o = noise_frame()
        for k in range(7):
            a, b = o.copy(), o.copy(); hooks.slice_glitch(a, 2 * k); hooks.slice_glitch(b, 2 * k + 1); self.assertTrue(np.array_equal(a, b), k)

    def test_slice_glitch_draws_three_4_px_white_lines_in_y_300_to_1200_on_the_first_three_steps_only(self):
        o = noise_frame()
        for k in range(6):
            with self.subTest(step=k):
                c = o.copy(); hooks.slice_glitch(c, 2 * k); white = np.nonzero((c == 255).all(2).all(1))[0]
                if k < 3:
                    self.assertTrue(4 <= len(white) <= 12, len(white))                      # three lines of 4 rows, or fewer rows where they overlap
                    self.assertGreaterEqual(int(white.min()), 300); self.assertLess(int(white.max()), 1200 + 4)
                else:
                    self.assertEqual(len(white), 0)

    def test_slice_glitch_leaves_about_45_percent_of_the_rows_in_place_and_tints_about_a_fifth(self):
        o = noise_frame(); rows = stay = tinted = 0
        for k in range(6):
            c = o.copy(); hooks.slice_glitch(c, 2 * k); shifts, kinds = self.slice_rows(o, c)
            for shift, kind in zip(shifts, kinds):
                if kind == 'white': continue
                rows += 1; stay += int(shift == 0); tinted += int(kind in ('cyan', 'red'))
        self.assertTrue(0.3 <= stay / rows <= 0.6, stay / rows)
        self.assertTrue(0.1 <= tinted / rows <= 0.3, tinted / rows)


if __name__ == '__main__':
    unittest.main()
