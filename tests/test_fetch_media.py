"""Tests for tools/fetch_media.py: get() (what counts as a finished download, what is left on disk after a failed one, and the
reason it records (WHY) for the "could not fetch <url>: <reason>" line) and the script's whole run (which images it takes from a page,
which it skips, --max / --minw / --videos / --start, sources.csv and the contact sheet), against a fake curl.

Run from the repo root:
    python3 -m unittest discover -s tests -v

fetch_media.py is a script: importing it parses the command line and starts fetching. So the get() and srcset_largest() tests take only those (and the
WHY variable get() sets) out of the file with `ast` and run it against a fake curl; they need nothing but the standard library. The run
tests start the whole script as a program, with a fake `curl` first on the PATH that serves local files for made-up URLs (no network),
and need NumPy and OpenCV, as the script does; they are skipped on Windows, where the fake curl cannot be run.
"""
import ast, csv, json, os, stat, subprocess, sys, tempfile, types, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load():
    path = os.path.join(ROOT, 'tools', 'fetch_media.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in ('get', 'srcset_largest'))
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'WHY' for t in n.targets))]
    ns = {'os': os, 'sys': sys, 'subprocess': types.SimpleNamespace(run=None), 'UA': 'test-agent'}
    exec(compile(ast.Module(keep, []), path, 'exec'), ns)
    return ns


class Get(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.path = os.path.join(tmp.name, 'm00.jpg')
        self.ns = _load()

    def curl(self, code='200', size=5000, err=''):
        """Run get() against a curl that leaves `size` bytes at the output path (none if size is None), prints `code` and `err`."""
        def fake(cmd, **kw):
            if size is not None:
                with open(cmd[cmd.index('-o') + 1], 'wb') as f: f.write(b'x' * size)
            return types.SimpleNamespace(stdout=code, stderr=err)
        self.ns['subprocess'] = types.SimpleNamespace(run=fake, CalledProcessError=Exception)
        return self.ns['get']('https://example.com/a.jpg', self.path)

    def test_an_http_200_with_more_than_2000_bytes_is_kept(self):
        self.assertTrue(self.curl()); self.assertTrue(os.path.exists(self.path)); self.assertEqual(self.ns['WHY'], '')

    def test_a_404_page_curl_saved_is_removed_and_the_status_is_the_reason(self):
        self.assertFalse(self.curl(code='404')); self.assertFalse(os.path.exists(self.path)); self.assertEqual(self.ns['WHY'], 'HTTP 404')

    def test_a_200_page_of_2000_bytes_or_less_is_an_error_page_or_a_pixel(self):
        self.assertFalse(self.curl(size=2000)); self.assertFalse(os.path.exists(self.path)); self.assertEqual(self.ns['WHY'], 'the page is under 2000 bytes')

    def test_a_curl_failure_gives_the_last_line_curl_printed(self):
        self.assertFalse(self.curl(code='000', size=None, err='curl: (6) Could not resolve host: nope.example\n'))
        self.assertEqual(self.ns['WHY'], 'curl: (6) Could not resolve host: nope.example')

    def test_a_machine_without_curl_stops_with_a_message(self):
        def gone(cmd, **kw): raise FileNotFoundError('curl')
        self.ns['subprocess'] = types.SimpleNamespace(run=gone)
        with self.assertRaises(SystemExit) as cm: self.ns['get']('https://example.com/a.jpg', self.path)
        self.assertIn('needs curl', str(cm.exception))


class SrcsetLargest(unittest.TestCase):
    def largest(self, value): return _load()['srcset_largest'](value)

    def test_the_last_rendition_is_the_largest_with_either_kind_of_descriptor_and_with_or_without_a_space_after_the_comma(self):
        self.assertEqual(self.largest('/a.jpg 400w, /b.jpg 1600w'), '/b.jpg')
        self.assertEqual(self.largest('a.jpg 1x,b.jpg 2x'), 'b.jpg')
        self.assertEqual(self.largest('a.jpg, b.jpg'), 'b.jpg'); self.assertEqual(self.largest('one.jpg'), 'one.jpg')

    def test_a_url_may_hold_commas_as_an_image_cdns_do(self):
        # splitting on every comma gave "h_600/b.jpg", a path that does not exist
        self.assertEqual(self.largest('https://c.test/w_400,h_300/a.jpg 400w, https://c.test/w_900,h_600/b.jpg 900w'), 'https://c.test/w_900,h_600/b.jpg')
        self.assertEqual(self.largest('https://c.test/w_900,h_600/b.jpg'), 'https://c.test/w_900,h_600/b.jpg')

    def test_a_trailing_comma_is_not_part_of_the_url_and_an_empty_value_has_no_url(self):
        self.assertEqual(self.largest('a.jpg,'), 'a.jpg')
        for empty in ('', '  ', ',,'): self.assertIsNone(self.largest(empty))


FETCH = os.path.join(ROOT, 'tools', 'fetch_media.py')
PAGE_URL = 'https://shop.test/blog/post'
FAKE_CURL = """#!%s
import json, os, shutil, sys
args = sys.argv[1:]; out = args[args.index('-o') + 1]; url = args[-1]
with open(os.environ['FAKE_CURL_LOG'], 'a', encoding='utf-8') as f: f.write(url + '\\n')
with open(os.environ['FAKE_CURL_ROUTES'], encoding='utf-8') as f: src = json.load(f).get(url)
if src is None:
    with open(out, 'wb') as f: f.write(b'not found')
    print('404', end='')
else:
    shutil.copy(src, out); print('200', end='')
"""
try: import cv2, numpy as np
except ImportError: cv2 = np = None


@unittest.skipIf(cv2 is None, 'needs NumPy and OpenCV, as fetch_media.py does')
@unittest.skipIf(os.name == 'nt', 'the fake curl is an executable script')
class Run(unittest.TestCase):
    """The whole script against a made-up shop: PAGE_URL serves PAGE, every image URL in `routes` serves a local file, any other URL is a 404."""

    PAGE = """<html><head><meta property="og:image" content="https://shop.test/img/hero.jpg"></head><body>
<img src="/img/shot-a.jpg"> <img src="/img/logo-big.jpg"> <img src="https://shop.test/img/hero.jpg?w=2000">
<img srcset="/img/s-400.jpg 400w, /img/shot-b.jpg 1600w"> <img src="/img/tiny.jpg">
<!-- %s -->
</body></html>"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        self.bin = os.path.join(self.dir, 'bin'); os.makedirs(self.bin)
        curl = os.path.join(self.bin, 'curl')
        with open(curl, 'w', encoding='utf-8') as f: f.write(FAKE_CURL % sys.executable)
        os.chmod(curl, os.stat(curl).st_mode | stat.S_IXUSR)
        self.routes, self.log, self.out = {}, os.path.join(self.dir, 'curl.log'), os.path.join(self.dir, 'media')
        self.serve(PAGE_URL, 'page.html', (self.PAGE % ('x' * 3000)).encode('utf-8'))
        for name, w, h in (('hero', 800, 500), ('shot-a', 760, 480), ('shot-b', 900, 600), ('tiny', 300, 200)):
            rng = np.random.default_rng(w)           # noise: a JPEG of it is far over the 2000 bytes get() asks for
            path = os.path.join(self.dir, name + '.jpg'); cv2.imwrite(path, rng.integers(0, 256, (h, w, 3), dtype=np.uint8))
            self.routes[f'https://shop.test/img/{name}.jpg'] = path

    def serve(self, url, name, data):
        path = os.path.join(self.dir, name)
        with open(path, 'wb') as f: f.write(data)
        self.routes[url] = path

    def run_fetch(self, *args):
        """Run the script on PAGE_URL into self.out with `args`; (exit code, stdout, stderr)."""
        with open(os.path.join(self.dir, 'routes.json'), 'w', encoding='utf-8') as f: json.dump(self.routes, f)
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ['PATH'], FAKE_CURL_LOG=self.log, FAKE_CURL_ROUTES=os.path.join(self.dir, 'routes.json'))
        cmd = [sys.executable, FETCH, PAGE_URL, self.out, *args]
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        return r.returncode, r.stdout, r.stderr

    def fetched(self):
        """The URLs curl was asked for, in order (the page first)."""
        with open(self.log, encoding='utf-8') as f: return f.read().split()

    def sources(self):
        with open(os.path.join(self.out, 'sources.csv'), encoding='utf-8', newline='') as f: return list(csv.reader(f))

    def media(self):
        return sorted(n for n in os.listdir(self.out) if n.startswith('m'))

    def test_it_keeps_the_wide_images_and_records_where_each_came_from(self):
        code, out, _ = self.run_fetch()
        # the name is the candidate's place in the page's list (og:image, then src= links, then each srcset's largest rendition): tiny.jpg was
        # m02 and was dropped, so shot-b is m03. A rerun then fetches each URL under the same name and skips the files it already has.
        self.assertEqual(code, 0); self.assertEqual(self.media(), ['m00.jpg', 'm01.jpg', 'm03.jpg'])
        self.assertEqual(self.sources(), [['m00.jpg', 'https://shop.test/img/hero.jpg', PAGE_URL, '800', '500'],
                                          ['m01.jpg', 'https://shop.test/img/shot-a.jpg', PAGE_URL, '760', '480'],
                                          ['m03.jpg', 'https://shop.test/img/shot-b.jpg', PAGE_URL, '900', '600']])
        self.assertTrue(out.startswith('3 files ->')); self.assertIn('m03.jpg 900 x 600 https://shop.test/img/shot-b.jpg', out)
        self.assertTrue(os.path.getsize(os.path.join(self.out, 'sheet.jpg')) > 0)

    def test_an_out_that_is_a_file_or_sits_under_a_file_is_one_usage_line_not_a_traceback(self):
        afile = os.path.join(self.dir, 'afile'); open(afile, 'w').close()
        for out in (afile, os.path.join(afile, 'media')):
            self.out = out; code, _, err = self.run_fetch()
            self.assertEqual(code, 2, out); self.assertNotIn('Traceback', err); self.assertIn("is not a folder I can write the media into", err)
        self.assertFalse(os.path.exists(self.log))           # nothing was fetched

    def test_a_logo_is_never_fetched_a_repeat_with_a_query_is_fetched_once_and_a_srcset_gives_its_largest_rendition(self):
        self.run_fetch(); urls = self.fetched()
        self.assertNotIn('https://shop.test/img/logo-big.jpg', urls); self.assertNotIn('https://shop.test/img/s-400.jpg', urls)
        self.assertEqual(len([u for u in urls if 'hero' in u]), 1); self.assertIn('https://shop.test/img/shot-b.jpg', urls)

    def test_the_filter_for_logos_and_icons_reads_the_path_not_the_host_name(self):
        # "icon" is in "siliconcdn.test": the old filter looked at the whole URL and dropped every image served from that host
        rng = np.random.default_rng(7); path = os.path.join(self.dir, 'shot-c.jpg'); cv2.imwrite(path, rng.integers(0, 256, (500, 800, 3), dtype=np.uint8))
        self.routes['https://siliconcdn.test/img/shot-c.jpg'] = path
        page = '<html><body><img src="https://siliconcdn.test/img/shot-c.jpg"> <img src="/img/app-icon.jpg"> <img src="/img/icons/x.jpg"><!-- ' + 'x' * 3000 + ' --></body></html>'
        self.serve(PAGE_URL, 'page.html', page.encode('utf-8'))
        code, _, _ = self.run_fetch(); urls = self.fetched()
        self.assertEqual(code, 0); self.assertIn('https://siliconcdn.test/img/shot-c.jpg', urls)
        self.assertEqual([r[1] for r in self.sources()], ['https://siliconcdn.test/img/shot-c.jpg'])
        self.assertFalse([u for u in urls if 'icon' in u.split('//', 1)[1].split('/', 1)[1]])   # a file or folder called icon is still skipped

    def test_a_srcset_url_with_commas_is_fetched_whole(self):
        rng = np.random.default_rng(9); path = os.path.join(self.dir, 'shot-d.jpg'); cv2.imwrite(path, rng.integers(0, 256, (600, 900, 3), dtype=np.uint8))
        self.routes['https://shop.test/img/w_900,h_600/shot-d.jpg'] = path
        page = '<html><body><img srcset="/img/w_400,h_300/s.jpg 400w, /img/w_900,h_600/shot-d.jpg 900w"><!-- ' + 'x' * 3000 + ' --></body></html>'
        self.serve(PAGE_URL, 'page.html', page.encode('utf-8'))
        code, _, _ = self.run_fetch()
        self.assertEqual(code, 0); self.assertEqual([r[1] for r in self.sources()], ['https://shop.test/img/w_900,h_600/shot-d.jpg'])

    def test_each_picture_behind_an_image_proxy_is_fetched_not_just_the_first(self):
        # a Next.js page names every picture /_next/image?url=<file>&w=<width>&q=75: the path is the same for all of them, so
        # dropping the query to spot a repeat left only the first picture of the page
        def nxt(name, w): return f'https://shop.test/_next/image?url=%2Fimg%2F{name}.jpg&w={w}&q=75'
        for name in ('shot-a', 'shot-b'): self.routes[nxt(name, 1080)] = self.routes[f'https://shop.test/img/{name}.jpg']
        self.routes[nxt('logo-big', 1080)] = self.routes['https://shop.test/img/hero.jpg']
        def srcset(name): return f'<img srcset="/_next/image?url=%2Fimg%2F{name}.jpg&amp;w=640&amp;q=75 640w, /_next/image?url=%2Fimg%2F{name}.jpg&amp;w=1080&amp;q=75 1080w">'
        page = '<html><body>' + ' '.join(srcset(n) for n in ('shot-a', 'logo-big', 'shot-b', 'shot-a')) + '<!-- ' + 'x' * 3000 + ' --></body></html>'
        self.serve(PAGE_URL, 'page.html', page.encode('utf-8'))
        code, _, _ = self.run_fetch(); urls = self.fetched()
        self.assertEqual(code, 0)
        self.assertEqual([r[1] for r in self.sources()], [nxt('shot-a', 1080), nxt('shot-b', 1080)])   # the same picture twice is fetched once
        self.assertEqual(urls.count(nxt('shot-a', 1080)), 1); self.assertNotIn(nxt('logo-big', 1080), urls)   # a logo behind the proxy is still skipped

    def test_a_url_query_on_a_real_file_name_is_not_a_second_picture(self):
        # only a path with no file extension (/_next/image) is an image proxy; /img/shot-a.jpg?url=... is still shot-a.jpg
        for q in ('a', 'b'): self.routes[f'https://shop.test/img/shot-a.jpg?url={q}'] = self.routes['https://shop.test/img/shot-a.jpg']
        page = '<html><body><img src="/img/shot-a.jpg?url=a"> <img src="/img/shot-a.jpg?url=b"><!-- ' + 'x' * 3000 + ' --></body></html>'
        self.serve(PAGE_URL, 'page.html', page.encode('utf-8'))
        code, _, _ = self.run_fetch()
        self.assertEqual(code, 0); self.assertEqual([r[1] for r in self.sources()], ['https://shop.test/img/shot-a.jpg?url=a'])

    def test_an_image_narrower_than_minw_is_fetched_then_removed_and_not_recorded(self):
        self.run_fetch()
        self.assertIn('https://shop.test/img/tiny.jpg', self.fetched()); self.assertNotIn('tiny', ' '.join(r[1] for r in self.sources()))
        self.assertEqual(len(self.media()), 3)
        self.run_fetch('--minw', '1000')
        self.assertEqual(len(self.sources()), 3)             # nothing new: the three are already there and the others are under 1000 px
        self.assertEqual(self.media(), ['m00.jpg', 'm01.jpg', 'm03.jpg'])

    def test_a_wide_strip_a_few_pixels_high_is_kept_and_sheeted_not_a_resize_error(self):
        # 360 * 2 / 2000 rounds to 0: the sheet's thumbnail would be 0 px high, and cv2.resize raises on that
        rng = np.random.default_rng(7); path = os.path.join(self.dir, 'strip.jpg'); cv2.imwrite(path, rng.integers(0, 256, (2, 2000, 3), dtype=np.uint8))
        self.routes['https://shop.test/img/strip.jpg'] = path
        self.serve(PAGE_URL, 'page.html', b'<html><body><img src="/img/strip.jpg"><img src="/img/hero.jpg"><!-- ' + b'x' * 3000 + b' --></body></html>')
        code, out, err = self.run_fetch()
        self.assertNotIn('Traceback', err); self.assertEqual(code, 0, err)
        self.assertEqual(self.media(), ['m00.jpg', 'm01.jpg']); self.assertTrue(out.startswith('2 files ->'))
        self.assertTrue(os.path.getsize(os.path.join(self.out, 'sheet.jpg')) > 0)

    def test_max_stops_after_that_many_kept_files(self):
        code, out, _ = self.run_fetch('--max', '2')
        self.assertEqual(code, 0); self.assertEqual(self.media(), ['m00.jpg', 'm01.jpg']); self.assertTrue(out.startswith('2 files ->'))
        self.assertNotIn('https://shop.test/img/shot-b.jpg', self.fetched())

    def test_start_numbers_from_that_file_adds_to_sources_csv_and_leaves_the_sheet_alone(self):
        os.makedirs(self.out); old = ['m00.jpg', 'https://old.test/a.jpg', 'https://old.test/', '1000', '700']
        with open(os.path.join(self.out, 'sources.csv'), 'w', encoding='utf-8', newline='') as f: csv.writer(f).writerow(old)
        code, _, _ = self.run_fetch('--start', '5')
        self.assertEqual(code, 0); self.assertEqual(self.media(), ['m05.jpg', 'm06.jpg', 'm08.jpg'])
        self.assertEqual(self.sources()[0], old); self.assertEqual([r[0] for r in self.sources()[1:]], ['m05.jpg', 'm06.jpg', 'm08.jpg'])
        self.assertFalse(os.path.exists(os.path.join(self.out, 'sheet.jpg')))

    def test_a_second_run_skips_the_files_it_already_has_and_adds_no_rows(self):
        self.run_fetch(); before = self.sources()
        code, out, _ = self.run_fetch()
        self.assertEqual(code, 0); self.assertTrue(out.startswith('0 files ->')); self.assertEqual(self.sources(), before)
        self.assertEqual(len([u for u in self.fetched() if 'shot-a' in u]), 1)

    def test_videos_only_finds_nothing_on_a_page_with_no_video_links_and_fetches_no_image(self):
        code, out, _ = self.run_fetch('--videos')
        self.assertEqual(code, 0); self.assertTrue(out.startswith('0 files ->')); self.assertEqual(self.fetched(), [PAGE_URL])

    def test_a_url_without_http_is_refused_before_anything_is_fetched(self):
        r = subprocess.run([sys.executable, FETCH, 'shop.test/blog/post', self.out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2); self.assertIn("url must start with https:// or http:// (got 'shop.test/blog/post')", r.stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_a_page_that_cannot_be_fetched_stops_with_the_reason(self):
        del self.routes[PAGE_URL]
        code, _, err = self.run_fetch()
        self.assertEqual(code, 1); self.assertIn(f'could not fetch {PAGE_URL}: HTTP 404', err)
        self.assertFalse(os.path.exists(os.path.join(self.out, 'sources.csv')))

    def test_a_non_ascii_image_url_is_recorded_in_sources_csv_as_utf_8(self):   # (on a platform whose default is UTF-8 this cannot show a missing encoding=)
        url = 'https://shop.test/img/caf\u00e9-shot.jpg'; self.routes[url] = self.routes.pop('https://shop.test/img/shot-b.jpg')
        self.serve(PAGE_URL, 'page2.html', (self.PAGE.replace('/img/shot-b.jpg', '/img/caf\u00e9-shot.jpg') % ('x' * 3000)).encode('utf-8'))
        code, _, _ = self.run_fetch('--max', '3')
        self.assertEqual(code, 0); self.assertIn(url, [r[1] for r in self.sources()])
        with open(os.path.join(self.out, 'sources.csv'), 'rb') as f: self.assertIn('caf\u00e9'.encode('utf-8'), f.read())


if __name__ == '__main__':
    unittest.main()
