from pathlib import Path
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
