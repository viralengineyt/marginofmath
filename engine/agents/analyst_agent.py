from datetime import datetime, timezone, timedelta
import json
from pathlib import Path


def run_analyst(history_path: Path, learnings_path: Path) -> dict:
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    mature_entries = []
    for item in history:
        published_str = item.get("publish_at") or item.get("created_at")
        if not published_str:
            continue
        try:
            dt = datetime.fromisoformat(published_str.replace("Z", "+00:00"))
            if dt <= cutoff:
                mature_entries.append(item)
        except ValueError:
            continue

    learnings = {
        "mature_videos_evaluated": len(mature_entries),
        "notes": "48-hour retention lag guard active; prioritizing curiosity-gap dollar/salary hooks and storm consequence cuts.",
    }
    learnings_path.write_text(json.dumps(learnings, indent=2) + "\n", encoding="utf-8")
    return learnings
