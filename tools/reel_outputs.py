"""Final outputs for EVERY reel, every template (Rakshith, 22 Nov 2026):

  1. Instagram thumbnail      <slug>_thumbnail.jpg (1080x1920) + <slug>_thumbnail_grid.jpg (3:4 profile-grid crop)
  2. 4K 60 fps video          <slug>_4k_60fps.mp4  (2160x3840, 60 fps, H.264 High 5.2, AAC 320k) + the 1080p 60 fps master
  3. Instagram caption        caption.txt — short and SEO-friendly (main keyword in the first line, <= 125 chars before "more",
                              comment-keyword CTA, 3-5 lowercase hashtags ending #aiwithrakshith) + alt text + pinned comment
  4. Instagram DM             dm_message.txt — the reply he sends to everyone who comments the keyword
  5. DM document              <slug>_dm_<doc>.docx + .pdf — the promised checklist/guide, full explanation, "AI with Rakshith"
                              watermark on every page (tools/dm_doc.js)

  python3 tools/reel_outputs.py --video final.mp4 --post post.json --out pkg/ [--thumb cover.png | --thumb-t 2.4] [--no-4k]

post.json:
  { "slug": "day24_gemini4", "keyword": "MODEL", "seo_keywords": ["Gemini 4"],
    "caption": ["hook line with the main keyword", "one fact", "Comment MODEL ... CTA"], "hashtags": ["#gemini4", ...],
    "alt_text": "...", "pinned_comment": "...", "dm_message": "... {link} ...",
    "thumb_title": "optional cover title (templates without an on-screen headline)", "thumb_sub": "optional line",
    "dm_doc": { ...spec for tools/dm_doc.js..., "watermark": "optional one-line text for the page watermark (default: AI with Rakshith)" } }
seo_keywords: the main search keyword(s); the first caption line must contain one. Without it the check falls back to
the line's own first word, which always passes, so set it on every post.
"""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys
from collections.abc import Callable, Iterable
from typing import Any, NoReturn
from PIL import Image, ImageDraw, ImageFont
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..', 'engine'))
from paths import font_path


def sh(cmd: list[str]) -> None:
    """Run an external program (ffmpeg, node, soffice); a non-zero exit raises CalledProcessError."""
    subprocess.run(cmd, check=True)


def thumbnail(video: str, out_jpg: str, out_grid: str, t: float | None = None, src: str | None = None) -> None:
    """Write the 1080x1920 cover JPEG to out_jpg: the image file src when one is given (--thumb), else the frame of video
    at t seconds (exits with one line when the reel is shorter than t). out_grid gets the 1080x1440 crop from y 240 that Instagram shows in the
    3:4 profile grid."""
    def read(cmd: list[str]) -> None:
        """Run the ffmpeg command that reads the cover's source: a --thumb that is not an image, or a --video that is not a video, ended in a CalledProcessError traceback."""
        try: sh(cmd)
        except subprocess.CalledProcessError: sys.exit(f"ffmpeg could not make the cover from {src or video} (its message is above): is it {'an image' if src else 'a video'} ffmpeg can read?")
    if src: read(['ffmpeg', '-v', 'error', '-y', '-i', src, '-q:v', '2', out_jpg])
    else:
        if os.path.exists(out_jpg): os.remove(out_jpg)   # ffmpeg writes nothing for a time past the end: a cover left by an earlier run must not pass for this one
        read(['ffmpeg', '-v', 'error', '-y', '-ss', str(t), '-i', video, '-frames:v', '1', '-q:v', '2', out_jpg])
        if not os.path.exists(out_jpg): sys.exit(f'no frame at {t} s in {video}: --thumb-t is past the end of the reel')   # was a CalledProcessError from the crop step
    try:
        with Image.open(out_jpg) as im: cw, ch = im.size
    except OSError: cw = ch = None   # not an image Pillow can read: ffmpeg's crop below has the say
    if cw is not None and ch is not None and (cw < 1080 or ch < 1440):   # a 720x1280 reel (or cover) ended in a CalledProcessError from the crop, with --out already made
        os.remove(out_jpg); sys.exit(f"the cover from {src or video} is {cw}x{ch}: the 1080x1440 profile-grid crop needs at least that much (the cover is 1080x1920)")
    sh(['ffmpeg', '-v', 'error', '-y', '-i', out_jpg, '-vf', 'crop=1080:1440:0:240', '-q:v', '2', out_grid])


def title_overlay(jpg: str, title: str, sub: str | None = None, grid: str | None = None, y: int = 250, serif: bool = True) -> None:
    """Cover title above the cap for templates that keep the talking head clean (e.g. /temp-2): white type with a soft
    shadow, centred on the safe-zone centre line x 512, kept inside y 250-460 so the face and the 3:4 grid crop stay clear.
    A title wider than 860 px is set smaller, 6 px at a time; one that still does not fit at 6 px (hundreds of characters) ends the run
    with a one-line message and leaves `jpg` as it was."""
    from PIL import ImageFilter
    im = Image.open(jpg).convert('RGBA'); lay = Image.new('RGBA', im.size, (0, 0, 0, 0)); sh = Image.new('RGBA', im.size, (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(lay), ImageDraw.Draw(sh)
    def F(name: str, size: float, w: int) -> ImageFont.FreeTypeFont:
        """The font file `name` at `size` px, set to variable-font weight `w` where the font has a weight axis (a static font is used as it is)."""
        f = ImageFont.truetype(font_path(name), size)
        try: f.set_variation_by_axes([w])
        except Exception: pass
        return f
    fa = F('PlayfairDisplay-Italic%5Bwght%5D.ttf' if serif else 'InterTight%5Bwght%5D.ttf', 132, 600 if serif else 900)
    while d.textlength(title, font=fa) > 860:
        # the size drops 6 px a step (132, 126 ... 6), and the next one would be 0: Pillow then raised "font size must be greater than 0, not 0" for a title of about 200 characters or more
        if fa.size <= 6: sys.exit(f'thumb_title is too long for the cover ({len(title)} characters): it does not fit in 860 px even at 6 px, so shorten it')
        fa = F('PlayfairDisplay-Italic%5Bwght%5D.ttf' if serif else 'InterTight%5Bwght%5D.ttf', fa.size - 6, 600 if serif else 900)
    rows = [(title, fa, y)] + ([(sub, F('Inter%5Bopsz,wght%5D.ttf', 46, 600), y + fa.size + 16)] if sub else [])
    for t, f, yy in rows:
        w = d.textlength(t, font=f); ds.text((512 - w / 2 + 3, yy + 6), t, font=f, fill=(0, 0, 0, 160)); d.text((512 - w / 2, yy), t, font=f, fill=(255, 255, 255, 255))
    out = Image.alpha_composite(Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(6))), lay).convert('RGB')
    out.save(jpg, quality=92)
    if grid: out.crop((0, 240, 1080, 1680)).save(grid, quality=92)


def master_4k(video: str, out: str) -> str:
    """2160x3840 60 fps master. The engine renders at 1080x1920 and the A-roll is 1080p, so this is a Lanczos upscale with
    light sharpening (sharper type and graphics after Instagram's re-encode); it is not new detail."""
    sh(['ffmpeg', '-v', 'error', '-y', '-i', video, '-vf', 'scale=2160:3840:flags=lanczos,unsharp=5:5:0.6:5:5:0.0,fps=60',
        '-c:v', 'libx264', '-profile:v', 'high', '-level:v', '5.2', '-preset', 'veryfast', '-crf', '16', '-maxrate', '90M', '-bufsize', '180M',
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '320k', '-ar', '48000', '-movflags', '+faststart', out])
    p = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,r_frame_rate',
                        '-of', 'csv=p=0', out], capture_output=True, text=True).stdout.strip()
    if not p.startswith('2160,3840,60/1'):   # not an assert: python -O drops those, and a bare assert names no file
        sys.exit(f'the 4K master {out} is {p or "not readable by ffprobe"} (width,height,frame rate); it should be 2160,3840,60/1')
    return p


def caption_checks(post: dict[str, Any]) -> list[tuple[str, bool]]:
    """The Instagram caption rules as a list of (label, passed) pairs, in the order outputs_report.md prints them. Expects
    a post that post_problems() has already accepted: caption and hashtags non-empty lists of strings."""
    lines = post['caption']; tags = post['hashtags']; first = lines[0]; kw = post.get('keyword', '')
    return [('first line <= 125 chars (shows before "more")', len(first) <= 125),
            ('main keyword in the first line', any(k.lower() in first.lower() for k in post.get('seo_keywords', [first.split()[0]]))),
            ('2-4 short lines (minimum caption)', 2 <= len(lines) <= 4),
            ('CTA uses the comment keyword', bool(kw) and kw in lines[-1]),
            ('3-5 hashtags, lowercase', 3 <= len(tags) <= 5 and all(t == t.lower() and t.startswith('#') for t in tags)),
            ('ends with #aiwithrakshith', tags[-1] == '#aiwithrakshith'),
            ('alt text present (SEO)', len(post.get('alt_text', '')) >= 40)]


# keys both tools read from post.json; reel_package.py also needs "keyword", reel_outputs.py "slug"
POST_KEYS = ('caption', 'hashtags', 'alt_text', 'pinned_comment', 'dm_message')


def post_problems(post: Any, need: Iterable[str] = POST_KEYS) -> list[str]:
    """What in post.json would stop or spoil the package, found before any file is built. A missing key used to stop
    reel_package.py with a KeyError after the 4K master; a caption written as one string was joined letter by letter,
    and seo_keywords written as one string passed the keyword check on any single letter of it."""
    if not isinstance(post, dict): return ['it is not a JSON object']
    probs = [f'no "{k}"' for k in need if k not in post]
    strings = lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)
    if 'caption' in post and not (strings(post['caption']) and post['caption']): probs.append('"caption" must be a list of lines (strings)')
    # caption_checks splits the first line: a blank one was an IndexError there, after the thumbnail and the 4K master
    elif 'caption' in post and not post['caption'][0].strip(): probs.append('the first "caption" line is blank: it is what shows before "more"')
    if 'hashtags' in post and not (strings(post['hashtags']) and post['hashtags']): probs.append('"hashtags" must be a list of strings')
    if 'seo_keywords' in post and not strings(post['seo_keywords']): probs.append('"seo_keywords" must be a list of strings')
    # "" is in every line (`'' in text`), so a blank keyword made the "main keyword in the first line" check pass for any caption
    elif 'seo_keywords' in post and not all(k.strip() for k in post['seo_keywords']): probs.append('"seo_keywords" cannot hold a blank keyword: it would match any first line')
    if 'dm_doc' in post and not (isinstance(post['dm_doc'], dict) and 'title' in post['dm_doc']): probs.append('"dm_doc" needs a "title"')
    # these are joined, searched, measured and used in file names later: a number or a list in one of them was a TypeError after the
    # thumbnail (and the 4K master) were made, and a slug such as "../x" wrote the files outside --out
    probs += [f'"{k}" must be text' for k in ('slug', 'keyword', 'alt_text', 'pinned_comment', 'dm_message') if k in post and not isinstance(post[k], str)]
    probs += [f'"{k}" must be text' for k in ('thumb_title', 'thumb_sub') if post.get(k) is not None and not isinstance(post[k], str)]
    if isinstance(post.get('dm_doc'), dict) and not isinstance(post['dm_doc'].get('title', ''), str): probs.append('"dm_doc" title must be text')
    # title_overlay and watermark_png set these in one line of Pillow type, and Pillow refuses a line break ("can't measure length of
    # multiline text"); a watermark that is not text ended in a TypeError. Both came after the cover (and the 4K master) were made.
    probs += [f'"{k}" cannot hold a line break: the cover type is set as one line' for k in ('thumb_title', 'thumb_sub') if isinstance(post.get(k), str) and '\n' in post[k]]
    if isinstance(post.get('dm_doc'), dict) and 'watermark' in post['dm_doc']:
        wm = post['dm_doc']['watermark']
        if not isinstance(wm, str): probs.append('"dm_doc" watermark must be text')
        elif '\n' in wm: probs.append('"dm_doc" watermark cannot hold a line break: it is set as one line')
    if isinstance(post.get('slug'), str) and (not post['slug'].strip() or re.search(r'[/\\]', post['slug'])): probs.append('"slug" names the output files: it cannot be empty or contain / or \\')
    return probs


def read_post(path: str, need: Iterable[str], error: Callable[[str], NoReturn]) -> dict[str, Any]:
    """post.json, or error(message) (argparse's ap.error) when it cannot be read or post_problems() finds anything."""
    try:
        with open(path, encoding='utf-8') as f: post = json.load(f)
    except ValueError as e: error(f'{path} is not valid JSON: {e}')
    probs = post_problems(post, need)
    if probs: error(f'{path}: ' + '; '.join(probs))
    return post


def watermark_png(path: str, text: str = 'AI with Rakshith') -> None:
    """Save the 1600x1600 transparent PNG that tools/dm_doc.js puts behind every page of the DM document: the text in
    Inter Tight at weight 800, red at about 12% opacity, turned 35 degrees."""
    S = 1600; im = Image.new('RGBA', (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    f = ImageFont.truetype(font_path('InterTight%5Bwght%5D.ttf'), 150)
    try: f.set_variation_by_axes([800])
    except Exception: pass
    w = d.textlength(text, font=f); d.text(((S - w) / 2, S / 2 - 90), text, font=f, fill=(227, 18, 27, 30))
    im.rotate(35, resample=Image.BICUBIC).save(path)


def dm_doc_name(title: str) -> str:
    """File-name stem for the DM document, cut like reel_package.slugify but at 40 characters: a-z / 0-9 runs joined by '_', never ending
    in '_', and 'doc' for a title with no a-z/0-9 (all Kannada), not ''."""
    return re.sub(r'[^a-z0-9]+', '_', title.lower()).strip('_')[:40].rstrip('_') or 'doc'


def dm_doc(spec: dict[str, Any], out_base: str, workdir: str) -> tuple[str, str]:
    """Build the DM document from the post.json "dm_doc" spec: tools/dm_doc.js writes out_base.docx, the folder entries are
    removed from that archive (zip's exit status is ignored: it is 12 when there is nothing to remove), and LibreOffice
    converts it to out_base.pdf. The watermark PNG and the spec JSON go through workdir and are deleted again, also when
    a step fails (they used to stay in the package folder). The spec is written as UTF-8, which is how dm_doc.js reads it.
    Returns (docx_path, pdf_path)."""
    wm = os.path.join(workdir, 'watermark.png'); js = os.path.join(workdir, 'dm_spec.json')
    try:
        watermark_png(wm, spec.get('watermark', 'AI with Rakshith'))
        with open(js, 'w', encoding='utf-8') as f: json.dump(spec, f, ensure_ascii=False)   # Kannada text: not the platform's encoding
        sh(['node', os.path.join(HERE, 'dm_doc.js'), js, wm, out_base + '.docx'])
        subprocess.run(['zip', '-d', out_base + '.docx', '*/'], capture_output=True)
        sh(['soffice', '--headless', '--convert-to', 'pdf', '--outdir', os.path.dirname(out_base) or '.', out_base + '.docx'])
    finally:
        for tmp in (wm, js):
            if os.path.exists(tmp): os.remove(tmp)
    return out_base + '.docx', out_base + '.pdf'


def missing_tools(post: dict[str, Any], no_4k: bool = False) -> list[str]:
    """Names of the programs this run needs that are not on the PATH: ffmpeg always, ffprobe unless the 4K master is skipped
    (it checks the file it wrote), and node, zip and soffice when the post has a DM document."""
    need = ['ffmpeg'] + ([] if no_4k else ['ffprobe']) + (['node', 'zip', 'soffice'] if post.get('dm_doc') else [])
    return [t for t in need if not shutil.which(t)]


def thumb_second(s: str) -> float:
    """argparse type for --thumb-t: a time in seconds from the start of the reel, 0 or more. nan and inf used to go to ffmpeg's -ss as they were
    typed and end in a CalledProcessError traceback after --out was made, and a negative time quietly gave the first frame. A non-number is argparse's own error."""
    t = float(s)
    if not 0 <= t < float('inf'): raise argparse.ArgumentTypeError(f'{s} s: --thumb-t is a time in seconds from the start of the reel, 0 or more')
    return t


def main() -> None:
    """Make the Instagram outputs for one reel from post.json into --out: the cover (+ grid crop, with the title overlay when the post has one), the
    1080p copy and the 4K master (unless --no-4k), caption.txt, dm_message.txt, the DM document, and outputs_report.md. Exits 1 when a caption
    check fails."""
    ap = argparse.ArgumentParser(); ap.add_argument('--video', required=True, help='the finished 1080x1920 60 fps reel (MP4)')
    ap.add_argument('--post', required=True, help='post.json: slug, keyword, SEO keywords, caption, alt text, pinned comment, DM message and DM document spec')
    ap.add_argument('--out', required=True, help='folder to write the outputs into')
    ap.add_argument('--thumb', help='cover image to use as the thumbnail instead of a frame of the reel')
    ap.add_argument('--thumb-t', type=thumb_second, default=2.0, help='second of the reel to take the thumbnail frame from (default 2.0)')
    ap.add_argument('--no-4k', action='store_true', help='skip the 4K 60 fps master (it is the slow step)'); a = ap.parse_args()
    # a mistyped path used to make --out and then end in a CalledProcessError traceback from ffmpeg
    missing = [f'--{k} {p}' for k, p in (('video', a.video), ('post', a.post), ('thumb', a.thumb)) if p and not os.path.isfile(p)]
    if missing: ap.error('file not found: ' + ', '.join(missing))
    post = read_post(a.post, ('slug',) + POST_KEYS, ap.error)
    gone = missing_tools(post, a.no_4k)   # before --out is made: a missing ffmpeg / node / soffice used to be a traceback that left a half-built folder
    if gone: ap.error(f"{', '.join(gone)} not installed or not on PATH: run tools/doctor.py to see what is missing")
    try: os.makedirs(a.out, exist_ok=True)   # a file where the folder should be (or in its path) used to end in a FileExistsError / NotADirectoryError traceback
    except OSError as e: ap.error(f"--out {a.out!r} is not a folder I can write into ({e.strerror}): give a folder name")
    slug = post['slug']; res = {}
    th, tg = (os.path.join(a.out, f'{slug}_thumbnail.jpg'), os.path.join(a.out, f'{slug}_thumbnail_grid.jpg'))
    thumbnail(a.video, th, tg, a.thumb_t, a.thumb); res['thumbnail'] = th
    if post.get('thumb_title'): title_overlay(th, post['thumb_title'], post.get('thumb_sub'), tg)
    v1080 = os.path.join(a.out, f'{slug}_1080p_60fps.mp4')
    if os.path.abspath(a.video) != os.path.abspath(v1080): shutil.copy(a.video, v1080)
    res['video_1080p'] = v1080
    if not a.no_4k: v4k = os.path.join(a.out, f'{slug}_4k_60fps.mp4'); master_4k(a.video, v4k); res['video_4k'] = v4k
    cap = '\n'.join(post['caption']) + '\n\n' + ' '.join(post['hashtags'])
    extra = f"\n\n---\nAlt text (Advanced settings > Accessibility):\n{post['alt_text']}\n\nPinned comment:\n{post['pinned_comment']}\n"
    with open(os.path.join(a.out, 'caption.txt'), 'w', encoding='utf-8') as f: f.write(cap + extra)
    res['caption'] = cap
    with open(os.path.join(a.out, 'dm_message.txt'), 'w', encoding='utf-8') as f: f.write(post['dm_message'] + '\n')
    if post.get('dm_doc'):
        res['dm_doc'] = dm_doc(post['dm_doc'], os.path.join(a.out, f"{slug}_dm_{dm_doc_name(post['dm_doc']['title'])}"), a.out)
    checks = caption_checks(post)
    rep = '# Instagram outputs\n\n| Check | Result |\n|---|---|\n' + ''.join(f"| {k} | {'PASS' if v else 'FIX'} |\n" for k, v in checks)
    with open(os.path.join(a.out, 'outputs_report.md'), 'w', encoding='utf-8') as f: f.write(rep)
    print(rep); print(json.dumps(res, indent=1))
    if not all(v for _, v in checks): sys.exit(1)


if __name__ == '__main__':
    main()
