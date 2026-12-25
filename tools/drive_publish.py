#!/usr/bin/env python3
"""Upload a reel package (tools/reel_package.py) to Google Drive: exactly the files its manifest.json lists.

  Social Media / 2026-11 November / Day 21 - 2026-11-21 / <reel title> /
      <slug>_60fps.mp4, <slug>_thumbnail.jpg, <slug>_thumbnail_grid.jpg,
      <title> — Caption (Google Doc), <title> — Timeline (Google Doc, with the QC table when packaged with --qc)
      packaged with --post, also: <slug>_4k_60fps.mp4 (unless --no-4k), <title> — DM reply (Google Doc),
      and the DM document as .pdf + .docx (uploaded as files, not converted)
  qc_report.md stays in the package folder; it is not uploaded as a Doc of its own.

  python3 tools/drive_publish.py pkg/                 # upload, print folder link, log to memory
  python3 tools/drive_publish.py pkg/ --dry-run       # show what would be created
  python3 tools/drive_publish.py --sync-memory        # upload memory/CONTEXT.md as the "Reel Engine — Memory" Doc

Auth (once per machine): create an OAuth "Desktop app" client in Google Cloud (Drive API enabled), save it as
~/.reel_engine/credentials.json; the first run opens a browser and stores ~/.reel_engine/token.json.
Service account alternative: REEL_DRIVE_SA=/path/key.json (share the Social Media folder with the SA email).
Inside Claude (no local auth): the agent does the same steps with the Google Drive connector — see the template skill.
Folders are found-or-created by exact name, so re-running never duplicates the tree. Re-uploading a file of the same
name in the same folder updates it in place.
"""
from __future__ import annotations
import os, sys, json, argparse
from typing import Any
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = os.path.expanduser('~/.reel_engine'); SCOPES = ['https://www.googleapis.com/auth/drive.file']
FOLDER = 'application/vnd.google-apps.folder'; DOC = 'application/vnd.google-apps.document'


def save_token(path: str, text: str) -> None:
    """Write the OAuth token (it holds a refresh token, i.e. access to the Drive account) to `path` as UTF-8, readable by its
    owner only. The folder is made if needed, an existing token.json that was saved world-readable is tightened too, and the
    file is closed again. On Windows the permission bits are not enforced, so the chmod is best effort."""
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f: f.write(text)
    try: os.chmod(path, 0o600)
    except OSError: pass


def service() -> Any:
    """An authorised Drive v3 client: a service account when REEL_DRIVE_SA is set, otherwise the OAuth desktop client in
    ~/.reel_engine (the first run opens a browser and stores token.json; later runs reuse or refresh it)."""
    try: from googleapiclient.discovery import build
    except ImportError as e: sys.exit(f'the Drive upload needs the Google client libraries ({e}): pip install google-api-python-client google-auth-oauthlib')
    sa = os.environ.get('REEL_DRIVE_SA')
    if sa:
        if not os.path.isfile(sa): sys.exit(f'REEL_DRIVE_SA is {sa}, which is not a file: point it at the service account key (.json), or unset it to sign in yourself')
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_file(sa, scopes=SCOPES)
    else:
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        tok = os.path.join(CFG, 'token.json')
        try: creds = Credentials.from_authorized_user_file(tok, SCOPES) if os.path.exists(tok) else None
        except (OSError, ValueError) as e: sys.exit(f'{tok} cannot be used as the saved Google sign-in ({e}): delete it and run again to sign in')   # half-written or hand-edited: it was a traceback
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                from google.auth.exceptions import RefreshError
                try: creds.refresh(Request())
                except RefreshError as e: sys.exit(f'Google no longer accepts the saved sign-in ({e}): delete {tok} and run again to sign in')
            else:
                secrets = os.path.join(CFG, 'credentials.json')
                if not os.path.isfile(secrets): sys.exit(f'{secrets} not found: save your OAuth "Desktop app" client there (Google Cloud, Drive API enabled), or set REEL_DRIVE_SA')
                creds = InstalledAppFlow.from_client_secrets_file(secrets, SCOPES).run_local_server(port=0)
            save_token(tok, creds.to_json())
    return build('drive', 'v3', credentials=creds, cache_discovery=False)


def q(s: str) -> str:
    """`s` escaped for use between single quotes in a Drive search query: backslashes first, then quotes."""
    return s.replace("\\", "\\\\").replace("'", "\\'")


def find(svc: Any, name: str, parent: str, mime: str | None = None) -> dict[str, Any] | None:
    """The first file or folder called `name` in folder `parent` that is not in the trash (optionally of one mime type),
    as {id, name, webViewLink}, or None."""
    qq = f"name = '{q(name)}' and trashed = false and '{parent}' in parents" + (f" and mimeType = '{mime}'" if mime else '')
    r = svc.files().list(q=qq, fields='files(id,name,webViewLink)', spaces='drive').execute().get('files', [])
    return r[0] if r else None


def folder(svc: Any, name: str, parent: str) -> dict[str, Any]:
    """The folder `name` inside `parent`, created only if it does not exist, so a re-run reuses the same tree."""
    f = find(svc, name, parent, FOLDER)
    return f or svc.files().create(body=dict(name=name, mimeType=FOLDER, parents=[parent]), fields='id,name,webViewLink').execute()


def upload(svc: Any, path: str, name: str, parent: str, mime: str, as_doc: bool = False) -> dict[str, Any]:
    """Upload `path` as `name` into folder `parent` and return Drive's {id, name, webViewLink}. A file of that name
    already in the folder is updated in place; a new one is converted to a Google Doc when `as_doc` is set. Files over
    5 MB are sent as a resumable upload."""
    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(path, mimetype=mime, resumable=os.path.getsize(path) > 5_000_000)
    old = find(svc, name, parent)
    if old: return svc.files().update(fileId=old['id'], media_body=media, fields='id,name,webViewLink').execute()
    body = dict(name=name, parents=[parent]); body.update(mimeType=DOC) if as_doc else None
    return svc.files().create(body=body, media_body=media, fields='id,name,webViewLink').execute()


def read_manifest(mp: str) -> dict[str, Any]:
    """The parsed manifest.json at `mp`, or a one-line exit saying what is wrong with it: not valid JSON, not a JSON object, or
    without the two lists publish() reads before anything is uploaded (drive_path: folder names; files: {path, kind, mime})."""
    try:
        with open(mp, encoding='utf-8') as f: man = json.load(f)
    except ValueError as e: sys.exit(f'{mp} is not valid JSON ({e}): rebuild it with tools/reel_package.py')
    if not isinstance(man, dict): sys.exit(f'{mp} must hold one JSON object: rebuild it with tools/reel_package.py')
    path, files = man.get('drive_path'), man.get('files')
    bad = []
    if not (isinstance(path, list) and path and all(isinstance(n, str) and n for n in path)): bad.append('drive_path (a list of folder names)')
    if not (isinstance(files, list) and files and all(isinstance(f, dict) and all(isinstance(f.get(k), str) for k in ('path', 'kind', 'mime')) for f in files)):
        bad.append('files (a list of {path, kind, mime})')
    if bad: sys.exit(f"{mp} needs {' and '.join(bad)}: rebuild it with tools/reel_package.py")
    return man


def publish(pkg: str, dry: bool = False) -> dict[str, str | None] | None:
    """Upload the package folder `pkg` as its manifest.json says, and return the Drive links ({kind: url, 'folder': url}).
    It refuses, before signing in or creating any Drive folder, when manifest.json is missing, unusable (see
    read_manifest) or lists a file the package does not have. With dry=True it only prints the Drive path and the files, and returns None. Otherwise it
    creates or reuses the folders in the manifest's drive_path, uploads each file, saves the links into manifest.json
    under 'drive', and logs the reel to memory (content_log.json and CONTEXT.md)."""
    mp = os.path.join(pkg, 'manifest.json')
    if not os.path.isfile(mp): sys.exit(f'{mp} not found: build the package first with tools/reel_package.py ... --out {pkg}')
    man = read_manifest(mp)
    # checked before sign-in and before any Drive folder is made: a missing file used to stop the upload half-way
    missing = [f['path'] for f in man['files'] if not os.path.isfile(os.path.join(pkg, f['path']))]
    if missing: sys.exit(f"{mp} lists files that are not in {pkg}: {', '.join(missing)} (rebuild it with tools/reel_package.py)")
    if dry:
        print(' / '.join(man['drive_path']))
        for f in man['files']: print('   ', f.get('doc_title') or f['path'], '(Google Doc)' if f.get('doc_title') else '')
        return None
    svc = service(); parent = 'root'
    for name in man['drive_path']: fo = folder(svc, name, parent); parent = fo['id']
    links = {}
    for f in man['files']:
        doc = bool(f.get('doc_title')); mime = 'text/html' if f['mime'] == 'text/html' else ('text/plain' if doc else f['mime'])
        r = upload(svc, os.path.join(pkg, f['path']), f.get('doc_title') or f['path'], parent, mime, as_doc=doc)
        links[f['kind']] = r.get('webViewLink'); print('  up', r['name'])
    links['folder'] = fo.get('webViewLink'); man['drive'] = links
    with open(os.path.join(pkg, 'manifest.json'), 'w') as f: json.dump(man, f, indent=1)
    sys.path.insert(0, os.path.dirname(__file__)); import memory
    memory.log_reel(man); memory.write_context()
    print('folder:', links['folder']); return links


def sync_memory() -> None:
    """Upload memory/CONTEXT.md as the Google Doc 'Reel Engine — Memory' in the Social Media folder (updated in place
    on later runs) and print its link."""
    svc = service(); root = folder(svc, 'Social Media', 'root')
    r = upload(svc, os.path.join(ROOT, 'memory', 'CONTEXT.md'), 'Reel Engine — Memory', root['id'], 'text/plain', as_doc=True)
    print('memory doc:', r.get('webViewLink'))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('pkg', nargs='?', help='package folder built by tools/reel_package.py (it holds manifest.json), e.g. pkg/')
    ap.add_argument('--dry-run', action='store_true', help='only print the Drive path and the files that would be uploaded; upload nothing')
    ap.add_argument('--sync-memory', action='store_true', help='upload memory/CONTEXT.md as the Google Doc "Reel Engine — Memory" (no package needed)'); a = ap.parse_args()
    if a.sync_memory and (a.dry_run or a.pkg):   # --dry-run says "upload nothing" and a package folder is not used: neither may be ignored silently
        ap.error('--sync-memory only uploads memory/CONTEXT.md: use it without a package folder and without --dry-run')
    if a.sync_memory: sync_memory()
    elif not a.pkg: ap.error('give the package folder built by tools/reel_package.py (e.g. pkg/), or use --sync-memory')
    else: publish(a.pkg, a.dry_run)
