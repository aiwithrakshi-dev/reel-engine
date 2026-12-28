"""Tests for the pure helpers of engine/template_render.py: rgb, font (the cached font loader), text (the text layers), ease_out, vgrad, fix_words (the ASR clean-up), grade (the colour
grade), synth (the synthesised SFX), comp (compositing a layer onto the canvas), rounded_card, Source (the A-roll reader, on a
200-frame test video that the tests write themselves), the Reel lookups head_at / scene_at / state / chunk_at, the safe-zone check,
the A-roll shift and punch-in (shifted), the transition blends and when frame() runs them, Reel.img (picture files and library
references) and Reel.__init__ (all on a stand-in object or with Source replaced), what render_range and full hand to ffmpeg and to
the two half renders, what _sample decodes and caches, what build_audio does with its scratch file and where it puts each sound of the SFX bed (these
with ffmpeg, soundfile and pyloudnorm replaced by fakes), and the /temp-7 helpers _lavender, _t7_word and flash.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need numpy, OpenCV and Pillow, but no fonts, no video and no ffmpeg: font() is run with Pillow's font loader replaced and text() with font()
replaced by Pillow's built-in font (sized, so Pillow 10.1 or newer: older ones skip those tests); most drawing methods of the Reel class
need a job, so they are not run here, but _lavender, _t7_word and flash are, on a stand-in with text() and comp() replaced by recorders. Nothing is written to disk except, in temporary folders, the one small glossary
JSON, the build_audio scratch file and the tiny test videos (MJPEG in an .avi, which OpenCV can write everywhere; the Source tests
are skipped where it cannot).
"""
import io, json, os, re, subprocess, sys, tempfile, types, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import cv2
import numpy as np
from PIL import ImageFont
import template_render as tr

W, H = tr.W, tr.H


def canvas(value=0.0):
    return np.full((H, W, 3), value, np.float32)


def layer(w, h, rgba):
    a = np.zeros((h, w, 4), np.uint8); a[:] = rgba
    return a


class Rgb(unittest.TestCase):
    def test_hex_with_or_without_the_hash_gives_a_tuple_of_ints(self):
        self.assertEqual(tr.rgb('#FF8000'), (255, 128, 0))
        self.assertEqual(tr.rgb('00ff7f'), (0, 255, 127))
        self.assertTrue(all(type(v) is int for v in tr.rgb('#102030')))

    def test_text_that_is_not_hex_is_an_error(self):
        with self.assertRaises(ValueError): tr.rgb('#GG0000')


class EaseOut(unittest.TestCase):
    def test_it_runs_from_0_to_1_and_is_clamped_outside(self):
        self.assertEqual((tr.ease_out(0), tr.ease_out(1)), (0, 1))
        self.assertEqual((tr.ease_out(-3), tr.ease_out(7)), (0, 1))

    def test_it_is_a_cubic_that_starts_fast(self):
        self.assertAlmostEqual(tr.ease_out(0.5), 0.875)
        self.assertAlmostEqual(tr.ease_out(0.1), 1 - 0.9 ** 3)
        xs = np.linspace(0, 1, 50)
        ys = [tr.ease_out(x) for x in xs]
        self.assertTrue(all(b > a for a, b in zip(ys, ys[1:])))


class Vgrad(unittest.TestCase):
    def test_shape_is_h_by_w_by_3_and_the_default_is_the_full_frame(self):
        self.assertEqual(tr.vgrad('#000000', '#FFFFFF', 5, 3).shape, (5, 3, 3))
        self.assertEqual(tr.vgrad('#000000', '#FFFFFF').shape, (H, W, 3))

    def test_it_runs_from_the_first_colour_at_the_top_to_the_second_at_the_bottom(self):
        g = tr.vgrad('#102030', '#F0E0D0', 5, 2)
        self.assertEqual(tuple(g[0, 0]), (16, 32, 48))
        self.assertEqual(tuple(g[-1, 1]), (240, 224, 208))
        np.testing.assert_allclose(g[2, 0], (128, 128, 128))           # halfway down
        self.assertTrue((g[:, 0] == g[:, 1]).all())                    # the same across a row


class FixWords(unittest.TestCase):
    def test_no_words_gives_no_words(self):
        self.assertEqual(tr.fix_words([]), [])

    def test_words_without_a_glossary_come_back_as_tuples(self):
        self.assertEqual(tr.fix_words([['Hi', 0.0, 0.4], ['there', 0.5, 1.0]]), [('Hi', 0.0, 0.4), ('there', 0.5, 1.0)])

    def test_a_hyphen_split_token_is_joined_to_the_one_before_it_and_spans_both(self):
        self.assertEqual(tr.fix_words([('Anti', 1.0, 1.5), ('-Gravity.', 1.6, 2.2)]), [('Anti-Gravity.', 1.0, 2.2)])

    def test_a_hyphen_piece_of_two_characters_is_joined_too(self):
        self.assertEqual(tr.fix_words([('a', 0, 1), ('-b', 1, 2)]), [('a-b', 0, 2)])

    def test_several_hyphen_pieces_chain(self):
        self.assertEqual(tr.fix_words([('well', 0, 1), ('-known', 1, 2), ('-fact', 2, 3)]), [('well-known-fact', 0, 3)])

    def test_a_lone_hyphen_or_a_hyphen_at_the_start_is_not_joined(self):
        self.assertEqual(tr.fix_words([('a', 0, 1), ('-', 1, 2), ('b', 2, 3)]), [('a', 0, 1), ('-', 1, 2), ('b', 2, 3)])
        self.assertEqual(tr.fix_words([('-x', 0, 1)]), [('-x', 0, 1)])

    def test_a_glossary_respells_a_word_whatever_its_case_and_keeps_the_punctuation(self):
        out = tr.fix_words([('juni,', 0, 1), ('(JUNI)', 1, 2), ('Juni.', 2, 3)], {'Juni': 'Junie'})
        self.assertEqual(out, [('Junie,', 0, 1), ('(Junie)', 1, 2), ('Junie.', 2, 3)])

    def test_words_not_in_the_glossary_and_their_times_are_left_alone(self):
        self.assertEqual(tr.fix_words([('Hello', 0.25, 0.75)], {'Juni': 'Junie'}), [('Hello', 0.25, 0.75)])

    def test_only_the_whole_word_matches_not_a_part_of_it(self):
        self.assertEqual(tr.fix_words([('Junior', 0, 1)], {'Juni': 'Junie'}), [('Junior', 0, 1)])

    def test_the_hyphens_are_joined_before_the_glossary_is_applied(self):
        out = tr.fix_words([('Anti', 0, 1), ('-Gravity.', 1, 2)], {'Anti-Gravity': 'Antigravity'})
        self.assertEqual(out, [('Antigravity.', 0, 2)])

    def test_spaces_in_a_glossary_key_are_ignored_so_it_matches_the_unspaced_word(self):
        self.assertEqual(tr.fix_words([('OpenAI', 0, 1)], {'Open AI': 'OpenAI!'}), [('OpenAI!', 0, 1)])

    def test_a_word_made_only_of_punctuation_is_unchanged(self):
        self.assertEqual(tr.fix_words([('...', 0, 1)], {'x': 'y'}), [('...', 0, 1)])

    def test_the_glossary_may_be_the_path_of_a_json_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'glossary.json')
            with open(p, 'w', encoding='utf-8') as fh: json.dump({'Juni': 'Junie'}, fh)
            self.assertEqual(tr.fix_words([('Juni', 0, 1)], p), [('Junie', 0, 1)])

    def test_an_empty_glossary_changes_nothing(self):
        self.assertEqual(tr.fix_words([('Juni', 0, 1)], {}), [('Juni', 0, 1)])


class Grade(unittest.TestCase):
    img = np.full((4, 4, 3), (100.0, 150.0, 200.0), np.float32)

    def px(self, g, img=None):
        return tuple(float(v) for v in tr.grade(self.img if img is None else img, g)[0, 0])

    def test_an_empty_grade_leaves_the_picture_alone(self):
        self.assertEqual(self.px({}), (100.0, 150.0, 200.0))
        self.assertEqual(self.px({'vignette': 0}), (100.0, 150.0, 200.0))

    def test_gain_multiplies_and_lift_adds_each_channel(self):
        np.testing.assert_allclose(self.px({'gain': (1.1, 1.0, 0.5)}), (110, 150, 100), rtol=1e-5)
        self.assertEqual(self.px({'lift': (10, -20, 0)}), (110.0, 130.0, 200.0))

    def test_gain_is_applied_before_lift(self):
        self.assertEqual(self.px({'gain': (2, 2, 2), 'lift': (10, 10, 10)}), (210.0, 255.0, 255.0))     # 100 * 2 + 10, not (100 + 10) * 2

    def test_saturation_scales_the_distance_from_the_pixels_own_mean(self):
        self.assertEqual(self.px({'sat': 0}), (150.0, 150.0, 150.0))
        self.assertEqual(self.px({'sat': 2}), (50.0, 150.0, 250.0))
        self.assertEqual(self.px({'sat': 3}), (0.0, 150.0, 255.0))             # -50 and 350 are clipped to 0..255

    def test_contrast_works_about_128(self):
        self.assertEqual(self.px({'contrast': 2}), (72.0, 172.0, 255.0))
        self.assertEqual(self.px({'contrast': 0}), (128.0, 128.0, 128.0))

    def test_the_result_is_clipped_to_0_255(self):
        self.assertEqual(self.px({'lift': (-300, 0, 300)}), (0.0, 150.0, 255.0))

    def test_gain_comes_before_contrast_and_saturation_before_contrast(self):
        flat = np.full((2, 2, 3), 100.0, np.float32)
        self.assertEqual(self.px({'gain': (1.5, 1.5, 1.5), 'contrast': 2}, flat), (172.0, 172.0, 172.0))     # (150 - 128) * 2 + 128
        self.assertEqual(self.px({'sat': 0, 'contrast': 2}), (172.0, 172.0, 172.0))                           # grey 150 first

    def test_the_vignette_leaves_the_middle_and_darkens_the_corners_by_its_strength(self):
        frame = np.full((H, W, 3), 200.0, np.float32)
        out = tr.grade(frame, {'vignette': 0.5})
        self.assertEqual(float(out[900, 540, 0]), 200.0)                       # the centre of the oval is (540, 900)
        self.assertEqual(float(out[900, 540 + 200, 0]), 200.0)                 # still inside the clear core (r <= 0.35)
        self.assertAlmostEqual(float(out[0, 0, 0]), 200 * 0.7137, delta=0.5)   # top-left corner: 1 - 0.5 * (r - 0.35) ** 1.6
        self.assertLess(float(out[H - 1, W - 1, 0]), float(out[0, 0, 0]))      # the bottom is further from the oval's centre
        self.assertTrue((out[..., 0] == out[..., 2]).all())                    # the same on every channel

    def test_a_stronger_vignette_darkens_more(self):
        frame = np.full((H, W, 3), 200.0, np.float32)
        self.assertLess(float(tr.grade(frame, {'vignette': 0.9})[0, 0, 0]), float(tr.grade(frame, {'vignette': 0.3})[0, 0, 0]))

    def test_the_input_picture_is_not_changed(self):
        before = self.img.copy(); tr.grade(self.img, {'gain': (2, 2, 2), 'sat': 0, 'contrast': 3})
        self.assertTrue(np.array_equal(self.img, before))


class Synth(unittest.TestCase):
    LENGTHS = {'impact': 0.9, 'whoosh': 0.45, 'pop': 0.09, 'tick': 0.03, 'swell': 0.7}

    def test_each_kind_has_its_length_float32_mono_and_a_peak_of_1(self):
        for kind, secs in self.LENGTHS.items():
            y = tr.synth(kind)
            self.assertEqual((y.dtype, y.ndim, len(y)), (np.float32, 1, int(48000 * secs)), kind)
            self.assertAlmostEqual(float(np.abs(y).max()), 1.0, places=5, msg=kind)

    def test_the_sample_rate_sets_the_number_of_samples(self):
        self.assertEqual(len(tr.synth('pop', 24000)), int(24000 * 0.09))

    def test_a_kind_always_sounds_the_same(self):
        for kind in self.LENGTHS: self.assertTrue(np.array_equal(tr.synth(kind), tr.synth(kind)), kind)

    def test_an_unknown_kind_is_a_keyerror(self):
        with self.assertRaises(KeyError): tr.synth('boing')

    def peak_hz(self, y, sr=48000):
        return np.fft.rfftfreq(len(y), 1 / sr)[np.abs(np.fft.rfft(y)).argmax()]

    def test_impact_is_a_low_thump_and_tick_a_high_click(self):
        self.assertLess(self.peak_hz(tr.synth('impact')), 100)
        self.assertAlmostEqual(self.peak_hz(tr.synth('tick')), 2200, delta=150)

    def test_pop_chirps_down_from_about_900_hz(self):
        self.assertTrue(500 < self.peak_hz(tr.synth('pop')) < 1000)

    def rms(self, y): return float(np.sqrt((y.astype(np.float64) ** 2).mean()))

    def test_impact_dies_away_to_almost_nothing_and_pop_is_gone_by_the_end(self):
        i = [self.rms(p) for p in np.array_split(tr.synth('impact'), 3)]
        self.assertLess(i[2], 0.1 * i[0])
        p = [self.rms(q) for q in np.array_split(tr.synth('pop'), 3)]
        self.assertLess(p[2], 0.1 * p[0])

    def test_whoosh_is_quiet_at_both_ends_and_has_no_offset_and_swell_starts_from_silence(self):
        y = tr.synth('whoosh'); n = len(y)
        self.assertLess(self.rms(y[:n // 50]), 0.05 * self.rms(y[2 * n // 5:3 * n // 5]))
        self.assertLess(self.rms(y[-n // 50:]), 0.05 * self.rms(y[2 * n // 5:3 * n // 5]))
        self.assertLess(abs(float(y.mean())), 0.02)
        z = tr.synth('swell'); m = len(z)
        self.assertLess(self.rms(z[:m // 20]), 0.05 * self.rms(z[-m // 10:]))

    def test_impact_and_pop_die_away_whoosh_swells_in_the_middle_and_swell_builds_up(self):
        thirds = lambda y: [self.rms(p) for p in np.array_split(y, 3)]
        i, p, w, s = (thirds(tr.synth(k)) for k in ('impact', 'pop', 'whoosh', 'swell'))
        self.assertTrue(i[0] > i[1] > i[2])
        self.assertTrue(p[0] > p[1] > p[2])
        self.assertTrue(w[1] > w[0] and w[1] > w[2])
        self.assertTrue(s[0] < s[1] < s[2])


class Comp(unittest.TestCase):
    RED = (255, 0, 0, 255)

    def test_an_opaque_layer_is_drawn_centred_on_the_point_and_its_box_returned(self):
        c = canvas(); box = tr.comp(c, layer(10, 10, self.RED), 540, 960)
        self.assertEqual(tuple(int(v) for v in box), (535, 955, 544, 964))
        self.assertEqual(tuple(c[960, 540]), (255, 0, 0))
        self.assertEqual(tuple(c[954, 540]), (0, 0, 0)); self.assertEqual(tuple(c[965, 540]), (0, 0, 0))
        self.assertEqual(float(c[:, :, 0].sum()), 100 * 255)

    def test_the_box_trims_the_transparent_padding(self):
        lay = layer(20, 20, (0, 0, 0, 0)); lay[5:15, 4:12] = self.RED
        c = canvas(); box = tr.comp(c, lay, 100, 100)                          # the layer spans x 90-109, y 90-109
        self.assertEqual(tuple(int(v) for v in box), (94, 95, 101, 104))

    def test_only_pixels_with_an_alpha_above_40_count_for_the_box(self):
        lay = layer(10, 10, (0, 0, 0, 0)); lay[2:4, 2:4] = (255, 0, 0, 40); lay[6:8, 6:8] = (255, 0, 0, 41)
        box = tr.comp(canvas(), lay, 100, 100)
        self.assertEqual(tuple(int(v) for v in box), (101, 101, 102, 102))     # (6, 6) and (7, 7) of the layer, at x0 = y0 = 95
        self.assertIsNone(tr.comp(canvas(), layer(10, 10, (255, 0, 0, 40)), 100, 100))

    def test_alpha_mixes_the_layer_with_what_is_under_it(self):
        c = canvas(100.0); tr.comp(c, layer(10, 10, self.RED), 540, 960, alpha=0.5)
        np.testing.assert_allclose(c[960, 540], (177.5, 50, 50))
        c = canvas(100.0); tr.comp(c, layer(10, 10, (255, 0, 0, 128)), 540, 960)
        np.testing.assert_allclose(c[960, 540], (100 * (1 - 128 / 255) + 255 * 128 / 255, 100 * (1 - 128 / 255), 100 * (1 - 128 / 255)), rtol=1e-5)

    def test_an_alpha_of_0_003_or_less_or_a_scale_of_0_01_or_less_draws_nothing(self):
        for kw in ({'alpha': 0.003}, {'alpha': 0}, {'scale': 0.01}, {'scale': 0}):
            c = canvas(); self.assertIsNone(tr.comp(c, layer(10, 10, self.RED), 540, 960, **kw), kw); self.assertEqual(c.sum(), 0)
        c = canvas(); self.assertIsNotNone(tr.comp(c, layer(10, 10, self.RED), 540, 960, alpha=0.004))

    def test_the_anchor_says_which_point_of_the_layer_sits_on_the_position(self):
        got = {a: tr.comp(canvas(), layer(20, 10, self.RED), 100, 200, anchor=a) for a in ('c', 'l', 'bl', 'b')}
        as_ints = {a: tuple(int(v) for v in box) for a, box in got.items()}
        self.assertEqual(as_ints['c'], (90, 195, 109, 204))      # centred
        self.assertEqual(as_ints['l'], (100, 195, 119, 204))     # left edge on x, centred on y
        self.assertEqual(as_ints['bl'], (100, 190, 119, 199))    # left edge on x, bottom on y
        self.assertEqual(as_ints['b'], (90, 190, 109, 199))      # centred on x, bottom on y

    def test_a_scale_just_over_0_01_still_draws_a_pixel(self):
        box = tr.comp(canvas(), layer(100, 100, self.RED), 540, 960, scale=0.015)       # 100 px * 0.015 = 1 px
        self.assertIsNotNone(box)
        self.assertEqual((int(box[2] - box[0]), int(box[3] - box[1])), (0, 0))

    def test_an_unknown_anchor_is_a_keyerror(self):
        with self.assertRaises(KeyError): tr.comp(canvas(), layer(4, 4, self.RED), 50, 50, anchor='tl')

    def test_scale_resizes_about_the_anchor_and_rot_turns_the_layer(self):
        box = tr.comp(canvas(), layer(10, 10, self.RED), 540, 960, scale=3)
        self.assertEqual((box[2] - box[0] + 1, box[3] - box[1] + 1), (30, 30))
        box = tr.comp(canvas(), layer(40, 10, self.RED), 540, 960, rot=90)     # 40 wide x 10 tall turns into 10 wide x 40 tall
        wh = (int(box[2] - box[0]) + 1, int(box[3] - box[1]) + 1)
        self.assertTrue(abs(wh[0] - 10) <= 2 and abs(wh[1] - 40) <= 2, wh)

    def test_rot_turns_the_layer_anticlockwise_like_pillow(self):
        lay = layer(20, 20, (0, 0, 0, 0)); lay[:4, :4] = self.RED                    # a 4 px mark in the top-left corner
        box = tr.comp(canvas(), lay, 540, 960, rot=90)                                # it ends up in the bottom-left
        self.assertEqual(tuple(int(v) for v in box), (530, 966, 533, 969))

    def test_blur_spreads_the_layer_past_its_edges(self):
        padded = np.pad(layer(20, 20, self.RED), ((20, 20), (20, 20), (0, 0)))          # the 20 px square with 20 px of clear room round it
        sharp = tr.comp(canvas(), padded, 540, 960)
        soft = tr.comp(canvas(), padded, 540, 960, blur=4)
        self.assertEqual(tuple(int(v) for v in sharp), (530, 950, 549, 969))
        self.assertLess(int(soft[0]), 530); self.assertGreater(int(soft[2]), 549)
        self.assertLess(int(soft[1]), 950); self.assertGreater(int(soft[3]), 969)

    def test_the_top_left_corner_is_rounded_to_the_nearest_pixel(self):
        box = tr.comp(canvas(), layer(10, 10, self.RED), 100.6, 200.6)        # 95.6 and 195.6 round up to 96 and 196, they are not cut down
        self.assertEqual(tuple(int(v) for v in box), (96, 196, 105, 205))

    def test_a_layer_hanging_over_the_edge_is_clipped_and_the_box_is_the_visible_part(self):
        c = canvas(); box = tr.comp(c, layer(20, 20, self.RED), 0, 0)         # x -10..9, y -10..9
        self.assertEqual(tuple(int(v) for v in box), (0, 0, 9, 9))
        box = tr.comp(c, layer(20, 20, self.RED), W, H)                       # x 1070..1089, y 1910..1929
        self.assertEqual(tuple(int(v) for v in box), (W - 10, H - 10, W - 1, H - 1))

    def test_a_layer_wholly_off_the_canvas_draws_nothing(self):
        c = canvas()
        self.assertIsNone(tr.comp(c, layer(20, 20, self.RED), -50, 100))
        self.assertIsNone(tr.comp(c, layer(20, 20, self.RED), 100, H + 50))
        self.assertEqual(c.sum(), 0)


class RoundedCard(unittest.TestCase):
    def solid(self, w=100, h=60, colour=(10, 200, 30)):
        return np.full((h, w, 3), colour, np.uint8)

    def test_the_array_is_the_card_plus_40_px_of_padding_on_every_side(self):
        c = tr.rounded_card(self.solid(), 100, 60)
        self.assertEqual((c.shape, c.dtype), ((60 + 80, 100 + 80, 4), np.uint8))

    def test_the_picture_fills_the_card_and_the_corners_are_cut(self):
        c = tr.rounded_card(self.solid(), 100, 60, r=20, shadow=False)
        self.assertEqual(tuple(c[40 + 30, 40 + 50]), (10, 200, 30, 255))     # the middle
        self.assertEqual(c[40, 40, 3], 0)                                    # the very corner of the card is rounded away
        self.assertEqual(c[40 + 30, 40, 3], 255)                             # the middle of the left edge is not
        self.assertEqual(c[:40].max(), 0)                                    # no shadow: the padding stays empty
        self.assertEqual(c[:, :40].max(), 0)

    def test_the_picture_is_cover_fitted_and_centre_cropped_not_stretched(self):
        img = np.zeros((100, 200, 3), np.uint8); img[:] = (255, 0, 0); img[:, 80:120] = (0, 0, 255)    # a blue stripe, 40 of 200 px wide
        c = tr.rounded_card(img, 50, 50, r=4, shadow=False)                   # 200 x 100 covers 50 x 50 at scale 0.5, then 50 px are cropped
        self.assertEqual(tuple(c[40 + 25, 40 + 17][:3]), (0, 0, 255))        # a stretched picture would still be red here (stripe at 20-29)
        self.assertEqual(tuple(c[40 + 25, 40 + 5][:3]), (255, 0, 0))
        self.assertEqual(tuple(c[40 + 25, 40 + 45][:3]), (255, 0, 0))

    def test_a_border_is_drawn_outside_the_picture_in_its_colour(self):
        c = tr.rounded_card(self.solid(), 100, 60, r=10, border=6, border_col='#FF0000', shadow=False)
        red = (255, 0, 0, 255)
        self.assertEqual(tuple(c[40 + 30, 40 - 3]), red)                     # 3 px outside the left edge
        self.assertEqual(tuple(c[40 + 30, 40 + 100 + 3]), red)               # the right
        self.assertEqual(tuple(c[40 - 3, 40 + 50]), red)                     # the top
        self.assertEqual(tuple(c[40 + 60 + 3, 40 + 50]), red)                # and the bottom
        self.assertEqual(tuple(c[40 + 30, 40 + 3][:3]), (10, 200, 30))       # the picture sits on top of it
        self.assertEqual(c[40 + 30, 40 - 8, 3], 0)                           # nothing beyond the 6 px
        self.assertEqual(c[37, 37, 3], 0)                                    # the border's own corner is rounded with radius r + border

    def test_a_shadow_falls_below_and_to_the_right_and_can_be_turned_off(self):
        c = tr.rounded_card(self.solid(), 100, 60); plain = tr.rounded_card(self.solid(), 100, 60, shadow=False)
        self.assertEqual(int(plain[40 + 60 + 8, 40 + 50, 3]), 0)
        self.assertEqual(tuple(c[40 + 60 + 8, 40 + 50][:3]), (0, 0, 0))                    # black
        self.assertAlmostEqual(int(c[40 + 60 + 8, 40 + 50, 3]), 79, delta=6)               # 8 px below the bottom edge: the heaviest side
        self.assertAlmostEqual(int(c[40 + 30, 40 + 100 + 6, 3]), 39, delta=6)              # 6 px to the right
        self.assertAlmostEqual(int(c[40 + 30, 40 - 6, 3]), 19, delta=6)                    # 6 px to the left
        self.assertAlmostEqual(int(c[40 - 6, 40 + 50, 3]), 14, delta=6)                    # 6 px above
        self.assertGreater(int(c[40 + 60 + 8, 40 + 50, 3]), int(c[40 + 60 + 25, 40 + 50, 3]))   # fading with distance
        self.assertEqual(tuple(c[40 + 30, 40 + 50]), (10, 200, 30, 255))                  # the card itself is untouched


class SourceReader(unittest.TestCase):
    """Source: the A-roll read forward frame by frame. The test video has 200 frames at 30 fps in 32 x 32 px, grey in ten blocks of 20
    frames, block b being 10 + 20 * b, so a frame number can be read back from its grey level, with room for MJPEG's rounding."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.tmp.cleanup)
        cls.path = os.path.join(cls.tmp.name, 'grey.avi')
        vw = cv2.VideoWriter(cls.path, cv2.VideoWriter_fourcc(*'MJPG'), 30, (32, 32))
        if not vw.isOpened(): raise unittest.SkipTest('this OpenCV cannot write an MJPEG .avi')
        for i in range(200): vw.write(np.full((32, 32, 3), 10 + 20 * (i // 20), np.uint8))
        vw.release()

    def grey(self, src, t):
        return float(src.at(t)[16, 16, 0])

    def assertBlock(self, src, t, block):
        self.assertAlmostEqual(self.grey(src, t), 10 + 20 * block, delta=6, msg=f't={t}')

    def test_it_reports_the_frame_count_and_the_frame_rate_it_was_given(self):
        src = tr.Source(self.path, fps=30)
        self.assertEqual((src.n, src.fps), (200, 30))
        self.assertEqual(tr.Source(self.path).fps, 30)                       # 30 is the default

    def test_a_frame_is_float32_rgb_of_the_video_size(self):
        fr = tr.Source(self.path).at(0)
        self.assertEqual((fr.shape, fr.dtype), ((32, 32, 3), np.float32))

    def test_the_time_is_turned_into_a_frame_with_the_given_fps(self):
        src = tr.Source(self.path, fps=30)
        self.assertBlock(src, 19 / 30, 0); self.assertBlock(src, 20 / 30, 1)   # frame 19 is the last of block 0, frame 20 the first of block 1
        half = tr.Source(self.path, fps=15)
        self.assertBlock(half, 20 / 15, 1)                                     # the same frame 20, asked for at 15 fps

    def test_a_time_before_the_start_or_after_the_end_gives_the_first_or_the_last_frame(self):
        src = tr.Source(self.path)
        self.assertBlock(src, -5, 0); self.assertBlock(src, 500, 9)

    def test_it_can_go_forward_by_a_few_frames_or_a_long_jump_and_back_again(self):
        src = tr.Source(self.path)
        self.assertBlock(src, 0, 0); self.assertBlock(src, 25 / 30, 1)         # on by 25 frames: read through
        self.assertBlock(src, 190 / 30, 9)                                     # on by 165 frames (more than 90): a seek
        self.assertBlock(src, 30 / 30, 1)                                      # back: a seek
        self.assertBlock(src, 30 / 30, 1)                                      # the same frame again

    def test_the_channels_come_back_in_rgb_order(self):
        path = os.path.join(self.tmp.name, 'red.avi')
        vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), 30, (32, 32))
        for _ in range(5): vw.write(np.full((32, 32, 3), (0, 0, 220), np.uint8))          # OpenCV writes BGR: this is red
        vw.release()
        r, g, b = tr.Source(path).at(0)[16, 16]
        self.assertGreater(r, 180); self.assertLess(g, 60); self.assertLess(b, 60)

    def test_the_same_time_twice_gives_the_same_picture(self):
        src = tr.Source(self.path)
        np.testing.assert_array_equal(src.at(2.0), src.at(2.0))


class ReelLookups(unittest.TestCase):
    """head_at, scene_at and state only read the job's lists, so they run on a stand-in that has just those attributes: no fonts, no
    video, no Reel to build."""
    def stand_in(self, n=1, heads=(), scenes=(), **job):
        s = types.SimpleNamespace(n=n, heads=list(heads), scenes=list(scenes), job=job)
        s.scene_at = lambda t: tr.Reel.scene_at(s, t)
        return s

    def test_head_at_is_the_last_headline_that_has_started(self):
        s = self.stand_in(heads=[{'label_t': 1.0, 'big': 'A'}, {'label_t': 3.0, 'big': 'B'}])
        self.assertIsNone(tr.Reel.head_at(s, 0.99))
        self.assertEqual(tr.Reel.head_at(s, 1.0), (0, s.heads[0]))
        self.assertEqual(tr.Reel.head_at(s, 2.99), (0, s.heads[0]))
        self.assertEqual(tr.Reel.head_at(s, 3.0), (1, s.heads[1]))
        self.assertEqual(tr.Reel.head_at(s, 99.0), (1, s.heads[1]))      # no 'until': it never ends

    def test_a_headline_with_until_ends_there_and_leaves_nothing_behind(self):
        s = self.stand_in(heads=[{'label_t': 1.0, 'until': 2.0}])
        self.assertEqual(tr.Reel.head_at(s, 1.99), (0, s.heads[0]))
        self.assertIsNone(tr.Reel.head_at(s, 2.0))

    def test_scene_at_includes_t0_and_excludes_t1(self):
        s = self.stand_in(scenes=[{'t0': 2.0, 't1': 4.0}, {'t0': 4.0, 't1': 5.0}])
        self.assertIsNone(tr.Reel.scene_at(s, 1.99))
        self.assertEqual(tr.Reel.scene_at(s, 2.0), (0, s.scenes[0]))
        self.assertEqual(tr.Reel.scene_at(s, 4.0), (1, s.scenes[1]))
        self.assertIsNone(tr.Reel.scene_at(s, 5.0))

    def test_state_is_talk_outside_scenes_and_scene_i_inside_scene_i(self):
        s = self.stand_in(scenes=[{'t0': 2.0, 't1': 4.0}, {'t0': 6.0, 't1': 7.0}])
        self.assertEqual(tr.Reel.state(s, 1.0), ('talk', 0))
        self.assertEqual(tr.Reel.state(s, 3.0), ('scene', 0))
        self.assertEqual(tr.Reel.state(s, 6.5), ('scene', 1))

    def test_a_flash_lasts_half_a_second_and_only_in_template_7(self):
        for n, want in ((7, ('flash', 3.0)), (6, ('talk', 0)), (8, ('talk', 0))):
            s = self.stand_in(n=n, flash=[3.0])
            self.assertEqual(tr.Reel.state(s, 3.49), want, n)
            self.assertEqual(tr.Reel.state(s, 3.5), ('talk', 0), n)

    def test_a_flash_wins_over_a_scene_that_is_on_at_the_same_time(self):
        s = self.stand_in(n=7, flash=[3.0], scenes=[{'t0': 2.0, 't1': 4.0}])
        self.assertEqual(tr.Reel.state(s, 3.2), ('flash', 3.0))
        self.assertEqual(tr.Reel.state(s, 3.6), ('scene', 0))

    def test_the_abstract_hook_page_is_template_2_before_hook_until(self):
        for n, want in ((2, ('abstract', 0)), (1, ('talk', 0))):
            s = self.stand_in(n=n, hook_until=1.5)
            self.assertEqual(tr.Reel.state(s, 1.49), want, n)
            self.assertEqual(tr.Reel.state(s, 1.5), ('talk', 0), n)


class ReelCheck(unittest.TestCase):
    """Reel.check on a stand-in whose face zone only records the calls it gets, so the safe-zone rule and the hand-over to the face check
    are tested apart. One test at the end uses a real FaceZone."""
    class Zone:
        def __init__(self): self.calls = []
        def check(self, box, what, t): self.calls.append((box, what, t))

    def stand_in(self, n=3):
        return types.SimpleNamespace(n=n, face=self.Zone())

    def test_a_box_inside_the_safe_zone_passes_and_is_handed_to_the_face_check(self):
        s = self.stand_in(); box = (100, 300, 400, 400)
        self.assertIsNone(tr.Reel.check(s, box, 'headline', 1.5))
        self.assertEqual(s.face.calls, [(box, 'temp-3 headline', 1.5)])

    def test_a_box_that_is_none_is_ignored_and_never_reaches_the_face_check(self):
        s = self.stand_in()
        self.assertIsNone(tr.Reel.check(s, None, 'headline', 1.5))
        self.assertEqual(s.face.calls, [])

    def test_a_box_may_overhang_the_safe_zone_by_2_px_but_not_by_more(self):
        x0, y0, x1, y1 = tr.SAFE
        edges = {'left': ((x0 - 2, 300, x0 + 50, 400), (x0 - 2.5, 300, x0 + 50, 400)),
                 'right': ((x1 - 50, 300, x1 + 2, 400), (x1 - 50, 300, x1 + 2.5, 400)),
                 'top': ((100, y0 - 2, 200, y0 + 30), (100, y0 - 2.5, 200, y0 + 30)),
                 'bottom': ((100, y1 - 30, 200, y1 + 2), (100, y1 - 30, 200, y1 + 2.5))}
        for name, (inside, outside) in edges.items():
            with self.subTest(edge=name):
                s = self.stand_in(); tr.Reel.check(s, inside, 'label', 0.0)
                self.assertEqual(len(s.face.calls), 1)
                with self.assertRaises(ValueError): tr.Reel.check(s, outside, 'label', 0.0)
                self.assertEqual(len(s.face.calls), 1)        # the safe-zone error comes first: the face check is not reached

    def test_the_error_names_the_template_the_box_and_the_time(self):
        s = self.stand_in(n=12)
        with self.assertRaises(ValueError) as cm: tr.Reel.check(s, (60, 300, 200, 400), 'headline', 1.234)
        self.assertEqual(str(cm.exception), 'temp-12: headline (60, 300, 200, 400) leaves the safe zone at 1.23s')

    def test_face_decides_which_zone_is_checked_if_any(self):
        box = (100, 300, 400, 400); other = self.Zone()
        s = self.stand_in(); tr.Reel.check(s, box, 'pill', 2.0, face=other)
        self.assertEqual(other.calls, [(box, 'temp-3 pill', 2.0)]); self.assertEqual(s.face.calls, [])
        s = self.stand_in(); tr.Reel.check(s, box, 'pill', 2.0, face=False)
        self.assertEqual(s.face.calls, [])
        s = self.stand_in(); tr.Reel.check(s, box, 'pill', 2.0, face=True)
        self.assertEqual(s.face.calls, [(box, 'temp-3 pill', 2.0)])

    def test_a_box_on_a_real_face_zone_is_refused_unless_face_is_false(self):
        s = types.SimpleNamespace(n=3, face=tr.FaceZone.from_head(505, 1100, 330, 750))
        on_face, beside = (400, 600, 700, 700), (65, 600, 250, 700)
        with self.assertRaises(ValueError) as cm: tr.Reel.check(s, on_face, 'caption', 2.0)
        self.assertIn('temp-3 caption', str(cm.exception)); self.assertIn('sits on the face zone', str(cm.exception))
        self.assertIsNone(tr.Reel.check(s, on_face, 'caption', 2.0, face=False))
        self.assertIsNone(tr.Reel.check(s, beside, 'caption', 2.0))


class ReelChunkAt(unittest.TestCase):
    """Reel.chunk_at on a stand-in that has only `words`. captions.chunk_words builds the chunks: four words 0.2 s each, one after the
    other, which max_words=2 turns into 'one two' (0.0 to 0.4 s) and 'three four' (0.4 to 0.8 s)."""
    WORDS = [('one', 0.0, 0.2), ('two', 0.2, 0.4), ('three', 0.4, 0.6), ('four', 0.6, 0.8)]

    def stand_in(self, words=None):
        return types.SimpleNamespace(words=list(self.WORDS if words is None else words))

    def test_the_chunk_on_screen_is_found_by_time_with_start_in_and_end_out(self):
        s = self.stand_in()
        self.assertEqual(tr.Reel.chunk_at(s, 0.1, 2, 30)['text'], 'one two')
        self.assertEqual(tr.Reel.chunk_at(s, 0.399, 2, 30)['text'], 'one two')
        self.assertEqual(tr.Reel.chunk_at(s, 0.4, 2, 30)['text'], 'three four')
        self.assertEqual(tr.Reel.chunk_at(s, 0.0, 2, 30)['text'], 'one two')

    def test_before_the_first_word_after_the_last_and_with_no_words_it_is_none(self):
        s = self.stand_in()
        self.assertIsNone(tr.Reel.chunk_at(s, -0.1, 2, 30))
        self.assertIsNone(tr.Reel.chunk_at(s, 0.8, 2, 30))
        self.assertIsNone(tr.Reel.chunk_at(self.stand_in(words=[]), 0.1, 2, 30))

    def test_the_chunks_are_built_once_from_the_first_call_and_later_limits_are_ignored(self):
        s = self.stand_in()
        self.assertFalse(hasattr(s, '_chunks'))
        tr.Reel.chunk_at(s, 0.1, 2, 30)
        chunks = s._chunks
        self.assertEqual([c['text'] for c in chunks], ['one two', 'three four'])
        self.assertEqual(tr.Reel.chunk_at(s, 0.1, 4, 99)['text'], 'one two')      # fresh chunks with max_words=4 would give one chunk of four
        self.assertIs(s._chunks, chunks)

    def test_max_words_and_max_chars_of_the_first_call_shape_the_chunks(self):
        by_words = self.stand_in(); tr.Reel.chunk_at(by_words, 0.1, 4, 99)
        self.assertEqual([c['text'] for c in by_words._chunks], ['one two three four'])
        by_chars = self.stand_in(); tr.Reel.chunk_at(by_chars, 0.1, 4, 8)         # 'one two' is 7 characters, 'one two three' is 13
        self.assertEqual([c['text'] for c in by_chars._chunks], ['one two', 'three', 'four'])


class ReelTransition(unittest.TestCase):
    """Reel.transition blends two full-size frames (1080 x 1920, float 0..255). It needs nothing from the Reel except the cache that 'leak'
    keeps on self, so a bare stand-in is passed. Most checks use flat frames (every pixel one value), where the answer is easy to know;
    the horizontal / vertical gradients show direction and the exact ends."""
    @classmethod
    def setUpClass(cls):
        cls.a = np.repeat(np.tile(np.linspace(0, 255, W, dtype=np.float32), (H, 1))[..., None], 3, axis=2)       # dark to bright, left to right
        cls.b = np.repeat(np.tile(np.linspace(255, 0, H, dtype=np.float32)[:, None], (1, W))[..., None], 3, axis=2)   # bright to dark, top to bottom

    def go(self, kind, a, b, p):
        return tr.Reel.transition(types.SimpleNamespace(), kind, a, b, p)

    def test_cut_and_an_unknown_kind_switch_frames_at_half(self):
        for kind in ('cut', 'no-such-kind'):
            with self.subTest(kind=kind):
                self.assertIs(self.go(kind, self.a, self.b, 0.49), self.a)
                self.assertIs(self.go(kind, self.a, self.b, 0.5), self.b)

    def test_progress_below_0_or_above_1_counts_as_0_or_1(self):
        self.assertIs(self.go('cut', self.a, self.b, -3), self.a)
        self.assertIs(self.go('cut', self.a, self.b, 7), self.b)
        a, b = canvas(0), canvas(200)
        np.testing.assert_array_equal(self.go('scale', a, b, -3), self.go('scale', a, b, 0))
        np.testing.assert_array_equal(self.go('scale', a, b, 7), self.go('scale', a, b, 1))

    def test_each_look_starts_on_the_first_frame_and_ends_on_the_second(self):
        for kind in ('leak', 'glitch', 'blur', 'wash', 'whip', 'zoom', 'scale'):
            with self.subTest(kind=kind):
                np.testing.assert_allclose(self.go(kind, self.a, self.b, 0), self.a, atol=1e-3)
                np.testing.assert_allclose(self.go(kind, self.a, self.b, 1), self.b, atol=1e-3)

    def test_the_wipes_and_the_page_turn_have_the_same_ends_as_far_as_they_reach(self):
        for kind in ('negswoosh', 'swoosh'):        # the wipe band is still at a far corner at p = 1, so only p = 0 is the whole first frame
            with self.subTest(kind=kind):
                np.testing.assert_allclose(self.go(kind, self.a, self.b, 0), self.a, atol=1e-3)
                np.testing.assert_allclose(self.go(kind, self.a, self.b, 1)[0, 0], self.b[0, 0], atol=1e-3)
        np.testing.assert_allclose(self.go('bend', self.a, self.b, 1), self.b, atol=1e-3)

    def test_leak_lights_two_black_frames_warm_in_the_middle_only(self):
        black = canvas(0); s = types.SimpleNamespace()
        mid = tr.Reel.transition(s, 'leak', black, black, 0.5)[700, 300]        # the centre of the light
        self.assertTrue(mid[0] > mid[1] > mid[2] > 50, mid)
        self.assertEqual(tr.Reel.transition(s, 'leak', black, black, 0).max(), 0)
        self.assertLess(tr.Reel.transition(s, 'leak', black, black, 1).max(), 1e-6)       # sin(pi) is 1e-16, not 0
        cached = s._leak
        tr.Reel.transition(s, 'leak', black, black, 0.3); self.assertIs(s._leak, cached)

    def test_glitch_shows_the_first_frame_before_half_and_the_second_from_half(self):
        a, b = canvas(50), canvas(200)
        self.assertEqual(np.unique(self.go('glitch', a, b, 0.49)).tolist(), [50])
        self.assertEqual(np.unique(self.go('glitch', a, b, 0.5)).tolist(), [200])

    def test_glitch_shifts_red_right_and_blue_left_and_is_the_same_each_time(self):
        out = self.go('glitch', self.a, self.b, 0.25)        # 28 * sin(pi / 4) = 19.8: a shift of 19 px
        same = (out[..., 1] == self.a[..., 1]).all(axis=1)        # rows the random slices did not move: green is untouched there
        self.assertGreater(int(same.sum()), 1000)
        np.testing.assert_array_equal(out[same][..., 0], np.roll(self.a[..., 0], 19, axis=1)[same])
        np.testing.assert_array_equal(out[same][..., 2], np.roll(self.a[..., 2], -19, axis=1)[same])
        np.testing.assert_array_equal(out, self.go('glitch', self.a, self.b, 0.25))

    def test_blur_is_sharp_at_the_ends_and_soft_in_the_middle(self):
        dot = np.zeros((H, W, 3), np.float32); dot[960, 540] = 255
        self.assertEqual(self.go('blur', dot, dot, 0).max(), 255)
        mid = self.go('blur', dot, dot, 0.5)
        self.assertTrue(0.01 < mid.max() < 1, mid.max())              # a sigma of 22 px spreads the dot to a peak of about 0.08
        self.assertAlmostEqual(float(mid.sum()) / 3, 255, delta=1)

    def test_wash_is_red_at_the_top_yellow_at_the_bottom_and_darker_to_the_right_in_the_middle(self):
        mid = self.go('wash', canvas(0), canvas(0), 0.5)
        self.assertLess(mid[0, 0, 1], mid[H - 1, 0, 1])           # green rises from the red top to the yellow bottom
        self.assertLess(mid[0, W - 1, 0], mid[0, 0, 0])
        self.assertGreater(mid[0, 0, 0], mid[0, 0, 2])
        before, after = self.go('wash', canvas(0), canvas(255), 0.49), self.go('wash', canvas(0), canvas(255), 0.5)
        self.assertGreater(float(after.mean()), float(before.mean()) + 20)       # under the wash the picture is the first frame, then the second

    def test_whip_pushes_the_first_frame_out_to_the_left_and_the_second_follows(self):
        a, b = canvas(50), canvas(200)
        half = self.go('whip', a, b, 0.5)                   # the seam is at x = 135, blurred 45 px each way
        np.testing.assert_allclose(half[500, 60:90], 50, atol=1e-3); np.testing.assert_allclose(half[500, 180:1030], 200, atol=1e-3)
        self.assertTrue(60 < half[500, 135, 0] < 190, half[500, 135, 0])        # on the seam itself the two are blended ...
        self.assertGreater(half[500, 110, 0], 60)                                # ... and the blur reaches 25 px to the side of it
        early = self.go('whip', a, b, 0.2)                  # the seam is at x = 553, blurred 26 px each way
        np.testing.assert_allclose(early[500, 100:520], 50, atol=1e-3); np.testing.assert_allclose(early[500, 600:1030], 200, atol=1e-3)

    def test_zoom_shows_the_first_frame_before_half_the_second_after_and_zooms_in_on_the_centre(self):
        a, b = canvas(50), canvas(200)
        self.assertEqual(np.unique(self.go('zoom', a, b, 0.49)).tolist(), [50])
        self.assertEqual(np.unique(self.go('zoom', a, b, 0.5)).tolist(), [200])
        out = self.go('zoom', self.a, self.b, 0.25)         # magnified: right of centre shows what is nearer the centre, left of it the same
        self.assertLess(out[960, 840, 0], self.a[960, 840, 0] - 4); self.assertGreater(out[960, 240, 0], self.a[960, 240, 0] + 4)
        self.assertAlmostEqual(float(out[960, 540, 0]), float(self.a[960, 540, 0]), delta=0.05)      # the centre does not move

    def test_scale_cross_fades_to_the_second_frame(self):
        a, b = canvas(0), canvas(200)
        for p, want in ((0.25, 50), (0.5, 100), (0.75, 150)):
            np.testing.assert_allclose(self.go('scale', a, b, p), want, atol=1e-3, err_msg=f'p={p}')

    def test_bend_lifts_the_new_page_over_a_darkened_first_frame(self):
        a, b = canvas(100), canvas(200)
        start = self.go('bend', a, b, 0)         # the page's top edge runs from (260, 420) to (976, 252), its left edge from (260, 420) to (0, 1920)
        for (y, x), want in {(0, 0): 100, (300, 540): 100, (1000, 100): 100, (600, 540): 200, (1000, 300): 200, (1900, 540): 200}.items():
            self.assertAlmostEqual(float(start[y, x, 0]), want, delta=1e-3, msg=f'p=0 at x={x} y={y}')
        mid = self.go('bend', a, b, 0.5)         # half way the page has almost come down (top left corner at (32, 52)) ...
        self.assertAlmostEqual(float(mid[150, 540, 0]), 200, delta=1e-3)
        self.assertTrue(60 < mid[20, 10, 0] < 100, mid[20, 10, 0])        # ... and the first frame left outside it has gone darker

    def test_the_wipes_bring_the_second_frame_in_from_the_left_on_a_slant(self):
        a, b = canvas(50), canvas(200)
        for kind in ('negswoosh', 'swoosh'):
            with self.subTest(kind=kind):
                out = self.go(kind, a, b, 0.2)
                self.assertAlmostEqual(float(out[0, 0, 0]), 200, delta=1e-3)       # top left: already the second frame
                self.assertAlmostEqual(float(out[0, 1000, 0]), 50, delta=1e-3)     # top right: still the first
                self.assertAlmostEqual(float(out[1900, 0, 0]), 50, delta=1e-3)     # bottom left: still the first, the edge leans

    def test_negswoosh_flashes_a_negative_only_from_0_42_up_to_0_58(self):
        flat = canvas(100)
        for p, want in ((0.41, 100), (0.42, 93), (0.57, 93), (0.58, 100)):         # (255 - 100) * 0.6 = 93
            with self.subTest(p=p):
                self.assertAlmostEqual(float(self.go('negswoosh', flat, flat, p)[0, 0, 0]), want, delta=0.01)


class ReelShifted(unittest.TestCase):
    """Reel.shifted on a stand-in whose A-roll `src.at(t)` hands back one float32 RGB frame: red is the row number, green runs 0..255 along
    the row and blue is 7, so every pixel tells where it came from."""
    @classmethod
    def setUpClass(cls):
        f = np.empty((H, W, 3), np.float32)
        f[..., 0] = np.arange(H, dtype=np.float32)[:, None]; f[..., 1] = (np.arange(W, dtype=np.float32) * 255 / (W - 1))[None, :]; f[..., 2] = 7
        cls.frame = f

    def shifted(self, t=0.0, **job):
        s = types.SimpleNamespace(src=types.SimpleNamespace(at=lambda t_: self.frame), job=job)
        return tr.Reel.shifted(s, t)

    def test_without_dy_or_punch_the_frame_comes_back_as_it_is(self):
        self.assertIs(self.shifted(), self.frame)
        self.assertIs(self.shifted(5.0, dy=0, punch=[]), self.frame)

    def test_dy_moves_the_picture_down_keeping_its_shape_and_type(self):
        out = self.shifted(dy=100)
        self.assertEqual(out.shape, self.frame.shape); self.assertEqual(out.dtype, np.float32)
        np.testing.assert_array_equal(out[160:], self.frame[60:H - 100])          # below the blend the picture is just moved down by 100 rows

    def test_the_strip_opened_at_the_top_is_the_top_70_rows_stretched_and_blended_into_the_picture(self):
        out = self.shifted(dy=100)                      # 70 rows stretched to 160: row y of the strip comes from source row (y + 0.5) * 70 / 160 - 0.5
        want = np.clip((np.arange(100) + 0.5) * 70 / 160 - 0.5, 0, 69)
        np.testing.assert_allclose(out[:100, 0, 0], want, atol=1e-2)
        np.testing.assert_allclose(out[:100, :, 1], np.broadcast_to(self.frame[0, :, 1], (100, W)), atol=1e-3)    # stretched down only: columns stay
        self.assertAlmostEqual(float(out[100, 0, 0]), (100.5 * 70 / 160 - 0.5), delta=1e-2)       # the blend starts as the strip ...
        self.assertAlmostEqual(float(out[159, 0, 0]), 59.0, delta=1e-3)                            # ... and ends as the picture (source row 59)
        self.assertLess(abs(float(out[100, 0, 0]) - float(out[99, 0, 0])), 1)                      # no step between strip and blend

    def test_a_punch_cut_zooms_in_about_the_face_centre_on_odd_numbers_of_cuts_only(self):
        job = dict(punch=[1.0, 2.0, 3.0], face_src_c=(540, 960))
        for t, punched in ((0.5, False), (0.95, False), (1.0, True), (1.5, True), (1.95, True), (2.0, False), (2.5, False), (3.0, True), (9.0, True)):
            with self.subTest(t=t):
                out = self.shifted(t, **job)
                if punched: self.assertIsNot(out, self.frame)
                else: self.assertIs(out, self.frame)

    def test_the_punch_keeps_the_face_centre_in_place_and_scales_by_1_06_unless_the_job_says_otherwise(self):
        out = self.shifted(1.5, punch=[1.0], face_src_c=(540, 960))
        np.testing.assert_allclose(out[960, 540], self.frame[960, 540], atol=0.5)
        self.assertAlmostEqual(float(out[960, 840, 1]), (540 + 300 / 1.06) * 255 / (W - 1), delta=0.6)       # what is 300 px right of the face now shows
        self.assertAlmostEqual(float(out[1260, 540, 0]), 960 + 300 / 1.06, delta=1.0)                         # what was 283 px away
        out = self.shifted(1.5, punch=[1.0], face_src_c=(540, 960), punch_scale=1.2)
        self.assertAlmostEqual(float(out[960, 840, 1]), (540 + 300 / 1.2) * 255 / (W - 1), delta=0.6)
        out = self.shifted(1.5, punch=[1.0], face_src_c=(300, 500))                                          # a different centre stays put instead
        np.testing.assert_allclose(out[500, 300], self.frame[500, 300], atol=0.5)

    def test_a_punch_that_zooms_out_repeats_the_edge_pixels_not_black(self):
        out = self.shifted(1.5, punch=[1.0], face_src_c=(540, 960), punch_scale=0.9)
        self.assertEqual(float(out[0, 0, 2]), 7.0); self.assertEqual(float(out[H - 1, W - 1, 2]), 7.0)       # blue is 7 all over the source, so 0 would be a black border
        self.assertEqual(out[0, 0, :2].tolist(), [0.0, 0.0]); self.assertEqual(out[H - 1, W - 1, :2].tolist(), [H - 1.0, 255.0])    # the corner of the source, not a mirror of it

    def test_the_punch_comes_first_and_the_move_down_after_it(self):
        out = self.shifted(1.5, punch=[1.0], face_src_c=(540, 960), dy=100)
        np.testing.assert_allclose(out[1060, 540], self.frame[960, 540], atol=0.5)                       # the face centre, 100 rows lower
        self.assertAlmostEqual(float(out[1360, 540, 0]), 960 + 300 / 1.06, delta=1.0)                     # scaled about the face first, moved after


class ReelFrame(unittest.TestCase):
    """Reel.frame on a stand-in whose states are drawn as flat frames (talk 10, scene 200, abstract 30, flash 250) and whose transition and
    hook only record what they are given: the tests are about when a transition runs, between which states and with what progress, not
    about how any look is drawn. A transition returns a flat 100."""
    VALUES = {'talk': 10.0, 'scene': 200.0, 'abstract': 30.0, 'flash': 250.0}

    def stand_in(self, n=6, trans=('blur', 10), scenes=(), **job):
        s = types.SimpleNamespace(n=n, trans=trans, scenes=list(scenes), heads=[], job=job, pal={'accent': '#E3121B'},
                                  face=types.SimpleNamespace(cx=540.4, cy=760.9), drawn=[], blended=[])
        s.scene_at = lambda t: tr.Reel.scene_at(s, t)
        s.state = lambda t: tr.Reel.state(s, t)
        def render_state(st, t): s.drawn.append((st, t)); return canvas(self.VALUES[st[0]])
        def transition(kind, a, b, p): s.blended.append((kind, float(a[0, 0, 0]), float(b[0, 0, 0]), p)); return canvas(100.0)
        s.render_state = render_state; s.transition = transition
        return s

    def frame(self, s, g, on_hook=None):
        with mock.patch.object(tr.HK, 'apply_hook', side_effect=on_hook) as hook, mock.patch.object(tr.HK, 'RED', tr.HK.RED), \
             mock.patch.object(tr.HK, 'BLOCKS', tr.HK.BLOCKS):
            out = tr.Reel.frame(s, g)
        return out, hook

    def test_away_from_every_boundary_it_is_the_state_as_uint8(self):
        s = self.stand_in(scenes=[{'t0': 2.0, 't1': 4.0}])
        out, _ = self.frame(s, 30)                                       # 0.5 s: talk
        self.assertEqual((out.dtype, out.shape), (np.uint8, (H, W, 3))); self.assertEqual(np.unique(out).tolist(), [10])
        self.assertEqual(s.drawn, [(('talk', 0), 0.5)]); self.assertEqual(s.blended, [])
        out, _ = self.frame(s, 180); self.assertEqual(np.unique(out).tolist(), [200])        # 3.0 s: scene 0
        self.assertEqual(s.drawn[-1], (('scene', 0), 3.0))

    def test_values_outside_0_to_255_are_clipped_not_wrapped(self):
        for value, want in ((300.0, 255), (-5.0, 0)):
            with self.subTest(value=value):
                s = self.stand_in(); s.render_state = lambda st, t, v=value: canvas(v)
                self.assertEqual(np.unique(self.frame(s, 30)[0]).tolist(), [want])

    def test_a_transition_runs_for_the_template_length_around_each_scene_start_and_end(self):
        s = self.stand_in(scenes=[{'t0': 2.0, 't1': 4.0}], trans=('blur', 10))       # 10 frames: 5 before the cut and 5 after, at 60 fps
        for g in (100, 114, 126, 130): self.frame(s, g)
        self.assertEqual(s.blended, [])
        for g in (116, 120, 124):
            s.blended.clear(); out, _ = self.frame(s, g)
            (kind, a, b, p), = s.blended
            self.assertEqual((kind, a, b), ('blur', 10.0, 200.0), g); self.assertAlmostEqual(p, (g - 115) / 10, places=6, msg=g)
            self.assertEqual(np.unique(out).tolist(), [100])
        s.blended.clear(); self.frame(s, 240)                                          # 4.0 s: the scene ends, back to the talking head
        (kind, a, b, p), = s.blended; self.assertEqual((a, b), (200.0, 10.0)); self.assertAlmostEqual(p, 0.5, places=6)

    def test_a_scene_shorter_than_the_transition_is_still_blended_at_its_start(self):
        s = self.stand_in(scenes=[{'t0': 2.0, 't1': 2.1}])                             # the states are looked up 1 ms either side of the cut, not further
        self.frame(s, 120)
        (kind, a, b, p), = s.blended; self.assertEqual((a, b), (10.0, 200.0))

    def test_the_kind_and_length_come_from_the_template(self):
        s = self.stand_in(scenes=[{'t0': 2.0, 't1': 4.0}], trans=('whip', 8))
        for g in (114, 126): self.frame(s, g)
        self.assertEqual(s.blended, [])
        self.frame(s, 117)
        (kind, a, b, p), = s.blended; self.assertEqual(kind, 'whip'); self.assertAlmostEqual(p, (117 - 116) / 8, places=6)

    def test_the_start_of_the_reel_is_never_blended(self):
        s = self.stand_in(scenes=[{'t0': 0.0, 't1': 1.0}])
        for g in range(0, 4): self.frame(s, g)
        self.assertEqual(s.blended, [])
        self.frame(s, 60); self.assertEqual(len(s.blended), 1)                         # its end at 1.0 s is

    def test_a_flash_is_cut_in_and_out_not_blended_and_only_template_7_has_one(self):
        s = self.stand_in(n=7, flash=[3.0])
        for g in (178, 180, 182, 208, 210, 212): self.frame(s, g)                      # around 3.0 s and 3.5 s
        self.assertEqual(s.blended, [])
        self.assertEqual([st for st, t in s.drawn], [('talk', 0), ('flash', 3.0), ('flash', 3.0), ('flash', 3.0), ('talk', 0), ('talk', 0)])
        s = self.stand_in(n=6, flash=[3.0])                                            # in the other templates the flash times change nothing
        for g in (178, 180, 182, 208, 210, 212): self.frame(s, g)
        self.assertEqual(s.blended, []); self.assertEqual({st for st, t in s.drawn}, {('talk', 0)})

    def test_template_2_blends_from_its_hook_page_at_hook_until_and_no_other_template_does(self):
        s = self.stand_in(n=2, hook_until=1.5)
        self.frame(s, 90)
        (kind, a, b, p), = s.blended; self.assertEqual((a, b), (30.0, 10.0)); self.assertAlmostEqual(p, 0.5, places=6)        # abstract page, then talk
        s = self.stand_in(n=3, hook_until=1.5)
        self.frame(s, 90); self.assertEqual(s.blended, [])

    def test_the_hook_is_applied_last_in_the_accent_colour_and_is_part_of_the_picture(self):
        seen = []
        def hook(name, c, g, face): seen.append((name, g, face, tr.HK.RED, list(tr.HK.BLOCKS))); c[:] = 50
        s = self.stand_in()
        out, mocked = self.frame(s, 30, on_hook=hook)
        self.assertEqual(np.unique(out).tolist(), [50])                                # the hook drew into the frame that is returned
        red = tr.rgb('#E3121B')
        self.assertEqual(seen, [('zoom_punch', 30, (540, 760), red, [red, (255, 255, 255), tuple(int(v * 0.6) for v in red)])])
        s = self.stand_in(hook='neg_flash'); seen.clear(); self.frame(s, 31, on_hook=hook); self.assertEqual((seen[0][0], seen[0][1]), ('neg_flash', 31))

    def test_the_hook_works_on_the_float_frame_and_the_clip_to_uint8_comes_after_it(self):
        dtypes = []
        def hook(name, c, g, face): dtypes.append(c.dtype); c[:] = 300.0
        out, _ = self.frame(self.stand_in(), 30, on_hook=hook)
        self.assertEqual(dtypes, [np.float32]); self.assertEqual(np.unique(out).tolist(), [255])


class RenderRange(unittest.TestCase):
    """render_range() with the Reel and ffmpeg replaced by fakes: a Reel whose frame(g) is the one byte g, and a Popen that records the
    command and what is written to its stdin."""
    class Pipe:
        def __init__(self): self.writes = []; self.closed = False
        def write(self, b): assert not self.closed; self.writes.append(b)
        def close(self): self.closed = True

    def run_range(self, job, g0, g1, out='part.mp4'):
        procs = []
        class FakePopen:
            def __init__(fp, cmd, stdin=None): fp.cmd = cmd; fp.stdin = RenderRange.Pipe(); fp.waited_after_close = None; procs.append(fp)
            def wait(fp): fp.waited_after_close = fp.stdin.closed; return 0
        class FakeReel:
            def __init__(fr, j): fr.n = j['template']
            def frame(fr, g): return np.array([g % 256], np.uint8)
        stdout = io.StringIO()
        with mock.patch.object(tr, 'Reel', FakeReel), mock.patch.object(tr.subprocess, 'Popen', FakePopen), mock.patch('sys.stdout', new=stdout):
            tr.render_range(job, g0, g1, out)
        (proc,) = procs
        return proc, stdout.getvalue()

    def test_it_writes_the_frames_from_g0_up_to_but_not_including_g1_in_order_then_closes_the_pipe_and_waits(self):
        proc, _ = self.run_range(dict(template=4, duration=10), 3, 8)
        self.assertEqual(proc.stdin.writes, [bytes([g]) for g in range(3, 8)])
        self.assertTrue(proc.stdin.closed); self.assertTrue(proc.waited_after_close)

    def test_g1_is_capped_at_the_end_of_the_reel(self):
        proc, _ = self.run_range(dict(template=4, duration=0.1), 0, 1000)         # 0.1 s at 60 fps is 6 frames
        self.assertEqual(proc.stdin.writes, [bytes([g]) for g in range(6)])

    def test_an_empty_range_still_closes_the_pipe_and_waits(self):
        proc, _ = self.run_range(dict(template=4, duration=10), 5, 5)
        self.assertEqual(proc.stdin.writes, []); self.assertTrue(proc.stdin.closed); self.assertTrue(proc.waited_after_close)

    def test_progress_is_printed_for_every_120th_frame_only(self):
        _, out = self.run_range(dict(template=12, duration=10), 100, 250)
        self.assertEqual(out.splitlines(), ['temp-12 frame 120', 'temp-12 frame 240'])

    def test_ffmpeg_gets_raw_rgb_frames_of_the_reel_size_at_60_fps_and_writes_the_given_file(self):
        proc, _ = self.run_range(dict(template=4, duration=10), 0, 1, out='some/part.mp4')
        cmd = proc.cmd
        self.assertEqual(cmd[0], 'ffmpeg'); self.assertEqual(cmd[-1], 'some/part.mp4')
        i = cmd.index('-i'); before, after = cmd[:i], cmd[i:]                              # what describes the frames coming in, and what is made of them
        val = lambda part, flag: part[part.index(flag) + 1]
        self.assertEqual([val(before, f) for f in ('-f', '-pix_fmt', '-s', '-r')], ['rawvideo', 'rgb24', f'{W}x{H}', '60'])
        self.assertEqual(cmd[i + 1], '-')                                                  # the frames come in on stdin
        self.assertEqual([val(after, f) for f in ('-c:v', '-preset', '-crf', '-pix_fmt')], ['libx264', 'ultrafast', '10', 'yuv420p'])


class RenderFull(unittest.TestCase):
    """full() with the two half renders, build_audio and the final ffmpeg replaced by fakes that record what they are given."""
    def run_full(self, job, fail_half=None):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        out = os.path.join(tmp.name, 'reel.mp4'); popens, runs, audio = [], [], []
        class FakePopen:
            def __init__(fp, cmd): fp.cmd = cmd; fp.k = len(popens); popens.append(fp)
            def wait(fp): return 1 if fp.k == fail_half else 0
        def fake_run(cmd, check=False, **k): runs.append((cmd, check))
        def fake_audio(j, spec, wav, stems_dir=None): audio.append((j, spec, wav))
        error = None
        with mock.patch.object(tr.subprocess, 'Popen', FakePopen), mock.patch.object(tr.subprocess, 'run', fake_run), \
             mock.patch.object(tr, 'build_audio', fake_audio), mock.patch('sys.stdout', new=io.StringIO()) as stdout:
            try: tr.full(job, out)
            except SystemExit as e: error = e
        parts = out + '.parts'
        files = {}
        for name in sorted(os.listdir(parts)):
            if name in ('job.json', 'parts.txt'):
                with open(os.path.join(parts, name), encoding='utf-8') as f: files[name] = f.read()
        return dict(out=out, parts=parts, popens=popens, runs=runs, audio=audio, error=error, files=files, stdout=stdout.getvalue())

    def test_the_two_halves_cover_every_frame_once_whether_the_count_is_even_or_odd(self):
        for duration, n, mid in ((1.0, 60, 30), (1.05, 63, 31)):
            with self.subTest(frames=n):
                r = self.run_full(dict(template=4, duration=duration))
                self.assertEqual([p.cmd[3:5] for p in r['popens']], [['0', str(mid)], [str(mid), str(n)]])
                self.assertEqual([p.cmd[5] for p in r['popens']], [os.path.join(r['parts'], 'p0.mp4'), os.path.join(r['parts'], 'p1.mp4')])

    def test_each_half_is_this_script_run_on_the_job_file_written_next_to_the_parts(self):
        job = dict(template=4, duration=1.0, extra=['a', 1])
        r = self.run_full(job)
        for p in r['popens']: self.assertEqual(p.cmd[:3], [sys.executable, tr.__file__, os.path.join(r['parts'], 'job.json')])
        self.assertEqual(json.loads(r['files']['job.json']), job)

    def test_the_audio_is_built_for_the_template_into_mix_wav_and_the_halves_are_joined_with_it(self):
        job = dict(template=4, duration=1.0); r = self.run_full(job)
        (j, spec, wav), = r['audio']
        self.assertEqual((j, spec, wav), (job, tr.TEMPLATES[4], os.path.join(r['parts'], 'mix.wav')))
        self.assertEqual(r['files']['parts.txt'], "file 'p0.mp4'\nfile 'p1.mp4'\n")
        (cmd, check), = r['runs']
        self.assertTrue(check); self.assertEqual(cmd[0], 'ffmpeg'); self.assertEqual(cmd[-1], r['out'])
        ins = [cmd[i + 1] for i, a in enumerate(cmd) if a == '-i']
        self.assertEqual(ins, [os.path.join(r['parts'], 'parts.txt'), os.path.join(r['parts'], 'mix.wav')])
        pairs = {cmd[i]: cmd[i + 1] for i in range(1, len(cmd) - 1)}
        self.assertEqual((pairs['-r'], pairs['-crf'], pairs['-c:a'], pairs['-b:a'], pairs['-ar']), ('60', '17', 'aac', '320k', '48000'))
        self.assertIn('-shortest', cmd); self.assertEqual(r['stdout'], f"wrote {r['out']}\n")

    def test_a_half_that_fails_stops_the_render_before_the_audio_and_the_join(self):
        for half in (0, 1):
            with self.subTest(half=half):
                r = self.run_full(dict(template=4, duration=1.0), fail_half=half)
                self.assertEqual(str(r['error']), 'render failed'); self.assertEqual(r['audio'], []); self.assertEqual(r['runs'], [])


class FontLookup(unittest.TestCase):
    """font(): which file it opens, how the weight and the optical size are set on a variable font, and that a font is opened once.
    ImageFont.truetype is replaced and FONT_DIRS points at a folder of empty files, so no real font is read."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        for name in tr.FONT_FILES.values(): open(os.path.join(self.dir, name), 'w', encoding='utf-8').close()
        self.axes = [{'name': b'Optical size', 'minimum': 14, 'maximum': 32, 'default': 14},
                     {'name': b'Weight', 'minimum': 100, 'maximum': 900, 'default': 400}]
        self.opened = []
        def truetype(path, size):
            f = mock.MagicMock(name='font'); f.get_variation_axes.return_value = self.axes; self.opened.append((path, size, f)); return f
        for p in (mock.patch.dict(tr._fc, clear=True), mock.patch.object(tr, 'FONT_DIRS', ['', self.dir]),
                  mock.patch.object(tr.ImageFont, 'truetype', side_effect=truetype)):
            p.start(); self.addCleanup(p.stop)

    def test_the_file_is_the_one_the_name_stands_for_and_an_empty_folder_entry_is_skipped(self):
        tr.font('anton', 90)
        self.assertEqual(self.opened[0][:2], (os.path.join(self.dir, 'Anton-Regular.ttf'), 90))

    def test_a_weight_sets_the_weight_axis_and_fixes_the_optical_size_at_32(self):
        f = tr.font('inter:700', 40)
        f.set_variation_by_axes.assert_called_once_with([32, 700])      # in the order the font lists its axes

    def test_a_weight_outside_the_range_of_the_font_is_pulled_into_it(self):
        self.assertEqual(self.call_weight('inter:1200'), [32, 900])
        self.assertEqual(self.call_weight('inter:50'), [32, 100])

    def call_weight(self, spec):
        f = tr.font(spec, 40); return f.set_variation_by_axes.call_args[0][0]

    def test_an_axis_that_is_neither_weight_nor_optical_size_keeps_its_default(self):
        self.axes.append({'name': b'Width', 'minimum': 75, 'maximum': 125, 'default': 100})
        self.assertEqual(self.call_weight('inter:600'), [32, 600, 100])

    def test_axis_names_that_are_text_not_bytes_are_read_too(self):
        self.axes[:] = [{'name': 'Weight', 'minimum': 100, 'maximum': 900, 'default': 400}]
        self.assertEqual(self.call_weight('intertight:800'), [800])

    def test_a_name_without_a_weight_leaves_the_font_as_it_was_opened(self):
        f = tr.font('intertight', 40)
        f.get_variation_axes.assert_not_called(); f.set_variation_by_axes.assert_not_called()

    def test_a_font_that_cannot_set_its_axes_is_still_returned(self):
        def no_axes(path, size):
            f = mock.MagicMock(name='static'); f.get_variation_axes.side_effect = OSError('not a variable font'); return f
        with mock.patch.object(tr.ImageFont, 'truetype', side_effect=no_axes):
            self.assertIsNotNone(tr.font('anton:700', 40))

    def test_each_name_size_and_weight_is_opened_once(self):
        a = tr.font('inter:700', 40)
        self.assertIs(tr.font('inter:700', 40), a)
        self.assertEqual(len(self.opened), 1)
        for other in (tr.font('inter:600', 40), tr.font('inter:700', 41), tr.font('inter', 40)):
            self.assertIsNot(other, a)
        self.assertEqual(len(self.opened), 4)

    def test_a_font_file_that_is_in_no_folder_says_to_run_setup(self):
        with mock.patch.object(tr, 'FONT_DIRS', [os.path.join(self.dir, 'nowhere')]):
            with self.assertRaises(FileNotFoundError) as cm: tr.font('anton', 40)
        self.assertIn('Anton-Regular.ttf', str(cm.exception)); self.assertIn('setup.sh', str(cm.exception))
        self.assertEqual(self.opened, [])


class TextLayer(unittest.TestCase):
    """text(): the RGBA layer of one line that every template draws its words with. font() is replaced by Pillow's built-in font
    (which needs Pillow 10.1 or newer for a size), the sizes it is asked for are recorded and the layer cache is emptied for each test."""
    def setUp(self):
        try: ImageFont.load_default(size=40)
        except TypeError: self.skipTest('Pillow older than 10.1 cannot size its built-in font')
        self.sizes = []
        def font(spec, size):
            self.sizes.append(size); return ImageFont.load_default(size)
        for p in (mock.patch.object(tr, 'font', font), mock.patch.dict(tr._tc, clear=True)):
            p.start(); self.addCleanup(p.stop)

    @staticmethod
    def painted(lay, rgb=None):
        """Coordinates of the pixels with some alpha (all of them, or only those of colour `rgb`)."""
        m = lay[..., 3] > 0
        if rgb is not None: m &= (lay[..., :3] == rgb).all(axis=2)
        return np.argwhere(m)

    def test_the_layer_is_uint8_rgba_sized_by_the_text_plus_45_percent_of_the_size_of_padding_on_every_side(self):
        lay = tr.text('HH', 'inter:700', 100)
        f = ImageFont.load_default(100); asc, desc = f.getmetrics(); pad = 45
        self.assertEqual(lay.dtype, np.uint8)
        self.assertEqual(lay.shape, (asc + desc + 2 * pad, int(f.getlength('HH')) + 2 * pad, 4))
        self.assertEqual(int(lay[:pad - 5, :, 3].sum()), 0)                  # the padding is clear

    def test_the_letters_are_the_fill_colour_and_nothing_else_is_drawn_without_options(self):
        lay = tr.text('HH', 'inter:700', 100, fill='#FF8000')
        self.assertGreater(len(self.painted(lay)), 0)
        self.assertEqual(len(self.painted(lay)), len(self.painted(lay, (255, 128, 0))))

    def test_an_outline_widens_the_layer_by_its_width_each_side_and_is_drawn_in_its_own_colour(self):
        plain = tr.text('HH', 'inter:700', 100); out = tr.text('HH', 'inter:700', 100, fill='#FFFFFF', stroke=6, stroke_fill='#FF0000')
        self.assertEqual(out.shape[0] - plain.shape[0], 12); self.assertEqual(out.shape[1] - plain.shape[1], 12)
        self.assertGreater(len(self.painted(out, (255, 0, 0))), 0); self.assertGreater(len(self.painted(out, (255, 255, 255))), 0)
        self.assertGreater(len(self.painted(out)), len(self.painted(plain)))

    def test_a_shadow_is_black_and_lies_dx_dy_away_from_the_letters(self):
        plain = tr.text('HH', 'inter:700', 100); shad = tr.text('HH', 'inter:700', 100, shadow=(0, 20, 0, 1.0))
        self.assertEqual(shad.shape, plain.shape)
        self.assertEqual(int(self.painted(shad)[:, 0].max()) - int(self.painted(plain)[:, 0].max()), 20)      # its lowest row is 20 px lower
        self.assertEqual(int(self.painted(shad)[:, 0].min()), int(self.painted(plain)[:, 0].min()))           # and nothing is drawn above the letters
        self.assertGreater(len(self.painted(shad, (0, 0, 0))), 0)

    def test_the_shadow_alpha_scales_how_dark_it_is(self):
        below = int(self.painted(tr.text('HH', 'inter:700', 100))[:, 0].max()) + 1       # rows under the letters hold the shadow and nothing else
        faint = tr.text('HH', 'inter:700', 100, shadow=(0, 20, 0, 0.5)); dark = tr.text('HH', 'inter:700', 100, shadow=(0, 20, 0, 1.0))
        f, d = int(faint[below:, :, 3].sum()), int(dark[below:, :, 3].sum())
        self.assertGreater(f, 0); self.assertAlmostEqual(d / f, 2.0, delta=0.05)

    def test_tracking_adds_that_many_pixels_between_the_letters(self):
        f = ImageFont.load_default(100); pad = 45
        lay = tr.text('HELLO', 'inter:700', 100, tracking=10)
        self.assertEqual(lay.shape[1], int(sum(f.getlength(c) for c in 'HELLO') + 4 * 10) + 2 * pad)         # 5 letters, 4 gaps
        self.assertEqual(tr.text('H', 'inter:700', 100, tracking=10).shape[1], tr.text('H', 'inter:700', 100).shape[1])   # a single letter has none

    def test_a_gradient_runs_from_the_top_colour_to_the_bottom_colour_over_the_whole_layer_height(self):
        lay = tr.text('HH', 'inter:700', 100, grad=('#FF0000', '#0000FF')); h = lay.shape[0]
        solid = np.argwhere(lay[..., 3] == 255); y = solid[:, 0]; rgb = lay[y, solid[:, 1], :3].astype(int)
        t = y / (h - 1)                                                      # 0 on the top row of the layer (padding included), 1 on the bottom one
        self.assertLessEqual(float(np.abs(rgb[:, 0] - 255 * (1 - t)).max()), 2); self.assertLessEqual(float(np.abs(rgb[:, 2] - 255 * t).max()), 2)
        self.assertEqual(int(rgb[:, 1].max()), 0)

    def test_a_glow_adds_its_radius_twice_to_the_padding_and_is_drawn_in_its_colour_round_the_letters(self):
        plain = tr.text('HH', 'inter:700', 100); glow = tr.text('HH', 'inter:700', 100, glow=('#00FF00', 10, 1.0))
        self.assertEqual(glow.shape[0] - plain.shape[0], 40); self.assertEqual(glow.shape[1] - plain.shape[1], 40)
        self.assertGreater(len(self.painted(glow, (0, 255, 0))), 0)

    def test_a_line_wider_than_maxw_shrinks_in_6_percent_steps_to_the_first_size_that_fits(self):
        tr.text('A long line of text', 'inter:700', 100, maxw=450)
        self.assertEqual(self.sizes[:4], [100, 94, 88, 82])
        fits = lambda size: ImageFont.load_default(size).getlength('A long line of text') <= 450
        self.assertTrue(fits(self.sizes[-1])); self.assertFalse(fits(self.sizes[-2]))

    def test_a_line_that_never_fits_stops_shrinking_at_20_px(self):
        tr.text('A long line of text', 'inter:700', 100, maxw=1)
        self.assertEqual(self.sizes[-1], 20); self.assertEqual(min(self.sizes), 20)

    def test_the_same_arguments_give_the_same_layer_from_the_cache_and_any_other_a_new_one(self):
        a = tr.text('HH', 'inter:700', 100, fill='#FF0000')
        self.assertIs(tr.text('HH', 'inter:700', 100, fill='#FF0000'), a)
        self.assertEqual(self.sizes, [100])                                  # the font was not asked for again
        for other in (tr.text('HH', 'inter:700', 100, fill='#00FF00'), tr.text('HI', 'inter:700', 100, fill='#FF0000'), tr.text('HH', 'inter:700', 101, fill='#FF0000')):
            self.assertIsNot(other, a)


class ReelImg(unittest.TestCase):
    """Reel.img on a stand-in that has only the `imgs` cache: a picture file is read as uint8 RGB and kept, and a library reference
    ('vector:tech-bg/0': has a ':' and is not a file) goes through assets.pick() first."""
    def stand_in(self): return types.SimpleNamespace(imgs={})

    def png(self, tmp, name='pic.png'):
        path = os.path.join(tmp, name); cv2.imwrite(path, np.dstack([np.full((4, 6), 30, np.uint8), np.full((4, 6), 90, np.uint8), np.full((4, 6), 200, np.uint8)]))   # BGR
        return path

    def test_a_file_is_read_as_uint8_rgb(self):
        with tempfile.TemporaryDirectory() as tmp:
            im = tr.Reel.img(self.stand_in(), self.png(tmp))
        self.assertEqual((im.dtype, im.shape), (np.uint8, (4, 6, 3)))
        self.assertEqual(im[0, 0].tolist(), [200, 90, 30])                                   # BGR 30, 90, 200 on disk is RGB 200, 90, 30

    def test_a_picture_is_read_once_and_the_same_array_comes_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.stand_in(); path = self.png(tmp); first = tr.Reel.img(s, path)
            os.remove(path)
            self.assertIs(tr.Reel.img(s, path), first); self.assertEqual(list(s.imgs), [path])

    def test_a_library_reference_is_resolved_by_assets_pick_and_cached_under_the_reference(self):
        import assets
        with tempfile.TemporaryDirectory() as tmp:
            real = self.png(tmp); s = self.stand_in()
            with mock.patch.object(assets, 'pick', return_value=real) as pick:
                im = tr.Reel.img(s, 'vector:tech-bg/0'); again = tr.Reel.img(s, 'vector:tech-bg/0')
            pick.assert_called_once_with('vector:tech-bg/0')
        self.assertIs(again, im); self.assertEqual(im.shape, (4, 6, 3)); self.assertEqual(list(s.imgs), ['vector:tech-bg/0'])

    def test_a_grey_or_transparent_picture_comes_out_as_3_channel_rgb(self):
        with tempfile.TemporaryDirectory() as tmp:
            grey = os.path.join(tmp, 'grey.png'); cv2.imwrite(grey, np.full((4, 6), 77, np.uint8))
            rgba = os.path.join(tmp, 'rgba.png'); cv2.imwrite(rgba, np.dstack([np.full((4, 6), v, np.uint8) for v in (30, 90, 200, 255)]))
            s = self.stand_in(); g, a = tr.Reel.img(s, grey), tr.Reel.img(s, rgba)
        self.assertEqual((g.shape, g[0, 0].tolist()), ((4, 6, 3), [77, 77, 77])); self.assertEqual((a.shape, a[0, 0].tolist()), ((4, 6, 3), [200, 90, 30]))

    def test_a_missing_plain_path_is_an_error_not_a_library_lookup(self):
        import assets
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(assets, 'pick', side_effect=AssertionError('must not be called')):
            with self.assertRaises(FileNotFoundError): tr.Reel.img(self.stand_in(), os.path.join(tmp, 'nofile.png'))

    def test_a_name_with_a_colon_that_is_an_existing_file_is_read_directly(self):
        import assets
        with tempfile.TemporaryDirectory() as tmp:
            path = self.png(tmp, 'a:b.png')
            if not os.path.exists(path): self.skipTest('this file system does not allow a colon in a file name')
            with mock.patch.object(assets, 'pick', side_effect=AssertionError('must not be called')):
                self.assertEqual(tr.Reel.img(self.stand_in(), path).shape, (4, 6, 3))


class SampleLoader(unittest.TestCase):
    """_sample() with ffmpeg and soundfile replaced by fakes: ffmpeg only records its command, soundfile hands back the numbers the test
    gives it. The module's cache of decoded files is emptied for each test and put back afterwards."""
    def sample(self, path='/music/hit.mp3', data=(0.1, -0.25, 0.05), fail=False, **kw):
        calls, reads = [], []
        fake_sf = types.ModuleType('soundfile')
        fake_sf.read = lambda p, dtype=None: (reads.append((p, dtype)), (np.array(data, np.float32), 48000))[1]
        def fake_run(cmd, check=False, **k):
            calls.append((cmd, check))
            if fail: raise subprocess.CalledProcessError(1, cmd)
        with mock.patch.dict(sys.modules, {'soundfile': fake_sf}), mock.patch.object(tr.subprocess, 'run', fake_run), mock.patch.dict(tr._smp, clear=True):
            try: y = tr._sample(path, **kw); error = None
            except subprocess.CalledProcessError as e: y, error = None, e
            again = None if error else tr._sample(path, **kw); cached = list(tr._smp)
        return dict(y=y, again=again, calls=calls, reads=reads, error=error, cached=cached)

    def test_the_sound_is_scaled_to_a_peak_of_1_keeping_its_shape_and_sign(self):
        r = self.sample(data=(0.1, -0.25, 0.05))
        np.testing.assert_allclose(r['y'], [0.4, -1.0, 0.2], atol=1e-6); self.assertEqual(r['y'].dtype, np.float32)

    def test_a_silent_file_stays_silent(self):
        np.testing.assert_array_equal(self.sample(data=(0.0, 0.0, 0.0))['y'], [0, 0, 0])

    def test_ffmpeg_makes_a_mono_wav_at_the_sample_rate_and_soundfile_reads_that_file_as_float32(self):
        r = self.sample('/music/hit.mp3', sr=44100)
        (cmd, check), = r['calls']
        self.assertTrue(check); self.assertEqual(cmd[0], 'ffmpeg'); self.assertEqual(cmd[cmd.index('-i') + 1], '/music/hit.mp3')
        self.assertEqual((cmd[cmd.index('-ac') + 1], cmd[cmd.index('-ar') + 1]), ('1', '44100'))
        self.assertTrue(os.path.basename(cmd[-1]) == '_sfx_hit.mp3.wav'); self.assertEqual(r['reads'], [(cmd[-1], 'float32')])
        cmd = self.sample()['calls'][0][0]; self.assertEqual(cmd[cmd.index('-ar') + 1], '48000')      # the default rate

    def test_a_file_is_decoded_once_and_the_same_array_comes_back(self):
        r = self.sample()
        self.assertEqual(len(r['calls']), 1); self.assertEqual(len(r['reads']), 1)
        self.assertIs(r['again'], r['y']); self.assertEqual(r['cached'], ['/music/hit.mp3'])

    def test_a_failed_decode_raises_the_ffmpeg_error_and_caches_nothing(self):
        r = self.sample(fail=True)
        self.assertIsInstance(r['error'], subprocess.CalledProcessError); self.assertEqual(r['reads'], []); self.assertEqual(r['cached'], [])


class ReelInit(unittest.TestCase):
    """Reel.__init__ sets the renderer up from a job dict. It reads no frame and loads no font, so Source is replaced by a function that
    just remembers its arguments."""
    FACE = dict(cap_top=500, chin=1100, x0=330, x1=750)

    def reel(self, **kw):
        job = dict(template=4, aroll='aroll.mp4', duration=5.0, face=dict(self.FACE), words=[]); job.update(kw)
        with mock.patch.object(tr, 'Source', lambda path, fps: ('source', path, fps)):
            return tr.Reel(job)

    def test_it_takes_the_template_spec_and_palette_the_duration_and_the_face_zone_from_the_job(self):
        r = self.reel(template='4')                                         # the number may come as text
        self.assertEqual(r.n, 4); self.assertIs(r.spec, tr.TEMPLATES[4]); self.assertIs(r.pal, tr.TEMPLATES[4]['palette']); self.assertEqual(r.dur, 5.0)
        self.assertEqual((r.face.cx, r.face.cy), (540.0, 800.0))            # the middle of the measured head: x 330..750, y 500..1100
        self.assertEqual((r.face.rx, r.face.ry), (210 + 24, 300 + 24))

    def test_the_a_roll_is_opened_at_30_fps_unless_the_job_has_src_fps(self):
        self.assertEqual(self.reel().src, ('source', 'aroll.mp4', 30)); self.assertEqual(self.reel(src_fps=25).src, ('source', 'aroll.mp4', 25))

    def test_words_come_as_tuples_from_a_list_or_from_a_json_file_and_are_cleaned_up(self):
        words = [['Anti', 0.0, 0.2], ['-Gravity.', 0.2, 0.5], ['Juni', 0.5, 0.9]]
        want = [('Anti-Gravity.', 0.0, 0.5), ('Junie', 0.5, 0.9)]
        self.assertEqual(self.reel(words=words, glossary={'Juni': 'Junie'}).words, want)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'words.json')
            with open(path, 'w', encoding='utf-8') as f: json.dump(words, f)
            self.assertEqual(self.reel(words=path, glossary={'Juni': 'Junie'}).words, want)
        self.assertEqual(self.reel(words=[]).words, [])

    def test_headlines_and_scenes_default_to_none_and_the_big_words_are_lower_case_tokens(self):
        r = self.reel(); self.assertEqual((r.heads, r.scenes, r.bigset), ([], [], set()))
        r = self.reel(headlines=[{'big': 'Hello, World+ AI'}, {'big': 'hello again'}], scenes=[{'t0': 1.0, 't1': 2.0}])
        self.assertEqual(r.bigset, {'hello', 'world+', 'ai', 'again'}); self.assertEqual(len(r.heads), 2); self.assertEqual(r.scenes, [{'t0': 1.0, 't1': 2.0}])
        self.assertEqual(r.imgs, {})

    def test_every_template_has_a_transition_the_renderer_can_draw_and_a_length_in_frames(self):
        drawn = {'leak', 'glitch', 'bend', 'negswoosh', 'cut', 'blur', 'wash', 'whip', 'zoom', 'swoosh', 'scale'}     # an unknown name would silently cut
        for n in sorted(tr.TEMPLATES):
            with self.subTest(template=n):
                kind, frames = self.reel(template=n).trans
                self.assertIn(kind, drawn); self.assertIsInstance(frames, int); self.assertGreaterEqual(frames, 2)

    def test_template_7_moves_the_face_zone_to_its_split_layout_and_no_other_template_does(self):
        r = self.reel(template=7)
        oy = 650 - 500 * 0.92; ox = 540 - 540 * 0.92
        self.assertEqual(r.t7, dict(s=0.92, oy=oy, ox=ox, y0=610))
        self.assertAlmostEqual(r.face.cx, (330 * 0.92 + ox + 750 * 0.92 + ox) / 2); self.assertAlmostEqual(r.face.cy, (650 + 1100 * 0.92 + oy) / 2)
        self.assertFalse(hasattr(self.reel(template=6), 't7'))
        self.assertEqual((self.reel(template=6).face.cx, self.reel(template=6).face.cy), (540.0, 800.0))

    def test_an_unknown_template_number_is_a_keyerror(self):
        with self.assertRaises(KeyError): self.reel(template=99)


class BuildAudioScratchFile(unittest.TestCase):
    """build_audio with soundfile, pyloudnorm and ffmpeg replaced by stand-ins: only what becomes of its scratch file <out>.sfx.wav is
    looked at, not the mix. The fake soundfile writes a dummy SFX bed; the fake subprocess.run records the ffmpeg calls and raises
    CalledProcessError on the one named in `fail_on` (0 = the mix, 1 = the stems)."""
    SPEC = {'energy': 'calm'}

    def run_build(self, fail_on=None, stems=False):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        out = os.path.join(tmp.name, 'mix.wav'); calls = []
        fake_sf = types.ModuleType('soundfile')
        def fake_write(path, data, sr):
            with open(path, 'wb') as f: f.write(b'sfx')
        fake_sf.write = fake_write
        fake_sf.read = lambda *a, **k: (np.zeros((480, 2), np.float32), 48000)
        fake_pyln = types.ModuleType('pyloudnorm')
        fake_pyln.Meter = lambda sr: types.SimpleNamespace(integrated_loudness=lambda y: -14.0)       # already on target: no second pass
        def fake_run(cmd, check=False, **k):
            calls.append(cmd)
            if fail_on is not None and len(calls) == fail_on + 1: raise subprocess.CalledProcessError(1, cmd)
        job = dict(template=2, duration=0.1, vo='vo.wav', music='music.wav')
        with mock.patch.dict(sys.modules, {'soundfile': fake_sf, 'pyloudnorm': fake_pyln}), mock.patch.object(tr.subprocess, 'run', fake_run), \
             mock.patch('sys.stderr', new=io.StringIO()):
            try: tr.build_audio(job, self.SPEC, out, stems_dir=os.path.join(tmp.name, 'stems') if stems else None); error = None
            except subprocess.CalledProcessError as e: error = e
        return error, sorted(os.listdir(tmp.name)), calls

    def test_a_good_run_leaves_no_scratch_file(self):
        error, left, calls = self.run_build()
        self.assertIsNone(error); self.assertEqual(left, []); self.assertEqual(len(calls), 1)         # the fake ffmpeg wrote no mix.wav

    def test_a_failed_mix_still_removes_the_sfx_bed_and_raises_the_same_error(self):
        error, left, calls = self.run_build(fail_on=0)
        self.assertIsInstance(error, subprocess.CalledProcessError); self.assertEqual(left, []); self.assertEqual(len(calls), 1)

    def test_a_failed_stems_step_removes_it_too(self):
        error, left, calls = self.run_build(fail_on=1, stems=True)
        self.assertIsInstance(error, subprocess.CalledProcessError); self.assertEqual(left, ['stems']); self.assertEqual(len(calls), 2)

    def test_with_stems_dir_the_stems_are_made_after_the_mix_from_the_same_sfx_bed(self):
        error, left, calls = self.run_build(stems=True)
        self.assertIsNone(error); self.assertEqual(left, ['stems']); self.assertEqual(len(calls), 2)
        inputs = [[c[i + 1] for i, a in enumerate(c) if a == '-i'] for c in calls]
        self.assertEqual(inputs[0], inputs[1]); self.assertTrue(inputs[0][2].endswith('mix.wav.sfx.wav'))   # vo, music, then the SFX bed, in both
        self.assertTrue(calls[0][-1].endswith('mix.wav'))
        self.assertEqual([os.path.basename(x) for x in calls[1] if os.path.basename(os.path.dirname(x)) == 'stems'], ['vo.wav', 'music.wav', 'sfx.wav'])


class BuildAudioSfxBed(unittest.TestCase):
    """Where build_audio puts each sound in the SFX bed (the part of it that decides when the pops, whooshes, ticks and impacts land). soundfile,
    pyloudnorm and ffmpeg are replaced as in BuildAudioScratchFile, and the bed is taken from what is handed to soundfile.write. synth() and
    _sample() give a constant 1000 samples per kind (impact 1, pop 2, tick 3, whoosh 4, swoosh 5), so a value in the bed is that number times
    the gain build_audio uses for it, and tells which sound starts there. The numbers are the gains in build_audio: impact at 0 is 0.42, a headline
    pop or tick 0.35, a whoosh at a scene start 0.36 and at its end 0.3, a tile pop 0.32, a quick-cut tick 0.22, a flash 0.4, the end hit 0.5, a
    /temp-1 label tick 0.25 and a punch 0.12."""
    SR = 48000; DUR = 10.0; LEVEL = {'impact': 1.0, 'pop': 2.0, 'tick': 3.0, 'whoosh': 4.0, 'swoosh': 5.0}

    def bed(self, spec=None, sfx=None, sample_len=1000, **job_fields):
        """The mono SFX bed build_audio makes for a 10 s job with `job_fields` added (template 2 unless it says otherwise), `spec` as the template
        spec (a medium-energy one by default) and `sfx` as the job's sound library; `sample_len` is how long a library sound is."""
        got = []
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        fake_sf = types.ModuleType('soundfile')
        def fake_write(path, data, sr):
            got.append(np.array(data)); open(path, 'wb').close()
        fake_sf.write = fake_write
        fake_sf.read = lambda *a, **k: (np.zeros((480, 2), np.float32), 48000)
        fake_pyln = types.ModuleType('pyloudnorm')
        fake_pyln.Meter = lambda sr: types.SimpleNamespace(integrated_loudness=lambda y: -14.0)
        job = {'template': 2, 'duration': self.DUR, 'vo': 'vo.wav', 'music': 'music.wav', **job_fields}
        if sfx is not None: job['sfx'] = sfx
        with mock.patch.dict(sys.modules, {'soundfile': fake_sf, 'pyloudnorm': fake_pyln}), mock.patch.object(tr.subprocess, 'run', lambda *a, **k: None), \
             mock.patch.object(tr, 'synth', lambda kind, sr=48000: np.full(1000, self.LEVEL[kind], np.float32)), \
             mock.patch.object(tr, '_sample', lambda path, sr=48000: np.full(sample_len, self.LEVEL[path], np.float32)), \
             mock.patch('sys.stderr', new=io.StringIO()):
            tr.build_audio(job, spec or {'energy': 'medium'}, os.path.join(tmp.name, 'mix.wav'))
        self.assertEqual(len(got), 1); self.assertEqual(got[0].shape, (int(self.SR * self.DUR), 2))
        self.assertTrue(np.array_equal(got[0][:, 0], got[0][:, 1]))                    # both channels carry the same bed
        return got[0][:, 0]

    def at(self, bed, t):
        """The bed's value at second `t` (the first sample of a sound placed there), rounded to 3 places."""
        return round(float(bed[int(t * self.SR)]), 3)

    def test_with_nothing_else_in_the_job_the_bed_is_one_impact_at_the_start(self):
        bed = self.bed()
        self.assertEqual(self.at(bed, 0.0), 0.42); self.assertEqual(self.at(bed, 0.0 + 999 / self.SR), 0.42)
        self.assertEqual(np.count_nonzero(bed[1000:]), 0)                               # one 1000-sample sound and nothing after it

    def test_each_headline_gets_a_pop_at_its_big_word_or_a_tick_when_the_topic_is_calm(self):
        heads = [{'big_t': 2.0, 'big': 'A'}, {'big_t': 5.0, 'big': 'B'}]
        bed = self.bed(headlines=heads)
        self.assertEqual((self.at(bed, 2.0), self.at(bed, 5.0)), (0.7, 0.7))             # pop 2 x 0.35
        calm = self.bed({'energy': 'calm'}, headlines=heads)
        self.assertEqual((self.at(calm, 2.0), self.at(calm, 5.0)), (1.05, 1.05))         # tick 3 x 0.35

    def test_a_headline_is_dropped_when_its_big_word_is_not_before_the_end(self):
        bed = self.bed(headlines=[{'big_t': self.DUR - 0.01, 'big': 'A'}, {'big_t': self.DUR, 'big': 'B'}, {'big_t': self.DUR + 3, 'big': 'C'}])
        self.assertEqual(self.at(bed, self.DUR - 0.01), 0.7)
        self.assertEqual(np.count_nonzero(bed[int((self.DUR - 0.01) * self.SR) + 1000:]), 0)    # nothing for the two that are not before 10 s

    def test_a_scene_gets_a_whoosh_just_before_its_start_and_its_end(self):
        bed = self.bed(scenes=[{'t0': 3.0, 't1': 6.0}])
        self.assertEqual((self.at(bed, 3.0 - 0.18), self.at(bed, 6.0 - 0.18)), (1.44, 1.2))   # whoosh 4 x 0.36 and 4 x 0.3

    def test_a_whoosh_before_the_first_cut_is_pulled_back_to_the_very_start(self):
        bed = self.bed(scenes=[{'t0': 0.1, 't1': 4.0}])
        self.assertEqual(self.at(bed, 0.0), round(0.42 + 1.44, 3))                         # on top of the opening impact, not at a negative time

    def test_a_scene_that_starts_at_or_after_the_end_adds_no_whooshes_and_no_quick_cuts(self):
        bed = self.bed(scenes=[{'t0': self.DUR, 't1': self.DUR + 4, 'clips': [{'dur': 1.0}, {'dur': 1.0}]}])
        self.assertEqual(np.count_nonzero(bed[1000:]), 0)

    def test_a_tile_pops_when_it_appears_but_not_after_the_end(self):
        bed = self.bed(scenes=[{'t0': 1.0, 't1': 2.0, 'tiles': [{'t': 1.5}, {'t': self.DUR}]}])
        self.assertEqual(self.at(bed, 1.5), 0.64)                                           # pop 2 x 0.32
        self.assertEqual(np.count_nonzero(bed[int(1.5 * self.SR) + 1000:int((2.0 - 0.18) * self.SR)]), 0)   # the tile at 10 s adds no sound

    def test_quick_cuts_inside_a_scene_are_marked_between_clips_but_not_after_the_last_one(self):
        scenes = [{'t0': 3.0, 't1': 8.0, 'clips': [{'dur': 1.0}, {'dur': 1.5}, {'dur': 1.0}]}]
        bed = self.bed(scenes=scenes)
        self.assertEqual((self.at(bed, 4.0), self.at(bed, 5.5)), (0.44, 0.44))               # no tick sound in the library, so a pop: 2 x 0.22
        self.assertEqual(np.count_nonzero(bed[int(5.5 * self.SR) + 1000:int((8.0 - 0.18) * self.SR)]), 0)   # none at 6.5 s, where the last clip ends
        with_tick = self.bed(scenes=scenes, sfx={'tick': 'tick'})
        self.assertEqual((self.at(with_tick, 4.0), self.at(with_tick, 5.5)), (0.66, 0.66))   # the library's tick: 3 x 0.22

    def test_quick_cuts_stop_at_the_scene_end(self):
        bed = self.bed(scenes=[{'t0': 3.0, 't1': 4.5, 'clips': [{'dur': 1.0}, {'dur': 1.0}, {'dur': 1.0}]}])
        self.assertEqual(self.at(bed, 4.0), 0.44)                                           # inside the scene
        self.assertEqual(np.count_nonzero(bed[int((4.5 - 0.18) * self.SR) + 1000:]), 0)     # after the whoosh for t1 = 4.5, nothing: the cuts at 5.0 and 6.0 s are past the scene end

    def test_flashes_and_the_end_hit_are_impacts_unless_they_fall_after_the_end(self):
        bed = self.bed(flash=[2.0, self.DUR + 1], end_hit=8.0)
        self.assertEqual((self.at(bed, 2.0), self.at(bed, 8.0)), (0.4, 0.5))
        self.assertEqual(np.count_nonzero(bed[int(2.0 * self.SR) + 1000:int(8.0 * self.SR)]), 0)
        for hit in (0, None, self.DUR + 2):                                                  # a falsy end_hit is no end hit at all, and one after the end is dropped
            with self.subTest(end_hit=hit):
                bed = self.bed(end_hit=hit)
                self.assertEqual(self.at(bed, 0.0), 0.42); self.assertEqual(np.count_nonzero(bed[1000:]), 0)    # only the opening impact: no second one on top of it

    def test_label_ticks_and_punch_swooshes_belong_to_template_1_only(self):
        extra = dict(headlines=[{'big_t': 4.0, 'big': 'A', 'label': 'new', 'label_t': 3.0}, {'big_t': 7.0, 'big': 'B', 'label_t': 6.0}], punch=[1.5])
        t1 = self.bed(template=1, **extra)
        self.assertEqual(self.at(t1, 3.0), 0.75)                                            # tick 3 x 0.25 for the headline that has a label ...
        self.assertEqual(np.count_nonzero(t1[int(6.0 * self.SR):int(6.0 * self.SR) + 1000]), 0)   # ... and none for the one without
        self.assertEqual(self.at(t1, 1.5), 0.36)                                            # no swoosh in the library, so a tick: 3 x 0.12
        self.assertEqual(self.at(self.bed(template=1, sfx={'swoosh': 'swoosh'}, **extra), 1.5), 0.6)   # the library's swoosh: 5 x 0.12
        t2 = self.bed(**extra)
        self.assertEqual(np.count_nonzero(t2[int(1.5 * self.SR):int(1.5 * self.SR) + 1000]), 0); self.assertEqual(np.count_nonzero(t2[int(3.0 * self.SR):int(3.0 * self.SR) + 1000]), 0)

    def test_a_long_library_sound_is_cut_to_the_length_of_its_kind_and_faded_out(self):
        bed = self.bed(scenes=[{'t0': 3.0, 't1': 9.5}], sfx={'whoosh': 'whoosh'}, sample_len=int(2.5 * self.SR))
        start = int((3.0 - 0.18) * self.SR); L = int(self.SR * 0.6); k = int(L * 0.45)    # a whoosh keeps 0.6 s, the last 45 % of it fading
        self.assertEqual(bed[start + L - k - 1], np.float32(1.44)); self.assertEqual(bed[start + L - 1], 0)
        self.assertEqual(np.count_nonzero(bed[start + L:int((9.5 - 0.18) * self.SR)]), 0)
        fade = bed[start + L - k:start + L]; self.assertTrue((np.diff(fade) <= 0).all()); self.assertLess(fade[k // 2], 1.44 / 2)


class BuildAudioLevels(unittest.TestCase):
    """The dB that build_audio hands to ffmpeg's volume filters for the music bed and the SFX bed. soundfile, pyloudnorm and ffmpeg are replaced
    as in BuildAudioScratchFile; the fake soundfile.read gives vo.wav, music.wav and any other file (the mix, read for the second pass) each
    a constant of their own and the fake meter turns that constant into the loudness the test wants, so the voice and the bed measure whatever
    `voice` and `bed` say. The auto-level sets the bed to voice + music_under - bed loudness, and the SFX to sfx_db (default -15) + voice + 29;
    job['music_db'] (default -29) and the default sfx_db are only what is used when the auto-level cannot run."""

    def levels(self, voice=-20.0, bed=-30.0, read_fails=False, **job_fields):
        """(music dB, SFX dB, what build_audio printed to stderr) for a 0.1 s template-2 job with `job_fields` added."""
        calls = []; marks = {'vo.wav': 1.0, 'music.wav': 2.0}; loud = {1.0: voice, 2.0: bed}
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        fake_sf = types.ModuleType('soundfile')
        fake_sf.write = lambda path, data, sr: open(path, 'wb').close()
        def fake_read(path, **k):
            if read_fails and path in marks: raise RuntimeError('cannot read ' + path)   # not the mix, which the second pass reads
            return np.full((480, 2), marks.get(path, 3.0), np.float32), 48000
        fake_sf.read = fake_read
        fake_pyln = types.ModuleType('pyloudnorm')
        fake_pyln.Meter = lambda sr: types.SimpleNamespace(integrated_loudness=lambda y: loud.get(float(y.flat[0]), -14.0))   # the mix: on target, no second pass
        job = {'template': 2, 'duration': 0.1, 'vo': 'vo.wav', 'music': 'music.wav', **job_fields}
        with mock.patch.dict(sys.modules, {'soundfile': fake_sf, 'pyloudnorm': fake_pyln}), \
             mock.patch.object(tr.subprocess, 'run', lambda cmd, check=False, **k: calls.append(cmd)), mock.patch('sys.stderr', new=io.StringIO()) as err:
            tr.build_audio(job, {'energy': 'calm'}, os.path.join(tmp.name, 'mix.wav'))
        fc = calls[0][calls[0].index('-filter_complex') + 1]
        music = re.search(r'\[1:a\][^;]*?volume=(-?[\d.]+)dB', fc).group(1); sfx = re.search(r'\[2:a\]volume=(-?[\d.]+)dB', fc).group(1)
        return float(music), float(sfx), err.getvalue()

    def test_the_bed_and_the_sfx_follow_the_loudness_of_the_voice(self):
        self.assertEqual(self.levels(voice=-20.0, bed=-30.0)[:2], (-5.5, -6.0))      # -20 - 15.5 + 30 and -15 + (-20 + 29)
        self.assertEqual(self.levels(voice=-14.0, bed=-30.0)[:2], (0.5, 0.0))        # a voice 6 LU louder raises both by 6
        self.assertEqual(self.levels(voice=-20.0, bed=-24.0)[:2], (-11.5, -6.0))     # a louder bed file is turned down by the difference; the SFX do not care

    def test_music_under_moves_the_bed_and_sfx_db_replaces_the_sfx_level(self):
        self.assertEqual(self.levels(music_under=-10)[:2], (0.0, -6.0))
        self.assertEqual(self.levels(sfx_db=-5)[:2], (-5.5, -5.0))                   # taken as it is: the voice is not added to it
        self.assertEqual(self.levels(music_under=-10, sfx_db=-5)[:2], (0.0, -5.0))

    def test_the_auto_level_says_what_it_chose(self):
        self.assertIn('audio auto-level: voice -20.0 LUFS, bed -30.0 -> -5.5 dB, sfx -6.0 dB', self.levels()[2])

    def test_music_db_does_not_change_the_bed_while_the_voice_and_the_bed_can_be_measured(self):
        for music_db in (-29, -16, -40):
            with self.subTest(music_db=music_db):
                self.assertEqual(self.levels(music_db=music_db)[:2], (-5.5, -6.0))

    def test_music_db_and_the_default_sfx_level_are_used_when_a_loudness_cannot_be_measured(self):
        for kw in (dict(voice=float('-inf')), dict(bed=float('-inf'))):               # a silent voice or bed file: no finite loudness
            with self.subTest(kw=kw):
                self.assertEqual(self.levels(**kw)[:2], (-29.0, -15.0))                # music_db defaults to -29, sfx_db to -15
                self.assertEqual(self.levels(music_db=-16, sfx_db=-8, **kw)[:2], (-16.0, -8.0))

    def test_a_voice_or_bed_file_that_cannot_be_read_falls_back_the_same_way_and_says_so(self):
        music, sfx, said = self.levels(read_fails=True, music_db=-16)
        self.assertEqual((music, sfx), (-16.0, -15.0)); self.assertIn('audio auto-level skipped: cannot read vo.wav', said)


class ReelDrawDispatch(unittest.TestCase):
    """How a frame reaches the drawing code, on a stand-in object: render_state() sends a state to talk, scene, abstract or flash, and talk() and
    scene() call the method of the reel's own template (t5_talk, t5_scene ...). Plus the one rule that makes the second step safe: every
    template in templates.TEMPLATES has both methods on Reel, so a new /temp-N without them fails here and not in the middle of a render."""

    def stand_in(self, **kw):
        s = types.SimpleNamespace(scenes=[{'name': 'first'}, {'name': 'second'}], **kw)
        s.talk = lambda t: ('talk', t)
        s.scene = lambda t, sc, i: ('scene', t, sc['name'], i)
        s.abstract = lambda t: ('abstract', t)
        s.flash = lambda t, i: ('flash', t, i)
        return s

    def test_render_state_draws_the_state_it_is_given(self):
        s = self.stand_in()
        for st, want in ((('talk', 0), ('talk', 2.5)), (('scene', 1), ('scene', 2.5, 'second', 1)), (('scene', 0), ('scene', 2.5, 'first', 0)),
                         (('abstract', 0), ('abstract', 2.5)), (('flash', 1.75), ('flash', 2.5, 1.75))):
            with self.subTest(state=st): self.assertEqual(tr.Reel.render_state(s, st, 2.5), want)

    def test_what_state_returns_is_what_render_state_draws(self):
        s = self.stand_in(n=2, job={'hook_until': 1.0}); s.scene_at = lambda t: (1, s.scenes[1]) if 3.0 <= t < 4.0 else None
        for t, want in ((0.5, ('abstract', 0.5)), (2.0, ('talk', 2.0)), (3.5, ('scene', 3.5, 'second', 1))):
            with self.subTest(t=t): self.assertEqual(tr.Reel.render_state(s, tr.Reel.state(s, t), t), want)

    def test_talk_and_scene_call_the_methods_of_the_reels_own_template(self):
        for n in (1, 5, 16):
            s = types.SimpleNamespace(n=n)
            setattr(s, f't{n}_talk', lambda t, n=n: ('talk', n, t)); setattr(s, f't{n}_scene', lambda t, sc, i, n=n: ('scene', n, t, sc, i))
            with self.subTest(template=n):
                self.assertEqual(tr.Reel.talk(s, 1.5), ('talk', n, 1.5)); self.assertEqual(tr.Reel.scene(s, 2.5, {'k': 'v'}, 3), ('scene', n, 2.5, {'k': 'v'}, 3))

    def test_every_template_has_a_talk_and_a_scene_method(self):
        missing = [f't{n}_{kind}' for n in sorted(tr.TEMPLATES) for kind in ('talk', 'scene') if not callable(getattr(tr.Reel, f't{n}_{kind}', None))]
        self.assertEqual(missing, [])


class ReelTemp7Helpers(unittest.TestCase):
    """_lavender, _t7_word and flash (the /temp-7 background, kinetic word and flash frame) on a stand-in that has just what they read: the
    palette, the headlines and words, and a check() that records. text() and comp() are replaced by recorders, so no font is needed and the
    tests are about which word is drawn, where and at what size, not about how it looks."""
    PAL = {'bg': '#FFFFFF', 'blob': '#000000', 'accent': '#7C3AED', 'text': '#10102A'}
    HEADS = [{'label_t': 0.5, 'big_t': 1.0, 'big': 'FIRST'}, {'label_t': 3.0, 'big_t': 3.5, 'big': 'SECOND'}]
    WORDS = [('Hello,', 0.0, 0.4), ('world.', 0.4, 0.8), ('later', 2.0, 2.4)]

    def stand_in(self, heads=HEADS, words=WORDS):
        s = types.SimpleNamespace(pal=dict(self.PAL), heads=list(heads), words=list(words), checks=[])
        s.head_at = lambda t: tr.Reel.head_at(s, t); s.word_at = lambda t: tr.Reel.word_at(s, t)
        s.check = lambda box, what, t, face=True: s.checks.append((box, what, t, face))
        return s

    def drawn(self, fn, *args):
        """fn(*args) with text() and comp() recorded: (what fn returned, [(word, spec, size, kwargs)], [(cx, cy, kwargs)])."""
        texts, comps = [], []
        def fake_text(word, spec, size, **kw): texts.append((word, spec, size, kw)); return 'layer'
        def fake_comp(c, lay, cx, cy, **kw): comps.append((cx, cy, kw)); return (1, 2, 3, 4)
        with mock.patch.object(tr, 'text', fake_text), mock.patch.object(tr, 'comp', fake_comp):
            return fn(*args), texts, comps

    def test_lavender_is_the_background_colour_with_three_soft_blobs_pulled_towards_the_blob_colour(self):
        c = tr.Reel._lavender(self.stand_in())
        self.assertEqual((c.shape, c.dtype), ((H, W, 3), np.float32))
        self.assertTrue((c >= 0).all() and (c <= 255).all())                     # white page, black blobs: every value lies between the two
        for x, y in ((200, 420), (900, 560), (540, 1500)):
            with self.subTest(centre=(x, y)):
                self.assertTrue((c[y, x] < 255 * 0.45 + 1).all())                # at the centre a blob takes at least 55 % of the page
        self.assertGreater(c[0, 540, 0], c[420, 200, 0])                        # the page edge between the blobs is lighter than a blob centre

    def test_lavender_builds_once_and_hands_out_a_copy(self):
        s = self.stand_in(); a = tr.Reel._lavender(s); a[:] = 0
        s.pal['bg'] = '#000000'                                                  # a second call does not build it again, whatever the palette says now
        b = tr.Reel._lavender(s)
        self.assertGreater(b.mean(), 0); self.assertIsNot(b, s._lav)             # changing what it returned did not change what it keeps
        self.assertEqual(b.tolist(), s._lav.tolist())

    def test_the_kinetic_word_is_the_headlines_big_word_for_0_9_s_from_its_big_t(self):
        s = self.stand_in()
        for t in (1.0, 1.5, 1.89):
            with self.subTest(t=t):
                s.checks.clear(); _, texts, comps = self.drawn(tr.Reel._t7_word, s, canvas(), t, 440)
                self.assertEqual([x[0] for x in texts], ['FIRST']); self.assertEqual(comps[0][:2], (512, 440))
                self.assertEqual(texts[0][1:3], ('intertight:800', 120)); self.assertEqual(texts[0][3], {'fill': '#10102A', 'maxw': 800})

    def test_after_those_0_9_s_it_is_the_word_being_spoken_with_its_comma_and_full_stop_taken_off(self):
        s = self.stand_in()
        for t, want in ((0.1, 'Hello'), (0.5, 'world'), (2.1, 'later')):
            with self.subTest(t=t):
                _, texts, _ = self.drawn(tr.Reel._t7_word, s, canvas(), t, 440); self.assertEqual([x[0] for x in texts], [want])

    def test_with_no_big_word_and_no_spoken_word_nothing_is_drawn_or_checked(self):
        s = self.stand_in()
        for t in (1.95, 2.9, 5.0):                                                # after the big word's 0.9 s (to 1.9), in a gap between spoken words
            with self.subTest(t=t):
                res, texts, comps = self.drawn(tr.Reel._t7_word, s, canvas(), t, 440)
                self.assertIsNone(res); self.assertEqual((texts, comps, s.checks), ([], [], []))

    def test_the_word_pops_in_at_0_85_then_1_06_then_1_0_over_three_frames_from_when_it_starts(self):
        s = self.stand_in()
        for k, want in ((0, 0.85), (1, 1.06), (2, 1.0), (7, 1.0)):
            with self.subTest(frame=k):
                _, _, comps = self.drawn(tr.Reel._t7_word, s, canvas(), 1.0 + (k + 0.5) / 30, 440)
                self.assertEqual(comps[0][2], {'scale': want})
        _, _, comps = self.drawn(tr.Reel._t7_word, s, canvas(), 2.0 + 0.5 / 30, 440)          # a spoken word pops from its own start
        self.assertEqual(comps[0][2], {'scale': 0.85})

    def test_the_kinetic_word_is_checked_against_the_safe_zone_and_the_face_unless_told_not_to(self):
        s = self.stand_in()
        self.drawn(tr.Reel._t7_word, s, canvas(), 1.2, 440); self.drawn(tr.Reel._t7_word, s, canvas(), 1.2, 440, False)
        self.assertEqual(s.checks, [((1, 2, 3, 4), 'kinetic word', 1.2, True), ((1, 2, 3, 4), 'kinetic word', 1.2, False)])

    def test_flash_is_an_accent_coloured_page_with_the_big_word_of_the_headline_at_t0(self):
        s = self.stand_in()
        for t0, want in ((0.6, 'FIRST'), (3.1, 'SECOND')):
            with self.subTest(t0=t0):
                c, texts, comps = self.drawn(tr.Reel.flash, s, t0 + 0.1, t0)
                self.assertEqual((c.shape, c.dtype), ((H, W, 3), np.float32)); self.assertEqual(c[0, 0].tolist(), [124.0, 58.0, 237.0])
                self.assertEqual(c[-1, -1].tolist(), [124.0, 58.0, 237.0])
                self.assertEqual([x[0] for x in texts], [want]); self.assertEqual(texts[0][1:], ('intertight:800', 130, {'maxw': 800}))
                self.assertEqual(comps[0][:2], (512, 960))

    def test_flash_takes_the_word_from_the_headline_at_t0_even_when_that_headline_has_ended_by_the_frame_drawn(self):
        s = self.stand_in(heads=[{'label_t': 0.5, 'until': 0.65, 'big_t': 0.6, 'big': 'GONE'}, {'label_t': 0.65, 'big_t': 0.7, 'big': 'NEXT'}])
        _, texts, _ = self.drawn(tr.Reel.flash, s, 0.7 + 0.5 / 30, 0.55)
        self.assertEqual([x[0] for x in texts], ['GONE'])

    def test_flash_says_now_when_no_headline_has_started_by_t0(self):
        _, texts, _ = self.drawn(tr.Reel.flash, self.stand_in(), 0.3, 0.2)
        self.assertEqual([x[0] for x in texts], ['NOW'])
        _, texts, _ = self.drawn(tr.Reel.flash, self.stand_in(heads=[]), 5.0, 4.9)
        self.assertEqual([x[0] for x in texts], ['NOW'])

    def test_the_flash_word_pops_in_like_the_kinetic_word_and_is_checked_against_the_safe_zone_only(self):
        s = self.stand_in()
        for k, want in ((0, 0.85), (1, 1.06), (2, 1.0), (9, 1.0)):
            with self.subTest(frame=k):
                s.checks.clear(); t = 3.1 + (k + 0.5) / 30
                _, _, comps = self.drawn(tr.Reel.flash, s, t, 3.1)
                self.assertEqual(comps[0][2], {'scale': want}); self.assertEqual(s.checks, [((1, 2, 3, 4), 'flash word', t, False)])


if __name__ == '__main__':
    unittest.main()
