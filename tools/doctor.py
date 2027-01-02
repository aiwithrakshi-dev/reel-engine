#!/usr/bin/env python3
"""Checks that this machine can render every template: Python, ffmpeg (libx264, loudnorm, sidechaincompress) and ffprobe, the Python
modules, Pillow's RAQM shaping for Kannada, the text-layer guard lint, every font file, the templates and hooks, and
the optional extras (the onnxruntime module the matte needs, transcription, Drive API, asset library, DM documents). The matte's model
file (work/models/rvm_resnet50_fp32.onnx, which ./setup.sh downloads) is not looked for, so READY does not promise it is there.

  python3 tools/doctor.py     # "  OK" = fine, "  !!" = fix it, "  --" = optional; prints READY (exit 0) or NOT READY (exit 1)

Only the "!!" lines decide the exit code; ./setup.sh installs what they ask for."""
from __future__ import annotations
import os, sys, shutil, subprocess, importlib
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..')); sys.path.insert(0, os.path.join(ROOT, 'engine'))
ok = True
def line(good: bool, msg: str) -> None:
    """Print one check as '  OK  msg' or '  !!  msg' and fold it into the global `ok`; any failed check makes doctor exit with 1."""
    global ok; ok &= good; print(('  OK  ' if good else '  !!  ') + msg)
print('reel-engine doctor')
line(sys.version_info >= (3, 9), f'python {sys.version.split()[0]} (>= 3.9)')
ff = shutil.which('ffmpeg'); line(bool(ff), f'ffmpeg {ff}')
fp = shutil.which('ffprobe'); line(bool(fp), f'ffprobe {fp} (the QC and package tools read the reel with it)')   # a separate program from ffmpeg in some packages
if ff:
    enc = subprocess.run([ff, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout
    line('libx264' in enc, 'ffmpeg has libx264'); filt = subprocess.run([ff, '-hide_banner', '-filters'], capture_output=True, text=True).stdout
    line('loudnorm' in filt and 'sidechaincompress' in filt, 'ffmpeg has loudnorm + sidechaincompress')
for m in ['numpy', 'cv2', 'PIL', 'soundfile', 'pyloudnorm', 'scipy', 'regex']:
    try: importlib.import_module(m); line(True, f'python module {m}')
    except Exception as e: line(False, f'python module {m}: {e}')
for m, what in [('onnxruntime', 'the matte'), ('faster_whisper', 'transcription'), ('googleapiclient', 'the Drive upload')]:
    try: importlib.import_module(m); print(f'  OK  optional {m}')
    except Exception: print(f'  --  optional {m} missing ({what} needs it)')
# the checks below import Pillow and the engine (numpy, cv2): with a module missing they used to crash the doctor
# before the font list and the NOT READY line, so a fresh machine never got as far as the ./setup.sh hint
try:
    from PIL import features; line(bool(features.check('raqm')), 'Pillow RAQM (Kannada shaping)')
except ImportError as e: line(False, f'Pillow RAQM (Kannada shaping): {e}')
line(subprocess.run([sys.executable, os.path.join(ROOT, "tools", "lint_guard.py")], capture_output=True).returncode == 0, "guard lint: every text layer goes through the alignment check")
try:
    from paths import FONT_DIRS
    from template_render import FONT_FILES
except ImportError as e: line(False, f'fonts not checked: the engine needs {e.name or e} first')
else:
    for f in sorted(set(FONT_FILES.values()) | {'NotoSansKannada%5Bwdth,wght%5D.ttf'}):
        line(any(os.path.exists(os.path.join(d, f)) for d in FONT_DIRS), f'font {f}')
try:
    import templates, face_guard, hooks, captions, template_render, template_styles_b; line(len(templates.TEMPLATES) >= 16 and len(hooks.HOOKS) >= 11, f'{len(templates.TEMPLATES)} templates, {len(hooks.HOOKS)} hooks')
except Exception as e: line(False, f'engine import: {e}')
try:
    import assets, glob; av = assets.available(); how = 'asset library'
    if not av:   # `pull` unpacks the Drive ZIPs but writes no asset_index.csv (only `build` does), while assets.files() finds the files by their folders: count them the same way
        how = 'asset library (counted from its folders: there is no asset_index.csv)'
        for d in sorted(glob.glob(os.path.join(assets.LIB, '*s'))):
            kind = os.path.basename(d)[:-1]
            if kind.startswith('_') or not os.path.isdir(d): continue
            for t in sorted(glob.glob(os.path.join(d, '*'))):
                n = sum(os.path.isfile(f) for f in glob.glob(os.path.join(t, '*')))
                if n: av.setdefault(kind, {})[os.path.basename(t)] = n
    print(f'  OK  {how}: ' + ', '.join(f"{k} {sum(v.values())}" for k, v in av.items()) if av else '  --  asset library empty: python3 tools/magnific_library.py pull (Drive) — templates still render without it')
except Exception as e: print(f'  --  asset library: {e}')
# node -e looks for packages from the folder it runs in; dm_doc.js looks from tools/ upwards (setup.sh installs docx in the repo root), so ask from there
print('  OK  DM documents: node + docx + soffice + zip' if shutil.which('node') and shutil.which('soffice') and shutil.which('zip') and subprocess.run(['node','-e',"require('docx')"],capture_output=True,cwd=os.path.join(ROOT,'tools')).returncode==0
      else '  --  DM documents need Node + docx + LibreOffice + zip (./setup.sh)')
print('READY' if ok else 'NOT READY: fix the !! lines (./setup.sh installs fonts + modules)'); sys.exit(0 if ok else 1)
