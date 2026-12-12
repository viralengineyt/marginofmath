"""Automated, guardrailed YouTube Analytics performance loop for @marginofmath."""
from __future__ import annotations

from argparse import ArgumentParser
import csv
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from statistics import median
import sys
from typing import Any

from engine.agents.strategy_store import (
    BASELINE_THUMBNAIL_CTR_PCT,
    BASELINE_WINDOW_DAYS,
    DEFAULT_ANALYTICS_STATE_PATH,
    DEFAULT_LEARNED_RULES_PATH,
    DEFAULT_STRATEGY_WEIGHTS_PATH,
    HOOK_PATTERNS,
    LOCKED_GUARDRAILS,
    MATURE_MIN_AGE_HOURS,
    MAX_PERFORMANCE_OBSERVATIONS,
    MIN_SAMPLE_THRESHOLD,
    MIN_THUMBNAIL_IMPRESSIONS,
    THUMBNAIL_ARCHETYPES,
    TOPIC_PILLARS,
    VISUAL_RECIPES,
    WEIGHT_CEILING,
    WEIGHT_FLOOR,
    YPP_TARGET_DATE,
    YPP_TARGET_WATCH_HOURS,
    atomic_write_text,
    clamp_weight,
    evaluate_ypp_readiness,
    load_analytics_state,
    load_strategy_weights,
    normalize_thumbnail_archetype,
    observation_violates_guardrails,
    save_analytics_state,
    save_strategy_weights,
    sync_history_to_analytics_state,
)

SHORTS_METRICS = 'engagedViews,views,averageViewDuration,averageViewPercentage,subscribersGained'
SHORTS_CORE_METRICS = 'views,averageViewDuration,averageViewPercentage,subscribersGained'
LONGFORM_METRICS = 'views,averageViewDuration,averageViewPercentage,estimatedMinutesWatched,subscribersGained'

PERF_SECTION_HEADER = '## Performance Loop Observations'
IST = timezone(timedelta(hours=5, minutes=30))


def _parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _rows_to_dicts(response: dict) -> list[dict[str, Any]]:
    headers = [col.get('name', '') for col in response.get('columnHeaders', [])]
    rows = response.get('rows') or []
    return [dict(zip(headers, row)) for row in rows if len(row) == len(headers)]


def _is_scope_or_auth_error(exc: Exception) -> bool:
    text = f'{type(exc).__name__}: {exc}'.casefold()
    markers = (
        'yt-analytics.readonly',
        'insufficientpermissions',
        'insufficient permission',
        'access_token_scope_insufficient',
        'invalid_scope',
        'unauthorized',
        'forbidden',
        'http error 401',
        'http error 403',
        '403',
        '401',
    )
    return any(m in text for m in markers)


def _build_youtube_analytics_client() -> Any:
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
    return build('youtubeAnalytics', 'v2', credentials=creds, cache_discovery=False)


def filter_mature_videos(
    videos: list[dict[str, Any]],
    *,
    now: datetime,
    min_age_hours: int = MATURE_MIN_AGE_HOURS,
    window_days: int = BASELINE_WINDOW_DAYS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return mature Shorts and mature long-form videos published >=24h ago and within window_days."""
    min_cutoff = now - timedelta(hours=min_age_hours)
    max_cutoff = now - timedelta(days=window_days)
    mature_shorts: list[dict[str, Any]] = []
    mature_longs: list[dict[str, Any]] = []

    for item in videos:
        pub = _parse_iso_utc(item.get('publish_timestamp'))
        if pub is None or pub > min_cutoff or pub < max_cutoff:
            continue
        fmt = item.get('format')
        if fmt == 'short':
            mature_shorts.append(item)
        elif fmt == 'long':
            mature_longs.append(item)
    return mature_shorts, mature_longs


def _query_shorts_feed_metrics(
    yt_analytics: Any,
    video_ids: list[str],
    start_date: str,
    end_date: str,
) -> dict[str, dict[str, Any]]:
    """Query Shorts-only SHORTS_FEED metrics separately from long-form videos."""
    if not video_ids:
        return {}
    results: dict[str, dict[str, Any]] = {}
    vid_filter = f"video=={','.join(video_ids)};insightTrafficSourceType==SHORTS_FEED"

    try:
        resp = yt_analytics.reports().query(
            ids='channel==MINE',
            startDate=start_date,
            endDate=end_date,
            metrics=SHORTS_METRICS,
            dimensions='video',
            filters=vid_filter,
            maxResults=max(50, len(video_ids)),
        ).execute()
        for row in _rows_to_dicts(resp):
            vid = str(row.get('video', '')).strip()
            if vid:
                results[vid] = _normalize_metric_row(row, source='SHORTS_FEED')
        return results
    except Exception as exc:
        if _is_scope_or_auth_error(exc):
            raise

    # Fallback: query per-video SHORTS_FEED, splitting engagedViews if needed by API constraints.
    for vid in video_ids:
        single_filter = f'video=={vid};insightTrafficSourceType==SHORTS_FEED'
        merged: dict[str, Any] = {}
        try:
            resp = yt_analytics.reports().query(
                ids='channel==MINE',
                startDate=start_date,
                endDate=end_date,
                metrics=SHORTS_METRICS,
                dimensions='video',
                filters=single_filter,
            ).execute()
            rows = _rows_to_dicts(resp)
            if rows:
                results[vid] = _normalize_metric_row(rows[0], source='SHORTS_FEED')
            continue
        except Exception as exc:
            if _is_scope_or_auth_error(exc):
                raise

        try:
            core_resp = yt_analytics.reports().query(
                ids='channel==MINE',
                startDate=start_date,
                endDate=end_date,
                metrics=SHORTS_CORE_METRICS,
                dimensions='video',
                filters=single_filter,
            ).execute()
            core_rows = _rows_to_dicts(core_resp)
            if core_rows:
                merged.update(core_rows[0])
        except Exception as exc:
            if _is_scope_or_auth_error(exc):
                raise

        try:
            eng_resp = yt_analytics.reports().query(
                ids='channel==MINE',
                startDate=start_date,
                endDate=end_date,
                metrics='engagedViews',
                dimensions='insightTrafficSourceType',
                filters=single_filter,
            ).execute()
            eng_rows = _rows_to_dicts(eng_resp)
            if eng_rows and eng_rows[0].get('engagedViews') is not None:
                merged['engagedViews'] = eng_rows[0]['engagedViews']
        except Exception as exc:
            if _is_scope_or_auth_error(exc):
                raise

        if merged:
            results[vid] = _normalize_metric_row(merged, source='SHORTS_FEED')
    return results


def _query_longform_metrics(
    yt_analytics: Any,
    video_ids: list[str],
    start_date: str,
    end_date: str,
) -> dict[str, dict[str, Any]]:
    """Query long-form explainer metrics separately (never mixed into SHORTS_FEED)."""
    if not video_ids:
        return {}
    results: dict[str, dict[str, Any]] = {}
    resp = yt_analytics.reports().query(
        ids='channel==MINE',
        startDate=start_date,
        endDate=end_date,
        metrics=LONGFORM_METRICS,
        dimensions='video',
        filters=f"video=={','.join(video_ids)}",
        maxResults=max(25, len(video_ids)),
    ).execute()
    for row in _rows_to_dicts(resp):
        vid = str(row.get('video', '')).strip()
        if vid:
            results[vid] = _normalize_metric_row(row, source='LONGFORM')
    return results


def _normalize_metric_row(row: dict[str, Any], *, source: str) -> dict[str, Any]:
    views = int(float(row.get('views') or 0))
    engaged_raw = row.get('engagedViews')
    engaged_views = int(float(engaged_raw)) if engaged_raw is not None else views
    avg_dur = round(float(row.get('averageViewDuration') or 0.0), 2)
    avg_pct = round(float(row.get('averageViewPercentage') or 0.0), 2)
    subs = int(float(row.get('subscribersGained') or 0))
    est_mins_raw = row.get('estimatedMinutesWatched')
    if est_mins_raw is None and source == 'LONGFORM' and views > 0 and avg_dur > 0:
        est_mins_raw = views * avg_dur / 60.0
    out: dict[str, Any] = {
        'traffic_source': source,
        'views': views,
        'engagedViews': engaged_views,
        'averageViewDuration': avg_dur,
        'averageViewPercentage': avg_pct,
        'subscribersGained': subs,
    }
    if est_mins_raw is not None:
        out['estimatedMinutesWatched'] = round(max(0.0, float(est_mins_raw)), 2)
    if row.get('impressions') is not None:
        out['impressions'] = max(0, int(float(row['impressions'])))
    ctr_raw = row.get('thumbnailCtrPct') if row.get('thumbnailCtrPct') is not None else row.get('impressionsClickThroughRate')
    if ctr_raw is not None:
        out['thumbnailCtrPct'] = round(max(0.0, float(ctr_raw)), 2)
    for opt_key in ('stayedToWatchPct', 'earlyRetentionPct', 'midRetentionPct'):
        if row.get(opt_key) is not None:
            out[opt_key] = round(float(row[opt_key]), 2)
    return out


def _format_duration_mmss(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    total = max(0, round(float(seconds)))
    mins, secs = divmod(total, 60)
    return f'{mins}m {secs:02d}s'


def _parse_duration_cell(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if ':' in text:
        parts = [p.strip() for p in text.split(':')]
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return None
        if len(nums) == 2:
            return round(nums[0] * 60.0 + nums[1], 2)
        if len(nums) == 3:
            return round(nums[0] * 3600.0 + nums[1] * 60.0 + nums[2], 2)
        return None
    try:
        return round(float(text.rstrip('sS')), 2)
    except ValueError:
        return None


def _parse_num_cell(raw: Any) -> float | None:
    if raw is None:
        return None
    cleaned = str(raw).strip().replace(',', '').rstrip('%')
    if not cleaned or cleaned in ('-', '--', 'N/A', 'nan'):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def import_channel_report_csv(csv_path: Path, state: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Merge YouTube Studio channel_report.csv metrics into analytics_state videos without inventing rows."""
    if not csv_path.exists():
        return state, 0
    updated = json.loads(json.dumps(state))
    videos = updated.get('videos', [])
    by_id = {str(v.get('video_id', '')).strip(): v for v in videos if v.get('video_id')}
    by_title = {
        re.sub(r'[^a-z0-9]+', ' ', str(v.get('title', '')).casefold()).strip(): v
        for v in videos
        if v.get('title')
    }

    matched = 0
    with csv_path.open('r', encoding='utf-8-sig', newline='') as fh:
        reader = csv.DictReader(fh)
        for raw_row in reader:
            norm = {str(k).strip().casefold(): v for k, v in raw_row.items() if k is not None}
            vid = str(norm.get('content') or norm.get('video id') or norm.get('video') or '').strip()
            if vid.casefold() == 'total':
                continue
            target = by_id.get(vid)
            if target is None:
                raw_title = str(norm.get('video title') or norm.get('title') or '').strip()
                tkey = re.sub(r'[^a-z0-9]+', ' ', raw_title.casefold()).strip()
                target = by_title.get(tkey)
            if target is None:
                continue

            views = _parse_num_cell(norm.get('views'))
            engaged = _parse_num_cell(norm.get('engaged views') or norm.get('engagedviews'))
            stayed = _parse_num_cell(norm.get('stayed to watch') or norm.get('stayed to watch (%)') or norm.get('stayedtowatchpct'))
            avg_pct = _parse_num_cell(norm.get('average percentage viewed') or norm.get('average percentage viewed (%)') or norm.get('averageviewpercentage'))
            avg_dur = _parse_duration_cell(norm.get('average view duration') or norm.get('averageviewduration'))
            subs = _parse_num_cell(norm.get('subscribers') or norm.get('subscribers gained') or norm.get('subscribersgained'))
            watch_hours = _parse_num_cell(norm.get('watch time (hours)') or norm.get('watch time hours'))
            est_mins = _parse_num_cell(norm.get('estimated minutes watched') or norm.get('estimatedminuteswatched'))
            impressions = _parse_num_cell(norm.get('impressions'))
            ctr_pct = _parse_num_cell(
                norm.get('impressions click-through rate (%)')
                or norm.get('impressions click-through rate')
                or norm.get('thumbnail click-through rate (%)')
                or norm.get('thumbnail click-through rate')
                or norm.get('thumbnail ctr (%)')
                or norm.get('thumbnail ctr')
                or norm.get('ctr (%)')
                or norm.get('ctr')
            )
            if est_mins is None and watch_hours is not None:
                est_mins = watch_hours * 60.0

            if (
                views is None and engaged is None and avg_pct is None and avg_dur is None
                and impressions is None and ctr_pct is None
            ):
                continue
            if engaged is None and views is not None and stayed is not None:
                engaged = round(views * max(0.0, min(1.0, stayed / 100.0)))

            source = 'SHORTS_FEED' if target.get('format') == 'short' else 'LONGFORM'
            row_payload: dict[str, Any] = {
                'views': views or 0,
                'engagedViews': engaged if engaged is not None else (views or 0),
                'averageViewDuration': avg_dur or 0.0,
                'averageViewPercentage': avg_pct or 0.0,
                'subscribersGained': subs or 0,
            }
            if est_mins is not None:
                row_payload['estimatedMinutesWatched'] = est_mins
            if impressions is not None:
                row_payload['impressions'] = impressions
            if ctr_pct is not None:
                row_payload['thumbnailCtrPct'] = ctr_pct
            if stayed is not None:
                row_payload['stayedToWatchPct'] = stayed
            target['metrics'] = _normalize_metric_row(row_payload, source=source)
            matched += 1
    return updated, matched


def _short_scoring_components(
    item: dict[str, Any],
    *,
    now: datetime,
) -> tuple[dict[str, Any], float]:
    m = item['metrics']
    pub = _parse_iso_utc(item.get('publish_timestamp'))
    age_days = ((now - pub).total_seconds() / 86400.0) if pub is not None else 7.0
    maturity_w = 1.0 if age_days >= 7.0 else 0.7

    views = float(m.get('views') or 0.0)
    engaged = float(m.get('engagedViews') if m.get('engagedViews') is not None else views)
    avg_pct = float(m.get('averageViewPercentage') or 0.0)
    subs = float(m.get('subscribersGained') or 0.0)

    if m.get('stayedToWatchPct') is not None:
        stayed_rate = max(0.0, min(1.0, float(m['stayedToWatchPct']) / 100.0))
    elif views > 0:
        stayed_rate = max(0.0, min(1.0, engaged / views))
    else:
        stayed_rate = 0.0

    early_ret_pct = float(m.get('earlyRetentionPct') or m.get('hook_retention_pct') or (stayed_rate * 100.0))
    hook_survival_pct = round(0.65 * (stayed_rate * 100.0) + 0.35 * early_ret_pct, 2)
    mid_retention_pct = round(float(m.get('midRetentionPct') or avg_pct), 2)
    subs_per_1k = (subs * 1000.0 / max(1.0, engaged)) if engaged > 0 else 0.0

    return {
        'views': views,
        'engaged': engaged,
        'avg_pct': avg_pct,
        'subs': subs,
        'stayed_rate': stayed_rate,
        'hook_survival_pct': hook_survival_pct,
        'mid_retention_pct': mid_retention_pct,
        'subs_per_1k': subs_per_1k,
    }, maturity_w


def compute_shorts_baseline(
    shorts: list[dict[str, Any]],
    *,
    now: datetime,
    window_days: int = BASELINE_WINDOW_DAYS,
) -> dict[str, Any]:
    """Compute trailing 30-day rolling baseline across mature Shorts prioritizing Stayed-to-Watch & Subscriber Conversion."""
    cutoff = now - timedelta(days=window_days)
    eligible: list[tuple[dict[str, Any], dict[str, Any], float]] = []
    for item in shorts:
        if item.get('format') != 'short':
            continue
        pub = _parse_iso_utc(item.get('publish_timestamp'))
        if pub is None or pub < cutoff or pub > now - timedelta(hours=MATURE_MIN_AGE_HOURS):
            continue
        m = item.get('metrics')
        if not isinstance(m, dict):
            continue
        views = float(m.get('views') or 0)
        engaged = float(m.get('engagedViews') if m.get('engagedViews') is not None else views)
        avg_pct = float(m.get('averageViewPercentage') or 0.0)
        if views <= 0 and engaged <= 0 and avg_pct <= 0:
            continue
        comp, maturity_w = _short_scoring_components(item, now=now)
        eligible.append((item, comp, maturity_w))

    if not eligible:
        return {
            'window_days': window_days,
            'sample_count': 0,
            'mean_engaged_views': None,
            'mean_average_view_percentage': None,
            'mean_stayed_to_watch_rate': None,
            'mean_subs_per_1k_engaged': None,
            'scored_videos': [],
        }

    total_w = sum(w for _, _, w in eligible)
    mean_engaged = sum(comp['engaged'] * w for _, comp, w in eligible) / total_w
    mean_pct = sum(comp['avg_pct'] * w for _, comp, w in eligible) / total_w
    mean_stayed = sum(comp['stayed_rate'] * w for _, comp, w in eligible) / total_w
    mean_hook_surv = sum(comp['hook_survival_pct'] * w for _, comp, w in eligible) / total_w
    mean_sub_conv = sum(comp['subs_per_1k'] * w for _, comp, w in eligible) / total_w

    scored: list[dict[str, Any]] = []
    for item, comp, maturity_w in eligible:
        stayed_ratio = min(2.0, max(0.4, comp['hook_survival_pct'] / max(1.0, mean_hook_surv)))
        eng_ratio = min(2.0, max(0.4, comp['engaged'] / max(1.0, mean_engaged)))
        ret_ratio = min(2.0, max(0.4, comp['avg_pct'] / max(1.0, mean_pct)))
        sub_ratio = min(2.0, max(0.4, comp['subs_per_1k'] / mean_sub_conv)) if mean_sub_conv > 0 else 1.0
        composite = round(0.35 * stayed_ratio + 0.25 * eng_ratio + 0.20 * ret_ratio + 0.20 * sub_ratio, 4)
        scored.append({
            'video_id': item['video_id'],
            'topic_pillar': item.get('topic_pillar'),
            'hook_pattern': item.get('hook_pattern'),
            'visual_recipe': item.get('visual_recipe'),
            'views': int(comp['views']),
            'engagedViews': int(comp['engaged']),
            'stayed_to_watch_rate': round(comp['stayed_rate'], 4),
            'hook_survival_pct': comp['hook_survival_pct'],
            'mid_retention_pct': comp['mid_retention_pct'],
            'averageViewPercentage': round(comp['avg_pct'], 2),
            'subscribersGained': int(comp['subs']),
            'subs_per_1k_engaged': round(comp['subs_per_1k'], 2),
            'maturity_weight': maturity_w,
            'score': composite,
        })

    return {
        'window_days': window_days,
        'sample_count': len(eligible),
        'mean_engaged_views': round(mean_engaged, 2),
        'mean_average_view_percentage': round(mean_pct, 2),
        'mean_stayed_to_watch_rate': round(mean_stayed, 4),
        'mean_hook_survival_pct': round(mean_hook_surv, 2),
        'mean_subs_per_1k_engaged': round(mean_sub_conv, 2),
        'scored_videos': scored,
    }


def compute_longform_baseline(
    videos: list[dict[str, Any]],
    *,
    now: datetime,
    window_days: int = BASELINE_WINDOW_DAYS,
    pilot_min_avd_sec: float = 240.0,
) -> dict[str, Any]:
    """Score mature long-form explainers separately (AVD, retention, subscriber conversion) without mixing into Shorts."""
    cutoff = now - timedelta(days=window_days)
    eligible: list[tuple[dict[str, Any], float]] = []
    for item in videos:
        if item.get('format') != 'long':
            continue
        pub = _parse_iso_utc(item.get('publish_timestamp'))
        if pub is None or pub < cutoff or pub > now - timedelta(hours=MATURE_MIN_AGE_HOURS):
            continue
        m = item.get('metrics')
        if not isinstance(m, dict):
            continue
        views = float(m.get('views') or 0)
        avd = float(m.get('averageViewDuration') or 0.0)
        avg_pct = float(m.get('averageViewPercentage') or 0.0)
        if views <= 0 and avd <= 0 and avg_pct <= 0:
            continue
        age_days = (now - pub).total_seconds() / 86400.0
        eligible.append((item, 1.0 if age_days >= 7.0 else 0.7))

    if not eligible:
        return {
            'window_days': window_days,
            'sample_count': 0,
            'mean_views': None,
            'mean_average_view_duration_sec': None,
            'mean_average_view_percentage': None,
            'mean_subs_per_1k_views': None,
            'pilot_evaluation': None,
            'scored_videos': [],
        }

    total_w = sum(w for _, w in eligible)
    mean_views = sum(float(it['metrics'].get('views') or 0) * w for it, w in eligible) / total_w
    mean_avd = sum(float(it['metrics'].get('averageViewDuration') or 0.0) * w for it, w in eligible) / total_w
    mean_pct = sum(float(it['metrics'].get('averageViewPercentage') or 0.0) * w for it, w in eligible) / total_w
    mean_sub_conv = sum(
        (float(it['metrics'].get('subscribersGained') or 0) * 1000.0 / max(1.0, float(it['metrics'].get('views') or 0))) * w
        for it, w in eligible
    ) / total_w

    scored: list[dict[str, Any]] = []
    pilot_eval: dict[str, Any] | None = None
    total_longform_minutes = 0.0
    for item, maturity_w in eligible:
        m = item['metrics']
        views = float(m.get('views') or 0)
        avd = float(m.get('averageViewDuration') or 0.0)
        avg_pct = float(m.get('averageViewPercentage') or 0.0)
        subs = int(m.get('subscribersGained') or 0)
        est_mins = float(m['estimatedMinutesWatched']) if m.get('estimatedMinutesWatched') is not None else (views * avd / 60.0)
        total_longform_minutes += max(0.0, est_mins)
        subs_per_1k = (subs * 1000.0 / max(1.0, views)) if views > 0 else 0.0

        avd_ratio = min(2.0, max(0.4, avd / max(1.0, mean_avd)))
        pct_ratio = min(2.0, max(0.4, avg_pct / max(1.0, mean_pct)))
        sub_ratio = min(2.0, max(0.4, subs_per_1k / mean_sub_conv)) if mean_sub_conv > 0 else 1.0
        views_ratio = min(2.0, max(0.4, views / max(1.0, mean_views)))
        composite = round(0.40 * avd_ratio + 0.30 * pct_ratio + 0.20 * sub_ratio + 0.10 * views_ratio, 4)

        row = {
            'video_id': item['video_id'],
            'title': item.get('title', ''),
            'topic_pillar': item.get('topic_pillar'),
            'duration_tier': item.get('duration_tier', ''),
            'pilot_id': item.get('pilot_id', ''),
            'views': int(views),
            'averageViewDuration': round(avd, 2),
            'averageViewDurationFormatted': _format_duration_mmss(avd),
            'averageViewPercentage': round(avg_pct, 2),
            'subscribersGained': subs,
            'subs_per_1k_views': round(subs_per_1k, 2),
            'maturity_weight': maturity_w,
            'score': composite,
        }
        scored.append(row)

        if item.get('pilot_id') or item.get('duration_tier') == 'pilot_8_9m' or float(item.get('duration_sec') or 0.0) >= 420.0:
            pilot_eval = {
                'pilot_video_id': item['video_id'],
                'pilot_id': item.get('pilot_id') or 'pilot_8_9m',
                'average_view_duration_sec': round(avd, 2),
                'average_view_duration_formatted': _format_duration_mmss(avd),
                'average_view_percentage': round(avg_pct, 2),
                'subscribers_gained': subs,
                'meets_rollout_threshold': avd >= pilot_min_avd_sec,
                'rollout_threshold_sec': pilot_min_avd_sec,
            }

    qualified_hours = round(total_longform_minutes / 60.0, 2)
    target_dt = datetime(2027, 2, 1, 0, 0, tzinfo=timezone.utc)
    days_remaining = max(0, (target_dt.date() - now.date()).days)
    remaining_hours = round(max(0.0, YPP_TARGET_WATCH_HOURS - qualified_hours), 2)

    return {
        'window_days': window_days,
        'sample_count': len(eligible),
        'mean_views': round(mean_views, 2),
        'mean_average_view_duration_sec': round(mean_avd, 2),
        'mean_average_view_duration_formatted': _format_duration_mmss(mean_avd),
        'mean_average_view_percentage': round(mean_pct, 2),
        'mean_subs_per_1k_views': round(mean_sub_conv, 2),
        'qualified_longform_watch_hours': qualified_hours,
        'watch_hour_sprint': {
            'target_date': YPP_TARGET_DATE,
            'days_remaining': days_remaining,
            'target_watch_hours': YPP_TARGET_WATCH_HOURS,
            'remaining_watch_hours': remaining_hours,
            'required_daily_watch_hours': round(remaining_hours / max(1, days_remaining), 2),
            'shorts_feed_excluded': True,
        },
        'pilot_evaluation': pilot_eval,
        'scored_videos': scored,
    }


def compute_thumbnail_ctr_scoring(
    videos: list[dict[str, Any]],
    *,
    now: datetime,
    window_days: int = BASELINE_WINDOW_DAYS,
    baseline_ctr_pct: float = BASELINE_THUMBNAIL_CTR_PCT,
    min_impressions: int = MIN_THUMBNAIL_IMPRESSIONS,
) -> dict[str, Any]:
    """Score mature long-form thumbnail archetypes by impression-weighted CTR vs 1.49% baseline."""
    cutoff = now - timedelta(days=window_days)
    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in THUMBNAIL_ARCHETYPES}
    for item in videos:
        if item.get('format') != 'long':
            continue
        pub = _parse_iso_utc(item.get('publish_timestamp'))
        if pub is None or pub < cutoff or pub > now - timedelta(hours=MATURE_MIN_AGE_HOURS):
            continue
        m = item.get('metrics')
        if not isinstance(m, dict):
            continue
        impressions = int(float(m.get('impressions') or 0))
        ctr_raw = m.get('thumbnailCtrPct') if m.get('thumbnailCtrPct') is not None else m.get('impressionsClickThroughRate')
        if impressions <= 0 or ctr_raw is None:
            continue
        arch = normalize_thumbnail_archetype(str(item.get('thumbnail_archetype') or ''))
        if arch not in grouped:
            continue
        grouped[arch].append({
            'video_id': item['video_id'],
            'impressions': impressions,
            'ctr_pct': float(ctr_raw),
        })

    archetypes_summary: dict[str, Any] = {}
    total_impressions = 0
    weighted_ctr_sum = 0.0
    for arch in THUMBNAIL_ARCHETYPES:
        rows = grouped[arch]
        if not rows:
            archetypes_summary[arch] = {'samples': 0, 'impressions': 0, 'mean_ctr_pct': None}
            continue
        imp_sum = sum(r['impressions'] for r in rows)
        mean_ctr = sum(r['ctr_pct'] * r['impressions'] for r in rows) / max(1, imp_sum)
        total_impressions += imp_sum
        weighted_ctr_sum += mean_ctr * imp_sum
        archetypes_summary[arch] = {
            'samples': len(rows),
            'impressions': imp_sum,
            'mean_ctr_pct': round(mean_ctr, 2),
            'delta_vs_baseline_pct': round(mean_ctr - baseline_ctr_pct, 2),
            'qualified': imp_sum >= min_impressions,
        }

    return {
        'baseline_ctr_pct': baseline_ctr_pct,
        'min_impressions_threshold': min_impressions,
        'total_impressions': total_impressions,
        'overall_mean_ctr_pct': round(weighted_ctr_sum / max(1, total_impressions), 2) if total_impressions > 0 else None,
        'archetypes': archetypes_summary,
    }


def tune_thumbnail_weights(
    current_weights: dict[str, Any],
    ctr_summary: dict[str, Any],
    *,
    learning_rate: float = 0.18,
) -> tuple[dict[str, Any], bool, list[str]]:
    """Update bounded thumbnail archetype weights against the 1.49% baseline CTR while preserving exploration floor."""
    updated = json.loads(json.dumps(current_weights))
    weights_map = updated.setdefault('weights', {}).setdefault('thumbnail_archetype', {k: 0.25 for k in THUMBNAIL_ARCHETYPES})
    baseline_ctr = float(ctr_summary.get('baseline_ctr_pct') or BASELINE_THUMBNAIL_CTR_PCT)
    min_imp = int(ctr_summary.get('min_impressions_threshold') or MIN_THUMBNAIL_IMPRESSIONS)

    shifted = False
    observations: list[str] = []
    diag: dict[str, Any] = {}
    arch_rows = ctr_summary.get('archetypes') or {}
    qualified_items: list[tuple[str, dict[str, Any]]] = []

    for arch in THUMBNAIL_ARCHETYPES:
        cur_w = clamp_weight(float(weights_map.get(arch, 0.25)), WEIGHT_FLOOR, WEIGHT_CEILING)
        info = arch_rows.get(arch) or {'samples': 0, 'impressions': 0, 'mean_ctr_pct': None}
        imp = int(info.get('impressions') or 0)
        mean_ctr = info.get('mean_ctr_pct')
        if mean_ctr is not None and imp >= min_imp:
            confidence = min(1.0, imp / 500.0)
            rel_delta = max(-0.8, min(1.5, (float(mean_ctr) - baseline_ctr) / max(0.1, baseline_ctr)))
            new_w = clamp_weight(cur_w * (1.0 + learning_rate * confidence * rel_delta), WEIGHT_FLOOR, WEIGHT_CEILING)
            if abs(new_w - cur_w) >= 1e-4:
                shifted = True
            weights_map[arch] = new_w
            row_diag = {
                **info,
                'weight': new_w,
            }
            diag[arch] = row_diag
            qualified_items.append((arch, row_diag))
        else:
            weights_map[arch] = cur_w
            diag[arch] = {**info, 'weight': cur_w}

    updated.setdefault('diagnostics', {})['thumbnail_archetype'] = diag
    updated['thumbnail_experiments'] = {
        'baseline_ctr_pct': baseline_ctr,
        'exploration_floor': WEIGHT_FLOOR,
        'min_impressions_threshold': min_imp,
        'overall_mean_ctr_pct': ctr_summary.get('overall_mean_ctr_pct'),
        'archetypes': diag,
    }

    if qualified_items:
        best_arch, best_d = max(qualified_items, key=lambda kv: kv[1]['mean_ctr_pct'])
        if best_d['mean_ctr_pct'] >= baseline_ctr * 1.15:
            obs = (
                f"[thumbnail_archetype:{best_arch}] Outperforming {baseline_ctr:.2f}% CTR baseline "
                f"(ctr={best_d['mean_ctr_pct']:.2f}%, impressions={best_d['impressions']}, n={best_d['samples']}; "
                f"weight={best_d['weight']:.2f})."
            )
            if not observation_violates_guardrails(obs):
                observations.append(obs)
        lag_arch, lag_d = min(qualified_items, key=lambda kv: kv[1]['mean_ctr_pct'])
        if lag_d['mean_ctr_pct'] <= baseline_ctr * 0.85:
            obs = (
                f"[thumbnail_archetype:{lag_arch}] Trailing {baseline_ctr:.2f}% CTR baseline "
                f"(ctr={lag_d['mean_ctr_pct']:.2f}%, impressions={lag_d['impressions']}, n={lag_d['samples']}; "
                f"weight={lag_d['weight']:.2f})."
            )
            if not observation_violates_guardrails(obs):
                observations.append(obs)

    if shifted:
        updated['updated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    return updated, shifted, observations


def _build_streak_followup_variations(item: dict[str, Any]) -> list[dict[str, str]]:
    """Build deterministic, non-duplicative follow-up variations for a >=3x median streak winner."""
    fmt = str(item.get('format') or 'short')
    pillar = str(item.get('topic_pillar') or 'behavioral_trap')
    title = str(item.get('title') or '').strip()
    variations = [
        {
            'variation_type': 'us_uk_currency_flip',
            'topic_pillar': pillar,
            'prompt_hint': f'Recast the winning angle ({title or pillar}) in fresh US/UK currency & household numbers without reusing old figures.',
        },
        {
            'variation_type': 'stakes_rung_escalation',
            'topic_pillar': pillar,
            'prompt_hint': f'Escalate the core dilemma ({title or pillar}) across progressive multi-year rungs (1 yr -> 5 yr -> 10 yr -> 20 yr).',
        },
    ]
    if fmt == 'short':
        variations.append({
            'variation_type': 'longform_series_deep_dive',
            'topic_pillar': pillar,
            'prompt_hint': f'Expand {title or pillar} into an 8-9m 3-act US/UK persona case study to capture session watch hours.',
        })
    else:
        variations.append({
            'variation_type': 'short_story_teaser_spin_off',
            'topic_pillar': pillar,
            'prompt_hint': f'Extract a tight 45-55s Short focusing on one turning point from {title or pillar} linking back to the episode.',
        })
    return variations


def detect_streak_winners(
    videos: list[dict[str, Any]],
    *,
    now: datetime,
    window_days: int = BASELINE_WINDOW_DAYS,
    median_multiplier: float = 3.0,
    min_views_floor: int = 50,
) -> tuple[dict[str, Any], list[str]]:
    """Flag mature videos hitting >= 3x channel median views and emit follow-up variation specs."""
    cutoff = now - timedelta(days=window_days)
    min_cutoff = now - timedelta(hours=MATURE_MIN_AGE_HOURS)
    buckets: dict[str, list[tuple[dict[str, Any], float]]] = {'short': [], 'long': []}
    for item in videos:
        fmt = item.get('format')
        if fmt not in buckets:
            continue
        pub = _parse_iso_utc(item.get('publish_timestamp'))
        if pub is None or pub < cutoff or pub > min_cutoff:
            continue
        m = item.get('metrics')
        if not isinstance(m, dict):
            continue
        views = float(m.get('views') or 0.0)
        if views > 0:
            buckets[fmt].append((item, views))

    med_by_fmt: dict[str, float | None] = {}
    winners: list[dict[str, Any]] = []
    observations: list[str] = []

    for fmt, rows in buckets.items():
        if not rows:
            med_by_fmt[fmt] = None
            continue
        med_val = float(median(v for _, v in rows))
        med_by_fmt[fmt] = round(med_val, 2)
        threshold = max(float(min_views_floor), med_val * float(median_multiplier))
        for item, views in sorted(rows, key=lambda pair: pair[1], reverse=True):
            if views >= threshold:
                mult = round(views / max(1.0, med_val), 2)
                variations = _build_streak_followup_variations(item)
                winners.append({
                    'video_id': item['video_id'],
                    'format': fmt,
                    'title': item.get('title', ''),
                    'topic_id': item.get('topic_id', ''),
                    'topic_pillar': item.get('topic_pillar', ''),
                    'hook_pattern': item.get('hook_pattern', ''),
                    'visual_recipe': item.get('visual_recipe', ''),
                    'thumbnail_archetype': item.get('thumbnail_archetype', ''),
                    'views': int(views),
                    'channel_median_views': med_by_fmt[fmt],
                    'median_multiple': mult,
                    'followup_variations': variations,
                })
                obs = (
                    f"[streak_winner:{item['video_id']}] Hit {mult:.1f}x {fmt} median views "
                    f"({int(views)} vs median {med_by_fmt[fmt]:.0f}); queue fresh US/UK currency & escalated follow-up variations."
                )
                if not observation_violates_guardrails(obs):
                    observations.append(obs)

    summary = {
        'median_multiplier': float(median_multiplier),
        'shorts_median_views': med_by_fmt['short'],
        'longform_median_views': med_by_fmt['long'],
        'winners': winners[:10],
    }
    return summary, observations


def tune_strategy_weights(
    current_weights: dict[str, Any],
    baseline: dict[str, Any],
    *,
    longform_baseline: dict[str, Any] | None = None,
    min_samples: int = MIN_SAMPLE_THRESHOLD,
    learning_rate: float = 0.15,
) -> tuple[dict[str, Any], bool, list[str]]:
    """Update clamped Shorts strategy weights if sample threshold is met; score long-form separately."""
    updated = json.loads(json.dumps(current_weights))
    updated['baseline'] = {
        'window_days': baseline['window_days'],
        'sample_count': baseline['sample_count'],
        'mean_engaged_views': baseline['mean_engaged_views'],
        'mean_average_view_percentage': baseline['mean_average_view_percentage'],
        'mean_stayed_to_watch_rate': baseline.get('mean_stayed_to_watch_rate'),
        'mean_subs_per_1k_engaged': baseline.get('mean_subs_per_1k_engaged'),
    }
    if longform_baseline is not None:
        updated['longform_baseline'] = {
            'window_days': longform_baseline['window_days'],
            'sample_count': longform_baseline['sample_count'],
            'mean_views': longform_baseline['mean_views'],
            'mean_average_view_duration_sec': longform_baseline['mean_average_view_duration_sec'],
            'mean_average_view_duration_formatted': longform_baseline.get('mean_average_view_duration_formatted'),
            'mean_average_view_percentage': longform_baseline['mean_average_view_percentage'],
            'mean_subs_per_1k_views': longform_baseline.get('mean_subs_per_1k_views'),
            'qualified_longform_watch_hours': longform_baseline.get('qualified_longform_watch_hours', 0.0),
            'watch_hour_sprint': longform_baseline.get('watch_hour_sprint'),
            'pilot_evaluation': longform_baseline.get('pilot_evaluation'),
        }
        updated.setdefault('diagnostics', {})['longform'] = {
            'sample_count': longform_baseline['sample_count'],
            'videos': longform_baseline.get('scored_videos', []),
            'pilot_evaluation': longform_baseline.get('pilot_evaluation'),
        }

    scored = baseline.get('scored_videos') or []
    if baseline['sample_count'] < min_samples or not scored:
        return updated, False, []

    base_hook = float(baseline.get('mean_hook_survival_pct') or (baseline.get('mean_stayed_to_watch_rate') or 0.5) * 100.0)
    base_ret = float(baseline.get('mean_average_view_percentage') or 50.0)

    dimensions: tuple[tuple[str, tuple[str, ...]], ...] = (
        ('topic_pillar', TOPIC_PILLARS),
        ('hook_pattern', HOOK_PATTERNS),
        ('visual_recipe', VISUAL_RECIPES),
    )
    observations: list[str] = []

    for dim, allowed_keys in dimensions:
        grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in allowed_keys}
        for row in scored:
            val = row.get(dim)
            if val in grouped:
                grouped[val].append(row)

        dim_diag: dict[str, Any] = {}
        for key in allowed_keys:
            rows = grouped[key]
            cur_w = float(updated['weights'][dim].get(key, 1.0 / len(allowed_keys)))
            if not rows:
                updated['weights'][dim][key] = clamp_weight(cur_w)
                dim_diag[key] = {'samples': 0, 'weight': updated['weights'][dim][key]}
                continue

            w_sum = sum(r['maturity_weight'] for r in rows)
            mean_score = sum(r['score'] * r['maturity_weight'] for r in rows) / max(1e-6, w_sum)
            mean_eng = sum(r['engagedViews'] for r in rows) / len(rows)
            mean_ret = sum(r['averageViewPercentage'] for r in rows) / len(rows)
            mean_stayed = sum(r.get('stayed_to_watch_rate', 0.0) for r in rows) / len(rows)
            mean_hook_surv = sum(r.get('hook_survival_pct', 0.0) for r in rows) / len(rows)
            mean_mid_ret = sum(r.get('mid_retention_pct', r['averageViewPercentage']) for r in rows) / len(rows)
            mean_sub_conv = sum(r.get('subs_per_1k_engaged', 0.0) for r in rows) / len(rows)

            # Damped nudge proportional to deviation from 1.0 baseline, clamped strictly to [0.15, 0.45].
            confidence = min(1.0, len(rows) / 3.0)
            target_w = cur_w * (1.0 + learning_rate * confidence * (mean_score - 1.0))
            new_w = clamp_weight(target_w, WEIGHT_FLOOR, WEIGHT_CEILING)
            updated['weights'][dim][key] = new_w
            dim_diag[key] = {
                'samples': len(rows),
                'mean_score': round(mean_score, 3),
                'mean_engaged_views': round(mean_eng, 1),
                'mean_stayed_to_watch_pct': round(mean_stayed * 100.0, 1),
                'mean_hook_survival_pct': round(mean_hook_surv, 1),
                'mean_mid_retention_pct': round(mean_mid_ret, 1),
                'mean_average_view_percentage': round(mean_ret, 1),
                'mean_subs_per_1k_engaged': round(mean_sub_conv, 2),
                'weight': new_w,
            }

        updated['diagnostics'][dim] = dim_diag

        # Generate concise data-backed observations distinguishing hook survival from mid-video retention.
        qualified = [(k, d) for k, d in dim_diag.items() if d.get('samples', 0) >= 2]
        if qualified:
            best_k, best_d = max(qualified, key=lambda kv: kv[1]['mean_score'])
            if best_d['mean_score'] >= 1.10:
                obs = (
                    f"[{dim}:{best_k}] Outperforming 30d Shorts baseline "
                    f"(score={best_d['mean_score']:.2f}, stayed={best_d['mean_stayed_to_watch_pct']:.1f}%, "
                    f"subs_per_1k={best_d['mean_subs_per_1k_engaged']:.1f}, "
                    f"avg_retention={best_d['mean_average_view_percentage']:.1f}%, n={best_d['samples']}; "
                    f"weight={best_d['weight']:.2f})."
                )
                if not observation_violates_guardrails(obs):
                    observations.append(obs)
            else:
                split_diag = [
                    (k, d) for k, d in qualified
                    if d['mean_hook_survival_pct'] >= base_hook * 1.05
                    and d['mean_mid_retention_pct'] <= base_ret * 0.85
                ]
                if split_diag:
                    sp_k, sp_d = split_diag[0]
                    obs = (
                        f"[{dim}:{sp_k}] Hook survived ({sp_d['mean_hook_survival_pct']:.1f}% stayed) "
                        f"but mid-video retention trailed ({sp_d['mean_mid_retention_pct']:.1f}% vs {base_ret:.1f}%, "
                        f"n={sp_d['samples']}); tighten middle proof pacing without changing hook (weight={sp_d['weight']:.2f})."
                    )
                    if not observation_violates_guardrails(obs):
                        observations.append(obs)
                else:
                    lag_k, lag_d = min(qualified, key=lambda kv: kv[1]['mean_score'])
                    if lag_d['mean_score'] <= 0.85:
                        hook_note = (
                            'low stayed-to-watch hook'
                            if lag_d['mean_hook_survival_pct'] <= base_hook * 0.85
                            else 'trailing retention/conversion'
                        )
                        obs = (
                            f"[{dim}:{lag_k}] Trailing 30d Shorts baseline on {hook_note} "
                            f"(score={lag_d['mean_score']:.2f}, stayed={lag_d['mean_stayed_to_watch_pct']:.1f}%, "
                            f"subs_per_1k={lag_d['mean_subs_per_1k_engaged']:.1f}, "
                            f"avg_retention={lag_d['mean_average_view_percentage']:.1f}%, n={lag_d['samples']}; "
                            f"weight={lag_d['weight']:.2f})."
                        )
                        if not observation_violates_guardrails(obs):
                            observations.append(obs)

    updated['updated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    return updated, True, observations


def update_learned_edit_rules(
    observations: list[str],
    *,
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
    now: datetime | None = None,
    dry_run: bool = False,
) -> tuple[bool, list[str]]:
    """Append deduplicated, capped data-backed observations under PERF_SECTION_HEADER without altering locked rules."""
    clean_obs = [obs.strip() for obs in observations if obs.strip() and not observation_violates_guardrails(obs)]
    if not clean_obs:
        return False, []

    existing_text = rules_path.read_text(encoding='utf-8') if rules_path.exists() else '# @marginofmath Learned Edit Rules\n\n## Active Rules\n'
    if PERF_SECTION_HEADER in existing_text:
        head, tail = existing_text.split(PERF_SECTION_HEADER, 1)
    else:
        head, tail = existing_text.rstrip() + '\n\n', ''

    existing_lines = [
        line.strip() for line in tail.splitlines()
        if line.strip().startswith('- ')
    ]

    def _obs_key(line: str) -> str:
        m = re.search(r'\[([a-z_]+:[a-z_]+)\]', line)
        if m:
            return m.group(1)
        return re.sub(r'[^a-z0-9]+', ' ', line.casefold()).strip()

    by_key: dict[str, str] = {}
    ordered_keys: list[str] = []
    for line in existing_lines:
        k = _obs_key(line)
        if k not in by_key:
            ordered_keys.append(k)
        by_key[k] = line

    stamp = (now or datetime.now(IST)).strftime('%Y-%m-%d')
    added_or_updated: list[str] = []
    for obs in clean_obs:
        body = re.sub(r'^-\s+`\d{4}-\d{2}-\d{2}`\s+', '', obs)
        formatted = f'- `{stamp}` {body}'
        k = _obs_key(formatted)
        if by_key.get(k) == formatted:
            continue
        if k not in by_key:
            ordered_keys.append(k)
        by_key[k] = formatted
        added_or_updated.append(formatted)

    if not added_or_updated:
        return False, []

    # Cap total rolling observations so learned_edit_rules.md never bloats.
    kept_keys = ordered_keys[-MAX_PERFORMANCE_OBSERVATIONS:]
    rendered_tail = '\n'.join(by_key[k] for k in kept_keys)
    new_content = (
        head.rstrip()
        + '\n\n'
        + PERF_SECTION_HEADER
        + '\n<!-- Automated SHORTS_FEED performance summaries; locked visual/brand/schedule rules above are immutable. -->\n'
        + rendered_tail
        + '\n'
    )
    if not dry_run:
        atomic_write_text(rules_path, new_content)
    return True, added_or_updated


def run_analytics_loop(
    *,
    dry_run: bool = False,
    days: int = BASELINE_WINDOW_DAYS,
    min_samples: int = MIN_SAMPLE_THRESHOLD,
    state_path: Path = DEFAULT_ANALYTICS_STATE_PATH,
    weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
    analytics_client: Any = None,
    now: datetime | None = None,
    history_path: Path | None = None,
    longform_path: Path | None = None,
    csv_path: Path | None = None,
) -> dict[str, Any]:
    """Execute one cycle of the YouTube Analytics fetcher and guardrailed strategy weight tuner."""
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if dry_run or state_path != DEFAULT_ANALYTICS_STATE_PATH and history_path is None and longform_path is None:
        state = load_analytics_state(state_path)
    else:
        state = sync_history_to_analytics_state(
            state_path,
            history_path=history_path or Path('memory/history.json'),
            longform_path=longform_path or Path('memory/longform.json'),
        )

    weights = load_strategy_weights(weights_path)
    mature_shorts, mature_longs = filter_mature_videos(
        state.get('videos', []),
        now=ref_now,
        min_age_hours=MATURE_MIN_AGE_HOURS,
        window_days=days,
    )

    client = analytics_client if analytics_client is not None else _build_youtube_analytics_client()
    fetch_status = 'ok'
    fetched_shorts: dict[str, dict[str, Any]] = {}
    fetched_longs: dict[str, dict[str, Any]] = {}

    if client is None:
        fetch_status = 'fallback_no_credentials'
        print(
            'WARNING: YouTube Analytics OAuth credentials not configured; skipping live fetch without failing pipeline.',
            flush=True,
        )
    else:
        start_date = (ref_now.date() - timedelta(days=days)).isoformat()
        end_date = ref_now.date().isoformat()
        try:
            short_ids = [v['video_id'] for v in mature_shorts]
            long_ids = [v['video_id'] for v in mature_longs]
            fetched_shorts = _query_shorts_feed_metrics(client, short_ids, start_date, end_date)
            fetched_longs = _query_longform_metrics(client, long_ids, start_date, end_date)
        except Exception as exc:
            if _is_scope_or_auth_error(exc):
                fetch_status = 'fallback_missing_scope'
                print(
                    f'WARNING: YouTube Analytics API unavailable (missing yt-analytics.readonly scope or insufficient permissions: {exc}). '
                    'Degrading gracefully without mutating weights.',
                    flush=True,
                )
            else:
                fetch_status = f'fallback_error:{type(exc).__name__}'
                print(
                    f'WARNING: YouTube Analytics fetch failed ({type(exc).__name__}: {exc}); degrading gracefully.',
                    flush=True,
                )

    fetch_iso = ref_now.isoformat(timespec='seconds')
    updated_state = json.loads(json.dumps(state))
    csv_matched = 0
    if csv_path is not None and csv_path.exists():
        updated_state, csv_matched = import_channel_report_csv(csv_path, updated_state)
        if fetch_status.startswith('fallback_') and csv_matched > 0:
            fetch_status = 'csv_seeded'
    updated_state['last_sync_status'] = fetch_status
    for item in updated_state.get('videos', []):
        vid = item.get('video_id')
        if item.get('format') == 'short' and vid in fetched_shorts:
            item['metrics'] = fetched_shorts[vid]
            item['last_analytics_fetch'] = fetch_iso
        elif item.get('format') == 'long' and vid in fetched_longs:
            item['metrics'] = fetched_longs[vid]
            item['last_analytics_fetch'] = fetch_iso

    baseline = compute_shorts_baseline(updated_state.get('videos', []), now=ref_now, window_days=days)
    longform_baseline = compute_longform_baseline(updated_state.get('videos', []), now=ref_now, window_days=days)
    thumb_ctr = compute_thumbnail_ctr_scoring(
        updated_state.get('videos', []),
        now=ref_now,
        window_days=days,
        baseline_ctr_pct=float(weights.get('thumbnail_experiments', {}).get('baseline_ctr_pct', BASELINE_THUMBNAIL_CTR_PCT)),
        min_impressions=int(weights.get('thumbnail_experiments', {}).get('min_impressions_threshold', MIN_THUMBNAIL_IMPRESSIONS)),
    )
    ypp_readiness = evaluate_ypp_readiness(
        updated_state,
        recent_scripts_path=Path('memory/recent_scripts.json'),
        history_path=history_path or Path('memory/history.json'),
        longform_path=longform_path or Path('memory/longform.json'),
        now=ref_now,
    )
    new_weights, shifted, observations = tune_strategy_weights(
        weights,
        baseline,
        longform_baseline=longform_baseline,
        min_samples=min_samples,
    )
    new_weights, thumb_shifted, thumb_obs = tune_thumbnail_weights(new_weights, thumb_ctr)
    streak_summary, streak_obs = detect_streak_winners(updated_state.get('videos', []), now=ref_now, window_days=days)
    new_weights['streak_winners'] = streak_summary
    shifted = shifted or thumb_shifted or bool(streak_summary.get('winners'))
    observations = observations + thumb_obs + streak_obs
    new_weights.setdefault('ypp_readiness', {}).update({
        'target_monetization_date': ypp_readiness['target_date'],
        'target_public_watch_hours': ypp_readiness['target_public_watch_hours'],
        'shorts_feed_counts_for_watch_hours': False,
        'qualified_longform_watch_hours': ypp_readiness['qualified_longform_watch_hours'],
        'originality_non_repetitive_hygiene': ypp_readiness['originality_non_repetitive_hygiene']['passed'],
    })
    rules_changed, rule_lines = update_learned_edit_rules(
        observations,
        rules_path=rules_path,
        now=ref_now.astimezone(IST),
        dry_run=dry_run,
    )

    if not dry_run:
        save_analytics_state(updated_state, state_path)
        if shifted or longform_baseline['sample_count'] > 0 or not weights_path.exists():
            save_strategy_weights(new_weights, weights_path)

    return {
        'dry_run': dry_run,
        'status': fetch_status,
        'csv_matched_count': csv_matched,
        'mature_shorts_count': len(mature_shorts),
        'mature_longform_count': len(mature_longs),
        'fetched_shorts_count': len(fetched_shorts),
        'fetched_longform_count': len(fetched_longs),
        'baseline': new_weights['baseline'],
        'longform_baseline': new_weights.get('longform_baseline'),
        'thumbnail_ctr': new_weights.get('thumbnail_experiments'),
        'streak_winners': new_weights.get('streak_winners'),
        'weights_shifted': shifted,
        'weights': new_weights['weights'],
        'rules_updated': rules_changed,
        'observations': rule_lines or observations,
        'ypp_readiness': ypp_readiness,
        'locked_guardrails_intact': LOCKED_GUARDRAILS['resolution'] == [1080, 1920],
    }


def main(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(description='Run @marginofmath automated YouTube Analytics feedback loop.')
    parser.add_argument('--dry-run', action='store_true', help='Simulate fetch and scoring without writing files.')
    parser.add_argument('--ypp-check', action='store_true', help='Print pre-Feb 1 YPP readiness summary without mutating files.')
    parser.add_argument('--days', type=int, default=BASELINE_WINDOW_DAYS, help='Trailing baseline window in days (default: 30).')
    parser.add_argument('--min-samples', type=int, default=MIN_SAMPLE_THRESHOLD, help='Minimum mature Shorts before tuning weights.')
    parser.add_argument('--state-path', type=Path, default=DEFAULT_ANALYTICS_STATE_PATH)
    parser.add_argument('--weights-path', type=Path, default=DEFAULT_STRATEGY_WEIGHTS_PATH)
    parser.add_argument('--rules-path', type=Path, default=DEFAULT_LEARNED_RULES_PATH)
    parser.add_argument('--csv', type=Path, default=None, help='Optional YouTube Studio channel_report.csv to seed metrics.')
    args = parser.parse_args(argv)

    if args.ypp_check:
        state = load_analytics_state(args.state_path)
        print(json.dumps(evaluate_ypp_readiness(state), indent=2))
        return 0

    summary = run_analytics_loop(
        dry_run=args.dry_run,
        days=args.days,
        min_samples=args.min_samples,
        state_path=args.state_path,
        weights_path=args.weights_path,
        rules_path=args.rules_path,
        csv_path=args.csv,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
