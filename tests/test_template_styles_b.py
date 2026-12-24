"""Tests for the pure helpers in engine/template_styles_b.py (templates /temp-8 ... /temp-16): pop, squeeze, outline_text, rrect, blob_page and the
StylesB methods that need no video or fonts (_cache, zone_of, word_for, _t8_zoom, fit, crop_card, _t11_layout) and, with text() and comp()
replaced by recorders, the caption line words_line and the icon dock.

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


class WordsLine(unittest.TestCase):
    """words_line with text() and comp() replaced by recorders: a word layer is 10 px a letter plus the 0.45 x size padding on each side,
    so where each word lands and how it is styled can be read off the calls, with no fonts."""
    CH = {'words': [('Hello,', 0.0, 0.3), ('world!', 0.3, 0.6), ('now', 0.6, 0.9)]}

    def setUp(self):
        self.texts, self.comps, self.checks = [], [], []
        def fake_text(word, spec, size, **kw):
            self.texts.append((word, spec, size, kw)); return np.zeros((20, 10 * len(word) + 2 * int(size * 0.45), 4), np.uint8)
        def fake_comp(c, lay, x, y, **kw):
            self.comps.append((lay.shape, x, y, kw)); return ('box', x)
        fake = type('T', (), {'text': staticmethod(fake_text), 'comp': staticmethod(fake_comp), 'ease_out': staticmethod(tr.ease_out)})
        p = mock.patch.object(sb, '_tr', return_value=fake); p.start(); self.addCleanup(p.stop)

    def stand(self, big=()):
        s = Stand_in(); s.bigset = set(big)
        s.check = lambda box, what, t, face=True: self.checks.append((box, what, t, face)); return s

    def line(self, t, ch=None, big=(), **kw):
        kw.setdefault('cy', 1100); kw.setdefault('spec', 'inter:600'); kw.setdefault('size', 40); kw.setdefault('fill', '#FFFFFF')
        cy = kw.pop('cy'); self.stand(big).words_line(np.zeros((H, W, 3), np.float32), t, ch or self.CH, cy, kw.pop('spec'), kw.pop('size'), kw.pop('fill'), **kw)

    def drawn(self): return [x[0] for x in self.texts]

    def test_a_word_is_drawn_from_its_own_start_time_and_not_before(self):
        for t, want in ((-0.1, []), (0.0, ['Hello']), (0.29, ['Hello']), (0.3, ['Hello', 'world']), (0.7, ['Hello', 'world', 'now']), (9.0, ['Hello', 'world', 'now'])):
            with self.subTest(t=t):
                self.texts.clear(); self.line(t); self.assertEqual(self.drawn(), want)

    def test_with_no_word_started_nothing_is_composited_or_checked(self):
        self.line(-0.5); self.assertEqual((self.texts, self.comps, self.checks), ([], [], []))
        self.line(0.0, ch={'words': []}); self.assertEqual((self.texts, self.comps, self.checks), ([], [], []))

    def test_a_comma_full_stop_exclamation_or_question_mark_is_taken_off_the_ends_of_a_word_but_not_an_apostrophe(self):
        self.line(2.0, ch={'words': [('Hi,', 0, 1), ('there.', 0, 1), ('wow!', 0, 1), ('ok?', 0, 1), ("it's", 0, 1)]})
        self.assertEqual(self.drawn(), ['Hi', 'there', 'wow', 'ok', "it's"])

    def test_upper_makes_the_words_capitals(self):
        self.line(2.0, upper=True); self.assertEqual(self.drawn(), ['HELLO', 'WORLD', 'NOW'])
        self.texts.clear(); self.line(2.0); self.assertEqual(self.drawn(), ['Hello', 'world', 'now'])

    def test_the_words_sit_side_by_side_with_a_gap_of_0_28_of_the_size_and_the_line_is_centred_on_x_512(self):
        self.line(2.0)                                           # 50 + 50 + 30 px of text and two gaps of int(40 * 0.28) = 11 px
        left = 512 - (130 + 22) / 2; pad = int(40 * 0.45)
        self.assertEqual([c[1] + pad for c in self.comps], [left, left + 61, left + 122])
        self.assertTrue(all(c[2] == 1100 and c[3]['anchor'] == 'l' and c[3]['scale'] == 1.0 for c in self.comps))

    def test_a_line_wider_than_maxw_is_scaled_down_to_fit_and_stays_centred(self):
        self.line(2.0, maxw=76)                                  # 152 px of line into 76: half size
        left = 512 - 76 / 2; pad = int(40 * 0.45)
        self.assertEqual([c[3]['scale'] for c in self.comps], [0.5] * 3)
        self.assertEqual([c[1] + pad * 0.5 for c in self.comps], [left, left + 30.5, left + 61])

    def test_a_line_that_fits_is_never_scaled_up(self):
        self.line(2.0, maxw=5000); self.assertEqual([c[3]['scale'] for c in self.comps], [1.0] * 3)

    def test_each_word_fades_in_over_0_1_s_with_an_ease_out(self):
        self.line(0.3 + 0.05)                                    # 'world' is 0.05 s old, 'Hello' is long past its fade
        self.assertEqual(len(self.comps), 2); self.assertEqual(self.comps[0][3]['alpha'], 1.0)
        self.assertAlmostEqual(self.comps[1][3]['alpha'], tr.ease_out(0.5))

    def test_each_word_is_checked_on_its_own_box_with_the_what_the_time_and_the_zone_given(self):
        self.line(0.4)
        self.assertEqual(self.checks, [(('box', c[1]), 'caption', 0.4, True) for c in self.comps])
        self.checks.clear(); self.line(0.4, what='hook', zone=False)
        self.assertEqual([(x[1], x[3]) for x in self.checks], [('hook', False)] * 2)

    def test_a_headline_word_gets_the_key_style_and_the_rest_the_plain_one(self):
        self.line(2.0, big=('world',), key_spec='playfair-i:700', key_size=58, key_fill='#FF7A2E')
        self.assertEqual([(x[0], x[1], x[2], x[3]['fill'], x[3]['grad']) for x in self.texts],
                         [('Hello', 'inter:600', 40, '#FFFFFF', None), ('world', 'playfair-i:700', 58, '#FF7A2E', None), ('now', 'inter:600', 40, '#FFFFFF', None)])

    def test_the_key_word_is_matched_without_its_punctuation_or_its_case(self):
        self.line(2.0, ch={'words': [('NOW!', 0, 1), ('"Go,"', 0, 1)]}, big=('now', 'go'), key_spec='k:1', key_size=50, key_fill='#00FF00')
        self.assertEqual([(x[1], x[2]) for x in self.texts], [('k:1', 50), ('k:1', 50)])

    def test_with_no_key_style_a_headline_word_is_drawn_like_any_other(self):
        self.line(2.0, big=('world',)); self.assertEqual({(x[1], x[2]) for x in self.texts}, {('inter:600', 40)})

    def test_a_pair_of_colours_for_the_key_word_is_a_gradient_over_a_white_fill(self):
        self.line(2.0, big=('hello',), key_spec='k:1', key_size=50, key_fill=('#E07BFF', '#7B2CFF'))
        self.assertEqual((self.texts[0][3]['fill'], self.texts[0][3]['grad']), ('#FFFFFF', ('#E07BFF', '#7B2CFF')))
        self.assertEqual(self.texts[1][3]['grad'], None)

    def test_the_shadow_goes_from_the_key_word_only_when_it_is_drawn_on_a_box(self):
        self.line(2.0, big=('hello',), key_spec='k:1', key_size=50, key_fill='#111111')
        self.assertEqual([x[3]['shadow'] for x in self.texts], [(0, 3, 8, 0.55)] * 3)
        self.texts.clear(); self.line(2.0, big=('hello',), key_spec='k:1', key_size=50, key_fill='#111111', key_box=(200, 241, 53, 255))
        self.assertEqual([x[3]['shadow'] for x in self.texts], [None, (0, 3, 8, 0.55), (0, 3, 8, 0.55)])
        self.texts.clear(); self.line(2.0, shadow=None); self.assertEqual([x[3]['shadow'] for x in self.texts], [None] * 3)

    def test_a_key_word_on_a_box_gets_a_rounded_box_26_px_wider_than_it_drawn_first_and_growing_over_0_18_s(self):
        for age, grow in ((0.0, 0.0), (0.09, tr.ease_out(0.5)), (0.18, 1.0), (1.0, 1.0)):
            with self.subTest(age=age):
                self.comps.clear(); self.line(age, ch={'words': [('Hello', 0.0, 1)]}, big=('hello',), key_spec='k:1', key_size=50, key_fill='#111111', key_box=(200, 241, 53, 255))
                (bshape, bx, by, bkw), (_, wx, _, _) = self.comps                      # the box first, then the word on top of it
                self.assertEqual((bshape[1], bshape[0]), (max(2, int((50 + 26) * grow)), int(40 * 1.25)))
                self.assertEqual((by, bkw['anchor']), (1100, 'l')); self.assertEqual(bx, 512 - 50 / 2 - 13)

    def test_a_line_scaled_down_to_fit_scales_the_key_box_with_it(self):
        self.line(2.0, ch={'words': [('Hello', 0.0, 1)]}, big=('hello',), key_spec='k:1', key_size=50, key_fill='#111111', key_box=(1, 2, 3, 255), maxw=25)
        (bshape, _, _, _), _ = self.comps
        self.assertEqual((bshape[1], bshape[0]), (int(50 * 0.5 + 26), int(40 * 0.5 * 1.25)))


class Dock(unittest.TestCase):
    """dock (the row of icon tiles on a tray) with text() and comp() replaced by recorders. Tiles are 92 px with 20 px between them."""
    ITEMS = [{'t': 1.0, 'label': 'A', 'color': '#FF0000'}, {'t': 2.0, 'label': 'B', 'color': '#00FF00'}, {'t': 3.0, 'label': 'C'}]

    def setUp(self):
        self.comps, self.layers, self.checks = [], [], []
        def fake_text(word, spec, size, **kw): return np.zeros((20, 10 * len(word) + 2 * int(size * 0.45), 4), np.uint8)
        def fake_comp(c, lay, x, y, **kw): self.comps.append((lay.shape, x, y, kw)); self.layers.append(np.asarray(lay).copy()); return ('box', x)
        fake = type('T', (), {'text': staticmethod(fake_text), 'comp': staticmethod(fake_comp), 'ease_out': staticmethod(tr.ease_out), 'rgb': staticmethod(tr.rgb)})
        p = mock.patch.object(sb, '_tr', return_value=fake); p.start(); self.addCleanup(p.stop)

    def dock(self, t, items=None, cy=600, canvas=None, **kw):
        s = Stand_in(); s.check = lambda box, what, t, face=True: self.checks.append((box, what, t, face))
        c = np.zeros((H, W, 3), np.float32) if canvas is None else canvas
        return s.dock(c, t, self.ITEMS if items is None else items, cy, **kw), c

    def tiles(self): return [c for c in self.comps if c[0] == (92, 92, 4)]

    def test_before_the_first_tile_is_due_nothing_is_drawn_and_it_says_so(self):
        ok, c = self.dock(0.99)
        self.assertFalse(ok); self.assertEqual((self.comps, self.checks, float(c.max())), ([], [], 0.0))
        self.assertFalse(self.dock(5.0, items=[])[0])

    def test_once_the_first_tile_is_due_it_says_so(self):
        self.assertTrue(self.dock(1.0)[0]); self.assertTrue(self.dock(9.0)[0])

    def test_only_the_tiles_that_are_due_are_drawn_and_each_keeps_its_place_in_the_row_of_all_of_them(self):
        self.dock(2.5, dark=True)                                # A and B are due, C is not; the row is centred as if all three were there
        first = 512 - (3 * 92 + 2 * 20) / 2 + 92 / 2
        self.assertEqual([(t[1], t[2]) for t in self.tiles()], [(first, 600), (first + 112, 600)])

    def test_each_tile_pops_in_with_the_scale_of_its_own_age_and_is_checked_as_a_dock_icon(self):
        self.dock(2.05, dark=True, zone=False)
        for got, age in zip([t[3]['scale'] for t in self.tiles()], (1.05, 0.05)): self.assertAlmostEqual(got, sb.pop(age))
        self.assertEqual([(x[1], x[2], x[3]) for x in self.checks], [('dock icon', 2.05, False)] * 2)
        self.assertEqual([x[0] for x in self.checks], [('box', t[1]) for t in self.tiles()])

    def test_the_dark_tray_is_a_pill_centred_on_x_512_that_grows_to_fit_all_the_tiles_plus_48_px(self):
        full = 3 * 92 + 2 * 20 + 48
        for t, grow in ((1.0, tr.ease_out(0.15 / 0.25)), (1.1, tr.ease_out(0.25 / 0.25)), (9.0, 1.0)):
            with self.subTest(t=t):
                self.comps.clear(); self.dock(t, dark=True)
                (shape, x, y, _) = self.comps[0]
                self.assertEqual((shape[1], shape[0], x, y), (max(60, int(full * grow)), 92 + 36, 512, 600))

    def test_the_dark_tray_has_a_2_px_border_of_its_own_colour_round_a_near_black_fill(self):
        self.dock(9.0, dark=True); lay = self.layers[0]
        self.assertEqual((tuple(lay[64, 1]), tuple(lay[64, 2])), ((70, 76, 96, 255), (20, 22, 30, 240)))

    def test_the_frosted_tray_lightens_what_is_behind_it_by_about_14_percent_white_and_adds_an_outline_layer(self):
        ok, c = self.dock(9.0)
        self.assertEqual(self.comps[0][0], (92 + 36, 3 * 92 + 2 * 20 + 48, 4))      # the outline layer: a box the size of the tray
        self.assertEqual(self.comps[0][1:3], (512, 600))
        self.assertEqual(tuple(self.layers[0][64, 1]), (255, 255, 255, 110))        # white 110-alpha outline, 2 px wide, a clear middle
        self.assertEqual(self.layers[0][64, 60, 3], 0)
        self.assertAlmostEqual(float(c[600, 512, 0]), 255 * 0.14, places=3)         # empty page behind it: a veil of 14 % white
        self.assertEqual(float(c[600, 512 - 300].max()), 0.0)                       # well outside the tray: untouched
        self.assertEqual(float(c[536, 330, 0]), 0.0)                                # the tray's corner is rounded off: its very corner is not lightened
        self.assertAlmostEqual(float(c[600, 331, 0]), 255 * 0.14, places=3)         # while the middle of its left end is

    def test_the_frosted_tray_blurs_what_is_behind_it_with_a_16_px_sigma(self):
        c = np.zeros((H, W, 3), np.float32); c[580:620, 400:620] = 200.0            # a bright 40 px stripe across the middle of the tray
        self.dock(9.0, canvas=c)
        self.assertAlmostEqual(float(c[564, 512, 0]), 0.82 * 31.7 + 255 * 0.14, delta=2)   # 16 px above the stripe: about 16 % of its brightness has blurred out to here
        self.assertLess(float(c[600, 512, 0]), 200 * 0.82 + 255 * 0.14)                   # and the stripe itself has lost some

    def test_without_a_tray_only_the_tiles_are_drawn(self):
        c = np.zeros((H, W, 3), np.float32); self.dock(9.0, canvas=c, glass=False)
        self.assertEqual(len(self.comps), 3); self.assertEqual(float(c.max()), 0.0)

    def test_a_plain_tile_is_the_given_colour_and_the_default_one_is_dark_grey(self):
        captured = []                                           # the tile is drawn with PIL, so look at the layer handed to comp
        def fake_comp(c, lay, x, y, **kw): captured.append(np.asarray(lay).copy()); return ('box', x)
        fake = type('T', (), {'text': staticmethod(lambda *a, **k: np.zeros((20, 40, 4), np.uint8)), 'comp': staticmethod(fake_comp), 'ease_out': staticmethod(tr.ease_out), 'rgb': staticmethod(tr.rgb)})
        with mock.patch.object(sb, '_tr', return_value=fake):
            s = Stand_in(); s.check = lambda *a, **k: None; s.dock(np.zeros((H, W, 3), np.float32), 9.0, self.ITEMS, 600, glass=False)
        self.assertEqual([tuple(t[60, 10]) for t in captured], [(255, 0, 0, 255), (0, 255, 0, 255), (51, 51, 51, 255)])
        self.assertEqual(tuple(captured[0][0, 0]), (0, 0, 0, 0))                    # rounded corner


if __name__ == '__main__':
    unittest.main()
