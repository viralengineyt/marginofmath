from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from engine.agents.script_packaging_rules import strip_channel_suffix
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


def upload_video(video_path: Path, script_data: dict, theme_cfg: dict) -> dict:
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
    return result
