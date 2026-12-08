"""Tests for tools/memory.py `suggest`: the next template and the free hooks that memory/CONTEXT.md and
`python3 tools/memory.py suggest` hand to every agent before an edit; and that a content log it cannot read is never
logged over.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They read a content log written to a temporary folder, never memory/content_log.json, so the results do not depend on
which reels have been delivered and nothing under memory/ is read or written. They need what memory.suggest imports
(engine/hooks.py and engine/templates.py: NumPy and OpenCV).
"""
import json, os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import memory
from hooks import HOOKS
from templates import TEMPLATES

ENERGIES = ('high', 'medium', 'calm')


def hooks_of(energy):
    return sorted(h for h, v in HOOKS.items() if v[2] == energy)


class Suggest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(memory, 'LOG', os.path.join(tmp.name, 'content_log.json'))
        patch.start(); self.addCleanup(patch.stop)
        self.log([])

    def log(self, reels):
        """reels newest first, as memory.log_reel keeps them."""
        with open(memory.LOG, 'w', encoding='utf-8') as f:
            json.dump({'reels': reels}, f)

    def test_hooks_match_the_energy_and_never_a_blocked_one(self):
        for e in ENERGIES:
            blocked = hooks_of(e)[:1]
            s = memory.suggest(e, recent=blocked)
            self.assertTrue(s['hooks'], e)
            self.assertTrue(all(HOOKS[h][2] == e for h in s['hooks']), (e, s['hooks']))
            self.assertNotIn(blocked[0], s['hooks'])
            self.assertEqual(s['blocked_hooks'], blocked)

    def test_at_most_four_hooks_and_three_templates(self):
        for e in ENERGIES + ('any',):
            s = memory.suggest(e, recent=[])
            self.assertLessEqual(len(s['hooks']), 4)
            self.assertEqual(len(s['templates']), 3)

    def test_with_every_hook_of_that_energy_blocked_other_free_hooks_are_offered(self):
        blocked = hooks_of('calm')
        s = memory.suggest('calm', recent=blocked)
        self.assertTrue(s['hooks'])
        self.assertFalse(set(s['hooks']) & set(blocked))

    def test_by_default_the_hooks_of_the_five_newest_reels_are_blocked(self):
        order = ['neg_flash', 'red_wipe', 'halftone_iris', 'zoom_punch', 'letterbox_open', 'strip_slam']
        self.log([{'date': f'2026-11-{30 - i}', 'title': f'reel {i}', 'hook': h, 'template': 1} for i, h in enumerate(order)])
        s = memory.suggest('any')
        self.assertEqual(s['blocked_hooks'], sorted(order[:5]))
        self.assertNotIn('strip_slam', s['blocked_hooks'])           # the 6th-newest reel's hook is free again

    def test_templates_fit_the_energy_or_are_medium(self):
        for e in ENERGIES:
            for t in memory.suggest(e, recent=[])['templates']:
                self.assertIn(TEMPLATES[t]['energy'], (e, 'medium'), (e, t))

    def test_templates_least_used_in_the_last_six_reels_come_first(self):
        self.assertEqual(memory.suggest('calm', recent=[])['templates'], [2, 3, 4])
        self.log([{'template': 2}, {'template': 2}, {'template': 3}])
        self.assertEqual(memory.suggest('calm', recent=[])['templates'], [4, 7, 8])
        self.log([{'template': 9}] * 6 + [{'template': 2}, {'template': 3}])    # only the 6 newest reels count
        self.assertEqual(memory.suggest('calm', recent=[])['templates'], [2, 3, 4])

    def test_a_missing_log_suggests_from_scratch(self):
        os.remove(memory.LOG)
        s = memory.suggest('high')
        self.assertEqual(s['blocked_hooks'], [])
        self.assertEqual(s['hooks'], [h for h, v in HOOKS.items() if v[2] == 'high'][:4])     # engine/hooks.py order


class BrokenLog(unittest.TestCase):
    TEXT = '{"reels": [\n<<<<<<< HEAD\n {"date": "2026-12-01", "title": "a reel", "hook": "neg_flash"}\n'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(memory, 'LOG', os.path.join(tmp.name, 'content_log.json'))
        patch.start(); self.addCleanup(patch.stop)
        with open(memory.LOG, 'w', encoding='utf-8') as f:
            f.write(self.TEXT)

    def test_logging_a_reel_stops_and_leaves_the_log_as_it_was(self):
        with self.assertRaises(SystemExit):
            memory.log_reel({'date': '2026-12-08', 'title': 'new reel', 'hook': 'zoom_punch'})
        with open(memory.LOG, encoding='utf-8') as f:
            self.assertEqual(f.read(), self.TEXT)

    def test_suggest_stops_instead_of_blocking_no_hooks(self):
        with self.assertRaises(SystemExit):
            memory.suggest('high')


if __name__ == '__main__':
    unittest.main()
