"""Decide when a Short must be held back instead of published.

The script critic is strict and often flags style points (word count, beat
order, how the closing line loops). Those never stop a Short. A Short is held
only when the review found a real problem with what it says (math that doesn't
add up, a payoff that never answers the hook, a named institution or tax rule,
promised outcomes) and no writer produced an approved rewrite, for example
because every writer model was rate-limited or out of credit.
"""
from __future__ import annotations

import os
import re

# Review outcomes that say nothing about the script itself: the critic or the
# writer could not run. These never block a Short on their own.
_NON_VERDICT_REVIEW_PREFIXES = (
    'critic temporarily unavailable',
    'critic returned invalid json',
    'critic did not return',
    'script writer returned empty beats',
)

_BLOCKING_REVIEW_RE = re.compile(
    r'arithmetic'
    r'|inconsisten'
    r'|contradict(?:s|ed|ing|ory)\b'
    r'|incorrect'
    r'|inaccura'
    r'|miscalculat'
    r'|does(?:n\'t| not) add up'
    r'|wrong (?:number|total|figure|amount|math|result)'
    r'|math (?:is|was) (?:wrong|off)'
    r'|mathematically (?:wrong|incorrect)'
    r'|^obvious:'
    r'|generic,? widely repeated'
    r'|\b(?:is|are|was|were) wrong\b'
    r'|misstat'
    r'|(?:rule|claim|math|total) is broken'
    r'|factual'
    r'|false claim'
    r'|unsupported claim'
    r'|misleading'
    r'|does(?:n\'t| not) (?:resolve|answer|pay off)'
    r'|never (?:states|resolves|answers|pays off)'
    r'|unresolved'
    r'|guarantee'
    r'|promised outcome'
    r'|individuali[sz]ed'
    r'|personali[sz]ed (?:advice|recommendation)'
    r'|tax (?:code|section|regime)'
    r'|names? an? (?:bank|card issuer|lender|payment app|broker|fund house|insurer|regulator|central bank)',
    re.IGNORECASE,
)

HOLD_MARKER = 'Short held:'


class ShortHeldForReview(RuntimeError):
    """Raised instead of shipping a Short whose script failed review on substance."""


def is_real_review_rejection(reason: str | None) -> bool:
    """True when ``reason`` is an actual review verdict against the script."""
    text = (reason or '').strip().lower()
    if not text:
        return False
    return not any(text.startswith(prefix) for prefix in _NON_VERDICT_REVIEW_PREFIXES)


def is_blocking_review_rejection(reason: str | None) -> bool:
    """True when a review rejection is about substance, not style."""
    if not is_real_review_rejection(reason):
        return False
    text = str(reason)
    if text.startswith('Contains restricted phrase'):
        return True
    return bool(_BLOCKING_REVIEW_RE.search(text))


def should_hold_short(candidate: dict) -> tuple[bool, str]:
    """Return (hold, message) for the candidate chosen to ship.

    Set SHORTS_SHIP_ON_REVIEW_FAIL=1 to restore the old ship-anyway behaviour.
    """
    if os.environ.get('SHORTS_SHIP_ON_REVIEW_FAIL', '').strip().lower() in {'1', 'true', 'yes'}:
        return False, ''
    if candidate.get('approved') or not candidate.get('critic_rejected'):
        return False, ''
    review = str(candidate.get('review_reason') or '').strip()
    if not is_blocking_review_rejection(review):
        return False, ''
    return True, (
        f'{HOLD_MARKER} script review found a problem with what it says and no writer could '
        f'produce an approved rewrite, so nothing was published. Review said: {review[:400]}'
    )
