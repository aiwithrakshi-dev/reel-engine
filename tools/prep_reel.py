#!/usr/bin/env python3
"""Prep one raw talking-head video for a job-driven template render (batch-friendly).

  python3 tools/prep_reel.py raw.mp4 asr.json out_dir [--gap 0.32] [--pad 0.10]

Writes out_dir/: aroll_tight.mp4 (source fps, pauses tightened), vo.wav (48 kHz, cleaned VO), words.json
(reel-time [[w, s, e]]), prep.json (islands, cuts, face measurement in source px, suggested dy, duration).
asr.json = faster-whisper output {segments: [{words: [{w, s, e}]}]} on the RAW file.
A pause is kept whole while the silence left after padding each word by --pad is at most --gap (a pause up to 0.54 s with the
defaults); a longer one is cut down to 2 x --pad + 0.02 s (0.22 s). Every resulting jump cut is listed in prep.json['cuts'] so the
render can hide it (punch-in alternation / transition). Face: OpenCV Haar on 9 frames, head box = face box widened
to the cap and chin (verify on the contact sheet before rendering); when no face is found a stored default box is used and a warning is printed.
"""
from __future__ import annotations
import sys, os, json, math, subprocess, argparse, shutil
import numpy as np, cv2

ap = argparse.ArgumentParser(); ap.add_argument('raw', help='the raw talking-head video'); ap.add_argument('asr', help='faster-whisper output on the raw file: {"segments": [{"words": [{"w", "s", "e"}]}]}')
ap.add_argument('out', help='folder for aroll_tight.mp4, vo.wav, words.json and prep.json (made if missing)')
ap.add_argument('--gap', type=float, default=0.32, help='words stay in one speech island while the silence between their padded edges is at most this many seconds; a longer pause is cut (default 0.32)')
ap.add_argument('--pad', type=float, default=0.10, help='seconds of silence kept before and after each word (default 0.10)')
a = ap.parse_args()
# --pad -0.1 used to shrink every word, write a tightened clip of negative length and exit 0
for flag, value in (('--pad', a.pad), ('--gap', a.gap)):
    if not value >= 0: ap.error(f'{flag} must be 0 or more seconds (got {value:g})')
for tool in ('ffprobe', 'ffmpeg'):   # first, so a machine without them stops here: it used to be a FileNotFoundError traceback, at the probe below or the ffmpeg pass
    if not shutil.which(tool): sys.exit(f'{tool} is not installed or not on PATH: run tools/doctor.py to see what is missing')
# face model for the measurement at the end: find it now, before the ffmpeg pass, so a missing one costs nothing
CASCADE = 'haarcascade_frontalface_default.xml'   # models/ first, else the copy in OpenCV's own data folder
if not hasattr(cv2, 'CascadeClassifier'):
    sys.exit(f'OpenCV {cv2.__version__} has no cv2.CascadeClassifier (the opencv-python-headless 5.x wheels leave it out).\n'
             f'  pip install "opencv-python-headless<5"   (or opencv-contrib-python-headless)')
cascade = next((p for p in [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'models', CASCADE)] +
                ([os.path.join(cv2.data.haarcascades, CASCADE)] if hasattr(getattr(cv2, 'data', None), 'haarcascades') else [])
                if os.path.exists(p)), None)
if not cascade:
    sys.exit(f"face model {CASCADE} is not in models/ or in OpenCV's data folder. From the repo root:\n"
             f'  mkdir -p models && curl -fsSL https://raw.githubusercontent.com/opencv/opencv/4.x/data/haarcascades/{CASCADE} -o models/{CASCADE}')

# ---- inputs, checked before out_dir is created: a bad raw.mp4 or asr.json used to end in a traceback
r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,r_frame_rate,width,height:format=duration',
                    '-of', 'json', a.raw], capture_output=True, text=True)
if r.returncode: sys.exit(f'cannot read {a.raw}: {r.stderr.strip() or f"ffprobe exit {r.returncode}"}')
probe = json.loads(r.stdout); kinds = [s.get('codec_type') for s in probe.get('streams', [])]
if 'video' not in kinds or 'audio' not in kinds: sys.exit(f"{a.raw} has no {'video' if 'video' not in kinds else 'audio'} stream")
num, den = map(int, next(s for s in probe['streams'] if s['codec_type'] == 'video')['r_frame_rate'].split('/')); fps = num / den
dur = float(probe['format']['duration'])


def load_words(path: str) -> list[tuple[str, float, float]]:
    """[(w, s, e)] from asr.json, or exit with what is wrong with the file."""
    try:
        with open(path, encoding='utf-8') as f: data = json.load(f)
    except OSError as e: sys.exit(f'cannot read {path}: {e.strerror}')
    except ValueError as e: sys.exit(f'{path} is not valid JSON: {e}')
    segs = data.get('segments') if isinstance(data, dict) else None
    if not isinstance(segs, list): sys.exit(f'{path} has no "segments" list; expected {{"segments": [{{"words": [{{"w", "s", "e"}}]}}]}}')
    out = []
    for i, s in enumerate(segs):
        for w in (s.get('words') or []) if isinstance(s, dict) else []:
            if not (isinstance(w, dict) and {'w', 's', 'e'} <= set(w)):
                got = ', '.join(sorted(w)) if isinstance(w, dict) else type(w).__name__
                sys.exit(f'{path}: segment {i} has a word with keys {got}; every word needs w (text), s and e (start, end in seconds)')
            if not isinstance(w['w'], str): sys.exit(f'{path}: segment {i} has a word that is not text ({w["w"]!r}); w is the spoken word, s and e its start and end in seconds')   # was an AttributeError on .strip()
            if w['w'].strip():
                try:
                    s_, e_ = float(w['s']), float(w['e'])
                    if not (math.isfinite(s_) and math.isfinite(e_)): raise ValueError   # NaN and infinity passed every comparison below and went into words.json as they were
                    out.append((w['w'].strip(), s_, e_))
                except (TypeError, ValueError): sys.exit(f'{path}: segment {i}, word {w["w"].strip()!r}: s and e must be numbers of seconds (got s={w["s"]!r}, e={w["e"]!r})')   # was a ValueError / TypeError from float()
    if not out: sys.exit(f'{path} has no words: transcribe the raw file with word timestamps (faster-whisper word_timestamps=True)')
    return out


# ---- speech islands from word timings (more reliable than an energy gate for his room tone)
words = load_words(a.asr)
for w, s, e in words:   # an asr.json from another or a longer file gave islands that end before they start, a negative duration and exit 0
    if s >= dur: sys.exit(f'{a.asr}: word {w!r} starts at {s:g} s, but {a.raw} is only {dur:.2f} s long: is asr.json from this file?')
    if e < s: sys.exit(f'{a.asr}: word {w!r} ends at {e:g} s, before it starts at {s:g} s: the word times must be in seconds, start before end')
try: os.makedirs(a.out, exist_ok=True)   # a file where the folder should be (or in its path) used to end in a FileExistsError / NotADirectoryError traceback
except OSError as e: ap.error(f"out {a.out!r} is not a folder I can write into ({e.strerror}): give a folder name")
isl: list[list[float]] = []
for w, s, e in words:
    s0, e0 = max(0.0, s - a.pad), min(dur, e + a.pad + 0.02)
    if isl and s0 - isl[-1][1] <= a.gap: isl[-1][1] = max(isl[-1][1], e0)
    else: isl.append([s0, e0])
# snap to whole source frames (in-points down, out-points up)
isl = [[int(x * fps) / fps, min(dur, (int(y * fps) + 1) / fps)] for x, y in isl]
# merge overlaps after snapping
m: list[list[float]] = []
for x, y in isl:
    if m and x <= m[-1][1] + 1e-6: m[-1][1] = max(m[-1][1], y)
    else: m.append([x, y])
isl = m
# keep a short natural lead-in on the first island and a tail after the last
isl[0][0] = max(0.0, isl[0][0] - 0.06)
reel = []; t = 0.0
for x, y in isl: reel.append((x, y, t)); t += y - x
D = t

def src_to_reel(s: float) -> float | None:
    """Source time `s` (seconds in the raw file) as reel time on the tightened clock, or None when `s` falls in a cut pause.
    The islands are `reel`'s (start, end, reel start) triples; 1 microsecond of slack keeps the island edges."""
    for x, y, r in reel:
        if x - 1e-6 <= s <= y + 1e-6: return r + (s - x)
    return None

W2 = []
for w, s, e in words:
    rs, re_ = src_to_reel(s), src_to_reel(e)
    if rs is None:   # word starts inside a trimmed edge: clamp to the island it belongs to
        nxt = [r for x, y, r in reel if x >= s]; rs = nxt[0] if nxt else D
    if re_ is None: re_ = rs + (e - s)
    W2.append([w, round(rs, 3), round(max(re_, rs + 0.05), 3)])
with open(os.path.join(a.out, 'words.json'), 'w', encoding='utf-8') as f: json.dump(W2, f, indent=0)

# ---- tight A-roll + VO in one ffmpeg pass
parts_v = ''.join(f"[0:v]trim=start={x:.4f}:end={y:.4f},setpts=PTS-STARTPTS[v{i}];" for i, (x, y) in enumerate(isl))
parts_a = ''.join(f"[0:a]atrim=start={x:.4f}:end={y:.4f},asetpts=PTS-STARTPTS,afade=t=in:d=0.012,afade=t=out:st={max(0, y - x - 0.012):.4f}:d=0.012[a{i}];" for i, (x, y) in enumerate(isl))
n = len(isl)
fc = parts_v + parts_a + ''.join(f'[v{i}]' for i in range(n)) + f'concat=n={n}:v=1:a=0[v];' + ''.join(f'[a{i}]' for i in range(n)) + \
     f'concat=n={n}:v=0:a=1,highpass=f=80,acompressor=threshold=0.1:ratio=3:attack=8:release=120,aresample=48000[a]'
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', a.raw, '-filter_complex', fc, '-map', '[v]', '-c:v', 'libx264', '-preset', 'veryfast',
                '-crf', '14', '-pix_fmt', 'yuv420p', '-r', f'{num}/{den}', os.path.join(a.out, 'aroll_tight.mp4'),
                '-map', '[a]', '-ac', '1', os.path.join(a.out, 'vo.wav')], check=True)

# ---- face measurement (source px)
cap = cv2.VideoCapture(a.raw); N = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
casc = cv2.CascadeClassifier(cascade)
boxes = []
for k in np.linspace(0.08, 0.92, 9):
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(N * k)); ok, fr = cap.read()
    if not ok: continue
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY); fs = casc.detectMultiScale(g, 1.1, 6, minSize=(180, 180))
    if len(fs): boxes.append(max(fs, key=lambda b: b[2] * b[3]))
if boxes:
    b = np.median(np.array(boxes), 0); fx, fy, fw, fh = [float(v) for v in b]
    cap_top = fy - 0.36 * fh; chin = fy + 1.0 * fh; x0 = fx - 0.10 * fw; x1 = fx + fw * 1.10   # calibrated on his cap/beard (24 Nov 2026)
else:
    cap_top, chin, x0, x1 = 465.0, 1030.0, 350.0, 730.0
    print(f'warning: no face found in the 9 frames sampled from {a.raw}: face_src is the stored default box (cap_top {cap_top:g}, chin {chin:g}, '
          f'x {x0:g}-{x1:g}), not a measurement. Check it on the contact sheet, or set face_src and dy in prep.json by hand', file=sys.stderr)
face_c = ((x0 + x1) / 2, (cap_top + chin) / 2)
dy = int(max(0, min(505 - cap_top, 1100 - chin)))          # cap >= 505 and chin <= 1100 after the shift
prep = dict(raw=a.raw, fps=fps, src_duration=dur, duration=round(D, 3), islands=[[round(x, 4), round(y, 4)] for x, y in isl],
            cuts=[round(r, 3) for x, y, r in reel[1:]], face_src=dict(cap_top=cap_top, chin=chin, x0=x0, x1=x1),
            face_src_c=face_c, dy=dy, n_face_frames=len(boxes))
with open(os.path.join(a.out, 'prep.json'), 'w', encoding='utf-8') as f: json.dump(prep, f, indent=1)
print(json.dumps({k: prep[k] for k in ('duration', 'dy', 'face_src', 'n_face_frames')}), 'cuts', len(prep['cuts']))
