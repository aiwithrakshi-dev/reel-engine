"""Tests for the early exits of tools/audio_audit.py: what it says, and that it makes nothing, when it is given no reel folder,
a folder without job.json, a machine without ffmpeg, a machine without one of its Python libraries, or a prep.json it cannot use.

Run from the repo root:
    python3 -m unittest discover -s tests -v

audio_audit.py is a script (importing it would start an audit), so each test runs it as a program with `subprocess`. The exits in
EarlyExits come before the script imports NumPy, soundfile and pyloudnorm and need only the standard library; MissingLibrary stands in a
soundfile that cannot be imported; WordRows needs the real libraries (it is skipped without them). No test rebuilds any audio.
LoudnessHelpers takes `mom` and `integ`, the two loudness measurements every check is built on, out of the script with `ast` and runs
them on made-up tones (it needs NumPy and pyloudnorm and is skipped without them).
"""
import ast, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SCRIPT = os.path.join(ROOT, 'tools', 'audio_audit.py')


def run_script(*args, path=None):
    """The script with `args`; `path` replaces PATH (the folder named there is searched for ffmpeg)."""
    env = dict(os.environ) if path is None else {**os.environ, 'PATH': path}
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env)


class EarlyExits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name

    def test_no_reel_folder_prints_the_usage(self):
        r = run_script()
        self.assertEqual(r.returncode, 1)
        self.assertIn('python3 tools/audio_audit.py <reel_dir>', r.stderr)

    def test_an_option_instead_of_a_folder_prints_the_usage_too(self):
        r = run_script('--nope')
        self.assertEqual(r.returncode, 1); self.assertIn('Audio audit for a template reel', r.stderr)

    def test_h_and_help_print_the_usage_on_stdout_and_exit_0(self):
        for flag in ('-h', '--help'):
            with self.subTest(flag=flag):
                r = run_script(flag)
                self.assertEqual((r.returncode, r.stderr), (0, '')); self.assertIn('Audio audit for a template reel', r.stdout)

    def test_a_folder_without_job_json_is_named(self):
        r = run_script(self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"{os.path.join(self.dir, 'job.json')} not found", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'qc')))

    def test_a_path_without_ffmpeg_stops_in_one_line_before_anything_is_made(self):
        with open(os.path.join(self.dir, 'job.json'), 'w', encoding='utf-8') as f: json.dump({}, f)
        empty = os.path.join(self.dir, 'empty'); os.mkdir(empty)
        r = run_script(self.dir, path=empty)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(), 'ffmpeg is not installed or not on PATH: run tools/doctor.py to see what is missing (nothing was audited)')
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'qc')))


@unittest.skipUnless(shutil.which('ffmpeg'), 'the library check comes after the ffmpeg check, so it needs ffmpeg on the PATH')
class MissingLibrary(unittest.TestCase):
    def test_a_library_that_cannot_be_imported_stops_in_one_line_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            stubs = os.path.join(tmp, 'stubs'); os.mkdir(stubs); reel = os.path.join(tmp, 'reel'); os.mkdir(reel)
            with open(os.path.join(stubs, 'soundfile.py'), 'w', encoding='utf-8') as f: f.write("raise ImportError(\"No module named 'soundfile'\")\n")
            with open(os.path.join(reel, 'job.json'), 'w', encoding='utf-8') as f: json.dump({}, f)
            env = {**os.environ, 'PYTHONPATH': stubs + os.pathsep + os.environ.get('PYTHONPATH', '')}
            r = subprocess.run([sys.executable, SCRIPT, reel], capture_output=True, text=True, env=env)
            made_qc = os.path.exists(os.path.join(reel, 'qc'))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('Traceback', r.stderr)
        self.assertTrue(r.stderr.startswith('audio_audit.py needs numpy, soundfile and pyloudnorm'), r.stderr)
        self.assertIn('pip install -r requirements.txt', r.stderr); self.assertIn('nothing was audited', r.stderr)
        self.assertFalse(made_qc)


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ('numpy', 'soundfile', 'pyloudnorm', 'cv2')), 'needs the audio and video libraries')
class WordRows(unittest.TestCase):
    def test_a_word_without_both_times_stops_before_the_mix_is_rebuilt(self):
        job = {'duration': 3, 'template': 1, 'words': [['hi', 0.2]], 'vo': 'vo.wav', 'music': 'music.wav'}
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, 'job.json'), 'w', encoding='utf-8') as f: json.dump(job, f)
            r = run_script(tmp)
            self.assertFalse(os.path.exists(os.path.join(tmp, 'qc')))
        self.assertEqual(r.returncode, 1)
        self.assertIn('words must be [[word, start, end], ...]', r.stderr)


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ('numpy', 'pyloudnorm')), 'needs NumPy and pyloudnorm')
class LoudnessHelpers(unittest.TestCase):
    """`mom` (momentary loudness every 100 ms) and `integ` (integrated loudness of the windows a mask picks), run on 1 kHz tones.
    A 1 kHz tone of amplitude 0.1 measures -20.04 LUFS as the script feeds it to the meter (the same samples in both channels), and every
    doubling of the amplitude adds 6.02 LU."""
    SR = 48000

    @classmethod
    def setUpClass(cls):
        import numpy as np, pyloudnorm as pyln
        cls.np = np
        with open(SCRIPT, encoding='utf-8') as f: tree = ast.parse(f.read(), SCRIPT)
        keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('mom', 'integ')]
        cls.tc = np.arange(20) * 0.1 + 0.2                  # window centres, as the script works them out
        ns = {'np': np, 'sr': cls.SR, 'tc': cls.tc, 'meter': pyln.Meter(cls.SR, block_size=0.4)}
        exec(compile(ast.Module(keep, []), SCRIPT, 'exec'), ns)
        cls.mom, cls.integ = staticmethod(ns['mom']), staticmethod(ns['integ'])

    def tone(self, amp, secs):
        return amp * self.np.sin(2 * self.np.pi * 1000 * self.np.arange(int(secs * self.SR)) / self.SR)

    def mask(self, first, last):
        m = self.np.zeros(len(self.tc), bool); m[first:last] = True; return m

    def test_mom_gives_one_value_every_100_ms_and_one_for_a_clip_no_longer_than_its_window(self):
        for secs, n in ((2.0, 16), (1.0, 6), (0.5, 1)):
            with self.subTest(secs=secs):
                self.assertEqual(len(self.mom(self.tone(0.1, secs))), n)

    def test_mom_reads_a_steady_tone_as_one_level_and_6_db_more_for_twice_the_amplitude(self):
        quiet, loud = self.mom(self.tone(0.1, 2.0)), self.mom(self.tone(0.2, 2.0))
        self.assertAlmostEqual(float(quiet.mean()), -20.04, delta=0.2); self.assertLess(float(quiet.max() - quiet.min()), 0.05)
        self.assertAlmostEqual(float(loud.mean() - quiet.mean()), 6.02, delta=0.05)

    def test_mom_follows_the_level_through_time(self):
        m = self.mom(self.np.concatenate([self.tone(0.01, 1.0), self.tone(0.1, 1.0)]))     # 20 dB quieter for the first second
        self.assertAlmostEqual(float(m[0]), -40.04, delta=0.3); self.assertAlmostEqual(float(m[-1]), -20.04, delta=0.3)
        self.assertTrue(self.np.all(self.np.diff(m) >= -1e-6), m)

    def test_mom_is_minus_70_for_silence_and_for_anything_quieter(self):
        for name, y in (('digital silence', self.np.zeros(self.SR)), ('a tone near -80 dBFS', self.tone(1e-4, 1.0)), ('a tone under 1e-5', self.tone(5e-6, 1.0))):
            with self.subTest(name):
                self.assertTrue(self.np.all(self.mom(y) == -70.0), self.mom(y))

    def test_integ_measures_the_selected_windows_like_the_meter_would(self):
        self.assertAlmostEqual(self.integ(self.tone(0.1, 3.0), self.mask(2, 8)), -20.04, delta=0.2)

    def test_integ_ignores_what_is_outside_the_selected_windows(self):
        mask, tone = self.mask(2, 8), self.tone(0.1, 3.0)
        inside = self.np.zeros(len(tone), bool)
        for c in self.tc[mask]: inside[int((c - 0.05) * self.SR):int((c + 0.05) * self.SR)] = True
        quiet_outside = self.np.where(inside, tone, 0.0); loud_outside = self.np.where(inside, tone, self.tone(0.5, 3.0))
        self.assertAlmostEqual(self.integ(quiet_outside, mask), self.integ(loud_outside, mask), places=9)
        self.assertAlmostEqual(self.integ(loud_outside, mask), -20.04, delta=0.2)

    def test_integ_is_minus_70_for_under_half_a_second_of_windows_nothing_picked_or_silence(self):
        tone = self.tone(0.1, 3.0)
        self.assertEqual(self.integ(tone, self.mask(2, 6)), -70.0)                  # four windows are 0.4 s
        self.assertEqual(self.integ(tone, self.mask(0, 0)), -70.0)
        self.assertEqual(self.integ(self.np.zeros(3 * self.SR), self.mask(2, 8)), -70.0)       # enough audio, but the meter finds no loudness in it


@unittest.skipUnless(shutil.which('ffmpeg') and all(importlib.util.find_spec(m) for m in ('numpy', 'cv2', 'PIL')),
                     'needs ffmpeg on the PATH (the script checks for it before these messages) and NumPy, OpenCV and Pillow (template_render imports them)')
class PrepJson(unittest.TestCase):
    """A broken prep.json must stop the audit before qc/ is made and the mix rebuilt. soundfile and pyloudnorm are stand-in (empty)
    modules put first on PYTHONPATH: the exit comes before anything uses them, and without the early check the rebuild starts and fails on them."""
    JOB = {'duration': 3, 'template': 1, 'words': [['hi', 0.2, 0.5]], 'vo': 'vo.wav', 'music': 'music.wav'}

    def audit(self, prep_text, job=None):
        with tempfile.TemporaryDirectory() as tmp:
            stubs = os.path.join(tmp, 'stubs'); os.mkdir(stubs); reel = os.path.join(tmp, 'reel'); os.mkdir(reel)
            for m in ('soundfile', 'pyloudnorm'): open(os.path.join(stubs, m + '.py'), 'w').close()
            with open(os.path.join(reel, 'job.json'), 'w', encoding='utf-8') as f: json.dump(job or self.JOB, f)
            with open(os.path.join(reel, 'prep.json'), 'w', encoding='utf-8') as f: f.write(prep_text)
            env = {**os.environ, 'PYTHONPATH': stubs + os.pathsep + os.environ.get('PYTHONPATH', '')}
            r = subprocess.run([sys.executable, SCRIPT, reel], capture_output=True, text=True, env=env)
            return r, os.path.exists(os.path.join(reel, 'qc'))

    def stops(self, prep_text, said, job=None):
        r, made_qc = self.audit(prep_text, job)
        self.assertEqual(r.returncode, 1); self.assertIn(said, r.stderr); self.assertIn('nothing was audited', r.stderr)
        self.assertFalse(made_qc)

    def test_a_prep_json_that_is_not_json_stops_before_the_mix_is_rebuilt(self):
        self.stops('{bad', 'prep.json is not valid JSON')

    def test_a_prep_json_that_is_not_an_object_stops_in_one_line_not_an_attribute_error(self):
        self.stops('[0.5, 1.0]', 'prep.json must be the object tools/prep_reel.py wrote')

    def test_cuts_that_are_not_a_list_of_seconds_stop_in_one_line(self):
        self.stops('{"cuts": 3}', '"cuts" a list of seconds')
        self.stops('{"cuts": ["x"]}', '"cuts" a list of seconds')

    def test_a_duration_that_is_not_a_length_in_seconds_stops_before_the_mix_is_rebuilt(self):
        for dur in ('3', None, -2, 0, True, [], float('nan'), float('inf')):
            with self.subTest(duration=dur):
                self.stops('{}', "duration must be the reel's length in seconds", {**self.JOB, 'duration': dur})

    def test_a_vo_or_music_that_is_not_a_file_name_stops_before_the_mix_is_rebuilt(self):
        self.stops('{}', 'vo must be the file name of the voice', {**self.JOB, 'vo': 5})
        self.stops('{}', 'music must be the file name of the music', {**self.JOB, 'music': None})


if __name__ == '__main__':
    unittest.main()
