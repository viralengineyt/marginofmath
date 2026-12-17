"""Ingest YouTube Analytics metrics and per-video retention curves (yt-analytics.readonly)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from typing import Any


DEFAULT_DATA_DIR = Path('data')
DEFAULT_HISTORY_PATH = Path('memory/history.json')
DEFAULT_LONGFORM_PATH = Path('memory/longform.json')

CORE_METRICS = 'views,averageViewDuration,averageViewPercentage,estimatedMinutesWatched,subscribersGained'
EXTENDED_METRICS = f'views,engagedViews,{CORE_METRICS.split(",", 1)[1]}'


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(content, encoding='utf-8')
    tmp.replace(path)


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def _build_credentials() -> Any:
    client_id = os.environ.get('YOUTUBE_CLIENT_ID', '').strip()
    client_secret = os.environ.get('YOUTUBE_CLIENT_SECRET', '').strip()
    refresh_token = os.environ.get('YOUTUBE_REFRESH_TOKEN', '').strip()
    if not (client_id and client_secret and refresh_token):
        return None
    from google.oauth2.credentials import Credentials

    return Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri='https://oauth2.googleapis.com/token',
        client_id=client_id,
        client_secret=client_secret,
    )


def _index_local_videos(history_path: Path, longform_path: Path) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for item in _load_json(history_path, []):
        vid = item.get('video_id')
        if vid:
            index[vid] = {
                'format': 'short',
                'title': item.get('title', ''),
                'topic_id': item.get('topic_id', ''),
                'opening_hook': item.get('opening_hook', ''),
                'publish_at': item.get('publish_at', ''),
            }
    for item in _load_json(longform_path, []):
        vid = item.get('video_id')
        if vid:
            index[vid] = {
                'format': 'longform',
                'title': item.get('title', ''),
                'topic_id': item.get('topic_id', ''),
                'opening_hook': '',
                'publish_at': item.get('publish_at', ''),
            }
    return index


def _rows_to_dicts(response: dict) -> list[dict]:
    headers = [col.get('name', '') for col in response.get('columnHeaders', [])]
    rows = response.get('rows') or []
    return [dict(zip(headers, row)) for row in rows if len(row) == len(headers)]


def _summarize_retention_curve(curve: list[dict]) -> dict:
    if not curve:
        return {}
    points = sorted(
        (
            {
                'ratio': float(pt['elapsedVideoTimeRatio']),
                'watch_pct': round(float(pt['audienceWatchRatio']) * 100, 2),
                'relative': (
                    round(float(pt['relativeRetentionPerformance']), 3)
                    if pt.get('relativeRetentionPerformance') is not None
                    else None
                ),
            }
            for pt in curve
            if pt.get('elapsedVideoTimeRatio') is not None and pt.get('audienceWatchRatio') is not None
        ),
        key=lambda p: p['ratio'],
    )
    if not points:
        return {}

    def _nearest(target: float) -> float | None:
        closest = min(points, key=lambda p: abs(p['ratio'] - target))
        return closest['watch_pct'] if abs(closest['ratio'] - target) <= 0.15 else None

    biggest_drop = None
    for prev, curr in zip(points, points[1:]):
        drop = round(prev['watch_pct'] - curr['watch_pct'], 2)
        if biggest_drop is None or drop > biggest_drop['drop_pct']:
            biggest_drop = {
                'from_ratio': prev['ratio'],
                'to_ratio': curr['ratio'],
                'drop_pct': drop,
            }

    return {
        'points': points,
        'hook_retention_pct': _nearest(0.10),
        'mid_retention_pct': _nearest(0.50),
        'end_retention_pct': _nearest(0.95),
        'biggest_drop': biggest_drop,
    }


def _derive_retention_guidance(videos: list[dict]) -> dict:
    with_curves = [v for v in videos if v.get('retention_summary')]
    shorts = [v for v in videos if v.get('format') == 'short']
    longs = [v for v in videos if v.get('format') == 'longform']

    hook_vals = [v['retention_summary']['hook_retention_pct'] for v in with_curves if v['retention_summary'].get('hook_retention_pct') is not None]
    mid_vals = [v['retention_summary']['mid_retention_pct'] for v in with_curves if v['retention_summary'].get('mid_retention_pct') is not None]
    end_vals = [v['retention_summary']['end_retention_pct'] for v in with_curves if v['retention_summary'].get('end_retention_pct') is not None]

    avg_hook = round(sum(hook_vals) / len(hook_vals), 1) if hook_vals else None
    avg_mid = round(sum(mid_vals) / len(mid_vals), 1) if mid_vals else None
    avg_end = round(sum(end_vals) / len(end_vals), 1) if end_vals else None

    if avg_hook is not None and avg_hook < 65:
        hook_guidance = f'Early hook retention averages {avg_hook}%. Open immediately with a concrete two-choice contrast and visible numbers at frame zero.'
    elif avg_hook is not None:
        hook_guidance = f'Early hook retention is {avg_hook}%. Keep opening hooks tight (4-7 words) with immediate visual contrast.'
    else:
        hook_guidance = 'No per-video retention curve samples yet. Lead at frame zero with a concrete 4-7 word choice and visible numbers.'

    if avg_mid is not None and avg_mid < 50:
        pacing_guidance = f'Mid-video retention averages {avg_mid}%. Tighten escalation before the pause and surface the hidden variable on the first setup line.'
    elif avg_mid is not None:
        pacing_guidance = f'Mid-video retention averages {avg_mid}%. Keep the silent pause crisp and transition directly into the worked calculation.'
    else:
        pacing_guidance = 'Keep escalation concise and reveal the hidden variable early so viewers stay through the thinking pause.'

    if avg_end is not None and avg_end < 35:
        ending_guidance = f'Ending retention averages {avg_end}%. Land the payoff calculation faster and match the closing line directly to the story setting.'
    elif avg_end is not None:
        ending_guidance = f'Ending retention averages {avg_end}%. Resolve the exact cash or time difference in the payoff and pair it with a story-matched closing.'
    else:
        ending_guidance = 'Resolve the exact numerical difference in the payoff and use a story-matched closing line rather than a generic sign-off.'

    return {
        'shorts_count': len(shorts),
        'longform_count': len(longs),
        'curves_analyzed': len(with_curves),
        'avg_hook_retention_pct': avg_hook,
        'avg_mid_retention_pct': avg_mid,
        'avg_end_retention_pct': avg_end,
        'hook_guidance': hook_guidance,
        'pacing_guidance': pacing_guidance,
        'ending_guidance': ending_guidance,
    }


def _render_markdown(payload: dict) -> str:
    status = payload.get('status', 'unknown')
    window = payload.get('window', {})
    guidance = payload.get('retention_insights', {})
    videos = payload.get('videos', [])

    lines = [
        '# YouTube Analytics Insights',
        '',
        f"- **Status:** `{status}`",
        f"- **Updated (UTC):** `{payload.get('updated_at', '')}`",
        f"- **Window:** `{window.get('start_date', '')}` to `{window.get('end_date', '')}`",
        f"- **Videos analyzed:** {len(videos)} (Shorts: {guidance.get('shorts_count', 0)}, Long-form: {guidance.get('longform_count', 0)}, Curves: {guidance.get('curves_analyzed', 0)})",
        '',
        '## Retention Guidance',
        f"- **Hook:** {guidance.get('hook_guidance', '')}",
        f"- **Pacing:** {guidance.get('pacing_guidance', '')}",
        f"- **Ending:** {guidance.get('ending_guidance', '')}",
    ]

    if videos:
        lines.extend(['', '## Recent Videos'])
        for v in videos[:10]:
            ret = v.get('retention_summary') or {}
            lines.append(
                f"- **{v.get('title') or v.get('video_id')}** (`{v.get('format', 'unknown')}`): "
                f"{v.get('views', 0)} views, avg {v.get('average_view_percentage', 0)}% viewed"
                + (
                    f", curve hook={ret.get('hook_retention_pct')}% mid={ret.get('mid_retention_pct')}% end={ret.get('end_retention_pct')}%"
                    if ret
                    else ''
                )
            )
    else:
        lines.extend(['', '_No YouTube Analytics video rows available yet; using safe baseline guidance._'])

    return '\n'.join(lines) + '\n'


def _merge_video_rows(primary: list[dict], extra: list[dict]) -> list[dict]:
    """Merge video rows by video_id without duplicating entries."""
    merged = list(primary)
    by_id = {v.get('video_id'): idx for idx, v in enumerate(merged) if v.get('video_id')}
    for row in extra:
        vid = row.get('video_id')
        if not vid:
            continue
        if vid in by_id:
            existing = merged[by_id[vid]]
            for k, v in row.items():
                if not existing.get(k) and v:
                    existing[k] = v
        else:
            by_id[vid] = len(merged)
            merged.append(row)
    return merged


def default_mcp_manager() -> Any:
    """Build an MCP manager when the Windsor.ai key is present, so scheduled Shorts and
    long-form runs read Windsor analytics too (not only the manual Agentic Studio)."""
    if not os.environ.get('WINDSOR_API_KEY', '').strip():
        return None
    try:
        from engine.mcp.client import MCPConnectorManager

        return MCPConnectorManager()
    except Exception as exc:  # optional connector; never block the pipeline
        print(f'MCP manager unavailable: {type(exc).__name__}: {exc}')
        return None


def ingest_youtube_analytics(
    data_dir: Path = DEFAULT_DATA_DIR,
    history_path: Path = DEFAULT_HISTORY_PATH,
    longform_path: Path = DEFAULT_LONGFORM_PATH,
    days: int = 28,
    *,
    cache_ttl_seconds: int = 0,
    mcp_manager: Any = None,
) -> dict:
    """Pull recent Shorts/longform metrics and retention curves into data/analytics_insights.{json,md}."""
    json_path = data_dir / 'analytics_insights.json'
    md_path = data_dir / 'analytics_insights.md'
    now = datetime.now(timezone.utc)
    end_date = now.date().isoformat()
    start_date = (now.date() - timedelta(days=days)).isoformat()

    existing = _load_json(json_path, {})
    if cache_ttl_seconds > 0 and isinstance(existing, dict) and existing.get('updated_at'):
        try:
            updated_dt = datetime.fromisoformat(str(existing['updated_at']).replace('Z', '+00:00'))
            if updated_dt.tzinfo is None:
                updated_dt = updated_dt.replace(tzinfo=timezone.utc)
            if (now - updated_dt).total_seconds() < cache_ttl_seconds:
                return existing
        except ValueError:
            pass

    mcp_videos: list[dict] = []
    cross_platform: list[dict] = []
    mcp_sources: list[str] = []
    if mcp_manager is None:
        mcp_manager = default_mcp_manager()
    if mcp_manager is not None:
        from engine.mcp.connectors import MultiSourceAnalyticsConnector

        try:
            multi = MultiSourceAnalyticsConnector(mcp_manager)
            mcp_sources = multi.available_sources()
            mcp_rows = multi.fetch_all_metrics(date_preset=f'last_{days}d') if mcp_sources else []
        except Exception as exc:  # connectors are optional; never block the pipeline
            print(f'MCP analytics sync skipped: {type(exc).__name__}: {exc}')
            mcp_rows = []
        # Only YouTube rows feed YouTube retention guidance; Instagram / web rows are kept apart
        # so another platform's reach and watch-time never skew Shorts hook/pacing decisions.
        mcp_videos = [r for r in mcp_rows if str(r.get('platform') or 'youtube') == 'youtube']
        cross_platform = [r for r in mcp_rows if str(r.get('platform') or 'youtube') != 'youtube']

    creds = _build_credentials()
    if creds is None:
        if mcp_videos:
            payload = {
                'status': 'ok_mcp',
                'updated_at': now.isoformat(timespec='seconds'),
                'window': {'start_date': start_date, 'end_date': end_date},
                'mcp_sources': mcp_sources,
                'videos': mcp_videos,
                **({'cross_platform_videos': cross_platform} if cross_platform else {}),
                'retention_insights': _derive_retention_guidance(mcp_videos),
            }
        else:
            payload = existing if isinstance(existing, dict) and existing.get('videos') else {
                'window': {'start_date': start_date, 'end_date': end_date},
                'videos': [],
                'retention_insights': _derive_retention_guidance([]),
            }
            payload['status'] = 'fallback_no_credentials'
            payload['updated_at'] = now.isoformat(timespec='seconds')
        _atomic_write(json_path, json.dumps(payload, indent=2) + '\n')
        _atomic_write(md_path, _render_markdown(payload))
        return payload

    try:
        from googleapiclient.discovery import build

        yt_analytics = build('youtubeAnalytics', 'v2', credentials=creds, cache_discovery=False)
        try:
            resp = yt_analytics.reports().query(
                ids='channel==MINE',
                startDate=start_date,
                endDate=end_date,
                metrics=EXTENDED_METRICS,
                dimensions='video',
                sort='-views',
                maxResults=25,
            ).execute()
        except Exception:
            resp = yt_analytics.reports().query(
                ids='channel==MINE',
                startDate=start_date,
                endDate=end_date,
                metrics=CORE_METRICS,
                dimensions='video',
                sort='-views',
                maxResults=25,
            ).execute()

        video_rows = _rows_to_dicts(resp)
        local_index = _index_local_videos(history_path, longform_path)

        videos: list[dict] = []
        for row in video_rows:
            vid = str(row.get('video', '')).strip()
            if not vid:
                continue
            meta = local_index.get(vid, {})
            retention_summary: dict = {}
            if len(videos) < 10 and (row.get('views') or 0) > 0:
                try:
                    curve_resp = yt_analytics.reports().query(
                        ids='channel==MINE',
                        startDate=start_date,
                        endDate=end_date,
                        metrics='audienceWatchRatio,relativeRetentionPerformance',
                        dimensions='elapsedVideoTimeRatio',
                        filters=f'video=={vid}',
                    ).execute()
                    retention_summary = _summarize_retention_curve(_rows_to_dicts(curve_resp))
                except Exception:
                    try:
                        curve_resp = yt_analytics.reports().query(
                            ids='channel==MINE',
                            startDate=start_date,
                            endDate=end_date,
                            metrics='audienceWatchRatio',
                            dimensions='elapsedVideoTimeRatio',
                            filters=f'video=={vid}',
                        ).execute()
                        retention_summary = _summarize_retention_curve(_rows_to_dicts(curve_resp))
                    except Exception:
                        retention_summary = {}

            videos.append({
                'video_id': vid,
                'format': meta.get('format', 'unknown'),
                'title': meta.get('title', ''),
                'topic_id': meta.get('topic_id', ''),
                'opening_hook': meta.get('opening_hook', ''),
                'views': int(row.get('views') or 0),
                'engaged_views': int(row['engagedViews']) if row.get('engagedViews') is not None else None,
                'average_view_duration_sec': round(float(row.get('averageViewDuration') or 0.0), 2),
                'average_view_percentage': round(float(row.get('averageViewPercentage') or 0.0), 2),
                'estimated_minutes_watched': round(float(row.get('estimatedMinutesWatched') or 0.0), 2),
                'subscribers_gained': int(row.get('subscribersGained') or 0),
                'retention_summary': retention_summary,
            })

        if mcp_videos:
            videos = _merge_video_rows(videos, mcp_videos)

        status = 'ok' if videos else 'empty_data'
        payload = {
            'status': status,
            'updated_at': now.isoformat(timespec='seconds'),
            'window': {'start_date': start_date, 'end_date': end_date},
            'mcp_sources': mcp_sources,
            'videos': videos,
            **({'cross_platform_videos': cross_platform} if cross_platform else {}),
            'retention_insights': _derive_retention_guidance(videos),
        }
    except Exception as exc:
        payload = existing if isinstance(existing, dict) and existing.get('videos') else {
            'window': {'start_date': start_date, 'end_date': end_date},
            'videos': [],
            'retention_insights': _derive_retention_guidance([]),
        }
        payload['status'] = f'fallback_error: {type(exc).__name__}'
        payload['updated_at'] = now.isoformat(timespec='seconds')

    _atomic_write(json_path, json.dumps(payload, indent=2) + '\n')
    _atomic_write(md_path, _render_markdown(payload))
    return payload


if __name__ == '__main__':
    result = ingest_youtube_analytics()
    print(f"Analytics ingestion status: {result.get('status')} ({len(result.get('videos', []))} videos)")
