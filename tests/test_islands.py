"""Tests for the time maps in engine/islands.py: snapped(), src_to_reel() and reel_to_src().

Run from the repo root:
    python3 -m unittest discover -s tests -v

islands.py holds one reel's speech islands (ISL, in source seconds) and nothing else, and it is replaced for each new
reel. So these tests state the rules every ISL list must obey and read the islands from the module, rather than
repeating one day's numbers: they keep passing when ISL changes. They need no audio, media or fonts.
"""
import os, sys, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import islands

FRAME = 0.04      # the grid the islands are snapped to: 25 fps
EPS = 1e-6


class Snapped(unittest.TestCase):
    def setUp(self):
        self.segs = islands.snapped()

    def test_one_segment_per_island(self):
        self.assertEqual(len(self.segs), len(islands.ISL))

    def test_every_edge_is_on_a_whole_frame(self):
        for a, b, _, _ in self.segs:
            for edge in (a, b):
                self.assertAlmostEqual(edge / FRAME, round(edge / FRAME), places=6)

    def test_islands_only_grow_and_by_less_than_a_frame_per_edge(self):
        # Snapping goes outward, so no speech is cut off, and never by a whole frame or more.
        for (a, b), (a2, b2, _, _) in zip(islands.ISL, self.segs):
            self.assertLessEqual(a2, a + EPS)
            self.assertGreaterEqual(b2, b - EPS)
            self.assertLess(a - a2, FRAME + EPS)
            self.assertLess(b2 - b, FRAME + EPS)

    def test_reel_time_starts_at_zero_and_has_no_gaps(self):
        self.assertEqual(self.segs[0][2], 0.0)
        for (_, _, _, prev_end), (_, _, start, _) in zip(self.segs, self.segs[1:]):
            self.assertAlmostEqual(start, prev_end, places=6)

    def test_each_segment_is_as_long_in_the_reel_as_in_the_source(self):
        for a, b, r0, r1 in self.segs:
            self.assertAlmostEqual(r1 - r0, b - a, places=6)

    def test_a_pause_is_cut_so_the_reel_is_shorter_than_the_source(self):
        # The point of the islands: each pause of 0.35 s or more between them is removed.
        if len(self.segs) < 2:
            self.skipTest('a single island has no pause to cut')
        self.assertLess(self.segs[-1][3], self.segs[-1][1] - self.segs[0][0])


class SrcToReel(unittest.TestCase):
    def setUp(self):
        self.segs = islands.snapped()

    def test_both_edges_of_each_island_map_to_its_reel_edges(self):
        for a, b, r0, r1 in self.segs:
            self.assertAlmostEqual(islands.src_to_reel(a), r0, places=6)
            self.assertAlmostEqual(islands.src_to_reel(b), r1, places=6)

    def test_inside_an_island_time_moves_one_to_one(self):
        a, b, r0, _ = self.segs[1]
        mid = (a + b) / 2
        self.assertAlmostEqual(islands.src_to_reel(mid), r0 + (mid - a), places=6)

    def test_a_time_in_a_cut_pause_has_no_reel_time(self):
        for (_, b1, _, _), (a2, _, _, _) in zip(self.segs, self.segs[1:]):
            if a2 - b1 > 2 * FRAME:               # a gap wide enough to have a middle
                self.assertIsNone(islands.src_to_reel((b1 + a2) / 2))

    def test_times_outside_the_whole_speech_have_no_reel_time(self):
        self.assertIsNone(islands.src_to_reel(self.segs[0][0] - 1))
        self.assertIsNone(islands.src_to_reel(self.segs[-1][1] + 1))


class ReelToSrc(unittest.TestCase):
    def setUp(self):
        self.segs = islands.snapped()

    def test_round_trip_inside_every_island(self):
        for a, b, _, _ in self.segs:
            for ts in (a, (a + b) / 2, b - FRAME):
                self.assertAlmostEqual(islands.reel_to_src(islands.src_to_reel(ts)), ts, places=6)

    def test_reel_start_is_the_first_island_start(self):
        self.assertAlmostEqual(islands.reel_to_src(0.0), self.segs[0][0], places=6)

    def test_the_joint_between_two_islands_belongs_to_the_later_one(self):
        for (_, _, _, r1), (a2, _, _, _) in zip(self.segs, self.segs[1:]):
            self.assertAlmostEqual(islands.reel_to_src(r1), a2, places=6)

    def test_a_negative_time_stays_at_the_first_island_start(self):
        self.assertAlmostEqual(islands.reel_to_src(-5.0), self.segs[0][0], places=6)

    def test_past_the_end_it_keeps_going_one_to_one_from_the_last_edge(self):
        _, b, _, r1 = self.segs[-1]
        self.assertAlmostEqual(islands.reel_to_src(r1), b, places=6)
        self.assertAlmostEqual(islands.reel_to_src(r1 + 2.5), b + 2.5, places=6)


class SnappingTolerances(unittest.TestCase):
    """The float tolerances in snapped(), src_to_reel() and reel_to_src(), pinned with islands made up for the test (patching ISL)."""
    def snapped(self, isl):
        with mock.patch.object(islands, 'ISL', isl): return islands.snapped()

    def test_an_edge_that_is_already_on_a_frame_does_not_grow_by_a_float_error(self):
        # 0.12 / 0.04 is 2.9999999999999996 in floating point: without the 1e-6 of a frame it would snap down to 0.08
        isl = [(round(k * 0.04, 2), round((k + 7) * 0.04, 2)) for k in range(1, 300)]
        for (a, b), (a2, b2, _, _) in zip(isl, self.snapped(isl)):
            self.assertEqual((a2, b2), (a, b))

    def test_an_edge_a_hair_off_a_frame_is_still_on_it_and_one_further_off_snaps_outward(self):
        self.assertEqual(self.snapped([(0.12 - 1e-9, 0.40 + 1e-9)])[0][:2], (0.12, 0.40))
        self.assertEqual(self.snapped([(0.12 + 1e-5, 0.40 + 1e-5)])[0][:2], (0.12, 0.44))     # the end is past the frame: the next one
        self.assertEqual(self.snapped([(0.12 - 1e-5, 0.40 - 1e-5)])[0][:2], (0.08, 0.40))     # the start is before the frame: the one before

    def test_src_to_reel_takes_a_time_a_microsecond_outside_an_island_edge_but_not_two(self):
        with mock.patch.object(islands, 'ISL', [(0.12, 0.40), (1.0, 1.2)]):
            self.assertAlmostEqual(islands.src_to_reel(0.12 - 5e-7), -5e-7, places=9)
            self.assertAlmostEqual(islands.src_to_reel(0.40 + 5e-7), 0.28 + 5e-7, places=9)
            self.assertIsNone(islands.src_to_reel(0.12 - 2e-6)); self.assertIsNone(islands.src_to_reel(0.40 + 2e-6))

    def test_reel_to_src_counts_a_time_within_a_nanosecond_of_a_joint_as_the_later_island(self):
        with mock.patch.object(islands, 'ISL', [(0.12, 0.40), (1.0, 1.2)]):             # the joint is at reel 0.28
            self.assertEqual(islands.reel_to_src(0.28), 1.0)
            self.assertEqual(islands.reel_to_src(0.28 - 1e-10), 1.0)
            self.assertAlmostEqual(islands.reel_to_src(0.28 - 1e-8), 0.40 - 1e-8, places=9)


if __name__ == '__main__':
    unittest.main()
