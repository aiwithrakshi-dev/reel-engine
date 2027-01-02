#!/usr/bin/env python3
"""Build a template job.json from tools/prep_reel.py output + a short plan (batch-friendly).

  python3 tools/make_job.py <reel_dir> plan.json            -> <reel_dir>/job.json

plan.json: {template, hook (a name from engine/hooks.py), music, title, word_fix: {"index": "text"}, glossary,
            headlines: [{label, big, label_t, big_t}], scenes: [{t0, t1, image, title, credit?, in?}], sfx: {...},
            punch_scale (default 1.06), music_db (default -29), caption_px (default 50)}
music_db is a fixed fallback: the render sets the music bed from the voice's loudness and uses music_db only when it cannot measure
the voice or the bed (engine/template_render.py build_audio). To move the bed, add music_under (LU under the voice, default -15.5)
to job.json by hand: this script does not copy it from plan.json.
Computes: face zone in reel px (incl. the punch-in growth), dy, punch cut list, headline 'until' + type-on speed
(so every word is typed >= 0.25 s before the next beat), reel duration (VO end + 0.82 s hard ending), end hit.
job.json holds aroll and vo as full paths, so <reel_dir> may be given relative (the audit tools read the job from inside the folder).
"""
from __future__ import annotations
import sys, os, json, math
from typing import Any
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'engine'))
from templates import TEMPLATES   # plain data, no third-party imports
if len(sys.argv) == 2 and sys.argv[1] in ('-h', '--help'): print(__doc__); sys.exit(0)   # asking for help is not an error: the usage goes to stdout, exit 0
if len(sys.argv) < 3 or sys.argv[1].startswith('-'): sys.exit(__doc__)   # needs <reel_dir> and plan.json: show the usage above

rd, planp = sys.argv[1], sys.argv[2]


def load(path: str) -> Any:
    """The JSON file at path, read as UTF-8 whatever the platform default is, or a one-line exit saying which file is not valid JSON
    (it used to be a JSONDecodeError traceback)."""
    try:
        with open(path, encoding='utf-8') as f: return json.load(f)   # plan.json holds Kannada (word_fix, glossary, titles)
    except ValueError as e: sys.exit(f'{path} is not valid JSON: {e}')


missing = [p for p in (os.path.join(rd, 'prep.json'), os.path.join(rd, 'words.json')) if not os.path.isfile(p)]
if missing: sys.exit(f"{' and '.join(missing)} not found: run tools/prep_reel.py raw.mp4 asr.json {rd} first")
if not os.path.isfile(planp): sys.exit(f'{planp} not found')
prep = load(os.path.join(rd, 'prep.json')); plan = load(planp)
words = load(os.path.join(rd, 'words.json'))
isnum = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)   # json.load takes NaN, Infinity and 1e999: a NaN fps or time went into job.json as it was
# prep.json and words.json are read by key and index below: a file that is not tools/prep_reel.py's output (an older run, another JSON file)
# used to end in a KeyError, TypeError or IndexError with no hint of which file or key
if not isinstance(prep, dict): prep_bad = ['it is not a JSON object']
else:
    prep_bad = [f'missing {k}' for k in ('fps', 'cuts', 'dy', 'face_src', 'face_src_c') if k not in prep]
    if isinstance(prep.get('face_src'), dict): prep_bad += [f'missing face_src.{k}' for k in ('cap_top', 'chin', 'x0', 'x1') if k not in prep['face_src']]
    elif 'face_src' in prep: prep_bad.append('face_src is not an object with cap_top, chin, x0 and x1')
    # the numbers are compared and added below: a text or null one (a hand edit, another tool's file) was a TypeError with no file or key named
    prep_bad += [f'{k} is not a number' for k in ('fps', 'dy') if k in prep and not isnum(prep[k])]
    if isinstance(prep.get('face_src'), dict): prep_bad += [f'face_src.{k} is not a number' for k in ('cap_top', 'chin', 'x0', 'x1') if k in prep['face_src'] and not isnum(prep['face_src'][k])]
    if 'cuts' in prep and not (isinstance(prep['cuts'], list) and all(isnum(c) for c in prep['cuts'])): prep_bad.append('cuts is not a list of seconds')
    if 'face_src_c' in prep and not (isinstance(prep['face_src_c'], list) and len(prep['face_src_c']) == 2 and all(isnum(c) for c in prep['face_src_c'])): prep_bad.append('face_src_c is not [x, y]')
if prep_bad: sys.exit(f"{os.path.join(rd, 'prep.json')}:\n  " + '\n  '.join(prep_bad) + f'\n(tools/prep_reel.py writes it: run it again on the raw video to rebuild {rd})')
if not (isinstance(words, list) and all(isinstance(w, list) and len(w) >= 3 and isinstance(w[0], str) and isnum(w[1]) and isnum(w[2]) for w in words)):
    sys.exit(f"{os.path.join(rd, 'words.json')} must be a list of [word, start, end] entries (text, then two times in seconds), as tools/prep_reel.py writes it: run it again on the raw video")
# plan.json that is valid JSON of another shape (a list, a string, null, "headlines" as text, a word_fix list) used to end in an
# AttributeError or TypeError from the lines below, with no hint of which file or key
if not isinstance(plan, dict): sys.exit(f'{planp} must hold one JSON object ({{"hook": ..., "music": ..., "headlines": [...]}}): run tools/make_job.py with no arguments for the format')
objects = lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v)
shape = [f'{k} must be a list of objects' for k in ('headlines', 'scenes') if k in plan and not objects(plan[k])]
if 'word_fix' in plan and not isinstance(plan['word_fix'], dict): shape.append('word_fix must be an object: {"<word index>": "text"}')
if shape: sys.exit(f'{planp}:\n  ' + '\n  '.join(shape) + '\n(plan.json format: run tools/make_job.py with no arguments)')
# name every missing or wrong plan.json entry at once (each one used to be a KeyError / IndexError in the maths below)
bad = [k for k in ('hook', 'music', 'headlines') if k not in plan]
bad += [f'headlines[{i}].{k}' for i, h in enumerate(plan.get('headlines', [])) for k in ('label', 'big', 'label_t', 'big_t') if k not in h]
bad += [f'scenes[{i}].{k}' for i, s in enumerate(plan.get('scenes', [])) for k in ('t0', 't1') if k not in s]
bad = [f'missing {k}' for k in bad] + [f'word_fix "{k}" is not a word index (words.json has {len(words)} words: 0-{len(words) - 1})'
                                       for k in plan.get('word_fix', {}) if not (str(k).isascii() and str(k).isdigit()) or int(k) >= len(words)]   # str.isdigit() is also true of "²" and "٣", which int() refuses
# the times, the punch-in scale and the text of a headline are added, sorted and measured below: a string or null was a TypeError there
nums = [(k, plan[k]) for k in ('punch_scale', 'music_db', 'caption_px') if k in plan]
nums += [(f'headlines[{i}].{k}', h[k]) for i, h in enumerate(plan.get('headlines', [])) for k in ('label_t', 'big_t') if k in h]
nums += [(f'scenes[{i}].{k}', s[k]) for i, s in enumerate(plan.get('scenes', [])) for k in ('t0', 't1') if k in s]
bad += [f'{k} is not a number' for k, v in nums if not isnum(v)]
# the renderer shows a scene only while t0 <= t < t1 (Reel.scene_at), so a t1 that is not after t0 is a scene that is never drawn, and nothing said so
bad += [f"scenes[{i}].t1 ({s['t1']:g}) must be after t0 ({s['t0']:g}): a scene is shown only while t0 <= t < t1"
        for i, s in enumerate(plan.get('scenes', [])) if isnum(s.get('t0')) and isnum(s.get('t1')) and s['t1'] <= s['t0']]
# a scale under 1 shrinks the face zone the face guard protects (0.5 made it smaller than the face, -3 put the chin above the cap) and a size of 0 or less draws no captions
if isnum(plan.get('punch_scale')) and plan['punch_scale'] < 1: bad.append(f"punch_scale is {plan['punch_scale']:g}: 1 means no punch-in, a value under 1 would shrink the face zone")
if isnum(plan.get('caption_px')) and plan['caption_px'] <= 0: bad.append(f"caption_px is {plan['caption_px']:g}: the caption size in pixels must be more than 0")
bad += [f'headlines[{i}].{k} is not text' for i, h in enumerate(plan.get('headlines', [])) for k in ('label', 'big') if k in h and not isinstance(h[k], str)]
bad += [f'word_fix "{k}" is not text' for k, v in plan.get('word_fix', {}).items() if not isinstance(v, str)]
# hook, music and title are copied into job.json as they are: a number or list was a KeyError / TypeError at render time, in the audit or in the delivery log, far from this file
# (a null title is fine: log_delivery falls back to the folder name)
bad += [f'{k} is not text' for k in ('hook', 'music') if k in plan and not isinstance(plan[k], str)]
if plan.get('title') is not None and not isinstance(plan['title'], str): bad.append('title is not text')
# the glossary may be null, an object of spellings or the path of a JSON file that holds one (fix_words takes all three); sfx maps a sound name to a file
if plan.get('glossary') is not None and not (isinstance(plan['glossary'], str) or (isinstance(plan['glossary'], dict) and all(isinstance(v, str) for v in plan['glossary'].values()))):
    bad.append('glossary must be an object of spellings, {"Juni": "Junie"}, or the path of a JSON file that holds one')
if 'sfx' in plan and not (isinstance(plan['sfx'], dict) and all(isinstance(v, str) for v in plan['sfx'].values())):
    bad.append('sfx must be an object that maps a sound name to a file path, {"impact": "/path/impact.mp3"}')
# the renderer does int(job['template']): a number that is no template, or "/temp-3", was written into job.json and failed at render time
try: known = int(plan.get('template', 1)) in TEMPLATES
except (TypeError, ValueError): known = False
if not known: bad.append(f"template must be a number from {min(TEMPLATES)} to {max(TEMPLATES)} (got {plan['template']!r})")
# the renderer looks the hook up in engine/hooks.py HOOKS: a misspelt name (`zoom_puch`) was written into job.json and ended in a KeyError at render time.
# hooks.py imports NumPy and OpenCV, which the checks above do not need, so it is imported only here and the check is skipped when they are missing
if isinstance(plan.get('hook'), str):
    try: from hooks import HOOKS
    except ImportError: HOOKS = None
    if HOOKS is not None and plan['hook'] not in HOOKS: bad.append(f"hook {plan['hook']!r} is not one of the hooks in engine/hooks.py ({', '.join(sorted(HOOKS))})")
if bad: sys.exit(f'{planp}:\n  ' + '\n  '.join(bad) + '\n(plan.json format: run tools/make_job.py with no arguments)')
for k, v in plan.get('word_fix', {}).items(): words[int(k)][0] = v
words = [w for w in words if w[0].strip()]
if not words: sys.exit(f"{os.path.join(rd, 'words.json')} has no words, so there is no voice-over end to build the reel around")
vo_end = max(w[2] for w in words)
dur = round(vo_end + 0.82, 3)
f = prep['face_src']; scale = plan.get('punch_scale', 1.06)
# move him as low as the chin rule allows (chin <= 1100): a taller HEAD band = bigger keywords, cap stays >= 505
dy = int(max(prep['dy'], min(1100 - f['chin'], 220)))
cy = (f['cap_top'] + f['chin']) / 2; grow = math.ceil((scale - 1) * (cy - f['cap_top'])) + 2
growx = math.ceil((scale - 1) * (f['x1'] - f['x0']) / 2) + 2
cuts = [c for c in prep['cuts'] if 0.3 < c < vo_end]
heads = sorted(plan['headlines'], key=lambda h: h['label_t'])
bounds = sorted([h['label_t'] for h in heads] + [s['t0'] for s in plan.get('scenes', [])] + [dur])
for h in heads:
    nxt = min([b for b in bounds if b > h['label_t'] + 1e-3] + [dur]); h['until'] = round(nxt, 3)
    n = len(h['big'].replace(' ', ''))
    room = (nxt - 0.25 - h['big_t']) * 30          # 30-fps frames available to type it
    h['step'] = round(max(0.4, min(1.0, (room - 2) / max(1, n - 1))), 3)
    if h['big_t'] > nxt - 0.3: raise SystemExit(f"headline {h['big']}: big_t {h['big_t']} too close to the next beat {nxt}")
# aroll and vo are written as full paths: audio_audit.py, remix_audio.py and batch_audit.py read a relative job path from inside the reel folder, so
# `make_job.py reel1 plan.json` used to leave "reel1/vo.wav", which they looked for in reel1/reel1/
rda = os.path.abspath(rd)
job = dict(template=plan.get('template', 1), hook=plan['hook'], title=plan.get('title', ''),
           aroll=os.path.join(rda, 'aroll_tight.mp4'), src_fps=prep['fps'], duration=dur, dy=dy,
           face=dict(cap_top=f['cap_top'] + dy - grow, chin=f['chin'] + dy + grow, x0=f['x0'] - growx, x1=f['x1'] + growx),
           face_src_c=prep['face_src_c'], punch=cuts, punch_scale=scale,
           words=words, glossary=plan.get('glossary', {}), headlines=heads, scenes=plan.get('scenes', []),
           vo=os.path.join(rda, 'vo.wav'), music=plan['music'], music_db=plan.get('music_db', -29),
           sfx=plan.get('sfx', {}), end_hit=round(vo_end + 0.28, 3), caption_px=plan.get('caption_px', 50))
with open(os.path.join(rd, 'job.json'), 'w') as f: json.dump(job, f, indent=1)
print('job', rd, 'dur', dur, 'dy', dy, 'cap_top', job['face']['cap_top'], 'chin', job['face']['chin'], 'cuts', len(cuts),
      'heads', len(heads), 'scenes', len(job['scenes']))
