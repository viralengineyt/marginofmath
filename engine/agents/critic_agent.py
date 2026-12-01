from engine.llm_client import generate_json


def critique_script(theme_cfg: dict, models_cfg: dict, script_data: dict) -> tuple[bool, str]:
    banned = [p.lower() for p in theme_cfg.get("compliance", {}).get("banned_phrases", [])]
    combined = f"{script_data.get('title', '')} {script_data.get('narration_text', '')}".lower()
    for phrase in banned:
        if phrase in combined:
            return False, f"Contains restricted phrase '{phrase}'. Keep strictly observational."

    word_count = len(script_data.get("narration_text", "").split())
    if word_count < 55 or word_count > 135:
        return False, f"Narration word count ({word_count}) outside target ~35s Short range (55-135 words)."

    agent_cfg = models_cfg["agents"]["critic"]
    verdict = generate_json(
        prompt=(
            "Audit this YouTube Short script for US/UK money & career psychology compliance "
            "(no personalized/regulated financial advice, clear curiosity-gap hook, storm consequence, "
            f"and thinking pause). Script: {script_data}. Return JSON: {{'approved': bool, 'reason': str}}"
        ),
        model=agent_cfg["primary"],
        thinking_level=agent_cfg.get("thinking_level"),
        timeout_sec=agent_cfg.get("timeout_sec", 75),
        fallback_model=agent_cfg.get("fallback"),
        fallback_thinking_level=agent_cfg.get("fallback_thinking_level"),
    )
    return bool(verdict.get("approved", True)), str(verdict.get("reason", ""))
