"""Loudness master for the final mix: gain to -14 LUFS integrated, then a true-peak look-ahead limiter (the ceiling is the
`ceil_db` default of limit()). The two steps run 4 times in a row.

usage: python3 master.py [mix_pre.wav [mix_final.wav]]
The input defaults to mix_pre.wav in $REEL_REEL_DIR (or /home/claude/d4 when that is not set); the output defaults to
mix_final.wav next to the input and is written as 24-bit PCM at the input's sample rate. Each pass prints its loudness
and true peak. There is no __main__ guard, so importing the module masters the file.
"""
from __future__ import annotations
import numpy as np, soundfile as sf, pyloudnorm as pyln
from scipy import signal
import os, sys
IN = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('REEL_REEL_DIR', '/home/claude/d4') + '/mix_pre.wav'
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(IN), 'mix_final.wav')
x, sr = sf.read(IN); meter = pyln.Meter(sr)
def tp(y: np.ndarray) -> float:
    """True peak of `y` (samples x channels) in dBTP: the largest absolute value after 4x oversampling."""
    return 20*np.log10(np.abs(signal.resample_poly(y, 4, 1, axis=0)).max()+1e-12)
def limit(y: np.ndarray, ceil_db: float = -2.9) -> np.ndarray:
    """Look-ahead true-peak limiter: lowers the gain so the 4x-oversampled peak of `y` stays at or under `ceil_db` dBTP
    (default -2.9). The gain dip starts 3 ms ahead of each peak and is released with a 60 ms time constant.
    Uses the module-level sample rate `sr` of the file being mastered."""
    c = 10**(ceil_db/20); up = np.abs(signal.resample_poly(y, 4, 1, axis=0)).max(1).reshape(-1, 4).max(1)[:len(y)]
    g = np.minimum(1, c/np.maximum(up, 1e-9))
    la = int(0.003*sr)
    # lookahead min filter then smooth release
    from scipy.ndimage import minimum_filter1d
    g = minimum_filter1d(g, size=2*la+1, mode='nearest')
    rel = np.exp(-1/(0.06*sr)); out = np.empty_like(g); s = 1.0
    for i in range(len(g)):
        s = g[i] if g[i] < s else g[i] + (s - g[i])*rel; out[i] = s
    return y*out[:, None]
y = x.copy()
for it in range(4):
    L = meter.integrated_loudness(y); y = y*10**((-14.0-L)/20); y = limit(y)
    print(it, 'LUFS', round(meter.integrated_loudness(y),2), 'TP', round(tp(y),2))
sf.write(OUT, y, sr, subtype='PCM_24')
