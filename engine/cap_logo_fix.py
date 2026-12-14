# Day-4 cap artifact: the AI crown intermittently grows a big white logo. Detect bright, unsaturated pixels on the
# crown (inside the person matte, above the red brim, away from the white piping) and inpaint them crown-grey.
"""Usage: python3 engine/cap_logo_fix.py source.mp4 alpha.mkv out.mp4

Runs fix() on every frame of the A-roll `source.mp4` (1080x1920, 30 fps) with the first channel of the matching person-alpha
video `alpha.mkv`, and writes the repaired frames to `out.mp4` (x264 veryfast, CRF 12, yuv420p, no audio). It stops at the shorter of
the two videos, writes the logo pixel count of every frame to `out.mp4.log.json` and prints how many frames it read and how many
had a count of 250 or more (that 250 is fixed here, not the `thr` of fix())."""
from __future__ import annotations
import cv2, numpy as np, subprocess, json, sys
def fix(f: np.ndarray, al: np.ndarray, thr: int = 250) -> tuple[np.ndarray, int]:
    """Paint over the white logo on the cap crown of one frame. `f` is a BGR uint8 1080x1920 frame and `al` the person's alpha (uint8,
    above 140 counts as the person). Only the box y 380-700, x 250-800 is looked at. In each column the crown runs from 3 px below the
    top of the matte to 9 px above the first red pixel under it (80 px below the top when the column has no red, up to the box edge);
    in it the logo is every bright (V above 120), unsaturated (S below 80) pixel more than 16 px from the red, in blobs of at least 60 px.

    Returns (frame, n) with n the logo pixel count. The frame is returned unchanged (the same object) when n is below `thr`, or when
    fewer than 200 dark crown pixels (V below 110) are left to take the crown colour from. Otherwise it is a copy in which the logo, grown
    by 5x5 and blurred with sigma 2, is replaced by the median colour of those dark pixels plus 15 % of the local luminance detail."""
    hsv=cv2.cvtColor(f,cv2.COLOR_BGR2HSV); h,s,v=[hsv[...,i].astype(int) for i in range(3)]
    A=al>140
    y0,y1,x0,x1=380,700,250,800
    sub=(slice(y0,y1),slice(x0,x1))
    red=(((h<9)|(h>168))&(s>90)&(v>70))[sub]
    a=A[sub]
    crown=np.zeros_like(a)
    for x in range(a.shape[1]):
        col=np.where(a[:,x])[0]
        if len(col)==0: continue
        t=col[0]; rr=np.where(red[t:,x])[0]
        b=t+rr[0]-9 if len(rr) else min(a.shape[0],t+80)
        if b>t+3: crown[t+3:b,x]=True
    dist=cv2.distanceTransform((~red).astype(np.uint8),cv2.DIST_L2,3)
    logo=crown&(v[sub]>120)&(s[sub]<80)&(dist>16)
    nl,lab,st,_=cv2.connectedComponentsWithStats(logo.astype(np.uint8))
    keep=np.zeros_like(logo)
    for k in range(1,nl):
        if st[k,4]>=60: keep|=lab==k
    n=int(keep.sum())
    if n<thr: return f,n
    body=crown&~cv2.dilate(keep.astype(np.uint8),np.ones((9,9),np.uint8)).astype(bool)&(v[sub]<110)
    if body.sum()<200: return f,n
    fs=f[sub].astype(np.float32); base=np.median(fs[body],axis=0)
    m=cv2.GaussianBlur(cv2.dilate(keep.astype(np.uint8),np.ones((5,5),np.uint8)).astype(np.float32),(0,0),2.0)[...,None]
    lum=fs.mean(2,keepdims=True); tex=(lum-cv2.GaussianBlur(lum,(0,0),3)[...,None])*0.15
    rep=base[None,None,:]+tex
    out=f.copy(); out[sub]=np.clip(fs*(1-m)+rep*m,0,255).astype(np.uint8)
    return out,n
if __name__=='__main__':
    src,alp,out=sys.argv[1],sys.argv[2],sys.argv[3]
    v=cv2.VideoCapture(src); a=cv2.VideoCapture(alp); log=[]
    ff=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1080x1920','-r','30','-i','-','-c:v','libx264','-preset','veryfast','-crf','12','-pix_fmt','yuv420p',out],stdin=subprocess.PIPE)
    i=0
    while True:
        ok,f=v.read(); ok2,al=a.read()
        if not ok or not ok2: break
        g,n=fix(f,al[...,0]); log.append(n); ff.stdin.write(g.tobytes()); i+=1
    ff.stdin.close(); ff.wait()
    with open(out+'.log.json','w') as lf: json.dump(log,lf)
    print('frames',i,'fixed',sum(1 for n in log if n>=250))
