"""Tests for the pure helpers in tools/reel_package.py: the slug that names every file in the package, the --date that
names the Drive day folder, the m:ss.cc times in the timeline Doc, the caption checks in the caption Doc, and the QC
table copied from qc_report.md into the timeline Doc.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only the standard library (reel_package.py imports engine/templates.py, which is plain Python): no fonts,
media, ffmpeg or Drive, and nothing is written to disk.
"""
import argparse, os, re, sys, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from reel_package import slugify, iso_date, fmt, caption_html, qc_html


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


if __name__ == '__main__':
    unittest.main()
