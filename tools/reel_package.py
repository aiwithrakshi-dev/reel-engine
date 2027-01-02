#!/usr/bin/env python3
"""Build the publish package for one rendered reel: everything that goes into the Drive day folder.

  python3 tools/reel_package.py --video out.mp4 --job job.json --title "Android Studio BYOA" \
      --caption caption.txt [--qc qc_report.md] [--thumb-t 12.6 | --thumb cover.png] [--date 2026-11-21] [--brand global] --out pkg/

Without --job give --template N (1-16). --thumb uses your own cover (1080x1920, at least 1080x1440) instead of a frame of the reel, and then --thumb-t is not used.
A --thumb-t past the end of the reel takes the frame 0.1 s before the end and says so on stderr (tools/reel_outputs.py refuses such a time instead).

Writes pkg/:
  <slug>_60fps.mp4          the reel (copied)
  <slug>_thumbnail.jpg      1080x1920 cover frame (+ <slug>_thumbnail_grid.jpg 1080x1440 3:4 profile-grid crop)
  caption.html              Instagram caption (4 lines + 5 lowercase hashtags), uploaded as a Google Doc
  timeline.html             per-second edit timeline: hook, headlines, scenes, captions, SFX, checks; uploaded as a Google Doc
  qc_report.md              copied with --qc; its table is also embedded in the timeline Doc
  manifest.json             what drive_publish.py uploads and where

With --post post.json (the file tools/reel_outputs.py describes) --caption is not needed: caption.html is built from the post, and the
package also gets the rest of the final outputs:
  <slug>_4k_60fps.mp4       2160x3840 60 fps master; the slow step, skipped with --no-4k
  caption.txt               caption + hashtags, then the alt text, the pinned comment and the DM reply
  dm_message.txt            the DM reply alone
  <slug>_dm_<doc>.pdf/.docx the DM document, when post.json has "dm_doc" (needs node and LibreOffice)
It also puts post.json's "thumb_title" on the cover and the grid crop, and prints "caption checks: PASS" or "FIX ..." with the failed checks.
"""
from __future__ import annotations
import os, sys, json, math, re, shutil, argparse, subprocess, datetime, html
from typing import Any
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..')); sys.path.insert(0, os.path.join(ROOT, 'engine'))
from templates import TEMPLATES

CSS = ('body{font-family:Arial,sans-serif;font-size:11pt;color:#111} h1{font-size:20pt} h2{font-size:14pt;margin-top:18pt}'
       'table{border-collapse:collapse;width:100%} td,th{border:1px solid #bbb;padding:4pt 6pt;vertical-align:top;font-size:10pt}'
       'th{background:#f1f1f1;text-align:left} .k{color:#E3121B;font-weight:bold}')


def _read(path: str) -> str:
    """The text of `path`, read as UTF-8 whatever the platform's default encoding is (captions and QC reports can hold Kannada)."""
    with open(path, encoding='utf-8') as f: return f.read()


def _write(path: str, text: str) -> None:
    """Write `text` to `path` as UTF-8, to match the <meta charset="utf-8"> in the HTML and the encoding _read expects."""
    with open(path, 'w', encoding='utf-8') as f: f.write(text)


def _load_json(path: str) -> Any:
    """The JSON in `path` (job.json, a words file), read as UTF-8."""
    with open(path, encoding='utf-8') as f: return json.load(f)


def slugify(s: str) -> str:
    """File-name stem for a title: lowercase a-z / 0-9 runs joined by '_', at most 48 characters and never ending in '_'.
    A title with no a-z/0-9 at all (all Kannada) gives 'reel', not ''."""
    return re.sub(r'[^a-z0-9]+', '_', s.lower()).strip('_')[:48].rstrip('_') or 'reel'


def fmt(t: float) -> str:
    """Seconds as m:ss.cc for the timeline Doc. Seconds that round up to 60.00 carry into the minute (59.996 -> 1:00.00,
    not 0:60.00)."""
    s = f'{t % 60:05.2f}'
    return f'{int(t // 60) + 1}:00.00' if s == '60.00' else f'{int(t // 60)}:{s}'


def thumbnail(video: str, t: float, out: str, grid_out: str) -> None:
    """Grab the frame at t seconds as the 1080x1920 cover JPEG (out), and crop the 1080x1440 3:4 profile-grid version from y 240 (grid_out)."""
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(t), '-i', video, '-frames:v', '1', '-q:v', '2', out], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', out, '-vf', 'crop=1080:1440:0:240', '-q:v', '2', grid_out], check=True)


def frame_size(video: str) -> tuple[int, int] | None:
    """(width, height) of the first video stream of `video` in pixels, or None when ffprobe does not say."""
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0:s=x', video],
                       capture_output=True, text=True)
    try: w, h = (int(v) for v in r.stdout.strip().split('x')); return w, h
    except ValueError: return None


def caption_html(title: str, caption: str, meta: dict[str, Any]) -> str:
    """The caption Doc (HTML that drive_publish.py uploads as a Google Doc): the caption text line by line to copy-paste, a
    PASS/CHECK table (2-4 text lines, first line <= 125 characters, 3-5 hashtags, all lowercase) and the meta table."""
    lines = [l for l in caption.strip().splitlines()]
    body = ''.join(f'<p>{html.escape(l) if l.strip() else "&nbsp;"}</p>' for l in lines)
    tags = re.findall(r'#\w+', caption)
    text = [l for l in lines if l.strip() and not l.strip().startswith('#') and not l.startswith('---')]
    checks = [('short caption: 2-4 lines', 2 <= len(text) <= 4), ('first line <= 125 chars', bool(text) and len(text[0]) <= 125),
              ('3-5 hashtags', 3 <= len(tags) <= 5), ('hashtags lowercase', all(t == t.lower() for t in tags))]
    rows = ''.join(f'<tr><td>{k}</td><td>{"PASS" if v else "CHECK"}</td></tr>' for k, v in checks)
    mrows = ''.join(f'<tr><th>{html.escape(k)}</th><td>{html.escape(str(v))}</td></tr>' for k, v in meta.items())
    return (f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body><h1>{html.escape(title)} — Instagram caption</h1>'
            f'<h2>Caption (copy-paste)</h2>{body}<h2>Checks</h2><table>{rows}</table><h2>Post details</h2><table>{mrows}</table>'
            '<p>Burned-in text is never part of the caption. AI label: only if the reel contains photorealistic AI video or audio.</p></body></html>')


def timeline_html(title: str, job: dict[str, Any], spec: dict[str, Any], meta: dict[str, Any], qc: str | None = None) -> str:
    """The edit-timeline Doc (HTML): every hook, label, headline, scene in/out, banner and flash from the job in time order,
    the spoken words grouped by second (job['words'] is a list of [word, start, end] or the path of a JSON file holding one;
    words are glossary-fixed and cut at job['duration']), the rules applied, and the QC table when qc (the text of qc_report.md) is given."""
    ev = [(0.0, 'HOOK', f"{job.get('hook') or '?'} (accent {spec['palette']['accent']}) + impact SFX")]
    for h in job.get('headlines', []):
        ev.append((h['label_t'], 'LABEL', h['label'])); ev.append((h['big_t'], 'HEADLINE', h['big']))
    for i, s in enumerate(job.get('scenes', [])):
        what = ' · '.join(x for x in (s.get('kicker'), s.get('title'), s.get('sub'), os.path.basename(s['image']) if s.get('image') else None,
                                      'quote card' if s.get('quote') else None, 'tree: ' + ' / '.join(s['items']) if s.get('items') else None) if x)
        ev.append((s['t0'], f'SCENE {i + 1} IN', what)); ev.append((s['t1'], f'SCENE {i + 1} OUT', 'back to talking head'))
    if job.get('banner'): ev.append((job['banner'][0], 'BANNER', f"{job['banner'][2]} / {job['banner'][3]}"))
    for t in job.get('flash', []): ev.append((t, 'FLASH', 'full-colour word flash'))
    ev.sort(key=lambda e: e[0])
    words = job['words'] if isinstance(job['words'], list) else _load_json(job['words'])
    from template_render import fix_words
    words = fix_words([tuple(w) for w in words], job.get('glossary'))
    words = [w for w in words if w[1] < job['duration']]
    rows = ''.join(f'<tr><td>{fmt(t)}</td><td class="k">{k}</td><td>{html.escape(str(v))}</td></tr>' for t, k, v in ev)
    sec: dict[int, list[str]] = {}
    for w, s, e in words: sec.setdefault(int(s), []).append(w)
    srows = ''.join(f'<tr><td>{fmt(k)}</td><td>{html.escape(" ".join(v))}</td></tr>' for k, v in sorted(sec.items()))
    rules = ''.join(f'<li>{r}</li>' for r in [
        '1080x1920, 60 fps, H.264 High + AAC 48 kHz, -14 LUFS, true peak <= -1 dBTP',
        'Readable elements inside the safe zone x 65-960, y 270-1250',
        'Face-clear: no text, card or effect layer on the face oval (FaceZone check on every box)',
        'Captions follow speech (never early); one hook not used in the last 5 reels'])
    mrows = ''.join(f'<tr><th>{html.escape(k)}</th><td>{html.escape(str(v))}</td></tr>' for k, v in meta.items())
    return (f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body><h1>{html.escape(title)} — edit timeline</h1>'
            f'<table>{mrows}</table><h2>Events</h2><table><tr><th>time</th><th>event</th><th>detail</th></tr>{rows}</table>'
            f'<h2>Spoken words by second</h2><table><tr><th>time</th><th>words</th></tr>{srows}</table><h2>Rules applied</h2><ul>{rules}</ul>'
            + (qc_html(qc) if qc else '') + '</body></html>')


def iso_date(s: str) -> str:
    """argparse type for --date: `s` as YYYY-MM-DD. The date names the Drive day folder, and a bad one used to fail only
    at the very end, after the 4K master was made."""
    try: return datetime.datetime.strptime(s, '%Y-%m-%d').date().isoformat()
    except ValueError: raise argparse.ArgumentTypeError(f'{s!r} is not a date in the form YYYY-MM-DD')


def thumb_second(s: str) -> float:
    """argparse type for --thumb-t: a time in seconds from the start of the reel, 0 or more. nan and inf used to go to ffmpeg's -ss as they were
    typed and end in a CalledProcessError traceback after the reel was copied into --out, and a negative time quietly gave the first frame.
    A non-number is argparse's own error."""
    t = float(s)
    if not 0 <= t < float('inf'): raise argparse.ArgumentTypeError(f'{s} s: --thumb-t is a time in seconds from the start of the reel, 0 or more')
    return t


def qc_html(md: str) -> str:
    """The table of qc_report.md as HTML for the timeline Doc: a heading made from the line containing 'Result', then one row
    per table row (the header row and the |---| rule are skipped; a row whose detail merely contains '---' is kept, so a FIX row never
    drops out of the Doc)."""
    rows = [l.strip().strip('|').split('|') for l in md.splitlines() if l.startswith('|') and not re.fullmatch(r'\|[\s:|-]+\|\s*', l)][1:]
    res = next((l.replace('*', '') for l in md.splitlines() if 'Result' in l), '')
    return (f'<h2>QC — {html.escape(res)}</h2><table><tr><th>check</th><th>result</th><th>detail</th></tr>'
            + ''.join('<tr>' + ''.join(f'<td>{html.escape(c.strip().strip("`"))}</td>' for c in r) + '</tr>' for r in rows) + '</table>')


def job_problems(job: dict[str, Any]) -> list[str]:
    """What in a job.json would stop timeline_html half way, one sentence each (empty when the job is fine): a headline without
    label / big / label_t / big_t, a scene without t0 / t1, a banner shorter than [t0, t1, title, sub], a flash that is not a
    list of seconds, a duration that is not a number, words that are not a path or [word, start, end] rows, a glossary that
    is not a path or {word: spelling}. Only the keys reel_package reads are looked at; whether a words or glossary path exists is not."""
    out: list[str] = []
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)   # NaN and infinity (json.load takes both) ended in fmt() as a ValueError / OverflowError
    show = lambda v: repr(v)[:30]

    def item_list(key: str, needs: str) -> list[tuple[str, dict[str, Any]]]:
        """The (name, object) pairs of job[key], with a problem noted for each entry that is not an object (or for a key that is not a list)."""
        items = job.get(key, [])
        if not isinstance(items, list): out.append(f'{key} must be a list (got {show(items)})'); return []
        for i, it in enumerate(items):
            if not isinstance(it, dict): out.append(f'{key}[{i}] must be an object with {needs} (got {show(it)})')
        return [(f'{key}[{i}]', it) for i, it in enumerate(items) if isinstance(it, dict)]

    def check(name: str, d: dict[str, Any], seconds: tuple[str, ...], text: tuple[str, ...] = (), present: tuple[str, ...] = ()) -> None:
        """Note a problem for each key of `seconds` that is missing or not a number, each of `present` that is missing, and each of `text` that is set but not text."""
        for k in seconds + present:
            if k not in d: out.append(f'{name} has no {k}')
        out.extend(f'{name}.{k} must be a number of seconds (got {show(d[k])})' for k in seconds if k in d and not num(d[k]))
        out.extend(f'{name}.{k} must be text (got {show(d[k])})' for k in text if d.get(k) and not isinstance(d[k], str))

    for name, h in item_list('headlines', 'label, big, label_t and big_t'): check(name, h, ('label_t', 'big_t'), present=('label', 'big'))
    for name, s in item_list('scenes', 't0 and t1'):
        check(name, s, ('t0', 't1'), text=('kicker', 'title', 'sub', 'image'))
        if s.get('items') and not (isinstance(s['items'], list) and all(isinstance(x, str) for x in s['items'])): out.append(f'{name}.items must be a list of text')
    if job.get('banner') and not (isinstance(job['banner'], list) and len(job['banner']) >= 4 and num(job['banner'][0])):
        out.append('banner must be [t0, t1, title, sub] with t0 a number of seconds')
    flash = job.get('flash', [])
    if not (isinstance(flash, list) and all(num(t) for t in flash)): out.append(f'flash must be a list of seconds (got {show(flash)})')
    if job.get('duration') and not num(job['duration']): out.append(f"duration must be a number of seconds (got {show(job['duration'])})")
    words = job['words']
    if isinstance(words, list):
        out.extend(f'words[{i}] must be [word, start, end] with the times in seconds (got {show(r)})' for i, r in enumerate(words)
                   if not (isinstance(r, (list, tuple)) and len(r) == 3 and isinstance(r[0], str) and num(r[1]) and num(r[2])))
    elif not isinstance(words, str): out.append(f'words must be a list of [word, start, end] or the path of a JSON file (got {show(words)})')
    gloss = job.get('glossary')
    if gloss and not (isinstance(gloss, str) or (isinstance(gloss, dict) and all(isinstance(v, str) for v in gloss.values()))):
        out.append('glossary must be {word: spelling} or the path of a JSON file')
    return out


def file_problems(key: str, loaded: Any) -> list[str]:
    """What is wrong with the JSON read from the file a job's `key` ('words' or 'glossary') names, one sentence each (empty when it
    can be used): the same rules job_problems applies to an inline value, except that a path inside the file is not followed."""
    if isinstance(loaded, str): return [f'{key} must be the data itself, not another path (got {loaded[:30]!r})']
    return [p.replace(' or the path of a JSON file', '') for p in job_problems({'words': [], key: loaded})]   # the file's own content is data, so "or the path" would mislead


def main() -> None:
    """Check the arguments and every input file first, then build the package in --out: the reel and its thumbnails, the
    caption and timeline HTML, (with --post) the 4K master, caption.txt, DM reply and DM document, and manifest.json."""
    ap = argparse.ArgumentParser(); ap.add_argument('--video', required=True, help='the rendered 1080x1920 60 fps reel (MP4)')
    ap.add_argument('--job', help="the render's job.json: hook, headlines, scenes and words for the timeline Doc")
    ap.add_argument('--template', type=int, choices=sorted(TEMPLATES), metavar='N', help='template number (1-16) when there is no --job')
    ap.add_argument('--title', required=True, help='reel title: names the package files and the Drive folder')
    ap.add_argument('--caption', help='text file with the Instagram caption (needed unless --post is given)')
    ap.add_argument('--qc', help='qc_report.md: copied into the package, its table is also embedded in the timeline Doc')
    ap.add_argument('--post', help='post.json: SEO caption, alt text, pinned comment, DM message + DM document spec (tools/reel_outputs.py)')
    ap.add_argument('--no-4k', action='store_true', help='with --post, skip the 4K 60 fps master (it is the slow step)')
    ap.add_argument('--thumb-t', type=thumb_second, help="second of the reel to take the thumbnail frame from (default: 0.6 s after the last headline's big word, else 40 percent of the way into the reel); past the end of the reel it takes the frame 0.1 s before the end, with a note")
    ap.add_argument('--thumb', help='cover image (1080x1920) to use as the thumbnail instead of a frame of the reel')
    ap.add_argument('--date', type=iso_date, default=datetime.date.today().isoformat(), help='delivery date as YYYY-MM-DD (default: today); it picks the Drive day folder')
    ap.add_argument('--brand', default='global', help='brand written into the post details and the manifest (default global)')
    ap.add_argument('--out', required=True, help='package folder to write'); a = ap.parse_args()
    # checked before anything is copied: without a caption the package used to stop half-built with a TypeError
    if not (a.caption or a.post): ap.error('needs the Instagram caption: --caption caption.txt or --post post.json')
    # a blank title (--title "" or an unset variable in quotes) used to build a package whose Drive folder and two Docs have no name: " — Caption"
    if not a.title.strip(): ap.error('--title is blank: it names the Drive folder and the Docs, so give the reel a title')
    # the help and the usage say so, but the code took `a.template or 1`: a forgotten flag packaged a /temp-N reel as /temp-1, and drive_publish.py then logged that template in memory/content_log.json
    if not (a.job or a.template): ap.error('needs --job job.json, or --template N (1-16) when there is no job.json: without either the reel would be recorded as /temp-1')
    missing = [f'--{k} {p}' for k, p in [('video', a.video), ('job', a.job), ('caption', a.caption), ('post', a.post), ('qc', a.qc),
                                         ('thumb', a.thumb)] if p and not os.path.isfile(p)]
    if missing: ap.error('file not found: ' + ', '.join(missing))
    # ffprobe reads the duration just below and ffmpeg makes the thumbnails: a missing one used to be a FileNotFoundError traceback,
    # from the thumbnail step after the video had already been copied into --out
    for tool in ('ffprobe', 'ffmpeg'):
        if not shutil.which(tool): ap.error(f'{tool} is not installed or not on PATH: run tools/doctor.py to see what is missing')
    # the reel is probed before anything is copied: a file that is not a video used to be copied into --out and then end in
    # "ValueError: could not convert string to float: ''", leaving a half-built package
    pr = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.video], capture_output=True, text=True)
    try: dur = float(pr.stdout)
    except ValueError: ap.error(f"--video {a.video} cannot be read as a video ({(pr.stderr.strip().splitlines() or ['ffprobe found no duration'])[-1]})")
    # without --thumb the cover is a frame of the reel: a reel under 1080x1440 (a 720x1280 export) was copied into --out, then ended in a
    # CalledProcessError from the 1080x1440 grid crop, leaving the copy and the cover behind
    size = None if a.thumb else frame_size(a.video)
    if size and (size[0] < 1080 or size[1] < 1440):
        ap.error(f'--video {a.video} is {size[0]}x{size[1]}: the cover is a frame of the reel and its 1080x1440 profile-grid crop needs at least that much (the reel is 1080x1920); give --thumb to use another cover')
    if a.thumb:   # an unreadable or too small cover used to be copied into --out first and then end in a CalledProcessError from the grid crop
        from PIL import Image
        try:
            with Image.open(a.thumb) as im: cw, ch, thumb_format = *im.size, im.format
        except OSError as e: ap.error(f'--thumb {a.thumb} is not an image Pillow can read ({e})')
        if cw < 1080 or ch < 1440: ap.error(f'--thumb {a.thumb} is {cw}x{ch}: the 1080x1440 profile-grid crop needs at least that much (the cover is 1080x1920)')
    if a.post:   # checked before the copy and the 4K master, which a missing key used to follow with a KeyError
        import reel_outputs as RO; post = RO.read_post(a.post, RO.POST_KEYS + ('keyword',), ap.error)
        gone = RO.missing_tools(post, a.no_4k)   # node, zip and soffice for a "dm_doc": reel_outputs.py asks before it makes --out, this used to find out after the copy and the thumbnails
        if gone: ap.error(f"{', '.join(gone)} not installed or not on PATH: run tools/doctor.py to see what is missing")
    else: post = None
    if a.job:   # checked before anything is copied: a job.json that was not the render's (no template, no words) used to end in a KeyError, or a traceback, with a half-built --out
        try: job = _load_json(a.job)
        except ValueError as e: ap.error(f'--job {a.job} is not valid JSON ({e})')
        lack = [k for k in ('template', 'words') if not isinstance(job, dict) or k not in job]
        if lack: ap.error(f"--job {a.job} has no {', '.join(lack)}: give the job.json the reel was rendered from")
        try: known = int(job['template']) in TEMPLATES
        except (TypeError, ValueError): known = False
        if not known: ap.error(f"--job {a.job}: template {job['template']!r} is not one of {', '.join(map(str, sorted(TEMPLATES)))}")
        found = job_problems(job)   # the rest of the job is read only after the video is copied and the thumbnails are made
        if found: ap.error(f"--job {a.job} cannot be used for the timeline Doc: {'; '.join(found[:5])}" + (f' (and {len(found) - 5} more)' if len(found) > 5 else ''))
        for key in ('words', 'glossary'):   # job_problems does not look inside a path: a missing or broken one used to stop timeline_html after the copy
            if isinstance(job.get(key), str):
                try: loaded = _load_json(job[key])
                except (OSError, ValueError) as e: ap.error(f"--job {a.job}: {key} {job[key]!r} cannot be read as JSON ({e})")
                found = file_problems(key, loaded)   # a words file of the wrong shape ended in a ValueError, a glossary one in an AttributeError, inside fix_words after the copy
                if found: ap.error(f"--job {a.job}: {key} {job[key]!r} cannot be used: {'; '.join(found[:5])}" + (f' (and {len(found) - 5} more)' if len(found) > 5 else ''))
    else: job = dict(template=a.template or 1, headlines=[], scenes=[], words=[], duration=0, hook=None)   # was '?', which manifest.json and then memory/content_log.json kept as the reel's hook, so it took one of the last-5 places
    for flag, src in (('caption', None if a.post else a.caption), ('qc', a.qc)):   # both are read as UTF-8 only after the copy: Notepad's "Unicode" (UTF-16) used to end in a UnicodeDecodeError
        if src:
            try: _read(src)
            except (OSError, ValueError) as e: ap.error(f'--{flag} {src} cannot be read as UTF-8 text ({e})')
    n = int(job['template']); spec = TEMPLATES[n]; slug = slugify(a.title)
    vid = os.path.join(a.out, f'{slug}_60fps.mp4')
    th, tg = os.path.join(a.out, f'{slug}_thumbnail.jpg'), os.path.join(a.out, f'{slug}_thumbnail_grid.jpg')
    # an input that already sits where the package writes its copy used to end in shutil.SameFileError: --qc only at the very
    # end, after the 4K master, leaving no manifest.json
    for flag, src, dest in (('video', a.video, vid), ('thumb', a.thumb, th), ('qc', a.qc, os.path.join(a.out, 'qc_report.md'))):
        if src and os.path.exists(dest) and os.path.samefile(src, dest):
            ap.error(f'--{flag} {src} is the file the package itself writes in --out: give it from another folder, or choose another --out')
    try: os.makedirs(a.out, exist_ok=True)   # a file where the folder should be (or in its path) used to end in a FileExistsError / NotADirectoryError traceback
    except OSError as e: ap.error(f"--out {a.out!r} is not a folder I can write the package into ({e.strerror}): give a folder name")
    shutil.copy(a.video, vid)
    if not job.get('duration'): job['duration'] = dur
    if a.thumb:
        if thumb_format == 'JPEG': shutil.copy(a.thumb, th)
        else: subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', a.thumb, '-q:v', '2', th], check=True)   # a PNG copied to *_thumbnail.jpg stayed a PNG, listed as image/jpeg in the manifest
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', th, '-vf', 'crop=1080:1440:0:240', tg], check=True)
    else:
        t = a.thumb_t if a.thumb_t is not None else (job['headlines'][-1]['big_t'] + 0.6 if job.get('headlines') else dur * 0.4)
        # the frame is clamped to 0.1 s before the end; for a --thumb-t the user typed that meant a different cover from the one asked for, with no word about it
        # (tools/reel_outputs.py refuses such a time). The default time is clamped without a note: nobody chose it.
        if a.thumb_t is not None and a.thumb_t > dur - 0.1:
            print(f'note: --thumb-t {a.thumb_t:g} s is past the end of the {dur:.2f} s reel, so the cover is its frame at {dur - 0.1:.2f} s', file=sys.stderr)
        thumbnail(vid, min(t, dur - 0.1), th, tg)
    meta = {'date': a.date, 'brand': a.brand, 'template': f"/temp-{n} {spec['name']}", 'hook': job.get('hook') or '?', 'duration': f'{dur:.2f} s',
            'video': os.path.basename(vid), 'reference style': spec['ref']}
    if post: cap = '\n'.join(post['caption']) + '\n\n' + ' '.join(post['hashtags'])
    else: cap = _read(a.caption)
    _write(os.path.join(a.out, 'caption.html'), caption_html(a.title, cap, meta))
    _write(os.path.join(a.out, 'timeline.html'), timeline_html(a.title, job, spec, meta, _read(a.qc) if a.qc else None))
    files = [dict(path=os.path.basename(vid), kind='video', mime='video/mp4'), dict(path=os.path.basename(th), kind='thumbnail', mime='image/jpeg'),
             dict(path=os.path.basename(tg), kind='thumbnail_grid', mime='image/jpeg'),
             dict(path='caption.html', kind='caption', mime='text/html', doc_title=f'{a.title} — Caption'),
             dict(path='timeline.html', kind='timeline', mime='text/html', doc_title=f'{a.title} — Timeline')]
    if post and post.get('thumb_title'):
        import reel_outputs as RO; RO.title_overlay(th, post['thumb_title'], post.get('thumb_sub'), tg)
    if post:   # every reel: 4K 60 fps master, SEO caption + alt text + pinned comment, DM reply, watermarked DM document
        import reel_outputs as RO
        if not a.no_4k:
            v4k = os.path.join(a.out, f'{slug}_4k_60fps.mp4'); RO.master_4k(vid, v4k)
            files.insert(1, dict(path=os.path.basename(v4k), kind='video_4k', mime='video/mp4'))
        extra = f"\n\n---\nAlt text:\n{post['alt_text']}\n\nPinned comment:\n{post['pinned_comment']}\n\nDM reply (comment {post['keyword']}):\n{post['dm_message']}\n"
        _write(os.path.join(a.out, 'caption.txt'), cap + extra); _write(os.path.join(a.out, 'dm_message.txt'), post['dm_message'] + '\n')
        files.append(dict(path='dm_message.txt', kind='dm_message', mime='text/plain', doc_title=f'{a.title} — DM reply'))
        if post.get('dm_doc'):
            dx, pdf = RO.dm_doc(post['dm_doc'], os.path.join(a.out, f"{slug}_dm_{RO.dm_doc_name(post['dm_doc']['title'])}"), a.out)
            files += [dict(path=os.path.basename(pdf), kind='dm_doc_pdf', mime='application/pdf'),
                      dict(path=os.path.basename(dx), kind='dm_doc_docx', mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document')]
        bad = [k for k, v in RO.caption_checks(post) if not v]
        print('caption checks:', 'PASS' if not bad else 'FIX ' + '; '.join(bad))
    if a.qc:
        shutil.copy(a.qc, os.path.join(a.out, 'qc_report.md'))   # the QC table is also inside the timeline Doc
    d = datetime.date.fromisoformat(a.date)
    man = dict(title=a.title, slug=slug, date=a.date, brand=a.brand, template=n, hook=job.get('hook'), duration=round(dur, 2),
               drive_path=['Social Media', d.strftime('%Y-%m %B'), f'Day {d.day:02d} - {a.date}', a.title], files=files)
    with open(os.path.join(a.out, 'manifest.json'), 'w') as f: json.dump(man, f, indent=1)
    print('package ->', a.out, '| drive:', ' / '.join(man['drive_path']))


if __name__ == '__main__':
    main()
