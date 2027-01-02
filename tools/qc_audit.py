#!/usr/bin/env python3
"""One-command delivery audit for a finished reel -> qc_report.md (PASS / FIX per check).

  python3 tools/qc_audit.py final_reel_60fps.mp4 --tlog part1.mp4.tlog.json part2.mp4.tlog.json \
      --hook zoom_punch --new-reel --srt captions.srt --cover cover.png --sheets qc/ --out qc_report.md

Checks: 1080x1920 · 60 fps (r_frame_rate 60/1, frames ≈ 60 × duration) · H.264 + AAC · length (15-90 s; over 90 s is a FIX,
the 180 s ceiling in the row label is not tested on its own) · file size (< 4 GB; warn > 300 MB) · loudness −14 LUFS ±1 · true peak ≤ −1 dBTP · every headline typed
≥ 0.25 s before its scene change (tlog) · hook not used in the last 5 reels (hook_log.md; give --new-reel when this reel is
not logged yet, otherwise the newest row is taken to be this reel's own and only the 4 before it count) · captions present,
≤ 30 chars per line (SRT; the cue times are not checked) · cover inside the 3:4 grid crop · optional safe-zone contact
sheets at 12 fps.
"""
from __future__ import annotations
import argparse, json, math, os, re, subprocess, sys
from collections.abc import Iterable
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK_LOG = os.path.join(HERE, '..', 'skill', 'aiwithrakshith-kinetic-reel-editor', 'references', 'hook_log.md')


def probe(path: str) -> dict[str, Any]:
    """ffprobe's JSON for the file (each stream's codec, size, frame rate and frame count; the format's duration and
    size). Exits with ffprobe's own message when the file cannot be read, and with one line when ffprobe is not installed."""
    try:
        r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames'
                            ':format=duration,size', '-of', 'json', path], capture_output=True, text=True)
    except FileNotFoundError: sys.exit('ffprobe is not installed or not on PATH: run tools/doctor.py to see what is missing')
    if r.returncode: sys.exit(f'cannot read {path}: {r.stderr.strip() or f"ffprobe exit {r.returncode}"}')
    return json.loads(r.stdout)


def loudness(path: str) -> tuple[float | None, float | None]:
    """(integrated loudness in LUFS, true peak in dBFS) from ffmpeg's ebur128 summary; a value is None when ffmpeg
    printed no figure for it, which the checks then report as a failure. Exits with one line when ffmpeg is not installed."""
    try:
        err = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-af', 'ebur128=peak=true', '-f', 'null', '-'],
                             capture_output=True, text=True).stderr
    except FileNotFoundError: sys.exit('ffmpeg is not installed or not on PATH: run tools/doctor.py to see what is missing')
    summ = err[err.rfind('Summary'):]
    i = re.search(r'I:\s+(-?[\d.]+) LUFS', summ); p = re.search(r'Peak:\s+(-?[\d.]+) dBFS', summ)
    return (float(i.group(1)) if i else None, float(p.group(1)) if p else None)


def tlog_holds(paths: Iterable[str], fps: float = 30) -> list[tuple[str, float]]:
    """How long each headline stays on screen fully typed, from the .tlog.json files the renderer writes: a list of
    (text, seconds) in screen order. The hold runs from the frame the headline is fully typed to the frame it dissolves
    ('gone') or, without one, one frame past the last frame it was drawn. A headline that spans several render parts
    is merged, using its last frame from any of them. `fps` is the tlog's frame rate."""
    T: dict[str, dict[str, Any]] = {}
    for p in paths:
        with open(p, encoding='utf-8') as f: log = json.load(f)
        for k, v in log.items():
            if k in T: T[k]['last'] = max(T[k]['last'], v['last'])
            else: T[k] = dict(v)
    rows = []
    for k, v in sorted(T.items(), key=lambda x: x[1]['start']):
        end = v['gone'] if v.get('gone') else v['last'] + 1
        rows.append((v['text'], round((end - v['full']) / fps, 2)))
    return rows


def tlog_problem(path: str) -> str | None:
    """Why the file at `path` is not a .tlog.json the render script wrote (not JSON, not UTF-8, not an object of entries with
    text, start, full and last, with finite frame numbers), or None when tlog_holds can read it. Run before the slow checks: another JSON file given
    as --tlog used to end in a KeyError or TypeError traceback after the loudness pass."""
    try: rows = tlog_holds([path])
    except ValueError as e: return f'not valid JSON in UTF-8 ({e})'
    except KeyError as e: return f'an entry has no {e.args[0]!r} (the render script writes text, start, full and last for each headline)'
    except (TypeError, AttributeError): return 'not an object of headline entries (text, start, full, last), as the render script writes it (<video>.tlog.json)'
    # json.load accepts NaN and Infinity: such a frame number made the hold nan or inf, which is never < 0.25, so the headline passed unchecked
    for text, hold in rows:
        if not math.isfinite(hold): return f'the frame numbers of the headline {text!r} are not finite (start, full, last and gone must be frame counts, not NaN or Infinity)'
    return None


def recent_hooks(n: int = 5) -> list[str]:
    """The hooks of the n newest reels, from the table in hook_log.md (newest row first): the first `backticked` name in
    each row. A table row with backticks but no such name (a path like `/temp-1`, say) is skipped, not an error. An empty
    list when the log file does not exist."""
    if not os.path.exists(HOOK_LOG): return []
    with open(HOOK_LOG, encoding='utf-8') as f:
        names = (re.findall(r'`(\w+)`', l) for l in f if l.startswith('|') and '`' in l)
        hs = [m[0] for m in names if m]
    return hs[:n]


def srt_check(path: str) -> tuple[int, int]:
    """(cues, long lines) of an SRT file: the number of cues, and how many of their text lines are over 30 characters.
    A block counts as a cue only when it has an index, a time line (the second line, with '-->') and at least one text line;
    blocks are separated by a blank line, which may hold spaces (an editor that left them used to glue two cues into one)."""
    with open(path, encoding='utf-8') as f: blocks = re.split(r'\n\s*\n', f.read().strip())
    long_ = 0; n = 0
    for b in blocks:
        lines = b.split('\n')
        if len(lines) >= 3 and '-->' in lines[1]:
            n += 1; long_ += sum(len(l) > 30 for l in lines[2:])
    return n, long_


def main() -> None:
    """Run every check on the video (and on the optional --tlog, --srt, --cover and --sheets inputs), write the PASS / FIX
    table to --out and print its top rows. Exits 0 when every check passes and 1 otherwise; a missing input file, an --out
    folder that does not exist, a --sheets that is a file or an unreadable video stops with one line before any check runs; a failed
    safe-zone run stops with one line and no report."""
    ap = argparse.ArgumentParser(); ap.add_argument('video', help='the finished reel (MP4)')
    ap.add_argument('--tlog', nargs='*', default=[], help='the .tlog.json file(s) the render wrote, one per rendered part: checks that every headline is fully typed 0.25 s before its scene changes')
    ap.add_argument('--hook', help="name of the reel's opening hook (engine/hooks.py): checked against the newest rows of hook_log.md (see --new-reel)")
    ap.add_argument('--new-reel', action='store_true', help="this reel is not logged yet: compare --hook with all 5 newest rows of hook_log.md "
                                                           "(without it the newest row is taken to be this reel's own, leaving the 4 before it)")
    ap.add_argument('--srt', help='captions.srt to check: present, one line of at most 30 characters (the cue times are not checked)')
    ap.add_argument('--cover', help='cover PNG (1080x1920) to check against the 3:4 grid crop')
    ap.add_argument('--sheets', help='folder to write the 12 fps safe-zone contact sheets into (runs tools/safe_zone_check.py)')
    ap.add_argument('--out', default='qc_report.md', help='report file to write (default qc_report.md)')
    a = ap.parse_args(); R = []
    # the hook check is `if a.hook:` below, so --new-reel without --hook was dropped without a word and the report had no hook row at all
    if a.new_reel and not a.hook: ap.error('--new-reel needs --hook: it says how to count the newest hook_log.md row, and there is no hook to check without one')
    # a mistyped path used to end in a traceback after the loudness pass, with no qc_report.md written
    missing = [f'--{k} {p}' for k, ps in (('tlog', a.tlog), ('srt', [a.srt]), ('cover', [a.cover])) for p in ps if p and not os.path.isfile(p)]
    if missing: ap.error('file not found: ' + ', '.join(missing))
    if a.cover:   # a file that exists but is not an image (the wrong file given) used to end in a traceback after the loudness pass
        from PIL import Image
        try: Image.open(a.cover).close()
        except OSError as e: ap.error(f'--cover {a.cover} is not an image Pillow can read ({e})')
    # --out is written last, so a mistyped folder, or a folder given instead of a file name, used to end in a traceback after the whole loudness pass
    # safe_zone_check.py makes the sheet folder itself; a file there stopped it after the whole loudness pass, and check=True made that a traceback
    if a.sheets and os.path.exists(a.sheets) and not os.path.isdir(a.sheets): ap.error(f'--sheets {a.sheets} is a file: give a folder for the contact sheets')
    if os.path.isdir(a.out): ap.error(f'--out {a.out} is a folder: give the report file, e.g. --out {os.path.join(a.out, "qc_report.md")}')
    out_dir = os.path.dirname(os.path.abspath(a.out))
    if not os.path.isdir(out_dir): ap.error(f'--out {a.out}: the folder {out_dir} does not exist')
    for p in a.tlog:   # a file that exists but is not a tlog (another JSON file, a log that is cut off) used to end in a traceback after the loudness pass
        why = tlog_problem(p)
        if why: ap.error(f'--tlog {p}: {why}')
    if a.srt:   # same for an SRT that is not UTF-8 text (a UTF-16 file saved by an editor)
        try: srt_check(a.srt)
        except UnicodeDecodeError as e: ap.error(f'--srt {a.srt} is not UTF-8 text ({e})')
    def chk(name: str, ok: bool, detail: str) -> None:
        """Record one check: its name, whether it passed, and the detail shown beside it in the report."""
        R.append((name, ok, detail))
    info = probe(a.video); v = next((s for s in info['streams'] if s['codec_type'] == 'video'), None)
    if v is None: sys.exit(f'{a.video} has no video stream')
    au = next((s for s in info['streams'] if s['codec_type'] == 'audio'), None)
    fmt = info.get('format', {})
    if 'duration' not in fmt or 'size' not in fmt: sys.exit(f'{a.video} has no duration: it is not a video file (an image, say), so there is nothing to audit')   # was a KeyError: 'duration'
    dur = float(fmt['duration']); size = int(fmt['size']); nf = int(v.get('nb_frames', 0) or 0)
    chk('Resolution 1080×1920', (v['width'], v['height']) == (1080, 1920), f"{v['width']}×{v['height']}")
    chk('60 fps (constant)', v['r_frame_rate'] == '60/1' and abs(nf - 60 * dur) <= 3, f"{v['r_frame_rate']}, {nf} frames for {dur:.2f} s")
    chk('H.264 video + AAC audio', v['codec_name'] == 'h264' and au is not None and au['codec_name'] == 'aac', f"{v['codec_name']} + {au['codec_name'] if au else 'no audio'}")
    chk('Length 15–90 s (180 s max for recommendations)', 15 <= dur <= 90, f'{dur:.1f} s')   # over 90 s is a FIX; the 180 s in the label is not tested on its own
    chk('File size < 4 GB (warn > 300 MB)', size < 300e6, f'{size / 1e6:.0f} MB')
    I, P = loudness(a.video)
    # None is ffmpeg printing no figure, as for a reel with no audio track: the detail said "None LUFS" / "None dBTP"
    chk('Loudness −14 LUFS ±1', I is not None and abs(I + 14) <= 1, f'{I} LUFS' if I is not None else 'no reading: ffmpeg printed no loudness (no audio track?)')
    chk('True peak ≤ −1 dBTP', P is not None and P <= -1.0, f'{P} dBTP' if P is not None else 'no reading: ffmpeg printed no true peak (no audio track?)')
    if a.tlog:
        rows = tlog_holds(a.tlog); bad = [r for r in rows if r[1] < 0.25]
        # a tlog with no entries (`{}`, or a render that was cut off before the first headline) used to PASS here as "0 headlines; all OK" with nothing checked
        chk('Every headline typed ≥ 0.25 s before its cut', bool(rows) and not bad,
            f"{len(rows)} headlines; " + (', '.join(f'{t} {h}s' for t, h in bad) or ('all OK' if rows else 'the --tlog file(s) hold no headline, so nothing was checked (the wrong file, or a render that wrote none?)')))
    if a.hook:
        rec = recent_hooks(); dup = a.hook in (rec if a.new_reel else rec[1:])
        chk(f'Hook `{a.hook}` unique in the last 5 reels', not dup, f"log: {', '.join(rec) or 'empty'}")
    if a.srt:
        n, long_ = srt_check(a.srt); chk('Captions: present, one line ≤ 30 chars', n > 0 and long_ == 0, f'{n} cues, {long_} long lines')
    if a.cover:
        im = Image.open(a.cover); chk('Cover 1080×1920 (headline + face inside the 3:4 crop y 240–1680)', im.size == (1080, 1920), f'{im.size} — check the crop by eye')
    if a.sheets:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'safe_zone_check.py'), a.video, '--fps', '12', '--out', a.sheets])
        if r.returncode: sys.exit(f'safe_zone_check.py failed (exit {r.returncode}; its message is above), so no QC report was written')
        chk('Safe-zone sheets written (review every frame)', True, f'{a.sheets}/safe_zone_sheet_*.png')
    ok = all(r[1] for r in R)
    L = [f'# QC report: {os.path.basename(a.video)}\n', f"**Result: {'PASS' if ok else 'FIX NEEDED'}** ({sum(r[1] for r in R)}/{len(R)} checks)\n",
         '| Check | Result | Detail |', '|---|---|---|'] + [f"| {n} | {'PASS' if o else 'FIX'} | {d} |" for n, o, d in R]
    L += ['\nManual checks still required: nothing over the face · facts match facts.md · jump cuts hidden · captions synced to lips ·'
          ' Instagram labels (AI info / Paid Partnership) set correctly · Instagram auto-captions OFF when captions are burned in.']
    with open(a.out, 'w', encoding='utf-8') as f: f.write('\n'.join(L) + '\n')
    print('\n'.join(L[:2 + len(R) + 2]))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
