import json
from pathlib import Path
import random

from engine.llm_client import generate_json


def pick_topic(
    theme_cfg: dict, models_cfg: dict, history_path: Path, *,
    exclude_ids: set[str] | None = None, planned_topic_id: str | None = None,
) -> dict:
    cfg = theme_cfg['topic']
    catalog = json.loads(Path(cfg['catalog_path']).read_text(encoding='utf-8'))
    if planned_topic_id is not None:
        planned = next((row for row in catalog if row['id'] == planned_topic_id), None)
        if planned is None:
            raise ValueError(f'Retention trial references unknown topic {planned_topic_id!r}.')
        return planned
    allowed = cfg.get('story_topics')
    if allowed:
        catalog = [row for row in catalog if row['id'] in allowed]
        if not catalog:
            raise ValueError('No configured story topics match the catalog.')
    skipped = exclude_ids or set()
    catalog = [row for row in catalog if row['id'] not in skipped] or catalog
    history = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else []
    recent = history[-35:]
    recent_ids = {record.get('topic_id') for record in recent}
    recent_titles = {str(record.get('title', '')).casefold().split(' | ')[0].strip() for record in recent}
    candidates = [
        row for row in catalog
        if row['id'] not in recent_ids and row['idea'].casefold() not in recent_titles
    ] or catalog
    last_bucket = history[-1].get('bucket') if history else None
    candidates = [row for row in candidates if row['bucket'] != last_bucket] or candidates
    recent_openers = {
        record.get('opening_scene') or (record.get('scenes_used') or [None])[0]
        for record in history[-2:]
    }
    candidates = [row for row in candidates if row['opening_scene'] not in recent_openers] or candidates
    picked = random.choice(candidates)

    agent_cfg = models_cfg['agents']['topic']
    prompt = (
        Path(cfg['prompt_path']).read_text(encoding='utf-8')
        + '\nAssigned topic: ' + json.dumps(picked, ensure_ascii=False)
        + '\nAvoid repeating these recent angles: ' + json.dumps([record.get('title') for record in recent[-12:]])
    )
    try:
        raw = generate_json(
            prompt=prompt,
            model=agent_cfg['primary'],
            thinking_level=agent_cfg.get('thinking_level'),
            timeout_sec=agent_cfg.get('timeout_sec', 45),
            fallback_model=agent_cfg.get('fallback'),
            fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
        )
    except (RuntimeError, json.JSONDecodeError):
        raw = {}
    angle = {
        key: raw[key].strip()
        for key in ('title', 'contrarian_objection', 'scenario', 'math_insight')
        if isinstance(raw, dict) and isinstance(raw.get(key), str) and raw[key].strip()
    }
    if not all(key in angle for key in ('scenario', 'contrarian_objection', 'math_insight')):
        angle = {}
    if angle.get('title', '').casefold().strip() in recent_titles:
        angle = {}
    return {**picked, **angle}
