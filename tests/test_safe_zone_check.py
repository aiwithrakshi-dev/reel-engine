"""Tests for tools/safe_zone_check.py: the positive-number argument check, the overlay drawn on each frame of the contact sheet,
probe() and frames(), the two places that run ffprobe / ffmpeg, and how main() pages the frames into sheets.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and Pillow (what safe_zone_check.py already imports): no video, ffmpeg or ffprobe (probe and frames get
fake subprocess calls; main() gets fake probe and frames), and nothing is written outside a temporary folder. The overlay is what Rakshith checks every frame against, so its boxes must be where the rulebook puts them
(safe zone x 65-960, y 270-1250) and must agree with the safe zone the caption engine uses.
"""
import argparse, contextlib, io, json, os, subprocess, sys, tempfile, unittest
from unittest import mock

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

    def test_nan_and_infinity_are_rejected_not_passed_on_to_ffmpeg(self):
        for bad in ('nan', 'inf', '-inf', 'NaN', 'Infinity'):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad) as cm:
                sz.above_zero(float)(bad)
            self.assertIn(bad, str(cm.exception)); self.assertIn('finite number above 0', str(cm.exception))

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


class Probe(unittest.TestCase):
    """probe(): ffprobe's JSON for the first video stream. A file it cannot read, or one with no video, ends the run with one
    line instead of a traceback."""
    def run_probe(self, returncode=0, stdout='', stderr=''):
        done = subprocess.CompletedProcess([], returncode, stdout, stderr)
        return mock.patch.object(sz.subprocess, 'run', return_value=done)

    def test_the_parsed_json_comes_back_and_ffprobe_is_asked_for_the_first_video_stream(self):
        info = {'streams': [{'width': 1080, 'height': 1920, 'r_frame_rate': '60/1'}], 'format': {'duration': '12.5'}}
        with self.run_probe(stdout=json.dumps(info)) as run:
            self.assertEqual(sz.probe('reel.mp4'), info)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], 'ffprobe'); self.assertEqual(cmd[cmd.index('-select_streams') + 1], 'v:0'); self.assertEqual(cmd[-1], 'reel.mp4')
        self.assertTrue(run.call_args.kwargs['text'])

    def test_a_file_ffprobe_cannot_read_is_reported_with_its_message(self):
        with self.run_probe(returncode=1, stderr='nope.mp4: No such file or directory\n'), self.assertRaises(SystemExit) as cm:
            sz.probe('nope.mp4')
        self.assertEqual(str(cm.exception), 'cannot read nope.mp4: nope.mp4: No such file or directory')

    def test_without_a_message_the_exit_code_is_given(self):
        with self.run_probe(returncode=7), self.assertRaises(SystemExit) as cm:
            sz.probe('reel.mp4')
        self.assertEqual(str(cm.exception), 'cannot read reel.mp4: ffprobe exit 7')

    def test_a_missing_ffprobe_is_one_line_naming_the_tool_not_a_traceback(self):
        with mock.patch.object(sz.subprocess, 'run', side_effect=FileNotFoundError(2, 'No such file', 'ffprobe')), \
                self.assertRaises(SystemExit) as cm:
            sz.probe('reel.mp4')
        self.assertIn('ffprobe is not installed', str(cm.exception))

    def test_a_file_without_a_video_stream_is_reported(self):
        with self.run_probe(stdout='{"streams": [], "format": {}}'), self.assertRaises(SystemExit) as cm:
            sz.probe('song.mp3')
        self.assertEqual(str(cm.exception), 'song.mp3 has no video stream')


class Frames(unittest.TestCase):
    """frames(): raw RGB read from ffmpeg's pipe, one 1080 x 1920 array per frame, ending at the first short read."""
    FRAME = sz.W * sz.H * 3

    def popen(self, data):
        proc = mock.Mock(); proc.stdout = io.BytesIO(data)
        return mock.patch.object(sz.subprocess, 'Popen', return_value=proc), proc

    def test_each_whole_frame_is_yielded_as_a_1920_by_1080_rgb_array(self):
        data = bytes([10]) * self.FRAME + bytes([20]) * self.FRAME
        patch, proc = self.popen(data)
        with patch:
            got = list(sz.frames('reel.mp4', 12))
        self.assertEqual([(f.shape, f.dtype) for f in got], [((1920, 1080, 3), np.uint8)] * 2)
        self.assertEqual([int(f[0, 0, 0]) for f in got], [10, 20])
        proc.wait.assert_called_once()                                       # ffmpeg is waited for once the pipe is drained

    def test_the_pipe_is_closed_when_the_frames_run_out_and_also_when_there_are_none(self):
        # an unclosed pipe is a ResourceWarning on every run (python3 -W error::ResourceWarning turns it into a failure)
        for data in (bytes(self.FRAME) * 2, b''):
            patch, proc = self.popen(data)
            with patch:
                list(sz.frames('reel.mp4', 12))
            self.assertTrue(proc.stdout.closed, len(data))

    def test_a_caller_that_stops_reading_early_still_closes_the_pipe_and_waits_for_ffmpeg(self):
        patch, proc = self.popen(bytes(self.FRAME) * 3)
        with patch:
            gen = sz.frames('reel.mp4', 12)
            next(gen); gen.close()
        self.assertTrue(proc.stdout.closed)
        proc.wait.assert_called_once()

    def test_a_missing_ffmpeg_is_one_line_naming_the_tool_not_a_traceback(self):
        with mock.patch.object(sz.subprocess, 'Popen', side_effect=FileNotFoundError(2, 'No such file', 'ffmpeg')), \
                self.assertRaises(SystemExit) as cm:
            list(sz.frames('reel.mp4', 12))
        self.assertIn('ffmpeg is not installed', str(cm.exception))

    def test_a_short_read_at_the_end_is_dropped_not_padded(self):
        patch, _ = self.popen(bytes(self.FRAME) + bytes(1000))
        with patch:
            self.assertEqual(len(list(sz.frames('reel.mp4', 12))), 1)

    def test_a_file_ffmpeg_cannot_decode_gives_no_frames(self):
        patch, _ = self.popen(b'')
        with patch:
            self.assertEqual(list(sz.frames('broken.mp4', 12)), [])

    def test_ffmpeg_is_asked_for_the_given_fps_scaled_to_1080_by_1920_rgb24(self):
        patch, _ = self.popen(b'')
        with patch as popen:
            list(sz.frames('reel.mp4', 12.5))
        cmd = popen.call_args.args[0]
        self.assertEqual(cmd[cmd.index('-i') + 1], 'reel.mp4')
        self.assertEqual(cmd[cmd.index('-vf') + 1], 'fps=12.5,scale=1080:1920')
        self.assertEqual(cmd[cmd.index('-pix_fmt') + 1], 'rgb24')


class MainSheets(unittest.TestCase):
    """main() with fake probe and frames (each frame is a 20 x 10 black array: overlay() draws on any size): how many sheet PNGs are written
    for N frames, the size of a sheet, and the messages for a video of the wrong size or with nothing to read."""

    def run_main(self, tmp, n_frames, *extra, size=(1080, 1920)):
        """(exit code or None, what was printed) of main() on n_frames frames; the sheets go to <tmp>/sheets."""
        info = {'streams': [{'width': size[0], 'height': size[1]}]}
        out = io.StringIO()
        argv = ['safe_zone_check.py', 'reel.mp4', '--out', os.path.join(tmp, 'sheets'), *extra]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(sz, 'probe', return_value=info), \
             mock.patch.object(sz, 'frames', lambda path, fps: iter([np.zeros((20, 10, 3), np.uint8)] * n_frames)), \
             contextlib.redirect_stdout(out):
            try:
                sz.main()
            except SystemExit as e:
                return e.code, out.getvalue()
        return None, out.getvalue()

    def sheets(self, tmp):
        """The sheet file names written to <tmp>/sheets, sorted."""
        return sorted(os.listdir(os.path.join(tmp, 'sheets')))

    def test_frames_fill_sheets_of_cols_by_rows_and_the_last_one_may_be_partly_empty(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.run_main(tmp, 5, '--cols', '2', '--rows', '2')
            self.assertIsNone(code)
            self.assertEqual(self.sheets(tmp), ['safe_zone_sheet_00.png', 'safe_zone_sheet_01.png'])
            self.assertIn('2 sheet(s) written to', out)
            for name in self.sheets(tmp):   # 180 x 320 thumbnails with a 20 px caption row under each, so every sheet is the same size
                with Image.open(os.path.join(tmp, 'sheets', name)) as im: self.assertEqual(im.size, (2 * 180, 2 * 340))

    def test_a_last_sheet_that_is_exactly_full_is_not_followed_by_an_empty_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_main(tmp, 4, '--cols', '2', '--rows', '2')
            self.assertEqual(self.sheets(tmp), ['safe_zone_sheet_00.png'])
            self.run_main(tmp, 8, '--cols', '2', '--rows', '2')   # two full sheets, the first one overwritten
            self.assertEqual(self.sheets(tmp), ['safe_zone_sheet_00.png', 'safe_zone_sheet_01.png'])

    def test_one_frame_is_one_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_main(tmp, 1)
            self.assertEqual(self.sheets(tmp), ['safe_zone_sheet_00.png'])

    def test_a_video_with_no_readable_frame_is_an_error_and_writes_no_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.run_main(tmp, 0)
            self.assertEqual(code, 'no frames could be read from reel.mp4, so no sheet was written')
            self.assertEqual(self.sheets(tmp), [])

    def test_an_out_path_that_is_a_file_is_one_line_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, 'sheets'), 'w').close()
            code, _ = self.run_main(tmp, 1)
            self.assertTrue(str(code).startswith(f"cannot use --out {os.path.join(tmp, 'sheets')} as the sheet folder: "), code)

    def test_a_video_that_cannot_be_read_leaves_no_folder_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'sheets')
            with mock.patch.object(sys, 'argv', ['safe_zone_check.py', 'nope.mp4', '--out', out]), \
                 mock.patch.object(sz, 'probe', side_effect=SystemExit('cannot read nope.mp4')), self.assertRaises(SystemExit):
                sz.main()
            self.assertFalse(os.path.exists(out))

    def test_sheets_left_by_an_earlier_longer_run_are_named_in_a_warning_and_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_main(tmp, 12, '--cols', '2', '--rows', '2')   # three sheets, 00 to 02
            open(os.path.join(tmp, 'sheets', 'notes.png'), 'w').close()   # not one of the tool's sheets
            code, out = self.run_main(tmp, 5, '--cols', '2', '--rows', '2')   # two sheets: 00 and 01 are rewritten, 02 is the old video's
            self.assertIsNone(code)
            self.assertIn('2 sheet(s) written to', out)
            self.assertIn('WARNING', out); self.assertIn('1 older sheet(s), safe_zone_sheet_02.png, from an earlier run', out)
            self.assertNotIn('notes.png', out)
            self.assertIn('safe_zone_sheet_02.png', self.sheets(tmp))   # warned about, never deleted
            _, out = self.run_main(tmp, 1, '--cols', '2', '--rows', '2')   # now 01 and 02 are both old
            self.assertIn('2 older sheet(s), safe_zone_sheet_01.png to safe_zone_sheet_02.png,', out)

    def test_a_folder_with_only_this_runs_sheets_gives_no_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_main(tmp, 5, '--cols', '2', '--rows', '2')
            self.assertNotIn('WARNING', self.run_main(tmp, 5, '--cols', '2', '--rows', '2')[1])   # the same two sheets, rewritten
            self.assertNotIn('WARNING', self.run_main(tmp, 12, '--cols', '2', '--rows', '2')[1])  # more sheets than before

    def test_a_sheet_of_more_than_max_tiles_is_refused_before_anything_is_allocated(self):
        """--cols 1000 --rows 1000 used to build a 180000 x 340000 px image (the run was killed for lack of memory): now an argparse error (exit 2)."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sz.Image, 'new', side_effect=AssertionError('a sheet was allocated')):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, _ = self.run_main(tmp, 1, '--cols', '1000', '--rows', '1000')
            self.assertEqual(code, 2)
            self.assertIn('--cols 1000 x --rows 1000 is 1000000 frames on one sheet: at most 1000', err.getvalue())
            self.assertFalse(os.path.exists(os.path.join(tmp, 'sheets')))   # refused before the --out folder is made

    def test_a_sheet_of_exactly_max_tiles_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _ = self.run_main(tmp, 1, '--cols', '40', '--rows', str(sz.MAX_TILES // 40))   # 40 x 25 = 1000 tiles, one frame to draw
            self.assertIsNone(code)
            self.assertEqual(self.sheets(tmp), ['safe_zone_sheet_00.png'])

    def test_a_video_that_is_not_1080_by_1920_is_warned_about_but_still_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.run_main(tmp, 1, size=(720, 1280))
            self.assertIsNone(code)
            self.assertIn('WARNING: video is 720x1280, expected 1080x1920', out)
            self.assertEqual(self.sheets(tmp), ['safe_zone_sheet_00.png'])
            self.assertNotIn('WARNING', self.run_main(tmp, 1)[1])


if __name__ == '__main__':
    unittest.main()
