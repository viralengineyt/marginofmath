from pathlib import Path

UPDATES: dict[str, str] = {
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
  font_candidates:
    - "config/themes/money_psychology/assets/fonts/PlusJakartaSans-Bold.ttf"
    - "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
    - "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
    - "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    - "C:/Windows/Fonts/seguisb.ttf"
  safe_zone:
    x_min: 80
    x_max: 1000
    y_min: 260
    y_max: 1480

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
    "config/themes/money_psychology/script_prompt.md": """You write lively, visual 34-40 second scripts for @marginofmath (US/UK personal finance & career psychology).
Finley is an everyday observer with round glasses and a cobalt-blue tie (#2563EB) on warm cream paper (#FAF7F0).

Structure the script as a sequence of short, punchy visual beats (`beats` list in JSON):
1. Beat 1 — Everyday Action Hook (`scene`: `"cafe"`, `pose`: `"neutral"`):
   - Show Finley buying or doing the relatable everyday money action (e.g., buying a $7 coffee at a cafe counter).
   - Put a crisp 2-4 word callout in `badge_text` (e.g., `"A $7 coffee"`).
   - Keep `spoken_text` short (1-2 punchy sentences) with `pause_after_sec`: `0.45`.
2. Beat 2 — Consequence Scene (`scene`: `"living_room_storm"`, `pose`: `"storm_stressed"`):
   - Cut to Finley sitting on his living room couch with a stack of red bills on the coffee table in front of him and windows behind him flashing a thunderstorm.
   - `spoken_text`: 1-2 vivid sentences showing the hidden monthly/yearly drain, with `pause_after_sec`: `0.35`.
3. Beat 3 — Silent Human Thinking Pause (`scene`: `"thinking_pause"`, `pose`: `"thinking_tap1"`):
   - `spoken_text`: `""` (empty string so the speaker genuinely pauses like a human thinking).
   - `badge_text`: `"Wait... do the math"`
   - `pause_after_sec`: `1.15`
4. Beats 4 to 6 — Lively Story & Math Breakdown (`scene`: `"explainer"`, alternating `pose`: `"explaining_a"` and `"explaining_b"`):
   - Break the explanation into 2-3 short beats (1-2 sentences each) with `pause_after_sec`: `0.4` between thoughts so the speaker breathes naturally instead of rushing a wall of text.
   - Use `badge_text` for big numbers (e.g., `"$2,555 / year"` or `"$148,000 lost"`).
   - Keep tone strictly observational (never personalized financial advice) and end cleanly so the opening hook loops naturally.

Return strict JSON matching the requested schema.
""",
    "engine/agents/script_agent.py": """from pathlib import Path
from engine.llm_client import generate_json


def write_script(theme_cfg: dict, models_cfg: dict, topic: dict, feedback: str | None = None) -> dict:
    prompt_md = Path("config/themes/money_psychology/script_prompt.md").read_text(encoding="utf-8")
    agent_cfg = models_cfg["agents"]["script"]
    fb_line = f"\\nQA/Critic Revision Required: {feedback}" if feedback else ""
    prompt = (
        f"{prompt_md}\\n\\nTopic: {topic}\\n{fb_line}\\n"
        "Return strict JSON with keys:\\n"
        "- title (string, <= 85 chars)\\n"
        "- description (string, 2 sentences)\\n"
        "- tags (list of 5 strings)\\n"
        "- beats: list of 5 to 6 objects, each with:\\n"
        "    - scene: one of 'cafe', 'living_room_storm', 'thinking_pause', 'explainer'\\n"
        "    - pose: one of 'neutral', 'storm_stressed', 'thinking_tap1', 'explaining_a', 'explaining_b'\\n"
        "    - badge_text: short 2-4 word visual callout (e.g. 'A $7 coffee' or '$2,555 / year')\\n"
        "    - spoken_text: exact lines Finley speaks in this beat (must be '' for 'thinking_pause')\\n"
        "    - pause_after_sec: float between 0.35 and 1.25\\n"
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
""",
    "engine/agents/critic_agent.py": """from engine.llm_client import generate_json


def critique_script(theme_cfg: dict, models_cfg: dict, script_data: dict) -> tuple[bool, str]:
    beats = script_data.get("beats", [])
    if len(beats) < 4:
        return False, "Script must contain at least 4 structured visual beats (cafe, storm room, pause, explainer)."

    scenes = [b.get("scene") for b in beats]
    if "living_room_storm" not in scenes:
        return False, "Missing required 'living_room_storm' consequence beat with red bills and storm window."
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
            "(no personalized/regulated financial advice, vivid everyday action hook, storm consequence, "
            f"and natural human pauses). Script: {script_data}. Return JSON: {{'approved': bool, 'reason': str}}"
        ),
        model=agent_cfg["primary"],
        thinking_level=agent_cfg.get("thinking_level"),
        timeout_sec=agent_cfg.get("timeout_sec", 75),
        fallback_model=agent_cfg.get("fallback"),
        fallback_thinking_level=agent_cfg.get("fallback_thinking_level"),
    )
    return bool(verdict.get("approved", True)), str(verdict.get("reason", ""))
""",
    "engine/renderer/audio_mixer.py": """import asyncio
import json
from pathlib import Path
import random
import subprocess
from gtts import gTTS
import edge_tts


async def _synth_edge_tts(text: str, voice: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate="-3%")
    await communicate.save(str(out_mp3))


def _probe_duration(media_path: Path) -> float:
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "json", str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(probe.stdout)
    return float(data.get("format", {}).get("duration", 0.0))


def _synthesize_clip(text: str, voice: str, out_wav: Path, sample_rate: int) -> float:
    raw_mp3 = out_wav.with_suffix(".mp3")
    try:
        asyncio.run(_synth_edge_tts(text, voice, raw_mp3))
    except Exception:
        gTTS(text=text, lang="en").save(str(raw_mp3))

    if not raw_mp3.exists() or raw_mp3.stat().st_size < 2048:
        gTTS(text=text, lang="en").save(str(raw_mp3))

    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(raw_mp3),
            "-af", f"aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0",
            "-c:a", "pcm_s16le", str(out_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return _probe_duration(out_wav)


def _make_silence(duration_sec: float, out_wav: Path, sample_rate: int) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"anullsrc=r={sample_rate}:cl=stereo",
            "-t", f"{max(0.1, duration_sec):.3f}",
            "-c:a", "pcm_s16le", str(out_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _split_live_caption_chunks(spoken_text: str, start_sec: float, speech_dur: float) -> list[dict]:
    words = spoken_text.split()
    if not words:
        return []
    chunk_size = 5
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)]
    total_chars = sum(max(1, len(c)) for c in chunks)
    timeline: list[dict] = []
    cursor = start_sec
    for chunk in chunks:
        frac = max(1, len(chunk)) / total_chars
        dur = speech_dur * frac
        timeline.append({"start": cursor, "end": cursor + dur, "text": chunk})
        cursor += dur
    return timeline


def build_timed_audio_and_timeline(
    beats: list[dict],
    theme_cfg: dict,
    work_dir: Path,
    out_aac: Path,
) -> tuple[float, list[dict]]:
    sample_rate = int(theme_cfg["audio"].get("sample_rate", 44100))
    voice = theme_cfg["audio"]["tts_voice"]
    low_db, high_db = theme_cfg["audio"].get("bgm_gain_db_range", [-28.0, -22.0])
    bgm_gain_db = round(random.uniform(float(low_db), float(high_db)), 2)

    concat_list = work_dir / "concat_audio.txt"
    concat_lines: list[str] = []
    timed_beats: list[dict] = []
    cursor_sec = 0.0

    for idx, beat in enumerate(beats):
        spoken = (beat.get("spoken_text") or "").strip()
        pause_after = float(beat.get("pause_after_sec", 0.4))
        pause_after = max(0.25, min(1.8, pause_after))

        beat_start = cursor_sec
        speech_dur = 0.0
        caption_chunks: list[dict] = []

        if spoken:
            speech_wav = work_dir / f"beat_{idx:02d}_speech.wav"
            speech_dur = _synthesize_clip(spoken, voice=voice, out_wav=speech_wav, sample_rate=sample_rate)
            concat_lines.append(f"file '{speech_wav.as_posix()}'")
            caption_chunks = _split_live_caption_chunks(spoken, start_sec=beat_start, speech_dur=speech_dur)
            cursor_sec += speech_dur

        silence_wav = work_dir / f"beat_{idx:02d}_pause.wav"
        _make_silence(pause_after, out_wav=silence_wav, sample_rate=sample_rate)
        concat_lines.append(f"file '{silence_wav.as_posix()}'")
        cursor_sec += pause_after

        timed_beats.append(
            {
                "start": beat_start,
                "end": cursor_sec,
                "speech_end": beat_start + speech_dur,
                "scene": beat.get("scene", "explainer"),
                "pose": beat.get("pose", "explaining_a"),
                "badge_text": (beat.get("badge_text") or "").strip(),
                "caption_chunks": caption_chunks,
            }
        )

    concat_list.write_text("\\n".join(concat_lines) + "\\n", encoding="utf-8")
    full_vo = work_dir / "full_vo_44k.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c:a", "pcm_s16le", str(full_vo),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    total_duration = _probe_duration(full_vo)
    if timed_beats:
        timed_beats[-1]["end"] = total_duration

    bgm_candidates = list(Path("config/themes/money_psychology/assets/bgm").glob("*.*"))
    if bgm_candidates:
        bgm_src = random.choice(bgm_candidates)
        subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(bgm_src),
                "-i", str(full_vo),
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
                "ffmpeg", "-y", "-i", str(full_vo),
                "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                str(out_aac),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    return total_duration, timed_beats
""",
    "engine/renderer/compositor.py": """import math
from pathlib import Path
import random
from PIL import Image, ImageDraw, ImageFont


def _load_font(theme_cfg: dict, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = theme_cfg.get("visuals", {}).get("font_candidates", []) + [
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for raw in candidates:
        p = Path(raw)
        if p.exists():
            return ImageFont.truetype(str(p), size=size)
    return ImageFont.load_default()


def _draw_cafe_scene(draw: ImageDraw.ImageDraw, w: int, h: int, frame_idx: int) -> None:
    # Warm cafe wall & subtle wainscoting
    draw.rectangle([(0, 0), (w, 1280)], fill="#F7EFE2")
    draw.rectangle([(0, 1020), (w, 1280)], fill="#EADBC8")
    draw.line([(0, 1020), (w, 1020)], fill="#C7B299", width=6)

    # Warm pendant lights at top
    for lx in (240, 840):
        draw.line([(lx, 0), (lx, 190)], fill="#3B2F2F", width=5)
        draw.pieslice([(lx - 58, 175), (lx + 58, 245)], start=180, end=360, fill="#D97706", outline="#1E1E1E", width=4)
        draw.ellipse([(lx - 18, 212), (lx + 18, 236)], fill="#FEF08A")

    # Menu board on back wall
    draw.rounded_rectangle([(110, 480), (390, 740)], radius=18, fill="#292524", outline="#78350F", width=8)
    draw.line([(145, 535), (340, 535)], fill="#FDE68A", width=6)
    draw.line([(145, 585), (310, 585)], fill="#E7E5E4", width=5)
    draw.line([(145, 635), (330, 635)], fill="#E7E5E4", width=5)
    draw.line([(145, 685), (285, 685)], fill="#93C5FD", width=5)

    # Wooden cafe counter in foreground
    draw.rectangle([(0, 1240), (w, 1280)], fill="#92400E", outline="#1E1E1E", width=5)
    draw.rectangle([(0, 1280), (w, h)], fill="#B45309")
    for x in range(80, w, 160):
        draw.line([(x, 1280), (x, h)], fill="#78350F", width=4)

    # Takeaway coffee cup sitting on counter with animated steam
    cup_x, cup_y = 740, 1135
    draw.polygon([(cup_x, cup_y), (cup_x + 68, cup_y), (cup_x + 58, cup_y + 105), (cup_x + 10, cup_y + 105)], fill="#FFFFFF", outline="#1E1E1E")
    draw.polygon([(cup_x + 4, cup_y + 32), (cup_x + 64, cup_y + 32), (cup_x + 60, cup_y + 72), (cup_x + 8, cup_y + 72)], fill="#D97706")
    draw.rectangle([(cup_x - 6, cup_y - 12), (cup_x + 74, cup_y)], fill="#1E1E1E")

    sway = int(math.sin(frame_idx * 0.18) * 8)
    for sx in (cup_x + 20, cup_x + 44):
        draw.arc([(sx - 10 + sway, cup_y - 68), (sx + 10 + sway, cup_y - 22)], start=270, end=90, fill="#A8A29E", width=4)


def _draw_living_room_storm_scene(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    frame_idx: int,
    lightning_flash: bool,
) -> None:
    # Dim moody living room wall
    wall_fill = "#EAEFF5" if lightning_flash else "#DCE3EC"
    draw.rectangle([(0, 0), (w, 1340)], fill=wall_fill)
    draw.rectangle([(0, 1340), (w, h)], fill="#CBD5E1")

    # Two rear windows showing thunderstorm sky, rain streaks, and lightning
    sky_fill = "#CBD5E1" if lightning_flash else "#1E293B"
    for wx in (110, 650):
        win_box = [(wx, 450), (wx + 320, 860)]
        draw.rectangle(win_box, fill=sky_fill, outline="#334155", width=10)
        rng = random.Random(frame_idx * 31 + wx)
        for _ in range(16):
            rx = rng.randint(wx + 16, wx + 300)
            ry = rng.randint(465, 815)
            draw.line([(rx, ry), (rx - 8, ry + 26)], fill="#93C5FD", width=3)
        if lightning_flash:
            bolt = [(wx + 180, 465), (wx + 140, 610), (wx + 195, 615), (wx + 135, 790)]
            draw.line(bolt, fill="#FFFFFF", width=10)
        # Window panes
        draw.line([(wx + 160, 450), (wx + 160, 860)], fill="#334155", width=8)
        draw.line([(wx, 655), (wx + 320, 655)], fill="#334155", width=8)

    # Living room couch behind/under Finley
    draw.rounded_rectangle([(170, 960), (910, 1270)], radius=36, fill="#475569", outline="#1E1E1E", width=6)
    draw.rounded_rectangle([(135, 1080), (225, 1285)], radius=24, fill="#334155", outline="#1E1E1E", width=5)
    draw.rounded_rectangle([(855, 1080), (945, 1285)], radius=24, fill="#334155", outline="#1E1E1E", width=5)
    draw.rounded_rectangle([(210, 1185), (870, 1285)], radius=20, fill="#64748B", outline="#1E1E1E", width=5)

    # Wooden coffee table right in front of the couch
    draw.rounded_rectangle([(230, 1320), (850, 1375)], radius=14, fill="#78350F", outline="#1E1E1E", width=5)
    draw.rectangle([(275, 1375), (305, 1485)], fill="#451A03", outline="#1E1E1E", width=4)
    draw.rectangle([(775, 1375), (805, 1485)], fill="#451A03", outline="#1E1E1E", width=4)

    # Stack of bright RED overdue bills on the coffee table
    for stack_idx in range(5):
        bx = 420 + (stack_idx % 2) * 14
        by = 1304 - stack_idx * 9
        draw.rectangle([(bx, by), (bx + 210, by + 16)], fill="#E63946", outline="#1E1E1E", width=3)
        draw.line([(bx + 18, by + 8), (bx + 130, by + 8)], fill="#FFF1F2", width=3)


def _draw_explainer_scene(draw: ImageDraw.ImageDraw, w: int, h: int, bg_hex: str) -> None:
    draw.rectangle([(0, 0), (w, h)], fill=bg_hex)
    # Subtle notebook grid lines so background feels alive and intentional
    for gx in range(90, w, 90):
        draw.line([(gx, 0), (gx, h)], fill="#EFECE4", width=2)
    for gy in range(90, h, 90):
        draw.line([(0, gy), (w, gy)], fill="#EFECE4", width=2)
    # Soft circular spotlight behind Finley
    draw.ellipse([(240, 470), (840, 1070)], fill="#F3EFE4")


def _draw_pill_badge(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    center_x: int,
    top_y: int,
    fill_hex: str,
    text_hex: str = "#FFFFFF",
) -> None:
    if not text:
        return
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 34, 18
    x1 = center_x - (tw // 2) - pad_x
    y1 = top_y
    x2 = center_x + (tw // 2) + pad_x
    y2 = top_y + th + (pad_y * 2)
    draw.rounded_rectangle([(x1 + 5, y1 + 6), (x2 + 5, y2 + 6)], radius=24, fill="#1E1E1E")
    draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=24, fill=fill_hex, outline="#1E1E1E", width=4)
    draw.text((x1 + pad_x, y1 + pad_y - 4), text, font=font, fill=text_hex)


def _draw_caption_block(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    w: int,
    y_top: int,
    max_width: int,
    ink_hex: str,
) -> None:
    if not text:
        return
    words = text.split()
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

    line_h = 66
    block_h = len(lines[:3]) * line_h + 26
    card_x1 = (w - max_width) // 2 - 20
    card_x2 = (w + max_width) // 2 + 20
    draw.rounded_rectangle(
        [(card_x1, y_top - 12), (card_x2, y_top + block_h)],
        radius=22,
        fill=(255, 255, 255, 232),
        outline="#CBD5E1",
        width=3,
    )

    y_cursor = y_top + 4
    for line in lines[:3]:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        lx = (w - lw) // 2
        draw.text((lx, y_cursor), line, font=font, fill=ink_hex)
        y_cursor += line_h


def render_frame(
    theme_cfg: dict,
    scene_name: str,
    pose_name: str,
    badge_text: str,
    caption_text: str,
    progress_ratio: float,
    is_speaking: bool,
    frame_idx: int,
) -> Image.Image:
    w, h = theme_cfg["visuals"]["resolution"]
    bg_hex = theme_cfg["visuals"]["background_hex"]
    ink_hex = theme_cfg["visuals"]["ink_hex"]
    tie_hex = theme_cfg["visuals"]["accent_tie_hex"]
    loss_hex = theme_cfg["visuals"]["loss_hex"]
    safe = theme_cfg["visuals"]["safe_zone"]

    canvas = Image.new("RGBA", (w, h), bg_hex)
    draw = ImageDraw.Draw(canvas)

    lightning_flash = scene_name == "living_room_storm" and ((frame_idx % 45) in (10, 11, 14))

    # 1. Scene Background
    if scene_name == "cafe":
        _draw_cafe_scene(draw, w, h, frame_idx)
        finley_y = 635
        badge_y = 1015
        badge_fill = "#2563EB"
        caption_y = 300
    elif scene_name == "living_room_storm":
        _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash=lightning_flash)
        finley_y = 640
        badge_y = 905
        badge_fill = loss_hex
        caption_y = 275
    else:
        _draw_explainer_scene(draw, w, h, bg_hex)
        finley_y = 485
        badge_y = 310
        badge_fill = tie_hex
        caption_y = 1185

    # 2. Finley Mascot Sprite with lively speaking bob
    bob_y = int(math.sin(frame_idx * 0.45) * 7) if is_speaking else 0
    sprite_path = Path("config/themes/money_psychology/assets/mascot") / f"{pose_name}.png"
    if sprite_path.exists():
        sprite = Image.open(sprite_path).convert("RGBA")
        target_h = 620 if scene_name in ("cafe", "living_room_storm") else 660
        scale = target_h / sprite.height
        target_w = int(sprite.width * scale)
        resized = sprite.resize((target_w, target_h), Image.Resampling.LANCZOS)
        fx = (w - target_w) // 2 - (70 if scene_name == "cafe" else 0)
        canvas.alpha_composite(resized, (fx, finley_y + bob_y))

    # 3. Scene Badge Callout (e.g., "A $7 coffee") + Live Synchronized Caption
    badge_font = _load_font(theme_cfg, 44)
    caption_font = _load_font(theme_cfg, 50)
    max_cap_w = safe["x_max"] - safe["x_min"]

    _draw_pill_badge(
        draw=draw,
        text=badge_text,
        font=badge_font,
        center_x=w // 2,
        top_y=badge_y,
        fill_hex=badge_fill,
    )
    _draw_caption_block(
        draw=draw,
        text=caption_text,
        font=caption_font,
        w=w,
        y_top=caption_y,
        max_width=max_cap_w,
        ink_hex=ink_hex,
    )

    # 4. Top Progress Bar synced to exact total duration
    bar_w = int(w * max(0.0, min(1.0, progress_ratio)))
    draw.rectangle([(0, 0), (w, 14)], fill=(220, 215, 205, 255))
    draw.rectangle([(0, 0), (bar_w, 14)], fill=tie_hex)

    return canvas.convert("RGB")
""",
    "engine/agents/editor_agent.py": """import math
from pathlib import Path
import subprocess
from engine.renderer.audio_mixer import build_timed_audio_and_timeline
from engine.renderer.compositor import render_frame


def render_short(theme_cfg: dict, script_data: dict, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    mixed_aac = work_dir / "audio_mix.aac"
    out_mp4 = work_dir / "final_short.mp4"

    beats = script_data.get("beats") or [
        {
            "scene": "explainer",
            "pose": "explaining_a",
            "badge_text": script_data.get("hook_caption", ""),
            "spoken_text": script_data.get("narration_text", ""),
            "pause_after_sec": 0.4,
        }
    ]

    total_duration, timed_beats = build_timed_audio_and_timeline(
        beats=beats,
        theme_cfg=theme_cfg,
        work_dir=work_dir,
        out_aac=mixed_aac,
    )

    w, h = theme_cfg["visuals"]["resolution"]
    fps = int(theme_cfg["visuals"]["fps"])
    total_frames = max(1, int(math.ceil(total_duration * fps)))

    ffmpeg_proc = subprocess.Popen(
        [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
            "-i", "-",
            "-i", str(mixed_aac),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(theme_cfg["audio"]["sample_rate"]),
            "-shortest",
            str(out_mp4),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    assert ffmpeg_proc.stdin is not None
    for idx in range(total_frames):
        t = idx / fps
        progress = min(1.0, t / max(0.001, total_duration))

        active_beat = timed_beats[-1]
        for b in timed_beats:
            if b["start"] <= t <= b["end"]:
                active_beat = b
                break

        scene = active_beat["scene"]
        pose = active_beat["pose"]
        if scene == "thinking_pause":
            pose = "thinking_tap1" if (idx // 8) % 2 == 0 else "thinking_tap2"
        elif scene == "explainer":
            pose = "explaining_a" if (idx // 14) % 2 == 0 else "explaining_b"

        is_speaking = t <= active_beat["speech_end"]
        live_caption = ""
        for chunk in active_beat["caption_chunks"]:
            if chunk["start"] <= t <= chunk["end"]:
                live_caption = chunk["text"]
                break

        frame = render_frame(
            theme_cfg=theme_cfg,
            scene_name=scene,
            pose_name=pose,
            badge_text=active_beat["badge_text"],
            caption_text=live_caption,
            progress_ratio=progress,
            is_speaking=is_speaking,
            frame_idx=idx,
        )
        ffmpeg_proc.stdin.write(frame.tobytes())

    ffmpeg_proc.stdin.close()
    ret = ffmpeg_proc.wait()
    if ret != 0:
        raise RuntimeError(f"FFmpeg video pipe exited with code {ret}")
    return out_mp4
""",
}


def main() -> None:
    for rel_path, content in UPDATES.items():
        target = Path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    print(f"Upgraded {len(UPDATES)} files with lively scenes, live captions, human pauses, and synced progress bar.")


if __name__ == "__main__":
    main()
