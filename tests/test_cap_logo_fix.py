"""Tests for fix() in engine/cap_logo_fix.py, which paints over the white logo the AI cap sometimes grows on its crown.

Run from the repo root:
    python3 -m unittest discover -s tests -v

Needs numpy and OpenCV only. The frames are synthetic 1080x1920 BGR arrays: a dark-grey crown (the person's matte), a red brim
under it and, where a test wants one, a white patch. No video is read and nothing is written to disk; the command-line part of
the script is not run.
"""
import os, sys, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import cv2
import numpy as np
import cap_logo_fix as clf

DARK = (60, 60, 60)        # crown colour: value 60, no saturation
WHITE = (255, 255, 255)
RED = (0, 0, 200)          # BGR red, well inside fix()'s red test (hue, saturation > 90, value > 70)
SUB = (slice(380, 700), slice(250, 800))   # the box fix() inspects


def scene(brim=True):
    """Dark frame with the person's matte over y 400-690, x 300-750 and (when `brim`) a red brim at y 600-690."""
    f = np.full((1920, 1080, 3), DARK, np.uint8)
    al = np.zeros((1920, 1080), np.uint8); al[400:690, 300:750] = 255
    if brim: f[600:690, 300:750] = RED
    return f, al


def patch(f, y0, y1, x0, x1, colour=WHITE):
    f[y0:y1, x0:x1] = colour
    return f


def hsv_of(bgr):
    return tuple(int(x) for x in cv2.cvtColor(np.uint8([[list(bgr)]]), cv2.COLOR_BGR2HSV)[0, 0])


class WhatFixReturns(unittest.TestCase):
    def test_a_clean_crown_comes_back_as_the_same_frame_with_a_count_of_zero(self):
        f, al = scene(); out, n = clf.fix(f, al)
        self.assertIs(out, f)
        self.assertEqual(n, 0)

    def test_the_count_is_the_number_of_logo_pixels(self):
        f, al = scene(); patch(f, 450, 500, 400, 500)             # 50 x 100
        out, n = clf.fix(f, al)
        self.assertEqual(n, 5000)

    def test_a_logo_over_the_threshold_is_painted_crown_grey(self):
        f, al = scene(); patch(f, 450, 500, 400, 500)
        out, n = clf.fix(f, al)
        centre = out[460:490, 410:490].astype(int)
        self.assertLessEqual(np.abs(centre - 60).max(), 3)        # the white 255 is gone, back to the crown's 60
        self.assertEqual(out.dtype, np.uint8)

    def test_the_input_frame_is_not_changed(self):
        f, al = scene(); patch(f, 450, 500, 400, 500); before = f.copy()
        out, n = clf.fix(f, al)
        self.assertIsNot(out, f)
        self.assertTrue(np.array_equal(f, before))

    def test_pixels_far_from_the_logo_are_left_alone(self):
        f, al = scene(); patch(f, 450, 500, 400, 500)
        out, n = clf.fix(f, al)
        self.assertTrue(np.array_equal(out[:380], f[:380]))                  # above the inspected box
        self.assertTrue(np.array_equal(out[600:], f[600:]))                  # the brim and below
        self.assertTrue(np.array_equal(out[380:700, :250], f[380:700, :250]))  # left of the box
        self.assertTrue(np.array_equal(out[420:440, 600:700], f[420:440, 600:700]))  # crown away from the patch

    def test_the_brim_stays_red(self):
        f, al = scene(); patch(f, 450, 500, 400, 500)
        out, n = clf.fix(f, al)
        self.assertTrue(np.array_equal(out[600:690, 300:750], f[600:690, 300:750]))

    def test_a_logo_under_the_threshold_is_counted_but_not_painted(self):
        f, al = scene(); patch(f, 450, 460, 400, 420)             # 200 px, below the default 250
        out, n = clf.fix(f, al)
        self.assertEqual(n, 200)
        self.assertIs(out, f)

    def test_the_threshold_is_an_argument(self):
        f, al = scene(); patch(f, 450, 460, 400, 420)
        out, n = clf.fix(f, al, thr=200)                           # n >= thr paints
        self.assertEqual(n, 200)
        self.assertIsNot(out, f)
        self.assertLessEqual(abs(int(out[455, 410, 0]) - 60), 3)

    def test_a_count_one_under_the_threshold_is_not_painted(self):
        f, al = scene(); patch(f, 450, 453, 400, 483)             # 3 x 83 = 249 px
        out, n = clf.fix(f, al)
        self.assertEqual(n, 249)
        self.assertIs(out, f)

    def test_a_count_exactly_at_the_threshold_is_painted(self):
        f, al = scene(); patch(f, 450, 460, 400, 425)             # 250 px
        out, n = clf.fix(f, al)
        self.assertEqual(n, 250)
        self.assertIsNot(out, f)


class WhatCountsAsLogo(unittest.TestCase):
    def test_blobs_under_60_pixels_are_ignored(self):
        f, al = scene()
        for k in range(10): patch(f, 420, 427, 320 + 30 * k, 327 + 30 * k)   # ten 7 x 7 = 49 px specks
        out, n = clf.fix(f, al)
        self.assertEqual(n, 0)
        self.assertIs(out, f)

    def test_a_blob_of_59_pixels_is_ignored(self):
        f, al = scene(); patch(f, 450, 451, 400, 459)             # one row of 59 px
        out, n = clf.fix(f, al, thr=1)
        self.assertEqual(n, 0)

    def test_a_blob_of_exactly_60_pixels_counts(self):
        f, al = scene(); patch(f, 450, 460, 400, 406)             # 60 px
        out, n = clf.fix(f, al, thr=1)
        self.assertEqual(n, 60)

    def test_bright_pixels_outside_the_person_matte_are_ignored(self):
        f, al = scene(); patch(f, 450, 500, 100, 200)             # x 100-200 is not matte
        out, n = clf.fix(f, al)
        self.assertEqual(n, 0)

    def test_pixels_at_the_matte_threshold_are_not_the_person(self):
        f, al = scene(); al[400:690, 300:750] = 140               # 140 is not above 140
        patch(f, 450, 500, 400, 500)
        out, n = clf.fix(f, al)
        self.assertEqual(n, 0)
        al[400:690, 300:750] = 141
        out, n = clf.fix(f, al)
        self.assertEqual(n, 5000)

    def test_only_the_box_y_380_700_x_250_800_is_inspected(self):
        f = np.full((1920, 1080, 3), DARK, np.uint8)
        al = np.zeros((1920, 1080), np.uint8); al[300:690, 100:900] = 255   # the matte reaches out past the box on three sides
        f[600:690, 100:900] = RED
        patch(f, 450, 500, 100, 240); patch(f, 450, 500, 810, 900)         # left and right of the box
        patch(f, 310, 375, 400, 500)                                      # above it
        out, n = clf.fix(f, al)
        self.assertEqual(n, 0)
        patch(f, 450, 500, 245, 290); patch(f, 450, 500, 760, 805)        # across the left (x 250) and right (x 800) edges: 40 x 50 inside each
        patch(f, 378, 420, 400, 500)                                      # across the top edge: only y 383 (3 px below y 380) to 419 count
        out, n = clf.fix(f, al)
        self.assertEqual(n, 2000 + 2000 + 37 * 100)

    def test_a_brim_that_starts_at_the_top_of_the_box_leaves_no_crown(self):
        f = np.full((1920, 1080, 3), DARK, np.uint8)
        al = np.zeros((1920, 1080), np.uint8); al[300:690, 300:750] = 255   # the matte already covers the top row of the box
        f[380:690, 300:750] = RED                                         # and the red starts on that row
        patch(f, 450, 500, 400, 500)
        out, n = clf.fix(f, al)
        self.assertEqual(n, 0)
        self.assertIs(out, f)

    def test_the_first_three_rows_under_the_top_of_the_matte_are_not_crown(self):
        f, al = scene(); patch(f, 400, 403, 400, 500)             # rows 400-402 of the matte
        out, n = clf.fix(f, al, thr=1)
        self.assertEqual(n, 0)
        patch(f, 403, 405, 400, 500)                              # rows 403-404 are crown
        out, n = clf.fix(f, al, thr=1)
        self.assertEqual(n, 2 * 100)

    def test_white_within_16_px_of_the_red_brim_is_not_logo(self):
        f, al = scene(); patch(f, 584, 591, 400, 500)             # 9-16 px above the brim, the last crown rows
        out, n = clf.fix(f, al, thr=1)
        self.assertEqual(n, 0)

    def test_white_17_px_from_the_red_brim_is_logo(self):
        f, al = scene(); patch(f, 580, 584, 400, 500)             # rows 580-583 are 17-20 px above the brim at y 600
        out, n = clf.fix(f, al, thr=1)
        self.assertEqual(n, 4 * 100)

    def test_without_a_red_brim_the_crown_is_80_px_deep(self):
        f, al = scene(brim=False); patch(f, 450, 500, 400, 500)   # the matte starts at y 400, so the crown ends before y 480
        out, n = clf.fix(f, al)
        self.assertEqual(n, 30 * 100)                             # rows 450-479 only

    def test_coloured_bright_pixels_are_not_logo(self):
        f, al = scene(); patch(f, 450, 500, 400, 500, colour=(255, 200, 100))   # bright but saturated (S about 150)
        out, n = clf.fix(f, al)
        self.assertEqual(n, 0)

    def test_dim_pixels_are_not_logo(self):
        f, al = scene(); patch(f, 450, 500, 400, 500, colour=(120, 120, 120))   # value 120 is not above 120
        out, n = clf.fix(f, al)
        self.assertEqual(n, 0)
        patch(f, 450, 500, 400, 500, colour=(121, 121, 121))
        out, n = clf.fix(f, al)
        self.assertEqual(n, 5000)


class WhatCountsAsRed(unittest.TestCase):
    """The brim is found by colour (OpenCV hue below 9 or above 168, saturation above 90, value above 70). A column with no red has a
    crown 80 px deep, so a 50 px tall patch from y 450 counts 30 rows (3000 px) without a brim and all 50 (5000 px) with one."""
    def count(self, brim_colour):
        f, al = scene(brim=False); f[600:690, 300:750] = brim_colour; patch(f, 450, 500, 400, 500)
        return clf.fix(f, al, thr=1)[1]

    def check(self, colour, hsv, is_red):
        self.assertEqual(hsv_of(colour), hsv)                     # the test colour really has this hue, saturation and value
        self.assertEqual(self.count(colour), 5000 if is_red else 3000, (colour, hsv))

    def test_hue_8_is_red_and_hue_9_is_not(self):
        self.check((0, 53, 200), (8, 255, 200), True)
        self.check((0, 60, 200), (9, 255, 200), False)

    def test_hue_169_is_red_and_hue_168_is_not(self):
        self.check((73, 0, 200), (169, 255, 200), True)
        self.check((80, 0, 200), (168, 255, 200), False)

    def test_saturation_91_is_red_and_90_is_not(self):
        self.check((164, 164, 255), (0, 91, 255), True)
        self.check((165, 165, 255), (0, 90, 255), False)

    def test_value_71_is_red_and_70_is_not(self):
        self.check((0, 0, 71), (0, 255, 71), True)
        self.check((0, 0, 70), (0, 255, 70), False)

    def test_a_blue_brim_is_not_red(self):
        self.assertEqual(self.count((200, 0, 0)), 3000)


class WhatCountsAsBrightAndUnsaturated(unittest.TestCase):
    def count(self, colour):
        f, al = scene(); patch(f, 450, 500, 400, 500, colour=colour)
        return clf.fix(f, al, thr=1)[1]

    def test_saturation_79_is_logo_and_80_is_not(self):
        self.assertEqual(hsv_of((138, 138, 200))[1:], (79, 200)); self.assertEqual(self.count((138, 138, 200)), 5000)
        self.assertEqual(hsv_of((137, 137, 200))[1:], (80, 200)); self.assertEqual(self.count((137, 137, 200)), 0)

    def test_dark_means_value_below_110(self):
        f = np.full((1920, 1080, 3), (115, 115, 115), np.uint8)    # a crown that is neither dark nor logo
        al = np.zeros((1920, 1080), np.uint8); al[400:690, 300:750] = 255
        f[600:690, 300:750] = RED
        patch(f, 450, 500, 400, 500)                              # the logo
        patch(f, 520, 530, 600, 620, colour=(110, 110, 110))      # 200 pixels of value 110: not dark enough to sample
        out, n = clf.fix(f, al)
        self.assertIs(out, f)
        patch(f, 520, 530, 600, 620, colour=(109, 109, 109))      # value 109 is
        out, n = clf.fix(f, al)
        self.assertIsNot(out, f)
        self.assertLessEqual(abs(int(out[470, 450, 0]) - 109), 3)


class WhenNothingCanBeSampled(unittest.TestCase):
    def test_a_crown_with_no_dark_pixels_is_returned_unchanged(self):
        f = np.full((1920, 1080, 3), (200, 200, 200), np.uint8)    # an all-bright crown: nothing to take the colour from
        al = np.zeros((1920, 1080), np.uint8); al[400:690, 300:750] = 255
        f[600:690, 300:750] = RED
        out, n = clf.fix(f, al)
        self.assertGreater(n, 250)
        self.assertIs(out, f)

    def test_fewer_than_200_dark_pixels_is_not_enough(self):
        f = np.full((1920, 1080, 3), (115, 115, 115), np.uint8)    # value 115: neither dark (below 110) nor logo (above 120)
        al = np.zeros((1920, 1080), np.uint8); al[400:690, 300:750] = 255
        f[600:690, 300:750] = RED
        patch(f, 450, 500, 400, 500)                              # the logo, 5000 px
        patch(f, 520, 521, 500, 699, colour=DARK)                 # 199 dark pixels, well away from the logo
        out, n = clf.fix(f, al)
        self.assertEqual(n, 5000)
        self.assertIs(out, f)
        patch(f, 520, 521, 500, 700, colour=DARK)                 # 200 dark pixels
        out, n = clf.fix(f, al)
        self.assertIsNot(out, f)
        self.assertLessEqual(abs(int(out[470, 450, 0]) - 60), 3)  # painted with the dark colour

    def test_dark_pixels_next_to_the_logo_do_not_count(self):
        f = np.full((1920, 1080, 3), (115, 115, 115), np.uint8)
        al = np.zeros((1920, 1080), np.uint8); al[400:690, 300:750] = 255
        f[600:690, 300:750] = RED
        patch(f, 450, 500, 400, 500)
        patch(f, 450, 500, 500, 504, colour=DARK)                 # 4 columns right beside the logo, inside its 9 x 9 growth
        patch(f, 520, 521, 500, 600, colour=DARK)                 # 100 dark pixels away from it
        out, n = clf.fix(f, al)
        self.assertIs(out, f)                                     # 100 + 0 usable pixels, not 300


class WhatTheRepairLooksLike(unittest.TestCase):
    def test_the_crown_keeps_a_trace_of_its_texture(self):
        f, al = scene(); patch(f, 450, 500, 400, 500)
        for x in range(400, 500, 2): f[450:500, x] = (200, 200, 200)   # a logo of alternating 255 and 200 columns (both count)
        out, n = clf.fix(f, al)
        self.assertEqual(n, 5000)
        a, b = int(out[475, 440, 0]), int(out[475, 441, 0])
        self.assertTrue(5 <= abs(a - b) <= 11, (a, b))             # about +-4 around the crown colour: 15 % of the stripes' detail
        self.assertLessEqual(abs((a + b) / 2 - 60), 3)

if __name__ == '__main__':
    unittest.main()
