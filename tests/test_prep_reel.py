"""Tests for load_words() in tools/prep_reel.py: the reader of the faster-whisper asr.json, which is the first thing the prep
checks on the transcript (a bad file must stop with one line naming it, not a traceback).

Run from the repo root:
    python3 -m unittest discover -s tests -v

prep_reel.py is a script: importing it parses the command line, looks for the face model and probes the raw video. So the
test takes only load_words out of the file with `ast` and runs that. Nothing but the standard library is needed.
"""
import ast, importlib.util, json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load():
    path = os.path.join(ROOT, 'tools', 'prep_reel.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'load_words']
    ns = {'json': json, 'sys': sys, 'annotations': None}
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
        for s, e in (('x', 1), (None, 1), (0.1, [1]), (0.1, {}), ('', 1)):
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


if __name__ == '__main__':
    unittest.main()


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
