"""Persisted recent-scripts log for deduplicating topics, hooks, scenarios, and key numbers."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

from engine.agents.script_packaging_rules import classify_opening_structure, classify_title_pattern
from engine.agents.strategy_store import VISUAL_RECIPES, infer_visual_recipe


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


def extract_visual_fingerprint(
    script_data: dict,
    *,
    palette: str | None = None,
    topic: dict | None = None,
) -> dict[str, Any]:
    """Extract primary chart archetype, Finley pose sequence, and palette/act-shift signature."""
    if not isinstance(script_data, dict):
        return {'chart_archetype': 'none', 'finley_pose_sequence': [], 'palette_act_signature': ''}

    beats = script_data.get('beats') or []
    scenes = script_data.get('scenes') or []
    resolved_palette = str(palette or script_data.get('palette') or 'warm_ivory').strip() or 'warm_ivory'

    if beats:
        chart_archetype = ''
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            if beat.get('bag_offers'):
                chart_archetype = 'shelf_props'
                break
            chart = beat.get('chart')
            if isinstance(chart, dict):
                if chart.get('receipt'):
                    chart_archetype = 'receipt_breakdown'
                elif chart.get('curve_a') or chart.get('curve_b'):
                    chart_archetype = 'animated_curve'
                elif chart.get('comparison_cards'):
                    chart_archetype = 'comparison_cards'
                elif chart.get('rows'):
                    chart_archetype = str(script_data.get('visual_recipe') or '')
                    if chart_archetype not in VISUAL_RECIPES:
                        chart_archetype = 'comparison_cards'
                if chart_archetype:
                    break
        if not chart_archetype:
            explicit = str(script_data.get('visual_recipe') or '').strip()
            chart_archetype = explicit if explicit in VISUAL_RECIPES else infer_visual_recipe(script_data, topic)

        pose_seq = [
            str(b.get('pose') or '').strip()
            for b in beats
            if isinstance(b, dict) and str(b.get('pose') or '').strip()
        ]
        act_shifts = [
            f"{b.get('story_role') or 'beat'}:{b.get('scene') or 'explainer'}"
            for b in beats
            if isinstance(b, dict)
        ]
        return {
            'chart_archetype': chart_archetype,
            'finley_pose_sequence': pose_seq,
            'palette_act_signature': f"{resolved_palette}|{'->'.join(act_shifts)}",
        }

    # Long-form episode fingerprint
    chart_archetype = str(script_data.get('thumbnail_archetype') or 'evidence_cards').strip() or 'evidence_cards'
    pose_seq = [
        str(s.get('pose') or 'explaining').strip()
        for s in scenes
        if isinstance(s, dict)
    ]
    act_shifts = list(dict.fromkeys(
        str(s.get('stage') or 'act').strip()
        for s in scenes
        if isinstance(s, dict)
    ))
    return {
        'chart_archetype': chart_archetype,
        'finley_pose_sequence': pose_seq,
        'palette_act_signature': f"{resolved_palette}|{'->'.join(act_shifts)}",
    }


def is_variation_duplicate(
    variation: dict[str, Any],
    recent_scripts: list[dict] | None = None,
    history: list[dict] | None = None,
) -> str:
    """Return a non-empty reason if a queued angle variation duplicates a recent premise, numbers, or opener."""
    if not isinstance(variation, dict):
        return 'Variation must be an object.'
    v_title = re.sub(r'[^a-z0-9]+', ' ', str(variation.get('title') or '').casefold()).strip()
    v_premise = re.sub(
        r'[^a-z0-9]+',
        ' ',
        str(variation.get('scenario') or variation.get('premise') or '').casefold(),
    ).strip()
    v_hook = str(variation.get('hook_line') or variation.get('contrarian_objection') or '').strip()
    v_hook_norm = re.sub(r'[^a-z0-9]+', ' ', v_hook.casefold()).strip()
    v_open_struct = str(variation.get('target_opening_structure') or '').strip() or (
        classify_opening_structure(v_hook) if v_hook else ''
    )
    v_nums = {
        normalize_number_core(n)
        for n in (variation.get('key_numbers') or extract_key_numbers(
            str(variation.get('title') or ''),
            str(variation.get('scenario') or ''),
            str(variation.get('prompt_hint') or ''),
            v_hook,
        ))
        if normalize_number_core(n)
    }

    pools = [p for p in (recent_scripts or [], history or []) if p]
    for pool in pools:
        for entry in pool:
            if not isinstance(entry, dict):
                continue
            p_title = re.sub(r'[^a-z0-9]+', ' ', str(entry.get('title') or '').casefold()).strip()
            if v_title and p_title and v_title == p_title:
                return f'Variation title duplicates recent entry: {variation.get("title")!r}'
            p_premise = re.sub(
                r'[^a-z0-9]+',
                ' ',
                str(entry.get('premise') or entry.get('scenario') or '').casefold(),
            ).strip()
            if v_premise and p_premise and v_premise == p_premise:
                return 'Variation scenario duplicates a recent premise.'
            p_hook = re.sub(
                r'[^a-z0-9]+',
                ' ',
                str(entry.get('hook_line') or entry.get('opening_hook') or '').casefold(),
            ).strip()
            if v_hook_norm and p_hook and v_hook_norm == p_hook:
                return 'Variation hook duplicates a recent opening hook.'

    if recent_scripts:
        latest = next((e for e in reversed(recent_scripts) if isinstance(e, dict)), None)
        if latest:
            prev_open = str(latest.get('opening_structure') or '').strip() or (
                classify_opening_structure(str(latest.get('hook_line') or ''))
                if latest.get('hook_line')
                else ''
            )
            if v_open_struct and v_open_struct != 'empty' and prev_open and v_open_struct == prev_open:
                return f'Variation opening structure {v_open_struct!r} repeats the immediately preceding upload.'
            prev_nums = {normalize_number_core(n) for n in (latest.get('key_numbers') or []) if normalize_number_core(n)}
            if v_nums and prev_nums and len(v_nums & prev_nums) >= 2:
                return f'Variation reuses recent key numbers {sorted(v_nums & prev_nums)}.'
    return ''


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
    palette: str | None = None,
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
        'visual_fingerprint': extract_visual_fingerprint(script_data, palette=palette, topic=topic),
    }
    entries.append(entry)
    entries = entries[-MAX_RECENT_SCRIPTS:]

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(entries, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)
    return entry
