from datetime import datetime, timezone, timedelta
import os
from pathlib import Path
import random
import shutil
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def _youtube_client():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds)


def publish_and_cleanup(video_path: Path, script_data: dict, theme_cfg: dict, work_dir: Path) -> dict:
    pub_cfg = theme_cfg.get("publishing", {})
    jitter_min = int(pub_cfg.get("jitter_min_minutes", 2))
    jitter_max = int(pub_cfg.get("jitter_max_minutes", 180))
    delay_minutes = random.randint(jitter_min, jitter_max)
    publish_dt = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)
    publish_at_iso = publish_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    youtube = _youtube_client()
    body = {
        "snippet": {
            "title": script_data["title"][:95],
            "description": f"{script_data.get('description', '')}\n\n#Shorts #MoneyPsychology #CareerMath",
            "tags": script_data.get("tags", ["shorts", "money", "psychology"]),
            "categoryId": str(pub_cfg.get("default_category_id", "27")),
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at_iso,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(pub_cfg.get("contains_synthetic_media", True)),
        },
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]

    # Non-fatal first comment
    try:
        youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "snippet": {
                            "textOriginal": "Which part of this math surprised you most?"
                        }
                    },
                }
            },
        ).execute()
    except Exception:
        pass

    # Delete local temporary render files after confirmed upload
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)

    return {
        "video_id": video_id,
        "title": script_data["title"],
        "publish_at": publish_at_iso,
        "jitter_minutes": delay_minutes,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
