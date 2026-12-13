"""Baseline Kannada word stamps (Part B §3): each word's time on the old TIGHT reel clock -> source time -> time on the new reel.

RAW is `word@seconds` pairs read off the old tightened reel. W maps each word to its time on the current reel clock (islands.py),
or -1 when the word is not on that reel: its source time falls in a cut pause or outside the speech, or its stamp lies past the
end of the old reel. A number after a repeated word (ಒಂದೇ2, ಒಂದೇ3) keeps the keys apart.

It imports `islands` from a scripts/ folder in the folder it is run from (a copy of engine/islands.py, as whisper_islands.py expects) or
from engine/ when that is where it runs. Run as a script it prints `word value | ...`.
"""
from __future__ import annotations
import sys; sys.path.insert(0,'scripts')
from islands import ISL, src_to_reel
OLD=[]; t=0
for a,b in ISL: OLD.append((a,b,t)); t+=b-a
def old_reel_to_src(x: float) -> float | None:
    """Old tightened-reel time (s) -> source time (s), using the unsnapped islands laid end to end. None when `x` is past the end of that reel."""
    for a,b,r0 in OLD:
        if x < r0+(b-a)+1e-6: return a+(x-r0)
RAW="""ಒಂದೇ@0.10 ಒಂದು@0.66 ಕಟ್ಇಲ್ಲ@1.02 ಎಡಿಟಿಂಗ್@1.93 ಕೂಡಇಲ್ಲ@2.42 ಇಡೀಸೀನ್@3.11 ನಾನು@4.06 AI@4.50 ಬಳಸಿ@4.82 ಒಂದೇ2@5.30 ಟೇಕಲ್ಲಿ@5.84 ಮಾಡಿದೀನಿ@6.24
ಇದನ್ನ@7.01 ಸೇವ್@7.41 ಮಾಡ್ಕೊಳ್ಳಿ@7.63 ನಾನು2@8.22 ಕೀಫ್ರೇಮ್ಸ್@8.40 ಹೇಗೆ@9.00 ಬಳಸ್ತೀನಿ@9.30 ತೋರಿಸ್ತೀನಿ@9.92
ಕ್ಲಿಂಗ್@10.70 4.0@10.96 ಒಂದೇ3@12.38 ಸಲಕ್ಕೆ@12.90 30@13.42 ಸೆಕೆಂಡ್@14.10 ವಿಡಿಯೋ@14.76 ಮಾಡಬಹುದು@15.12
ಹತ್ತು@15.91 ಕೀಫ್ರೇಮ್ಸ್2@16.28 ಬಳಸಬಹುದು@17.02 ಕಥೆಯಲ್ಲಿ@17.93 ಮುಂದೆ@18.45 ಏನ್@18.81 ಆಗ್ಬೇಕು@19.17 ಒಂದೊಂದು@20.09 ಕೀಫ್ರೇಮಲ್ಲಿ@20.77 ತೋರಿಸ್ತೀನಿ2@21.39
ಸೀನ್@22.14 ಉದ್ದಕ್ಕೂ@22.57 ನಟನ@23.11 ಲುಕ್@23.69 ಮತ್ತು@24.15 ಪ್ರಾಪ್ಸ್@24.47 ಒಂದೇ4@24.93 ರೀತಿ@25.37 ಕಾಣೋಕೆ@25.67 ಹದಿನೈದು@26.17 ರೆಫರೆನ್ಸ್@26.93 ಇಮೇಜಸ್@27.39 ಕೊಡಬಹುದು@27.97
ಜೊತೆಗೆ@28.80 ಸ್ಟೀರಿಯೋ@29.27 ಸೌಂಡ್@29.85 ಸಿಗುತ್ತೆ@30.37 ಇವು@31.06 ಬಳಸಿದ@31.64 ಕೀಫ್ರೇಮ್ಸ್3@32.06 ಇಗೋ@32.93 final@33.32 ಟೇಕ್@33.60 ನೋಡಿ@33.92
ಹತ್ತು2@34.37 ಕೀಫ್ರೇಮ್@34.98 ಪ್ರಾಂಪ್ಟ್@35.60 ಬೇಕಾ@35.90 ಪ್ರಾಂಪ್ಟ್2@37.00 ಅಂತ@37.36 ಕಮೆಂಟ್@37.52 ಮಾಡಿ@37.96 ಎಲ್ಲಾ@38.42 ಹತ್ತನ್ನೂ@38.81 ಕಳಿಸ್ತೀನಿ@39.23"""
W={}
for tok in RAW.split():
    k,v=tok.split('@'); s=old_reel_to_src(float(v)); r=None if s is None else src_to_reel(s); W[k]=round(r if r is not None else -1,3)
if __name__=='__main__':
    for k,v in W.items(): print(k,v,end=' | ')
