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


def _draw_bright_backdrop(draw, w, h, top_rgb, bot_rgb):
    for band in range(0, h, 16):
        ratio = min(1.0, band / max(1, h))
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.rectangle([(0, band), (w, band + 16)], fill=(r, g, b, 255))


def _draw_data_chart_card(draw, font, frame_idx, x1=70, y1=365, x2=435, y2=695, mode='bars'):
    # Crisp white card with bold dark frame so Finley can turn and explain data clearly
    draw.rounded_rectangle([(x1 + 6, y1 + 8), (x2 + 6, y2 + 8)], radius=24, fill=(15, 23, 42, 75))
    draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=24, fill='#FFFFFF', outline='#0F172A', width=6)
    draw.rounded_rectangle([(x1 + 18, y1 + 16), (x2 - 18, y1 + 64)], radius=12, fill='#2563EB')
    draw.text((x1 + 32, y1 + 24), 'MONEY MATH', font=font, fill='#FFFFFF')
    if mode == 'trend':
        pts = [
            (x1 + 42, y2 - 75),
            (x1 + 125, y2 - 115),
            (x1 + 205, y2 - 165),
            (x1 + 315, y1 + 115 + int(math.sin(frame_idx * 0.14) * 18)),
        ]
        draw.line(pts, fill='#EF4444', width=10)
        for px, py in pts:
            draw.ellipse([(px - 9, py - 9), (px + 9, py + 9)], fill='#EF4444', outline='#0F172A', width=3)
    else:
        pulse = math.sin(frame_idx * 0.16) * 20
        bars = [
            (x1 + 48, y2 - 135, '#38BDF8', '$100'),
            (x1 + 148, y2 - 205 - int(pulse * 0.4), '#22C55E', '$250'),
            (x1 + 248, y1 + 105 + int(pulse), '#EF4444', '$600'),
        ]
        for bx, by, col, lbl in bars:
            draw.rounded_rectangle([(bx, by), (bx + 66, y2 - 48)], radius=10, fill=col, outline='#0F172A', width=4)
            draw.text((bx + 6, y2 - 42), lbl, font=font, fill='#0F172A')


def _draw_cafe_scene(draw, w, h, frame_idx, chart_font):
    _draw_bright_backdrop(draw, w, h, (255, 251, 235), (253, 230, 138))
    _draw_data_chart_card(draw, chart_font, frame_idx, mode='bars')
    draw.rectangle([(0, 1235), (w, 1272)], fill='#F59E0B', outline='#0F172A', width=5)
    draw.rectangle([(0, 1272), (w, h)], fill='#D97706')
    cup_x, cup_y = 770, 1118
    draw.polygon([(cup_x, cup_y), (cup_x + 82, cup_y), (cup_x + 68, cup_y + 115), (cup_x + 14, cup_y + 115)], fill='#FFFFFF', outline='#0F172A')
    draw.polygon([(cup_x + 6, cup_y + 34), (cup_x + 76, cup_y + 34), (cup_x + 70, cup_y + 82), (cup_x + 12, cup_y + 82)], fill='#EA580C')


def _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash, chart_font):
    top_c = (254, 249, 195) if lightning_flash else (219, 234, 254)
    bot_c = (254, 202, 202) if lightning_flash else (191, 219, 254)
    _draw_bright_backdrop(draw, w, h, top_c, bot_c)
    _draw_data_chart_card(draw, chart_font, frame_idx, mode='trend')
    for wx in (640,):
        draw.rectangle([(wx, 390), (wx + 350, 790)], fill='#FFFFFF', outline='#0F172A', width=6)
        rng = random.Random(frame_idx * 29 + wx)
        for _ in range(16):
            rx = rng.randint(wx + 24, wx + 320)
            ry = rng.randint(410, 750)
            draw.line([(rx, ry), (rx - 10, ry + 28)], fill='#2563EB', width=4)
    draw.rectangle([(0, 1265), (w, h)], fill='#93C5FD')
    draw.rounded_rectangle([(135, 980), (945, 1295)], radius=40, fill='#60A5FA', outline='#0F172A', width=5)


def _draw_checkout_scene(draw, w, h, frame_idx, chart_font):
    _draw_bright_backdrop(draw, w, h, (224, 242, 254), (165, 243, 252))
    _draw_data_chart_card(draw, chart_font, frame_idx, mode='bars')
    draw.rounded_rectangle([(700, 1045), (945, 1260)], radius=22, fill='#0284C7', outline='#0F172A', width=5)
    draw.rectangle([(726, 1072), (919, 1175)], fill='#FEF08A')
    draw.rectangle([(0, 1260), (w, h)], fill='#38BDF8')


def _draw_office_scene(draw, w, h, frame_idx, chart_font):
    _draw_bright_backdrop(draw, w, h, (240, 253, 244), (187, 247, 208))
    _draw_data_chart_card(draw, chart_font, frame_idx, mode='bars')
    draw.rounded_rectangle([(695, 1015), (965, 1200)], radius=18, fill='#16A34A', outline='#0F172A', width=5)
    draw.rectangle([(718, 1038), (942, 1172)], fill='#DCFCE7')
    draw.rectangle([(0, 1260), (w, h)], fill='#4ADE80')


def _draw_grocery_scene(draw, w, h):
    _draw_bright_backdrop(draw, w, h, (255, 255, 255), (224, 242, 254))
    shelf_colors = ['#2563EB', '#F59E0B', '#16A34A', '#EF4444']
    for idx, sy in enumerate((480, 740, 1000, 1260)):
        draw.rectangle([(0, sy), (w, sy + 28)], fill='#1E293B', outline='#0F172A', width=4)
        for ix in range(45, w - 60, 125):
            col = shelf_colors[(idx + ix // 125) % len(shelf_colors)]
            draw.rounded_rectangle([(ix, sy - 105), (ix + 88, sy - 4)], radius=12, fill=col, outline='#0F172A', width=4)
            draw.rectangle([(ix + 14, sy - 78), (ix + 74, sy - 54)], fill='#FEF08A')


def _draw_explainer_scene(draw, w, h, frame_idx, chart_font):
    _draw_bright_backdrop(draw, w, h, (255, 255, 255), (240, 249, 255))
    for gx in range(0, w + 1, 96):
        draw.line([(gx, 0), (gx, h)], fill='#E0F2FE', width=3)
    for gy in range(0, h + 1, 96):
        draw.line([(0, gy), (w, gy)], fill='#E0F2FE', width=3)
    _draw_data_chart_card(draw, chart_font, frame_idx, mode='trend')


def _draw_custom_scene(draw, w, h, scene_name):
    palettes = [((254, 249, 195), (254, 215, 170)), ((224, 242, 254), (165, 243, 252)), ((220, 252, 231), (134, 239, 172)), ((254, 226, 226), (254, 202, 202))]
    digest = int(hashlib.md5(scene_name.encode('utf-8')).hexdigest(), 16)
    top_c, bot_c = palettes[digest % len(palettes)]
    _draw_bright_backdrop(draw, w, h, top_c, bot_c)


def _draw_pill_badge(draw, text, font, center_x, top_y, fill_hex):
    if not text:
        return
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 34, 14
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

    y_cursor = 1415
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
        zoom = 1.0 + 0.10 * ease
        pan_x, pan_y = 0.0, -0.015 * ease
    elif motion_name == 'zoom_out':
        zoom = 1.10 - 0.10 * ease
        pan_x, pan_y = 0.0, 0.01 * (1.0 - ease)
    elif motion_name == 'pan_left':
        zoom = 1.08
        pan_x, pan_y = 0.03 * (1.0 - 2.0 * ease), 0.0
    elif motion_name == 'pan_right':
        zoom = 1.08
        pan_x, pan_y = -0.03 * (1.0 - 2.0 * ease), 0.0
    else:
        zoom = 1.03 + 0.025 * math.sin(ease * math.pi)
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
    chart_font = _load_font(theme_cfg, 30)
    lightning_flash = scene_name == 'living_room_storm' and ((frame_idx % 45) in (10, 11, 14))
    if scene_name == 'cafe':
        _draw_cafe_scene(draw, w, h, frame_idx, chart_font)
        finley_y, badge_y, badge_fill = 555, 210, tie_hex
    elif scene_name == 'checkout_counter':
        _draw_checkout_scene(draw, w, h, frame_idx, chart_font)
        finley_y, badge_y, badge_fill = 555, 210, tie_hex
    elif scene_name == 'office_desk':
        _draw_office_scene(draw, w, h, frame_idx, chart_font)
        finley_y, badge_y, badge_fill = 555, 210, tie_hex
    elif scene_name == 'grocery_aisle':
        _draw_grocery_scene(draw, w, h)
        finley_y, badge_y, badge_fill = 515, 210, '#16A34A'
    elif scene_name == 'living_room_storm':
        _draw_living_room_storm_scene(draw, w, h, frame_idx, lightning_flash=lightning_flash, chart_font=chart_font)
        finley_y, badge_y, badge_fill = 555, 210, loss_hex
    elif scene_name in ('thinking_pause', 'explainer'):
        _draw_explainer_scene(draw, w, h, frame_idx, chart_font)
        finley_y, badge_y, badge_fill = 520, 210, tie_hex
    else:
        _draw_custom_scene(draw, w, h, scene_name)
        finley_y, badge_y, badge_fill = 520, 210, tie_hex

    bob_y = int(math.sin(frame_idx * 0.45) * 6) if is_speaking else 0
    rig_img = render_finley_rig(
        pose_a=prev_pose or pose_name,
        pose_b=pose_name,
        blend_t=pose_blend,
        is_speaking=is_speaking,
        frame_idx=frame_idx,
    )
    target_h = 780
    target_w = int(rig_img.width * (target_h / rig_img.height))
    resized = rig_img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    fx = (w - target_w) // 2 + 85
    shadow_y = finley_y + 675
    draw.ellipse([(fx + target_w // 2 - 110, shadow_y), (fx + target_w // 2 + 110, shadow_y + 24)], fill=(15, 23, 42, 55))
    canvas.alpha_composite(resized, (fx, finley_y + bob_y))

    badge_font = _load_font(theme_cfg, 50)
    caption_font = _load_font(theme_cfg, 60)
    max_cap_w = safe['x_max'] - safe['x_min']
    _draw_pill_badge(draw, badge_text, badge_font, w // 2, badge_y, badge_fill)
    _draw_karaoke_caption(draw, caption_text, word_timings, current_t, caption_font, w, max_cap_w)

    clamped_fade = max(0.0, min(1.0, fade_factor))
    if clamped_fade < 1.0:
        overlay = Image.new('RGBA', (w, h), (24, 24, 27, int((1.0 - clamped_fade) * 180)))
        canvas.alpha_composite(overlay)
    motion_frame = _apply_camera_motion(canvas.convert('RGB'), camera_motion, beat_progress, w, h)
    m_draw = ImageDraw.Draw(motion_frame)
    bar_w = int(w * max(0.0, min(1.0, progress_ratio)))
    m_draw.rectangle([(0, 0), (w, 14)], fill=(226, 232, 240))
    m_draw.rectangle([(0, 0), (bar_w, 14)], fill=(37, 99, 235))
    return motion_frame
