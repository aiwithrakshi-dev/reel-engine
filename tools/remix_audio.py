#!/usr/bin/env python3
"""Re-mix only the audio of a rendered reel (after an audio-audit FIX) without re-rendering the picture.

  python3 tools/remix_audio.py <reel_dir>      -> rebuilds the mix from job.json, muxes it into reel.mp4 (-c:v copy)
"""
import sys, os, json, subprocess, shutil
if len(sys.argv) == 2 and sys.argv[1] in ('-h', '--help'): print(__doc__); sys.exit(0)   # asking for help is not an error: the usage goes to stdout, exit 0
if len(sys.argv) < 2 or sys.argv[1].startswith('-'): sys.exit(__doc__)   # no reel folder given: show the usage above
missing = [os.path.join(sys.argv[1], f) for f in ('job.json', 'reel.mp4') if not os.path.isfile(os.path.join(sys.argv[1], f))]
if missing: sys.exit(f"{' and '.join(missing)} not found: <reel_dir> is the folder with the rendered reel.mp4 and its job.json")
if not shutil.which('ffmpeg'): sys.exit('ffmpeg is not installed or not on PATH: run tools/doctor.py to see what is missing')   # build_audio needs it too
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..', 'engine'))
from template_render import build_audio
from templates import TEMPLATES
rd = os.path.abspath(sys.argv[1]); os.chdir(rd)
try:
    with open('job.json', encoding='utf-8') as f: job = json.load(f)
except ValueError as e: sys.exit(f'{rd}/job.json is not valid JSON ({e}): reel.mp4 was not changed')
# the template number picks the audio recipe: check it before the mix is built (was a bare KeyError)
tn = job.get('template') if isinstance(job, dict) else None
try: spec = TEMPLATES[int(tn)]
except (KeyError, ValueError, TypeError):
    sys.exit(f"{rd}/job.json needs a template that is one of {', '.join(map(str, sorted(TEMPLATES)))} (got {tn!r}): reel.mp4 was not changed")
lack = [k for k in ('duration', 'vo', 'music') if k not in job]   # build_audio reads these three unconditionally (was a bare KeyError, after the template check)
if lack: sys.exit(f"{rd}/job.json has no {', '.join(lack)}: give the job.json the reel was rendered from (reel.mp4 was not changed)")
# build_audio sizes the SFX bed from duration and hands vo and music to ffmpeg: a text, null, negative or infinite duration and a vo or music that is not a file name were a traceback
dur = job['duration']
if isinstance(dur, bool) or not isinstance(dur, (int, float)) or not 0 < dur < float('inf'):
    sys.exit(f"{rd}/job.json: duration must be the reel's length in seconds, a number above 0 (got {dur!r}): reel.mp4 was not changed")
for k in ('vo', 'music'):
    if not isinstance(job[k], str): sys.exit(f"{rd}/job.json: {k} must be the file name of the {'voice' if k == 'vo' else 'music'} (got {job[k]!r}): reel.mp4 was not changed")
try:   # build_audio imports both after the checks above and before it writes anything: a missing one was a ModuleNotFoundError traceback
    import soundfile, pyloudnorm
except ImportError as e: sys.exit(f'remix_audio.py needs soundfile and pyloudnorm ({e}): pip install -r requirements.txt, or run tools/doctor.py to see what is missing (reel.mp4 was not changed)')
try:
    try: build_audio(job, spec, 'remix.wav')
    except subprocess.CalledProcessError: sys.exit("ffmpeg could not mix the vo and music named in job.json (its message is above): reel.mp4 was not changed")
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', 'reel.mp4', '-i', 'remix.wav', '-map', '0:v', '-map', '1:a', '-c:v', 'copy',
                    '-c:a', 'aac', '-b:a', '320k', '-ar', '48000', '-shortest', '-movflags', '+faststart', 'reel_remix.mp4'], check=True)
    os.replace('reel_remix.mp4', 'reel.mp4')
except subprocess.CalledProcessError: sys.exit('ffmpeg could not mux the new mix into reel.mp4 (its message is above): reel.mp4 was not changed')
finally:   # a failed run used to leave remix.wav (and a half-written reel_remix.mp4) in the reel folder; build_audio's own scratch files go too
    for tmp in ('remix.wav', 'remix.wav.sfx.wav', 'remix.wav.fix.wav', 'reel_remix.mp4'):
        if os.path.exists(tmp): os.remove(tmp)
print('remixed', rd)
