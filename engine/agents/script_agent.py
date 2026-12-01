from pathlib import Path
from engine.llm_client import generate_json


def write_script(theme_cfg: dict, models_cfg: dict, topic: dict, feedback: str | None = None) -> dict:
    prompt_md = Path("config/themes/money_psychology/script_prompt.md").read_text(encoding="utf-8")
    agent_cfg = models_cfg["agents"]["script"]
    fb_line = f"\nQA/Critic Revision Required: {feedback}" if feedback else ""
    prompt = (
        f"{prompt_md}\n\nTopic: {topic}\n{fb_line}\n"
        "Return strict JSON with keys:\n"
        "- title (string, <= 85 chars)\n"
        "- description (string, 2 sentences)\n"
        "- tags (list of 5 strings)\n"
        "- beats: list of 5 to 6 objects, each with:\n"
        "    - scene: one of 'cafe', 'living_room_storm', 'thinking_pause', 'explainer'\n"
        "    - pose: one of 'neutral', 'storm_stressed', 'thinking_tap1', 'explaining_a', 'explaining_b'\n"
        "    - badge_text: short 2-4 word visual callout (e.g. 'A $7 coffee' or '$2,555 / year')\n"
        "    - spoken_text: exact lines Finley speaks in this beat (must be '' for 'thinking_pause')\n"
        "    - pause_after_sec: float between 0.35 and 1.25\n"
    )
    data = generate_json(
        prompt=prompt,
        model=agent_cfg["primary"],
        thinking_level=agent_cfg.get("thinking_level"),
        timeout_sec=agent_cfg.get("timeout_sec", 75),
        fallback_model=agent_cfg.get("fallback"),
        fallback_thinking_level=agent_cfg.get("fallback_thinking_level"),
    )
    beats = data.get("beats", [])
    data["narration_text"] = " ".join(
        b.get("spoken_text", "").strip() for b in beats if b.get("spoken_text", "").strip()
    )
    return data
