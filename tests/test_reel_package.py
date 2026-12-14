"""Tests for the pure helpers in tools/reel_package.py: the slug that names every file in the package, the --date that
names the Drive day folder, the m:ss.cc times in the timeline Doc, the caption checks in the caption Doc, and the QC
table copied from qc_report.md into the timeline Doc, and the UTF-8 file helpers (_read, _write, _load_json).

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only the standard library (reel_package.py imports engine/templates.py, which is plain Python): no fonts,
media, ffmpeg or Drive, and nothing is written to disk except a few files in a temporary folder.
"""
import argparse, json, os, re, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from reel_package import slugify, iso_date, fmt, caption_html, qc_html, timeline_html, _read, _write, _load_json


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


KANNADA = '\u0cb9\u0cc7\u0c97\u0cc6 \u0c87\u0ca6\u0cc6 \u2014 \u2705'     # Kannada, an em dash and an emoji: the characters a caption can hold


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
        import gc, warnings
        p = os.path.join(self.dir, 'x.json')
        with warnings.catch_warnings():
            warnings.simplefilter('error', ResourceWarning)
            _write(p, '{"a": 1}'); _read(p); _load_json(p)
            gc.collect()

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
