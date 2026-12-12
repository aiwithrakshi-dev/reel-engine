"""Tests for the offline parts of tools/magnific_library.py: the API error handling, the search endpoints, the AI-content
filter, the manifest / index files and the ZIP splitting used for the Drive upload.

Run from the repo root:
    python3 -m unittest discover -s tests -v

No network, API key or Drive account is used: urllib's urlopen is replaced by a fake, and the library folder is a
temporary one (the module's LIB / MANIFEST / INDEX are pointed at it for each test). The rules behind them are the
module's own: only licensed downloads, a download cap that stops the run cleanly, and AI-generated stock skipped.
"""
import csv, io, os, sys, tempfile, unittest, urllib.error, zipfile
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
