"""Kannada word timestamps for the tightened voice-over, one speech island at a time, from the third island on.

A hand-run script with no functions and no arguments, so it runs when imported. Run it from the work folder, which needs
`vo_tight_raw.wav` (made by cut_vo.py), `scripts/islands.py` (a copy of engine/islands.py) and faster-whisper, librosa
and soundfile. The audio is mixed to mono and resampled to 16 kHz. Each island of islands.snapped() from the third on
(`if i<3: continue` skips the first two) is cut out by its reel times and transcribed on its own with faster-whisper
large-v3 (CPU, int8, 2 threads, the model cached in ./models): Kannada, beam size 5, word timestamps, no VAD, no
conditioning on the previous text. Prints one line per island, `<island> word@start ...`, and writes
`whisper_words_3on.json` (UTF-8, Kannada kept as it is): a list of {island, word, start, end, p}, with start and end in seconds on
the tightened reel's clock (the island's reel start plus the word's offset) and p the word's probability rounded to 2 decimals.
"""
import sys, json, soundfile as sf, numpy as np
sys.path.insert(0,'scripts'); from islands import snapped
from faster_whisper import WhisperModel
m=WhisperModel('large-v3',device='cpu',compute_type='int8',cpu_threads=2,download_root='models')
x,sr=sf.read('vo_tight_raw.wav'); x=x.mean(1) if x.ndim>1 else x
import librosa; x16=librosa.resample(x,orig_sr=sr,target_sr=16000).astype(np.float32)
out=[]
for i,(a,b,r0,r1) in enumerate(snapped(),1):
    if i<3: continue
    seg=x16[int(r0*16000):int(r1*16000)]
    segs,_=m.transcribe(seg,language='kn',word_timestamps=True,beam_size=5,vad_filter=False,condition_on_previous_text=False)
    for s in segs:
        for w in s.words: out.append(dict(island=i,word=w.word.strip(),start=round(r0+w.start,3),end=round(r0+w.end,3),p=round(w.probability,2)))
    print(i,' '.join(o['word']+'@'+str(o['start']) for o in out if o['island']==i),flush=True)
with open('whisper_words_3on.json','w',encoding='utf-8') as f: json.dump(out,f,ensure_ascii=False,indent=0)   # UTF-8: Kannada words; the platform default (cp1252) failed here
