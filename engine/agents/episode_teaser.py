"""Episode teaser Shorts: after a new long episode goes live, one Short works a decision from its topic.

Only long-form watch time counts toward the YouTube Partner Program, and Shorts are where this channel's
viewers are. So once per new long episode, the next scheduled Short takes that episode's topic.

Rules:
- The Short must stand alone: one complete money decision with its own worked numbers and Margin Rule.
  It is not an advert and it never asks viewers to click, subscribe or "watch the full video".
- Its description names the episode, and the upload pairs it with that episode (for Studio's Related Video).
- One teaser per episode, within 72 hours of the episode going live, and never on a topic Shorts have paused
  (topic.story_topics in the theme). A Part 2 that is owed still goes first.
- SHORTS_EPISODE_TEASER=0 turns it off.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

TEASER_WINDOW = timedelta(hours=72)


def enabled() -> bool:
    return (os.environ.get('SHORTS_EPISODE_TEASER') or '1').strip().lower() not in ('0', 'false', 'off', 'no')


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _load_rows(path: Path) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict):
        data = data.get('episodes') or []
    return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def plan_teaser(
    longform_path: Path,
    history_path: Path,
    *,
    allowed_topic_ids: list[str] | None = None,
    now: datetime | None = None,
) -> dict | None:
    """Return the newest live long episode that still needs its teaser Short, or None."""
    if not enabled():
        return None
    now = now or datetime.now(timezone.utc)
    episodes = [e for e in _load_rows(longform_path) if str(e.get('video_id') or '').strip()]
    if not episodes:
        return None
    newest = max(episodes, key=lambda e: str(e.get('publish_at') or ''))
    published = _parse_time(newest.get('publish_at'))
    if published is None or published > now or now - published > TEASER_WINDOW:
        return None
    video_id = str(newest['video_id']).strip()
    topic_id = str(newest.get('topic_id') or '').strip()
    if not topic_id:
        return None
    if allowed_topic_ids is not None and topic_id not in allowed_topic_ids:
        return None
    if any(str(r.get('teaser_for') or '') == video_id for r in _load_rows(history_path)):
        return None
    return {
        'video_id': video_id,
        'title': str(newest.get('title') or '').split(' | ')[0].strip(),
        'topic_id': topic_id,
    }


def brief_line(plan: dict | None) -> str:
    """The planner brief's instruction for the script and critic agents."""
    if not plan:
        return ''
    return (
        f'This Short comes from the same topic as the channel\'s new long episode "{plan.get("title", "")}". '
        'It must stand on its own: pick one money decision from that topic and work it fully, with its own real '
        'numbers, its own result and its own Margin Rule, so a viewer who never watches the episode still learns '
        'something. Do not summarise the episode, do not reuse its title, and do not say "link below", '
        '"watch the full video", or ask viewers to subscribe or follow. Keep it 30 to 40 seconds.'
    )


def attach(script: dict, plan: dict | None) -> dict:
    """Mark the final script as this episode's teaser, so the upload pairs them and history records it."""
    if isinstance(script, dict):
        script.pop('teaser_for', None)
        if plan and plan.get('video_id'):
            script['teaser_for'] = plan['video_id']
    return script
