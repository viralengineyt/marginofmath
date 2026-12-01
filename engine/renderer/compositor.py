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


def _draw_gradient_backdrop(draw, w, h, top_rgb, bot_rgb):
    for band in range(0, h, 16):
        ratio = min(1.0, band / max(1, h))
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.rectangle([(0, band), (w, band + 16)], fill=(r, g, b, 255))


def _draw_ambient_particles(draw, w, h, frame_idx, color_rgba=(255, 255, 255, 70)):
    for i in range(10):
        px = int(((i * 197 + frame_idx * (1.2 + (i % 3) * 0.4)) % (w - 80)) + 40)
        py = int(((i * 313 - frame_idx * (0.8 + (i % 2) * 0.5)) % 1100) + 180)
        r = 4 + (i % 3) * 2
        draw.ellipse([(px - r, py - r), (px + r, py + r)], fill=color_rgba)


def _draw_cafe_scene(draw, w, h, frame_idx):
    _draw_gradient_backdrop(draw, w, h, (254, 243, 224), (229, 199, 160))
    # Warm pendant light cones
    for lx in (230, 850):
        draw.polygon([(lx - 26, 225), (lx + 26, 225), (lx + 210, 1235), (lx - 210, 1235)], fill=(254, 240, 199, 55))
        draw.line([(lx, 0), (lx, 180)], fill='#292524', width=6)
        draw.pieslice([(lx - 72, 165), (lx + 72, 240)], start=180, end=360, fill='#D97706', outline='#1E1E1E', width=4)
    # Framed chalkboard menu with price math
    draw.rounded_rectangle([(72, 395), (385, 710)], radius=22, fill='#78350F', outline='#1E1E1E', width=5)
    draw.rounded_rectangle([(90, 413), (367, 692)], radius=14, fill='#1C1917')
    draw.line([(125, 475), (325, 475)], fill='#FBBF24', width=8)
    draw.line([(125, 535), (290, 535)], fill='#FDE68A', width=6)
    draw.line([(125, 595), (310, 595)], fill='#38BDF8', width=6)
    draw.line([(125, 650), (260, 650)], fill='#F87171', width=6)
    # Layered wood counter with bevel and grain
    draw.rectangle([(0, 1235), (w, 1272)], fill='#B45309', outline='#1E1E1E', width=4)
    draw.rectangle([(0, 1272), (w, h)], fill='#7C2D12')
    for gy in (1330, 1410, 1510, 1630, 1760):
        draw.line([(0, gy), (w, gy)], fill='#65220D', width=4)
    # Coffee cup + saucer + rising steam
    cup_x, cup_y = 755, 1118
    draw.ellipse([(cup_x - 16, cup_y + 106), (cup_x + 92, cup_y + 128)], fill='#E7E5E4', outline='#1E1E1E', width=3)
    draw.polygon([(cup_x, cup_y), (cup_x + 76, cup_y), (cup_x + 64, cup_y + 115), (cup_x + 12, cup_y + 115)], fill='#FFFFFF', outline='#1E1E1E')
    draw.polygon([(cup_x + 5, cup_y + 36), (cup_x + 71, cup_y + 36), (cup_x + 66, cup_y + 80), (cup_x + 10, cup_y + 80)], fill='#D97706')
    sway = int(math.sin(frame_idx * 0.18) * 10)
    for sx in (cup_x + 22, cup_x + 50):
        draw.arc([(sx - 12 + sway, cup_y - 82), (sx + 12 + sway, cup_y - 22)], start=270, end=90, fill='#78716C', width=4)
    _draw_ambient_particles(draw, w, h, frame_idx, color_rgba=(255, 247, 230, 85))


def _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash):
    top_c = (238, 244, 252) if lightning_flash else (186, 200, 220)
    bot_c = (203, 213, 225) if lightning_flash else (130, 147, 172)
    _draw_gradient_backdrop(draw, w, h, top_c, bot_c)
    sky_fill = '#E2E8F0' if lightning_flash else '#0F172A'
    for wx in (85, 625):
        draw.rectangle([(wx - 10, 410), (wx + 380, 850)], fill='#334155', outline='#0F172A', width=5)
        draw.rectangle([(wx, 420), (wx + 370, 840)], fill=sky_fill, outline='#1E293B', width=8)
        rng = random.Random(frame_idx * 31 + wx)
        for _ in range(22):
            rx = rng.randint(wx + 16, wx + 350)
            ry = rng.randint(435, 800)
            draw.line([(rx, ry), (rx - 12, ry + 32)], fill='#93C5FD', width=3)
        if lightning_flash:
            bolt = [(wx + 195, 435), (wx + 148, 585), (wx + 212, 592), (wx + 142, 785)]
            draw.line(bolt, fill='#FFFFFF', width=12)
        draw.line([(wx + 185, 420), (wx + 185, 840)], fill='#1E293B', width=8)
        draw.line([(wx, 630), (wx + 370, 630)], fill='#1E293B', width=8)
    # Floor + sofa + coffee table + red bill stack
    draw.rectangle([(0, 1260), (w, h)], fill='#475569')
    draw.rounded_rectangle([(115, 955), (965, 1295)], radius=42, fill='#334155', outline='#0F172A', width=6)
    draw.rounded_rectangle([(150, 1130), (930, 1275)], radius=24, fill='#475569', outline='#0F172A', width=4)
    draw.rounded_rectangle([(175, 1345), (905, 1412)], radius=16, fill='#78350F', outline='#0F172A', width=5)
    for stack_idx in range(7):
        bx = 415 + (stack_idx % 2) * 14
        by = 1326 - stack_idx * 10
        draw.rectangle([(bx, by), (bx + 240, by + 18)], fill='#EF4444', outline='#0F172A', width=3)


def _draw_checkout_scene(draw, w, h, frame_idx):
    _draw_gradient_backdrop(draw, w, h, (224, 231, 255), (191, 206, 254))
    # Back wall price board
    draw.rounded_rectangle([(95, 405), (410, 690)], radius=22, fill='#FFFFFF', outline='#1E293B', width=6)
    draw.rounded_rectangle([(125, 435), (380, 505)], radius=12, fill='#2563EB')
    draw.line([(130, 550), (350, 550)], fill='#64748B', width=8)
    draw.line([(130, 605), (310, 605)], fill='#EF4444', width=8)
    # POS terminal with glowing screen & receipt
    draw.rounded_rectangle([(685, 1045), (935, 1260)], radius=22, fill='#1E293B', outline='#0F172A', width=5)
    draw.rectangle([(712, 1072), (908, 1175)], fill='#38BDF8')
    draw.rectangle([(745, 985), (865, 1052)], fill='#FFFFFF', outline='#1E293B', width=3)
    draw.rectangle([(0, 1260), (w, 1295)], fill='#475569', outline='#0F172A', width=4)
    draw.rectangle([(0, 1295), (w, h)], fill='#1E293B')
    _draw_ambient_particles(draw, w, h, frame_idx, color_rgba=(255, 255, 255, 65))


def _draw_office_scene(draw, w, h, frame_idx):
    _draw_gradient_backdrop(draw, w, h, (241, 245, 249), (203, 213, 225))
    # Animated wall bar chart board
    draw.rounded_rectangle([(82, 410), (410, 725)], radius=22, fill='#FFFFFF', outline='#1E293B', width=6)
    pulse = math.sin(frame_idx * 0.14) * 14
    bars = [(135, 580, '#94A3B8'), (205, 520, '#38BDF8'), (275, int(465 - pulse), '#2563EB'), (335, int(545 + pulse * 0.6), '#EF4444')]
    for bx, by, col in bars:
        draw.rounded_rectangle([(bx, by), (bx + 42, 685)], radius=6, fill=col, outline='#1E293B', width=3)
    # Monitor + desk
    draw.rectangle([(810, 1190), (850, 1260)], fill='#334155')
    draw.rounded_rectangle([(685, 1015), (965, 1200)], radius=18, fill='#0F172A', outline='#0F172A', width=5)
    draw.rectangle([(708, 1038), (942, 1172)], fill='#3B82F6')
    draw.rectangle([(0, 1260), (w, 1295)], fill='#92400E', outline='#0F172A', width=4)
    draw.rectangle([(0, 1295), (w, h)], fill='#78350F')


def _draw_grocery_scene(draw, w, h):
    _draw_gradient_backdrop(draw, w, h, (248, 250, 252), (218, 227, 238))
    shelf_colors = ['#2563EB', '#D97706', '#059669', '#EF4444']
    for idx, sy in enumerate((480, 740, 1000, 1260)):
        draw.rectangle([(0, sy), (w, sy + 28)], fill='#475569', outline='#0F172A', width=4)
        for ix in range(45, w - 60, 125):
            col = shelf_colors[(idx + ix // 125) % len(shelf_colors)]
            draw.rounded_rectangle([(ix, sy - 105), (ix + 88, sy - 4)], radius=12, fill=col, outline='#0F172A', width=3)
            draw.rectangle([(ix + 14, sy - 78), (ix + 74, sy - 54)], fill='#FFFFFF')


def _draw_explainer_scene(draw, w, h, frame_idx):
    _draw_gradient_backdrop(draw, w, h, (252, 249, 242), (235, 227, 212))
    for gx in range(0, w + 1, 90):
        draw.line([(gx, 0), (gx, h)], fill='#E6DFD1', width=2)
    for gy in range(0, h + 1, 90):
        draw.line([(0, gy), (w, gy)], fill='#E6DFD1', width=2)
    # Soft spotlight aura + animated comparison card on top-left
    draw.ellipse([(150, 410), (930, 1190)], fill='#F5EFE2')
    draw.rounded_rectangle([(74, 410), (390, 685)], radius=22, fill='#FFFFFF', outline='#1E293B', width=5)
    growth = int(160 + math.sin(frame_idx * 0.12) * 32)
    draw.rounded_rectangle([(108, 460), (108 + growth, 492)], radius=8, fill='#2563EB')
    draw.rounded_rectangle([(108, 525), (275, 557)], radius=8, fill='#64748B')
    draw.rounded_rectangle([(108, 590), (225, 622)], radius=8, fill='#EF4444')


def _draw_custom_scene(draw, w, h, scene_name):
    palettes = [((243, 239, 230), (224, 216, 199)), ((224, 242, 254), (186, 230, 253)), ((236, 253, 245), (167, 243, 208)), ((254, 242, 242), (254, 202, 202))]
    digest = int(hashlib.md5(scene_name.encode('utf-8')).hexdigest(), 16)
    top_c, bot_c = palettes[digest % len(palettes)]
    _draw_gradient_backdrop(draw, w, h, top_c, bot_c)


def _draw_pill_badge(draw, text, font, center_x, top_y, fill_hex):
    if not text:
        return
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 36, 16
    x1 = center_x - (tw // 2) - pad_x
    y1 = top_y
    x2 = center_x + (tw // 2) + pad_x
    y2 = top_y + th + (pad_y * 2)
    draw.rounded_rectangle([(x1 + 5, y1 + 6), (x2 + 5, y2 + 6)], radius=24, fill='#0F172A')
    draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=24, fill=fill_hex, outline='#0F172A', width=4)
    draw.text((x1 + pad_x, y1 + pad_y - 4), text, font=font, fill='#FFFFFF')


def _draw_karaoke_caption(draw, caption_text, word_timings, current_t, font, w, max_width):
    if not caption_text:
        return
    tokens = word_timings if word_timings else [{'word': tok, 'start': -1.0, 'end': -1.0} for tok in caption_text.split()]
    space_w = draw.textbbox((0, 0), ' ', font=font)[2]
    lines: list[list[dict]] = []
    cur_line: list[dict] = []
    cur_w = 0
    for item in tokens:
        wb = draw.textbbox((0, 0), item['word'], font=font)
        ww = wb[2] - wb[0]
        extra = ww if not cur_line else (space_w + ww)
        if cur_w + extra <= max_width:
            cur_line.append({**item, 'w': ww, 'h': wb[3] - wb[1]})
            cur_w += extra
        else:
            if cur_line:
                lines.append(cur_line)
            cur_line = [{**item, 'w': ww, 'h': wb[3] - wb[1]}]
            cur_w = ww
    if cur_line:
        lines.append(cur_line)
    lines = lines[:2]

    y_cursor = 1425
    line_h = 78
    for line in lines:
        total_line_w = sum(tok['w'] for tok in line) + space_w * max(0, len(line) - 1)
        x_cursor = (w - total_line_w) // 2
        for tok in line:
            is_active = tok['start'] <= current_t <= tok['end']
            if is_active:
                pad_x, pad_y = 14, 8
                draw.rounded_rectangle(
                    [(x_cursor - pad_x, y_cursor - pad_y), (x_cursor + tok['w'] + pad_x, y_cursor + tok['h'] + pad_y + 6)],
                    radius=16,
                    fill='#2563EB',
                    outline='#0F172A',
                    width=4,
                )
                draw.text((x_cursor, y_cursor), tok['word'], font=font, fill='#FDE047')
            else:
                draw.text(
                    (x_cursor, y_cursor),
                    tok['word'],
                    font=font,
                    fill='#FFFFFF',
                    stroke_width=6,
                    stroke_fill='#0F172A',
                )
            x_cursor += tok['w'] + space_w
        y_cursor += line_h


def _apply_camera_motion(canvas, motion_name, beat_progress, target_w, target_h):
    p = max(0.0, min(1.0, beat_progress))
    ease = p * p * (3.0 - 2.0 * p)
    cw, ch = canvas.size
    if motion_name == 'zoom_in':
        zoom = 1.0 + 0.12 * ease
        pan_x, pan_y = 0.0, -0.02 * ease
    elif motion_name == 'zoom_out':
        zoom = 1.12 - 0.12 * ease
        pan_x, pan_y = 0.0, 0.01 * (1.0 - ease)
    elif motion_name == 'pan_left':
        zoom = 1.09
        pan_x, pan_y = 0.035 * (1.0 - 2.0 * ease), 0.0
    elif motion_name == 'pan_right':
        zoom = 1.09
        pan_x, pan_y = -0.035 * (1.0 - 2.0 * ease), 0.0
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


def render_frame(theme_cfg, scene_name, pose_name, badge_text, caption_text, progress_ratio, is_speaking, frame_idx, fade_factor=1.0, camera_motion='zoom_in', beat_progress=0.0, prev_pose=None, pose_blend=1.0, word_timings=None, current_t=0.0):
    w, h = theme_cfg['visuals']['resolution']
    bg_hex = theme_cfg['visuals']['background_hex']
    tie_hex = theme_cfg['visuals']['accent_tie_hex']
    loss_hex = theme_cfg['visuals']['loss_hex']
    safe = theme_cfg['visuals']['safe_zone']
    canvas = Image.new('RGBA', (w, h), bg_hex)
    draw = ImageDraw.Draw(canvas, 'RGBA')
    lightning_flash = scene_name == 'living_room_storm' and ((frame_idx % 45) in (10, 11, 14))
    if scene_name == 'cafe':
        _draw_cafe_scene(draw, w, h, frame_idx)
        finley_y, badge_y, badge_fill = 565, 225, tie_hex
    elif scene_name == 'checkout_counter':
        _draw_checkout_scene(draw, w, h, frame_idx)
        finley_y, badge_y, badge_fill = 565, 225, tie_hex
    elif scene_name == 'office_desk':
        _draw_office_scene(draw, w, h, frame_idx)
        finley_y, badge_y, badge_fill = 560, 225, tie_hex
    elif scene_name == 'grocery_aisle':
        _draw_grocery_scene(draw, w, h)
        finley_y, badge_y, badge_fill = 515, 225, '#059669'
    elif scene_name == 'living_room_storm':
        _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash=lightning_flash)
        finley_y, badge_y, badge_fill = 565, 225, loss_hex
    elif scene_name in ('thinking_pause', 'explainer'):
        _draw_explainer_scene(draw, w, h, frame_idx)
        finley_y, badge_y, badge_fill = 515, 225, tie_hex
    else:
        _draw_custom_scene(draw, w, h, scene_name)
        finley_y, badge_y, badge_fill = 515, 225, tie_hex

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
    # Ground shadow beneath Finley's shoes
    shadow_y = finley_y + 640
    draw.ellipse([(fx + target_w // 2 - 115, shadow_y), (fx + target_w // 2 + 115, shadow_y + 28)], fill=(15, 23, 42, 65))
    canvas.alpha_composite(resized, (fx, finley_y + bob_y))

    badge_font = _load_font(theme_cfg, 44)
    caption_font = _load_font(theme_cfg, 56)
    max_cap_w = safe['x_max'] - safe['x_min']
    _draw_pill_badge(draw, badge_text, badge_font, w // 2, badge_y, badge_fill)
    _draw_karaoke_caption(draw, caption_text, word_timings, current_t, caption_font, w, max_cap_w)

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
