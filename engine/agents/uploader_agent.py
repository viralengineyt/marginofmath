import os
from pathlib import Path
import random
import shutil
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

BRAND_AND_TRENDING_TAGS = [
    'MarginofMath', 'Margin of Math', 'Finley', 'Shorts', 'PersonalFinance',
    'MoneyMath', 'FinancialLiteracy', 'MoneyHabits', 'WealthMindset', 'FinanceTips',
    'SavingMoney', 'InvestingForBeginners', 'SmartMoney', 'MoneyPsychology',
]


def _build_reach_metadata(script_data: dict, theme_cfg: dict) -> tuple[str, str, list[str]]:
    base_title = str(script_data.get('title') or 'Everyday Money Math').strip()
    if 'margin of math' not in base_title.lower():
        suffix = ' | Margin of Math'
        title = (base_title[: 98 - len(suffix)] + suffix).strip()
    else:
        title = base_title[:98]

    summary = str(script_data.get('description') or '').strip()
    disclaimer = (
        'Disclaimer: Educational and informational content by Margin of Math (@marginofmath) only. '
        'Not financial, investment, tax, or legal advice.'
    )
    hashtags = (
        '#MarginofMath #Finley #MarginOfMath #Shorts #PersonalFinance '
        '#MoneyMath #FinancialLiteracy #MoneyPsychology #FinanceTips #SmartMoney'
    )
    description = f'{summary}\n\n{disclaimer}\n\n{hashtags}'.strip()

    raw_tags = script_data.get('tags') if isinstance(script_data.get('tags'), list) else []
    merged = []
    seen = set()
    for tag in BRAND_AND_TRENDING_TAGS + [str(t).strip() for t in raw_tags]:
        clean = tag.replace('#', '').replace('<', '').replace('>', '').strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            merged.append(clean)
    final_tags = []
    char_sum = 0
    for t in merged:
        cost = len(t) + (1 if final_tags else 0)
        if char_sum + cost <= 460:
            final_tags.append(t)
            char_sum += cost
    return title, description, final_tags


def publish_and_cleanup(video_path: Path, script_data: dict, theme_cfg: dict, work_dir: Path) -> dict:
    creds = Credentials(
        token=None,
        refresh_token=os.environ['YOUTUBE_REFRESH_TOKEN'],
        token_uri='https://oauth2.googleapis.com/token',
        client_id=os.environ['YOUTUBE_CLIENT_ID'],
        client_secret=os.environ['YOUTUBE_CLIENT_SECRET'],
        scopes=['https://www.googleapis.com/auth/youtube.upload'],
    )
    youtube = build('youtube', 'v3', credentials=creds, cache_discovery=False)
    title, description, tags = _build_reach_metadata(script_data, theme_cfg)
    category_id = str(theme_cfg.get('publishing', {}).get('default_category_id', '27'))
    contains_synth = bool(theme_cfg.get('publishing', {}).get('contains_synthetic_media', True))

    body = {
        'snippet': {
            'title': title,
            'description': description,
            'tags': tags,
            'categoryId': category_id,
        },
        'status': {
            'privacyStatus': 'private',
            'containsSyntheticMedia': contains_synth,
            'selfDeclaredMadeForKids': False,
        },
    }
    media = MediaFileUpload(str(video_path), mimetype='video/mp4', resumable=True)
    request = youtube.videos().insert(part='snippet,status', body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response.get('id', '')
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)

    jitter_min = int(theme_cfg.get('publishing', {}).get('jitter_min_minutes', 2))
    jitter_max = int(theme_cfg.get('publishing', {}).get('jitter_max_minutes', 180))
    return {
        'video_id': video_id,
        'title': title,
        'publish_jitter_minutes': random.randint(jitter_min, jitter_max),
    }
