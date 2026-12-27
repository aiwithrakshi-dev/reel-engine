#!/usr/bin/env python3
"""Preview every hook in engine/hooks.py on real frames of a reel (60 fps).

Usage: python3 tools/hook_preview.py reel_60fps.mp4 --start 0.25 --face 530,840 --seg 66 --out hooks_preview.mp4
  --start  second of the reel where the background frames start    --face  face centre X,Y on the 1080x1920 frame
  --seg    frames drawn per hook (66 = 1.1 s at 60 fps)             --out   MP4 to write (never the reel itself)
Writes a 60 fps MP4 (one segment of --seg frames per hook, name in the corner) and a PNG strip of each hook's frames.
"""
from __future__ import annotations
import argparse, os, subprocess, sys
import numpy as np, cv2
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'engine'))
from hooks import HOOKS, apply_hook
from PIL import Image, ImageDraw, ImageFont
W, H = 1080, 1920

def read_frames(path: str, start: float, n: int) -> np.ndarray:
    """Up to n frames of `path` from `start` seconds, resampled to 60 fps and scaled to 1080x1920, as an
    (n, 1920, 1080, 3) uint8 array. Exits with a message when ffmpeg is missing, cannot read the file, or gives no frames."""
    cmd = ['ffmpeg', '-v', 'error', '-ss', str(start), '-i', path, '-vf', f'fps=60,scale={W}:{H}', '-frames:v', str(n),
           '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    try: r = subprocess.run(cmd, capture_output=True)
    except FileNotFoundError: sys.exit('ffmpeg is not installed or not on PATH: run tools/doctor.py to see what is missing')
    if r.returncode: sys.exit(f'cannot read {path}: {r.stderr.decode(errors="replace").strip() or f"ffmpeg exit {r.returncode}"}')
    frames = np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W, 3)
    if not len(frames): sys.exit(f'no frames in {path} from {start} s on (is --start past the end?)')
    return frames

def label(img: np.ndarray, text: str) -> np.ndarray:
    """Draw `text` on a black rounded tag at the bottom left (x 60, y 1720-1800) of a 1080x1920 RGB frame and return
    the frame as an array; the input is not changed. It is a preview label only, so it ignores the safe box."""
    im = Image.fromarray(img); d = ImageDraw.Draw(im)
    try: f = ImageFont.truetype('DejaVuSans-Bold.ttf', 44)
    except OSError: f = ImageFont.load_default()
    d.rounded_rectangle((60, 1720, 60 + 26 * len(text) + 40, 1800), 18, fill=(0, 0, 0))
    d.text((80, 1735), text, font=f, fill=(255, 255, 255)); return np.asarray(im)

def xy(s: str) -> tuple[int, int]:
    """argparse type for --face: "X,Y" in pixels on the 1080x1920 frame, as an (x, y) tuple of ints. Anything else (such as "530x840", "530"
    or "530,840,1") is an argparse error up front, before ffmpeg starts writing --out, and so is a centre outside the frame ("5300,840"
    drew every hook around a point nobody could see and still wrote a preview)."""
    try: x, y = (int(v) for v in s.split(','))
    except ValueError: raise argparse.ArgumentTypeError(f'{s!r} is not a face centre in pixels, X,Y (e.g. 540,760)')
    if not (0 <= x < W and 0 <= y < H): raise argparse.ArgumentTypeError(f'{s!r} is outside the {W}x{H} frame: X is 0-{W - 1} and Y is 0-{H - 1} (e.g. 540,760)')
    return x, y


def frame_count(s: str) -> int:
    """argparse type for --seg: a whole number of frames per hook, at least 1 (a non-number is argparse's own error)."""
    n = int(s)
    if n < 1: raise argparse.ArgumentTypeError(f'{s} frames: each hook needs at least 1')
    return n


def start_second(s: str) -> float:
    """argparse type for --start: a time in seconds from the start of the reel, 0 or more. A negative time (or nan / inf) used to go
    to ffmpeg's -ss as it was typed: "--start -1" still wrote a preview, from a place nobody asked for. A non-number is argparse's own error."""
    t = float(s)
    if not 0 <= t < float('inf'): raise argparse.ArgumentTypeError(f'{s} s: --start is a time in seconds from the start of the reel, 0 or more')
    return t


def main() -> None:
    """Read --seg frames of the reel from --start, run each hook in engine/hooks.py over them with the face at --face,
    pipe the labelled frames to ffmpeg as --out, and save a PNG strip of ten frames per hook next to it."""
    ap = argparse.ArgumentParser(); ap.add_argument('video', help='the 60 fps reel whose frames every hook is drawn over')
    ap.add_argument('--start', type=start_second, default=0.25, help='second of the reel where the background frames start (default 0.25)')
    ap.add_argument('--face', type=xy, default='540,760', help='face centre X,Y on the 1080x1920 frame (default 540,760)')
    ap.add_argument('--seg', type=frame_count, default=66, help='frames per hook (default 66 = 1.1 s at 60 fps)')
    ap.add_argument('--out', default='hooks_preview.mp4', help='MP4 to write (default hooks_preview.mp4); the strip PNG goes next to it as <name>_strip.png')
    a = ap.parse_args(); face = a.face
    out_dir = os.path.dirname(a.out) or '.'     # checked before any frame is read: ffmpeg cannot make the folder and the pipe broke with a BrokenPipeError
    if not os.path.isdir(out_dir): ap.error(f'--out {a.out}: the folder {out_dir} does not exist (make it first)')
    # ffmpeg is started with -y: an --out that is the reel itself (the same file by any path or link) would replace it with the preview
    if os.path.exists(a.video) and os.path.exists(a.out) and os.path.samefile(a.video, a.out):
        ap.error(f'--out {a.out} is the reel being read ({a.video}): ffmpeg would overwrite it with the preview, so give --out another name')
    base = read_frames(a.video, a.start, a.seg)
    ff = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', '60', '-i', '-',
                           '-c:v', 'libx264', '-crf', '20', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', a.out], stdin=subprocess.PIPE)
    strip = []
    try:
        for name, (fn, n, energy, sfx) in HOOKS.items():
            row = []
            for g in range(a.seg):
                c = base[min(g, len(base) - 1)].astype(np.float32)
                apply_hook(name, c, g, face=face)
                out = np.clip(c, 0, 255).astype(np.uint8)
                if g in (0, 2, 4, 6, 8, 10, 12, 14, 16, 20): row.append(cv2.resize(out, (135, 240), interpolation=cv2.INTER_AREA))
                ff.stdin.write(label(out, f'{name}  ·  {energy}').tobytes())
            strip.append(np.concatenate(row, 1))
        ff.stdin.close()
    except BrokenPipeError:   # ffmpeg stopped (an --out it cannot write); it used to end in this traceback
        try: ff.stdin.close()
        except BrokenPipeError: pass
    if ff.wait(): sys.exit(f'ffmpeg could not write {a.out} (its message is above)')   # a failed encode also printed "wrote" before
    sheet = Image.fromarray(np.concatenate(strip, 0)); d = ImageDraw.Draw(sheet)
    for i, name in enumerate(HOOKS): d.text((4, i * 240 + 4), name, fill=(255, 255, 0))
    sheet.save(os.path.splitext(a.out)[0] + '_strip.png'); print('wrote', a.out, 'and strip PNG')

if __name__ == '__main__':
    main()
