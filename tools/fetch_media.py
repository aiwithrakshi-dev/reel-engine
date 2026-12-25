#!/usr/bin/env python3
"""Download official media (og:image + large content images / mp4 / gif / webp) from a product page or blog post.

  python3 tools/fetch_media.py <url> <out_dir> [--max 12] [--minw 700] [--videos] [--start N]

--max N     keep at most N files (default 12, at least 1)
--minw PX   drop images and videos narrower than PX pixels (default 700)
--videos    only look at video links (.mp4 / .webm / .mov)
--start N   number the files from mN instead of m00, to add to a folder that already has some (the contact sheet is then not rewritten)
Needs curl, and ffmpeg for .webp images, on the PATH, and numpy + OpenCV (pip install -r requirements.txt).
B-roll priority 2 (SKILL.md §7): the product's own blog / docs / press page. Files are saved as-is (no previews, no
watermark removal); a sources.csv (UTF-8) records file -> page URL so the reel can credit the source on screen.
Writes a contact sheet out_dir/sheet.jpg so you can pick the right shot by looking.
"""
from __future__ import annotations
import sys, os, re, csv, argparse, html, urllib.parse, subprocess

ap = argparse.ArgumentParser(); ap.add_argument('url', help='product page or blog post to take the media from'); ap.add_argument('out', help='folder for the files, sources.csv and sheet.jpg')
ap.add_argument('--max', type=int, default=12, help='keep at most this many files (default 12, at least 1)')
ap.add_argument('--minw', type=int, default=700, help='drop images and videos narrower than this many pixels (default 700)'); ap.add_argument('--videos', action='store_true', help='videos only')
ap.add_argument('--start', type=int, default=0, help='first file index (append to an existing folder)'); a = ap.parse_args()
# curl fetches shop.com/post all the same, but a link such as /img/a.jpg cannot be resolved against it: the run ended "0 files"
if not re.match(r'https?://', a.url, re.I): ap.error(f'url must start with https:// or http:// (got {a.url!r})')
if a.max < 1: ap.error('--max must be at least 1')
if a.start < 0: ap.error('--start cannot be negative: it is the number of the first file (m00, m01, ...)')
try: import numpy as np, cv2   # imported after the arguments, so --help and a usage error work without OpenCV
except ImportError as e: sys.exit(f'fetch_media.py needs numpy and OpenCV ({e}): pip install -r requirements.txt')
# a file (or a file in the path) where the folder should be used to end in a FileExistsError / NotADirectoryError traceback
try: os.makedirs(a.out, exist_ok=True)
except OSError as e: ap.error(f"out {a.out!r} is not a folder I can write the media into ({e.strerror}): give a folder name")
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36'

WHY = ''   # what the last failed get() saw (curl's message, the HTTP status or a too-small page): the page failure below prints it

def get(url: str, path: str) -> bool:
    """Download url to path with curl; True only for an HTTP 200 that left more than 2000 bytes (smaller is an error page or a tracking pixel).
    Otherwise False and nothing is left at `path`: curl saves a 404 page or a half-finished download there, and the main loop skips a path
    that exists, so it would stay in the folder as a fake mNN.jpg and a rerun would never fetch it again. WHY then says what went wrong."""
    global WHY
    try: r = subprocess.run(['curl', '-sS', '-L', '-m', '40', '-A', UA, '-o', path, '-w', '%{http_code}', url], capture_output=True, text=True)
    except FileNotFoundError: sys.exit('fetch_media.py needs curl on the PATH to download the page and the media')
    ok = r.stdout.strip() == '200' and os.path.exists(path) and os.path.getsize(path) > 2000
    if not ok and os.path.exists(path): os.remove(path)
    if not ok: WHY = (r.stderr.strip().splitlines() or [f'HTTP {r.stdout.strip()}' if r.stdout.strip() != '200' else 'the page is under 2000 bytes'])[-1]
    return ok

def srcset_largest(value: str) -> str | None:
    """The last (largest) URL in an HTML srcset value, or None. It is split as the HTML spec does: a URL runs to the next space, so it may hold
    commas (an image CDN's `w_800,h_600`); a URL that ends in a comma has no descriptor; otherwise the descriptor (`800w`, `2x`) runs to the next
    comma. Splitting on every comma cut `/w_800,h_600/a.jpg` in two and fetched `h_600/a.jpg`, a path that does not exist."""
    last, i, n = None, 0, len(value)
    while i < n:
        while i < n and (value[i].isspace() or value[i] == ','): i += 1
        j = i
        while j < n and not value[j].isspace(): j += 1
        url, i = value[i:j], j
        if url.endswith(','): url = url.rstrip(',')
        else:
            while i < n and value[i] != ',': i += 1
        if url: last = url
    return last

page = os.path.join(a.out, '_page.html')
if not get(a.url, page): sys.exit(f'could not fetch {a.url}: {WHY}')
with open(page, encoding='utf-8', errors='ignore') as f: src = f.read()
cands = []
for m in re.finditer(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)(?::src)?["\'][^>]*content=["\']([^"\']+)', src, re.I): cands.append(m.group(1))
for m in re.finditer(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og:image|twitter:image)', src, re.I): cands.append(m.group(1))
for m in re.finditer(r'(?:src|data-src|poster)=["\']([^"\']+\.(?:png|jpe?g|webp|gif|mp4|webm)(?:\?[^"\']*)?)["\']', src, re.I): cands.append(m.group(1))
for m in re.finditer(r'srcset=["\']([^"\']+)["\']', src, re.I):
    big = srcset_largest(m.group(1))
    if big: cands.append(big)                               # largest rendition
# videos referenced from scripts / JSON (escaped slashes), e.g. Next.js data or CMS payloads
txt = src.replace('\\/', '/').replace('\\u002F', '/').replace('\\u0026', '&')
for m in re.finditer(r'((?:https?:)?//[^"\'\s<>()]+?\.(?:mp4|webm|mov)(?:\?[^"\'\s<>()]*)?)["\'\s<>)]', txt, re.I): cands.insert(0, m.group(1))
for m in re.finditer(r'["\'](/[^"\'\s<>]+?\.(?:mp4|webm|mov))["\']', txt, re.I): cands.insert(0, m.group(1))
if a.videos: cands = [c for c in cands if re.search(r'\.(mp4|webm|mov)', c, re.I)]
seen = set(); urls = []
for c in cands:
    u = urllib.parse.urljoin(a.url, html.unescape(c)); pu = urllib.parse.urlparse(u)
    k = re.sub(r'\?.*$', '', u); look = pu.path.lower()
    # an image proxy (Next.js /_next/image?url=%2Fimg%2Fa.jpg&w=1080) serves every picture from one path and names the file in `url=`: that
    # file, not the shared path, tells one picture from the next and is what to check for a logo. Dropping the query kept only the first picture.
    proxied = None if os.path.splitext(pu.path)[1] else urllib.parse.parse_qs(pu.query).get('url')
    if proxied: k += '?url=' + proxied[0]; look += ' ' + proxied[0].lower()
    # only the path is looked at: the host name is not a file name, and "siliconangle.com" or "pixelmator.com" would lose every image
    if k in seen or any(x in look for x in ('logo', 'favicon', 'icon', 'avatar', 'sprite', 'pixel', 'badge')): continue
    seen.add(k); urls.append(u)

rows: list[tuple[str, str, str, int, int]] = []; thumbs = []
for i, u in enumerate(urls):
    if len(rows) >= a.max: break
    ext = os.path.splitext(urllib.parse.urlparse(u).path)[1].lower() or '.jpg'
    if ext not in ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.mp4', '.webm', '.mov'): ext = '.jpg'
    if u.startswith('//'): u = 'https:' + u
    p = os.path.join(a.out, f'm{a.start + i:02d}{ext}')
    if os.path.exists(p): continue
    if not get(u, p): continue
    if ext in ('.mp4', '.webm', '.gif', '.mov'):
        cap = cv2.VideoCapture(p); n = cap.get(cv2.CAP_PROP_FRAME_COUNT); cap.set(cv2.CAP_PROP_POS_FRAMES, int(n // 3)); ok, im = cap.read()
    else:
        if ext == '.webp':   # .gif is read as a video above
            q = p + '.png'
            try: subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', p, '-frames:v', '1', q])
            except FileNotFoundError: sys.exit('fetch_media.py needs ffmpeg on the PATH to read .webp images')
            im = cv2.imread(q)
            if os.path.exists(q): os.remove(q)   # decoded only for the size check and the sheet; not a source file
        else: im = cv2.imread(p)
        ok = im is not None
    if not ok or im is None or im.shape[1] < a.minw: os.remove(p); continue
    rows.append((os.path.basename(p), u, a.url, im.shape[1], im.shape[0]))
    t = cv2.resize(im, (360, max(1, int(360 * im.shape[0] / im.shape[1]))))[:300]   # max(1, ..): a wide strip (2000 x 2 px) rounded to 0 px high, and cv2.resize raised
    t = cv2.copyMakeBorder(t, 0, 300 - t.shape[0], 0, 0, cv2.BORDER_CONSTANT); cv2.putText(t, os.path.basename(p), (8, 28), 0, 0.8, (0, 255, 255), 2)
    thumbs.append(t)
with open(os.path.join(a.out, 'sources.csv'), 'a', newline='', encoding='utf-8') as f: csv.writer(f).writerows(rows)   # UTF-8: page and file URLs can hold non-ASCII text
if thumbs and not a.start:
    while len(thumbs) % 3: thumbs.append(np.zeros_like(thumbs[0]))
    sheet = np.vstack([np.hstack(thumbs[i:i + 3]) for i in range(0, len(thumbs), 3)]); cv2.imwrite(os.path.join(a.out, 'sheet.jpg'), sheet)
print(len(rows), 'files ->', a.out)
for r in rows: print(r[0], r[3], 'x', r[4], r[1][:110])
