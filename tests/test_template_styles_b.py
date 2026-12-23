"""Tests for the pure helpers in engine/template_styles_b.py (templates /temp-8 ... /temp-16): pop, squeeze, outline_text, rrect, blob_page and the
StylesB methods that need no video or fonts (_cache, zone_of, word_for, _t8_zoom, fit, crop_card, _t11_layout).

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need numpy, OpenCV and Pillow, but no fonts, video or ffmpeg: the tN_talk / tN_scene methods draw text or
read the A-roll, so they are not run (outline_text() is, with the font lookup replaced by Pillow's built-in font). fit(), crop_card() and _t11_layout() get a made-up frame instead of the A-roll. StylesB is tried on a small stand-in object that has only the job, words and headlines a method
reads (the word and headline lookups are the real ones from template_render.Reel).
"""
import os, sys, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import numpy as np
from PIL import ImageFont
import template_styles_b as sb
import template_render as tr
from face_guard import FaceZone

W, H = sb.W, sb.H


class Pop(unittest.TestCase):
    def test_a_layer_that_has_not_started_is_not_drawn(self):
        self.assertEqual(sb.pop(-0.001), 0.0)
        self.assertEqual(sb.pop(-5), 0.0)

    def test_it_starts_at_0_55_rises_to_the_overshoot_at_0_08_s_and_settles_at_1_by_0_16_s(self):
        self.assertAlmostEqual(sb.pop(0.0), 0.55)
        self.assertAlmostEqual(sb.pop(0.04), (0.55 + 1.1) / 2)
        self.assertAlmostEqual(sb.pop(0.08), 1.1)
        self.assertAlmostEqual(sb.pop(0.12), 1.05)
        self.assertAlmostEqual(sb.pop(0.16), 1.0)
        self.assertEqual(sb.pop(0.5), 1.0)
        self.assertEqual(sb.pop(100), 1.0)

    def test_the_two_ramps_meet_at_0_08_s_and_the_second_ends_at_0_16_s(self):
        self.assertAlmostEqual(sb.pop(0.085), 1.1 - 0.1 * 0.005 / 0.08)        # already falling back from the overshoot
        self.assertAlmostEqual(sb.pop(0.159), 1.0 + 0.1 * 0.001 / 0.08)
        self.assertAlmostEqual(sb.pop(0.18), 1.0)                              # and no longer below 1 after 0.16 s

    def test_the_start_scale_and_the_overshoot_can_be_changed(self):
        self.assertAlmostEqual(sb.pop(0.0, a=0.2, over=1.3), 0.2)
        self.assertAlmostEqual(sb.pop(0.08, a=0.2, over=1.3), 1.3)
        self.assertAlmostEqual(sb.pop(0.12, a=0.2, over=1.3), 1.15)
        self.assertAlmostEqual(sb.pop(0.04, a=0.2, over=1.3), 0.75)


class Squeeze(unittest.TestCase):
    def test_the_width_is_scaled_and_the_height_kept(self):
        lay = np.zeros((10, 100, 4), np.uint8)
        self.assertEqual(sb.squeeze(lay, 0.5).shape, (10, 50, 4))
        self.assertEqual(sb.squeeze(lay, 1.0).shape, (10, 100, 4))
        self.assertEqual(sb.squeeze(lay, 1.25).shape, (10, 125, 4))
        self.assertEqual(sb.squeeze(lay, 0.333).shape, (10, 33, 4))          # whole pixels, rounded down

    def test_the_width_is_cut_down_to_whole_pixels_not_rounded(self):
        self.assertEqual(sb.squeeze(np.zeros((4, 100, 4), np.uint8), 0.337).shape[1], 33)      # 33.7 px

    def test_it_is_smoothed_not_sampled(self):
        lay = np.zeros((4, 100, 4), np.uint8); lay[:, ::2] = (200, 200, 200, 255)               # alternate opaque and clear columns
        out = sb.squeeze(lay, 0.5)
        self.assertEqual(sorted(set(int(v) for v in out[2, 10:40, 3])), [128])                  # every output pixel is half covered

    def test_it_is_never_narrower_than_one_pixel(self):
        self.assertEqual(sb.squeeze(np.zeros((10, 100, 4), np.uint8), 0.001).shape, (10, 1, 4))

    def test_a_flat_layer_stays_that_colour_and_the_dtype_is_uint8(self):
        out = sb.squeeze(np.full((10, 100, 4), (10, 200, 30, 255), np.uint8), 0.4)
        self.assertEqual(out.dtype, np.uint8)
        self.assertTrue((out == (10, 200, 30, 255)).all())


class OutlineText(unittest.TestCase):
    """outline_text(): the hollow ring round a line of text. template_render.font is replaced by Pillow's built-in font, which is
    all these tests need, and the sizes it is asked for are recorded."""
    def setUp(self):
        self.sizes = []
        def font(spec, size):
            self.sizes.append(size); return ImageFont.load_default(size)
        patch = mock.patch.object(tr, 'font', font); patch.start(); self.addCleanup(patch.stop)

    def test_the_layer_is_rgba_in_the_colour_asked_for_with_the_text_and_padding_as_its_size(self):
        lay = sb.outline_text('Hi', 'inter:700', 80, '#FF8000', width=4)
        f = ImageFont.load_default(80); asc, desc = f.getmetrics(); pad = 4 + 20
        self.assertEqual(lay.dtype, np.uint8)
        self.assertEqual(lay.shape, (asc + desc + 2 * pad, int(f.getlength('Hi')) + 2 * pad, 4))
        self.assertTrue((lay[..., :3] == (255, 128, 0)).all())          # every pixel carries the colour; only the alpha draws the ring

    def test_only_a_ring_outside_the_letters_is_drawn_and_the_inside_stays_clear(self):
        lay = sb.outline_text('I', 'inter:700', 120, '#FFFFFF', width=5)
        alpha = lay[..., 3]; h, w = alpha.shape
        self.assertGreater(int((alpha > 0).sum()), 0)
        self.assertEqual(int(alpha[h // 2, w // 2]), 0)                  # the stem of the I is hollow
        self.assertEqual(int(alpha[0, 0]), 0)                            # and so is the padding in the corner
        ring = np.where(alpha[h // 2] > 0)[0]
        self.assertGreater(len(ring), 0); self.assertLess(int(ring.min()), w // 2); self.assertGreater(int(ring.max()), w // 2)   # a ring on each side of the stem

    def test_a_thicker_ring_covers_more_and_pads_the_layer_more(self):
        thin = sb.outline_text('A', 'inter:700', 100, '#FFFFFF', width=2); thick = sb.outline_text('A', 'inter:700', 100, '#FFFFFF', width=8)
        self.assertGreater(int((thick[..., 3] > 0).sum()), int((thin[..., 3] > 0).sum()))
        self.assertEqual(thick.shape[1] - thin.shape[1], 2 * (8 - 2))

    def test_without_a_width_limit_the_font_is_asked_for_once_at_the_size_given(self):
        sb.outline_text('A long line of text', 'inter:700', 100, '#FFFFFF')
        self.assertEqual(self.sizes, [100])

    def test_the_font_shrinks_in_6_percent_steps_until_the_line_fits(self):
        sb.outline_text('A long line of text', 'inter:700', 100, '#FFFFFF', maxw=400)
        self.assertEqual(self.sizes[:4], [100, 94, 88, 82])               # int(size * 0.94) each time
        self.assertLessEqual(ImageFont.load_default(self.sizes[-1]).getlength('A long line of text'), 400)
        self.assertGreater(ImageFont.load_default(self.sizes[-2]).getlength('A long line of text'), 400)   # and it stopped at the first size that fits

    def test_a_line_that_never_fits_stops_at_30_px_not_below(self):
        sb.outline_text('A long line of text', 'inter:700', 100, '#FFFFFF', maxw=1)
        self.assertEqual(self.sizes[-1], 30); self.assertEqual(min(self.sizes), 30)


class Rrect(unittest.TestCase):
    FILL = (10, 20, 30, 255)

    def test_a_plain_one_is_exactly_w_by_h_with_rounded_corners(self):
        r = sb.rrect(100, 60, 12, self.FILL)
        self.assertEqual((r.shape, r.dtype), ((60, 100, 4), np.uint8))
        self.assertEqual(tuple(r[30, 50]), self.FILL)
        self.assertEqual(tuple(r[30, 0]), self.FILL); self.assertEqual(tuple(r[0, 50]), self.FILL)       # the straight edges reach the border
        self.assertEqual(int(r[0, 0, 3]), 0)                                                              # the corner is cut away
        self.assertEqual(int(r[59, 99, 3]), 0)

    def test_a_fill_with_alpha_keeps_it(self):
        r = sb.rrect(40, 40, 8, (255, 255, 255, 100))
        self.assertEqual(tuple(r[20, 20]), (255, 255, 255, 100))

    def test_a_border_is_that_many_pixels_thick_on_every_side(self):
        r = sb.rrect(100, 60, 12, self.FILL, border=4, border_col=(255, 0, 0, 255))
        red = (255, 0, 0, 255)
        self.assertEqual([tuple(r[30, x]) for x in (0, 3)], [red, red]); self.assertEqual(tuple(r[30, 4]), self.FILL)
        self.assertEqual([tuple(r[30, x]) for x in (96, 99)], [red, red]); self.assertEqual(tuple(r[30, 95]), self.FILL)
        self.assertEqual([tuple(r[y, 50]) for y in (0, 3)], [red, red]); self.assertEqual(tuple(r[4, 50]), self.FILL)
        self.assertEqual([tuple(r[y, 50]) for y in (56, 59)], [red, red]); self.assertEqual(tuple(r[55, 50]), self.FILL)

    def test_the_inside_of_a_border_has_a_corner_radius_r_minus_the_border(self):
        r = sb.rrect(100, 60, 12, self.FILL, border=4, border_col=(255, 0, 0, 255))
        self.assertEqual(tuple(r[6, 6]), (255, 0, 0, 255))                    # the inner corner (radius 8) leaves this pixel to the border
        self.assertEqual(tuple(r[7, 7]), self.FILL)                           # and takes this one (with radius 12 it would not)

    def test_a_border_as_thick_as_the_corner_radius_or_thicker_still_draws(self):
        r = sb.rrect(100, 60, 3, self.FILL, border=4, border_col=(255, 0, 0, 255))          # r - border would be negative; the inside gets radius 1
        self.assertEqual(r.shape, (60, 100, 4))
        self.assertEqual(tuple(r[30, 50]), self.FILL); self.assertEqual(tuple(r[30, 1]), (255, 0, 0, 255))

    def test_a_shadow_adds_30_px_of_room_on_every_side_and_falls_down_and_to_the_right(self):
        r = sb.rrect(100, 60, 12, self.FILL, shadow=120)
        self.assertEqual(r.shape, (60 + 60, 100 + 60, 4))
        self.assertEqual(tuple(r[30 + 30, 30 + 50]), self.FILL)                                   # the card itself is on top of it
        below, above = int(r[30 + 60 + 8, 30 + 50, 3]), int(r[30 - 8, 30 + 50, 3])
        right, left = int(r[30 + 30, 30 + 100 + 8, 3]), int(r[30 + 30, 30 - 8, 3])
        self.assertAlmostEqual(below, 74, delta=6); self.assertAlmostEqual(above, 10, delta=6)
        self.assertAlmostEqual(right, 43, delta=6); self.assertAlmostEqual(left, 22, delta=6)
        self.assertEqual(tuple(r[30 + 60 + 8, 30 + 50][:3]), (0, 0, 0))                           # a black shadow
        self.assertEqual(int(r[0, 0, 3]), 0)                                                      # fading to nothing at the edge of the room

    def test_a_stronger_shadow_is_darker(self):
        weak, strong = sb.rrect(100, 60, 12, self.FILL, shadow=60), sb.rrect(100, 60, 12, self.FILL, shadow=200)
        self.assertLess(int(weak[30 + 60 + 8, 30 + 50, 3]), int(strong[30 + 60 + 8, 30 + 50, 3]))

    def test_without_a_shadow_there_is_no_padding_at_all(self):
        self.assertEqual(sb.rrect(100, 60, 12, self.FILL, shadow=0).shape, (60, 100, 4))


class BlobPage(unittest.TestCase):
    def test_no_blobs_is_a_flat_page_in_the_base_colour(self):
        c = sb.blob_page('#102030', [])
        self.assertEqual((c.shape, c.dtype), ((H, W, 3), np.float32))
        self.assertTrue((c == (16, 32, 48)).all())

    def test_a_blob_is_full_colour_at_its_centre_and_fades_with_a_gaussian(self):
        c = sb.blob_page('#000000', [(540, 960, 100, '#FFFFFF', 1.0)])
        self.assertEqual(tuple(c[960, 540]), (255, 255, 255))
        self.assertAlmostEqual(float(c[960, 640, 0]), 255 * np.exp(-0.5), delta=0.01)         # one radius out: e ** -0.5
        self.assertAlmostEqual(float(c[960 + 200, 540, 0]), 255 * np.exp(-2.0), delta=0.01)   # two radii out
        self.assertLess(float(c[100, 100, 0]), 1e-6)                                            # far away: nothing

    def test_the_strength_scales_the_blob(self):
        c = sb.blob_page('#000000', [(540, 960, 100, '#FFFFFF', 0.5)])
        self.assertAlmostEqual(float(c[960, 540, 0]), 127.5, delta=0.01)

    def test_a_blob_mixes_with_the_page_under_it(self):
        c = sb.blob_page('#FF0000', [(540, 960, 100, '#0000FF', 0.5)])
        np.testing.assert_allclose(c[960, 540], (127.5, 0, 127.5), atol=0.01)

    def test_later_blobs_are_drawn_over_earlier_ones(self):
        c = sb.blob_page('#000000', [(540, 960, 200, '#FF0000', 1.0), (540, 960, 200, '#00FF00', 1.0)])
        self.assertEqual(tuple(c[960, 540]), (0, 255, 0))


class Stand_in(sb.StylesB):
    """Just enough of a Reel for the StylesB methods under test: the job, the word and headline lists and the real lookups."""
    word_at = tr.Reel.word_at
    head_at = tr.Reel.head_at

    def __init__(self, words=(), heads=(), face=None):
        self.words, self.heads, self.job = list(words), list(heads), {'face': face or {}}


class Cache(unittest.TestCase):
    def test_the_function_runs_once_per_key(self):
        calls = []
        s = Stand_in()
        for _ in range(3): s._cache('k', lambda: calls.append(1) or 'value')
        self.assertEqual(calls, [1])
        self.assertEqual(s._cache('k', lambda: 'other'), 'value')

    def test_another_key_runs_the_function_again(self):
        s = Stand_in()
        self.assertEqual((s._cache('a', lambda: 1), s._cache('b', lambda: 2)), (1, 2))

    def test_arrays_come_back_as_copies_so_drawing_on_one_does_not_change_the_next(self):
        s = Stand_in()
        first = s._cache('m', lambda: np.zeros((3, 3), np.float32)); first[:] = 5
        second = s._cache('m', lambda: np.ones((3, 3)))
        self.assertEqual(float(second.max()), 0.0)

    def test_other_objects_are_returned_as_they_are(self):
        s = Stand_in(); box = [1, 2]
        self.assertIs(s._cache('b', lambda: box), box)
        self.assertIs(s._cache('b', lambda: None), box)

    def test_each_reel_has_its_own_cache(self):
        a, b = Stand_in(), Stand_in()
        a._cache('k', lambda: 'a'); self.assertEqual(b._cache('k', lambda: 'b'), 'b')


class ZoneOf(unittest.TestCase):
    FACE = {'cap_top': 100, 'chin': 400, 'x0': 300, 'x1': 700}

    def test_it_is_the_job_face_scaled_and_moved(self):
        z = Stand_in(face=self.FACE).zone_of(0.5, 40, 60)
        want = FaceZone.from_head(60 + 100 * 0.5, 60 + 400 * 0.5, 40 + 300 * 0.5, 40 + 700 * 0.5)
        for name in ('cx', 'cy', 'rx', 'ry', 'm'): self.assertAlmostEqual(getattr(z, name), getattr(want, name), msg=name)

    def test_at_scale_1_with_no_offset_it_is_the_face_as_measured(self):
        z = Stand_in(face=self.FACE).zone_of(1, 0, 0)
        self.assertEqual((z.cx, z.cy), (500, 250))
        self.assertEqual((z.rx, z.ry), (200 + 24, 150 + 24))                  # half the width and height plus the 24 px margin


class Framed(sb.StylesB):
    """A Reel stand-in for the layouts that crop the A-roll: a flat grey frame with one white patch, and a grade that changes nothing."""
    FACE = {'cap_top': 600, 'chin': 900, 'x0': 340, 'x1': 740}
    spec = {'grade': {}}

    def __init__(self, patch):
        self.job = {'face': self.FACE}
        self.frame = np.full((H, W, 3), 100.0, np.float32)
        x0, y0, x1, y1 = patch; self.frame[y0:y1, x0:x1] = 200.0

    def shifted(self, t):
        return self.frame


class Fit(unittest.TestCase):
    def setUp(self):
        self.canvas, self.zone = Framed((440, 600, 640, 640)).fit(0.0, 0.5, 700)     # half size, cap top at y 700: x 270..810, y 400..1360

    def test_the_top_of_his_cap_lands_on_cap_y(self):
        np.testing.assert_allclose(self.canvas[705:715, 500:580], 200.0, atol=1)
        np.testing.assert_allclose(self.canvas[730:740, 500:580], 100.0, atol=1)

    def test_around_the_picture_is_the_darkened_blur_and_its_sides_and_top_are_feathered(self):
        np.testing.assert_allclose(self.canvas[1700, 100], 55.0, atol=1)             # 100 * 0.55
        for y, x in ((1000, 270), (400, 540)):                                       # the first column and row of the picture
            np.testing.assert_allclose(self.canvas[y, x], 55.0, atol=1)
        np.testing.assert_allclose(self.canvas[1000, 330], 100.0, atol=1)            # 60 px in from the side

    def test_the_face_zone_is_the_job_face_at_that_scale(self):
        self.assertAlmostEqual(self.zone.cx, 540)
        self.assertAlmostEqual(self.zone.cy, (700 + 850) / 2)                        # cap top 700, chin 400 + 900 * 0.5
        self.assertEqual((self.zone.rx, self.zone.ry), (100 + 24, 75 + 24))


class CropCard(unittest.TestCase):
    def test_the_card_is_the_region_scaled_to_w_and_k_is_that_scale(self):
        card, k = Framed((0, 0, 0, 0)).crop_card(0.0, 180, 440, 900, 1150, 360)
        self.assertEqual((k, card.shape), (0.5, (355, 360, 4)))
        self.assertEqual(int(card[0, 0, 3]), 0)                                      # rounded corner
        self.assertEqual(card[177, 180].tolist(), [100, 100, 100, 255])

    def test_a_border_and_a_label_strip_make_it_wider_and_taller_in_the_border_colour(self):
        green = (60, 200, 90, 255)
        card, _ = Framed((0, 0, 0, 0)).crop_card(0.0, 180, 440, 900, 1150, 360, border=3, border_col=green, label_h=80)
        self.assertEqual(card.shape, (355 + 6 + 80, 366, 4))
        self.assertEqual(card[180, 1].tolist(), list(green))
        self.assertEqual(card[400, 183].tolist(), list(green))


class T11Layout(unittest.TestCase):
    def test_the_card_stands_on_y_1250_and_the_face_zone_follows_his_face_into_it(self):
        reel = Framed((510, 720, 570, 780))                                          # a patch at the centre of the face, (540, 750)
        canvas = np.zeros((H, W, 3), np.float32)
        zone = reel._t11_layout(canvas, 0.0)
        self.assertGreater(float(canvas[1248, 540].sum()), 0)
        self.assertEqual(float(canvas[1251:].max()), 0.0)
        np.testing.assert_allclose(canvas[int(zone.cy), int(zone.cx)], 200.0, atol=1)
        self.assertAlmostEqual(zone.rx, 200 * 600 / 720 + 24, places=3)


class WordFor(unittest.TestCase):
    WORDS = [('one', 1.0, 1.5), ('two', 2.0, 2.5), ('three', 3.0, 3.5)]

    def test_the_word_being_spoken_wins(self):
        self.assertEqual(Stand_in(self.WORDS).word_for(2.2), ('two', 2.0, 2.5))
        self.assertEqual(Stand_in(self.WORDS).word_for(2.2, hold=5), ('two', 2.0, 2.5))

    def test_without_a_hold_the_gaps_between_words_are_empty(self):
        self.assertIsNone(Stand_in(self.WORDS).word_for(1.7))
        self.assertIsNone(Stand_in(self.WORDS).word_for(0.5))

    def test_with_a_hold_the_last_word_stays_for_that_long_after_it_ends(self):
        s = Stand_in(self.WORDS)
        self.assertEqual(s.word_for(1.7, hold=0.5), ('one', 1.0, 1.5))
        self.assertIsNone(s.word_for(1.95, hold=0.4))                         # 0.45 s since 'one' ended is more than the 0.4 s hold

    def test_the_hold_is_less_than_not_up_to(self):
        s = Stand_in(self.WORDS)
        self.assertIsNone(s.word_for(1.75, hold=0.25))                        # exactly 0.25 s after 'one' ended
        self.assertEqual(s.word_for(1.75, hold=0.26), ('one', 1.0, 1.5))

    def test_a_word_that_ends_exactly_now_is_held(self):
        s = Stand_in([('x', 1.0, 1.5)])
        self.assertEqual(s.word_for(1.5, hold=1.0), ('x', 1.0, 1.5))          # at t = 1.5 the word has just ended (it is spoken for t < 1.5)

    def test_the_latest_ended_word_is_the_one_held(self):
        self.assertEqual(Stand_in(self.WORDS).word_for(2.6, hold=10), ('two', 2.0, 2.5))

    def test_nothing_is_held_before_the_first_word(self):
        self.assertIsNone(Stand_in(self.WORDS).word_for(0.2, hold=10))


class T8Zoom(unittest.TestCase):
    HEADS = [{'label_t': 1.0, 'big_t': 1.4, 'until': 3.0}, {'label_t': 3.0, 'big_t': 3.4, 'until': 5.0}, {'label_t': 5.0, 'big_t': 5.4}]

    def test_the_odd_numbered_headlines_zoom_to_1_1_once_their_big_word_has_started(self):
        s = Stand_in(heads=self.HEADS)
        self.assertEqual(s._t8_zoom(3.5), 1.1)           # headline index 1, big word from 3.4
        self.assertEqual(s._t8_zoom(3.4), 1.1)

    def test_before_the_big_word_and_on_the_even_numbered_headlines_there_is_no_zoom(self):
        s = Stand_in(heads=self.HEADS)
        self.assertEqual(s._t8_zoom(3.2), 1.0)           # index 1 but the big word has not started
        self.assertEqual(s._t8_zoom(1.5), 1.0)           # index 0
        self.assertEqual(s._t8_zoom(5.5), 1.0)           # index 2

    def test_with_no_headline_on_screen_there_is_no_zoom(self):
        self.assertEqual(Stand_in(heads=self.HEADS)._t8_zoom(0.5), 1.0)
        self.assertEqual(Stand_in()._t8_zoom(2.0), 1.0)


if __name__ == '__main__':
    unittest.main()
