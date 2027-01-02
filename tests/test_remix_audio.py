"""Tests for the checks tools/remix_audio.py makes on a reel folder before it mixes anything.

Run from the repo root:
    python3 -m unittest discover -s tests -v

remix_audio.py is a script, so each test runs it as a program on a throw-away reel folder and reads what it printed. Every bad
folder here must stop with one line on stderr (no traceback) and leave reel.mp4 as it was. The mix itself is not tested: it needs
the audio libraries and real voice and music files. The checks run before it, so they need only ffmpeg on the PATH.
"""
import os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SCRIPT = os.path.join(ROOT, 'tools', 'remix_audio.py')


@unittest.skipUnless(shutil.which('ffmpeg'), 'remix_audio.py checks for ffmpeg before it looks at job.json')
class ReelFolderChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.rd = tmp.name
        with open(os.path.join(self.rd, 'reel.mp4'), 'wb') as f: f.write(b'not really a video')

    def job(self, text):
        with open(os.path.join(self.rd, 'job.json'), 'w', encoding='utf-8') as f: f.write(text)

    def run_script(self):
        r = subprocess.run([sys.executable, SCRIPT, self.rd], capture_output=True, text=True, encoding='utf-8')
        self.assertNotIn('Traceback', r.stderr); self.assertEqual(r.returncode, 1, r.stderr)
        with open(os.path.join(self.rd, 'reel.mp4'), 'rb') as f: self.assertEqual(f.read(), b'not really a video')   # never touched
        self.assertEqual(sorted(os.listdir(self.rd)), ['job.json', 'reel.mp4'])                                       # no remix.wav left behind
        return r.stderr.strip()

    def test_invalid_json_is_named(self):
        self.job('{bad')
        self.assertIn('job.json is not valid JSON', self.run_script())

    def test_a_template_that_does_not_exist_lists_the_ones_that_do(self):
        for text in ('{"template": 99}', '{}', '[]'):
            with self.subTest(text=text):
                self.job(text); err = self.run_script()
                self.assertIn('needs a template that is one of 1, 2, 3', err)

    def test_a_job_without_what_the_mix_reads_says_which_keys_are_missing(self):
        for text, said in (('{"template": 1}', 'has no duration, vo, music:'),
                           ('{"template": 1, "duration": 2.5, "music": "m.mp3"}', 'has no vo:'),
                           ('{"template": "2", "vo": "v.wav", "music": "m.mp3"}', 'has no duration:')):
            with self.subTest(text=text):
                self.job(text); err = self.run_script()
                self.assertIn(said, err); self.assertIn('reel.mp4 was not changed', err)

    def test_a_duration_that_is_not_a_length_in_seconds_is_named(self):
        for dur in ('"3"', 'null', '-2', '0', 'true', '[]', 'NaN', 'Infinity'):
            with self.subTest(duration=dur):
                self.job('{"template": 1, "duration": %s, "vo": "v.wav", "music": "m.mp3"}' % dur); err = self.run_script()
                self.assertIn('duration must be the reel\'s length in seconds', err); self.assertIn('reel.mp4 was not changed', err)

    def test_a_vo_or_music_that_is_not_a_file_name_is_named(self):
        for text, said in (('{"template": 1, "duration": 2.5, "vo": 5, "music": "m.mp3"}', 'vo must be the file name of the voice'),
                           ('{"template": 1, "duration": 2.5, "vo": "v.wav", "music": null}', 'music must be the file name of the music')):
            with self.subTest(text=text):
                self.job(text); err = self.run_script()
                self.assertIn(said, err); self.assertIn('reel.mp4 was not changed', err)

    def test_a_soundfile_that_cannot_be_imported_stops_in_one_line_before_anything_is_mixed(self):
        # a stand-in soundfile that raises ImportError goes first on PYTHONPATH, so this holds on a machine that has the library too
        stubs = os.path.join(self.rd, 'stubs'); os.mkdir(stubs)
        with open(os.path.join(stubs, 'soundfile.py'), 'w', encoding='utf-8') as f: f.write("raise ImportError(\"No module named 'soundfile'\")\n")
        self.job('{"template": 1, "duration": 2.5, "vo": "v.wav", "music": "m.mp3"}')
        r = subprocess.run([sys.executable, SCRIPT, self.rd], capture_output=True, text=True, encoding='utf-8',
                           env={**os.environ, 'PYTHONPATH': stubs + os.pathsep + os.environ.get('PYTHONPATH', '')})
        self.assertNotIn('Traceback', r.stderr); self.assertEqual(r.returncode, 1, r.stderr)
        self.assertTrue(r.stderr.startswith("remix_audio.py needs soundfile and pyloudnorm (No module named 'soundfile')"), r.stderr)
        self.assertIn('pip install -r requirements.txt', r.stderr); self.assertIn('reel.mp4 was not changed', r.stderr)
        with open(os.path.join(self.rd, 'reel.mp4'), 'rb') as f: self.assertEqual(f.read(), b'not really a video')
        self.assertEqual(sorted(os.listdir(self.rd)), ['job.json', 'reel.mp4', 'stubs'])   # no remix.wav or scratch file


class HelpFlag(unittest.TestCase):
    """-h and --help print the usage on stdout and exit 0; any other option, or no folder, is still the usage on stderr with exit 1."""

    def run_script(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding='utf-8')

    def test_h_and_help_print_the_usage_on_stdout_and_exit_0(self):
        for flag in ('-h', '--help'):
            with self.subTest(flag=flag):
                r = self.run_script(flag)
                self.assertEqual((r.returncode, r.stderr), (0, '')); self.assertIn('python3 tools/remix_audio.py <reel_dir>', r.stdout)

    def test_another_option_or_no_folder_is_still_the_usage_on_stderr_with_exit_1(self):
        for args in ([], ['--nope']):
            with self.subTest(args=args):
                r = self.run_script(*args)
                self.assertEqual((r.returncode, r.stdout), (1, '')); self.assertIn('python3 tools/remix_audio.py <reel_dir>', r.stderr)


if __name__ == '__main__':
    unittest.main()
