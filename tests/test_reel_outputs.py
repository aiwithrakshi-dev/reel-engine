"""Tests for the parts of tools/reel_outputs.py that test_qc_helpers.py does not cover: read_post (how a bad post.json
is reported), master_4k (what it asks ffmpeg for and what it says when the file is not 2160x3840 at 60 fps), dm_doc (the order of the steps, the spec file's encoding and the temp files it leaves behind), title_overlay and watermark_png (the cover
title and the DM-document watermark, drawn in Pillow's built-in font) and the file check main makes before it writes anything.

Run from the repo root:
    python3 -m unittest discover -s tests -v

caption_checks, post_problems and dm_doc_name are tested in test_qc_helpers.py. Here node, zip, soffice and the
fonts are replaced by stand-ins, so no Node, LibreOffice, font or media is needed and nothing is written outside
a temporary folder.
"""
import contextlib, io, json, os, subprocess, sys, tempfile, textwrap, types, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import numpy as np
from PIL import Image, ImageFont
import reel_outputs as ro

POST = {'slug': 'day1_test', 'keyword': 'MODEL', 'caption': ['Gemini 4 is here', 'One fact', 'Comment MODEL for the guide'],
        'hashtags': ['#gemini4', '#aitools', '#aiwithrakshith'], 'alt_text': 'x' * 45, 'pinned_comment': 'pin', 'dm_message': 'hi {link}'}


class Stop(Exception):
    """What the test's error callback raises, as argparse's ap.error exits."""


def fail(msg):
    raise Stop(msg)


class ReadPost(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'post.json')

    def write(self, text):
        with open(self.path, 'w', encoding='utf-8') as f: f.write(text)

    def test_a_complete_post_comes_back_unchanged(self):
        self.write(json.dumps(POST))
        self.assertEqual(ro.read_post(self.path, ('slug',) + ro.POST_KEYS, fail), POST)

    def test_a_kannada_post_is_read_as_utf8(self):
        post = dict(POST, caption=['ಕನ್ನಡ line', 'two', 'Comment MODEL'])
        self.write(json.dumps(post, ensure_ascii=False))
        self.assertEqual(ro.read_post(self.path, ro.POST_KEYS, fail)['caption'][0], 'ಕನ್ನಡ line')

    def test_invalid_json_names_the_file_and_the_parser_error(self):
        self.write('{"slug": ')
        with self.assertRaises(Stop) as cm: ro.read_post(self.path, ro.POST_KEYS, fail)
        self.assertTrue(str(cm.exception).startswith(f'{self.path} is not valid JSON: '), str(cm.exception))

    def test_every_problem_is_listed_after_the_file_name(self):
        post = {k: v for k, v in POST.items() if k not in ('slug', 'alt_text')}
        self.write(json.dumps(post))
        with self.assertRaises(Stop) as cm: ro.read_post(self.path, ('slug',) + ro.POST_KEYS, fail)
        self.assertEqual(str(cm.exception), f'{self.path}: no "slug"; no "alt_text"')

    def test_the_slug_is_only_required_when_the_caller_asks_for_it(self):
        self.write(json.dumps({k: v for k, v in POST.items() if k != 'slug'}))
        self.assertNotIn('slug', ro.read_post(self.path, ro.POST_KEYS, fail))   # reel_package.py's keys, no slug
        with self.assertRaises(Stop): ro.read_post(self.path, ('slug',) + ro.POST_KEYS, fail)

    def test_a_json_list_is_reported_not_crashed_on(self):
        self.write('["caption"]')
        with self.assertRaises(Stop) as cm: ro.read_post(self.path, ro.POST_KEYS, fail)
        self.assertEqual(str(cm.exception), f'{self.path}: it is not a JSON object')


class MainFiles(unittest.TestCase):
    """main refuses a --video or --thumb that is not a file before it makes --out or runs ffmpeg: the thumbnail step is a stand-in
    that raises Stop, so reaching it means the file checks passed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        self.video = os.path.join(self.dir, 'reel.mp4'); self.post = os.path.join(self.dir, 'post.json'); self.out = os.path.join(self.dir, 'out')
        with open(self.video, 'w') as f: f.write('x')
        with open(self.post, 'w', encoding='utf-8') as f: json.dump(POST, f)

    def run_main(self, video=None, *extra):
        err = io.StringIO()
        argv = ['reel_outputs.py', '--video', video or self.video, '--post', self.post, '--out', self.out, *extra]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(ro, 'thumbnail', side_effect=Stop), contextlib.redirect_stderr(err), \
                mock.patch.object(ro.shutil, 'which', lambda tool: '/usr/bin/' + tool):   # every tool found, whatever this machine has
            try: ro.main()
            except SystemExit as e: return e.code, err.getvalue()
        self.fail('main returned without stopping')

    def test_a_missing_video_stops_with_its_name_and_makes_nothing(self):
        gone = os.path.join(self.dir, 'gone.mp4')
        code, err = self.run_main(gone)
        self.assertEqual(code, 2)
        self.assertIn(f'file not found: --video {gone}', err)
        self.assertFalse(os.path.exists(self.out))

    def test_a_folder_given_as_the_video_is_refused_too(self):
        code, err = self.run_main(self.dir)
        self.assertEqual(code, 2)
        self.assertIn(f'file not found: --video {self.dir}', err)

    def test_a_missing_thumb_is_named_too(self):
        gone = os.path.join(self.dir, 'gone.jpg')
        code, err = self.run_main(None, '--thumb', gone)
        self.assertEqual(code, 2)
        self.assertIn(f'file not found: --thumb {gone}', err)

    def test_a_missing_post_json_is_named_and_makes_nothing(self):
        gone = os.path.join(self.dir, 'gone.json'); err = io.StringIO()
        argv = ['reel_outputs.py', '--video', self.video, '--post', gone, '--out', self.out]
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            ro.main()
        self.assertEqual(cm.exception.code, 2)
        self.assertIn(f'file not found: --post {gone}', err.getvalue())
        self.assertFalse(os.path.exists(self.out))

    def test_an_out_that_is_a_file_or_sits_under_one_is_one_usage_line_and_the_thumbnail_step_is_never_reached(self):
        with open(self.out, 'w') as f: f.write('x')                       # a file where the folder should be
        for out in (self.out, os.path.join(self.out, 'sub')):
            self.out = out
            code, err = self.run_main()                                    # Stop would be raised if the thumbnail step were reached
            self.assertEqual(code, 2); self.assertIn('is not a folder I can write into', err)

    def test_every_missing_file_is_listed_in_one_message(self):
        v, t = os.path.join(self.dir, 'v.mp4'), os.path.join(self.dir, 't.jpg')
        _, err = self.run_main(v, '--thumb', t)
        self.assertIn(f'file not found: --video {v}, --thumb {t}', err)

    def test_a_thumb_t_that_is_not_a_time_in_the_reel_is_a_usage_error_before_anything_is_made(self):
        for bad in ('nan', 'inf', '-1', '-0.5', 'abc'):
            with self.subTest(thumb_t=bad):
                code, err = self.run_main(None, f'--thumb-t={bad}')   # Stop would be raised if the thumbnail step were reached
                self.assertEqual(code, 2); self.assertIn('--thumb-t', err)
                self.assertFalse(os.path.exists(self.out))

    def test_a_thumb_t_of_0_or_more_goes_on_to_the_thumbnail_step(self):
        for good in ('0', '2', '12.6'):
            with self.subTest(thumb_t=good), self.assertRaises(Stop):
                self.run_main(None, f'--thumb-t={good}')

    def test_existing_files_go_on_to_the_thumbnail_step(self):
        thumb = os.path.join(self.dir, 'cover.jpg')
        with open(thumb, 'w') as f: f.write('x')
        for extra in ((), ('--thumb', thumb)):
            with self.subTest(extra=extra), self.assertRaises(Stop):
                self.run_main(None, *extra)
        self.assertTrue(os.path.isdir(self.out))   # the folder is made only after the checks pass


class MissingTools(unittest.TestCase):
    """missing_tools(): the programs a run needs that shutil.which cannot find, so main can stop before it makes --out."""

    def missing(self, post, installed, **kw):
        with mock.patch.object(ro.shutil, 'which', lambda tool: tool if tool in installed else None):
            return ro.missing_tools(post, **kw)

    def test_a_post_without_a_dm_document_needs_only_ffmpeg_and_ffprobe(self):
        self.assertEqual(self.missing(POST, ()), ['ffmpeg', 'ffprobe'])
        self.assertEqual(self.missing(POST, ('ffmpeg', 'ffprobe')), [])

    def test_ffprobe_is_not_needed_when_the_4k_master_is_skipped(self):
        self.assertEqual(self.missing(POST, (), no_4k=True), ['ffmpeg'])

    def test_a_dm_document_also_needs_node_zip_and_soffice(self):
        post = dict(POST, dm_doc={'title': 'Guide'})
        self.assertEqual(self.missing(post, ('ffmpeg', 'ffprobe')), ['node', 'zip', 'soffice'])
        self.assertEqual(self.missing(post, ('ffmpeg', 'ffprobe', 'node', 'zip', 'soffice')), [])

    def test_main_names_every_missing_program_and_makes_nothing(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        video, post, out = (os.path.join(tmp.name, n) for n in ('reel.mp4', 'post.json', 'out'))
        with open(video, 'w') as f: f.write('x')
        with open(post, 'w', encoding='utf-8') as f: json.dump(POST, f)
        err = io.StringIO()
        with mock.patch.object(sys, 'argv', ['reel_outputs.py', '--video', video, '--post', post, '--out', out]), \
                mock.patch.object(ro.shutil, 'which', lambda tool: None), mock.patch.object(ro, 'thumbnail', side_effect=Stop), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            ro.main()
        self.assertEqual(cm.exception.code, 2)
        self.assertIn('ffmpeg, ffprobe not installed or not on PATH', err.getvalue())
        self.assertFalse(os.path.exists(out))


class Thumbnail(unittest.TestCase):
    """thumbnail with ffmpeg replaced by a stand-in that records its commands and writes the frame only when asked to."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.jpg, self.grid = os.path.join(self.tmp.name, 't.jpg'), os.path.join(self.tmp.name, 'g.jpg'); self.cmds = []

    def run_thumb(self, frame_exists, **kw):
        def fake(cmd):
            self.cmds.append(cmd)
            if frame_exists and cmd[-1] == self.jpg:
                with open(self.jpg, 'wb') as f: f.write(b'frame')
        with mock.patch.object(ro, 'sh', fake): ro.thumbnail('reel.mp4', self.jpg, self.grid, **kw)

    def test_a_time_past_the_end_of_the_reel_is_one_line_and_the_crop_step_never_runs(self):
        # ffmpeg exits 0 and writes no frame for -ss past the end; the crop step then failed with a CalledProcessError traceback
        with self.assertRaises(SystemExit) as cm: self.run_thumb(False, t=99.0)
        self.assertEqual(str(cm.exception), 'no frame at 99.0 s in reel.mp4: --thumb-t is past the end of the reel')
        self.assertEqual(len(self.cmds), 1)

    def test_a_source_ffmpeg_cannot_read_is_named_in_one_line_not_a_traceback(self):
        def fake(cmd): self.cmds.append(cmd); raise subprocess.CalledProcessError(183, cmd)
        for kw, said in (({'src': 'notes.txt'}, 'from notes.txt (its message is above): is it an image'), ({'t': 2.0}, 'from reel.mp4 (its message is above): is it a video')):
            with self.subTest(kw), mock.patch.object(ro, 'sh', fake), self.assertRaises(SystemExit) as cm:
                ro.thumbnail('reel.mp4', self.jpg, self.grid, **kw)
            self.assertIn(said, str(cm.exception))
        self.assertEqual(len(self.cmds), 2)                                  # one read per source; the grid crop never ran

    def test_a_cover_left_by_an_earlier_run_does_not_pass_for_this_one(self):
        with open(self.jpg, 'wb') as f: f.write(b'old cover')
        with self.assertRaises(SystemExit): self.run_thumb(False, t=99.0)
        self.assertFalse(os.path.exists(self.jpg))

    def test_a_frame_that_was_written_goes_on_to_the_3_4_grid_crop(self):
        self.run_thumb(True, t=2.0)
        self.assertEqual(len(self.cmds), 2); self.assertEqual(self.cmds[0][self.cmds[0].index('-ss') + 1], '2.0')
        self.assertIn('crop=1080:1440:0:240', self.cmds[1])

    def run_sized(self, size, **kw):
        """thumbnail with a stand-in ffmpeg that writes a real JPEG of `size` (width, height) as the cover."""
        def fake(cmd):
            self.cmds.append(cmd)
            if cmd[-1] == self.jpg: Image.new('RGB', size).save(self.jpg)
        with mock.patch.object(ro, 'sh', fake): ro.thumbnail('reel.mp4', self.jpg, self.grid, **kw)

    def test_a_cover_under_1080x1440_is_one_line_and_is_not_left_behind(self):
        # a 720x1280 reel gave a CalledProcessError from the grid crop, after --out and the small cover were made
        for size in ((720, 1280), (1080, 1200), (1000, 1920)):
            with self.subTest(size=size):
                self.cmds.clear()
                with self.assertRaises(SystemExit) as cm: self.run_sized(size, t=2.0)
                self.assertEqual(str(cm.exception), f'the cover from reel.mp4 is {size[0]}x{size[1]}: the 1080x1440 profile-grid crop needs at least that much (the cover is 1080x1920)')
                self.assertEqual(len(self.cmds), 1); self.assertFalse(os.path.exists(self.jpg))

    def test_a_given_cover_image_that_is_too_small_is_named_by_its_path(self):
        with self.assertRaises(SystemExit) as cm: self.run_sized((800, 800), src='my_cover.png')
        self.assertIn('the cover from my_cover.png is 800x800', str(cm.exception))

    def test_a_1080x1440_or_bigger_cover_goes_on_to_the_crop(self):
        for size in ((1080, 1440), (1080, 1920), (2160, 3840)):
            with self.subTest(size=size):
                self.cmds.clear(); self.run_sized(size, t=2.0); self.assertEqual(len(self.cmds), 2)

    def test_a_given_cover_image_is_not_checked_against_the_reel_length(self):
        self.run_thumb(True, t=99.0, src='cover.png')
        self.assertNotIn('-ss', self.cmds[0]); self.assertEqual(self.cmds[0][self.cmds[0].index('-i') + 1], 'cover.png')


class Overlays(unittest.TestCase):
    """title_overlay and watermark_png with Pillow's built-in font in place of the Playfair / Inter Tight files, so no font is needed. The
    names the fonts were asked for are recorded; the measured positions are those of the built-in font, the promises are the docstrings'."""
    BASE = 90

    def setUp(self):
        try: ImageFont.load_default(size=40)
        except TypeError: self.skipTest('Pillow older than 10.1 cannot size its built-in font')
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.jpg, self.grid = os.path.join(self.tmp.name, 'cover.jpg'), os.path.join(self.tmp.name, 'grid.jpg'); self.fonts = []
        def truetype(path, size): self.fonts.append((path, size)); return ImageFont.load_default(size)
        stand_in = types.SimpleNamespace(truetype=truetype, FreeTypeFont=ImageFont.FreeTypeFont)      # not a patch of PIL's own truetype, which load_default calls
        for p in (mock.patch.object(ro, 'font_path', lambda name: name), mock.patch.object(ro, 'ImageFont', stand_in)):
            p.start(); self.addCleanup(p.stop)
        Image.fromarray(np.full((1920, 1080, 3), self.BASE, np.uint8)).save(self.jpg, quality=95)

    def changed(self, path=None):
        """(rows, columns) of the cover that differ visibly from the flat grey it started as."""
        px = np.asarray(Image.open(path or self.jpg)).astype(int); m = np.abs(px - self.BASE).max(2) > 12
        return np.where(m.any(1))[0], np.where(m.any(0))[0]

    def test_the_title_and_sub_line_stay_inside_the_band_y_250_to_460_and_centred_on_x_512(self):
        ro.title_overlay(self.jpg, 'Gemini 4', 'new model')
        rows, cols = self.changed()
        self.assertGreaterEqual(int(rows.min()), 250); self.assertLessEqual(int(rows.max()), 460)
        self.assertAlmostEqual((int(cols.min()) + int(cols.max())) / 2, 512, delta=5)          # the 3 px of shadow shifts it a little

    def test_the_type_is_white_on_a_soft_dark_shadow(self):
        ro.title_overlay(self.jpg, 'Gemini 4')
        px = np.asarray(Image.open(self.jpg)).astype(int)
        self.assertGreater(int(px.max()), 245)
        self.assertGreater(int((px[250:420] < self.BASE - 20).sum()), 5000)             # thousands of pixels darker than the cover: the shadow (JPEG ringing alone leaves none that dark)

    def test_the_font_follows_serif_and_the_sub_line_is_inter_at_46(self):
        ro.title_overlay(self.jpg, 'Gemini 4', 'new model')
        self.assertEqual(self.fonts, [('PlayfairDisplay-Italic%5Bwght%5D.ttf', 132), ('Inter%5Bopsz,wght%5D.ttf', 46)])
        self.fonts.clear(); ro.title_overlay(self.jpg, 'Gemini 4', serif=False)
        self.assertEqual(self.fonts, [('InterTight%5Bwght%5D.ttf', 132)])

    def test_a_title_wider_than_860_px_is_set_in_a_smaller_font_in_steps_of_6_px(self):
        ro.title_overlay(self.jpg, 'A very long title that cannot possibly fit in the width')
        sizes = [size for _, size in self.fonts]
        self.assertEqual(sizes[:4], [132, 126, 120, 114]); self.assertLess(sizes[-1], 132)
        self.assertLessEqual(ImageFont.load_default(sizes[-1]).getlength('A very long title that cannot possibly fit in the width'), 860)
        self.assertGreater(ImageFont.load_default(sizes[-2]).getlength('A very long title that cannot possibly fit in the width'), 860)
        cols = self.changed()[1]; self.assertLessEqual(int(cols.max()) - int(cols.min()), 860)

    def test_a_title_that_does_not_fit_even_at_6_px_is_refused_in_one_line_and_the_cover_is_left_alone(self):
        with open(self.jpg, 'rb') as f: before = f.read()
        with self.assertRaises(SystemExit) as cm: ro.title_overlay(self.jpg, 'W' * 400, 'new model', self.grid)      # the size used to go 132 ... 6, 0 and Pillow raised ValueError
        self.assertIn('thumb_title is too long for the cover (400 characters)', str(cm.exception))
        self.assertEqual([size for _, size in self.fonts][-1], 6)                                                    # it shrank to 6 px and stopped before asking for a size of 0
        with open(self.jpg, 'rb') as f: self.assertEqual(f.read(), before)
        self.assertFalse(os.path.exists(self.grid))

    def test_y_moves_the_title_down(self):
        ro.title_overlay(self.jpg, 'Gemini 4', y=250); top = int(self.changed()[0].min())
        Image.fromarray(np.full((1920, 1080, 3), self.BASE, np.uint8)).save(self.jpg, quality=95)
        ro.title_overlay(self.jpg, 'Gemini 4', y=500)
        self.assertAlmostEqual(int(self.changed()[0].min()) - top, 250, delta=3)

    def test_the_grid_copy_is_the_1080_by_1440_crop_of_the_cover_from_y_240(self):
        ro.title_overlay(self.jpg, 'Gemini 4', 'new model', self.grid)
        grid = Image.open(self.grid); self.assertEqual(grid.size, (1080, 1440))
        cover = Image.open(self.jpg).crop((0, 240, 1080, 1680))
        self.assertLess(float(np.abs(np.asarray(grid).astype(int) - np.asarray(cover).astype(int)).mean()), 1.5)      # two JPEG saves of the same pixels
        self.assertGreater(len(self.changed(self.grid)[0]), 0)                                                        # and it holds the title

    def test_without_a_grid_only_the_cover_is_written(self):
        ro.title_overlay(self.jpg, 'Gemini 4')
        self.assertEqual(os.listdir(self.tmp.name), ['cover.jpg'])

    def test_the_watermark_is_a_1600_px_square_of_faint_red_type_on_a_clear_background(self):
        png = os.path.join(self.tmp.name, 'wm.png'); ro.watermark_png(png)
        im = Image.open(png); a = np.asarray(im).astype(int)
        self.assertEqual((im.size, im.mode), ((1600, 1600), 'RGBA'))
        self.assertEqual(int(a[0, 0, 3]), 0); self.assertEqual(int(a[-1, -1, 3]), 0)             # the corners are clear
        self.assertGreater(int((a[..., 3] > 0).sum()), 5000)
        self.assertTrue(25 <= int(a[..., 3].max()) <= 45)                                       # alpha 30 of 255, about 12 %, with a little overshoot from the rotation
        solid = a[a[..., 3] >= 28][:, :3].mean(axis=0)
        np.testing.assert_allclose(solid, (227, 18, 27), atol=12)                               # the brand red

    def test_the_watermark_text_is_turned_35_degrees_and_asks_for_inter_tight_at_150(self):
        png = os.path.join(self.tmp.name, 'wm.png'); ro.watermark_png(png)
        self.assertEqual(self.fonts, [('InterTight%5Bwght%5D.ttf', 150)])
        ys, xs = np.nonzero(np.asarray(Image.open(png))[..., 3] > 10)
        angle = np.degrees(np.arctan(-np.polyfit(xs, ys, 1)[0]))                                  # the slope of the type, y running down the image
        self.assertAlmostEqual(float(angle), 35, delta=8)                                        # counter-clockwise, so it rises to the right


class Master4k(unittest.TestCase):
    """master_4k runs ffmpeg for the 2160x3840 file and then asks ffprobe what came out; both are faked here (no ffmpeg or media needed)."""

    def run_master(self, probed):
        """master_4k('in.mp4', 'out.mp4') with ffprobe answering `probed`; returns (its result, the commands it ran)."""
        cmds = []
        def sh(cmd): cmds.append(cmd)
        def run(cmd, **kw):
            cmds.append(cmd); return mock.Mock(stdout=probed)
        with mock.patch.object(ro, 'sh', sh), mock.patch.object(ro.subprocess, 'run', run):
            return ro.master_4k('in.mp4', 'out.mp4'), cmds

    def test_a_master_that_probes_as_2160_by_3840_at_60_fps_is_returned_as_probed(self):
        res, cmds = self.run_master('2160,3840,60/1\n')
        self.assertEqual(res, '2160,3840,60/1')
        ffmpeg, ffprobe = cmds
        self.assertEqual((ffmpeg[0], ffmpeg[ffmpeg.index('-i') + 1], ffmpeg[-1]), ('ffmpeg', 'in.mp4', 'out.mp4'))
        self.assertEqual(ffmpeg[ffmpeg.index('-vf') + 1], 'scale=2160:3840:flags=lanczos,unsharp=5:5:0.6:5:5:0.0,fps=60')
        self.assertEqual((ffprobe[0], ffprobe[-1]), ('ffprobe', 'out.mp4'))   # it is the new file that is probed

    def test_a_master_of_the_wrong_size_or_rate_is_one_line_naming_the_file_and_what_it_is(self):
        for probed in ('1080,1920,60/1', '2160,3840,30/1', '2160,3840,2997/100'):
            with self.subTest(probed=probed):
                with self.assertRaises(SystemExit) as cm: self.run_master(probed)
                self.assertEqual(str(cm.exception), f'the 4K master out.mp4 is {probed} (width,height,frame rate); it should be 2160,3840,60/1')

    def test_a_master_ffprobe_cannot_read_says_so(self):
        with self.assertRaises(SystemExit) as cm: self.run_master('')
        self.assertIn('out.mp4 is not readable by ffprobe', str(cm.exception))


class DmDoc(unittest.TestCase):
    """dm_doc() with the three external programs replaced; `calls` records them in order."""
    SPEC = {'title': 'ಕನ್ನಡ checklist — ✓', 'sections': [{'heading': 'One', 'paragraphs': ['p']}]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, 'pkg'); os.makedirs(self.out)
        self.base = os.path.join(self.out, 'day1_dm_check')
        self.calls = []; self.spec_bytes = None; self.node_fails = False

    def fake_sh(self, cmd):
        self.calls.append(cmd[0])
        if cmd[0] == 'node':
            with open(cmd[2], 'rb') as f: self.spec_bytes = f.read()
            if self.node_fails: raise subprocess.CalledProcessError(1, cmd)
            with open(cmd[4], 'wb') as f: f.write(b'docx')
        elif cmd[0] == 'soffice':
            with open(os.path.join(cmd[cmd.index('--outdir') + 1], os.path.basename(cmd[-1])[:-5] + '.pdf'), 'wb') as f: f.write(b'pdf')

    def run_dm_doc(self):
        def wm(path, text='x'):
            with open(path, 'wb') as f: f.write(b'png')
        def fake_run(cmd, **kw): self.calls.append(cmd[0])   # the zip -d call, whose exit status is ignored
        with mock.patch.object(ro, 'sh', self.fake_sh), mock.patch.object(ro, 'watermark_png', wm), \
                mock.patch.object(ro.subprocess, 'run', fake_run):
            return ro.dm_doc(self.SPEC, self.base, self.out)

    def test_steps_run_in_order_and_both_paths_come_back(self):
        docx, pdf = self.run_dm_doc()
        self.assertEqual(self.calls, ['node', 'zip', 'soffice'])
        self.assertEqual((docx, pdf), (self.base + '.docx', self.base + '.pdf'))
        self.assertTrue(os.path.exists(docx) and os.path.exists(pdf))

    def test_the_spec_is_written_as_utf8_json_with_kannada_kept_as_text(self):
        self.run_dm_doc()
        self.assertEqual(json.loads(self.spec_bytes.decode('utf-8')), self.SPEC)
        self.assertIn('ಕನ್ನಡ'.encode('utf-8'), self.spec_bytes)

    def test_temp_files_are_removed_after_a_good_run(self):
        self.run_dm_doc()
        self.assertEqual(sorted(os.listdir(self.out)), ['day1_dm_check.docx', 'day1_dm_check.pdf'])

    def test_a_failing_node_step_stops_the_run_and_leaves_no_temp_files(self):
        self.node_fails = True
        with self.assertRaises(subprocess.CalledProcessError): self.run_dm_doc()
        self.assertEqual(self.calls, ['node'])   # no zip, no soffice
        self.assertEqual(os.listdir(self.out), [])

    def test_the_spec_is_utf8_under_an_ascii_locale(self):
        """The platform's default encoding must not decide how the spec is written: dm_doc.js always reads UTF-8."""
        driver = textwrap.dedent('''
            import json, os, subprocess, sys, tempfile
            sys.path.insert(0, sys.argv[1] + '/engine'); sys.path.insert(0, sys.argv[1] + '/tools')
            import reel_outputs as ro
            seen = {}
            def wm(path, text='x'): open(path, 'wb').write(b'png')
            def sh(cmd):
                if cmd[0] == 'node': seen['spec'] = open(cmd[2], 'rb').read()
            ro.watermark_png = wm; ro.sh = sh; ro.subprocess.run = lambda *a, **k: None
            out = tempfile.mkdtemp()
            ro.dm_doc(json.loads(sys.argv[2]), os.path.join(out, 'x'), out)
            print(json.dumps(json.loads(seen['spec'].decode('utf-8')), ensure_ascii=True), sorted(os.listdir(out)))
        ''')
        env = dict(os.environ, LC_ALL='C', PYTHONUTF8='0', PYTHONCOERCECLOCALE='0')
        r = subprocess.run([sys.executable, '-c', driver, ROOT, json.dumps(self.SPEC)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), json.dumps(self.SPEC, ensure_ascii=True) + ' []')


if __name__ == '__main__':
    unittest.main()
