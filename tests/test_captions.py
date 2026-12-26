"""Tests for the pure caption helpers in engine/captions.py: chunking, Kannada phrase timing, glossary fixes, SRT export,
font lookup and caching, which chunk is on screen at a time, the two layer builders (karaoke and chip text) and where a caption
layer lands on the canvas.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need only what captions.py already imports (NumPy + Pillow): no fonts, media, models or ffmpeg. The layer builders are run
with Pillow's built-in font at the size asked for (Pillow 10.1 or newer; those tests are skipped on older versions). The rules they
pin down are the caption rules in AGENTS.md / SKILL.md: one line of at most 5 words and 30 characters, never on screen before the
word is spoken, ASR spellings fixed from the reel's glossary.
"""
import json, os, sys, tempfile, unittest
from unittest import mock

import numpy as np
from PIL import ImageFont

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import captions
from captions import chunk_words, phrases_to_chunks, write_srt, apply_glossary, pick_key, CaptionTrack, SAFE, _clean, _find, _over

DAY4 = os.path.join(ROOT, 'examples', 'day4_android_studio')


def load(name):
    with open(os.path.join(DAY4, name), encoding='utf-8') as f:
        return json.load(f)


def day4_words():
    return [tuple(w) for w in load('words_en.json')]


def even(words, step=0.2, start=0.0):
    """['a', 'b'] -> [('a', 0.0, 0.2), ('b', 0.2, 0.4)]: back-to-back words, no pauses."""
    return [(w, start + i * step, start + (i + 1) * step) for i, w in enumerate(words)]


class ChunkWords(unittest.TestCase):
    def test_day4_transcript_keeps_the_one_line_limits(self):
        chunks = chunk_words(day4_words())
        self.assertGreater(len(chunks), 10)
        for c in chunks:
            self.assertLessEqual(len(c['words']), 5, c['text'])
            self.assertLessEqual(len(c['text']), 30, c['text'])

    def test_day4_transcript_loses_no_words(self):
        words = day4_words()
        chunks = chunk_words(words)
        self.assertEqual(' '.join(c['text'] for c in chunks), ' '.join(w[0].strip() for w in words if w[0].strip()))

    def test_caption_never_starts_before_its_first_word(self):
        chunks = chunk_words(day4_words())
        for c in chunks:
            self.assertEqual(c['start'], c['words'][0][1], c['text'])
        for a, b in zip(chunks, chunks[1:]):          # and never overlaps the next caption
            self.assertLessEqual(a['end'], b['start'] + 1e-9, (a['text'], b['text']))

    def test_breaks_after_punctuation(self):
        chunks = chunk_words(even(['It', 'is', 'stable.', 'Try', 'it', 'today']))
        self.assertEqual([c['text'] for c in chunks], ['It is stable.', 'Try it today'])

    def test_breaks_on_a_pause(self):
        words = [('one', 0.0, 0.2), ('two', 0.2, 0.4), ('three', 0.7, 0.9)]     # 0.3 s pause before "three"
        self.assertEqual([c['text'] for c in chunk_words(words)], ['one two', 'three'])

    def test_trailing_function_word_moves_to_the_next_line(self):
        words = even(['Claude', 'works', 'inside', 'the', 'Android', 'Studio', 'editor'])
        self.assertEqual([c['text'] for c in chunk_words(words, max_words=4)],
                         ['Claude works inside', 'the Android Studio editor'])

    def test_short_caption_is_held_but_never_past_the_next_one(self):
        far = chunk_words([('Wow.', 0.0, 0.1), ('Next', 1.0, 1.2), ('line', 1.2, 1.4)])
        self.assertAlmostEqual(far[0]['end'], 0.45)       # held for min_dur so it does not flicker
        near = chunk_words([('Wow.', 0.0, 0.1), ('Next', 0.3, 0.5), ('line', 0.5, 0.7)])
        self.assertAlmostEqual(near[0]['end'], 0.3)       # the next caption starts first, so the hold stops there

    def test_blank_words_are_skipped(self):
        chunks = chunk_words([('Hello', 0.0, 0.2), ('  ', 0.2, 0.3), ('there', 0.3, 0.5)])
        self.assertEqual([c['text'] for c in chunks], ['Hello there'])

    # where exactly a line breaks: the limits are "at most 5 words", "at most 30 characters" and "a pause of 0.25 s or more"
    def test_a_line_of_exactly_30_characters_stays_whole_and_31_breaks(self):
        self.assertEqual([c['text'] for c in chunk_words(even(['a' * 14, 'b' * 15]))], ['a' * 14 + ' ' + 'b' * 15])
        self.assertEqual([c['text'] for c in chunk_words(even(['a' * 14, 'b' * 16]))], ['a' * 14, 'b' * 16])

    def test_a_line_of_exactly_5_words_stays_whole_and_the_sixth_word_starts_the_next(self):
        five = ['one', 'two', 'three', 'four', 'five']
        self.assertEqual([c['text'] for c in chunk_words(even(five))], ['one two three four five'])
        self.assertEqual([c['text'] for c in chunk_words(even(five + ['six']))], ['one two three four five', 'six'])

    def test_a_pause_of_exactly_gap_breaks_the_line_and_a_shorter_one_does_not(self):
        self.assertEqual([c['text'] for c in chunk_words([('one', 0.0, 0.25), ('two', 0.5, 0.75)])], ['one', 'two'])      # 0.25 s: both are exact in binary
        self.assertEqual([c['text'] for c in chunk_words([('one', 0.0, 0.25), ('two', 0.49, 0.75)])], ['one two'])         # 0.24 s
        self.assertEqual([c['text'] for c in chunk_words([('one', 0.0, 0.25), ('two', 0.75, 1.0)], gap=0.5)], ['one', 'two'])

    def test_a_number_at_the_end_of_a_full_line_goes_down_with_the_word_it_belongs_to(self):
        self.assertEqual([c['text'] for c in chunk_words(even(['We', 'pay', '$5', 'dollars']), max_words=3)], ['We pay', '$5 dollars'])
        self.assertEqual([c['text'] for c in chunk_words(even(['It', 'costs', 'about', '5', 'dollars', 'per', 'month', 'now']))],
                         ['It costs about 5 dollars', 'per month now'])

    def test_two_capitalised_words_such_as_a_product_name_are_not_split_over_two_lines(self):
        self.assertEqual([c['text'] for c in chunk_words(even(['Open', 'Android', 'Studio', 'now', 'please', 'today']), max_words=2)],
                         ['Open', 'Android Studio', 'now please', 'today'])

    def test_a_function_word_is_not_carried_over_when_it_is_the_only_word_on_the_line_or_a_pause_ends_the_line(self):
        self.assertEqual([c['text'] for c in chunk_words(even(['the', 'Android', 'Studio']), max_words=1)], ['the', 'Android', 'Studio'])
        self.assertEqual([c['text'] for c in chunk_words([('one', 0.0, 0.2), ('two', 0.2, 0.4), ('the', 0.4, 0.6), ('big', 0.9, 1.1)])],
                         ['one two the', 'big'])      # a real pause is a natural place to break, even after "the"


class PhrasesToChunks(unittest.TestCase):
    PHRASE = ('ಕ್ಲಿಂಗ್ 4.0', 'Kling 4.0 makes one 30 second video in a single take', 10.0, 14.0)

    def test_english_stays_inside_the_kannada_span(self):
        chunks = phrases_to_chunks([self.PHRASE])
        self.assertEqual(chunks[0]['start'], 10.0)        # never early
        self.assertAlmostEqual(chunks[-1]['words'][-1][2], 14.0)
        for c in chunks:
            self.assertGreaterEqual(c['start'], 10.0)
            self.assertLessEqual(c['end'], 14.0 + 1e-9)
            self.assertLessEqual(len(c['words']), 5, c['text'])
            self.assertLessEqual(len(c['text']), 30, c['text'])

    def test_english_text_is_kept_whole(self):
        chunks = phrases_to_chunks([self.PHRASE])
        self.assertEqual(' '.join(c['text'] for c in chunks), self.PHRASE[1])


class Glossary(unittest.TestCase):
    def setUp(self):
        self.glossary = load('glossary.json')

    def test_day4_glossary_fixes_asr_spellings(self):
        chunks = chunk_words([('Juni', 0.0, 0.3), ('and', 0.3, 0.4), ('Anti', 0.4, 0.6), ('-Gravity', 0.6, 1.0)])
        fixed = apply_glossary(chunks, self.glossary)[0]
        self.assertEqual(fixed['text'], 'Junie and Antigravity')
        self.assertEqual([w[0] for w in fixed['words']], ['Junie', 'and', 'Antigravity'])
        self.assertEqual(fixed['words'][0][1], 0.0)       # merged tokens are spread over the same span
        self.assertAlmostEqual(fixed['words'][-1][2], 1.0)

    def test_only_whole_words_are_replaced(self):
        chunks = apply_glossary(chunk_words(even(['Junior', 'devs'])), self.glossary)
        self.assertEqual(chunks[0]['text'], 'Junior devs')

    def test_a_word_replaced_one_for_one_keeps_its_own_start_and_end(self):
        chunk = chunk_words([('I', 0.0, 0.1), ('use', 0.1, 0.3), ('Cling', 0.3, 0.9), ('now', 0.9, 1.0)])
        fixed = apply_glossary(chunk, {'cling': 'Kling'})[0]
        self.assertEqual(fixed['words'], [('I', 0.0, 0.1), ('use', 0.1, 0.3), ('Kling', 0.3, 0.9), ('now', 0.9, 1.0)])   # timings are not spread over the chunk
        self.assertEqual(fixed['text'], 'I use Kling now')

    def test_the_match_ignores_case_and_the_glossary_spelling_wins(self):
        fixed = apply_glossary(chunk_words(even(['I', 'use', 'CLING', 'now'])), {'Cling': 'Kling'})[0]
        self.assertEqual(fixed['text'], 'I use Kling now')

    def test_the_longest_key_is_tried_first_so_a_phrase_beats_the_word_inside_it(self):
        words = [('I', 0.0, 0.1), ('use', 0.1, 0.3), ('Juni', 0.3, 0.6), ('AI', 0.6, 0.9)]
        self.assertEqual(apply_glossary(chunk_words(words), {'juni': 'Junie', 'juni ai': 'JuniAI'})[0]['text'], 'I use JuniAI')
        self.assertEqual(apply_glossary(chunk_words(words), {'juni': 'Junie'})[0]['text'], 'I use Junie AI')

    def test_a_chunk_with_no_match_is_left_exactly_as_it_was(self):
        chunk = chunk_words(even(['nothing', 'to', 'fix']))
        before = json.dumps(chunk)
        self.assertEqual(json.dumps(apply_glossary(chunk, {'cling': 'Kling'})), before)


class Srt(unittest.TestCase):
    def write(self, chunks):
        fd, path = tempfile.mkstemp(suffix='.srt'); os.close(fd)
        self.addCleanup(os.remove, path)
        write_srt(chunks, path)
        return path

    def test_timestamps_and_layout(self):
        path = self.write([{'start': 0.9996, 'end': 3661.5, 'text': 'Bring Your Own Agent,'}])
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), '1\n00:00:01,000 --> 01:01:01,500\nBring Your Own Agent\n\n')

    def test_day4_srt_passes_the_qc_caption_check(self):
        from qc_audit import srt_check                    # the check tools/qc_audit.py runs on a delivery
        chunks = chunk_words(day4_words())
        cues, long_lines = srt_check(self.write(chunks))
        self.assertEqual((cues, long_lines), (len(chunks), 0))


class Clean(unittest.TestCase):
    """_clean: the text of a caption word, with the pause punctuation the ASR leaves on it taken off."""

    def test_strips_spaces_commas_full_stops_semicolons_and_colons_at_both_ends(self):
        self.assertEqual(_clean(' , Hello world.; '), 'Hello world')
        self.assertEqual(_clean(':;. ,'), '')

    def test_question_and_exclamation_marks_and_ellipses_stay(self):
        self.assertEqual(_clean('what?!'), 'what?!')
        self.assertEqual(_clean(' wait\u2026 '), 'wait\u2026')

    def test_only_the_ends_are_cleaned(self):
        self.assertEqual(_clean('a, b'), 'a, b')

    def test_upper_is_for_chip_captions(self):
        self.assertEqual(_clean('...why...', upper=True), 'WHY')
        self.assertEqual(_clean('free?', upper=True), 'FREE?')
        self.assertEqual(_clean(''), '')


class PickKey(unittest.TestCase):
    """pick_key: which word of a chip caption gets the red box. These cases hold whatever the exact word-hint pattern is."""

    def test_nothing_to_choose_from_gives_the_first_index(self):
        self.assertEqual(pick_key([]), 0)
        self.assertEqual(pick_key(['SAVE']), 0)

    def test_the_longest_plain_word_wins(self):
        self.assertEqual(pick_key(['make', 'cinematic', 'reels']), 1)

    def test_a_digit_beats_short_words(self):
        self.assertEqual(pick_key(['a', '4', 'to']), 1)

    def test_a_capital_letter_breaks_a_tie_in_length(self):
        self.assertEqual(pick_key(['made', 'Code']), 1)

    def test_equal_scores_keep_the_first_word(self):
        self.assertEqual(pick_key(['aaa', 'bbb']), 0)


class FindFont(unittest.TestCase):
    """_find: the first font folder that has the file wins; a miss names the file and the folders searched."""

    def test_first_folder_with_the_file_wins(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for d in (a, b):
                open(os.path.join(d, 'F.ttf'), 'w').close()
            open(os.path.join(b, 'Only_b.ttf'), 'w').close()
            with mock.patch.object(captions, 'FONT_DIRS', [a, b]):
                self.assertEqual(_find('F.ttf'), os.path.join(a, 'F.ttf'))
                self.assertEqual(_find('Only_b.ttf'), os.path.join(b, 'Only_b.ttf'))

    def test_an_empty_folder_entry_is_not_the_current_folder(self):
        # an unset folder (such as a missing environment variable) is '' in FONT_DIRS; joined with the file name it would
        # find a font that happens to sit in the working folder
        with tempfile.TemporaryDirectory() as here, tempfile.TemporaryDirectory() as a:
            open(os.path.join(here, 'F.ttf'), 'w').close()
            open(os.path.join(a, 'F.ttf'), 'w').close()
            old = os.getcwd(); self.addCleanup(os.chdir, old); os.chdir(here)
            with mock.patch.object(captions, 'FONT_DIRS', ['', a]):
                self.assertEqual(_find('F.ttf'), os.path.join(a, 'F.ttf'))

    def test_missing_font_names_the_file_and_the_folders(self):
        with tempfile.TemporaryDirectory() as a:
            with mock.patch.object(captions, 'FONT_DIRS', [a]):
                with self.assertRaises(FileNotFoundError) as cm:
                    _find('Nope.ttf')
            self.assertIn('Nope.ttf', str(cm.exception))
            self.assertIn(a, str(cm.exception))


class FontCache(unittest.TestCase):
    """font(weight, size, italic): one Inter Tight file per style, the weight set on its variable axis, and each font loaded once."""

    def setUp(self):
        self.loaded, self.weights = [], []
        def truetype(path, size):
            self.loaded.append((path, size))
            return mock.Mock(set_variation_by_axes=self.weights.append)
        for target, name, value in ((captions, '_fc', {}), (captions, '_find', lambda name: name), (captions.ImageFont, 'truetype', truetype)):
            patch = mock.patch.object(target, name, value)
            patch.start(); self.addCleanup(patch.stop)

    def test_italic_picks_the_italic_file_and_the_weight_goes_to_the_axis(self):
        captions.font(700, 44, False); captions.font(800, 50, True)
        self.assertEqual(self.loaded, [('InterTight%5Bwght%5D.ttf', 44), ('InterTight-Italic%5Bwght%5D.ttf', 50)])
        self.assertEqual(self.weights, [[700], [800]])

    def test_a_style_is_loaded_once_and_any_other_weight_size_or_slant_is_another_font(self):
        first = captions.font(700, 44, False)
        self.assertIs(captions.font(700, 44, False), first)
        for other in ((800, 44, False), (700, 45, False), (700, 44, True)):
            self.assertIsNot(captions.font(*other), first)
        self.assertEqual(len(self.loaded), 4)

    def test_a_file_without_a_weight_axis_is_used_as_it_is(self):
        static = mock.Mock()
        static.set_variation_by_axes.side_effect = OSError('invalid argument')
        with mock.patch.object(captions.ImageFont, 'truetype', return_value=static):
            self.assertIs(captions.font(700, 44, False), static)


class CaptionTrackAt(unittest.TestCase):
    """CaptionTrack.at(t) is the lookup draw() starts from; it needs no font, so the tracks here hold bare chunks."""
    CHUNKS = [{'start': 1.0, 'end': 2.0, 'text': 'one'}, {'start': 2.0, 'end': 3.0, 'text': 'two'},
              {'start': 4.0, 'end': 5.0, 'text': 'three'}]

    def test_a_chunk_is_on_screen_from_its_start_up_to_but_not_including_its_end(self):
        track = CaptionTrack(self.CHUNKS)
        self.assertEqual(track.at(1.0)['text'], 'one')
        self.assertEqual(track.at(1.999)['text'], 'one')
        self.assertEqual(track.at(2.0)['text'], 'two')       # back-to-back chunks: the second takes over at the shared time

    def test_nothing_before_the_first_between_chunks_or_after_the_last(self):
        track = CaptionTrack(self.CHUNKS)
        for t in (0.0, 0.999, 3.0, 3.5, 5.0, 60.0):
            with self.subTest(t=t):
                self.assertIsNone(track.at(t))

    def test_a_hidden_span_blanks_the_captions_inside_it_only(self):
        track = CaptionTrack(self.CHUNKS, hidden=[(1.5, 2.5)])
        self.assertEqual(track.at(1.4)['text'], 'one')
        self.assertIsNone(track.at(1.5))
        self.assertIsNone(track.at(2.4))
        self.assertEqual(track.at(2.5)['text'], 'two')       # the span is also half-open: it ends before 2.5

    def test_no_chunks_means_no_captions(self):
        self.assertIsNone(CaptionTrack([]).at(1.0))


class CaptionTrackDraw(unittest.TestCase):
    """CaptionTrack.draw(): which box it returns and when it refuses to draw. The two layer builders need the fonts, so they are
    replaced by one that returns a flat 100 x 20 px layer and records what it was asked for."""
    CHUNK = {'start': 1.0, 'end': 3.0, 'text': 'save this now', 'words': [('save', 1.0, 1.4), ('this', 1.4, 1.8), ('now', 1.8, 2.2)]}

    def setUp(self):
        self.calls = []
        def fake(kind):
            def build(words, which, *rest):
                self.calls.append((kind, list(words), which)); lay = np.zeros((20, 100, 4), np.float32); lay[..., 3] = 1.0
                return lay
            return build
        for name, kind in (('_layer_karaoke', 'karaoke'), ('_layer_chip', 'chip')):
            p = mock.patch.object(captions, name, fake(kind)); p.start(); self.addCleanup(p.stop)
        self.canvas = np.zeros((1920, 1080, 3), np.float32)

    def test_no_caption_at_that_time_gives_none_and_no_box(self):
        track = CaptionTrack([self.CHUNK])
        self.assertIsNone(track.draw(self.canvas, 0.5)); self.assertEqual(track.boxes, []); self.assertEqual(self.calls, [])

    def test_the_box_is_returned_and_kept_in_boxes(self):
        track = CaptionTrack([self.CHUNK], y_bottom=1200, cx=512)
        box = track.draw(self.canvas, 1.5)
        self.assertEqual(box, (462, 1180, 562, 1200)); self.assertEqual(track.boxes, [box])

    def test_karaoke_marks_the_last_word_that_has_started(self):
        track = CaptionTrack([self.CHUNK])
        for t, active in ((1.0, 0), (1.5, 1), (2.0, 2)):
            track.draw(self.canvas, t); self.assertEqual(self.calls[-1], ('karaoke', ['save', 'this', 'now'], active), t)

    # The caption box is (462, 1180, 562, 1200). Each box in CLEAR shares an edge with it (above, below, left, right) and is no
    # problem; each in HIT reaches 1 px further and is.
    CLEAR = [(0, 1100, 1080, 1180), (0, 1200, 1080, 1300), (0, 1100, 462, 1300), (562, 1100, 1080, 1300)]
    HIT = [(0, 1100, 1080, 1181), (0, 1199, 1080, 1300), (0, 1100, 463, 1300), (561, 1100, 1080, 1300)]

    def test_a_box_that_overlaps_the_face_box_raises_one_that_only_touches_it_does_not(self):
        for box in self.CLEAR:
            with self.subTest(clear=box): CaptionTrack([self.CHUNK], y_bottom=1200, face_box=box).draw(self.canvas, 1.5)
        for box in self.HIT:
            with self.subTest(hit=box), self.assertRaisesRegex(ValueError, 'overlaps the face box'):
                CaptionTrack([self.CHUNK], y_bottom=1200, face_box=box).draw(self.canvas, 1.5)

    def test_an_avoid_band_works_the_same_way_and_any_one_of_several_can_raise(self):
        for box in self.CLEAR:
            with self.subTest(clear=box): CaptionTrack([self.CHUNK], y_bottom=1200, avoid=[box]).draw(self.canvas, 1.5)
        for box in self.HIT:
            with self.subTest(hit=box), self.assertRaisesRegex(ValueError, 'overlaps'):
                CaptionTrack([self.CHUNK], y_bottom=1200, avoid=[self.CLEAR[0], box]).draw(self.canvas, 1.5)

    def test_a_chip_caption_is_upper_case_and_pops_in_three_30_fps_steps(self):
        track = CaptionTrack([self.CHUNK], mode='chip', y_bottom=1200)
        widths = [track.draw(self.canvas, 1.0 + age / 30 + 0.001)[2] - track.boxes[-1][0] for age in range(4)]
        self.assertEqual(widths, [82, 107, 100, 100])                       # 100 px layer at 0.82, 1.07, then 1.0 from the third frame on
        self.assertEqual(self.calls[0][1], ['SAVE', 'THIS', 'NOW'])

    def test_a_chip_chunk_can_name_its_own_key_word_else_pick_key_chooses(self):
        CaptionTrack([dict(self.CHUNK, key=2)], mode='chip').draw(self.canvas, 1.5)
        self.assertEqual(self.calls[-1][2], 2)
        CaptionTrack([self.CHUNK], mode='chip').draw(self.canvas, 1.5)
        self.assertEqual(self.calls[-1][2], pick_key(['SAVE', 'THIS', 'NOW']))


class LayerBuilders(unittest.TestCase):
    """_layer_karaoke() and _layer_chip(), with captions.font replaced by Pillow's built-in font at the size asked for (Pillow 10.1 or
    newer; the tests are skipped on older versions). The layouts are the real ones, so the expected sizes and word positions are worked
    out here from the font's own getlength()."""
    def setUp(self):
        try: ImageFont.load_default(size=20)
        except TypeError: self.skipTest('Pillow older than 10.1 cannot size its built-in font')
        p = mock.patch.object(captions, 'font', lambda weight, size, italic: ImageFont.load_default(size=int(size))); p.start(); self.addCleanup(p.stop)

    @staticmethod
    def solid(lay, rgb):
        """Mask of the fully opaque pixels of `lay` (floats 0..1) that are exactly `rgb` (0..255)."""
        return np.isclose(lay[..., :3], np.array(rgb) / 255, atol=1e-6).all(-1) & (lay[..., 3] > 0.999)

    def karaoke_geometry(self, words, size=44):
        """(layer shape, x of each word's left edge, each word's width) of _layer_karaoke by the layout rules: 3 px stroke, the first
        word at x 12 + 3 + 8, a space between words, 12 px of blur padding all round."""
        f = ImageFont.load_default(size=size); sp = f.getlength(' '); widths = [f.getlength(w) for w in words]
        tw = int(sum(widths) + sp * (len(words) - 1)) + 2 * 3 + 16; th = int(size * 1.45) + 2 * 3
        xs = [23 + sum(widths[:i]) + sp * i for i in range(len(words))]
        return (th + 24, tw + 24, 4), xs, widths

    def test_karaoke_layer_is_float32_rgba_between_0_and_1_of_the_size_the_layout_gives(self):
        for words, size in ((['HELLO', 'BIG', 'WORLD'], 44), (['ONE'], 44), (['HELLO', 'BIG'], 60)):
            with self.subTest(words=words, size=size):
                lay = captions._layer_karaoke(words, 0, size)
                self.assertEqual(lay.shape, self.karaoke_geometry(words, size)[0]); self.assertEqual(lay.dtype, np.float32)
                self.assertTrue(0.0 <= lay.min() and lay.max() <= 1.0)

    def test_the_default_size_is_44(self):
        self.assertEqual(captions._layer_karaoke(['HI', 'YOU'], 0).shape, self.karaoke_geometry(['HI', 'YOU'], 44)[0])

    def test_only_the_active_word_is_red_and_the_rest_are_white(self):
        words = ['HELLO', 'BIG', 'WORLD']; _, xs, widths = self.karaoke_geometry(words)
        for active in range(3):
            with self.subTest(active=active):
                lay = captions._layer_karaoke(words, active); cols = np.where(self.solid(lay, captions.RED).any(0))[0]
                self.assertTrue(len(cols))
                self.assertGreaterEqual(cols.min(), xs[active] - 3); self.assertLessEqual(cols.max(), xs[active] + widths[active] + 3)
                white = np.where(self.solid(lay, (255, 255, 255)).any(0))[0]
                self.assertTrue(len(white))
                inside = (white >= xs[active] - 3) & (white <= xs[active] + widths[active] + 3)
                self.assertFalse(inside.any(), 'white text inside the red word')

    def test_no_word_is_red_when_none_is_active(self):
        for active in (-1, 3):
            lay = captions._layer_karaoke(['HELLO', 'BIG', 'WORLD'], active)
            self.assertFalse(self.solid(lay, captions.RED).any()); self.assertTrue(self.solid(lay, (255, 255, 255)).any())

    def test_the_letters_have_a_dark_3_px_outline_and_a_soft_shadow_under_them(self):
        lay = captions._layer_karaoke(['HELLO'], 0)
        self.assertTrue(self.solid(lay, (10, 8, 10)).any())                    # the outline colour
        soft = (lay[..., 3] > 0.02) & (lay[..., 3] < 0.9); self.assertGreater(int(soft.sum()), 200)       # blurred shadow edge
        self.assertEqual(float(lay[:3, :3, 3].max()), 0.0)                      # nothing in the padding corner

    def test_more_words_make_a_wider_layer_of_the_same_height(self):
        a, b = captions._layer_karaoke(['HELLO'], 0), captions._layer_karaoke(['HELLO', 'WORLD'], 0)
        self.assertGreater(b.shape[1], a.shape[1]); self.assertEqual(b.shape[0], a.shape[0])

    def chip_geometry(self, words, size=50, track=3):
        """(layer shape, x of each word's left edge, each word's width) of _layer_chip: letters set one by one with `track` px between,
        16 px of side padding for each word's box, a space 1.2 times the font's."""
        f = ImageFont.load_default(size=size); sp = f.getlength(' ') * 1.2
        widths = [sum(f.getlength(ch) for ch in w) + track * (len(w) - 1) for w in words]
        tw = int(sum(widths) + sp * (len(words) - 1) + 2 * 16) + 20; th = int(size * 1.25 + 2 * 10)
        xs = [12 + 16 + sum(widths[:i]) + sp * i for i in range(len(words))]
        return (th + 28, tw + 24, 4), xs, widths

    def test_chip_layer_is_float32_rgba_between_0_and_1_of_the_size_the_layout_gives(self):
        for words, size, track in ((['NEW', 'FREE', 'TOOL'], 50, 3), (['NEW'], 50, 3), (['NEW', 'FREE'], 70, 3), (['NEW', 'FREE'], 50, 9)):
            with self.subTest(words=words, size=size, track=track):
                lay = captions._layer_chip(words, 0, size, track)
                self.assertEqual(lay.shape, self.chip_geometry(words, size, track)[0]); self.assertEqual(lay.dtype, np.float32)
                self.assertTrue(0.0 <= lay.min() and lay.max() <= 1.0)

    def test_the_chip_defaults_are_50_px_and_3_px_between_letters(self):
        self.assertEqual(captions._layer_chip(['NEW', 'FREE'], 1).shape, self.chip_geometry(['NEW', 'FREE'])[0])

    def test_wider_letter_spacing_makes_a_wider_layer(self):
        self.assertGreater(captions._layer_chip(['NEW', 'FREE'], 0, 50, 9).shape[1], captions._layer_chip(['NEW', 'FREE'], 0, 50, 3).shape[1])

    def test_the_key_word_sits_on_a_red_box_0_6_paddings_wider_than_it_and_the_other_words_have_no_box(self):
        words = ['NEW', 'FREE', 'TOOL']; _, xs, widths = self.chip_geometry(words)
        for key in range(3):
            with self.subTest(key=key):
                lay = captions._layer_chip(words, key); red = self.solid(lay, captions.RED); ys, cols = np.where(red)
                self.assertAlmostEqual(cols.min(), xs[key] - 16 * 0.6, delta=1.5); self.assertAlmostEqual(cols.max(), xs[key] + widths[key] + 16 * 0.6, delta=1.5)
                self.assertAlmostEqual(ys.min(), 14 + 10 - 10 * 0.6, delta=1.5); self.assertAlmostEqual(ys.max(), 14 + 10 + 50 * 1.02 + 10 * 0.6, delta=1.5)

    def test_no_box_is_drawn_when_the_key_is_not_one_of_the_words(self):
        for key in (-1, 3):
            lay = captions._layer_chip(['NEW', 'FREE', 'TOOL'], key)
            self.assertFalse(self.solid(lay, captions.RED).any()); self.assertTrue(self.solid(lay, (255, 255, 255)).any())

    def test_the_letters_are_white_on_the_red_box_and_on_the_clear_background(self):
        words = ['NEW', 'FREE', 'TOOL']; _, xs, widths = self.chip_geometry(words)
        lay = captions._layer_chip(words, 1); white = self.solid(lay, (255, 255, 255)); ys, cols = np.where(white)
        for i in range(3):                                                     # white letters in every word, the key word's included
            self.assertTrue(((cols >= xs[i]) & (cols <= xs[i] + widths[i])).any(), i)

    def test_the_box_has_a_soft_dark_shadow_down_and_to_the_right(self):
        lay = captions._layer_chip(['NEW', 'FREE'], 1); red = self.solid(lay, captions.RED); ys, xs = np.where(red)
        below = lay[ys.max() + 4, int(xs.mean()), 3]; above = lay[ys.min() - 8, int(xs.mean()), 3]
        self.assertGreater(float(below), 0.05); self.assertLess(float(above), float(below))


class Over(unittest.TestCase):
    """_over() blends an RGBA layer (floats 0..1) onto a canvas (0..255) in place and returns the box it covered."""
    @staticmethod
    def layer(w, h, rgb=(1.0, 0.0, 0.0), alpha=1.0):
        lay = np.zeros((h, w, 4), np.float32); lay[..., :3] = rgb; lay[..., 3] = alpha
        return lay

    @staticmethod
    def canvas():
        return np.zeros((1920, 1080, 3), np.float32)

    def test_the_layer_is_centred_on_cx_with_its_bottom_edge_on_y_bottom(self):
        c = self.canvas()
        box = _over(c, self.layer(100, 40), cx=500, y_bottom=600)
        self.assertEqual(box, (450, 560, 550, 600))
        self.assertTrue((c[560:600, 450:550, 0] == 255).all())
        self.assertEqual(float(c.sum()), 255.0 * 100 * 40)    # nothing outside the box was touched

    def test_a_layer_pushed_past_either_edge_stops_at_the_safe_zone_plus_12_px_of_padding(self):
        left = _over(self.canvas(), self.layer(100, 40), cx=0, y_bottom=600)
        self.assertEqual((left[0], left[2]), (SAFE[0] - 12, SAFE[0] - 12 + 100))
        right = _over(self.canvas(), self.layer(100, 40), cx=1080, y_bottom=600)
        self.assertEqual((right[0], right[2]), (SAFE[2] + 12 - 100, SAFE[2] + 12))

    def test_scale_resizes_the_layer_before_it_is_placed(self):
        box = _over(self.canvas(), self.layer(100, 40), cx=500, y_bottom=600, scale=0.5)
        self.assertEqual((box[2] - box[0], box[3] - box[1]), (50, 20))
        self.assertEqual(box[3], 600)

    def test_half_transparent_pixels_are_mixed_with_what_is_underneath(self):
        c = self.canvas(); c[...] = 100.0
        _over(c, self.layer(10, 10, rgb=(1.0, 1.0, 1.0), alpha=0.5), cx=500, y_bottom=600)
        self.assertAlmostEqual(float(c[595, 500, 0]), 100 * 0.5 + 255 * 0.5, places=3)
        self.assertEqual(float(c[0, 0, 0]), 100.0)


if __name__ == '__main__':
    unittest.main()
