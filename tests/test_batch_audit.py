"""Tests for tools/batch_audit.py: its pure helpers, ts() (SRT time stamps), norm() (the word tokens the audit compares between the
captions and what Whisper heard) and last_line() (why a sub-tool stopped, in one line), and the checks the script makes on its folder
and job.json before it starts any slow step.

Run from the repo root:
    python3 -m unittest discover -s tests -v

batch_audit.py is a script: importing it would start an audit (it reads a reel folder, loads Whisper and OpenCV). So the helper
tests take only the definitions they need (ts, norm, last_line and the number-word table NUM) out of the file with `ast` and run those;
they need nothing but the standard library. The other classes run the whole script as a program on a made-up reel folder and read what it
says: MissingTools and SceneCheck need only the standard library, while JobFieldShapes and MissingLibrary need ffmpeg and ffprobe on
the PATH and NumPy, OpenCV and Pillow, because the script checks for them before those messages (they are skipped without).
"""
import ast, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
# the script's later checks come after its ffprobe / ffmpeg check and its NumPy, OpenCV and (through the engine) Pillow imports
HAS_TOOLS = bool(shutil.which('ffprobe') and shutil.which('ffmpeg') and all(importlib.util.find_spec(m) for m in ('numpy', 'cv2', 'PIL')))
NEEDS_TOOLS = 'needs ffmpeg and ffprobe on the PATH and NumPy, OpenCV and Pillow: the script checks for them before this message'


def _load():
    path = os.path.join(ROOT, 'tools', 'batch_audit.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in ('ts', 'norm', 'last_line'))
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'NUM' for t in n.targets))]
    ns = {'re': re, 'subprocess': subprocess}
    exec(compile(ast.Module(keep, []), path, 'exec'), ns)
    return ns


NS = _load()
ts, norm, last_line = NS['ts'], NS['norm'], NS['last_line']


class Timestamp(unittest.TestCase):
    def test_zero_and_ordinary_times(self):
        self.assertEqual(ts(0), '00:00:00,000')
        self.assertEqual(ts(1.5), '00:00:01,500')
        self.assertEqual(ts(61.25), '00:01:01,250')
        self.assertEqual(ts(3661.5), '01:01:01,500')

    def test_it_rounds_to_whole_milliseconds(self):
        self.assertEqual(ts(2.0004), '00:00:02,000')
        self.assertEqual(ts(2.0006), '00:00:02,001')

    def test_rounding_up_carries_into_the_seconds_and_minutes_never_a_60(self):
        # formatting the seconds as a float used to print 59.9996 as 00:00:60,000
        self.assertEqual(ts(59.9996), '00:01:00,000')
        self.assertEqual(ts(3599.9996), '01:00:00,000')
        for x in (0.9996, 59.9996, 119.9996, 3599.9996):
            hh, mm, rest = ts(x).split(':'); ss, ms = rest.split(',')
            self.assertLess(int(mm), 60, x); self.assertLess(int(ss), 60, x); self.assertLess(int(ms), 1000, x)

    def test_the_fields_are_zero_padded_and_the_separator_is_a_comma(self):
        self.assertRegex(ts(7.007), r'^\d\d:\d\d:\d\d,\d\d\d$')
        self.assertEqual(ts(7.007), '00:00:07,007')


class Normalise(unittest.TestCase):
    def test_lower_case_words_without_punctuation(self):
        self.assertEqual(norm('Hello, WORLD!'), ['hello', 'world'])
        self.assertEqual(norm(''), [])

    def test_apostrophes_and_decimals_stay_inside_a_word(self):
        self.assertEqual(norm("Don't stop."), ["don't", 'stop'])
        self.assertEqual(norm('v2.5 is out'), ['v2.5', 'is', 'out'])

    def test_a_lone_ellipsis_or_full_stop_is_not_a_word(self):
        self.assertEqual(norm('wait ... what'), ['wait', 'what'])

    def test_a_number_word_at_the_end_of_a_sentence_is_a_digit_like_one_in_the_middle(self):
        self.assertEqual(norm('in five days'), ['in', '5', 'days'])
        self.assertEqual(norm('in five.'), ['in', '5'])
        self.assertEqual(norm('Wait for Ten! Then twenty...'), ['wait', 'for', '10', 'then', '20'])
        self.assertEqual(norm('Version 5.'), ['version', '5'])

    def test_plus_and_percent_are_spelled_out(self):
        self.assertEqual(norm('We got +5 and 50%'), ['we', 'got', 'plus', '5', 'and', '50', 'percent'])

    def test_a_number_followed_by_x_is_split_into_the_number_and_x(self):
        self.assertEqual(norm('3x faster'), ['3', 'x', 'faster'])
        self.assertEqual(norm('12x'), ['12', 'x'])
        self.assertEqual(norm('next'), ['next'])          # only a digit before the x counts
        self.assertEqual(norm('a 2xl size'), ['a', '2xl', 'size'])      # and the x must end the word

    def test_dollar_amounts_are_the_whole_number_then_dollars(self):
        self.assertEqual(norm('Costs $5 now'), ['costs', '5', 'dollars', 'now'])
        # the pattern used to take one digit only: $12 came out as "1 dollars 2"
        self.assertEqual(norm('costs $12 a month'), ['costs', '12', 'dollars', 'a', 'month'])
        self.assertEqual(norm('$50 off'), ['50', 'dollars', 'off'])
        self.assertEqual(norm('$12.50 total'), ['12.50', 'dollars', 'total'])
        self.assertEqual(norm('save $5.'), ['save', '5', 'dollars'])      # the full stop ends the sentence, not the number

    def test_thousands_separators_are_dropped_so_1000_is_one_number(self):
        # "$1,000" used to be "1 dollars 000" and "1,000 dollars" "1 000 dollars": two word errors for one amount
        self.assertEqual(norm('$1,000'), ['1000', 'dollars'])
        self.assertEqual(norm('1,000 dollars'), ['1000', 'dollars'])
        self.assertEqual(norm('$1,000'), norm('1,000 dollars'))
        self.assertEqual(norm('1,000,000 views'), ['1000000', 'views'])
        self.assertEqual(norm('$12,500.50 total'), ['12500.50', 'dollars', 'total'])
        self.assertEqual(norm('1,000'), norm('1000'))            # the captions may write it either way

    def test_commas_that_are_not_thousands_separators_still_split_the_words(self):
        self.assertEqual(norm('items 1,2,3'), ['items', '1', '2', '3'])
        self.assertEqual(norm('1, 000'), ['1', '000'])           # a space after the comma: two numbers
        self.assertEqual(norm('1,0000'), ['1', '0000'])          # four digits after the comma: not a group of three
        self.assertEqual(norm('10 apples, 500 pears'), ['10', 'apples', '500', 'pears'])

    def test_the_captions_and_whisper_wording_of_an_amount_meet_in_the_same_tokens(self):
        self.assertEqual(norm('$12'), norm('12 dollars'))
        self.assertEqual(norm('$12'), norm('twelve dollars'))
        self.assertEqual(norm('$5'), norm('five dollars'))

    def test_hyphens_dashes_and_arrows(self):
        self.assertEqual(norm('a 5-second clip'), ['a', '5', 'second', 'clip'])
        self.assertEqual(norm('a – b → c'), ['a', 'to', 'b', 'c'])

    def test_number_words_zero_to_twenty_become_digits_and_larger_ones_stay_words(self):
        self.assertEqual(norm('zero one ten eleven twenty'), ['0', '1', '10', '11', '20'])
        self.assertEqual(norm('twenty-one'), ['20', '1'])
        self.assertEqual(norm('thirty'), ['thirty'])

    def test_spoken_and_written_numbers_meet(self):
        self.assertEqual(norm('Top 10 tools'), norm('top ten tools'))
        self.assertEqual(norm('5-second'), norm('five second'))


class LastLine(unittest.TestCase):
    def done(self, stdout='', stderr='', code=1): return subprocess.CompletedProcess(['tool'], code, stdout, stderr)

    def test_the_exit_message_of_a_tool_that_stopped_is_its_last_stderr_line(self):
        self.assertEqual(last_line(self.done(stderr='prep.json is not valid JSON (x): nothing was audited\n')), 'prep.json is not valid JSON (x): nothing was audited')

    def test_a_traceback_gives_its_error_line(self):
        tb = 'Traceback (most recent call last):\n  File "a.py", line 3, in <module>\nValueError: bad\n'
        self.assertEqual(last_line(self.done(stderr=tb)), 'ValueError: bad')

    def test_stdout_is_used_when_stderr_is_empty_and_the_exit_code_when_both_are(self):
        self.assertEqual(last_line(self.done(stdout='one\ntwo\n')), 'two')
        self.assertEqual(last_line(self.done(code=3)), 'exit 3')


class MissingTools(unittest.TestCase):
    """The script itself, run on a reel folder with a PATH that holds no ffprobe or ffmpeg: the audit stops before any slow step
    (it used to be a FileNotFoundError traceback after qc_audit.py had run)."""

    def test_a_path_without_ffprobe_or_ffmpeg_stops_the_audit_in_one_line(self):
        job = {'words': [], 'hook': 'zoom_punch', 'scenes': [], 'face': {'x0': 0, 'x1': 1, 'cap_top': 0, 'chin': 1}}
        with tempfile.TemporaryDirectory() as tmp:
            reel = os.path.join(tmp, 'reel'); os.mkdir(reel); empty = os.path.join(tmp, 'empty'); os.mkdir(empty)
            with open(os.path.join(reel, 'job.json'), 'w', encoding='utf-8') as f: json.dump(job, f)
            with open(os.path.join(reel, 'reel.mp4'), 'wb') as f: f.write(b'x')
            r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'batch_audit.py'), reel], capture_output=True, text=True,
                               env={**os.environ, 'PATH': empty})
            self.assertFalse(os.path.exists(os.path.join(reel, 'qc')))   # nothing was made
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(), 'ffprobe is not installed or not on PATH: run tools/doctor.py to see what is missing (nothing was audited)')


@unittest.skipUnless(HAS_TOOLS, NEEDS_TOOLS)
class MissingLibrary(unittest.TestCase):
    """A faster-whisper (or soundfile) that cannot be imported stops the audit before qc_audit.py runs and before qc/ is made: the import
    used to come after the slow qc_audit step and ended in a ModuleNotFoundError traceback. soundfile is an empty stand-in module and
    faster_whisper one that raises ImportError, both first on PYTHONPATH, so the test does not depend on what this machine has installed."""

    def test_a_library_that_cannot_be_imported_stops_the_audit_in_one_line_before_anything_is_made(self):
        job = {'words': [['hello', 0.0, 0.4]], 'hook': 'zoom_punch', 'scenes': [], 'face': {'x0': 0, 'x1': 1, 'cap_top': 0, 'chin': 1}}
        with tempfile.TemporaryDirectory() as tmp:
            stubs = os.path.join(tmp, 'stubs'); os.mkdir(stubs); reel = os.path.join(tmp, 'reel'); os.mkdir(reel)
            open(os.path.join(stubs, 'soundfile.py'), 'w').close()
            with open(os.path.join(stubs, 'faster_whisper.py'), 'w', encoding='utf-8') as f: f.write("raise ImportError(\"No module named 'faster_whisper'\")\n")
            with open(os.path.join(reel, 'job.json'), 'w', encoding='utf-8') as f: json.dump(job, f)
            with open(os.path.join(reel, 'reel.mp4'), 'wb') as f: f.write(b'x')
            r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'batch_audit.py'), reel], capture_output=True, text=True,
                               env={**os.environ, 'PYTHONPATH': stubs + os.pathsep + os.environ.get('PYTHONPATH', '')})
            made = sorted(os.listdir(reel))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('Traceback', r.stderr)
        self.assertTrue(r.stderr.startswith("batch_audit.py's dialogue check needs soundfile and faster-whisper (No module named 'faster_whisper')"), r.stderr)
        self.assertIn('pip install soundfile faster-whisper', r.stderr); self.assertIn('nothing was audited', r.stderr)
        self.assertEqual(made, ['job.json', 'reel.mp4'])   # no qc/, captions.srt or qc_report.md


class SceneCheck(unittest.TestCase):
    """A scene the audit cannot place (no t0 / t1, or an earlier clip with no dur) is refused before any tool is run."""

    def test_a_scene_without_times_stops_the_audit_in_one_line(self):
        for scenes in ([{'t0': 0}], [{'t0': 0, 't1': 2, 'clips': [{}, {'dur': 1}]}], 'intro'):
            job = {'words': [], 'hook': 'zoom_punch', 'scenes': scenes, 'face': {'x0': 0, 'x1': 1, 'cap_top': 0, 'chin': 1}}
            with self.subTest(scenes=scenes), tempfile.TemporaryDirectory() as tmp:
                with open(os.path.join(tmp, 'job.json'), 'w', encoding='utf-8') as f: json.dump(job, f)
                with open(os.path.join(tmp, 'reel.mp4'), 'wb') as f: f.write(b'x')
                r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'batch_audit.py'), tmp], capture_output=True, text=True)
                self.assertEqual(r.returncode, 1)
                self.assertIn('every scene needs t0 and t1', r.stderr)
                self.assertFalse(os.path.exists(os.path.join(tmp, 'qc')))


@unittest.skipUnless(HAS_TOOLS, NEEDS_TOOLS)
class JobFieldShapes(unittest.TestCase):
    """A job.json whose `hook` is not text or whose `words` are not [text, start, end] rows is refused before any tool is run:
    it used to end in a TypeError from subprocess.run (hook) or a ValueError from unpacking (words) once the audit was under way."""
    FACE = {'x0': 0, 'x1': 1, 'cap_top': 0, 'chin': 1}

    def run_job(self, **keys):
        job = {'words': [['hello', 0.0, 0.4]], 'hook': 'zoom_punch', 'scenes': [], 'face': self.FACE, **keys}
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        with open(os.path.join(tmp.name, 'job.json'), 'w', encoding='utf-8') as f: json.dump(job, f)
        with open(os.path.join(tmp.name, 'reel.mp4'), 'wb') as f: f.write(b'x')
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'batch_audit.py'), tmp.name], capture_output=True, text=True)
        return r, tmp.name

    def test_a_hook_that_is_not_text_is_named(self):
        for hook in (None, 5, ['neg_flash'], {'name': 'neg_flash'}):
            with self.subTest(hook=hook):
                r, d = self.run_job(hook=hook)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr.strip(), f'{d}/job.json: "hook" must be the name of the opening hook (text), not {hook!r}: nothing was audited')
                self.assertFalse(os.path.exists(os.path.join(d, 'qc')))

    def test_words_that_are_not_text_start_end_rows_are_refused(self):
        for words in ([5], [['a', 1]], ['ab'], {'a': 1}, [['a', 0.0, 'x']], [[1, 0.0, 0.4]], [['a', True, 0.4]], [['a', 0.0, 0.4, 'extra']], 7):
            with self.subTest(words=words):
                r, d = self.run_job(words=words)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr.strip(), f'{d}/job.json: "words" must be a list of [text, start, end] rows (or the path of a JSON file holding one): nothing was audited')
                self.assertFalse(os.path.exists(os.path.join(d, 'qc')))

    def test_a_words_file_with_the_wrong_rows_is_refused_the_same_way(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        with open(os.path.join(tmp.name, 'words.json'), 'w', encoding='utf-8') as f: json.dump([['a', 1]], f)
        with open(os.path.join(tmp.name, 'job.json'), 'w', encoding='utf-8') as f:
            json.dump({'words': 'words.json', 'hook': 'zoom_punch', 'scenes': [], 'face': self.FACE}, f)
        with open(os.path.join(tmp.name, 'reel.mp4'), 'wb') as f: f.write(b'x')
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'batch_audit.py'), tmp.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1); self.assertIn('"words" must be a list of [text, start, end] rows', r.stderr)

    GLOSSARY_SAID = '"glossary" must be one object of verified spellings'

    def test_a_glossary_that_is_not_an_object_of_text_spellings_is_refused(self):
        for glossary in ([1, 2], 5, True, {'Juni': 5}, {'Juni': None}, {'Juni': ['Junie']}):
            with self.subTest(glossary=glossary):
                r, d = self.run_job(glossary=glossary)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr.strip(), f'{d}/job.json: {self.GLOSSARY_SAID}, like {{"Juni": "Junie"}} (or the path of a JSON file holding one): nothing was audited')
                self.assertFalse(os.path.exists(os.path.join(d, 'qc')))

    def test_a_glossary_file_that_is_missing_or_not_json_or_the_wrong_shape_is_named_in_one_line(self):
        for text, said in ((None, 'the glossary file g.json cannot be read'), ('{oops', 'the glossary file g.json cannot be read'), ('["Juni"]', self.GLOSSARY_SAID)):
            with self.subTest(text=text):
                tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
                if text is not None:
                    with open(os.path.join(tmp.name, 'g.json'), 'w', encoding='utf-8') as f: f.write(text)
                with open(os.path.join(tmp.name, 'job.json'), 'w', encoding='utf-8') as f:
                    json.dump({'words': [['hello', 0.0, 0.4]], 'hook': 'zoom_punch', 'scenes': [], 'face': self.FACE, 'glossary': 'g.json'}, f)
                with open(os.path.join(tmp.name, 'reel.mp4'), 'wb') as f: f.write(b'x')
                r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'batch_audit.py'), tmp.name], capture_output=True, text=True)
                self.assertEqual(r.returncode, 1); self.assertIn(said, r.stderr); self.assertNotIn('Traceback', r.stderr)
                self.assertFalse(os.path.exists(os.path.join(tmp.name, 'qc')))

    def test_a_good_glossary_object_gets_past_the_check(self):
        r, _ = self.run_job(glossary={'Juni': 'Junie'})
        self.assertNotIn(self.GLOSSARY_SAID, r.stderr); self.assertNotIn('Traceback', r.stderr)

    def test_good_words_and_hook_get_past_these_checks(self):
        r, _ = self.run_job()      # the stand-in reel.mp4 is not a video, so the audit goes on to fail later, in a tool, not in these checks
        self.assertNotIn('must be the name of the opening hook', r.stderr); self.assertNotIn('"words" must be a list', r.stderr)


class HelpFlag(unittest.TestCase):
    """-h and --help print the usage on stdout and exit 0; any other option, or no folder, is still the usage on stderr with exit 1."""

    def run_script(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'batch_audit.py'), *args], capture_output=True, text=True, encoding='utf-8')

    def test_h_and_help_print_the_usage_on_stdout_and_exit_0(self):
        for flag in ('-h', '--help'):
            with self.subTest(flag=flag):
                r = self.run_script(flag)
                self.assertEqual((r.returncode, r.stderr), (0, '')); self.assertIn('python3 tools/batch_audit.py <reel_dir>', r.stdout)

    def test_another_option_or_no_folder_is_still_the_usage_on_stderr_with_exit_1(self):
        for args in ([], ['--nope']):
            with self.subTest(args=args):
                r = self.run_script(*args)
                self.assertEqual((r.returncode, r.stdout), (1, '')); self.assertIn('python3 tools/batch_audit.py <reel_dir>', r.stderr)


if __name__ == '__main__':
    unittest.main()
