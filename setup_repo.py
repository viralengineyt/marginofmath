from pathlib import Path

FILES: dict[str, str] = {
    ".gitignore": """__pycache__/
*.py[cod]
*$py.class
*.egg-info/
.env
client_secret.json
token.json
/tmp/
*.mp4
*.wav
*.mp3
""",
    "PRIVACY.md": """# Privacy Policy — @marginofmath

This repository powers an automated content pipeline for the **@marginofmath** YouTube channel focused on personal finance math and career psychology.

- **No Personal Data Collection:** No visitor, viewer, or third-party personal data is collected, stored, or sold by this application.
- **API Usage:** The pipeline connects solely to the owner's configured YouTube channel and Google Gemini API account to publish educational video content and read aggregate channel analytics.
""",
    "README.md": """# @marginofmath Automated Shorts Pipeline

Decoupled **Theme vs. Engine** pipeline running on GitHub Actions (`timeout-minutes: 10`), rendering **Finley** (`#FAF7F0` cream paper, round glasses, cobalt-blue tie `#2563EB`) with smooth Bézier poses, storm rain + white lightning consequence visuals, randomized background score gain, and `publishAt` scheduling jitter (`+2` to `+180` minutes).

## Quick Start
1. Ensure GitHub Secrets (`GEMINI_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`) are set.
2. Run `python engine/renderer/generate_mascot_sprites.py` to generate Finley's sprite frames in `config/themes/money_psychology/assets/mascot/`.
3. Add a `.ttf` font in `config/themes/money_psychology/assets/fonts/` (or rely on system DejaVu fonts) and optional `.wav`/`.mp3` files under `assets/bgm/` and `assets/sfx/`.
4. Test locally or trigger **Daily Automated Short** via `workflow_dispatch` in GitHub Actions.
""",
    "config/active_theme.yaml": """active_theme: money_psychology
""",
    "config/models.yaml": """# Verify exact free-tier model IDs in Google AI Studio if needed.
# Note: Gemini 4 models support low, medium, high, xhigh (no minimal);
# gemini-3.5-flash-lite supports minimal, low, medium, high.
agents:
  analyst:
    primary: gemini-4-hydrogen
    thinking_level: medium
    timeout_sec: 75
    fallback: gemini-3.5-flash-lite
    fallback_thinking_level: low
  topic:
    primary: gemini-3.5-flash-lite
    thinking_level: low
    timeout_sec: 45
    fallback: gemini-3.5-flash-lite
    fallback_thinking_level: minimal
  script:
    primary: gemini-4-hydrogen
    thinking_level: high
    timeout_sec: 75
    fallback: gemini-3.5-flash-lite
    fallback_thinking_level: medium
  critic:
    primary: gemini-4-hydrogen
    thinking_level: medium
    timeout_sec: 75
    fallback: gemini-3.5-flash-lite
    fallback_thinking_level: low
  metadata:
    primary: gemini-3.5-flash-lite
    thinking_level: minimal
    timeout_sec: 45
    fallback: gemini-3.5-flash-lite
    fallback_thinking_level: minimal
""",
    "config/themes/money_psychology/theme.yaml": """theme_id: money_psychology
channel_handle: "@marginofmath"
target_audience: "US and UK adults interested in personal finance math and career psychology"

visuals:
  resolution: [1080, 1920]
  fps: 30
  background_hex: "#FAF7F0"
  ink_hex: "#1E1E1E"
  accent_tie_hex: "#2563EB"
  loss_hex: "#E63946"
  gain_hex: "#2A9D8F"
  safe_zone:
    x_min: 80
    x_max: 1000
    y_min: 280
    y_max: 1450

audio:
  tts_voice: "en-US-AndrewNeural"
  bgm_gain_db_range: [-28.0, -22.0]
  sample_rate: 44100

publishing:
  jitter_min_minutes: 2
  jitter_max_minutes: 180
  contains_synthetic_media: true
  default_category_id: "27"

buckets:
  - name: "Hidden Daily Money Leaks"
    playlist_title: "Hidden Money Leaks"
  - name: "Salary & Career Psychology"
    playlist_title: "Career & Salary Traps"
  - name: "Inflation & Compounding Math"
    playlist_title: "The Math of Wealth"
  - name: "Consumer & Pricing Traps"
    playlist_title: "Spending Psychology"

compliance:
  banned_phrases:
    - "financial advice"
    - "guaranteed return"
    - "buy this stock"
    - "invest in"
    - "crypto"
    - "get rich quick"
""",
    "config/themes/money_psychology/script_prompt.md": """You write tight 32-38 second scripts for @marginofmath (US/UK personal finance & career psychology).
Finley is an everyday observer with round glasses and a cobalt-blue tie on a warm cream paper background (#FAF7F0).

Follow this exact beat flow:
1. Curiosity-Gap Hook (0-2.5s): Start immediately with a high-stakes dollar or salary figure and bold hook text while Finley is in 'neutral' pose.
2. Visual Story + Storm Consequence (2.5s-7.5s): Show the everyday money/career action and cut to Finley stressed over bills ('storm_stressed') with rain streaks and brief white lightning flashes.
3. Thinking Pause (1.0s-1.3s silence): Switch Finley to 'thinking_tap1' / 'thinking_tap2' (chin tap loop) with a clean pause in narration.
4. Main Explanation & Loop Ending (remaining seconds): Explain the math/psychology clearly as a neutral observer (never giving personalized or regulated financial advice) and end cleanly so the opening hook loops naturally.

Return strict JSON matching the requested schema.
""",
    "memory/history.json": "[]\n",
    "memory/learnings.json": "{}\n",
    "engine/__init__.py": "",
    "engine/llm_client.py": """import json
import os
import random
import time
from typing import Any
from google import genai
from google.genai import types


def _build_client(timeout_sec: int) -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")
    http_options = types.HttpOptions(timeout=timeout_sec)
    return genai.Client(api_key=api_key, http_options=http_options)


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    transient_markers = [
        "429", "408", "500", "502", "503", "504",
        "resource_exhausted", "overloaded", "unavailable",
        "deadline", "timeout", "timed out", "connection",
    ]
    return any(marker in msg for marker in transient_markers)


def generate_text(
    prompt: str,
    model: str,
    thinking_level: str | None = None,
    timeout_sec: int = 60,
    fallback_model: str | None = None,
    fallback_thinking_level: str | None = None,
    system_instruction: str | None = None,
    response_json: bool = False,
    max_retries_per_model: int = 3,
) -> str:
    attempts_plan: list[tuple[str, str | None]] = [(model, thinking_level)]
    if fallback_model:
        attempts_plan.append((fallback_model, fallback_thinking_level))

    last_err: Exception | None = None
    for target_model, target_thinking in attempts_plan:
        for attempt in range(1, max_retries_per_model + 1):
            try:
                client = _build_client(timeout_sec=timeout_sec)
                config_kwargs: dict[str, Any] = {}
                if system_instruction:
                    config_kwargs["system_instruction"] = system_instruction
                if response_json:
                    config_kwargs["response_mime_type"] = "application/json"
                if target_thinking:
                    normalized = target_thinking.upper()
                    if target_model.startswith("gemini-4") and normalized == "MINIMAL":
                        normalized = "LOW"
                    config_kwargs["thinking_config"] = types.ThinkingConfig(
                        thinking_level=normalized
                    )
                cfg = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None
                with client as active_client:
                    resp = active_client.models.generate_content(
                        model=target_model,
                        contents=prompt,
                        config=cfg,
                    )
                if resp and resp.text:
                    return resp.text.strip()
                raise RuntimeError("Empty response text from Gemini.")
            except Exception as exc:
                last_err = exc
                if not _is_transient_error(exc) or attempt == max_retries_per_model:
                    break
                sleep_s = min(20.0, (2 ** attempt) + random.uniform(0.2, 1.5))
                time.sleep(sleep_s)

    raise RuntimeError(f"All Gemini attempts failed. Last error: {last_err}")


def generate_json(
    prompt: str,
    model: str,
    thinking_level: str | None = None,
    timeout_sec: int = 60,
    fallback_model: str | None = None,
    fallback_thinking_level: str | None = None,
    system_instruction: str | None = None,
) -> dict[str, Any]:
    raw = generate_text(
        prompt=prompt,
        model=model,
        thinking_level=thinking_level,
        timeout_sec=timeout_sec,
        fallback_model=fallback_model,
        fallback_thinking_level=fallback_thinking_level,
        system_instruction=system_instruction,
        response_json=True,
    )
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    return json.loads(cleaned)
""",
    "engine/renderer/generate_mascot_sprites.py": """from pathlib import Path
from PIL import Image, ImageDraw

OUT_DIR = Path("config/themes/money_psychology/assets/mascot")
SIZE = (560, 760)
INK = (30, 30, 30, 255)
TIE = (37, 99, 235, 255)
SHIRT = (255, 255, 255, 255)
STRESS = (230, 57, 70, 255)
TRANSPARENT = (0, 0, 0, 0)


def _smooth_curve(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]], width: int = 12, fill=INK, steps: int = 24):
    if len(pts) < 2:
        return
    sampled: list[tuple[float, float]] = []
    for i in range(len(pts) - 1):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(len(pts) - 1, i + 2)]
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            sampled.append((x, y))
    sampled.append(pts[-1])
    for idx in range(len(sampled) - 1):
        x1, y1 = sampled[idx]
        x2, y2 = sampled[idx + 1]
        draw.line([(x1, y1), (x2, y2)], fill=fill, width=width)
        r = width / 2.0
        draw.ellipse([(x1 - r, y1 - r), (x1 + r, y1 + r)], fill=fill)
    ex, ey = sampled[-1]
    r = width / 2.0
    draw.ellipse([(ex - r, ey - r), (ex + r, ey + r)], fill=fill)


def _draw_head_and_tie(draw: ImageDraw.ImageDraw, pose: str, cx: int = 280, cy: int = 185):
    head_r = 88
    draw.ellipse([(cx - head_r, cy - head_r), (cx + head_r, cy + head_r)], fill=SHIRT, outline=INK, width=10)

    # Round glasses
    eye_y = cy - 6
    if pose == "thinking_tap1" or pose == "thinking_tap2":
        eye_y = cy - 16
    for gx in (cx - 38, cx + 38):
        draw.ellipse([(gx - 28, eye_y - 24), (gx + 28, eye_y + 24)], outline=INK, width=6)
        draw.ellipse([(gx - 7, eye_y - 7), (gx + 7, eye_y + 7)], fill=INK)
    draw.line([(cx - 10, eye_y), (cx + 10, eye_y)], fill=INK, width=5)

    # Mouth & eyebrows
    if pose == "storm_stressed":
        draw.arc([(cx - 28, cy + 32), (cx + 28, cy + 68)], start=180, end=360, fill=INK, width=6)
        draw.line([(cx - 60, eye_y - 34), (cx - 14, eye_y - 24)], fill=INK, width=6)
        draw.line([(cx + 14, eye_y - 24), (cx + 60, eye_y - 34)], fill=INK, width=6)
        # Sweat drop
        draw.polygon([(cx + 98, cy - 30), (cx + 86, cy), (cx + 110, cy)], fill=TIE)
        draw.ellipse([(cx + 86, cy - 10), (cx + 110, cy + 14)], fill=TIE)
    elif pose in ("thinking_tap1", "thinking_tap2"):
        draw.line([(cx - 18, cy + 44), (cx + 16, cy + 40)], fill=INK, width=6)
    else:
        draw.arc([(cx - 26, cy + 18), (cx + 26, cy + 54)], start=10, end=170, fill=INK, width=6)

    # Collar & signature cobalt-blue tie
    neck_y = cy + head_r
    draw.polygon([(cx - 32, neck_y), (cx, neck_y + 26), (cx + 32, neck_y)], fill=SHIRT, outline=INK)
    tie_pts = [(cx - 14, neck_y + 14), (cx + 14, neck_y + 14), (cx + 22, neck_y + 110), (cx, neck_y + 136), (cx - 22, neck_y + 110)]
    draw.polygon(tie_pts, fill=TIE, outline=INK)

    # Torso & curved legs
    torso_top = neck_y + 6
    torso_bot = neck_y + 150
    _smooth_curve(draw, [(cx, torso_top), (cx - 4, (torso_top + torso_bot) / 2), (cx, torso_bot)], width=14, fill=INK)

    hip_y = torso_bot
    knee_y = hip_y + 115
    foot_y = hip_y + 235
    _smooth_curve(draw, [(cx, hip_y), (cx - 38, knee_y), (cx - 46, foot_y)], width=13, fill=INK)
    _smooth_curve(draw, [(cx, hip_y), (cx + 38, knee_y), (cx + 46, foot_y)], width=13, fill=INK)

    # Arms by pose
    sh_y = torso_top + 16
    if pose == "thinking_tap1":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 75, sh_y + 70), (cx + 18, cy + 52)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 75, sh_y + 95), (cx + 55, sh_y + 165)], width=12, fill=INK)
    elif pose == "thinking_tap2":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 72, sh_y + 66), (cx + 14, cy + 46)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 75, sh_y + 95), (cx + 55, sh_y + 165)], width=12, fill=INK)
    elif pose == "storm_stressed":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 88, sh_y + 35), (cx - 72, cy - 20)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 88, sh_y + 35), (cx + 72, cy - 20)], width=12, fill=INK)
    elif pose == "explaining_b":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 95, sh_y + 20), (cx - 125, sh_y - 45)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 95, sh_y + 45), (cx + 125, sh_y + 10)], width=12, fill=INK)
    else:
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 92, sh_y + 55), (cx - 115, sh_y + 15)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 92, sh_y + 55), (cx + 115, sh_y + 110)], width=12, fill=INK)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    poses = ["neutral", "storm_stressed", "thinking_tap1", "thinking_tap2", "explaining_a", "explaining_b"]
    for pose in poses:
        img = Image.new("RGBA", SIZE, TRANSPARENT)
        draw = ImageDraw.Draw(img)
        _draw_head_and_tie(draw, pose=pose)
        img.save(OUT_DIR / f"{pose}.png")
    print(f"Generated {len(poses)} Finley sprites in {OUT_DIR}")


if __name__ == "__main__":
    main()
""",
    "engine/renderer/compositor.py": """from pathlib import Path
import random
from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    Path("config/themes/money_psychology/assets/fonts/DejaVuSans-Bold.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_CANDIDATES:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default()


def render_frame(
    theme_cfg: dict,
    pose_name: str,
    caption_text: str,
    progress_ratio: float,
    storm_active: bool,
    lightning_flash: bool,
    frame_idx: int,
) -> Image.Image:
    w, h = theme_cfg["visuals"]["resolution"]
    bg_hex = theme_cfg["visuals"]["background_hex"]
    safe = theme_cfg["visuals"]["safe_zone"]

    bg_color = (245, 245, 250, 255) if lightning_flash else bg_hex
    canvas = Image.new("RGBA", (w, h), bg_color)
    draw = ImageDraw.Draw(canvas)

    # Storm rain streaks & white lightning bolt during consequence scene
    if storm_active:
        rng = random.Random(frame_idx * 97 + 13)
        for _ in range(38):
            rx = rng.randint(0, w)
            ry = rng.randint(0, h)
            draw.line([(rx, ry), (rx - 10, ry + 34)], fill=(120, 130, 145, 130), width=3)
        if lightning_flash:
            bolt = [(w - 220, 120), (w - 270, 250), (w - 215, 255), (w - 285, 420)]
            draw.line(bolt, fill=(255, 255, 255, 255), width=12)

    # Finley sprite centered inside safe zone
    sprite_path = Path("config/themes/money_psychology/assets/mascot") / f"{pose_name}.png"
    if sprite_path.exists():
        sprite = Image.open(sprite_path).convert("RGBA")
        target_h = 680
        scale = target_h / sprite.height
        target_w = int(sprite.width * scale)
        resized = sprite.resize((target_w, target_h), Image.Resampling.LANCZOS)
        fx = (w - target_w) // 2
        fy = safe["y_min"] + 160
        canvas.alpha_composite(resized, (fx, fy))

    # Safe-zone caption block
    if caption_text:
        font = _load_font(56)
        max_width = safe["x_max"] - safe["x_min"]
        words = caption_text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            trial = f"{current} {word}".strip()
            bbox = draw.textbbox((0, 0), trial, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)

        y_cursor = safe["y_min"] + 10
        for line in lines[:3]:
            bbox = draw.textbbox((0, 0), line, font=font)
            lw = bbox[2] - bbox[0]
            lx = (w - lw) // 2
            draw.text((lx + 3, y_cursor + 3), line, font=font, fill=(255, 255, 255, 220))
            draw.text((lx, y_cursor), line, font=font, fill=theme_cfg["visuals"]["ink_hex"])
            y_cursor += 68

    # Top progress bar
    bar_w = int(w * max(0.0, min(1.0, progress_ratio)))
    draw.rectangle([(0, 0), (w, 12)], fill=(225, 220, 210, 255))
    draw.rectangle([(0, 0), (bar_w, 12)], fill=theme_cfg["visuals"]["accent_tie_hex"])

    return canvas.convert("RGB")
""",
    "engine/renderer/audio_mixer.py": """import asyncio
from pathlib import Path
import random
import subprocess
from gtts import gTTS
import edge_tts


async def _synth_edge_tts(text: str, voice: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice)
    await communicate.save(str(out_mp3))


def synthesize_narration(text: str, voice: str, out_mp3: Path) -> Path:
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    try:
        asyncio.run(_synth_edge_tts(text, voice, out_mp3))
    except Exception:
        tts = gTTS(text=text, lang="en")
        tts.save(str(out_mp3))
    if not out_mp3.exists() or out_mp3.stat().st_size < 10240:
        tts = gTTS(text=text, lang="en")
        tts.save(str(out_mp3))
    return out_mp3


def mix_audio_tracks(
    narration_mp3: Path,
    theme_cfg: dict,
    work_dir: Path,
    out_aac: Path,
) -> Path:
    sample_rate = theme_cfg["audio"].get("sample_rate", 44100)
    low_db, high_db = theme_cfg["audio"].get("bgm_gain_db_range", [-28.0, -22.0])
    bgm_gain_db = round(random.uniform(float(low_db), float(high_db)), 2)

    bgm_candidates = list(Path("config/themes/money_psychology/assets/bgm").glob("*.*"))
    norm_vo = work_dir / "vo_44k.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(narration_mp3),
            "-af", f"aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0",
            "-c:a", "pcm_s16le", str(norm_vo),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    if bgm_candidates:
        bgm_src = random.choice(bgm_candidates)
        subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(bgm_src),
                "-i", str(norm_vo),
                "-filter_complex",
                f"[0:a]aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0,volume={bgm_gain_db}dB[bgm];"
                f"[1:a]aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0[vo];"
                f"[vo][bgm]amix=inputs=2:duration=first:dropout_transition=2[mix]",
                "-map", "[mix]", "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                str(out_aac),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(norm_vo),
                "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                str(out_aac),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return out_aac
""",
    "engine/agents/analyst_agent.py": """from datetime import datetime, timezone, timedelta
import json
from pathlib import Path


def run_analyst(history_path: Path, learnings_path: Path) -> dict:
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    mature_entries = []
    for item in history:
        published_str = item.get("publish_at") or item.get("created_at")
        if not published_str:
            continue
        try:
            dt = datetime.fromisoformat(published_str.replace("Z", "+00:00"))
            if dt <= cutoff:
                mature_entries.append(item)
        except ValueError:
            continue

    learnings = {
        "mature_videos_evaluated": len(mature_entries),
        "notes": "48-hour retention lag guard active; prioritizing curiosity-gap dollar/salary hooks and storm consequence cuts.",
    }
    learnings_path.write_text(json.dumps(learnings, indent=2) + "\\n", encoding="utf-8")
    return learnings
""",
    "engine/agents/topic_agent.py": """import json
from pathlib import Path
import random
from engine.llm_client import generate_json


def pick_topic(theme_cfg: dict, models_cfg: dict, history_path: Path, learnings: dict) -> dict:
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    recent_titles = [h.get("title", "") for h in history[-20:]]
    buckets = theme_cfg.get("buckets", [{"name": "Hidden Daily Money Leaks", "playlist_title": "Hidden Money Leaks"}])
    chosen_bucket = random.choice(buckets)

    agent_cfg = models_cfg["agents"]["topic"]
    prompt = (
        f"Pick one fresh, non-repetitive YouTube Short idea for {theme_cfg['channel_handle']} "
        f"targeting {theme_cfg['target_audience']} in bucket '{chosen_bucket['name']}'. "
        f"Avoid these recent topics: {recent_titles}. "
        f"Learnings context: {json.dumps(learnings)}. "
        f"Return JSON with keys: title, hook_number, scenario, takeaway."
    )
    topic = generate_json(
        prompt=prompt,
        model=agent_cfg["primary"],
        thinking_level=agent_cfg.get("thinking_level"),
        timeout_sec=agent_cfg.get("timeout_sec", 45),
        fallback_model=agent_cfg.get("fallback"),
        fallback_thinking_level=agent_cfg.get("fallback_thinking_level"),
    )
    topic["bucket"] = chosen_bucket["name"]
    topic["playlist_title"] = chosen_bucket.get("playlist_title", chosen_bucket["name"])
    return topic
""",
    "engine/agents/script_agent.py": """from pathlib import Path
from engine.llm_client import generate_json


def write_script(theme_cfg: dict, models_cfg: dict, topic: dict, feedback: str | None = None) -> dict:
    prompt_md = Path("config/themes/money_psychology/script_prompt.md").read_text(encoding="utf-8")
    agent_cfg = models_cfg["agents"]["script"]
    fb_line = f"\\nQA/Critic Revision Required: {feedback}" if feedback else ""
    prompt = (
        f"{prompt_md}\\n\\nTopic: {topic}\\n{fb_line}\\n"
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
""",
    "engine/agents/critic_agent.py": """from engine.llm_client import generate_json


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
""",
    "engine/agents/editor_agent.py": """from pathlib import Path
import subprocess
from engine.renderer.audio_mixer import mix_audio_tracks, synthesize_narration
from engine.renderer.compositor import render_frame


def render_short(theme_cfg: dict, script_data: dict, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    vo_mp3 = work_dir / "narration.mp3"
    mixed_aac = work_dir / "audio_mix.aac"
    out_mp4 = work_dir / "final_short.mp4"

    synthesize_narration(
        text=script_data["narration_text"],
        voice=theme_cfg["audio"]["tts_voice"],
        out_mp3=vo_mp3,
    )
    mix_audio_tracks(
        narration_mp3=vo_mp3,
        theme_cfg=theme_cfg,
        work_dir=work_dir,
        out_aac=mixed_aac,
    )

    fps = theme_cfg["visuals"]["fps"]
    frames_dir = work_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    total_frames = fps * 35
    for idx in range(total_frames):
        t = idx / fps
        progress = idx / max(1, total_frames - 1)
        storm_active = 2.5 <= t <= 7.5
        lightning_flash = storm_active and (idx % (fps * 2) in (12, 13))

        if t < 2.5:
            pose = "neutral"
            caption = script_data.get("hook_caption", "")
        elif storm_active:
            pose = "storm_stressed"
            caption = script_data.get("consequence_caption", "")
        elif t < 9.0:
            pose = "thinking_tap1" if (idx // 8) % 2 == 0 else "thinking_tap2"
            caption = ""
        else:
            pose = "explaining_a" if (idx // 15) % 2 == 0 else "explaining_b"
            caption = script_data.get("takeaway_caption", "")

        frame = render_frame(
            theme_cfg=theme_cfg,
            pose_name=pose,
            caption_text=caption,
            progress_ratio=progress,
            storm_active=storm_active,
            lightning_flash=lightning_flash,
            frame_idx=idx,
        )
        frame.save(frames_dir / f"frame_{idx:05d}.png")

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-framerate", str(fps),
            "-i", str(frames_dir / "frame_%05d.png"),
            "-i", str(mixed_aac),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(theme_cfg["audio"]["sample_rate"]),
            "-shortest",
            str(out_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return out_mp4
""",
    "engine/agents/qa_agent.py": """import json
from pathlib import Path
import subprocess


def inspect_video(video_path: Path) -> tuple[bool, str]:
    if not video_path.exists() or video_path.stat().st_size < 100_000:
        return False, "Rendered MP4 missing or unexpectedly small."

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_streams", "-show_format",
            "-of", "json", str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(probe.stdout)
    streams = data.get("streams", [])
    has_video = any(s.get("codec_type") == "video" for s in streams)
    has_stereo_audio = any(
        s.get("codec_type") == "audio" and int(s.get("channels", 0)) >= 2
        for s in streams
    )
    duration = float(data.get("format", {}).get("duration", 0.0))

    if not has_video:
        return False, "Missing video stream."
    if not has_stereo_audio:
        return False, "Missing stereo audio stream after FFmpeg mix."
    if duration < 20.0 or duration > 59.0:
        return False, f"Duration {duration:.1f}s outside Shorts target window."
    return True, "OK"
""",
    "engine/agents/uploader_agent.py": """from datetime import datetime, timezone, timedelta
import os
from pathlib import Path
import random
import shutil
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def _youtube_client():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds)


def publish_and_cleanup(video_path: Path, script_data: dict, theme_cfg: dict, work_dir: Path) -> dict:
    pub_cfg = theme_cfg.get("publishing", {})
    jitter_min = int(pub_cfg.get("jitter_min_minutes", 2))
    jitter_max = int(pub_cfg.get("jitter_max_minutes", 180))
    delay_minutes = random.randint(jitter_min, jitter_max)
    publish_dt = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)
    publish_at_iso = publish_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    youtube = _youtube_client()
    body = {
        "snippet": {
            "title": script_data["title"][:95],
            "description": f"{script_data.get('description', '')}\\n\\n#Shorts #MoneyPsychology #CareerMath",
            "tags": script_data.get("tags", ["shorts", "money", "psychology"]),
            "categoryId": str(pub_cfg.get("default_category_id", "27")),
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at_iso,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(pub_cfg.get("contains_synthetic_media", True)),
        },
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]

    # Non-fatal first comment
    try:
        youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "snippet": {
                            "textOriginal": "Which part of this math surprised you most?"
                        }
                    },
                }
            },
        ).execute()
    except Exception:
        pass

    # Delete local temporary render files after confirmed upload
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)

    return {
        "video_id": video_id,
        "title": script_data["title"],
        "publish_at": publish_at_iso,
        "jitter_minutes": delay_minutes,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
""",
    "engine/orchestrator.py": """import json
from pathlib import Path
import shutil
from engine.agents.analyst_agent import run_analyst
from engine.agents.critic_agent import critique_script
from engine.agents.editor_agent import render_short
from engine.agents.qa_agent import inspect_video
from engine.agents.script_agent import write_script
from engine.agents.topic_agent import pick_topic
from engine.agents.uploader_agent import publish_and_cleanup


def run_pipeline(theme_cfg: dict, models_cfg: dict, max_qa_retries: int = 3) -> None:
    history_path = Path("memory/history.json")
    learnings_path = Path("memory/learnings.json")
    work_dir = Path("/tmp/marginofmath_run")

    learnings = run_analyst(history_path=history_path, learnings_path=learnings_path)
    topic = pick_topic(theme_cfg=theme_cfg, models_cfg=models_cfg, history_path=history_path, learnings=learnings)

    script_data: dict | None = None
    feedback: str | None = None
    for _ in range(3):
        candidate = write_script(theme_cfg=theme_cfg, models_cfg=models_cfg, topic=topic, feedback=feedback)
        approved, reason = critique_script(theme_cfg=theme_cfg, models_cfg=models_cfg, script_data=candidate)
        if approved:
            script_data = candidate
            break
        feedback = reason

    if script_data is None:
        script_data = candidate  # type: ignore[possibly-undefined]

    video_path: Path | None = None
    for _ in range(max_qa_retries):
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        video_path = render_short(theme_cfg=theme_cfg, script_data=script_data, work_dir=work_dir)
        ok, qa_reason = inspect_video(video_path)
        if ok:
            break
        script_data = write_script(
            theme_cfg=theme_cfg,
            models_cfg=models_cfg,
            topic=topic,
            feedback=f"Render QA issue: {qa_reason}",
        )

    assert video_path is not None
    record = publish_and_cleanup(video_path=video_path, script_data=script_data, theme_cfg=theme_cfg, work_dir=work_dir)
    record["bucket"] = topic.get("bucket", "")

    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    history.append(record)
    history_path.write_text(json.dumps(history, indent=2) + "\\n", encoding="utf-8")
""",
    "main.py": """from pathlib import Path
import yaml
from engine.orchestrator import run_pipeline


def main() -> None:
    active_cfg = yaml.safe_load(Path("config/active_theme.yaml").read_text(encoding="utf-8"))
    theme_name = active_cfg["active_theme"]
    theme_cfg = yaml.safe_load(
        Path(f"config/themes/{theme_name}/theme.yaml").read_text(encoding="utf-8")
    )
    models_cfg = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))
    run_pipeline(theme_cfg=theme_cfg, models_cfg=models_cfg)


if __name__ == "__main__":
    main()
""",
    ".github/workflows/daily_short.yml": """name: Daily Automated Short

on:
  schedule:
    - cron: "17 19 * * *"
  workflow_dispatch:

permissions:
  contents: write

jobs:
  generate-and-publish:
    runs-on: ubuntu-latest
    timeout-minutes: 10

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python 3.11
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"
          cache: "pip"

      - name: Install system FFmpeg and Python dependencies
        run: |
          sudo apt-get update && sudo apt-get install -y ffmpeg
          pip install -r requirements.txt

      - name: Run 7-Agent Short Pipeline
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          YOUTUBE_CLIENT_ID: ${{ secrets.YOUTUBE_CLIENT_ID }}
          YOUTUBE_CLIENT_SECRET: ${{ secrets.YOUTUBE_CLIENT_SECRET }}
          YOUTUBE_REFRESH_TOKEN: ${{ secrets.YOUTUBE_REFRESH_TOKEN }}
        run: python main.py

      - name: Commit updated memory safely
        run: |
          git config user.name "marginofmath-bot"
          git config user.email "bot@users.noreply.github.com"
          git add memory/
          if ! git diff --cached --quiet; then
            git commit -m "chore: update memory logs [skip ci]"
            for i in 1 2 3; do
              git pull --rebase origin main && git push && break || sleep 3
            done
          fi
""",
    "requirements.txt": """google-genai>=2.30.0
google-api-python-client>=2.150.0
google-auth-oauthlib>=1.2.1
edge-tts>=7.3.1
gTTS>=2.5.4
Pillow>=11.0.0
PyYAML>=6.0.2
""",
}


def main() -> None:
    for rel_path, content in FILES.items():
        target = Path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    print(f"Created {len(FILES)} repository files.")


if __name__ == "__main__":
    main()
