"""Tests for the face-clear guard in engine/face_guard.py: the face zone's geometry, FaceZone.check and protect_face.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and OpenCV (what face_guard.py already imports): no fonts, media, models or ffmpeg, and nothing is
rendered. The rule they pin down is the one in AGENTS.md: no text, component or effect layer may sit on his face; a
layout that does must raise instead of reaching the reel.
"""
import os, sys, unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
from face_guard import FaceZone, protect_face

# The example in face_guard.py's header: cap top 505, chin 1100, head from x 330 to 750, with the default 24 px margin.
HEAD = dict(cap_top=505, chin=1100, x0=330, x1=750)


class ZoneGeometry(unittest.TestCase):
    def test_from_head_is_an_oval_around_the_head_plus_the_margin(self):
        z = FaceZone.from_head(**HEAD)
        self.assertEqual((z.cx, z.cy), (540, 802.5))
        self.assertEqual((z.rx, z.ry), (210 + 24, 297.5 + 24))

    def test_box_is_the_oval_bounding_box_in_whole_pixels(self):
        self.assertEqual(FaceZone.from_head(**HEAD).box, (306, 481, 774, 1124))

    def test_margin_widens_the_zone_on_every_side(self):
        tight, loose = FaceZone.from_head(**HEAD, margin=0), FaceZone.from_head(**HEAD, margin=40)
        for t, l, sign in zip(tight.box, loose.box, (-1, -1, 1, 1)):
            self.assertEqual(l - t, sign * 40)


class Hits(unittest.TestCase):
    def setUp(self):
        self.z = FaceZone(cx=500, cy=800, rx=100, ry=200, margin=0)

    def test_a_box_over_the_centre_hits(self):
        self.assertTrue(self.z.hits((450, 700, 550, 900)))

    def test_a_box_far_from_the_head_does_not_hit(self):
        self.assertFalse(self.z.hits((0, 0, 100, 100)))
        self.assertFalse(self.z.hits((900, 1500, 1000, 1600)))

    def test_touching_the_oval_counts_as_a_hit_one_pixel_away_does_not(self):
        self.assertTrue(self.z.hits((600, 700, 700, 900)))      # its left edge meets the oval's rightmost point
        self.assertFalse(self.z.hits((601, 700, 700, 900)))

    def test_it_is_an_oval_not_the_bounding_box(self):
        # A box whose corner is inside the oval's bounding rectangle (80 % along both radii) but outside the oval.
        box = (500 + 80, 800 + 160, 700, 1000)
        self.assertFalse(self.z.hits(box))
        self.assertTrue(self.z.hits((500 + 60, 800 + 120, 700, 1000)))   # 0.6 and 0.6: inside the oval


class Check(unittest.TestCase):
    def setUp(self):
        self.z = FaceZone.from_head(**HEAD)

    def test_a_clear_box_passes(self):
        self.z.check((65, 270, 960, 420), 'headline')            # above the cap

    def test_a_box_on_the_face_raises_with_what_where_and_when(self):
        with self.assertRaises(ValueError) as ctx:
            self.z.check((400, 700, 700, 760), 'caption', t=1.25)
        msg = str(ctx.exception)
        self.assertIn('caption (400, 700, 700, 760) sits on the face zone (306, 481, 774, 1124)', msg)
        self.assertIn('at 1.25s', msg)
        self.assertIn('move it above the cap, below the chin or beside the head', msg)

    def test_the_time_is_left_out_when_not_given(self):
        with self.assertRaises(ValueError) as ctx:
            self.z.check((500, 800, 600, 900))
        self.assertNotIn(' at ', str(ctx.exception))
        self.assertIn('layer', str(ctx.exception))               # the default name for the thing checked


class FromAlpha(unittest.TestCase):
    @staticmethod
    def matte(top=100, left=80, right=220, rows=400, cols=300):
        a = np.zeros((rows, cols), np.float32)
        a[top:, left:right] = 1.0
        return a

    def test_head_is_measured_from_the_matte(self):
        z = FaceZone.from_alpha([self.matte()], margin=0)
        # cap top = first solid row (100); width = columns 80..219; chin = top + 1.32 * width.
        self.assertAlmostEqual(z.cx, (80 + 219) / 2)
        self.assertAlmostEqual(z.rx, (219 - 80) / 2)
        self.assertAlmostEqual(z.cy, (100 + 100 + 1.32 * 139) / 2)

    def test_dy_moves_the_zone_down(self):
        a, b = FaceZone.from_alpha([self.matte()], dy=0), FaceZone.from_alpha([self.matte()], dy=30)
        self.assertAlmostEqual(b.cy - a.cy, 30)
        self.assertAlmostEqual(b.ry, a.ry)

    def test_the_highest_cap_and_widest_head_over_all_frames_win(self):
        low, high = self.matte(top=140, left=100, right=200), self.matte(top=100, left=80, right=220)
        z = FaceZone.from_alpha([low, high], margin=0)
        self.assertAlmostEqual(z.rx, (219 - 80) / 2)
        self.assertAlmostEqual(z.cy - z.ry, 100)                 # the top of the zone is the highest cap

    def test_frames_without_a_person_are_skipped_and_all_empty_is_an_error(self):
        empty = np.zeros((400, 300), np.float32)
        z = FaceZone.from_alpha([empty, self.matte()], margin=0)
        self.assertAlmostEqual(z.rx, (219 - 80) / 2)
        with self.assertRaises(ValueError):
            FaceZone.from_alpha([empty])

    def test_head_ratio_sets_how_far_below_the_cap_the_chin_is(self):
        z = FaceZone.from_alpha([self.matte()], margin=0, head_ratio=1.5)
        self.assertAlmostEqual(z.cy, (100 + 100 + 1.5 * 139) / 2)      # chin = top + 1.5 * width, not the default 1.32

    def test_a_narrow_shape_is_not_a_person_the_centre_columns_must_be_mostly_solid(self):
        narrow = np.zeros((400, 300), np.float32); narrow[100:, 130:170] = 1.0       # 40 of the 120 centre columns: mean 0.33
        z = FaceZone.from_alpha([narrow, self.matte()], margin=0)
        self.assertAlmostEqual(z.rx, (219 - 80) / 2)                   # measured from the real head alone
        with self.assertRaises(ValueError):
            FaceZone.from_alpha([narrow])

    def test_a_frame_whose_head_ends_before_the_row_120_px_down_is_skipped_not_measured(self):
        cap = np.zeros((400, 300), np.float32); cap[100:160, 80:220] = 1.0           # 60 rows tall: nothing solid on the probe row
        low = self.matte(top=140, left=100, right=200)
        z = FaceZone.from_alpha([cap, low], margin=0)
        self.assertAlmostEqual(z.rx, (199 - 100) / 2)                  # the cap frame's wider span and higher top are ignored
        self.assertAlmostEqual(z.cy - z.ry, 140)

    def test_the_head_width_is_read_on_the_row_exactly_120_px_below_the_cap(self):
        a = np.zeros((400, 300), np.float32); a[100:220, 100:200] = 1.0; a[220:, 60:240] = 1.0     # narrow above row 220, wide from it
        self.assertAlmostEqual(FaceZone.from_alpha([a], margin=0).rx, (239 - 60) / 2)
        a[220:, 60:240] = 0.0; a[219:, 60:240] = 1.0; a[100:219, 100:200] = 1.0                    # the wide part starts one row early: still the row-220 span
        self.assertAlmostEqual(FaceZone.from_alpha([a], margin=0).rx, (239 - 60) / 2)
        a[:] = 0.0; a[100:221, 100:200] = 1.0; a[221:, 60:240] = 1.0                               # one row late: the narrow span
        self.assertAlmostEqual(FaceZone.from_alpha([a], margin=0).rx, (199 - 100) / 2)

    def test_a_matte_shorter_than_120_px_below_the_cap_is_probed_on_its_last_row(self):
        z = FaceZone.from_alpha([self.matte(top=100, rows=150)], margin=0)
        self.assertAlmostEqual(z.rx, (219 - 80) / 2)


class Mask(unittest.TestCase):
    def test_it_is_a_float32_column_of_the_frame_size_1_on_the_face_and_0_far_from_it(self):
        zone = FaceZone(cx=300, cy=300, rx=120, ry=120, margin=0)
        m = zone.mask(600, 600)
        self.assertEqual((m.shape, m.dtype), ((600, 600, 1), np.float32))
        self.assertAlmostEqual(float(m[300, 300, 0]), 1.0, places=3)
        self.assertEqual(float(m[5, 5, 0]), 0.0)
        self.assertTrue(0.0 < float(m[300, 180, 0]) < 1.0)             # on the oval's edge the feather makes it a blend

    def test_the_first_call_decides_and_later_calls_get_the_same_mask_whatever_they_ask_for(self):
        zone = FaceZone(cx=300, cy=300, rx=120, ry=120, margin=0)
        first = zone.mask(600, 600, 18)
        self.assertIs(zone.mask(100, 100, 3), first)                   # documented: a zone is used at one frame size and feather per reel
        self.assertEqual(first.shape, (600, 600, 1))


class ProtectFace(unittest.TestCase):
    def test_a_face_that_was_not_black_is_restored_to_what_it_was_and_the_edge_is_a_blend(self):
        zone = FaceZone(cx=300, cy=300, rx=120, ry=120, margin=0)
        pre = np.full((600, 600, 3), 40.0, np.float32); canvas = np.full((600, 600, 3), 200.0, np.float32)
        protect_face(canvas, pre, zone)
        self.assertAlmostEqual(float(canvas[300, 300, 0]), 40.0, places=1)
        self.assertEqual(float(canvas[5, 5, 0]), 200.0)
        m = float(zone.mask()[300, 180, 0])
        self.assertAlmostEqual(float(canvas[300, 180, 0]), 200.0 * (1 - m) + 40.0 * m, places=3)     # canvas * (1 - mask) + pre * mask
        self.assertEqual(float(pre.min()), 40.0); self.assertEqual(float(pre.max()), 40.0)           # pre is only read

    def test_it_works_in_place_and_returns_nothing(self):
        zone = FaceZone(cx=150, cy=150, rx=100, ry=100, margin=0)     # wide enough that the 18 px feather leaves the centre at 1
        canvas = np.full((300, 300, 3), 255.0, np.float32); same = canvas
        self.assertIsNone(protect_face(canvas, np.zeros_like(canvas), zone)); self.assertIs(canvas, same)
        self.assertLess(float(canvas[150, 150, 0]), 1.0)
    def test_the_face_is_restored_and_the_rest_keeps_the_overlay(self):
        zone = FaceZone(cx=300, cy=300, rx=120, ry=120, margin=0)
        pre = np.zeros((600, 600, 3), np.float32)               # the frame before the effects
        canvas = np.full((600, 600, 3), 255.0, np.float32)      # the same frame after an effect covered it
        protect_face(canvas, pre, zone)
        self.assertLess(canvas[300, 300, 0], 1.0)                # centre of the face: back to the original
        self.assertEqual(canvas[5, 5, 0], 255.0)                 # far corner: effect untouched
        self.assertEqual(canvas[595, 300, 0], 255.0)

    def test_mask_is_built_once_per_zone(self):
        zone = FaceZone(cx=300, cy=300, rx=50, ry=50, margin=0)
        self.assertIs(zone.mask(600, 600), zone.mask(600, 600))


if __name__ == '__main__':
    unittest.main()
