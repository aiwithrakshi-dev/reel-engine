"""Tests for engine/words.py: the baseline Kannada word stamps, old_reel_to_src() and the W table built from RAW.

Run from the repo root:
    python3 -m unittest discover -s tests -v

words.py maps each stamp of the old tightened reel to source time (old_reel_to_src) and on to the current reel (islands.src_to_reel),
and it does that when it is imported. ISL changes with every new reel, so these tests state the rules the table must obey and read
the islands from the module instead of repeating one day's numbers. They need no audio, media or fonts.
"""
import os, sys, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import islands
import words

OLD_END = sum(b - a for a, b in islands.ISL)       # length of the old reel: the islands laid end to end, not snapped to frames
NEW_END = islands.snapped()[-1][3]                 # length of the current reel


class OldReelToSrc(unittest.TestCase):
    def test_the_start_of_the_old_reel_is_the_start_of_the_first_island(self):
        self.assertAlmostEqual(words.old_reel_to_src(0), islands.ISL[0][0])

    def test_a_time_inside_an_island_is_offset_from_that_islands_start(self):
        for k, (a, b) in enumerate(islands.ISL[1:], 1):
            r0 = sum(y - x for x, y in islands.ISL[:k])
            with self.subTest(island=k):
                self.assertAlmostEqual(words.old_reel_to_src(r0 + 0.01), a + 0.01)

    def test_the_joint_between_two_islands_belongs_to_the_earlier_one(self):
        a, b = islands.ISL[0]
        self.assertAlmostEqual(words.old_reel_to_src(b - a), b)

    def test_the_end_of_the_old_reel_is_the_end_of_the_last_island(self):
        self.assertAlmostEqual(words.old_reel_to_src(OLD_END), islands.ISL[-1][1])

    def test_a_time_past_the_end_has_no_source_time(self):
        self.assertIsNone(words.old_reel_to_src(OLD_END + 0.01))
        self.assertIsNone(words.old_reel_to_src(1e6))


class Table(unittest.TestCase):
    STAMPS = [tok.split('@') for tok in words.RAW.split()]

    def test_there_is_one_entry_per_stamp_and_no_key_is_used_twice(self):
        keys = [k for k, _ in self.STAMPS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(sorted(words.W), sorted(keys))

    def test_stamps_run_forward_in_time(self):
        times = [float(v) for _, v in self.STAMPS]
        self.assertEqual(times, sorted(times))

    def test_every_value_is_minus_1_or_a_time_on_the_current_reel(self):
        for k, v in words.W.items():
            with self.subTest(word=k):
                self.assertTrue(v == -1 or 0 <= v <= NEW_END + 1e-3, v)

    def test_a_stamp_past_the_end_of_the_old_reel_is_minus_1_not_a_crash(self):
        late = [k for k, v in self.STAMPS if float(v) > OLD_END]
        for k in late:
            self.assertEqual(words.W[k], -1, k)

    def test_the_first_word_lands_at_its_source_time_on_the_reel(self):
        k, v = self.STAMPS[0]
        self.assertAlmostEqual(words.W[k], islands.src_to_reel(words.old_reel_to_src(float(v))), places=3)


if __name__ == '__main__':
    unittest.main()
