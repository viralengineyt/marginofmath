"""Two-part Shorts: Part 1 works one money decision and names the follow-up; the next Short is Part 2.

Multi-part Shorts that end on "Part 2 next" give a viewer a reason to come back to the channel.
This module only decides which part (if any) a new Short is and writes the brief lines for it.
State lives in memory/history.json: the finalize step records each published Short's `series`.

Rules:
- At most one new Part 1 per 20 hours, and never while a Part 2 is still owed.
- The next Short after a Part 1 is its Part 2, if it starts within 72 hours; otherwise the series is dropped.
  If a Part 2 run falls back to another topic, the next run tries Part 2 again inside that window.
- A Part 1 whose Part 2 never shipped in time is closed: when the next Short uploads, Part 1's description
  drops its "Part 2 is next" line and its title drops "(Part 1)", so no promise is left open.
  When Part 2 ships, Part 1's description points to it instead.
- SHORTS_SERIES=0 turns the whole feature off (closing old Part 1s still runs).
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
            owed = None if series.get('settled') else {**series, 'row': row}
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


NEXT_PART_LINE = re.compile(r'^Part 2 is next:.*$\n?', re.MULTILINE)
PART1_TITLE_SUFFIX = re.compile(r'\s*\(Part 1\)\s*$')


def _part1_rows(history_path: Path) -> list[dict]:
    return [
        r for r in _load_history(history_path)
        if r.get('video_id') and isinstance(r.get('series'), dict) and r['series'].get('part') == 1
    ]


def _answered_ids(history_path: Path) -> set[str]:
    return {
        str(r['series'].get('id') or '')
        for r in _load_history(history_path)
        if isinstance(r.get('series'), dict) and r['series'].get('part') == 2
    }


def expired_part1s(history_path: Path, *, now: datetime | None = None) -> list[dict]:
    """Part 1 Shorts whose Part 2 never shipped inside the window and that are not closed yet."""
    now = now or datetime.now(timezone.utc)
    answered = _answered_ids(history_path)
    out = []
    for row in _part1_rows(history_path):
        sid = str(row['series'].get('id') or '')
        created = _parse_time(row.get('created_at'))
        if row['series'].get('settled') or sid in answered or created is None:
            continue
        if now - created > PART2_WINDOW:
            out.append(row)
    return out


def closed_description(description: str, part2_url: str = '') -> str:
    """Part 1's description with its "Part 2 is next" line replaced by a Part 2 link, or removed."""
    if part2_url:
        replaced = NEXT_PART_LINE.sub(f'Part 2: {part2_url}\n', description, count=1)
        return replaced if replaced != description else f'{description.rstrip()}\n\nPart 2: {part2_url}'
    return re.sub(r'\n{3,}', '\n\n', NEXT_PART_LINE.sub('', description)).strip()


def _edit_snippet(youtube, video_id: str, *, part2_url: str = '', drop_part_label: bool = False) -> bool:
    resp = youtube.videos().list(part='snippet', id=video_id).execute() or {}
    items = resp.get('items') or []
    if not items:
        return False
    snip = items[0].get('snippet') or {}
    title = str(snip.get('title') or '')
    if drop_part_label:
        title = PART1_TITLE_SUFFIX.sub('', title).strip() or title
    body_snip = {
        'title': title,
        'description': closed_description(str(snip.get('description') or ''), part2_url),
        'categoryId': snip.get('categoryId') or '27',
    }
    for key in ('tags', 'defaultLanguage', 'defaultAudioLanguage'):
        if snip.get(key):
            body_snip[key] = snip[key]
    youtube.videos().update(part='snippet', body={'id': video_id, 'snippet': body_snip}).execute()
    return True


def close_loops(youtube, history_path: Path, script: dict, new_video_id: str, *, now: datetime | None = None) -> list[str]:
    """After a Short uploads: link its Part 1 if it is a Part 2, and close Part 1s whose Part 2 never came.

    Returns the Part 1 video ids that are now settled, so finalize can mark them in history. Never raises.
    """
    settled: list[str] = []
    series = script.get('series') if isinstance(script, dict) and isinstance(script.get('series'), dict) else None
    if series and series.get('part') == 2 and series.get('part1_video_id') and new_video_id:
        try:
            if _edit_snippet(youtube, str(series['part1_video_id']), part2_url=f'https://youtu.be/{new_video_id}'):
                settled.append(str(series['part1_video_id']))
        except Exception as exc:  # linking is a nice-to-have; the upload already succeeded
            print(f'[Series] Could not link Part 1 to Part 2: {exc}', flush=True)
    for row in expired_part1s(history_path, now=now):
        vid = str(row['video_id'])
        if vid in settled:
            continue
        try:
            if _edit_snippet(youtube, vid, drop_part_label=True):
                settled.append(vid)
                print(f'[Series] Part 2 never shipped for {vid}; closed its Part 2 promise.', flush=True)
        except Exception as exc:
            print(f'[Series] Could not close Part 1 {vid}: {exc}', flush=True)
    return settled


def mark_settled(history_path: Path, video_ids: list[str]) -> None:
    """Mark Part 1 rows as settled so they are never owed or closed again."""
    ids = {str(v) for v in video_ids or [] if v}
    if not ids:
        return
    path = Path(history_path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, list):
        return
    changed = False
    for row in data:
        if isinstance(row, dict) and str(row.get('video_id') or '') in ids and isinstance(row.get('series'), dict):
            row['series'] = {**row['series'], 'settled': True}
            changed = True
    if changed:
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        tmp.replace(path)
