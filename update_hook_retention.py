from pathlib import Path


def write_file(rel_path: str, lines: list[str]) -> None:
    target = Path(rel_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    write_file(
        "config/themes/money_psychology/script_prompt.md",
        [
            "You write ultra-sharp, contrarian, story-driven 32-38 second scripts for Margin of Math (@marginofmath) for a global audience.",
            "Finley has a pill-shaped white shirt torso, pointed collar, cobalt-blue tie (#2563EB) worn on the front, round glasses, and dark shoes.",
            "",
            "RETENTION-FIRST HOOK RULE (0:00 TO 0:02.0):",
            "- Beat 1 (`story_role`: 'hook') MUST be 6 to 10 short, punchy words in simple everyday English.",
            "- Immediately contradict or challenge a common money assumption or drop a shocking number in the very first breath (never start with background setup, greetings, or 'Imagine if').",
            "- Make `badge_text` on Beat 1 a bold 2-3 word contrast or number (e.g., 'BAD MATH TRAP', 'HIDDEN $1,800 COST', 'FLIP THE SCRIPT').",
            "",
            "Follow this 5-beat storyline arc in JSON (`beats` list):",
            "1. `story_role`: 'hook' — Immediate contrarian objection or number at 0:00 (6-10 words).",
            "2. `story_role`: 'escalation' — Show why the usual move feels smart at first and where the hidden catch builds.",
            "3. `story_role`: 'pause' — True human pause (`spoken_text`: '', `scene`: 'thinking_pause', `pose`: 'thinking', `pause_after_sec`: 0.85 to 1.1).",
            "4. `story_role`: 'revelation' — Break down the simple math in 1-2 short beats using varied poses (`explaining_1`..`explaining_10`, `explaining_chart_left`, `explaining_chart_right`, `pointing_left`, `pointing_right`, `confident`).",
            "5. `story_role`: 'payoff' — Crisp, memorable takeaway that flips the opening objection cleanly.",
            "",
            "Available scenes: 'cafe', 'living_room_storm', 'checkout_counter', 'office_desk', 'grocery_aisle', 'thinking_pause', 'explainer'.",
            "Available camera motions per beat: 'zoom_in', 'zoom_out', 'pan_left', 'pan_right', 'steady'.",
            "Keep tone strictly educational and observational—never personalized financial, investment, tax, or legal advice.",
            "Return strict JSON matching the requested schema.",
        ],
    )

    audio_path = Path("engine/renderer/audio_mixer.py")
    if audio_path.exists():
        src = audio_path.read_text(encoding="utf-8")
        src = src.replace("words_per_chunk: int = 4", "words_per_chunk: int = 3")
        src = src.replace("words_per_chunk=4", "words_per_chunk=3")
        src = src.replace("rate = audio_cfg.get('tts_rate', '+4%')", "rate = audio_cfg.get('tts_rate', '+8%')")
        audio_path.write_text(src, encoding="utf-8")

    comp_path = Path("engine/renderer/compositor.py")
    if comp_path.exists():
        csrc = comp_path.read_text(encoding="utf-8")
        csrc = csrc.replace("badge_font = _load_font(theme_cfg, 44)", "badge_font = _load_font(theme_cfg, 50)", 1)
        csrc = csrc.replace("caption_font = _load_font(theme_cfg, 56)", "caption_font = _load_font(theme_cfg, 60)", 1)
        comp_path.write_text(csrc, encoding="utf-8")

    print("Updated retention-first 0:00 hook rules, 3-word karaoke chunks, +8% TTS pace, and larger hook/caption typography.")


if __name__ == "__main__":
    main()
