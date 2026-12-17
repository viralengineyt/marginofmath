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
ABRUPT_DEAD_STOP_RE = re.compile(
    r'\b(?:'
    r'that(?:\x27s|\s+is)\s+(?:it|all)(?:\s*[.!?]|\s*$)|'
    r'the\s+end(?:\s*[.!?]|\s*$)|full\s+stop(?:\s*[.!?]|\s*$)|'
    r'case\s+closed(?:\s*[.!?]|\s*$)|end\s+of\s+story(?:\s*[.!?]|\s*$)|'
    r'thanks?\s+(?:you\s+)?for\s+watching|see\s+you\s+(?:next\s+time|soon)|'
    r'until\s+next\s+time|catch\s+you\s+next\s+time|we(?:\x27re|\s+are)\s+done(?:\s*[.!?]|\s*$)'
    r')',
    re.IGNORECASE,
)

_CURRENCY_RE = re.compile(r'[$£€]')
_UK_ONLY_CURRENCY_RE = re.compile(
    r'£|\bgbp\b|\bpence\b|\b\d+(?:,\d{3})*(?:\.\d+)?\s*pounds?\b'
    r'|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)\s+pounds?\b',
    re.IGNORECASE,
)
_PASSIVE_YES_NO_TITLE_RE = re.compile(
    r'^\s*(?:would|should|could|do|does|did|can|is|are|was|were|will|have|has)\b.*\?\s*$',
    re.IGNORECASE,
)
# Search-style questions people actually type into YouTube ("Is a 0% installment plan really free?",
# "How much does a $5 coffee cost over 10 years?"). These rank in search, unlike passive "Would/Should you" hooks.
_SEARCH_QUESTION_TITLE_RE = re.compile(
    r'^\s*(?:how|why|what|when|is|are|does|do)\b'
    r'(?=.*\b(?:really|actually|worth|cost|costs|much|long|free|true|work|works)\b).*\?\s*$',
    re.IGNORECASE,
)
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

_BANK_AND_COUNTRY_RULE_RE = re.compile(
    r'(?:'
    r'\b401\s*\(?k\)?\b|'
    r'\b(?:roth|traditional|sep|simple)\s+ira\b|'
    r'\b(?:stocks?\s+(?:and|&)\s+shares\s+|lifetime\s+|cash\s+|junior\s+)?isa\b|'
    r'\blisa\b|'
    r'\b(?:hsa|529\s+plan|irs|hmrc|fdic|fscs|ecb|social\s+security|national\s+insurance|medicare|nhs)\b|'
    r'\b(?:help\s+to\s+buy|stamp\s+duty|council\s+tax|capital\s+gains\s+tax|inheritance\s+tax|state\s+pension|federal\s+tax|tax\s+bracket)\b|'
    r'\b(?:ppf|epf|epfo|nps|elss|tds|itr|gst|rrsp|tfsa|resp|cra|ato|superannuation|kiwisaver|cpf|mpf)\b|'
    r'\b(?:section|sec\.?|u\/s)\s*\d{2,3}[a-z]{0,3}\b|'
    r'\b80\s*(?:c|ccd|d|e|g|tta|ttb)\b|'
    r'\b(?:income\s+tax\s+act|old\s+tax\s+regime|new\s+tax\s+regime|tax\s+code|tax\s+section)\b|'
    r'\b(?:rbi|sebi|irdai|pfrda|npci|reserve\s+bank(?:\s+of\s+\w+)?|securities\s+and\s+exchange\s+commission|finra|cfpb|fca|asic|osfi|bank\s+of\s+canada|bank\s+of\s+japan|people\'s\s+bank\s+of\s+china)\b|'
    r'\b(?:sbi|state\s+bank\s+of\s+india|hdfc|icici|axis\s+bank|kotak|yes\s+bank|pnb|punjab\s+national\s+bank|bank\s+of\s+baroda|canara\s+bank|union\s+bank|indusind|idfc|bajaj\s+finance|paytm|phonepe|zerodha|groww|upstox|lic)\b|'
    r'\b(?:td\s+bank|rbc|royal\s+bank|scotiabank|bmo|cibc|commonwealth\s+bank|westpac|anz\s+bank|national\s+australia\s+bank|dbs|ocbc|uob|standard\s+chartered|deutsche\s+bank|bnp\s+paribas|ubs|credit\s+suisse|ing\s+bank|morgan\s+stanley|discover\s+bank|ally\s+bank|sofi|paypal|klarna|afterpay)\b|'
    r'\b(?:federal\s+reserve|bank\s+of\s+england|bank\s+of\s+america|chase\s+bank|jpmorgan|jp\s+morgan|wells\s+fargo|citibank|citi\s+bank|capital\s+one|goldman\s+sachs|barclays|hsbc|lloyds|natwest|santander|monzo|revolut|charles\s+schwab|fidelity|vanguard|robinhood|american\s+express|amex)\b'
    r')',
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
    raw = re.sub(r'\b(?:here|what)(?:\x27s|\s+is)\s+the\s+catch\b', '', text or '', flags=re.I)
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


def validate_universal_money_math_purity(full_text: str) -> str:
    """Forbid specific bank/institution names and country-specific tax or retirement rules."""
    m = _BANK_AND_COUNTRY_RULE_RE.search(full_text or '')
    if m:
        return (
            f'Remove bank/institution name or country-specific tax/retirement rule ({m.group(0)!r}); '
            'keep 100% of examples in universal behavioral money math with clean $ figures.'
        )
    return ''


_UNSOURCED_STAT_RE = re.compile(
    r'(?:'
    r'\b(?:studies|research|surveys?|statistics|experts|economists)\s+(?:show|shows|showed|suggest|suggests|found|find|say|says|prove|proves)\b|'
    r'\baccording\s+to\b|'
    r'\b\d{1,3}(?:\.\d+)?\s*(?:%|percent)\s+of\s+(?:people|adults|americans|britons|indians|canadians|australians|households|consumers|shoppers|workers|millennials|gen\s*z|borrowers|families|investors|users)\b|'
    r'\b(?:most|the\s+average|the\s+typical)\s+(?:people|person|adults?|households?|consumers?|shoppers?|workers?|borrowers?|famil(?:y|ies)|americans?|indians?|britons?)\s+(?:spend|spends|owe|owes|save|saves|earn|earns|lose|loses|waste|wastes)\s+[$\d]'
    r')',
    re.IGNORECASE,
)


def validate_no_unsourced_statistics(full_text: str) -> str:
    """Fact gate: block population statistics and appeals to studies that the script can't trace to a source."""
    m = _UNSOURCED_STAT_RE.search(full_text or '')
    if m:
        return (
            f'Remove the untraceable statistic or appeal to authority ({m.group(0)!r}); '
            'show the point with worked arithmetic from stated example inputs instead.'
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


def has_uk_only_currency(text: str) -> bool:
    """Return True if text uses UK-only GBP/£/pounds/pence currency framing."""
    return bool(_UK_ONLY_CURRENCY_RE.search(text or ''))


def validate_us_or_neutral_currency(text: str, *, context: str = 'title') -> str:
    """Enforce US '$' or currency-neutral ('%', hours, ratios) framing for titles, Frame-1 hooks, and thumbnails."""
    if has_uk_only_currency(text):
        return (
            f'Use US "$" or currency-neutral framing ("%", hours, ratios) in {context}; '
            'avoid UK-only "£" currency drag.'
        )
    return ''


def validate_longform_title(title: str, *, require_numbers: bool = False) -> str:
    """Enforce punchy, concrete loss/paradox long-form titles (<58 chars) and reject passive yes/no questions."""
    cleaned = strip_channel_suffix(clean_packaging_text(title or '')).strip()
    if not cleaned:
        return 'Long-form title must be non-empty.'
    if len(cleaned) > 58:
        return f'Title exceeds 58 characters ({len(cleaned)} chars); keep long-form titles under 58 characters.'
    if curr_err := validate_us_or_neutral_currency(cleaned, context='long-form titles'):
        return curr_err
    is_search_question = bool(_SEARCH_QUESTION_TITLE_RE.match(cleaned))
    if not is_search_question and (_PASSIVE_YES_NO_TITLE_RE.match(cleaned) or (
        cleaned.endswith('?') and not re.search(r'\b(?:or|vs\.?|versus)\b', cleaned, re.IGNORECASE)
    )):
        return (
            'Avoid passive yes/no question titles on long-form explainers; '
            'use a search question people type ("Is a 0% installment plan really free?") '
            'or a punchy concrete loss/paradox statement with "$" or "%" numbers.'
        )
    if require_numbers and not _has_concrete_number(cleaned):
        return 'Include a concrete US "$" or "%" number in 8–9m long-form titles.'
    return ''


_CHANNEL_INTRO_GREETING_RE = re.compile(
    r'\b(?:'
    r'welcome\s+back|hey\s+(?:guys|everyone|there)|hello\s+everyone|hi\s+(?:guys|everyone|there)|'
    r'good\s+(?:morning|afternoon|evening)|thanks?\s+for\s+tuning\s+in|'
    r'my\s+name\s+is\s+finley|i(?:\x27m|\s+am)\s+finley|'
    r'today\s+we(?:\x27re|\s+are)\s+going\s+to|in\s+this\s+video'
    r')\b',
    re.IGNORECASE,
)


def validate_hook_opening(hook_text: str, *, require_numbers: bool = True) -> str:
    """Enforce a concrete contradiction + numbers on word 1, never textbook definitions or soft openers."""
    first = _first_sentence(hook_text)
    if not first:
        return 'Opening hook is empty.'
    if curr_err := validate_us_or_neutral_currency(first, context='Frame-1 hooks'):
        return curr_err
    if _CHANNEL_INTRO_GREETING_RE.search(first):
        return 'Ban channel introductions, greetings, and warm-up filler in Beat 1; open in media res with a dollar contradiction.'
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
    if curr_err := validate_us_or_neutral_currency(title, context='titles'):
        return curr_err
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
    sub_hits = _VERBAL_SUBSCRIBE_RE.findall(full_text or '')
    if video_format == 'long':
        if _VERBAL_SUBSCRIBE_RE.search(closing_text or ''):
            return 'Drop verbal "subscribe" / "follow for more" outros at the end of long-form videos.'
        if len(sub_hits) > 1:
            return 'Allow at most one concise mid-video identity-based subscribe trigger in long-form episodes.'
    elif sub_hits:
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
    if video_format == 'short' and ABRUPT_DEAD_STOP_RE.search(tail):
        return 'Reject abrupt dead-stop sign-offs on Shorts; bridge the Margin Rule back into Beat 1.'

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
    if purity_err := validate_universal_money_math_purity(full_text):
        return purity_err
    if v_err := validate_human_voice(full_text):
        return v_err
    if has_banned_meta_label(title):
        return 'Pre-publish gate blocked banned meta-label in title.'
    if curr_err := validate_us_or_neutral_currency(title, context='titles'):
        return f'Pre-publish gate blocked UK-only currency in title: {curr_err}'

    bundle_ts = str(metadata.get('created_at') or '').strip()
    norm_title = re.sub(r'[^a-z0-9]+', ' ', title.casefold()).strip()
    norm_premise = re.sub(r'[^a-z0-9]+', ' ', str(topic.get('scenario') or '').casefold()).strip()
    hook_raw = ''
    beats = script_data.get('beats') or []
    scenes = script_data.get('scenes') or []
    if beats and isinstance(beats[0], dict):
        hook_raw = str(beats[0].get('spoken_text') or '').strip()
    elif scenes and isinstance(scenes[0], dict):
        hook_raw = str(scenes[0].get('spoken_text') or '').strip()
    if hook_raw:
        if hook_curr_err := validate_us_or_neutral_currency(_first_sentence(hook_raw), context='Frame-1 hooks'):
            return f'Pre-publish gate blocked UK-only currency in hook: {hook_curr_err}'
    hook_line = re.sub(r'[^a-z0-9]+', ' ', hook_raw.casefold()).strip()
    cur_open_struct = classify_opening_structure(hook_raw) if hook_raw else ''

    latest_recent = next(
        (
            e for e in reversed(recent_scripts or [])
            if isinstance(e, dict) and not (bundle_ts and str(e.get('bundle_created_at') or e.get('created_at') or '').strip() == bundle_ts)
        ),
        None,
    )
    if latest_recent and cur_open_struct and cur_open_struct != 'empty':
        prev_open_struct = str(latest_recent.get('opening_structure') or '').strip()
        if prev_open_struct and prev_open_struct == cur_open_struct:
            return f'Pre-publish deduplication gate blocked repeated opening structure {cur_open_struct!r}.'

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



_AI_RE = re.compile(
    r'\b(?:'
    r'let\x27s\s+dive\s+in|in\s+today\x27s\s+video|in\s+this\s+video|'
    r'today\s+we(?:\x27re|\s+are)\s+going\s+to|here\x27s\s+the\s+catch|'
    r'imagine\s+this|furthermore|moreover|it\s+is\s+important\s+to\s+note|'
    r'crucially|delve|in\s+conclusion|let\x27s\s+break\s+this\s+down|'
    r'game-?changer|unlock|picture\s+this'
    r')\b',
    re.I,
)
_AUX_RE = re.compile(r'^(?:do|does|did|is|are|can|could|will|would|should|have|has)\b', re.I)
_FORM_RE = re.compile(r'(?::\s*the\s+truth\b|\bvs\b[^:]*:|\bsecret\s+they\b|\bnobody\s+tells\s+you\b)', re.I)
def find_ai_cliches(s):
    seen, out = set(), []
    for m in _AI_RE.findall(s or ''):
        k = re.sub(r'\s+', ' ', m).strip().casefold()
        if k and k not in seen: seen.add(k); out.append(m.strip())
    return out
def has_ai_cliche(s): return bool(_AI_RE.search(s or ''))
def validate_human_voice(s):
    c = find_ai_cliches(s)
    return 'Remove robotic AI clichés (' + ', '.join(repr(x) for x in c[:3]) + ') and write in natural spoken English.' if c else ''


def validate_spoken_cadence(text: str, *, min_avg_words: float = 6.0, max_avg_words: float = 16.0) -> str:
    """Verify crisp spoken clauses (8-15 words average sentence length) free of robotic AI-slop."""
    if ai_err := validate_human_voice(text):
        return ai_err
    sentences = [s.strip() for s in re.split(r'[.!?]+', text or '') if s.strip()]
    if not sentences:
        return ''
    avg_len = sum(len(s.split()) for s in sentences) / len(sentences)
    if avg_len < min_avg_words or avg_len > max_avg_words:
        return (
            f'Average spoken sentence length is {avg_len:.1f} words; '
            'keep crisp 8-15 word conversational clauses.'
        )
    return ''


def classify_title_pattern(title):
    c = strip_channel_suffix(clean_packaging_text(title or '')).strip(); low = c.casefold()
    op = 'number_lead' if re.match(r'^[$£€\d]', c) else ('why' if low.startswith('why ') else ('how' if low.startswith('how ') else ('when' if low.startswith('when ') else ('what' if low.startswith('what ') else ('that_this' if low.startswith(('that ', 'this ')) else ('the_noun' if low.startswith('the ') else ('question_aux' if _AUX_RE.match(low) else 'statement_or_gerund')))))))
    pu = 'colon' if ':' in c else ('question' if c.endswith('?') else ('dash' if any(d in c for d in (' — ', ' – ', ' - ')) else 'plain'))
    return {'opener': op, 'punct': pu, 'signature': f'{op}:{pu}'}
def validate_title_variety(title, rec):
    c = strip_channel_suffix(clean_packaging_text(title or '')).strip()
    r = [strip_channel_suffix(clean_packaging_text(x)).strip() for x in (rec or []) if str(x).strip()]
    if not c or not r: return ''
    cur, prv = classify_title_pattern(c), classify_title_pattern(r[-1])
    if cur['opener'] == prv['opener']: return 'Vary title phrasing: consecutive titles should not share the same ' + repr(cur['opener']) + ' opening structure (previous: ' + repr(r[-1]) + ').'
    if cur['punct'] == 'colon' and prv['punct'] == 'colon': return 'Vary title punctuation: avoid back-to-back colon-split titles.'
    if len(r) >= 2 and cur['punct'] == 'question' and prv['punct'] == 'question' and classify_title_pattern(r[-2])['punct'] == 'question': return 'Vary title punctuation: avoid three question titles in a row; try a conversational curiosity statement.'
    return ''
def validate_opening_variety(hk, rec):
    r = [str(x).strip() for x in (rec or []) if str(x).strip()]
    if not (hk or '').strip() or not r: return ''
    cur, prv = classify_opening_structure(hk), classify_opening_structure(r[-1])
    return 'Vary the opening sentence structure: consecutive videos should not both open with ' + repr(cur) + '.' if cur != 'empty' and cur == prv else ''
def validate_youtube_description(d):
    d = (d or '').strip()
    if not d: return 'Provide a concise human YouTube description.'
    if e := validate_human_voice(d): return e
    if len(re.findall(r'#\w+', d)) > 3: return 'Keep YouTube descriptions clean with at most 3 hashtags.'
    if re.search(r'\b(?:in this video we|subscribe for more|hit the bell)\b', d, re.I): return 'Remove robotic boilerplate from YouTube description.'
    return ''
def validate_instagram_caption(c):
    c = (c or '').strip()
    if not c: return 'Provide a concise Instagram caption.'
    if e := validate_human_voice(c): return e
    if len(re.findall(r'#\w+', c)) > 3: return 'Keep Instagram captions clean with at most 3 hashtags.'
    if re.search(r'(?:youtu|subscribe|bell|description below)', c, re.I): return 'Remove YouTube-specific wording from Instagram caption.'
    return ''
def _val_style(title):
    c = strip_channel_suffix(clean_packaging_text(title or '')).strip()
    return 'Avoid formulaic colon-split or clickbait titles.' if (c.count(':') >= 2 or _FORM_RE.search(c)) else ''


def classify_opening_structure(hook_text):
    s = clean_packaging_text(hook_text or '').strip(); low = s.casefold()
    if not s: return 'empty'
    if re.search(r'\b(?:or|vs\.?|versus)\b', low) and ('?' in s or re.match(r'^(?:pay|spend|save|keep|take|buy|pick|choose)\b', low)): return 'binary_choice'
    if s.endswith('?'): return 'question'
    if re.match(r'^[$£€\d]', s): return 'number_lead'
    if re.match(r'^(?:you|your|when you|every time|if you)\b', low): return 'second_person'
    return 'statement'
def validate_description_clean(description, *, video_format=None):
    d = (description or '').strip()
    if not d: return 'Provide a concise human YouTube description.'
    if e := validate_human_voice(d): return e
    if has_banned_meta_label(d): return 'Remove banned meta-labels from description.'
    if len(re.findall(r'#\w+', d)) not in (0, 1, 2, 3): return 'Avoid hashtag walls: keep descriptions clean with at most 3 hashtags.'
    if re.search(r'\b(?:in this video we|subscribe for more|hit the bell|like and subscribe)\b', d, re.I): return 'Remove robotic boilerplate from description.'
    if d.count(',') not in (0, 1, 2, 3) and not re.search(r'[.!?]', d): return 'Avoid keyword stuffing: write natural sentences instead of a comma-separated tag list.'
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
    checks = [
        validate_hook_opening(opening_text, require_numbers=require_hook_numbers),
        validate_title_and_math_consistency(title, full_text),
        validate_ending_and_ctas(closing_text, full_text, video_format=video_format),
        validate_ypp_compliance(full_text),
        validate_universal_money_math_purity(full_text),
        _val_style(title),
        validate_human_voice(title),
        validate_human_voice(full_text),
    ]
    if video_format == 'long':
        checks.append(validate_longform_title(title))
    for check in checks:
        if check:
            return check
    return ''
