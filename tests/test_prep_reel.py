"""Tests for load_words() in tools/prep_reel.py: the reader of the faster-whisper asr.json, which is the first thing the prep
checks on the transcript (a bad file must stop with one line naming it, not a traceback).

Run from the repo root:
    python3 -m unittest discover -s tests -v

prep_reel.py is a script: importing it parses the command line, looks for the face model and probes the raw video. So
LoadWords takes only load_words out of the file with `ast` and runs that (nothing but the standard library is needed).
MissingTools and Run run the whole script in a subprocess; Run needs ffmpeg, ffprobe, NumPy and OpenCV, makes a 5 s test-pattern
clip with ffmpeg and stands in for the face model, so no real footage or model file is involved.
"""
import ast, importlib.util, json, math, os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load():
    path = os.path.join(ROOT, 'tools', 'prep_reel.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'load_words']
    ns = {'json': json, 'math': math, 'sys': sys, 'annotations': None}
    exec(compile(ast.Module(keep, []), path, 'exec'), ns)
    return ns['load_words']


load_words = _load()


class LoadWords(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.path = os.path.join(tmp.name, 'asr.json')

    def write(self, data, raw=False):
        with open(self.path, 'w', encoding='utf-8') as f: f.write(data if raw else json.dumps(data, ensure_ascii=False))

    def fails(self, said):
        with self.assertRaises(SystemExit) as cm: load_words(self.path)
        self.assertIn(said, str(cm.exception)); self.assertIn(self.path, str(cm.exception))

    def test_the_words_of_every_segment_come_back_in_order_as_text_start_end(self):
        self.write({'segments': [{'words': [{'w': ' Hello', 's': 0.5, 'e': 0.9}, {'w': 'world ', 's': '1.0', 'e': 1.4}]},
                                 {'words': [{'w': 'ಕನ್ನಡ', 's': 2, 'e': 2.5}]}]})
        self.assertEqual(load_words(self.path), [('Hello', 0.5, 0.9), ('world', 1.0, 1.4), ('ಕನ್ನಡ', 2.0, 2.5)])

    def test_blank_words_and_segments_without_words_are_skipped(self):
        self.write({'segments': [{'words': [{'w': '  ', 's': 0, 'e': 0.1}, {'w': 'a', 's': 0.2, 'e': 0.3}]}, {'words': None}, {'text': 'no words key'}]})
        self.assertEqual(load_words(self.path), [('a', 0.2, 0.3)])

    def test_a_missing_file_is_named(self):
        self.fails('cannot read')

    def test_invalid_json_is_named(self):
        self.write('{bad', raw=True); self.fails('is not valid JSON')

    def test_json_without_a_segments_list_shows_the_expected_shape(self):
        for data in ([], {}, {'segments': None}, {'segments': {'words': []}}):
            with self.subTest(data=data): self.write(data); self.fails('has no "segments" list')

    def test_a_word_without_w_s_and_e_says_which_segment_and_which_keys_it_has(self):
        self.write({'segments': [{'words': [{'w': 'a', 's': 0, 'e': 1}]}, {'words': [{'w': 'b', 's': 1}]}]})
        self.fails('segment 1 has a word with keys s, w')
        self.write({'segments': [{'words': ['b']}]}); self.fails('segment 0 has a word with keys str')

    def test_a_word_that_is_not_text_is_named_with_its_segment(self):
        for w in (5, None, ['a'], True):
            with self.subTest(w=w):
                self.write({'segments': [{'words': [{'w': 'a', 's': 0, 'e': 1}]}, {'words': [{'w': w, 's': 1, 'e': 2}]}]})
                self.fails('segment 1 has a word that is not text'); self.fails(repr(w))

    def test_a_start_or_end_that_is_not_a_number_is_named_with_the_word(self):
        for s, e in (('x', 1), (None, 1), (0.1, [1]), (0.1, {}), ('', 1), (float('nan'), 1), (0.1, float('inf')), ('nan', 1), (-float('inf'), 1)):
            with self.subTest(s=s, e=e):
                self.write({'segments': [{'words': [{'w': ' Android ', 's': s, 'e': e}]}]})
                self.fails("segment 0, word 'Android': s and e must be numbers of seconds"); self.fails(f's={s!r}, e={e!r}')

    def test_numbers_written_as_text_are_still_accepted(self):
        self.write({'segments': [{'words': [{'w': 'a', 's': '0.5', 'e': '1'}]}]})
        self.assertEqual(load_words(self.path), [('a', 0.5, 1.0)])

    def test_the_times_of_a_blank_word_are_not_read(self):
        self.write({'segments': [{'words': [{'w': ' ', 's': None, 'e': 'x'}, {'w': 'a', 's': 0.2, 'e': 0.3}]}]})
        self.assertEqual(load_words(self.path), [('a', 0.2, 0.3)])

    def test_a_transcript_with_no_words_says_how_to_get_timestamps(self):
        self.write({'segments': []}); self.fails('has no words')
        self.write({'segments': [{'words': [{'w': ' ', 's': 0, 'e': 1}]}]}); self.fails('word_timestamps=True')


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ('numpy', 'cv2')), 'the script imports NumPy and OpenCV before it checks anything')
class MissingTools(unittest.TestCase):
    """The script itself, run with a PATH that holds no ffprobe or ffmpeg: one line naming the first one missing, before the face
    model is looked for or any file is read (it used to be a FileNotFoundError traceback)."""

    def test_a_path_without_ffprobe_or_ffmpeg_stops_with_one_line_naming_the_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'prep_reel.py'), 'raw.mp4', 'asr.json', os.path.join(tmp, 'out')],
                               capture_output=True, text=True, env={**os.environ, 'PATH': tmp})   # tmp is an empty folder
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(), 'ffprobe is not installed or not on PATH: run tools/doctor.py to see what is missing')


# The script looks for the face model first in models/, then in cv2.data.haarcascades. The launcher points the second at a folder
# with an empty xml and swaps cv2.CascadeClassifier for one that returns the boxes in FAKE_FACES (a JSON list, [] = no face).
LAUNCH = """import json, os, runpy, sys, types, cv2
cv2.data = types.SimpleNamespace(haarcascades=os.environ['FAKE_CASCADE_DIR'])
class Cascade:
    def __init__(self, path): pass
    def detectMultiScale(self, g, scale, neighbours, minSize): return [tuple(b) for b in json.loads(os.environ['FAKE_FACES'])]
cv2.CascadeClassifier = Cascade
sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"""
FACE = [[100, 80, 200, 200]]   # x, y, w, h in the 320 x 240 test clip


def _have(*tools): return all(shutil.which(t) for t in tools) and all(importlib.util.find_spec(m) for m in ('numpy', 'cv2'))


@unittest.skipUnless(_have('ffmpeg', 'ffprobe'), 'the whole run needs ffmpeg, ffprobe, NumPy and OpenCV')
class Run(unittest.TestCase):
    """The whole script on a 5 s test-pattern clip at 25 fps with a tone for sound: islands and cuts from the word times, the files
    it writes, the face measurement and the stops on a bad input."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); cls.raw = os.path.join(cls.tmp.name, 'raw.mp4')
        cls.silent = os.path.join(cls.tmp.name, 'silent.mp4')
        lavfi = ['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=25:duration=5']
        subprocess.run(lavfi + ['-f', 'lavfi', '-i', 'sine=frequency=440:duration=5', '-c:v', 'libx264', '-preset', 'ultrafast',
                                '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', cls.raw], check=True)
        subprocess.run(lavfi + ['-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', cls.silent], check=True)   # no audio stream
        cls.model = os.path.join(cls.tmp.name, 'model'); os.makedirs(cls.model)
        open(os.path.join(cls.model, 'haarcascade_frontalface_default.xml'), 'w', encoding='utf-8').close()

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        self.out = os.path.join(self.dir, 'nested', 'out')   # not made: the script makes it

    def asr(self, *words):
        """asr.json with one segment holding the (word, start, end) triples; returns its path."""
        path = os.path.join(self.dir, 'asr.json')
        with open(path, 'w', encoding='utf-8') as f: json.dump({'segments': [{'words': [{'w': w, 's': s, 'e': e} for w, s, e in words]}]}, f)
        return path

    def prep(self, *words, raw=None, faces=FACE, model=None, extra=()):
        """(exit code, stdout, stderr) of a run on `words`; `faces` is what the stand-in face model finds in every frame."""
        env = dict(os.environ, FAKE_CASCADE_DIR=model or self.model, FAKE_FACES=json.dumps(faces))
        r = subprocess.run([sys.executable, '-c', LAUNCH, os.path.join(ROOT, 'tools', 'prep_reel.py'), raw or self.raw, self.asr(*words), self.out, *extra],
                           capture_output=True, text=True, env=env)
        return r.returncode, r.stdout, r.stderr

    def read(self, name):
        with open(os.path.join(self.out, name), encoding='utf-8') as f: return json.load(f)

    def test_an_out_that_is_a_file_or_sits_under_one_is_one_usage_line_not_a_traceback(self):
        afile = os.path.join(self.dir, 'afile'); open(afile, 'w').close()
        for out in (afile, os.path.join(afile, 'out')):
            with self.subTest(out=os.path.basename(out)):
                self.out = out
                code, _, err = self.prep(('hello', 0.5, 0.9))
                self.assertEqual(code, 2); self.assertNotIn('Traceback', err); self.assertIn('is not a folder I can write into', err)

    def probe(self, name, what='format=duration'):
        r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', what, '-of', 'json', os.path.join(self.out, name)], capture_output=True, text=True, check=True)
        return json.loads(r.stdout)

    def test_word_times_that_do_not_fit_the_clip_stop_with_the_word_named_and_nothing_written(self):
        for words, said in ((self.SPEECH + (('later', 5.0, 5.4),), "word 'later' starts at 5 s, but "), ((('late', 6.0, 6.4),), "word 'late' starts at 6 s, but "),
                            ((('backwards', 2.0, 1.0),), "word 'backwards' ends at 1 s, before it starts at 2 s")):
            with self.subTest(words=words[-1][0]):
                code, out, err = self.prep(*words)   # the first two gave durations of -0.8 s and -0.7 s and exit 0
                self.assertEqual((code, out), (1, '')); self.assertIn(said, err); self.assertNotIn('Traceback', err)
                self.assertFalse(os.path.exists(self.out))
        self.assertIn('is only 5.00 s long: is asr.json from this file?', self.prep(('late', 6.0, 6.4))[2])

    SPEECH = (('one', 0.5, 0.9), ('two', 1.0, 1.4), ('three', 1.5, 2.05))     # pauses of 0.1 s: all one island

    def test_the_four_files_are_written_into_an_out_folder_that_did_not_exist(self):
        code, out, err = self.prep(*self.SPEECH)
        self.assertEqual((code, err), (0, '')); self.assertEqual(sorted(os.listdir(self.out)), ['aroll_tight.mp4', 'prep.json', 'vo.wav', 'words.json'])
        wav = self.probe('vo.wav', 'stream=codec_name,sample_rate,channels')['streams'][0]
        self.assertEqual((wav['sample_rate'], wav['channels']), ('48000', 1))
        clip = self.probe('aroll_tight.mp4', 'stream=codec_type,r_frame_rate:format=duration'); self.assertEqual([s['codec_type'] for s in clip['streams']], ['video'])
        self.assertEqual(clip['streams'][0]['r_frame_rate'], '25/1')

    def test_words_that_follow_each_other_closely_make_one_island_and_no_cuts(self):
        code, out, _ = self.prep(*self.SPEECH); p = self.read('prep.json')
        self.assertEqual(code, 0); self.assertEqual(p['cuts'], []); self.assertEqual(len(p['islands']), 1)
        (x, y), = p['islands']                                  # 0.5 - 0.1 pad = 0.4, less the 0.06 lead-in; 2.05 + 0.1 pad + 0.02 = 2.17, up to the next frame (2.2)
        self.assertAlmostEqual(x, 0.34, places=3); self.assertAlmostEqual(y, 2.2, places=3)
        self.assertEqual((p['raw'], p['fps'], p['src_duration']), (self.raw, 25.0, 5.0)); self.assertAlmostEqual(p['duration'], y - x, places=3)
        words = self.read('words.json'); self.assertEqual([w[0] for w in words], ['one', 'two', 'three'])
        self.assertAlmostEqual(words[0][1], 0.5 - x, delta=0.001); self.assertAlmostEqual(words[2][2], 2.05 - x, delta=0.001)   # reel time = source time - island start
        self.assertAlmostEqual(float(self.probe('aroll_tight.mp4')['format']['duration']), p['duration'], delta=0.1)

    def test_a_long_pause_is_cut_and_the_words_after_it_move_up(self):
        code, out, _ = self.prep(('before', 0.5, 0.9), ('after', 3.0, 3.4)); p = self.read('prep.json')
        self.assertEqual(code, 0); self.assertEqual(len(p['islands']), 2)
        (x0, y0), (x1, y1) = p['islands']; self.assertGreater(x1 - y0, 1.5)                                   # 1.9 s of silence in the source ...
        self.assertEqual(p['cuts'], [round(y0 - x0, 3)])                                                       # ... one cut, where the first island ends in reel time
        words = self.read('words.json'); self.assertAlmostEqual(words[1][1], (y0 - x0) + (3.0 - x1), delta=0.001)
        self.assertLess(p['duration'], 3.0); self.assertAlmostEqual(float(self.probe('aroll_tight.mp4')['format']['duration']), p['duration'], delta=0.15)
        self.assertEqual(json.loads(out.split(' cuts ')[0]).keys(), {'duration', 'dy', 'face_src', 'n_face_frames'}); self.assertTrue(out.endswith(' cuts 1\n'))

    def test_gap_decides_how_long_a_pause_may_be_before_it_is_cut(self):
        words = (('a', 0.5, 0.9), ('b', 1.6, 2.0))               # 0.7 s between the words: 0.5 s of silence left after padding both
        self.assertEqual(len(self.read_after(*words, extra=['--gap', '0.4'])['islands']), 2)
        self.assertEqual(len(self.read_after(*words, extra=['--gap', '0.6'])['islands']), 1)

    def read_after(self, *words, extra=()):
        code, out, err = self.prep(*words, extra=extra); self.assertEqual((code, err), (0, '')); return self.read('prep.json')

    def test_pad_is_the_silence_kept_around_each_word(self):
        narrow = self.read_after(('a', 1.0, 1.4), extra=['--pad', '0.05'])['islands'][0]; wide = self.read_after(('a', 1.0, 1.4), extra=['--pad', '0.3'])['islands'][0]
        self.assertAlmostEqual(narrow[0], 0.86, places=3); self.assertAlmostEqual(wide[0], 0.62, places=3)   # start - pad (0.95, 0.7), down to a frame (0.92, 0.68), less the 0.06 lead-in
        self.assertGreater(wide[1] - wide[0], narrow[1] - narrow[0] + 0.4)

    def test_a_negative_pad_or_gap_is_refused_before_anything_is_made(self):
        for flag in ('--pad', '--gap'):
            with self.subTest(flag=flag):
                code, _, err = self.prep(*self.SPEECH, extra=[flag, '-0.1'])
                self.assertEqual(code, 2); self.assertIn(f'{flag} must be 0 or more seconds (got -0.1)', err); self.assertFalse(os.path.exists(self.out))

    def test_a_word_that_ends_where_it_starts_still_lasts_at_least_0_05_s(self):
        self.assertEqual(self.prep(('blip', 1.0, 1.0))[0], 0); (_, s, e), = self.read('words.json'); self.assertAlmostEqual(e - s, 0.05, places=3)

    def test_an_island_cannot_run_past_the_end_of_the_clip(self):
        self.assertEqual(self.prep(('late', 4.5, 4.95))[0], 0); self.assertLessEqual(self.read('prep.json')['islands'][-1][1], 5.0 + 1e-6)

    def test_the_face_box_is_widened_to_the_cap_and_chin_and_dy_moves_it_down(self):
        code, out, _ = self.prep(*self.SPEECH, faces=FACE); p = self.read('prep.json')
        self.assertEqual(p['face_src'], dict(cap_top=8.0, chin=280.0, x0=80.0, x1=320.0)); self.assertEqual(p['face_src_c'], [200.0, 144.0])
        self.assertEqual((p['dy'], p['n_face_frames']), (497, 9))                  # cap_top 8 -> 505, and the chin stays under 1100
        self.assertIn('"n_face_frames": 9', out)

    def test_dy_is_0_for_a_cap_already_low_enough_and_stops_short_when_the_chin_would_pass_1100(self):
        self.prep(*self.SPEECH, faces=[[100, 600, 200, 200]]); self.assertEqual(self.read('prep.json')['dy'], 0)      # cap_top 528 is already below 505
        self.prep(*self.SPEECH, faces=[[100, 200, 450, 450]]); p = self.read('prep.json')                             # cap_top 38, chin 650
        self.assertEqual(p['dy'], 450)                                                                                # 505 - 38 = 467 would put the chin at 1117

    def test_the_biggest_face_in_a_frame_is_the_one_measured(self):
        self.prep(*self.SPEECH, faces=[[0, 0, 50, 50], [100, 80, 200, 200], [10, 10, 60, 60]]); self.assertEqual(self.read('prep.json')['face_src']['x0'], 80.0)

    def test_no_face_in_any_frame_falls_back_to_the_stored_box(self):
        code, out, _ = self.prep(*self.SPEECH, faces=[]); p = self.read('prep.json')
        self.assertEqual(code, 0); self.assertEqual(p['face_src'], dict(cap_top=465.0, chin=1030.0, x0=350.0, x1=730.0)); self.assertEqual((p['dy'], p['n_face_frames']), (40, 0))

    def test_a_default_box_is_a_warning_on_stderr_and_a_measured_one_is_not(self):
        code, _, err = self.prep(*self.SPEECH, faces=[])
        self.assertEqual(code, 0); self.assertIn('warning: no face found in the 9 frames sampled', err); self.assertIn('not a measurement', err)
        code, _, err = self.prep(*self.SPEECH); self.assertEqual((code, err), (0, ''))

    def test_a_video_without_sound_stops_before_the_out_folder_is_made(self):
        code, _, err = self.prep(*self.SPEECH, raw=self.silent)
        self.assertEqual(code, 1); self.assertEqual(err.strip(), f'{self.silent} has no audio stream'); self.assertFalse(os.path.exists(self.out))

    def test_a_file_that_is_not_a_video_is_named(self):
        junk = os.path.join(self.dir, 'junk.mp4')
        with open(junk, 'wb') as f: f.write(b'not a video')
        code, _, err = self.prep(*self.SPEECH, raw=junk)
        self.assertEqual(code, 1); self.assertTrue(err.startswith(f'cannot read {junk}: ')); self.assertFalse(os.path.exists(self.out))

    def test_a_bad_asr_json_stops_before_the_out_folder_is_made(self):
        bad = os.path.join(self.dir, 'asr.json')
        with open(bad, 'w', encoding='utf-8') as f: f.write('{bad')
        r = subprocess.run([sys.executable, '-c', LAUNCH, os.path.join(ROOT, 'tools', 'prep_reel.py'), self.raw, bad, self.out], capture_output=True, text=True,
                           env=dict(os.environ, FAKE_CASCADE_DIR=self.model, FAKE_FACES='[]'))
        self.assertEqual(r.returncode, 1); self.assertIn(f'{bad} is not valid JSON', r.stderr); self.assertFalse(os.path.exists(self.out))

    @unittest.skipIf(os.path.exists(os.path.join(ROOT, 'models', 'haarcascade_frontalface_default.xml')), 'the repo has the model in models/, which is looked at first')
    def test_a_missing_face_model_says_where_to_get_it_before_any_ffmpeg_pass(self):
        empty = os.path.join(self.dir, 'empty'); os.makedirs(empty)
        code, _, err = self.prep(*self.SPEECH, model=empty)
        self.assertEqual(code, 1); self.assertIn('haarcascade_frontalface_default.xml is not in models/ or in OpenCV', err); self.assertIn('mkdir -p models && curl', err)
        self.assertFalse(os.path.exists(self.out))


if __name__ == '__main__':
    unittest.main()
