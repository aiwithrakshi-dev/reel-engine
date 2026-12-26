"""Tests for tools/memory.py: `suggest` (the next template and the free hooks that memory/CONTEXT.md and
`python3 tools/memory.py suggest` hand to every agent before an edit), that a content log it cannot read is never
logged over, `log_reel` (what is kept, replaced, sorted and written) and `recent_hooks`.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They read a content log written to a temporary folder, never memory/content_log.json, so the results do not depend on
which reels have been delivered and nothing under memory/ is read or written. They need what memory.suggest imports
(engine/hooks.py and engine/templates.py: NumPy and OpenCV).
"""
import json, os, shutil, subprocess, sys, tempfile, unittest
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


    def test_json_of_the_wrong_shape_is_named_not_a_traceback(self):
        for text in ('[]', '{}', '{"reels": {}}', '{"reels": ["a reel"]}'):
            with self.subTest(text=text):
                with open(memory.LOG, 'w', encoding='utf-8') as f: f.write(text)
                with self.assertRaises(SystemExit) as cm: memory.suggest('high')
                self.assertIn('must hold {"reels": [...]}', str(cm.exception))


class LogReel(unittest.TestCase):
    """log_reel / save / recent_hooks on a log in a temporary memory folder that does not exist yet."""
    KEPT = ('date', 'title', 'brand', 'lang', 'template', 'hook', 'duration', 'drive', 'qc', 'notes', 'headlines')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp = tmp.name
        self.mem = os.path.join(self.tmp, 'memory')
        for name, value in (('MEM', self.mem), ('LOG', os.path.join(self.mem, 'content_log.json'))):
            patch = mock.patch.object(memory, name, value); patch.start(); self.addCleanup(patch.stop)

    def reels(self):
        with open(memory.LOG, encoding='utf-8') as f: return json.load(f)['reels']

    def test_the_first_reel_creates_the_memory_folder_and_the_log(self):
        memory.log_reel({'date': '2026-12-01', 'title': 'First', 'hook': 'neg_flash'})
        self.assertEqual([(r['date'], r['title'], r['hook']) for r in self.reels()], [('2026-12-01', 'First', 'neg_flash')])

    def test_only_the_fields_the_log_keeps_are_stored_and_missing_ones_are_null(self):
        memory.log_reel({'date': '2026-12-01', 'title': 'First', 'secret': 'x', 'path': '/tmp/pkg'})
        (r,) = self.reels()
        self.assertEqual(tuple(r), self.KEPT)
        self.assertEqual([k for k, v in r.items() if v is not None], ['date', 'title'])

    def test_a_reel_with_the_same_date_and_title_is_replaced_not_duplicated(self):
        memory.log_reel({'date': '2026-12-01', 'title': 'First', 'hook': 'neg_flash'})
        memory.log_reel({'date': '2026-12-01', 'title': 'Other', 'hook': 'red_wipe'})
        memory.log_reel({'date': '2026-12-01', 'title': 'First', 'hook': 'zoom_punch'})
        self.assertEqual(sorted((r['title'], r['hook']) for r in self.reels()), [('First', 'zoom_punch'), ('Other', 'red_wipe')])

    def test_the_log_is_newest_first_by_date_whatever_the_order_of_logging_and_undated_reels_go_last(self):
        for date in ('2026-12-05', '2026-11-20', None, '2026-12-09', '2026-12-01'):
            memory.log_reel({'date': date, 'title': f'Reel {date}'})
        self.assertEqual([r['date'] for r in self.reels()], ['2026-12-09', '2026-12-05', '2026-12-01', '2026-11-20', None])

    def test_the_manifest_can_be_the_path_of_a_json_file_and_kannada_is_kept_as_it_is(self):
        path = os.path.join(self.tmp, 'manifest.json')
        with open(path, 'w', encoding='utf-8') as f: json.dump({'date': '2026-12-01', 'title': 'ಕನ್ನಡ ರೀಲ್', 'hook': 'neg_flash'}, f, ensure_ascii=False)
        memory.log_reel(path)
        with open(memory.LOG, 'rb') as f: raw = f.read().decode('utf-8')
        self.assertIn('ಕನ್ನಡ ರೀಲ್', raw); self.assertNotIn('\\u', raw)

    def test_a_manifest_that_is_not_there_is_an_error_and_the_log_is_untouched(self):
        memory.log_reel({'date': '2026-12-01', 'title': 'First'})
        with open(memory.LOG, 'rb') as f: before = f.read()
        with self.assertRaises(FileNotFoundError): memory.log_reel(os.path.join(self.tmp, 'nope.json'))
        with open(memory.LOG, 'rb') as f: self.assertEqual(f.read(), before)

    def test_recent_hooks_are_the_newest_first_and_skip_reels_with_no_hook(self):
        for date, hook in (('2026-12-01', 'a'), ('2026-12-02', None), ('2026-12-03', 'c'), ('2026-12-04', 'd'), ('2026-12-05', 'e')):
            memory.log_reel({'date': date, 'title': date, 'hook': hook})
        self.assertEqual(memory.recent_hooks(3), ['e', 'd', 'c'])
        self.assertEqual(memory.recent_hooks(4), ['e', 'd', 'c'])          # the 4th newest has no hook: three, not four
        self.assertEqual(memory.recent_hooks(99), ['e', 'd', 'c', 'a'])
        self.assertEqual(len(memory.recent_hooks()), 4)                    # 5 is the default number of reels looked at


class WriteContext(unittest.TestCase):
    """write_context: memory/CONTEXT.md, the digest every agent reads first, rebuilt from the log, drive_index.json and lessons.md.
    The memory folder is a temporary one, so memory/ in the repo is never read or written."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.mem = os.path.join(tmp.name, 'memory'); os.makedirs(self.mem)
        for name, value in (('MEM', self.mem), ('LOG', os.path.join(self.mem, 'content_log.json')),
                            ('LESSONS', os.path.join(self.mem, 'lessons.md')), ('CTX', os.path.join(self.mem, 'CONTEXT.md'))):
            patch = mock.patch.object(memory, name, value); patch.start(); self.addCleanup(patch.stop)

    def put(self, name, text):
        with open(os.path.join(self.mem, name), 'w', encoding='utf-8') as f:
            f.write(text)

    def log(self, reels):
        self.put('content_log.json', json.dumps({'reels': reels}, ensure_ascii=False))

    def context(self):
        path = memory.write_context()
        self.assertEqual(path, memory.CTX)
        with open(path, 'rb') as f:
            return f.read().decode('utf-8')

    def reel(self, n, **kw):
        return dict({'date': f'2026-11-{30 - n:02d}', 'title': f'Reel {n}', 'hook': 'neg_flash', 'template': 1}, **kw)

    def test_every_template_has_a_row_and_the_file_ends_with_a_newline(self):
        text = self.context()
        self.assertTrue(text.startswith('# Reel engine memory'))
        self.assertTrue(text.endswith('\n'))
        for n, t in TEMPLATES.items():
            self.assertIn(f"| /temp-{n} | {t['name']} |", text)

    def test_only_the_fifteen_newest_reels_are_listed_newest_first(self):
        self.log([self.reel(n) for n in range(20)])
        text = self.context()
        self.assertIn('| 2026-11-30 | Reel 0 |', text)
        self.assertIn('| 2026-11-16 | Reel 14 |', text)
        self.assertNotIn('Reel 15', text)
        self.assertLess(text.index('Reel 0 '), text.index('Reel 14 '))

    def test_a_kannada_title_and_a_drive_link_are_written_as_utf_8(self):
        title = '\u0cb9\u0cc7\u0c97\u0cc6 \u2014 \u2705'
        self.log([self.reel(0, title=title, drive={'folder': 'https://drive.example/folder1'})])
        text = self.context()
        self.assertIn(f'| {title} |', text)
        self.assertIn('| https://drive.example/folder1 |', text)

    def test_a_pipe_or_a_line_break_in_a_title_cannot_split_or_end_its_table_row(self):
        self.log([self.reel(0, title='GPT | Claude\nvs  Gemini', brand='A|B', drive={'folder': 'https://drive.example/f|1'}), self.reel(1, title='Plain title')])
        rows = [l for l in self.context().splitlines() if l.startswith('| 2026-11-')]
        self.assertEqual(rows[0], '| 2026-11-30 | GPT \\| Claude vs Gemini | A\\|B | 1 | `neg_flash` | https://drive.example/f\\|1 |')
        self.assertEqual(rows[1], '| 2026-11-29 | Plain title |  | 1 | `neg_flash` |  |')   # an ordinary reel is written exactly as before
        self.assertEqual(len(rows), 2)

    def test_a_reel_logged_with_no_hook_has_an_empty_hook_cell_not_the_word_none(self):
        self.log([self.reel(0, hook=None), self.reel(1, hook=''), self.reel(2)])
        rows = [l for l in self.context().splitlines() if l.startswith('| 2026-11-')]
        self.assertEqual(rows[0], '| 2026-11-30 | Reel 0 |  | 1 |  |  |')
        self.assertEqual(rows[1], '| 2026-11-29 | Reel 1 |  | 1 |  |  |')
        self.assertIn('`neg_flash`', rows[2])

    def test_the_hooks_of_the_last_five_reels_are_listed_as_blocked(self):
        self.log([self.reel(n, hook=h) for n, h in enumerate(['a_hook', 'b_hook', 'c_hook', 'd_hook', 'e_hook', 'f_hook'])])
        line = next(l for l in self.context().splitlines() if l.startswith('- Blocked hooks'))
        for h in ('a_hook', 'e_hook'):
            self.assertIn(f'`{h}`', line)
        self.assertNotIn('f_hook', line)

    def test_an_empty_log_says_nothing_is_blocked(self):
        self.assertIn('- Blocked hooks (last 5): none', self.context())

    def test_the_drive_section_comes_from_drive_index_json(self):
        self.put('drive_index.json', json.dumps({'social_media_root': {'url': 'https://drive.example/root', 'id': 'R1'},
                                                 'months': {'2026-11 November': 'M1'}, 'days': {'Day 30': 'D1'}}))
        text = self.context()
        self.assertIn('## Google Drive', text)
        self.assertIn('https://drive.example/root (id `R1`)', text)
        self.assertIn('2026-11 November `M1`', text)
        self.assertIn('Day 30 `D1`', text)
        self.assertIn('not built yet', text)

    def test_a_missing_or_unreadable_drive_index_leaves_the_section_out(self):
        self.assertNotIn('## Google Drive', self.context())
        self.put('drive_index.json', '{not json')
        self.assertNotIn('## Google Drive', self.context())

    def test_lessons_are_copied_in_or_none_yet_is_said(self):
        self.assertTrue(self.context().rstrip().endswith('- (none yet)'))
        self.put('lessons.md', '\n- 2026-11-20: keep the room background\n- second lesson\n\n')
        text = self.context()
        self.assertTrue(text.endswith('keep applying)\n- 2026-11-20: keep the room background\n- second lesson\n'))   # blank lines around the lessons are dropped
        self.assertNotIn('(none yet)', text)

    def test_the_memory_folder_is_created_when_it_does_not_exist(self):
        fresh = os.path.join(os.path.dirname(self.mem), 'new_memory')
        with mock.patch.object(memory, 'MEM', fresh), mock.patch.object(memory, 'CTX', os.path.join(fresh, 'CONTEXT.md')):
            self.assertEqual(memory.write_context(), os.path.join(fresh, 'CONTEXT.md'))
        self.assertTrue(os.path.isfile(os.path.join(fresh, 'CONTEXT.md')))


class LogCommand(unittest.TestCase):
    """`memory.py log <manifest>` run as a script on a manifest it cannot use: one line from argparse, no traceback, and it stops
    before anything under memory/ is read or written (so the real log is never touched)."""

    def run_log(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'manifest.json')
            if text is not None:
                with open(path, 'w', encoding='utf-8') as f: f.write(text)
            r = subprocess.run([sys.executable, memory.__file__, 'log', path], capture_output=True, text=True, encoding='utf-8')
        return path, r

    def test_a_manifest_that_is_missing_not_json_or_not_an_object_is_named(self):
        for what, text, said in (('missing', None, 'cannot read it'), ('not json', '{bad', 'is not valid JSON'), ('a list', '[]', 'must hold one JSON object')):
            with self.subTest(what):
                path, r = self.run_log(text)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(f'error: {path}', r.stderr); self.assertIn(said, r.stderr)
                self.assertNotIn('Traceback', r.stderr)

    def test_a_json_object_that_is_not_a_manifest_is_refused_not_logged_as_an_empty_reel(self):
        # an asr.json or a job.json has no date / title; log_reel used to store it as a reel with both null, and rewrite CONTEXT.md
        for what, text, said in (('an asr.json', '{"segments": []}', 'has no date, title'), ('only a title', '{"title": "T"}', 'has no date'),
                                 ('only a date', '{"date": "2026-12-01"}', 'has no title'), ('a blank title', '{"date": "2026-12-01", "title": "  "}', 'has no title'),
                                 ('a date that is a number', '{"date": 20261201, "title": "T"}', 'has no date')):
            with self.subTest(what):
                path, r = self.run_log(text)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(f'error: {path} {said}', r.stderr); self.assertIn('not the manifest.json', r.stderr)
                self.assertNotIn('Traceback', r.stderr)


class CommandNeedsItsArgument(unittest.TestCase):
    """`memory.py log` with no manifest and `memory.py lesson` with no text (or only blanks) are refused by argparse with an example of the
    right command, before anything under memory/ is read or written. Each run exits 2 with one error line and no traceback. The script is
    run from a copy in a temporary folder (it keeps memory/ next to its own tools/ folder), so a regression here could not touch the real memory/."""

    def run_cmd(self, *args):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, 'tools')); script = os.path.join(tmp.name, 'tools', 'memory.py'); shutil.copy(memory.__file__, script)
        r = subprocess.run([sys.executable, script, *args], capture_output=True, text=True, encoding='utf-8')
        self.assertFalse(os.path.exists(os.path.join(tmp.name, 'memory')), 'nothing may be written under memory/')
        return r

    def test_log_without_a_manifest_says_which_file_it_wants(self):
        r = self.run_cmd('log')
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('error: log needs the package manifest', r.stderr); self.assertIn('tools/memory.py log pkg/manifest.json', r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    def test_lesson_without_text_or_with_only_blanks_says_what_it_wants(self):
        for what, args in (('none', ('lesson',)), ('empty', ('lesson', '')), ('blanks', ('lesson', '  \t '))):
            with self.subTest(what):
                r = self.run_cmd(*args)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn('error: lesson needs the lesson text', r.stderr); self.assertIn('tools/memory.py lesson "text"', r.stderr)
                self.assertNotIn('Traceback', r.stderr)


class LessonCommand(unittest.TestCase):
    """`memory.py lesson "text"` run from a copy in a temporary folder (with an empty memory/ and the repo's engine/ linked in), so the real
    memory/ is never written."""

    def lesson(self, text):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, 'tools')); os.makedirs(os.path.join(tmp.name, 'memory')); os.symlink(os.path.join(ROOT, 'engine'), os.path.join(tmp.name, 'engine'))
        script = os.path.join(tmp.name, 'tools', 'memory.py'); shutil.copy(memory.__file__, script)
        r = subprocess.run([sys.executable, script, 'lesson', text], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(tmp.name, 'memory', 'lessons.md'), encoding='utf-8') as f: return f.read()

    def test_a_lesson_is_one_dated_bullet_line(self):
        lines = self.lesson('keep the hook short').splitlines()
        self.assertEqual(len(lines), 1); self.assertRegex(lines[0], r'^- \d{4}-\d{2}-\d{2}: keep the hook short$')

    def test_line_breaks_in_the_text_do_not_leave_lines_outside_the_list(self):
        lines = self.lesson('first point\nsecond point\r\n\n  third  ').splitlines()
        self.assertEqual(len(lines), 1); self.assertTrue(lines[0].endswith(': first point second point third'), lines[0])


if __name__ == '__main__':
    unittest.main()
