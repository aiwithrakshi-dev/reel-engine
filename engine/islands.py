"""Day 4 (Android Studio BYOA) speech islands, source seconds (silencedetect -35 dB; only pauses >= 0.35 s are cut).

ISL is the list of (start, end) islands in the source video. snapped() puts them on the 0.04 s frame grid and lays them
end to end on the tightened reel's clock; src_to_reel() and reel_to_src() convert times between the two clocks.
Run as a script it prints that table, one island per line.
"""
from __future__ import annotations
import math
ISL = [(0.00,6.11),(6.458,10.345),(10.683,16.508),(16.803,17.885),(18.03,20.087),(20.276,22.888),
       (23.094,26.498),(26.741,29.297),(29.453,32.51),(32.751,37.235),(37.435,41.13)]
def snapped() -> list[tuple[float, float, float, float]]:
    """ISL snapped outward to whole 0.04 s frames, laid end to end on the tightened reel's clock.
    Returns [(src_start, src_end, reel_start, reel_end), ...] in seconds; the first reel_start is 0 and each island
    starts where the one before it ends, so the cut pauses take no reel time."""
    out=[]; t=0.0
    for a,b in ISL:
        a2=round(math.floor(a/0.04+1e-6)*0.04,2); b2=round(math.ceil(b/0.04-1e-6)*0.04,2)
        out.append((a2,b2,t,t+(b2-a2))); t+=b2-a2
    return out
def src_to_reel(ts: float) -> float | None:
    """Source time (s) -> reel time (s), or None when `ts` falls in a cut pause or outside the speech."""
    for a,b,r0,r1 in snapped():
        if a-1e-6<=ts<=b+1e-6: return r0+(ts-a)
    return None
def reel_to_src(t: float) -> float:
    """Reel time (s) -> source time (s). The joint between two islands belongs to the later one, a negative time stays
    at the start, and past the end the source time keeps running one to one from the last island's end."""
    for a,b,r0,r1 in snapped():
        if t < r1-1e-9: return a+max(0,t-r0)
    a,b,r0,r1=snapped()[-1]; return b+(t-r1)
if __name__=='__main__':
    for i,(a,b,r0,r1) in enumerate(snapped(),1): print(i,f'{a:.2f}-{b:.2f}  reel {r0:.2f}-{r1:.2f}')
