"""Tests for tools/lint_guard.py: the text-layer guard lint that doctor.py runs.

Run from the repo root:
    python3 -m unittest discover -s tests -v

lint_guard.py has no functions: it reads engine/template_render.py and engine/template_styles_b.py, relative to its own
location, and exits 1 when a text layer is composited without a `check(` call on the same or the next line. So each
test copies it into a scratch tree (tools/ + engine/) with two small stand-in engine files and runs it as a script.
Nothing in the real repo is read or written.
"""
import os, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
LINT = os.path.join(ROOT, 'tools', 'lint_guard.py')
# an ASCII locale and no UTF-8 mode: the lint must not rely on the machine's default encoding
ASCII_ENV = dict(os.environ, LC_ALL='C', PYTHONUTF8='0', PYTHONCOERCECLOCALE='0')


def lint(render_src, styles_src=''):
    """Run lint_guard.py against a scratch repo whose two engine files hold the given source; return (code, stdout)."""
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, 'tools')); os.makedirs(os.path.join(tmp, 'engine'))
        with open(LINT, encoding='utf-8') as f, open(os.path.join(tmp, 'tools', 'lint_guard.py'), 'w', encoding='utf-8') as g:
            g.write(f.read())
        for name, src in (('template_render.py', render_src), ('template_styles_b.py', styles_src)):
            with open(os.path.join(tmp, 'engine', name), 'w', encoding='utf-8') as f: f.write(src)
        r = subprocess.run([sys.executable, os.path.join(tmp, 'tools', 'lint_guard.py')], capture_output=True, text=True,
                           encoding='utf-8', env=ASCII_ENV)
        return r.returncode, r.stdout


class GuardLint(unittest.TestCase):
    def test_real_engine_files_pass(self):
        """The shipped renderers must satisfy their own lint (doctor.py reports it as a failure otherwise)."""
        r = subprocess.run([sys.executable, LINT], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('every text layer is checked', r.stdout)

    def test_check_on_the_same_line_passes(self):
        code, out = lint("def f():\n    comp(c, T.text(a), self.check(box))\n")
        self.assertEqual(code, 0, out)

    def test_check_on_the_next_line_passes(self):
        code, out = lint("def f():\n    comp(c, T.text(a), box)\n    self.check(box)\n")
        self.assertEqual(code, 0, out)

    def test_decorative_comment_passes(self):
        code, out = lint("def f():\n    comp(c, lay, box)  # guard: decorative\n")
        self.assertEqual(code, 0, out)

    def test_unchecked_layer_fails_and_names_file_and_line(self):
        code, out = lint("x = 1\n", "\n\ndef f():\n    comp(c, T.text(a), box)\n    y = 2\n")
        self.assertEqual(code, 1)
        self.assertIn('engine/template_styles_b.py:4: comp(c, T.text(a), box)', out)
        self.assertNotIn('every text layer is checked', out)

    def test_every_layer_kind_is_covered(self):
        """T.text(, lay, cut, lab and squeeze( are the layer shapes the lint knows; each needs a check."""
        for call in ('comp(c, T.text(a), b)', 'comp(c, text(a), b)', 'comp(c, lay, b)', 'comp(c, cut, b)',
                     'comp(c, lab, b)', 'comp(c, squeeze(a), b)'):
            with self.subTest(call=call):
                code, out = lint(f"def f():\n    {call}\n    z = 0\n")
                self.assertEqual(code, 1, out)

    def test_a_def_line_is_never_flagged(self):
        code, out = lint("def comp(c, lay, box): pass\n")
        self.assertEqual(code, 0, out)

    def test_check_two_lines_later_is_too_far(self):
        code, out = lint("def f():\n    comp(c, T.text(a), box)\n    y = 1\n    self.check(box)\n")
        self.assertEqual(code, 1, out)

    def test_non_ascii_source_is_read_as_utf8(self):
        """template_render.py contains arrows and dashes; reading it must not depend on the machine's locale."""
        code, out = lint("# fade → hold — then cut\ndef f():\n    comp(c, T.text(a), self.check(b))\n")
        self.assertEqual(code, 0, out)


if __name__ == '__main__':
    unittest.main()
