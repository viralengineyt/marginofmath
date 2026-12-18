"""Obviousness gate: never publish a generic money tip that every finance channel already says.

Sathwik, Dec 18: "the shorts are just being too obvious that everybody would do. Like the 48 dollar
side bet thing... We're indirectly losing the trust." The $48 Short's point was "52 weekly payments add
up to more than 12 monthly ones": true, and something every viewer already knows.

A separate reviewer call judges the finished script's core idea. An obvious idea is rejected with a
reason that starts with OBVIOUS_PREFIX; for a Short the run then moves to another topic, and if every
candidate is obvious the review hold stops the upload. For a long episode the run re-plans with another
topic and holds the episode if those are obvious too.

If the reviewer is unreachable, the gate does not block (the main script critic still runs and also
rejects generic tips). SHORTS_OBVIOUSNESS_GATE=0 turns the gate off.
"""
from __future__ import annotations

import json
import os

OBVIOUS_PREFIX = 'OBVIOUS:'

GATE_PROMPT = """You review ideas for Margin of Math, a channel of behavioral money math for a global audience.
Viewers trust it because each video teaches something they did not already know.

Judge only the core idea of the script below, not its wording. Mark it obvious when its main takeaway is a
generic, widely repeated money tip that most adults already know or that nearly every finance channel says,
and the script adds no surprising, specific insight on top of it. Examples of obvious takeaways:
- paying more often (weekly instead of monthly) adds up to more money in a year
- small daily purchases add up over a year
- spend less than you earn, keep an emergency fund, avoid impulse buys
- interest makes debt cost more than its price
- buying in bulk is cheaper per unit
An idea is NOT obvious when it reverses a common belief, finds a break-even or threshold most people get
wrong, shows a hidden cost or a counterintuitive result with real numbers, or shows when the usual advice
fails. A familiar topic is fine if the specific finding is surprising.

Respond with a JSON object: {"obvious": true or false, "takeaway": "the main takeaway in under 15 words",
"reason": "one sentence on why it is or is not obvious"}.
"""


def enabled() -> bool:
    return (os.environ.get('SHORTS_OBVIOUSNESS_GATE') or '1').strip().lower() not in ('0', 'false', 'off', 'no')


def is_obvious_reason(reason: object) -> bool:
    return str(reason or '').strip().upper().startswith(OBVIOUS_PREFIX)


def _summary(script: dict) -> dict:
    """The parts of a Short or long-form script that carry its idea."""
    lines = []
    for item in (script.get('beats') or script.get('scenes') or []):
        if isinstance(item, dict) and item.get('spoken_text'):
            lines.append(str(item['spoken_text']))
    return {
        'title': str(script.get('title') or ''),
        'margin_rule': str(script.get('margin_rule') or script.get('closing_line') or ''),
        'narration': ' '.join(lines)[:6000],
    }


def judge(models_cfg: dict, script: dict, *, generate=None) -> tuple[bool, str]:
    """Return (obvious, reason). The reason starts with OBVIOUS_PREFIX when obvious."""
    if not enabled() or not isinstance(script, dict):
        return False, ''
    if generate is None:
        from engine.llm_client import generate_json as generate
    agent_cfg = (models_cfg or {}).get('agents', {}).get('critic') or {}
    try:
        verdict = generate(
            prompt=GATE_PROMPT + '\n' + json.dumps(_summary(script), ensure_ascii=False),
            model=agent_cfg.get('primary', ''),
            thinking_level=agent_cfg.get('thinking_level'),
            timeout_sec=agent_cfg.get('timeout_sec', 75),
            fallback_model=agent_cfg.get('fallback'),
            fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
        )
    except Exception as exc:  # noqa: BLE001 - an unreachable reviewer must not stop every upload
        print(f'[Obviousness] reviewer unavailable ({type(exc).__name__}); not blocking.', flush=True)
        return False, ''
    if not isinstance(verdict, dict) or verdict.get('obvious') is not True:
        return False, ''
    takeaway = str(verdict.get('takeaway') or '').strip()
    why = str(verdict.get('reason') or '').strip()
    return True, f'{OBVIOUS_PREFIX} the idea is a generic, widely repeated money tip ("{takeaway}"). {why}'.strip()
