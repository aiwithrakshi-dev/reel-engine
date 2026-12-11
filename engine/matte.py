"""Person matte for a clip: run the RVM (Robust Video Matting) resnet50 ONNX model over every frame and write the alpha.

  python3 engine/matte.py <model.onnx> <input video> <output.mkv> [max_frames]

A hand-run script with no functions, so it runs when imported. The model is the rvm_resnet50_fp32.onnx that setup.sh
downloads to work/models/ (or $REEL_MODELS). Frames are read with OpenCV and fed to the model as they are, so the
input must already be 1080x1920 (portrait): the alpha goes to ffmpeg as raw 8-bit gray 1080x1920 at 30 fps and is
stored as FFV1, and a frame of any other size would not line up. The model's four recurrent states (zeros to start)
are carried from frame to frame with downsample_ratio 0.25, and only its alpha output is kept. CPU only, 2 threads;
max_frames stops early. Prints the frame count and the mean seconds per frame every 50 frames and again at the end.
The render scripts read the result as alpha_r50.mkv, and subject.combined_alpha adds the chair to it.
"""
import onnxruntime as ort, numpy as np, cv2, subprocess, sys, time
model=sys.argv[1]; inp=sys.argv[2]; outp=sys.argv[3]; limit=int(sys.argv[4]) if len(sys.argv)>4 else 10**9
so=ort.SessionOptions(); so.intra_op_num_threads=2
sess=ort.InferenceSession(model,so,providers=['CPUExecutionProvider'])
cap=cv2.VideoCapture(inp); W,H=1080,1920
rec=[np.zeros((1,1,1,1),np.float32)]*4; dr=np.array([0.25],np.float32)
ff=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','gray','-s',f'{W}x{H}','-r','30','-i','-','-c:v','ffv1','-pix_fmt','gray',outp],stdin=subprocess.PIPE)
n=0;t0=time.time()
while n<limit:
    ok,f=cap.read()
    if not ok: break
    src=(cv2.cvtColor(f,cv2.COLOR_BGR2RGB).astype(np.float32)/255).transpose(2,0,1)[None]
    fgr,pha,*rec=sess.run(None,{'src':src,'r1i':rec[0],'r2i':rec[1],'r3i':rec[2],'r4i':rec[3],'downsample_ratio':dr})
    ff.stdin.write((pha[0,0]*255+0.5).clip(0,255).astype(np.uint8).tobytes()); n+=1
    if n%50==0: print(n, (time.time()-t0)/n, flush=True)
ff.stdin.close(); ff.wait(); print('frames',n,'sec/frame',(time.time()-t0)/max(n,1))
