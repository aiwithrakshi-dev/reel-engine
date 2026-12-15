"""Tests for the helpers behind the reference-reel devices in engine/ref_devices.py: the pop-in scale, how a card or badge image is
laid onto the canvas (centred, scaled, clipped at the edges), the slate background, the line wrapping of card titles and the order
in which the cells of a photo grid pop in.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need numpy, OpenCV and Pillow, but no fonts: the devices that draw text (news_stack, badge, prompt_card, and the _card they
use) get Pillow's built-in font in place of Inter Tight, so the tests look at where things are, how many characters are shown and
what colour they are, not at letter shapes; _wrap gets a stand-in font that only has getlength(). Nothing is written to disk. The
canvases are full 1080x1920 float arrays, because _paste clips to the module's W and H.
"""
import os, sys, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import numpy as np
from PIL import Image, ImageFont
import ref_devices as rd

W, H = rd.W, rd.H


def canvas(value=0.0):
    return np.full((H, W, 3), value, np.float32)


def solid(w, h, rgba):
    return np.full((h, w, 4), rgba, np.uint8)


class TenPerCharFont:
    """Stand-in for a PIL font: every character is 10 px wide."""
    def getlength(self, s):
        return 10 * len(s)


class Pop(unittest.TestCase):
    def test_a_device_is_hidden_until_its_start_frame_and_the_start_frame_itself_is_still_0(self):
        self.assertEqual(rd._pop(9, 10), 0.0)
        self.assertEqual(rd._pop(0, 10), 0.0)
        self.assertEqual(rd._pop(10, 10), 0.0)

    def test_it_pops_to_0_62_then_overshoots_to_1_08_then_settles_at_1(self):
        self.assertEqual([rd._pop(f, 10) for f in (11, 12, 13)], [0.62, 1.08, 1.0])

    def test_it_stays_at_1_afterwards(self):
        self.assertEqual(rd._pop(500, 10), 1.0)


class Paste(unittest.TestCase):
    def test_an_opaque_layer_covers_its_own_area_centred_on_the_point(self):
        c = canvas(); rd._paste(c, solid(10, 10, (255, 0, 0, 255)), 100, 100)
        self.assertTrue((c[95:105, 95:105] == (255, 0, 0)).all())
        self.assertEqual(c.sum(), 100 * 255)               # nothing outside that 10 x 10 block, and no other channel
        self.assertEqual(tuple(c[94, 100]), (0, 0, 0))
        self.assertEqual(tuple(c[105, 100]), (0, 0, 0))

    def test_a_half_transparent_layer_is_mixed_with_what_is_under_it(self):
        c = canvas(100.0); rd._paste(c, solid(4, 4, (255, 255, 255, 128)), 50, 50)
        self.assertAlmostEqual(float(c[50, 50, 0]), 100 * (1 - 128 / 255) + 255 * 128 / 255, places=3)
        self.assertEqual(float(c[10, 10, 0]), 100.0)

    def test_a_fully_transparent_layer_changes_nothing(self):
        c = canvas(77.0); rd._paste(c, solid(8, 8, (255, 0, 0, 0)), 50, 50)
        self.assertTrue((c == 77.0).all())

    def test_a_scale_of_zero_or_less_draws_nothing(self):
        for s in (0, 0.0, -1.0):
            c = canvas(); rd._paste(c, solid(10, 10, (255, 0, 0, 255)), 100, 100, s)
            self.assertEqual(c.sum(), 0, s)

    def test_the_scale_resizes_the_layer_about_its_centre(self):
        c = canvas(); rd._paste(c, solid(10, 10, (0, 255, 0, 255)), 100, 100, 2.0)
        self.assertTrue((c[90:110, 90:110] == (0, 255, 0)).all())
        self.assertEqual(c.sum(), 20 * 20 * 255)

    def test_a_layer_hanging_over_the_edge_is_clipped_not_an_error(self):
        c = canvas(); rd._paste(c, solid(10, 10, (255, 0, 0, 255)), 0, 0)
        self.assertTrue((c[0:5, 0:5] == (255, 0, 0)).all())
        self.assertEqual(c.sum(), 5 * 5 * 255)
        c = canvas(); rd._paste(c, solid(10, 10, (255, 0, 0, 255)), W, H)
        self.assertTrue((c[H - 5:, W - 5:] == (255, 0, 0)).all())
        self.assertEqual(c.sum(), 5 * 5 * 255)

    def test_a_layer_wholly_outside_the_canvas_draws_nothing(self):
        for cx, cy in ((-100, -100), (W + 100, 50), (50, H + 100)):
            c = canvas(); rd._paste(c, solid(10, 10, (255, 0, 0, 255)), cx, cy)
            self.assertEqual(c.sum(), 0, (cx, cy))

    def test_a_pillow_image_works_as_well_as_an_array(self):
        c = canvas(); rd._paste(c, Image.new('RGBA', (6, 6), (0, 0, 255, 255)), 40, 40)
        self.assertTrue((c[37:43, 37:43] == (0, 0, 255)).all())
        self.assertEqual(c.sum(), 36 * 255)


class Slate(unittest.TestCase):
    def test_it_replaces_whatever_was_on_the_canvas(self):
        c = canvas(255.0); rd.slate(c)
        self.assertLess(float(c.max()), 60.0)

    def test_it_is_dark_blue_grey_in_the_middle_and_darker_in_the_corners(self):
        c = canvas(); rd.slate(c)
        mid = c[810:830, 530:550].mean(axis=(0, 1)); corner = c[:20, :20].mean(axis=(0, 1))
        for got, want in zip(mid, (23, 27, 33)):
            self.assertAlmostEqual(float(got), want, delta=1.0)
        self.assertTrue((mid - corner > 5).all(), (mid, corner))
        self.assertLess(float(mid[0]), float(mid[1])); self.assertLess(float(mid[1]), float(mid[2]))

    def test_the_vignette_darkens_with_the_distance_from_the_middle_of_the_card(self):
        """Mean colour of 41 x 41 px windows (the seeded noise averages out to about 0.05); the card is centred on (540, 820)."""
        c = canvas(); rd.slate(c)
        want = {(540, 820): (22.7, 26.6, 32.6), (540, 300): (17.6, 20.6, 25.2), (540, 1500): (15.8, 18.6, 22.7),
                (100, 820): (16.2, 19.0, 23.3), (980, 820): (16.3, 19.1, 23.3), (60, 60): (12.0, 14.1, 17.3), (1020, 1860): (9.6, 11.3, 13.8)}
        for (x, y), rgb in want.items():
            got = c[y - 20:y + 21, x - 20:x + 21].mean(axis=(0, 1))
            for g, w in zip(got, rgb):
                self.assertAlmostEqual(float(g), w, delta=0.15, msg=f'window at {(x, y)}: {got}')

    def test_the_noise_is_about_2_2_levels_and_the_same_in_all_three_channels(self):
        c = canvas(); rd.slate(c)
        window = c[800:841, 520:561]
        for ch in range(3):
            self.assertAlmostEqual(float(window[..., ch].std()), 2.25, delta=0.15)
        d = window[..., 2] - window[..., 0]                  # the same noise is added to red and blue, so only the vignette differs
        self.assertLess(float(d.std()), 0.3)

    def test_the_same_seed_gives_the_same_noise_and_another_seed_a_different_one(self):
        a, b, d = canvas(), canvas(), canvas()
        rd.slate(a, seed=3); rd.slate(b, seed=3); rd.slate(d, seed=4)
        self.assertTrue((a == b).all())
        self.assertFalse((a == d).all())


class Wrap(unittest.TestCase):
    f = TenPerCharFont()

    def test_text_that_fits_stays_on_one_line(self):
        self.assertEqual(rd._wrap('one two three', self.f, 1000), ['one two three'])

    def test_it_breaks_at_spaces_when_the_line_would_be_too_wide(self):
        self.assertEqual(rd._wrap('one two three', self.f, 75), ['one two', 'three'])

    def test_a_line_may_be_exactly_as_wide_as_the_limit(self):
        self.assertEqual(rd._wrap('abc def', self.f, 70), ['abc def'])
        self.assertEqual(rd._wrap('abc def', self.f, 69), ['abc', 'def'])

    def test_extra_spaces_and_newlines_are_squeezed_to_single_spaces(self):
        self.assertEqual(rd._wrap('  one \n two  ', self.f, 1000), ['one two'])

    def test_no_text_gives_no_lines(self):
        self.assertEqual(rd._wrap('', self.f, 100), [])
        self.assertEqual(rd._wrap('   ', self.f, 100), [])

    def test_a_word_wider_than_the_limit_in_the_middle_gets_a_line_of_its_own(self):
        self.assertEqual(rd._wrap('a bbbbbbbbbb c', self.f, 50), ['a', 'bbbbbbbbbb', 'c'])

    def test_no_line_is_wider_than_the_limit_unless_it_is_one_long_word(self):
        text = 'the quick brown fox jumps over the lazy dog again and again'
        for maxw in (60, 100, 150, 250):
            for line in rd._wrap(text, self.f, maxw):
                self.assertLessEqual(self.f.getlength(line), maxw, (maxw, line))
            self.assertEqual(' '.join(rd._wrap(text, self.f, maxw)), text)   # nothing lost or reordered


class Card(unittest.TestCase):
    """_card: one news card as an RGBA image. Drawn with PIL's built-in font (the real card fonts are not needed), so the
    tests look at where things are and what colour they are, not at the letter shapes."""
    def setUp(self):
        patch = mock.patch.object(rd, 'font', lambda *a, **k: ImageFont.load_default()); patch.start(); self.addCleanup(patch.stop)

    def red(self, im):
        a = np.asarray(im).astype(int)
        return (abs(a[..., 0] - 0xE3) < 12) & (abs(a[..., 1] - 0x12) < 12) & (abs(a[..., 2] - 0x1B) < 12) & (a[..., 3] > 200)

    def dark(self, im):
        a = np.asarray(im)
        return (a[..., 0] < 60) & (a[..., 3] > 200)

    def test_the_image_is_the_card_plus_40_px_for_the_shadow_and_its_corner_is_clear(self):
        im = rd._card(300, 200, 'Short title', 'Breaking')
        self.assertEqual((im.size, im.mode), ((340, 240), 'RGBA'))
        self.assertEqual(np.asarray(im)[0, 0].tolist(), [0, 0, 0, 0])

    def test_the_card_is_opaque_off_white_away_from_the_text(self):
        a = np.asarray(rd._card(300, 200, 'Short title', 'Breaking'))
        self.assertEqual(a[210, 310].tolist(), [246, 246, 248, 255])      # bottom right, inside the card

    def test_the_shadow_is_offset_down_and_right_and_fades_with_distance(self):
        alpha = np.asarray(rd._card(300, 200, 'Short title', 'Breaking'))[..., 3].astype(int)
        # the card covers x 20..320, y 20..220; the shadow is the same box moved 4 px right and 8 px down, blurred
        self.assertGreater(alpha[221, 150], alpha[230, 150])
        self.assertGreater(alpha[230, 150], alpha[239, 150])
        self.assertGreater(alpha[239, 150], 0)
        self.assertGreater(alpha[221, 150], alpha[19, 150])      # heavier under the card than above it
        self.assertGreater(alpha[120, 321], alpha[120, 19])      # and heavier to the right than to the left

    def test_the_sub_line_is_red_capitals_at_the_top_left_and_nothing_red_is_at_the_top_right_without_new(self):
        red = self.red(rd._card(300, 200, 'Short title', 'Breaking'))
        ys, xs = np.nonzero(red)
        self.assertGreater(red.sum(), 0)
        self.assertTrue((ys.min() >= 36) and (ys.max() < 66) and (xs.min() >= 44), (ys.min(), ys.max(), xs.min()))
        self.assertEqual(red[:, 300 - 70:].sum(), 0)

    def test_new_adds_a_red_sticker_at_the_top_right(self):
        plain, sticker = self.red(rd._card(300, 200, 'Short title', 'Breaking')), self.red(rd._card(300, 200, 'Short title', 'Breaking', new=True))
        self.assertGreater(sticker[:80, 300 - 70:].sum(), 1000)
        self.assertGreater(sticker.sum(), plain.sum())

    def test_the_sub_line_is_set_in_capitals(self):
        self.assertTrue(np.array_equal(self.red(rd._card(300, 200, 'Short title', 'Breaking')), self.red(rd._card(300, 200, 'Short title', 'BREAKING'))))

    def lines(self, mask):
        """How many separate bands of text rows the mask has (the lines are 42 px apart, far more than a glyph is tall)."""
        rows = mask.any(axis=1)
        return int(rows[0]) + int((rows[1:] & ~rows[:-1]).sum())

    def test_the_title_starts_under_the_sub_line_and_a_long_title_wraps_onto_more_lines_inside_the_card(self):
        short = self.dark(rd._card(300, 200, 'Short title', 'Breaking'))
        long = self.dark(rd._card(300, 200, 'A much longer title that has to wrap onto several lines of the card', 'Breaking'))
        self.assertEqual((self.lines(short), self.lines(long)), (1, 2))
        starts = np.flatnonzero(long.any(axis=1) & ~np.concatenate(([False], long.any(axis=1)[:-1])))
        self.assertAlmostEqual(starts[1] - starts[0], 42, delta=6)     # one line step down (glyph tops differ a little)
        for d in (short, long):
            self.assertGreaterEqual(np.nonzero(d)[0].min(), 66)
        self.assertLess(np.nonzero(long)[0].max(), 200 + 20)      # still inside the card


class FaceGrid(unittest.TestCase):
    """Two solid photos in a 3-column grid: box (110, 420, 930, 1100), gap 14, so each cell is 264 x 680 px."""
    box = (110, 420, 930, 1100)

    def setUp(self):
        rd._cache.clear()    # the cell cache is keyed on id(image), which Python may reuse between tests
        self.imgs = [np.full((40, 40, 3), (255, 0, 0), np.uint8), np.full((40, 40, 3), (0, 0, 255), np.uint8)]

    def centre(self, cell):
        return 110 + cell * (264 + 14) + 132, 420 + 340

    def drawn(self, c, cell):
        x, y = self.centre(cell)
        return tuple(c[y, x])

    def test_nothing_is_drawn_before_the_start_frame(self):
        c = canvas(); rd.face_grid(c, self.imgs, 4, 5, box=self.box)
        self.assertEqual(c.sum(), 0)

    def test_the_first_cell_shows_its_photo_in_the_middle_once_it_has_popped_in(self):
        c = canvas(); rd.face_grid(c, self.imgs, 5 + 3, 5, box=self.box)
        self.assertEqual(self.drawn(c, 0), (255, 0, 0))

    def test_cells_pop_in_one_by_one_two_frames_apart_in_reading_order(self):
        c = canvas(); rd.face_grid(c, self.imgs, 5 + 2, 5, box=self.box)      # cell 1 starts now: still scale 0
        self.assertEqual(self.drawn(c, 0), (255, 0, 0))
        self.assertEqual(self.drawn(c, 1), (0, 0, 0))
        c = canvas(); rd.face_grid(c, self.imgs, 5 + 3, 5, box=self.box)      # cell 1 is at 0.62 of its size
        self.assertEqual(self.drawn(c, 1), (0, 0, 255))
        c = canvas(); rd.face_grid(c, self.imgs, 5 + 3, 5, box=self.box, step=4)   # a longer step delays it
        self.assertEqual(self.drawn(c, 1), (0, 0, 0))

    def test_the_cells_sit_side_by_side_with_the_14_px_gap_between_their_frames(self):
        c = canvas(); rd.face_grid(c, self.imgs, 100, 5, box=self.box)
        y = 760
        self.assertEqual(tuple(c[y, 372]), (255, 0, 0))      # right edge of cell 0 (x 110-374)
        self.assertEqual(tuple(c[y, 381]), (0, 0, 0))        # between the two 4 px frames (378-384)
        self.assertEqual(tuple(c[y, 392]), (0, 0, 255))      # left edge of cell 1 (x 388-652)

    def test_three_photos_fill_one_row_that_is_as_tall_as_the_box(self):
        imgs = self.imgs + [np.full((40, 40, 3), (0, 255, 0), np.uint8)]      # exactly one full row of 3: no second row is reserved
        c = canvas(); rd.face_grid(c, imgs, 100, 5, box=self.box)
        x = 242
        self.assertEqual(tuple(c[1090, x]), (255, 0, 0))                # the cell reaches the bottom of the box (y 1100)
        self.assertEqual(tuple(c[430, x]), (255, 0, 0))                 # and the top (y 420)

    def test_a_fourth_photo_starts_a_second_row_and_the_rows_share_the_box_height(self):
        imgs = self.imgs + [np.full((40, 40, 3), (0, 255, 0), np.uint8), np.full((40, 40, 3), (255, 255, 0), np.uint8)]
        c = canvas(); rd.face_grid(c, imgs, 100, 5, box=self.box)       # 2 rows of 333 px (680 - 14 gap), cell 3 is row 1, column 0
        x = 242
        self.assertEqual(tuple(c[586, x]), (255, 0, 0))
        self.assertEqual(tuple(c[750, x]), (255, 0, 0))                 # bottom of row 0 (y 420-753)
        self.assertEqual(tuple(c[760, x]), (0, 0, 0))                   # the gap between the frames (757-763)
        self.assertEqual(tuple(c[770, x]), (255, 255, 0))               # top of row 1 (y 767-1100)
        self.assertEqual(tuple(c[1090, x]), (255, 255, 0))

    def test_cells_stay_inside_the_box_apart_from_their_4_px_white_frame(self):
        c = canvas(); rd.face_grid(c, self.imgs, 100, 5, box=self.box)
        ys, xs = np.nonzero(c.sum(axis=2))
        self.assertGreaterEqual(xs.min(), self.box[0] - 4); self.assertLessEqual(xs.max(), self.box[2] + 4)
        self.assertGreaterEqual(ys.min(), self.box[1] - 4); self.assertLessEqual(ys.max(), self.box[3] + 4)
        self.assertEqual(tuple(c[ys.min(), xs.min() + 20]), (255, 255, 255))      # the frame is white


class TextDevices(unittest.TestCase):
    """badge, prompt_card and news_stack, drawn with Pillow's built-in font. rd._cache is emptied first because it is keyed on the
    text and sizes, not on the font."""
    def setUp(self):
        patch = mock.patch.object(rd, 'font', lambda *a, **k: ImageFont.load_default()); patch.start(); self.addCleanup(patch.stop)
        rd._cache.clear(); self.addCleanup(rd._cache.clear)

    def red(self, c):
        """Boolean mask of the canvas pixels that are the house red."""
        return np.abs(c - np.array(rd.RED, np.float32)).max(axis=2) < 1

    def rows(self, c):
        """(first, last) canvas row with anything drawn on it, or None."""
        r = np.nonzero(c.sum(axis=(1, 2)))[0]
        return (int(r.min()), int(r.max())) if len(r) else None

    def prompt(self, text, f, f0, **kw):
        c = canvas(); rd.prompt_card(c, text, f, f0, **kw); return c


class PromptCard(TextDevices):
    # the blinking cursor is on while (f // 4) is even and the text is not all typed, so frame 4 of these tests is cursor-free
    def test_nothing_is_drawn_before_the_start_frame_but_the_empty_bubble_is_there_on_it(self):
        self.assertEqual(self.prompt('Hello world', 3, 4).sum(), 0)
        c = self.prompt('Hello world', 4, 4)
        self.assertGreater(c.sum(), 0)
        np.testing.assert_allclose(c[740, 512], (29 * 250 / 255, 58 * 250 / 255, 138 * 250 / 255), atol=1)    # dark blue bubble, middle of the box

    def test_it_shows_cps_characters_per_frame(self):
        # frame 4 of a card that starts on frame 3 is one frame in: 2 characters by default, 3 with cps=3
        np.testing.assert_array_equal(self.prompt('Hello world', 4, 3), self.prompt('He', 4, 3))
        np.testing.assert_array_equal(self.prompt('Hello world', 4, 3, cps=3), self.prompt('Hel', 4, 3, cps=3))
        self.assertFalse(np.array_equal(self.prompt('Hello world', 4, 3), self.prompt('Hello world', 4, 3, cps=3)))

    def test_the_cursor_is_a_4_by_33_px_bar_that_blinks_while_typing(self):
        on, off = self.prompt('Hi', 0, 0, cps=0), self.prompt('Hi', 4, 0, cps=0)        # cps=0: nothing is ever typed, so only the blink differs
        ys, xs = np.nonzero((on != off).any(axis=2))
        self.assertEqual((xs.max() - xs.min() + 1, ys.max() - ys.min() + 1), (4, 33))
        self.assertGreater(on.sum(), off.sum())                                        # white on, absent off

    def test_the_cursor_goes_when_all_the_text_is_typed(self):
        np.testing.assert_array_equal(self.prompt('Hi', 1, 0, cps=100), self.prompt('Hi', 4, 0, cps=100))

    def test_the_mention_sits_in_a_red_chip_even_while_it_is_being_typed(self):
        self.assertTrue(self.red(self.prompt('@rakshith', 50, 0)).any())
        self.assertTrue(self.red(self.prompt('@rak', 50, 0)).any())
        self.assertTrue(self.red(self.prompt('@rakshith, hi', 50, 0)).any())             # a comma after the mention does not break it

    def test_other_words_are_not_chipped_and_the_mention_is_a_parameter(self):
        self.assertFalse(self.red(self.prompt('hello world', 50, 0)).any())
        self.assertFalse(self.red(self.prompt('@rakshith', 50, 0, mention='@bob')).any())
        self.assertTrue(self.red(self.prompt('@bob here', 50, 0, mention='@bob')).any())

    def test_the_whole_bubble_moves_with_its_box(self):
        base = self.prompt('Hi', 50, 0, box=(100, 500, 700, 900))
        moved = self.prompt('Hi', 50, 0, box=(150, 600, 750, 1000))                 # 50 px right, 100 px down
        np.testing.assert_array_equal(moved[570:1030, 120:780], base[470:930, 70:730])
        self.assertEqual(base[:470].sum() + moved[:570].sum(), 0)                    # and nothing is drawn above either one


class Badge(TextDevices):
    def badge(self, text, f, f0, **kw):
        c = canvas(); rd.badge(c, text, f, f0, **kw); return c

    def box(self, c):
        ys, xs = np.nonzero(self.red(c)); return xs.min(), xs.max(), ys.min(), ys.max()

    def test_nothing_is_drawn_until_the_frame_after_the_start_frame(self):
        self.assertEqual(self.badge('FREE', 5, 5).sum(), 0)
        self.assertGreater(self.badge('FREE', 6, 5).sum(), 0)

    def test_the_red_body_is_centred_on_cx_cy_once_it_has_popped_in(self):
        x0, x1, y0, y1 = self.box(self.badge('FREE', 8, 5))                          # defaults: (512, 760); the body sits 2 px above the image's middle
        self.assertLessEqual(abs((x0 + x1) / 2 - 512), 3)
        self.assertLessEqual(abs((y0 + y1) / 2 - 760), 4)
        x0, x1, y0, y1 = self.box(self.badge('FREE', 8, 5, cx=300, cy=1000, size=60))
        self.assertLessEqual(abs((x0 + x1) / 2 - 300), 3)
        self.assertLessEqual(abs((y0 + y1) / 2 - 1000), 4)

    def test_longer_text_makes_a_wider_badge(self):
        x0, x1, *_ = self.box(self.badge('FREE', 8, 5)); y0, y1, *_ = self.box(self.badge('FREE FREE', 8, 5))
        self.assertGreater(y1 - y0, x1 - x0)

    def test_the_badge_image_is_cached_by_text_and_size(self):
        self.badge('FREE', 8, 5); self.badge('FREE', 8, 5, size=60)
        self.assertIn(('badge', 'FREE', 120), rd._cache); self.assertIn(('badge', 'FREE', 60), rd._cache)


class NewsStack(TextDevices):
    ITEMS = [('Source A', 'First headline'), ('Source B', 'Second headline'), ('Source C', 'Third')]

    def stack(self, items, f, f0, **kw):
        c = canvas(); rd.news_stack(c, items, f, f0, **kw); return c

    def test_nothing_is_drawn_on_the_start_frame_or_without_items(self):
        self.assertIsNone(self.rows(self.stack(self.ITEMS, 5, 5)))
        self.assertIsNone(self.rows(self.stack([], 50, 5)))

    def test_cards_pop_in_step_frames_apart_so_the_stack_grows_downwards(self):
        first_only = self.rows(self.stack(self.ITEMS[:1], 50, 5))
        self.assertEqual(self.rows(self.stack(self.ITEMS, 8, 5)), first_only)            # card 0 is whole, card 1 starts (still scale 0) on frame 8
        self.assertGreater(self.rows(self.stack(self.ITEMS, 9, 5))[1], first_only[1])    # card 1 is on screen from frame 9, below card 0
        self.assertEqual(self.rows(self.stack(self.ITEMS, 9, 5, step=6)), first_only)    # a longer step holds it back
        two = self.rows(self.stack(self.ITEMS[:2], 50, 5))
        self.assertGreater(self.rows(self.stack(self.ITEMS, 50, 5))[1], two[1])

    def test_the_first_card_starts_at_y0_and_the_stack_moves_with_it(self):
        top = self.rows(self.stack(self.ITEMS[:1], 50, 5))[0]
        self.assertEqual(self.rows(self.stack(self.ITEMS[:1], 50, 5, y0=800))[0], top + 380)


if __name__ == '__main__':
    unittest.main()
