"""Tests for the pure helpers in tools/hook_preview.py: the --face and --seg argument checks, the corner label and how
read_frames reports an ffmpeg that is missing, fails or finds nothing.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need what hook_preview.py imports (NumPy, Pillow and OpenCV, plus engine/hooks.py): no media, models or ffmpeg
(read_frames gets a fake subprocess.run), and nothing is written. The argument checks matter because a bad value used to surface only after ffmpeg had started
writing --out; they must fail at parse time, with a message that names the value.
"""
import argparse, contextlib, io, os, subprocess, sys, tempfile, unittest
from unittest import mock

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


class ReadFrames(unittest.TestCase):
    """read_frames(path, start, n): the one ffmpeg call of the tool. Each way it can go wrong must stop with a message that says
    what to do, not a traceback; the frames themselves come from a fake ffmpeg that answers with raw RGB bytes."""
    FRAME = 1080 * 1920 * 3

    def fake(self, returncode=0, stdout=b'', stderr=b''):
        return mock.patch.object(hp.subprocess, 'run', return_value=subprocess.CompletedProcess([], returncode, stdout, stderr))

    def test_the_frames_come_back_as_an_n_by_1920_by_1080_by_3_uint8_array(self):
        with self.fake(stdout=bytes(2 * self.FRAME)):
            frames = hp.read_frames('reel.mp4', 0.25, 2)
        self.assertEqual((frames.shape, frames.dtype), ((2, 1920, 1080, 3), np.uint8))

    def test_ffmpeg_is_asked_for_n_frames_from_start_at_60_fps_and_1080_by_1920(self):
        with self.fake(stdout=bytes(self.FRAME)) as run:
            hp.read_frames('reel.mp4', 0.25, 1)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], 'ffmpeg')
        self.assertEqual(cmd[cmd.index('-ss') + 1], '0.25'); self.assertEqual(cmd[cmd.index('-i') + 1], 'reel.mp4')
        self.assertEqual(cmd[cmd.index('-vf') + 1], 'fps=60,scale=1080:1920'); self.assertEqual(cmd[cmd.index('-frames:v') + 1], '1')

    def test_a_missing_ffmpeg_points_to_doctor(self):
        with mock.patch.object(hp.subprocess, 'run', side_effect=FileNotFoundError('ffmpeg')), self.assertRaises(SystemExit) as cm:
            hp.read_frames('reel.mp4', 0, 1)
        self.assertIn('ffmpeg is not installed', str(cm.exception)); self.assertIn('doctor.py', str(cm.exception))

    def test_a_failing_ffmpeg_gives_its_own_message_with_the_file_name(self):
        with self.fake(returncode=1, stderr=b'reel.mp4: No such file or directory\n'), self.assertRaises(SystemExit) as cm:
            hp.read_frames('reel.mp4', 0, 1)
        self.assertEqual(str(cm.exception), 'cannot read reel.mp4: reel.mp4: No such file or directory')

    def test_a_failing_ffmpeg_with_no_message_gives_its_exit_code(self):
        with self.fake(returncode=69), self.assertRaises(SystemExit) as cm:
            hp.read_frames('reel.mp4', 0, 1)
        self.assertEqual(str(cm.exception), 'cannot read reel.mp4: ffmpeg exit 69')

    def test_no_frames_at_all_says_start_may_be_past_the_end(self):
        with self.fake(stdout=b''), self.assertRaises(SystemExit) as cm:
            hp.read_frames('reel.mp4', 99, 1)
        self.assertIn('no frames in reel.mp4 from 99 s on', str(cm.exception)); self.assertIn('--start', str(cm.exception))


class OutFolder(unittest.TestCase):
    """main() checks that the --out folder exists before it reads a frame: ffmpeg does not make folders, and the pipe to it broke later."""
    def run_main(self, out):
        err = io.StringIO()
        with mock.patch.object(sys, 'argv', ['hook_preview.py', 'reel.mp4', '--out', out]), \
             mock.patch.object(hp, 'read_frames', side_effect=RuntimeError('reached read_frames')) as rf, \
             contextlib.redirect_stderr(err):
            try: hp.main()
            except SystemExit as e: return e.code, err.getvalue(), rf.called
            except RuntimeError: return None, err.getvalue(), rf.called

    def test_a_missing_out_folder_is_named_and_nothing_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            gone = os.path.join(tmp, 'nodir', 'x.mp4')
            code, err, read = self.run_main(gone)
        self.assertEqual((code, read), (2, False))
        self.assertIn(f'--out {gone}', err); self.assertIn(os.path.join(tmp, 'nodir'), err); self.assertIn('does not exist', err)

    def test_an_existing_folder_and_a_bare_file_name_go_on_to_read_the_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            for out in (os.path.join(tmp, 'x.mp4'), 'x.mp4'):
                with self.subTest(out=out):
                    self.assertEqual(self.run_main(out), (None, '', True))


if __name__ == '__main__':
    unittest.main()
