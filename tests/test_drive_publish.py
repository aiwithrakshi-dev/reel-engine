"""Tests for the parts of tools/drive_publish.py that need no Google account: the Drive query escaping, the find /
folder lookups (against a fake Drive service) and publish()'s checks and --dry-run listing.

Run from the repo root:
    python3 -m unittest discover -s tests -v

drive_publish.py imports the Google client libraries only inside the functions that talk to Drive, so these tests run
without them and without network, credentials or media. The point of the checks in publish() is that a bad package is
refused before sign-in and before any Drive folder is created.
"""
import contextlib, io, json, os, sys, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import drive_publish as dp


class FakeFiles:
    """Stands in for service.files(): records the list() query and create() body, and answers list() from `found`."""
    def __init__(self, found):
        self.found, self.queries, self.created = found, [], []

    def list(self, q, fields, spaces):
        self.queries.append(q)
        return _Result({'files': self.found})

    def create(self, body, fields):
        self.created.append(body)
        return _Result({'id': 'new-id', 'name': body['name']})


class FakeService:
    def __init__(self, found=()):
        self._files = FakeFiles(list(found))

    def files(self):
        return self._files


class _Result:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class Escaping(unittest.TestCase):
    def test_a_single_quote_is_escaped(self):
        self.assertEqual(dp.q("Rakshith's reel"), "Rakshith\\'s reel")

    def test_a_backslash_is_doubled_before_quotes_are_escaped(self):
        self.assertEqual(dp.q('a\\b'), 'a\\\\b')
        self.assertEqual(dp.q("\\'"), "\\\\\\'")

    def test_plain_and_kannada_names_are_unchanged(self):
        self.assertEqual(dp.q('Day 21 - 2026-11-21'), 'Day 21 - 2026-11-21')
        self.assertEqual(dp.q('ಕನ್ನಡ ರೀಲ್'), 'ಕನ್ನಡ ರೀಲ್')


class FindAndFolder(unittest.TestCase):
    def test_find_builds_a_query_for_the_name_in_the_parent_not_trashed(self):
        svc = FakeService()
        dp.find(svc, "O'Brien", 'PARENT')
        self.assertEqual(svc.files().queries, ["name = 'O\\'Brien' and trashed = false and 'PARENT' in parents"])

    def test_find_can_limit_to_a_mime_type(self):
        svc = FakeService()
        dp.find(svc, 'x', 'P', dp.FOLDER)
        self.assertTrue(svc.files().queries[0].endswith(f" and mimeType = '{dp.FOLDER}'"))

    def test_find_returns_the_first_match_or_none(self):
        self.assertEqual(dp.find(FakeService([{'id': '1'}, {'id': '2'}]), 'x', 'P'), {'id': '1'})
        self.assertIsNone(dp.find(FakeService(), 'x', 'P'))

    def test_folder_reuses_an_existing_folder_so_reruns_never_duplicate_the_tree(self):
        svc = FakeService([{'id': 'old', 'name': 'Social Media'}])
        self.assertEqual(dp.folder(svc, 'Social Media', 'root')['id'], 'old')
        self.assertEqual(svc.files().created, [])

    def test_folder_creates_a_missing_folder_inside_its_parent(self):
        svc = FakeService()
        dp.folder(svc, '2026-11 November', 'root-id')
        self.assertEqual(svc.files().created, [dict(name='2026-11 November', mimeType=dp.FOLDER, parents=['root-id'])])


class SaveToken(unittest.TestCase):
    """save_token() keeps the OAuth refresh token private to its owner (POSIX permission bits; Windows does not enforce them)."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'cfg', 'token.json')

    def mode(self):
        return os.stat(self.path).st_mode & 0o777

    def test_the_folder_is_made_and_the_text_is_written_as_utf_8(self):
        dp.save_token(self.path, '{"note": "ಕನ್ನಡ"}')
        with open(self.path, 'rb') as f:
            self.assertEqual(f.read().decode('utf-8'), '{"note": "ಕನ್ನಡ"}')

    @unittest.skipIf(os.name == 'nt', 'permission bits are not enforced on Windows')
    def test_a_new_token_file_is_readable_by_its_owner_only(self):
        dp.save_token(self.path, '{}')
        self.assertEqual(self.mode(), 0o600)

    @unittest.skipIf(os.name == 'nt', 'permission bits are not enforced on Windows')
    def test_an_old_world_readable_token_file_is_tightened_when_it_is_rewritten(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w') as f: f.write('old')
        os.chmod(self.path, 0o644)
        dp.save_token(self.path, 'new')
        self.assertEqual(self.mode(), 0o600)
        with open(self.path) as f: self.assertEqual(f.read(), 'new')

    def test_a_longer_old_file_is_truncated_not_left_with_a_tail(self):
        dp.save_token(self.path, 'x' * 50)
        dp.save_token(self.path, 'short')
        with open(self.path) as f: self.assertEqual(f.read(), 'short')


class PublishChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.pkg = tmp.name

    def manifest(self, files, drive_path=('Social Media', '2026-11 November')):
        with open(os.path.join(self.pkg, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump({'drive_path': list(drive_path), 'files': files}, f)

    def touch(self, name):
        with open(os.path.join(self.pkg, name), 'w') as f:
            f.write('x')

    def test_a_package_without_a_manifest_is_refused_and_says_how_to_build_one(self):
        with self.assertRaises(SystemExit) as cm:
            dp.publish(self.pkg, dry=True)
        self.assertIn('manifest.json not found', str(cm.exception))
        self.assertIn('reel_package.py', str(cm.exception))

    def test_files_the_manifest_lists_but_the_package_lacks_are_named(self):
        self.manifest([{'path': 'a.mp4', 'kind': 'video', 'mime': 'video/mp4'},
                       {'path': 'b.jpg', 'kind': 'thumbnail', 'mime': 'image/jpeg'}])
        self.touch('a.mp4')
        with self.assertRaises(SystemExit) as cm:
            dp.publish(self.pkg, dry=True)
        self.assertIn('b.jpg', str(cm.exception))
        self.assertNotIn('a.mp4', str(cm.exception))      # the one that is there is not reported

    def test_the_check_runs_before_sign_in_even_without_dry_run(self):
        # service() would import googleapiclient and open a browser; the missing file must stop publish() first
        self.manifest([{'path': 'gone.mp4', 'kind': 'video', 'mime': 'video/mp4'}])
        with self.assertRaises(SystemExit):
            dp.publish(self.pkg, dry=False)

    def test_dry_run_lists_the_drive_path_and_each_file_and_uploads_nothing(self):
        self.manifest([{'path': 'a.mp4', 'kind': 'video', 'mime': 'video/mp4'},
                       {'path': 'cap.txt', 'kind': 'caption', 'mime': 'text/plain', 'doc_title': 'My reel — Caption'}])
        self.touch('a.mp4'); self.touch('cap.txt')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = dp.publish(self.pkg, dry=True)
        lines = out.getvalue().splitlines()
        self.assertIsNone(result)
        self.assertEqual(lines[0], 'Social Media / 2026-11 November')
        self.assertIn('a.mp4', lines[1])
        self.assertNotIn('Google Doc', lines[1])
        self.assertIn('My reel — Caption', lines[2])
        self.assertIn('(Google Doc)', lines[2])
        self.assertEqual(len(lines), 3)


if __name__ == '__main__':
    unittest.main()
