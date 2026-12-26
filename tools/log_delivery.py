#!/usr/bin/env python3
"""Log a delivered template reel: hook_log.md row (newest first) + memory/content_log.json + rebuilt CONTEXT.md.

  python3 tools/log_delivery.py <reel_dir> [--date YYYY-MM-DD] [--energy high|medium|calm] [--brand NAME] [--notes "..."]

Reads <reel_dir>/job.json (title, template, hook, duration, music, headlines). Run it right after the audit passes,
so the next reel's qc_audit sees this hook as used. --brand defaults to aiwithrakshith.global; running it again for the
same date and title replaces that reel's rows (hook_log.md and content_log.json) instead of adding more.
"""
from __future__ import annotations
import sys, os, re, json, argparse, datetime, subprocess
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import memory

def iso_date(s: str) -> str:   # the logs are sorted by this string, so it must be YYYY-MM-DD ("5 Dec" would sort above every real date)
    """argparse type for --date: `s` as a YYYY-MM-DD string (2026-1-5 is accepted and comes back as 2026-01-05), else ArgumentTypeError."""
    try: return datetime.datetime.strptime(s, '%Y-%m-%d').date().isoformat()
    except ValueError: raise argparse.ArgumentTypeError(f'{s!r} is not a date in the form YYYY-MM-DD')


def cell(text: object) -> str:
    """`text` as the content of one hook_log.md table cell: on a single line, with `|` shown as `/` and backticks as `'`. A title or note
    with a pipe split the row into extra cells, a newline broke the table, and a backticked word in the title was read by qc_audit.py's
    recent_hooks() as the reel's hook (the first `name` in a row is taken as the hook)."""
    return re.sub(r'\s*[\r\n]+\s*', ' ', str(text)).replace('|', '/').replace('`', "'")


ap = argparse.ArgumentParser(); ap.add_argument('reel_dir', help="folder with the reel's job.json")
ap.add_argument('--date', type=iso_date, default=datetime.date.today().isoformat(), help='delivery date as YYYY-MM-DD (default: today)')
ap.add_argument('--energy', default='high', choices=['high', 'medium', 'calm'], help="the topic energy column of hook_log.md")
ap.add_argument('--notes', default='', help='free text added to the notes of the hook_log.md row and of the content log')
ap.add_argument('--brand', default='aiwithrakshith.global', help='brand column of the hook_log.md row and of the content log (default aiwithrakshith.global)')
a = ap.parse_args()
jp = os.path.join(a.reel_dir, 'job.json')
if not os.path.isfile(jp): sys.exit(f"{jp} not found: <reel_dir> is the folder with the reel's job.json")
try:
    with open(jp, encoding='utf-8') as f: job = json.load(f)
except ValueError as e: sys.exit(f'{jp} is not valid JSON ({e}): nothing was logged')
if not isinstance(job, dict): sys.exit(f'{jp} must hold one JSON object with template, hook and duration: nothing was logged')
# both logs need these: a job.json without one used to add the hook_log.md row, then stop before content_log.json
missing = [k for k in ('template', 'hook', 'duration') if k not in job]
if missing: sys.exit(f"{jp} has no {', '.join(missing)}: nothing was logged")
# qc_audit.py reads the hook back from the row as a `name` of letters, digits and underscores; the music name goes through os.path
if not isinstance(job['hook'], str) or not re.fullmatch(r'\w+', job['hook']): sys.exit(f"{jp}: hook must be a hook name (letters, digits and _, as in engine/hooks.py), not {job['hook']!r}: nothing was logged")
# the duration goes into content_log.json as it is typed: "abc", true, -5, null or NaN were logged as the reel's length
if isinstance(job['duration'], bool) or not isinstance(job['duration'], (int, float)) or not 0 < job['duration'] < float('inf'):
    sys.exit(f"{jp}: duration must be the reel's length in seconds, a number above 0, not {job['duration']!r}: nothing was logged")
if not isinstance(job.get('music', ''), str): sys.exit(f"{jp}: music must be the music file's name, not {job['music']!r}: nothing was logged")   # was a TypeError from os.path.basename
try: headlines = [h['big'] for h in job.get('headlines', [])]
except (KeyError, TypeError): sys.exit(f"{jp}: every entry of headlines needs a 'big' text: nothing was logged")   # was a KeyError after the hook_log.md row
music = os.path.splitext(os.path.basename(job.get('music', '')))[0]
title = job.get('title') or os.path.basename(os.path.abspath(a.reel_dir))
row = (f"| {a.date} | {cell(title)} (/temp-{cell(job['template'])}) | {cell(a.brand)} / English | {a.energy} | `{job['hook']}` | "
       f"music {cell(music)}, ~20 dB under the voice{('; ' + cell(a.notes)) if a.notes else ''} |\n")
p = os.path.join(HERE, '..', 'skill', 'aiwithrakshith-kinetic-reel-editor', 'references', 'hook_log.md')
# UTF-8, as qc_audit.py and script_gen.py read it: titles can hold Kannada and dashes
if not os.path.isfile(p): sys.exit(f'{p} not found: nothing was logged')
with open(p, encoding='utf-8') as f: lines = f.read().splitlines(keepends=True)
sep = next((k for k, l in enumerate(lines) if l.startswith('|---')), None)   # the table's header separator row
if sep is None: sys.exit(f"{p} has no table (no '|---' row to insert under): nothing was logged")
# the same reel logged again (same date and title, as memory.log_reel keys it) replaces its row: a second run with other --notes, --energy, --brand
# or a changed hook used to add a second row, so one reel took two of the five places qc_audit.py looks at, and its old hook stayed "used"
own = f"| {a.date} | {cell(title)} (/temp-"
if row not in lines:
    lines = lines[:sep + 1] + [row] + [l for l in lines[sep + 1:] if not l.startswith(own)]
memory.load()   # a content_log.json that cannot be read stops here with "nothing was changed"; it used to be found only after hook_log.md had its new row
with open(p, 'w', encoding='utf-8') as f: f.write(''.join(lines))
memory.log_reel(dict(date=a.date, title=title, brand=a.brand, lang='en', template=job['template'], hook=job['hook'],
                     duration=job['duration'], notes=(f'music {music}. ' + a.notes).strip(),
                     headlines=headlines))
r = subprocess.run([sys.executable, os.path.join(HERE, 'memory.py'), 'context'], check=False, capture_output=True, text=True, errors='replace')
print('logged', title, job['hook'])
if r.returncode:   # this failure used to be swallowed, leaving the CONTEXT.md agents read first without this reel and nobody told
    why = (r.stderr.strip().splitlines() or [f'exit {r.returncode}'])[-1]
    print(f'memory/CONTEXT.md was NOT rebuilt ({why}): fix that, then run python3 tools/memory.py context', file=sys.stderr)
