"""Tests for the parts of tools/drive_publish.py that need no Google account: the Drive query escaping, the find /
folder lookups (against a fake Drive service), publish()'s checks and --dry-run listing, and what upload(), the real
publish() and sync_memory() ask Drive to do (against the same kind of fake, with the media upload class stubbed).

Run from the repo root:
    python3 -m unittest discover -s tests -v

drive_publish.py imports the Google client libraries only inside the functions that talk to Drive, so these tests run
without them and without network, credentials or media (upload() gets a stand-in for googleapiclient.http.MediaFileUpload).
The point of the checks in publish() is that a bad package is refused before sign-in and before any Drive folder is created.
"""
import contextlib, io, json, os, subprocess, sys, tempfile, types, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import drive_publish as dp
import memory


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


class ServiceNeedsGoogleLibraries(unittest.TestCase):
    def test_a_machine_without_the_google_client_libraries_gets_the_pip_line_not_a_traceback(self):
        blocked = {'googleapiclient': None, 'googleapiclient.discovery': None}   # None in sys.modules makes the import fail like a missing package
        with mock.patch.dict(sys.modules, blocked), self.assertRaises(SystemExit) as cm:
            dp.service()
        self.assertIn('pip install google-api-python-client google-auth-oauthlib', str(cm.exception))


class SignInFailures(unittest.TestCase):
    """service() with stand-in Google libraries: what stops a sign-in is said in one line."""

    class RefreshError(Exception):
        pass

    def load_token(self, path, scopes):
        if isinstance(self.saved, Exception): raise self.saved   # what the Google library does with a file it cannot parse
        return self.saved

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.cfg = tmp.name
        self.saved = None                       # what token.json loads as (an exception: it fails to load)
        refresh_error = self.RefreshError
        def module(**names):
            m = types.ModuleType('fake'); m.__dict__.update(names); return m
        fakes = {'google': module(), 'google.auth': module(), 'google.oauth2': module(), 'google.auth.transport': module(),
                 'google.auth.transport.requests': module(Request=object), 'google.auth.exceptions': module(RefreshError=refresh_error),
                 'google.oauth2.credentials': module(Credentials=types.SimpleNamespace(from_authorized_user_file=self.load_token)),
                 'google.oauth2.service_account': module(), 'google_auth_oauthlib': module(),
                 'google_auth_oauthlib.flow': module(InstalledAppFlow=None),
                 'googleapiclient': module(), 'googleapiclient.discovery': module(build=None)}
        for patch in (mock.patch.dict(sys.modules, fakes), mock.patch.object(dp, 'CFG', self.cfg), mock.patch.dict(os.environ)):
            patch.start(); self.addCleanup(patch.stop)
        os.environ.pop('REEL_DRIVE_SA', None)

    def stop(self):
        with self.assertRaises(SystemExit) as cm: dp.service()
        return str(cm.exception)

    def test_no_token_and_no_oauth_client_file_says_where_to_put_one(self):
        self.assertTrue(self.stop().startswith(os.path.join(self.cfg, 'credentials.json') + ' not found:'))

    def test_a_service_account_path_that_is_not_a_file_is_named(self):
        os.environ['REEL_DRIVE_SA'] = os.path.join(self.cfg, 'nope.json')
        self.assertIn('nope.json, which is not a file', self.stop())

    def test_a_token_json_that_cannot_be_parsed_says_to_delete_it_not_a_traceback(self):
        self.saved = ValueError('Expecting value: line 1 column 1 (char 0)')   # json.JSONDecodeError is a ValueError; so is "not in the expected format"
        open(os.path.join(self.cfg, 'token.json'), 'w').close()
        msg = self.stop()
        self.assertIn(f"{os.path.join(self.cfg, 'token.json')} cannot be used as the saved Google sign-in", msg)
        self.assertIn('Expecting value', msg); self.assertIn('delete it and run again', msg)

    def test_a_refused_refresh_token_says_to_delete_token_json(self):
        def refresh(request): raise self.RefreshError('invalid_grant')
        self.saved = types.SimpleNamespace(valid=False, expired=True, refresh_token='r', refresh=refresh)
        open(os.path.join(self.cfg, 'token.json'), 'w').close()
        msg = self.stop()
        self.assertIn('invalid_grant', msg); self.assertIn(f"delete {os.path.join(self.cfg, 'token.json')} and run again", msg)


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

    def write_raw(self, text):
        with open(os.path.join(self.pkg, 'manifest.json'), 'w', encoding='utf-8') as f: f.write(text)

    def refused(self, said):
        with self.assertRaises(SystemExit) as cm: dp.publish(self.pkg, dry=True)
        self.assertIn(said, str(cm.exception)); self.assertIn('reel_package.py', str(cm.exception))

    def test_a_manifest_that_is_not_json_is_named_not_a_traceback(self):
        self.write_raw('<<<<<<< HEAD\n{}')      # what a merge conflict leaves behind
        self.refused('is not valid JSON')

    def test_a_manifest_that_is_not_an_object_is_refused(self):
        self.write_raw('[1, 2]')
        self.refused('must hold one JSON object')

    def test_a_manifest_without_its_lists_says_which_are_missing(self):
        self.write_raw('{"title": "T"}')
        self.refused('needs drive_path (a list of folder names) and files (a list of {path, kind, mime})')
        self.manifest([], drive_path=('Social Media',))      # an empty files list uploads nothing
        self.refused('needs files (a list of {path, kind, mime})')

    def test_a_file_entry_without_its_keys_is_refused_before_anything_is_touched(self):
        self.manifest([{'path': 'a.mp4', 'kind': 'video'}])      # no mime
        self.refused('needs files (a list of {path, kind, mime})')
        self.manifest(['a.mp4'])
        self.refused('needs files')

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


class UploadFakes(unittest.TestCase):
    """A Drive that keeps what it is asked to do. Existing files are {(parent, name): id}; created files get ids 'id1', 'id2', ..."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp = tmp.name
        self.existing, self.calls, self.media = {}, [], []
        test = self
        class Media:
            def __init__(self, path, mimetype=None, resumable=False):
                self.path, self.mimetype, self.resumable = path, mimetype, resumable; test.media.append(self)
        http = types.ModuleType('googleapiclient.http'); http.MediaFileUpload = Media
        pkg = types.ModuleType('googleapiclient'); pkg.http = http
        patcher = mock.patch.dict(sys.modules, {'googleapiclient': pkg, 'googleapiclient.http': http}); patcher.start(); self.addCleanup(patcher.stop)
        self.svc = self.fake_service()

    def fake_service(self):
        test = self
        class Files:
            def list(self, q, fields, spaces):
                hits = [{'id': i, 'name': n, 'webViewLink': f'https://drive/{i}'} for (parent, n), i in test.existing.items()
                        if f"name = '{n}'" in q and f"'{parent}' in parents" in q]
                return _Result({'files': hits})
            def create(self, body, fields, media_body=None):
                test.calls.append(('create', body, media_body)); i = f'id{len(test.calls)}'
                return _Result({'id': i, 'name': body['name'], 'webViewLink': f'https://drive/{i}'})
            def update(self, fileId, media_body, fields):
                test.calls.append(('update', fileId, media_body)); return _Result({'id': fileId, 'name': 'old', 'webViewLink': f'https://drive/{fileId}'})
        class Svc:
            def files(self): return Files()
        return Svc()

    def file(self, name='a.txt', size=3):
        path = os.path.join(self.tmp, name)
        with open(path, 'wb') as f: f.truncate(size)
        return path


class Upload(UploadFakes):
    def test_a_new_file_is_created_in_the_parent_with_its_name(self):
        path = self.file()
        r = dp.upload(self.svc, path, 'cap.txt', 'P1', 'text/plain')
        (kind, body, media), = self.calls
        self.assertEqual((kind, body), ('create', {'name': 'cap.txt', 'parents': ['P1']}))
        self.assertEqual((media.path, media.mimetype), (path, 'text/plain')); self.assertEqual(r['name'], 'cap.txt')

    def test_as_doc_makes_a_new_file_a_google_doc(self):
        dp.upload(self.svc, self.file(), 'Caption', 'P1', 'text/plain', as_doc=True)
        self.assertEqual(self.calls[0][1], {'name': 'Caption', 'parents': ['P1'], 'mimeType': dp.DOC})

    def test_a_file_of_that_name_already_in_the_folder_is_updated_in_place(self):
        self.existing[('P1', 'cap.txt')] = 'OLD'
        dp.upload(self.svc, self.file(), 'cap.txt', 'P1', 'text/plain', as_doc=True)
        (kind, file_id, media), = self.calls
        self.assertEqual((kind, file_id), ('update', 'OLD'))                 # no second copy, and no conversion of the existing file

    def test_the_same_name_in_another_folder_is_a_new_file(self):
        self.existing[('P2', 'cap.txt')] = 'OTHER'
        dp.upload(self.svc, self.file(), 'cap.txt', 'P1', 'text/plain')
        self.assertEqual(self.calls[0][0], 'create')

    def test_only_files_over_5_mb_are_sent_as_a_resumable_upload(self):
        dp.upload(self.svc, self.file('small', 5_000_000), 'a', 'P1', 'video/mp4')
        dp.upload(self.svc, self.file('big', 5_000_001), 'b', 'P1', 'video/mp4')
        self.assertEqual([m.resumable for m in self.media], [False, True])


class PublishUpload(UploadFakes):
    """publish() past its checks: the folder chain, one upload per manifest file, the links saved and the reel logged."""
    FILES = [{'path': 'a.mp4', 'kind': 'video', 'mime': 'video/mp4'},
             {'path': 'cap.md', 'kind': 'caption', 'mime': 'text/markdown', 'doc_title': 'My reel — Caption'},
             {'path': 'tl.html', 'kind': 'timeline', 'mime': 'text/html', 'doc_title': 'My reel — Timeline'}]

    def setUp(self):
        super().setUp()
        self.pkg = os.path.join(self.tmp, 'pkg'); os.makedirs(self.pkg)
        for f in self.FILES:
            with open(os.path.join(self.pkg, f['path']), 'w') as fh: fh.write('x')
        with open(os.path.join(self.pkg, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump({'drive_path': ['Social Media', '2026-12 December'], 'files': self.FILES, 'title': 'My reel', 'date': '2026-12-01'}, f)
        for target, fake in (('service', lambda: self.svc),):
            patcher = mock.patch.object(dp, target, fake); patcher.start(); self.addCleanup(patcher.stop)
        self.log = mock.patch.object(memory, 'log_reel').start(); self.addCleanup(mock.patch.stopall)
        mock.patch.object(memory, 'write_context').start()
        out = io.StringIO()
        with contextlib.redirect_stdout(out): self.links = dp.publish(self.pkg)
        self.out = out.getvalue()

    def test_the_folders_of_the_drive_path_are_nested_starting_from_root(self):
        creates = [c for c in self.calls if c[0] == 'create' and c[1].get('mimeType') == dp.FOLDER]
        self.assertEqual([(c[1]['name'], c[1]['parents']) for c in creates], [('Social Media', ['root']), ('2026-12 December', ['id1'])])

    def test_each_file_is_uploaded_into_the_last_folder_as_its_doc_title_or_its_path(self):
        files = [c for c in self.calls if c[1].get('mimeType') != dp.FOLDER]
        self.assertEqual([(c[1]['name'], c[1]['parents']) for c in files], [('a.mp4', ['id2']), ('My reel — Caption', ['id2']), ('My reel — Timeline', ['id2'])])
        self.assertEqual([c[1].get('mimeType') for c in files], [None, dp.DOC, dp.DOC])

    def test_html_is_uploaded_as_html_a_doc_made_from_anything_else_as_plain_text_and_a_file_with_its_own_type(self):
        self.assertEqual([m.mimetype for m in self.media], ['video/mp4', 'text/plain', 'text/html'])

    def test_the_links_are_returned_by_kind_with_the_folder_link_and_saved_in_the_manifest(self):
        self.assertEqual(set(self.links), {'video', 'caption', 'timeline', 'folder'})
        self.assertEqual(self.links['folder'], 'https://drive/id2')
        with open(os.path.join(self.pkg, 'manifest.json'), encoding='utf-8') as f: self.assertEqual(json.load(f)['drive'], self.links)

    def test_the_reel_is_logged_to_memory_with_those_links_and_the_run_says_what_it_did(self):
        self.log.assert_called_once(); self.assertEqual(self.log.call_args.args[0]['drive'], self.links)
        self.assertIn('  up My reel — Caption', self.out); self.assertIn('folder: https://drive/id2', self.out)


class SyncMemory(UploadFakes):
    def test_context_md_goes_into_the_social_media_folder_as_a_google_doc(self):
        os.makedirs(os.path.join(self.tmp, 'memory')); open(os.path.join(self.tmp, 'memory', 'CONTEXT.md'), 'w').close()
        with mock.patch.object(dp, 'service', lambda: self.svc), mock.patch.object(dp, 'ROOT', self.tmp), contextlib.redirect_stdout(io.StringIO()) as out:
            dp.sync_memory()
        folder, doc = self.calls
        self.assertEqual(folder[1], {'name': 'Social Media', 'mimeType': dp.FOLDER, 'parents': ['root']})
        self.assertEqual(doc[1], {'name': 'Reel Engine — Memory', 'parents': ['id1'], 'mimeType': dp.DOC})
        self.assertEqual(self.media[0].path, os.path.join(self.tmp, 'memory', 'CONTEXT.md')); self.assertEqual(self.media[0].mimetype, 'text/plain')
        self.assertIn('memory doc: https://drive/id2', out.getvalue())


class CommandLine(unittest.TestCase):
    """The script's own arguments, run as a program. Every case stops at the argument check, before any Google import or sign-in."""

    def run_script(self, *args):
        return subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'tools', 'drive_publish.py'), *args], capture_output=True, text=True)

    def test_sync_memory_with_dry_run_is_refused_not_uploaded(self):
        r = self.run_script('--sync-memory', '--dry-run')   # used to sign in and upload CONTEXT.md although --dry-run means "upload nothing"
        self.assertEqual(r.returncode, 2)
        self.assertIn('--sync-memory only uploads memory/CONTEXT.md', r.stderr)
        self.assertNotIn('Google client libraries', r.stderr)

    def test_sync_memory_with_a_package_folder_is_refused_not_ignored(self):
        r = self.run_script('--sync-memory', 'pkg/')
        self.assertEqual(r.returncode, 2)
        self.assertIn('without a package folder', r.stderr)

    def test_no_arguments_asks_for_a_package_folder(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 2)
        self.assertIn('give the package folder built by tools/reel_package.py', r.stderr)


if __name__ == '__main__':
    unittest.main()
