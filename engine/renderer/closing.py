import re

from engine.agents.script_packaging_rules import (
    ABRUPT_DEAD_STOP_RE,
    has_banned_meta_label,
    strip_banned_meta_labels,
)

_DEFAULT_MARGIN_RULES: tuple[tuple[str, str], ...] = (
    (r'bulk|bundles?|packs?|bags?|grams?|ounces?|shrinkflation', 'Margin Rule: price the unit weight, never the size of the bag.'),
    (r'shipping|delivery|cart|basket', 'Margin Rule: never spend extra dollars just to dodge a smaller fee.'),
    (r'refills?|add-ons?', 'Margin Rule: divide the bundle by real uses before tapping buy.'),
    (r'fees?|tickets?|takeout|cashback|rewards?|bogo', 'Margin Rule: judge every deal by the final receipt, never the sticker.'),
    (r'subscriptions?|free trials?|autopay|recurring', 'Margin Rule: price every monthly plan as its full annual bill.'),
    (r'interest|apr|installments?|minimum payments?|loans?|debt', 'Margin Rule: compare total dollars out, never just the monthly bill.'),
    (r'hourly|commute|raise|overtime|salary|paycheck', 'Margin Rule: divide net pay by every hour the job actually takes.'),
    (r'deductibles?|premiums?|warrant(?:y|ies)|rent(?:ing)?|depreciation', 'Margin Rule: price the likely annual total, never the monthly teaser.'),
    (r'compounding|inflation|purchasing power|rule of 72|idle cash', 'Margin Rule: small steady percentages beat big one-off headline promises.'),
    (r'sunk cost|impulse|decoy|mental accounting|opportunity cost', 'Margin Rule: price what each dollar gives up next, not what you already spent.'),
)
_DEFAULT_SHORT_RULE = 'Margin Rule: check the full total before the next trade-off.'
_SUBSCRIBE_OR_THIRD_PERSON_RE = re.compile(
    r'\b(?:subscribe|follow\s+for\s+more|share\s+this\s+with\s+(?:a\s+friend|someone)|comment\s+below)\b',
    re.IGNORECASE,
)
_LOOP_BRIDGE_TAIL_RE = re.compile(
    r'(?:'
    r'\b(?:because|since|unless|until|before|whether\s+to|instead\s+of|'
    r'explains?\s+why|shows?\s+why|wonder\s+why|remember\s+why|that\x27s\s+why|which\s+is\s+why|'
    r'ask\s+yourself|look\s+closer\s+at|assuming|guessing|why|how)\s*'
    r'|(?:—|\.\.\.)\s*$'
    r')$',
    re.IGNORECASE,
)
_IMPERATIVE_HOOK_RE = re.compile(
    r'^(?:pay|spend|save|keep|take|buy|pick|choose|skip|grab|check|cancel|wait|split|clear|drain|put|add|cut)\b',
    re.IGNORECASE,
)
_AUX_HOOK_RE = re.compile(r'^(?:is|are|do|does|did|can|could|will|would|should|have|has)\b', re.IGNORECASE)


def is_loop_bridge_ending(text: str) -> bool:
    """Return True when a Short closing/Margin Rule ends with an open forward-leading loop bridge."""
    cleaned = (text or '').strip()
    if not cleaned:
        return False
    if ABRUPT_DEAD_STOP_RE.search(cleaned) or _SUBSCRIBE_OR_THIRD_PERSON_RE.search(cleaned):
        return False
    if cleaned[-1] in '.!?':
        return False
    return bool(_LOOP_BRIDGE_TAIL_RE.search(cleaned))


def ensure_margin_rule_colon(text: str) -> str:
    """Ensure every Margin Rule string starts with 'Margin Rule: ' so TTS always pauses cleanly on the colon."""
    cleaned = (text or '').strip()
    if not cleaned:
        return ''
    if re.match(r'^margin\s+rule\b', cleaned, re.IGNORECASE):
        return re.sub(r'^margin\s+rule\b(?:\s*[:\-–—])?\s*', 'Margin Rule: ', cleaned, count=1, flags=re.IGNORECASE)
    return cleaned


def bridge_margin_rule_to_hook(rule: str, hook_text: str = '') -> str:
    """Ensure a Short Margin Rule grammatically and rhythmically bridges back into Beat 1's opening hook."""
    cleaned = ensure_margin_rule_colon(strip_banned_meta_labels(rule or '').strip())
    if not cleaned:
        return ''
    if is_loop_bridge_ending(cleaned):
        return cleaned

    stem = re.sub(r'[.!?;:\s]+$', '', cleaned).strip()
    if not stem:
        return ''
    hook = (hook_text or '').strip()
    hook_low = hook.casefold()
    stem_low = stem.casefold()

    if _IMPERATIVE_HOOK_RE.match(hook_low):
        connector = '—so next time ask whether to' if 'before ' in stem_low else '—before deciding whether to'
    elif _AUX_HOOK_RE.match(hook_low):
        connector = '—so ask yourself'
    elif hook_low.startswith(('why ', 'how ', 'what ')):
        connector = '—so look closer at'
    elif hook.endswith('?'):
        connector = '—which explains why'
    elif re.search(r'\bbecause\b', stem_low):
        # Never say "because" twice in one breath ("start now, because time wins, because").
        connector = '—which explains why'
    else:
        connector = ', because'
    return f'{stem}{connector}'


_SENTENCE_SPLIT_RE = re.compile(r'(?<=[.!?])\s+(?=["“]?[A-Z$])')
_SPOKEN_RULE_RE = re.compile(r'^["“]?(?:the\s+|my\s+|so\s+the\s+|here\W?s\s+the\s+)?margin\s+rule\b', re.IGNORECASE)


def drop_spoken_margin_rule(text: str) -> str:
    """Remove a Margin Rule sentence from a payoff beat when the closing card says the rule anyway.

    Recent Shorts said the rule twice in the last ten seconds ("Margin Rule: compare monthly gains..."
    in the payoff, then "Margin Rule: compare monthly gains..." again on the closing card). A person
    says it once. Returns the text unchanged when nothing would be left.
    """
    cleaned = (text or '').strip()
    if not cleaned:
        return cleaned
    sentences = _SENTENCE_SPLIT_RE.split(cleaned)
    kept = [s for s in sentences if not _SPOKEN_RULE_RE.match(s.strip())]
    if len(kept) == len(sentences) or not kept:
        return cleaned
    return ' '.join(s.strip() for s in kept).strip()


def _clean_margin_rule(candidate: str) -> str:
    text = ensure_margin_rule_colon(strip_banned_meta_labels(candidate or '').strip())
    if not text or text.endswith('?'):
        return ''
    if has_banned_meta_label(text) or _SUBSCRIBE_OR_THIRD_PERSON_RE.search(text) or ABRUPT_DEAD_STOP_RE.search(text):
        return ''
    words = text.split()
    if not 4 <= len(words) <= 20:
        return ''
    return text


def closing_line(
    config: dict,
    narration: str,
    *,
    video_format: str = 'long',
    script_data: dict | None = None,
) -> str:
    """Select the closing narration: a seamless loop-bridged Margin Rule for Shorts, or binary question for long-form."""
    if video_format == 'short':
        hook_text = ''
        if isinstance(script_data, dict):
            beats = script_data.get('beats') or []
            if beats and isinstance(beats[0], dict):
                hook_text = str(beats[0].get('spoken_text') or '').strip()
            explicit = _clean_margin_rule(str(script_data.get('margin_rule', '')))
            if explicit:
                return bridge_margin_rule_to_hook(explicit, hook_text)
        search_blob = narration or ''
        if isinstance(script_data, dict) and script_data.get('title'):
            search_blob = f"{script_data['title']} {search_blob}".strip()
        for terms, line in config.get('margin_rules', _DEFAULT_MARGIN_RULES):
            if re.search(r'\b(?:' + terms + r')\b', search_blob, re.IGNORECASE):
                cleaned = _clean_margin_rule(line)
                if cleaned:
                    return bridge_margin_rule_to_hook(cleaned, hook_text)
        fallback = _clean_margin_rule(config.get('short_takeaway_default', _DEFAULT_SHORT_RULE))
        return bridge_margin_rule_to_hook(fallback or _DEFAULT_SHORT_RULE, hook_text)

    if (narration or '').rstrip().endswith('?'):
        return config.get('takeaway_fallback', 'Compare the full total before the next trade-off.')
    if isinstance(script_data, dict):
        primary_blob = ' '.join(
            [str(script_data.get('title', '')), str((script_data.get('scenes') or [{}])[-1].get('spoken_text', ''))]
        ).strip()
        if primary_blob:
            for terms, line in config.get('share_lines', []):
                if re.search(r'\b(?:' + terms + r')\b', primary_blob, re.IGNORECASE):
                    return line
    for terms, line in config.get('share_lines', []):
        if re.search(r'\b(?:' + terms + r')\b', narration, re.IGNORECASE):
            return line
    return config['spoken_text']
