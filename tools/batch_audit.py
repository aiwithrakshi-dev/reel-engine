#!/usr/bin/env python3
"""Audit one finished template reel (the audit-loop gate before delivery, SKILL.md §10).

  python3 tools/batch_audit.py <reel_dir>          (expects job.json + reel.mp4 in reel_dir)

1. captions.srt from the job's caption chunks -> tools/qc_audit.py (60 fps, codecs, -14 LUFS, <= -1 dBTP, hook unique,
   captions <= 30 chars) -> qc_report.md
2. dialogue check: Whisper on the FINAL mix vs the job words (word error rate; music must not mask the voice)
3. visual sheets at 3 fps with the safe box + face zone drawn (qc/sheet_XX.jpg) + a join sheet around every cut,
   scene edge and transition (qc/joins.jpg) — look at every sheet.
4. tools/audio_audit.py on the same folder: voice, music bed, SFX and the final mix measured separately
   (qc/audio_report.md; its FAIL / WARN rows, or why it stopped early, are repeated in the output)
Prints "QC PASS" only when 1, 2 and 4 pass, otherwise "QC FIX" (the exit status is 0 either way); the visual review
(step 3) is done by eye on the sheets.
"""
from __future__ import annotations
import sys, os, json, re, subprocess, shutil
if len(sys.argv) == 2 and sys.argv[1] in ('-h', '--help'): print(__doc__); sys.exit(0)   # asking for help is not an error: the usage goes to stdout, exit 0
if len(sys.argv) < 2 or sys.argv[1].startswith('-'): sys.exit(__doc__)   # no reel folder given: show the usage above
missing = [os.path.join(sys.argv[1], f) for f in ('job.json', 'reel.mp4') if not os.path.isfile(os.path.join(sys.argv[1], f))]
if missing: sys.exit(f"{' and '.join(missing)} not found: <reel_dir> is the folder with the rendered reel.mp4 and its job.json")
try:   # the job is read before the slow steps (qc_audit, Whisper): a missing key used to be a KeyError after minutes of work
    with open(os.path.join(sys.argv[1], 'job.json'), encoding='utf-8') as f: job = json.load(f)
except ValueError as e: sys.exit(f"{os.path.join(sys.argv[1], 'job.json')} is not valid JSON ({e}): nothing was audited")
if not isinstance(job, dict): sys.exit(f"{os.path.join(sys.argv[1], 'job.json')} must hold one JSON object: nothing was audited")
lack = [k for k in ('words', 'hook', 'face', 'scenes') if k not in job]
if isinstance(job.get('face'), dict): lack += [f'face.{k}' for k in ('x0', 'x1', 'cap_top', 'chin') if k not in job['face']]
if lack: sys.exit(f"{os.path.join(sys.argv[1], 'job.json')} has no {', '.join(lack)}: nothing was audited")
if not isinstance(job['hook'], str):   # null or a number reached subprocess.run as one of qc_audit's arguments: a TypeError traceback after the slow steps began
    sys.exit(f"{os.path.join(sys.argv[1], 'job.json')}: \"hook\" must be the name of the opening hook (text), not {job['hook']!r}: nothing was audited")
# the scenes' times are read only after qc_audit and Whisper: a scene without t0 / t1 used to be a KeyError after minutes of work
if not (isinstance(job['scenes'], list) and all(isinstance(s_, dict) and 't0' in s_ and 't1' in s_
                                                and all('dur' in c_ for c_ in s_.get('clips', [])[:-1]) for s_ in job['scenes'])):
    sys.exit(f"{os.path.join(sys.argv[1], 'job.json')}: every scene needs t0 and t1, and every clip but a scene's last a dur: nothing was audited")
for tool in ('ffprobe', 'ffmpeg'):   # qc_audit.py runs both and the dialogue check runs ffmpeg: a missing one used to be a FileNotFoundError traceback, after the slow qc_audit step
    if not shutil.which(tool): sys.exit(f'{tool} is not installed or not on PATH: run tools/doctor.py to see what is missing (nothing was audited)')
import numpy as np, cv2
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..', 'engine'))
from captions import chunk_words
from template_render import fix_words, read_json

rd = sys.argv[1]; reel = os.path.join(rd, 'reel.mp4')
# job['words'] and job['glossary'] are the data itself or the path of a JSON file holding it (the renderer and reel_package take both, and
# TEMPLATE.md shows a path); a relative path is relative to the reel folder, as in audio_audit.py and remix_audio.py. Read before the slow steps:
# a words path used to be taken letter by letter and stopped as "ValueError: not enough values to unpack"
def in_reel(v: dict | list | str | None) -> dict | list | str | None:
    """`v` with a relative file path made relative to the reel folder; data (a list, a dict) and None come back as they are."""
    return os.path.join(rd, v) if isinstance(v, str) else v
try: job_words = read_json(in_reel(job['words'])) if isinstance(job['words'], str) else job['words']
except (OSError, ValueError) as e: sys.exit(f"{os.path.join(rd, 'job.json')}: the words file {job['words']} cannot be read ({e}): nothing was audited")
if not (isinstance(job_words, list) and all(isinstance(w, (list, tuple)) and len(w) == 3 and isinstance(w[0], str)
                                           and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in w[1:]) for w in job_words)):
    sys.exit(f"{os.path.join(rd, 'job.json')}: \"words\" must be a list of [text, start, end] rows (or the path of a JSON file holding one): nothing was audited")
# the glossary gets the same treatment as the words: a missing file was a FileNotFoundError, a list a "'list' object has no attribute 'items'" and a
# non-text spelling a TypeError (once a word matched it), all as tracebacks from fix_words after the qc/ folder had been made
gl = job.get('glossary')
try: job_glossary = read_json(in_reel(gl)) if isinstance(gl, str) else gl
except (OSError, ValueError) as e: sys.exit(f"{os.path.join(rd, 'job.json')}: the glossary file {gl} cannot be read ({e}): nothing was audited")
if not (job_glossary is None or (isinstance(job_glossary, dict) and all(isinstance(v, str) for v in job_glossary.values()))):
    sys.exit(f"{os.path.join(rd, 'job.json')}: \"glossary\" must be one object of verified spellings, like {{\"Juni\": \"Junie\"}} (or the path of a JSON file holding one): nothing was audited")
try: import soundfile, faster_whisper   # the dialogue check imports both, after qc_audit.py has run: a missing one used to be a ModuleNotFoundError traceback there
except ImportError as e: sys.exit(f"batch_audit.py's dialogue check needs soundfile and faster-whisper ({e}): pip install soundfile faster-whisper (requirements.txt lists both), or run tools/doctor.py to see what is missing (nothing was audited)")
qc = os.path.join(rd, 'qc'); os.makedirs(qc, exist_ok=True)
words = fix_words([tuple(w) for w in job_words], job_glossary)
chunks = chunk_words(words, max_words=7, max_chars=30)
def ts(x: float) -> str:
    """`x` seconds as an SRT time HH:MM:SS,mmm. It rounds to whole milliseconds first: formatting the seconds as a float turned 59.9996 into
    "00:00:60,000"."""
    ms = int(round(x * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'
with open(os.path.join(rd, 'captions.srt'), 'w', encoding='utf-8') as f:   # UTF-8, as qc_audit.srt_check reads it
    for i, c in enumerate(chunks, 1): f.write(f"{i}\n{ts(c['start'])} --> {ts(c['end'])}\n{c['text']}\n\n")

def last_line(r: subprocess.CompletedProcess) -> str:
    """What a finished sub-tool said last, for a one-line reason: the last line of its stderr (the exit message or a traceback's error), else of
    its stdout, else 'exit N'."""
    return (r.stderr.strip() or r.stdout.strip() or f'exit {r.returncode}').splitlines()[-1]

rep_path = os.path.join(rd, 'qc_report.md')
if os.path.exists(rep_path): os.remove(rep_path)   # a report left by an earlier run must never stand in for this one
r = subprocess.run([sys.executable, os.path.join(HERE, 'qc_audit.py'), reel, '--hook', job['hook'], '--srt', os.path.join(rd, 'captions.srt'),
                    '--out', rep_path], capture_output=True, text=True)
if os.path.exists(rep_path):
    with open(rep_path, encoding='utf-8') as f: fails = [l for l in f.read().splitlines() if re.search(r'\bFIX\b|\bFAIL\b', l)]
else:   # qc_audit stopped before writing its report (unreadable reel, crash): that is a failure, not a pass
    fails = [f'qc_audit.py wrote no report (exit {r.returncode}): {last_line(r)}']

# ---- dialogue intelligibility on the final mix
wav = os.path.join(qc, 'final16k.wav')
dec = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', reel, '-ac', '1', '-ar', '16000', wav], capture_output=True, text=True)
if dec.returncode:   # an unreadable reel.mp4 used to end in a CalledProcessError traceback after the qc_audit step
    sys.exit(f"{reel}: ffmpeg cannot read its audio ({(dec.stderr.strip().splitlines() or [f'exit {dec.returncode}'])[-1]}): the dialogue check was not run. Render the reel again and re-run")
import soundfile as sf
from faster_whisper import WhisperModel
m = WhisperModel('medium', device='cpu', compute_type='int8', cpu_threads=2)
x, _ = sf.read(wav, dtype='float32'); segs, _ = m.transcribe(x, beam_size=3, language='en')
NUM = {w: str(i) for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split())}
def norm(txt: str) -> list[str]:
    """`txt` as a list of lower-case word tokens for the caption-vs-speech comparison. Captions write numbers as digits ("1x", "+",
    "5-second") and Whisper writes words, so signs are spelled out (+ as plus, % as percent, $5 as 5 dollars and $12.50 as 12.50 dollars, 3x as 3 x), the
    thousands separators go ("1,000" is 1000, "$1,000" is 1000 dollars) and the number words zero to twenty become digits."""
    t = txt.lower().replace('+', ' plus ').replace('%', ' percent ').replace('–', ' to ').replace('-', ' ').replace('→', ' ')
    t = re.sub(r'(?<=\d),(?=\d{3}\b)', '', t)   # thousands separators: "1,000" is one number, not "1" and "000" ("$1,000" came out as "1 dollars 000")
    t = re.sub(r'(\d)x\b', r'\1 x', t); t = re.sub(r'\$(\d+(?:\.\d+)?)', r'\1 dollars ', t)
    toks = re.findall(r"[a-z0-9.']+", t)
    toks = [k.strip('.') for k in toks]   # before the number words are looked up: Whisper's "in five." at the end of a sentence stayed the word "five" against the caption's "5"
    return [NUM.get(k, k) for k in toks if k]
hyp = norm(' '.join(s.text for s in segs))
ref = norm(' '.join(w[0] for w in words))
d = np.zeros((len(ref) + 1, len(hyp) + 1), int); d[:, 0] = range(len(ref) + 1); d[0, :] = range(len(hyp) + 1)
for i in range(1, len(ref) + 1):
    for j in range(1, len(hyp) + 1):
        d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]))
wer = d[-1, -1] / max(1, len(ref))
wer_ok = wer <= 0.08          # ASR noise on product names; the clean VO itself scores ~0.03-0.06
with open(os.path.join(qc, 'final_mix_transcript.txt'), 'w', encoding='utf-8') as f: f.write(' '.join(hyp))

# ---- sheets at 3 fps with safe box + face zone
fz = job['face']; FX0, FY0, FX1, FY1 = int(fz['x0']) - 24, int(fz['cap_top']) - 24, int(fz['x1']) + 24, int(fz['chin']) + 24
cap = cv2.VideoCapture(reel); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); fps = cap.get(cv2.CAP_PROP_FPS)
def tile(g: int) -> np.ndarray | None:
    """Frame `g` of the reel at 270x480 with the safe box (green), the face zone (red) and its time drawn on it; None when it cannot be read."""
    cap.set(cv2.CAP_PROP_POS_FRAMES, g); ok, im = cap.read()
    if not ok: return None
    cv2.rectangle(im, (65, 270), (960, 1250), (0, 255, 0), 3); cv2.rectangle(im, (FX0, FY0), (FX1, FY1), (0, 0, 255), 2)
    cv2.putText(im, f'{g / fps:5.2f}s', (20, 70), 0, 2.0, (0, 255, 255), 4); return cv2.resize(im, (270, 480))
gs = list(range(0, n, int(fps // 3))); k = 0
for i in range(0, len(gs), 24):
    ims = [t for t in (tile(g) for g in gs[i:i + 24]) if t is not None]
    while len(ims) % 8: ims.append(np.zeros_like(ims[0]))
    cv2.imwrite(os.path.join(qc, f'sheet_{k:02d}.jpg'), np.vstack([np.hstack(ims[j:j + 8]) for j in range(0, len(ims), 8)]), [cv2.IMWRITE_JPEG_QUALITY, 70]); k += 1
sub = []
for s_ in job['scenes']:
    acc = s_['t0']
    for c_ in s_.get('clips', [])[:-1]: acc += c_['dur']; sub.append(acc)
edges = sorted(set([s['t0'] for s in job['scenes']] + [s['t1'] for s in job['scenes']] + job.get('punch', []) + sub))
rows = []
for e in edges:
    ims = [tile(max(0, int(e * fps) + o)) for o in (-6, -3, -1, 0, 1, 3, 6, 9)]
    rows.append(np.hstack([i if i is not None else np.zeros((480, 270, 3), np.uint8) for i in ims]))
if rows: cv2.imwrite(os.path.join(qc, 'joins.jpg'), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 70])

ra = subprocess.run([sys.executable, os.path.join(HERE, 'audio_audit.py'), rd], capture_output=True, text=True)
audio_ok = ra.returncode == 0
ok = not fails and wer_ok and audio_ok
print('QC', 'PASS' if ok else 'FIX')
audio_ran = any(l.startswith('AUDIO ') for l in ra.stdout.splitlines())   # audio_audit.py prints AUDIO PASS / AUDIO FIX only when it got as far as the checks
if audio_ran or audio_ok: print('  audio audit:', 'PASS' if audio_ok else 'FIX', '(qc/audio_report.md)')
else: print(f'  audio audit: FIX (audio_audit.py stopped before its checks, exit {ra.returncode}: {last_line(ra)})')   # it used to print only FIX, pointing at a report that was not written
for l in ra.stdout.splitlines():
    if '| FAIL |' in l or '| WARN |' in l: print('   ', l)
for l in fails: print('  ', l)
print(f'  dialogue WER on final mix: {wer:.3f} ({"ok" if wer_ok else "FIX: music/SFX masking the voice"})')
print(f'  sheets: {k} + joins ({len(edges)} edges) in {qc}')
