import hashlib
import math
from pathlib import Path
import random
from PIL import Image, ImageDraw, ImageFont
from engine.renderer.finley_rig import render_finley_rig


def _load_font(theme_cfg, size):
    candidates = theme_cfg.get('visuals', {}).get('font_candidates', []) + [
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    ]
    for raw in candidates:
        p = Path(raw)
        if p.exists():
            return ImageFont.truetype(str(p), size=size)
    return ImageFont.load_default()


def _draw_3d_depth_backdrop(draw, w, h, top_rgb, bot_rgb):
    for band in range(0, h, 24):
        ratio = min(1.0, band / max(1, h))
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.rectangle([(0, band), (w, band + 24)], fill=(r, g, b, 255))


def _draw_cafe_scene(draw, w, h, frame_idx):
    _draw_3d_depth_backdrop(draw, w, h, (250, 239, 222), (226, 204, 176))
    draw.polygon([(0, 1235), (w, 1235), (w, h), (0, h)], fill='#9A5B25', outline='#1E1E1E')
    draw.rectangle([(0, 1290), (w, h)], fill='#7C4418')
    draw.rounded_rectangle([(85, 420), (360, 690)], radius=20, fill='#292524', outline='#78350F', width=8)
    for y_line in (480, 540, 600, 650):
        draw.line([(120, y_line), (320, y_line)], fill='#FDE68A', width=6)
    for lx in (220, 860):
        draw.line([(lx, 0), (lx, 175)], fill='#292524', width=5)
        draw.pieslice([(lx - 64, 160), (lx + 64, 232)], start=180, end=360, fill='#D97706', outline='#1E1E1E', width=4)
    cup_x, cup_y = 755, 1130
    draw.polygon([(cup_x, cup_y), (cup_x + 74, cup_y), (cup_x + 62, cup_y + 115), (cup_x + 12, cup_y + 115)], fill='#FFFFFF', outline='#1E1E1E')
    draw.polygon([(cup_x + 5, cup_y + 36), (cup_x + 69, cup_y + 36), (cup_x + 64, cup_y + 78), (cup_x + 10, cup_y + 78)], fill='#D97706')
    sway = int(math.sin(frame_idx * 0.18) * 9)
    for sx in (cup_x + 22, cup_x + 48):
        draw.arc([(sx - 11 + sway, cup_y - 75), (sx + 11 + sway, cup_y - 24)], start=270, end=90, fill='#78716C', width=4)


def _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash):
    top_c = (238, 244, 252) if lightning_flash else (196, 208, 224)
    bot_c = (203, 213, 225) if lightning_flash else (148, 163, 184)
    _draw_3d_depth_backdrop(draw, w, h, top_c, bot_c)
    sky_fill = '#CBD5E1' if lightning_flash else '#0F172A'
    for wx in (85, 625):
        draw.rectangle([(wx, 420), (wx + 370, 840)], fill=sky_fill, outline='#1E293B', width=10)
        rng = random.Random(frame_idx * 31 + wx)
        for _ in range(18):
            rx = rng.randint(wx + 16, wx + 350)
            ry = rng.randint(435, 800)
            draw.line([(rx, ry), (rx - 10, ry + 28)], fill='#93C5FD', width=3)
        if lightning_flash:
            bolt = [(wx + 195, 435), (wx + 150, 585), (wx + 210, 592), (wx + 145, 780)]
            draw.line(bolt, fill='#FFFFFF', width=11)
        draw.line([(wx + 185, 420), (wx + 185, 840)], fill='#1E293B', width=8)
        draw.line([(wx, 630), (wx + 370, 630)], fill='#1E293B', width=8)
    draw.rounded_rectangle([(120, 960), (960, 1295)], radius=40, fill='#475569', outline='#0F172A', width=6)
    draw.rounded_rectangle([(180, 1340), (900, 1405)], radius=16, fill='#78350F', outline='#0F172A', width=5)
    for stack_idx in range(6):
        bx = 410 + (stack_idx % 2) * 16
        by = 1322 - stack_idx * 10
        draw.rectangle([(bx, by), (bx + 235, by + 18)], fill='#E63946', outline='#0F172A', width=3)


def _draw_checkout_scene(draw, w, h):
    _draw_3d_depth_backdrop(draw, w, h, (224, 231, 255), (199, 210, 254))
    draw.rounded_rectangle([(690, 1065), (920, 1260)], radius=20, fill='#1E293B', outline='#0F172A', width=5)
    draw.rectangle([(715, 1090), (895, 1180)], fill='#38BDF8')
    draw.rectangle([(0, 1260), (w, h)], fill='#334155', outline='#0F172A', width=5)


def _draw_office_scene(draw, w, h):
    _draw_3d_depth_backdrop(draw, w, h, (241, 245, 249), (203, 213, 225))
    draw.rounded_rectangle([(90, 440), (370, 710)], radius=18, fill='#FFFFFF', outline='#334155', width=6)
    draw.line([(130, 515), (330, 515)], fill='#2563EB', width=8)
    draw.line([(130, 580), (295, 580)], fill='#64748B', width=6)
    draw.rounded_rectangle([(690, 1025), (960, 1200)], radius=16, fill='#1E293B', outline='#0F172A', width=5)
    draw.rectangle([(712, 1047), (938, 1173)], fill='#60A5FA')
    draw.rectangle([(0, 1260), (w, h)], fill='#78350F', outline='#0F172A', width=5)


def _draw_grocery_scene(draw, w, h):
    _draw_3d_depth_backdrop(draw, w, h, (248, 250, 252), (226, 232, 240))
    shelf_colors = ['#2563EB', '#D97706', '#059669', '#E63946']
    for idx, sy in enumerate((480, 740, 1000, 1260)):
        draw.rectangle([(0, sy), (w, sy + 28)], fill='#64748B', outline='#0F172A', width=4)
        for ix in range(45, w - 60, 125):
            col = shelf_colors[(idx + ix // 125) % len(shelf_colors)]
            draw.rounded_rectangle([(ix, sy - 105), (ix + 88, sy - 4)], radius=10, fill=col, outline='#0F172A', width=3)


def _draw_explainer_scene(draw, w, h):
    _draw_3d_depth_backdrop(draw, w, h, (250, 247, 240), (238, 232, 220))
    for gx in range(0, w + 1, 90):
        draw.line([(gx, 0), (gx, h)], fill='#E5DFD2', width=2)
    for gy in range(0, h + 1, 90):
        draw.line([(0, gy), (w, gy)], fill='#E5DFD2', width=2)
    draw.ellipse([(170, 430), (910, 1170)], fill='#F3EFE4')


def _draw_custom_scene(draw, w, h, scene_name):
    palettes = [((243, 239, 230), (224, 216, 199)), ((224, 242, 254), (186, 230, 253)), ((236, 253, 245), (167, 243, 208)), ((254, 242, 242), (254, 202, 202))]
    digest = int(hashlib.md5(scene_name.encode('utf-8')).hexdigest(), 16)
    top_c, bot_c = palettes[digest % len(palettes)]
    _draw_3d_depth_backdrop(draw, w, h, top_c, bot_c)


def _draw_pill_badge(draw, text, font, center_x, top_y, fill_hex):
    if not text:
        return
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 34, 16
    x1 = center_x - (tw // 2) - pad_x
    y1 = top_y
    x2 = center_x + (tw // 2) + pad_x
    y2 = top_y + th + (pad_y * 2)
    draw.rounded_rectangle([(x1 + 5, y1 + 6), (x2 + 5, y2 + 6)], radius=22, fill='#1E1E1E')
    draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=22, fill=fill_hex, outline='#1E1E1E', width=4)
    draw.text((x1 + pad_x, y1 + pad_y - 4), text, font=font, fill='#FFFFFF')


def _draw_lower_third_caption(draw, text, font, w, max_width, ink_hex):
    if not text:
        return
    words = text.split()
    lines = []
    current = ''
    for word in words:
        trial = f'{current} {word}'.strip()
        bbox = draw.textbbox((0, 0), trial, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    lines = lines[:2]
    line_h = 62
    y_top = 1525
    block_h = len(lines) * line_h + 24
    card_x1 = (w - max_width) // 2 - 22
    card_x2 = (w + max_width) // 2 + 22
    draw.rounded_rectangle([(card_x1 + 4, y_top - 6), (card_x2 + 4, y_top + block_h + 4)], radius=22, fill='#0F172A')
    draw.rounded_rectangle([(card_x1, y_top - 10), (card_x2, y_top + block_h)], radius=22, fill='#FFFFFF', outline='#CBD5E1', width=3)
    y_cursor = y_top + 2
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        draw.text(((w - lw) // 2, y_cursor), line, font=font, fill=ink_hex)
        y_cursor += line_h


def _apply_camera_motion(canvas, motion_name, beat_progress, target_w, target_h):
    p = max(0.0, min(1.0, beat_progress))
    ease = p * p * (3.0 - 2.0 * p)
    cw, ch = canvas.size
    if motion_name == 'zoom_in':
        zoom = 1.0 + 0.14 * ease
        pan_x, pan_y = 0.0, -0.02 * ease
    elif motion_name == 'zoom_out':
        zoom = 1.14 - 0.14 * ease
        pan_x, pan_y = 0.0, 0.02 * (1.0 - ease)
    elif motion_name == 'pan_left':
        zoom = 1.10
        pan_x, pan_y = 0.04 * (1.0 - 2.0 * ease), 0.0
    elif motion_name == 'pan_right':
        zoom = 1.10
        pan_x, pan_y = -0.04 * (1.0 - 2.0 * ease), 0.0
    else:
        zoom = 1.04 + 0.03 * math.sin(ease * math.pi)
        pan_x, pan_y = 0.0, 0.0
    crop_w = max(2, int(cw / zoom))
    crop_h = max(2, int(ch / zoom))
    max_x = max(0, cw - crop_w)
    max_y = max(0, ch - crop_h)
    left = int(max(0, min(max_x, (max_x / 2.0) + pan_x * cw)))
    top = int(max(0, min(max_y, (max_y / 2.0) + pan_y * ch)))
    cropped = canvas.crop((left, top, left + crop_w, top + crop_h))
    return cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)


def render_frame(theme_cfg, scene_name, pose_name, badge_text, caption_text, progress_ratio, is_speaking, frame_idx, fade_factor=1.0, camera_motion='zoom_in', beat_progress=0.0, prev_pose=None, pose_blend=1.0):
    w, h = theme_cfg['visuals']['resolution']
    bg_hex = theme_cfg['visuals']['background_hex']
    ink_hex = theme_cfg['visuals']['ink_hex']
    tie_hex = theme_cfg['visuals']['accent_tie_hex']
    loss_hex = theme_cfg['visuals']['loss_hex']
    safe = theme_cfg['visuals']['safe_zone']
    canvas = Image.new('RGBA', (w, h), bg_hex)
    draw = ImageDraw.Draw(canvas)
    lightning_flash = scene_name == 'living_room_storm' and ((frame_idx % 45) in (10, 11, 14))
    if scene_name == 'cafe':
        _draw_cafe_scene(draw, w, h, frame_idx)
        finley_y, badge_y, badge_fill = 565, 230, tie_hex
    elif scene_name == 'checkout_counter':
        _draw_checkout_scene(draw, w, h)
        finley_y, badge_y, badge_fill = 565, 230, tie_hex
    elif scene_name == 'office_desk':
        _draw_office_scene(draw, w, h)
        finley_y, badge_y, badge_fill = 560, 230, tie_hex
    elif scene_name == 'grocery_aisle':
        _draw_grocery_scene(draw, w, h)
        finley_y, badge_y, badge_fill = 510, 230, '#059669'
    elif scene_name == 'living_room_storm':
        _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash=lightning_flash)
        finley_y, badge_y, badge_fill = 565, 230, loss_hex
    elif scene_name in ('thinking_pause', 'explainer'):
        _draw_explainer_scene(draw, w, h)
        finley_y, badge_y, badge_fill = 510, 230, tie_hex
    else:
        _draw_custom_scene(draw, w, h, scene_name)
        finley_y, badge_y, badge_fill = 515, 230, tie_hex
    bob_y = int(math.sin(frame_idx * 0.45) * 8) if is_speaking else 0
    rig_img = render_finley_rig(
        pose_a=prev_pose or pose_name,
        pose_b=pose_name,
        blend_t=pose_blend,
        is_speaking=is_speaking,
        frame_idx=frame_idx,
    )
    target_h = 800
    target_w = int(rig_img.width * (target_h / rig_img.height))
    resized = rig_img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    fx = (w - target_w) // 2 - (55 if scene_name in ('cafe', 'checkout_counter', 'office_desk') else 0)
    canvas.alpha_composite(resized, (fx, finley_y + bob_y))
    badge_font = _load_font(theme_cfg, 44)
    caption_font = _load_font(theme_cfg, 48)
    max_cap_w = safe['x_max'] - safe['x_min']
    _draw_pill_badge(draw, badge_text, badge_font, w // 2, badge_y, badge_fill)
    _draw_lower_third_caption(draw, caption_text, caption_font, w, max_cap_w, ink_hex)
    clamped_fade = max(0.0, min(1.0, fade_factor))
    if clamped_fade < 1.0:
        overlay = Image.new('RGBA', (w, h), (24, 24, 27, int((1.0 - clamped_fade) * 210)))
        canvas.alpha_composite(overlay)
    motion_frame = _apply_camera_motion(canvas.convert('RGB'), camera_motion, beat_progress, w, h)
    m_draw = ImageDraw.Draw(motion_frame)
    bar_w = int(w * max(0.0, min(1.0, progress_ratio)))
    m_draw.rectangle([(0, 0), (w, 14)], fill=(220, 215, 205))
    m_draw.rectangle([(0, 0), (bar_w, 14)], fill=(37, 99, 235))
    return motion_frame
