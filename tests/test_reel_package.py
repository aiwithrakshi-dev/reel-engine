"""Tests for tools/reel_package.py: the pure helpers (the slug that names every file in the package, the --date that names the Drive day
folder, the m:ss.cc times in the timeline Doc, the caption checks in the caption Doc, the QC table copied from qc_report.md into the
timeline Doc, the job.json checks, the UTF-8 file helpers _read, _write and _load_json), the checks main makes on its arguments and input
files before it copies or creates anything (--video, --thumb, --thumb-t, --job, --title, --caption and --qc, a reel that is too small, the
tools that must be installed (also node, zip and soffice for a --post with a DM document), an --out that is a file or already holds an input), and two runs of the whole script on a 1 s clip.

Run from the repo root:
    python3 -m unittest discover -s tests -v

Most tests need only the standard library and Pillow (reel_package.py imports engine/templates.py, which is plain Python): main runs with
ffprobe and the copy replaced by fakes, so no fonts, Drive or real media are involved, and nothing is written to disk except a few files in a
temporary folder. CoverFormat and NoJob run the script as a program on a 1 s clip made with ffmpeg, so they need ffmpeg and ffprobe on the
PATH and are skipped without them.
"""
import argparse, contextlib, io, json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import reel_package
from reel_package import slugify, iso_date, fmt, caption_html, qc_html, timeline_html, job_problems, file_problems, _read, _write, _load_json


class Slugify(unittest.TestCase):
    def test_lowercase_words_joined_by_underscores(self):
        self.assertEqual(slugify('Android Studio BYOA'), 'android_studio_byoa')

    def test_runs_of_punctuation_become_one_underscore_and_the_ends_are_trimmed(self):
        self.assertEqual(slugify('GPT-6.1 Terra: half the price, 3x faster (the catch)'),
                         'gpt_6_1_terra_half_the_price_3x_faster_the_catch')
        self.assertEqual(slugify('  "Kling 4.0"!  '), 'kling_4_0')

    def test_never_longer_than_48_characters(self):
        self.assertEqual(len(slugify('word ' * 30)), 48)

    def test_the_cut_at_48_characters_does_not_leave_a_trailing_underscore(self):
        slug = slugify('abc def ghi jkl mno pqr stu vwx yza bcd efg hij k lmn')   # the 48th character is a space
        self.assertEqual(slug, 'abc_def_ghi_jkl_mno_pqr_stu_vwx_yza_bcd_efg_hij')

    def test_a_title_with_no_latin_letters_or_digits_still_names_the_files(self):
        self.assertEqual(slugify('ವಾಟ್ಸಾಪ್ ಆರ್ಡರ್ ಸಿಸ್ಟಮ್'), 'reel')
        self.assertEqual(slugify('—!'), 'reel')


class IsoDate(unittest.TestCase):
    def test_a_yyyy_mm_dd_date_is_kept(self):
        self.assertEqual(iso_date('2026-11-21'), '2026-11-21')

    def test_a_date_without_leading_zeros_is_padded(self):
        self.assertEqual(iso_date('2026-1-5'), '2026-01-05')

    def test_other_forms_and_impossible_dates_are_refused(self):
        for bad in ('21-11-2026', '2026/11/21', '20261121', '2026-02-30', '5 Dec', ''):
            with self.subTest(bad=bad), self.assertRaises(argparse.ArgumentTypeError):
                iso_date(bad)


class Fmt(unittest.TestCase):
    def test_minutes_and_seconds_to_two_decimals(self):
        self.assertEqual(fmt(0), '0:00.00')
        self.assertEqual(fmt(7.25), '0:07.25')
        self.assertEqual(fmt(75.5), '1:15.50')
        self.assertEqual(fmt(600), '10:00.00')

    def test_seconds_that_round_to_60_carry_into_the_minute(self):
        self.assertEqual(fmt(59.996), '1:00.00')
        self.assertEqual(fmt(119.999), '2:00.00')
        self.assertEqual(fmt(59.994), '0:59.99')


class CaptionChecks(unittest.TestCase):
    """caption_html() writes a Checks table of PASS / CHECK rows into the caption Doc."""

    GOOD = 'Gemini 4 Pro does not exist.\nArgon and Carbon prices double on 1 Dec.\nComment PRICE for the table.\n\n#ai #gemini #pricing'

    def checks(self, caption):
        page = caption_html('Title', caption, {'date': '2026-11-21'})
        return dict(re.findall(r'<tr><td>(.+?)</td><td>(PASS|CHECK)</td></tr>', page))

    def test_a_short_caption_with_lowercase_hashtags_passes_every_check(self):
        result = self.checks(self.GOOD)
        self.assertEqual(len(result), 4)
        self.assertEqual(set(result.values()), {'PASS'})

    def test_more_than_four_lines_of_text(self):
        self.assertEqual(self.checks('one\ntwo\nthree\nfour\nfive\n\n#a #b #c')['short caption: 2-4 lines'], 'CHECK')

    def test_a_first_line_over_125_characters(self):
        self.assertEqual(self.checks('x' * 126 + '\nsecond line\n\n#a #b #c')['first line <= 125 chars'], 'CHECK')

    def test_too_few_or_too_many_hashtags(self):
        self.assertEqual(self.checks('one\ntwo\n\n#a #b')['3-5 hashtags'], 'CHECK')
        self.assertEqual(self.checks('one\ntwo\n\n#a #b #c #d #e #f')['3-5 hashtags'], 'CHECK')

    def test_a_capital_letter_in_a_hashtag(self):
        self.assertEqual(self.checks('one\ntwo\n\n#ai #Gemini #pricing')['hashtags lowercase'], 'CHECK')

    def test_the_caption_text_is_escaped(self):
        page = caption_html('A <b> title', 'Use <script> & more\nline two\n\n#a #b #c', {})
        self.assertIn('Use &lt;script&gt; &amp; more', page)
        self.assertIn('A &lt;b&gt; title', page)


class QcHtml(unittest.TestCase):
    # laid out the way tools/qc_audit.py writes qc_report.md
    REPORT = '\n'.join(['# QC report: reel.mp4\n', '**Result: FIX NEEDED** (2/3 checks)\n', '| Check | Result | Detail |',
                        '|---|---|---|', '| Resolution 1080×1920 | PASS | 1080×1920 |', '| 60 fps (constant) | PASS | 60/1, 900 frames for 15.00 s |',
                        '| Loudness −14 LUFS ±1 | FIX | -16.2 LUFS |', '',
                        'Manual checks still required: nothing over the face · facts match facts.md'])

    def rows(self, page):
        return [re.findall(r'<td>(.*?)</td>', r) for r in re.findall(r'<tr>(.*?)</tr>', page) if '<td>' in r]

    def test_the_result_line_heads_the_table(self):
        self.assertIn('<h2>QC — Result: FIX NEEDED (2/3 checks)</h2>', qc_html(self.REPORT))

    def test_one_row_per_check_without_the_header_or_the_rule(self):
        self.assertEqual(self.rows(qc_html(self.REPORT)), [
            ['Resolution 1080×1920', 'PASS', '1080×1920'],
            ['60 fps (constant)', 'PASS', '60/1, 900 frames for 15.00 s'],
            ['Loudness −14 LUFS ±1', 'FIX', '-16.2 LUFS']])

    def test_a_row_whose_detail_contains_three_dashes_is_kept_and_only_the_rule_line_is_dropped(self):
        report = self.REPORT.replace('| -16.2 LUFS |', '| -16.2 LUFS --- measured over the whole file |')   # was dropped: any row with '---' in it was taken for the rule
        self.assertEqual(self.rows(qc_html(report))[-1], ['Loudness −14 LUFS ±1', 'FIX', '-16.2 LUFS --- measured over the whole file'])
        self.assertEqual(len(self.rows(qc_html(report))), 3)
        aligned = report.replace('|---|---|---|', '| :--- | ---: | :---: |')   # a rule line with alignment colons is still a rule line
        self.assertEqual(len(self.rows(qc_html(aligned))), 3)


class TimelineHtml(unittest.TestCase):
    """timeline_html: the edit-timeline Doc built from a job. Needs no media; fix_words comes from template_render."""
    JOB = {'hook': 'neg_flash', 'duration': 2.5, 'flash': [2.0], 'banner': [6.0, 7.0, 'T', 'S'],
           'headlines': [{'label': 'NEW', 'label_t': 1.0, 'big': 'CLAUDE', 'big_t': 1.5}],
           'scenes': [{'t0': 3.0, 't1': 5.0, 'title': 'Title', 'sub': 'Sub', 'kicker': 'K', 'items': ['a', 'b'], 'image': '/x/pic.png'}],
           'words': [['hello', 0.1, 0.3], ['world', 0.4, 0.7], ['later', 2.2, 2.4], ['gone', 5.0, 5.2]]}
    SPEC = {'palette': {'accent': '#E3121B'}}

    def page(self, job=None, title='Reel', meta=None, qc=None):
        return timeline_html(title, dict(self.JOB, **(job or {})), self.SPEC, meta or {}, qc)

    def events(self, page):
        return re.findall(r'<td>([^<]*)</td><td class="k">([^<]*)</td><td>([^<]*)</td>', page)

    def words(self, page):
        return re.findall(r'<tr><td>([^<]*)</td><td>([^<]*)</td></tr>', page)

    def test_every_event_is_listed_in_time_order_with_the_scene_detail(self):
        self.assertEqual(self.events(self.page()), [
            ('0:00.00', 'HOOK', 'neg_flash (accent #E3121B) + impact SFX'), ('0:01.00', 'LABEL', 'NEW'),
            ('0:01.50', 'HEADLINE', 'CLAUDE'), ('0:02.00', 'FLASH', 'full-colour word flash'),
            ('0:03.00', 'SCENE 1 IN', 'K \u00b7 Title \u00b7 Sub \u00b7 pic.png \u00b7 tree: a / b'),
            ('0:05.00', 'SCENE 1 OUT', 'back to talking head'), ('0:06.00', 'BANNER', 'T / S')])

    def test_words_are_grouped_by_second_and_cut_at_the_duration(self):
        page = self.page()
        self.assertEqual(self.words(page), [('0:00.00', 'hello world'), ('0:02.00', 'later')])
        self.assertNotIn('gone', page)

    def test_words_can_be_the_path_of_a_utf_8_json_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'words.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump([[KANNADA, 0.2, 0.6]], f, ensure_ascii=False)
            self.assertEqual(self.words(self.page({'words': path})), [('0:00.00', KANNADA)])

    def test_the_title_and_the_meta_table_are_escaped(self):
        page = self.page(title='A <b> title', meta={'Re<el': 'x & y'})
        self.assertIn('<h1>A &lt;b&gt; title', page)
        self.assertIn('<th>Re&lt;el</th><td>x &amp; y</td>', page)
        self.assertNotIn('<b>', page)

    def test_the_qc_table_is_added_only_when_a_report_is_given(self):
        report = QcHtml.REPORT
        self.assertIn(qc_html(report), self.page(qc=report))
        self.assertNotIn('<h2>QC', self.page())
        self.assertIn('<h2>Rules applied</h2>', self.page())


class JobProblems(unittest.TestCase):
    """job_problems: what in a job.json would stop timeline_html half way, found before main copies anything."""
    JOB = dict(TimelineHtml.JOB, template=1, glossary={'hello': 'Hello'})
    OMIT = object()   # as a value in problems(): leave that key out of the job

    def problems(self, **change):
        job = dict(self.JOB); job.update(change)
        return job_problems({k: v for k, v in job.items() if v is not self.OMIT})

    def test_a_complete_job_has_no_problems(self):
        self.assertEqual(self.problems(), [])

    def test_the_words_and_glossary_can_be_paths_and_the_optional_keys_can_be_left_out(self):
        self.assertEqual(self.problems(words='words.json', glossary='glossary.json'), [])
        self.assertEqual(self.problems(banner=self.OMIT, flash=self.OMIT, glossary=self.OMIT, headlines=self.OMIT, scenes=self.OMIT, duration=self.OMIT), [])
        self.assertEqual(self.problems(banner=[], flash=[], glossary={}, headlines=[], scenes=[], duration=0), [])

    def test_a_headline_without_a_key_says_which(self):
        for key in ('label', 'big', 'label_t', 'big_t'):
            with self.subTest(key=key):
                headline = {k: v for k, v in self.JOB['headlines'][0].items() if k != key}
                self.assertEqual(self.problems(headlines=[self.JOB['headlines'][0], headline]), [f'headlines[1] has no {key}'])

    def test_a_scene_without_a_time_says_which(self):
        for key in ('t0', 't1'):
            with self.subTest(key=key):
                scene = {k: v for k, v in self.JOB['scenes'][0].items() if k != key}
                self.assertEqual(self.problems(scenes=[scene]), [f'scenes[0] has no {key}'])

    def test_times_must_be_numbers_and_a_bool_is_not_a_number(self):
        for bad in ('1.5', None, True, [1], float('nan'), float('inf')):   # json.load takes NaN and Infinity; fmt() then failed on int(nan // 60)
            with self.subTest(bad=bad):
                found = self.problems(headlines=[dict(self.JOB['headlines'][0], big_t=bad)], scenes=[dict(self.JOB['scenes'][0], t1=bad)],
                                      flash=[bad], banner=[bad, 7, 'T', 'S'])
                self.assertEqual(len(found), 4)
                self.assertIn('headlines[0].big_t must be a number of seconds', found[0])
                self.assertIn('scenes[0].t1 must be a number of seconds', found[1])
                self.assertTrue(found[2].startswith('banner must be')); self.assertTrue(found[3].startswith('flash must be'))

    def test_scene_text_must_be_text_when_it_is_set(self):
        for key in ('kicker', 'title', 'sub', 'image'):
            with self.subTest(key=key):
                self.assertEqual(self.problems(scenes=[dict(self.JOB['scenes'][0], **{key: 5})]), [f'scenes[0].{key} must be text (got 5)'])
        self.assertEqual(self.problems(scenes=[dict(self.JOB['scenes'][0], title='', sub=None, kicker=0)]), [])   # empty is how the timeline already treats "not set"

    def test_scene_items_must_be_a_list_of_text(self):
        for bad in ('a / b', [1, 2], {'a': 1}):
            with self.subTest(bad=bad):
                self.assertEqual(self.problems(scenes=[dict(self.JOB['scenes'][0], items=bad)]), ['scenes[0].items must be a list of text'])

    def test_headlines_and_scenes_must_be_lists_of_objects(self):
        self.assertEqual(self.problems(headlines=None), ["headlines must be a list (got None)"])
        self.assertEqual(self.problems(scenes={'t0': 1}), ["scenes must be a list (got {'t0': 1})"])
        self.assertEqual(self.problems(headlines=['x']), ["headlines[0] must be an object with label, big, label_t and big_t (got 'x')"])
        self.assertEqual(self.problems(scenes=[[1, 2]]), ['scenes[0] must be an object with t0 and t1 (got [1, 2])'])

    def test_a_banner_needs_four_entries_and_a_numeric_start(self):
        for bad in ([6.0, 7.0, 'T'], 'abcd', {'0': 1}, {'a': 1, 'b': 2, 'c': 3, 'd': 4}, [None, 7, 'T', 'S']):
            with self.subTest(bad=bad):
                self.assertEqual(self.problems(banner=bad), ['banner must be [t0, t1, title, sub] with t0 a number of seconds'])

    def test_flash_must_be_a_list_of_seconds(self):
        for bad in ('x', None, 3, [1.0, 'x']):
            with self.subTest(bad=bad):
                self.assertEqual(len(self.problems(flash=bad)), 1)
        self.assertEqual(self.problems(flash=[1, 2.5]), [])

    def test_a_duration_must_be_a_number_unless_it_is_empty(self):
        self.assertEqual(self.problems(duration='abc'), ["duration must be a number of seconds (got 'abc')"])
        self.assertEqual(self.problems(duration='2.5'), ["duration must be a number of seconds (got '2.5')"])
        self.assertEqual(self.problems(duration=float('nan')), ['duration must be a number of seconds (got nan)'])
        self.assertEqual(self.problems(duration=float('inf')), ['duration must be a number of seconds (got inf)'])
        for ok in (2.5, 3, 0, None):
            with self.subTest(ok=ok):
                self.assertEqual(self.problems(duration=ok), [])

    def test_words_must_be_a_path_or_word_start_end_rows(self):
        for bad in (None, 5, {'a': 1}):
            with self.subTest(bad=bad):
                self.assertTrue(self.problems(words=bad)[0].startswith('words must be a list of [word, start, end] or the path of a JSON file'))
        rows = [['hello', 0.1, 0.3], ['hi'], ['a', 1, 2, 0.9], [5, 0, 1], ['x', '0', 1], ['y', 0, None], ('ok', 1, 2), 'row']
        self.assertEqual([p.split(' must')[0] for p in self.problems(words=rows)], ['words[1]', 'words[2]', 'words[3]', 'words[4]', 'words[5]', 'words[7]'])

    def test_a_glossary_must_be_a_path_or_text_to_text(self):
        for bad in (['a'], {'a': 1}, 5):
            with self.subTest(bad=bad):
                self.assertEqual(self.problems(glossary=bad), ['glossary must be {word: spelling} or the path of a JSON file'])
        self.assertEqual(self.problems(glossary={'Juni': 'Junie', 'Anti-Gravity': 'Antigravity'}), [])

    def test_every_problem_is_listed_and_long_values_are_cut(self):
        found = self.problems(duration='x' * 100, flash='y', headlines=[{}])
        self.assertEqual(len(found), 6)
        self.assertEqual(found[-1], "duration must be a number of seconds (got '" + 'x' * 29 + ')')   # the value shown is cut at 30 characters


KANNADA = '\u0cb9\u0cc7\u0c97\u0cc6 \u0c87\u0ca6\u0cc6 \u2014 \u2705'     # Kannada, an em dash and an emoji: the characters a caption can hold


class FileProblems(unittest.TestCase):
    """file_problems: the JSON read from a words or glossary file must have the shape fix_words unpacks."""

    def test_rows_and_a_glossary_of_the_right_shape_have_no_problems(self):
        self.assertEqual(file_problems('words', [['hi', 0, 1.5], ('there', 1.5, 2)]), [])
        self.assertEqual(file_problems('words', []), [])
        self.assertEqual(file_problems('glossary', {'Juni': 'Junie'}), [])
        self.assertEqual(file_problems('glossary', {}), [])
        self.assertEqual(file_problems('glossary', None), [])   # fix_words skips a glossary that is empty

    def test_words_of_another_shape_are_named_without_offering_a_path(self):
        self.assertEqual(file_problems('words', {'a': 1}), ["words must be a list of [word, start, end] (got {'a': 1})"])
        self.assertEqual(file_problems('words', None), ['words must be a list of [word, start, end] (got None)'])
        self.assertEqual(file_problems('words', [['hi', 0, 1], ['x']]), ["words[1] must be [word, start, end] with the times in seconds (got ['x'])"])

    def test_a_glossary_that_is_not_word_to_spelling_text_is_named(self):
        for loaded in (['x'], {'a': 1}, 'g.json'):
            with self.subTest(loaded=loaded):
                self.assertEqual(len(file_problems('glossary', loaded)), 1)
        self.assertEqual(file_problems('glossary', ['x']), ['glossary must be {word: spelling}'])

    def test_a_path_inside_the_file_is_not_followed(self):
        for key in ('words', 'glossary'):
            with self.subTest(key=key):
                self.assertEqual(file_problems(key, 'other.json'), [f"{key} must be the data itself, not another path (got 'other.json')"])


class MainChecks(unittest.TestCase):
    """main checks --video and --thumb before it copies or creates anything; ffprobe and the copy are fakes here."""

    class Reached(Exception):
        """Raised by the fake copy: the input checks passed and the package build began."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        self.video = os.path.join(self.dir, 'reel.mp4'); self.out = os.path.join(self.dir, 'pkg')
        _write(self.video, 'not really a video'); _write(os.path.join(self.dir, 'cap.txt'), 'a caption')

    def run_main(self, probe_result, *extra, installed=('ffprobe', 'ffmpeg'), size=None):
        """main with the fake ffprobe answer `probe_result` (a CompletedProcess) and `extra` command-line arguments; (exit code, stderr text, ffprobe calls).
        `installed` names the tools shutil.which finds, so the tests do not depend on what this machine has. `size` (such as '720x1280') is what the
        ffprobe call for the frame size answers; without it that call gets `probe_result` too, which is no size."""
        calls, err = [], io.StringIO()
        def run(cmd, **kw):
            calls.append(cmd)
            if size and 'stream=width,height' in cmd: return self.probe(stdout=size + '\n', code=0)
            return probe_result
        argv = ['reel_package.py', '--video', self.video, '--title', 'T', '--caption', os.path.join(self.dir, 'cap.txt'), '--out', self.out, *extra]
        if '--job' not in extra and '--template' not in extra: argv += ['--template', '2']   # main refuses a run with neither (test_a_run_with_neither_job_nor_template_is_refused)
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(reel_package.subprocess, 'run', run), \
                mock.patch.object(reel_package.shutil, 'which', lambda tool: tool if tool in installed else None), \
                mock.patch.object(reel_package.shutil, 'copy', side_effect=self.Reached), contextlib.redirect_stderr(err):
            try: reel_package.main()
            except SystemExit as e: return e.code, err.getvalue(), calls
        self.fail('main returned without stopping')

    def probe(self, stdout='', stderr='', code=1):
        return subprocess.CompletedProcess(['ffprobe'], code, stdout, stderr)


class VideoCheck(MainChecks):
    """--video is probed with ffprobe from the original file, before anything is written."""

    def test_an_unreadable_video_stops_with_ffprobes_last_error_line(self):
        code, err, calls = self.run_main(self.probe(stderr='reel.mp4: Invalid data found when processing input\n'))
        self.assertEqual(code, 2)
        self.assertIn(f'--video {self.video} cannot be read as a video (reel.mp4: Invalid data found when processing input)', err)

    def test_only_the_last_line_of_a_longer_ffprobe_message_is_shown(self):
        _, err, _ = self.run_main(self.probe(stderr='first line\nlast line\n'))
        self.assertIn('(last line)', err); self.assertNotIn('first line', err)

    def test_nothing_is_created_when_the_video_is_unreadable(self):
        self.run_main(self.probe(stderr='broken'))
        self.assertFalse(os.path.exists(self.out))

    def test_a_probe_with_no_duration_and_no_message_still_says_what_is_wrong(self):
        for stdout in ('', 'N/A\n'):
            with self.subTest(stdout=stdout):
                _, err, _ = self.run_main(self.probe(stdout=stdout, code=0))
                self.assertIn('(ffprobe found no duration)', err)

    def test_the_original_file_is_probed_not_a_copy(self):
        _, _, calls = self.run_main(self.probe(stderr='broken'))
        self.assertEqual(calls[0][0], 'ffprobe'); self.assertEqual(calls[0][-1], self.video)

    def test_a_readable_video_goes_on_to_build_the_package(self):
        with self.assertRaises(self.Reached):
            self.run_main(self.probe(stdout='12.5\n', code=0))


class ToolsCheck(MainChecks):
    """ffprobe and ffmpeg must be installed before anything is copied or created."""

    def test_a_missing_tool_stops_with_one_line_naming_it_before_anything_is_created(self):
        for gone in ('ffprobe', 'ffmpeg'):
            with self.subTest(gone=gone):
                code, err, calls = self.run_main(self.probe(stdout='12.5\n', code=0), installed=tuple({'ffprobe', 'ffmpeg'} - {gone}))
                self.assertEqual(code, 2)
                self.assertIn(f'{gone} is not installed or not on PATH', err)
                self.assertEqual(calls, []); self.assertFalse(os.path.exists(self.out))


class PostToolsCheck(MainChecks):
    """With --post, the programs the post needs (node, zip and soffice for a "dm_doc") are looked for before anything is copied or created,
    as tools/reel_outputs.py does: the packager used to find out after the copy and the thumbnails, in a traceback, with a half-built --out."""
    POST = {'slug': 's', 'keyword': 'MODEL', 'caption': ['Gemini 4 line', 'two', 'Comment MODEL'], 'hashtags': ['#a'], 'alt_text': 'alt',
            'pinned_comment': 'pin', 'dm_message': 'hi', 'dm_doc': {'title': 'Guide'}}

    def stops(self, post, *extra, installed=('ffprobe', 'ffmpeg')):
        _write(os.path.join(self.dir, 'post.json'), json.dumps(post))
        return self.run_main(self.probe(stdout='12.5\n', code=0), '--post', os.path.join(self.dir, 'post.json'), *extra, installed=installed)

    def test_a_dm_document_without_node_zip_or_soffice_stops_with_one_line_naming_them(self):
        code, err, calls = self.stops(self.POST)
        self.assertEqual(code, 2)
        self.assertIn('node, zip, soffice not installed or not on PATH: run tools/doctor.py to see what is missing', err)
        self.assertTrue(all(c[0] == 'ffprobe' for c in calls)); self.assertFalse(os.path.exists(self.out))   # the reel was probed; nothing else ran, nothing was made

    def test_only_the_missing_ones_are_named(self):
        _, err, _ = self.stops(self.POST, installed=('ffprobe', 'ffmpeg', 'node', 'zip'))
        self.assertIn('error: soffice not installed or not on PATH', err)

    def test_a_post_without_a_dm_document_needs_nothing_extra(self):
        post = {k: v for k, v in self.POST.items() if k != 'dm_doc'}
        with self.assertRaises(self.Reached): self.stops(post)

    def test_with_every_program_installed_the_package_build_begins(self):
        with self.assertRaises(self.Reached): self.stops(self.POST, installed=('ffprobe', 'ffmpeg', 'node', 'zip', 'soffice'))


class ThumbCheck(MainChecks):
    """--thumb must be an image Pillow can read and big enough for the 1080x1440 profile-grid crop (y 240 to 1680 of the cover)."""

    def run_thumb(self, path):
        return self.run_main(self.probe(stdout='12.5\n', code=0), '--thumb', path)

    def image(self, size, name='cover.jpg'):
        from PIL import Image
        path = os.path.join(self.dir, name); Image.new('RGB', size).save(path); return path

    def test_a_file_that_is_not_an_image_stops_before_anything_is_copied(self):
        bad = os.path.join(self.dir, 'cover.jpg'); _write(bad, 'not an image')
        code, err, _ = self.run_thumb(bad)
        self.assertEqual(code, 2)
        self.assertIn(f'--thumb {bad} is not an image Pillow can read', err)
        self.assertFalse(os.path.exists(self.out))

    def test_a_cover_too_small_for_the_grid_crop_names_its_size(self):
        for size in ((1079, 1920), (1080, 1439), (100, 100)):
            with self.subTest(size=size):
                code, err, _ = self.run_thumb(self.image(size))
                self.assertEqual(code, 2)
                self.assertIn(f'is {size[0]}x{size[1]}: the 1080x1440 profile-grid crop needs at least that much', err)

    def test_covers_ffmpeg_can_crop_go_on_to_build_the_package(self):
        for size in ((1080, 1920), (1080, 1440), (1200, 2000), (1080, 1600)):   # 1080x1600 is short of y 1680: ffmpeg clamps the crop, it does not fail
            with self.subTest(size=size), self.assertRaises(self.Reached):
                self.run_thumb(self.image(size))

    def test_no_thumb_means_no_image_check(self):
        with self.assertRaises(self.Reached):
            self.run_main(self.probe(stdout='12.5\n', code=0))


class FrameSizeCheck(MainChecks):
    """Without --thumb the cover is a frame of the reel, so a reel under 1080x1440 is refused before the copy (the grid crop would fail after it)."""

    def test_a_reel_under_1080x1440_is_a_usage_error_before_anything_is_copied(self):
        for size in ('720x1280', '1080x1200', '540x960'):
            with self.subTest(size=size):
                code, err, _ = self.run_main(self.probe(stdout='12.5\n', code=0), size=size)   # Reached would be raised if the copy began
                self.assertEqual(code, 2); self.assertIn(f'--video {self.video} is {size}: the cover is a frame of the reel', err)
                self.assertIn('give --thumb to use another cover', err); self.assertFalse(os.path.exists(self.out))

    def test_a_1080x1920_or_bigger_reel_goes_on_to_build_the_package(self):
        for size in ('1080x1920', '1080x1440', '2160x3840'):
            with self.subTest(size=size), self.assertRaises(self.Reached):
                self.run_main(self.probe(stdout='12.5\n', code=0), size=size)

    def test_a_small_reel_is_fine_when_a_cover_image_is_given(self):
        from PIL import Image
        cover = os.path.join(self.dir, 'cover.jpg'); Image.new('RGB', (1080, 1920)).save(cover)
        with self.assertRaises(self.Reached):
            self.run_main(self.probe(stdout='12.5\n', code=0), '--thumb', cover, size='720x1280')


class ThumbTCheck(MainChecks):
    """--thumb-t is a time in the reel, 0 or more: anything else is a usage line before the reel is copied."""

    def test_a_thumb_t_that_is_not_a_time_in_the_reel_is_a_usage_error_before_anything_is_copied(self):
        for bad in ('nan', 'inf', '-1', '-0.5', 'abc'):
            with self.subTest(thumb_t=bad):
                code, err, calls = self.run_main(self.probe(stdout='12.5\n', code=0), f'--thumb-t={bad}')   # Reached would be raised if the copy began
                self.assertEqual(code, 2); self.assertIn('--thumb-t', err)
                self.assertEqual(calls, []); self.assertFalse(os.path.exists(self.out))

    def test_0_and_later_go_on_to_build_the_package(self):
        for good in ('0', '2', '12.6'):
            with self.subTest(thumb_t=good), self.assertRaises(self.Reached):
                self.run_main(self.probe(stdout='12.5\n', code=0), f'--thumb-t={good}')


class JobCheck(MainChecks):
    """--job must be the render's job.json: a JSON object with a known template and its words, checked before anything is copied."""

    def run_job(self, text):
        """(exit code, stderr, job path) for main with a job.json holding `text`."""
        path = os.path.join(self.dir, 'job.json'); _write(path, text)
        code, err, _ = self.run_main(self.probe(stdout='12.5\n', code=0), '--job', path)
        return code, err, path

    def test_a_job_that_is_not_json_or_not_an_object_is_named_and_nothing_is_made(self):
        for text, said in (('{bad', 'is not valid JSON'), ('[]', 'has no template, words'), ('"job"', 'has no template, words')):
            with self.subTest(text=text):
                code, err, path = self.run_job(text)
                self.assertEqual(code, 2); self.assertIn(f'--job {path} {said}', err)
                self.assertFalse(os.path.exists(self.out))

    def test_a_job_without_a_template_or_words_says_which(self):
        self.assertIn('has no template, words:', self.run_job('{"hook": "x"}')[1])
        self.assertIn('has no words:', self.run_job('{"template": 1}')[1])
        self.assertIn('has no template:', self.run_job('{"words": []}')[1])

    def test_a_template_that_does_not_exist_lists_the_ones_that_do(self):
        for text in ('{"template": 99, "words": []}', '{"template": "abc", "words": []}', '{"template": null, "words": []}'):
            with self.subTest(text=text):
                code, err, path = self.run_job(text)
                self.assertEqual(code, 2); self.assertIn(f'--job {path}: template', err); self.assertIn('is not one of 1, 2, 3', err)

    def test_a_job_with_a_known_template_and_words_goes_on_to_build_the_package(self):
        words = os.path.join(self.dir, 'words.json'); _write(words, '[]')
        for text in ('{"template": 2, "words": []}', json.dumps({'template': '2', 'words': words, 'glossary': words})):
            with self.subTest(text=text), self.assertRaises(self.Reached):
                self.run_job(text)

    def test_a_words_or_glossary_path_that_is_missing_or_not_json_is_named_before_anything_is_made(self):
        bad = os.path.join(self.dir, 'bad.json'); _write(bad, '{not json')
        for key, path, said in (('words', os.path.join(self.dir, 'nowhere.json'), 'No such file'), ('words', bad, 'Expecting property name'),
                                ('glossary', os.path.join(self.dir, 'nowhere.json'), 'No such file')):
            with self.subTest(key=key, path=path):
                code, err, job = self.run_job(json.dumps({'template': 1, 'words': [] if key == 'glossary' else path, 'glossary': path if key == 'glossary' else None}))
                self.assertEqual(code, 2); self.assertIn(f'--job {job}: {key} {path!r} cannot be read as JSON', err); self.assertIn(said, err)
                self.assertFalse(os.path.exists(self.out))   # the missing path used to be a FileNotFoundError after the video was copied

    def test_a_words_or_glossary_file_of_the_wrong_shape_is_named_before_anything_is_made(self):
        """These ended in a ValueError (words) or an AttributeError (glossary) inside fix_words, after the video was copied."""
        fine = os.path.join(self.dir, 'fine.json'); _write(fine, '[["hi", 0, 1]]')
        for key, content, said in (('words', '{"a": 1}', 'words must be a list of [word, start, end] (got {'), ('words', '[["hi", 0]]', 'words[0] must be [word, start, end]'),
                                   ('words', '"fine.json"', 'words must be the data itself, not another path'), ('glossary', '["x"]', 'glossary must be {word: spelling}'),
                                   ('glossary', '{"a": 1}', 'glossary must be {word: spelling}')):
            path = os.path.join(self.dir, 'shape.json'); _write(path, content)
            with self.subTest(key=key, content=content):
                code, err, job = self.run_job(json.dumps({'template': 1, 'words': path if key == 'words' else fine, 'glossary': path if key == 'glossary' else None}))
                self.assertEqual(code, 2); self.assertIn(f'--job {job}: {key} {path!r} cannot be used: {said}', err)
                self.assertFalse(os.path.exists(self.out))

    def test_a_job_that_cannot_make_the_timeline_is_stopped_before_anything_is_made(self):
        text = json.dumps({'template': 1, 'words': [['hi']], 'flash': 'x', 'duration': 'abc', 'banner': [1], 'glossary': ['a'],
                           'headlines': [{'label': 'A', 'big': 'B', 'big_t': 1}], 'scenes': [{'t1': 2}]})
        code, err, path = self.run_job(text)
        self.assertEqual(code, 2)
        self.assertIn(f'--job {path} cannot be used for the timeline Doc: headlines[0] has no label_t; scenes[0] has no t0; banner must be', err)
        self.assertIn('(and 2 more)', err)   # seven problems: the first five are shown, not the words and glossary ones
        self.assertNotIn('words[0]', err); self.assertNotIn('glossary must be', err)
        self.assertFalse(os.path.exists(self.out))

    def test_one_problem_is_named_without_a_count_of_more(self):
        code, err, path = self.run_job('{"template": 1, "words": [], "flash": "x"}')
        self.assertEqual(code, 2); self.assertIn("cannot be used for the timeline Doc: flash must be a list of seconds (got 'x')", err)
        self.assertNotIn('more)', err)

    def test_a_complete_job_goes_on_to_build_the_package(self):
        with self.assertRaises(self.Reached):
            self.run_job(json.dumps(JobProblems.JOB))


class TitleCheck(MainChecks):
    """--title names the Drive folder and the Docs: a blank one is refused before anything is probed, copied or created."""

    def test_an_empty_or_blank_title_stops_with_one_line_before_ffprobe_runs(self):
        for title in ('', '   ', '\t\n'):
            with self.subTest(title=title):
                code, err, calls = self.run_main(self.probe(stdout='12.5\n', code=0), '--title', title)
                self.assertEqual(code, 2); self.assertIn('--title is blank', err)
                self.assertEqual(calls, []); self.assertFalse(os.path.exists(self.out))

    def test_a_title_with_a_word_in_it_goes_on_to_build_the_package(self):
        with self.assertRaises(self.Reached):
            self.run_main(self.probe(stdout='12.5\n', code=0), '--title', '  Android Studio  ')


class TemplateOrJobCheck(MainChecks):
    """Without --job the template comes from --template (the help and the usage say so): a run with neither stops up front, it used to
    package the reel as /temp-1 and drive_publish.py then logged that template."""

    def test_a_run_with_neither_job_nor_template_is_refused_before_anything_is_probed_or_made(self):
        calls, err = [], io.StringIO()
        argv = ['reel_package.py', '--video', self.video, '--title', 'T', '--caption', os.path.join(self.dir, 'cap.txt'), '--out', self.out]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(reel_package.subprocess, 'run', lambda *a, **k: calls.append(a)), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            reel_package.main()
        self.assertEqual(cm.exception.code, 2); self.assertIn('needs --job job.json, or --template N (1-16)', err.getvalue())
        self.assertEqual(calls, []); self.assertFalse(os.path.exists(self.out))

    def test_a_template_alone_goes_on_to_build_the_package(self):
        with self.assertRaises(self.Reached):
            self.run_main(self.probe(stdout='12.5\n', code=0), '--template', '3')


class TextInputCheck(MainChecks):
    """--caption and --qc are read as UTF-8 before anything is copied: a file saved as UTF-16 or Latin-1 is named, not a traceback."""

    def test_a_caption_saved_as_utf_16_stops_before_anything_is_copied(self):
        cap = os.path.join(self.dir, 'cap.txt')
        with open(cap, 'wb') as f: f.write('a caption'.encode('utf-16'))   # what Notepad's "Unicode" writes
        code, err, _ = self.run_main(self.probe(stdout='12.5\n', code=0))
        self.assertEqual(code, 2); self.assertIn(f'--caption {cap} cannot be read as UTF-8 text', err)
        self.assertFalse(os.path.exists(self.out))

    def test_a_qc_report_that_is_not_utf_8_stops_before_anything_is_copied(self):
        qc = os.path.join(self.dir, 'qc.md')
        with open(qc, 'wb') as f: f.write(b'| check | result |\n| caf\xe9 | ok |\n')
        code, err, _ = self.run_main(self.probe(stdout='12.5\n', code=0), '--qc', qc)
        self.assertEqual(code, 2); self.assertIn(f'--qc {qc} cannot be read as UTF-8 text', err)
        self.assertFalse(os.path.exists(self.out))

    def test_utf_8_text_with_kannada_goes_on_to_build_the_package(self):
        cap = os.path.join(self.dir, 'cap.txt'); _write(cap, 'ಕನ್ನಡ caption'); qc = os.path.join(self.dir, 'qc.md'); _write(qc, '| a | ok |\n')
        with self.assertRaises(self.Reached):
            self.run_main(self.probe(stdout='12.5\n', code=0), '--qc', qc)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs ffmpeg and ffprobe')
class CoverFormat(unittest.TestCase):
    """The whole script on a 1 s clip: whatever format --thumb is in, <slug>_thumbnail.jpg and the grid copy are JPEG files, as the manifest says."""

    def run_script(self, cover_name, fmt):
        from PIL import Image
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); d = tmp.name
        video = os.path.join(d, 'reel.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=1080x1920:r=30:d=1', '-pix_fmt', 'yuv420p', video], check=True)
        cover = os.path.join(d, cover_name); Image.new('RGB', (1080, 1920), (200, 30, 30)).save(cover, fmt)
        _write(os.path.join(d, 'cap.txt'), 'a caption')
        r = subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'tools', 'reel_package.py'), '--video', video, '--template', '2', '--title', 'Cover test',
                            '--caption', os.path.join(d, 'cap.txt'), '--thumb', cover, '--out', os.path.join(d, 'pkg')], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = []
        for name in ('cover_test_thumbnail.jpg', 'cover_test_thumbnail_grid.jpg'):
            with Image.open(os.path.join(d, 'pkg', name)) as im: out.append((im.format, im.size))
        with open(cover, 'rb') as f1, open(os.path.join(d, 'pkg', 'cover_test_thumbnail.jpg'), 'rb') as f2: self.same_bytes = f1.read() == f2.read()
        return out

    def test_a_png_cover_is_converted_to_jpeg_not_copied_under_a_jpg_name(self):
        self.assertEqual(self.run_script('cover.png', 'PNG'), [('JPEG', (1080, 1920)), ('JPEG', (1080, 1440))])   # the first was 'PNG'
        self.assertFalse(self.same_bytes)

    def test_a_jpeg_cover_is_copied_byte_for_byte(self):
        self.assertEqual(self.run_script('cover.jpg', 'JPEG'), [('JPEG', (1080, 1920)), ('JPEG', (1080, 1440))])
        self.assertTrue(self.same_bytes)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs ffmpeg and ffprobe')
class NoJob(unittest.TestCase):
    """The whole script on a 1 s clip with --template and no --job: the reel has no known hook, so none is recorded."""

    def test_the_manifest_records_no_hook_and_the_docs_show_a_question_mark(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); d = tmp.name
        video = os.path.join(d, 'reel.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=1080x1920:r=30:d=1', '-pix_fmt', 'yuv420p', video], check=True)
        _write(os.path.join(d, 'cap.txt'), 'a caption')
        r = subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'tools', 'reel_package.py'), '--video', video, '--template', '2', '--title', 'No job',
                            '--caption', os.path.join(d, 'cap.txt'), '--out', os.path.join(d, 'pkg')], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(d, 'pkg', 'manifest.json'), encoding='utf-8') as f: man = json.load(f)
        self.assertIsNone(man['hook'])                  # was '?', which memory.recent_hooks() then counted as one of the last five hooks
        self.assertIn('<th>hook</th><td>?</td>', _read(os.path.join(d, 'pkg', 'caption.html')))
        self.assertIn('?</td>', _read(os.path.join(d, 'pkg', 'timeline.html')))


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs ffmpeg and ffprobe')
class ThumbTimeNote(unittest.TestCase):
    """The whole script on a 1 s clip: a --thumb-t past the end is clamped to 0.1 s before the end, and says so on stderr (the default time is clamped without a note)."""

    def run_script(self, *extra):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); d = tmp.name
        video = os.path.join(d, 'reel.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=1080x1920:r=30:d=1', '-pix_fmt', 'yuv420p', video], check=True)
        _write(os.path.join(d, 'cap.txt'), 'a caption')
        r = subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'tools', 'reel_package.py'), '--video', video, '--template', '2', '--title', 'Thumb time',
                            '--caption', os.path.join(d, 'cap.txt'), '--out', os.path.join(d, 'pkg'), *extra], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(d, 'pkg', 'thumb_time_thumbnail.jpg')))       # the package is still built
        return r.stderr

    def test_a_thumb_t_past_the_end_says_which_frame_the_cover_is(self):
        err = self.run_script('--thumb-t', '5')
        self.assertIn('note: --thumb-t 5 s is past the end of the 1.00 s reel', err); self.assertIn('its frame at 0.90 s', err)

    def test_a_thumb_t_inside_the_reel_and_the_default_time_print_no_note(self):
        self.assertNotIn('note:', self.run_script('--thumb-t', '0.5'))
        self.assertNotIn('note:', self.run_script())


class SameFileCheck(MainChecks):
    """An input that is already the file the package would write is refused before anything is copied."""

    def test_video_thumb_or_qc_already_at_their_place_in_out_stop_up_front(self):
        from PIL import Image
        os.makedirs(self.out)
        for flag, name in (('video', 't_60fps.mp4'), ('thumb', 't_thumbnail.jpg'), ('qc', 'qc_report.md')):
            with self.subTest(flag=flag):
                path = os.path.join(self.out, name)
                if flag == 'thumb': Image.new('RGB', (1080, 1920)).save(path)
                else: _write(path, 'x')
                code, err, _ = self.run_main(self.probe(stdout='12.5\n', code=0), f'--{flag}', path)   # a repeated --video replaces the first one
                self.assertEqual(code, 2); self.assertIn(f'--{flag} {path} is the file the package itself writes in --out', err)
                os.remove(path)

    def test_a_qc_report_from_another_folder_is_fine_even_when_out_already_has_one(self):
        os.makedirs(self.out); _write(os.path.join(self.out, 'qc_report.md'), 'old')
        qc = os.path.join(self.dir, 'qc_report.md'); _write(qc, 'new')
        with self.assertRaises(self.Reached):
            self.run_main(self.probe(stdout='12.5\n', code=0), '--qc', qc)


class OutCheck(MainChecks):
    """An --out that is a file, or sits under one, is refused before anything is copied."""

    def test_an_out_that_is_a_file_or_under_a_file_is_one_usage_line_and_nothing_is_copied(self):
        _write(self.out, 'a file where the folder should be')
        for out in (self.out, os.path.join(self.out, 'sub')):
            with self.subTest(out=out):
                self.out = out
                code, err, _ = self.run_main(self.probe(stdout='12.5\n', code=0))   # Reached (the copy) would escape as an exception
                self.assertEqual(code, 2); self.assertIn('is not a folder I can write the package into', err)


class FileHelpers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name

    def test_write_then_read_gives_the_same_text(self):
        p = os.path.join(self.dir, 'caption.txt')
        _write(p, KANNADA)
        self.assertEqual(_read(p), KANNADA)

    def test_the_file_on_disk_is_utf_8(self):
        p = os.path.join(self.dir, 'caption.txt')
        _write(p, KANNADA)
        with open(p, 'rb') as f: self.assertEqual(f.read(), KANNADA.encode('utf-8'))

    def test_write_replaces_what_was_there(self):
        p = os.path.join(self.dir, 'a.txt')
        _write(p, 'a longer first version'); _write(p, 'short')
        self.assertEqual(_read(p), 'short')

    def test_load_json_reads_kannada_text(self):
        p = os.path.join(self.dir, 'job.json')
        with open(p, 'w', encoding='utf-8') as f: json.dump({'title': KANNADA}, f, ensure_ascii=False)
        self.assertEqual(_load_json(p), {'title': KANNADA})

    def test_reading_and_writing_leave_no_open_file_behind(self):
        # Every file the helpers open is kept here, so a leak shows as a file still open. (A ResourceWarning turned into an error inside
        # gc.collect() only prints "Exception ignored in ..." and never fails the test: the old version passed on leaking code.)
        p = os.path.join(self.dir, 'x.json')
        opened, real_open = [], open
        def spy(*a, **k):
            f = real_open(*a, **k); opened.append(f); return f
        with mock.patch('builtins.open', spy):
            _write(p, '{"a": 1}'); _read(p); _load_json(p)
        still_open = [f.name for f in opened if not f.closed]
        for f in opened: f.close()
        self.assertEqual(len(opened), 3)
        self.assertEqual(still_open, [])

    def test_a_missing_file_is_a_file_not_found_error(self):
        for fn in (_read, _load_json):
            with self.assertRaises(FileNotFoundError):
                fn(os.path.join(self.dir, 'nope'))

    def test_the_round_trip_works_when_the_platform_default_encoding_is_ascii(self):
        """A child Python started with an ASCII default encoding: _write and _read must still carry Kannada."""
        p = os.path.join(self.dir, 'child.txt')
        code = ('import sys; sys.path[:0] = [%a, %a]; from reel_package import _read, _write; '       # %a: ASCII-only source for the child
                '_write(%a, %a); assert _read(%a) == %a' % (os.path.join(ROOT, 'engine'), os.path.join(ROOT, 'tools'), p, KANNADA, p, KANNADA))
        env = dict(os.environ, LC_ALL='C', PYTHONCOERCECLOCALE='0', PYTHONUTF8='0')
        r = subprocess.run([sys.executable, '-X', 'utf8=0', '-c', code], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(p, 'rb') as f: self.assertEqual(f.read(), KANNADA.encode('utf-8'))


if __name__ == '__main__':
    unittest.main()
