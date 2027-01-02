# AI with Rakshith — Reel Editing Workflow Guide

One raw talking-head video in, one finished 1080×1920, 60 fps Instagram Reel out. This is the house process for
@AIwithRakshith (Kannada) and aiwithrakshith.global (English), for human editors and AI agents alike.
Full rules: [`skill/aiwithrakshith-kinetic-reel-editor/SKILL.md`](../skill/aiwithrakshith-kinetic-reel-editor/SKILL.md).

Three rules never bend: everything stays inside the Instagram safe zone, **no text, component or effect layer ever
touches his face** (enforced by `engine/face_guard.py`), and nothing in
the reel is AI-generated. Every reel is also delivered at **60 fps HD** and opens with a **unique hook**.

## Flowchart

![Reel workflow: 9 steps with an audit loop](images/workflow_flowchart.png)

Steps 1–7 run once. Step 8 repeats until every check passes, and only then does the reel go out at 60 fps.

## Step by step

1. **Upload.** One raw video (Kannada or English), plus his own B-roll if any.
2. **Understand the video.** Detect the language and transcribe with word timestamps. For Kannada, also translate,
   correcting the English by meaning. Snap keywords to their real onsets and map silences (pauses of 0.35 s or more
   become about 0.22 s). Scan at 10 fps for AI artifacts and fix them.
3. **Research and fact-check.** Use official sources first. Every on-screen fact gets a source in `facts.md`. If the
   voice is slightly off, the screen shows the correct wording.
4. **Gather assets.** B-roll in this order: his own, official product media, then licensed Magnific stock (no AI
   items). Graphics come from stock icons, 3D, mockups, PSDs, templates and fonts. Use a new topic-matched music track
   every video and one SFX per visual event.
5. **Plan the edit (EDL).** Each row: time, spoken word, label, keyword, caption, effect, B-roll, SFX. A new event
   every 0.3–0.5 s, always on a spoken word.
6. **Build.** Matte him out, type headlines behind his head, put one row of items on his chest, then add captions,
   cutaways, effects and the audio mix.
7. **Preview.** Render about 15 key frames with the safe-zone overlay, look at each, fix, then do the full render.
8. **Audit loop.** Check every frame at 12 fps or more. Fix, re-render that range and re-audit until nothing fails.
9. **Deliver.** 60 fps MP4, cover, SRT, Instagram caption, facts, credits, QC report.

### Commands for each step

Run from the repo root; the scripts in `tools/` print their usage with `-h` (except `doctor.py` and `lint_guard.py`, which take no options and run their checks), and `python3 tools/doctor.py` must print READY
first. "Templates" means the job-driven templates (`/temp-N`): those tools read or write a `job.json`. A reel built by hand
has its own render script instead (README, "Engine files").

| Step | Command | What it does |
|---|---|---|
| 2 | `python3 tools/prep_reel.py raw.mp4 asr.json out_dir` | Templates: tightened A-roll, cleaned voice, reel-time `words.json`, and `prep.json` (pauses cut, jump-cut list, face box) |
| 4 | `python3 tools/fetch_media.py <url> <out_dir>` | Official media from a product page, with `sources.csv` and a contact sheet |
| 4 | `python3 tools/magnific_library.py pull` | New machine: the private Magnific/Freepik stock library from Drive into `work/assets`. `build --plan assets/plan.json --max 95` adds licensed downloads (needs `MAGNIFIC_API_KEY`; it stops before the account's download cap and the next run resumes) |
| 5 | `python3 tools/memory.py suggest --energy high` | Next template and hooks not used in the last 5 reels |
| 5 | `python3 tools/hook_preview.py reel.mp4 --out hooks_preview.mp4` | Every hook of `engine/hooks.py` drawn over the 60 fps reel's own frames, one 1.1 s segment each, plus a PNG strip |
| 5 | `python3 tools/script_gen.py --words words.json --islands islands.py --brand global --out plan/` | Hand-built reels: draft plan in `plan/` (`edl.json`, `plan.md`, `captions.srt`, `instagram_caption_draft.txt`) from a Whisper transcript |
| 6 | `python3 tools/make_job.py <reel_dir> plan.json` | Templates: `job.json` from the prep output and a short plan |
| 6 | `python3 tools/broll_face_scan.py <reel_dir>` | Templates: scans every B-roll window in the folder's `plan.json` for faces, black or flash frames and clips that end too early; exit 1 if anything is flagged. Look at the flagged frames: the face detector also fires on server racks and mics |
| 6 | `python3 engine/template_render.py job.json --full out.mp4` | Templates: the 60 fps render, in two halves, joined with the audio mix |
| 8 | `python3 tools/batch_audit.py <reel_dir>` | Templates: `qc_audit.py`, a Whisper check of the final mix, the audio audit and the visual sheets in `qc/`; prints QC PASS or QC FIX |
| 8 | `python3 tools/qc_audit.py reel.mp4 --hook zoom_punch --new-reel --srt captions.srt --cover cover.png --out qc_report.md` | Delivery audit for any reel, hand-built ones included: resolution, 60 fps, codecs, length, file size, loudness and true peak, plus the hook, captions and cover when given (`--new-reel`: the hook is not in the log yet). `--tlog` adds the headline-typing check and `--sheets qc/` the contact sheets. Exit 1 if a check fails |
| 8 | `python3 tools/audio_audit.py <reel_dir>` | Templates: voice, music and SFX measured separately, then the final mix; writes `qc/audio_report.md` and prints AUDIO PASS or AUDIO FIX |
| 8 | `python3 tools/safe_zone_check.py reel.mp4 --fps 12 --out qc/` | Safe-zone contact sheets for any reel |
| 8 | `python3 tools/remix_audio.py <reel_dir>` | Templates, after an audio FIX: rebuilds only the audio and muxes it into `reel.mp4` |
| 9 | `python3 tools/reel_package.py --video reel.mp4 --job job.json --post post.json --title "<title>" --out pkg/` | The five final outputs below, plus the Drive package |
| 9 | `python3 tools/drive_publish.py pkg/` | Uploads the package to the Drive day folder |
| 9 | `python3 tools/log_delivery.py <reel_dir>` | Templates: logs the hook and the reel, so the next reel's audit sees the hook as used |

Options that are not in the commands above (`-h` lists every option of a tool):

| Command | Option | What it does |
|---|---|---|
| `drive_publish.py pkg/` | `--dry-run` | Prints the Drive folder path and the files that would go up; uploads nothing |
| `drive_publish.py --sync-memory` | | Uploads `memory/CONTEXT.md` as the Google Doc "Reel Engine — Memory" (no package needed) |
| `reel_package.py`, `reel_outputs.py` | `--no-4k` | With `--post`, skips the slow 4K 60 fps master |
| `reel_package.py`, `reel_outputs.py` | `--thumb-t SECONDS`, `--thumb IMAGE` | Take the thumbnail from that second of the reel, or use that 1080×1920 image (the defaults differ: see `-h`) |
| `reel_package.py`, `log_delivery.py` | `--date YYYY-MM-DD` | Delivery date, default today; `reel_package.py` uses it for the Drive day folder |
| `prep_reel.py` | `--pad 0.10`, `--gap 0.32` | Seconds of silence kept around each word; a pause is cut once the silence left between two padded words is longer than the gap |
| `fetch_media.py` | `--max 12`, `--minw 700`, `--videos`, `--start N` | Keep at most 12 files, skip media narrower than 700 px, take video links only, number the files from `mN` to add to a folder |
| `safe_zone_check.py` | `--cols 12`, `--rows 6` | Frames per row and rows on each contact sheet |
| `script_gen.py` | `--energy auto\|high\|medium\|calm` | The topic energy, which picks the hook and the music bed (default `auto`: read from the words) |
| `script_gen.py` | `--hook NAME` | Use this opener from `engine/hooks.py` (default: picked by the energy, not one of the last 5) |
| `script_gen.py` | `--business` | Uses the business music bed whatever the energy |
| `script_gen.py` | `--hook-log FILE` | The `hook_log.md` that the last 5 hooks are read from (default: the one in `skill/aiwithrakshith-kinetic-reel-editor/references/`) |
| `script_gen.py` | `--caption-style karaoke\|chip` | The caption style set on every caption chunk in memory (default `karaoke`). None of the files written (`edl.json`, `edl.csv`, `captions.srt`, `plan.md`) uses it yet, so `karaoke` and `chip` write the same files |
| `script_gen.py` | `--lang kn`, `--phrases FILE` | A Kannada video: the plan is built from `phrases.json` (`[[kannada, english, start, end], ...]`, source seconds) instead of `--words`; use it with `--brand kannada`. Each phrase becomes English caption chunks timed to its Kannada span, and the headline label comes from the Kannada phrase |
| `script_gen.py` | `--glossary FILE` | JSON of verified spellings, `{"Juni": "Junie"}`, applied to the captions before the plan is drawn |
| `script_gen.py` | `--interactive` | Walks the headlines in the terminal: Enter keeps one, a new BIG WORD or `label \| BIG WORD` replaces it, `-` drops it. It needs a terminal: if the input ends, the run stops before anything is written |
| `reel_package.py` | `--template N` | The template number (1-16) when there is no `--job` |
| `reel_package.py` | `--caption FILE`, `--qc FILE` | The Instagram caption text file (needed unless `--post` is given), and `qc_report.md`, which is copied into the package and whose table goes into the timeline Doc |
| `log_delivery.py` | `--notes "<text>"` | Free text added to the notes of the `hook_log.md` row and of the content log |
| `log_delivery.py` | `--energy high\|medium\|calm` | The topic-energy column of the `hook_log.md` row (default `high`) |
| `log_delivery.py` | `--brand NAME` | The brand column of the `hook_log.md` row and of the content log (default `aiwithrakshith.global`) |
| `hook_preview.py` | `--seg 66` | Frames drawn per hook (66 = 1.1 s at 60 fps) |
| `hook_preview.py` | `--start 0.25`, `--face 540,760` | The second of the reel where the background frames start, and the face centre X,Y in pixels on the 1080×1920 frame. Only `zoom_punch`, `halftone_iris`, `letterbox_open` and `face_punch` aim at the face, so give the real face position before judging those four |
| `magnific_library.py build` | `--sleep 0.5`, `--allow-ai` | Seconds to wait after each download; also download AI-generated stock (skipped by default) |
| `magnific_library.py upload` | `--max-mb 25` | Splits a theme into several ZIPs so none is larger than this many MB |

### The five final outputs

Every reel, on every template, is finished only when all five exist (`skill/aiwithrakshith-kinetic-reel-editor/SKILL.md`
§12 has the rules; `reel_package.py` or `tools/reel_outputs.py` builds them from `post.json`):

1. Instagram thumbnail, 1080×1920, and its 3:4 profile-grid crop.
2. 4K 60 fps video (2160×3840), next to the 1080p 60 fps file.
3. Short SEO caption, with alt text and a pinned comment.
4. DM reply (`dm_message.txt`) for everyone who comments the keyword.
5. DM document, `.docx` and `.pdf`, with the "AI with Rakshith" watermark on every page (`tools/dm_doc.js`).

## Language rules

| Raw video | Brand | Top headline | Captions | Post caption |
|---|---|---|---|---|
| English | aiwithrakshith.global | English | English, word-synced | English, global hashtags |
| Kannada | @AIwithRakshith | Kanglish: Kannada label + English keyword (`Codex ಈಗ` / **ANDROID STUDIO**) | English, translated and phrase-synced to his lips | Kannada-English mix, Kannada hashtags |

- Headlines are never full sentences. Product names always stay in English spelling.
- Kannada uses Noto Sans Kannada and is revealed per letter cluster, so conjuncts never break.
- Captions are one line of up to 5 words or 30 characters. The spoken word is shown in red. A caption never appears
  early and never covers his face.

## Instagram Reels safe zone (1080×1920)

Every readable element stays inside **x 65–960, y 270–1250**.

| Edge | Keep clear | Instagram UI there |
|---|---|---|
| Top | 270 px (14 %) | Status bar, Reels title, camera |
| Bottom | 670 px (35 %) | Username, follow, caption, audio |
| Left | 65 px (6 %) | Screen edge |
| Right | 120 px + action rail (lower 40 %) | Like, comment, share, save |

- Margins follow Meta's Reels ad guidance. Re-check them when the app's layout changes.
- The profile grid shows a 3:4 crop (y 240–1680), so the cover must read inside it.
- Check any reel with `python3 tools/safe_zone_check.py reel.mp4 --fps 12`.

## Instagram rules checklist

- [ ] Music is licensed for commercial Instagram use. Never commercial songs.
- [ ] Third-party media is official, editorial and credited in the caption.
- [ ] No implied sponsorship. Turn on the Paid Partnership label only for paid posts.
- [ ] Turn on the AI info label if the reel shows AI-generated footage or an AI avatar.
- [ ] Private people's faces, names, numbers, emails, addresses and chats are blurred.
- [ ] Claims are true and match `facts.md`. No clickbait the video doesn't deliver.
- [ ] Comment-to-DM CTAs are fine. Giveaways need written rules.

## Style, timing and sound

- His room stays behind him (darkened 20 %, desaturated 20 %, lightly blurred). Keywords are red #E3121B 3D italic
  Inter Tight. Labels are white italic, 20 px above the word.
- Effects come only from the house library, and every jump cut is hidden by one. Motion is snappy and stepped.
- **Hook:** pick one of the 11 openers in `engine/hooks.py` that wasn't used in the last 5 reels (`hook_log.md`),
  matched to the topic's energy, and log it on delivery.
- Text types at 1 frame per letter and is fully typed at least 0.25 s before any cut.
- Music: news/launch 120–135 BPM trap; tutorial 85–105 lo-fi; story 70–95 cinematic; business 100–118 house.
- The voice always sits on top. Master at −14 LUFS with peaks at or below −1 dBTP. Every graphic has a sound, and the
  reel ends on a hard hit.

## Audit and deliverables

- [ ] 12 fps safe-zone contact sheet clean · [ ] face clear · [ ] headlines typed ≥ 0.25 s before cuts
- [ ] captions synced · [ ] facts match · [ ] jump cuts hidden · [ ] −14 LUFS, ≤ −1 dBTP · [ ] flash open, hard end

| File | What it is |
|---|---|
| `final_reel_60fps.mp4` | 1080×1920, 60 fps, H.264 CRF 17, AAC 320k |
| `cover.png` | Reads inside the 3:4 grid crop |
| `contact.png` | Safe-zone contact sheet |
| `captions.srt` | English captions with timings |
| `instagram_post.txt` | 4-line caption + 5 lowercase hashtags, credits, label reminders |
| `facts.md`, `credits.csv` | Sources and licences |
| `qc_report.md` | Checks, fixes, deviations |

**Instagram caption format:** exactly 4 lines (hook, what it is, why it matters, CTA + source credit), then
5 lowercase hashtags ending with `#aiwithrakshith`.
