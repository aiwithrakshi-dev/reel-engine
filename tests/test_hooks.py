"""Tests for the hook library in engine/hooks.py: the HOOKS table, apply_hook() and pick_hook().

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only NumPy and OpenCV (what hooks.py already imports): the frames are synthetic noise, no media, fonts or
ffmpeg. They check how the hooks are wired together, not how any hook looks, so adding or retuning a hook does not
break them. The rule behind pick_hook is the one in the skill: a reel never repeats a recent hook.
"""
import os, sys, unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import hooks

ENERGIES = {'high', 'medium', 'calm'}


def noise_frame(seed=0):
    """A 1080 x 1920 float32 frame of seeded noise (0..255), the shape and range the hooks work on."""
    return np.random.RandomState(seed).uniform(0, 255, (hooks.H, hooks.W, 3)).astype(np.float32)


class HooksTable(unittest.TestCase):
    def test_every_entry_is_function_frames_energy_sfx(self):
        for name, (fn, frames, energy, sfx) in hooks.HOOKS.items():
            self.assertTrue(callable(fn), name)
            self.assertIsInstance(frames, int, name)
            self.assertGreater(frames, 0, name)
            self.assertIn(energy, ENERGIES, name)
            self.assertTrue(sfx.strip(), f'{name} has no paired SFX')

    def test_a_hook_is_filed_under_its_function_name(self):
        for name, (fn, _, _, _) in hooks.HOOKS.items():
            self.assertEqual(fn.__name__, name)

    def test_every_energy_has_at_least_one_hook(self):
        for energy in ENERGIES:
            self.assertTrue([k for k, v in hooks.HOOKS.items() if v[2] == energy], energy)


class ApplyHook(unittest.TestCase):
    def test_every_hook_changes_its_first_frame(self):
        base = noise_frame()
        for name in hooks.HOOKS:
            c = base.copy()
            hooks.apply_hook(name, c, 0)
            self.assertFalse(np.array_equal(c, base), f'{name} left frame 0 untouched')

    def test_nothing_is_drawn_before_the_start_or_after_the_last_frame(self):
        base = noise_frame(1)
        for name, (_, frames, _, _) in hooks.HOOKS.items():
            for g in (-1, frames, frames + 30):
                c = base.copy()
                hooks.apply_hook(name, c, g)
                self.assertTrue(np.array_equal(c, base), f'{name} changed frame {g}')

    def test_the_same_frame_gives_the_same_picture(self):
        base = noise_frame(2)
        for name in hooks.HOOKS:
            a, b = base.copy(), base.copy()
            hooks.apply_hook(name, a, 2)
            hooks.apply_hook(name, b, 2)
            self.assertTrue(np.array_equal(a, b), f'{name} is not repeatable')

    def test_the_canvas_is_changed_in_place_and_keeps_its_shape(self):
        c = noise_frame(3)
        before = c.shape
        hooks.apply_hook('red_wipe', c, 0)
        self.assertEqual(c.shape, before)
        self.assertEqual(c.dtype, np.float32)

    def test_an_unknown_hook_name_raises_keyerror(self):
        with self.assertRaises(KeyError):
            hooks.apply_hook('no_such_hook', noise_frame(), 0)


class PickHook(unittest.TestCase):
    def test_never_picks_a_recent_hook(self):
        names = sorted(hooks.HOOKS)
        for energy in ENERGIES:
            for seed in range(20):
                recent = names[seed % 4: seed % 4 + 3]
                self.assertNotIn(hooks.pick_hook(energy, recent, seed), recent)

    def test_picks_the_requested_energy_when_one_is_free(self):
        for energy in ENERGIES:
            for seed in range(10):
                self.assertEqual(hooks.HOOKS[hooks.pick_hook(energy, [], seed)][2], energy)

    def test_same_seed_same_hook_and_seeds_can_differ(self):
        self.assertEqual(hooks.pick_hook('high', [], 5), hooks.pick_hook('high', [], 5))
        self.assertGreater(len({hooks.pick_hook('high', [], s) for s in range(30)}), 1)

    def test_falls_back_to_the_next_energy_when_all_of_one_are_recent(self):
        high = [k for k, v in hooks.HOOKS.items() if v[2] == 'high']
        for seed in range(10):
            pick = hooks.pick_hook('high', high, seed)
            self.assertEqual(hooks.HOOKS[pick][2], 'medium')

    def test_when_every_hook_is_recent_only_the_newest_is_avoided(self):
        recent = sorted(hooks.HOOKS)
        for seed in range(10):
            self.assertNotEqual(hooks.pick_hook('calm', recent, seed), recent[-1])

    def test_an_unknown_energy_raises_keyerror(self):
        with self.assertRaises(KeyError):
            hooks.pick_hook('wild', [])


if __name__ == '__main__':
    unittest.main()
