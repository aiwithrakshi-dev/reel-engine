#!/usr/bin/env python3
"""Reel memory: what every LLM/agent reads before editing, so each run starts smarter than the last.

  memory/content_log.json   every delivered reel (date, brand, language, template, hook, title, duration, headlines, notes, and the Drive
                            links when drive_publish.py logged it; a `qc` value is kept if a manifest has one, but no tool writes one yet)
  memory/lessons.md         hand-kept corrections from Rakshith (never auto-deleted)
  memory/CONTEXT.md         generated digest = rules + recent reels + blocked hooks + template rotation + lessons

  python3 tools/memory.py context                   # rebuild CONTEXT.md (agents read this FIRST)
  python3 tools/memory.py suggest --energy high     # template + hook to use next (not in the last 5)
  python3 tools/memory.py log pkg/manifest.json     # add a delivered reel (drive_publish.py does this for you)
  python3 tools/memory.py lesson "text"             # add a lesson
"""
from __future__ import annotations
import os, sys, json, argparse, datetime
from collections.abc import Iterable
from typing import Any
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..')); MEM = os.path.join(ROOT, 'memory')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
LOG, LESSONS, CTX = (os.path.join(MEM, f) for f in ('content_log.json', 'lessons.md', 'CONTEXT.md'))


def load() -> dict[str, Any]:
    """The reel log, {'reels': [...]} newest first: empty when memory/content_log.json does not exist yet, and an exit
    with a message when it exists but is not valid JSON or is not that shape."""
    # only a missing log is an empty one: a broken one (a merge conflict, a half-written file) used to read as empty too,
    # so the next log_reel saved one reel over the whole history and suggest() blocked no hooks
    if not os.path.exists(LOG): return {'reels': []}
    try:
        with open(LOG, encoding='utf-8') as f: d = json.load(f)
    except ValueError as e: sys.exit(f'{LOG} cannot be read ({e}): fix it first (nothing was changed)')
    # [] or {} (a hand edit, a bad merge) used to end in a TypeError or KeyError traceback in whatever command came next
    reels = d.get('reels') if isinstance(d, dict) else None
    if not (isinstance(reels, list) and all(isinstance(r, dict) for r in reels)):
        sys.exit(f'{LOG} must hold {{"reels": [...]}} with one object per reel: fix it first (nothing was changed)')
    return d


def save(d: dict[str, Any]) -> None:
    """Write the reel log back to memory/content_log.json (UTF-8, Kannada kept as it is), creating memory/ if needed."""
    os.makedirs(MEM, exist_ok=True)
    with open(LOG, 'w', encoding='utf-8') as f: json.dump(d, f, indent=1, ensure_ascii=False)


def log_reel(man: dict[str, Any] | str) -> None:
    """Add one delivered reel to the log. `man` is a manifest dict or the path of a manifest.json. Only the fields the
    log keeps are stored, a reel with the same (date, title) is replaced rather than duplicated, and the log is
    re-sorted newest first by date."""
    if isinstance(man, str):
        with open(man, encoding='utf-8') as f: man = json.load(f)
    d = load(); key = (man.get('date'), man.get('title'))
    d['reels'] = [r for r in d['reels'] if (r.get('date'), r.get('title')) != key]
    d['reels'].insert(0, {k: man.get(k) for k in ('date', 'title', 'brand', 'lang', 'template', 'hook', 'duration', 'drive', 'qc', 'notes', 'headlines')})
    d['reels'].sort(key=lambda r: r.get('date') or '', reverse=True); save(d)


def recent_hooks(n: int = 5) -> list[str]:
    """Hook names of the n newest logged reels, newest first; a reel with no hook recorded is skipped, so there can be fewer than n."""
    return [r.get('hook') for r in load()['reels'][:n] if r.get('hook')]


def suggest(energy: str = 'high', recent: Iterable[str] | None = None) -> dict[str, list[int] | list[str]]:
    """What to use for the next reel, as {'templates': [up to 3 template numbers], 'hooks': [up to 4 names], 'blocked_hooks': [names]}.
    Hooks are those of the asked energy ('high', 'medium', 'calm' or 'any') that are not in `recent` (default: the last 5
    logged reels); if none is free, any unblocked hook. Templates are those of that energy or 'medium', least used in
    the last 6 reels first."""
    from hooks import HOOKS
    from templates import TEMPLATES
    reels = load()['reels']; blocked = set(recent_hooks(5)) if recent is None else set(recent)
    hooks = [h for h, v in HOOKS.items() if h not in blocked and (v[2] == energy or energy == 'any')] or [h for h in HOOKS if h not in blocked]
    used_t = [r.get('template') for r in reels[:6]]
    temps = sorted((t for t in TEMPLATES if TEMPLATES[t]['energy'] in (energy, 'medium') or energy == 'any'), key=lambda t: (used_t.count(t), t))
    return dict(templates=temps[:3], hooks=hooks[:4], blocked_hooks=sorted(blocked))


def cell(v: object) -> str:
    """`v` as the text of one markdown table cell: a `|` would start another column and a line break would end the row, so `|` is
    escaped as `\\|` and every run of whitespace (a line break too) becomes one space."""
    return ' '.join(str(v).split()).replace('|', '\\|')


def write_context() -> str:
    """Rebuild memory/CONTEXT.md, the digest agents read first (rules, templates, Drive layout, the 15 newest reels,
    blocked and free hooks, lessons.md), and return its path."""
    from templates import TEMPLATES
    reels = load()['reels']; s = suggest('any')
    L = ['# Reel engine memory (generated — read this before every edit)', '',
         f'Updated {datetime.datetime.now():%Y-%m-%d %H:%M}. Source: memory/content_log.json + memory/lessons.md. Rebuild: `python3 tools/memory.py context`.', '',
         '## Non-negotiables', '- 1080x1920, **60 fps**, H.264 High + AAC 48 kHz, -14 LUFS, true peak <= -1 dBTP.',
         '- Instagram safe zone x 65-960, y 270-1250 for anything readable. 4-line caption + exactly 5 lowercase hashtags.',
         '- **Face-clear**: no text / component / effect layer on his face (engine/face_guard.py). Whole-frame transitions <= 0.2 s only.',
         '- Text follows speech. English video -> English headline + captions; Kannada video -> Kanglish headline + English captions.',
         '- No AI generation by the editor. Fact-check every on-screen claim on the official source.',
         '- Unique hook every reel: never one from the 5 most recent reels below.', '',
         '## Templates', '| /temp | name | best for | energy |', '|---|---|---|---|']
    L += [f"| /temp-{n} | {t['name']} | {t['best_for']} | {t['energy']} |" for n, t in TEMPLATES.items()]
    try:
        with open(os.path.join(MEM, 'drive_index.json'), encoding='utf-8') as f: di = json.load(f)
        L += ['', '## Google Drive', f"- Social Media root: {di['social_media_root']['url']} (id `{di['social_media_root']['id']}`)",
              f"- Months: {', '.join(f'{k} `{v}`' for k, v in di['months'].items())}", f"- Days: {', '.join(f'{k} `{v}`' for k, v in di['days'].items())}",
              '- Layout: Social Media / YYYY-MM Month / Day DD - YYYY-MM-DD / <reel title> / video, thumbnail, Caption (Doc), Timeline (Doc)',
              f"- Asset library (use FIRST, before the Magnific connector): {di.get('asset_library', {}).get('url', 'not built yet')} — {di.get('asset_library', {}).get('contents_2026_11_21', '')}"]
    except Exception: pass
    L += ['', '## Recent reels (newest first)', '| date | title | brand | template | hook | Drive |', '|---|---|---|---|---|---|']
    for r in reels[:15]:
        link = (r.get('drive') or {}).get('folder') or ''; h = r.get('hook')   # a reel logged with no hook (null) showed as `None`, which reads as a hook name
        L.append(f"| {cell(r.get('date'))} | {cell(r.get('title'))} | {cell(r.get('brand') or '')} | {cell(r.get('template') or '')} | {f'`{cell(h)}`' if h else ''} | {cell(link)} |")
    L += ['', '## Next reel', f"- Blocked hooks (last 5): {', '.join(f'`{h}`' for h in s['blocked_hooks']) or 'none'}",
          f"- Least-used templates lately: {', '.join(f'/temp-{t}' for t in s['templates'])}",
          f"- Free hooks: {', '.join(f'`{h}`' for h in s['hooks'])} (run `tools/memory.py suggest --energy high|medium|calm`)", '',
          '## Lessons (from Rakshith — keep applying)']
    # UTF-8 like content_log.json and the tools that read these files: titles and lessons hold Kannada and dashes, which
    # the platform encoding (cp1252 on Windows) cannot write, or writes as bytes no UTF-8 reader can decode
    if os.path.exists(LESSONS):
        with open(LESSONS, encoding='utf-8') as f: L += f.read().strip().splitlines()
    else: L += ['- (none yet)']
    os.makedirs(MEM, exist_ok=True)
    with open(CTX, 'w', encoding='utf-8') as f: f.write('\n'.join(L) + '\n')
    return CTX


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('cmd', choices=['context', 'suggest', 'log', 'lesson'],
                                                    help='context: rebuild memory/CONTEXT.md; suggest: the hooks and templates to use next; log: add a delivered reel; lesson: add a lesson')
    ap.add_argument('arg', nargs='?', help='log: path of the package manifest.json; lesson: the lesson text')
    ap.add_argument('--energy', default='high', choices=['high', 'medium', 'calm', 'any'], help="suggest: the topic energy to pick hooks and templates for (default high; 'any' keeps them all)"); a = ap.parse_args()
    if a.cmd == 'log' and not a.arg: ap.error('log needs the package manifest, e.g. tools/memory.py log pkg/manifest.json')
    if a.cmd == 'lesson' and not (a.arg or '').strip(): ap.error('lesson needs the lesson text, e.g. tools/memory.py lesson "text"')
    if a.cmd == 'context': print(write_context())
    elif a.cmd == 'suggest': print(json.dumps(suggest(a.energy), indent=1))
    elif a.cmd == 'log':
        try:
            with open(a.arg, encoding='utf-8') as f: manifest = json.load(f)
        except OSError as e: ap.error(f'{a.arg}: cannot read it ({e.strerror})')
        except ValueError as e: ap.error(f'{a.arg} is not valid JSON ({e})')
        if not isinstance(manifest, dict): ap.error(f'{a.arg} must hold one JSON object: the manifest.json tools/reel_package.py wrote')
        # any other JSON object (an asr.json, a job.json) used to be logged as a reel with no date and no title
        lack = [k for k in ('date', 'title') if not (isinstance(manifest.get(k), str) and manifest[k].strip())]
        if lack: ap.error(f"{a.arg} has no {', '.join(lack)}: it is not the manifest.json tools/reel_package.py wrote")
        log_reel(manifest); print(write_context())
    else:
        # one line per lesson: a line break in the text left its later lines without the "- " and outside the list in lessons.md and CONTEXT.md
        with open(LESSONS, 'a', encoding='utf-8') as f: f.write(f"- {datetime.date.today()}: {' '.join(a.arg.split())}\n")
        print(write_context())
