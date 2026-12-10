"""Tests for engine/paths.py: where the engine looks for fonts, models and scratch files, and the env vars that move them.

Run from the repo root:
    python3 -m unittest discover -s tests -v

paths.py reads its REEL_* variables once, when it is imported, so the override rules are checked in a fresh Python with
a controlled environment. font_path() and work() read the module's values when called, so those are tested in-process
by pointing the module at temporary folders. Nothing outside the temporary folders is touched.
"""
import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ENGINE = os.path.join(ROOT, 'engine')
sys.path.insert(0, ENGINE)
import paths


def paths_in(env_vars):
    """Import paths.py in a new Python with only `env_vars` as REEL_* settings; return the values as a dict."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('REEL_')}
    env.update(env_vars)
    code = ("import sys, json; sys.path.insert(0, %r); import paths; "
            "print(json.dumps({k: getattr(paths, k) for k in ('HOME', 'WORK', 'FONTS', 'MODELS', 'D4', 'FONT_DIRS')}))" % ENGINE)
    out = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


class Defaults(unittest.TestCase):
    def test_everything_hangs_off_the_repo_root_by_default(self):
        p = paths_in({})
        self.assertEqual(os.path.realpath(p['HOME']), os.path.realpath(ROOT))
        self.assertEqual(p['WORK'], os.path.join(p['HOME'], 'work'))
        self.assertEqual(p['FONTS'], os.path.join(p['WORK'], 'fonts'))
        self.assertEqual(p['MODELS'], os.path.join(p['WORK'], 'models'))

    def test_the_font_search_list_starts_with_the_fonts_folder_and_has_no_blanks(self):
        p = paths_in({})
        self.assertEqual(p['FONT_DIRS'][0], p['FONTS'])
        self.assertTrue(all(p['FONT_DIRS']))
        self.assertIn(os.path.expanduser('~/.reel_engine/fonts'), p['FONT_DIRS'])


class EnvOverrides(unittest.TestCase):
    def test_reel_work_moves_the_fonts_and_models_with_it(self):
        p = paths_in({'REEL_WORK': '/scratch/reel'})
        self.assertEqual((p['WORK'], p['FONTS'], p['MODELS']), ('/scratch/reel', '/scratch/reel/fonts', '/scratch/reel/models'))

    def test_reel_home_moves_the_default_work_folder(self):
        p = paths_in({'REEL_HOME': '/opt/reel'})
        self.assertEqual((p['HOME'], p['WORK']), ('/opt/reel', '/opt/reel/work'))

    def test_reel_fonts_and_reel_models_win_over_work(self):
        p = paths_in({'REEL_WORK': '/scratch/reel', 'REEL_FONTS': '/f', 'REEL_MODELS': '/m'})
        self.assertEqual((p['FONTS'], p['MODELS']), ('/f', '/m'))
        self.assertEqual(p['FONT_DIRS'][0], '/f')

    def test_reel_d4_wins_over_the_default(self):
        self.assertEqual(paths_in({'REEL_D4': '/media/d4'})['D4'], '/media/d4')

    def test_an_empty_variable_counts_as_unset(self):
        p = paths_in({'REEL_WORK': '', 'REEL_FONTS': ''})
        self.assertEqual(p['WORK'], os.path.join(p['HOME'], 'work'))
        self.assertEqual(p['FONTS'], os.path.join(p['WORK'], 'fonts'))


class PatchedPaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp = tmp.name
        for name in ('FONT_DIRS', 'WORK'):
            old = getattr(paths, name); self.addCleanup(setattr, paths, name, old)

    def font_dir(self, name, *files):
        d = os.path.join(self.tmp, name); os.makedirs(d)
        for f in files:
            open(os.path.join(d, f), 'w').close()
        return d

    def test_font_path_finds_a_font_in_a_later_folder(self):
        a, b = self.font_dir('a'), self.font_dir('b', 'Inter.ttf')
        paths.FONT_DIRS = [a, b]
        self.assertEqual(paths.font_path('Inter.ttf'), os.path.join(b, 'Inter.ttf'))

    def test_font_path_prefers_the_earlier_folder(self):
        a, b = self.font_dir('a', 'Inter.ttf'), self.font_dir('b', 'Inter.ttf')
        paths.FONT_DIRS = [a, b]
        self.assertEqual(paths.font_path('Inter.ttf'), os.path.join(a, 'Inter.ttf'))

    def test_a_missing_font_names_the_file_the_folders_and_the_fix(self):
        a = self.font_dir('a')
        paths.FONT_DIRS = [a]
        with self.assertRaises(FileNotFoundError) as cm:
            paths.font_path('Nope.ttf')
        msg = str(cm.exception)
        self.assertIn('Nope.ttf', msg)
        self.assertIn(a, msg)
        self.assertIn('setup.sh', msg)

    def test_work_creates_the_scratch_folder_and_joins_the_parts(self):
        paths.WORK = os.path.join(self.tmp, 'scratch')
        self.assertEqual(paths.work('d4', 'a.wav'), os.path.join(paths.WORK, 'd4', 'a.wav'))
        self.assertTrue(os.path.isdir(paths.WORK))

    def test_work_does_not_create_the_subfolders(self):
        paths.WORK = os.path.join(self.tmp, 'scratch')
        paths.work('d4', 'a.wav')
        self.assertFalse(os.path.exists(os.path.join(paths.WORK, 'd4')))

    def test_work_with_no_parts_is_the_scratch_folder(self):
        paths.WORK = os.path.join(self.tmp, 'scratch')
        self.assertEqual(paths.work(), paths.WORK)


if __name__ == '__main__':
    unittest.main()
