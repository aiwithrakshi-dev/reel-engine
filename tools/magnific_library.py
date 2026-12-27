#!/usr/bin/env python3
"""Build and sync the private Magnific/Freepik asset library (icons, vectors, photos, PSD mockups, templates, videos).

  export MAGNIFIC_API_KEY=...            # your Magnific/Freepik API key (never commit it)
  python3 tools/magnific_library.py build  --plan assets/plan.json --max 95     # licensed downloads, resumable
  python3 tools/magnific_library.py upload                                       # ZIP per theme -> Drive Editing Pack/Magnific Asset Library
  python3 tools/magnific_library.py pull                                         # new machine: Drive library -> work/assets
  python3 tools/magnific_library.py index                                        # rebuild work/assets/asset_index.csv

Rules baked in (do not remove):
- Files come ONLY from the official download endpoints (/v1/icons/{id}/download, /v1/resources/{id}/download,
  /v1/videos/{id}/download) = licensed, watermark-free originals. Preview/thumbnail URLs are never saved.
- AI-generated stock is skipped by default (--allow-ai to include). His reels use no AI generation by the editor.
- The account has a download cap (~100 per window on the Plus plan, seen 21 Nov 2026). --max stops before it;
  a 429 / limit response stops cleanly and the next run resumes from work/assets/manifest.csv.
- Licence: the library stays private (his Drive). Never add the files to the GitHub repo or share the folder
  publicly — Freepik forbids redistributing resources as a downloadable collection.
"""
from __future__ import annotations
import os, sys, csv, json, time, glob, shutil, zipfile, argparse, subprocess, urllib.parse, urllib.request
from collections.abc import Iterator
from typing import Any
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..')); sys.path.insert(0, os.path.join(ROOT, 'engine'))
from paths import WORK
LIB = os.environ.get('REEL_ASSETS') or os.path.join(WORK, 'assets')
API = os.environ.get('MAGNIFIC_API_BASE', 'https://api.magnific.com')
MANIFEST = os.path.join(LIB, 'manifest.csv'); INDEX = os.path.join(LIB, 'asset_index.csv')
FIELDS = ['id', 'type', 'theme', 'file', 'style', 'licence', 'title', 'source']
DRIVE_LIB_NAME = 'Magnific Asset Library'


class LimitReached(Exception):
    """The account's download cap was hit (HTTP 429, or an error body that mentions a limit): build() stops cleanly."""


def api(path: str, params: dict[str, Any] | None = None, key: str | None = None) -> dict[str, Any]:
    """GET `path` (with `params`) on the Magnific API and return the parsed JSON. A 429, or any error body that mentions
    a limit, raises LimitReached; a 403 returns {'_skip': body} so the caller skips that item; other HTTP errors are raised."""
    url = f'{API}{path}' + ('?' + urllib.parse.urlencode(params, doseq=True) if params else '')
    req = urllib.request.Request(url, headers={'x-magnific-api-key': key, 'x-freepik-api-key': key, 'Accept-Language': 'en-US'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r: return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'ignore')[:300]
        if e.code == 429 or 'limit' in body.lower(): raise LimitReached(f'{e.code}: {body}')
        if e.code == 403: return {'_skip': body}
        raise


def _rows() -> list[dict[str, str]]:
    """The rows of manifest.csv as dicts; [] before the first download. Read as utf-8-sig, so a manifest that was opened and saved in
    Excel (which puts a byte-order mark in front of `id`) still has an `id` column instead of `\\ufeffid`."""
    if not os.path.exists(MANIFEST): return []
    with open(MANIFEST, newline='', encoding='utf-8-sig') as f: return list(csv.DictReader(f))


def _load_json(path: str) -> Any:
    """The JSON in `path` (the build plan, memory/drive_index.json), read as UTF-8."""
    with open(path, encoding='utf-8') as f: return json.load(f)


def done_ids() -> set[tuple[str, str]]:
    """(type, id) of everything already downloaded, so a re-run resumes instead of downloading twice."""
    return {(r['type'], r['id']) for r in _rows()}


def record(row: dict[str, Any]) -> None:
    """Append one downloaded item to manifest.csv (the header is written with the first row)."""
    new = not os.path.exists(MANIFEST); os.makedirs(LIB, exist_ok=True)
    with open(MANIFEST, 'a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, FIELDS); new and w.writeheader(); w.writerow(row)


def fetch(url: str, dest: str) -> None:
    """Stream `url` to the file `dest` in 1 MB chunks, creating its folder. The bytes go to `dest`.part and the file gets its real name
    only when the whole body is written, so a dropped connection or a full disk never leaves a truncated file under the final name (zips()
    packs every file in a theme folder, and the build would not have retried it); the part file is removed again when the download fails."""
    os.makedirs(os.path.dirname(dest), exist_ok=True); part = dest + '.part'
    try:
        with urllib.request.urlopen(url, timeout=300) as r, open(part, 'wb') as f:
            while True:
                b = r.read(1 << 20)
                if not b: break
                f.write(b)
        os.replace(part, dest)
    except BaseException:   # also Ctrl-C: nothing half-written stays behind
        if os.path.exists(part): os.remove(part)
        raise


def search(kind: str, term: str, page: int, key: str | None, extra: dict[str, Any]) -> dict[str, Any]:
    """One page (50 items) of search results for `term`. Icons and videos have their own endpoints; every other kind
    ('photo', 'vector', ...) goes through /v1/resources filtered by content type. `extra` are the plan job's own params."""
    if kind == 'icon': return api('/v1/icons', dict(term=term, page=page, per_page=50, **extra), key)
    if kind == 'video': return api('/v1/videos', dict(term=term, page=page, limit=50, **extra), key)
    return api('/v1/resources', dict(term=term, page=page, limit=50, **{f'filters[content_type][{kind}]': 1}, **extra), key)


def is_ai(item: dict[str, Any]) -> bool:
    """True if the search result is marked AI-generated, in any of the three places the API uses for that flag."""
    return bool(item.get('ai_generated') or item.get('is_ai_generated') or (item.get('meta') or {}).get('is_ai_generated'))


def build(a: argparse.Namespace) -> None:
    """The `build` command: work through the plan's jobs (type, theme, query, count), downloading licensed originals
    until each theme has `count` items, --max is reached or the download cap stops the run. Skips what the manifest already
    has and AI-generated stock (unless --allow-ai), logs each file to manifest.csv and rebuilds the index at the end, also
    when a network or disk error (no connection, an HTTP 401 or 500) stops the run: that exits with status 1 and one line."""
    key = os.environ.get('MAGNIFIC_API_KEY') or os.environ.get('FREEPIK_API_KEY')
    if not key: sys.exit('set MAGNIFIC_API_KEY (Magnific/Freepik API key) first')
    # checked before the first search: a missing or broken plan, or a job without its keys, used to end in a traceback (FileNotFoundError, JSONDecodeError, KeyError)
    try: plan = _load_json(a.plan)
    except OSError as e: sys.exit(f'{a.plan}: cannot read it ({e.strerror}): nothing was downloaded')
    except ValueError as e: sys.exit(f'{a.plan} is not valid JSON ({e}): nothing was downloaded')
    jobs = plan.get('jobs') if isinstance(plan, dict) else None
    if not (isinstance(jobs, list) and all(isinstance(j, dict) for j in jobs)):
        sys.exit(f'{a.plan} must be {{"jobs": [{{"type": ..., "theme": ..., "query": ..., "count": ...}}, ...]}}: nothing was downloaded')
    lack = [f'jobs[{i}] has no {k}' for i, j in enumerate(jobs) for k in ('type', 'theme', 'query', 'count') if k not in j]
    if lack: sys.exit(f"{a.plan}: {'; '.join(lack)}: nothing was downloaded")
    # "count": "60" used to be a TypeError traceback at its job, after the jobs before it had already spent downloads from the cap
    bad = [f'jobs[{i}].{k} must be text' for i, j in enumerate(jobs) for k in ('type', 'theme', 'query') if not isinstance(j[k], str)]
    bad += [f'jobs[{i}].count must be a whole number' for i, j in enumerate(jobs) if not isinstance(j['count'], int)]
    bad += [f'jobs[{i}].params must be an object' for i, j in enumerate(jobs) if not isinstance(j.get('params', {}), dict)]
    if bad: sys.exit(f"{a.plan}: {'; '.join(bad)}: nothing was downloaded")
    have = done_ids(); n = 0; failed = None
    try:
        for job in plan['jobs']:
            kind, theme, term, want = job['type'], job['theme'], job['query'], job['count']
            rows = _rows()
            got = sum(1 for r in rows if r['type'] == kind and r['theme'] == theme)
            page = 1
            while got < want and n < a.max:
                res = search(kind, term, page, key, job.get('params', {})); items = res.get('data') or []
                if not items: break
                for it in items:
                    if got >= want or n >= a.max: break
                    iid = str(it.get('id'))
                    if (kind, iid) in have or (is_ai(it) and not a.allow_ai): continue
                    if kind == 'icon':
                        d = api(f'/v1/icons/{iid}/download', dict(format='svg'), key)
                    elif kind == 'video':
                        d = api(f'/v1/videos/{iid}/download', None, key)
                    else:
                        d = api(f'/v1/resources/{iid}/download', dict(image_size=job.get('image_size', 'original')) if kind == 'photo' else None, key)
                    if '_skip' in d: continue
                    data = d.get('data') or {}; url = data.get('url'); fn = data.get('filename') or f'{iid}'
                    if not url: continue
                    dest = os.path.join(LIB, kind + 's', theme, f'{theme}_{iid}_{os.path.basename(fn)}'.replace(' ', '-'))
                    fetch(url, dest); have.add((kind, iid)); got += 1; n += 1
                    if kind == 'icon' and dest.endswith('.svg'): png512(dest)
                    record(dict(id=iid, type=kind, theme=theme, file=os.path.relpath(dest, LIB), style=job.get('style', ''),
                                licence='Magnific/Freepik subscriber licence (premium)' if it.get('premium') or (it.get('licenses') or [{}])[0].get('type') == 'premium' else 'Magnific/Freepik subscriber licence',
                                title=(it.get('title') or it.get('name') or '')[:120], source=f'magnific:{kind}:{iid}'))
                    print(f'{n:4d} {kind:6s} {theme:14s} {os.path.basename(dest)}', flush=True)
                    time.sleep(a.sleep)
                page += 1
    except LimitReached as e:
        print(f'\nDownload limit reached ({e}). Saved {n} this run. Re-run later - it resumes from {MANIFEST}.')
    except OSError as e:   # no connection, a timeout, an HTTP 401 or 500 (URLError, HTTPError), a full disk: used to be a traceback that left asset_index.csv behind manifest.csv
        failed = f'{type(e).__name__}: {e}'
    index(); print(f'downloaded {n} this run; library has {len(_rows())} files')
    if failed: sys.exit(f'stopped by {failed}: re-run later, it resumes from {MANIFEST}')


def png512(svg: str) -> None:
    """Make the 512 px PNG of an SVG icon under icons_png512/ (cairosvg, else rsvg-convert; silent if neither exists)."""
    out = svg.replace('/icons/', '/icons_png512/')[:-4] + '.png'; os.makedirs(os.path.dirname(out), exist_ok=True)
    try:
        import cairosvg; cairosvg.svg2png(url=svg, write_to=out, output_width=512, output_height=512)
    except Exception:
        try: subprocess.run(['rsvg-convert', '-w', '512', '-h', '512', '-o', out, svg], check=False)
        except FileNotFoundError: pass   # neither converter is installed: the PNG is optional (without this, the first SVG icon crashed build() before its manifest row was written)


def index() -> str:
    """Rewrite asset_index.csv, the copy of manifest.csv the renderer reads, and return its path. Only the FIELDS columns are copied:
    a column someone added to the manifest by hand is left out (it used to stop the copy half way and leave an empty index)."""
    rows = _rows()
    os.makedirs(LIB, exist_ok=True)   # no library yet: a first build stopped by the cap, or `index` before any pull/build
    with open(INDEX, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, FIELDS, extrasaction='ignore'); w.writeheader(); [w.writerow(r) for r in rows]
    return INDEX


def zips(max_mb: float = 25) -> list[str]:
    """ZIP per <type>/<theme>, split so each ZIP stays under max_mb (Drive API has no small limit; the Claude
    connector does: use --max-mb 3 when uploading through it)."""
    out = os.path.join(LIB, '_zips'); os.makedirs(out, exist_ok=True); made = []
    for tdir in sorted(glob.glob(os.path.join(LIB, '*s', '*'))):
        if '_zips' in tdir or not os.path.isdir(tdir): continue
        typ, theme = tdir.split(os.sep)[-2], tdir.split(os.sep)[-1]; files = sorted(glob.glob(os.path.join(tdir, '*')))
        png_dir = tdir.replace('/icons/', '/icons_png512/'); files += sorted(glob.glob(os.path.join(png_dir, '*'))) if typ == 'icons' else []
        part, size, z = 1, 0, None
        for p in files:
            s = os.path.getsize(p)
            if z is None or size + s > max_mb * 1e6:
                if z: z.close()
                zp = os.path.join(out, f'{typ}_{theme}_{part:02d}.zip'); z = zipfile.ZipFile(zp, 'w', zipfile.ZIP_DEFLATED); made.append(zp); part += 1; size = 0
            z.write(p, os.path.join(theme, 'png512' if 'png512' in p else os.path.splitext(p)[1][1:], os.path.basename(p))); size += s
        if z: z.close()
    return made


def upload(a: argparse.Namespace) -> None:
    """The `upload` command: zip each type/theme (parts of --max-mb) and upload the zips and the index to the Drive
    asset library folder, creating it under 'Editing Pack' if memory/drive_index.json does not name one."""
    sys.path.insert(0, os.path.dirname(__file__)); import drive_publish as dp
    svc = dp.service(); di = _load_json(os.path.join(ROOT, 'memory', 'drive_index.json'))
    root = di.get('asset_library', {}).get('id')
    if not root:
        ep = dp.find(svc, 'Editing Pack', 'root', dp.FOLDER) or {'id': 'root'}; root = dp.folder(svc, DRIVE_LIB_NAME, ep['id'])['id']
    for zp in zips(a.max_mb):
        typ = os.path.basename(zp).split('_')[0].capitalize(); fo = dp.folder(svc, typ, root)
        r = dp.upload(svc, zp, os.path.basename(zp), fo['id'], 'application/zip'); print('up', r['name'])
    r = dp.upload(svc, index(), 'Asset Index', root, 'text/csv', as_doc=False); print('index', r.get('webViewLink'))


def unpack(zp: str, kind_dir: str) -> None:
    """Unpack a ZIP made by zips() into the library layout build() writes. A member `<theme>/<ext>/<file>` goes to `<kind_dir>/<theme>/<file>`
    and an icon's `<theme>/png512/<file>` to `<kind_dir>_png512/<theme>/<file>`, which is where assets.icon() looks for it. Extracting the ZIP
    as it is left the `<ext>` and `png512` folders in between, so on a pulled library assets.files() found two folders called svg and png512
    where a theme's icons should be. A member that does not have that shape (or a name that would leave the library) is extracted as stored."""
    with zipfile.ZipFile(zp) as z:
        for info in z.infolist():
            parts = info.filename.split('/')
            if info.is_dir() or len(parts) != 3 or not all(p not in ('', '.', '..') and p == os.path.basename(p) for p in parts):
                z.extract(info, os.path.join(LIB, kind_dir)); continue
            theme, sub, name = parts
            dest = os.path.join(LIB, kind_dir + '_png512' if sub == 'png512' else kind_dir, theme, name)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(info) as src, open(dest, 'wb') as out: shutil.copyfileobj(src, out)


def drive_children(svc: Any, fid: str) -> Iterator[dict[str, Any]]:
    """Yield every file and folder directly inside Drive folder `fid` ({id, name, mimeType}), page after page. files().list gives at most 100 a
    page by default, so a folder with more files used to be pulled only in part, with no message."""
    token = None
    while True:
        r = svc.files().list(q=f"'{fid}' in parents and trashed=false", fields='nextPageToken,files(id,name,mimeType)', pageSize=1000, pageToken=token).execute()
        yield from r.get('files', [])
        token = r.get('nextPageToken')
        if not token: return


def pull(a: argparse.Namespace) -> None:
    """Download the Drive library (ZIPs) into work/assets and unpack each ZIP into the layout build() writes (see unpack()) — run on any new machine before rendering."""
    sys.path.insert(0, os.path.dirname(__file__)); import drive_publish as dp
    import io
    svc = dp.service()   # first: without the Google client libraries it exits with the pip line, where the import below was a ModuleNotFoundError
    from googleapiclient.http import MediaIoBaseDownload
    di = _load_json(os.path.join(ROOT, 'memory', 'drive_index.json')); root = di['asset_library']['id']
    def walk(fid: str) -> Iterator[dict[str, Any]]:
        """Yield every non-folder file below Drive folder `fid` ({id, name, mimeType}), going into sub-folders."""
        for f in drive_children(svc, fid):
            if f['mimeType'] == dp.FOLDER: yield from walk(f['id'])
            else: yield f
    for f in walk(root):
        if not f['name'].endswith(('.zip', '.jpg', '.png', '.mp4')): continue
        dest = os.path.join(LIB, '_drive', f['name']); os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest): continue
        # Download to .part and rename only once the file is complete (and unpacked): a pull that stopped half-way used to
        # leave a truncated file under the final name, which every later pull skipped and never unpacked.
        part = dest + '.part'; req = svc.files().get_media(fileId=f['id'])
        with io.FileIO(part, 'wb') as fh:
            dl = MediaIoBaseDownload(fh, req)
            while not dl.next_chunk()[1]: pass
        if dest.endswith('.zip'):
            typ = f['name'].split('_')[0]; unpack(part, typ if typ.endswith('s') else typ + 's')
        os.replace(part, dest)
        print('pulled', f['name'])


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('cmd', choices=['build', 'upload', 'pull', 'index'],
                                                    help='build: licensed downloads from the plan (resumable); upload: one ZIP per theme to Drive; pull: Drive library to work/assets; index: rebuild asset_index.csv')
    ap.add_argument('--plan', default=os.path.join(ROOT, 'assets', 'plan.json'), help='build: the download plan (default assets/plan.json)')
    ap.add_argument('--max', type=int, default=95, help="build: stop after this many new downloads, under the account's download cap (default 95)")
    ap.add_argument('--sleep', type=float, default=0.5, help='build: seconds to wait after each download (default 0.5)')
    ap.add_argument('--allow-ai', action='store_true', help='build: also download AI-generated stock (skipped by default)')
    ap.add_argument('--max-mb', type=float, default=25, help='upload: split a theme into several ZIPs so none is larger than this many MB (default 25)')
    a = ap.parse_args()
    # each of these was accepted: --sleep -1 ended in a ValueError after the first download, --max -1 downloaded nothing without saying so,
    # --max-mb 0 or less made one ZIP per file. nan and inf passed these comparisons too: time.sleep(nan) is a ValueError and time.sleep(inf)
    # an OverflowError after the first download, and --max-mb nan or inf never split a theme at all
    if a.max < 0: ap.error(f'--max must be 0 or more downloads (got {a.max})')
    if not 0 <= a.sleep < float('inf'): ap.error(f'--sleep must be 0 or more seconds (got {a.sleep:g})')
    if not 0 < a.max_mb < float('inf'): ap.error(f'--max-mb must be above 0 (got {a.max_mb:g})')
    {'build': build, 'upload': upload, 'pull': pull, 'index': lambda a: print(index())}[a.cmd](a)
