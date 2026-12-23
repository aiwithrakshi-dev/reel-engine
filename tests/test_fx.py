"""Tests for the pure compositing helpers and whole-frame effects in engine/fx.py: how a layer is laid over or added to the
canvas (and clipped at the edges), scaling and rotating, the pixel blocks, the colour split, the smear, the negative, the
grain, which frames of a device draw at all, the photo card, the icon badges, the text pill and the font cache, and the letter and word layout of
BigWord and Label (those with text use Pillow's built-in font).

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need numpy, OpenCV and Pillow. fx.py looks up its two font files when it is imported; on a machine without the fonts
(./setup.sh not run) the import is retried with the lookup stubbed, because nothing here needs the real fonts. Nothing is written to
disk, and the layers are tiny so only the effects touch a full 1080x1920 canvas.
"""
import importlib, os, sys, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import numpy as np
from PIL import ImageFont
import paths
try:
    import fx
except FileNotFoundError:   # no fonts here: fx only needs their paths at import, and the tests that draw text patch fx.font
    with mock.patch.object(paths, 'font_path', lambda name: os.path.join('no-fonts-here', name)):
        fx = importlib.import_module('fx')

W, H = fx.W, fx.H


def blank(value=0.0):
    return np.full((H, W, 3), value, np.float32)


def layer(w, h, rgb=(1.0, 1.0, 1.0), alpha=1.0):
    lay = np.zeros((h, w, 4), np.float32); lay[..., :3] = rgb; lay[..., 3] = alpha
    return lay


class Frame(unittest.TestCase):
    def test_the_reel_frame_is_1080_by_1920_at_30_fps(self):
        self.assertEqual((fx.W, fx.H, fx.FPS), (1080, 1920, 30))


class FontCache(unittest.TestCase):
    """font(): which Inter Tight file it opens, the weight it sets and that each (weight, size, italic) is opened once. PIL is
    stubbed, so no font file is read."""
    def setUp(self):
        for p in (mock.patch.dict(fx._fc, clear=True),
                  mock.patch.object(fx.ImageFont, 'truetype', side_effect=lambda *a, **k: mock.MagicMock(name='font'))):
            p.start(); self.addCleanup(p.stop)
        self.truetype = fx.ImageFont.truetype

    def test_the_italic_file_is_the_default_and_italic_false_gives_the_upright_one(self):
        fx.font(700, 60)
        self.truetype.assert_called_once_with(fx.FONT_IT, 60)
        self.truetype.reset_mock()
        fx.font(700, 60, italic=False)
        self.truetype.assert_called_once_with(fx.FONT_UP, 60)

    def test_the_weight_is_set_on_the_weight_axis_only(self):
        f = fx.font(650, 40)
        f.set_variation_by_axes.assert_called_once_with([650])

    def test_the_same_weight_size_and_style_is_opened_once_and_any_other_is_a_new_font(self):
        a = fx.font(800, 50)
        self.assertIs(fx.font(800, 50), a)
        self.assertEqual(self.truetype.call_count, 1)
        for other in (fx.font(700, 50), fx.font(800, 51), fx.font(800, 50, italic=False)):
            self.assertIsNot(other, a)
        self.assertEqual(self.truetype.call_count, 4)


class ToLayer(unittest.TestCase):
    def test_pil_rgba_becomes_float32_between_0_and_1(self):
        lay = fx.to_layer(fx.Image.new('RGBA', (3, 2), (255, 51, 0, 255)))
        self.assertEqual(lay.dtype, np.float32); self.assertEqual(lay.shape, (2, 3, 4))
        np.testing.assert_allclose(lay[0, 0], [1.0, 0.2, 0.0, 1.0], atol=1e-6)


class Over(unittest.TestCase):
    def test_an_opaque_layer_replaces_the_pixels_under_it(self):
        c = blank(10); fx.over(c, layer(4, 3, (1.0, 0.0, 0.5)), 20, 30)
        np.testing.assert_allclose(c[30, 20], [255, 0, 127.5]); np.testing.assert_allclose(c[32, 23], [255, 0, 127.5])
        self.assertTrue((c[33, 20] == 10).all() and (c[30, 24] == 10).all() and (c[29, 19] == 10).all())

    def test_alpha_and_op_both_scale_how_much_is_laid_over(self):
        c = blank(0); fx.over(c, layer(2, 2, alpha=0.5), 0, 0); np.testing.assert_allclose(c[0, 0], 127.5)
        c = blank(0); fx.over(c, layer(2, 2), 0, 0, op=0.25); np.testing.assert_allclose(c[0, 0], 63.75)
        c = blank(100); fx.over(c, layer(2, 2, (0, 0, 0)), 0, 0, op=0.5); np.testing.assert_allclose(c[0, 0], 50)

    def test_no_layer_or_zero_opacity_changes_nothing(self):
        c = blank(7); fx.over(c, None, 0, 0); fx.over(c, layer(4, 4), 0, 0, op=0); fx.over(c, layer(4, 4), 0, 0, op=-1)
        self.assertTrue((c == 7).all())

    def test_the_part_off_the_canvas_is_clipped(self):
        c = blank(0); fx.over(c, layer(4, 4), -2, -3)
        self.assertTrue((c[:1, :2] == 255).all())          # 4x4 at (-2, -3): only 2 columns x 1 row are on the canvas
        self.assertEqual(int((c[..., 0] > 0).sum()), 2)
        c = blank(0); fx.over(c, layer(4, 4), W - 1, H - 1)
        self.assertEqual(int((c[..., 0] > 0).sum()), 1); self.assertTrue((c[H - 1, W - 1] == 255).all())

    def test_a_layer_wholly_off_the_canvas_changes_nothing(self):
        c = blank(0)
        for x, y in ((-10, 0), (0, -10), (W, 0), (0, H), (W + 50, H + 50)): fx.over(c, layer(4, 4), x, y)
        self.assertFalse(c.any())

    def test_the_position_is_rounded_to_whole_pixels(self):
        c = blank(0); fx.over(c, layer(1, 1), 4.6, 9.4)
        self.assertEqual([int(v) for v in np.argwhere(c[..., 0] > 0)[0]], [9, 5])


class Add(unittest.TestCase):
    def test_light_is_added_as_colour_times_alpha_times_op(self):
        c = blank(0); fx.add(c, layer(2, 2, (1.0, 0.5, 0.0), alpha=0.5), 1, 1, op=0.5)
        np.testing.assert_allclose(c[1, 1], [63.75, 31.875, 0]); np.testing.assert_allclose(c[0, 0], 0)
        fx.add(c, layer(2, 2, (1.0, 0.5, 0.0), alpha=0.5), 1, 1, op=0.5)
        np.testing.assert_allclose(c[1, 1], [127.5, 63.75, 0])          # adding twice doubles it: it is not a replace

    def test_a_layer_off_the_canvas_changes_nothing(self):
        c = blank(0); fx.add(c, layer(4, 4), W, 0); fx.add(c, layer(4, 4), 0, H)
        self.assertFalse(c.any())


class ScaleAndRotate(unittest.TestCase):
    def test_a_scale_of_one_gives_back_the_same_array(self):
        a = layer(10, 20)
        self.assertIs(fx.scale_layer(a, 1.0), a); self.assertIs(fx.scale_layer(a, 1.0005), a)

    def test_scaling_multiplies_both_sizes_and_never_reaches_zero(self):
        a = layer(10, 20)
        self.assertEqual(fx.scale_layer(a, 2).shape, (40, 20, 4)); self.assertEqual(fx.scale_layer(a, 0.5).shape, (10, 5, 4))
        self.assertEqual(fx.scale_layer(a, 0.01).shape, (1, 1, 4))
        self.assertEqual(fx.scale_layer(layer(100, 100), 1.05).shape, (105, 105, 4))   # a 5 % punch-in is a real resize

    def test_no_turn_gives_back_the_same_array(self):
        a = layer(10, 20)
        self.assertIs(fx.rotate_layer(a, 0), a); self.assertIs(fx.rotate_layer(a, 0.005), a)

    def test_a_turn_pads_to_a_square_of_the_diagonal_plus_four(self):
        out = fx.rotate_layer(layer(30, 40), 20)
        self.assertEqual(out.shape, (54, 54, 4))                      # hypot(30, 40) = 50, + 4
        self.assertEqual(fx.rotate_layer(layer(11, 11), 90).shape[:2], (19, 19))

    def test_a_positive_angle_turns_counter_clockwise(self):
        a = np.zeros((11, 11, 4), np.float32); a[5, 10] = 1             # a dot at the middle of the right edge
        out = fx.rotate_layer(a, 90)
        y, x = np.argwhere(out[..., 3] > 0.5)[0]
        self.assertLess(y, out.shape[0] / 2 - 3)                        # it went to the top...
        self.assertAlmostEqual(x, out.shape[1] / 2, delta=1.5)          # ...straight above the centre

    def test_a_turn_keeps_the_total_alpha_roughly(self):
        a = layer(20, 20); out = fx.rotate_layer(a, 33)
        self.assertAlmostEqual(float(out[..., 3].sum()), 400.0, delta=25)


class OverCentred(unittest.TestCase):
    def test_the_layer_is_placed_by_its_centre(self):
        c = blank(0); fx.over_c(c, layer(4, 4), 100, 50)
        ys, xs = np.nonzero(c[..., 0])
        self.assertEqual((xs.min(), xs.max(), ys.min(), ys.max()), (98, 101, 48, 51))

    def test_scale_changes_the_size_around_the_same_centre(self):
        c = blank(0); fx.over_c(c, layer(4, 4), 100, 50, s=2)
        ys, xs = np.nonzero(c[..., 0])
        self.assertEqual((xs.min(), xs.max(), ys.min(), ys.max()), (96, 103, 46, 53))


class PopScale(unittest.TestCase):
    def test_overshoots_to_108_percent_then_settles_at_100(self):
        self.assertEqual([fx.pop_scale(a) for a in range(6)], [0.0, 0.62, 1.08, 1.0, 1.0, 1.0])


class PixelBlocks(unittest.TestCase):
    BOX = (100, 100, 300, 200)

    def test_the_same_seed_gives_the_same_events_and_another_seed_does_not(self):
        a = fx.make_blocks(3, 0, 20, lambda f: self.BOX)
        self.assertEqual(a, fx.make_blocks(3, 0, 20, lambda f: self.BOX))
        self.assertNotEqual(a, fx.make_blocks(4, 0, 20, lambda f: self.BOX))

    def test_events_start_inside_the_frame_range_with_a_life_size_and_colour_from_the_fixed_sets(self):
        ev = fx.make_blocks(1, 5, 15, lambda f: self.BOX)
        self.assertTrue(ev)
        for fr, life, x, y, s, col, o in ev:
            self.assertTrue(5 <= fr < 15); self.assertTrue(2 <= life <= 5); self.assertIn(s, (18, 24, 30, 36, 42))
            self.assertIn(col, fx.BLOCK_COLS); self.assertTrue(0.75 <= o <= 1)

    def test_a_frame_with_no_box_gets_no_blocks_and_the_box_function_sees_every_frame(self):
        seen = []
        ev = fx.make_blocks(1, 2, 6, lambda f: (seen.append(f), None)[1])
        self.assertEqual(ev, []); self.assertEqual(seen, [2, 3, 4, 5])

    def test_a_block_is_drawn_for_its_life_frames_only(self):
        ev = [(10, 3, 100, 200, 30, (255, 0, 0), 1.0)]
        for f, drawn in ((9, False), (10, True), (12, True), (13, False)):
            c = blank(0); fx.draw_blocks(c, ev, f)
            self.assertEqual(bool(c.any()), drawn, f)

    def test_a_block_is_a_square_snapped_to_a_six_pixel_grid(self):
        c = blank(0); fx.draw_blocks(c, [(0, 2, 100, 200, 30, (255, 0, 0), 1.0)], 0)
        ys, xs = np.nonzero(c[..., 0])
        self.assertEqual((xs.min(), xs.max(), ys.min(), ys.max()), (96, 125, 198, 227))   # 100 -> 96, 200 -> 198, 30 px square
        np.testing.assert_allclose(c[198, 96], [255, 0, 0])

    def test_opacity_blends_the_colour_over_what_is_there(self):
        c = blank(100); fx.draw_blocks(c, [(0, 2, 0, 0, 12, (200, 0, 0), 0.5)], 0, op=0.5)
        np.testing.assert_allclose(c[0, 0], [125, 75, 75])             # 100 * 0.75 + (200, 0, 0) * 0.25
        c = blank(100); fx.draw_blocks(c, [(0, 2, 0, 0, 12, (200, 0, 0), 0.5)], 0, op=0)
        self.assertTrue((c == 100).all())


class ColourEffects(unittest.TestCase):
    def test_rgb_ghost_moves_red_right_and_blue_left_by_22_12_then_5_pixels(self):
        for j, s in ((0, 22), (1, 12), (2, 5)):
            c = blank(0); c[100, 500, :] = 255; fx.rgb_ghost(c, j)
            self.assertEqual([np.nonzero(c[100, :, k])[0].tolist() for k in range(3)], [[500 + s], [500], [500 - s]], j)

    def test_rgb_ghost_ignores_steps_past_n(self):
        c = blank(0); c[100, 500, :] = 255; before = c.copy(); fx.rgb_ghost(c, 3); fx.rgb_ghost(c, 2, n=2)
        self.assertTrue(np.array_equal(c, before))

    def test_vertical_smear_puts_red_below_green_and_blue_above_by_10_18_then_8_rows(self):
        for j, s in ((0, 10), (1, 18), (2, 8)):
            c = blank(0); c[800:802] = 255; fx.vertical_smear(c, j)
            r, g, b = (int(np.argmax(c[:, 5, k])) for k in range(3))
            self.assertEqual((r - g, g - b), (s, s), j)

    def test_negative_turns_white_to_black_and_black_to_92_percent_white(self):
        c = blank(255); fx.negative(c, blur=1); self.assertTrue((c == 0).all())
        c = blank(0); fx.negative(c, blur=1); np.testing.assert_allclose(c, 234.6, atol=1e-3)

    def test_negative_tint_multiplies_each_channel(self):
        c = blank(0); fx.negative(c, blur=1, tint=(1.0, 0.5, 0.0))
        np.testing.assert_allclose(c[5, 5], [234.6, 117.3, 0.0], atol=1e-3)

    def test_magenta_ghost_on_black_is_the_flat_pink_tint(self):
        c = blank(0); fx.magenta_ghost(c)
        np.testing.assert_allclose(c[10, 10], [55, 40, 62]); np.testing.assert_allclose(c[1900, 1000], [55, 40, 62])

    def test_radial_blur_leaves_a_flat_frame_alone_and_amt_zero_leaves_any_frame_alone(self):
        c = blank(100); fx.radial_blur(c, 540, 960); np.testing.assert_allclose(c, 100)
        c = blank(0); c[900:1000, 500:600] = 200; before = c.copy(); fx.radial_blur(c, 540, 960, amt=0)
        np.testing.assert_allclose(c, before)

    def test_radial_blur_smears_a_bright_spot_away_from_the_centre_and_not_towards_it(self):
        c = blank(0); c[900:1000, 900:1000] = 255; fx.radial_blur(c, 540, 960, amt=0.1)
        self.assertGreater(float(c[950, 1020, 0]), 0)               # right of the spot, which is right of the centre
        self.assertEqual(float(c[950, 890, 0]), 0)                  # left of it, towards the centre: untouched
        self.assertLess(float(c[950, 1020, 0]), 255)


class Grain(unittest.TestCase):
    def test_noise_repeats_every_six_frames_and_differs_between_them(self):
        a = blank(0); fx.grain(a, 0); b = blank(0); fx.grain(b, 6); c = blank(0); fx.grain(c, 1)
        self.assertTrue(np.array_equal(a, b)); self.assertFalse(np.array_equal(a, c))

    def test_strength_is_the_noise_standard_deviation(self):
        a = blank(0); fx.grain(a, 2); self.assertAlmostEqual(float(a.std()), 5.0, delta=0.1)
        b = blank(0); fx.grain(b, 2, amt=10); self.assertAlmostEqual(float(b.std()), 10.0, delta=0.2)
        self.assertAlmostEqual(float(a.mean()), 0.0, delta=0.05)

    def test_it_is_added_to_what_is_already_there(self):
        a = blank(0); fx.grain(a, 3); b = blank(100); fx.grain(b, 3)
        np.testing.assert_allclose(b - 100, a, atol=1e-4)


class PhotoCard(unittest.TestCase):
    """card(): a rounded photo with a stroke, as an RGBA layer with 24 px of room all round for the shadow. The test photo is
    200 x 100, red on the left half and blue on the right, so the cover-fit crop and the centring can be seen."""
    P = 24
    photo = np.zeros((100, 200, 3), np.uint8); photo[:, :100] = (255, 0, 0); photo[:, 100:] = (0, 0, 255)

    def test_the_layer_is_the_card_plus_24_px_on_every_side(self):
        c = fx.card(self.photo, 100, 60)
        self.assertEqual((c.shape, c.dtype), ((60 + 48, 100 + 48, 4), np.float32))
        self.assertTrue(0 <= c.min() and c.max() <= 1)

    def test_the_photo_is_cover_fitted_and_centred(self):
        c = fx.card(self.photo, 100, 100, shadow=False)                      # a 2:1 photo in a square keeps its middle 100 columns
        np.testing.assert_array_equal(c[self.P + 50, self.P + 20], (1, 0, 0, 1))
        np.testing.assert_array_equal(c[self.P + 50, self.P + 80], (0, 0, 1, 1))

    def test_the_stroke_is_stroke_px_wide_in_the_given_colour(self):
        c = fx.card(self.photo, 100, 100, shadow=False)                      # default: 6 px of red
        red = np.array(fx.RED, np.float32) / 255
        np.testing.assert_allclose(c[self.P + 50, self.P + 0, :3], red); np.testing.assert_allclose(c[self.P + 50, self.P + 5, :3], red)
        np.testing.assert_array_equal(c[self.P + 50, self.P + 6], (1, 0, 0, 1))        # the photo starts on the 7th pixel
        g = fx.card(self.photo, 100, 100, stroke=10, col=(0, 255, 0), shadow=False)
        np.testing.assert_array_equal(g[self.P + 50, self.P + 9], (0, 1, 0, 1)); np.testing.assert_array_equal(g[self.P + 50, self.P + 10], (1, 0, 0, 1))

    def test_the_corners_are_rounded_and_nothing_is_outside_the_card_without_a_shadow(self):
        c = fx.card(self.photo, 100, 100, shadow=False)
        self.assertEqual(c[self.P, self.P, 3], 0)                            # the very corner of the card is cut away by the radius
        self.assertEqual(float(c[:self.P, :, 3].max() + c[-self.P:, :, 3].max() + c[:, :self.P, 3].max() + c[:, -self.P:, 3].max()), 0)

    def test_the_shadow_falls_below_and_to_the_right_and_fades_with_distance(self):
        c = fx.card(self.photo, 100, 100)
        below = c[self.P + 100 + 4, self.P + 50, 3], c[self.P + 100 + 12, self.P + 50, 3]
        right = c[self.P + 50, self.P + 100 + 4, 3], c[self.P + 50, self.P + 100 + 10, 3]
        self.assertGreater(below[0], below[1]); self.assertGreater(below[1], 0); self.assertGreater(right[0], right[1]); self.assertGreater(right[1], 0)
        self.assertGreater(below[0], right[0])                               # it is moved 8 px down but only 4 px right
        self.assertEqual(c[0, 0, 3], 0)                                      # nothing up in the top left corner
        self.assertLess(c[self.P + 100 + 4, self.P + 50, 3], 0.3)            # and it is never darker than 28 percent


class Icon(unittest.TestCase):
    """icon(kind, size): a glossy red badge with a white glyph, size + 30 px square. The kinds without a letter need no font."""
    KINDS = ['play', 'clapper', 'bookmark', 'check', 'doc']

    def test_it_is_a_square_of_size_plus_30_px_with_clear_corners_and_an_opaque_middle(self):
        for size in (60, 100):
            with self.subTest(size=size):
                i = fx.icon('play', size); n = size + 30
                self.assertEqual((i.shape, i.dtype), ((n, n, 4), np.float32))
                self.assertEqual(i[0, 0, 3], 0); self.assertEqual(i[n // 2, n // 2, 3], 1)

    def test_the_face_is_red_away_from_the_glyph(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                r, g, b, a = fx.icon(kind, 100)[65, 21]                       # close to the left edge of the face, at half height
                self.assertGreater(r, 0.7); self.assertLess(max(g, b), 0.1); self.assertEqual(a, 1)

    def test_every_kind_has_its_own_glyph_and_a_second_call_returns_the_cached_array(self):
        for a in self.KINDS:
            self.assertIs(fx.icon(a, 100), fx.icon(a, 100))
            for b in self.KINDS:
                if a < b: self.assertFalse(np.array_equal(fx.icon(a, 100), fx.icon(b, 100)), (a, b))
        self.assertIsNot(fx.icon('play', 100), fx.icon('play', 101))        # the cache is keyed on the size too

    def test_the_glyph_is_white_in_the_middle_of_a_play_badge(self):
        np.testing.assert_allclose(fx.icon('play', 100)[65, 65], (1, 1, 1, 1))


class Pill(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(fx, 'font', lambda *a, **k: ImageFont.load_default()); patch.start(); self.addCleanup(patch.stop)
        fx._pc.clear(); self.addCleanup(fx._pc.clear)

    def test_it_is_1_55_times_the_size_tall_plus_16_px_and_wider_for_longer_text(self):
        short, long = fx.pill('FREE', 40), fx.pill('FREE FREE FREE', 40)
        self.assertEqual(short.shape[0], int(40 * 1.55) + 16)
        self.assertGreater(long.shape[1], short.shape[1])
        self.assertEqual(fx.pill('FREE', 80).shape[0], int(80 * 1.55) + 16)

    def test_the_end_cap_is_the_background_colour_and_opaque(self):
        np.testing.assert_allclose(fx.pill('FREE', 40)[8 + 31, 18], np.array(fx.RED + (255,), np.float32) / 255)
        np.testing.assert_allclose(fx.pill('FREE', 40, bg=(0, 0, 255))[8 + 31, 18], (0, 0, 1, 1))

    def test_the_same_text_size_and_background_give_back_the_first_pill_whatever_the_text_colour(self):
        first = fx.pill('FREE', 40)
        self.assertIs(fx.pill('FREE', 40, fg=(0, 0, 0)), first)
        self.assertIsNot(fx.pill('FREE', 40, bg=(0, 0, 255)), first)


class BigWordLetters(unittest.TestCase):
    """BigWord: the size it picks, one sprite per letter, the box of each letter and which letters a frame shows."""
    def setUp(self):
        patch = mock.patch.object(fx, 'font', lambda weight, size, italic=True: ImageFont.load_default(size))
        patch.start(); self.addCleanup(patch.stop)

    def test_the_size_gives_capitals_of_cap_px_and_shrinks_to_fit_maxw(self):
        wide = fx.BigWord('FREE', 100, maxw=2000)
        self.assertEqual((wide.size, wide.cap), (137, 99))              # int(100 / 0.727), then int(137 * 0.727)
        narrow = fx.BigWord('FREE', 100, maxw=150)
        self.assertLess(narrow.size, wide.size)
        self.assertAlmostEqual(narrow.width, 150, delta=4)

    def test_there_is_one_sprite_per_letter_and_none_for_a_space(self):
        word = fx.BigWord('AI UP', 80)
        self.assertEqual(word.n(), 4)
        self.assertEqual([L['ch'] for L in word.letters], ['A', 'I', 'U', 'P'])

    def test_letter_boxes_sit_on_the_baseline_cap_px_tall_from_left_to_right(self):
        word = fx.BigWord('FREE', 100)
        boxes = word.letter_boxes(540, 900)
        self.assertEqual(len(boxes), 4)
        self.assertAlmostEqual(boxes[0][0], 540 - word.width / 2)
        for x0, y0, x1, y1 in boxes:
            self.assertEqual((y0, y1), (900 - word.cap, 900)); self.assertGreater(x1, x0)
        self.assertEqual([b[0] for b in boxes], sorted(b[0] for b in boxes))

    def test_a_scale_shrinks_the_boxes_about_the_same_centre(self):
        word = fx.BigWord('FREE', 100)
        small = word.letter_boxes(540, 900, s=0.5)
        self.assertAlmostEqual(small[0][0], 540 - word.width / 4)
        self.assertEqual(small[0][1], 900 - word.cap * 0.5)

    def test_letters_type_on_every_step_frames_and_gone_removes_one(self):
        word = fx.BigWord('HH', 100)
        first, second = word.letter_boxes(540, 900)
        def red(box, f, **kw):   # is the face of the letter in `box` on the canvas at frame f?
            c = blank(0); word.draw(c, 540, 900, 10, f, **kw)
            x = int(box[0])
            return bool((c[int(box[1]) + 5:int(box[3]) - 5, x + 10:x + 90, 0] > 60).any())
        self.assertEqual((red(first, 9), red(second, 9)), (False, False))
        self.assertEqual((red(first, 11), red(second, 11)), (True, False))      # step 2: the second starts at frame 12
        self.assertEqual((red(first, 20), red(second, 20)), (True, True))
        self.assertEqual((red(first, 20, gone={1}), red(second, 20, gone={1})), (True, False))


class LabelWords(unittest.TestCase):
    """Label: one layer per word, the boxes where the words come to rest, and the scatter-in."""
    def setUp(self):
        patch = mock.patch.object(fx, 'font', lambda weight, size, italic=True: ImageFont.load_default(size))
        patch.start(); self.addCleanup(patch.stop)

    def test_one_box_per_word_left_to_right_and_as_tall_as_the_line(self):
        label = fx.Label('save this reel', size=60)
        boxes = label.word_boxes(100, 400)
        self.assertEqual(len(boxes), 3)
        self.assertEqual(boxes[0][0], 100)
        for x0, y0, x1, y1 in boxes: self.assertEqual((y0, y1), (400, 400 + int(60 * 1.45)))
        self.assertTrue(boxes[0][2] <= boxes[1][0] and boxes[1][2] <= boxes[2][0])

    def test_center_moves_the_line_left_by_half_its_width(self):
        label = fx.Label('save this', size=60)
        self.assertAlmostEqual(label.word_boxes(540, 0, center=True)[0][0], 540 - label.width / 2)

    def test_nothing_is_drawn_before_start_f_and_words_arrive_word_step_frames_apart(self):
        label = fx.Label('HHH HHH', size=60, shadow=False)
        second = label.word_boxes(100, 400)[1]
        def shown(f):
            c = blank(0); label.draw(c, 100, 400, 10, f, word_step=20); return c
        def in_second(c): return bool(c[400:400 + label.h, int(second[0]) + 16:int(second[2])].any())
        self.assertFalse(shown(9).any())
        self.assertTrue(shown(10).any())
        self.assertFalse(in_second(shown(16)))          # the first word is home, the second has not started
        self.assertTrue(in_second(shown(60)))


class DeviceFrames(unittest.TestCase):
    """Streaks, rings and swooshes are steps j of n of a short device: outside 0..n-1 they must draw nothing."""

    def test_halftone_ring_draws_only_for_steps_inside_the_device(self):
        for j in (-1, 5, 9):
            c = blank(0); fx.halftone_ring(c, j, 540, 960); self.assertFalse(c.any(), j)
        for j in range(5):
            c = blank(0); fx.halftone_ring(c, j, 540, 960); self.assertTrue(c.any(), j)

    def test_halftone_ring_dots_and_lines_are_different_patterns_in_the_same_red(self):
        d = blank(0); fx.halftone_ring(d, 2, 540, 960); l = blank(0); fx.halftone_ring(l, 2, 540, 960, mode='lines')
        self.assertFalse(np.array_equal(d, l))
        for c in (d, l):
            self.assertTrue((c[..., 0] >= c[..., 1]).all() and (c[..., 0] >= c[..., 2]).all())   # red is the strongest channel

    def test_halftone_ring_opacity_is_scaled_by_op(self):
        a = blank(0); fx.halftone_ring(a, 2, 540, 960, op=0.72); b = blank(0); fx.halftone_ring(b, 2, 540, 960, op=0.36)
        self.assertLess(float(b.sum()), float(a.sum()))

    def test_neon_streak_and_swoosh_draw_only_for_steps_inside_the_device(self):
        for j in (-1, 6, 7):
            c = blank(0); fx.neon_streak(c, j); self.assertFalse(c.any(), j)
        for j in (-1, 7, 8):
            c = blank(0); fx.swoosh(c, j); self.assertFalse(c.any(), j)
        c = blank(0); fx.swoosh(c, 3); self.assertTrue(c.any())
        c = blank(0); fx.neon_streak(c, 2); self.assertTrue(c.any())


if __name__ == '__main__':
    unittest.main()
