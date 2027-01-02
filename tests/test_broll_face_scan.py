"""Tests for tools/broll_face_scan.py: the two pure helpers shape_problem() (which plan.json files cannot be scanned at all) and faces()
(the crop + 960 px scaling in front of the face cascade), and the whole script (what it flags, what it prints and its exit code) on
made-up reel folders, with a stand-in face detector that "finds a face" in any frame brighter than mid-grey.

Run from the repo root:
    python3 -m unittest discover -s tests -v

broll_face_scan.py is a script: importing it needs OpenCV's face model and starts scanning the reel folders on the command
line. So the tests take only the two definitions they need out of the file with `ast` and run those, with a stand-in
for the cascade (`casc`) that records the frame it was asked about. They need NumPy and OpenCV, but no models and no media.
"""
import ast, json, math, os, subprocess, sys, tempfile, unittest

import cv2, numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class FakeCascade:
    """Stands in for cv2.CascadeClassifier: remembers the grey frame it was given and 'finds' `found` faces."""
    def __init__(self, found=0): self.found, self.seen = found, []
    def detectMultiScale(self, g, scale, neighbours, minSize):
        self.seen.append((g.shape, minSize)); return [(0, 0, 50, 50)] * self.found


def _load(casc):
    path = os.path.join(ROOT, 'tools', 'broll_face_scan.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('shape_problem', 'faces')]
    ns = {'cv2': cv2, 'math': math, 'np': np, 'casc': casc, 'Sequence': tuple, 'annotations': None}
    exec(compile(ast.Module(keep, []), path, 'exec'), ns)
    return ns


NS = _load(FakeCascade())
shape_problem = NS['shape_problem']


class ShapeProblem(unittest.TestCase):
    def test_a_plan_with_scenes_clips_and_a_title_card_can_be_walked(self):
        plan = {'scenes': [{'t0': 0, 't1': 1.5, 'image': 'a.jpg'}, {'t0': 1.5, 't1': 3, 'clips': [{'image': 'b.mp4', 'dur': 1}, {'image': 'c.mp4'}]},
                           {'t0': 3, 't1': 4, 'title': 'x', 'clips': None}]}
        self.assertIsNone(shape_problem(plan))

    def test_no_scenes_at_all_is_not_a_problem(self):
        self.assertIsNone(shape_problem({})); self.assertIsNone(shape_problem({'scenes': []}))

    def test_json_that_is_not_an_object_is_named(self):
        for plan in ([1, 2], 'plan', 7, None):
            with self.subTest(plan=plan): self.assertEqual(shape_problem(plan), 'is not a JSON object')

    def test_scenes_must_be_a_list_of_objects(self):
        for plan in ({'scenes': None}, {'scenes': {'t0': 0}}, {'scenes': ['a']}, {'scenes': [{'t0': 0, 't1': 1}, 3]}):
            with self.subTest(plan=plan): self.assertEqual(shape_problem(plan), '"scenes" is not a list of scene objects')

    def test_a_scene_without_numeric_start_and_end_says_which_scene(self):
        # NaN and Infinity (json.load reads both) ended in np.arange("cannot compute length") deep in the scan
        for scene in ({}, {'t0': 0}, {'t1': 1}, {'t0': '0', 't1': 1}, {'t0': 0, 't1': None}, {'t0': float('nan'), 't1': 1}, {'t0': 0, 't1': float('inf')}):
            with self.subTest(scene=scene):
                self.assertEqual(shape_problem({'scenes': [{'t0': 0, 't1': 1}, scene]}), 'scene 1 has no numeric t0 and t1')

    def test_clips_must_be_a_list_of_objects(self):
        for clips in ('a', ['a'], {'image': 'x'}, 5, [{'image': 'x'}, None]):
            with self.subTest(clips=clips):
                self.assertEqual(shape_problem({'scenes': [{'t0': 0, 't1': 1, 'clips': clips}]}), 'scene 0: "clips" is not a list of clip objects')


    def test_the_keys_the_scan_reads_must_have_the_right_types_in_a_scene_and_in_a_clip(self):
        cases = [({'image': 5}, '"image" must be text'), ({'image': ['a.png']}, '"image" must be text'),
                 ({'in': '1'}, '"in" must be a number of seconds'), ({'in': None}, '"in" must be a number of seconds'),
                 ({'dur': '1'}, '"dur" must be a number of seconds'), ({'dur': True}, '"dur" must be a number of seconds'),
                 ({'dur': float('nan')}, '"dur" must be a number of seconds'), ({'in': float('inf')}, '"in" must be a number of seconds'),
                 ({'crop': [0, 0, 1]}, '"crop" must be [x0, y0, x1, y1]'), ({'crop': 'abc'}, '"crop" must be [x0, y0, x1, y1]'),
                 ({'crop': [0, 0, '1', 1]}, '"crop" must be [x0, y0, x1, y1]'), ({'crop': [0.5, 0, 0.5, 1]}, 'with x0 < x1 and y0 < y1'),
                 ({'crop': [0, 0.8, 1, 0.2]}, 'with x0 < x1 and y0 < y1'),
                 # outside the frame: a negative edge wraps round in the slice, so [-0.2, 0, 1, 1] scanned only the right-hand 216 px and still printed CLEAN
                 ({'crop': [-0.2, 0, 1, 1]}, 'from 0 to 1'), ({'crop': [0, -0.1, 1, 1]}, 'from 0 to 1'),
                 ({'crop': [0, 0, 1.5, 1]}, 'from 0 to 1'), ({'crop': [0, 0, 1, 2]}, 'from 0 to 1')]
        for keys, said in cases:
            with self.subTest(keys=keys):
                got = shape_problem({'scenes': [{'t0': 0, 't1': 1}, {'t0': 1, 't1': 2, **keys}]}); self.assertTrue(got.startswith('scene 1: '), got); self.assertIn(said, got)
                got = shape_problem({'scenes': [{'t0': 0, 't1': 2, 'clips': [{'image': 'a.png', 'dur': 1}, {'image': 'b.png', **keys}]}]})
                self.assertTrue(got.startswith('scene 0, clip 1: '), got); self.assertIn(said, got)

    def test_well_formed_keys_are_not_a_problem(self):
        shot = {'image': 'photo:studio-desk/2', 'in': 1.5, 'dur': 2, 'crop': [0.1, 0.2, 0.9, 0.8]}
        for plan in ({'scenes': [{'t0': 0, 't1': 3, **shot}]}, {'scenes': [{'t0': 0, 't1': 3, 'clips': [shot, {**shot, 'crop': None}, {'image': None, 'crop': []}]}]}):
            self.assertIsNone(shape_problem(plan))
        self.assertIsNone(shape_problem({'scenes': [{'t0': 0, 't1': 3, 'image': 'a.png', 'crop': [0, 0, 1, 1]}]}))   # the whole frame is the widest crop there is


class Faces(unittest.TestCase):
    def setUp(self):
        self.casc = FakeCascade(found=2); self.faces = _load(self.casc)['faces']

    def test_it_counts_what_the_cascade_finds_and_asks_for_faces_of_48_px_or_more(self):
        self.assertEqual(self.faces(np.zeros((1080, 1920, 3), np.uint8), None), 2)
        self.assertEqual(self.casc.seen, [((540, 960), (48, 48))])      # scaled to 960 px wide, grey (one channel)

    def test_the_crop_is_cut_out_first_as_fractions_of_the_frame(self):
        self.faces(np.zeros((1000, 2000, 3), np.uint8), [0.0, 0.0, 1.0, 0.5])     # the top half: 2000 x 500
        self.assertEqual(self.casc.seen[0][0], (240, 960))               # 4:1 scaled to 960 wide (the whole frame, 2:1, would be 480)


SCAN = os.path.join(ROOT, 'tools', 'broll_face_scan.py')
# Runs the script with OpenCV's face model and cascade replaced: the model "file" is an empty file in a folder of the test's making, and a frame
# whose mean grey is above 128 holds a face. The script's own checks, loops, printing and exit code are the real ones.
LAUNCH = """import os, runpy, sys, types, cv2
cv2.data = types.SimpleNamespace(haarcascades=os.environ['FAKE_CASCADE_DIR'])
class Cascade:
    def __init__(self, path): pass
    def detectMultiScale(self, g, scale, neighbours, minSize): return [(0, 0, 60, 60)] if g.mean() > 128 else []
cv2.CascadeClassifier = Cascade
sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"""


class Run(unittest.TestCase):
    """The whole script on reel folders in a temp folder: each test writes a plan.json and the images / clips it names."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        self.model = os.path.join(self.dir, 'model'); os.makedirs(self.model)
        open(os.path.join(self.model, 'haarcascade_frontalface_default.xml'), 'w', encoding='utf-8').close()
        self.library = os.path.join(self.dir, 'library'); self.n = 0   # an empty asset library, filled by the tests that name one

    def reel(self, scenes, name='reel1'):
        """A reel folder `name` holding plan.json with `scenes`; returns its path."""
        rd = os.path.join(self.dir, name); os.makedirs(rd, exist_ok=True)
        with open(os.path.join(rd, 'plan.json'), 'w', encoding='utf-8') as f: json.dump({'scenes': scenes}, f)
        return rd

    def image(self, grey, name=None, left=None):
        """A 320 x 180 PNG of one grey level (`left`: the left half has this level instead); returns its path."""
        im = np.full((180, 320, 3), grey, np.uint8)
        if left is not None: im[:, :160] = left
        self.n += 1; path = os.path.join(self.dir, name or f'img{self.n}.png'); cv2.imwrite(path, im)
        return path

    def clip(self, greys, fps=10, name=None):
        """An MP4 at `fps` with one 160 x 90 frame per grey level in `greys`; returns its path."""
        self.n += 1; path = os.path.join(self.dir, name or f'clip{self.n}.mp4')
        w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), fps, (160, 90))
        for g in greys: w.write(np.full((90, 160, 3), g, np.uint8))
        w.release(); return path

    def scan(self, *reels):
        """(exit code, stdout, stderr) of the script on the reel folders."""
        env = dict(os.environ, FAKE_CASCADE_DIR=self.model, REEL_ASSETS=self.library)   # never the real work/assets library
        r = subprocess.run([sys.executable, '-c', LAUNCH, SCAN, *reels], capture_output=True, text=True, env=env)
        return r.returncode, r.stdout, r.stderr

    def test_a_reel_with_no_face_and_a_title_card_without_b_roll_is_clean(self):
        rd = self.reel([{'t0': 0, 't1': 2, 'title': 'Intro'}, {'t0': 2, 't1': 5, 'image': self.image(40)}])
        code, out, _ = self.scan(rd)
        self.assertEqual((code, out), (0, 'FACE SCAN CLEAN\n'))

    def test_a_face_in_an_image_is_named_and_the_exit_code_is_1(self):
        img = self.image(220)
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 3, 'image': img}]))
        self.assertEqual(code, 1); self.assertIn(f"reel1  {img}  in 0  -> faces at ['image']", out); self.assertTrue(out.endswith('FACE SCAN 1 window(s) to look at\n'))

    def test_the_crop_decides_which_part_of_the_image_is_scanned(self):
        img = self.image(40, left=220)                                    # bright (a "face") on the left half only
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 3, 'clips': [{'image': img, 'dur': 1.5, 'crop': [0.5, 0, 1, 1]},
                                                                          {'image': img, 'dur': 1.5, 'crop': [0, 0, 0.5, 1]}]}]))
        self.assertEqual(code, 1); self.assertEqual(out.count('-> faces at'), 1); self.assertIn('FACE SCAN 1 window(s)', out)

    def test_an_image_that_is_not_there_or_not_readable_is_flagged_not_skipped(self):
        junk = os.path.join(self.dir, 'junk.jpg')
        with open(junk, 'wb') as f: f.write(b'not an image at all')
        rd = self.reel([{'t0': 0, 't1': 2, 'image': os.path.join(self.dir, 'gone.png')}, {'t0': 2, 't1': 4, 'image': junk}])
        code, out, _ = self.scan(rd)
        self.assertEqual(code, 1)
        self.assertIn('gone.png  -> not scanned: not found (as a file or in the asset library)', out)
        self.assertIn(f'{junk}  -> not scanned: OpenCV cannot read this image', out); self.assertIn('FACE SCAN 2 window(s)', out)

    def test_a_library_reference_is_scanned_as_the_file_it_points_to(self):
        # 'photo:studio-desk/1' is the second file of that theme, which the renderer resolves the same way (engine/assets.py)
        folder = os.path.join(self.library, 'photos', 'studio-desk'); os.makedirs(folder)
        cv2.imwrite(os.path.join(folder, 'a.png'), np.full((180, 320, 3), 40, np.uint8))
        cv2.imwrite(os.path.join(folder, 'b.png'), np.full((180, 320, 3), 220, np.uint8))
        clean = self.scan(self.reel([{'t0': 0, 't1': 2, 'image': 'photo:studio-desk/0'}]))
        self.assertEqual(clean[:2], (0, 'FACE SCAN CLEAN\n'))
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 2, 'image': 'photo:studio-desk/1'}]))
        self.assertEqual(code, 1); self.assertIn(f"reel1  {os.path.join(folder, 'b.png')}  in 0  -> faces at ['image']", out)

    def test_a_library_reference_to_a_theme_that_is_not_there_is_flagged_not_skipped(self):
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 2, 'image': 'photo:no-such-theme/0'}]))
        self.assertEqual(code, 1)
        self.assertIn('photo:no-such-theme/0  -> not scanned: not found (as a file or in the asset library)', out)

    def test_a_clip_with_a_face_and_black_frames_is_flagged_for_both(self):
        clip = self.clip([200] * 20 + [0] * 10)                           # bright for 2 s, then black, 10 fps
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 3, 'image': clip}]))
        self.assertEqual(code, 1); self.assertIn('-> black/ended frames at [2.0, 2.1', out); self.assertIn('-> faces at [0.0, 0.25, 0.5', out); self.assertNotIn('np.float64', out)
        self.assertIn('FACE SCAN 2 window(s)', out)

    def test_an_upper_case_extension_is_still_scanned_as_a_clip(self):     # it was read as a still: "cannot read this image"
        clip = self.clip([200] * 20, name='IMG_0012.MP4')
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 1, 'image': clip}]))
        self.assertEqual(code, 1); self.assertIn('-> faces at [0.0, 0.25, 0.5, 0.75]', out); self.assertNotIn('cannot read', out)

    def test_a_window_longer_than_the_clip_is_flagged_as_ended(self):
        clip = self.clip([100] * 10)                                      # 1 s of mid-grey, no face
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 3, 'image': clip}]))
        self.assertEqual(code, 1); self.assertIn("-> black/ended frames at [", out); self.assertIn("'END']", out); self.assertNotIn('faces at', out)

    def test_a_clip_that_is_dark_all_the_way_is_not_flagged_for_its_black_frames(self):
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 2, 'image': self.clip([5] * 30)}]))      # a product on black
        self.assertEqual((code, out), (0, 'FACE SCAN CLEAN\n'))

    def test_in_moves_the_window_into_the_clip(self):
        clip = self.clip([40] * 20 + [220] * 20)                          # dark for 2 s, then bright
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 4, 'clips': [{'image': clip, 'dur': 1.5, 'in': 0}, {'image': clip, 'dur': 1.5, 'in': 2.0}]}]))
        self.assertEqual(code, 1); self.assertEqual(out.count('-> faces at'), 1); self.assertIn('in 2.0  -> faces at [2.0', out)

    def test_a_clip_without_its_own_image_is_scanned_as_the_scene_image_the_renderer_plays(self):
        clip = self.clip([40] * 20 + [220] * 40)                          # dark for 2 s, then bright for 4 s
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 4, 'image': clip, 'clips': [{'in': 0, 'dur': 1}, {'in': 2}]}]))   # both clips take the scene's image
        self.assertEqual(code, 1); self.assertEqual(out.count('-> faces at'), 1); self.assertIn('in 2  -> faces at [2.0', out)   # it was skipped as "a scene without B-roll": CLEAN

    def test_the_last_clip_is_scanned_up_to_the_end_of_its_scene_whatever_dur_it_says(self):
        dark, clip = self.clip([40] * 40), self.clip([40] * 10 + [220] * 40)   # the second clip has a face from 1 s on
        code, out, _ = self.scan(self.reel([{'t0': 0, 't1': 4, 'clips': [{'image': dark, 'dur': 1}, {'image': clip, 'dur': 1}]}]))   # it runs 3 s, not the 1 s it names
        self.assertEqual(code, 1); self.assertIn('-> faces at [1.0', out)

    def test_a_plan_that_cannot_be_read_is_reported_and_the_other_reels_are_still_scanned(self):
        broken = os.path.join(self.dir, 'broken'); os.makedirs(broken)
        with open(os.path.join(broken, 'plan.json'), 'w', encoding='utf-8') as f: f.write('{not json')
        nothing = os.path.join(self.dir, 'nothing'); os.makedirs(nothing)
        wrong = self.reel([], name='wrong')
        with open(os.path.join(wrong, 'plan.json'), 'w', encoding='utf-8') as f: f.write('["a"]')
        ok = self.reel([{'t0': 0, 't1': 2, 'image': self.image(220)}], name='faces')
        code, out, _ = self.scan(broken, nothing, wrong, ok)
        self.assertEqual(code, 1)
        self.assertIn(f'{broken}  -> not scanned: plan.json is missing or not valid JSON', out); self.assertIn(f'{nothing}  -> not scanned: plan.json is missing', out)
        self.assertIn(f'{wrong}  -> not scanned: plan.json is not a JSON object', out); self.assertIn('faces  ', out)
        self.assertTrue(out.endswith('FACE SCAN 4 window(s) to look at\n'))

    def test_a_field_of_the_wrong_type_is_reported_not_a_traceback_and_the_other_reels_are_still_scanned(self):
        img = self.image(40)
        bad = [self.reel([{'t0': 0, 't1': 2, 'image': 5}], name='image'), self.reel([{'t0': 0, 't1': 2, 'image': img, 'crop': [0, 0, 1]}], name='crop'),
               self.reel([{'t0': 0, 't1': 3, 'clips': [{'image': img, 'dur': '1'}, {'image': img}]}], name='dur')]
        code, out, err = self.scan(*bad, self.reel([{'t0': 0, 't1': 2, 'image': img}], name='fine'))
        self.assertEqual(code, 1); self.assertNotIn('Traceback', err)
        for name, said in (('image', 'scene 0: "image" must be text'), ('crop', 'scene 0: "crop" must be [x0, y0, x1, y1]'), ('dur', 'scene 0, clip 0: "dur" must be a number')):
            self.assertIn(f'{os.path.join(self.dir, name)}  -> not scanned: plan.json {said}', out)
        self.assertTrue(out.endswith('FACE SCAN 3 window(s) to look at\n'))

    def test_a_nan_or_infinite_time_is_reported_not_a_numpy_traceback(self):
        clip = self.clip([40] * 20)
        bad = [self.reel([{'t0': float('nan'), 't1': 3, 'image': clip}], name='t0'), self.reel([{'t0': 0, 't1': float('inf'), 'image': clip}], name='t1'),
               self.reel([{'t0': 0, 't1': 3, 'clips': [{'image': clip, 'dur': float('nan')}, {'image': clip}]}], name='dur')]
        code, out, err = self.scan(*bad)
        self.assertEqual(code, 1); self.assertNotIn('Traceback', err)
        for name, said in (('t0', 'scene 0 has no numeric t0 and t1'), ('t1', 'scene 0 has no numeric t0 and t1'), ('dur', 'scene 0, clip 0: "dur" must be a number')):
            self.assertIn(f'{os.path.join(self.dir, name)}  -> not scanned: plan.json {said}', out)
        self.assertTrue(out.endswith('FACE SCAN 3 window(s) to look at\n'))

    def test_without_a_reel_folder_it_prints_the_usage_and_does_not_report_clean(self):
        code, out, err = self.scan()
        self.assertEqual(code, 1); self.assertIn('python3 tools/broll_face_scan.py <reel_dir>', err); self.assertNotIn('FACE SCAN', out + err)

    def test_h_and_help_print_the_usage_on_stdout_and_exit_0_and_another_option_does_not(self):
        for flag in ('-h', '--help'):
            with self.subTest(flag=flag):
                r = subprocess.run([sys.executable, SCAN, flag], capture_output=True, text=True, encoding='utf-8')
                self.assertEqual((r.returncode, r.stderr), (0, '')); self.assertIn('python3 tools/broll_face_scan.py <reel_dir>', r.stdout); self.assertNotIn('FACE SCAN', r.stdout)
        r = subprocess.run([sys.executable, SCAN, '--nope'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual((r.returncode, r.stdout), (1, '')); self.assertIn('python3 tools/broll_face_scan.py <reel_dir>', r.stderr)


if __name__ == '__main__':
    unittest.main()
