from pathlib import Path
from engine.llm_client import generate_json


def _unwrap_dict(payload: object) -> dict:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    return {}


def write_script(theme_cfg: dict, models_cfg: dict, topic: dict, feedback: str | None = None) -> dict:
    prompt_md = Path('config/themes/money_psychology/script_prompt.md').read_text(encoding='utf-8')
    agent_cfg = models_cfg['agents']['script']
    fb_line = f'\nQA/Critic Revision Required: {feedback}' if feedback else ''
    prompt = (
        f'{prompt_md}\n\nTopic: {topic}{fb_line}\n'
        'Return a single strict JSON object with keys:\n'
        '- title (string, <= 85 chars)\n'
        '- description (string, 2 sentences)\n'
        '- tags (list of 5 strings)\n'
        '- beats: list of 5 to 6 objects, each with:\n'
        "    - story_role: one of 'hook', 'escalation', 'pause', 'revelation', 'payoff'\n"
        "    - scene: one of 'cafe', 'living_room_storm', 'checkout_counter', 'office_desk', 'grocery_aisle', 'thinking_pause', 'explainer'\n"
        "    - pose: one of 'neutral', 'thinking', 'explaining', 'stressed', 'confident', 'pointing_a', 'pointing_b'\n"
        '    - badge_text: short 2-4 word visual callout\n'
        "    - spoken_text: exact lines Finley speaks in this beat (must be '' for 'pause' / 'thinking_pause')\n"
        '    - pause_after_sec: float between 0.35 and 1.3\n'
    )
    raw = generate_json(
        prompt=prompt,
        model=agent_cfg['primary'],
        thinking_level=agent_cfg.get('thinking_level'),
        timeout_sec=agent_cfg.get('timeout_sec', 75),
        fallback_model=agent_cfg.get('fallback'),
        fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
    )
    data = _unwrap_dict(raw)
    beats = data.get('beats', [])
    if isinstance(beats, list):
        for b in beats:
            if isinstance(b, dict) and (b.get('story_role') == 'pause' or b.get('scene') == 'thinking_pause'):
                b['story_role'] = 'pause'
                b['scene'] = 'thinking_pause'
                b['pose'] = 'thinking'
                b['spoken_text'] = ''
        data['narration_text'] = ' '.join(
            b.get('spoken_text', '').strip()
            for b in beats
            if isinstance(b, dict) and b.get('spoken_text', '').strip()
        )
    else:
        data['narration_text'] = ''
    return data
