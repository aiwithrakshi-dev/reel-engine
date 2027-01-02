"""Tests for the pure QC helpers that decide PASS / FIX on a delivery: tools/qc_audit.py (headline holds from the
typing logs, SRT line lengths, the recent hooks from hook_log.md, how ffprobe / ffmpeg output is read, and the input-file checks main makes before any slow step) and tools/reel_outputs.py (the Instagram caption checks on post.json, what post.json
must hold before a package is built, and the file name of the DM document).

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only the standard library and Pillow (imported by reel_outputs.py): no fonts, media, ffmpeg or Node (the ffmpeg and
ffprobe answers are fakes), and nothing is rendered or written outside a temporary folder.
"""
import contextlib, copy, io, json, os, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import qc_audit
from qc_audit import tlog_holds, srt_check
from reel_outputs import caption_checks, dm_doc_name, post_problems, POST_KEYS

POSTS = [os.path.join(ROOT, 'examples', d, 'post.json') for d in ('day24_gemini4', 'day7_kling4_temp2')]


class TempFiles(unittest.TestCase):
    def write(self, text, suffix):
        fd, path = tempfile.mkstemp(suffix=suffix)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        self.addCleanup(os.remove, path)
        return path

    def tlog(self, entries):
        return self.write(json.dumps(entries), '.tlog.json')


class TlogProblem(TempFiles):
    """tlog_problem(): why a file given as --tlog cannot be one, or None when tlog_holds can read it."""

    def test_a_tlog_the_render_script_wrote_has_no_problem(self):
        self.assertIsNone(qc_audit.tlog_problem(self.tlog({'h1': {'text': 'A', 'start': 0, 'full': 5, 'last': 9}})))   # 'gone' is optional

    def test_each_kind_of_wrong_file_gets_its_own_reason(self):
        for text, said in (('{bad', 'not valid JSON in UTF-8'), ('{"h1": 5}', 'not an object of headline entries'),
                           ('{"h1": {"text": "A", "start": 0, "last": 9}}', "an entry has no 'full'"),
                           ('{"h1": {"text": "A", "start": 0, "full": "x", "last": 9}}', 'not an object of headline entries')):
            with self.subTest(text=text):
                self.assertIn(said, qc_audit.tlog_problem(self.write(text, '.tlog.json')))

    def test_a_file_that_is_not_utf8_is_a_reason_not_a_crash(self):
        fd, path = tempfile.mkstemp(suffix='.tlog.json'); self.addCleanup(os.remove, path)
        with os.fdopen(fd, 'wb') as f: f.write(b'\xff\xfe{}')
        self.assertIn('not valid JSON in UTF-8', qc_audit.tlog_problem(path))

    def test_a_nan_or_infinite_frame_number_is_a_reason_not_a_pass(self):
        # json.load reads NaN and Infinity: the hold became nan or inf, and neither is < 0.25, so the headline was never flagged
        for field, value in (('last', 'NaN'), ('full', 'NaN'), ('last', 'Infinity'), ('last', '-Infinity'), ('gone', 'NaN'), ('gone', 'Infinity')):
            entry = {'text': 'ANDROID', 'start': 0, 'full': 10, 'last': 40, 'gone': None if field == 'last' else 30, field: '@'}   # 'last' only sets the hold when there is no 'gone'
            text = json.dumps({'h1': entry}).replace('"@"', value)
            with self.subTest(field=field, value=value):
                why = qc_audit.tlog_problem(self.write(text, '.tlog.json'))
                self.assertIn("the frame numbers of the headline 'ANDROID' are not finite", why)


class TlogHolds(TempFiles):
    """A tlog entry is {text, start, full, last, gone} in 30-fps frames (render_day4_60.py's word_on)."""

    def test_hold_runs_from_fully_typed_to_the_dissolve(self):
        path = self.tlog({'h1': {'text': 'ANDROID', 'start': 0, 'full': 10, 'last': 40, 'gone': 30}})
        self.assertEqual(tlog_holds([path]), [('ANDROID', round(20 / 30, 2))])

    def test_without_a_dissolve_the_hold_runs_to_the_last_frame_drawn(self):
        path = self.tlog({'h1': {'text': 'STUDIO', 'start': 0, 'full': 10, 'last': 40, 'gone': None}})
        self.assertEqual(tlog_holds([path]), [('STUDIO', round(31 / 30, 2))])

    def test_a_headline_split_over_two_render_parts_uses_its_last_frame_in_either(self):
        part1 = self.tlog({'h1': {'text': 'CODEX', 'start': 100, 'full': 110, 'last': 119, 'gone': None}})
        part2 = self.tlog({'h1': {'text': 'CODEX', 'start': 100, 'full': 110, 'last': 160, 'gone': None}})
        self.assertEqual(tlog_holds([part1, part2]), [('CODEX', round(51 / 30, 2))])
        self.assertEqual(tlog_holds([part2, part1]), [('CODEX', round(51 / 30, 2))])

    def test_rows_come_in_screen_order(self):
        path = self.tlog({'b': {'text': 'SECOND', 'start': 90, 'full': 95, 'last': 120, 'gone': None},
                          'a': {'text': 'FIRST', 'start': 0, 'full': 5, 'last': 60, 'gone': None}})
        self.assertEqual([t for t, _ in tlog_holds([path])], ['FIRST', 'SECOND'])

    def test_a_short_hold_is_reported_under_the_quarter_second_rule(self):
        path = self.tlog({'h1': {'text': 'TOO FAST', 'start': 0, 'full': 10, 'last': 15, 'gone': None}})
        (_, hold), = tlog_holds([path])
        self.assertEqual(hold, 0.2)
        self.assertLess(hold, 0.25)                       # qc_audit marks this headline FIX


class SrtCheck(TempFiles):
    def test_counts_cues_and_lines_over_30_characters(self):
        path = self.write('1\n00:00:00,000 --> 00:00:01,000\nShort line\n\n'
                          '2\n00:00:01,000 --> 00:00:02,000\nThis caption line is far too long to read\n\n', '.srt')
        self.assertEqual(srt_check(path), (2, 1))

    def test_exactly_30_characters_is_allowed(self):
        path = self.write('1\n00:00:00,000 --> 00:00:01,000\n' + 'x' * 30 + '\n', '.srt')
        self.assertEqual(srt_check(path), (1, 0))

    def test_a_blank_separator_line_that_holds_spaces_still_separates_the_cues(self):
        path = self.write('1\n00:00:00,000 --> 00:00:01,000\nShort line\n \t\n'
                          '2\n00:00:01,000 --> 00:00:02,000\nThis caption line is far too long to read\n\n\n', '.srt')
        self.assertEqual(srt_check(path), (2, 1))      # was (1, 0): the two cues were one block and the long line was not counted

    def test_a_block_without_a_time_line_in_second_place_is_not_a_cue(self):
        good = '1\n00:00:00,000 --> 00:00:01,000\nShort line\n\n'
        self.assertEqual(srt_check(self.write(good + 'Edited by someone\nin a hurry\nand left a note\n', '.srt')), (1, 0))
        self.assertEqual(srt_check(self.write(good + '00:00:01,000 --> 00:00:02,000\nno index\nsecond line\n', '.srt')), (1, 0))

    def test_a_file_with_no_cue_counts_none(self):
        self.assertEqual(srt_check(self.write('', '.srt')), (0, 0))
        self.assertEqual(srt_check(self.write('just a sentence\n', '.srt')), (0, 0))


class RecentHooks(TempFiles):
    """recent_hooks(n): the hook of each table row of hook_log.md, newest row first, so qc_audit can tell a repeated hook."""
    LOG = ("# Hook log\n\nSome words with a `backtick` that are not in the table.\n\n"
           "| Date | Title | Brand | Energy | Hook | Notes |\n|---|---|---|---|---|---|\n"
           "| 2026-12-05 | Newest (/temp-1) | brand | high | `neg_flash` | music `low` |\n"
           "| 2026-12-04 | Middle | brand | calm | `red_wipe` | |\n"
           "| 2026-12-03 | Oldest | brand | high | `zoom_punch` | |\n")

    def hooks(self, text, n=5):
        with mock.patch.object(qc_audit, 'HOOK_LOG', self.write(text, '.md')):
            return qc_audit.recent_hooks(n)

    def test_the_hooks_come_back_newest_row_first_and_only_from_table_rows(self):
        self.assertEqual(self.hooks(self.LOG), ['neg_flash', 'red_wipe', 'zoom_punch'])

    def test_only_the_first_backticked_name_of_a_row_counts(self):
        self.assertEqual(self.hooks(self.LOG, 1), ['neg_flash'])           # the row also has `low` in its notes

    def test_n_limits_how_many_rows_are_looked_at(self):
        self.assertEqual(self.hooks(self.LOG, 2), ['neg_flash', 'red_wipe']); self.assertEqual(self.hooks(self.LOG, 0), [])

    def test_a_row_with_backticks_but_no_plain_name_is_skipped_not_an_error(self):
        text = self.LOG.replace('| `neg_flash` | music `low` |', '| n/a, see `/temp-1` | |')
        self.assertEqual(self.hooks(text), ['red_wipe', 'zoom_punch'])

    def test_no_log_file_means_no_hooks(self):
        with mock.patch.object(qc_audit, 'HOOK_LOG', os.path.join(tempfile.gettempdir(), 'no-such-hook-log.md')):
            self.assertEqual(qc_audit.recent_hooks(), [])


class Loudness(unittest.TestCase):
    """loudness(path): (LUFS, dBFS true peak) from the Summary block at the end of ffmpeg's ebur128 output."""
    SUMMARY = ("  Integrated loudness:\n    I:         %s LUFS\n    Threshold: -24.9 LUFS\n\n"
               "  Loudness range:\n    LRA:         5.1 LU\n\n  True peak:\n    Peak:       %s dBFS\n")

    def loud(self, stderr):
        done = subprocess.CompletedProcess([], 0, '', stderr)
        with mock.patch.object(qc_audit.subprocess, 'run', return_value=done) as run:
            return qc_audit.loudness('reel.mp4'), run

    def test_the_integrated_loudness_and_the_true_peak_are_read_from_the_summary(self):
        got, run = self.loud('[Parsed_ebur128_0 @ 0x1] Summary:\n\n' + self.SUMMARY % ('-14.2', '-1.3'))
        self.assertEqual(got, (-14.2, -1.3))
        cmd = run.call_args.args[0]; self.assertEqual(cmd[cmd.index('-af') + 1], 'ebur128=peak=true')

    def test_the_running_figures_printed_before_the_summary_are_ignored(self):
        running = '[Parsed_ebur128_0 @ 0x1] t: 3 M: -30.0 S: -25.0 I: -20.0 LUFS LRA: 0.0 LU FTPK: -9.0 -9.0 dBFS TPK: -9.0 -9.0 dBFS\n'
        got, _ = self.loud(running + '[Parsed_ebur128_0 @ 0x1] Summary:\n\n' + self.SUMMARY % ('-14.0', '-2.0'))
        self.assertEqual(got, (-14.0, -2.0))

    def test_a_positive_peak_and_a_value_with_no_decimals_are_read(self):
        got, _ = self.loud('Summary:\n  I:         -14 LUFS\n  Peak:       0.4 dBFS\n')
        self.assertEqual(got, (-14.0, 0.4))

    def test_a_missing_figure_is_none_so_the_check_fails_instead_of_passing(self):
        self.assertEqual(self.loud('Summary:\n  I:         -14.2 LUFS\n')[0], (-14.2, None))
        self.assertEqual(self.loud('ffmpeg: no such file\n')[0], (None, None))

    def test_a_missing_ffmpeg_is_one_line_naming_the_tool_not_a_traceback(self):
        with mock.patch.object(qc_audit.subprocess, 'run', side_effect=FileNotFoundError(2, 'No such file', 'ffmpeg')), \
                self.assertRaises(SystemExit) as cm:
            qc_audit.loudness('reel.mp4')
        self.assertIn('ffmpeg is not installed', str(cm.exception))


class Probe(unittest.TestCase):
    def run_probe(self, returncode=0, stdout='', stderr=''):
        done = subprocess.CompletedProcess([], returncode, stdout, stderr)
        return mock.patch.object(qc_audit.subprocess, 'run', return_value=done)

    def test_the_json_comes_back(self):
        info = {'streams': [{'codec_type': 'video', 'width': 1080}], 'format': {'duration': '20.1'}}
        with self.run_probe(stdout=json.dumps(info)):
            self.assertEqual(qc_audit.probe('reel.mp4'), info)

    def test_an_unreadable_file_ends_with_ffprobes_own_message_or_its_exit_code(self):
        with self.run_probe(returncode=1, stderr='x.mp4: Invalid data found\n'), self.assertRaises(SystemExit) as cm:
            qc_audit.probe('x.mp4')
        self.assertEqual(str(cm.exception), 'cannot read x.mp4: x.mp4: Invalid data found')
        with self.run_probe(returncode=9), self.assertRaises(SystemExit) as cm:
            qc_audit.probe('x.mp4')
        self.assertEqual(str(cm.exception), 'cannot read x.mp4: ffprobe exit 9')

    def test_a_missing_ffprobe_is_one_line_naming_the_tool_not_a_traceback(self):
        with mock.patch.object(qc_audit.subprocess, 'run', side_effect=FileNotFoundError(2, 'No such file', 'ffprobe')), \
                self.assertRaises(SystemExit) as cm:
            qc_audit.probe('x.mp4')
        self.assertIn('ffprobe is not installed', str(cm.exception))


class CaptionChecks(unittest.TestCase):
    def setUp(self):
        with open(POSTS[0], encoding='utf-8') as f:
            self.post = json.load(f)

    def failed(self, post):
        return [name for name, ok in caption_checks(post) if not ok]

    def edited(self, **changes):
        post = copy.deepcopy(self.post); post.update(changes)
        return post

    def test_shipped_posts_pass_every_check(self):
        for path in POSTS:
            with open(path, encoding='utf-8') as f:
                self.assertEqual(self.failed(json.load(f)), [], path)

    def test_first_line_over_125_characters(self):
        first = self.post['caption'][0]
        post = self.edited(caption=[first + ' ' + 'x' * (125 - len(first))] + self.post['caption'][1:])
        self.assertEqual(self.failed(post), ['first line <= 125 chars (shows before "more")'])

    def test_main_keyword_missing_from_the_first_line(self):
        self.assertEqual(self.failed(self.edited(seo_keywords=['Kling 4.0'])), ['main keyword in the first line'])

    def test_caption_length_is_two_to_four_lines(self):
        c = self.post['caption']
        self.assertIn('2-4 short lines (minimum caption)', self.failed(self.edited(caption=[c[0], c[1], c[1], c[1], c[-1]])))
        self.assertIn('2-4 short lines (minimum caption)', self.failed(self.edited(caption=[c[0] + ' ' + c[-1]])))

    def test_cta_must_use_the_comment_keyword(self):
        self.assertEqual(self.failed(self.edited(keyword='GUIDE')), ['CTA uses the comment keyword'])
        self.assertEqual(self.failed(self.edited(keyword='')), ['CTA uses the comment keyword'])

    def test_hashtags_three_to_five_lowercase(self):
        name = '3-5 hashtags, lowercase'
        self.assertEqual(self.failed(self.edited(hashtags=['#Gemini4', '#aitools', '#aiwithrakshith'])), [name])
        self.assertEqual(self.failed(self.edited(hashtags=['#aitools', '#aiwithrakshith'])), [name])
        self.assertEqual(self.failed(self.edited(hashtags=['#a', '#b', '#c', '#d', '#e', '#aiwithrakshith'])), [name])
        self.assertEqual(self.failed(self.edited(hashtags=['#aitools', 'gemini4', '#aiwithrakshith'])), [name])

    def test_hashtags_end_with_the_brand_tag(self):
        tags = self.post['hashtags']
        self.assertEqual(self.failed(self.edited(hashtags=tags[-1:] + tags[:-1])), ['ends with #aiwithrakshith'])

    def test_alt_text_needs_at_least_40_characters(self):
        self.assertEqual(self.failed(self.edited(alt_text='Rakshith talks about Gemini.')), ['alt text present (SEO)'])
        post = copy.deepcopy(self.post); del post['alt_text']
        self.assertEqual(self.failed(post), ['alt text present (SEO)'])


class PostProblems(unittest.TestCase):
    NEED = ('slug', 'keyword') + POST_KEYS   # everything reel_outputs.py and reel_package.py read

    def setUp(self):
        with open(POSTS[0], encoding='utf-8') as f:
            self.post = json.load(f)

    def edited(self, **changes):
        post = copy.deepcopy(self.post); post.update(changes)
        return post

    def test_shipped_posts_are_complete(self):
        for path in POSTS:
            with open(path, encoding='utf-8') as f:
                self.assertEqual(post_problems(json.load(f), self.NEED), [], path)

    def test_every_missing_key_is_named(self):
        post = copy.deepcopy(self.post); del post['pinned_comment']; del post['slug']
        self.assertEqual(post_problems(post, self.NEED), ['no "slug"', 'no "pinned_comment"'])

    def test_a_caption_written_as_one_string_or_left_empty(self):
        for caption in (' '.join(self.post['caption']), []):
            self.assertEqual(post_problems(self.edited(caption=caption)), ['"caption" must be a list of lines (strings)'])

    def test_a_blank_first_caption_line_is_refused(self):
        for first in ('', '   '):
            self.assertEqual(post_problems(self.edited(caption=[first, 'Comment MODEL'])),
                             ['the first "caption" line is blank: it is what shows before "more"'])

    def test_hashtags_must_be_a_list_with_at_least_one_tag(self):
        for tags in ('#gemini4 #aiwithrakshith', []):
            self.assertEqual(post_problems(self.edited(hashtags=tags)), ['"hashtags" must be a list of strings'])

    def test_seo_keywords_written_as_one_string(self):
        post = self.edited(seo_keywords='Kling 4.0')
        self.assertEqual(post_problems(post), ['"seo_keywords" must be a list of strings'])
        self.assertEqual([name for name, ok in caption_checks(post) if not ok], [])   # caption_checks alone passes it

    def test_a_blank_seo_keyword_is_refused_because_it_matches_every_first_line(self):
        for keywords in ([''], ['Gemini 4', '  '], ['', 'Gemini 4']):
            with self.subTest(keywords=keywords):
                post = self.edited(caption=['An unrelated first line', 'Comment MODEL'], seo_keywords=keywords)
                self.assertEqual(post_problems(post), ['"seo_keywords" cannot hold a blank keyword: it would match any first line'])
        self.assertEqual(post_problems(self.edited(seo_keywords=['Gemini 4'])), [])

    def test_a_dm_document_needs_a_title(self):
        doc = copy.deepcopy(self.post['dm_doc']); del doc['title']
        self.assertEqual(post_problems(self.edited(dm_doc=doc)), ['"dm_doc" needs a "title"'])

    def test_not_a_json_object(self):
        self.assertEqual(post_problems(['caption']), ['it is not a JSON object'])

    def test_text_fields_that_hold_something_else_are_named(self):
        for key in ('slug', 'keyword', 'alt_text', 'pinned_comment', 'dm_message'):
            for value in (5, ['a'], None, True):
                with self.subTest(key=key, value=value):
                    self.assertEqual(post_problems(self.edited(**{key: value})), [f'"{key}" must be text'])

    def test_the_cover_title_and_line_may_be_left_null_but_not_be_a_number_or_a_list(self):
        self.assertEqual(post_problems(self.edited(thumb_title=None, thumb_sub=None)), [])
        self.assertEqual(post_problems(self.edited(thumb_title='Gemini 4', thumb_sub='')), [])
        self.assertEqual(post_problems(self.edited(thumb_title=4, thumb_sub=['x'])), ['"thumb_title" must be text', '"thumb_sub" must be text'])
        self.assertEqual(post_problems(self.edited(thumb_title=0, thumb_sub=False)), ['"thumb_title" must be text', '"thumb_sub" must be text'])   # falsy is not null

    def test_a_line_break_in_the_cover_title_or_line_is_refused_because_pillow_cannot_measure_it(self):
        line = '"{}" cannot hold a line break: the cover type is set as one line'
        self.assertEqual(post_problems(self.edited(thumb_title='Gemini\n4', thumb_sub='new\nmodel')), [line.format('thumb_title'), line.format('thumb_sub')])
        self.assertEqual(post_problems(self.edited(thumb_title='Gemini 4', thumb_sub='new\nmodel')), [line.format('thumb_sub')])
        self.assertEqual(post_problems(self.edited(thumb_title='Gemini 4', thumb_sub='new model')), [])

    def test_the_dm_document_watermark_is_one_line_of_text_when_it_is_given(self):
        for value in (123, None, ['a'], True):
            with self.subTest(value=value):
                self.assertEqual(post_problems(self.edited(dm_doc=dict(self.post['dm_doc'], watermark=value))), ['"dm_doc" watermark must be text'])
        self.assertEqual(post_problems(self.edited(dm_doc=dict(self.post['dm_doc'], watermark='AI with\nRakshith'))),
                         ['"dm_doc" watermark cannot hold a line break: it is set as one line'])
        doc = dict(self.post['dm_doc']); doc.pop('watermark', None)
        self.assertEqual(post_problems(self.edited(dm_doc=doc)), [])                                  # left out: the default text is used
        self.assertEqual(post_problems(self.edited(dm_doc=dict(doc, watermark='My brand'))), [])

    def test_the_dm_document_title_must_be_text(self):
        doc = dict(self.post['dm_doc'], title=7)
        self.assertEqual(post_problems(self.edited(dm_doc=doc)), ['"dm_doc" title must be text'])

    def test_the_slug_names_files_so_it_cannot_be_blank_or_hold_a_path_separator(self):
        for slug in ('', '   ', '../x', 'a/b', 'a\\b', '/abs'):
            with self.subTest(slug=slug):
                self.assertEqual(post_problems(self.edited(slug=slug)), ['"slug" names the output files: it cannot be empty or contain / or \\'])
        for slug in ('day24_gemini4', 'ಕನ್ನಡ_1', 'a.b-c', '..x'):
            with self.subTest(slug=slug):
                self.assertEqual(post_problems(self.edited(slug=slug)), [])


class MainInputs(TempFiles):
    """qc_audit.main refuses a bad input file with one argparse line before any slow check runs: the fake `probe` here fails the
    test if it is reached."""

    class Reached(Exception):
        """Raised by the fake probe: the argument checks all passed and the first real check was about to run."""

    def run_main(self, *extra):
        def probe(path):
            raise self.Reached(path)
        err = io.StringIO()
        with mock.patch.object(sys, 'argv', ['qc_audit.py', 'reel.mp4', *extra]), mock.patch.object(qc_audit, 'probe', probe), \
                contextlib.redirect_stderr(err):
            try:
                qc_audit.main()
            except SystemExit as e:
                return e.code, err.getvalue()
        self.fail('main returned without stopping')

    def test_a_cover_that_is_not_an_image_stops_before_any_check(self):
        cover = self.write('not an image', '.png')
        code, err = self.run_main('--cover', cover)
        self.assertEqual(code, 2)
        self.assertIn(f'--cover {cover} is not an image', err)

    def test_a_sheets_folder_that_is_a_file_stops_before_any_check(self):
        # safe_zone_check.py cannot make a folder where a file is: it used to fail after the loudness pass, as a traceback
        sheets = self.write('x', '.txt')
        code, err = self.run_main('--sheets', sheets)
        self.assertEqual(code, 2)
        self.assertIn(f'--sheets {sheets} is a file: give a folder', err)

    def test_new_reel_without_a_hook_stops_before_any_check_because_it_would_change_nothing(self):
        code, err = self.run_main('--new-reel')
        self.assertEqual(code, 2)
        self.assertIn('--new-reel needs --hook', err)
        with self.assertRaises(self.Reached):   # with a hook it is accepted and the checks start
            self.run_main('--new-reel', '--hook', 'zoom_punch')

    def test_a_missing_cover_is_reported_as_not_found(self):
        code, err = self.run_main('--cover', os.path.join(tempfile.gettempdir(), 'no_such_cover_for_qc_audit.png'))
        self.assertEqual(code, 2)
        self.assertIn('file not found: --cover', err)

    GOOD_TLOG = {'h1': {'text': 'ANDROID', 'start': 0, 'full': 10, 'last': 40, 'gone': 30}}

    def test_a_tlog_that_is_not_a_tlog_stops_before_any_check_and_is_named(self):
        for text, said in (('{"a": 1}', 'not an object of headline entries'), ('[]', 'not an object of headline entries'),
                           ('{"segments": []}', "an entry has no 'start'"), ('not json', 'not valid JSON in UTF-8'),
                           ('{"h1": {"text": "A", "full": 3, "last": 4}}', "an entry has no 'start'"),
                           ('{"h1": {"text": "A", "start": 0, "full": 3, "last": NaN}}', "the frame numbers of the headline 'A' are not finite")):
            with self.subTest(text=text):
                path = self.write(text, '.tlog.json'); code, err = self.run_main('--tlog', path)
                self.assertEqual(code, 2); self.assertIn(f'--tlog {path}: {said}', err)

    def test_the_bad_one_of_several_tlogs_is_the_one_named(self):
        good, bad = self.tlog(self.GOOD_TLOG), self.write('{"a": 1}', '.tlog.json')
        code, err = self.run_main('--tlog', good, bad)
        self.assertEqual(code, 2); self.assertIn(f'--tlog {bad}:', err); self.assertNotIn(good, err)

    def test_good_tlogs_get_past_the_input_checks(self):
        with self.assertRaises(self.Reached):
            self.run_main('--tlog', self.tlog(self.GOOD_TLOG), self.tlog(self.GOOD_TLOG))

    def test_an_srt_that_is_not_utf8_text_stops_before_any_check(self):
        fd, path = tempfile.mkstemp(suffix='.srt'); self.addCleanup(os.remove, path)
        with os.fdopen(fd, 'wb') as f: f.write('1\n00:00:00,000 --> 00:00:01,000\nHello\n'.encode('utf-16'))
        code, err = self.run_main('--srt', path)
        self.assertEqual(code, 2); self.assertIn(f'--srt {path} is not UTF-8 text', err)

    def test_a_utf8_srt_with_kannada_gets_past_the_input_checks(self):
        path = self.write('1\n00:00:00,000 --> 00:00:01,000\nಹಲೋ Android\n', '.srt')
        with self.assertRaises(self.Reached):
            self.run_main('--srt', path)

    def test_a_real_image_cover_gets_past_the_input_checks(self):
        from PIL import Image
        fd, cover = tempfile.mkstemp(suffix='.png'); os.close(fd); self.addCleanup(os.remove, cover)
        Image.new('RGB', (4, 4)).save(cover)
        with self.assertRaises(self.Reached):
            self.run_main('--cover', cover)

    def test_an_out_in_a_folder_that_does_not_exist_stops_before_any_check(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'reports', 'qc.md')
            code, err = self.run_main('--out', out)
            self.assertEqual(code, 2); self.assertIn(f'--out {out}: the folder {os.path.join(d, "reports")} does not exist', err)
            self.assertFalse(os.path.exists(os.path.join(d, 'reports')))

    def test_an_out_that_is_a_folder_says_to_give_a_file_name(self):
        with tempfile.TemporaryDirectory() as d:
            code, err = self.run_main('--out', d)
            self.assertEqual(code, 2)
            self.assertIn(f'--out {d} is a folder: give the report file, e.g. --out {os.path.join(d, "qc_report.md")}', err)

    def test_an_out_file_in_a_folder_that_exists_gets_past_the_input_checks(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.path.join(d, 'old.md'); open(old, 'w').close()
            for out in (os.path.join(d, 'new.md'), old, 'qc_report.md'):   # a new file, one that is overwritten, a bare name (the current folder)
                with self.subTest(out=out), self.assertRaises(self.Reached):
                    self.run_main('--out', out)


class MainReport(TempFiles):
    """What qc_audit.main decides once the inputs are accepted: which checks FIX, the PASS / FIX NEEDED line, the exit code and the
    report file. `probe`, `loudness` and `recent_hooks` are faked, so no ffmpeg, ffprobe or video is needed."""

    def info(self, width=1080, height=1920, fps='60/1', frames=3000, vcodec='h264', acodec='aac', duration=50.0, size=40e6, video=True):
        """ffprobe's JSON for a reel that passes every check, with any one value changed (acodec=None: no audio stream)."""
        streams = [{'codec_type': 'video', 'width': width, 'height': height, 'r_frame_rate': fps, 'nb_frames': str(frames), 'codec_name': vcodec}] if video else []
        if acodec: streams.append({'codec_type': 'audio', 'codec_name': acodec})
        return {'streams': streams, 'format': {'duration': str(duration), 'size': str(int(size))}}

    def run_main(self, info=None, loud=(-14.0, -1.5), hooks=(), extra=()):
        """(exit code, the report file's text or None when none was written, what was printed) of main() on the faked reel."""
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d)
        out, printed = os.path.join(d, 'qc.md'), io.StringIO()
        argv = ['qc_audit.py', 'reel.mp4', '--out', out, *extra]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(qc_audit, 'probe', lambda path: info or self.info()), \
                mock.patch.object(qc_audit, 'loudness', lambda path: loud), mock.patch.object(qc_audit, 'recent_hooks', lambda n=5: list(hooks)), \
                contextlib.redirect_stdout(printed):
            try:
                qc_audit.main()
            except SystemExit as e:
                code = e.code
            else:
                self.fail('main returned without exiting')
        if not os.path.exists(out): return code, None, printed.getvalue()
        with open(out, encoding='utf-8') as f: return code, f.read(), printed.getvalue()

    def rows(self, report):
        """{check name: (PASS or FIX, detail)} from the report's table."""
        cells = [[c.strip() for c in line.strip('|').split('|')] for line in report.splitlines() if line.startswith('| ') and not line.startswith('| Check')]
        return {c[0]: (c[1], c[2]) for c in cells}

    def failed(self, report):
        """The names of the checks marked FIX."""
        return sorted(n for n, (r, _) in self.rows(report).items() if r == 'FIX')

    def sheets_run(self, returncode):
        """(exit code, report or None, the call safe_zone_check got) of main() with --sheets and a fake safe_zone_check that exits `returncode`."""
        calls = []
        def fake(cmd, **kw):
            calls.append(cmd); return mock.Mock(returncode=returncode)
        with mock.patch.object(qc_audit.subprocess, 'run', fake):
            code, report, _ = self.run_main(extra=('--sheets', os.path.join(tempfile.gettempdir(), 'qc_sheets_for_test')))
        return code, report, calls

    def test_a_safe_zone_run_that_fails_ends_in_one_line_and_no_report_not_a_traceback(self):
        code, report, calls = self.sheets_run(1)
        self.assertIn('safe_zone_check.py failed (exit 1', str(code)); self.assertIsNone(report); self.assertEqual(len(calls), 1)

    def test_a_safe_zone_run_that_works_adds_its_check_to_the_report(self):
        code, report, calls = self.sheets_run(0)
        self.assertEqual(code, 0); self.assertEqual(self.rows(report)['Safe-zone sheets written (review every frame)'][0], 'PASS')
        self.assertEqual(calls[0][calls[0].index('--fps') + 1], '12')

    def test_a_tlog_with_no_headline_in_it_is_a_fix_not_a_pass_with_nothing_checked(self):
        name = 'Every headline typed ≥ 0.25 s before its cut'
        code, report, _ = self.run_main(extra=('--tlog', self.tlog({})))
        self.assertEqual((code, self.failed(report)), (1, [name]))
        self.assertIn('0 headlines; the --tlog file(s) hold no headline, so nothing was checked', self.rows(report)[name][1])

    def test_a_tlog_with_a_well_held_headline_passes_its_check(self):
        name = 'Every headline typed ≥ 0.25 s before its cut'
        code, report, _ = self.run_main(extra=('--tlog', self.tlog({'h1': {'text': 'ANDROID', 'start': 0, 'full': 10, 'last': 40, 'gone': 30}})))
        self.assertEqual((code, self.rows(report)[name]), (0, ('PASS', '1 headlines; all OK')))

    def test_a_reel_that_meets_every_requirement_passes_and_exits_0(self):
        code, report, printed = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn('**Result: PASS** (7/7 checks)', report)
        self.assertEqual(self.failed(report), [])
        self.assertTrue(report.startswith('# QC report: reel.mp4\n'))
        self.assertIn('Manual checks still required', report)
        self.assertIn('Result: PASS', printed)

    def test_one_failed_check_makes_the_result_fix_needed_and_exits_1(self):
        code, report, printed = self.run_main(self.info(width=1080, height=1080))
        self.assertEqual(code, 1)
        self.assertIn('**Result: FIX NEEDED** (6/7 checks)', report)
        self.assertEqual(self.failed(report), ['Resolution 1080×1920'])
        self.assertEqual(self.rows(report)['Resolution 1080×1920'], ('FIX', '1080×1080'))
        self.assertIn('FIX NEEDED', printed)

    def test_the_frame_rate_must_be_60_and_the_frame_count_must_match_the_length(self):
        for kw in ({'fps': '30/1', 'frames': 1500}, {'fps': '60000/1001'}, {'frames': 2000}):
            with self.subTest(kw=kw):
                self.assertEqual(self.failed(self.run_main(self.info(**kw))[1]), ['60 fps (constant)'])
        self.assertEqual(self.failed(self.run_main(self.info(frames=2997))[1]), [])   # three frames either way are allowed
        self.assertEqual(self.failed(self.run_main(self.info(frames=3003))[1]), [])
        self.assertEqual(self.failed(self.run_main(self.info(frames=3004))[1]), ['60 fps (constant)'])

    def test_both_codecs_are_needed_and_a_missing_audio_stream_is_named(self):
        for kw, detail in (({'vcodec': 'hevc'}, 'hevc + aac'), ({'acodec': 'mp3'}, 'h264 + mp3'), ({'acodec': None}, 'h264 + no audio')):
            with self.subTest(kw=kw):
                rows = self.rows(self.run_main(self.info(**kw))[1])
                self.assertEqual(rows['H.264 video + AAC audio'], ('FIX', detail))

    def test_the_length_must_be_15_to_90_seconds(self):
        for dur, ok in ((14.9, False), (15, True), (50, True), (90, True), (91, False), (200, False)):
            with self.subTest(duration=dur):
                self.assertEqual(self.failed(self.run_main(self.info(duration=dur, frames=round(60 * dur)))[1]) == [], ok)

    def test_the_file_size_check_shows_the_size_in_megabytes(self):
        self.assertEqual(self.rows(self.run_main(self.info(size=40e6))[1])['File size < 4 GB (warn > 300 MB)'], ('PASS', '40 MB'))

    def test_loudness_must_be_within_one_lufs_of_minus_14(self):
        for loud, ok in ((-14.0, True), (-13.0, True), (-15.0, True), (-12.9, False), (-15.1, False), (None, False)):
            with self.subTest(lufs=loud):
                code, report, _ = self.run_main(loud=(loud, -1.5))
                self.assertEqual(self.failed(report), [] if ok else ['Loudness −14 LUFS ±1'])
                self.assertEqual(code, 0 if ok else 1)

    def test_the_true_peak_must_not_be_above_minus_1_dbtp(self):
        for peak, ok in ((-1.0, True), (-3.2, True), (-0.9, False), (0.4, False), (None, False)):
            with self.subTest(peak=peak):
                self.assertEqual(self.failed(self.run_main(loud=(-14.0, peak))[1]) == [], ok)

    def test_a_loudness_that_ffmpeg_did_not_print_is_a_fix_not_a_crash(self):
        report = self.run_main(loud=(None, None))[1]
        self.assertEqual(self.failed(report), ['Loudness −14 LUFS ±1', 'True peak ≤ −1 dBTP'])
        self.assertEqual(self.rows(report)['Loudness −14 LUFS ±1'], ('FIX', 'no reading: ffmpeg printed no loudness (no audio track?)'))   # not "None LUFS"
        self.assertEqual(self.rows(report)['True peak ≤ −1 dBTP'], ('FIX', 'no reading: ffmpeg printed no true peak (no audio track?)'))
        report = self.run_main(loud=(-14.0, None))[1]
        self.assertEqual(self.rows(report)['Loudness −14 LUFS ±1'], ('PASS', '-14.0 LUFS'))               # a figure that is there is still shown as it was

    def test_a_file_without_a_video_stream_stops_with_one_line_and_writes_no_report(self):
        code, report, _ = self.run_main(self.info(video=False))
        self.assertEqual(code, 'reel.mp4 has no video stream')
        self.assertIsNone(report)

    def test_a_file_with_a_video_stream_but_no_duration_stops_with_one_line_and_writes_no_report(self):
        for fmt in ({}, {'size': '4096'}, {'duration': '5.0'}):          # ffprobe gives a still image (a PNG, say) a stream but no duration
            with self.subTest(fmt=fmt):
                info = self.info(); info['format'] = fmt
                code, report, _ = self.run_main(info)
                self.assertEqual(code, 'reel.mp4 has no duration: it is not a video file (an image, say), so there is nothing to audit')
                self.assertIsNone(report)

    def test_the_hook_check_counts_the_newest_row_unless_the_reel_is_new(self):
        # The reel being checked has usually been logged already (log_delivery.py), so its own row is the newest and is skipped,
        # unless --new-reel says it has not been logged yet.
        for hook, new, ok in (('A', False, True), ('B', False, False), ('E', False, False), ('F', False, True), ('A', True, False), ('F', True, True)):
            with self.subTest(hook=hook, new_reel=new):
                extra = ['--hook', hook] + (['--new-reel'] if new else [])
                code, report, _ = self.run_main(hooks=['A', 'B', 'C', 'D', 'E'], extra=extra)
                row = self.rows(report)['Hook `%s` unique in the last 5 reels' % hook]
                self.assertEqual(row[0], 'PASS' if ok else 'FIX')
                self.assertIn('log: A, B, C, D, E', row[1])

    def test_an_empty_hook_log_is_shown_as_empty_and_passes(self):
        row = self.rows(self.run_main(hooks=[], extra=['--hook', 'A'])[1])['Hook `A` unique in the last 5 reels']
        self.assertEqual(row, ('PASS', 'log: empty'))

    def test_the_captions_check_wants_cues_and_no_line_over_30_characters(self):
        cue = '1\n00:00:00,000 --> 00:00:01,000\n%s\n'
        for text, ok, detail in (('Short line', True, '1 cues, 0 long lines'), ('x' * 31, False, '1 cues, 1 long lines'), ('', False, '0 cues, 0 long lines')):
            with self.subTest(text=text[:8]):
                srt = self.write(cue % text if text else '', '.srt')
                row = self.rows(self.run_main(extra=['--srt', srt])[1])['Captions: present, one line ≤ 30 chars']
                self.assertEqual(row, ('PASS' if ok else 'FIX', detail))


class DmDocName(unittest.TestCase):
    def test_title_becomes_lowercase_words_joined_by_underscores(self):
        self.assertEqual(dm_doc_name('Gemini 4: the 7-step checklist'), 'gemini_4_the_7_step_checklist')

    def test_the_cut_at_40_characters_does_not_leave_a_trailing_underscore(self):
        name = dm_doc_name('abcdefghi abcdefghi abcdefghi abcdefghi abcdefghi')   # the 40th character is a space
        self.assertEqual(name, 'abcdefghi_abcdefghi_abcdefghi_abcdefghi')

    def test_a_title_with_no_latin_letters_or_digits_still_names_the_file(self):
        self.assertEqual(dm_doc_name('ವಾಟ್ಸಾಪ್ ಆರ್ಡರ್ ಚೆಕ್‌ಲಿಸ್ಟ್'), 'doc')


if __name__ == '__main__':
    unittest.main()
