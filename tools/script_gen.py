#!/usr/bin/env python3
"""Editing-script generator: raw transcript -> a complete, editable edit plan in the house style.

It drafts what an editor decides by hand: hook, every headline (small label + big keyword on its spoken word),
caption chunks, chest-row items, cutaway suggestions, an effect on every jump cut, SFX cues, music bed, retention and
timing checks, and a 4-line Instagram caption with 5 lowercase tags. The plan is a DRAFT: review it (or run with
--interactive to accept/edit each headline in the terminal; an LLM can edit edl.json directly), then build render.py.

English:  python3 tools/script_gen.py --words words.json --islands islands.py --brand global --out plan/
Kannada:  python3 tools/script_gen.py --phrases phrases.json --lang kn --brand kannada --out plan/
  words.json   : [[word, start, end], ...]  (Whisper word timestamps, SOURCE seconds)
  phrases.json : [[kannada_text, english_text, start, end], ...]  (reviewed translation, SOURCE seconds)
  islands      : islands.py with ISL = [(a, b), ...] or a JSON list; maps source -> reel time and gives the jump cuts
  --glossary   : JSON {"Juni": "Junie", ...} verified spellings from facts.md
Outputs: edl.json, edl.csv, plan.md, captions.srt, instagram_caption_draft.txt
"""
from __future__ import annotations
import argparse, csv, json, math, os, re, sys
from collections.abc import Collection, Iterable
from typing import Any
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'engine'))
from captions import chunk_words, phrases_to_chunks, apply_glossary, write_srt
from hooks import HOOKS, pick_hook

FPS30 = 30
Word = tuple[str, float, float]               # (spoken word, start, end), in seconds
Island = tuple[float, float, float, float]    # (source start, source end, reel start, reel end), in seconds
STOP = set('a an the and or but so to of in on at for with from by is are was were be been it its it\'s this that these those '
           'i you he she we they me my your our their his her them us just let can will would could should do does did '
           'has have had not no yes than then there here what which who whom when where why how all any some more most '
           'very really also now new own one two ill im ive youre dont doesnt isnt its thats lets weve theyre whats heres theres'.split())
POWER = {'free': 3, 'new': 2, 'stable': 3, 'beta': 2, 'launch': 3, 'launched': 3, 'released': 3, 'release': 2, 'days': 2,
         'weeks': 1, 'agent': 2, 'agents': 2, 'prompt': 2, 'prompts': 2, 'build': 2, 'plan': 2, 'test': 2, 'difference': 2,
         'project': 2, 'setup': 2, 'freelancers': 2, 'secret': 2, 'mistake': 2, 'stop': 2, 'hack': 2, 'save': 2,
         'every': 1, 'same': 1, 'fix': 2, 'fast': 2, 'faster': 2, 'cheap': 2, 'money': 2, 'clients': 2, 'workflow': 2}
UI_WORDS = {'settings', 'emulator', 'app', 'screen', 'menu', 'dashboard', 'inside', 'demo', 'registry', 'tools', 'tab',
            'button', 'editor', 'studio', 'code', 'terminal', 'website', 'page', 'upload', 'preview', 'previews'}
LAUNCH = {'just', 'new', 'now', 'stable', 'launched', 'released', 'release', 'announced', 'dropped', 'update', 'finally'}
HOWTO = {'how', 'step', 'steps', 'first', 'second', 'then', 'click', 'open', 'go', 'select', 'tutorial'}
STORY = {'story', 'remember', 'when', 'felt', 'life', 'journey', 'once', 'dream'}
MUSIC = {'high': '120-135 BPM dark trap / bass-house, deep 808', 'medium': '85-105 BPM lo-fi / soft electronic',
         'calm': '70-95 BPM cinematic pulse, pads', 'business': '100-118 BPM upbeat house / groove'}
DEVICES = ['neon_streak', 'halftone_ring', 'vertical_smear', 'halftone_ring_lines']
DEVICE_SFX = {'neon_streak': 'zap', 'halftone_ring': 'whoosh + boom', 'vertical_smear': 'swish', 'halftone_ring_lines': 'whoosh + boom',
              'cutaway': 'riser + whoosh in, impact on slam'}


# ------------------------------------------------------------------ inputs
def read_json(path: str) -> Any:
    """The JSON in `path`, read as UTF-8 (phrases.json and the glossary hold Kannada) and closed again."""
    with open(path, encoding='utf-8') as f: return json.load(f)


def load_islands(path: str | None) -> list[Island] | None:
    """Read the islands file (a JSON list, or a .py file with ISL = [(a, b), ...], which is executed: use only your own) and return
    [(a, b, r0, r1), ...]: each source-time span widened outwards to the 0.04 s grid, and the reel time it starts and ends at, the spans
    laid end to end from 0. None when no path is given (no jump cuts). ValueError when a span ends before it starts or has a NaN or infinite time."""
    if not path: return None
    with open(path, encoding='utf-8') as f: src = f.read()
    if path.endswith('.json'): isl = json.loads(src)
    else:
        ns: dict[str, Any] = {}; exec(compile(src, path, 'exec'), ns); isl = ns['ISL']
    out, t = [], 0.0
    for a, b in isl:
        # a swapped pair used to shift every later word to an earlier (even negative) reel time and still write a plan
        if b < a: raise ValueError(f'span ({a}, {b}) ends before it starts')
        # Infinity (or 1e999) is valid JSON to Python's reader but not a time: it passed the check above and ended in an OverflowError in math.ceil
        if not (math.isfinite(a) and math.isfinite(b)): raise ValueError(f'span ({a}, {b}) is not a pair of finite times')
        a2 = math.floor(a / 0.04 + 1e-6) * 0.04; b2 = math.ceil(b / 0.04 - 1e-6) * 0.04
        out.append((a2, b2, t, t + (b2 - a2))); t += b2 - a2
    return out


def to_reel(ts: float, isl: list[Island] | None) -> float | None:
    """Source time `ts` as reel time: r0 + (ts - a) inside an island (its edges count), None in a cut pause, and ts itself when isl is None."""
    if isl is None: return ts
    for a, b, r0, r1 in isl:
        if a - 1e-6 <= ts <= b + 1e-6: return r0 + (ts - a)
    return None


def clean(w: str) -> str:
    """A spoken word without its punctuation: only letters, digits, _ + % $ ₹ . and - are kept, and dots at either end are dropped."""
    return re.sub(r'[^\w+%$₹.-]', '', w).strip('.')


# ------------------------------------------------------------------ analysis
def sentences(words: list[Word], isl_cuts: Iterable[float], phrase_mode: bool = False) -> list[list[Word]]:
    """Split reel-time words into sentences on punctuation, long pauses or jump cuts."""
    out, cur = [], []
    cuts = sorted(isl_cuts)
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        end = re.search(r'[.!?]$', w[0]) or nxt is None or (nxt[1] - w[2] > 0.45)
        if phrase_mode:                          # Kannada: one sentence per spoken phrase
            if end: out.append(cur); cur = []
            continue
        if not end and nxt is not None and len(cur) >= 2:           # a jump cut between the middles of w and nxt
            lo_, hi_ = (w[1] + w[2]) / 2, (nxt[1] + nxt[2]) / 2
            if any(lo_ < c <= hi_ for c in cuts): end = True
        if not end and re.search(r'[,;:]$', w[0]) and len(cur) >= 4 and nxt is not None and not clean(nxt[0])[:1].isupper(): end = True
        if end and nxt is not None and clean(w[0]).lower() == 'comment': end = False      # keep 'comment X' together
        if not end and nxt is not None and len(cur) >= 6 and clean(nxt[0]).lower() in ('and', 'but', 'so', 'because', 'for'): end = True
        if not end and len(cur) >= 12 and clean(w[0]).lower() != 'comment': end = True
        if end: out.append(cur); cur = []
    if cur: out.append(cur)
    return out


def score_token(tok: str, idx: int) -> float:
    """How good `tok`, the idx-th word of its sentence, is as the big keyword. -9 for nothing or a stop word; otherwise +3.5 for a digit, +3 for
    a capital letter (not on the first word), +2 for CamelCase or ALL-CAPS, its POWER score, +0.6 for 4-12 characters (-1 above 14) and +0.5 for a UI word."""
    t = clean(tok); lo = t.lower()
    if not t or lo in STOP: return -9
    s = 0.0
    if re.search(r'\d', t): s += 3.5
    if t[:1].isupper() and idx > 0: s += 3
    if re.match(r'^[A-Z][a-z]+[A-Z]', t) or (t.isupper() and len(t) > 1): s += 2
    s += POWER.get(lo, 0)
    s += 0.6 if 4 <= len(t) <= 12 else (-1 if len(t) > 14 else 0)
    if lo in UI_WORDS: s += 0.5
    return s


def pick_keyword(sent: list[Word], used: Collection[str] = ()) -> tuple[float, int, int, str] | None:
    """The big headline keyword of a sentence ([[word, start, end], ...]): the best-scoring word (score_token, minus 2.5 when its upper-case form is
    in `used`; a score of 0 or less never wins), grown into a phrase over following capitalised words, a number and its noun, or two power words
    ('Android Studio', '40 agents'), but not past . , ! ? and not beyond 16 characters, +0.8 per extra word. Returns (score, first index, last
    index, phrase), or None when no word qualifies."""
    toks = [w[0] for w in sent]; best = None
    for i, tok in enumerate(toks):
        sc = score_token(tok, i)
        if clean(tok).upper() in used: sc -= 2.5                  # don't repeat the same big word
        if sc <= 0: continue
        j = i                                    # grow proper-noun / number+noun phrases ("Android Studio", "40 agents")
        while j + 1 < len(toks) and (clean(toks[j + 1])[:1].isupper() and clean(toks[i])[:1].isupper()
                                     or re.search(r'\d', clean(toks[i])) and j == i
                                     or j == i and POWER.get(clean(toks[i]).lower()) and POWER.get(clean(toks[j + 1]).lower())) \
                and not re.search(r'[.,!?]$', toks[j]):
            j += 1
        phrase = ' '.join(clean(t) for t in toks[i:j + 1])
        if len(phrase) > 16: j, phrase = i, clean(toks[i])
        sc += 0.8 * (j - i)
        if best is None or sc > best[0]: best = (sc, i, j, phrase)
    return best


def label_for(sent: list[Word], i: int, j: int) -> str:
    """The small label above the keyword that is words i..j of the sentence: the up-to-four words before it, lower-case, or, when that is
    under 3 characters, up to three words after it; at most 28 characters."""
    toks = [re.sub(r"[^\w'+%$₹-]", '', w[0]).lower() for w in sent]
    before = [t for t in toks[max(0, i - 4):i] if t]
    lab = ' '.join(before[-4:])
    if len(lab) < 3:
        lab = ' '.join(t for t in toks[j + 1:j + 4] if t)
    return lab[:28]


def chest_items(sent: list[Word]) -> list[tuple[str, str, float]]:
    """The chest-row cards a sentence asks for, as (kind, text, time) with time the spoken start of the word: ('tile', name) for each of the first
    four capitalised names when there are 3 or more and 2 or more commas, ('struck_pill', word) for the word after 'not', and ('cta_card', WORD) for
    the word after 'comment'."""
    toks = [w[0] for w in sent]; txt = ' '.join(toks); items = []
    groups, cur = [], []                          # consecutive capitalised tokens = one name ("Claude Agent")
    for w in sent:
        t = clean(w[0])
        if t[:1].isupper() and t.lower() not in STOP: cur.append((t, w[1]))
        if not (t[:1].isupper() and t.lower() not in STOP) or re.search(r'[,.;]$', w[0]):
            if cur: groups.append((' '.join(x[0] for x in cur), cur[0][1])); cur = []
    if cur: groups.append((' '.join(x[0] for x in cur), cur[0][1]))
    if len(groups) >= 3 and txt.count(',') >= 2: items += [('tile', n, t) for n, t in groups][:4]
    m = re.search(r'\bnot (?:a |an |the )?(\w+)', txt, re.I)
    if m:
        w = next((x for x in sent if clean(x[0]).lower() == m.group(1).lower()), sent[-1]); items.append(('struck_pill', m.group(1), w[1]))
    m = re.search(r'\bcomment\s+"?(\w+)"?', txt, re.I)
    if m:
        w = next((x for x in sent if clean(x[0]).lower() == 'comment'), sent[0]); items.append(('cta_card', m.group(1).upper(), w[1]))
    return items


def detect_energy(words: list[Word]) -> str:
    """The topic energy from the first 40 words: 'high' with two launch words, else 'medium' with two how-to words, else 'calm' with two story
    words, else 'medium'."""
    lo = [clean(w[0]).lower() for w in words[:40]]
    if sum(t in LAUNCH for t in lo) >= 2: return 'high'
    if sum(t in HOWTO for t in lo) >= 2: return 'medium'
    if sum(t in STORY for t in lo) >= 2: return 'calm'
    return 'medium'


def recent_hooks(log_path: str | None, n: int = 5) -> list[str]:
    """The hooks of the first n rows of the hook log (it lists the newest first): a table row counts when its first `backticked` word is a known
    hook. [] when there is no log."""
    if not log_path or not os.path.exists(log_path): return []
    hooks = []
    with open(log_path, encoding='utf-8') as f:
        for line in f:
            if line.startswith('|') and '`' in line:
                m = re.findall(r'`(\w+)`', line)
                if m and m[0] in HOOKS: hooks.append(m[0])
    return hooks[:n]


# ------------------------------------------------------------------ plan
def retime(heads: list[dict[str, Any]], cutaways: list[dict[str, Any]], end_t: float) -> None:
    """Set typed_t (one frame per letter after the big word starts, then 2 frames), scene_change_t (the next label or cutaway, else the end), hold
    and ok on each headline, and its `fix` hint when the hold is under 0.25 s; a hint left from an earlier call is removed when the hold now passes."""
    for n, h in enumerate(heads):
        letters = len(re.sub(r'\W', '', h['big']))
        h['typed_t'] = round(h['big_t'] + (letters - 1) / FPS30 + 2 / FPS30, 2)
        nxt = heads[n + 1]['label_t'] if n + 1 < len(heads) else end_t
        nxt_cut = min([c['t0'] for c in cutaways if c['t0'] > h['big_t']] + [nxt])
        h['scene_change_t'] = round(nxt_cut, 2); h['hold'] = round(nxt_cut - h['typed_t'], 2)
        h['ok'] = h['hold'] >= 0.25; h.pop('fix', None)
        if not h['ok']: h['fix'] = 'shorten the big word or move the next cut later (needs hold >= 0.25 s)'


def headline_checks(heads: list[dict[str, Any]], chest: list[dict[str, Any]], devices: list[dict[str, Any]], cutaways: list[dict[str, Any]],
                    end_t: float) -> list[tuple[str, bool, str]]:
    """The three plan checks that depend on the headlines: hook text in the first second, something new on screen every 3 s, every headline
    typed 0.25 s before its scene changes. The fallback "comment" card (head 'cta') is not counted as an event."""
    events = [t for h in heads for t in (h['label_t'], h['big_t'])]
    events += [c['t'] for c in chest if c.get('head') != 'cta'] + [d['t'] for d in devices] + [c['t0'] for c in cutaways] + [0.0]
    events = sorted(set(round(e, 2) for e in events if e is not None))
    gaps = [(round(b - a2, 2), a2) for a2, b in zip(events, events[1:] + [end_t])]
    worst = max(gaps) if gaps else (0, 0)
    first_text = heads[0]['big_t'] if heads else None
    return [
        ('Hook text on screen in the first 1.0 s', first_text is not None and heads[0]['label_t'] <= 1.0, f"first label {heads[0]['label_t'] if heads else '-'} s, big word {first_text} s"),
        ('Something changes on screen at least every 3 s', worst[0] <= 3.0, f'longest still stretch {worst[0]} s at {worst[1]} s'),
        ('Every headline typed >= 0.25 s before its scene changes', all(h['ok'] for h in heads), f"{sum(not h['ok'] for h in heads)} too tight"),
    ]


def refresh_after_review(plan: dict[str, Any]) -> None:
    """Redo what depends on the headlines after `interactive` changed them: each headline's typing time, hold and fix hint, and the first three
    checks. (A longer big word is typed later, so a hold that passed can now be too tight; a dropped headline leaves a longer still stretch.)"""
    retime(plan['headlines'], plan['cutaways'], plan['end_t'])
    plan['checks'][:3] = headline_checks(plan['headlines'], plan['chest_row'], plan['jump_cut_devices'], plan['cutaways'], plan['end_t'])


def build_plan(words: list[Word], isl: list[Island] | None, a: argparse.Namespace) -> dict[str, Any]:
    """The draft edit plan as a dict: hook, headlines (label + big word on the spoken word, with typed-by and hold times), chest-row
    items, cutaway suggestions, the effect for each jump cut, the music bed and the PASS/FIX checks. `words` is [(word, start, end)]
    in reel seconds, `isl` the list from load_islands (or None), `a` the parsed arguments (energy, hook, hook_log, lang, business, brand)."""
    cuts = [r0 for (_, _, r0, _) in isl[1:]] if isl else []
    end_t = words[-1][2] + 0.82
    energy = a.energy if a.energy != 'auto' else detect_energy(words)
    recent = recent_hooks(a.hook_log)
    hook = a.hook or pick_hook(energy, recent, seed=len(words))
    sents = sentences(words, cuts, phrase_mode=(a.lang == 'kn'))
    heads: list[dict[str, Any]] = []; chest: list[dict[str, Any]] = []; cutaways: list[dict[str, Any]] = []; used: set[str] = set()
    for k, s in enumerate(sents):
        items = chest_items(s)
        tiles = [x for x in items if x[0] == 'tile']
        if len(tiles) >= 3 and heads:             # a list of names: tiles on the chest, big word = "ANY <category>"
            cat = re.sub(r'(?<!S)S$', '', re.sub(r'^(?:ANY\s+|\d+\+?\s*)', '', heads[-1]['big']).rstrip('?')) or 'ONE'   # drop the number or an earlier "ANY " (not "ANY ANY AGENT"), the '?' and one plural S, not the SS of BUSINESS / GLASS
            label, big, i, j, sc = 'your pick', f'ANY {cat}', 0, 0, 5.0
            phrase = ', '.join(x[1] for x in tiles)   # the cutaway below shows these names, not the phrase of an earlier sentence
        else:
            kw = pick_keyword(s, used)
            if not kw: continue
            sc, i, j, phrase = kw
            label, big = label_for(s, i, j), phrase.upper() + ('?' if s[-1][0].endswith('?') and j == len(s) - 1 else '')
        used.add(big); used.update(big.split())
        heads.append({'id': f'h{k + 1}', 'label': label, 'big': big, 'label_t': round(s[0][1], 2),
                      'big_t': round(s[i][1], 2), 'sentence': ' '.join(w[0] for w in s), 'score': round(sc, 1)})
        for typ, txt, t in items: chest.append({'type': typ, 'text': txt, 't': round(t, 2), 'head': f'h{k + 1}'})
        lo = {clean(w[0]).lower() for w in s}
        if lo & UI_WORDS or (k == 0 and energy == 'high'):
            cutaways.append({'t0': round(s[0][1], 2), 't1': round(s[-1][2], 2), 'head': f'h{k + 1}',
                             'suggest': f'screen cutaway: official screenshot/demo showing "{phrase}" (push-in on it)'})
    merged: list[dict[str, Any]] = []             # merge overlapping cutaway suggestions
    for c in cutaways:
        if merged and c['t0'] <= merged[-1]['t1'] + 0.3: merged[-1]['t1'] = c['t1']; merged[-1]['suggest'] += ' + ' + c['suggest'].split(': ', 1)[1]
        else: merged.append(c)
    cutaways = merged[:max(1, int(len(heads) * 0.3))]   # ~25 % of runtime
    retime(heads, cutaways, end_t)                # timing: typed-by and the next scene change
    devices = []
    for n, c in enumerate(cuts):
        inside = any(cw['t0'] - 0.1 <= c <= cw['t1'] + 0.1 for cw in cutaways)
        dev = 'cutaway' if inside else DEVICES[n % len(DEVICES)]
        devices.append({'t': round(c, 2), 'device': dev, 'sfx': DEVICE_SFX[dev]})
    head_checks = headline_checks(heads, chest, devices, cutaways, end_t)   # before the fallback CTA card below, as it always was
    if not any(c['type'] == 'cta_card' for c in chest):          # CTA anywhere in the transcript ("comment BUILD")
        for n, w in enumerate(words[:-1]):
            if clean(w[0]).lower() == 'comment':
                chest.append({'type': 'cta_card', 'text': clean(words[n + 1][0]).upper(), 't': round(w[1], 2), 'head': 'cta'}); break
    cta = next((c for c in chest if c['type'] == 'cta_card'), None)
    checks = head_checks + [
        ('Length in the 15-90 s sweet spot (3 min max)', 15 <= end_t <= 90, f'{end_t:.1f} s'),
        ('CTA in the last 25 %', bool(cta and cta['t'] >= end_t * 0.75), f"{cta['text'] if cta else 'none'}"),
        (f'Hook `{hook}` not used in the last 5 reels', hook not in recent, f'recent: {", ".join(recent) or "none"}'),
    ]
    return {'brand': a.brand, 'lang': a.lang, 'energy': energy, 'hook': hook, 'hook_sfx': HOOKS[hook][3],
            'music': MUSIC['business' if a.business else energy], 'end_t': round(end_t, 2), 'headlines': heads,
            'chest_row': chest, 'cutaways': cutaways, 'jump_cut_devices': devices, 'checks': checks,
            'loop_tip': 'End on a line that pays off the first line so the replay feels seamless (rewatches count).'}


def ig_caption(plan: dict[str, Any]) -> str:
    """The draft Instagram caption for a plan: four lines (opening, two body lines, the comment-CTA or save line) and a row of
    hashtags built from names and big words. It is a placeholder to rewrite by hand, and says so in its last line."""
    heads = plan['headlines']; sents = [h['sentence'] for h in heads]
    def tidy(x: str) -> str:
        """Trim `x`, capitalise its first letter and end it with a full stop unless it already ends in . ! or ?"""
        x = x.strip().rstrip(' ,;')
        return (x[0].upper() + x[1:] + ('' if x[-1:] in '.!?' else '.')) if x else x
    line1 = tidy(' '.join(sents[:2])).rstrip('.') + (' 🤯' if plan['energy'] == 'high' else '')
    rest = sents[2:-2] or sents[2:] or sents[1:]     # with 4 or fewer headlines the middle is empty: take what follows line 1, not sentence 2 again
    line2 = tidy(' '.join(rest[:2])); line3 = tidy(max(rest[2:] or [''], key=len))
    cta = next((c for c in plan['chest_row'] if c['type'] == 'cta_card'), None)
    line4 = (f'Comment "{cta["text"]}" and I\'ll send it to you 👇' if cta else 'Save this and send it to someone who needs it 👇') + ' · Sources: <official source> · not sponsored'
    from collections import Counter
    names: Counter[str] = Counter()                # product / proper names first, then big words
    for h in heads:
        for m in re.finditer(r'\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)', h['sentence']):
            if m.start() > 0: names[m.group(1).lower().replace(' ', '')] += 1      # skip sentence-initial capitals
    kws = [n for n, _ in names.most_common() if n not in {'google', 'the', 'it', 'you', 'pick', 'bring'}]
    kws += [re.sub(r'[^a-z0-9]', '', h['big'].lower()) for h in heads]
    kws = [k for k in dict.fromkeys(kws) if k and not k.isdigit() and len(k) > 2]
    tags = ['#' + t for t in (kws + ['aitools', 'ai'])[:4]] + ['#aiwithrakshith']
    return '\n'.join([line1, line2, line3, line4, '', ' '.join(dict.fromkeys(tags))]) + '\n\n(DRAFT: tighten each line, verify facts, keep 4 lines + 5 lowercase tags.)\n'


def write_outputs(plan: dict[str, Any], chunks: list[dict[str, Any]], out: str) -> None:
    """Write the plan to folder `out` (made if needed): edl.json, edl.csv, captions.srt, instagram_caption_draft.txt and plan.md, all as UTF-8."""
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'edl.json'), 'w', encoding='utf-8') as f: json.dump(plan, f, indent=1, ensure_ascii=False)
    with open(os.path.join(out, 'edl.csv'), 'w', newline='', encoding='utf-8') as f:
        wr = csv.writer(f); wr.writerow(['t', 'type', 'text', 'detail'])
        wr.writerow([0.0, 'hook', plan['hook'], plan['hook_sfx']])
        rows = []
        for h in plan['headlines']:
            rows += [(h['label_t'], 'label', h['label'], h['id']), (h['big_t'], 'big_word', h['big'], f"typed {h['typed_t']} s, hold {h['hold']} s" + ('' if h['ok'] else ' TOO TIGHT'))]
        rows += [(c['t'], c['type'], c['text'], c['head']) for c in plan['chest_row']]
        rows += [(c['t0'], 'cutaway', f"{c['t0']}-{c['t1']} s", c['suggest']) for c in plan['cutaways']]
        rows += [(d['t'], 'jump_cut', d['device'], d['sfx']) for d in plan['jump_cut_devices']]
        rows += [(round(c['start'], 2), 'caption', c['text'], f"until {c['end']:.2f}") for c in chunks]
        for r in sorted(rows, key=lambda r: (r[0], r[1])): wr.writerow(r)
    write_srt(chunks, os.path.join(out, 'captions.srt'))
    with open(os.path.join(out, 'instagram_caption_draft.txt'), 'w', encoding='utf-8') as f: f.write(ig_caption(plan))
    L = [f"# Edit plan ({plan['brand']}, {plan['lang']}) · {plan['end_t']} s · energy **{plan['energy']}**\n",
         f"- **Hook:** `{plan['hook']}` (SFX: {plan['hook_sfx']})", f"- **Music bed:** {plan['music']} (new track, log it)",
         f"- **Loop:** {plan['loop_tip']}\n", '## Checks\n', '| Check | Result | Detail |', '|---|---|---|']
    L += [f"| {c} | {'PASS' if ok else 'FIX'} | {d} |" for c, ok, d in plan['checks']]
    L += ['\n## Headlines (label + big word on its spoken word)\n', '| # | Label at | Label | Big at | BIG WORD | Typed | Hold | Sentence |', '|---|---|---|---|---|---|---|---|']
    L += [f"| {h['id']} | {h['label_t']} | {h['label']} | {h['big_t']} | **{h['big']}** | {h['typed_t']} | {h['hold']}{'' if h['ok'] else ' ⚠'} | {h['sentence']} |" for h in plan['headlines']]
    L += ['\n## Chest row\n'] + ([f"- {c['t']} s · {c['type']} · {c['text']}" for c in plan['chest_row']] or ['- none'])   # parenthesised: 'a + b or c' is '(a + b) or c', and a heading alone is never empty
    L += ['\n## Cutaways (~25 % of runtime)\n'] + [f"- {c['t0']}-{c['t1']} s · {c['suggest']}" for c in plan['cutaways']]
    L += ['\n## Jump cuts\n'] + [f"- {d['t']} s · {d['device']} · SFX {d['sfx']}" for d in plan['jump_cut_devices']]
    L += ['\n## Captions\n', f'{len(chunks)} chunks → `captions.srt` (burned in; turn OFF Instagram auto-captions so they don\'t double up).']
    with open(os.path.join(out, 'plan.md'), 'w', encoding='utf-8') as f: f.write('\n'.join(L) + '\n')


def interactive(plan: dict[str, Any]) -> None:
    """Walk the headlines in the terminal (for --interactive): Enter keeps one, a new BIG WORD or "label | BIG" replaces it ("label |" changes the label only), "-" drops it. Edits `plan` in place."""
    print('\nReview headlines: Enter = keep · type NEW BIG WORD · "label | BIG" to change both · "-" to drop')
    keep = []
    for h in plan['headlines']:
        ans = input(f"[{h['big_t']:>5}s] {h['label']!r} / {h['big']!r}  ({h['sentence']})\n> ").strip()
        if ans == '-': continue
        if '|' in ans:
            h['label'], big = [x.strip() for x in ans.split('|', 1)]
            if big: h['big'] = big.upper()          # "label |" with nothing after the bar used to blank the big word, and every check still passed
        elif ans: h['big'] = ans.upper()
        keep.append(h)
    plan['headlines'] = keep


def main() -> None:
    """Read the transcript (--words, or --phrases with --lang kn), islands and glossary, draft the plan, optionally review it with
    --interactive, and write the files into --out."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--words', help='words.json: [[word, start, end], ...] in source seconds (needed for --lang en)')
    ap.add_argument('--phrases', help='phrases.json: [[kannada, english, start, end], ...] in source seconds (needed for --lang kn)')
    ap.add_argument('--islands', help='islands.py with ISL = [(a, b), ...], or a JSON list: maps source to reel time and gives the jump cuts')
    ap.add_argument('--lang', default='en', choices=['en', 'kn'], help='language of the video: en or kn (default en)')
    ap.add_argument('--brand', default='global', choices=['global', 'kannada'], help='channel written into the plan (default global)')
    ap.add_argument('--energy', default='auto', choices=['auto', 'high', 'medium', 'calm'], help='topic energy: it picks the hook and the music bed; auto reads it from the words (default auto)')
    ap.add_argument('--business', action='store_true', help='use the business music bed whatever the energy')
    ap.add_argument('--hook', choices=sorted(HOOKS), metavar='HOOK', help='opener from engine/hooks.py (default: picked by energy, not one of the last 5)')
    ap.add_argument('--hook-log', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'skill',
                    'aiwithrakshith-kinetic-reel-editor', 'references', 'hook_log.md'),
                    help='hook_log.md to read the last 5 hooks from (default: the one in skill/aiwithrakshith-kinetic-reel-editor/references/)')
    ap.add_argument('--glossary', help='JSON of verified spellings, e.g. {"Juni": "Junie"}')
    ap.add_argument('--caption-style', default='karaoke', choices=['karaoke', 'chip'], help='caption style set on every caption chunk in memory (default karaoke); none of the files written (edl, srt, plan.md) uses it yet, so both choices write the same files')
    ap.add_argument('--interactive', action='store_true', help='accept or edit each headline in the terminal')
    ap.add_argument('--out', default='plan', help='folder for edl.json, edl.csv, plan.md, captions.srt and instagram_caption_draft.txt (default plan)')
    a = ap.parse_args()
    # recent_hooks() reads a missing log as "no hooks used yet", so a mistyped --hook-log switched the hook-uniqueness check off and it still passed
    if a.hook_log != ap.get_default('hook_log') and not os.path.isfile(a.hook_log): ap.error(f'--hook-log {a.hook_log}: not a file (give the hook_log.md to read the last 5 hooks from)')
    if a.lang == 'kn' and not a.phrases: ap.error('--lang kn needs --phrases phrases.json')
    if a.lang == 'en' and not a.words: ap.error('needs --words words.json (Kannada video: --lang kn --phrases phrases.json)')
    # a missing file, invalid JSON or rows with the wrong number of values used to end in a FileNotFoundError, JSONDecodeError or
    # "ValueError: not enough values to unpack", and an empty list in "IndexError" deep in build_plan
    def read_input(flag: str, path: str) -> Any:
        """The JSON in `path`, or an argparse error naming the option when the file cannot be read or is not valid JSON."""
        try: return read_json(path)
        except OSError as e: ap.error(f'{flag} {path}: cannot read it ({e.strerror})')
        except ValueError as e: ap.error(f'{flag} {path} is not valid JSON ({e})')
    def read_rows(flag: str, path: str, shape: str, kinds: str) -> list[list[Any]]:
        """The JSON list in `path` whose every row is a list with one value for each letter of `kinds` ('t' text, 'n' a number of seconds,
        not true / false), or an argparse error that says what `shape` it must have. A time given as a string, a number given as the word
        or a null used to end in a TypeError / AttributeError deep in the planner, or in "no words to plan from"."""
        rows = read_input(flag, path)
        def fits(v: Any, k: str) -> bool:
            """Whether the value `v` is what the letter `k` of `kinds` asks for: 't' is a string, any other letter ('n') is a number, an int or a
            float but not true / false (bool is an int in Python, so it is ruled out by name) and not NaN or infinity (the JSON reader takes NaN,
            Infinity and 1e999, and they ended in a ValueError or OverflowError when a time was turned into a frame)."""
            return isinstance(v, str) if k == 't' else isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        if not (isinstance(rows, list) and all(isinstance(r, list) and len(r) == len(kinds) and all(map(fits, r, kinds)) for r in rows)): ap.error(f'{flag} {path} must be {shape}')
        # the start and the end are the last two numbers of a row: a row that ends before it starts, or begins before 0 s, was planned as it stood and
        # wrote an SRT cue such as "00:00:03,300 --> 00:00:02,300" (prep_reel.py refuses the same rows in asr.json)
        for r in rows:
            start, end = r[-2], r[-1]
            if start < 0 or end < start: ap.error(f'{flag} {path}: {r!r} must start at 0 s or later and end no earlier than it starts')
        return rows
    try: isl = load_islands(a.islands)
    except OSError as e: ap.error(f'--islands {a.islands}: cannot read it ({e.strerror})')
    except KeyError: ap.error(f'--islands {a.islands} defines no ISL: a .py islands file needs ISL = [(a, b), ...]')
    except (ValueError, TypeError, SyntaxError) as e: ap.error(f'--islands {a.islands} is not a valid islands file ({e}): expected a JSON list or ISL = [(a, b), ...] of start, end seconds')
    # a .py islands file is run, so any other error it raises (a NameError, a failed import, a RuntimeError) was a traceback, not a message
    except Exception as e: ap.error(f'--islands {a.islands}: running it raised {type(e).__name__} ({e}); a .py islands file is run as it stands and must set ISL = [(a, b), ...] without an error')
    gl = read_input('--glossary', a.glossary) if a.glossary else {}
    if not isinstance(gl, dict): ap.error(f'--glossary {a.glossary} must be one JSON object of verified spellings, like {{"Juni": "Junie"}}')
    bad = next((k for k, v in gl.items() if not isinstance(v, str)), None)   # a number, null or list as the spelling was a TypeError, but only once a caption held the key
    if bad is not None: ap.error(f'--glossary {a.glossary}: "{bad}" must map to its verified spelling as text, like {{"Juni": "Junie"}}')
    if a.lang == 'kn':
        ph = read_rows('--phrases', a.phrases, '[[kannada, english, start, end], ...] (kannada and english are text, start and end are seconds)', 'ttnn'); ph = [(kn, en, to_reel(s, isl), to_reel(e, isl) or to_reel(s, isl) + 0.3) for kn, en, s, e in ph if to_reel(s, isl) is not None]
        chunks, words = [], []
        for p_ in ph:                                             # one sentence per Kannada phrase
            cs = phrases_to_chunks([p_]); chunks += cs
            ws = [w for c in cs for w in c['words']]
            if ws: ws[-1] = (ws[-1][0].rstrip('.,') + '.', ws[-1][1], ws[-1][2])
            words += ws
    else:
        src = read_rows('--words', a.words, '[[word, start, end], ...] (word is text, start and end are seconds)', 'tnn')
        words = [(w, to_reel(s, isl), to_reel(e, isl) or to_reel(s, isl) + 0.2) for w, s, e in src if to_reel(s, isl) is not None]
        chunks = chunk_words(words)
    if gl:
        apply_glossary(chunks, gl)
        words = [w for c in chunks for w in c['words']]
    for c in chunks: c['style'] = a.caption_style
    if not words: sys.exit(f"no words to plan from: {a.words or a.phrases} has no entries" + (' inside the --islands' if isl else ''))
    plan = build_plan(words, isl, a)
    if a.lang == 'kn':                            # Kanglish: Kannada label from the spoken phrase + English big word
        for h in plan['headlines']:
            ph_ = next((p for p in ph if p[2] - 0.05 <= h['big_t'] <= p[3] + 0.05), None)
            if ph_:
                toks = ph_[0].split()
                latin = [(t, i, i) for i, t in enumerate(toks) if re.match(r'^[A-Za-z0-9+.-]{2,}$', t)]
                if latin:                                     # the English term he says, multi-word names kept
                    kw = pick_keyword([(t, 0, 0) for t, _, _ in [('x', 0, 0)] + latin])
                    if kw:
                        h['big'] = kw[3].upper(); first = latin[kw[1] - 1][1]
                        before = [t for t in toks[:first] if re.search('[\u0C80-\u0CFF]', t)]
                        h['label'] = ' '.join(before[-3:]) or h['label']
                if not latin or not h['label'] or not re.search('[\u0C80-\u0CFF]', h['label']):
                    h['label'] = ' '.join([t for t in toks if re.search('[\u0C80-\u0CFF]', t)][:3]) or h['label']
                h['kannada_phrase'] = ph_[0]
    if a.interactive:
        try: interactive(plan)
        except EOFError: sys.exit('--interactive reads its answers from the terminal and its input ended (no terminal, or Ctrl-D): nothing was written')   # was a traceback
        refresh_after_review(plan)   # the typing times and the first three checks were worked out before the edits
    try: write_outputs(plan, chunks, a.out)
    except OSError as e: ap.error(f"--out {a.out!r} is not a folder I can write the plan into ({e.strerror}): give a folder name")   # a file there, or in its path, was a traceback
    bad = [c for c, ok, _ in plan['checks'] if not ok]
    print(f"plan written to {a.out}/ · {len(plan['headlines'])} headlines · hook {plan['hook']} · {len(chunks)} caption chunks"
          + (f" · FIX: {'; '.join(bad)}" if bad else ' · all checks pass'))


if __name__ == '__main__':
    main()
