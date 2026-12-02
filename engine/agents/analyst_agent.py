from datetime import datetime, timezone, timedelta
import json
from pathlib import Path


def run_analyst(history_path: Path, learnings_path: Path, *, persist: bool = True) -> dict:
    history = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else []
    learnings = json.loads(learnings_path.read_text(encoding='utf-8')) if learnings_path.exists() else {}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    mature = 0
    measured = 0
    for item in history:
        published_at = item.get('publish_at')
        if not isinstance(published_at, str):
            continue
        try:
            published = datetime.fromisoformat(published_at.replace('Z', '+00:00'))
        except ValueError:
            continue
        if published.tzinfo is None or published > cutoff:
            continue
        mature += 1
        if type(item.get('stayed_to_watch_pct')) in (int, float) and 0 <= item['stayed_to_watch_pct'] <= 100:
            measured += 1

    learnings['history_status'] = {
        'scheduled_dates_older_than_48h': mature,
        'stayed_to_watch_samples': measured,
    }
    if persist:
        learnings_path.write_text(json.dumps(learnings, indent=2) + '\n', encoding='utf-8')
    return learnings


def next_experiment(learnings: dict, history_path: Path) -> tuple[str, dict] | None:
    trial = learnings.get('retention_trial')
    if not trial:
        return None
    trial_id = trial['id']
    history = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else []
    completed = {
        record.get('retention_slot') for record in history
        if record.get('video_id') and record.get('retention_trial_id') == trial_id
    }
    slot = next((slot for slot in trial['slots']
                 if completed.isdisjoint([slot['id'], *slot.get('previous_ids', [])])), None)
    return (trial_id, slot) if slot else None
