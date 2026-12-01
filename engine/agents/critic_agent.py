from engine.llm_client import generate_json


def critique_script(theme_cfg: dict, models_cfg: dict, script_data: dict) -> tuple[bool, str]:
    beats = script_data.get("beats", [])
    if len(beats) < 4:
        return False, "Script must contain at least 4 structured visual beats."

    scenes = [b.get("scene", "") for b in beats if b.get("scene")]
    unique_non_pause = {s for s in scenes if s != "thinking_pause"}
    if len(unique_non_pause) < 2:
        return False, "Use at least 2 distinct non-pause scenes tailored to the story instead of repeating one backdrop."

    if "thinking_pause" not in scenes:
        return False, "Missing required 'thinking_pause' silent beat."

    banned = [p.lower() for p in theme_cfg.get("compliance", {}).get("banned_phrases", [])]
    combined = f"{script_data.get('title', '')} {script_data.get('narration_text', '')}".lower()
    for phrase in banned:
        if phrase in combined:
            return False, f"Contains restricted phrase '{phrase}'. Keep strictly observational."

    word_count = len(script_data.get("narration_text", "").split())
    if word_count < 45 or word_count > 125:
        return False, f"Narration word count ({word_count}) outside target ~35s Short range (45-125 words)."

    agent_cfg = models_cfg["agents"]["critic"]
    verdict = generate_json(
        prompt=(
            "Audit this beat-by-beat YouTube Short script for US/UK money & career psychology compliance "
            "(no personalized/regulated financial advice, story-matched scenes, natural human pauses, "
            f"and clear math/psychology). Script: {script_data}. Return JSON: {{'approved': bool, 'reason': str}}"
        ),
        model=agent_cfg["primary"],
        thinking_level=agent_cfg.get("thinking_level"),
        timeout_sec=agent_cfg.get("timeout_sec", 75),
        fallback_model=agent_cfg.get("fallback"),
        fallback_thinking_level=agent_cfg.get("fallback_thinking_level"),
    )
    return bool(verdict.get("approved", True)), str(verdict.get("reason", ""))
