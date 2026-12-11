"""Luma track matte (white = Rakshith + chair) on the reel timeline, positioned as in the reel.

A hand-run script with no functions and no arguments, so it runs when imported. Run it from the work folder, which needs
`aroll_patched30.mp4` (the A-roll after the cap repair), `alpha_r50.mkv` (matte.py's output) and an existing `deliver/`
folder (without it ffmpeg cannot open `deliver/matte.mov` and the script ends in a BrokenPipeError). Each pair of frames
goes through subject.combined_alpha (the person's alpha plus the fixed chair mask), is moved down by DY = 230 px as the
reel positions him (the top 230 rows are black, the bottom 230 rows of the matte are dropped) and is written to
`deliver/matte.mov`: 1080x1920, 30 fps, H.264 (CRF 16, yuv420p, avc1). It stops when the shorter input ends and prints
`matte frames <n>`. For `subject` the scripts folder of $REEL_REEL_DIR (default /home/claude/d4) is searched before
engine/, and subject needs chair_mask.png (see its docstring).
"""
import os, sys, cv2, numpy as np, subprocess
sys.path.insert(0, os.path.join(os.environ.get('REEL_REEL_DIR', '/home/claude/d4'), 'scripts')); sys.path.insert(1, os.path.dirname(os.path.abspath(__file__))); from subject import combined_alpha
v=cv2.VideoCapture('aroll_patched30.mp4'); a=cv2.VideoCapture('alpha_r50.mkv')
ff=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','gray','-s','1080x1920','-r','30','-i','-','-c:v','libx264','-preset','veryfast','-crf','16','-pix_fmt','yuv420p','-tag:v','avc1','deliver/matte.mov'],stdin=subprocess.PIPE)
DY=230; n=0
while True:
    ok,f=v.read(); ok2,al=a.read()
    if not ok or not ok2: break
    m=combined_alpha(f,al[...,0]); out=np.zeros((1920,1080),np.uint8); out[DY:]=(m[:1920-DY]*255).astype(np.uint8)
    ff.stdin.write(out.tobytes()); n+=1
ff.stdin.close(); ff.wait(); print('matte frames',n)
