"""Shared script, math-consistency, title, and ending/CTA validation for Shorts and long-form."""
from __future__ import annotations

import re

PILLAR_HASHTAGS: dict[str, list[str]] = {
    'compounding': ['#CompoundInterest', '#WealthMath', '#InvestingMath', '#TimeValue'],
    'inflation_drag': ['#InflationMath', '#PurchasingPower', '#CostOfLiving', '#RealReturns'],
    'unit_price_math': ['#UnitPrice', '#GroceryMath', '#SmartShopping', '#Shrinkflation'],
    'hidden_fees': ['#HiddenFees', '#CheckoutMath', '#MoneyLeaks', '#SubscriptionAudit'],
    'savings_vs_investing': ['#DebtVsSavings', '#EmergencyFund', '#HouseholdBudget', '#APRMath'],
    'behavioral_trap': ['#BehavioralFinance', '#MoneyPsychology', '#SpendingHabits', '#SmartSpending'],
}

GENERAL_US_UK_HASHTAGS: tuple[str, ...] = (
    '#PersonalFinance', '#MoneyMath', '#CostOfLiving', '#FinancialLiteracy', '#SmartMoney',
)

TAKEAWAY_TEMPLATES: tuple[str, ...] = (
    '{rule}',
    'Takeaway: {rule}',
    'Rule to remember — {rule}',
)


def clean_packaging_text(value: str) -> str:
    """Strip angle brackets and control characters from metadata text."""
    return re.sub(r'[<>\x00-\x1f\x7f]', ' ', value or '').strip()


def rotate_list(items: list[str], offset: int) -> list[str]:
    """Deterministically rotate a tag/template list by offset."""
    if not items:
        return []
    shift = offset % len(items)
    return items[shift:] + items[:shift]

CHANNEL_SUFFIX_RE = re.compile(r'\s*(?:\||-|—|–)\s*(?:Margin\s+of\s+Math|@marginofmath)\b.*$', re.IGNORECASE)
_BANNED_META_LABEL_RE = re.compile(
    r'(?:^|\s)[•●▪▸▹◆◇⚡★\-–—]*\s*\b(?:the\s+math|the\s+catch|ledger|verified)\b[:\-–—\s]*',
    re.IGNORECASE,
)
_SCRIPT_BEAT_BAR_RE = re.compile(
    r'\bhook\b\s*(?:->|→|>|/|\||—|–|-)\s*\btrap\b(?:\s*(?:->|→|>|/|\||—|–|-)\s*\b(?:math|payoff)\b)*',
    re.IGNORECASE,
)

_NUMBER_WORDS_RE = re.compile(
    r'\b(?:'
    r'zero|one|two|three|four|five|six|seven|eight|nine|ten|'
    r'eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|'
    r'twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|'
    r'half|twice|double|triple|percent|bucks|dollars?|pounds?|euros?|cents?|pence'
    r')\b',
    re.IGNORECASE,
)
_DIGIT_RE = re.compile(r'(?:[$£€]\s*)?\d+(?:,\d{3})*(?:\.\d+)?%?')

_TEXTBOOK_OPENING_RE = re.compile(
    r'^\s*(?:'
    r'(?:what\s+is|definition\s+of|understanding|let\'?s\s+define|in\s+economics|in\s+finance)\b'
    r'|(?:[a-z][a-z\s-]{2,32}\s+(?:is\s+defined\s+as|refers\s+to|means\s+when|is\s+a\s+(?:financial|economic)\s+term))'
    r')',
    re.IGNORECASE,
)

_SOFT_QUESTION_OPENER_RE = re.compile(
    r'^\s*(?:'
    r'have\s+you\s+ever|did\s+you\s+know|do\s+you\s+ever|ever\s+wondered|ever\s+noticed|'
    r'what\s+if\s+you|imagine\s+(?:you|having|if)|let\'?s\s+(?:talk|look|break)|'
    r'want\s+to\s+know|think\s+about\s+this|here\'?s\s+(?:why|how)\s+(?:people|most)'
    r')\b',
    re.IGNORECASE,
)

_VERBAL_SUBSCRIBE_RE = re.compile(
    r'\b(?:'
    r'subscribe|hit\s+subscribe|like\s+and\s+subscribe|smash\s+(?:that\s+)?like|'
    r'ring\s+the\s+bell|turn\s+on\s+notifications|follow\s+for\s+more'
    r')\b',
    re.IGNORECASE,
)

_THIRD_PERSON_CTA_RE = re.compile(
    r'\b(?:'
    r'share\s+this\s+with\s+(?:a\s+friend|someone)|'
    r'send\s+this\s+to\s+(?:a\s+friend|someone)|'
    r'tag\s+(?:a\s+friend|someone)|'
    r'for\s+anyone\s+who\s+\w+.*\bso\s+they\b|'
    r'the\s+viewer\b'
    r')',
    re.IGNORECASE,
)

_CTA_PHRASE_RE = re.compile(
    r'\b(?:'
    r'comment\s+below|let\s+me\s+know|tell\s+us\s+in\s+the\s+comments|'
    r'share\s+this|send\s+this|subscribe|follow\s+for\s+more|check\s+out\s+our'
    r')\b',
    re.IGNORECASE,
)

_PASSIVE_SHORT_ENDING_RE = re.compile(
    r'\b(?:'
    r'what\s+do\s+you\s+think|which\s+(?:side|option|one)\s+(?:wins|would\s+you\s+pick)|'
    r'which\s+wins\s+in\s+your\s+week'
    r')\b',
    re.IGNORECASE,
)

_CURRENCY_RE = re.compile(r'[$£€]')
_BANNED_DISPLAY_STAMP_RE = re.compile(
    r'\b(?:ACT\s+(?:[1-3]|I{1,3})\b(?=\s*[:·\-—]|$)|BEAT\s+\d+|HOOK\s*:|STAGE\s+\d+)\b',
    re.IGNORECASE,
)

_YPP_ADVISOR_OR_CLAIM_RE = re.compile(
    r'\b(?:'
    r'i\s+am\s+(?:a|your)\s+(?:certified\s+)?financial\s+(?:advisor|adviser|planner)|'
    r'as\s+your\s+(?:financial\s+)?(?:advisor|adviser|planner|fiduciary)|'
    r'my\s+(?:wealth|advisory)\s+clients|'
    r'guaranteed\s+(?:return|returns|profit|profits|income|passive\s+income|yield)|'
    r'risk[\s-]free\s+(?:return|returns|profit|income)|'
    r'double\s+your\s+money\s+(?:fast|overnight|guaranteed)|'
    r'get\s+rich\s+quick|'
    r'become\s+a\s+millionaire\s+(?:overnight|fast|in\s+\d+\s+days)'
    r')\b',
    re.IGNORECASE,
)

_HEADLINE_NUM_RE = re.compile(r'(?:[$£€]\s*)?\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[kKmM]\b|%?)')
_DOUBLE_CLAIM_RE = re.compile(r'\b(?:double|doubles|doubled|2x|twice\s+as\s+much)\b', re.IGNORECASE)
_FIFTY_PCT_RE = re.compile(r'(?:\+?\s*50\s*%|50\s*percent\s+(?:more|increase|higher|extra)|1\.5x)\b', re.IGNORECASE)
_TRUE_DOUBLE_RE = re.compile(r'(?:100\s*%|100\s*percent\s+(?:more|increase)|2x|double|doubles|doubled|twice)\b', re.IGNORECASE)

_TENS = {
    'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50,
    'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
}
_ONES = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9,
}
_TEENS = {
    'ten': 10, 'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14,
    'fifteen': 15, 'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
}


def strip_channel_suffix(title: str) -> str:
    """Remove trailing '| Margin of Math' or similar channel suffixes from a title."""
    return CHANNEL_SUFFIX_RE.sub('', title or '').strip()


def has_banned_meta_label(text: str) -> bool:
    """Return True if text contains banned stamps/meta-labels ('LEDGER', 'VERIFIED', 'THE MATH', 'THE CATCH', or script-beat bars)."""
    raw = text or ''
    return bool(_BANNED_META_LABEL_RE.search(raw) or _SCRIPT_BEAT_BAR_RE.search(raw))


def strip_banned_meta_labels(text: str) -> str:
    """Strip banned meta-labels ('LEDGER', 'VERIFIED', 'THE MATH', 'THE CATCH', and script-beat bars)."""
    cleaned = _SCRIPT_BEAT_BAR_RE.sub(' ', text or '')
    cleaned = _BANNED_META_LABEL_RE.sub(' ', cleaned)
    return re.sub(r'\s{2,}', ' ', cleaned).strip()


def _first_sentence(text: str) -> str:
    parts = re.split(r'(?<=[.!?])\s+', (text or '').strip(), maxsplit=1)
    return parts[0] if parts else ''


def _has_concrete_number(text: str) -> bool:
    return bool(_DIGIT_RE.search(text) or _NUMBER_WORDS_RE.search(text))


def has_banned_display_stamp(text: str) -> bool:
    """Return True if on-screen UI text contains banned meta-labels or ACT/BEAT/HOOK stamps."""
    raw = text or ''
    return bool(has_banned_meta_label(raw) or _BANNED_DISPLAY_STAMP_RE.search(raw))


def validate_ypp_compliance(full_text: str) -> str:
    """Enforce Finley animated educational framing (no fake advisor personas or get-rich/guaranteed claims)."""
    if _YPP_ADVISOR_OR_CLAIM_RE.search(full_text or ''):
        return (
            'Keep Finley framed strictly as an animated educational character; '
            'remove fake financial-advisor personas, guaranteed-return, or get-rich claims.'
        )
    return ''


def _normalize_numeric_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in _HEADLINE_NUM_RE.findall(text):
        lower_m = match.strip().lower()
        mult = 1000.0 if lower_m.endswith('k') else (1_000_000.0 if lower_m.endswith('m') else 1.0)
        core = re.sub(r'[^0-9.]', '', match)
        if '.' in core:
            core = core.rstrip('0').rstrip('.')
        if core:
            if mult > 1.0:
                try:
                    scaled = float(core) * mult
                    tokens.add(str(int(scaled)) if scaled.is_integer() else f'{scaled:g}')
                except ValueError:
                    tokens.add(core)
            else:
                tokens.add(core)
    words = re.findall(r'[a-z]+', text.lower())
    total = 0
    current = 0
    active = False

    def _flush() -> None:
        nonlocal total, current, active
        if active:
            tokens.add(str(total + current))
        total = 0
        current = 0
        active = False

    i = 0
    while i < len(words):
        w = words[i]
        if w == 'and' and active and i + 1 < len(words) and (
            words[i + 1] in _ONES or words[i + 1] in _TEENS or words[i + 1] in _TENS or words[i + 1] in ('hundred', 'thousand')
        ):
            i += 1
            continue
        if w in _TENS:
            if active and 0 < current < 10:
                # Spoken decimals like "two fifty" ($2.50) or "seven fifty" ($7.50).
                dec_str = f'{current}.{_TENS[w]}'.rstrip('0').rstrip('.')
                tokens.add(dec_str)
                _flush()
            current += _TENS[w]
            active = True
        elif w in _TEENS:
            if active and 0 < current < 10:
                _flush()
            current += _TEENS[w]
            active = True
        elif w in _ONES:
            if active and current % 100 != 0 and current < 20:
                _flush()
            current += _ONES[w]
            active = True
        elif w == 'hundred':
            current = (current or 1) * 100
            active = True
        elif w == 'thousand':
            total += (current or 1) * 1000
            current = 0
            active = True
        else:
            _flush()
        i += 1
    _flush()
    return tokens


def validate_hook_opening(hook_text: str, *, require_numbers: bool = True) -> str:
    """Enforce a concrete contradiction + numbers on word 1, never textbook definitions or soft openers."""
    first = _first_sentence(hook_text)
    if not first:
        return 'Opening hook is empty.'
    if _TEXTBOOK_OPENING_RE.search(first):
        return 'Open with a concrete consumer money trade-off and curiosity gap, not a textbook definition.'
    if _SOFT_QUESTION_OPENER_RE.search(first):
        return 'Lead directly on word 1 with a concrete financial contradiction or dollar stake, not a soft question opener.'
    if require_numbers and not _has_concrete_number(first):
        return 'Open sentence one with exact numbers or a concrete price/time comparison.'
    return ''


def validate_title_and_math_consistency(title: str, full_text: str) -> str:
    """Validate pain-point title hygiene, no channel suffix, currency alignment, and math claims."""
    if not isinstance(title, str) or not title.strip():
        return 'Title must be non-empty.'
    if CHANNEL_SUFFIX_RE.search(title) or 'margin of math' in title.casefold():
        return 'Remove "| Margin of Math" from the title.'
    if len(title.strip()) > 58:
        return f'Title exceeds 58 characters ({len(title.strip())} chars); keep Search + Curiosity hybrid titles under 58 characters.'
    if has_banned_meta_label(title) or has_banned_meta_label(full_text):
        return 'Remove banned meta-labels ("LEDGER", "VERIFIED", "THE MATH", "THE CATCH", or script-beat bars) and use concrete story numbers.'
    if _TEXTBOOK_OPENING_RE.search(title):
        return 'Lead the title with an everyday pain point, not a textbook definition.'

    body_text = full_text.replace(title, '', 1) if title in full_text else full_text

    title_currencies = set(_CURRENCY_RE.findall(title))
    script_currencies = set(_CURRENCY_RE.findall(body_text))
    if title_currencies and script_currencies and not title_currencies.issubset(script_currencies):
        return 'Match currency symbols between title and script.'

    title_nums = _normalize_numeric_tokens(title)
    script_nums = _normalize_numeric_tokens(body_text)
    if title_nums and not title_nums.issubset(script_nums):
        missing = sorted(title_nums - script_nums)
        return f'Title headline number(s) {missing} do not match the script math.'

    if _DOUBLE_CLAIM_RE.search(title) and _FIFTY_PCT_RE.search(body_text) and not _TRUE_DOUBLE_RE.search(body_text):
        return 'Title claims "doubles" or "2x" while script math shows a +50% / 1.5x increase.'

    return ''


def validate_ending_and_ctas(
    closing_text: str,
    full_text: str,
    *,
    video_format: str | None = None,
) -> str:
    """Enforce no verbal subscribe outros, no stacked CTAs, no awkward third-person phrasing, and crisp Short takeaways."""
    if _VERBAL_SUBSCRIBE_RE.search(full_text):
        return 'Drop verbal "subscribe" / "follow for more" outros.'
    if _THIRD_PERSON_CTA_RE.search(full_text):
        return 'Avoid awkward third-person CTA phrasing like "share this with a friend who...".'

    tail = (closing_text or '').strip()
    question_count = tail.count('?')
    cta_hits = len(_CTA_PHRASE_RE.findall(tail))
    if question_count > 1 or (question_count >= 1 and cta_hits >= 1) or cta_hits > 1:
        return 'End on one clean takeaway or a single binary-choice question/CTA without stacking.'

    if video_format == 'short' and (tail.endswith('?') or _PASSIVE_SHORT_ENDING_RE.search(tail)):
        return 'End Shorts on a crisp single-takeaway financial insight or "Margin Rule" payoff rather than a passive question.'

    return ''


def validate_pre_publish_gate(
    metadata: dict,
    *,
    recent_scripts: list[dict] | None = None,
    history: list[dict] | None = None,
) -> str:
    """Enforce pre-publish YPP compliance and persistent title/premise/hook deduplication."""
    if not isinstance(metadata, dict):
        return 'Bundle metadata must be a JSON object.'
    script_data = metadata.get('script') if isinstance(metadata.get('script'), dict) else metadata
    topic = metadata.get('topic') if isinstance(metadata.get('topic'), dict) else {}
    title = strip_channel_suffix(str(script_data.get('title') or '').strip())
    desc = str(script_data.get('description') or '').strip()
    closing = str(script_data.get('closing_line') or script_data.get('margin_rule') or '').strip()
    beats_txt = ' '.join(
        f"{b.get('spoken_text', '')} {b.get('badge_text', '')}"
        for b in (script_data.get('beats') or [])
        if isinstance(b, dict)
    )
    scenes_txt = ' '.join(
        f"{s.get('heading', '')} {s.get('evidence', '')} {s.get('spoken_text', '')}"
        for s in (script_data.get('scenes') or [])
        if isinstance(s, dict)
    )
    full_text = ' '.join(part for part in (title, desc, closing, beats_txt, scenes_txt) if part)
    if ypp_err := validate_ypp_compliance(full_text):
        return ypp_err
    if has_banned_meta_label(title):
        return 'Pre-publish gate blocked banned meta-label in title.'

    bundle_ts = str(metadata.get('created_at') or '').strip()
    norm_title = re.sub(r'[^a-z0-9]+', ' ', title.casefold()).strip()
    norm_premise = re.sub(r'[^a-z0-9]+', ' ', str(topic.get('scenario') or '').casefold()).strip()
    hook_line = ''
    beats = script_data.get('beats') or []
    if beats and isinstance(beats[0], dict):
        hook_line = re.sub(r'[^a-z0-9]+', ' ', str(beats[0].get('spoken_text') or '').casefold()).strip()

    for pool in (recent_scripts or [], history or []):
        for entry in pool:
            if not isinstance(entry, dict):
                continue
            entry_bundle_ts = str(entry.get('bundle_created_at') or entry.get('created_at') or '').strip()
            if bundle_ts and entry_bundle_ts == bundle_ts:
                continue
            prev_title = re.sub(
                r'[^a-z0-9]+',
                ' ',
                strip_channel_suffix(str(entry.get('title') or '')).casefold(),
            ).strip()
            if norm_title and prev_title == norm_title:
                return f'Pre-publish deduplication gate blocked duplicate title: {title!r}.'
            prev_premise = re.sub(r'[^a-z0-9]+', ' ', str(entry.get('premise') or entry.get('scenario') or '').casefold()).strip()
            if norm_premise and prev_premise and prev_premise == norm_premise:
                return 'Pre-publish deduplication gate blocked duplicate scenario premise.'
            prev_hook = re.sub(r'[^a-z0-9]+', ' ', str(entry.get('hook_line') or entry.get('opening_hook') or '').casefold()).strip()
            if hook_line and prev_hook and prev_hook == hook_line:
                return 'Pre-publish deduplication gate blocked duplicate opening hook.'
    return ''


def validate_packaging(
    title: str,
    opening_text: str,
    closing_text: str,
    full_text: str,
    *,
    require_hook_numbers: bool = True,
    video_format: str | None = None,
) -> str:
    """Run all script and packaging checks and return the first error, or ''."""
    for check in (
        validate_hook_opening(opening_text, require_numbers=require_hook_numbers),
        validate_title_and_math_consistency(title, full_text),
        validate_ending_and_ctas(closing_text, full_text, video_format=video_format),
        validate_ypp_compliance(full_text),
    ):
        if check:
            return check
    return ''
