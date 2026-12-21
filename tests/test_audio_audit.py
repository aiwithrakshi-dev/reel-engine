"""Tests for the early exits of tools/audio_audit.py: what it says, and that it makes nothing, when it is given no reel folder,
a folder without job.json, or a machine without ffmpeg.

Run from the repo root:
    python3 -m unittest discover -s tests -v

audio_audit.py is a script (importing it would start an audit), so each test runs it as a program with `subprocess`. The exits in
EarlyExits come before the script imports NumPy, soundfile and pyloudnorm and need only the standard library; WordRows needs those
libraries (it is skipped without them). No test rebuilds any audio.
"""
import importlib.util, json, os, subprocess, sys, tempfile, unittest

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
        self.assertIn('Audio audit for a template reel', run_script('--help').stderr)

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


if __name__ == '__main__':
    unittest.main()
