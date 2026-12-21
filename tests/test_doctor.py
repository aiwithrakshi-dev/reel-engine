"""Tests for the program checks in tools/doctor.py: ffmpeg and ffprobe are checked separately (the QC and package tools need both), and
a missing one is a "!!" line that makes the doctor exit 1.

Run from the repo root:
    python3 -m unittest discover -s tests -v

doctor.py is a script (importing it runs every check), so the tests run it as a program with a PATH that holds only a temporary
folder, so which of ffmpeg, ffprobe and zip it finds is decided by the test, not by this machine. Nothing but the standard library
is needed to run them; the doctor itself imports the engine, so a machine without NumPy gets "!!" lines for it, which do not matter here.
"""
import os, stat, subprocess, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class ProgramChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.bin = tmp.name

    def install(self, *names):
        """Put an executable stand-in for each program on the test PATH."""
        for n in names:
            path = os.path.join(self.bin, n)
            with open(path, 'w') as f: f.write('#!/bin/sh\nexit 0\n')
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def doctor(self, cwd=None):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'doctor.py')], capture_output=True, text=True, env={**os.environ, 'PATH': self.bin}, cwd=cwd)
        return r.returncode, [l.strip() for l in r.stdout.splitlines()]

    def test_a_machine_with_ffmpeg_but_no_ffprobe_gets_a_failed_ffprobe_line(self):
        self.install('ffmpeg')
        code, lines = self.doctor()
        self.assertTrue(any(l.startswith('!!  ffprobe None') for l in lines), lines)
        self.assertEqual(code, 1); self.assertTrue(any(l.startswith('NOT READY') for l in lines))

    def test_an_ffprobe_on_the_path_is_an_ok_line(self):
        self.install('ffmpeg', 'ffprobe')
        _, lines = self.doctor()
        self.assertTrue(any(l.startswith('OK  ffprobe ' + os.path.join(self.bin, 'ffprobe')) for l in lines), lines)

    def test_neither_program_gives_a_failed_line_for_each(self):
        _, lines = self.doctor()
        self.assertTrue(any(l.startswith('!!  ffmpeg None') for l in lines)); self.assertTrue(any(l.startswith('!!  ffprobe None') for l in lines))

    def test_the_dm_documents_line_names_zip_because_the_dm_step_runs_it(self):
        self.install('ffmpeg', 'ffprobe')
        _, lines = self.doctor()
        self.assertTrue(any('DM documents need Node + docx + LibreOffice + zip' in l for l in lines), lines)

    def test_docx_is_looked_for_from_tools_whatever_folder_the_doctor_is_run_from(self):
        self.install('ffmpeg', 'ffprobe', 'soffice', 'zip')
        node = os.path.join(self.bin, 'node')      # a stand-in that only "finds docx" when it is started in tools/, where dm_doc.js lives
        with open(node, 'w') as f: f.write('#!/bin/sh\n[ "$(pwd -P)" = "%s" ]\n' % os.path.realpath(os.path.join(ROOT, 'tools')))
        os.chmod(node, os.stat(node).st_mode | stat.S_IXUSR)
        _, lines = self.doctor(cwd=self.bin)
        self.assertIn('OK  DM documents: node + docx + soffice + zip', lines)


if __name__ == '__main__':
    unittest.main()
