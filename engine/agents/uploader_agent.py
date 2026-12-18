from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import random
import re
import time
from typing import Any
import zlib

try:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
except ImportError:
    Credentials = None  # type: ignore[assignment]
    build = None  # type: ignore[assignment]
    MediaFileUpload = None  # type: ignore[assignment]

from engine.agents.script_packaging_rules import (
    GENERAL_US_UK_HASHTAGS as _GENERAL_US_UK_HASHTAGS,
    PILLAR_HASHTAGS as _PILLAR_HASHTAGS,
    TAKEAWAY_TEMPLATES as _TAKEAWAY_TEMPLATES,
    clean_packaging_text as _clean_text,
    rotate_list as _rotate_list,
    strip_banned_meta_labels,
    strip_channel_suffix,
    validate_description_clean,
    validate_ypp_compliance,
)
from engine.agents.strategy_store import (
    DEFAULT_ANALYTICS_STATE_PATH,
    infer_hook_pattern,
    infer_topic_pillar,
    infer_visual_recipe,
    load_analytics_state,
    normalize_video_format,
    record_video_upload,
)
from engine.renderer.design_tokens import probe_media

DEFAULT_LONGFORM_PATH = Path('memory/longform.json')
DEFAULT_HISTORY_PATH = Path('memory/history.json')

_STOPWORDS = frozenset({
    'the', 'and', 'for', 'with', 'that', 'this', 'your', 'you', 'why', 'how', 'when',
    'what', 'can', 'more', 'less', 'cost', 'costs', 'money', 'math', 'save', 'pay',
    'paid', 'much', 'just', 'into', 'from', 'than', 'actually', 'really',
})

_PILLAR_DISCOVERY_TAGS: dict[str, list[str]] = {
    'compounding': [
        'compound interest', 'wealth building', 'long term investing', 'time value of money',
        'US personal finance', 'UK personal finance', 'investing math', 'financial literacy',
    ],
    'inflation_drag': [
        'inflation math', 'purchasing power', 'real returns', 'cost of living',
        'UK personal finance', 'US personal finance', 'cash savings', 'salary inflation',
    ],
    'unit_price_math': [
        'unit price math', 'grocery savings', 'supermarket math', 'shrinkflation',
        'UK grocery tips', 'US grocery budget', 'smart shopping', 'bulk buying math',
    ],
    'hidden_fees': [
        'hidden fees', 'checkout fees', 'subscription audit', 'everyday money leaks',
        'US personal finance', 'UK personal finance', 'cost of living', 'smart spending',
    ],
    'savings_vs_investing': [
        'debt vs savings', 'emergency fund', 'APR math', 'smart money habits',
        'US personal finance', 'UK personal finance', 'household budget', 'cash buffer',
    ],
    'behavioral_trap': [
        'behavioral finance', 'money psychology', 'spending habits', 'impulse spending',
        'US personal finance', 'UK personal finance', 'smart spending', 'decision math',
    ],
}

_COMPANION_TEMPLATES: tuple[str, ...] = (
    'Full {dur_prefix}breakdown on our channel: "{title}"',
    'Watch the full {dur_prefix}explainer on our channel: "{title}"',
    'Next watch ({dur_label} deep dive) on our channel: "{title}"',
    'See the complete {dur_prefix}receipt math on our channel: "{title}"',
)
# Used when no long video matches the Short's topic: name it honestly as the latest one, not as "the full breakdown".
_LATEST_LONG_TEMPLATE = 'Latest {dur_prefix}long video on our channel: "{title}"'
_PINNED_COMMENT_HOOKS: tuple[str, ...] = (
    'Curious where this math flips once real edge cases hit? Full {duration_label} breakdown in "{title}": {url}',
    'Want the full 3-act numbers and break-even point behind this trade-off? Watch "{title}" ({duration_label}): {url}',
    'See the exact numbers where the opposite side wins in the {duration_label} deep dive "{title}": {url}',
)


def _is_8_9m_episode(entry: dict) -> bool:
    tier = str(entry.get('duration_tier') or '').strip()
    if tier in ('pilot_8_9m', 'extended_7_9m'):
        return True
    dur = float(entry.get('duration_sec') or entry.get('target_duration_sec') or 0.0)
    return dur >= 420.0


def _retention_lookup(
    analytics_state: dict | None,
    analytics_state_path: Path | None,
) -> dict[str, tuple[float, float]]:
    state = analytics_state
    if state is None and analytics_state_path is not None and analytics_state_path.exists():
        state = load_analytics_state(analytics_state_path)
    out: dict[str, tuple[float, float]] = {}
    for row in (state or {}).get('videos', []) if isinstance(state, dict) else []:
        if not isinstance(row, dict) or not row.get('video_id'):
            continue
        metrics = row.get('metrics') if isinstance(row.get('metrics'), dict) else {}
        pct = float(metrics.get('averageViewPercentage') or 0.0)
        avd = float(metrics.get('averageViewDuration') or 0.0)
        if pct > 0.0 or avd > 0.0:
            out[str(row['video_id']).strip()] = (pct, avd)
    return out


def build_pinned_comment_hook(
    script_data: dict,
    companion: dict,
    *,
    topic: dict | None = None,
) -> str:
    """Build a clean, non-spammy pinned-comment curiosity hook linking a Short to its companion 8-9m deep-dive."""
    if not isinstance(companion, dict) or not companion.get('video_id'):
        return ''
    comp_title = strip_banned_meta_labels(_clean_text(str(companion.get('title') or 'Full Breakdown')))
    comp_url = str(companion.get('url') or f"https://youtu.be/{companion['video_id']}")
    duration_label = str(companion.get('duration_label') or '8–9 min')
    short_title = strip_channel_suffix(_clean_text(str((script_data or {}).get('title') or '')))
    topic_id = str((topic or {}).get('id') or (script_data or {}).get('topic_id') or '')
    seed = zlib.crc32(f"{short_title}|{topic_id}|{companion['video_id']}".encode('utf-8'))
    tpl = _PINNED_COMMENT_HOOKS[seed % len(_PINNED_COMMENT_HOOKS)]
    comment = tpl.format(title=comp_title, url=comp_url, duration_label=duration_label)
    return strip_banned_meta_labels(_clean_text(comment))


def _format_companion_duration_label(entry: dict) -> str:
    tier = str(entry.get('duration_tier') or '').strip()
    if tier == 'pilot_8_9m':
        return '8–9 min'
    if tier == 'extended_7_9m':
        return '7–9 min'
    if tier == 'standard_4_5m':
        return '4–5 min'
    dur = float(entry.get('duration_sec') or entry.get('target_duration_sec') or 0.0)
    if dur >= 465.0:
        return '8–9 min'
    if dur >= 390.0:
        return '7–9 min'
    if dur >= 225.0:
        return '4–5 min'
    if dur > 0.0:
        return '3–4 min'
    return 'full'

def _content_tokens(*texts: str) -> set[str]:
    tokens: set[str] = set()
    for text in texts:
        for word in re.findall(r'[a-z0-9]+', (text or '').casefold()):
            if len(word) >= 3 and word not in _STOPWORDS:
                tokens.add(word)
    return tokens


def _load_longform_entries(longform_path: Path) -> list[dict]:
    if not longform_path or not longform_path.exists():
        return []
    try:
        raw = json.loads(longform_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    return [row for row in raw if isinstance(row, dict) and str(row.get('video_id', '')).strip()]


def select_companion_explainer(
    script_data: dict,
    theme_cfg: dict | None = None,
    *,
    topic: dict | None = None,
    longform_path: Path = DEFAULT_LONGFORM_PATH,
    analytics_state_path: Path | None = DEFAULT_ANALYTICS_STATE_PATH,
    analytics_state: dict | None = None,
) -> dict | None:
    """Pair a Short with the highest-retention 8-9m episode in its pillar (falling back to latest 8-9m)."""
    del theme_cfg
    explainers = _load_longform_entries(longform_path)
    if not explainers:
        return None
    teaser_for = str((script_data or {}).get('teaser_for') or '').strip()
    teased = next((e for e in explainers if str(e.get('video_id') or '').strip() == teaser_for), None) if teaser_for else None
    if teased is not None:
        # An episode-teaser Short always points to the episode it came from.
        return {
            'video_id': teaser_for,
            'title': strip_channel_suffix(_clean_text(str(teased.get('title', '')))),
            'url': f'https://youtu.be/{teaser_for}',
            'topic_pillar': str(teased.get('topic_pillar') or ''),
            'duration_tier': str(teased.get('duration_tier') or ''),
            'duration_label': _format_companion_duration_label(teased),
            'is_8_9m': _is_8_9m_episode(teased),
            'average_view_percentage': 0.0,
            'average_view_duration': 0.0,
            'match_score': 1000.0,
            'match_reason': 'episode_teaser',
        }
    retention_map = _retention_lookup(analytics_state, analytics_state_path)

    short_title = strip_channel_suffix(_clean_text(str(script_data.get('title', ''))))
    short_desc = _clean_text(str(script_data.get('description', '')))
    short_topic_id = str((topic or {}).get('id') or script_data.get('topic_id') or '').strip()
    short_bucket = str((topic or {}).get('bucket') or '').strip()
    beat_text = ' '.join(
        str(b.get('spoken_text', ''))
        for b in (script_data.get('beats') or [])
        if isinstance(b, dict)
    )
    short_pillar = str(
        (topic or {}).get('topic_pillar')
        or script_data.get('topic_pillar')
        or infer_topic_pillar(short_topic_id, short_bucket, short_title, beat_text)
    )
    short_tokens = _content_tokens(
        short_title,
        short_desc,
        ' '.join(str(t) for t in (script_data.get('tags') or [])),
        beat_text,
        str((topic or {}).get('idea', '')),
        str((topic or {}).get('scenario', '')),
    )

    candidates: list[dict] = []
    for idx, entry in enumerate(explainers):
        vid = str(entry.get('video_id', '')).strip()
        exp_title = strip_channel_suffix(_clean_text(str(entry.get('title', ''))))
        if not vid or not exp_title:
            continue
        exp_topic_id = str(entry.get('topic_id', '')).strip()
        exp_pillar = str(
            entry.get('topic_pillar')
            or infer_topic_pillar(exp_topic_id, '', exp_title, str(entry.get('description', '')))
        )
        exp_tokens = _content_tokens(
            exp_title,
            str(entry.get('description', '')),
            ' '.join(str(t) for t in (entry.get('tags') or [])),
        )
        overlap = len(short_tokens & exp_tokens)
        entry_metrics = entry.get('metrics') if isinstance(entry.get('metrics'), dict) else {}
        state_pct, state_avd = retention_map.get(vid, (0.0, 0.0))
        ret_pct = float(entry.get('averageViewPercentage') or entry.get('retention_pct') or entry_metrics.get('averageViewPercentage') or state_pct or 0.0)
        avd_sec = float(entry.get('averageViewDuration') or entry_metrics.get('averageViewDuration') or state_avd or 0.0)
        retention_score = ret_pct * 100.0 + avd_sec
        is_8_9m = _is_8_9m_episode(entry)
        tier = str(entry.get('duration_tier') or '').strip()
        publish_sort = str(entry.get('publish_at') or entry.get('publish_timestamp') or '')
        candidates.append({
            'idx': idx,
            'entry': entry,
            'vid': vid,
            'title': exp_title,
            'pillar': exp_pillar,
            'exact_topic': bool(short_topic_id and exp_topic_id and short_topic_id == exp_topic_id),
            'same_pillar': bool(short_pillar and exp_pillar == short_pillar),
            'overlap': overlap,
            'ret_pct': ret_pct,
            'avd_sec': avd_sec,
            'retention_score': retention_score,
            'is_8_9m': is_8_9m,
            'tier': tier,
            'publish_sort': publish_sort,
        })

    if not candidates:
        return None

    eight_nine = [c for c in candidates if c['is_8_9m']]
    if eight_nine:
        same_pillar_8_9m = [c for c in eight_nine if c['same_pillar']]
        if same_pillar_8_9m:
            chosen = max(
                same_pillar_8_9m,
                key=lambda c: (
                    c['retention_score'] > 0.0,
                    c['retention_score'],
                    c['exact_topic'],
                    c['overlap'],
                    c['idx'],
                ),
            )
            reason = 'highest_retention_8_9m_same_pillar' if chosen['retention_score'] > 0.0 else 'same_pillar_8_9m'
        else:
            chosen = max(eight_nine, key=lambda c: (c['publish_sort'], c['idx']))
            reason = 'latest_8_9m_fallback'
        score = round(100.0 * chosen['same_pillar'] + 50.0 + chosen['retention_score'] * 0.01 + chosen['overlap'] * 6.0, 2)
    else:
        chosen = max(
            candidates,
            key=lambda c: (
                (100.0 if c['exact_topic'] else 0.0)
                + (40.0 if c['same_pillar'] else 0.0)
                + c['overlap'] * 6.0
                + c['retention_score'] * 0.001
                + c['idx'] * 0.01
            ),
        )
        reasons = []
        if chosen['exact_topic']:
            reasons.append('exact_topic')
        if chosen['same_pillar']:
            reasons.append('same_pillar')
        if chosen['overlap']:
            reasons.append('keyword_overlap')
        reason = '+'.join(reasons) if reasons else 'latest_explainer'
        score = round(
            (100.0 if chosen['exact_topic'] else 0.0)
            + (40.0 if chosen['same_pillar'] else 0.0)
            + chosen['overlap'] * 6.0
            + chosen['idx'] * 0.01,
            2,
        )

    return {
        'video_id': chosen['vid'],
        'title': chosen['title'],
        'url': f"https://youtu.be/{chosen['vid']}",
        'topic_pillar': chosen['pillar'],
        'duration_tier': chosen['tier'],
        'duration_label': _format_companion_duration_label(chosen['entry']),
        'is_8_9m': chosen['is_8_9m'],
        'average_view_percentage': round(chosen['ret_pct'], 2),
        'average_view_duration': round(chosen['avd_sec'], 2),
        'match_score': score,
        'match_reason': reason,
    }


_COMMENT_QUESTIONS: tuple[str, ...] = (
    'Did that number surprise you?',
    'Would you have guessed that number?',
    'What would you do with the difference?',
)


def _comment_question(script_data: dict, seed: int) -> str:
    """One open question for a Short's description (never an ask to comment): the hook's two choices, else a rotating one."""
    hook = next(
        (b for b in (script_data.get('beats') or []) if isinstance(b, dict) and b.get('story_role') == 'hook'),
        None,
    )
    choices = hook.get('choices') if isinstance(hook, dict) else None
    if isinstance(choices, list) and len(choices) >= 2:
        a, b = (_clean_text(str(c)).rstrip('?').strip() for c in choices[:2])
        if a and b:
            return f'Which would you pick: {a} or {b}?'
    return _COMMENT_QUESTIONS[seed % len(_COMMENT_QUESTIONS)]


def _build_reach_metadata(
    script_data: dict,
    theme_cfg: dict,
    *,
    video_format: str | None = None,
    topic: dict | None = None,
    companion_explainer: dict | None = None,
    longform_path: Path | None = None,
    history_path: Path | None = None,
) -> tuple[str, str, list[str]]:
    cfg = theme_cfg['publishing']
    fmt = normalize_video_format(video_format, script_data)
    cleaned_title = strip_channel_suffix(_clean_text(script_data['title']))
    title = (cleaned_title or 'Everyday Money Math')[:100]
    summary = strip_banned_meta_labels(_clean_text(script_data.get('description', '')))
    series = script_data.get('series') if isinstance(script_data.get('series'), dict) else None
    if series and series.get('part') in (1, 2):
        suffix = f" (Part {series['part']})"
        title = f'{title[:100 - len(suffix)].rstrip()}{suffix}'

    topic_id = str((topic or {}).get('id') or script_data.get('topic_id') or '').strip()
    bucket = str((topic or {}).get('bucket') or '').strip()
    pillar = str(
        (topic or {}).get('topic_pillar')
        or script_data.get('topic_pillar')
        or infer_topic_pillar(topic_id, bucket, title, summary)
    )

    history_count = 0
    if history_path and history_path.exists():
        try:
            hist = json.loads(history_path.read_text(encoding='utf-8'))
            if isinstance(hist, list):
                history_count = len(hist)
        except (OSError, json.JSONDecodeError):
            history_count = 0
    seed = zlib.crc32(f'{title}|{topic_id}|{pillar}|{history_count}'.encode('utf-8'))

    if fmt == 'short' and companion_explainer is None and longform_path is not None:
        companion_explainer = select_companion_explainer(
            script_data, theme_cfg, topic=topic, longform_path=longform_path,
        )

    body_parts = [summary] if summary else []
    if fmt == 'short':
        takeaway = strip_banned_meta_labels(
            _clean_text(str(script_data.get('margin_rule') or script_data.get('closing_line') or ''))
        )
        if takeaway and not takeaway.endswith('?') and takeaway.casefold() not in summary.casefold():
            if takeaway.casefold().startswith('margin rule'):
                body_parts.append(takeaway)
            else:
                tpl = _TAKEAWAY_TEMPLATES[seed % len(_TAKEAWAY_TEMPLATES)]
                body_parts.append(tpl.format(rule=takeaway))
        if series and series.get('part') == 2 and series.get('part1_title'):
            body_parts.insert(0, f"Part 1: {_clean_text(str(series['part1_title']))}")
        if series and series.get('part') == 1 and series.get('next_part'):
            body_parts.append(f"Part 2 is next: {_clean_text(str(series['next_part']))}")
        elif question := _comment_question(script_data, seed):
            body_parts.append(question)
        if isinstance(companion_explainer, dict) and companion_explainer.get('video_id'):
            match_reason = str(companion_explainer.get('match_reason') or '')
            comp_title = _clean_text(str(companion_explainer.get('title', 'Full Explainer')))
            duration_label = str(companion_explainer.get('duration_label') or '').strip()
            dur_prefix = '' if (not duration_label or duration_label.casefold() == 'full') else f'{duration_label} '
            if match_reason in ('latest_8_9m_fallback', 'latest_explainer'):
                # Every Short still points to a long video (watch hours only count on long-form), but an
                # unrelated one is named as the latest video rather than passed off as this Short's breakdown.
                comp_line = _LATEST_LONG_TEMPLATE.format(title=comp_title, dur_prefix=dur_prefix)
            else:
                comp_tpl = _COMPANION_TEMPLATES[(seed // 3) % len(_COMPANION_TEMPLATES)]
                comp_line = comp_tpl.format(title=comp_title, dur_label=(duration_label or 'full'), dur_prefix=dur_prefix)
            comp_line = re.sub(r'\bfull\s+full\b', 'Full', comp_line, flags=re.IGNORECASE)
            body_parts.append(comp_line)
    elif fmt == 'long':
        chapters = script_data.get('chapters')
        if isinstance(chapters, list) and chapters:
            chap_lines = [
                f"{c.get('timestamp', '0:00')} {_clean_text(str(c.get('label', '')))}"
                for c in chapters
                if isinstance(c, dict) and c.get('timestamp') and c.get('label')
            ]
            if chap_lines:
                body_parts.append('Chapters:\n' + '\n'.join(chap_lines))
        prior_episodes = _load_longform_entries(longform_path) if longform_path else []
        prev_ep = next(
            (e for e in reversed(prior_episodes) if strip_channel_suffix(_clean_text(str(e.get('title', '')))).casefold() != title.casefold()),
            None,
        )
        if isinstance(prev_ep, dict) and prev_ep.get('title'):
            prev_title = strip_channel_suffix(_clean_text(str(prev_ep['title'])))
            series_line = f'Margin of Math Money Series (Episode {len(prior_episodes) + 1}): continues from "{prev_title}".'
            prev_id = str(prev_ep.get('video_id') or '').strip()
            if prev_id:
                # Links are clickable in long-form descriptions, so chain viewers into the previous episode.
                series_line += f'\nWatch the previous episode: https://youtu.be/{prev_id}'
            body_parts.append(series_line)

    # Build 2-3 clean, varied US/UK hashtags (never a hashtag wall).
    pillar_tags = _rotate_list(list(_PILLAR_HASHTAGS.get(pillar, _PILLAR_HASHTAGS['behavioral_trap'])), seed)
    general_tags = _rotate_list(list(_GENERAL_US_UK_HASHTAGS), seed // 5)
    hashtag_candidates: list[str] = []
    if fmt == 'short':
        hashtag_candidates.append('#Shorts')
    hashtag_candidates.extend(pillar_tags[:1])
    hashtag_candidates.extend(general_tags[:1])
    hashtag_candidates.append('#MarginOfMath')

    hashtags: list[str] = []
    seen_hash: set[str] = set()
    for tag in hashtag_candidates:
        if fmt != 'short' and tag.casefold() == '#shorts':
            continue
        key = tag.casefold()
        if key not in seen_hash:
            seen_hash.add(key)
            hashtags.append(tag)
        if len(hashtags) >= 3:
            break

    footer = cfg['disclaimer']
    if hashtags:
        footer += '\n\n' + ' '.join(hashtags)
    body_text = '\n\n'.join(part for part in body_parts if part)
    budget = 5000 - len(('\n\n' + footer).encode('utf-8'))
    description = body_text.encode('utf-8')[:max(0, budget)].decode('utf-8', errors='ignore')
    description = f'{description}\n\n{footer}'.strip()

    raw_tags = list(script_data.get('tags') or [])
    pillar_discovery = _rotate_list(list(_PILLAR_DISCOVERY_TAGS.get(pillar, [])), seed // 7)
    raw_tags.extend(pillar_discovery)
    raw_tags.extend(_rotate_list(list(cfg.get('tags', [])), seed))

    tags = []
    seen = set()
    cost = 0
    for raw in raw_tags:
        tag = strip_banned_meta_labels(_clean_text(str(raw)).strip('#').strip())
        key = tag.casefold()
        tagged_cost = len(tag.encode('utf-8')) + int(bool(tags)) + (2 if ' ' in tag else 0)
        if tag and key not in seen and cost + tagged_cost <= 500:
            seen.add(key)
            tags.append(tag)
            cost += tagged_cost
    return title, description, tags


def _measure_duration_sec(video_path: Path, script_data: dict) -> float:
    """Measure rendered video duration via ffprobe, with a safe script-based fallback."""
    try:
        info = probe_media(video_path)
        dur = float(info.get('format', {}).get('duration', 0.0))
        if dur > 0:
            return round(dur, 2)
    except Exception:
        pass
    beats = script_data.get('beats') or []
    if beats:
        return round(sum(float(b.get('pause_after_sec', 0.3)) + len(str(b.get('spoken_text', '')).split()) * 0.38 for b in beats if isinstance(b, dict)), 2)
    return 0.0


def extract_upload_tags(
    *,
    video_id: str,
    title: str,
    publish_timestamp: str,
    video_path: Path,
    script_data: dict,
    video_format: str | None = None,
    topic: dict | None = None,
    companion_video_id: str = '',
) -> dict:
    """Compute feature tags for analytics_state.json without writing to disk."""
    fmt = normalize_video_format(video_format, script_data)
    beats = script_data.get('beats') or []
    hook_beat = beats[0] if beats and isinstance(beats[0], dict) else {}
    hook_text = str(hook_beat.get('spoken_text', '')).strip()
    choices = hook_beat.get('choices') if isinstance(hook_beat.get('choices'), list) else None
    topic_id = str((topic or {}).get('id') or script_data.get('topic_id') or '').strip()
    bucket = str((topic or {}).get('bucket') or '').strip()

    topic_pillar = str(
        (topic or {}).get('topic_pillar')
        or script_data.get('topic_pillar')
        or infer_topic_pillar(topic_id, bucket, title, hook_text)
    )
    hook_pattern = str(
        script_data.get('hook_pattern')
        or (topic or {}).get('target_hook_pattern')
        or infer_hook_pattern(hook_text, choices=choices, title=title)
    )
    visual_recipe = infer_visual_recipe(script_data, topic)
    duration_sec = _measure_duration_sec(video_path, script_data)

    return {
        'video_id': video_id,
        'publish_timestamp': publish_timestamp,
        'video_format': fmt,
        'topic_pillar': topic_pillar,
        'hook_pattern': hook_pattern,
        'visual_recipe': visual_recipe,
        'duration_sec': duration_sec,
        'title': title,
        'topic_id': topic_id,
        'companion_video_id': companion_video_id,
        'duration_tier': str(script_data.get('duration_tier') or ''),
        'pilot_id': str(script_data.get('pilot_id') or ''),
        'thumbnail_archetype': str(script_data.get('thumbnail_archetype') or ''),
        'thumbnail_variant': str(script_data.get('thumbnail_variant') or ''),
    }


def _tag_upload_state(
    *,
    video_id: str,
    title: str,
    publish_timestamp: str,
    video_path: Path,
    script_data: dict,
    video_format: str | None = None,
    topic: dict | None = None,
    companion_video_id: str = '',
    analytics_state_path: Path = DEFAULT_ANALYTICS_STATE_PATH,
) -> dict:
    """Extract feature tags and persist an uploaded video to analytics_state.json."""
    tags = extract_upload_tags(
        video_id=video_id,
        title=title,
        publish_timestamp=publish_timestamp,
        video_path=video_path,
        script_data=script_data,
        video_format=video_format,
        topic=topic,
        companion_video_id=companion_video_id,
    )
    return record_video_upload(
        **tags,
        state_path=analytics_state_path,
    )


def validate_youtube_educational_metadata(body: dict) -> str:
    """Verify YouTube snippet metadata meets Education (categoryId='27') & non-spam YPP hygiene."""
    snippet = body.get('snippet') if isinstance(body, dict) else None
    if not isinstance(snippet, dict):
        return 'Missing YouTube snippet metadata.'
    if str(snippet.get('categoryId') or '') != '27':
        return f"YouTube categoryId must be '27' (Education), got {snippet.get('categoryId')!r}."
    title = str(snippet.get('title') or '').strip()
    desc = str(snippet.get('description') or '').strip()
    if not title or not desc:
        return 'YouTube upload requires non-empty title and description.'
    if ypp_err := validate_ypp_compliance(f'{title} {desc}'):
        return ypp_err
    if desc_err := validate_description_clean(desc):
        return desc_err
    if 'educational' not in desc.casefold():
        return 'YouTube description must include clear educational non-advisory framing.'
    return ''


MASTER_PLAYLIST_TITLE = 'The Margin Audit — Complete Money Math Library'


def _ensure_master_playlist_and_insert(
    youtube: Any,
    video_id: str,
    *,
    playlist_title: str = MASTER_PLAYLIST_TITLE,
    playlist_description: str = 'Every episode and Short in The Margin Audit behavioral money math library.',
    insert: bool = True,
) -> tuple[str, str, bool]:
    """Find or create the unified master playlist and insert video_id into it."""
    if not hasattr(youtube, 'playlists') or not hasattr(youtube, 'playlistItems'):
        return '', '', False
    playlist_id = ''
    try:
        listed = youtube.playlists().list(part='snippet,status', mine=True, maxResults=50).execute()
        for item in (listed or {}).get('items') or []:
            if not isinstance(item, dict):
                continue
            snip = item.get('snippet') or {}
            if str(snip.get('title') or '').strip().casefold() == playlist_title.casefold():
                playlist_id = str(item.get('id') or '').strip()
                break
        if not playlist_id:
            created = youtube.playlists().insert(
                part='snippet,status',
                body={
                    'snippet': {
                        'title': playlist_title,
                        'description': playlist_description,
                    },
                    'status': {'privacyStatus': 'public'},
                },
            ).execute()
            playlist_id = str((created or {}).get('id') or '').strip()
        if not playlist_id:
            return '', '', False
        if not insert:
            return playlist_id, f'https://www.youtube.com/playlist?list={playlist_id}', False
        youtube.playlistItems().insert(
            part='snippet',
            body={
                'snippet': {
                    'playlistId': playlist_id,
                    'resourceId': {'kind': 'youtube#video', 'videoId': video_id},
                }
            },
        ).execute()
        return playlist_id, f'https://www.youtube.com/playlist?list={playlist_id}', True
    except Exception as exc:
        print(f'[Upload] Master playlist insertion skipped for {video_id}: {exc}', flush=True)
        return playlist_id, (f'https://www.youtube.com/playlist?list={playlist_id}' if playlist_id else ''), False


DEEP_DIVE_PLAYLIST_TITLE = 'Money Math Deep Dives (Full Episodes)'
DEEP_DIVE_PLAYLIST_DESCRIPTION = (
    'Every long Margin of Math episode in order: behavioral money math and everyday finance strategies. '
    'Educational only, not financial advice.'
)


def _backfill_playlist(youtube: Any, playlist_id: str, video_ids: list[str]) -> list[str]:
    """Add any of video_ids missing from the playlist (oldest first). Returns the ids added. Never raises."""
    if not playlist_id or not video_ids or not hasattr(youtube, 'playlistItems'):
        return []
    try:
        listed = youtube.playlistItems().list(part='contentDetails', playlistId=playlist_id, maxResults=50).execute()
        present = {
            str(((it or {}).get('contentDetails') or {}).get('videoId') or '')
            for it in (listed or {}).get('items') or []
        }
    except Exception as exc:
        print(f'[Upload] Deep-dive playlist listing skipped: {exc}', flush=True)
        return []
    added: list[str] = []
    for vid in video_ids:
        if not vid or vid in present or vid in added:
            continue
        try:
            youtube.playlistItems().insert(
                part='snippet',
                body={'snippet': {'playlistId': playlist_id, 'resourceId': {'kind': 'youtube#video', 'videoId': vid}}},
            ).execute()
            added.append(vid)
        except Exception as exc:
            print(f'[Upload] Deep-dive playlist backfill skipped for {vid}: {exc}', flush=True)
    return added


def _link_previous_episode(youtube: Any, prev_id: str, new_id: str, new_title: str) -> bool:
    """Append a clickable "Next episode" link to the previous long video's description. Never raises."""
    if not prev_id or not new_id or prev_id == new_id or not hasattr(youtube, 'videos'):
        return False
    try:
        listed = youtube.videos().list(part='snippet', id=prev_id).execute()
        items = (listed or {}).get('items') or []
        if not items:
            return False
        snip = dict((items[0] or {}).get('snippet') or {})
        desc = str(snip.get('description') or '')
        if new_id in desc:
            return True
        line = f'Next episode: "{_clean_text(new_title)}" https://youtu.be/{new_id}'
        new_desc = f'{desc.rstrip()}\n\n{line}' if desc.strip() else line
        if len(new_desc) > 4900:
            return False
        body_snip = {k: snip[k] for k in ('title', 'categoryId', 'tags', 'defaultLanguage', 'defaultAudioLanguage') if snip.get(k)}
        body_snip['description'] = new_desc
        youtube.videos().update(part='snippet', body={'id': prev_id, 'snippet': body_snip}).execute()
        return True
    except Exception as exc:
        print(f'[Upload] Next-episode link on {prev_id} skipped: {exc}', flush=True)
        return False


def _post_top_level_comment(
    youtube: Any,
    video_id: str,
    comment_text: str,
    *,
    index_wait_sec: float = 12.0,
    retry_backoff_sec: float = 5.0,
    max_retries: int = 2,
    sleep_fn: Any = None,
) -> tuple[str, bool]:
    """Wait 12s for YouTube video indexing, insert top-level comment with 2x 5s retries, and verify via list()."""
    if not hasattr(youtube, 'commentThreads') or not str(comment_text or '').strip():
        return '', False
    sleeper = sleep_fn or time.sleep
    if index_wait_sec > 0:
        sleeper(index_wait_sec)
    body = {
        'snippet': {
            'videoId': video_id,
            'topLevelComment': {'snippet': {'textOriginal': str(comment_text).strip()}},
        }
    }
    last_exc: Exception | None = None
    comment_id = ''
    for attempt in range(max_retries + 1):
        try:
            resp = youtube.commentThreads().insert(part='snippet', body=body).execute()
            if isinstance(resp, dict):
                comment_id = str(resp.get('id') or '').strip()
            if hasattr(youtube.commentThreads(), 'list'):
                try:
                    listed = youtube.commentThreads().list(
                        part='snippet',
                        videoId=video_id,
                        maxResults=5,
                    ).execute()
                    if isinstance(listed, dict) and not comment_id:
                        items = listed.get('items') or []
                        if items and isinstance(items[0], dict):
                            comment_id = str(items[0].get('id') or '').strip()
                except Exception as list_exc:
                    print(f'[Upload] Comment verification list() warning for {video_id}: {list_exc}', flush=True)
            return comment_id, True
        except Exception as exc:
            last_exc = exc
            if 'insufficient permissions' in str(exc).lower() or 'insufficientPermissions' in str(exc):
                # The refresh token lacks the youtube.force-ssl scope; retrying only burns quota.
                break
            if attempt < max_retries:
                print(
                    f'[Upload] commentThreads.insert attempt {attempt + 1}/{max_retries + 1} failed for {video_id} '
                    f'({exc}); retrying in {retry_backoff_sec:.0f}s...',
                    flush=True,
                )
                sleeper(retry_backoff_sec)
    print(f'[Upload] Top-level comment skipped for {video_id}: {last_exc}', flush=True)
    return '', False


def upload_video(
    video_path: Path,
    script_data: dict,
    theme_cfg: dict,
    *,
    video_format: str | None = None,
    topic: dict | None = None,
    analytics_state_path: Path | None = DEFAULT_ANALYTICS_STATE_PATH,
    longform_path: Path = DEFAULT_LONGFORM_PATH,
    history_path: Path = DEFAULT_HISTORY_PATH,
    thumbnail_path: Path | None = None,
) -> dict:
    cfg = theme_cfg['publishing']
    fmt = normalize_video_format(video_format, script_data)
    companion = (
        select_companion_explainer(
            script_data,
            theme_cfg,
            topic=topic,
            longform_path=longform_path,
            analytics_state_path=analytics_state_path,
        )
        if fmt == 'short'
        else None
    )
    title, description, tags = _build_reach_metadata(
        script_data,
        theme_cfg,
        video_format=fmt,
        topic=topic,
        companion_explainer=companion,
        longform_path=longform_path,
        history_path=history_path,
    )
    status = {
        'privacyStatus': cfg.get('upload_visibility', 'private'),
        'containsSyntheticMedia': cfg.get('contains_synthetic_media', True),
        'selfDeclaredMadeForKids': False,
    }
    if cfg.get('schedule_publication'):
        status['privacyStatus'] = 'private'  # Required by YouTube when setting publishAt.
        delay = random.randint(cfg['jitter_min_minutes'], cfg['jitter_max_minutes'])
        status['publishAt'] = (datetime.now(timezone.utc) + timedelta(minutes=delay)).isoformat(timespec='seconds')

    if Credentials is None or build is None or MediaFileUpload is None:
        raise RuntimeError('Missing google-api-python-client / google-auth-oauthlib for YouTube upload.')
    creds = Credentials(
        token=None,
        refresh_token=os.environ['YOUTUBE_REFRESH_TOKEN'],
        token_uri='https://oauth2.googleapis.com/token',
        client_id=os.environ['YOUTUBE_CLIENT_ID'],
        client_secret=os.environ['YOUTUBE_CLIENT_SECRET'],
    )
    youtube = build('youtube', 'v3', credentials=creds, cache_discovery=False)
    title = re.sub(r'[<>]', '', str(title or '')).strip()[:98]
    body = {
        'snippet': {
            'title': title,
            'description': description,
            'tags': tags,
            'categoryId': '27' if str(cfg.get('default_category_id', '27')) != '27' else str(cfg.get('default_category_id', '27')),
            'defaultLanguage': cfg.get('default_language', 'en'),
            'defaultAudioLanguage': cfg.get('default_language', 'en'),
        },
        'status': status,
    }
    if meta_err := validate_youtube_educational_metadata(body):
        raise ValueError(meta_err)
    media = MediaFileUpload(str(video_path), mimetype='video/mp4', chunksize=4 * 1024 * 1024, resumable=True)
    print(f'[Upload] Submitting YouTube video: {title!r}', flush=True)
    request = youtube.videos().insert(part='snippet,status', body=body, media_body=media)
    response = None
    try:
        while response is None:
            _, response = request.next_chunk(num_retries=2)
    except Exception as exc:
        if 'quotaExceeded' in str(exc):
            print('ERROR: YouTube API quotaExceeded — upload aborted cleanly; retry after quota reset.', flush=True)
        raise
    if not response.get('id'):
        raise RuntimeError('YouTube upload returned no video ID.')
    result: dict = {'video_id': response['id'], 'title': title}
    playlist_id, playlist_url, playlist_added = _ensure_master_playlist_and_insert(youtube, response['id'])
    if playlist_id:
        result['playlist_id'] = playlist_id
        result['playlist_url'] = playlist_url
    result['playlist_added'] = playlist_added
    if fmt == 'long':
        # Long-form is the only watch time that counts toward YPP: keep every episode in one long-only
        # playlist (so autoplay chains episode to episode) and link the previous episode forward.
        prior_long = [e for e in _load_longform_entries(longform_path) if str(e.get('video_id') or '').strip()]
        deep_id, deep_url, _ = _ensure_master_playlist_and_insert(
            youtube,
            response['id'],
            playlist_title=DEEP_DIVE_PLAYLIST_TITLE,
            playlist_description=DEEP_DIVE_PLAYLIST_DESCRIPTION,
            insert=False,
        )
        deep_added: list[str] = []
        if deep_id:
            result['deep_dive_playlist_id'] = deep_id
            result['deep_dive_playlist_url'] = deep_url
            # Oldest first, newest last, so the playlist plays the series in order.
            deep_added = _backfill_playlist(
                youtube, deep_id, [str(e['video_id']).strip() for e in prior_long] + [response['id']],
            )
        result['deep_dive_playlist_added'] = response['id'] in deep_added
        if prior_long:
            prev_id = str(prior_long[-1]['video_id']).strip()
            result['previous_episode_linked'] = _link_previous_episode(youtube, prev_id, response['id'], title)
    if thumbnail_path is not None and thumbnail_path.exists() and fmt == 'long':
        try:
            from engine.renderer.thumbnail import ensure_thumbnail_under_limit
            upload_thumb = ensure_thumbnail_under_limit(thumbnail_path)
            mime = 'image/jpeg' if upload_thumb.suffix.lower() in ('.jpg', '.jpeg') else 'image/png'
            youtube.thumbnails().set(
                videoId=response['id'],
                media_body=MediaFileUpload(str(upload_thumb), mimetype=mime),
            ).execute()
            result['thumbnail_uploaded'] = True
        except Exception as exc:
            result['thumbnail_uploaded'] = False
            print(f"Custom thumbnail upload skipped for {response['id']}: {exc}", flush=True)
    if companion:
        pinned_comment = build_pinned_comment_hook(script_data, companion, topic=topic)
        studio_edit_url = f"https://studio.youtube.com/video/{response['id']}/edit"
        handoff = {
            'video_id': companion['video_id'],
            'related_video': companion['video_id'],
            'title': companion['title'],
            'url': companion['url'],
            'duration_label': companion.get('duration_label', 'full'),
            'pinned_comment': pinned_comment,
            'studio_edit_url': studio_edit_url,
            'studio_action': 'Set as Related Video in YouTube Studio Shorts editor',
        }
        result['related_video'] = companion['video_id']
        result['pinned_comment'] = pinned_comment
        result['companion_explainer'] = companion
        result['related_video_handoff'] = handoff
        print(
            f"Companion explainer for YouTube Studio Related Video: "
            f"\"{companion['title']}\" ({companion['video_id']}) | Studio edit: {studio_edit_url}",
            flush=True,
        )
        summary_path = os.environ.get('GITHUB_STEP_SUMMARY', '').strip()
        if summary_path:
            try:
                with Path(summary_path).open('a', encoding='utf-8') as sf:
                    sf.write(
                        "\n### YouTube Shorts Related Video Handoff\n"
                        f"- **Short Edit Link:** {studio_edit_url}\n"
                        f"- **Target Long-Form Video:** {companion['title']} (`{companion['video_id']}`)\n"
                    )
            except OSError as exc:
                print(f"GitHub step summary write skipped: {exc}", flush=True)

    challenge_text = str((script_data or {}).get('pinned_math_challenge') or '').strip()
    if not challenge_text:
        from engine.agents.script_agent import generate_pinned_math_challenge
        challenge_text = generate_pinned_math_challenge(script_data, topic=topic)
    result['pinned_math_challenge'] = challenge_text

    if fmt != 'long':
        from engine.agents import series as short_series
        series_settled = short_series.close_loops(youtube, history_path, script_data, response['id'])
        if series_settled:
            result['series_settled'] = series_settled

    top_comment_text = str(result.get('pinned_comment') or '').strip() or challenge_text
    if playlist_url and playlist_url not in top_comment_text:
        top_comment_text = f'{top_comment_text}\nFull series playlist: {playlist_url}'
    comment_id, comment_posted = _post_top_level_comment(youtube, response['id'], top_comment_text)
    result['comment_id'] = comment_id
    result['comment_posted'] = comment_posted
    if companion and result.get('pinned_comment'):
        result['pinned_comment_posted'] = comment_posted
    else:
        result['pinned_math_challenge_posted'] = comment_posted
    if status['privacyStatus'] == 'public':
        if response.get('status', {}).get('privacyStatus') != 'public':
            raise RuntimeError(f"YouTube accepted {response['id']} but did not confirm public visibility.")
        result['publish_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    if status.get('publishAt'):
        scheduled = response.get('status', {}).get('publishAt')
        if scheduled:
            result['publish_at'] = scheduled
        else:
            print(f"Video {response['id']} uploaded without a confirmed publishAt.")
    publish_ts = result.get('publish_at') or datetime.now(timezone.utc).isoformat(timespec='seconds')
    result['publish_at'] = publish_ts
    comp_id = (companion or {}).get('video_id', '')
    if analytics_state_path is not None:
        tagged = _tag_upload_state(
            video_id=result['video_id'],
            title=title,
            publish_timestamp=publish_ts,
            video_path=video_path,
            script_data=script_data,
            video_format=fmt,
            topic=topic,
            companion_video_id=comp_id,
            analytics_state_path=analytics_state_path,
        )
    else:
        tagged = extract_upload_tags(
            video_id=result['video_id'],
            title=title,
            publish_timestamp=publish_ts,
            video_path=video_path,
            script_data=script_data,
            video_format=fmt,
            topic=topic,
            companion_video_id=comp_id,
        )
    result['topic_pillar'] = tagged['topic_pillar']
    result['hook_pattern'] = tagged['hook_pattern']
    result['visual_recipe'] = tagged['visual_recipe']
    result['duration_sec'] = tagged['duration_sec']
    result['analytics_tags'] = tagged
    if tagged.get('thumbnail_archetype'):
        result['thumbnail_archetype'] = tagged['thumbnail_archetype']
        result['thumbnail_variant'] = tagged.get('thumbnail_variant', '')
    return result
