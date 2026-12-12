"""Persisted recent-scripts log for deduplicating topics, hooks, scenarios, and key numbers."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

from engine.agents.script_packaging_rules import classify_opening_structure, classify_title_pattern


DEFAULT_RECENT_SCRIPTS_PATH = Path('memory/recent_scripts.json')
MAX_RECENT_SCRIPTS = 50

_NUMBER_RE = re.compile(
    r'(?:[$£€]\s?\d+(?:,\d{3})*(?:\.\d+)?'
    r'|\b\d+(?:,\d{3})*(?:\.\d+)?\s?(?:%|percent|g|grams?|kg|oz|ml|l|hours?|hrs?|days?|weeks?|months?|years?)\b'
    r'|\b\d+(?:,\d{3})*(?:\.\d+)?\b)',
    re.IGNORECASE,
)


def extract_key_numbers(*texts: str) -> list[str]:
    """Extract ordered, deduplicated numeric/currency tokens from one or more strings."""
    seen: set[str] = set()
    result: list[str] = []
    for text in texts:
        if not isinstance(text, str) or not text:
            continue
        for match in _NUMBER_RE.findall(text):
            token = re.sub(r'\s+', ' ', match).strip()
            key = token.casefold()
            if key and key not in seen:
                seen.add(key)
                result.append(token)
    return result


def normalize_number_core(token: str) -> str:
    """Normalize '$120.00' / '$120' / '120' to '120' for overlap comparisons."""
    cleaned = re.sub(r'[^0-9.]', '', token)
    if not cleaned:
        return ''
    if '.' in cleaned:
        cleaned = cleaned.rstrip('0').rstrip('.')
    return cleaned


def _collect_script_texts(script_data: dict, topic: dict | None = None) -> list[str]:
    parts: list[str] = []
    if topic:
        for key in ('title', 'idea', 'scenario', 'math_insight', 'contrarian_objection'):
            if isinstance(topic.get(key), str):
                parts.append(topic[key])
    for key in ('title', 'description'):
        if isinstance(script_data.get(key), str):
            parts.append(script_data[key])
    for beat in script_data.get('beats') or []:
        if not isinstance(beat, dict):
            continue
        for key in ('spoken_text', 'badge_text'):
            if isinstance(beat.get(key), str):
                parts.append(beat[key])
        for choice in beat.get('choices') or []:
            if isinstance(choice, str):
                parts.append(choice)
        chart = beat.get('chart')
        if isinstance(chart, dict):
            if isinstance(chart.get('title'), str):
                parts.append(chart['title'])
            for eq in chart.get('equations') or []:
                if isinstance(eq, str):
                    parts.append(eq)
            for row in chart.get('rows') or []:
                if isinstance(row, dict):
                    parts.append(str(row.get('label', '')))
                    parts.append(str(row.get('value', '')))
    for scene in script_data.get('scenes') or []:
        if isinstance(scene, dict):
            for key in ('heading', 'evidence', 'spoken_text'):
                if isinstance(scene.get(key), str):
                    parts.append(scene[key])
    return parts


def load_recent_scripts(
    path: Path = DEFAULT_RECENT_SCRIPTS_PATH,
    history_path: Path = Path('memory/history.json'),
) -> list[dict]:
    """Load persisted recent scripts, bootstrapping from history.json if not yet created."""
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, list):
                return data
        except (OSError, json.JSONDecodeError):
            pass

    if history_path.exists():
        try:
            history = json.loads(history_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            history = []
        if isinstance(history, list) and history:
            bootstrapped = []
            for item in history[-MAX_RECENT_SCRIPTS:]:
                if not isinstance(item, dict):
                    continue
                title = str(item.get('title', '')).strip()
                hook_line = str(item.get('opening_hook', '')).strip()
                bootstrapped.append({
                    'created_at': item.get('created_at') or item.get('publish_at') or '',
                    'format': 'short',
                    'topic_id': item.get('topic_id', ''),
                    'topic_idea': '',
                    'scenario': title,
                    'title': title,
                    'title_pattern': classify_title_pattern(title).get('signature', ''),
                    'hook_line': hook_line,
                    'opening_structure': classify_opening_structure(hook_line),
                    'key_numbers': extract_key_numbers(title, hook_line),
                    'opening_scene': item.get('opening_scene', ''),
                    'closing_line': item.get('closing_line', ''),
                })
            return bootstrapped
    return []


def record_recent_script(
    script_data: dict,
    *,
    topic: dict | None = None,
    video_format: str = 'short',
    path: Path = DEFAULT_RECENT_SCRIPTS_PATH,
    history_path: Path = Path('memory/history.json'),
) -> dict:
    """Append a processed script summary to memory/recent_scripts.json atomically."""
    entries = load_recent_scripts(path, history_path)
    beats = script_data.get('beats') or []
    scenes = script_data.get('scenes') or []

    hook_line = ''
    opening_scene = ''
    closing_line = str(script_data.get('closing_line', '')).strip()

    if beats and isinstance(beats[0], dict):
        hook_line = str(beats[0].get('spoken_text', '')).strip()
        opening_scene = str(beats[0].get('scene', '')).strip()
        if not closing_line and isinstance(beats[-1], dict):
            closing_line = str(beats[-1].get('spoken_text', '')).strip()
    elif scenes and isinstance(scenes[0], dict):
        hook_line = str(scenes[0].get('spoken_text', '')).strip()[:160]
        opening_scene = 'landscape'
        if not closing_line and isinstance(scenes[-1], dict):
            closing_line = str(scenes[-1].get('spoken_text', '')).strip()[:160]

    texts = _collect_script_texts(script_data, topic)
    premise = str((topic or {}).get('scenario') or script_data.get('description') or '').strip()
    entry: dict[str, Any] = {
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'format': video_format,
        'topic_id': (topic or {}).get('id', ''),
        'topic_idea': (topic or {}).get('idea', ''),
        'premise': premise,
        'scenario': premise,
        'title': str(script_data.get('title', '')).strip(),
        'title_pattern': classify_title_pattern(str(script_data.get('title', '')).strip()).get('signature', ''),
        'hook_line': hook_line,
        'opening_structure': classify_opening_structure(hook_line),
        'key_numbers': extract_key_numbers(*texts),
        'opening_scene': opening_scene,
        'closing_line': closing_line,
    }
    entries.append(entry)
    entries = entries[-MAX_RECENT_SCRIPTS:]

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(entries, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)
    return entry
