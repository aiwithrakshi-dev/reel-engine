"""Tests for tools/log_delivery.py: the hook_log.md row it writes, and the job.json values it refuses before it writes anything.

Run from the repo root:
    python3 -m unittest discover -s tests -v

log_delivery.py is a script that logs into the repo it sits in (hook_log.md, memory/), so each test copies tools/ and engine/ and
the hook log into a temporary repo-shaped folder and runs the script there as a program. The real logs are never touched. Nothing
but the standard library is needed.
"""
import json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
REFS = os.path.join('skill', 'aiwithrakshith-kinetic-reel-editor', 'references')
LOG_HEAD = ('# Hook log\n\n| Date | Reel | Brand / language | Topic energy | Hook | Notes |\n|---|---|---|---|---|---|\n'
            '| 2026-11-25 | Older reel (/temp-1) | aiwithrakshith.global / English | high | `red_wipe` | music X, ~20 dB under the voice |\n')
JOB = {'title': 'Gemini 4 is here', 'template': 2, 'hook': 'zoom_punch', 'duration': 31.5, 'music': 'Cold_Pursuit.mp3', 'headlines': [{'big': 'GEMINI'}]}


class LogDelivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.repo = tmp.name
        for d in ('tools', 'engine'):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.repo, d), ignore=shutil.ignore_patterns('__pycache__'))
        os.makedirs(os.path.join(self.repo, REFS)); os.makedirs(os.path.join(self.repo, 'memory')); os.makedirs(os.path.join(self.repo, 'reel'))
        self.log = os.path.join(self.repo, REFS, 'hook_log.md')
        with open(self.log, 'w', encoding='utf-8') as f: f.write(LOG_HEAD)

    def run_script(self, job, *args):
        with open(os.path.join(self.repo, 'reel', 'job.json'), 'w', encoding='utf-8') as f: json.dump(job, f, ensure_ascii=False)
        return subprocess.run([sys.executable, os.path.join(self.repo, 'tools', 'log_delivery.py'), os.path.join(self.repo, 'reel'), '--date', '2026-12-18', *args],
                              capture_output=True, text=True, encoding='utf-8')

    def rows(self):
        with open(self.log, encoding='utf-8') as f: return [l for l in f.read().splitlines() if l.startswith('| 2026')]

    def test_a_plain_job_adds_one_row_under_the_table_header_and_logs_the_reel(self):
        r = self.run_script(JOB, '--notes', 'v2'); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.rows()[0], '| 2026-12-18 | Gemini 4 is here (/temp-2) | aiwithrakshith.global / English | high | `zoom_punch` | music Cold_Pursuit, ~20 dB under the voice; v2 |')
        self.assertEqual(len(self.rows()), 2)
        with open(os.path.join(self.repo, 'memory', 'content_log.json'), encoding='utf-8') as f: self.assertEqual(json.load(f)['reels'][0]['hook'], 'zoom_punch')

    def test_logging_the_same_reel_again_replaces_its_row_instead_of_adding_a_second(self):
        self.assertEqual(self.run_script(JOB, '--notes', 'v1').returncode, 0)
        r = self.run_script(dict(JOB, hook='red_wipe'), '--notes', 'v2', '--energy', 'calm'); self.assertEqual(r.returncode, 0, r.stderr)
        rows = self.rows()
        self.assertEqual(len(rows), 2)                                             # the older reel's row and this reel's one row
        self.assertEqual(rows[0], '| 2026-12-18 | Gemini 4 is here (/temp-2) | aiwithrakshith.global / English | calm | `red_wipe` | music Cold_Pursuit, ~20 dB under the voice; v2 |')
        self.assertIn('Older reel', rows[1])

    def test_logging_exactly_the_same_reel_again_changes_nothing(self):
        self.run_script(JOB, '--notes', 'v1')
        with open(self.log, encoding='utf-8') as f: before = f.read()
        self.run_script(JOB, '--notes', 'v1')
        with open(self.log, encoding='utf-8') as f: self.assertEqual(f.read(), before)

    def test_another_reel_on_the_same_day_keeps_its_own_row(self):
        self.run_script(JOB); self.run_script(dict(JOB, title='Gemini 4 is here, part 2', hook='red_wipe'))
        self.assertEqual(len(self.rows()), 3)

    def test_a_title_with_a_pipe_a_backtick_or_a_newline_stays_one_row_with_one_hook(self):
        r = self.run_script(dict(JOB, title='Claude `code` vs Gemini | which wins'), '--notes', 'line one\nline two')
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.rows()[0]
        self.assertEqual(len(self.rows()), 2)                                      # the note's newline did not start a second line
        self.assertEqual(row.count('|'), 7)                                        # the title's pipe did not add a cell
        self.assertEqual(re.findall(r'`(\w+)`', row), ['zoom_punch'])              # what qc_audit.recent_hooks reads: the hook, not a word of the title
        self.assertIn("Claude 'code' vs Gemini / which wins", row); self.assertIn('line one line two', row)

    def test_the_content_log_keeps_the_title_as_it_was_typed(self):
        self.run_script(dict(JOB, title='A | B'))
        with open(os.path.join(self.repo, 'memory', 'content_log.json'), encoding='utf-8') as f: self.assertEqual(json.load(f)['reels'][0]['title'], 'A | B')

    def test_a_hook_that_is_not_a_hook_name_is_refused_and_nothing_is_logged(self):
        for hook in ('zoom punch', 'a|b', '', 7, ['zoom_punch']):
            with self.subTest(hook=hook):
                r = self.run_script(dict(JOB, hook=hook))
                self.assertEqual(r.returncode, 1); self.assertIn('hook must be a hook name', r.stderr); self.assertIn('nothing was logged', r.stderr)
        self.assertEqual(len(self.rows()), 1); self.assertFalse(os.path.exists(os.path.join(self.repo, 'memory', 'content_log.json')))

    def test_a_duration_that_is_not_a_length_in_seconds_is_refused_and_nothing_is_logged(self):
        for duration in ('abc', '31.5', True, 0, -5, None, [31.5], float('nan'), float('inf')):
            with self.subTest(duration=duration):
                r = self.run_script(dict(JOB, duration=duration))
                self.assertEqual(r.returncode, 1); self.assertIn('duration must be the reel', r.stderr); self.assertIn('nothing was logged', r.stderr)
                self.assertNotIn('Traceback', r.stderr)
        self.assertEqual(len(self.rows()), 1); self.assertFalse(os.path.exists(os.path.join(self.repo, 'memory', 'content_log.json')))

    def test_a_whole_number_of_seconds_is_a_good_duration(self):
        self.assertEqual(self.run_script(dict(JOB, duration=30)).returncode, 0)

    def test_a_date_that_is_not_yyyy_mm_dd_is_a_usage_error_and_nothing_is_logged(self):
        for date in ('5 Dec', '2026-13-01', '2026-02-30', '18/12/2026', ''):    # the logs are sorted by this string: "5 Dec" would sit above every real date
            with self.subTest(date=date):
                r = self.run_script(JOB, '--date', date)
                self.assertEqual(r.returncode, 2); self.assertIn(f"--date: {date!r} is not a date in the form YYYY-MM-DD", r.stderr)
                self.assertNotIn('Traceback', r.stderr)
        self.assertEqual(len(self.rows()), 1); self.assertFalse(os.path.exists(os.path.join(self.repo, 'memory', 'content_log.json')))

    def test_a_date_without_leading_zeros_is_written_as_yyyy_mm_dd(self):
        r = self.run_script(JOB, '--date', '2026-1-5'); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('| 2026-01-05 | Gemini 4 is here (/temp-2) |', self.rows()[0])

    def test_a_music_that_is_not_a_file_name_is_a_message_not_a_traceback(self):
        r = self.run_script(dict(JOB, music=['a.mp3']))
        self.assertEqual(r.returncode, 1); self.assertIn('music must be the music file', r.stderr); self.assertNotIn('Traceback', r.stderr)
        self.assertEqual(len(self.rows()), 1)

    def test_a_content_log_that_cannot_be_read_stops_before_hook_log_md_is_changed(self):
        with open(os.path.join(self.repo, 'memory', 'content_log.json'), 'w', encoding='utf-8') as f: f.write('{broken')
        r = self.run_script(JOB)
        self.assertEqual(r.returncode, 1); self.assertIn('cannot be read', r.stderr); self.assertIn('nothing was changed', r.stderr)
        with open(self.log, encoding='utf-8') as f: self.assertEqual(f.read(), LOG_HEAD)

    def test_a_context_md_that_cannot_be_rebuilt_is_said_and_the_reel_stays_logged(self):
        with open(os.path.join(self.repo, 'engine', 'hooks.py'), 'w', encoding='utf-8') as f: f.write("raise ImportError('no cv2 here')\n")
        r = self.run_script(JOB)
        self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(len(self.rows()), 2)
        self.assertIn('memory/CONTEXT.md was NOT rebuilt (ImportError: no cv2 here)', r.stderr)

    def test_a_job_without_music_is_logged(self):
        job = {k: v for k, v in JOB.items() if k != 'music'}
        self.assertEqual(self.run_script(job).returncode, 0)


if __name__ == '__main__':
    unittest.main()
