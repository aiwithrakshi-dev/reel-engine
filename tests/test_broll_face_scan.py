"""Tests for the two pure helpers in tools/broll_face_scan.py: shape_problem() (which plan.json files cannot be scanned at all)
and faces() (the crop + 960 px scaling in front of the face cascade).

Run from the repo root:
    python3 -m unittest discover -s tests -v

broll_face_scan.py is a script: importing it needs OpenCV's face model and starts scanning the reel folders on the command
line. So the tests take only the two definitions they need out of the file with `ast` and run those, with a stand-in
for the cascade (`casc`) that records the frame it was asked about. They need NumPy and OpenCV, but no models and no media.
"""
import ast, os, unittest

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
    ns = {'cv2': cv2, 'np': np, 'casc': casc, 'Sequence': tuple, 'annotations': None}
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
        for scene in ({}, {'t0': 0}, {'t1': 1}, {'t0': '0', 't1': 1}, {'t0': 0, 't1': None}):
            with self.subTest(scene=scene):
                self.assertEqual(shape_problem({'scenes': [{'t0': 0, 't1': 1}, scene]}), 'scene 1 has no numeric t0 and t1')

    def test_clips_must_be_a_list_of_objects(self):
        for clips in ('a', ['a'], {'image': 'x'}, 5, [{'image': 'x'}, None]):
            with self.subTest(clips=clips):
                self.assertEqual(shape_problem({'scenes': [{'t0': 0, 't1': 1, 'clips': clips}]}), 'scene 0: "clips" is not a list of clip objects')


class Faces(unittest.TestCase):
    def setUp(self):
        self.casc = FakeCascade(found=2); self.faces = _load(self.casc)['faces']

    def test_it_counts_what_the_cascade_finds_and_asks_for_faces_of_48_px_or_more(self):
        self.assertEqual(self.faces(np.zeros((1080, 1920, 3), np.uint8), None), 2)
        self.assertEqual(self.casc.seen, [((540, 960), (48, 48))])      # scaled to 960 px wide, grey (one channel)

    def test_the_crop_is_cut_out_first_as_fractions_of_the_frame(self):
        self.faces(np.zeros((1000, 2000, 3), np.uint8), [0.0, 0.0, 1.0, 0.5])     # the top half: 2000 x 500
        self.assertEqual(self.casc.seen[0][0], (240, 960))               # 4:1 scaled to 960 wide (the whole frame, 2:1, would be 480)


if __name__ == '__main__':
    unittest.main()
