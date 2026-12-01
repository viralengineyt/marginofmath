import json
from pathlib import Path
import re

from engine.llm_client import generate_json


def validate_script(cfg: dict, script_data: dict) -> str:
    beats = script_data.get('beats')
    if not isinstance(beats, list) or len(beats) not in (5, 6) or not all(isinstance(b, dict) for b in beats):
        return 'Expected five or six beat objects.'
    roles = ['hook', 'escalation', 'pause'] + ['revelation'] * (len(beats) - 4) + ['payoff']
    if [beat.get('story_role') for beat in beats] != roles:
        return f'Use this exact beat order: {roles}.'

    for field, limit in (('title', 85), ('description', 500)):
        value = script_data.get(field)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            return f'Provide a nonempty {field} of at most {limit} characters.'
    tags = script_data.get('tags')
    if not isinstance(tags, list) or not 3 <= len(tags) <= 5 or not all(isinstance(tag, str) and tag.strip() for tag in tags):
        return 'Provide three to five nonempty, relevant tags.'

    for beat in beats:
        role = beat['story_role']
        for key, options in (('scene', cfg['scenes']), ('pose', cfg['poses']), ('camera_motion', cfg['camera_motions'])):
            if beat.get(key) not in options:
                return f'Invalid {key} on {role}.'
        text, badge = beat.get('spoken_text'), beat.get('badge_text')
        if not isinstance(text, str) or not isinstance(badge, str) or len(badge) > 34:
            return f'Provide spoken_text and badge_text strings on {role}; badge limit is 34 characters.'
        pause = beat.get('pause_after_sec')
        low, high = cfg[{'hook': 'hook_pause_sec', 'pause': 'thinking_pause_sec'}.get(role, 'spoken_pause_sec')]
        if type(pause) not in (int, float) or not low <= pause <= high:
            return f'Use a {low}–{high} second pause_after_sec on {role}.'
        if role == 'pause':
            if text.strip() or badge.strip() or beat['scene'] != 'thinking_pause' or beat['pose'] != 'thinking' or beat['camera_motion'] != 'steady':
                return 'The pause needs the thinking scene and pose, steady camera, and empty speech and badge.'
        elif not text.strip() or beat['scene'] == 'thinking_pause':
            return f'{role} needs speech and a non-pause scene.'

        chart = beat.get('chart')
        if chart is None:
            if beat['pose'].startswith('explaining_chart_'):
                return 'Use chart poses only with chart data.'
            continue
        if role != 'revelation' or not isinstance(chart, dict) or chart.get('side') not in ('left', 'right'):
            return 'Charts belong on revelations and require a left or right side.'
        if beat['pose'] != f"explaining_chart_{chart['side']}":
            return 'Match the chart pose to the card side.'
        title, rows = chart.get('title'), chart.get('rows')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 22 or not isinstance(rows, list) or len(rows) != 2:
            return 'Chart needs a short title with a unit or basis as needed, and two comparison rows.'
        for row in rows:
            if not isinstance(row, dict) or any(
                not isinstance(row.get(key), str) or not 1 <= len(row[key].strip()) <= limit
                for key, limit in (('label', 15), ('value', 12))
            ):
                return 'Chart rows require short label and value strings.'

    hook = beats[0]
    min_words, max_words = cfg['hook_words']
    if not min_words <= len(hook['spoken_text'].split()) <= max_words:
        return f'Hook must be {min_words}–{max_words} words.'
    if not 2 <= len(hook['badge_text'].split()) <= 4:
        return 'Give the hook a concrete 2–4 word badge.'
    if hook['camera_motion'] not in ('steady', 'zoom_in') or hook['pose'] not in cfg['hook_poses']:
        return 'Open with a front-facing pose and steady camera or a modest push.'
    if len({b['scene'] for b in beats if b['story_role'] != 'pause'}) < 2:
        return 'Use at least two distinct non-pause scenes.'
    words = sum(len(b['spoken_text'].split()) for b in beats)
    if not cfg['word_count'][0] <= words <= cfg['word_count'][1]:
        return f'Narration has {words} words. Target the configured range {cfg["word_count"]}.'
    return ''


def critique_script(theme_cfg: dict, models_cfg: dict, script_data: dict) -> tuple[bool, str]:
    cfg = theme_cfg['script']
    reason = validate_script(cfg, script_data)
    if reason:
        return False, reason

    banned = theme_cfg.get('compliance', {}).get('banned_phrases', [])
    combined = json.dumps(script_data, ensure_ascii=False).lower()
    for phrase in banned:
        if re.search(r'\b' + re.escape(phrase.lower()) + r'\b', combined):
            return False, f'Contains restricted phrase {phrase!r}.'

    agent_cfg = models_cfg['agents']['critic']
    try:
        verdict = generate_json(
            prompt=Path(cfg['critic_prompt_path']).read_text(encoding='utf-8') + '\n' + json.dumps(script_data, ensure_ascii=False),
            model=agent_cfg['primary'],
            thinking_level=agent_cfg.get('thinking_level'),
            timeout_sec=agent_cfg.get('timeout_sec', 75),
            fallback_model=agent_cfg.get('fallback'),
            fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
        )
    except json.JSONDecodeError:
        return False, 'Critic returned invalid JSON.'
    if not isinstance(verdict, dict) or type(verdict.get('approved')) is not bool:
        return False, 'Critic did not return a boolean approval.'
    return verdict['approved'], str(verdict.get('reason') or 'Revise the opening claim and proof.')
