"""Tests for the pure helpers in tools/safe_zone_check.py: the positive-number argument check and the overlay drawn on
each frame of the contact sheet.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and Pillow (what safe_zone_check.py already imports): no video, ffmpeg or ffprobe, and nothing is
written. The overlay is what Rakshith checks every frame against, so its boxes must be where the rulebook puts them
(safe zone x 65-960, y 270-1250) and must agree with the safe zone the caption engine uses.
"""
import argparse, os, sys, unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import safe_zone_check as sz
import captions

BLACK = np.zeros((sz.H, sz.W, 3), np.uint8)


class AboveZero(unittest.TestCase):
    def test_positive_numbers_pass_as_the_given_type(self):
        self.assertEqual(sz.above_zero(float)('12'), 12.0)
        self.assertIsInstance(sz.above_zero(float)('12'), float)
        self.assertEqual(sz.above_zero(int)('6'), 6)
        self.assertIsInstance(sz.above_zero(int)('6'), int)

    def test_zero_and_negative_are_rejected_with_the_value_in_the_message(self):
        for kind, bad in ((float, '0'), (float, '-1.5'), (int, '0'), (int, '-3')):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad) as cm:
                sz.above_zero(kind)(bad)
            self.assertIn(bad, str(cm.exception))

    def test_a_non_number_is_a_valueerror_which_argparse_reports(self):
        with self.assertRaises(ValueError):
            sz.above_zero(int)('six')

    def test_argparse_names_the_type_in_its_own_message(self):
        # argparse says "invalid <type.__name__> value"; without the renaming it would say "invalid check value"
        self.assertEqual(sz.above_zero(float).__name__, 'float')
        self.assertEqual(sz.above_zero(int).__name__, 'int')


class Constants(unittest.TestCase):
    def test_safe_zone_is_the_rulebooks(self):
        self.assertEqual(sz.SAFE, (65, 270, 960, 1250))

    def test_safe_zone_agrees_with_the_caption_engine(self):
        self.assertEqual(sz.SAFE, captions.SAFE)

    def test_grid_crop_is_three_by_four_and_centred(self):
        x0, y0, x1, y1 = sz.GRID
        self.assertEqual((x1 - x0) * 4, (y1 - y0) * 3)
        self.assertEqual(y0, sz.H - y1)


class Overlay(unittest.TestCase):
    def setUp(self):
        self.out = np.asarray(sz.overlay(BLACK))

    def test_returns_an_rgb_frame_of_the_same_size(self):
        self.assertEqual(self.out.shape, BLACK.shape)
        self.assertEqual(self.out.dtype, np.uint8)

    def test_the_safe_box_is_outlined_in_green(self):
        x0, y0, x1, y1 = sz.SAFE
        for y, x in ((y0 + 2, 500), (y1 - 3, 500), (700, x0 + 2), (700, x1 - 3)):
            self.assertEqual(tuple(self.out[y, x]), (0, 255, 0), (y, x))

    def test_inside_the_safe_box_the_picture_is_untouched(self):
        x0, y0, x1, y1 = sz.SAFE
        self.assertTrue(np.array_equal(self.out[y0 + 20:y1 - 20, x0 + 20:x1 - 20], BLACK[y0 + 20:y1 - 20, x0 + 20:x1 - 20]))

    def test_the_outer_margins_get_a_red_tint(self):
        self.assertEqual(tuple(self.out[100, 500]), (55, 0, 0))     # above the box
        self.assertEqual(tuple(self.out[1700, 500]), (55, 0, 0))    # below it
        self.assertEqual(tuple(self.out[700, 20]), (55, 0, 0))      # left of it
        self.assertEqual(tuple(self.out[700, 1040]), (55, 0, 0))    # right of it

    def test_the_grid_crop_edge_is_drawn_in_cyan(self):
        r, g, b = (int(v) for v in self.out[sz.GRID[1] + 1, 500])
        self.assertEqual(r, 0)
        self.assertAlmostEqual(g, 172, delta=1)
        self.assertEqual(b, 200)

    def test_the_input_frame_is_not_modified(self):
        img = np.full((sz.H, sz.W, 3), 90, np.uint8)
        sz.overlay(img)
        self.assertTrue((img == 90).all())


if __name__ == '__main__':
    unittest.main()
