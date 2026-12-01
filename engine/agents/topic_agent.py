import json
from pathlib import Path
import random
from engine.llm_client import generate_json


def _unwrap_dict(payload: object) -> dict:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    return {}


def pick_topic(theme_cfg: dict, models_cfg: dict, history_path: Path, learnings: dict) -> dict:
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    recent_titles = [h.get("title", "") for h in history[-20:]]
    recent_scenes = [s for h in history[-5:] for s in h.get("scenes_used", [])]
    buckets = theme_cfg.get("buckets", [{"name": "Hidden Daily Money Leaks", "playlist_title": "Hidden Money Leaks"}])
    chosen_bucket = random.choice(buckets)

    agent_cfg = models_cfg["agents"]["topic"]
    prompt = (
        f"Pick one fresh, non-repetitive YouTube Short idea for {theme_cfg['channel_handle']} "
        f"targeting {theme_cfg['target_audience']} in bucket '{chosen_bucket['name']}'. "
        f"Avoid these recent topics: {recent_titles}. "
        f"Vary visual settings away from recently used scenes: {recent_scenes[-8:]}. "
        f"Learnings context: {json.dumps(learnings)}. "
        f"Return a single JSON object (not an array) with keys: title, hook_number, scenario, takeaway, suggested_scenes (list of 3-4 scene names)."
    )
    raw_topic = generate_json(
        prompt=prompt,
        model=agent_cfg["primary"],
        thinking_level=agent_cfg.get("thinking_level"),
        timeout_sec=agent_cfg.get("timeout_sec", 45),
        fallback_model=agent_cfg.get("fallback"),
        fallback_thinking_level=agent_cfg.get("fallback_thinking_level"),
    )
    topic = _unwrap_dict(raw_topic)
    topic.setdefault("title", f"The Hidden Cost in {chosen_bucket['name']}")
    topic["bucket"] = chosen_bucket["name"]
    topic["playlist_title"] = chosen_bucket.get("playlist_title", chosen_bucket["name"])
    return topic