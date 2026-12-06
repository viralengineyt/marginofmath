from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from engine.agents.script_packaging_rules import strip_channel_suffix
from engine.agents.strategy_store import (
    DEFAULT_ANALYTICS_STATE_PATH,
    infer_hook_pattern,
    infer_topic_pillar,
    infer_visual_recipe,
    normalize_video_format,
    record_video_upload,
)
from engine.renderer.design_tokens import probe_media
import random
import re

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


def _clean_text(value: str) -> str:
    return re.sub(r'[<>\x00-\x1f\x7f]', ' ', value).strip()


def _build_reach_metadata(script_data: dict, theme_cfg: dict) -> tuple[str, str, list[str]]:
    cfg = theme_cfg['publishing']
    cleaned_title = strip_channel_suffix(_clean_text(script_data['title']))
    title = (cleaned_title or 'Everyday Money Math')[:100]
    summary = _clean_text(script_data['description'])
    footer = cfg['disclaimer']
    if hashtags := cfg.get('description_hashtags'):
        footer += '\n\n' + ' '.join(hashtags)
    budget = 5000 - len(('\n\n' + footer).encode('utf-8'))
    description = summary.encode('utf-8')[:max(0, budget)].decode('utf-8', errors='ignore')
    description = f'{description}\n\n{footer}'.strip()

    tags = []
    seen = set()
    cost = 0
    for raw in script_data['tags'] + cfg.get('tags', []):
        tag = _clean_text(raw).strip('#').strip()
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


def _tag_upload_state(
    *,
    video_id: str,
    title: str,
    publish_timestamp: str,
    video_path: Path,
    script_data: dict,
    video_format: str | None = None,
    topic: dict | None = None,
    analytics_state_path: Path = DEFAULT_ANALYTICS_STATE_PATH,
) -> dict:
    """Extract feature tags and persist an uploaded video to analytics_state.json."""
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

    return record_video_upload(
        video_id=video_id,
        publish_timestamp=publish_timestamp,
        video_format=fmt,
        topic_pillar=topic_pillar,
        hook_pattern=hook_pattern,
        visual_recipe=visual_recipe,
        duration_sec=duration_sec,
        title=title,
        topic_id=topic_id,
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
) -> dict:
    cfg = theme_cfg['publishing']
    title, description, tags = _build_reach_metadata(script_data, theme_cfg)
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
    result = {'video_id': response['id'], 'title': title}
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
    if analytics_state_path is not None:
        tagged = _tag_upload_state(
            video_id=result['video_id'],
            title=title,
            publish_timestamp=publish_ts,
            video_path=video_path,
            script_data=script_data,
            video_format=video_format,
            topic=topic,
            analytics_state_path=analytics_state_path,
        )
        result['topic_pillar'] = tagged['topic_pillar']
        result['hook_pattern'] = tagged['hook_pattern']
        result['visual_recipe'] = tagged['visual_recipe']
        result['duration_sec'] = tagged['duration_sec']
    return result
