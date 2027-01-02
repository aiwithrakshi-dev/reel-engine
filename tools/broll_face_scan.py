#!/usr/bin/env python3
"""Scan every B-roll window a plan uses for faces and black/flash frames or clips that end too early (Rakshith: "don't use any kind of faces" in B-roll).

  python3 tools/broll_face_scan.py <reel_dir> [<reel_dir> ...]

Checks each scene / clip window (image or video, after `crop`) every 0.25 s with the OpenCV frontal-face cascade
(models/haarcascade_frontalface_default.xml, else the copy in OpenCV's data folder). Haar gives false positives on server
racks and mics, so LOOK at the flagged frames, then move `in`, add `crop` or swap the clip for real faces. A scene
`image` may be a file or an asset-library reference ('photo:studio-desk/2'); one that can't be found or read is flagged
too, so a window that was never scanned can't pass as CLEAN. Exit 1 if anything is flagged.
"""
from __future__ import annotations
import sys, os, json, math, cv2, numpy as np
from collections.abc import Sequence
if len(sys.argv) == 2 and sys.argv[1] in ('-h', '--help'): print(__doc__); sys.exit(0)   # asking for help is not an error: the usage goes to stdout, exit 0
if len(sys.argv) < 2 or sys.argv[1].startswith('-'): sys.exit(__doc__)   # no reel folder given: nothing was scanned, so don't report CLEAN
HERE = os.path.dirname(os.path.abspath(__file__))
CASCADE = 'haarcascade_frontalface_default.xml'   # models/ first, else the copy in OpenCV's own data folder
if not hasattr(cv2, 'CascadeClassifier'):
    sys.exit(f'OpenCV {cv2.__version__} has no cv2.CascadeClassifier (the opencv-python-headless 5.x wheels leave it out).\n'
             f'  pip install "opencv-python-headless<5"   (or opencv-contrib-python-headless)')
cascade = next((p for p in [os.path.join(HERE, '..', 'models', CASCADE)] +
                ([os.path.join(cv2.data.haarcascades, CASCADE)] if hasattr(getattr(cv2, 'data', None), 'haarcascades') else [])
                if os.path.exists(p)), None)
if not cascade:   # an empty classifier stops every scan with "(-215:Assertion failed) !empty() in function 'detectMultiScale'"
    sys.exit(f"face model {CASCADE} is not in models/ or in OpenCV's data folder. From the repo root:\n"
             f'  mkdir -p models && curl -fsSL https://raw.githubusercontent.com/opencv/opencv/4.x/data/haarcascades/{CASCADE} -o models/{CASCADE}')
casc = cv2.CascadeClassifier(cascade)
sys.path.insert(0, os.path.join(HERE, '..', 'engine'))

def source(ref: str) -> str | None:
    """The file to scan for a scene's `image`: the path itself, or the library file a reference such as
    'photo:studio-desk/2' points to (engine/assets.py, resolved the way the renderer does). None if neither exists."""
    if os.path.exists(ref): return ref
    if ':' in ref:
        import assets   # a missing module (Pillow) should say so, not read as "not found"
        try: path = assets.pick(ref)
        except Exception: return None   # no such theme or index in the library
        return path if isinstance(path, str) and os.path.exists(path) else None
    return None

def faces(img: np.ndarray, crop: Sequence[float] | None) -> int:
    """How many frontal faces the cascade finds in img (a BGR frame), after cutting out `crop` = [x0, y0, x1, y1] as fractions of the
    width and height (None: the whole frame). The frame is scaled to 960 px wide first, so the 48 px minimum face means the same on every frame."""
    if crop:
        x0, y0, x1, y1 = crop; h, w = img.shape[:2]; img = img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
    g = cv2.cvtColor(cv2.resize(img, (960, max(1, int(960 * img.shape[0] / img.shape[1])))), cv2.COLOR_BGR2GRAY)
    return len(casc.detectMultiScale(g, 1.1, 6, minSize=(48, 48)))

def shape_problem(p: object) -> str | None:
    """Why a plan.json that is valid JSON still cannot be scanned: it is not an object, `scenes` is not a list of objects, a scene
    has no numeric t0 and t1, its `clips` is not a list of objects, or a scene or clip has an `image` that is not text, an `in` or `dur`
    that is not a number, or a `crop` that is not [x0, y0, x1, y1] fractions from 0 to 1 of a non-empty area. None when the plan can be walked
    (such a plan used to end in a traceback)."""
    if not isinstance(p, dict): return 'is not a JSON object'
    scenes = p.get('scenes', [])
    if not isinstance(scenes, list) or not all(isinstance(s, dict) for s in scenes): return '"scenes" is not a list of scene objects'
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)   # NaN and infinity (json.load takes both) ended in np.arange / int() below

    def field_problem(d: dict) -> str | None:
        """What is wrong with the keys the scan reads from one scene or clip (image, in, dur, crop), or None."""
        if d.get('image') is not None and not isinstance(d['image'], str): return '"image" must be text: a file or a library reference such as \'photo:studio-desk/2\''
        for k in ('in', 'dur'):
            if k in d and not num(d[k]): return f'"{k}" must be a number of seconds'
        c = d.get('crop')
        if c and not (isinstance(c, list) and len(c) == 4 and all(num(v) for v in c) and 0 <= c[0] < c[2] <= 1 and 0 <= c[1] < c[3] <= 1):
            return '"crop" must be [x0, y0, x1, y1] as fractions of the frame, from 0 to 1, with x0 < x1 and y0 < y1'   # a negative x0 would wrap round and scan only the far edge
        return None

    for i, s in enumerate(scenes):
        if not all(num(s.get(k)) for k in ('t0', 't1')): return f'scene {i} has no numeric t0 and t1'
        clips = s.get('clips') or []
        if not isinstance(clips, list) or not all(isinstance(c, dict) for c in clips): return f'scene {i}: "clips" is not a list of clip objects'
        for where, d in [(f'scene {i}', s)] + [(f'scene {i}, clip {j}', c) for j, c in enumerate(clips)]:
            why = field_problem(d)
            if why: return f'{where}: {why}'
    return None

flag = 0
for rd in sys.argv[1:]:
    try:
        with open(os.path.join(rd, 'plan.json'), encoding='utf-8') as pf: p = json.load(pf)   # UTF-8: scene titles can be Kannada
    except (OSError, ValueError) as e:   # like a window that was never scanned, a reel whose plan can't be read must not pass as CLEAN
        flag += 1; print(f'{rd}  -> not scanned: plan.json is missing or not valid JSON ({e})'); continue
    why = shape_problem(p)
    if why: flag += 1; print(f'{rd}  -> not scanned: plan.json {why}'); continue
    for s in p.get('scenes', []):
        shots, acc, clips = [], s['t0'], s.get('clips') or []
        for k, c in enumerate(clips or [s]):
            # the renderer (template_t1._t1_shot) plays a clip as the scene updated with the clip's keys, and the last clip runs to the scene's t1
            du = s['t1'] - acc if clips and k == len(clips) - 1 else c.get('dur', s['t1'] - acc)
            shots.append(({**s, **c} if clips else c, du)); acc += du
        for c, du in shots:
            ref, hits = c.get('image'), []
            if not ref: continue                          # a scene without B-roll (title card): nothing to scan
            img = source(ref)
            if img is None:                               # don't let a window that was never scanned pass as CLEAN
                flag += 1; print(f'{os.path.basename(rd)}  {ref}  -> not scanned: not found (as a file or in the asset library)'); continue
            if img.lower().endswith(('.mp4', '.mov', '.webm')):   # lower(): phone and camera clips are often IMG_0012.MOV
                cap = cv2.VideoCapture(img); fps = cap.get(5) or 30
                for t in np.arange(0, du, 0.25):
                    cap.set(1, int((c.get('in', 0) + t) * fps)); ok, f = cap.read()
                    if ok and faces(f, c.get('crop')): hits.append(round(float(c.get('in', 0) + t), 2))   # float(): t is a NumPy float, which NumPy 2 prints as np.float64(2.5)
                n0 = int(c.get('in', 0) * fps); cap.set(1, n0); dark = []
                cap2 = cv2.VideoCapture(img); nn = int(cap2.get(7)); med = []
                for q in np.linspace(0, max(0, nn - 1), 12).astype(int):
                    cap2.set(1, int(q)); ok2, g2 = cap2.read()
                    if ok2: med.append(cv2.resize(g2, (64, 36)).mean())
                lowkey = np.median(med) < 25 if med else False   # a dark-by-design clip (product on black) is fine
                for k_ in range(int(du * fps)):   # also catch black / flash frames inside the window (stock montages)
                    ok, f = cap.read()
                    if not ok: dark.append('END'); break
                    if not lowkey and cv2.resize(f, (64, 36)).mean() < 12: dark.append(round(c.get('in', 0) + k_ / fps, 2))
                cap.release(); cap2.release()
                if dark: flag += 1; print(f'{os.path.basename(rd)}  {img}  in {c.get("in", 0)}  -> black/ended frames at {dark[:6]}')
            else:
                f = cv2.imread(img)
                if f is None: flag += 1; print(f'{os.path.basename(rd)}  {img}  -> not scanned: OpenCV cannot read this image'); continue
                if faces(f, c.get('crop')): hits.append('image')
            if hits: flag += 1; print(f'{os.path.basename(rd)}  {img}  in {c.get("in", 0)}  -> faces at {hits[:8]}')
print('FACE SCAN', 'CLEAN' if not flag else f'{flag} window(s) to look at')
sys.exit(1 if flag else 0)
