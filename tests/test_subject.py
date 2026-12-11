"""Tests for engine/subject.py: wood_mask (which pixels of a frame look like wood) and combined_alpha (the matte of the person plus the
chair that graphics are placed behind), and where the module finds chair_mask.png.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need numpy and OpenCV. Importing subject.py reads chair_mask.png, so the module is loaded here from a temporary folder holding an
empty (all-black) 1920x1080 mask, under the name subject_under_test; the real mask is never needed. Tests that want a chair swap in
their own CHAIR / CHAIR_D arrays for the duration of the test. No fonts, no video and nothing left on disk.
"""
import importlib.util, os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
import numpy as np
import cv2

H, W = 1920, 1080
SUBJECT_PY = os.path.join(ROOT, 'engine', 'subject.py')


def load_subject(name='subject_under_test', **env):
    """Import engine/subject.py as `name` with the environment variables given as keyword arguments set (a value of None removes the
    variable). The caller says where chair_mask.png is by passing REEL_REEL_DIR and / or REEL_WORK."""
    with mock.patch.dict(os.environ):
        for k, v in env.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        spec = importlib.util.spec_from_file_location(name, SUBJECT_PY); mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    return mod


def mask_folder(value):
    """A temporary folder holding chair_mask.png: a 1920x1080 image filled with `value` (0 or 255), or the given uint8 array. The caller
    closes it."""
    d = tempfile.TemporaryDirectory()
    cv2.imwrite(os.path.join(d.name, 'chair_mask.png'), value if isinstance(value, np.ndarray) else np.full((H, W), value, np.uint8))
    return d


_boot = mask_folder(0)
S = load_subject(REEL_REEL_DIR=_boot.name)      # the module under test: no chair unless a test supplies one
_boot.cleanup()


def frame(bgr=(120, 120, 120)):
    return np.full((H, W, 3), bgr, np.uint8)


def alpha_with(*rects, value=255):
    """uint8 person alpha with the (y0, y1, x0, x1) rectangles set to `value`."""
    pa = np.zeros((H, W), np.uint8)
    for y0, y1, x0, x1 in rects: pa[y0:y1, x0:x1] = value
    return pa


def bgr_from_hsv(h, s, v):
    c = tuple(int(x) for x in cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0])
    assert tuple(int(x) for x in cv2.cvtColor(np.uint8([[list(c)]]), cv2.COLOR_BGR2HSV)[0, 0]) == (h, s, v), (c, (h, s, v))   # exact round trip
    return c


WOOD = bgr_from_hsv(15, 200, 200)


class WhereTheChairMaskComesFrom(unittest.TestCase):
    def test_it_is_read_from_reel_reel_dir_as_a_float_between_0_and_1(self):
        with mask_folder(255) as full, mask_folder(0) as empty:
            a = load_subject('subject_full', REEL_REEL_DIR=full); b = load_subject('subject_empty', REEL_REEL_DIR=empty)
        self.assertEqual((a.CHAIR.dtype, a.CHAIR.shape), (np.float32, (H, W)))
        self.assertEqual((float(a.CHAIR.min()), float(a.CHAIR.max())), (1.0, 1.0))
        self.assertEqual(float(b.CHAIR.max()), 0.0)

    def test_chair_d_is_the_part_of_the_mask_above_one_half_grown_by_2_px(self):
        m = np.zeros((H, W), np.uint8); m[700:900, 400:600] = 255; m[1000:1100, 400:500] = 128; m[1200:1300, 400:500] = 127
        with mask_folder(m) as d: mod = load_subject('subject_chair_d', REEL_REEL_DIR=d)
        D = mod.CHAIR_D
        self.assertEqual((D.dtype, D.shape), (np.float32, (H, W)))
        self.assertEqual((float(D[800, 500]), float(D[800, 601]), float(D[800, 602])), (1.0, 1.0, 0.0))      # 2 px past x 599, not 3
        self.assertEqual((float(D[698, 500]), float(D[697, 500])), (1.0, 0.0))
        self.assertEqual(float(D[1050, 450]), 1.0)                          # 128 / 255 is above one half
        self.assertEqual(float(D[1250, 450]), 0.0)                          # 127 / 255 is not
        self.assertAlmostEqual(float(mod.CHAIR[1250, 450]), 127 / 255, places=6)

    def test_without_reel_reel_dir_it_falls_back_to_reel_work_and_an_empty_one_counts_as_unset(self):
        with mask_folder(255) as work:
            for unset in (None, ''):
                mod = load_subject('subject_work', REEL_REEL_DIR=unset, REEL_WORK=work)
                self.assertEqual(float(mod.CHAIR.min()), 1.0, repr(unset))

    def test_reel_reel_dir_wins_over_reel_work(self):
        with mask_folder(255) as work, mask_folder(0) as reel:
            mod = load_subject('subject_both', REEL_REEL_DIR=reel, REEL_WORK=work)
        self.assertEqual(float(mod.CHAIR.max()), 0.0)


class LeftEdgeStrip(unittest.TestCase):
    """EXCL is 0 inside the strip x < 165, y 640-995 (a polygon, cut diagonally at the bottom right) and 1 elsewhere, blurred a little."""
    def test_it_is_zero_inside_the_strip_and_one_outside_it(self):
        E = S.EXCL
        self.assertEqual((E.shape, E.dtype), ((H, W), np.float32))
        for y, x in ((800, 50), (700, 150), (985, 50), (660, 10)): self.assertLess(float(E[y, x]), 0.01, (y, x))
        for y, x in ((800, 300), (500, 50), (1100, 50), (700, 180), (630, 50), (1005, 50)): self.assertGreater(float(E[y, x]), 0.99, (y, x))

    def test_the_edges_of_the_strip_are_at_y_640_x_165_and_y_995_give_or_take_the_blur(self):
        E = S.EXCL
        self.assertLess(float(E[646, 50]), 0.1); self.assertGreater(float(E[634, 50]), 0.9)         # top, y 640
        self.assertLess(float(E[700, 158]), 0.03); self.assertGreater(float(E[700, 172]), 0.9)      # right, x 165
        self.assertLess(float(E[989, 50]), 0.03); self.assertGreater(float(E[1001, 50]), 0.9)       # bottom, y 995

    def test_the_edge_is_blurred_over_a_few_pixels_not_a_hard_step(self):
        E = S.EXCL
        for y, want in ((636, 0.88), (638, 0.69), (640, 0.43), (642, 0.2), (644, 0.07)): self.assertAlmostEqual(float(E[y, 50]), want, delta=0.05)

    def test_the_bottom_right_corner_of_the_strip_is_cut_on_the_slant(self):
        E = S.EXCL
        self.assertLess(float(E[940, 130]), 0.01)         # the slant runs from (165, 860) to (120, 995): at y 940 it is at x about 138
        self.assertGreater(float(E[940, 160]), 0.99)


class WoodMask(unittest.TestCase):
    def test_wood_colour_is_1_and_anything_else_0_with_the_float32_shape_of_the_frame(self):
        m = S.wood_mask(frame(WOOD))
        self.assertEqual((m.dtype, m.shape), (np.float32, (H, W)))
        self.assertEqual((float(m.min()), float(m.max())), (1.0, 1.0))
        self.assertEqual(float(S.wood_mask(frame((120, 120, 120))).max()), 0.0)
        self.assertEqual(float(S.wood_mask(frame((255, 0, 0))).max()), 0.0)        # pure blue

    def at_centre(self, colour):
        f = frame((120, 120, 120)); f[900:1000, 400:500] = colour
        return float(S.wood_mask(f)[950, 450])

    def test_hue_8_to_24_counts(self):
        self.assertEqual(self.at_centre(bgr_from_hsv(8, 200, 200)), 1.0)
        self.assertEqual(self.at_centre(bgr_from_hsv(24, 200, 200)), 1.0)
        self.assertEqual(self.at_centre(bgr_from_hsv(7, 200, 200)), 0.0)
        self.assertEqual(self.at_centre(bgr_from_hsv(25, 200, 200)), 0.0)

    def test_saturation_needs_to_be_above_70(self):
        self.assertEqual(self.at_centre(bgr_from_hsv(15, 71, 255)), 1.0)
        self.assertEqual(self.at_centre(bgr_from_hsv(15, 70, 255)), 0.0)

    def test_value_needs_to_be_above_60(self):
        self.assertEqual(self.at_centre(bgr_from_hsv(15, 255, 61)), 1.0)
        self.assertEqual(self.at_centre(bgr_from_hsv(15, 255, 60)), 0.0)

    def test_the_mask_is_grown_by_1_px_and_blurred_with_sigma_1_5_round_a_wood_patch(self):
        f = frame(); f[900:1000, 400:500] = WOOD                       # wood fills x 400-499
        m = S.wood_mask(f)
        for x, want in ((496, 0.999), (498, 0.955), (499, 0.846), (500, 0.633), (501, 0.367), (502, 0.154), (504, 0.009), (508, 0.0)):
            self.assertAlmostEqual(float(m[950, x]), want, delta=0.03, msg=f'x {x}')
        for y, want in ((897, 0.154), (899, 0.633), (900, 0.846)):      # the same on the top edge (wood from y 900)
            self.assertAlmostEqual(float(m[y, 450]), want, delta=0.03, msg=f'y {y}')


class CombinedAlpha(unittest.TestCase):
    def test_it_is_float32_between_0_and_1_the_size_of_the_frame(self):
        a = S.combined_alpha(frame(), alpha_with((700, 900, 400, 700)))
        self.assertEqual((a.dtype, a.shape), (np.float32, (H, W)))
        self.assertTrue(0.0 <= float(a.min()) and float(a.max()) <= 1.0)

    def test_no_person_and_no_chair_gives_nothing(self):
        self.assertEqual(float(S.combined_alpha(frame(), alpha_with()).max()), 0.0)

    def test_a_person_is_kept_inside_and_dropped_outside_with_a_soft_edge_a_few_pixels_wide(self):
        a = S.combined_alpha(frame(), alpha_with((700, 900, 400, 700)))
        self.assertEqual(float(a[800, 550]), 1.0)
        self.assertEqual(float(a[500, 550]), 0.0)
        col = a[:, 550]
        self.assertLess(float(col[698]), 0.05)               # just above the person's first row (y 700)
        self.assertTrue(0.1 < float(col[700]) < 0.4)         # the edge pixel itself is only part way up
        self.assertTrue(0.6 < float(col[701]) < 0.9)
        self.assertGreater(float(col[703]), 0.99)
        self.assertLess(float(col[901]), 0.05)               # the last row is y 899

    def test_the_person_alpha_is_read_as_uint8_0_to_255(self):
        a = S.combined_alpha(frame(), alpha_with((700, 900, 400, 700), (700, 900, 700, 715), value=255))
        self.assertGreater(float(a[800, 706]), 0.99)

    def test_pixels_in_the_left_edge_strip_are_cut_but_the_rest_of_the_person_stays(self):
        a = S.combined_alpha(frame(), alpha_with((700, 900, 20, 400)))
        self.assertEqual(float(a[800, 100]), 0.0)
        self.assertEqual(float(a[800, 300]), 1.0)
        a = S.combined_alpha(frame(), alpha_with((400, 600, 20, 400)))        # higher up: above the strip (y < 640)
        self.assertEqual(float(a[500, 100]), 1.0)

    def test_small_blobs_are_dropped_when_there_is_a_bigger_one_but_a_lone_small_one_stays(self):
        a = S.combined_alpha(frame(), alpha_with((700, 800, 400, 500), (1300, 1350, 700, 750)))     # 10 000 px and 2 500 px
        self.assertEqual(float(a[750, 450]), 1.0)
        self.assertEqual(float(a[1325, 725]), 0.0)
        a = S.combined_alpha(frame(), alpha_with((1300, 1350, 700, 750)))
        self.assertEqual(float(a[1325, 725]), 1.0)

    def test_the_blob_limit_is_6000_pixels(self):
        big = (1500, 1700, 100, 600)
        for rows, cols, hole, kept in ((60, 100, False, True), (60, 100, True, False), (59, 100, False, False)):
            pa = alpha_with((300, 300 + rows, 300, 300 + cols), big)
            if hole: pa[330, 350] = 0                                       # 5 999 px
            a = S.combined_alpha(frame(), pa)
            self.assertEqual(float(a[300 + rows // 2, 320]) == 1.0, kept, (rows, cols, hole))

    def test_alpha_above_0_9_is_solid_enough_to_count_as_the_person(self):
        a = S.combined_alpha(frame(), alpha_with((700, 900, 400, 700), value=242))             # 242 / 255 = 0.949
        self.assertAlmostEqual(float(a[800, 550]), 242 / 255, places=4)

    def test_a_soft_fringe_is_kept_within_about_22_px_of_the_solid_part_and_cut_beyond(self):
        pa = alpha_with((700, 900, 400, 600)); pa[700:900, 600:660] = 128                       # a 60 px wide half-transparent band
        a = S.combined_alpha(frame(), pa)
        self.assertAlmostEqual(float(a[800, 610]), 128 / 255, delta=0.02)
        self.assertEqual(float(a[800, 630]), 0.0)
        self.assertEqual(float(a[800, 655]), 0.0)

    def test_blobs_that_touch_only_at_a_corner_are_one_blob(self):
        pa = alpha_with((300, 380, 300, 360), (380, 430, 360, 460))                              # 4 800 and 5 000 px, meeting at one corner
        a = S.combined_alpha(frame(), pa)
        self.assertEqual(float(a[340, 330]), 1.0); self.assertEqual(float(a[405, 410]), 1.0)     # together over 6 000, and the only blob: kept

    def test_the_size_of_a_blob_counts_its_pixels_above_a_quarter_of_full_alpha(self):
        solid = (300, 359, 300, 400)                                                              # 5 900 px: just under the limit
        big = (1500, 1700, 100, 600)
        pa = alpha_with(solid, big); pa[359:361, 300:400] = 100                                   # + 200 px at 0.39: 6 100, kept
        self.assertEqual(float(S.combined_alpha(frame(), pa)[330, 350]), 1.0)
        pa = alpha_with(solid, big); pa[359:361, 300:400] = 60                                    # + 200 px at 0.235: still 5 900, dropped
        self.assertEqual(float(S.combined_alpha(frame(), pa)[330, 350]), 0.0)

    def test_wood_coloured_edges_of_the_person_are_faded_but_the_solid_part_stays(self):
        pa = alpha_with((700, 900, 400, 600)); pa[700:900, 600:615] = 128      # a solid body and a half-transparent 15 px fringe beside it
        grey = S.combined_alpha(frame(), pa); wood = S.combined_alpha(frame(WOOD), pa)
        self.assertGreater(float(grey[800, 607]), 0.4)                       # the fringe shows against a grey room
        self.assertLess(float(wood[800, 607]), 0.01)                        # and is wiped when it is the colour of wood
        self.assertEqual(float(wood[800, 500]), 1.0)

    def test_a_chair_alone_is_drawn_unless_it_is_wood_coloured_and_far_from_the_person(self):
        chair = np.zeros((H, W), np.float32); chair[700:900, 400:600] = 1.0
        d = cv2.dilate((chair > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
        with mock.patch.object(S, 'CHAIR', chair), mock.patch.object(S, 'CHAIR_D', d):
            grey = S.combined_alpha(frame(), alpha_with()); wood = S.combined_alpha(frame(WOOD), alpha_with())
        self.assertEqual(float(grey[800, 500]), 1.0)
        self.assertEqual(float(grey[500, 500]), 0.0)
        self.assertEqual(float(wood.max()), 0.0)

    def test_the_chair_keeps_its_wood_colour_close_to_the_person(self):
        chair = np.zeros((H, W), np.float32); chair[700:900, 300:600] = 1.0
        d = cv2.dilate((chair > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
        pa = alpha_with((700, 900, 300, 450))                                 # the person covers the left half of the chair
        with mock.patch.object(S, 'CHAIR', chair), mock.patch.object(S, 'CHAIR_D', d):
            a = S.combined_alpha(frame(WOOD), pa)
        self.assertEqual(float(a[800, 400]), 1.0)                            # the person
        self.assertGreater(float(a[800, 460]), 0.9)                          # 10 px beyond them: still the chair
        self.assertEqual(float(a[800, 490]), 0.0)                            # 40 px beyond (more than 17): wood-coloured, so not the chair
        self.assertEqual(float(a[800, 560]), 0.0)

    def test_the_chair_joins_the_person_when_it_is_not_wood_coloured(self):
        chair = np.zeros((H, W), np.float32); chair[700:900, 300:600] = 1.0
        d = cv2.dilate((chair > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
        with mock.patch.object(S, 'CHAIR', chair), mock.patch.object(S, 'CHAIR_D', d):
            a = S.combined_alpha(frame(), alpha_with((700, 900, 300, 450)))
        self.assertEqual(float(a[800, 560]), 1.0)

    def test_thin_bits_of_the_chair_mask_are_opened_away_but_the_solid_part_stays(self):
        chair = np.zeros((H, W), np.float32); chair[700:900, 400:600] = 1.0; chair[798:801, 600:700] = 1.0     # a 3 px spur 100 px long
        d = cv2.dilate((chair > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
        with mock.patch.object(S, 'CHAIR', chair), mock.patch.object(S, 'CHAIR_D', d):
            a = S.combined_alpha(frame(), alpha_with())
        self.assertEqual(float(a[800, 500]), 1.0)
        self.assertLess(float(a[799, 650]), 0.01)

    def test_the_matte_of_the_person_is_not_changed(self):
        pa = alpha_with((700, 900, 400, 700)); before = pa.copy(); S.combined_alpha(frame(), pa)
        self.assertTrue(np.array_equal(pa, before))


if __name__ == '__main__':
    unittest.main()
