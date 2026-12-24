"""Tests for the pure helpers in engine/template_t1.py (/temp-1 Red Kinetic): _pop, the red 3D text layer, the pill, the font-shrinking
_fit_pill, and the StyleT1 methods that need no video or real fonts (_t1_shot, _t1_glint, _t1_blocks, _t1_halftone, _t1_caption, the
layout in _t1, the icon tile and the _t1_bigword cache, which gets a stand-in for the fx module).

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need numpy, OpenCV and Pillow, but no real fonts, no video and no ffmpeg: text uses Pillow's built-in font
(ImageFont.load_default(size=...), Pillow 10.1 or newer; the tests that draw text are skipped on older versions), and the StyleT1 mixin
is tried on a small stand-in object that has only what each method reads (the real Reel supplies check(), chunk_at() and the face
zone). Nothing is written to disk except one tiny PNG, in a temporary folder.
"""
import os, sys, tempfile, types, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import numpy as np
from PIL import Image, ImageFont
import template_t1 as t1
import template_render as tr
from face_guard import FaceZone

W, H = t1.W, t1.H


def builtin_font(size=60):
    try: return ImageFont.load_default(size=size)
    except TypeError: raise unittest.SkipTest('Pillow older than 10.1 cannot size its built-in font')


def pixels(a, rgb, alpha=255):
    """Boolean mask of the pixels of the RGBA uint8 layer `a` that are exactly `rgb` at `alpha`."""
    return (a[..., :3] == rgb).all(-1) & (a[..., 3] == alpha)


class Stand(t1.StyleT1):
    """The StyleT1 mixin on its own: the layout is fixed (`_t1` returns it) and check() only records what it was asked."""
    def __init__(self, head_bottom=520, cap_cy=1000):
        self._c = {'head_bottom': head_bottom, 'cap_cy': cap_cy, 'f_cap': builtin_font(24)}
        self.checked = []; self._t1_txt = {}
    def _t1(self): return self._c
    def check(self, box, what, t, face=True): self.checked.append((box, what, face))


class Pop(unittest.TestCase):
    def test_the_default_is_four_steps_0_then_0_62_then_the_1_12_overshoot_then_1(self):
        self.assertEqual([t1._pop(a) for a in range(4)], [0.0, 0.62, 1.12, 1.0])

    def test_any_other_n_is_the_longer_six_step_curve(self):
        for n in (6, 5, 3):
            with self.subTest(n=n):
                self.assertEqual([t1._pop(a, n) for a in range(6)], [0.0, 0.5, 0.9, 1.12, 1.04, 1.0])

    def test_a_negative_age_is_not_drawn_yet_and_an_old_layer_is_at_full_size(self):
        self.assertEqual((t1._pop(-1), t1._pop(-50), t1._pop(-3, 6)), (0.0, 0.0, 0.0))
        self.assertEqual((t1._pop(4), t1._pop(99)), (1.0, 1.0))
        self.assertEqual((t1._pop(6, 6), t1._pop(99, 6)), (1.0, 1.0))


class Red3dText(unittest.TestCase):
    def setUp(self): self.f = builtin_font()

    def test_the_layer_is_the_text_plus_ext_plus_18_px_of_padding_on_every_side(self):
        asc, desc = self.f.getmetrics(); tw = int(self.f.getlength('HI'))
        for ext in (2, 6, 10):
            with self.subTest(ext=ext):
                a = t1._red3d_text('HI', self.f, ext=ext)
                pad = ext + 18
                self.assertEqual(a.shape, (asc + desc + 2 * pad, tw + 2 * pad, 4)); self.assertEqual(a.dtype, np.uint8)

    def test_the_face_colour_is_drawn_and_so_is_the_side_colour_of_the_extrusion(self):
        a = t1._red3d_text('HI', self.f, ext=6, face=(0, 255, 0), side=(0, 0, 255))
        self.assertTrue(pixels(a, (0, 255, 0)).any()); self.assertTrue(pixels(a, (0, 0, 255)).any())
        self.assertFalse(pixels(a, (255, 255, 255)).any())            # the defaults are not mixed in

    def test_the_side_is_red_and_the_face_white_by_default(self):
        a = t1._red3d_text('HI', self.f)
        self.assertTrue(pixels(a, t1.RED).any()); self.assertTrue(pixels(a, (255, 255, 255)).any())

    def test_the_extrusion_lies_down_and_to_the_right_of_the_face(self):
        a = t1._red3d_text('I', self.f, ext=8, face=(0, 255, 0), side=(0, 0, 255))
        fy, fx = np.where(pixels(a, (0, 255, 0))); sy, sx = np.where(pixels(a, (0, 0, 255)))
        self.assertAlmostEqual(sy.max() - fy.max(), 8, delta=1)           # the deepest step is ext px down ...
        self.assertAlmostEqual(sx.max() - fx.max(), 8 * 0.7, delta=1)     # ... and 0.7 * ext px right

    def test_the_shadow_is_dark_and_has_the_given_alpha_and_zero_gives_none(self):
        self.assertGreater(pixels(t1._red3d_text('HI', self.f, shadow=110), (0, 0, 0), 110).sum(), 100)
        self.assertGreater(pixels(t1._red3d_text('HI', self.f, shadow=60), (0, 0, 0), 60).sum(), 100)
        self.assertFalse(pixels(t1._red3d_text('HI', self.f, shadow=0), (0, 0, 0), 110).any())

    def test_nothing_is_drawn_in_the_padding_corners(self):
        a = t1._red3d_text('HI', self.f, ext=6)
        self.assertEqual(int(a[:10, :10, 3].sum()), 0)


class Pill(unittest.TestCase):
    def setUp(self): self.f = builtin_font()

    def test_the_image_is_24_px_wider_and_28_px_taller_than_the_box(self):
        asc, desc = self.f.getmetrics(); tw = int(self.f.getlength('HI'))
        for padx, pady in ((26, 12), (30, 14)):
            with self.subTest(padx=padx, pady=pady):
                p = t1._pill('HI', self.f, padx=padx, pady=pady)
                self.assertEqual(p.shape, (asc + desc + 2 * pady + 28, tw + 2 * padx + 24, 4))

    def test_the_box_is_the_background_colour_and_opaque_from_its_left_end(self):
        p = t1._pill('HI', self.f, bg=(0, 0, 255), fg=(0, 255, 0)); h = p.shape[0] - 28; w = p.shape[1] - 24
        self.assertEqual(tuple(p[10 + h // 2, 10 + 3]), (0, 0, 255, 255))
        self.assertEqual(tuple(p[10 + h // 2, 10 + w - 4]), (0, 0, 255, 255))

    def test_the_corners_are_rounded_and_the_padding_is_clear(self):
        p = t1._pill('HI', self.f, bg=(0, 0, 255))
        self.assertEqual(p[10, 10, 3], 0)                              # a fully rounded end has no corner pixel
        self.assertEqual(int(p[:6, :6, 3].sum()), 0)

    def test_a_soft_shadow_lies_below_and_to_the_right_of_the_box_4_px_to_the_right_and_8_below(self):
        p = t1._pill('HI', self.f, bg=(0, 0, 255)); h = p.shape[0] - 28; w = p.shape[1] - 24; mid_x = 10 + w // 2
        self.assertEqual(tuple(p[10 + h + 1, mid_x]), (0, 0, 0, 90))            # just under the box
        self.assertEqual(tuple(p[18 + h, mid_x]), (0, 0, 0, 90))                # the shadow's last row ...
        self.assertEqual(int(p[18 + h + 1, mid_x, 3]), 0)                       # ... and nothing after it
        sh_y = 18 + h // 2                                                      # the middle row of the shadow, where its right end is furthest out
        self.assertEqual(tuple(p[sh_y, 14 + w - 1]), (0, 0, 0, 90)); self.assertEqual(int(p[sh_y, 14 + w + 1, 3]), 0)

    def test_the_text_is_in_the_foreground_colour(self):
        self.assertTrue(pixels(t1._pill('HI', self.f, bg=(0, 0, 255), fg=(0, 255, 0)), (0, 255, 0)).any())

    def test_longer_text_makes_a_wider_pill_of_the_same_height(self):
        a, b = t1._pill('HI', self.f), t1._pill('HI HI HI', self.f)
        self.assertGreater(b.shape[1], a.shape[1]); self.assertEqual(b.shape[0], a.shape[0])


class PillKn(unittest.TestCase):
    """_pill_kn with kannada_text.render_text replaced by a small made-up text layer (green on a clear background, no font needed): the
    pill is cut to the text's own bounding box plus 2 px, then built like _pill, so its size and the place of the text follow from that."""
    GREEN = (0, 255, 0, 255)

    def layer(self, rows, cols, h=40, w=100):
        """A float RGBA text layer of h x w with an opaque green block at rows x cols (slices), the way render_text returns one."""
        lay = np.zeros((h, w, 4), np.float32); lay[rows, cols] = (0, 1, 0, 1); return lay

    def pill(self, lay, **kw):
        with mock.patch('kannada_text.render_text', return_value=lay) as rt:
            self.render_text = rt; return t1._pill_kn('ಕನ್ನಡ', 52, **kw)

    def test_the_text_is_asked_for_at_the_size_and_weight_600_without_its_own_shadow(self):
        self.pill(self.layer(slice(10, 30), slice(20, 80)))
        self.render_text.assert_called_once_with('ಕನ್ನಡ', size=52, weight=600, shadow=False)

    def test_the_pill_is_the_text_box_plus_2_px_each_side_plus_the_padding_and_the_24_x_28_margin(self):
        p = self.pill(self.layer(slice(10, 30), slice(20, 80)), padx=26, pady=12)        # 20 x 60 px of text -> 24 x 64 with 2 px round it
        self.assertEqual(p.shape, (24 + 2 * 12 + 28, 64 + 2 * 26 + 24, 4))

    def test_the_text_sits_at_the_padding_inside_a_box_of_the_background_colour(self):
        p = self.pill(self.layer(slice(10, 30), slice(20, 80)), bg=(0, 0, 255), padx=26, pady=12)
        self.assertEqual(tuple(p[10 + 12 + 2, 10 + 26 + 2]), self.GREEN)                 # the first text pixel, 2 px into the cut-out
        self.assertEqual(tuple(p[10 + 12, 10 + 26 + 20]), (0, 0, 255, 255))             # the 2 px margin round it is the box colour
        self.assertEqual(tuple(p[10 + 12 + 2 + 19, 10 + 26 + 2 + 59]), self.GREEN)       # and the last one

    def test_text_that_touches_the_top_left_edge_is_cut_from_0_not_wrapped_round(self):
        p = self.pill(self.layer(slice(0, 10), slice(0, 30)), padx=26, pady=12)
        self.assertEqual(p.shape, (12 + 2 * 12 + 28, 32 + 2 * 26 + 24, 4))                # rows 0..11, columns 0..31: nothing before row 0

    def test_only_pixels_with_an_alpha_above_8_count_as_text(self):
        plain = self.pill(self.layer(slice(10, 30), slice(20, 80))).shape
        for alpha, counts in ((8.5, False), (9.5, True)):                                    # alpha / 255 as the float layer holds it: 8 and 9 once it is a byte
            with self.subTest(alpha=alpha):
                lay = self.layer(slice(10, 30), slice(20, 80)); lay[0:5, 0:5, 3] = alpha / 255      # a faint smudge in the top left corner
                self.assertEqual(self.pill(lay).shape != plain, counts)


class FitPill(unittest.TestCase):
    """_fit_pill with the pill and the font stubbed: the pill is size * 10 + 24 px wide, so the loop's choices can be read off the size."""
    def fit(self, txt='hello', size=40, **kw):
        sizes = []
        def fake_font(spec, size_): return types.SimpleNamespace(size=size_, spec=spec)
        def fake_pill(txt_, f, padx=26, pady=12): sizes.append(('en', f.size, f.spec, padx, pady)); return np.zeros((60, f.size * 10 + 24, 4), np.uint8)
        def fake_pill_kn(txt_, size_, padx=26, pady=12): sizes.append(('kn', size_, None, padx, pady)); return np.zeros((60, size_ * 10 + 24, 4), np.uint8)
        with mock.patch.object(tr, 'font', fake_font), mock.patch.object(t1, '_pill', fake_pill), mock.patch.object(t1, '_pill_kn', fake_pill_kn):
            lay = t1._fit_pill(txt, 'intertight-i:600', size, **kw)
        return lay, sizes

    def test_a_pill_that_already_fits_is_returned_at_the_first_size(self):
        lay, sizes = self.fit(size=40, maxw=780)
        self.assertEqual([s[1] for s in sizes], [40]); self.assertEqual(lay.shape[1] - 24, 400)

    def test_without_maxw_the_limit_is_780_px_and_the_padding_is_passed_on_to_the_pill(self):
        lay, sizes = self.fit(size=80, padx=30, pady=14)
        self.assertEqual([s[1] for s in sizes], [80, 78]); self.assertEqual(lay.shape[1] - 24, 780)
        self.assertEqual({(s[3], s[4]) for s in sizes}, {(30, 14)})

    def test_the_size_shrinks_by_2_until_the_box_is_no_wider_than_maxw(self):
        lay, sizes = self.fit(size=40, maxw=330)
        self.assertEqual([s[1] for s in sizes], [40, 38, 36, 34, 32]); self.assertEqual(lay.shape[1] - 24, 320)

    def test_a_box_exactly_maxw_wide_fits(self):
        self.assertEqual(self.fit(size=40, maxw=300)[1][-1][1], 30)

    def test_it_stops_shrinking_at_24_px_even_if_the_pill_is_still_too_wide(self):
        lay, sizes = self.fit(size=40, maxw=50)
        self.assertEqual(sizes[-1][1], 24); self.assertGreater(lay.shape[1] - 24, 50)

    def test_a_start_size_under_24_is_used_once_and_the_padding_and_font_spec_are_passed_on(self):
        lay, sizes = self.fit(size=20, maxw=10)
        self.assertEqual(sizes, [('en', 20, 'intertight-i:600', 26, 12)])

    def test_text_with_kannada_goes_to_the_kanglish_pill(self):
        with mock.patch.object(t1, '_pill', side_effect=AssertionError('latin pill used')):
            sizes = []
            def fake_pill_kn(txt_, size_, padx=26, pady=12): sizes.append(size_); return np.zeros((60, size_ * 10 + 24, 4), np.uint8)
            with mock.patch.object(t1, '_pill_kn', fake_pill_kn), mock.patch.object(tr, 'font', lambda *a: None):
                t1._fit_pill('ಕನ್ನಡ tools', 'intertight-i:600', 40, maxw=330)
        self.assertEqual(sizes, [40, 38, 36, 34, 32])


class Shot(unittest.TestCase):
    clips = [dict(image='a.png', dur=1.0), dict(image='b.png', dur=2.0, title='B'), dict(image='c.png', dur=9.0, crop=[0, 0, 1, 1])]
    sc = dict(t0=10.0, t1=14.0, image='base.png', title='base', clips=clips)

    def test_a_scene_without_clips_is_its_own_single_shot_from_its_start(self):
        sc = dict(t0=3.0, t1=5.0, image='x.png')
        sh, k, s0 = t1.StyleT1._t1_shot(None, 4.0, sc)
        self.assertEqual((sh, k, s0), (sc, 0, 3.0)); self.assertIsNot(sh, sc)

    def test_the_shot_is_the_clip_on_screen_at_t_and_k_and_its_start_follow(self):
        for t, k, s0, image in ((10.0, 0, 10.0, 'a.png'), (10.99, 0, 10.0, 'a.png'), (11.0, 1, 11.0, 'b.png'), (12.5, 1, 11.0, 'b.png'),
                                (13.0, 2, 13.0, 'c.png')):
            with self.subTest(t=t):
                sh, kk, ss = t1.StyleT1._t1_shot(None, t, self.sc)
                self.assertEqual((kk, ss, sh['image']), (k, s0, image))

    def test_a_clip_overrides_the_scene_keys_and_the_rest_come_from_the_scene(self):
        sh, _, _ = t1.StyleT1._t1_shot(None, 11.5, self.sc)
        self.assertEqual((sh['title'], sh['t0'], sh['t1']), ('B', 10.0, 14.0))
        sh0, _, _ = t1.StyleT1._t1_shot(None, 10.5, self.sc)
        self.assertEqual(sh0['title'], 'base')

    def test_the_last_clip_runs_to_the_end_of_the_scene_whatever_its_own_dur(self):
        sh, k, s0 = t1.StyleT1._t1_shot(None, 13.5, self.sc)
        self.assertEqual((k, sh['dur']), (2, 1.0)); self.assertEqual(sh['crop'], [0, 0, 1, 1])
        self.assertEqual(t1.StyleT1._t1_shot(None, 11.2, self.sc)[0]['dur'], 2.0)

    def test_a_time_past_the_last_clip_still_gives_the_last_clip(self):
        self.assertEqual(t1.StyleT1._t1_shot(None, 99.0, self.sc)[1], 2)

    def test_the_scene_dict_is_not_changed(self):
        before = dict(self.sc); t1.StyleT1._t1_shot(None, 12.0, self.sc); self.assertEqual(self.sc, before)


class Glint(unittest.TestCase):
    def setUp(self):
        self.s = Stand(head_bottom=500); self.c = np.zeros((H, W, 3), np.float32)
        self.c[270:500, 100:400] = (227, 18, 27)             # a red word over a dark page

    def test_it_brightens_the_red_letter_pixels_under_the_band_by_up_to_55_percent(self):
        self.s._t1_glint(self.c, 0.5, (100, 280, 400, 480))   # the band's centre is at x = 100 + (300 + 200) * 0.5 - 100 = 250
        np.testing.assert_allclose(self.c[280, 250], (227 + 28 * 0.55, 18 + 237 * 0.55, 27 + 228 * 0.55), atol=0.01)

    def test_pixels_outside_the_band_and_non_red_pixels_are_left_alone(self):
        self.c[300:320, 240:260] = (100, 100, 100)
        self.s._t1_glint(self.c, 0.5, (100, 280, 400, 480))
        np.testing.assert_array_equal(self.c[280, 120], (227, 18, 27))            # 130 px from the band
        np.testing.assert_array_equal(self.c[300, 250], (100, 100, 100))          # in the band, but not a red letter pixel
        np.testing.assert_array_equal(self.c[450, 40], (0, 0, 0))

    def test_the_band_leans_left_by_0_35_px_per_row_going_down(self):
        self.s._t1_glint(self.c, 0.5, (100, 280, 400, 480))
        self.assertAlmostEqual(float(self.c[280, 250, 1]), 18 + 237 * 0.55, places=3)       # top row: centred on x 250
        self.assertAlmostEqual(float(self.c[280 + 40, 236, 1]), 18 + 237 * 0.55, places=3)  # 40 rows lower the centre is 14 px to the left
        self.assertEqual(float(self.c[280 + 40, 250 + 40, 1]), 18.0)                          # and x 290 is out of the band by then

    def test_nothing_changes_above_y_270_or_from_the_bottom_of_the_head_band(self):
        self.c[200:270, 100:400] = (227, 18, 27); self.c[500:560, 100:400] = (227, 18, 27); before = self.c.copy()
        self.s._t1_glint(self.c, 0.5, (100, 200, 400, 560))
        np.testing.assert_array_equal(self.c[:270], before[:270]); np.testing.assert_array_equal(self.c[500:], before[500:])
        self.assertGreater(float(self.c[300, 250, 1]), 18)

    def test_a_box_wholly_under_the_head_band_draws_nothing(self):
        before = self.c.copy(); self.s._t1_glint(self.c, 0.5, (100, 600, 400, 800)); np.testing.assert_array_equal(self.c, before)

    def test_the_band_starts_off_the_left_edge_at_p_0_and_moves_right_as_p_grows(self):
        left = []
        for p in (0.0, 0.25, 0.5, 0.75):
            c = self.c.copy(); self.s._t1_glint(c, p, (100, 280, 400, 480)); cols = np.where((c[..., 1] > 19).any(0))[0]
            left.append(int(cols.min()) if len(cols) else None)
        self.assertIsNone(left[0])                                      # at p = 0 the band is 100 px left of the box
        self.assertTrue(left[1] < left[2] < left[3], left)


class Blocks(unittest.TestCase):
    def setUp(self): self.s = Stand(head_bottom=500)

    def draw(self, j, seed=0, box=(300, 300, 700, 460), head_bottom=500):
        s = Stand(head_bottom=head_bottom); c = np.zeros((H, W, 3), np.float32); s._t1_blocks(c, j, box, seed=seed); return c

    def test_the_same_seed_and_two_frame_step_give_the_same_blocks(self):
        np.testing.assert_array_equal(self.draw(2), self.draw(3)); np.testing.assert_array_equal(self.draw(4, seed=5), self.draw(5, seed=5))

    def test_another_step_or_another_seed_gives_other_blocks(self):
        self.assertFalse(np.array_equal(self.draw(0), self.draw(2))); self.assertFalse(np.array_equal(self.draw(0, seed=0), self.draw(0, seed=1)))

    def test_every_block_is_inside_x_66_958_and_between_the_top_of_the_safe_zone_and_the_head_band(self):
        for j in range(0, 10):
            for seed in range(6):
                c = self.draw(j, seed); ys, xs = np.where(c.any(-1))
                if len(ys): self.assertTrue(xs.min() >= 66 and xs.max() < 958 and ys.min() >= 270 and ys.max() < 500, (j, seed))     # y 272 snaps down to 270

    def test_every_block_is_one_of_the_four_colours(self):
        cols = {t1.RED, (0xF0, 0x6A, 0x72), (255, 255, 255), (0xAA, 0, 0)}
        for seed in range(8):
            c = self.draw(0, seed); seen = {tuple(int(x) for x in v) for v in np.unique(c[c.any(-1)], axis=0)}
            self.assertTrue(seen and seen <= cols, (seed, seen))

    class Low:                                                          # always the first size (12) and colour (red), and the low end of each range
        def __init__(self, seed): pass
        def choice(self, seq): return seq[0]
        def uniform(self, a, b): return a

    class High(Low):                                                    # the same, but the high end of each range
        def uniform(self, a, b): return b

    def one_block(self, rnd, box, head_bottom=500):
        c = np.zeros((H, W, 3), np.float32)
        with mock.patch.object(t1.random, 'Random', rnd): Stand(head_bottom=head_bottom)._t1_blocks(c, 0, box)
        return c

    def test_a_block_is_a_square_of_the_chosen_size_with_its_corner_snapped_down_to_a_6_px_grid(self):
        c = self.one_block(self.Low, (305, 300, 700, 460))              # x: 305 - 30 = 275 -> 270; y: max(272, 300 - 20) = 280 -> 276
        np.testing.assert_array_equal(c[276:288, 270:282], np.broadcast_to(np.array(t1.RED, np.float32), (12, 12, 3)))
        self.assertEqual(int(c.any(-1).sum()), 144)

    def test_a_block_never_starts_above_y_272_before_snapping_so_the_lowest_row_is_270(self):
        c = self.one_block(self.Low, (305, 280, 700, 460))              # y: max(272, 280 - 20) = 272 -> 270
        self.assertEqual(int(np.where(c.any(-1))[0].min()), 270)

    def test_a_block_that_would_cross_x_66_or_x_958_or_the_head_band_is_not_drawn(self):
        self.assertTrue(self.one_block(self.Low, (100, 300, 700, 460)).any())        # x 70 -> 66: just inside
        self.assertFalse(self.one_block(self.Low, (80, 300, 700, 460)).any())        # x 50 -> 48
        self.assertTrue(self.one_block(self.High, (100, 300, 930, 460)).any())       # x 940 -> 936, ends at 948
        self.assertFalse(self.one_block(self.High, (100, 300, 940, 460)).any())      # x 950 -> 948, ends at 960
        self.assertTrue(self.one_block(self.High, (300, 300, 700, 460), head_bottom=480).any())     # y 460 -> 456, ends at 468 <= 480
        self.assertFalse(self.one_block(self.Low, (300, 300, 700, 460), head_bottom=285).any())     # y 280 -> 276 ends at 288 > 285

    def test_no_block_fits_when_the_head_band_is_too_short(self):
        for j in (0, 8): self.assertFalse(self.draw(j, head_bottom=272).any())

    def test_four_attempts_in_the_first_six_frames_and_two_after(self):
        uniform_calls = []                                              # each block asks for one x and one y
        class Rnd:
            def __init__(self, seed): pass
            def choice(self, seq): return seq[0]
            def uniform(self, a, b): uniform_calls.append((a, b)); return a
        for j, n in ((0, 4), (5, 4), (6, 2), (9, 2)):
            uniform_calls.clear()
            with mock.patch.object(t1.random, 'Random', Rnd): self.draw(j)
            self.assertEqual(len(uniform_calls), 2 * n, j)


class Halftone(unittest.TestCase):
    GRID_X, GRID_Y0 = range(80, 948, 18), 282                          # dot centres: x 80, 98, ...; y 282, 300, ... below the top of the band

    def band(self, j, head_bottom=536, y0=380, y1=460):
        c = np.zeros((H, W, 3), np.float32); Stand(head_bottom=head_bottom)._t1_halftone(c, j, y0, y1); return c

    def test_nothing_is_drawn_on_the_first_frame_or_after_the_last_when_the_band_has_no_opacity(self):
        for j in (0, 14): self.assertFalse(self.band(j).any(), j)

    def test_red_dots_are_drawn_inside_the_head_band_only(self):
        c = self.band(7); ys, xs = np.where(c.any(-1))
        self.assertTrue(len(ys))
        self.assertFalse(c[:270].any()); self.assertFalse(c[527:].any())                       # the dot centres are on rows 282-516, each up to 6 px wide
        self.assertTrue(xs.min() >= 74 and xs.max() < 960)
        self.assertTrue((c[..., 0] >= c[..., 1]).all() and (c[..., 0] >= c[..., 2]).all())    # the dots are red on black

    def test_the_dots_are_the_grid_points_within_70_px_of_a_ring_that_grows_520_px_over_the_14_frames(self):
        for j in (3, 5, 9):
            with self.subTest(j=j):
                c = self.band(j); r_ = 40 + 520 * j / 14; cy = (380 + 460) / 2; want = set(); got = set()
                for yy in range(self.GRID_Y0, 534, 18):
                    for xx in self.GRID_X:
                        d = np.hypot((xx - 512) / 1.6, (yy - cy) * 1.9)
                        if abs(d - r_) < 70: want.add((xx, yy))
                        if c[yy, xx].any(): got.add((xx, yy))
                self.assertTrue(want); self.assertEqual(got, want)

    def test_the_dots_are_at_most_55_percent_red_at_the_middle_frame_and_fainter_either_side(self):
        peaks = [float(self.band(j)[..., 0].max()) for j in (3, 7, 11)]
        self.assertAlmostEqual(peaks[1], 227 * 0.55, delta=0.1)                      # op = 0.55 * sin(pi * j / 14), here sin(pi / 2) = 1
        self.assertAlmostEqual(peaks[0], 227 * 0.55 * np.sin(np.pi * 3 / 14), delta=0.1)
        self.assertLess(peaks[0], peaks[1]); self.assertLess(peaks[2], peaks[1])

    def test_the_band_fades_out_again_by_the_last_frame(self):
        self.assertLess(float(self.band(13).sum()), float(self.band(7).sum()))


class Caption(unittest.TestCase):
    def stand(self, chunk, face_arg=None):
        s = Stand(); s.chunk_at = lambda t, max_words, max_chars: chunk; self.asked = []; return s

    def test_no_chunk_draws_and_checks_nothing(self):
        s = self.stand(None); c = np.zeros((H, W, 3), np.float32); s._t1_caption(c, 1.0, 1000)
        self.assertFalse(c.any()); self.assertEqual(s.checked, [])

    def test_the_line_is_drawn_centred_on_x_512_and_checked_at_its_peak_size_against_the_face(self):
        s = self.stand(dict(text='HI THERE', start=1.0, end=2.0, words=[('HI', 1.0, 1.4)])); c = np.zeros((H, W, 3), np.float32)
        s._t1_caption(c, 1.2, 1000)                                       # 12 frames in: the pop is over
        (box, what, face), = s.checked
        self.assertEqual((what, face), ('caption', True))
        self.assertAlmostEqual((box[0] + box[2]) / 2, 512, delta=1); self.assertAlmostEqual((box[1] + box[3]) / 2, 1000, delta=1)
        lay = t1._red3d_text('HI THERE', s._t1()['f_cap'], ext=6)
        self.assertAlmostEqual(box[2] - box[0], lay.shape[1] * 1.12 - 36, delta=1)             # the peak (1.12x) footprint less 18 px of padding a side
        self.assertAlmostEqual(box[3] - box[1], lay.shape[0] * 1.12 - 32, delta=1)             # ... and 16 px above and below
        expected = np.zeros((H, W, 3), np.float32); tr.comp(expected, lay, 512, 1000, scale=1.0)
        np.testing.assert_array_equal(c, expected)                                             # drawn at full size, centred on (512, 1000)

    def test_check_face_false_is_passed_on_to_the_check(self):
        s = self.stand(dict(text='HI', start=1.0, end=2.0, words=[])); s._t1_caption(np.zeros((H, W, 3), np.float32), 1.2, 1000, check_face=False)
        self.assertEqual(s.checked[0][2], False)

    def test_the_words_are_joined_when_the_chunk_has_no_text_key(self):
        a = self.stand(dict(start=1.0, end=2.0, words=[('HI', 1.0, 1.2), ('YOU', 1.2, 1.4)])); ca = np.zeros((H, W, 3), np.float32)
        b = self.stand(dict(text='HI YOU', start=1.0, end=2.0, words=[])); cb = np.zeros((H, W, 3), np.float32)
        a._t1_caption(ca, 1.2, 1000); b._t1_caption(cb, 1.2, 1000); np.testing.assert_array_equal(ca, cb)

    def test_a_line_wider_than_820_px_is_shrunk_to_fit_and_the_layer_is_cached_by_its_text(self):
        long = 'WORD ' * 11
        s = self.stand(dict(text=long, start=1.0, end=2.0, words=[])); c = np.zeros((H, W, 3), np.float32)
        s._t1_caption(c, 1.2, 1000)
        raw = t1._red3d_text(long, s._t1()['f_cap'], ext=6); self.assertGreater(raw.shape[1], 820)
        self.assertEqual(s._t1_txt[('cap', long)].shape, raw.shape)     # the cache holds the unshrunk layer
        (box, _, _), = s.checked
        self.assertAlmostEqual(box[2] - box[0], 820 * 1.12 - 36, delta=1)    # the peak box is the 820 px layer at 1.12x less its 18 px edges
        short = self.stand(dict(text='WORD ' * 8, start=1.0, end=2.0, words=[])); short._t1_caption(np.zeros((H, W, 3), np.float32), 1.2, 1000)
        raw_short = t1._red3d_text('WORD ' * 8, short._t1()['f_cap'], ext=6); self.assertLess(raw_short.shape[1], 820)
        self.assertAlmostEqual(short.checked[0][0][2] - short.checked[0][0][0], raw_short.shape[1] * 1.12 - 36, delta=1)    # a line that fits is not resized

    def test_the_pop_scales_the_line_in_over_the_first_frames(self):
        sizes = []
        for t in (1.0, 1.0 + 1 / 60, 1.0 + 2 / 60, 1.0 + 3 / 60):
            s = self.stand(dict(text='HI THERE', start=1.0, end=2.0, words=[])); c = np.zeros((H, W, 3), np.float32); s._t1_caption(c, t, 1000)
            ys, xs = np.where(c.any(-1)); sizes.append(0 if not len(xs) else int(xs.max() - xs.min()))
        self.assertEqual(sizes[0], 0)                                     # frame 0: scale 0, not drawn
        self.assertTrue(0 < sizes[1] < sizes[3] < sizes[2])               # 0.62, then the 1.12 overshoot, then 1.0


class Layout(unittest.TestCase):
    """_t1(): the fonts are stubbed, so only the arithmetic and the cache are looked at."""
    def stand(self, **job):
        s = types.SimpleNamespace(job=dict(face=dict(cap_top=505, chin=1100), **job), face=FaceZone.from_head(505, 1100, 330, 750))
        s._t1 = types.MethodType(t1.StyleT1._t1, s); return s

    def setUp(self):
        patch = mock.patch.object(tr, 'font', lambda spec, size: builtin_font(size)); patch.start(); self.addCleanup(patch.stop)

    def test_the_head_band_ends_26_px_above_the_cap_plus_the_punch_px(self):
        self.assertEqual(self.stand()._t1()['head_bottom'], 505 - 26)
        self.assertEqual(self.stand(punch_px=14)._t1()['head_bottom'], 505 - 26 - 14)

    def test_the_chin_is_the_measured_one(self):
        self.assertEqual(self.stand()._t1()['chin'], 1100)

    def test_the_caption_line_sits_just_under_the_face_zone_and_ends_by_y_1248(self):
        s = self.stand(); C = s._t1(); sample = t1._red3d_text('Ag', C['f_cap'], ext=6); half = sample.shape[0] * 1.12 / 2 - 16
        self.assertEqual(C['cap_cy'], int(min(1248 - half, s.face.box[3] + half + 6)))
        self.assertLessEqual(C['cap_cy'] + half, 1248)

    def test_the_caption_font_is_job_caption_px_and_50_px_by_default(self):
        self.assertEqual(self.stand()._t1()['f_cap'].size, 50); self.assertEqual(self.stand(caption_px=30)._t1()['f_cap'].size, 30)

    def test_a_big_caption_font_stops_the_line_at_y_1248_instead_of_following_the_chin(self):
        s = self.stand(caption_px=200); C = s._t1(); half = t1._red3d_text('Ag', C['f_cap'], ext=6).shape[0] * 1.12 / 2 - 16
        self.assertGreater(s.face.box[3] + half + 6, 1248 - half)         # the line would go under y 1248 if it simply followed the face zone
        self.assertEqual(C['cap_cy'], int(1248 - half))

    def test_the_red_edge_glow_is_zero_in_the_middle_and_strongest_in_the_corners(self):
        C = self.stand()._t1()
        self.assertEqual(C['glow'].shape, (H, W, 1))
        self.assertEqual(float(C['glow'][960, 540, 0]), 0.0); self.assertAlmostEqual(float(C['glow'][0, 0, 0]), 0.33, places=5)
        self.assertEqual(float(C['glow'][0, 540, 0]), 0.0)                # the top and bottom centre of the frame are still inside the ellipse
        self.assertLessEqual(float(C['glow'].max()), 0.33 + 1e-6); self.assertEqual(tuple(C['glow_col']), t1.RED)

    def test_the_layout_is_built_once_and_the_per_reel_caches_start_empty(self):
        s = self.stand(); C = s._t1(); self.assertIs(s._t1(), C); self.assertEqual((s._t1_big, s._t1_txt), ({}, {}))


class Tile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.icon = os.path.join(self.tmp.name, 'icon.png'); Image.new('RGBA', (64, 64), (0, 0, 255, 255)).save(self.icon)
        patch = mock.patch.object(tr, 'font', lambda spec, size: builtin_font(size)); patch.start(); self.addCleanup(patch.stop)
        self.s = Stand()

    def test_the_layer_is_the_card_plus_24_px_across_and_28_px_down(self):
        self.assertEqual(self.s._t1_tile(self.icon, 'Claude', 300, 315).shape, (315 + 28, 300 + 24, 4))

    def test_the_card_is_white_with_a_red_outline_and_the_icon_at_half_the_card_size(self):
        lay = self.s._t1_tile(self.icon, 'Claude', 300, 315)
        self.assertEqual(tuple(lay[10 + 315 // 2 + 60, 10 + 20]), (255, 255, 255, 255))     # white, left of the icon
        self.assertEqual(tuple(lay[10 + 150, 10 + 2]), t1.RED + (255,))                      # the 5 px outline
        s = int(300 * 0.5); icon_px = pixels(lay, (0, 0, 255)); ys, xs = np.where(icon_px)
        self.assertEqual((xs.max() - xs.min() + 1, ys.max() - ys.min() + 1), (s, s))
        self.assertEqual(xs.min(), 10 + (300 - s) // 2); self.assertEqual(ys.min(), 10 + int(315 * 0.12))

    def test_the_label_is_drawn_dark_under_the_icon(self):
        lay = self.s._t1_tile(self.icon, 'Claude', 300, 315); top = 10 + int(315 * 0.12) + 150 + 14
        under = lay[top:, 10:310]; self.assertTrue(((under[..., 3] == 255) & (under[..., :3].sum(-1) < 120)).any())      # dark ink on the white card

    def test_the_layer_is_cached_per_icon_label_and_size(self):
        a = self.s._t1_tile(self.icon, 'Claude', 300, 315)
        self.assertIs(self.s._t1_tile(self.icon, 'Claude', 300, 315), a)
        self.assertIsNot(self.s._t1_tile(self.icon, 'Codex', 300, 315), a); self.assertIsNot(self.s._t1_tile(self.icon, 'Claude', 280, 294), a)


class Media(unittest.TestCase):
    def test_a_still_image_comes_back_as_float32_from_the_reels_picture_cache(self):
        s = Stand(); s.img = lambda p: np.full((4, 6, 3), 200, np.uint8)
        m = s._media('card.png', 1.0); self.assertEqual((m.dtype, m.shape, float(m[0, 0, 0])), (np.float32, (4, 6, 3), 200.0))


class BigWordCache(unittest.TestCase):
    """_t1_bigword: the headline word's fx.BigWord, with the fx module replaced by a stand-in whose BigWord is a recorder (so no font is needed)."""
    def setUp(self):
        self.made = []
        def fake(text, cap, **kw): self.made.append((text, cap, kw)); return object()
        # engine/fx.py looks its fonts up when it is imported, so a stand-in module replaces it for the `from fx import BigWord` inside the method
        p = mock.patch.dict(sys.modules, {'fx': types.SimpleNamespace(BigWord=fake)}); p.start(); self.addCleanup(p.stop)
        self.s = Stand(); self.s._t1_big = {}

    def test_the_cap_height_is_the_room_available_kept_between_84_and_150_px_as_a_whole_number(self):
        for avail, want in ((10, 84), (84, 84), (84.9, 84), (100.7, 100), (150, 150), (400, 150)):
            with self.subTest(avail=avail):
                self.made.clear(); self.s._t1_big.clear(); self.s._t1_bigword('WORD', avail); self.assertEqual(self.made[0][1], want)

    def test_the_word_is_passed_on_and_is_at_most_760_px_wide(self):
        self.s._t1_bigword('HELLO', 120); self.assertEqual(self.made, [('HELLO', 120, {'maxw': 760})])

    def test_the_same_word_and_room_is_built_once_and_a_different_one_again(self):
        a = self.s._t1_bigword('HELLO', 120); b = self.s._t1_bigword('HELLO', 120)
        self.assertIs(a, b); self.assertEqual(len(self.made), 1)
        self.s._t1_bigword('HELLO', 130); self.s._t1_bigword('WORLD', 120); self.assertEqual(len(self.made), 3)


if __name__ == '__main__':
    unittest.main()
