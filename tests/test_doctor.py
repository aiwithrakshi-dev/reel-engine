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


class AssetLibraryLine(unittest.TestCase):
    """The asset-library line: a library unpacked by `magnific_library.py pull` has its files in folders but no asset_index.csv (only `build`
    writes one), and the doctor used to call it empty."""
    def setUp(self):
        try: import numpy, PIL   # engine/assets.py imports both: without them the doctor prints an error line instead
        except ImportError: self.skipTest('NumPy and Pillow are needed to import engine/assets.py')
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.lib = os.path.join(tmp.name, 'lib')

    def touch(self, *parts):
        path = os.path.join(self.lib, *parts); os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f: f.write('x')

    def line(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'doctor.py')], capture_output=True, text=True, env={**os.environ, 'PATH': '', 'REEL_ASSETS': self.lib})
        return [l.strip() for l in r.stdout.splitlines() if 'asset library' in l]

    def test_a_pulled_library_without_an_index_is_counted_from_its_folders(self):
        for name in ('ai_1.svg', 'ai_2.svg'): self.touch('icons', 'ai', name)
        self.touch('vectors', 'tech-bg', 'tech-bg_9.jpg')
        self.assertEqual(self.line(), ['OK  asset library (counted from its folders: there is no asset_index.csv): icon 2, vector 1'])

    def test_the_folders_the_tools_keep_for_themselves_are_not_counted(self):
        self.touch('icons', 'ai', 'ai_1.svg'); self.touch('icons_png512', 'ai', 'ai_1.png'); self.touch('_zips', 'icons_ai.zip'); self.touch('_drive', 'icons_ai.zip')
        self.assertEqual(self.line(), ['OK  asset library (counted from its folders: there is no asset_index.csv): icon 1'])

    def test_a_library_with_an_index_is_counted_from_the_index(self):
        self.touch('icons', 'ai', 'ai_1.svg'); self.touch('icons', 'ai', 'ai_2.svg')

        with open(os.path.join(self.lib, 'asset_index.csv'), 'w', encoding='utf-8') as f: f.write('id,type,theme,file\n1,icon,ai,icons/ai/ai_1.svg\n')
        self.assertEqual(self.line(), ['OK  asset library: icon 1'])

    def test_a_folder_with_no_files_is_an_empty_library(self):
        os.makedirs(self.lib)
        self.assertEqual(len(self.line()), 1); self.assertIn('asset library empty', self.line()[0])


if __name__ == '__main__':
    unittest.main()
