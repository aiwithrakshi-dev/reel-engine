"""Tests for the pure helpers in tools/hook_preview.py: the --face and --seg argument checks and the corner label.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need what hook_preview.py imports (NumPy, Pillow and OpenCV, plus engine/hooks.py): no media, models or ffmpeg,
and nothing is written. The argument checks matter because a bad value used to surface only after ffmpeg had started
writing --out; they must fail at parse time, with a message that names the value.
"""
import argparse, contextlib, io, os, sys, unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import hook_preview as hp


def parser():
    """A parser with the two checks wired up exactly as main() does, defaults included."""
    ap = argparse.ArgumentParser(prog='hook_preview')
    ap.add_argument('--face', type=hp.xy, default='540,760')
    ap.add_argument('--seg', type=hp.frame_count, default=66)
    return ap


def parse_error(test, argv):
    """Parse argv, expect argparse to reject it (exit code 2), and return what it printed to stderr."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), test.assertRaises(SystemExit) as cm:
        parser().parse_args(argv)
    test.assertEqual(cm.exception.code, 2)
    return err.getvalue()


class FaceCentre(unittest.TestCase):
    def test_x_comma_y_gives_two_ints(self):
        self.assertEqual(hp.xy('530,840'), (530, 840))
        self.assertEqual(hp.xy('0,0'), (0, 0))

    def test_spaces_around_the_numbers_are_fine(self):
        self.assertEqual(hp.xy('530, 840'), (530, 840))

    def test_a_single_number_is_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            hp.xy('530')

    def test_three_numbers_are_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            hp.xy('530,840,1')

    def test_x_instead_of_comma_and_words_are_rejected(self):
        for bad in ('530x840', 'left,right', '', ','):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad):
                hp.xy(bad)

    def test_the_message_quotes_the_value_and_shows_an_example(self):
        with self.assertRaises(argparse.ArgumentTypeError) as cm:
            hp.xy('530x840')
        self.assertIn("'530x840'", str(cm.exception))
        self.assertIn('540,760', str(cm.exception))


class FrameCount(unittest.TestCase):
    def test_a_positive_whole_number_passes(self):
        self.assertEqual(hp.frame_count('66'), 66)
        self.assertEqual(hp.frame_count('1'), 1)

    def test_zero_and_negative_are_rejected(self):
        for bad in ('0', '-3'):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad):
                hp.frame_count(bad)

    def test_not_a_whole_number_is_a_valueerror_which_argparse_reports(self):
        for bad in ('abc', '1.5', ''):
            with self.assertRaises(ValueError, msg=bad):
                hp.frame_count(bad)


class WiredIntoArgparse(unittest.TestCase):
    def test_defaults_go_through_the_same_checks(self):
        a = parser().parse_args([])
        self.assertEqual(a.face, (540, 760))
        self.assertEqual(a.seg, 66)

    def test_good_values_are_parsed(self):
        a = parser().parse_args(['--face', '530,840', '--seg', '30'])
        self.assertEqual((a.face, a.seg), ((530, 840), 30))

    def test_a_bad_face_stops_at_parse_time_and_names_the_value(self):
        self.assertIn("'530'", parse_error(self, ['--face', '530']))

    def test_a_bad_frame_count_stops_at_parse_time(self):
        self.assertIn('at least 1', parse_error(self, ['--seg', '0']))
        self.assertIn('invalid', parse_error(self, ['--seg', 'abc']))


class Label(unittest.TestCase):
    def test_returns_a_uint8_frame_of_the_same_shape(self):
        img = np.full((1920, 1080, 3), 200, np.uint8)
        out = hp.label(img, 'neg_flash  ·  high')
        self.assertEqual(out.shape, img.shape)
        self.assertEqual(out.dtype, np.uint8)

    def test_only_the_bottom_left_corner_is_touched(self):
        img = np.full((1920, 1080, 3), 200, np.uint8)
        out = hp.label(img, 'red_wipe')
        self.assertTrue(np.array_equal(out[:1700], img[:1700]))          # nothing above the label box
        self.assertTrue(np.array_equal(out[:, 700:], img[:, 700:]))      # a short label stays well left of x 700
        self.assertFalse(np.array_equal(out[1700:1820, :700], img[1700:1820, :700]))

    def test_the_input_frame_is_not_modified(self):
        img = np.full((1920, 1080, 3), 200, np.uint8)
        hp.label(img, 'red_wipe')
        self.assertTrue((img == 200).all())


if __name__ == '__main__':
    unittest.main()
