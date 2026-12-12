from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import random
import re
import zlib

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from engine.agents.script_packaging_rules import (
    GENERAL_US_UK_HASHTAGS as _GENERAL_US_UK_HASHTAGS,
    PILLAR_HASHTAGS as _PILLAR_HASHTAGS,
    TAKEAWAY_TEMPLATES as _TAKEAWAY_TEMPLATES,
    clean_packaging_text as _clean_text,
    rotate_list as _rotate_list,
    strip_banned_meta_labels,
    strip_channel_suffix,
)
from engine.agents.strategy_store import (
    DEFAULT_ANALYTICS_STATE_PATH,
    infer_hook_pattern,
    infer_topic_pillar,
    infer_visual_recipe,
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
    'Full {duration_label} breakdown — {title}: {url}',
    'Watch the full {duration_label} explainer ({title}): {url}',
    'Next watch ({duration_label} deep dive) — {title}: {url}',
    'See the complete {duration_label} receipt math — {title}: {url}',
)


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
) -> dict | None:
    """Pair a Short with the most relevant uploaded 3-4 minute long-form explainer."""
    del theme_cfg
    explainers = _load_longform_entries(longform_path)
    if not explainers:
        return None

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

    best_entry: dict | None = None
    best_score = -1.0
    best_reason = 'latest_explainer'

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

        score = idx * 0.01
        reasons: list[str] = []
        if short_topic_id and exp_topic_id and short_topic_id == exp_topic_id:
            score += 100.0
            reasons.append('exact_topic')
        if short_pillar and exp_pillar == short_pillar:
            score += 40.0
            reasons.append('same_pillar')
        if overlap:
            score += overlap * 6.0
            reasons.append('keyword_overlap')
        tier = str(entry.get('duration_tier') or '').strip()
        if tier in ('extended_7_9m', 'pilot_8_9m') or float(entry.get('duration_sec') or 0.0) >= 420.0:
            score += 4.0
            reasons.append('watch_hour_depth')
        reason = '+'.join(reasons) if reasons else 'latest_explainer'

        if score > best_score:
            best_score = score
            best_reason = reason
            best_entry = {
                'video_id': vid,
                'title': exp_title,
                'url': f'https://youtu.be/{vid}',
                'topic_pillar': exp_pillar,
                'duration_tier': tier,
                'duration_label': _format_companion_duration_label(entry),
                'match_score': round(score, 2),
                'match_reason': reason,
            }

    return best_entry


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
        if isinstance(companion_explainer, dict) and companion_explainer.get('video_id'):
            comp_title = _clean_text(str(companion_explainer.get('title', 'Full Explainer')))
            comp_url = str(companion_explainer.get('url') or f"https://youtu.be/{companion_explainer['video_id']}")
            duration_label = str(companion_explainer.get('duration_label') or 'full')
            comp_tpl = _COMPANION_TEMPLATES[(seed // 3) % len(_COMPANION_TEMPLATES)]
            body_parts.append(comp_tpl.format(title=comp_title, url=comp_url, duration_label=duration_label))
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
            body_parts.append(
                f'Margin of Math Money Series (Episode {len(prior_episodes) + 1}): continues from "{prev_title}".'
            )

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
        select_companion_explainer(script_data, theme_cfg, topic=topic, longform_path=longform_path)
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

    creds = Credentials(
        token=None,
        refresh_token=os.environ['YOUTUBE_REFRESH_TOKEN'],
        token_uri='https://oauth2.googleapis.com/token',
        client_id=os.environ['YOUTUBE_CLIENT_ID'],
        client_secret=os.environ['YOUTUBE_CLIENT_SECRET'],
    )
    youtube = build('youtube', 'v3', credentials=creds, cache_discovery=False)
    body = {
        'snippet': {
            'title': title,
            'description': description,
            'tags': tags,
            'categoryId': str(cfg.get('default_category_id', '27')),
            'defaultLanguage': cfg.get('default_language', 'en'),
            'defaultAudioLanguage': cfg.get('default_language', 'en'),
        },
        'status': status,
    }
    media = MediaFileUpload(str(video_path), mimetype='video/mp4', chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part='snippet,status', body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk(num_retries=2)
    if not response.get('id'):
        raise RuntimeError('YouTube upload returned no video ID.')
    result: dict = {'video_id': response['id'], 'title': title}
    if thumbnail_path is not None and thumbnail_path.exists() and fmt == 'long':
        try:
            youtube.thumbnails().set(
                videoId=response['id'],
                media_body=MediaFileUpload(str(thumbnail_path), mimetype='image/png'),
            ).execute()
            result['thumbnail_uploaded'] = True
        except Exception as exc:
            result['thumbnail_uploaded'] = False
            print(f"Custom thumbnail upload skipped for {response['id']}: {exc}", flush=True)
    if companion:
        handoff = {
            'video_id': companion['video_id'],
            'title': companion['title'],
            'url': companion['url'],
            'duration_label': companion.get('duration_label', 'full'),
            'studio_action': 'Set as Related Video in YouTube Studio Shorts editor',
        }
        result['companion_explainer'] = companion
        result['related_video_handoff'] = handoff
        print(
            f"Companion explainer for YouTube Studio Related Video: "
            f"\"{companion['title']}\" ({companion['video_id']}) -> {companion['url']}",
            flush=True,
        )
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
