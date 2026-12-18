"""Planner layer: turns a picked topic plus channel analytics into a per-video brief.

The brief is the hand-off from strategy to the script, critic and visual agents. It is
built deterministically (no LLM call), so it never slows or breaks a run: it reads the
latest analytics insights, picks what has held viewers on this channel and what hasn't,
and restates the channel's hard rules next to the specific angle for this video.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

DEFAULT_INSIGHTS_JSON = Path('data/analytics_insights.json')

CHANNEL_PROMISE = 'One everyday money decision, worked out with real numbers, in under a minute.'
AUDIENCE = 'Global English-speaking adults in any country; behavioral money math and everyday finance strategies.'
MUST_AVOID = (
    'Naming any bank, card issuer, lender, payment app, broker, fund house, insurer, regulator or central bank.',
    "Citing any country's tax code, tax section, tax regime or tax/retirement account.",
    'Statistics about people or markets ("studies show", "70% of adults") unless the brief supplies a checked source; '
    'use worked arithmetic from stated example inputs instead.',
    'Guaranteed returns, get-rich claims, stock or fund picks, or advice aimed at the viewer personally.',
    'Asking viewers to subscribe, like or comment.',
)
MIN_VIEWS_FOR_SIGNAL = 20


def _load_insights(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _video_rows(insights: dict, fmt: str = 'short') -> list[dict]:
    rows = []
    for v in insights.get('videos') or []:
        if not isinstance(v, dict):
            continue
        if fmt and str(v.get('format') or 'short').lower() != fmt:
            continue
        title = str(v.get('title') or '').strip()
        views = v.get('views')
        avp = v.get('average_view_percentage')
        if not title or not isinstance(views, (int, float)) or not isinstance(avp, (int, float)):
            continue
        rows.append({'title': title.split('|')[0].strip(), 'views': int(views), 'avg_viewed_pct': round(float(avp), 1)})
    return rows


def _score(row: dict) -> float:
    # Reward holding viewers first, reach second; cap AVP so looping micro-samples don't dominate.
    return min(row['avg_viewed_pct'], 100.0) * math.log10(max(row['views'], 1) + 1)


def build_video_brief(topic: dict, insights_path: Path = DEFAULT_INSIGHTS_JSON, *, fmt: str = 'short') -> dict:
    """Return a brief dict for one video. Never raises; missing analytics just shortens it."""
    topic = topic if isinstance(topic, dict) else {}
    insights = _load_insights(insights_path)
    rows = [r for r in _video_rows(insights, fmt) if r['views'] >= MIN_VIEWS_FOR_SIGNAL]
    ranked = sorted(rows, key=_score, reverse=True)
    proven = ranked[:3]
    weak = sorted((r for r in rows if r not in proven), key=lambda r: r['avg_viewed_pct'])[:2]
    retention = insights.get('retention_insights') if isinstance(insights.get('retention_insights'), dict) else {}

    hooks = [h for h in (topic.get('contrarian_objection'), topic.get('title')) if isinstance(h, str) and h.strip()]
    angle = {
        key: topic[key]
        for key in ('title', 'scenario', 'human_stake', 'turning_point', 'math_insight')
        if isinstance(topic.get(key), str) and topic[key].strip()
    }
    pacing = []
    end_ret = retention.get('avg_end_retention_pct')
    if isinstance(end_ret, (int, float)):
        pacing.append(
            f'Only about {round(end_ret)}% of viewers reach the end, so reveal the key number within the first third '
            'and keep the ending to one short rule.'
        )
    for key in ('hook_guidance', 'pacing_guidance'):
        if isinstance(retention.get(key), str) and retention[key].strip():
            pacing.append(retention[key].strip())

    return {
        'format': fmt,
        'promise': CHANNEL_PROMISE,
        'audience': AUDIENCE,
        'angle': angle,
        'hook_options': hooks[:2],
        'topic_pillar': topic.get('topic_pillar') or '',
        'visual_template': topic.get('target_visual_recipe') or '',
        'proven_on_this_channel': proven,
        'held_viewers_least': weak,
        'pacing': pacing,
        'must_include': [
            'One concrete comparison with exact example inputs and the worked result.',
            'The moment the first instinct flips, tied to one named everyday object, fee, rate or hour.',
            'A closing one-line rule viewers can reuse.',
        ],
        'must_avoid': list(MUST_AVOID),
    }


def format_video_brief(brief: dict) -> str:
    """Render a brief as compact prompt text for the script and critic agents."""
    if not isinstance(brief, dict) or not brief:
        return ''
    lines = [
        f"Channel promise: {brief.get('promise', CHANNEL_PROMISE)}",
        f"Audience: {brief.get('audience', AUDIENCE)}",
    ]
    if brief.get('series'):
        lines.append(f"Series: {brief['series']}")
    if brief.get('teaser'):
        lines.append(f"Episode teaser: {brief['teaser']}")
    if brief.get('angle'):
        lines.append('Angle for this video: ' + json.dumps(brief['angle'], ensure_ascii=False))
    if brief.get('hook_options'):
        lines.append('Hook options (pick or sharpen one): ' + ' | '.join(brief['hook_options']))
    if brief.get('story_format'):
        lines.append(f"Story format: {brief['story_format']}")
    if brief.get('visual_template'):
        lines.append(f"Visual template: {brief['visual_template']}")
    if brief.get('proven_on_this_channel'):
        lines.append(
            'Held viewers best on this channel (match their directness, not their topic): '
            + '; '.join(f"{r['title']} ({r['views']} views, {r['avg_viewed_pct']}% viewed)" for r in brief['proven_on_this_channel'])
        )
    if brief.get('held_viewers_least'):
        lines.append(
            'Held viewers least (avoid their slow setups): '
            + '; '.join(f"{r['title']} ({r['avg_viewed_pct']}% viewed)" for r in brief['held_viewers_least'])
        )
    for item in brief.get('pacing') or []:
        lines.append(f'Pacing: {item}')
    for item in brief.get('must_include') or []:
        lines.append(f'Must include: {item}')
    for item in brief.get('must_avoid') or []:
        lines.append(f'Must avoid: {item}')
    return '\n'.join(lines)
