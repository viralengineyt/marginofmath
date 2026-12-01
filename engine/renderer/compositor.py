import hashlib
import math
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
    draw.rectangle([(0, 0), (w, 1280)], fill="#F7EFE2")
    draw.rectangle([(0, 1020), (w, 1280)], fill="#EADBC8")
    draw.line([(0, 1020), (w, 1020)], fill="#C7B299", width=6)

    for lx in (240, 840):
        draw.line([(lx, 0), (lx, 190)], fill="#3B2F2F", width=5)
        draw.pieslice([(lx - 58, 175), (lx + 58, 245)], start=180, end=360, fill="#D97706", outline="#1E1E1E", width=4)
        draw.ellipse([(lx - 18, 212), (lx + 18, 236)], fill="#FEF08A")

    draw.rounded_rectangle([(110, 480), (390, 740)], radius=18, fill="#292524", outline="#78350F", width=8)
    draw.line([(145, 535), (340, 535)], fill="#FDE68A", width=6)
    draw.line([(145, 585), (310, 585)], fill="#E7E5E4", width=5)
    draw.line([(145, 635), (330, 635)], fill="#E7E5E4", width=5)
    draw.line([(145, 685), (285, 685)], fill="#93C5FD", width=5)

    draw.rectangle([(0, 1240), (w, 1280)], fill="#92400E", outline="#1E1E1E", width=5)
    draw.rectangle([(0, 1280), (w, h)], fill="#B45309")
    for x in range(80, w, 160):
        draw.line([(x, 1280), (x, h)], fill="#78350F", width=4)

    cup_x, cup_y = 740, 1135
    draw.polygon([(cup_x, cup_y), (cup_x + 68, cup_y), (cup_x + 58, cup_y + 105), (cup_x + 10, cup_y + 105)], fill="#FFFFFF", outline="#1E1E1E")
    draw.polygon([(cup_x + 4, cup_y + 32), (cup_x + 64, cup_y + 32), (cup_x + 60, cup_y + 72), (cup_x + 8, cup_y + 72)], fill="#D97706")
    draw.rectangle([(cup_x - 6, cup_y - 12), (cup_x + 74, cup_y)], fill="#1E1E1E")

    sway = int(math.sin(frame_idx * 0.18) * 8)
    for sx in (cup_x + 20, cup_x + 44):
        draw.arc([(sx - 10 + sway, cup_y - 68), (sx + 10 + sway, cup_y - 22)], start=270, end=90, fill="#A8A29E", width=4)


def _draw_checkout_scene(draw: ImageDraw.ImageDraw, w: int, h: int) -> None:
    draw.rectangle([(0, 0), (w, 1260)], fill="#EEF2FF")
    draw.rectangle([(0, 1060), (w, 1260)], fill="#E0E7FF")
    # Register & card terminal on counter
    draw.rounded_rectangle([(680, 1080), (880, 1255)], radius=18, fill="#1E293B", outline="#0F172A", width=5)
    draw.rectangle([(705, 1105), (855, 1185)], fill="#38BDF8")
    # Checkout counter
    draw.rectangle([(0, 1250), (w, h)], fill="#334155", outline="#0F172A", width=5)
    draw.line([(0, 1275), (w, 1275)], fill="#94A3B8", width=6)


def _draw_office_scene(draw: ImageDraw.ImageDraw, w: int, h: int) -> None:
    draw.rectangle([(0, 0), (w, 1270)], fill="#F1F5F9")
    # Wall chart / calendar frame
    draw.rounded_rectangle([(120, 470), (380, 720)], radius=16, fill="#FFFFFF", outline="#475569", width=6)
    draw.line([(155, 540), (345, 540)], fill="#2563EB", width=8)
    draw.line([(155, 600), (315, 600)], fill="#94A3B8", width=6)
    draw.line([(155, 655), (275, 655)], fill="#E63946", width=6)
    # Desk & monitor
    draw.rounded_rectangle([(690, 1030), (930, 1185)], radius=14, fill="#1E293B", outline="#0F172A", width=5)
    draw.rectangle([(710, 1050), (910, 1160)], fill="#60A5FA")
    draw.rectangle([(795, 1185), (825, 1250)], fill="#475569")
    draw.rectangle([(0, 1250), (w, h)], fill="#78350F", outline="#1E1E1E", width=5)


def _draw_grocery_scene(draw: ImageDraw.ImageDraw, w: int, h: int) -> None:
    draw.rectangle([(0, 0), (w, h)], fill="#F8FAFC")
    shelf_colors = ["#2563EB", "#D97706", "#059669", "#E63946"]
    for idx, sy in enumerate((520, 760, 1000, 1240)):
        draw.rectangle([(90, sy), (w - 90, sy + 26)], fill="#94A3B8", outline="#1E293B", width=4)
        for ix in range(130, w - 150, 115):
            col = shelf_colors[(idx + ix // 115) % len(shelf_colors)]
            draw.rounded_rectangle([(ix, sy - 92), (ix + 76, sy - 4)], radius=8, fill=col, outline="#1E293B", width=3)


def _draw_living_room_storm_scene(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    frame_idx: int,
    lightning_flash: bool,
) -> None:
    wall_fill = "#EAEFF5" if lightning_flash else "#DCE3EC"
    draw.rectangle([(0, 0), (w, 1340)], fill=wall_fill)
    draw.rectangle([(0, 1340), (w, h)], fill="#CBD5E1")

    sky_fill = "#CBD5E1" if lightning_flash else "#1E293B"
    for wx in (110, 650):
        draw.rectangle([(wx, 450), (wx + 320, 860)], fill=sky_fill, outline="#334155", width=10)
        rng = random.Random(frame_idx * 31 + wx)
        for _ in range(16):
            rx = rng.randint(wx + 16, wx + 300)
            ry = rng.randint(465, 815)
            draw.line([(rx, ry), (rx - 8, ry + 26)], fill="#93C5FD", width=3)
        if lightning_flash:
            bolt = [(wx + 180, 465), (wx + 140, 610), (wx + 195, 615), (wx + 135, 790)]
            draw.line(bolt, fill="#FFFFFF", width=10)
        draw.line([(wx + 160, 450), (wx + 160, 860)], fill="#334155", width=8)
        draw.line([(wx, 655), (wx + 320, 655)], fill="#334155", width=8)

    draw.rounded_rectangle([(170, 960), (910, 1270)], radius=36, fill="#475569", outline="#1E1E1E", width=6)
    draw.rounded_rectangle([(135, 1080), (225, 1285)], radius=24, fill="#334155", outline="#1E1E1E", width=5)
    draw.rounded_rectangle([(855, 1080), (945, 1285)], radius=24, fill="#334155", outline="#1E1E1E", width=5)
    draw.rounded_rectangle([(210, 1185), (870, 1285)], radius=20, fill="#64748B", outline="#1E1E1E", width=5)

    draw.rounded_rectangle([(230, 1320), (850, 1375)], radius=14, fill="#78350F", outline="#1E1E1E", width=5)
    draw.rectangle([(275, 1375), (305, 1485)], fill="#451A03", outline="#1E1E1E", width=4)
    draw.rectangle([(775, 1375), (805, 1485)], fill="#451A03", outline="#1E1E1E", width=4)

    for stack_idx in range(5):
        bx = 420 + (stack_idx % 2) * 14
        by = 1304 - stack_idx * 9
        draw.rectangle([(bx, by), (bx + 210, by + 16)], fill="#E63946", outline="#1E1E1E", width=3)
        draw.line([(bx + 18, by + 8), (bx + 130, by + 8)], fill="#FFF1F2", width=3)


def _draw_custom_scene(draw: ImageDraw.ImageDraw, w: int, h: int, scene_name: str, bg_hex: str) -> None:
    palette_choices = ["#F3EFE6", "#EBF3FA", "#F4EFEA", "#ECFDF5", "#FEF2F2"]
    digest = int(hashlib.md5(scene_name.encode("utf-8")).hexdigest(), 16)
    tint = palette_choices[digest % len(palette_choices)]
    draw.rectangle([(0, 0), (w, h)], fill=tint if tint else bg_hex)
    draw.rounded_rectangle([(100, 440), (w - 100, 1290)], radius=32, fill=bg_hex, outline="#CBD5E1", width=4)


def _draw_explainer_scene(draw: ImageDraw.ImageDraw, w: int, h: int, bg_hex: str) -> None:
    draw.rectangle([(0, 0), (w, h)], fill=bg_hex)
    for gx in range(90, w, 90):
        draw.line([(gx, 0), (gx, h)], fill="#EFECE4", width=2)
    for gy in range(90, h, 90):
        draw.line([(0, gy), (w, gy)], fill="#EFECE4", width=2)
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

    if scene_name == "cafe":
        _draw_cafe_scene(draw, w, h, frame_idx)
        finley_y, badge_y, badge_fill, caption_y = 635, 1015, tie_hex, 300
    elif scene_name == "checkout_counter":
        _draw_checkout_scene(draw, w, h)
        finley_y, badge_y, badge_fill, caption_y = 630, 1015, tie_hex, 295
    elif scene_name == "office_desk":
        _draw_office_scene(draw, w, h)
        finley_y, badge_y, badge_fill, caption_y = 625, 1010, tie_hex, 290
    elif scene_name == "grocery_aisle":
        _draw_grocery_scene(draw, w, h)
        finley_y, badge_y, badge_fill, caption_y = 510, 310, "#059669", 1190
    elif scene_name == "living_room_storm":
        _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash=lightning_flash)
        finley_y, badge_y, badge_fill, caption_y = 640, 905, loss_hex, 275
    elif scene_name in ("thinking_pause", "explainer"):
        _draw_explainer_scene(draw, w, h, bg_hex)
        finley_y, badge_y, badge_fill, caption_y = 485, 310, tie_hex, 1185
    else:
        _draw_custom_scene(draw, w, h, scene_name, bg_hex)
        finley_y, badge_y, badge_fill, caption_y = 505, 310, tie_hex, 1190

    bob_y = int(math.sin(frame_idx * 0.45) * 7) if is_speaking else 0
    sprite_path = Path("config/themes/money_psychology/assets/mascot") / f"{pose_name}.png"
    if sprite_path.exists():
        sprite = Image.open(sprite_path).convert("RGBA")
        target_h = 620 if scene_name in ("cafe", "checkout_counter", "office_desk", "living_room_storm") else 660
        scale = target_h / sprite.height
        target_w = int(sprite.width * scale)
        resized = sprite.resize((target_w, target_h), Image.Resampling.LANCZOS)
        fx = (w - target_w) // 2 - (70 if scene_name in ("cafe", "checkout_counter", "office_desk") else 0)
        canvas.alpha_composite(resized, (fx, finley_y + bob_y))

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

    bar_w = int(w * max(0.0, min(1.0, progress_ratio)))
    draw.rectangle([(0, 0), (w, 14)], fill=(220, 215, 205, 255))
    draw.rectangle([(0, 0), (bar_w, 14)], fill=tie_hex)

    return canvas.convert("RGB")
