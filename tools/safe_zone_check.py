#!/usr/bin/env python3
"""Instagram Reels safe-zone overlay + contact sheet for a 1080x1920 video.

Usage:
  python3 tools/safe_zone_check.py reel.mp4 --fps 12 --out qc/
Writes qc/safe_zone_sheet_XX.png (frames with the green safe box, red outer margins and the
3:4 profile-grid crop in cyan) so every frame can be checked by eye. Nothing readable may sit
outside the green box.
"""
from __future__ import annotations
import argparse, os, re, subprocess, json, sys
from collections.abc import Callable, Iterator
from typing import Any
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
SAFE = (65, 270, 960, 1250)      # x0, y0, x1, y1  (Meta Reels margins + right action rail)
GRID = (0, 240, 1080, 1680)      # 3:4 profile-grid centre crop
MAX_TILES = 1000                 # --cols x --rows ceiling: 1000 tiles of 180 x 340 px are a 61-megapixel sheet (about 180 MB in memory)


def probe(path: str) -> dict[str, Any]:
    """ffprobe's JSON for the first video stream of `path` (width, height, r_frame_rate, nb_frames, format duration).
    Exits with a one-line message when ffprobe is not installed, cannot read the file, or the file has no video stream."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,r_frame_rate,nb_frames:format=duration", "-of", "json", path],
                           capture_output=True, text=True)
    except FileNotFoundError:
        sys.exit("ffprobe is not installed or not on PATH: run tools/doctor.py to see what is missing")
    if r.returncode:
        sys.exit(f"cannot read {path}: {r.stderr.strip() or f'ffprobe exit {r.returncode}'}")
    info = json.loads(r.stdout)
    if not info.get("streams"):
        sys.exit(f"{path} has no video stream")
    return info


def frames(path: str, fps: float) -> Iterator[np.ndarray]:
    """Yield the frames of `path` at `fps`, scaled to 1080x1920, as (1920, 1080, 3) uint8 RGB arrays. The generator
    ends at the first short read, so a file ffmpeg cannot decode yields nothing. Exits with a one-line message when ffmpeg
    is not installed."""
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps={fps},scale={W}:{H}",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    except FileNotFoundError:
        sys.exit("ffmpeg is not installed or not on PATH: run tools/doctor.py to see what is missing")
    n = W * H * 3
    try:
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            yield np.frombuffer(buf, np.uint8).reshape(H, W, 3)
    finally:   # the pipe was never closed (a ResourceWarning on every run); also runs when the caller stops reading early
        p.stdout.close()
        p.wait()


def overlay(img: np.ndarray) -> Image.Image:
    """Return a copy of an RGB frame with the area outside the safe box SAFE tinted red, the safe box outlined in green
    and the 3:4 profile-grid crop GRID outlined in cyan."""
    im = Image.fromarray(img).convert("RGBA")
    shade = Image.new("RGBA", im.size, (255, 0, 0, 0))
    d = ImageDraw.Draw(shade)
    x0, y0, x1, y1 = SAFE
    for box in [(0, 0, W, y0), (0, y1, W, H), (0, y0, x0, y1), (x1, y0, W, y1)]:
        d.rectangle(box, fill=(255, 0, 0, 55))
    d.rectangle(SAFE, outline=(0, 255, 0, 255), width=6)
    d.rectangle(GRID, outline=(0, 220, 255, 200), width=3)
    return Image.alpha_composite(im, shade).convert("RGB")


def above_zero(kind: Callable[[str], float]) -> Callable[[str], float]:
    """argparse type: `kind` (float or int) that must also be above 0. --fps 0 or below made ffmpeg fail and the run
    still ended "0 sheet(s) written" with exit 0; --cols / --rows 0 crashed (a broken pipe, or "cannot write empty
    image"). --fps nan and inf passed the "above 0" test (nan compares false with everything) and ended in an ffmpeg
    error and "no frames could be read", blaming the video."""
    def check(s: str) -> float:
        """Convert `s` with `kind`, or raise argparse.ArgumentTypeError when the value is 0, negative, nan or infinite."""
        v = kind(s)
        if v != v or v in (float("inf"), float("-inf")): raise argparse.ArgumentTypeError(f"{s} is not a usable number: give a finite number above 0")
        if v <= 0: raise argparse.ArgumentTypeError(f"{s} must be above 0")
        return v
    check.__name__ = kind.__name__   # argparse names it in "invalid float value"
    return check


def main() -> None:
    """Write contact sheets of the video's frames (every 1/--fps seconds, --cols x --rows tiles per PNG) with the safe
    box and 3:4 crop drawn on each one. Exits 1 when no frame could be read."""
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="the 1080x1920 reel to check")
    ap.add_argument("--fps", type=above_zero(float), default=12, help="audit rate (>= 12 recommended)")
    ap.add_argument("--out", default="qc", help="folder for the sheet PNGs (default qc)")
    ap.add_argument("--cols", type=above_zero(int), default=12, help="frames per row on each contact sheet (default 12)")
    ap.add_argument("--rows", type=above_zero(int), default=6, help="rows of frames on each contact sheet (default 6)")
    a = ap.parse_args()
    # one sheet is built in memory before it is saved: --cols 1000 --rows 1000 asked for a 180000 x 340000 px image and the run was killed for lack of memory
    if a.cols * a.rows > MAX_TILES:
        ap.error(f"--cols {a.cols} x --rows {a.rows} is {a.cols * a.rows} frames on one sheet: at most {MAX_TILES} (the default is 12 x 6 = 72); more sheets are written for a longer video")
    info = probe(a.video)   # before the folder is made, so a video that cannot be read leaves no empty folder behind
    try:
        os.makedirs(a.out, exist_ok=True)
    except OSError as e:
        sys.exit(f"cannot use --out {a.out} as the sheet folder: {e.strerror or e}")
    s = info["streams"][0]
    if (s["width"], s["height"]) != (W, H):
        print(f"WARNING: video is {s['width']}x{s['height']}, expected {W}x{H} (scaled for the check)")
    tw, th = 180, 320
    per = a.cols * a.rows
    sheet, k, page = None, 0, 0
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 16)
    except OSError:
        font = ImageFont.load_default()
    for i, f in enumerate(frames(a.video, a.fps)):
        if k == 0:
            sheet = Image.new("RGB", (a.cols * tw, a.rows * (th + 20)), (20, 20, 20))
        t = overlay(f).resize((tw, th), Image.LANCZOS)
        x, y = (k % a.cols) * tw, (k // a.cols) * (th + 20)
        sheet.paste(t, (x, y))
        ImageDraw.Draw(sheet).text((x + 4, y + th + 1), f"{i / a.fps:6.2f}s", fill=(230, 230, 230), font=font)
        k += 1
        if k == per:
            sheet.save(os.path.join(a.out, f"safe_zone_sheet_{page:02d}.png")); page += 1; k = 0
    if k:
        sheet.save(os.path.join(a.out, f"safe_zone_sheet_{page:02d}.png")); page += 1
    if not page:   # nothing to look at is a failed check, not a pass
        sys.exit(f"no frames could be read from {a.video}, so no sheet was written")
    print(f"{page} sheet(s) written to {a.out}/ at {a.fps} fps. Green = safe box {SAFE}, cyan = 3:4 grid crop.")
    # a shorter video (or a higher --cols x --rows) than the last run into the same folder rewrites only the first sheets: the rest still show the old video
    stale = sorted(n for n in os.listdir(a.out) if (m := re.fullmatch(r"safe_zone_sheet_(\d+)\.png", n)) and int(m.group(1)) >= page)
    if stale:
        print(f"WARNING: {a.out}/ still holds {len(stale)} older sheet(s), {stale[0]}" + (f" to {stale[-1]}" if len(stale) > 1 else "")
              + ", from an earlier run: they are not this video, so delete them before you look through the folder")


if __name__ == "__main__":
    main()
