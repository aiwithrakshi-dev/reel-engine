"""Tests for the pure helpers in tools/script_gen.py that turn a transcript into the draft edit plan: speech islands and
source -> reel time, token cleaning, sentence splitting, topic energy, the hook log reader and headline labels, and the
keyword picker (score_token, pick_keyword), the chest-row cards (chest_items), the draft Instagram caption (ig_caption), and the
JSON reader and the plan files (read_json, write_outputs), which must be UTF-8 whatever the platform's default encoding is, and
main's refusals of an unusable --words, --phrases or --glossary file with a good run in English and one in Kannada (--lang kn), and the
terminal review of the headlines (interactive).

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need what script_gen.py imports (NumPy, Pillow and OpenCV, through engine/captions.py and engine/hooks.py): no
fonts, media, models or ffmpeg. Nothing is rendered, and files are only written to a temporary folder.
"""
import argparse, contextlib, io, json, os, re, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from script_gen import (read_json, load_islands, to_reel, clean, sentences, detect_energy, recent_hooks, label_for, score_token, pick_keyword,
                        chest_items, ig_caption, write_outputs, build_plan, interactive, refresh_after_review, retime, headline_checks, DEVICES, DEVICE_SFX, MUSIC, HOOKS)

DAY4_ISLANDS = os.path.join(ROOT, 'examples', 'day4_android_studio', 'islands_day4.py')


def words(*spec):
    """words('Claude', 0.0, 0.3, 'is', 0.35, 0.5) -> [['Claude', 0.0, 0.3], ['is', 0.35, 0.5]] (word, start, end)."""
    return [list(spec[i:i + 3]) for i in range(0, len(spec), 3)]


def texts(sents):
    return [[w[0] for w in s] for s in sents]


def sent(text):
    """sent('Open Android Studio') -> [['Open', 0.0, 0.4], ['Android', 0.5, 0.9], ...]: one word every half second."""
    return [[w, k * 0.5, k * 0.5 + 0.4] for k, w in enumerate(text.split())]


class TempDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name

    def path(self, name, text):
        p = os.path.join(self.dir, name)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p


class Islands(TempDir):
    def test_edges_snap_outward_to_the_0_04_s_grid_and_reel_time_runs_on(self):
        isl = load_islands(self.path('isl.json', json.dumps([[1.01, 2.0], [3.5, 4.23]])))
        self.assertEqual(len(isl), 2)
        expected = [(1.00, 2.00, 0.00, 1.00), (3.48, 4.24, 1.00, 1.76)]
        for got, want in zip(isl, expected):
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w, places=6)

    def test_python_file_with_isl_reads_the_same_as_json(self):
        py = load_islands(self.path('isl.py', 'ISL = [(1.01, 2.0), (3.5, 4.23)]\n'))
        js = load_islands(self.path('isl.json', '[[1.01, 2.0], [3.5, 4.23]]'))
        self.assertEqual(py, js)

    def test_the_day4_example_islands_file_loads(self):
        isl = load_islands(DAY4_ISLANDS)
        self.assertEqual(len(isl), 11)
        self.assertEqual(isl[0][2], 0.0)
        for (a, b, r0, r1), nxt in zip(isl, isl[1:] + [None]):
            self.assertAlmostEqual(r1 - r0, b - a, places=6)          # an island keeps its length on the reel
            if nxt: self.assertAlmostEqual(nxt[2], r1, places=6)      # islands are butted: no gap on the reel

    def test_a_span_that_ends_before_it_starts_is_refused(self):
        with self.assertRaisesRegex(ValueError, r'span \(7, 5\) ends before it starts'):
            load_islands(self.path('isl.json', '[[0, 2], [7, 5], [8, 9]]'))

    def test_a_span_with_a_nan_or_infinite_time_is_refused_not_an_overflow(self):
        for text in ('[[0, Infinity]]', '[[0, 1e999]]', '[[NaN, 2]]', '[[0, NaN]]', '[[-Infinity, 2]]'):
            with self.subTest(text), self.assertRaisesRegex(ValueError, r'is not a pair of finite times'):
                load_islands(self.path('isl.json', text))

    def test_no_islands_file(self):
        self.assertIsNone(load_islands(None))
        self.assertIsNone(load_islands(''))


class ToReel(unittest.TestCase):
    ISL = [(1.0, 2.0, 0.0, 1.0), (3.48, 4.24, 1.0, 1.76)]

    def test_source_time_inside_an_island_maps_onto_the_reel(self):
        self.assertAlmostEqual(to_reel(1.5, self.ISL), 0.5)
        self.assertAlmostEqual(to_reel(3.6, self.ISL), 1.12)

    def test_island_edges_belong_to_the_island(self):
        self.assertAlmostEqual(to_reel(1.0, self.ISL), 0.0)
        self.assertAlmostEqual(to_reel(4.24, self.ISL), 1.76)

    def test_time_in_a_cut_pause_is_not_on_the_reel(self):
        self.assertIsNone(to_reel(3.0, self.ISL))
        self.assertIsNone(to_reel(0.5, self.ISL))
        self.assertIsNone(to_reel(9.0, self.ISL))

    def test_without_islands_time_is_unchanged(self):
        self.assertEqual(to_reel(7.25, None), 7.25)


class Clean(unittest.TestCase):
    def test_strips_punctuation_but_keeps_numbers_money_and_versions(self):
        self.assertEqual(clean('Studio,'), 'Studio')
        self.assertEqual(clean('"40%"'), '40%')
        self.assertEqual(clean('$20.'), '$20')
        self.assertEqual(clean('₹500!'), '₹500')
        self.assertEqual(clean('GPT-5.'), 'GPT-5')
        self.assertEqual(clean('C++'), 'C++')
        self.assertEqual(clean('4.0'), '4.0')

    def test_apostrophes_go(self):
        self.assertEqual(clean("it's"), 'its')


class Sentences(unittest.TestCase):
    W = words('Claude', 0.0, 0.3, 'is', 0.35, 0.5, 'here.', 0.55, 0.9,
              'Now', 1.0, 1.2, 'it', 1.25, 1.4, 'codes', 1.45, 1.8, 'fast', 2.5, 2.8)

    def test_split_on_end_punctuation_and_on_a_pause_over_0_45_s(self):
        self.assertEqual(texts(sentences(self.W, [])), [['Claude', 'is', 'here.'], ['Now', 'it', 'codes'], ['fast']])

    def test_a_jump_cut_between_two_words_ends_the_sentence(self):
        self.assertEqual(texts(sentences(self.W, [1.5])), [['Claude', 'is', 'here.'], ['Now', 'it'], ['codes'], ['fast']])

    def test_a_jump_cut_after_the_first_word_does_not_leave_it_alone(self):
        self.assertEqual(texts(sentences(self.W, [1.22])), texts(sentences(self.W, [])))

    def test_comment_and_its_keyword_stay_together_across_a_pause(self):
        w = words('Just', 0.0, 0.2, 'comment', 0.25, 0.5, 'BUILD', 1.2, 1.5)
        self.assertEqual(texts(sentences(w, [])), [['Just', 'comment', 'BUILD']])
        w[1][0] = 'say'
        self.assertEqual(texts(sentences(w, [])), [['Just', 'say'], ['BUILD']])

    def test_a_long_run_without_punctuation_is_cut_at_12_words(self):
        w = [[f'w{i}', i * 0.2, i * 0.2 + 0.15] for i in range(15)]
        self.assertEqual([len(s) for s in sentences(w, [])], [12, 3])

    def test_kannada_phrase_mode_ignores_jump_cuts_inside_a_phrase(self):
        self.assertEqual(texts(sentences(self.W, [1.5], phrase_mode=True)), [['Claude', 'is', 'here.'], ['Now', 'it', 'codes'], ['fast']])


class DetectEnergy(unittest.TestCase):
    def energy(self, *tokens):
        return detect_energy([[t, 0.0, 0.1] for t in tokens])

    def test_launch_words_mean_high(self):
        self.assertEqual(self.energy('Google', 'just', 'launched', 'it'), 'high')

    def test_how_to_words_mean_medium(self):
        self.assertEqual(self.energy('first', 'click', 'settings'), 'medium')

    def test_story_words_mean_calm(self):
        self.assertEqual(self.energy('remember', 'the', 'story'), 'calm')

    def test_default_is_medium(self):
        self.assertEqual(self.energy('hello', 'everyone'), 'medium')

    def test_only_the_first_40_words_count(self):
        self.assertEqual(self.energy(*(['hello'] * 40 + ['just', 'launched'])), 'medium')


class RecentHooks(TempDir):
    LOG = ('| date | reel | hook |\n|---|---|---|\n'
           '| 2026-12-01 | a | `strip_slam` |\n'
           '| 2026-11-30 | b | `not_a_hook` |\n'
           '| 2026-11-29 | c | `neg_flash`, then `red_wipe` |\n'
           'a line outside the table with `zoom_punch`\n'
           '| 2026-11-28 | d | `zoom_punch` |\n| 2026-11-27 | e | `rgb_converge` |\n'
           '| 2026-11-26 | f | `halftone_iris` |\n| 2026-11-25 | g | `slice_glitch` |\n')

    def test_newest_five_known_hooks_first_hook_per_row(self):
        log = self.path('hook_log.md', self.LOG)
        self.assertEqual(recent_hooks(log), ['strip_slam', 'neg_flash', 'zoom_punch', 'rgb_converge', 'halftone_iris'])
        self.assertEqual(recent_hooks(log, n=2), ['strip_slam', 'neg_flash'])

    def test_no_log_means_no_recent_hooks(self):
        self.assertEqual(recent_hooks(None), [])
        self.assertEqual(recent_hooks(os.path.join(tempfile.gettempdir(), 'no_such_hook_log.md')), [])


class LabelFor(unittest.TestCase):
    S = words('bring', 0, 1, 'Claude', 1, 2, 'and', 2, 3, 'Codex,', 3, 4, 'inside', 4, 5, 'Android', 5, 6, 'Studio', 6, 7)

    def test_label_is_the_four_words_before_the_keyword_in_lower_case(self):
        self.assertEqual(label_for(self.S, 5, 6), 'claude and codex inside')

    def test_keyword_at_the_start_takes_the_words_after_it(self):
        self.assertEqual(label_for(self.S, 0, 0), 'claude and codex')

    def test_label_is_at_most_28_characters(self):
        s = words('supercalifragilistic', 0, 1, 'expialidocious', 1, 2, 'word', 2, 3, 'KEY', 3, 4)
        self.assertEqual(label_for(s, 3, 3), 'supercalifragilistic expiali')


class ScoreToken(unittest.TestCase):
    def test_nothing_and_stop_words_score_minus_9(self):
        for tok in ('the', 'I', '', '...'):
            self.assertEqual(score_token(tok, 2), -9, tok)

    def test_a_digit_adds_3_5_and_money_and_versions_count_as_digits(self):
        self.assertEqual(score_token('40', 2), 3.5)
        self.assertEqual(score_token('$5', 0), 3.5)
        self.assertAlmostEqual(score_token('v2.5', 0), 4.1)   # 3.5 + 0.6 for 4 characters

    def test_a_capital_counts_only_after_the_first_word(self):
        self.assertAlmostEqual(score_token('Claude', 1), 3.6)   # 3 + 0.6
        self.assertAlmostEqual(score_token('Claude', 0), 0.6)

    def test_camel_case_and_all_caps_add_2(self):
        self.assertAlmostEqual(score_token('ChatGPT', 1), 5.6)   # 3 capital + 2 camel + 0.6
        self.assertEqual(score_token('API', 0), 2.0)

    def test_power_words_and_ui_words_add_their_own_bonus(self):
        self.assertAlmostEqual(score_token('free', 0), 3.6)       # POWER 3 + 0.6
        self.assertAlmostEqual(score_token('settings', 0), 1.1)   # 0.6 + 0.5 for a UI word

    def test_length_bonus_is_for_4_to_12_characters_and_very_long_words_are_penalised(self):
        self.assertEqual(score_token('hex', 0), 0.0)
        self.assertAlmostEqual(score_token('lowercase', 0), 0.6)
        self.assertEqual(score_token('supercalifragilistic', 1), -1.0)   # 20 characters: -1, and the capital rule does not apply


class PickKeyword(unittest.TestCase):
    def test_no_word_qualifies(self):
        self.assertIsNone(pick_keyword(sent('the and of')))
        self.assertIsNone(pick_keyword(sent('hex')))   # a score of 0 never wins

    def test_capitalised_words_grow_into_a_phrase(self):
        sc, i, j, phrase = pick_keyword(sent('Open Android Studio now'))
        self.assertEqual((i, j, phrase), (1, 2, 'Android Studio'))
        self.assertAlmostEqual(sc, 4.4)   # 3.6 for Android + 0.8 for the second word

    def test_a_number_takes_its_noun(self):
        self.assertEqual(pick_keyword(sent('I built 40 agents today'))[1:], (2, 3, '40 agents'))

    def test_two_power_words_make_a_phrase(self):
        self.assertEqual(pick_keyword(sent('free launch today'))[3], 'free launch')

    def test_the_phrase_stops_at_punctuation(self):
        self.assertEqual(pick_keyword(sent('Try Android, Studio rocks'))[3], 'Studio')   # not 'Android Studio'
        self.assertEqual(pick_keyword(sent('Try Android Studio rocks'))[3], 'Android Studio')

    def test_a_phrase_over_16_characters_falls_back_to_its_first_word(self):
        self.assertEqual(pick_keyword(sent('Say Anthropic Foundation Models'))[1:], (1, 1, 'Anthropic'))

    def test_a_word_already_used_is_pushed_down_by_2_5(self):
        s = sent('Try ChatGPT or Claude')                    # ChatGPT 5.6, Claude 3.6: a penalty of 2.5 flips them, 1.0 would not
        self.assertEqual(pick_keyword(s)[3], 'ChatGPT')
        self.assertEqual(pick_keyword(s, used=('CHATGPT',))[3], 'Claude')
        sc, i, j, phrase = pick_keyword(sent('Open Android Studio now'), used=('ANDROID',))
        self.assertEqual(phrase, 'Studio')
        self.assertAlmostEqual(sc, 4.1)

    def test_the_first_word_is_not_boosted_by_its_capital(self):
        self.assertEqual(pick_keyword(sent('Claude Code'))[3], 'Code')


class ChestItems(unittest.TestCase):
    def test_three_or_more_names_and_two_commas_give_tiles_at_their_spoken_start_up_to_four(self):
        self.assertEqual(chest_items(sent('Claude, Codex, Gemini, Grok, Cursor are here')),
                         [('tile', 'Claude', 0.0), ('tile', 'Codex', 0.5), ('tile', 'Gemini', 1.0), ('tile', 'Grok', 1.5)])

    def test_consecutive_capitalised_words_are_one_name(self):
        self.assertEqual(chest_items(sent('Claude Agent, Codex, Gemini')),
                         [('tile', 'Claude Agent', 0.0), ('tile', 'Codex', 1.0), ('tile', 'Gemini', 1.5)])

    def test_fewer_than_two_commas_or_three_names_give_no_tiles(self):
        self.assertEqual(chest_items(sent('Claude, Codex and Gemini are here')), [])
        self.assertEqual(chest_items(sent('Claude, Codex are here')), [])
        self.assertEqual(chest_items(sent('Claude Codex Gemini are here')), [])

    def test_the_word_after_not_becomes_a_struck_pill_skipping_the_article(self):
        self.assertEqual(chest_items(sent('this is not a sponsor ad')), [('struck_pill', 'sponsor', 2.0)])

    def test_the_word_after_comment_becomes_an_upper_case_cta_card_at_the_word_comment(self):
        self.assertEqual(chest_items(sent('Comment "guide" below')), [('cta_card', 'GUIDE', 0.0)])
        self.assertEqual(chest_items(sent('so please comment model now')), [('cta_card', 'MODEL', 1.0)])

    def test_nothing_special_gives_no_cards(self):
        self.assertEqual(chest_items(sent('so nothing special here')), [])


class IgCaption(unittest.TestCase):
    HEADS = [('Today Gemini 4 just launched with a free tier', 'Gemini 4'), ('It beats Claude and GPT on code tests', 'code tests'),
             ('Sources say Google changed the context window', 'window'), ('You can try it inside Android Studio today for free', 'Android Studio'),
             ('The setup takes two minutes', 'two minutes'), ('Comment MODEL for the full guide', 'MODEL')]

    def plan(self, energy='high', cta=True, n=6):
        return {'headlines': [{'sentence': s, 'big': b} for s, b in self.HEADS[:n]], 'energy': energy,
                'chest_row': ([{'type': 'tile', 'text': 'x'}, {'type': 'cta_card', 'text': 'MODEL'}] if cta else [])}

    def lines(self, **kw):
        return ig_caption(self.plan(**kw)).split('\n')

    def test_layout_is_four_caption_lines_a_blank_a_tag_line_and_the_draft_note(self):
        out = self.lines()
        self.assertEqual(out[4], '')
        self.assertTrue(out[5].startswith('#') and out[5].endswith('#aiwithrakshith'))
        self.assertTrue(out[7].startswith('(DRAFT:'))

    def test_first_line_joins_the_first_two_sentences_and_only_a_high_energy_topic_gets_the_emoji(self):
        high, calm = self.lines(energy='high'), self.lines(energy='calm')
        self.assertTrue(high[0].startswith('Today Gemini 4 just launched with a free tier It beats Claude'))
        self.assertTrue(high[0].endswith('code tests \U0001F92F'))
        self.assertFalse(calm[0].endswith('\U0001F92F'))

    def test_the_last_caption_line_uses_the_cta_keyword_or_falls_back_to_save_and_send(self):
        self.assertTrue(self.lines(cta=True)[3].startswith('Comment "MODEL" and I\'ll send it to you'))
        self.assertTrue(self.lines(cta=False)[3].startswith('Save this and send it to someone who needs it'))

    def test_the_last_line_always_carries_the_source_placeholder_and_the_not_sponsored_note(self):
        self.assertTrue(self.lines()[3].endswith('Sources: <official source> \u00b7 not sponsored'))

    def test_tags_are_four_keywords_and_the_brand_tag_unique_and_lowercase(self):
        tags = self.lines()[5].split()
        self.assertEqual(len(tags), len(set(tags)))
        self.assertEqual(len(tags), 5)             # four keyword tags and the brand tag, when there are enough keywords
        self.assertEqual(tags[-1], '#aiwithrakshith')
        self.assertTrue(all(t == t.lower() and t.startswith('#') for t in tags))

    def test_a_proper_name_inside_a_sentence_becomes_a_tag_but_a_sentence_opener_and_a_listed_word_do_not(self):
        tags = self.lines()[5].split()
        self.assertIn('#claude', tags)             # "It beats Claude and GPT"
        self.assertIn('#androidstudio', tags)      # two capitalised words, joined
        self.assertFalse(any(t.startswith('#today') for t in tags))   # "Today Gemini" opens its sentence
        self.assertNotIn('#google', tags)          # a capitalised name inside a sentence, but on the skip list
        self.assertNotIn('#40', tags)

    def test_line_two_does_not_repeat_the_second_sentence_that_line_one_already_has_when_there_are_few_headlines(self):
        # with 4 or fewer headlines the middle (sentences 3 .. n-2) is empty, and line 2 fell back to sentences 2 .. n
        for n in (3, 4):
            out = self.lines(n=n)
            self.assertEqual(out[0].count('It beats Claude'), 1); self.assertNotIn('It beats Claude', out[1], n)
            self.assertTrue(out[1].startswith('Sources say Google changed the context window'), n)
        self.assertEqual(self.lines(n=4)[1], 'Sources say Google changed the context window You can try it inside Android Studio today for free.')
        self.assertEqual(self.lines(n=5)[1], 'Sources say Google changed the context window.')        # 5 or more: the middle sentences, as always
        self.assertEqual(self.lines(n=6)[1], 'Sources say Google changed the context window You can try it inside Android Studio today for free.')

    def test_with_two_headlines_there_is_nothing_new_for_line_two_so_it_repeats_the_second(self):
        self.assertEqual(self.lines(n=2)[1], 'It beats Claude and GPT on code tests.')

    def test_with_few_keywords_the_generic_tags_fill_in(self):
        plan = {'headlines': [{'sentence': 'it is quick', 'big': 'quick'}, {'sentence': 'so is this', 'big': '2026'}], 'energy': 'medium', 'chest_row': []}
        self.assertEqual(ig_caption(plan).split('\n')[5], '#quick #aitools #ai #aiwithrakshith')


KANNADA = '\u0cb9\u0cc7\u0c97\u0cc6 \u0c87\u0ca6\u0cc6'          # "how is it" in Kannada script


class ReadJson(TempDir):
    def test_reads_utf_8_with_kannada_text(self):
        p = self.path('phrases.json', json.dumps({'words': [KANNADA]}, ensure_ascii=False))
        self.assertEqual(read_json(p), {'words': [KANNADA]})

    def test_the_file_is_closed_again(self):
        # The opened file is kept here, so a leak shows as a file still open. (A ResourceWarning turned into an error inside
        # gc.collect() only prints "Exception ignored in ..." and never fails the test: the old version passed on leaking code.)
        p = self.path('a.json', '[1, 2]')
        opened, real_open = [], open
        def spy(*a, **k):
            f = real_open(*a, **k); opened.append(f); return f
        with mock.patch('builtins.open', spy):
            self.assertEqual(read_json(p), [1, 2])
        still_open = [f.name for f in opened if not f.closed]
        for f in opened: f.close()
        self.assertEqual(len(opened), 1)
        self.assertEqual(still_open, [])

    def test_a_missing_file_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            read_json(os.path.join(self.dir, 'nope.json'))


class WriteOutputs(TempDir):
    def plan(self, text='Open Android Studio'):
        head = {'id': 'h1', 'label_t': 0.4, 'label': 'open', 'big_t': 0.9, 'big': 'Studio', 'typed_t': 0.3, 'hold': 1.2, 'ok': True, 'sentence': text}
        return {'brand': 'aiwithrakshith', 'lang': 'kn', 'end_t': 12.5, 'energy': 'medium', 'hook': 'H1', 'hook_sfx': 'whoosh',
                'music': 'bed.mp3', 'loop_tip': 'end on the first frame', 'checks': [('Hook in 3 s', True, 'ok'), ('Cutaways', False, 'too few')],
                'headlines': [head], 'chest_row': [{'t': 1.0, 'type': 'cta_card', 'text': 'MODEL', 'head': 'cta'}],
                'cutaways': [{'t0': 2.0, 't1': 3.0, 'suggest': 'screen recording'}],
                'jump_cut_devices': [{'t': 4.0, 'device': 'zoom', 'sfx': 'pop'}]}

    def chunks(self, text):
        return [{'start': 0.0, 'end': 1.5, 'text': text, 'words': []}]

    def test_writes_the_five_files_into_a_folder_it_creates(self):
        out = os.path.join(self.dir, 'new', 'plan')
        write_outputs(self.plan(), self.chunks('Open Studio'), out)
        self.assertEqual(sorted(os.listdir(out)), ['captions.srt', 'edl.csv', 'edl.json', 'instagram_caption_draft.txt', 'plan.md'])

    def test_edl_json_is_the_plan_itself_with_kannada_kept_as_text(self):
        out = os.path.join(self.dir, 'o'); plan = self.plan(KANNADA)
        write_outputs(plan, self.chunks(KANNADA), out)
        with open(os.path.join(out, 'edl.json'), 'rb') as f: raw = f.read()
        self.assertIn(KANNADA.encode('utf-8'), raw)            # written as UTF-8 text, not as \\u escapes
        self.assertEqual(json.loads(raw.decode('utf-8')), json.loads(json.dumps(plan)))

    def test_every_file_is_utf_8_and_carries_the_kannada_caption(self):
        out = os.path.join(self.dir, 'o')
        write_outputs(self.plan(KANNADA), self.chunks(KANNADA), out)
        for name in ('edl.csv', 'captions.srt', 'instagram_caption_draft.txt', 'plan.md'):
            with open(os.path.join(out, name), 'rb') as f: text = f.read().decode('utf-8')
            self.assertIn(KANNADA, text, name)

    def test_the_csv_has_the_header_then_rows_sorted_by_time(self):
        import csv
        out = os.path.join(self.dir, 'o')
        write_outputs(self.plan(), self.chunks('Open Studio'), out)
        with open(os.path.join(out, 'edl.csv'), newline='', encoding='utf-8') as f: rows = list(csv.reader(f))
        self.assertEqual(rows[0], ['t', 'type', 'text', 'detail'])
        self.assertEqual(rows[1], ['0.0', 'hook', 'H1', 'whoosh'])
        times = [float(r[0]) for r in rows[1:]]
        self.assertEqual(times, sorted(times))
        self.assertIn(['0.0', 'caption', 'Open Studio', 'until 1.50'], rows)

    def test_a_headline_that_is_too_tight_is_marked_in_the_csv_and_in_plan_md(self):
        plan = self.plan(); plan['headlines'][0]['ok'] = False
        out = os.path.join(self.dir, 'o')
        write_outputs(plan, self.chunks('x'), out)
        with open(os.path.join(out, 'edl.csv'), encoding='utf-8') as f: self.assertIn('hold 1.2 s TOO TIGHT', f.read())
        with open(os.path.join(out, 'plan.md'), encoding='utf-8') as f: self.assertIn('1.2 \u26a0', f.read())

    def test_plan_md_lists_each_check_as_pass_or_fix(self):
        out = os.path.join(self.dir, 'o')
        write_outputs(self.plan(), self.chunks('x'), out)
        with open(os.path.join(out, 'plan.md'), encoding='utf-8') as f: md = f.read()
        self.assertIn('| Hook in 3 s | PASS | ok |', md)
        self.assertIn('| Cutaways | FIX | too few |', md)
        self.assertIn('1 chunks', md)

    def test_plan_md_says_none_under_an_empty_chest_row_and_lists_the_items_otherwise(self):
        out = os.path.join(self.dir, 'o'); plan = self.plan(); plan['chest_row'] = []
        write_outputs(plan, self.chunks('x'), out)
        with open(os.path.join(out, 'plan.md'), encoding='utf-8') as f: md = f.read()
        self.assertIn('## Chest row\n\n- none\n', md)         # it wrote the heading and nothing under it: 'a + b or c' is '(a + b) or c'
        out = os.path.join(self.dir, 'o2'); write_outputs(self.plan(), self.chunks('x'), out)
        with open(os.path.join(out, 'plan.md'), encoding='utf-8') as f: md = f.read()
        self.assertIn('## Chest row\n\n- 1.0 s · cta_card · MODEL\n', md); self.assertNotIn('- none', md)

    def test_files_are_utf_8_even_when_the_platform_default_is_not(self):
        """Run in a child Python whose default text encoding is ASCII: the Kannada files must still be written."""
        import subprocess
        out = os.path.join(self.dir, 'child')
        code = ('import sys, json; sys.path[:0] = [%r, %r]; from script_gen import write_outputs; '
                'kn = json.loads(%r); plan = json.loads(%r); write_outputs(plan, [{"start": 0.0, "end": 1.0, "text": kn, "words": []}], %r)'
                % (os.path.join(ROOT, 'engine'), os.path.join(ROOT, 'tools'), json.dumps(KANNADA), json.dumps(self.plan(KANNADA)), out))
        env = dict(os.environ, LC_ALL='C', PYTHONCOERCECLOCALE='0', PYTHONUTF8='0', PYTHONIOENCODING='ascii:replace')
        r = subprocess.run([sys.executable, '-X', 'utf8=0', '-c', code], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ('edl.json', 'edl.csv', 'captions.srt', 'instagram_caption_draft.txt', 'plan.md'):
            with open(os.path.join(out, name), 'rb') as f: raw = f.read()
            self.assertIn(KANNADA.encode('utf-8'), raw, name)


class BuildPlan(TempDir):
    """build_plan on a short made-up transcript. The headlines the keyword picker chooses are not pinned (that is
    pick_keyword's job); these tests check the plan's own arithmetic and wiring."""
    SENTENCES = ['Claude Code just shipped three new features.', 'First it can run agents in parallel.',
                 'Second you get a free plan.', 'Comment BUILD and I will send the full prompt.']

    def transcript(self):
        out, t = [], 0.0
        for text in self.SENTENCES:
            w = sent(text)
            out += [[x, a + t, b + t] for x, a, b in w]
            t = out[-1][2] + 0.3
        return out

    def args(self, **kw):
        base = dict(energy='high', hook='neg_flash', hook_log=None, lang='en', business=False, brand='global')
        return argparse.Namespace(**dict(base, **kw))

    def test_the_plan_has_its_parts_and_keeps_the_asked_hook_brand_and_language(self):
        plan = build_plan(self.transcript(), None, self.args(brand='kannada'))
        self.assertEqual(set(plan), {'brand', 'lang', 'energy', 'hook', 'hook_sfx', 'music', 'end_t', 'headlines', 'chest_row',
                                     'cutaways', 'jump_cut_devices', 'checks', 'loop_tip'})
        self.assertEqual((plan['hook'], plan['hook_sfx']), ('neg_flash', HOOKS['neg_flash'][3]))
        self.assertEqual((plan['brand'], plan['lang'], plan['energy']), ('kannada', 'en', 'high'))
        self.assertEqual(plan['music'], MUSIC['high'])
        self.assertEqual(build_plan(self.transcript(), None, self.args(business=True))['music'], MUSIC['business'])

    def test_the_reel_ends_0_82_s_after_the_last_word(self):
        words = self.transcript()
        self.assertEqual(build_plan(words, None, self.args())['end_t'], round(words[-1][2] + 0.82, 2))

    def test_energy_auto_is_detected_from_the_words_and_picks_the_music(self):
        calm = sent('Remember the story about my first startup. It was a long road.')
        self.assertEqual(detect_energy(calm), 'calm')
        plan = build_plan(calm, None, self.args(energy='auto'))
        self.assertEqual((plan['energy'], plan['music']), ('calm', MUSIC['calm']))
        self.assertEqual(build_plan(calm, None, self.args(energy='high'))['energy'], 'high')

    def test_headline_timing_is_typed_by_scene_change_and_hold(self):
        plan = build_plan(self.transcript(), None, self.args())
        self.assertGreaterEqual(len(plan['headlines']), 3)
        for n, h in enumerate(plan['headlines']):
            self.assertEqual(h['id'], f'h{n + 1}')
            self.assertLessEqual(h['label_t'], h['big_t'])
            letters = len(re.sub(r'\W', '', h['big']))
            self.assertAlmostEqual(h['typed_t'], h['big_t'] + (letters - 1) / 30 + 2 / 30, delta=0.006)   # one frame per letter, then 2 frames
            self.assertAlmostEqual(h['hold'], h['scene_change_t'] - h['typed_t'], delta=0.011)
            self.assertEqual(h['ok'], h['hold'] >= 0.25)
            self.assertEqual('fix' in h, not h['ok'])
        self.assertEqual(plan['headlines'][-1]['scene_change_t'], plan['end_t'])

    def test_a_comment_call_to_action_becomes_a_cta_card_with_the_word_after_it(self):
        words = self.transcript()
        plan = build_plan(words, None, self.args())
        cards = [c for c in plan['chest_row'] if c['type'] == 'cta_card']
        self.assertEqual([(c['text'], c['t']) for c in cards], [('BUILD', round(next(w[1] for w in words if w[0] == 'Comment'), 2))])

    def spoken(self, *sentences):
        """The words of `sentences`, one every half second, 0.3 s of pause between sentences."""
        out, t = [], 0.0
        for text in sentences:
            out += [[x, a + t, b + t] for x, a, b in sent(text)]
            t = out[-1][2] + 0.3
        return out

    def test_a_list_of_names_after_a_numbered_headline_becomes_any_of_that_category(self):
        words = self.spoken('We tested 5 models yesterday.', 'Claude, Gemini, Kimi, Grok all passed.', 'Nothing else was close.')
        plan = build_plan(words, None, self.args(energy='medium'))
        first, listed = plan['headlines'][:2]
        self.assertEqual(first['big'], '5 MODELS')
        self.assertEqual((listed['label'], listed['big']), ('your pick', 'ANY MODEL'))   # the number and the plural S are dropped
        self.assertEqual(listed['label_t'], listed['big_t'])                              # typed from the first word of the list
        self.assertEqual(listed['score'], 5.0)
        self.assertEqual([(c['text'], c['head']) for c in plan['chest_row'] if c['type'] == 'tile'],
                         [('Claude', 'h2'), ('Gemini', 'h2'), ('Kimi', 'h2'), ('Grok', 'h2')])

    def test_the_category_loses_one_plural_s_and_a_question_mark_but_not_the_ss_of_business_or_glass(self):
        # the old rstrip('S?') removed every trailing S: "ANY BUSINE", "ANY GLA"
        for said, category in (('business.', 'BUSINESS'), ('glass.', 'GLASS'), ('apps.', 'APP'), ('models?', 'MODEL')):
            words = self.spoken(f'We tested 5 {said}', 'Claude, Gemini, Kimi, Grok all passed.', 'Nothing else was close.')
            plan = build_plan(words, None, self.args(energy='medium'))
            listed = next(h for h in plan['headlines'] if h['label'] == 'your pick')
            self.assertEqual(listed['big'], f'ANY {category}', said)

    def test_a_cutaway_for_a_list_of_names_shows_the_names_not_the_phrase_of_an_earlier_sentence(self):
        words = self.spoken('Google launched Gemini today.', 'We tested Cursor, Windsurf, Copilot and Cline inside the editor.', 'Comment BUILD now.')
        plan = build_plan(words, None, self.args(energy='medium'))
        self.assertEqual(next(h['big'] for h in plan['headlines'] if h['label'] == 'your pick'), 'ANY LAUNCHED')
        self.assertIn('showing "Cursor, Windsurf, Copilot, Cline"', ' '.join(c['suggest'] for c in plan['cutaways']))   # it said showing "launched", twice

    def test_a_second_list_of_names_in_a_row_does_not_stack_any_on_any(self):
        words = self.spoken('Google launched Agents today.', 'We tested Cursor, Windsurf, Copilot and Cline today.', 'Also Aider, Continue, Zed and Replit work.')
        plan = build_plan(words, None, self.args(energy='medium'))
        self.assertEqual([h['big'] for h in plan['headlines'] if h['label'] == 'your pick'], ['ANY AGENT', 'ANY AGENT'])   # the second was 'ANY ANY AGENT'

    def test_a_list_of_names_in_the_first_sentence_has_no_headline_before_it_to_borrow_a_category_from(self):
        words = self.spoken('Claude, Gemini, Kimi, Grok all passed.', 'Nothing else was close.')
        plan = build_plan(words, None, self.args(energy='medium'))
        self.assertFalse(any(h['big'].startswith('ANY ') for h in plan['headlines']))
        self.assertEqual([c['head'] for c in plan['chest_row'] if c['type'] == 'tile'], ['h1'] * 4)   # the tiles are still placed

    def test_the_six_checks_and_the_hook_check_fails_for_a_recent_hook(self):
        log = self.path('hook_log.md', '| date | reel | hook |\n|---|---|---|\n| 2026-12-01 | a | `neg_flash` |\n')
        free = build_plan(self.transcript(), None, self.args())['checks']
        used = build_plan(self.transcript(), None, self.args(hook_log=log))['checks']
        self.assertEqual(len(free), 6)
        self.assertEqual([c[0] for c in free][-1], 'Hook `neg_flash` not used in the last 5 reels')
        self.assertTrue(free[-1][1])
        self.assertFalse(used[-1][1])
        self.assertIn('neg_flash', used[-1][2])

    def test_an_unasked_hook_is_a_real_one_that_is_not_in_the_last_five_reels(self):
        recent = ['strip_slam', 'neg_flash', 'zoom_punch', 'rgb_converge', 'halftone_iris']
        log = self.path('hook_log.md', '| date | reel | hook |\n|---|---|---|\n' + ''.join(f'| 2026-12-0{n + 1} | r | `{h}` |\n' for n, h in enumerate(recent)))
        plan = build_plan(self.transcript(), None, self.args(hook=None, hook_log=log))
        self.assertIn(plan['hook'], HOOKS)
        self.assertNotIn(plan['hook'], recent)
        self.assertEqual(plan['hook_sfx'], HOOKS[plan['hook']][3])

    def test_each_island_edge_gets_one_jump_cut_device_with_its_sound(self):
        isl = [(0, 1, 0.0, 3.0), (0, 1, 3.2, 6.0), (0, 1, 6.2, 12.0)]
        devices = build_plan(self.transcript(), isl, self.args())['jump_cut_devices']
        self.assertEqual([d['t'] for d in devices], [3.2, 6.2])
        for d in devices:
            self.assertIn(d['device'], DEVICES + ['cutaway'])
            self.assertEqual(d['sfx'], DEVICE_SFX[d['device']])
        self.assertEqual(build_plan(self.transcript(), None, self.args())['jump_cut_devices'], [])


class Interactive(unittest.TestCase):
    """interactive(): the --interactive review of the headlines, with what the person types faked."""

    def plan(self):
        return {'headlines': [{'label': 'open the', 'big': 'STUDIO', 'big_t': 1.5, 'sentence': 'Open the studio.'},
                              {'label': 'then run', 'big': 'AGENT', 'big_t': 12.25, 'sentence': 'Then run the agent.'},
                              {'label': 'save the', 'big': 'FILE', 'big_t': 20.0, 'sentence': 'Save the file.'}]}

    def review(self, plan, *answers):
        """The prompts shown while the `answers` are typed one headline after another; `plan` is reviewed in place."""
        with mock.patch('builtins.input', side_effect=answers) as asked, contextlib.redirect_stdout(io.StringIO()):
            interactive(plan)
        return [c.args[0] for c in asked.call_args_list]

    def test_enter_keeps_every_headline_as_it_is(self):
        plan = self.plan(); before = json.loads(json.dumps(plan))
        self.review(plan, '', '  ', '')
        self.assertEqual(plan, before)

    def test_a_typed_word_becomes_the_big_word_in_capitals_and_the_label_stays(self):
        plan = self.plan(); self.review(plan, 'claude code', '', '')
        self.assertEqual((plan['headlines'][0]['label'], plan['headlines'][0]['big']), ('open the', 'CLAUDE CODE'))
        self.assertEqual(plan['headlines'][1]['big'], 'AGENT')

    def test_label_bar_big_changes_both_and_only_the_big_word_is_capitalised(self):
        plan = self.plan(); self.review(plan, '', ' now open | the Studio ', '')
        self.assertEqual((plan['headlines'][1]['label'], plan['headlines'][1]['big']), ('now open', 'THE STUDIO'))

    def test_a_label_and_a_bar_with_no_big_word_changes_the_label_only(self):
        plan = self.plan(); self.review(plan, '', 'now open |', ' | ')
        self.assertEqual((plan['headlines'][1]['label'], plan['headlines'][1]['big']), ('now open', 'AGENT'))
        self.assertEqual((plan['headlines'][2]['label'], plan['headlines'][2]['big']), ('', 'FILE'))     # a blank label is still what was typed

    def test_a_dash_drops_the_headline_and_the_others_keep_their_order(self):
        plan = self.plan(); self.review(plan, '', '-', '')
        self.assertEqual([h['big'] for h in plan['headlines']], ['STUDIO', 'FILE'])

    def test_the_plan_is_edited_in_place_and_every_headline_is_asked_once_with_its_time_label_big_word_and_sentence(self):
        plan = self.plan(); same = plan; prompts = self.review(plan, '', '', '')
        self.assertIs(plan, same); self.assertEqual(len(prompts), 3)
        self.assertIn('[  1.5s] \'open the\' / \'STUDIO\'  (Open the studio.)', prompts[0])
        self.assertIn('[12.25s]', prompts[1]); self.assertTrue(prompts[2].endswith('\n> '))

    def test_dropping_all_of_them_leaves_an_empty_list_not_the_old_one(self):
        plan = self.plan(); self.review(plan, '-', '-', '-')
        self.assertEqual(plan['headlines'], [])


class RefreshAfterReview(unittest.TestCase):
    """What main does after --interactive: the typing times and the first three checks follow the edited headlines."""
    def plan(self):
        words, t = [], 0.0
        for text in BuildPlan.SENTENCES:
            words += [[x, a + t, b + t] for x, a, b in sent(text)]; t = words[-1][2] + 0.3
        return build_plan(words, None, argparse.Namespace(energy='high', hook='neg_flash', hook_log=None, lang='en', business=False, brand='global'))

    def check(self, plan, name_start):
        return next(c for c in plan['checks'] if c[0].startswith(name_start))

    def test_a_longer_big_word_is_typed_later_and_can_make_its_hold_too_tight(self):
        plan = self.plan(); h = plan['headlines'][0]; hold = h['hold']
        self.assertTrue(h['ok']); self.assertTrue(self.check(plan, 'Every headline typed')[1])
        h['big'] = 'X' * 400                                       # 400 letters take over 13 s at one frame a letter
        refresh_after_review(plan)
        letters = len(re.sub(r'\W', '', h['big']))
        self.assertAlmostEqual(h['typed_t'], h['big_t'] + (letters - 1) / 30 + 2 / 30, delta=0.006)   # one frame per letter, then 2 frames
        self.assertLess(h['hold'], hold); self.assertFalse(h['ok']); self.assertIn('fix', h)
        _, ok, detail = self.check(plan, 'Every headline typed')
        self.assertFalse(ok); self.assertRegex(detail, r'^[1-9]\d* too tight$')

    def test_a_headline_that_is_shortened_again_loses_its_fix_hint(self):
        plan = self.plan(); h = plan['headlines'][0]; short = h['big']
        h['big'] = 'X' * 120; refresh_after_review(plan); self.assertIn('fix', h)
        h['big'] = short; refresh_after_review(plan)
        self.assertTrue(h['ok']); self.assertNotIn('fix', h)

    def test_the_hook_check_follows_the_first_headline_that_is_left(self):
        plan = self.plan(); first = plan['headlines'][0]
        self.assertTrue(self.check(plan, 'Hook text')[1])
        first['label_t'] = 2.5; refresh_after_review(plan)          # the first label now appears after 1.0 s
        self.assertFalse(self.check(plan, 'Hook text')[1]); self.assertIn('first label 2.5 s', self.check(plan, 'Hook text')[2])
        plan['headlines'] = []; refresh_after_review(plan)          # all dropped: nothing is on screen
        self.assertFalse(self.check(plan, 'Hook text')[1])

    def test_a_dropped_headline_leaves_a_longer_still_stretch(self):
        plan = self.plan(); before = float(re.search(r'stretch ([\d.]+) s', self.check(plan, 'Something changes')[2]).group(1))
        plan['headlines'] = plan['headlines'][:1]; plan['chest_row'] = []; plan['jump_cut_devices'] = []; plan['cutaways'] = []
        refresh_after_review(plan)
        after = float(re.search(r'stretch ([\d.]+) s', self.check(plan, 'Something changes')[2]).group(1))
        self.assertGreater(after, before)

    def test_the_checks_that_do_not_depend_on_the_headlines_and_the_order_of_all_six_are_untouched(self):
        plan = self.plan(); names = [c[0] for c in plan['checks']]; tail = plan['checks'][3:]
        plan['headlines'][0]['big'] = 'CHANGED'; refresh_after_review(plan)
        self.assertEqual([c[0] for c in plan['checks']], names); self.assertEqual(plan['checks'][3:], tail)

    def test_retime_on_the_unedited_plan_changes_nothing(self):
        plan = self.plan(); before = json.loads(json.dumps(plan))
        retime(plan['headlines'], plan['cutaways'], plan['end_t']); refresh_after_review(plan)
        self.assertEqual(json.loads(json.dumps(plan)), before)


class Main(TempDir):
    """script_gen.main end to end on files in a temp folder: what it refuses before it plans, and one good run."""

    def run_main(self, *args):
        """(exit code or None, stdout, stderr) of main with the command-line `args`; --out is a folder inside the temp folder."""
        import script_gen
        out, err = io.StringIO(), io.StringIO()
        argv = ['script_gen.py', *args, '--out', os.path.join(self.dir, 'plan'), '--hook', 'neg_flash']
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try: script_gen.main(); code = None
            except SystemExit as e: code = e.code
        return code, out.getvalue(), err.getvalue()

    def good_words(self):
        rows, t = [], 0.0
        for text in BuildPlan.SENTENCES:
            rows += [[x, a + t, b + t] for x, a, b in sent(text)]
            t = rows[-1][2] + 0.3
        return self.path('words.json', json.dumps(rows))

    def test_a_good_run_writes_the_five_files_and_reports_the_plan(self):
        code, out, _ = self.run_main('--words', self.good_words())
        self.assertIsNone(code)
        self.assertEqual(sorted(os.listdir(os.path.join(self.dir, 'plan'))), ['captions.srt', 'edl.csv', 'edl.json', 'instagram_caption_draft.txt', 'plan.md'])
        self.assertIn('plan written to', out); self.assertIn('hook neg_flash', out)

    def test_interactive_edits_are_timed_and_checked_before_the_files_are_written(self):
        # the typing time, hold and checks used to be worked out before the review, so a much longer big word still showed "ok" in edl.json and plan.md
        answers = ['X' * 400, '', '', '']
        with mock.patch('builtins.input', side_effect=answers):
            code, out, _ = self.run_main('--words', self.good_words(), '--interactive')
        self.assertIsNone(code)
        with open(os.path.join(self.dir, 'plan', 'edl.json'), encoding='utf-8') as f: plan = json.load(f)
        first = plan['headlines'][0]
        self.assertEqual(first['big'], 'X' * 400); self.assertFalse(first['ok']); self.assertIn('fix', first)
        self.assertEqual(next(c for c in plan['checks'] if c[0].startswith('Every headline typed'))[1:], [False, '1 too tight'])
        self.assertIn('Every headline typed >= 0.25 s before its scene changes', out.split('FIX:')[1])

    def test_an_out_that_is_a_file_or_sits_under_one_is_one_usage_line_not_a_traceback(self):
        import script_gen
        afile = self.path('afile', 'x')
        for out in (afile, os.path.join(afile, 'plan')):
            err = io.StringIO()
            argv = ['script_gen.py', '--words', self.good_words(), '--out', out, '--hook', 'neg_flash']
            with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                script_gen.main()
            self.assertEqual(cm.exception.code, 2); self.assertIn('is not a folder I can write the plan into', err.getvalue())

    def test_a_missing_words_file_is_named_not_a_traceback(self):
        gone = os.path.join(self.dir, 'gone.json')
        code, _, err = self.run_main('--words', gone)
        self.assertEqual(code, 2); self.assertIn(f'--words {gone}: cannot read it', err)

    def test_invalid_json_is_named(self):
        bad = self.path('words.json', 'not json')
        code, _, err = self.run_main('--words', bad)
        self.assertEqual(code, 2); self.assertIn(f'--words {bad} is not valid JSON', err)

    def test_words_that_are_not_rows_of_word_start_end_say_the_shape(self):
        for name, text in (('an object', '{"a": 1}'), ('a short row', '[["a", 0.1]]'), ('a long row', '[["a", 0.1, 0.2, 0.3]]'), ('a bare word', '["a"]'),
                           ('a three-letter word, which would unpack as three values', '["abc"]')):
            with self.subTest(name):
                path = self.path('words.json', text)
                code, _, err = self.run_main('--words', path)
                self.assertEqual(code, 2); self.assertIn(f'--words {path} must be [[word, start, end], ...]', err)

    def test_words_with_a_time_that_is_not_a_number_or_a_word_that_is_not_text_say_the_shape(self):
        # each of these used to be a TypeError or AttributeError traceback, or a misleading "no words to plan from"
        for name, text in (('times as strings', '[["hello", "0.5", "1.0"]]'), ('a number as the word', '[[1, 0.5, 1.0]]'),
                           ('true as a time', '[["hi", true, 1.0]]'), ('null as a time', '[["hi", null, 1.0]]')):
            with self.subTest(name):
                path = self.path('words.json', text)
                code, _, err = self.run_main('--words', path)
                self.assertEqual(code, 2); self.assertIn(f'--words {path} must be [[word, start, end], ...] (word is text, start and end are seconds)', err)

    def test_a_time_of_nan_or_infinity_says_the_shape_not_a_traceback(self):
        # the JSON reader accepts NaN, Infinity and 1e999; each of these was a ValueError or OverflowError from int() deep in the planner
        for text in ('[["hi", NaN, 1.0], ["there", 1.0, 2.0]]', '[["hi", 0, Infinity]]', '[["hi", 1e999, 1e999]]', '[["hi", -Infinity, 1.0]]'):
            with self.subTest(text=text):
                path = self.path('words.json', text)
                code, _, err = self.run_main('--words', path)
                self.assertEqual(code, 2); self.assertIn(f'--words {path} must be [[word, start, end], ...] (word is text, start and end are seconds)', err)

    def test_phrases_with_a_time_of_nan_say_the_shape_too(self):
        path = self.path('phrases.json', '[["ಕನ್ನಡ", "Kannada", NaN, 2.0]]')
        code, _, err = self.run_main('--lang', 'kn', '--phrases', path)
        self.assertEqual(code, 2); self.assertIn(f'--phrases {path} must be [[kannada, english, start, end], ...]', err)

    def test_whole_second_times_are_numbers_too(self):
        code, _, _ = self.run_main('--words', self.path('words.json', '[["hello", 1, 2], ["world.", 2, 3]]'))
        self.assertIsNone(code)

    def test_phrases_with_a_time_that_is_not_a_number_say_the_shape(self):
        path = self.path('phrases.json', '[["ಕನ್ನಡ", "Kannada", "1.0", 2.0]]')
        code, _, err = self.run_main('--lang', 'kn', '--phrases', path)
        self.assertEqual(code, 2); self.assertIn(f'--phrases {path} must be [[kannada, english, start, end], ...] (kannada and english are text', err)

    def test_phrases_that_are_not_rows_of_four_say_the_shape(self):
        path = self.path('phrases.json', '[["a", "b", 1]]')
        code, _, err = self.run_main('--lang', 'kn', '--phrases', path)
        self.assertEqual(code, 2); self.assertIn(f'--phrases {path} must be [[kannada, english, start, end], ...]', err)

    def test_a_glossary_that_is_missing_or_not_an_object_is_named(self):
        words, gone, lst = self.good_words(), os.path.join(self.dir, 'gone.json'), self.path('gl.json', '["Juni"]')
        code, _, err = self.run_main('--words', words, '--glossary', gone)
        self.assertEqual(code, 2); self.assertIn(f'--glossary {gone}: cannot read it', err)
        code, _, err = self.run_main('--words', words, '--glossary', lst)
        self.assertEqual(code, 2); self.assertIn(f'--glossary {lst} must be one JSON object', err)

    def test_a_glossary_spelling_that_is_not_text_is_named_not_a_traceback(self):
        words = self.good_words()
        for name, text in (('a number', '{"hello": "Hi", "Juni": 5}'), ('null', '{"Juni": null}'), ('a list', '{"Juni": ["Junie"]}')):
            with self.subTest(name):
                path = self.path('gl.json', text)
                code, _, err = self.run_main('--words', words, '--glossary', path)
                self.assertEqual(code, 2); self.assertIn(f'--glossary {path}: "Juni" must map to its verified spelling as text', err)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'plan')))
        code, _, _ = self.run_main('--words', words, '--glossary', self.path('gl.json', '{"hello": "Hi"}'))
        self.assertIsNone(code)

    def test_an_islands_file_that_cannot_be_used_is_named_not_a_traceback(self):
        words, gone = self.good_words(), os.path.join(self.dir, 'gone.py')
        code, _, err = self.run_main('--words', words, '--islands', gone)
        self.assertEqual(code, 2); self.assertIn(f'--islands {gone}: cannot read it', err)
        for name, text, said in (('isl.py', 'x = 1\n', 'defines no ISL'), ('isl.json', 'not json', 'is not a valid islands file'),
                                 ('isl2.json', '[[1]]', 'is not a valid islands file'), ('isl2.py', 'ISL = [(0, "a")]\n', 'is not a valid islands file'),
                                 ('isl3.py', 'ISL = [(0\n', 'is not a valid islands file'), ('isl4.json', '[[0, Infinity]]', 'is not a pair of finite times'),
                                 ('isl5.py', 'ISL = [(0, undefined_name)]\n', 'running it raised NameError'),
                                 ('isl6.py', 'import not_a_real_module_xyz\nISL = [(0, 1)]\n', 'running it raised ModuleNotFoundError'),
                                 ('isl7.py', 'ISL = [(0, 1)]\nraise RuntimeError("boom")\n', 'running it raised RuntimeError (boom)')):
            with self.subTest(name, text=text):
                path = self.path(name, text)
                code, _, err = self.run_main('--words', words, '--islands', path)
                self.assertEqual(code, 2); self.assertIn(f'--islands {path}', err); self.assertIn(said, err)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'plan')))

    def test_a_row_that_ends_before_it_starts_or_starts_before_zero_is_named_not_planned(self):
        for flag, name, rows in (('--words', 'words.json', [['Android', 1.0, 0.4], ['Studio', 1.5, 1.9]]),
                                 ('--words', 'words2.json', [['Android', -5.0, -4.5], ['Studio', 1.5, 1.9]]),
                                 ('--phrases', 'phrases.json', [['ಕಾಮೆಂಟ್ BUILD', 'Comment BUILD', 5.2, 4.0]])):
            with self.subTest(flag, rows=rows):
                path = self.path(name, json.dumps(rows))
                args = ['--lang', 'kn', flag, path] if flag == '--phrases' else [flag, path]
                code, _, err = self.run_main(*args)
                self.assertEqual(code, 2); self.assertIn(f'{flag} {path}: {rows[0]!r} must start at 0 s or later and end no earlier than it starts', err)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'plan')))
        code, _, _ = self.run_main('--words', self.path('same.json', json.dumps([['Android', 0.0, 0.0], ['Studio', 1.5, 1.9]])))
        self.assertIsNone(code)                                    # a word that starts at 0 s and has no length is still a word

    def test_interactive_with_no_terminal_input_stops_in_one_line_and_writes_nothing(self):
        with mock.patch('builtins.input', side_effect=EOFError):
            code, _, _ = self.run_main('--words', self.good_words(), '--interactive')
        self.assertIn('--interactive reads its answers from the terminal', code); self.assertIn('nothing was written', code)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'plan')))

    def test_a_hook_log_that_is_not_a_file_is_refused_so_the_hook_check_cannot_switch_itself_off(self):
        words = self.good_words(); gone = os.path.join(self.dir, 'nope.md')
        for path in (gone, self.dir):
            with self.subTest(path=path):
                code, _, err = self.run_main('--words', words, '--hook-log', path)
                self.assertEqual(code, 2); self.assertIn(f'--hook-log {path}: not a file', err)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'plan')))
        code, _, _ = self.run_main('--words', words, '--hook-log', self.path('hook_log.md', '| date | reel | hook |\n|---|---|---|\n'))
        self.assertIsNone(code)

    def test_an_empty_transcript_stops_with_a_message_and_writes_nothing(self):
        empty = self.path('words.json', '[]')
        code, _, _ = self.run_main('--words', empty)
        self.assertEqual(code, f'no words to plan from: {empty} has no entries')
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'plan')))

    def test_words_that_all_fall_outside_the_islands_say_so(self):
        outside, islands = self.path('words.json', '[["hello", 900.0, 901.0]]'), self.path('isl.json', '[[0, 5]]')
        code, _, _ = self.run_main('--words', outside, '--islands', islands)
        self.assertEqual(code, f'no words to plan from: {outside} has no entries inside the --islands')

    PHRASES = [['ಇವತ್ತು ನಾವು ಕ್ಲಾಡ್ ನೋಡೋಣ', 'Today we look at Claude', 0.5, 2.5],
               ['ಇದು ತುಂಬಾ ವೇಗ', 'It is very fast', 3.0, 4.2]]

    def read_plan_file(self, name):
        with open(os.path.join(self.dir, 'plan', name), encoding='utf-8') as f: return f.read()

    def test_a_kannada_run_captions_the_english_and_keeps_the_kannada_as_the_headline_label(self):
        code, out, _ = self.run_main('--lang', 'kn', '--brand', 'kannada', '--phrases', self.path('phrases.json', json.dumps(self.PHRASES)))
        self.assertIsNone(code); self.assertIn('plan written to', out)
        plan = json.loads(self.read_plan_file('edl.json')); srt = self.read_plan_file('captions.srt')
        self.assertEqual((plan['lang'], plan['brand']), ('kn', 'kannada'))
        self.assertEqual([h['kannada_phrase'] for h in plan['headlines']], [p[0] for p in self.PHRASES])
        self.assertTrue(all(h['label'] in h['kannada_phrase'] for h in plan['headlines']))
        self.assertIn('00:00:00,500 --> 00:00:02,500\nToday we look at Claude\n', srt); self.assertIn('00:00:03,000 --> 00:00:04,200\nIt is very fast\n', srt)
        self.assertNotIn('ಇವತ್ತು', srt)

    def test_a_kannada_phrase_in_a_cut_pause_is_dropped_and_one_that_ends_in_a_cut_ends_0_3_s_after_it_starts(self):
        phrases = [['ಒಂದು', 'One', 0.5, 2.5], ['ಎರಡು', 'Two ends in a cut', 2.8, 9.0], ['ಮೂರು', 'Three is cut away', 6.0, 7.0]]
        code, _, _ = self.run_main('--lang', 'kn', '--phrases', self.path('phrases.json', json.dumps(phrases)), '--islands', self.path('isl.json', '[[0, 3]]'))
        self.assertIsNone(code); srt = self.read_plan_file('captions.srt')
        self.assertIn('00:00:00,500 --> 00:00:02,500\nOne\n', srt); self.assertIn('00:00:02,800 --> 00:00:03,100\nTwo ends in a cut\n', srt)
        self.assertNotIn('Three', srt)


class HeadlineChecks(unittest.TestCase):
    """headline_checks() on hand-made headlines: where the limits of its three checks lie, and what counts as something new on screen."""
    @staticmethod
    def head(label_t, big_t, ok=True):
        return {'label_t': label_t, 'big_t': big_t, 'ok': ok}

    def run_checks(self, heads, chest=(), devices=(), cutaways=(), end_t=3.0):
        return headline_checks(list(heads), list(chest), list(devices), list(cutaways), end_t)

    def test_the_hook_text_may_appear_exactly_1_s_in_but_not_later(self):
        self.assertTrue(self.run_checks([self.head(1.0, 1.4)])[0][1])
        self.assertFalse(self.run_checks([self.head(1.01, 1.4)])[0][1])

    def test_no_headline_at_all_fails_the_hook_check_and_says_so(self):
        name, ok, detail = self.run_checks([])[0]
        self.assertFalse(ok); self.assertEqual(detail, 'first label - s, big word None s')

    def test_a_still_stretch_of_exactly_3_s_passes_and_a_hair_more_fails(self):
        _, ok, detail = self.run_checks([self.head(0.0, 0.0)], end_t=3.0)[1]
        self.assertTrue(ok); self.assertEqual(detail, 'longest still stretch 3.0 s at 0.0 s')
        _, ok, detail = self.run_checks([self.head(0.0, 0.0)], end_t=3.01)[1]
        self.assertFalse(ok); self.assertEqual(detail, 'longest still stretch 3.01 s at 0.0 s')

    def test_the_stretch_after_the_last_event_runs_to_the_end_of_the_reel(self):
        _, ok, detail = self.run_checks([self.head(0.0, 0.5)], end_t=5.0)[1]
        self.assertFalse(ok); self.assertEqual(detail, 'longest still stretch 4.5 s at 0.5 s')

    def test_the_fallback_comment_card_is_not_an_event_but_other_chest_items_are(self):
        heads = [self.head(0.0, 0.5)]
        self.assertFalse(self.run_checks(heads, chest=[{'t': 2.0, 'head': 'cta'}], end_t=5.0)[1][1])
        self.assertTrue(self.run_checks(heads, chest=[{'t': 2.0, 'head': 'h1'}], end_t=5.0)[1][1])
        self.assertTrue(self.run_checks(heads, chest=[{'t': 2.0}], end_t=5.0)[1][1])        # no 'head' key: counts

    def test_a_device_or_a_cutaway_start_is_an_event(self):
        heads = [self.head(0.0, 0.5)]
        self.assertTrue(self.run_checks(heads, devices=[{'t': 2.0}], end_t=5.0)[1][1])
        self.assertTrue(self.run_checks(heads, cutaways=[{'t0': 2.0}], end_t=5.0)[1][1])

    def test_events_at_the_same_time_are_one_event(self):
        _, ok, detail = self.run_checks([self.head(0.0, 0.0), self.head(0.0, 0.0)], devices=[{'t': 0.0}], end_t=2.0)[1]
        self.assertTrue(ok); self.assertEqual(detail, 'longest still stretch 2.0 s at 0.0 s')

    def test_the_third_check_counts_the_headlines_that_are_too_tight(self):
        name, ok, detail = self.run_checks([self.head(0.0, 0.5, ok=False), self.head(1.0, 1.5), self.head(2.0, 2.5, ok=False)])[2]
        self.assertFalse(ok); self.assertEqual(detail, '2 too tight')
        self.assertTrue(self.run_checks([self.head(0.0, 0.5)])[2][1])

    def test_the_three_checks_come_back_in_the_order_main_prints_them(self):
        self.assertEqual([c[0] for c in self.run_checks([self.head(0.0, 0.5)])],
                         ['Hook text on screen in the first 1.0 s', 'Something changes on screen at least every 3 s',
                          'Every headline typed >= 0.25 s before its scene changes'])


if __name__ == '__main__':
    unittest.main()
