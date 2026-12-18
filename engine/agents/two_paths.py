"""The "two paths" Short format.

Two people start with the same budget and spend it in two different ways; Finley, the channel mascot, picks the
smarter path and explains the math. The script keeps the usual five beats (hook, escalation, pause, revelation,
payoff) so every existing gate still applies, and adds one ``two_paths`` object that drives the 2.5D Remotion
template (remotion/src/twopaths).

Every total on screen is worked out here from the budget and the listed steps, never taken from the writer, and
the narration has to say the same totals before the script is accepted.

Switch: the ``SHORTS_FORMAT`` environment variable (repository variable or the ``short_format`` input on a manual run)
    classic    - only the classic Shorts (default)
    two_paths  - every Short in this run uses the format
    mix        - the 11:00 UTC daily run (16:30 IST) uses it, the other two stay classic
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone

FORMAT_CLASSIC = 'classic'
FORMAT_TWO_PATHS = 'two_paths'
VALID_FORMATS = (FORMAT_CLASSIC, FORMAT_TWO_PATHS, 'mix')

MAX_STEPS = 4
NAME_POOL = ('Ava', 'Kai', 'Max', 'Mia', 'Leo', 'Zoe', 'Sam', 'Noor', 'Ravi', 'Ana', 'Ben', 'Isha', 'Omar', 'Lena')
_CURRENCIES = ('$', '€', '₹')


# ---------------------------------------------------------------- the switch


def short_format(now: datetime | None = None) -> str:
    """Which format this run's Short uses."""
    raw = os.environ.get('SHORTS_FORMAT', FORMAT_CLASSIC).strip().lower().replace('-', '_')
    if raw == FORMAT_TWO_PATHS:
        return FORMAT_TWO_PATHS
    if raw == 'mix':
        hour = (now or datetime.now(timezone.utc)).hour
        return FORMAT_TWO_PATHS if 10 <= hour <= 13 else FORMAT_CLASSIC
    return FORMAT_CLASSIC


# ---------------------------------------------------------------- prompt


PROMPT_BLOCK = """
FORMAT FOR THIS SHORT: TWO PATHS (mandatory; it overrides the general structure guidance above where they differ)
Two people start with the SAME budget and spend it two different, common ways. Finley (you, the narrator, an animated
character, never an advisor) watches both, then picks the smarter path and explains the math. The video shows a 2.5D
game-style road that splits in two: each person walks their own lane, every money step appears as a gate they walk
through, and a budget meter over each lane counts down or up.
- Pick an everyday SPENDING decision with behavioral money math (defaults, small daily leaks, upgrade cycles, fees,
  delivery vs. cooking, renting vs. buying a rarely used thing). Use invented example inputs and work every number.
  Never use savings rates, interest, percentages, investing, returns or inflation in this format.
- Give each person a short first name that works worldwide (for example: {names}). No real people, and
  never call either person Finley (Finley is you).
- Keep it short: the whole narration is 70 to 85 words (about 35 to 40 seconds). Use exactly five beats in this order:
  hook, escalation, pause, revelation, payoff. Give each path 1 or 2 steps and say each step in one short sentence.
- Each path has 1 to 4 steps (prefer 1 or 2). A step is a label (max 24 characters, e.g. "22 cafe lattes") and a signed amount:
  negative for money spent, positive for money kept or earned. Steps happen in the order the narration says them.
- The final total of a path is budget + sum of its steps. Work it out exactly. Both totals and the gap between them
  MUST be spoken in the revelation beat with digits and the currency sign (e.g. "$40", "$112", "a $72 gap").
- Hook (beat 0): state the shared budget and the size of the gap in one line, e.g. "Same $150 coffee money, two
  habits, a $72 gap." Escalation: walk through person 1's steps, then person 2's, in a few concrete spoken lines.
  Pause: silent. Revelation: both totals and the gap. Optionally one more line that multiplies the gap by a whole
  number of periods ("$72 a month is $864 a year"); only multiply the gap, never add interest, growth or returns.
  Payoff: Finley's pick in first person ("I'd take Kai's path...") and the one reason, without
  shaming the other person; the smart path should keep what people enjoy where it can.
- Finley's pick is usually the path with more money left, but can be the other one when the reason is better value
  (state it). Never promise returns, never name a bank, app, brand or country's tax rule.
- Add to the JSON: "two_paths": {{"budget": 150, "currency": "$", "period": "one month",
  "paths": [{{"name": "Ava", "choice": "Cafe latte every workday", "steps": [{{"label": "22 cafe lattes", "amount": -110}}]}},
            {{"name": "Kai", "choice": "Beans + a Friday treat", "steps": [{{"label": "Bag of beans", "amount": -18}},
             {{"label": "4 Friday treats", "amount": -20}}]}}],
  "finley_pick": "Kai", "pick_reason": "Keeps the treat, drops the daily default"}}
  choice: max 30 characters. period: max 16 characters ("one month", "a year", "3 years"). pick_reason: max 44
  characters. currency: one of "$", "€", "₹".
- Give the hook choices the two choice strings, and give the revelation beat a chart with the two names and totals.
""".strip()


CRITIC_NOTE = """
This Short uses the TWO PATHS format: two people start with the same budget and spend it two ways, and Finley (the
narrator, an animated character) picks one path in the first person ("I'd take Kai's path...") with one reason. That
first-person pick is intended, not advice. The `two_paths` totals were already recomputed from the budget and steps by
code and checked against the spoken numbers, so do not reject over them; still reject if a spoken figure is wrong
arithmetic, if the story shames one person, promises returns, or names a bank, app, brand or country tax rule.
""".strip()


def prompt_block() -> str:
    return '\n' + PROMPT_BLOCK.format(names=', '.join(NAME_POOL)) + '\n'


BRIEF_NOTE = (
    'Two-paths format: two people start with the same budget and spend it two common ways; Finley picks the smarter '
    'path. Totals are budget plus the listed steps; say both totals and the gap with digits in the revelation.'
)


# ---------------------------------------------------------------- numbers


def _to_number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        s = value.strip().replace(',', '')
        neg = s.startswith('-') or s.startswith('−')
        m = re.search(r'\d+(?:\.\d+)?', s)
        if not m:
            return None
        return -float(m.group(0)) if neg else float(m.group(0))
    return None


def _clean_amount(v: float) -> float:
    r = round(v, 2)
    return float(int(r)) if r == int(r) else r


def money(value: float, currency: str = '$', *, signed: bool = False) -> str:
    """$1,240 / -$110 / +$18.50"""
    v = _clean_amount(value)
    body = f'{abs(v):,.0f}' if v == int(v) else f'{abs(v):,.2f}'
    sign = '-' if v < 0 else ('+' if signed and v > 0 else '')
    return f'{sign}{currency}{body}'


def _spoken_numbers(text: str) -> list[float]:
    """Every number the narration says, with spelled-out numbers turned into digits first."""
    from engine.renderer.remotion_bridge import digitize

    s = digitize(str(text or ''))
    s = re.sub(r'(?<=\d),(?=\d{3}\b)', '', s)
    out = []
    for m in re.finditer(r'\d+(?:\.\d+)?\s*(k\b)?', s, flags=re.I):
        try:
            v = float(re.match(r'\d+(?:\.\d+)?', m.group(0)).group(0))
        except (AttributeError, ValueError):
            continue
        out.append(v * 1000 if m.group(1) else v)
    return out


def _said(target: float, numbers: list[float]) -> bool:
    t = abs(_clean_amount(target))
    return any(abs(n - t) <= 0.5 for n in numbers)


# ---------------------------------------------------------------- normalize and check


def normalize(raw) -> tuple[dict | None, str]:
    """Return (clean two_paths dict with worked totals, '') or (None, reason it can't be used)."""
    if not isinstance(raw, dict):
        return None, 'Add a "two_paths" object for the two-paths format.'
    budget = _to_number(raw.get('budget'))
    if budget is None or budget <= 0:
        return None, 'two_paths.budget must be a positive number (the shared starting budget).'
    currency = str(raw.get('currency') or '$').strip()
    if currency not in _CURRENCIES:
        currency = '$'
    period = re.sub(r'\s+', ' ', str(raw.get('period') or '')).strip()[:16]
    paths_in = raw.get('paths')
    if not isinstance(paths_in, list) or len(paths_in) != 2:
        return None, 'two_paths.paths must hold exactly two people.'
    paths = []
    for i, p in enumerate(paths_in):
        if not isinstance(p, dict):
            return None, f'two_paths.paths[{i}] must be an object.'
        name = re.sub(r'[^A-Za-z\' -]', '', str(p.get('name') or '')).strip()[:10]
        if not name:
            return None, f'Give person {i + 1} a short first name.'
        choice = re.sub(r'\s+', ' ', str(p.get('choice') or '')).strip()
        if not choice or len(choice) > 30:
            return None, f"{name}'s choice must be 1-30 characters."
        steps_in = p.get('steps')
        if not isinstance(steps_in, list) or not 1 <= len(steps_in) <= MAX_STEPS:
            return None, f"{name} needs 1-{MAX_STEPS} steps."
        steps = []
        for s in steps_in:
            if not isinstance(s, dict):
                return None, f"{name}'s steps must be objects with label and amount."
            label = re.sub(r'\s+', ' ', str(s.get('label') or '')).strip()
            amount = _to_number(s.get('amount'))
            if not label or len(label) > 24:
                return None, f"Each of {name}'s step labels must be 1-24 characters."
            if amount is None or amount == 0:
                return None, f"Step '{label}' needs a nonzero amount (negative = spent)."
            if abs(amount) > budget * 20:
                return None, f"Step '{label}' is out of scale with the {money(budget, currency)} budget."
            steps.append({'label': label, 'amount': _clean_amount(amount)})
        end = _clean_amount(budget + sum(s['amount'] for s in steps))
        paths.append({'name': name, 'choice': choice, 'steps': steps, 'end': end})
    if any(p['name'].casefold() == 'finley' for p in paths):
        return None, 'Finley is the narrator, not one of the two people. Give both people other first names.'
    if paths[0]['name'].casefold() == paths[1]['name'].casefold():
        return None, 'Give the two people different names.'
    if paths[0]['end'] == paths[1]['end']:
        return None, 'The two paths must end on different totals.'
    pick_raw = raw.get('finley_pick')
    pick = None
    if isinstance(pick_raw, (int, float)) and not isinstance(pick_raw, bool) and int(pick_raw) in (0, 1, 2):
        # 1 and 2 count from one (the prompt's "path 1/2"); 0 means the first path
        pick = 1 if int(pick_raw) == 2 else 0
    elif isinstance(pick_raw, str):
        low = pick_raw.strip().casefold()
        for i, p in enumerate(paths):
            if low in (p['name'].casefold(), f'path {i + 1}', 'ab'[i], str(i + 1)):
                pick = i
    if pick is None:
        pick = 0 if paths[0]['end'] > paths[1]['end'] else 1
    reason = re.sub(r'\s+', ' ', str(raw.get('pick_reason') or '')).strip()[:44]
    gap = _clean_amount(abs(paths[0]['end'] - paths[1]['end']))
    return {
        'budget': _clean_amount(budget),
        'currency': currency,
        'period': period,
        'paths': paths,
        'finley_pick': pick,
        'pick_reason': reason,
        'gap': gap,
    }, ''


_GROWTH_RE = re.compile(
    r'\d\s*%|\bpercent\b|\binterest\b|\binflation\b|\binvest|\breturns?\b|\bcompound|\bAPR\b|\byield|'
    r'\bstocks?\b|\bfunds?\b|\bcrypto|\bpurchasing power\b',
    re.IGNORECASE,
)


def check_spending_only(tp: dict, beats: list, title: str = '') -> str:
    """Two-paths stories are about spending choices worked in plain dollars. Rates, returns and inflation need
    assumptions the road can't show honestly, so they stay in classic Shorts. Returns an error or ''."""
    texts = [title] + [p['choice'] for p in tp['paths']] + [s['label'] for p in tp['paths'] for s in p['steps']]
    texts += [str(b.get('spoken_text') or '') for b in beats if isinstance(b, dict)]
    hit = next((m.group(0) for t in texts for m in [_GROWTH_RE.search(t)] if m), '')
    if hit:
        return (f'Two-paths stories compare two ways of SPENDING the same money; "{hit.strip()}" brings in rates, '
                'returns or inflation. Pick an everyday spending choice instead (no percentages, interest or investing).')
    return ''


def check_narration(tp: dict, beats: list) -> str:
    """The narration must say the shared budget, both totals and the gap. Returns an error or ''."""
    spoken = ' '.join(str(b.get('spoken_text') or '') for b in beats if isinstance(b, dict))
    nums = _spoken_numbers(spoken)
    cur = tp['currency']
    missing = []
    if not _said(tp['budget'], nums):
        missing.append(f"the shared budget {money(tp['budget'], cur)}")
    for p in tp['paths']:
        if not _said(p['end'], nums):
            missing.append(f"{p['name']}'s total {money(p['end'], cur)}")
    if not _said(tp['gap'], nums):
        missing.append(f"the gap {money(tp['gap'], cur)}")
    if missing:
        worked = '; '.join(
            f"{p['name']}: {money(tp['budget'], cur)} "
            + ' '.join(f"{'-' if s['amount'] < 0 else '+'} {money(abs(s['amount']), cur)}" for s in p['steps'])
            + f" = {money(p['end'], cur)}"
            for p in tp['paths']
        )
        return (
            'Two-paths narration must say ' + ', '.join(missing) + ' with digits. '
            f'Worked totals from your steps: {worked}; gap {money(tp["gap"], cur)}.'
        )
    return ''


def revelation_chart(tp: dict) -> dict:
    period = tp.get('period') or ''
    title = f'After {period}' if period and len(period) <= 16 else 'Money left'
    title = title[:22]
    return {
        'chart_type': 'versus_dossier',
        'side': 'right',
        'title': title,
        'rows': [
            {'label': p['name'][:15], 'value': money(p['end'], tp['currency'])[:12]} for p in tp['paths']
        ],
    }


def _pick_from_payoff(tp: dict, beats: list) -> int | None:
    """Which path Finley names in the payoff ("I'd take Kai's path"), or None when it can't be told."""
    text = ' '.join(str(b.get('spoken_text') or '') for b in beats
                    if isinstance(b, dict) and b.get('story_role') == 'payoff')
    names = [p['name'] for p in tp['paths']]
    owned = [i for i, n in enumerate(names)
             if re.search(rf"\b{re.escape(n)}['’]s\s+(path|way|plan|choice|move|side|road)\b", text, re.I)]
    if len(owned) == 1:
        return owned[0]
    said = [i for i, n in enumerate(names) if re.search(rf"\b{re.escape(n)}\b", text, re.I)]
    return said[0] if len(said) == 1 else None


def apply(script: dict) -> str:
    """Normalize script['two_paths'] in place and line the hook and revelation up with it.

    Returns '' when the script is a valid two-paths Short, otherwise the reason (and leaves the script classic).
    """
    if not isinstance(script, dict):
        return 'Script must be a JSON object.'
    tp, err = normalize(script.get('two_paths'))
    if err:
        # keep the writer's block so a revision can fix it; without short_format it renders as a classic Short
        script.pop('short_format', None)
        return err
    beats = script.get('beats') if isinstance(script.get('beats'), list) else []
    err = check_spending_only(tp, beats, str(script.get('title') or '')) or check_narration(tp, beats)
    script['two_paths'] = tp
    if err:
        script.pop('short_format', None)
        return err
    spoken_pick = _pick_from_payoff(tp, beats)
    if spoken_pick is not None:
        # what Finley says out loud decides the highlighted lane, so the picture never contradicts the voice
        tp['finley_pick'] = spoken_pick
    script['short_format'] = FORMAT_TWO_PATHS
    for b in beats:
        if not isinstance(b, dict):
            continue
        role = b.get('story_role')
        if role == 'hook':
            b['choices'] = [p['choice'] for p in tp['paths']]
        elif role == 'revelation':
            b['chart'] = revelation_chart(tp)
            b['pose'] = 'explaining_chart_right'
    return ''


def is_two_paths(script: dict) -> bool:
    return isinstance(script, dict) and script.get('short_format') == FORMAT_TWO_PATHS and isinstance(script.get('two_paths'), dict)


# ---------------------------------------------------------------- render props


_NUM_WORDS = {
    'zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve',
    'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen', 'twenty', 'thirty', 'forty',
    'fifty', 'sixty', 'seventy', 'eighty', 'ninety', 'hundred', 'thousand', 'million',
}


def _bare(word: str) -> str:
    return re.sub(r"[^a-z0-9]", '', str(word).casefold())


def _caption_numbers(words: list[dict]) -> list[tuple[float, list[float]]]:
    """(start, numbers) per caption word. Spelled-out amounts span several words ("one hundred sixty
    dollars"), so a run of number words is read as one amount, timed at its first word."""
    bare = [_bare(w['word']) for w in words]
    out = []
    for i, w in enumerate(words):
        b = bare[i]
        is_num = b in _NUM_WORDS or any(ch.isdigit() for ch in b)
        prev_num = i > 0 and (bare[i - 1] in _NUM_WORDS or bare[i - 1] in ('a', 'and') and i > 1 and bare[i - 2] in _NUM_WORDS)
        if not is_num or (b in _NUM_WORDS and prev_num):
            out.append((float(w['start']), []))
            continue
        start = i - 1 if b in ('hundred', 'thousand') and i > 0 and bare[i - 1] in ('a', 'one') else i
        run = ' '.join(str(x['word']) for x in words[start:i + 8])
        nums = _spoken_numbers(re.sub(r'^\s*a\s+', 'one ', run, flags=re.I))
        out.append((float(words[start]['start']), nums[:1]))
    return out


def render_props(script: dict, beats: list[dict], caption_words: list[dict]) -> dict | None:
    """Props for the Remotion template: each step gets the time its gate is reached.

    A step lands when its amount is said, if the narration says it; the rest are spread evenly between those
    anchors across the escalation and revelation.
    """
    if not is_two_paths(script):
        return None
    tp = script['two_paths']
    esc = next((b for b in beats if b.get('story_role') == 'escalation'), None)
    pause = next((b for b in beats if b.get('story_role') == 'pause'), None)
    if esc is None:
        return None
    win_a = float(esc.get('voice_start') or esc['start']) + 0.5
    win_b = float((pause or esc)['start']) - 0.2
    if win_b - win_a < 2.0:
        win_b = win_a + 2.0
    words = [w for w in caption_words if win_a - 0.5 <= float(w['start']) <= win_b + 0.2]
    word_nums = _caption_numbers(words)

    def spoken_at(amount: float, after: float) -> float | None:
        for t, nums in word_nums:
            if t >= after and _said(amount, nums):
                return max(win_a, min(win_b, t + 0.15))
        return None

    order = [(pi, si) for pi, p in enumerate(tp['paths']) for si in range(len(p['steps']))]
    times: dict[tuple[int, int], float | None] = {}
    cursor = win_a - 0.5
    for key in order:
        pi, si = key
        t = spoken_at(tp['paths'][pi]['steps'][si]['amount'], cursor)
        times[key] = t
        if t is not None:
            cursor = t
    # spread the unanchored steps between their anchored neighbours
    i = 0
    while i < len(order):
        if times[order[i]] is not None:
            i += 1
            continue
        j = i
        while j < len(order) and times[order[j]] is None:
            j += 1
        lo = times[order[i - 1]] if i > 0 else win_a
        hi = times[order[j]] if j < len(order) else win_b
        n = j - i
        for k in range(n):
            times[order[i + k]] = lo + (hi - lo) * (k + 1) / (n + 1)
        i = j
    # keep gates at least 0.7 s apart so each one can be read
    prev = None
    for key in order:
        if prev is not None and times[key] < prev + 0.7:
            times[key] = prev + 0.7
        prev = times[key]
    cur = tp['currency']
    return {
        'budget': tp['budget'],
        'currency': cur,
        'period': tp.get('period') or '',
        'gap': tp['gap'],
        'pick': tp['finley_pick'],
        'pickReason': tp.get('pick_reason') or '',
        'paths': [
            {
                'name': p['name'],
                'choice': p['choice'],
                'end': p['end'],
                'steps': [
                    {'label': s['label'], 'amount': s['amount'], 'at': round(times[(pi, si)], 3),
                     'text': money(s['amount'], cur, signed=True)}
                    for si, s in enumerate(p['steps'])
                ],
            }
            for pi, p in enumerate(tp['paths'])
        ],
    }


# ---------------------------------------------------------------- samples (zero-cost previews, math checked in tests)


def _beat(role, spoken, *, scene='explainer', pose='explaining', pause=0.25, badge=''):
    return {
        'story_role': role, 'scene': scene, 'pose': pose, 'camera_motion': 'steady',
        'spoken_text': spoken, 'badge_text': badge, 'pause_after_sec': pause,
    }


SAMPLE_SCRIPTS = [
    {
        'title': 'Same Coffee Budget, a $72 Gap Every Month',
        'description': 'Two people, the same $150 a month for coffee. One buys a latte every workday, the other '
                       'brews at home and keeps a Friday treat. The gap is $72 a month.',
        'tags': ['coffee budget', 'money habits', 'everyday money math'],
        'margin_rule': 'Margin Rule: make the cheap option the default, keep the treat—which explains why',
        'story_arc': 'everyday_45_55s',
        'two_paths': {
            'budget': 150, 'currency': '$', 'period': 'one month',
            'paths': [
                {'name': 'Ava', 'choice': 'Cafe latte every workday',
                 'steps': [{'label': '22 cafe lattes', 'amount': -110}]},
                {'name': 'Kai', 'choice': 'Home brew + Friday treat',
                 'steps': [{'label': 'Bag of beans', 'amount': -18}, {'label': '4 Friday lattes', 'amount': -20}]},
            ],
            'finley_pick': 'Kai', 'pick_reason': 'Keeps the treat, drops the daily default',
        },
        'beats': [
            _beat('hook', 'Same $150 coffee money, two habits, a $72 gap.', scene='cafe', pose='explaining', pause=0.5,
                  badge='Same $150 budget'),
            _beat('escalation', "Ava grabs a $5 latte every workday. Twenty-two workdays is $110, so she's left with $40. Kai buys an $18 bag of beans and a $5 Friday latte. That's $38 for the month.", scene='cafe', pose='looking_right'),
            _beat('pause', '', scene='thinking_pause', pose='thinking', pause=0.6),
            _beat('revelation', 'Ava ends at $40, Kai at $112. Same love of coffee, a $72 gap, or $864 a year.', pose='explaining_chart_right'),
            _beat('payoff', "I'd take Kai's path. The treat stays, the cheap option is just the default.",
                  scene='cafe', pose='confident', pause=0.2),
        ],
    },
    {
        'title': 'Same Food Budget, Why One Ends With $124',
        'description': 'Two people with the same $400 a month for food. One orders delivery eight times, the other '
                       'twice and cooks more. The gap is $108 a month.',
        'tags': ['food budget', 'delivery fees', 'everyday money math'],
        'margin_rule': 'Margin Rule: count the fee, not just the food—which explains why',
        'story_arc': 'everyday_45_55s',
        'two_paths': {
            'budget': 400, 'currency': '$', 'period': 'one month',
            'paths': [
                {'name': 'Max', 'choice': 'Delivery 8 times a month',
                 'steps': [{'label': 'Groceries', 'amount': -160}, {'label': '8 deliveries', 'amount': -224}]},
                {'name': 'Mia', 'choice': 'Delivery twice, cook more',
                 'steps': [{'label': 'Groceries', 'amount': -220}, {'label': '2 deliveries', 'amount': -56}]},
            ],
            'finley_pick': 'Mia', 'pick_reason': 'Still orders in, skips six fees',
        },
        'beats': [
            _beat('hook', 'Same $400 food budget, and one ends $108 ahead.', scene='living_room_storm',
                  pose='explaining', pause=0.5, badge='Same $400 budget'),
            _beat('escalation', "Max spends $160 on groceries, then orders in eight times at about $28 with fees and tip. That's $224. Mia spends $220 on groceries and orders in twice. That's $56.", scene='living_room_storm', pose='looking_right'),
            _beat('pause', '', scene='thinking_pause', pose='thinking', pause=0.6),
            _beat('revelation', 'Max ends the month with $16. Mia ends with $124. A $108 gap, or $1,296 a year.', pose='explaining_chart_right'),
            _beat('payoff', "I'd take Mia's path. Two nights off cooking, minus six rounds of fees.", scene='living_room_storm', pose='confident', pause=0.2),
        ],
    },
    {
        'title': 'Same Phone Money, $1,110 Apart in 3 Years',
        'description': 'Two people with the same $3,000 for phones over three years. One upgrades every year, the '
                       'other keeps one phone and swaps the battery. The gap is $1,110.',
        'tags': ['phone upgrade', 'money habits', 'everyday money math'],
        'margin_rule': 'Margin Rule: price the upgrade per year you keep it—which explains why',
        'story_arc': 'everyday_45_55s',
        'two_paths': {
            'budget': 3000, 'currency': '$', 'period': '3 years',
            'paths': [
                {'name': 'Ana', 'choice': 'New phone every year',
                 'steps': [{'label': 'Year 1 phone', 'amount': -1000}, {'label': 'Year 2 upgrade', 'amount': -600},
                           {'label': 'Year 3 upgrade', 'amount': -600}]},
                {'name': 'Ben', 'choice': 'One phone, new battery',
                 'steps': [{'label': 'Year 1 phone', 'amount': -1000}, {'label': 'Battery swap', 'amount': -90}]},
            ],
            'finley_pick': 'Ben', 'pick_reason': 'Same phone life, $1,110 kept',
        },
        'beats': [
            _beat('hook', 'Same $3,000 for phones, and a $1,110 gap.', scene='office_desk', pose='explaining',
                  pause=0.5, badge='Same $3,000 budget'),
            _beat('escalation', 'Ana buys a $1,000 phone and upgrades every year. Trade-in covers $400, so each upgrade costs $600. Ben keeps the same $1,000 phone and pays $90 for a battery in year three.', scene='office_desk', pose='looking_right'),
            _beat('pause', '', scene='thinking_pause', pose='thinking', pause=0.6),
            _beat('revelation', "After three years Ana has $800 left, Ben has $1,910. That's $1,110, about $370 a year for a newer phone.", pose='explaining_chart_right'),
            _beat('payoff', "I'd take Ben's path. A yearly upgrade quietly costs more than it feels.", scene='office_desk', pose='confident', pause=0.2),
        ],
    },
]


def sample_script(index: int | None = None) -> dict:
    import copy

    if index is None:
        try:
            index = int(os.environ.get('SAMPLE_INDEX', '0'))
        except ValueError:
            index = 0
    script = copy.deepcopy(SAMPLE_SCRIPTS[index % len(SAMPLE_SCRIPTS)])
    err = apply(script)
    if err:
        raise ValueError(f'two-paths sample {index} is inconsistent: {err}')
    return script
