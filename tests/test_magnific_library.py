"""Tests for the offline parts of tools/magnific_library.py: the API error handling, the search endpoints, the AI-content
filter, the manifest / index files, the `build` download loop (with search, api and fetch replaced by fakes), fetch() itself on an in-memory body, the ZIP splitting
used for the Drive upload, and upload / pull / unpack against stand-ins for Drive (a library that goes up as ZIPs comes back in the layout the renderer reads).

Run from the repo root:
    python3 -m unittest discover -s tests -v

No network, API key or Drive account is used: urllib's urlopen is replaced by a fake (and, for `build`, search, api and fetch are),
and the library folder is a temporary one (the module's LIB / MANIFEST / INDEX are pointed at it for each test). The rules behind them are the
module's own: only licensed downloads, a download cap that stops the run cleanly, and AI-generated stock skipped.
"""
import argparse, contextlib, csv, glob, io, json, os, subprocess, sys, tempfile, types, unittest, urllib.error, zipfile
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import magnific_library as ml


class FakeResponse(io.BytesIO):
    """What urlopen returns: a readable body that also works as a context manager (BytesIO already does)."""


def http_error(code, body=''):
    return urllib.error.HTTPError('https://api.example/x', code, 'err', {}, io.BytesIO(body.encode()))


class Api(unittest.TestCase):
    def test_a_good_response_is_parsed_and_the_key_is_sent_in_both_headers(self):
        seen = {}

        def fake(req, timeout):
            seen['req'], seen['timeout'] = req, timeout
            return FakeResponse(b'{"data": [1, 2]}')
        with mock.patch('urllib.request.urlopen', fake):
            out = ml.api('/v1/icons', dict(term='ai', page=2), key='K123')
        self.assertEqual(out, {'data': [1, 2]})
        self.assertIn('/v1/icons?term=ai&page=2', seen['req'].full_url)
        headers = {k.lower(): v for k, v in seen['req'].header_items()}
        self.assertEqual(headers['x-magnific-api-key'], 'K123')
        self.assertEqual(headers['x-freepik-api-key'], 'K123')

    def test_a_429_stops_the_run_cleanly(self):
        with mock.patch('urllib.request.urlopen', side_effect=http_error(429, 'slow down')):
            with self.assertRaises(ml.LimitReached) as cm:
                ml.api('/v1/icons', key='k')
        self.assertIn('429', str(cm.exception))

    def test_any_error_that_mentions_a_limit_counts_as_the_cap(self):
        with mock.patch('urllib.request.urlopen', side_effect=http_error(400, 'Daily LIMIT exceeded')):
            with self.assertRaises(ml.LimitReached):
                ml.api('/v1/icons', key='k')

    def test_a_403_skips_that_item_and_keeps_the_reason(self):
        with mock.patch('urllib.request.urlopen', side_effect=http_error(403, 'premium only')):
            self.assertEqual(ml.api('/v1/resources/1/download', key='k'), {'_skip': 'premium only'})

    def test_other_errors_are_raised(self):
        with mock.patch('urllib.request.urlopen', side_effect=http_error(500, 'boom')):
            with self.assertRaises(urllib.error.HTTPError):
                ml.api('/v1/icons', key='k')


class Search(unittest.TestCase):
    def call(self, kind, **extra):
        with mock.patch.object(ml, 'api', return_value={}) as api:
            ml.search(kind, 'robot', 3, 'KEY', extra)
        return api.call_args[0]

    def test_icons_use_per_page(self):
        path, params, key = self.call('icon')
        self.assertEqual((path, key), ('/v1/icons', 'KEY'))
        self.assertEqual(params, dict(term='robot', page=3, per_page=50))

    def test_videos_use_limit(self):
        path, params, _ = self.call('video')
        self.assertEqual(path, '/v1/videos')
        self.assertEqual(params, dict(term='robot', page=3, limit=50))

    def test_photos_and_vectors_filter_resources_by_content_type(self):
        for kind in ('photo', 'vector'):
            path, params, _ = self.call(kind)
            self.assertEqual(path, '/v1/resources')
            self.assertEqual(params[f'filters[content_type][{kind}]'], 1)

    def test_the_plans_extra_parameters_are_passed_on(self):
        _, params, _ = self.call('icon', style='outline')
        self.assertEqual(params['style'], 'outline')


class AiFilter(unittest.TestCase):
    def test_the_three_places_a_provider_marks_ai_content(self):
        self.assertTrue(ml.is_ai({'ai_generated': True}))
        self.assertTrue(ml.is_ai({'is_ai_generated': True}))
        self.assertTrue(ml.is_ai({'meta': {'is_ai_generated': True}}))

    def test_unmarked_and_missing_flags_are_not_ai(self):
        self.assertFalse(ml.is_ai({}))
        self.assertFalse(ml.is_ai({'ai_generated': False, 'meta': None}))
        self.assertFalse(ml.is_ai({'meta': {}}))


class LibraryFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.lib = os.path.join(tmp.name, 'assets')
        for name, value in (('LIB', self.lib), ('MANIFEST', os.path.join(self.lib, 'manifest.csv')),
                            ('INDEX', os.path.join(self.lib, 'asset_index.csv'))):
            patcher = mock.patch.object(ml, name, value); patcher.start(); self.addCleanup(patcher.stop)

    def row(self, iid, kind='icon', theme='ai'):
        return dict(id=iid, type=kind, theme=theme, file=f'{kind}s/{theme}/{iid}.svg', style='outline',
                    licence='Magnific/Freepik subscriber licence', title=f'Item {iid}', source=f'magnific:{kind}:{iid}')

    def read(self, path):
        with open(path, newline='') as f:
            return list(csv.DictReader(f))

    def test_nothing_is_done_before_the_first_download(self):
        self.assertEqual(ml.done_ids(), set())

    def test_record_creates_the_library_with_one_header_and_appends_rows(self):
        ml.record(self.row('1')); ml.record(self.row('2'))
        with open(ml.MANIFEST) as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], ','.join(ml.FIELDS))
        self.assertEqual(len(lines), 3)

    def test_done_ids_are_type_and_id_pairs_so_a_resume_skips_them(self):
        ml.record(self.row('1')); ml.record(self.row('1', kind='photo', theme='desk'))
        self.assertEqual(ml.done_ids(), {('icon', '1'), ('photo', '1')})

    def test_index_copies_the_manifest_and_returns_its_path(self):
        ml.record(self.row('1')); ml.record(self.row('2'))
        path = ml.index()
        self.assertEqual(path, ml.INDEX)
        self.assertEqual([r['id'] for r in self.read(path)], ['1', '2'])

    def test_a_manifest_saved_by_excel_with_a_byte_order_mark_is_still_read_and_indexed(self):
        ml.record(self.row('1')); ml.record(self.row('2'))
        with open(ml.MANIFEST, encoding='utf-8', newline='') as f: text = f.read()
        with open(ml.MANIFEST, 'w', encoding='utf-8-sig', newline='') as f: f.write(text)   # what Excel's "CSV UTF-8" save does
        self.assertEqual(ml.done_ids(), {('icon', '1'), ('icon', '2')})   # was a KeyError: the first column was called '\ufeffid'
        self.assertEqual([r['id'] for r in self.read(ml.index())], ['1', '2'])
        ml.record(self.row('3'))   # a resume appends below the header and the mark
        self.assertEqual(ml.done_ids(), {('icon', '1'), ('icon', '2'), ('icon', '3')})

    def test_a_column_added_to_the_manifest_by_hand_is_left_out_of_the_index_instead_of_emptying_it(self):
        ml.record(self.row('1')); ml.record(self.row('2'))
        with open(ml.MANIFEST, encoding='utf-8', newline='') as f: rows = list(csv.DictReader(f))
        with open(ml.MANIFEST, 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, ml.FIELDS + ['note']); w.writeheader(); [w.writerow({**r, 'note': 'check the licence'}) for r in rows]
        with open(ml.INDEX, 'w', encoding='utf-8') as f: f.write('old index\n')
        got = self.read(ml.index())   # was a ValueError after the old index had already been emptied
        self.assertEqual([r['id'] for r in got], ['1', '2'])
        self.assertEqual(list(got[0]), ml.FIELDS)

    def test_index_before_any_download_writes_just_the_header(self):
        path = ml.index()
        self.assertEqual(self.read(path), [])
        with open(path) as f:
            self.assertEqual(f.read().strip(), ','.join(ml.FIELDS))

    def test_a_kannada_title_survives_record_and_index_and_is_stored_as_utf_8(self):
        title = '\u0cb9\u0cc7\u0c97\u0cc6 \u0c87\u0ca6\u0cc6 \u2014 desk'
        ml.record(dict(self.row('1'), title=title))
        self.assertEqual([r['title'] for r in ml._rows()], [title])
        with open(ml.index(), 'rb') as f:
            self.assertIn(title.encode('utf-8'), f.read())
        with open(ml.MANIFEST, 'rb') as f:
            self.assertIn(title.encode('utf-8'), f.read())

    def test_load_json_reads_utf_8(self):
        path = os.path.join(self.lib, 'plan.json'); os.makedirs(self.lib, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{"theme": "\u0cb9\u0cc7\u0c97\u0cc6"}')
        self.assertEqual(ml._load_json(path), {'theme': '\u0cb9\u0cc7\u0c97\u0cc6'})

    def test_the_manifest_round_trips_when_the_platform_default_encoding_is_ascii(self):
        """A child Python started with an ASCII default encoding: record() and _rows() must still carry a Kannada title."""
        import subprocess
        title = '\u0cb9\u0cc7\u0c97\u0cc6'
        code = ('import sys; sys.path[:0] = [%a]; import magnific_library as ml; ml.LIB = %a; ml.MANIFEST = %a; ml.INDEX = %a; '
                'ml.record(dict(id="1", type="icon", theme="ai", file="f", style="s", licence="l", title=%a, source="m")); '
                'assert [r["title"] for r in ml._rows()] == [%a]; ml.index()'
                % (os.path.join(ROOT, 'tools'), self.lib, ml.MANIFEST, ml.INDEX, title, title))
        env = dict(os.environ, LC_ALL='C', PYTHONCOERCECLOCALE='0', PYTHONUTF8='0')
        r = subprocess.run([sys.executable, '-X', 'utf8=0', '-c', code], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(ml.INDEX, 'rb') as f:
            self.assertIn(title.encode('utf-8'), f.read())


class Build(unittest.TestCase):
    """build(): the download loop. search(), api() and fetch() are fakes that record what they were asked, so the tests see which
    endpoints are used, what is skipped and where the files and manifest rows go."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp = tmp.name
        self.lib = os.path.join(self.tmp, 'assets')
        for name, value in (('LIB', self.lib), ('MANIFEST', os.path.join(self.lib, 'manifest.csv')), ('INDEX', os.path.join(self.lib, 'asset_index.csv'))):
            patcher = mock.patch.object(ml, name, value); patcher.start(); self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {'MAGNIFIC_API_KEY': 'k'}); env.start(); self.addCleanup(env.stop)
        self.pages, self.downloads, self.fetched, self.svgs, self.api_calls, self.searches = {}, {}, [], [], [], []
        for target, fake in (('search', self.fake_search), ('api', self.fake_api), ('fetch', self.fake_fetch), ('png512', self.svgs.append)):
            patcher = mock.patch.object(ml, target, fake); patcher.start(); self.addCleanup(patcher.stop)
        patcher = mock.patch.object(ml.time, 'sleep', lambda s: None); patcher.start(); self.addCleanup(patcher.stop)

    def fake_search(self, kind, term, page, key, extra):
        self.searches.append((kind, page))
        return {'data': self.pages.get((kind, page), [])}

    def fake_api(self, path, params=None, key=None):
        self.api_calls.append((path, params))
        iid = path.split('/')[3]
        if isinstance(self.downloads.get(iid), Exception): raise self.downloads[iid]
        return self.downloads.get(iid, {'data': {'url': f'https://cdn.example/{iid}', 'filename': f'{iid}.svg'}})

    def fake_fetch(self, url, dest):
        self.fetched.append((url, dest)); os.makedirs(os.path.dirname(dest), exist_ok=True); open(dest, 'wb').close()

    def run_build(self, jobs, **kw):
        plan = os.path.join(self.tmp, 'plan.json')
        with open(plan, 'w', encoding='utf-8') as f: json.dump({'jobs': jobs}, f)
        args = argparse.Namespace(plan=plan, max=kw.pop('max', 95), sleep=0, allow_ai=kw.pop('allow_ai', False))
        out = io.StringIO()
        with contextlib.redirect_stdout(out): ml.build(args)
        return out.getvalue()

    def manifest(self):
        with open(ml.MANIFEST, newline='', encoding='utf-8') as f: return list(csv.DictReader(f))

    def job(self, kind='icon', theme='ai', count=5, **kw):
        return dict(type=kind, theme=theme, query='robot', count=count, **kw)

    def test_no_api_key_stops_before_anything_is_read(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit) as cm: self.run_build([self.job()])
        self.assertIn('MAGNIFIC_API_KEY', str(cm.exception))
        self.assertEqual(self.api_calls, [])

    def test_a_plan_that_is_missing_broken_or_lacks_keys_is_named_and_nothing_is_downloaded(self):
        plan = os.path.join(self.tmp, 'plan.json')
        for label, text, said in (('missing', None, 'cannot read it'), ('not json', '{bad', 'is not valid JSON'),
                                  ('list', '[]', 'must be {"jobs"'), ('no jobs', '{}', 'must be {"jobs"'),
                                  ('job without keys', '{"jobs": [{"type": "icon"}]}', 'jobs[0] has no theme; jobs[0] has no query; jobs[0] has no count')):
            with self.subTest(label):
                if text is not None:
                    with open(plan, 'w', encoding='utf-8') as f: f.write(text)
                elif os.path.exists(plan): os.remove(plan)
                with self.assertRaises(SystemExit) as cm: ml.build(argparse.Namespace(plan=plan, max=95, sleep=0, allow_ai=False))
                self.assertIn(said, str(cm.exception))
                self.assertIn(plan, str(cm.exception))
                self.assertTrue(str(cm.exception).endswith('nothing was downloaded'))
                self.assertEqual((self.searches, self.api_calls, self.fetched), ([], [], []))
                self.assertFalse(os.path.exists(self.lib))

    def test_a_job_value_of_the_wrong_type_stops_before_the_first_job_spends_a_download(self):
        self.pages = {('icon', 1): [{'id': 1}]}
        for bad, said in ((dict(count='60'), 'jobs[1].count must be a whole number'), (dict(theme=7), 'jobs[1].theme must be text'),
                          (dict(params=['x']), 'jobs[1].params must be an object')):
            with self.subTest(said):
                with self.assertRaises(SystemExit) as cm: self.run_build([self.job(), dict(self.job(), **bad)])
                self.assertIn(said, str(cm.exception)); self.assertEqual((self.searches, self.fetched), ([], []))

    def test_files_come_only_from_the_licensed_download_endpoints(self):
        self.pages = {('icon', 1): [{'id': 1}], ('video', 1): [{'id': 2}], ('photo', 1): [{'id': 3}], ('vector', 1): [{'id': 4}]}
        self.run_build([self.job(kind) for kind in ('icon', 'video', 'photo', 'vector')])
        self.assertEqual(self.api_calls, [('/v1/icons/1/download', {'format': 'svg'}), ('/v1/videos/2/download', None),
                                          ('/v1/resources/3/download', {'image_size': 'original'}), ('/v1/resources/4/download', None)])
        self.assertTrue(all(url.startswith('https://cdn.example/') for url, _ in self.fetched))

    def test_a_photo_job_can_ask_for_another_image_size(self):
        self.pages = {('photo', 1): [{'id': 3}]}
        self.run_build([self.job('photo', image_size='large')])
        self.assertEqual(self.api_calls, [('/v1/resources/3/download', {'image_size': 'large'})])

    def test_ai_generated_stock_is_skipped_unless_allowed(self):
        self.pages = {('icon', 1): [{'id': 1, 'ai_generated': True}, {'id': 2}]}
        self.run_build([self.job()])
        self.assertEqual([r['id'] for r in self.manifest()], ['2'])
        self.run_build([self.job(theme='ai2')], allow_ai=True)             # 2 is in the manifest already, so only the AI one is new
        self.assertEqual([(r['id'], r['theme']) for r in self.manifest()], [('2', 'ai'), ('1', 'ai2')])

    def test_what_the_manifest_already_has_is_not_downloaded_again(self):
        self.pages = {('icon', 1): [{'id': 1}, {'id': 2}]}
        self.run_build([self.job()]); first = len(self.fetched)
        self.run_build([self.job(count=9)])                                # a re-run, with a bigger count: nothing new to get
        self.assertEqual((first, len(self.fetched)), (2, 2))
        self.assertEqual(len(self.manifest()), 2)

    def test_a_job_stops_at_its_count_and_counts_what_the_theme_already_has(self):
        self.pages = {('icon', 1): [{'id': i} for i in range(1, 8)]}
        self.run_build([self.job(count=3)])
        self.assertEqual(len(self.manifest()), 3)
        self.run_build([self.job(count=4)])                                # one more to make 4 for the theme
        self.assertEqual(len(self.manifest()), 4)

    def test_max_stops_the_whole_run_even_in_the_middle_of_a_job(self):
        self.pages = {('icon', 1): [{'id': i} for i in range(1, 8)]}
        self.pages[('icon', 2)] = [{'id': i} for i in range(8, 12)]
        self.run_build([self.job(count=7), self.job(theme='other', count=7)], max=2)
        self.assertEqual(len(self.manifest()), 2)
        self.assertEqual({r['theme'] for r in self.manifest()}, {'ai'})
        self.assertEqual(self.searches, [('icon', 1)])                      # no more pages are asked for once the cap is reached

    def test_a_job_ends_when_the_search_runs_out_of_results(self):
        self.pages = {('icon', 1): [{'id': 1}], ('icon', 2): [{'id': 2}]}
        self.run_build([self.job(count=9)])
        self.assertEqual([r['id'] for r in self.manifest()], ['1', '2'])    # page 3 is empty: stop, not loop for ever

    def test_a_refused_item_and_an_item_without_a_url_are_skipped_and_not_counted(self):
        self.pages = {('icon', 1): [{'id': 1}, {'id': 2}, {'id': 3}]}
        self.downloads = {'1': {'_skip': 'not on your plan'}, '2': {'data': {'filename': 'two.svg'}}}
        self.run_build([self.job(count=1)])
        self.assertEqual([r['id'] for r in self.manifest()], ['3'])

    def test_the_file_is_named_by_theme_and_id_without_spaces_and_the_row_says_where_it_is(self):
        self.pages = {('icon', 1): [{'id': 7, 'title': 'Robot head'}]}
        self.downloads = {'7': {'data': {'url': 'https://cdn.example/7', 'filename': 'robot head.svg'}}}
        self.run_build([self.job(style='outline')])
        dest = os.path.join(self.lib, 'icons', 'ai', 'ai_7_robot-head.svg')
        self.assertEqual(self.fetched, [('https://cdn.example/7', dest)])
        row = self.manifest()[0]
        self.assertEqual((row['file'], row['style'], row['title'], row['source']), (os.path.join('icons', 'ai', 'ai_7_robot-head.svg'), 'outline', 'Robot head', 'magnific:icon:7'))

    def test_the_licence_says_premium_for_premium_items_and_titles_are_cut_to_120_characters(self):
        self.pages = {('icon', 1): [{'id': 1, 'premium': True, 'name': 'N' * 200}, {'id': 2, 'licenses': [{'type': 'premium'}]}, {'id': 3}]}
        self.run_build([self.job()])
        licences = {r['id']: r['licence'] for r in self.manifest()}
        self.assertTrue(licences['1'].endswith('(premium)') and licences['2'].endswith('(premium)'))
        self.assertEqual(licences['3'], 'Magnific/Freepik subscriber licence')
        self.assertEqual(len(self.manifest()[0]['title']), 120)

    def test_only_svg_icons_get_a_512_px_png(self):
        self.pages = {('icon', 1): [{'id': 1}, {'id': 2}], ('vector', 1): [{'id': 3}]}
        self.downloads = {'2': {'data': {'url': 'https://cdn.example/2', 'filename': 'two.png'}}}
        self.run_build([self.job('icon'), self.job('vector')])
        self.assertEqual([os.path.basename(p) for p in self.svgs], ['ai_1_1.svg'])

    def test_the_download_cap_stops_the_run_cleanly_and_keeps_what_was_saved(self):
        self.pages = {('icon', 1): [{'id': 1}, {'id': 2}, {'id': 3}]}
        self.downloads = {'2': ml.LimitReached('429: limit')}
        out = self.run_build([self.job(), self.job(theme='later')])
        self.assertIn('Download limit reached', out); self.assertIn('Saved 1 this run', out)
        self.assertEqual([r['id'] for r in self.manifest()], ['1'])        # the second job never started
        self.assertTrue(os.path.exists(ml.INDEX))                          # and the index was still rebuilt

    def test_a_network_error_mid_run_stops_with_one_line_and_keeps_manifest_and_index_in_step(self):
        self.pages = {('icon', 1): [{'id': 1}, {'id': 2}, {'id': 3}]}
        self.downloads = {'2': http_error(500, 'boom')}
        with self.assertRaises(SystemExit) as cm: self.run_build([self.job(), self.job(theme='later')])
        said = str(cm.exception)
        self.assertTrue(said.startswith('stopped by HTTPError: HTTP Error 500'), said)
        self.assertTrue(said.endswith(f're-run later, it resumes from {ml.MANIFEST}'), said)
        self.assertEqual([r['id'] for r in self.manifest()], ['1'])             # what was saved is kept, and the second job never started
        with open(ml.INDEX, newline='', encoding='utf-8') as f: self.assertEqual([r['id'] for r in csv.DictReader(f)], ['1'])   # the index has it too

    def test_other_errors_of_the_connection_and_the_disk_end_the_same_way(self):
        self.pages = {('icon', 1): [{'id': 1}]}
        for label, target, error in (('no connection', 'search', urllib.error.URLError('no route to host')),
                                     ('timeout while downloading the file', 'fetch', TimeoutError('timed out')),
                                     ('disk full', 'fetch', OSError(28, 'No space left on device'))):
            with self.subTest(label), mock.patch.object(ml, target, side_effect=error):
                with self.assertRaises(SystemExit) as cm: self.run_build([self.job()])
                self.assertIn(f'stopped by {type(error).__name__}: ', str(cm.exception))
                self.assertTrue(os.path.exists(ml.INDEX))                          # the index is written even when nothing was downloaded
                self.assertFalse(os.path.exists(ml.MANIFEST))                      # and a file that was not fully downloaded gets no row

    def test_an_error_that_is_not_about_the_connection_or_disk_is_not_hidden(self):
        self.pages = {('icon', 1): [{'id': 1}]}
        self.downloads = {'1': RuntimeError('a bug')}
        with self.assertRaises(RuntimeError): self.run_build([self.job()])


class Fetch(unittest.TestCase):
    """fetch(): the download itself, which `build` tests replace by a fake. urlopen returns an in-memory body, so nothing is downloaded."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name

    def fetch(self, body, dest):
        class Body(FakeResponse):
            reads = []
            def read(self, n=-1): Body.reads.append(n); return super().read(n)
        with mock.patch('urllib.request.urlopen', return_value=Body(body)) as opened:
            ml.fetch('https://cdn.example/a.zip', dest)
        self.opened, self.reads = opened, Body.reads

    def test_a_body_of_several_megabytes_is_written_whole_into_a_folder_that_did_not_exist(self):
        body = os.urandom((5 << 19) + 123)                                   # 2.5 MiB and a bit: two full pieces and a part one
        dest = os.path.join(self.dir, 'icons', 'ai', 'a.zip')
        self.fetch(body, dest)
        with open(dest, 'rb') as f: self.assertEqual(f.read(), body)
        self.opened.assert_called_once_with('https://cdn.example/a.zip', timeout=300)

    def test_it_reads_the_body_in_pieces_of_1_mib_until_it_is_empty(self):
        self.fetch(b'x' * (2 << 20), os.path.join(self.dir, 'a.bin'))
        self.assertEqual(self.reads, [1 << 20, 1 << 20, 1 << 20])            # two full pieces, then the empty read that ends the loop

    def test_an_empty_body_makes_an_empty_file(self):
        dest = os.path.join(self.dir, 'empty.bin')
        self.fetch(b'', dest)
        self.assertEqual(os.path.getsize(dest), 0)

    def test_a_file_that_is_already_there_is_replaced(self):
        dest = os.path.join(self.dir, 'a.bin')
        with open(dest, 'wb') as f: f.write(b'old and longer than the new one')
        self.fetch(b'new', dest)
        with open(dest, 'rb') as f: self.assertEqual(f.read(), b'new')


    def failing_fetch(self, dest, exc=ConnectionResetError('reset by peer')):
        class Body(FakeResponse):
            calls = 0
            def read(self, n=-1):
                Body.calls += 1
                if Body.calls == 2: raise exc              # the connection drops after the first 1 MiB
                return super().read(n)
        with mock.patch('urllib.request.urlopen', return_value=Body(b'x' * (3 << 20))), self.assertRaises(type(exc)):
            ml.fetch('https://cdn.example/a.zip', dest)

    def test_a_download_that_fails_half_way_leaves_nothing_under_the_final_name_or_as_a_part_file(self):
        dest = os.path.join(self.dir, 'icons', 'a.zip')
        self.failing_fetch(dest)
        self.assertEqual(os.listdir(os.path.dirname(dest)), [])

    def test_a_failed_download_keeps_the_complete_file_that_was_already_there(self):
        dest = os.path.join(self.dir, 'a.zip')
        with open(dest, 'wb') as f: f.write(b'complete older copy')
        self.failing_fetch(dest)
        with open(dest, 'rb') as f: self.assertEqual(f.read(), b'complete older copy')
        self.assertEqual(os.listdir(self.dir), ['a.zip'])

    def test_ctrl_c_during_a_download_cleans_up_too(self):
        dest = os.path.join(self.dir, 'a.zip')
        self.failing_fetch(dest, KeyboardInterrupt())
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_finished_download_leaves_no_part_file(self):
        dest = os.path.join(self.dir, 'a.zip')
        self.fetch(b'abc', dest)
        self.assertEqual(os.listdir(self.dir), ['a.zip'])


class DriveChildren(unittest.TestCase):
    """drive_children against a stand-in Drive service that serves a folder in pages and records what it was asked."""
    def service(self, pages):
        calls = []
        class Files:
            def list(self, **kw):
                calls.append(kw); n = int(kw['pageToken'] or 0)
                return mock.Mock(execute=lambda: pages[n])
        return mock.Mock(files=lambda: Files()), calls

    def test_every_page_is_read_not_just_the_first_hundred(self):
        pages = [{'files': [{'id': 'a'}, {'id': 'b'}], 'nextPageToken': '1'}, {'files': [{'id': 'c'}], 'nextPageToken': '2'}, {'files': [{'id': 'd'}]}]
        svc, calls = self.service(pages)
        self.assertEqual([f['id'] for f in ml.drive_children(svc, 'ROOT')], ['a', 'b', 'c', 'd'])
        self.assertEqual([c['pageToken'] for c in calls], [None, '1', '2'])

    def test_the_query_asks_for_the_folders_untrashed_children_in_big_pages_with_the_next_token(self):
        svc, calls = self.service([{'files': []}])
        self.assertEqual(list(ml.drive_children(svc, 'F1')), [])
        self.assertEqual(calls[0]['q'], "'F1' in parents and trashed=false"); self.assertEqual(calls[0]['pageSize'], 1000)
        self.assertEqual(calls[0]['fields'], 'nextPageToken,files(id,name,mimeType)')

    def test_a_page_without_a_files_key_is_an_empty_folder(self):
        svc, _ = self.service([{}]); self.assertEqual(list(ml.drive_children(svc, 'F1')), [])


class PullNeedsGoogleLibraries(unittest.TestCase):
    """pull() reads the Drive library, so a machine without the Google client libraries gets drive_publish's pip line, not a traceback."""

    def test_a_machine_without_the_google_client_libraries_gets_the_pip_line(self):
        # None in sys.modules makes `import googleapiclient...` raise ImportError, as on a machine that never installed it
        blocked = {name: None for name in ('googleapiclient', 'googleapiclient.http', 'googleapiclient.discovery')}
        with mock.patch.dict(sys.modules, blocked), self.assertRaises(SystemExit) as cm:
            ml.pull(argparse.Namespace(root=None))
        self.assertIn('needs the Google client libraries', str(cm.exception)); self.assertIn('pip install google-api-python-client', str(cm.exception))


class UnpackAndPull(unittest.TestCase):
    """unpack() and pull(): a library that goes up to Drive as ZIPs (zips()) must come back, on a new machine, in the layout build() writes and the
    renderer reads: LIB/<type>s/<theme>/<file>, with an icon's 512 px PNG in LIB/icons_png512/<theme>/. Drive, the Google client library and the
    download are stand-ins, so nothing is fetched."""
    FOLDER = 'application/vnd.google-apps.folder'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.src = os.path.join(self.tmp.name, 'src'); self.lib = os.path.join(self.tmp.name, 'lib')
        patcher = mock.patch.object(ml, 'LIB', self.src); patcher.start(); self.addCleanup(patcher.stop)

    def write(self, rel, data=b'x'):
        path = os.path.join(self.src, rel); os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f: f.write(data)

    def tree(self, root):
        return sorted(os.path.relpath(os.path.join(d, f), root).replace(os.sep, '/') for d, _, fs in os.walk(root) for f in fs)

    def make_library(self):
        for rel in ('icons/ai/ai_1_a.svg', 'icons/ai/ai_2_b.svg', 'icons_png512/ai/ai_1_a.png', 'icons_png512/ai/ai_2_b.png',
                    'vectors/tech-bg/tech_9_v.png', 'photos/desk/desk_3_p.jpg', 'videos/loops/loops_4_l.mp4'): self.write(rel, rel.encode())

    def test_what_zips_packs_unpack_puts_back_where_build_wrote_it(self):
        self.make_library(); want = self.tree(self.src)
        made = ml.zips(); self.assertEqual(len(made), 4)
        with mock.patch.object(ml, 'LIB', self.lib):
            for zp in made: typ = os.path.basename(zp).split('_')[0]; ml.unpack(zp, typ)
        got = self.tree(self.lib)
        self.assertEqual(got, want)
        with open(os.path.join(self.lib, 'icons_png512', 'ai', 'ai_2_b.png'), 'rb') as f: self.assertEqual(f.read(), b'icons_png512/ai/ai_2_b.png')

    def test_a_pulled_icon_theme_lists_files_not_folders(self):
        self.make_library(); made = ml.zips()
        with mock.patch.object(ml, 'LIB', self.lib):
            for zp in made: ml.unpack(zp, os.path.basename(zp).split('_')[0])
        # assets.files() falls back to LIB/<kind>s/<theme>/*, and every entry of it has to be an icon, not an svg/ or png512/ folder
        self.assertTrue(all(os.path.isfile(p) for p in glob.glob(os.path.join(self.lib, 'icons', 'ai', '*'))))
        self.assertEqual(sorted(os.listdir(os.path.join(self.lib, 'icons', 'ai'))), ['ai_1_a.svg', 'ai_2_b.svg'])

    def test_a_member_of_another_shape_is_extracted_as_stored_and_cannot_leave_the_library(self):
        zp = os.path.join(self.tmp.name, 'odd.zip')
        with zipfile.ZipFile(zp, 'w') as z:
            for name in ('README.txt', 'a/b/c/d.txt', '../evil.txt', 'ai/../x.svg', 'ai/svg/ok.svg'): z.writestr(name, name)
        with mock.patch.object(ml, 'LIB', self.lib): ml.unpack(zp, 'icons')
        self.assertIn('icons/README.txt', self.tree(self.lib)); self.assertIn('icons/a/b/c/d.txt', self.tree(self.lib)); self.assertIn('icons/ai/ok.svg', self.tree(self.lib))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, 'evil.txt')))
        self.assertTrue(all(os.path.abspath(os.path.join(self.lib, p)).startswith(self.lib + os.sep) for p in self.tree(self.lib)))

    def drive(self, tree, blobs, fail_first=False):
        """Stand-ins for drive_publish, the Google download helper and drive_children: `tree` maps a folder id to its entries, `blobs` a file id to its
        bytes. Returns the modules to put in sys.modules and the list of file ids asked for; with fail_first the first download dies half way."""
        asked = []; state = {'fail': fail_first}
        dp = types.ModuleType('drive_publish'); dp.FOLDER = self.FOLDER
        dp.service = lambda: types.SimpleNamespace(files=lambda: types.SimpleNamespace(get_media=lambda fileId: asked.append(fileId) or fileId))
        http = types.ModuleType('googleapiclient.http')
        class Download:
            def __init__(self, fh, req): self.fh, self.req = fh, req
            def next_chunk(self):
                self.fh.write(blobs[self.req][:3])
                if state['fail']: state['fail'] = False; raise OSError('connection lost')
                self.fh.write(blobs[self.req][3:]); return None, True
        http.MediaIoBaseDownload = Download
        pkg = types.ModuleType('googleapiclient'); pkg.http = http
        return {'drive_publish': dp, 'googleapiclient': pkg, 'googleapiclient.http': http}, asked, (lambda svc, fid: iter(tree[fid]))

    def zip_bytes(self, members):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            for name, data in members.items(): z.writestr(name, data)
        return buf.getvalue()

    def pull(self, tree, blobs, **kw):
        modules, asked, children = self.drive(tree, blobs, **kw)
        out = io.StringIO()
        with mock.patch.dict(sys.modules, modules), mock.patch.object(ml, 'LIB', self.lib), mock.patch.object(ml, 'drive_children', children), \
             mock.patch.object(ml, '_load_json', lambda p: {'asset_library': {'id': 'ROOT'}}), contextlib.redirect_stdout(out):
            try: ml.pull(argparse.Namespace(root=None)); error = None
            except OSError as e: error = e
        return asked, out.getvalue(), error

    LIBRARY = {'ROOT': [{'id': 'f1', 'name': 'Icons', 'mimeType': FOLDER}, {'id': 'n1', 'name': 'notes.txt', 'mimeType': 'text/plain'},
                        {'id': 'i1', 'name': 'Asset Index', 'mimeType': 'text/csv'}],
               'f1': [{'id': 'z1', 'name': 'icons_ai_01.zip', 'mimeType': 'application/zip'}, {'id': 'p1', 'name': 'cover.png', 'mimeType': 'image/png'}]}

    def blobs(self):
        return {'z1': self.zip_bytes({'ai/svg/ai_1_a.svg': '<svg/>', 'ai/png512/ai_1_a.png': 'png'}), 'p1': b'PNGDATA', 'n1': b'x', 'i1': b'x'}

    def test_pull_unpacks_each_zip_into_the_library_layout_and_keeps_the_zip(self):
        asked, printed, error = self.pull(self.LIBRARY, self.blobs())
        self.assertIsNone(error)
        self.assertEqual(self.tree(self.lib), ['_drive/cover.png', '_drive/icons_ai_01.zip', 'icons/ai/ai_1_a.svg', 'icons_png512/ai/ai_1_a.png'])
        self.assertEqual(asked, ['z1', 'p1']); self.assertEqual(printed.splitlines(), ['pulled icons_ai_01.zip', 'pulled cover.png'])   # notes.txt and the index are not assets

    def test_a_second_pull_downloads_nothing_it_already_has(self):
        self.pull(self.LIBRARY, self.blobs()); asked, printed, error = self.pull(self.LIBRARY, self.blobs())
        self.assertEqual((asked, printed, error), ([], '', None))

    def test_a_download_that_dies_half_way_leaves_no_file_under_the_final_name_and_the_next_pull_finishes_it(self):
        asked, _, error = self.pull(self.LIBRARY, self.blobs(), fail_first=True)
        self.assertIsInstance(error, OSError); self.assertFalse(os.path.exists(os.path.join(self.lib, '_drive', 'icons_ai_01.zip')))
        self.assertFalse(os.path.exists(os.path.join(self.lib, 'icons')))              # and nothing was unpacked from the half file
        asked, printed, error = self.pull(self.LIBRARY, self.blobs())
        self.assertIsNone(error); self.assertIn('icons/ai/ai_1_a.svg', self.tree(self.lib)); self.assertIn('pulled icons_ai_01.zip', printed)

    def test_a_type_name_without_an_s_gets_one(self):
        lib = {'ROOT': [{'id': 'z2', 'name': 'photo_desk_01.zip', 'mimeType': 'application/zip'}]}
        self.pull(lib, {'z2': self.zip_bytes({'desk/jpg/desk_3_p.jpg': 'jpg'})})
        self.assertIn('photos/desk/desk_3_p.jpg', self.tree(self.lib))


class Upload(unittest.TestCase):
    """upload() with Drive replaced by a recorder: which Drive folder each ZIP and the index go to, and when the library folder is made."""
    def run_upload(self, drive_index, found=None):
        calls = []; found = found or {}
        dp = types.ModuleType('drive_publish'); dp.FOLDER = 'FOLDER'; dp.service = lambda: 'SVC'
        dp.find = lambda svc, name, parent, mime=None: calls.append(('find', name, parent)) or found.get(name)
        dp.folder = lambda svc, name, parent: calls.append(('folder', name, parent)) or {'id': name + '-id'}
        dp.upload = lambda svc, path, name, parent, mime, as_doc=False: calls.append(('upload', name, parent, mime, as_doc)) or {'name': name, 'webViewLink': 'LINK'}
        sizes = []
        def fake_zips(max_mb): sizes.append(max_mb); return ['/z/icons_ai_01.zip', '/z/vectors_tech-bg_01.zip']
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {'drive_publish': dp}), mock.patch.object(ml, 'zips', fake_zips), mock.patch.object(ml, 'index', lambda: '/z/asset_index.csv'), \
             mock.patch.object(ml, '_load_json', lambda p: drive_index), contextlib.redirect_stdout(out):
            ml.upload(argparse.Namespace(max_mb=3))
        return calls, sizes, out.getvalue()

    def test_zips_go_into_a_capitalised_folder_per_type_under_the_library_folder_named_in_drive_index(self):
        calls, sizes, printed = self.run_upload({'asset_library': {'id': 'LIBID'}})
        self.assertEqual(sizes, [3])                                                   # --max-mb reaches zips()
        self.assertEqual(calls, [('folder', 'Icons', 'LIBID'), ('upload', 'icons_ai_01.zip', 'Icons-id', 'application/zip', False),
                                 ('folder', 'Vectors', 'LIBID'), ('upload', 'vectors_tech-bg_01.zip', 'Vectors-id', 'application/zip', False),
                                 ('upload', 'Asset Index', 'LIBID', 'text/csv', False)])
        self.assertEqual(printed.splitlines(), ['up icons_ai_01.zip', 'up vectors_tech-bg_01.zip', 'index LINK'])

    def test_without_a_library_folder_in_drive_index_it_is_made_under_editing_pack(self):
        calls, _, _ = self.run_upload({}, found={'Editing Pack': {'id': 'EP'}})
        self.assertEqual(calls[:2], [('find', 'Editing Pack', 'root'), ('folder', ml.DRIVE_LIB_NAME, 'EP')])
        self.assertEqual(calls[2], ('folder', 'Icons', ml.DRIVE_LIB_NAME + '-id'))

    def test_without_an_editing_pack_folder_the_library_folder_is_made_at_the_top_of_drive(self):
        calls, _, _ = self.run_upload({'asset_library': {}})
        self.assertEqual(calls[:2], [('find', 'Editing Pack', 'root'), ('folder', ml.DRIVE_LIB_NAME, 'root')])


class CommandLine(unittest.TestCase):
    """The script's own argument checks, run as a program: they stop before the API key, the plan or the Drive libraries are looked at."""

    def run_script(self, *args):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'magnific_library.py'), *args], capture_output=True, text=True,
                           env={k: v for k, v in os.environ.items() if k != 'MAGNIFIC_API_KEY'})
        return r.returncode, r.stderr

    def test_a_negative_count_wait_or_zip_size_is_refused_with_the_option_and_the_value(self):
        for args, message in ((('build', '--sleep', '-1'), '--sleep must be 0 or more seconds (got -1)'),
                              (('build', '--max', '-1'), '--max must be 0 or more downloads (got -1)'),
                              (('upload', '--max-mb', '0'), '--max-mb must be above 0 (got 0)'),
                              (('upload', '--max-mb', '-3'), '--max-mb must be above 0 (got -3)'),
                              (('build', '--sleep', 'nan'), '--sleep must be 0 or more seconds (got nan)'),
                              (('build', '--sleep', 'inf'), '--sleep must be 0 or more seconds (got inf)'),
                              (('upload', '--max-mb', 'nan'), '--max-mb must be above 0 (got nan)'),
                              (('upload', '--max-mb', 'inf'), '--max-mb must be above 0 (got inf)')):
            with self.subTest(args=args):
                code, err = self.run_script(*args)
                self.assertEqual(code, 2); self.assertIn(message, err)

    def test_zero_is_fine_for_a_count_and_a_wait_so_the_next_check_the_missing_key_is_reached(self):
        code, err = self.run_script('build', '--max', '0', '--sleep', '0')
        self.assertIn('MAGNIFIC_API_KEY', err); self.assertNotIn('must be', err)


class Png512(unittest.TestCase):
    """png512(): the optional 512 px PNG of a downloaded SVG icon. cairosvg and rsvg-convert are fakes, so the tests do not depend on what is installed."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.svg = os.path.join(tmp.name, 'icons', 'ai', 'a.svg'); self.png = os.path.join(tmp.name, 'icons_png512', 'ai', 'a.png')
        os.makedirs(os.path.dirname(self.svg)); open(self.svg, 'w').close()

    def without_cairosvg(self):
        patcher = mock.patch.dict(sys.modules, {'cairosvg': None}); patcher.start(); self.addCleanup(patcher.stop)   # None makes `import cairosvg` fail

    def test_cairosvg_makes_the_png_when_it_is_installed(self):
        cairo = mock.Mock()
        with mock.patch.dict(sys.modules, {'cairosvg': cairo}), mock.patch.object(ml.subprocess, 'run') as run:
            ml.png512(self.svg)
        cairo.svg2png.assert_called_once_with(url=self.svg, write_to=self.png, output_width=512, output_height=512)
        run.assert_not_called(); self.assertTrue(os.path.isdir(os.path.dirname(self.png)))

    def test_rsvg_convert_is_the_fallback_and_a_failed_conversion_is_not_an_error(self):
        self.without_cairosvg()
        with mock.patch.object(ml.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)) as run:
            ml.png512(self.svg)
        run.assert_called_once_with(['rsvg-convert', '-w', '512', '-h', '512', '-o', self.png, self.svg], check=False)

    def test_with_neither_converter_installed_it_does_nothing_and_does_not_raise(self):
        self.without_cairosvg()
        with mock.patch.object(ml.subprocess, 'run', side_effect=FileNotFoundError(2, 'No such file or directory', 'rsvg-convert')):
            self.assertIsNone(ml.png512(self.svg))

    def test_an_error_inside_cairosvg_also_falls_back_to_rsvg_convert(self):
        cairo = mock.Mock(); cairo.svg2png.side_effect = ValueError('bad svg')
        with mock.patch.dict(sys.modules, {'cairosvg': cairo}), mock.patch.object(ml.subprocess, 'run') as run:
            ml.png512(self.svg)
        run.assert_called_once()


class Zips(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.lib = os.path.join(tmp.name, 'assets')
        patcher = mock.patch.object(ml, 'LIB', self.lib); patcher.start(); self.addCleanup(patcher.stop)

    def add(self, kind_dir, theme, name, size=1000):
        d = os.path.join(self.lib, kind_dir, theme); os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), 'wb') as f:
            f.write(b'x' * size)

    def test_a_theme_that_fits_goes_into_one_zip_named_by_type_theme_and_part(self):
        self.add('icons', 'ai', 'a.svg'); self.add('icons', 'ai', 'b.svg')
        made = ml.zips(max_mb=1)
        self.assertEqual([os.path.basename(z) for z in made], ['icons_ai_01.zip'])
        with zipfile.ZipFile(made[0]) as z:
            self.assertEqual(sorted(z.namelist()), ['ai/svg/a.svg', 'ai/svg/b.svg'])

    def test_a_theme_over_the_size_limit_is_split_into_numbered_parts(self):
        for n in 'abc':
            self.add('photos', 'desk', f'{n}.jpg')
        made = ml.zips(max_mb=0.0025)               # 2,500 bytes: two 1,000-byte files fit, the third starts part 2
        self.assertEqual([os.path.basename(z) for z in made], ['photos_desk_01.zip', 'photos_desk_02.zip'])
        with zipfile.ZipFile(made[0]) as z:
            self.assertEqual(len(z.namelist()), 2)
        with zipfile.ZipFile(made[1]) as z:
            self.assertEqual(len(z.namelist()), 1)

    def test_each_theme_gets_its_own_zip_and_an_empty_library_gets_none(self):
        self.assertEqual(ml.zips(), [])
        self.add('icons', 'ai', 'a.svg'); self.add('vectors', 'tech-bg', 'v.png')
        names = sorted(os.path.basename(z) for z in ml.zips())
        self.assertEqual(names, ['icons_ai_01.zip', 'vectors_tech-bg_01.zip'])

    def test_the_512_px_pngs_of_icons_ride_along_in_the_same_zip(self):
        self.add('icons', 'ai', 'a.svg'); self.add('icons_png512', 'ai', 'a.png')
        with zipfile.ZipFile(ml.zips()[0]) as z:
            self.assertEqual(sorted(z.namelist()), ['ai/png512/a.png', 'ai/svg/a.svg'])

    def test_running_it_again_does_not_zip_the_zips(self):
        self.add('icons', 'ai', 'a.svg')
        ml.zips(); again = ml.zips()
        self.assertEqual([os.path.basename(z) for z in again], ['icons_ai_01.zip'])


if __name__ == '__main__':
    unittest.main()
