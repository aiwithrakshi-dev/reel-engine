"""Cut the voice-over tight: join the speech islands of the source audio with 20 ms crossfades.

A hand-run script with no functions and no arguments, so it runs when imported. Run it from the work folder, which
needs `main_stereo.wav` (the source audio; it must be stereo, a mono file stops at x.shape[1]) and `scripts/islands.py`
(a copy of engine/islands.py). For every island in islands.snapped() it takes the source audio from 10 ms before the
island starts to 10 ms after it ends, fades the joints in and out over 20 ms (the first island has no fade-in, the last
no fade-out) and adds it at its reel time, so the pauses are cut and each joint is a linear crossfade. Writes
`vo_tight_raw.wav` (24-bit PCM, the source sample rate) and prints its length in seconds.

Known quirk, left as it is because fixing it would change the voice-over: an island that starts at source 0.00 (the
first one in islands.ISL) has no 10 ms of lead-in, so the `d < 0` branch drops its first 10 ms and the island sits 10 ms
early. The crossfade at the first joint then misses its partner: a constant 0.5 signal dips to about 0.24 for around
10 ms there, while every other joint stays at 0.5.
"""
import numpy as np, soundfile as sf, sys
sys.path.insert(0,'scripts'); from islands import snapped
x,sr=sf.read('main_stereo.wav'); 
segs=snapped(); total=segs[-1][3]; N=int(round(total*sr))
out=np.zeros((N+sr//10,x.shape[1])); xf=int(0.010*sr)  # 10ms each side = 20ms crossfade
for i,(a,b,r0,r1) in enumerate(segs):
    s=int(round(a*sr))-xf; e=int(round(b*sr))+xf; seg=x[max(0,s):e].copy()
    ramp=np.linspace(0,1,2*xf)[:,None]
    if i>0: seg[:2*xf]*=ramp
    if i<len(segs)-1: seg[-2*xf:]*=ramp[::-1]
    d=int(round(r0*sr))-xf
    if d<0: seg=seg[-d:]; d=0
    out[d:d+len(seg)]+=seg
out=out[:N]; sf.write('vo_tight_raw.wav',out,sr,subtype='PCM_24'); print(N/sr)
