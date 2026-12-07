import re

from engine.agents.script_packaging_rules import has_banned_meta_label, strip_banned_meta_labels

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


def _clean_margin_rule(candidate: str) -> str:
    text = strip_banned_meta_labels(candidate or '').strip()
    if not text or text.endswith('?'):
        return ''
    if has_banned_meta_label(text) or _SUBSCRIBE_OR_THIRD_PERSON_RE.search(text):
        return ''
    words = text.split()
    if not 4 <= len(words) <= 16:
        return ''
    if text[-1] not in '.!':
        text += '.'
    return text


def closing_line(
    config: dict,
    narration: str,
    *,
    video_format: str = 'long',
    script_data: dict | None = None,
) -> str:
    """Select the closing narration: a crisp Margin Rule takeaway for Shorts, or binary question for long-form."""
    if video_format == 'short':
        if isinstance(script_data, dict):
            explicit = _clean_margin_rule(str(script_data.get('margin_rule', '')))
            if explicit:
                return explicit
        search_blob = narration or ''
        if isinstance(script_data, dict) and script_data.get('title'):
            search_blob = f"{script_data['title']} {search_blob}".strip()
        for terms, line in config.get('margin_rules', _DEFAULT_MARGIN_RULES):
            if re.search(r'\b(?:' + terms + r')\b', search_blob, re.IGNORECASE):
                cleaned = _clean_margin_rule(line)
                if cleaned:
                    return cleaned
        fallback = _clean_margin_rule(config.get('short_takeaway_default', _DEFAULT_SHORT_RULE))
        return fallback or _DEFAULT_SHORT_RULE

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
