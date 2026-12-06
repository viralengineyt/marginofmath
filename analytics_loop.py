"""Automated, guardrailed YouTube Analytics performance loop for @marginofmath."""
from __future__ import annotations

from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

from engine.agents.strategy_store import (
    BASELINE_WINDOW_DAYS,
    DEFAULT_ANALYTICS_STATE_PATH,
    DEFAULT_LEARNED_RULES_PATH,
    DEFAULT_STRATEGY_WEIGHTS_PATH,
    HOOK_PATTERNS,
    LOCKED_GUARDRAILS,
    MATURE_MIN_AGE_HOURS,
    MAX_PERFORMANCE_OBSERVATIONS,
    MIN_SAMPLE_THRESHOLD,
    TOPIC_PILLARS,
    VISUAL_RECIPES,
    WEIGHT_CEILING,
    WEIGHT_FLOOR,
    atomic_write_text,
    clamp_weight,
    load_analytics_state,
    load_strategy_weights,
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
    views = int(row.get('views') or 0)
    engaged_raw = row.get('engagedViews')
    engaged_views = int(engaged_raw) if engaged_raw is not None else views
    avg_dur = round(float(row.get('averageViewDuration') or 0.0), 2)
    avg_pct = round(float(row.get('averageViewPercentage') or 0.0), 2)
    subs = int(row.get('subscribersGained') or 0)
    return {
        'traffic_source': source,
        'views': views,
        'engagedViews': engaged_views,
        'averageViewDuration': avg_dur,
        'averageViewPercentage': avg_pct,
        'subscribersGained': subs,
    }


def compute_shorts_baseline(
    shorts: list[dict[str, Any]],
    *,
    now: datetime,
    window_days: int = BASELINE_WINDOW_DAYS,
) -> dict[str, Any]:
    """Compute trailing 30-day rolling baseline across mature Shorts with SHORTS_FEED metrics."""
    cutoff = now - timedelta(days=window_days)
    eligible: list[tuple[dict[str, Any], float]] = []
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
        age_days = (now - pub).total_seconds() / 86400.0
        maturity_w = 1.0 if age_days >= 7.0 else 0.7
        eligible.append((item, maturity_w))

    if not eligible:
        return {
            'window_days': window_days,
            'sample_count': 0,
            'mean_engaged_views': None,
            'mean_average_view_percentage': None,
            'scored_videos': [],
        }

    total_w = sum(w for _, w in eligible)
    mean_engaged = sum(float((it['metrics'].get('engagedViews') or 0)) * w for it, w in eligible) / total_w
    mean_pct = sum(float((it['metrics'].get('averageViewPercentage') or 0.0)) * w for it, w in eligible) / total_w

    scored: list[dict[str, Any]] = []
    for item, maturity_w in eligible:
        m = item['metrics']
        engaged = float(m.get('engagedViews') if m.get('engagedViews') is not None else (m.get('views') or 0))
        avg_pct = float(m.get('averageViewPercentage') or 0.0)
        eng_ratio = min(2.0, max(0.4, engaged / max(1.0, mean_engaged)))
        ret_ratio = min(2.0, max(0.4, avg_pct / max(1.0, mean_pct)))
        composite = round(0.45 * eng_ratio + 0.55 * ret_ratio, 4)
        scored.append({
            'video_id': item['video_id'],
            'topic_pillar': item.get('topic_pillar'),
            'hook_pattern': item.get('hook_pattern'),
            'visual_recipe': item.get('visual_recipe'),
            'engagedViews': int(engaged),
            'averageViewPercentage': round(avg_pct, 2),
            'maturity_weight': maturity_w,
            'score': composite,
        })

    return {
        'window_days': window_days,
        'sample_count': len(eligible),
        'mean_engaged_views': round(mean_engaged, 2),
        'mean_average_view_percentage': round(mean_pct, 2),
        'scored_videos': scored,
    }


def tune_strategy_weights(
    current_weights: dict[str, Any],
    baseline: dict[str, Any],
    *,
    min_samples: int = MIN_SAMPLE_THRESHOLD,
    learning_rate: float = 0.15,
) -> tuple[dict[str, Any], bool, list[str]]:
    """Update clamped strategy weights if sample threshold is met; return (new_weights, shifted, observations)."""
    updated = json.loads(json.dumps(current_weights))
    updated['baseline'] = {
        'window_days': baseline['window_days'],
        'sample_count': baseline['sample_count'],
        'mean_engaged_views': baseline['mean_engaged_views'],
        'mean_average_view_percentage': baseline['mean_average_view_percentage'],
    }
    scored = baseline.get('scored_videos') or []
    if baseline['sample_count'] < min_samples or not scored:
        return updated, False, []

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

            # Damped nudge proportional to deviation from 1.0 baseline, clamped strictly to [0.15, 0.45].
            confidence = min(1.0, len(rows) / 3.0)
            target_w = cur_w * (1.0 + learning_rate * confidence * (mean_score - 1.0))
            new_w = clamp_weight(target_w, WEIGHT_FLOOR, WEIGHT_CEILING)
            updated['weights'][dim][key] = new_w
            dim_diag[key] = {
                'samples': len(rows),
                'mean_score': round(mean_score, 3),
                'mean_engaged_views': round(mean_eng, 1),
                'mean_average_view_percentage': round(mean_ret, 1),
                'weight': new_w,
            }

        updated['diagnostics'][dim] = dim_diag

        # Generate at most one concise data-backed observation per dimension when >=2 samples exist for a leader.
        qualified = [(k, d) for k, d in dim_diag.items() if d.get('samples', 0) >= 2]
        if qualified:
            best_k, best_d = max(qualified, key=lambda kv: kv[1]['mean_score'])
            if best_d['mean_score'] >= 1.10:
                obs = (
                    f"[{dim}:{best_k}] Outperforming 30d Shorts baseline "
                    f"(score={best_d['mean_score']:.2f}, avg_engaged={best_d['mean_engaged_views']:.0f}, "
                    f"avg_retention={best_d['mean_average_view_percentage']:.1f}%, n={best_d['samples']}; "
                    f"weight={best_d['weight']:.2f})."
                )
                if not observation_violates_guardrails(obs):
                    observations.append(obs)
            else:
                lag_k, lag_d = min(qualified, key=lambda kv: kv[1]['mean_score'])
                if lag_d['mean_score'] <= 0.85:
                    obs = (
                        f"[{dim}:{lag_k}] Trailing 30d Shorts baseline "
                        f"(score={lag_d['mean_score']:.2f}, avg_engaged={lag_d['mean_engaged_views']:.0f}, "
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
    new_weights, shifted, observations = tune_strategy_weights(
        weights,
        baseline,
        min_samples=min_samples,
    )
    rules_changed, rule_lines = update_learned_edit_rules(
        observations,
        rules_path=rules_path,
        now=ref_now.astimezone(IST),
        dry_run=dry_run,
    )

    if not dry_run:
        save_analytics_state(updated_state, state_path)
        if shifted or not weights_path.exists():
            save_strategy_weights(new_weights, weights_path)

    return {
        'dry_run': dry_run,
        'status': fetch_status,
        'mature_shorts_count': len(mature_shorts),
        'mature_longform_count': len(mature_longs),
        'fetched_shorts_count': len(fetched_shorts),
        'fetched_longform_count': len(fetched_longs),
        'baseline': new_weights['baseline'],
        'weights_shifted': shifted,
        'weights': new_weights['weights'],
        'rules_updated': rules_changed,
        'observations': rule_lines or observations,
        'locked_guardrails_intact': LOCKED_GUARDRAILS['resolution'] == [1080, 1920],
    }


def main(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(description='Run @marginofmath automated YouTube Analytics feedback loop.')
    parser.add_argument('--dry-run', action='store_true', help='Simulate fetch and scoring without writing files.')
    parser.add_argument('--days', type=int, default=BASELINE_WINDOW_DAYS, help='Trailing baseline window in days (default: 30).')
    parser.add_argument('--min-samples', type=int, default=MIN_SAMPLE_THRESHOLD, help='Minimum mature Shorts before tuning weights.')
    parser.add_argument('--state-path', type=Path, default=DEFAULT_ANALYTICS_STATE_PATH)
    parser.add_argument('--weights-path', type=Path, default=DEFAULT_STRATEGY_WEIGHTS_PATH)
    parser.add_argument('--rules-path', type=Path, default=DEFAULT_LEARNED_RULES_PATH)
    args = parser.parse_args(argv)

    summary = run_analytics_loop(
        dry_run=args.dry_run,
        days=args.days,
        min_samples=args.min_samples,
        state_path=args.state_path,
        weights_path=args.weights_path,
        rules_path=args.rules_path,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
