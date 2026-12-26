"""Burned-in captions for the kinetic reel (1080x1920, safe zone x 65-960 / y 270-1250) + SRT export.

Two house styles:
  karaoke : Inter Tight Bold Italic 44 px, white with dark stroke, one line, the word being spoken turns red.
            (SKILL §8 default for talking-head stretches)
  chip    : the reference-reel style ("SAVE [THIS]", "JUST [DROPPED]", "[FIX] SINGLE FRAMES"): 2-4 heavy upright caps
            words, ONE keyword on a red rounded box, pops in with a stepped overshoot. Use for punch lines over
            cutaways / slates, or as the whole caption track for fast "news drop" reels.

  from captions import chunk_words, phrases_to_chunks, CaptionTrack, write_srt
  chunks = chunk_words(words)                 # words: [(text, start, end), ...] in REEL seconds
  track  = CaptionTrack(chunks, mode='karaoke', y_bottom=1245)
  track.draw(canvas, t)                       # canvas float32 HxWx3 (0..255), t in reel seconds
  write_srt(chunks, 'captions.srt')
"""
from __future__ import annotations
import os, re
from collections.abc import Iterable, Sequence
from typing import Any
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1080, 1920
SAFE = (65, 270, 960, 1250)
Box = tuple[int, int, int, int]      # x0, y0, x1, y1 in reel pixels
Chunk = dict[str, Any]               # one caption chunk: {'words': [(text, start, end), ...], 'start', 'end', 'text', 'style'}
RED = (0xE3, 0x12, 0x1B)
import sys as _s; _s.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import FONT_DIRS


def _find(name: str) -> str:
    """Full path of font file `name` in the first FONT_DIRS folder that has it; FileNotFoundError, naming the folders searched,
    when none does."""
    for d in FONT_DIRS:
        if d and os.path.exists(os.path.join(d, name)): return os.path.join(d, name)
    raise FileNotFoundError(f'{name} not found in {FONT_DIRS}; download Inter Tight (OFL) into work/fonts')


_fc: dict[tuple[int, float, bool], ImageFont.FreeTypeFont] = {}
def font(weight: int, size: float, italic: bool) -> ImageFont.FreeTypeFont:
    """Cached Inter Tight font at one weight of the variable font (e.g. 700); `italic` picks the Italic file. A file
    without a weight axis is used as it is."""
    k = (weight, size, italic)
    if k not in _fc:
        f = ImageFont.truetype(_find('InterTight-Italic%5Bwght%5D.ttf' if italic else 'InterTight%5Bwght%5D.ttf'), size)
        try: f.set_variation_by_axes([weight])
        except Exception: pass
        _fc[k] = f
    return _fc[k]


# ------------------------------------------------------------------ chunking
STOP_END = re.compile(r'[.,!?;:…]$')
FUNC = {'and', 'the', 'a', 'an', 'to', 'of', 'in', 'on', 'is', 'are', 'for', 'with', 'your', 'my', 'from', 'than', 'can', 'it', 'that'}

def chunk_words(words: Sequence[tuple[str, float, float]], max_words: int = 5, max_chars: int = 30, gap: float = 0.25, min_dur: float = 0.45) -> list[Chunk]:
    """words: [(text, start, end)] reel seconds -> chunks [{'words': [...], 'start', 'end', 'text'}].
    Breaks on punctuation, on pauses >= gap, and at max_words / max_chars (one line). A line that is cut at max_words / max_chars
    (not at a pause) never ends on a function word from FUNC ("and", "the", "to" ...), a number, or the first of two capitalised words
    (a product name such as "Android Studio"): that last word moves down to start the next line, unless it is the only word on its line.
    A chunk shorter than min_dur seconds stays on screen until it is min_dur long, or until the next chunk starts if that comes first."""
    chunks: list[Chunk] = []; cur: list[tuple[str, float, float]] = []
    def flush() -> None:
        """Close the chunk being built: turn the words in `cur` into one chunk (start of the first word, end of the last) and empty `cur`."""
        if cur:
            chunks.append({'words': list(cur), 'start': cur[0][1], 'end': cur[-1][2], 'text': ' '.join(w[0] for w in cur)})
            cur.clear()
    for i, w in enumerate(words):
        text = w[0].strip()
        if not text: continue
        cand = ' '.join([c[0] for c in cur] + [text])
        if cur and (len(cur) >= max_words or len(cand) > max_chars or w[1] - cur[-1][2] >= gap):
            prev = cur[-1][0]; glued = (prev.lower() in FUNC or re.match(r'^[\d+%$]+$', prev) or
                                        (prev[:1].isupper() and text[:1].isupper() and not STOP_END.search(prev)))
            carry = cur.pop() if len(cur) > 1 and glued and w[1] - cur[-1][2] < gap else None
            flush()                                      # never end a line on "and / the / a / to ..."
            if carry: cur.append(carry)
        cur.append((text, float(w[1]), float(w[2])))
        if STOP_END.search(text): flush()
    flush()
    for a, b in zip(chunks, chunks[1:]):           # stretch a short chunk to min_dur, but never into the next one (the last is left as it is)
        a['end'] = max(a['end'], min(b['start'], a['start'] + min_dur))
    return chunks


def phrases_to_chunks(phrases: Iterable[tuple[str, str, float, float]], max_words: int = 5, max_chars: int = 30) -> list[Chunk]:
    """Kannada reels: phrases [(kannada_text, english_text, start, end)] -> English chunks timed to the Kannada span.
    Long English lines are split; word times are spread by character length inside the span (never early)."""
    out = []
    for kn, en, s, e in phrases:
        toks = en.split(); n = max(1, len(' '.join(toks)))
        t = s; tw = []
        for tok in toks:
            d = (e - s) * (len(tok) + 1) / (n + 1); tw.append((tok, t, t + d)); t += d
        out.extend(chunk_words(tw, max_words, max_chars, gap=10))
    return out


def write_srt(chunks: Iterable[Chunk], path: str) -> None:
    """Write the chunks (from chunk_words or phrases_to_chunks) to `path` as a UTF-8 SRT file, one cue per chunk, with
    spaces and commas stripped from both ends of each cue's text."""
    def ts(x: float) -> str:
        """`x` seconds as an SRT time HH:MM:SS,mmm, rounded to whole milliseconds before it is split (so 59.9996 is 00:01:00,000)."""
        ms = int(round(x * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'
    with open(path, 'w', encoding='utf-8') as f:
        for i, c in enumerate(chunks, 1):
            f.write(f"{i}\n{ts(c['start'])} --> {ts(c['end'])}\n{c['text'].strip(' ,')}\n\n")


# ------------------------------------------------------------------ rendering
def _clean(t: str, upper: bool = False) -> str:
    """`t` without spaces, commas, full stops, semicolons and colons at either end (question and exclamation marks stay), in
    capitals when `upper` (chip captions)."""
    t = t.strip(' ,.;:')
    return t.upper() if upper else t


def _layer_karaoke(words: Sequence[str], active: int, size: int = 44) -> np.ndarray:
    """RGBA layer (float32, 0..1) with one line of karaoke text: the `words` in Inter Tight Bold Italic, white with a 3 px dark
    stroke and a soft shadow, and the word at index `active` in red. The layer has about 12 px of padding around the text."""
    f = font(700, size, True); sp = f.getlength(' '); stroke = 3
    widths = [f.getlength(w) for w in words]; tw = int(sum(widths) + sp * (len(words) - 1)) + 2 * stroke + 16
    th = int(size * 1.45) + 2 * stroke
    im = Image.new('RGBA', (tw + 24, th + 24), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    x = 12 + stroke + 8; y = 12 + stroke
    for i, w in enumerate(words):                                   # soft shadow
        d.text((x + 3, y + 5), w, font=f, fill=(0, 0, 0, 150)); x += widths[i] + sp
    im = im.filter(ImageFilter.GaussianBlur(4)); d = ImageDraw.Draw(im); x = 12 + stroke + 8
    for i, w in enumerate(words):
        col = RED + (255,) if i == active else (255, 255, 255, 255)
        d.text((x, y), w, font=f, fill=col, stroke_width=stroke, stroke_fill=(10, 8, 10, 255)); x += widths[i] + sp
    return np.asarray(im).astype(np.float32) / 255


def _layer_chip(words: Sequence[str], key: int, size: int = 50, track: int = 3) -> np.ndarray:
    """RGBA layer (float32, 0..1) with one line of chip text: the `words` (already in capitals) in heavy upright Inter Tight,
    `track` px between letters, white with a soft shadow, and the word at index `key` on a red rounded box."""
    f = font(850, size, False); sp = f.getlength(' ') * 1.2
    def tl(w: str) -> float:
        """Width in px of the word `w` set letter by letter with `track` px between letters."""
        return sum(f.getlength(ch) for ch in w) + track * (len(w) - 1)
    widths = [tl(w) for w in words]; padx, pady = 16, 10
    tw = int(sum(widths) + sp * (len(words) - 1) + 2 * padx) + 20; th = int(size * 1.25 + 2 * pady)
    im = Image.new('RGBA', (tw + 24, th + 28), (0, 0, 0, 0)); d = ImageDraw.Draw(im); x = 12 + padx; y = 14 + pady
    for i, w in enumerate(words):                                   # shadow pass
        if i == key: d.rounded_rectangle((x - padx + 6, y - pady + 8, x + widths[i] + padx + 6, y + size * 1.05 + pady + 8), 12, fill=(0, 0, 0, 120))
        else:
            xx = x
            for ch in w: d.text((xx + 3, y + 5), ch, font=f, fill=(0, 0, 0, 170)); xx += f.getlength(ch) + track
        x += widths[i] + sp
    im = im.filter(ImageFilter.GaussianBlur(4)); d = ImageDraw.Draw(im); x = 12 + padx
    for i, w in enumerate(words):
        if i == key: d.rounded_rectangle((x - padx * 0.6, y - pady * 0.6, x + widths[i] + padx * 0.6, y + size * 1.02 + pady * 0.6), 10, fill=RED + (255,))
        xx = x
        for ch in w: d.text((xx, y), ch, font=f, fill=(255, 255, 255, 255)); xx += f.getlength(ch) + track
        x += widths[i] + sp
    return np.asarray(im).astype(np.float32) / 255


def _over(canvas: np.ndarray, lay: np.ndarray, cx: float, y_bottom: float, scale: float = 1.0) -> Box:
    """Alpha-blend the RGBA layer `lay` onto `canvas` in place, centred on x = `cx` with its bottom edge at `y_bottom` and scaled
    by `scale`. The x position is clamped so the layer stays between the safe zone's left and right edges, each widened by 12 px
    for the layer's padding. Returns the layer's box (x0, y0, x1, y1) in canvas pixels."""
    if scale != 1.0:
        h, w = lay.shape[:2]; im = Image.fromarray((lay * 255).astype(np.uint8)).resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        lay = np.asarray(im).astype(np.float32) / 255
    h, w = lay.shape[:2]; x0 = int(cx - w / 2); y0 = int(y_bottom - h)
    x0 = max(SAFE[0] - 12, min(x0, SAFE[2] + 12 - w))              # clamp inside the safe zone (layer padding allowed)
    a = lay[..., 3:4]; reg = canvas[y0:y0 + h, x0:x0 + w]
    reg[:] = reg * (1 - a[:reg.shape[0], :reg.shape[1]]) + lay[:reg.shape[0], :reg.shape[1], :3] * 255 * a[:reg.shape[0], :reg.shape[1]]
    return (x0, y0, x0 + w, y0 + h)


KEY_HINT = re.compile(r'(\d|^[A-Z][a-z]+[A-Z]|free|new|now|stable|beta|days|weeks|every|all|same|fix|drop|build|prompt|agent|plan|save)', re.I)

def pick_key(words: Sequence[str]) -> int:
    """Index of the word of a chip caption that gets the red box: the highest score of 0.1 per character, +2 for a KEY_HINT
    match, +1 for a leading capital; the first wins a tie. Because KEY_HINT is compiled with re.I, its CamelCase branch
    matches any word that starts with three letters, so most words get the +2 and a short capitalised word ('The') can beat
    a longer lower-case one. A chunk can set its own word with chunk['key']."""
    best, bs = 0, -1
    for i, w in enumerate(words):
        s = len(w) * 0.1 + (2 if KEY_HINT.search(w) else 0) + (1 if w[:1].isupper() else 0)
        if s > bs: best, bs = i, s
    return best


class CaptionTrack:
    """mode: 'karaoke' | 'chip'. y_bottom: bottom of the caption line (<= 1245). cx: centre x (512 = safe-zone centre).
    face_box: (x0, y0, x1, y1) in reel px the caption must never overlap; hidden: list of (t0, t1) with no captions
    (e.g. while the same headline word is typing)."""
    def __init__(self, chunks: list[Chunk], mode: str = 'karaoke', y_bottom: int = 1245, cx: int = 512, face_box: Box | None = None,
                 hidden: Iterable[tuple[float, float]] = (), fps: float = 60, avoid: Iterable[Box] = ()) -> None:
        """The arguments are described in the class docstring, with `avoid` a list of (x0, y0, x1, y1) boxes (the chest row's band, say) that
        draw() raises ValueError for when a caption touches one. `fps` is kept as self.fps; nothing in this class reads it."""
        self.chunks, self.mode, self.yb, self.cx, self.face, self.hidden, self.fps = chunks, mode, y_bottom, cx, face_box, list(hidden), fps
        self.avoid = list(avoid)   # other boxes (chest row y-band etc.) the caption must not touch
        self._cache: dict[tuple[Any, ...], np.ndarray] = {}; self.boxes: list[Box] = []

    def at(self, t: float) -> Chunk | None:
        """The chunk on screen at reel time t (start <= t < end), or None before the first, after the last, between
        chunks, or inside a `hidden` span."""
        if any(a <= t < b for a, b in self.hidden): return None
        for c in self.chunks:
            if c['start'] <= t < c['end']: return c
        return None

    def draw(self, canvas: np.ndarray, t: float) -> Box | None:
        """Draw the caption for reel time t onto `canvas` (float32 H x W x 3, 0..255) in place and return the box
        (x0, y0, x1, y1) it covers, or None when no caption shows at t. Every box drawn is also kept in self.boxes.
        Raises ValueError if the box touches `face_box` or any `avoid` box, so a layout mistake fails the render."""
        c = self.at(t)
        if c is None: return None
        words = [_clean(w[0], upper=self.mode == 'chip') for w in c['words']]
        if self.mode == 'chip':
            key = c.get('key', pick_key(words)); k = ('chip', c['start'], key)
            if k not in self._cache: self._cache[k] = _layer_chip(words, key)
            age = int((t - c['start']) * 30)                         # stepped pop in 30-fps units
            scale = [0.82, 1.07, 1.0][min(age, 2)]
            box = _over(canvas, self._cache[k], self.cx, self.yb, scale)
        else:
            active = max([i for i, w in enumerate(c['words']) if w[1] <= t] or [0])
            k = ('kar', c['start'], active)
            if k not in self._cache: self._cache[k] = _layer_karaoke(words, active)
            box = _over(canvas, self._cache[k], self.cx, self.yb)
        if self.face and not (box[3] <= self.face[1] or box[1] >= self.face[3] or box[2] <= self.face[0] or box[0] >= self.face[2]):
            raise ValueError(f'caption {c["text"]!r} overlaps the face box at t={t:.2f}s: move y_bottom')
        for a in self.avoid:
            if not (box[3] <= a[1] or box[1] >= a[3] or box[2] <= a[0] or box[0] >= a[2]):
                raise ValueError(f'caption {c["text"]!r} overlaps {a} at t={t:.2f}s: raise the chest row or lower DY')
        self.boxes.append(box); return box


def apply_glossary(chunks: list[Chunk], glossary: dict[str, str]) -> list[Chunk]:
    """Fix ASR spellings in captions with the reel's verified terms (facts.md), e.g. {'Juni': 'Junie',
    'Anti -Gravity': 'Antigravity', 'Cling': 'Kling'}. Case-insensitive, whole words."""
    pats = [(re.compile(r'(?<!\w)' + re.escape(k) + r'(?!\w)', re.I), v) for k, v in sorted(glossary.items(), key=lambda kv: -len(kv[0]))]
    for c in chunks:
        txt = c['text']
        for p, v in pats: txt = p.sub(v, txt)
        if txt != c['text']:
            toks = txt.split()
            if len(toks) == len(c['words']): c['words'] = [(t, w[1], w[2]) for t, w in zip(toks, c['words'])]
            else:   # tokens merged/split: spread the new tokens over the chunk span
                s, e = c['start'], c['words'][-1][2]; n = len(toks)
                c['words'] = [(t, s + (e - s) * i / n, s + (e - s) * (i + 1) / n) for i, t in enumerate(toks)]
            c['text'] = txt
    return chunks
