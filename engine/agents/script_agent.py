import json
import math
from pathlib import Path

from engine.agents.script_packaging_rules import strip_banned_meta_labels
from engine.agents.topic_agent import load_retention_context
from engine.llm_client import generate_json


def write_script(
    theme_cfg: dict, models_cfg: dict, topic: dict, feedback: str | None = None, *,
    previous_script: dict | None = None, experiment: dict | None = None,
) -> dict:
    cfg = theme_cfg['script']
    prompt_md = Path(cfg['prompt_path']).read_text(encoding='utf-8')
    agent_cfg = models_cfg['agents']['script']
    revision = f'\nRevision required: {feedback}' if feedback else ''
    if previous_script:
        revision += '\nRevise this draft and preserve the parts that already work: '
        revision += json.dumps(previous_script, ensure_ascii=False)
    trial = ''
    if experiment:
        trial = '\nApply this assigned retention experiment. Use its hook and badge verbatim. '
        trial += 'Use the specified opening scene, proof card rule and example inputs. ' + json.dumps(experiment, ensure_ascii=False)
    retention = topic.get('retention_guidance') or load_retention_context()
    insights_note = ''
    if retention:
        insights_note = '\nRetention insights (sharpen hook, pacing, and story-matched ending): ' + json.dumps(retention, ensure_ascii=False)
    if not experiment and (topic.get('blocked_hooks') or topic.get('blocked_last_numbers')):
        insights_note += (
            '\nAvoid repeating recent hooks: ' + json.dumps(topic.get('blocked_hooks', []), ensure_ascii=False)
            + ' and previous video numbers: ' + json.dumps(topic.get('blocked_last_numbers', []), ensure_ascii=False)
        )
    prompt = (
        f'{prompt_md}\nTopic: {json.dumps(topic, ensure_ascii=False)}{insights_note}{trial}{revision}\n'
        'Return a JSON object with title (max 85 characters), description (two sentences), '
        'tags (3–5 relevant strings) and beats (5–6 objects). Each beat has:\n'
        '- story_role, spoken_text, badge_text (empty if unused)\n'
        f"- scene: {', '.join(cfg['scenes'])}\n"
        f"- pose: {', '.join(cfg['poses'])}\n"
        f"- camera_motion: {', '.join(cfg['camera_motions'])}\n"
        f"- pause_after_sec: {cfg['spoken_pause_sec']} after spoken beats, "
        f"{cfg['hook_pause_sec']} for hook, {(experiment or {}).get('thinking_pause_sec', cfg['thinking_pause_sec'])} for pause\n"
        '- optional chart: {"side":"left","title":"Total interest","rows":'
        '[{"label":"3 years","value":"$400"},{"label":"5 years","value":"$700"}]}. '
        'Use a title at most 22 characters, labels at most 15, and values at most 12. '
        'Never use generic meta-labels like "THE MATH" or "THE CATCH" or fake verification/progress-ring badges. '
        'Match pose explaining_chart_left or explaining_chart_right to side. '
        'Omit chart on non-revelation beats.'
    )
    try:
        raw = generate_json(
            prompt=prompt,
            model=agent_cfg['primary'],
            thinking_level=agent_cfg.get('thinking_level'),
            timeout_sec=agent_cfg.get('timeout_sec', 75),
            fallback_model=agent_cfg.get('fallback'),
            fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
        )
    except json.JSONDecodeError:
        return {}
    if not isinstance(raw, dict):
        return {}
    for beat in raw.get('beats', []) if isinstance(raw.get('beats'), list) else []:
        if not isinstance(beat, dict):
            continue
        role = beat.get('story_role')
        key = {'hook': 'hook_pause_sec', 'pause': 'thinking_pause_sec'}.get(role, 'spoken_pause_sec')
        low, high = cfg[key]
        suggested = beat.get('pause_after_sec')
        if type(suggested) not in (int, float) or not math.isfinite(suggested):
            suggested = (low + high) / 2
        beat['pause_after_sec'] = min(high, max(low, suggested))
        if role == 'pause' and experiment and 'thinking_pause_sec' in experiment:
            beat['pause_after_sec'] = experiment['thinking_pause_sec']
        if isinstance(beat.get('badge_text'), str):
            beat['badge_text'] = strip_banned_meta_labels(beat['badge_text'])
        if isinstance(beat.get('chart'), dict) and isinstance(beat['chart'].get('title'), str):
            beat['chart']['title'] = strip_banned_meta_labels(beat['chart']['title'])
    return raw
