from pathlib import Path
from engine.llm_client import generate_json


def write_script(theme_cfg: dict, models_cfg: dict, topic: dict, feedback: str | None = None) -> dict:
    prompt_md = Path("config/themes/money_psychology/script_prompt.md").read_text(encoding="utf-8")
    agent_cfg = models_cfg["agents"]["script"]
    fb_line = f"\nQA/Critic Revision Required: {feedback}" if feedback else ""
    prompt = (
        f"{prompt_md}\n\nTopic: {topic}\n{fb_line}\n"
        "Return JSON with keys: title, description, tags (list of 5 strings), "
        "narration_text, hook_caption, consequence_caption, takeaway_caption, "
        "thinking_pause_sec (float 1.0-1.3), storm_start_sec (float), storm_end_sec (float)."
    )
    return generate_json(
        prompt=prompt,
        model=agent_cfg["primary"],
        thinking_level=agent_cfg.get("thinking_level"),
        timeout_sec=agent_cfg.get("timeout_sec", 75),
        fallback_model=agent_cfg.get("fallback"),
        fallback_thinking_level=agent_cfg.get("fallback_thinking_level"),
    )
