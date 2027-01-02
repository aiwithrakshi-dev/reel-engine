"""Tests for tools/make_job.py: the script that turns tools/prep_reel.py's output plus a short plan.json into the job.json a
template render reads.

Run from the repo root:
    python3 -m unittest discover -s tests -v

make_job.py is a script (it parses its arguments and does its work on import), so each test runs it as a program on a throw-away
reel folder and reads what it wrote and printed. The folder holds a hand-made prep.json and words.json, so no video, ffmpeg or OpenCV
is needed. A plan that is wrong must stop with one message (exit 1, no traceback) and write no job.json.
"""
import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SCRIPT = os.path.join(ROOT, 'tools', 'make_job.py')

PREP = {'fps': 30, 'cuts': [0.1, 1.0, 2.0, 9.0], 'dy': 10, 'face_src': {'cap_top': 465, 'chin': 1030, 'x0': 350, 'x1': 730}, 'face_src_c': [540, 747.5]}
WORDS = [['Claude', 0.1, 0.5], ['inside', 0.6, 1.0], ['Android', 1.1, 1.6], ['Studio', 1.7, 2.2], ['ಹಲೋ', 2.3, 2.6], [' ', 2.7, 2.9],
         ['ship', 3.0, 3.5], ['it', 3.6, 4.0]]
PLAN = {'template': 3, 'hook': 'zoom_punch', 'music': 'bed.mp3', 'title': 'Android Studio ಹಲೋ', 'word_fix': {'4': 'Hello'},
        'headlines': [{'label': 'claude and codex inside', 'big': 'ANDROID STUDIO', 'label_t': 0.1, 'big_t': 1.1},
                      {'label': 'now', 'big': 'SHIP IT', 'label_t': 2.9, 'big_t': 3.0}],
        'scenes': [{'t0': 1.5, 't1': 2.4, 'title': 't'}]}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.rd = tmp.name
        self.plan_path = os.path.join(self.rd, 'plan.json')
        self.write('prep.json', PREP); self.write('words.json', WORDS); self.write('plan.json', PLAN)

    def write(self, name, data, raw=False):
        with open(os.path.join(self.rd, name), 'w', encoding='utf-8') as f: f.write(data if raw else json.dumps(data, ensure_ascii=False))

    def run_script(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *(args or (self.rd, self.plan_path))], capture_output=True, text=True, encoding='utf-8')

    def job(self):
        with open(os.path.join(self.rd, 'job.json'), encoding='utf-8') as f: return json.load(f)

    def fails(self, *said, plan=None):
        """Run on `plan` (when given) and require one message on stderr naming every `said` text, exit 1 and no job.json."""
        if plan is not None: self.write('plan.json', plan)
        r = self.run_script()
        self.assertNotIn('Traceback', r.stderr, r.stderr); self.assertEqual(r.returncode, 1, r.stderr)
        for text in said: self.assertIn(text, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.rd, 'job.json')))
        return r.stderr


class GoodPlan(Base):
    def setUp(self):
        super().setUp(); self.r = self.run_script(); self.assertEqual(self.r.returncode, 0, self.r.stderr); self.job_ = self.job()

    def test_the_duration_is_the_end_of_the_voice_plus_the_hard_ending(self):
        self.assertEqual(self.job_['duration'], 4.82); self.assertEqual(self.job_['end_hit'], 4.28)

    def test_the_face_zone_moves_down_by_dy_and_grows_by_the_punch_in(self):
        # dy = max(prep dy 10, min(1100 - chin 1030, 220)) = 70; scale 1.06: grow = ceil(0.06 * (747.5 - 465)) + 2 = 19, growx = ceil(0.06 * 380 / 2) + 2 = 14
        self.assertEqual(self.job_['dy'], 70)
        self.assertEqual(self.job_['face'], {'cap_top': 465 + 70 - 19, 'chin': 1030 + 70 + 19, 'x0': 350 - 14, 'x1': 730 + 14})
        self.assertEqual(self.job_['punch_scale'], 1.06)

    def test_only_the_cuts_inside_the_voice_become_punch_cuts(self):
        self.assertEqual(self.job_['punch'], [1.0, 2.0])      # 0.1 is within the first 0.3 s, 9.0 after the voice

    def test_a_headline_is_held_until_the_next_beat_and_typed_in_time(self):
        first, second = self.job_['headlines']
        self.assertEqual(first['until'], 1.5)                  # the scene starts at 1.5
        self.assertEqual(first['step'], 0.4)                   # (1.5 - 0.25 - 1.1) * 30 frames is too few: the slowest allowed step
        self.assertEqual(second['until'], 4.82); self.assertEqual(second['step'], 1.0)

    def test_word_fix_replaces_the_word_and_blank_words_are_dropped(self):
        self.assertEqual([w[0] for w in self.job_['words']], ['Claude', 'inside', 'Android', 'Studio', 'Hello', 'ship', 'it'])

    def test_the_defaults_and_the_plan_values_reach_the_job(self):
        self.assertEqual((self.job_['template'], self.job_['hook'], self.job_['music_db'], self.job_['caption_px']), (3, 'zoom_punch', -29, 50))
        self.assertEqual(self.job_['title'], 'Android Studio ಹಲೋ'); self.assertEqual(self.job_['sfx'], {})
        self.assertEqual(self.job_['aroll'], os.path.join(self.rd, 'aroll_tight.mp4')); self.assertEqual(self.job_['vo'], os.path.join(self.rd, 'vo.wav'))

    def test_a_reel_folder_given_as_a_relative_path_gets_full_paths_for_the_aroll_and_the_voice(self):
        """audio_audit.py, remix_audio.py and batch_audit.py work from inside the reel folder, so "reel/vo.wav" (what a relative folder gave) is not found there."""
        parent, name = os.path.split(self.rd)
        r = subprocess.run([sys.executable, SCRIPT, name, self.plan_path], capture_output=True, text=True, encoding='utf-8', cwd=parent)
        self.assertEqual(r.returncode, 0, r.stderr); j = self.job()
        self.assertEqual((j['aroll'], j['vo']), (os.path.join(os.path.abspath(self.rd), 'aroll_tight.mp4'), os.path.join(os.path.abspath(self.rd), 'vo.wav')))
        self.assertTrue(os.path.isabs(j['aroll']) and os.path.isabs(j['vo'])); self.assertIn('job ' + name + ' ', r.stdout)   # the summary line still says the folder as it was typed

    def test_the_summary_line_counts_what_was_built(self):
        self.assertIn('dur 4.82 dy 70', self.r.stdout); self.assertIn('cuts 2 heads 2 scenes 1', self.r.stdout)

    def test_a_plan_with_explicit_numbers_uses_them(self):
        self.write('plan.json', dict(PLAN, punch_scale=1.1, music_db=-25, caption_px=44)); self.assertEqual(self.run_script().returncode, 0)
        j = self.job(); self.assertEqual((j['punch_scale'], j['music_db'], j['caption_px']), (1.1, -25, 44))


class MoveDown(Base):
    """dy: the talking head moves as low as the chin rule allows (chin <= 1100), by at most 220 px, and never less than prep.json suggested."""
    def dy(self, chin, prep_dy):
        self.write('prep.json', dict(PREP, dy=prep_dy, face_src=dict(PREP['face_src'], chin=chin))); self.assertEqual(self.run_script().returncode, 0)
        return self.job()['dy']

    def test_the_move_is_capped_at_220_px(self):
        self.assertEqual(self.dy(chin=800, prep_dy=10), 220)

    def test_a_chin_near_the_limit_leaves_only_what_fits(self):
        self.assertEqual(self.dy(chin=1090, prep_dy=0), 10)

    def test_prep_reels_own_suggestion_is_kept_when_it_is_larger(self):
        self.assertEqual(self.dy(chin=1090, prep_dy=100), 100)


class Inputs(Base):
    def test_without_a_reel_folder_and_a_plan_the_usage_is_printed(self):
        for args in ([], ['--nope'], [self.rd]):
            with self.subTest(args=args):
                r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding='utf-8')
                self.assertEqual(r.returncode, 1); self.assertIn('make_job.py <reel_dir> plan.json', r.stderr); self.assertNotIn('Traceback', r.stderr)

    def test_h_and_help_print_the_usage_on_stdout_and_exit_0(self):
        for flag in ('-h', '--help'):
            with self.subTest(flag=flag):
                r = subprocess.run([sys.executable, SCRIPT, flag], capture_output=True, text=True, encoding='utf-8')
                self.assertEqual((r.returncode, r.stderr), (0, '')); self.assertIn('make_job.py <reel_dir> plan.json', r.stdout)

    def test_a_reel_folder_without_the_prep_output_names_both_files(self):
        os.remove(os.path.join(self.rd, 'prep.json')); os.remove(os.path.join(self.rd, 'words.json'))
        err = self.fails(); self.assertIn('prep.json and', err); self.assertIn('words.json not found', err); self.assertIn('tools/prep_reel.py', err)

    def test_a_missing_plan_is_named(self):
        os.remove(self.plan_path); self.fails(f'{self.plan_path} not found')

    def test_a_plan_that_is_not_json_is_named(self):
        self.write('plan.json', '{bad', raw=True); self.fails('plan.json is not valid JSON')

    def test_a_prep_json_that_prep_reel_did_not_write_says_what_is_missing(self):
        self.write('prep.json', {'fps': 30}); err = self.fails('prep.json:', 'missing cuts', 'missing face_src', 'tools/prep_reel.py writes it')
        self.assertNotIn('missing fps', err)

    def test_words_json_must_be_a_list_of_word_start_end(self):
        self.write('words.json', [['a', 1]]); self.fails('must be a list of [word, start, end]')

    def test_a_word_that_is_not_text_or_a_time_that_is_not_a_number_is_named_not_a_traceback(self):
        for what, words in (('word', [[1, 0.1, 0.5]]), ('start', [['a', '0.1', 0.5]]), ('end', [['a', 0.1, None]]), ('bool', [['a', True, 0.5]]),
                            ('nan', [['a', float('nan'), 0.5]]), ('infinity', [['a', 0.1, float('inf')]])):
            with self.subTest(what):
                self.write('words.json', words); self.fails('must be a list of [word, start, end]', 'two times in seconds')

    def test_numbers_in_prep_json_that_are_text_or_null_are_named_with_their_key(self):
        face = dict(PREP['face_src'])
        for said, bad in (('fps is not a number', {'fps': '30'}), ('dy is not a number', {'dy': None}), ('face_src.chin is not a number', {'face_src': dict(face, chin='1030')}),
                          ('face_src.x0 is not a number', {'face_src': dict(face, x0=None)}), ('cuts is not a list of seconds', {'cuts': ['a']}),
                          ('cuts is not a list of seconds', {'cuts': 3}), ('face_src_c is not [x, y]', {'face_src_c': [540]}), ('face_src_c is not [x, y]', {'face_src_c': 'ab'}),
                          ('fps is not a number', {'fps': float('nan')}), ('dy is not a number', {'dy': float('inf')}), ('cuts is not a list of seconds', {'cuts': [1.0, float('inf')]}),
                          ('face_src.chin is not a number', {'face_src': dict(face, chin=float('nan'))})):
            with self.subTest(said=said, bad=bad):
                self.write('prep.json', dict(PREP, **bad)); err = self.fails('prep.json:', said, 'tools/prep_reel.py writes it')
                self.assertEqual(err.count('is not'), 1)   # only the one key that is wrong


class PlanProblems(Base):
    def test_a_plan_that_is_not_one_object_is_refused(self):
        for plan in ([], 'abc', None, 5):
            with self.subTest(plan=plan): self.fails('must hold one JSON object', plan=plan)

    def test_keys_the_job_needs_are_listed_together(self):
        self.fails('missing hook', 'missing music', 'missing headlines', plan={})

    def test_headlines_and_scenes_must_be_lists_of_objects(self):
        for key in ('headlines', 'scenes'):
            for value in ('abc', ['abc'], {'a': 1}, None):
                with self.subTest(key=key, value=value): self.fails(f'{key} must be a list of objects', plan=dict(PLAN, **{key: value}))

    def test_a_headline_without_its_four_keys_names_each_one(self):
        self.fails('missing headlines[0].label_t', 'missing headlines[0].big_t', plan=dict(PLAN, headlines=[{'label': 'a', 'big': 'B'}]))

    def test_word_fix_must_be_an_object_of_text_with_real_word_indexes(self):
        self.fails('word_fix must be an object', plan=dict(PLAN, word_fix=[1]))
        self.fails('word_fix "0" is not text', plan=dict(PLAN, word_fix={'0': 5}))
        self.fails('word_fix "99" is not a word index', 'words.json has 8 words: 0-7', plan=dict(PLAN, word_fix={'99': 'x'}))
        for key in ('²', '٣', '1.5', '-1', ''):     # str.isdigit() accepts the first two, and int() then raised a ValueError traceback
            self.fails(f'word_fix "{key}" is not a word index', plan=dict(PLAN, word_fix={key: 'x'}))

    def test_times_and_scales_that_are_text_null_or_true_are_named(self):
        head = dict(PLAN['headlines'][0])
        for key, value in (('label_t', '0.1'), ('big_t', None), ('label_t', True), ('big_t', float('nan')), ('label_t', float('inf'))):
            with self.subTest(key=key): self.fails(f'headlines[0].{key} is not a number', plan=dict(PLAN, headlines=[dict(head, **{key: value})]))
        self.fails('scenes[0].t0 is not a number', 'scenes[0].t1 is not a number', plan=dict(PLAN, scenes=[{'t0': 'a', 't1': None}]))
        for key in ('punch_scale', 'music_db', 'caption_px'):
            with self.subTest(key=key): self.fails(f'{key} is not a number', plan=dict(PLAN, **{key: '1'}))
            with self.subTest(key=key, value='nan'): self.fails(f'{key} is not a number', plan=dict(PLAN, **{key: float('nan')}))

    def test_a_scene_that_ends_before_or_when_it_starts_is_refused_because_the_renderer_would_never_show_it(self):
        for t0, t1 in ((5, 3), (2, 2)):
            with self.subTest(t0=t0, t1=t1):
                self.fails(f'scenes[0].t1 ({t1}) must be after t0 ({t0})', plan=dict(PLAN, scenes=[{'t0': t0, 't1': t1, 'title': 't'}]))
        self.fails('scenes[1].t1 (2) must be after t0 (3)', plan=dict(PLAN, scenes=[{'t0': 1, 't1': 2}, {'t0': 3, 't1': 2}]))

    def test_a_punch_scale_under_1_or_a_caption_size_of_0_or_less_is_refused(self):
        for value in (0.5, 0, -3):   # 0.5 gave a face zone smaller than the face and -3 put the chin above the cap, with exit 0
            with self.subTest(punch_scale=value): self.fails(f'punch_scale is {value:g}: 1 means no punch-in', plan=dict(PLAN, punch_scale=value))
        for value in (0, -50):
            with self.subTest(caption_px=value): self.fails(f'caption_px is {value:g}: the caption size in pixels must be more than 0', plan=dict(PLAN, caption_px=value))
        for good in (dict(punch_scale=1), dict(punch_scale=1.2, caption_px=1)):
            with self.subTest(good=good):
                self.write('plan.json', dict(PLAN, **good)); self.assertEqual(self.run_script().returncode, 0)

    def test_a_template_the_renderer_would_not_take_is_refused(self):
        for bad in (99, 0, '/temp-3', 'three', None):
            with self.subTest(template=bad):
                self.fails(f'template must be a number from 1 to 16 (got {bad!r})', plan=dict(PLAN, template=bad))

    def test_hook_music_and_title_must_be_text(self):
        for key in ('hook', 'music', 'title'):
            for value in (5, ['a'], {'a': 1}, True) + (() if key == 'title' else (None,)):
                with self.subTest(key=key, value=value):
                    self.fails(f'{key} is not text', plan=dict(PLAN, **{key: value}))

    def test_a_hook_that_engine_hooks_does_not_have_is_refused_and_the_message_lists_the_real_ones(self):
        # a typo such as `zoom_puch` used to be written into job.json and ended in a KeyError at render time (engine/hooks.py HOOKS[name])
        try: import numpy, cv2   # hooks.py imports both; without them make_job skips this check
        except ImportError: self.skipTest('NumPy and OpenCV are needed to import engine/hooks.py')
        said = self.fails('hook \'zoom_puch\' is not one of the hooks in engine/hooks.py', plan=dict(PLAN, hook='zoom_puch'))
        for name in ('zoom_punch', 'neg_flash', 'face_punch'): self.assertIn(name, said)
        for name in ('', 'Zoom_Punch', 'zoom punch'):
            with self.subTest(hook=name): self.fails('is not one of the hooks in engine/hooks.py', plan=dict(PLAN, hook=name))

    def test_a_null_title_is_allowed_because_log_delivery_falls_back_to_the_folder_name(self):
        self.write('plan.json', dict(PLAN, title=None)); self.assertEqual(self.run_script().returncode, 0); self.assertIsNone(self.job()['title'])

    def test_glossary_is_an_object_of_text_spellings_or_a_path(self):
        for glossary in ([1], 5, True, {'Juni': 5}, {'Juni': None}):
            with self.subTest(glossary=glossary):
                self.fails('glossary must be an object of spellings', plan=dict(PLAN, glossary=glossary))
        for glossary in ({'Juni': 'Junie'}, {}, 'glossary.json', None):   # null is fix_words' "no glossary"
            with self.subTest(good=glossary):
                self.write('plan.json', dict(PLAN, glossary=glossary)); r = self.run_script()
                self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(self.job()['glossary'], glossary)

    def test_sfx_maps_names_to_text_paths(self):
        for sfx in (['impact'], 'impact.mp3', None, {'impact': 3}, {'impact': None}):
            with self.subTest(sfx=sfx):
                self.fails('sfx must be an object that maps a sound name to a file path', plan=dict(PLAN, sfx=sfx))
        self.write('plan.json', dict(PLAN, sfx={'impact': '/p/impact.mp3'})); self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.job()['sfx'], {'impact': '/p/impact.mp3'})

    def test_headline_text_must_be_text(self):
        self.fails('headlines[0].label is not text', 'headlines[0].big is not text', plan=dict(PLAN, headlines=[dict(PLAN['headlines'][0], label=1, big=None)]))

    def test_a_headline_typed_too_close_to_the_next_beat_is_refused(self):
        late = dict(PLAN['headlines'][0], big_t=1.3)           # the scene starts at 1.5: 0.2 s is not enough
        self.fails('headline ANDROID STUDIO: big_t 1.3 too close to the next beat 1.5', plan=dict(PLAN, headlines=[late, PLAN['headlines'][1]]))

    def test_a_voice_with_no_words_left_is_refused(self):
        self.write('words.json', [[' ', 0.1, 0.5]]); self.fails('has no words', plan=dict(PLAN, word_fix={}))


if __name__ == '__main__':
    unittest.main()
