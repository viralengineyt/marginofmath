"""Two-part Shorts: Part 1 works one money decision and names the follow-up; the next Short is Part 2.

Multi-part Shorts that end on "Part 2 next" give a viewer a reason to come back to the channel.
This module only decides which part (if any) a new Short is and writes the brief lines for it.
State lives in memory/history.json: the finalize step records each published Short's `series`.

Rules:
- At most one new Part 1 per 20 hours, and never while a Part 2 is still owed.
- The next Short after a Part 1 is its Part 2, if it starts within 72 hours; otherwise the series is dropped.
  If a Part 2 run falls back to another topic, the next run tries Part 2 again inside that window.
- SHORTS_SERIES=0 turns the whole feature off.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

PART1_GAP = timedelta(hours=20)
PART2_WINDOW = timedelta(hours=72)
MAX_NEXT_PART_CHARS = 70


def enabled() -> bool:
    return (os.environ.get('SHORTS_SERIES') or '1').strip().lower() not in ('0', 'false', 'off', 'no')


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _load_history(history_path: Path) -> list[dict]:
    try:
        data = json.loads(Path(history_path).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return []
    return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def clean_next_part(text: object) -> str:
    """A short on-screen teaser like "Part 2: what if you wait ten more years?", or '' if unusable."""
    if not isinstance(text, str):
        return ''
    t = re.sub(r'\s+', ' ', text).strip().strip('"').strip()
    t = re.sub(r'^part\s*(2|two)\s*[:\-–—]?\s*', '', t, flags=re.IGNORECASE).strip()
    if not t or re.search(r'\b(subscribe|follow|like|comment|bell)\b', t, re.IGNORECASE):
        return ''
    t = t[:1].upper() + t[1:]
    if len(t) > MAX_NEXT_PART_CHARS:
        return ''
    return t


def plan_series(history_path: Path, *, now: datetime | None = None) -> dict | None:
    """Return {'part': 1, 'id': ...} or {'part': 2, 'id': ..., 'topic_id', 'part1_title', 'next_part', ...}, else None."""
    if not enabled():
        return None
    now = now or datetime.now(timezone.utc)
    shorts = [r for r in _load_history(history_path) if r.get('video_id')]
    owed: dict | None = None
    last_part1_at: datetime | None = None
    for row in shorts:
        series = row.get('series') if isinstance(row.get('series'), dict) else None
        if not series:
            continue  # a normal Short in between does not cancel an owed Part 2
        part = series.get('part')
        if part == 1:
            owed = {**series, 'row': row}
            created = _parse_time(row.get('created_at'))
            if created:
                last_part1_at = created
        elif part == 2 and owed is not None and series.get('id') == owed.get('id'):
            owed = None
    if owed is not None:
        row = owed['row']
        created = _parse_time(row.get('created_at'))
        if created and now - created <= PART2_WINDOW and clean_next_part(owed.get('next_part')):
            return {
                'part': 2,
                'id': str(owed.get('id') or ''),
                'topic_id': str(row.get('topic_id') or ''),
                'part1_title': re.sub(r'\s*\(Part \d\)\s*$', '', str(row.get('title') or '').split(' | ')[0]).strip(),
                'part1_video_id': str(row.get('video_id') or ''),
                'part1_hook': str(row.get('opening_hook') or ''),
                'next_part': clean_next_part(owed.get('next_part')),
            }
    if last_part1_at is not None and now - last_part1_at < PART1_GAP:
        return None
    return {'part': 1, 'id': now.strftime('s%Y%m%d%H%M')}


def brief_line(plan: dict | None) -> str:
    """The planner brief's series instruction for the script and critic agents."""
    if not plan:
        return ''
    if plan.get('part') == 1:
        return (
            'This Short is Part 1 of a two-part series. Work this decision fully, with its own result and Margin Rule, '
            'as usual. Also return next_part: one short question (under 60 characters) that Part 2 will answer about '
            'the same example with one thing changed, such as a longer time, a bigger amount or the other choice '
            '(for example "What if you wait ten more years?"). Keep it 30 to 40 seconds. Do not ask viewers to subscribe or follow.'
        )
    return (
        f'This Short is Part 2 of a two-part series. Part 1 was "{plan.get("part1_title", "")}" and ended on this open '
        f'question: "{plan.get("next_part", "")}". Answer exactly that question with new worked numbers on the same '
        'example. Open with one short line that recaps Part 1\'s result with its number, then the new twist. '
        'Do not reuse Part 1\'s opening line or title. Keep it 30 to 40 seconds. Do not ask viewers to subscribe or follow.'
    )


def attach(script: dict, plan: dict | None) -> dict:
    """Label the final script with its series part. A Part 1 without a usable next_part is a normal Short."""
    script.pop('series', None)
    if not plan or not isinstance(script, dict):
        return script
    if plan.get('part') == 1:
        nxt = clean_next_part(script.get('next_part'))
        if not nxt:
            return script
        script['series'] = {'part': 1, 'id': plan['id'], 'next_part': nxt}
    elif plan.get('part') == 2:
        script['series'] = {
            'part': 2,
            'id': plan['id'],
            'part1_title': plan.get('part1_title', ''),
            'part1_video_id': plan.get('part1_video_id', ''),
        }
    return script
