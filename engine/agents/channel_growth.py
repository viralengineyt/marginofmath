"""Daily channel growth snapshot for @marginofmath.

Uses the YouTube Data API v3 (the same OAuth refresh token the uploader uses) to
record subscriber, view and per-video counts once a day, so growth can be tracked
even while the refresh token lacks the yt-analytics.readonly scope.

Writes:
  data/growth_log.json   one snapshot per UTC day (latest wins for the same day)
  data/growth_report.md  plain-language progress against the channel targets

Watch hours are not exposed by the Data API. They stay "unknown" here until the
Analytics API (or a Studio CSV / Windsor.ai) supplies them.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_LOG_PATH = Path('data/growth_log.json')
DEFAULT_REPORT_PATH = Path('data/growth_report.md')
DEFAULT_STATE_PATH = Path('analytics_state.json')

TARGET_SUBSCRIBERS = 5000
TARGET_WATCH_HOURS = 10000
TARGET_DATE = date(2027, 1, 31)
MAX_SNAPSHOTS = 400

# YouTube Partner Program bar for new channels until Jan 31, 2027 (support.google.com/youtube/answer/12843009).
# From Feb 1, 2027 new channels need 8,000 long-form hours (365 days) or 20M Shorts views (90 days).
YPP_DEADLINE = date(2027, 2, 1)
YPP_SUBSCRIBERS = 1000
YPP_WATCH_HOURS = 4000
YPP_SHORTS_VIEWS = 10_000_000


def build_youtube_data_client() -> Any:
    """Return a YouTube Data API v3 client, or None when credentials are missing."""
    client_id = os.environ.get('YOUTUBE_CLIENT_ID', '').strip()
    client_secret = os.environ.get('YOUTUBE_CLIENT_SECRET', '').strip()
    refresh_token = os.environ.get('YOUTUBE_REFRESH_TOKEN', '').strip()
    if not (client_id and client_secret and refresh_token):
        return None
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri='https://oauth2.googleapis.com/token',
        client_id=client_id,
        client_secret=client_secret,
    )
    return build('youtube', 'v3', credentials=creds, cache_discovery=False)


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def fetch_channel_snapshot(youtube: Any, video_ids: list[str], *, now: datetime | None = None) -> dict[str, Any]:
    """Read channel totals and per-video public counts from the Data API."""
    now = now or datetime.now(timezone.utc)
    resp = youtube.channels().list(part='snippet,statistics', mine=True).execute() or {}
    items = resp.get('items') or []
    if not items:
        raise RuntimeError('channels.list(mine=True) returned no channel for this token')
    chan = items[0]
    stats = chan.get('statistics') or {}
    snapshot: dict[str, Any] = {
        'date': now.date().isoformat(),
        'fetched_at': now.isoformat(timespec='seconds'),
        'channel_id': chan.get('id', ''),
        'channel_title': (chan.get('snippet') or {}).get('title', ''),
        'subscribers': None if stats.get('hiddenSubscriberCount') else _as_int(stats.get('subscriberCount')),
        'total_views': _as_int(stats.get('viewCount')),
        'video_count': _as_int(stats.get('videoCount')),
        'videos': {},
    }
    ids = [v for v in dict.fromkeys(video_ids) if v]
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        vresp = youtube.videos().list(part='statistics', id=','.join(batch), maxResults=50).execute() or {}
        for item in vresp.get('items') or []:
            vstats = item.get('statistics') or {}
            snapshot['videos'][item.get('id', '')] = {
                'views': _as_int(vstats.get('viewCount')),
                'likes': _as_int(vstats.get('likeCount')),
                'comments': _as_int(vstats.get('commentCount')),
            }
    return snapshot


def load_log(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def merge_snapshot(log: list[dict[str, Any]], snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Replace any snapshot for the same day, keep the log sorted and bounded."""
    kept = [s for s in log if s.get('date') != snapshot.get('date')]
    kept.append(snapshot)
    kept.sort(key=lambda s: str(s.get('date') or ''))
    return kept[-MAX_SNAPSHOTS:]


def _delta(log: list[dict[str, Any]], key: str, days: int) -> int | None:
    if not log:
        return None
    latest = log[-1]
    latest_val = latest.get(key)
    if latest_val is None:
        return None
    latest_day = date.fromisoformat(latest['date'])
    older = [s for s in log[:-1] if s.get(key) is not None and (latest_day - date.fromisoformat(s['date'])).days >= days]
    if not older:
        return None
    return int(latest_val) - int(older[-1][key])


def _watch_minutes_from_state(state: dict[str, Any] | None) -> tuple[float, float, bool]:
    """Sum per-video watch minutes (Windsor or Analytics) into (long_form, shorts, found_any)."""
    long_min = short_min = 0.0
    found = False
    for item in (state or {}).get('videos', []) or []:
        metrics = item.get('metrics') or {}
        raw = metrics.get('estimatedMinutesWatched', metrics.get('estimated_minutes_watched'))
        if raw is None:
            continue
        try:
            minutes = float(raw)
        except (TypeError, ValueError):
            continue
        found = True
        if str(item.get('format', '')).lower() == 'short':
            short_min += minutes
        else:
            long_min += minutes
    return long_min, short_min, found


def _watch_hours_line(watch_hours: float | None, state: dict[str, Any] | None) -> str:
    if watch_hours is not None:
        return f"- **Watch hours:** {watch_hours} / {TARGET_WATCH_HOURS:,} target"
    long_min, short_min, found = _watch_minutes_from_state(state)
    if not found:
        return f"- **Watch hours:** unknown (needs Analytics scope, Studio CSV or Windsor) / {TARGET_WATCH_HOURS:,} target"
    return (
        f"- **Watch hours, last 28 days (Windsor/Analytics):** long-form {long_min / 60:.1f} h "
        f"(counts toward YPP), Shorts {short_min / 60:.1f} h (does not count) / {TARGET_WATCH_HOURS:,} target"
    )


def _ypp_pace_lines(
    log: list[dict[str, Any]],
    state: dict[str, Any] | None,
    today: date,
    watch_hours: float | None,
) -> list[str]:
    """Plain pace check toward the current YPP bar before it rises on Feb 1, 2027."""
    days_left = (YPP_DEADLINE - today).days
    if days_left <= 0:
        return []
    long_min, _short_min, found = _watch_minutes_from_state(state)
    long_hours = watch_hours if watch_hours is not None else (long_min / 60.0 if found else None)
    subs = (log[-1] if log else {}).get('subscribers')
    lines = [
        '',
        f'## Monetisation pace before {YPP_DEADLINE.isoformat()} (bar rises after that)',
        '',
        f'- **Days left:** {days_left}',
    ]
    if long_hours is None:
        lines.append(f'- **Long-form watch hours:** unknown / {YPP_WATCH_HOURS:,} needed')
    else:
        need_h = max(0.0, YPP_WATCH_HOURS - float(long_hours))
        lines.append(
            f'- **Long-form watch hours:** {float(long_hours):.1f} / {YPP_WATCH_HOURS:,}; '
            f'needs {need_h / days_left:.1f} hours a day from now'
        )
    if subs is not None:
        need_s = max(0, YPP_SUBSCRIBERS - int(subs))
        lines.append(f'- **Subscribers:** {subs} / {YPP_SUBSCRIBERS:,}; needs {need_s / days_left:.1f} a day')
    d7 = _delta(log, 'total_views', 7)
    if d7 is not None:
        per_day = d7 / 7.0
        lines.append(
            f'- **All views, last 7 days:** {per_day:,.0f} a day; the Shorts route needs about '
            f'{YPP_SHORTS_VIEWS / 90:,.0f} Shorts views a day for 90 days'
        )
    return lines


def build_report(
    log: list[dict[str, Any]],
    *,
    state: dict[str, Any] | None = None,
    today: date | None = None,
    watch_hours: float | None = None,
) -> str:
    today = today or datetime.now(timezone.utc).date()
    days_left = max(0, (TARGET_DATE - today).days)
    lines = ['# Margin of Math growth report', '']
    if not log:
        lines.append('No channel snapshot yet. The daily analytics job records one once YouTube credentials work.')
        return '\n'.join(lines) + '\n'
    latest = log[-1]
    subs = latest.get('subscribers')
    lines += [
        f"- **Snapshot (UTC):** {latest.get('fetched_at', latest.get('date'))}",
        f"- **Subscribers:** {subs if subs is not None else 'hidden'} / {TARGET_SUBSCRIBERS:,} target",
        f"- **Total channel views:** {latest.get('total_views')}",
        f"- **Public videos:** {latest.get('video_count')}",
        _watch_hours_line(watch_hours, state),
        f"- **Days to {TARGET_DATE.isoformat()}:** {days_left}",
    ]
    if subs is not None and days_left > 0:
        needed = max(0, TARGET_SUBSCRIBERS - int(subs))
        lines.append(f'- **Subscribers needed per day:** {needed / days_left:.0f}')
    for label, days in (('day', 1), ('7 days', 7)):
        d_subs = _delta(log, 'subscribers', days)
        d_views = _delta(log, 'total_views', days)
        if d_subs is not None or d_views is not None:
            lines.append(f'- **Change over last {label}:** subscribers {d_subs:+d}' if d_subs is not None else f'- **Change over last {label}:** subscribers n/a')
            if d_views is not None:
                lines[-1] += f', views {d_views:+d}'
    lines += _ypp_pace_lines(log, state, today, watch_hours)

    titles: dict[str, tuple[str, str]] = {}
    for item in (state or {}).get('videos', []) or []:
        vid = item.get('video_id')
        if vid:
            titles[vid] = (str(item.get('title') or vid), str(item.get('format') or ''))
    videos = latest.get('videos') or {}
    ranked = sorted(videos.items(), key=lambda kv: kv[1].get('views') or 0, reverse=True)
    if ranked:
        lines += ['', '## Top videos by public views', '']
        for vid, vstats in ranked[:10]:
            title, fmt = titles.get(vid, (vid, ''))
            lines.append(f"- {title} ({fmt or 'video'}, `{vid}`): {vstats.get('views')} views, {vstats.get('likes')} likes, {vstats.get('comments')} comments")
    return '\n'.join(lines) + '\n'


def run_growth_snapshot(
    *,
    youtube: Any = None,
    state_path: Path = DEFAULT_STATE_PATH,
    log_path: Path = DEFAULT_LOG_PATH,
    report_path: Path = DEFAULT_REPORT_PATH,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record today's snapshot and rewrite the report. Never raises."""
    try:
        state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
    except (OSError, json.JSONDecodeError):
        state = {}
    video_ids = [str(v.get('video_id')) for v in state.get('videos', []) or [] if v.get('video_id')]
    client = youtube if youtube is not None else build_youtube_data_client()
    if client is None:
        return {'status': 'no_credentials'}
    try:
        snapshot = fetch_channel_snapshot(client, video_ids, now=now)
    except Exception as exc:  # noqa: BLE001 - growth tracking must never fail the job
        print(f'WARNING: channel growth snapshot failed ({type(exc).__name__}: {exc}).', flush=True)
        return {'status': f'error:{type(exc).__name__}'}
    log = merge_snapshot(load_log(log_path), snapshot)
    report = build_report(log, state=state, today=(now or datetime.now(timezone.utc)).date())
    if not dry_run:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(log, indent=1) + '\n', encoding='utf-8')
        report_path.write_text(report, encoding='utf-8')
    print(report, flush=True)
    return {
        'status': 'ok',
        'subscribers': snapshot.get('subscribers'),
        'total_views': snapshot.get('total_views'),
        'video_count': snapshot.get('video_count'),
    }


if __name__ == '__main__':
    import sys

    result = run_growth_snapshot(dry_run='--dry-run' in sys.argv)
    print(json.dumps(result, indent=2))
