"""Kannada / Kanglish text for headlines and labels (Noto Sans Kannada + Inter Tight, RAQM shaping).

- Mixed strings ("Codex ಈಗ", "Android Studio ಒಳಗೆ") are split into script runs: Kannada runs use Noto Sans Kannada,
  Latin runs use Inter Tight, so English product names keep the brand font.
- Reveal per grapheme cluster (never per code point) so conjuncts like ಕ್ಷ / ಸ್ಟ never break mid-type.
- 10° shear gives the italic brand look (Noto Sans Kannada has no italic).

  from kannada_text import render_text, clusters, reveal
  lay = render_text('Codex ಈಗ', size=52, color=(255,255,255))     # RGBA float32 layer (0..1)
  for n in range(len(clusters(s)) + 1): part = reveal(s, n)        # type-on, one cluster per frame
"""
from __future__ import annotations
import os, re
from collections.abc import Sequence
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, features
try:
    import regex
except ImportError:  # pip install regex
    regex = None

import sys as _s; _s.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import FONT_DIRS
KN = re.compile(r'[ಀ-೿‌‍]')
RAQM = ImageFont.Layout.RAQM if features.check('raqm') else ImageFont.Layout.BASIC


def _find(name: str) -> str:
    """Path of font file `name` in the first FONT_DIRS folder that has it, else FileNotFoundError. The name must match exactly: setup.sh
    saves the fonts under URL-encoded names (NotoSansKannada%5Bwdth,wght%5D.ttf), while the error message spells them with [ ]."""
    for d in FONT_DIRS:
        if d and os.path.exists(os.path.join(d, name)): return os.path.join(d, name)
    raise FileNotFoundError(f'{name} not found; put NotoSansKannada[wdth,wght].ttf and InterTight in work/fonts')


_fc: dict[tuple[str, int, int], ImageFont.FreeTypeFont] = {}
def _font(kind: str, size: int, weight: int) -> ImageFont.FreeTypeFont:
    """Cached PIL font for one script: kind 'kn' = Noto Sans Kannada, anything else = Inter Tight Italic.
    `weight` sets the variable font's weight axis (the Kannada font's width axis is pinned to 100); a font file without
    those axes is used as it is."""
    k = (kind, size, weight)
    if k not in _fc:
        name = 'NotoSansKannada%5Bwdth,wght%5D.ttf' if kind == 'kn' else 'InterTight-Italic%5Bwght%5D.ttf'
        f = ImageFont.truetype(_find(name), size, layout_engine=RAQM)
        try: f.set_variation_by_axes([weight, 100] if kind == 'kn' else [weight])   # Noto axes: Weight, Width
        except Exception: pass
        _fc[k] = f
    return _fc[k]


def clusters(text: str) -> list[str]:
    """Grapheme clusters for type-on. Unicode's extended clusters split Kannada conjuncts at the virama (ಕ್ + ಷೇ),
    so a cluster ending in virama (U+0CCD) is joined with the next one (unless a ZWNJ follows)."""
    if regex is not None:
        base = regex.findall(r'\X', text); out: list[str] = []
        for c in base:
            if out and out[-1].endswith('\u0CCD') and not c.startswith('\u200C') and KN.match(c[0]): out[-1] += c
            else: out.append(c)
        return out
    # Fallback without `regex`: attach U+0CBC..U+0CD6, ZWJ / ZWNJ and whatever follows a virama to the previous cluster. It does not
    # cover anusvara ಂ or visarga ಃ (U+0C82 / U+0C83), which type on as clusters of their own; `regex` (requirements.txt) keeps them attached.
    out = []
    for ch in text:
        if out and (0x0CBC <= ord(ch) <= 0x0CD6 or ch in '‌‍' or (out[-1].endswith('್'))): out[-1] += ch
        else: out.append(ch)
    return out


def reveal(text: str, n: int) -> str:
    """The first `n` grapheme clusters of `text`, for type-on: call it for n = 0 .. len(clusters(text)), one per frame.
    An `n` past the end gives the whole text."""
    return ''.join(clusters(text)[:n])


def runs(text: str) -> list[tuple[str, str]]:
    """Split into (script, chunk) runs: 'kn' for Kannada, 'lat' for everything else (spaces join the previous run)."""
    out: list[list[str]] = []
    for ch in text:
        s = 'kn' if KN.match(ch) else ('sp' if ch.isspace() else 'lat')
        if s == 'sp' and out: out[-1][1] += ch; continue
        if out and out[-1][0] == s: out[-1][1] += ch
        else: out.append([s if s != 'sp' else 'lat', ch])
    return [(a, b) for a, b in out]


def render_text(text: str, size: float = 52, color: Sequence[int] = (255, 255, 255), weight: int = 500, shear: float = 10, shadow: bool = True,
                stroke: int = 0, stroke_color: tuple[int, int, int] = (10, 8, 10)) -> np.ndarray:
    """Render a Kannada / English / mixed string to an RGBA float layer (0..1), baseline-aligned, sheared. `size` and `weight` are the
    Latin run's; a Kannada run is drawn 2 % larger and 100 heavier. `shear` is the slant in degrees (10 by default, 0 = upright),
    `shadow` adds a soft drop shadow, and `stroke` > 0 outlines the text that many px wide in `stroke_color`."""
    parts = runs(text)
    fonts = [_font(k, int(size * (1.0 if k == 'lat' else 1.02)), weight + (100 if k == 'kn' else 0)) for k, _ in parts]
    asc = max(f.getmetrics()[0] for f in fonts); desc = max(f.getmetrics()[1] for f in fonts)
    widths = [f.getlength(t) for f, (_, t) in zip(fonts, parts)]
    pad = int(size * 0.5) + stroke; w = int(sum(widths)) + 2 * pad; h = asc + desc + 2 * pad
    im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    def draw(img: Image.Image, dx: float, dy: float, fill: tuple[int, ...], sw: int = 0) -> None:
        """Draw every script run of the string on `img`, left to right on one shared baseline, shifted by (dx, dy), with an RGBA `fill`
        and an outline of `sw` px in stroke_color (used for the shadow pass, the text itself and the optional stroke)."""
        d = ImageDraw.Draw(img); x = pad
        for f, (_, t), wd in zip(fonts, parts, widths):
            d.text((x + dx, pad + asc + dy), t, font=f, fill=fill, anchor='ls', stroke_width=sw, stroke_fill=stroke_color + (255,)); x += wd
    if shadow:
        sh = Image.new('RGBA', im.size, (0, 0, 0, 0)); draw(sh, 2, 4, (0, 0, 0, 160)); im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(3)))
    draw(im, 0, 0, tuple(color) + (255,), stroke)
    if shear:
        k = np.tan(np.radians(shear)); ow = int(w + h * k)   # the layer's bottom edge stays put and the top leans right: a row moves right by k * its height above the bottom, so the baseline moves by (descent + pad) * tan(shear)
        im = im.transform((ow, h), Image.AFFINE, (1, k, -k * h, 0, 1, 0), resample=Image.BICUBIC)
    return np.asarray(im).astype(np.float32) / 255


def has_kannada(text: str) -> bool:
    """True if `text` has any Kannada character (or a ZWJ / ZWNJ), i.e. it needs render_text()'s Kannada font run."""
    return bool(KN.search(text))
