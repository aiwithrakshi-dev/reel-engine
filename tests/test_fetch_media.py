"""Tests for get() in tools/fetch_media.py: what counts as a finished download, what is left on disk after a failed one, and the
reason it records (WHY) for the "could not fetch <url>: <reason>" line.

Run from the repo root:
    python3 -m unittest discover -s tests -v

fetch_media.py is a script: importing it parses the command line and starts fetching. So the test takes only get() (and the
WHY variable it sets) out of the file with `ast` and runs it against a fake curl. Nothing but the standard library is needed.
"""
import ast, os, sys, tempfile, types, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load():
    path = os.path.join(ROOT, 'tools', 'fetch_media.py')
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read(), path)
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name == 'get')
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


if __name__ == '__main__':
    unittest.main()
