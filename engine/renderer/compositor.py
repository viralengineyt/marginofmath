import hashlib
import random
import re

from PIL import Image, ImageDraw

from engine.renderer.design_tokens import (
    PALETTE,
    cubic_bezier_ease,
    draw_editorial_plate,
    draw_tracked_text,
    fit_font,
    load_mono_font,
    load_sans_font,
    surface_tokens,
    tracked_text_length,
)
from engine.renderer.finley_rig import render_finley_rig


def _draw_slate_backdrop(draw, w, h, top_rgb=(22, 32, 42), bot_rgb=(30, 44, 58)):
    for band in range(0, h, 16):
        ratio = min(1.0, band / max(1, h))
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.rectangle([(0, band), (w, band + 16)], fill=(r, g, b, 255))


def _draw_studio_glow(draw, cx, cy, rx=340, ry=420):
    for step in range(6, 0, -1):
        frac = step / 6.0
        alpha = round(16 * (1.0 - frac * 0.7))
        draw.ellipse(
            (cx - rx * frac, cy - ry * frac, cx + rx * frac, cy + ry * frac),
            fill=(42, 140, 130, alpha),
        )


def _draw_cafe_scene(draw, w, h):
    _draw_slate_backdrop(draw, w, h, (20, 22, 26), (32, 30, 29))
    draw.ellipse((680, 220, 1020, 560), fill=(245, 158, 11, 18))
    draw.rectangle([(0, 1235), (w, 1270)], fill='#3A3128', outline='#52463A', width=3)
    draw.rectangle([(0, 1270), (w, h)], fill='#231E1A')
    cup_x, cup_y = 770, 1118
    draw.polygon([(cup_x, cup_y), (cup_x + 82, cup_y), (cup_x + 68, cup_y + 115), (cup_x + 14, cup_y + 115)],
                 fill='#FAF7F0', outline='#101216')
    draw.polygon([(cup_x + 6, cup_y + 34), (cup_x + 76, cup_y + 34), (cup_x + 70, cup_y + 82), (cup_x + 12, cup_y + 82)],
                 fill='#D97706')


def _draw_living_room_storm_scene(draw, w, h, frame_idx):
    _draw_slate_backdrop(draw, w, h, (18, 22, 29), (24, 32, 46))
    for wx in (640,):
        draw.rectangle([(wx, 390), (wx + 350, 790)], fill='#1A2332', outline='#3B4758', width=6)
        rng = random.Random(wx)
        for _ in range(16):
            rx = rng.randint(wx + 24, wx + 320)
            ry = 410 + (rng.randrange(340) + frame_idx * 10) % 340
            draw.line([(rx, ry), (rx - 10, ry + 28)], fill='#60A5FA', width=4)
    draw.rectangle([(0, 1090), (w, h)], fill='#1A2029')
    draw.rounded_rectangle([(650, 876), (1025, 1070)], radius=32, fill='#252E3D', outline='#3B4758', width=4)
    draw.rounded_rectangle([(615, 963), (1045, 1085)], radius=24, fill='#2E394B', outline='#3B4758', width=4)
    draw.line([(660, 1025), (1010, 1025)], fill='#475569', width=4)


def _draw_checkout_scene(draw, w, h):
    _draw_slate_backdrop(draw, w, h, (20, 22, 25), (29, 34, 42))
    draw.rounded_rectangle([(700, 1045), (945, 1260)], radius=22, fill='#1E3A8A', outline='#3B82F6', width=4)
    draw.rectangle([(726, 1072), (919, 1175)], fill='#111827', outline='#323842', width=2)
    draw.line([(745, 1105), (898, 1105)], fill='#4ADE80', width=4)
    draw.line([(745, 1138), (855, 1138)], fill='#93C5FD', width=4)
    draw.rectangle([(0, 1260), (w, h)], fill='#23272F')


def _draw_office_scene(draw, w, h):
    _draw_slate_backdrop(draw, w, h, (19, 23, 25), (25, 34, 34))
    draw.rectangle([(0, 1050), (w, h)], fill='#1B2326')
    draw.rectangle([(730, 1005), (750, 1160)], fill='#374151')
    draw.rectangle([(971, 1005), (991, 1160)], fill='#374151')
    draw.rounded_rectangle([(710, 986), (1012, 1012)], radius=8, fill='#334155', outline='#475569', width=3)
    draw.rounded_rectangle([(764, 876), (955, 983)], radius=12, fill='#1D2025', outline='#475569', width=4)
    draw.rounded_rectangle([(774, 886), (945, 973)], radius=7, fill='#0F172A')


def _draw_grocery_scene(draw, w, h):
    _draw_slate_backdrop(draw, w, h, (20, 22, 25), (28, 32, 38))
    packs = [('#2A3642', '#475569'), ('#3B332B', '#6B5A48'), ('#273632', '#48635A')]
    for row, shelf in enumerate((620, 910, 1200)):
        for column, x in enumerate((95, 223, 364, 623, 767, 905)):
            fill, edge = packs[(column + row) % len(packs)]
            pack_w = 76 + 10 * ((column + 2 * row) % 3)
            top = shelf - 98 - 13 * ((column + row) % 3)
            draw.rounded_rectangle((x, top, x + pack_w, shelf + 1), radius=10, fill=fill, outline=edge, width=2)
            draw.rectangle((x + 2, top + 15, x + pack_w - 2, top + 24), fill=edge)
            draw.rounded_rectangle((x + 12, top + 43, x + pack_w - 12, top + 76), radius=4, fill='#1D2025')
            draw.line((x + 19, top + 56, x + pack_w - 19, top + 56), fill='#64748B', width=2)
        draw.rectangle((0, shelf, w, shelf + 14), fill='#2D333D')
        draw.rectangle((0, shelf + 14, w, shelf + 21), fill='#20242B')


def _draw_explainer_scene(draw, w, h):
    _draw_slate_backdrop(draw, w, h, PALETTE['bg_top'], PALETTE['bg_bot'])
    for gx in range(120, w, 140):
        draw.line([(gx, 220), (gx, 1340)], fill=(250, 247, 240, 10), width=2)
    for gy in range(280, 1320, 140):
        draw.line([(60, gy), (w - 60, gy)], fill=(250, 247, 240, 10), width=2)


def _draw_custom_scene(draw, w, h, scene_name):
    palettes = [((20, 22, 28), (30, 35, 48)), ((22, 21, 26), (35, 31, 38)), ((19, 24, 24), (26, 38, 36))]
    digest = int(hashlib.md5(scene_name.encode('utf-8')).hexdigest(), 16)
    top_c, bot_c = palettes[digest % len(palettes)]
    _draw_slate_backdrop(draw, w, h, top_c, bot_c)


def _draw_headline(draw, theme_cfg, text, bounds, y, is_hook, micro_tag=None):
    left, right = bounds
    center = (left + right) // 2
    max_width = right - left - 72
    tokens = surface_tokens('dark')

    if text and not is_hook:
        upper = text.upper()
        font = fit_font(draw, theme_cfg, upper, 34, max_width - 40)
        half = round(tracked_text_length(draw, upper, font, tracking=0.05) / 2) + 32
        draw_editorial_plate(draw, (center - half, y, center + half, y + 66),
                             surface='dark', radius=18, accent_bar=PALETTE['gold'])
        draw_tracked_text(draw, (center, y + 36), upper, font, tokens['number'],
                          tracking=0.05, anchor='mm', uppercase=True)
        if micro_tag:
            # Keep 28 px vertical gap (within 24-36 px spec) between stacked pills.
            _draw_micro_pill(draw, theme_cfg, micro_tag, center, y + 66 + 28)
        return

    if not text:
        if micro_tag:
            _draw_micro_pill(draw, theme_cfg, micro_tag, center, y + 18)
        return

    words = text.split()
    font = load_sans_font(theme_cfg, 68)
    lines = [text]
    if draw.textlength(text, font=font) > max_width and len(words) > 1:
        pairs = [(' '.join(words[:i]), ' '.join(words[i:])) for i in range(1, len(words))]
        lines = min(pairs, key=lambda pair: max(draw.textlength(line, font=font) for line in pair))
    widest = max(lines, key=lambda line: draw.textlength(line, font=font))
    font = fit_font(draw, theme_cfg, widest, 68 if len(lines) == 1 else 60, max_width)
    draw.rounded_rectangle((center - 36, y, center + 36, y + 6), radius=3, fill=PALETTE['gold'])
    for i, line in enumerate(lines):
        draw.text((center, y + 54 + i * 64), line, font=font, fill=tokens['text'], anchor='mm')


def _draw_micro_pill(draw, theme_cfg, micro_tag, center, top_y):
    label, tone = micro_tag
    upper = label.upper()
    edge = PALETTE['loss'] if tone == 'loss' else PALETTE['teal'] if tone in ('gain', 'teal', 'cobalt') else PALETTE['gold']
    font = load_sans_font(theme_cfg, 24)
    half = round(tracked_text_length(draw, upper, font, tracking=0.05) / 2) + 32
    draw_editorial_plate(draw, (center - half, top_y, center + half, top_y + 44),
                         surface='dark', radius=22)
    draw.rounded_rectangle((center - half, top_y, center + half, top_y + 44),
                           radius=22, outline=edge, width=2)
    draw.ellipse((center - half + 14, top_y + 16, center - half + 26, top_y + 28), fill=edge)
    draw_tracked_text(draw, (center + 8, top_y + 22), upper, font, PALETTE['ink'],
                      tracking=0.05, anchor='mm', uppercase=True)


def _numeric_value(text: str) -> float | None:
    cleaned = re.sub(r'[^0-9.\-]', '', str(text))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _draw_bag_choice(draw, theme_cfg, offers, worked, bounds, elapsed, span, role):
    left, right = bounds
    width = (right - left - 24) // 2
    light = surface_tokens('light')
    dark = surface_tokens('dark')
    for index, offer in enumerate(offers):
        x = left + index * (width + 24)
        mid = x + width // 2
        active = index == worked - 1 and role == 'revelation'
        lift = cubic_bezier_ease((elapsed - .08) / .34) if active else 0.0
        top = 835 - round(16 * lift)
        grams, price = offer['grams'], offer['price']
        portions = grams // 100
        cheaper = price / grams < offers[1 - index]['price'] / offers[1 - index]['grams']
        edge = PALETTE['teal_on_light'] if index == 0 else PALETTE['parchment_border']
        draw_editorial_plate(draw, (x, top, x + width, 1220), surface='light', radius=20, accent_bar=edge)
        panel_y = top + 40
        draw.rounded_rectangle((x + 20, panel_y, x + width - 20, 1030), radius=14,
                               fill=light['bg_alt'], outline=light['border'], width=2)
        draw_tracked_text(draw, (mid, panel_y + 36), f'{grams} G PACK',
                          fit_font(draw, theme_cfg, f'{grams} G PACK', 30, width - 64),
                          light['accent'], tracking=0.05, anchor='mm', uppercase=True)
        price_size = 84 if role == 'escalation' and index == 1 else 68
        draw.text((mid, 976), f'${price}', font=load_mono_font(theme_cfg, price_size),
                  fill=light['text'], anchor='mm')
        if index < worked and (not active or elapsed >= min(.36, span * .1)):
            box_edge = dark['gain'] if cheaper else dark['loss']
            draw.rounded_rectangle((x + 14, 1042, x + width - 14, 1208), radius=14,
                                   fill=dark['bg'], outline=box_edge, width=2)
            for y, text, size in [(1072, f'{portions} x 100 g', 36),
                                  (1126, f'${price} / {portions} = ${price / portions:.2f}', 44),
                                  (1178, 'PER 100 G', 26)]:
                if active and y >= 1126 and elapsed < span * .45:
                    continue
                if y == 1178:
                    color = dark['gain'] if cheaper else dark['loss']
                    draw_tracked_text(draw, (mid, y), text, load_sans_font(theme_cfg, size), color,
                                      tracking=0.05, anchor='mm', uppercase=True)
                else:
                    color = dark['number'] if y == 1126 else dark['text']
                    draw.text((mid, y), text, font=fit_font(draw, theme_cfg, text, size, width - 48, mono=True),
                              fill=color, anchor='mm')


def _draw_comparison(draw, theme_cfg, chart, bounds, elapsed=0.):
    left, right = bounds
    width = min(410, (right - left) // 2)
    x = left if chart['side'] == 'left' else right - width
    y = 493

    if receipt := chart.get('receipt'):
        inner_left, inner_right = x + 24, x + width - 24
        bottom = y + 104 + 74 * len(receipt)
        # Warm parchment receipt with high-contrast dark slate ink, gold-amber numbers, and deep teal accents.
        light = draw_editorial_plate(draw, (x, y, x + width, bottom), surface='light',
                                     radius=18, accent_bar=PALETTE['teal_on_light'])
        title = chart.get('title', 'Receipt breakdown').upper()
        draw_tracked_text(draw, (inner_left, y + 48), title,
                          fit_font(draw, theme_cfg, title, 28, width - 56),
                          light['text'], tracking=0.05, anchor='lm', uppercase=True)
        for index, row in enumerate(receipt):
            age = elapsed - index * 0.22
            if age < 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            row_y = y + 102 + index * 74 + round(14 * (1.0 - u))
            if index == 2:
                for dash in range(inner_left, inner_right - 7, 15):
                    draw.line((dash, row_y - 18, dash + 7, row_y - 18), fill=light['border'], width=2)
            label_font = fit_font(draw, theme_cfg, row['label'], 28, width * 0.56)
            val_color = light['accent'] if index >= 2 else light['number']
            draw.text((inner_left, row_y + 13), row['label'], font=label_font, fill=light['muted'], anchor='lm')
            draw.text((inner_right, row_y + 13), row['value'],
                      font=fit_font(draw, theme_cfg, row['value'], 38, width * 0.40, mono=True),
                      fill=val_color, anchor='rm')
        return

    dark = surface_tokens('dark')
    if steps := chart.get('equations'):
        mid = (left + right) // 2
        u_card = cubic_bezier_ease(elapsed / 0.30)
        card_y = 930 + round(16 * (1.0 - u_card))
        draw_editorial_plate(draw, (left, card_y, right, card_y + 296), surface='dark',
                             radius=22, accent_bar=PALETTE['gold'])
        title = chart['title'].upper()
        draw_tracked_text(draw, (mid, card_y + 44), title,
                          fit_font(draw, theme_cfg, title, 30, right - left - 64),
                          dark['number'], tracking=0.05, anchor='mm', uppercase=True)
        nums = [_numeric_value(r['value']) for r in chart['rows']]
        max_num = max((abs(n) for n in nums if n is not None), default=1.0) or 1.0
        for i, (row, equation) in enumerate(zip(chart['rows'], steps)):
            cx = left + (right - left) * (2 * i + 1) // 4
            row_u = cubic_bezier_ease((elapsed - 0.10 * i) / 0.28)
            dy = round(10 * (1.0 - row_u))
            draw_tracked_text(draw, (cx, card_y + 98 + dy), row['label'].upper(),
                              fit_font(draw, theme_cfg, row['label'].upper(), 28, mid - left - 44),
                              dark['text'], tracking=0.04, anchor='mm', uppercase=True)
            if elapsed >= 0.16 * i:
                draw.text((cx, card_y + 150 + dy), equation,
                          font=fit_font(draw, theme_cfg, equation, 38, mid - left - 36, mono=True),
                          fill=dark['muted'], anchor='mm')
            if elapsed >= 0.42 + 0.16 * i:
                is_higher = len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1] and nums[i] > nums[1 - i]
                val_col = dark['loss'] if is_higher else dark['gain'] if (len(nums) == 2 and nums[0] != nums[1]) else dark['number']
                draw.text((cx, card_y + 212), row['value'],
                          font=fit_font(draw, theme_cfg, row['value'], 50, mid - left - 30, mono=True),
                          fill=val_col, anchor='mm')
                # Clean proportional comparison bar callout
                bar_w = mid - left - 68
                bar_x0 = cx - bar_w // 2
                draw.rounded_rectangle((bar_x0, card_y + 252, bar_x0 + bar_w, card_y + 264),
                                       radius=6, fill=PALETTE['bg'])
                if nums[i] is not None:
                    fill_w = max(16, round(bar_w * min(1.0, abs(nums[i]) / max_num)))
                    draw.rounded_rectangle((bar_x0, card_y + 252, bar_x0 + fill_w, card_y + 264),
                                           radius=6, fill=val_col)
        draw.line((mid, card_y + 82, mid, card_y + 270), fill=dark['border'], width=2)
        return

    u_card = cubic_bezier_ease(elapsed / 0.28)
    card_y = y + round(14 * (1.0 - u_card))
    draw_editorial_plate(draw, (x, card_y, x + width, card_y + 344), surface='dark',
                         radius=22, accent_bar=PALETTE['teal'])
    inner_left, inner_right = x + 24, x + width - 24
    title = chart['title'].upper()
    draw_tracked_text(draw, (inner_left, card_y + 48), title,
                      fit_font(draw, theme_cfg, title, 28, inner_right - inner_left - 16),
                      dark['number'], tracking=0.05, anchor='lm', uppercase=True)
    nums = [_numeric_value(r['value']) for r in chart['rows']]
    max_num = max((abs(n) for n in nums if n is not None), default=1.0) or 1.0
    for index, row in enumerate(chart['rows']):
        age = elapsed - index * 0.20
        if age < 0:
            continue
        row_u = cubic_bezier_ease(age / 0.26)
        row_y = card_y + 94 + index * 114 + round(10 * (1.0 - row_u))
        draw.line((inner_left, row_y, inner_right, row_y), fill=dark['border'], width=2)
        label, value = row['label'], row['value']
        val_col = dark['number']
        if len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1]:
            val_col = dark['loss'] if nums[index] > nums[1 - index] else dark['gain']
        draw.text((inner_left, row_y + 44), label,
                  font=fit_font(draw, theme_cfg, label, 28, width * 0.48 - 22),
                  fill=dark['muted'], anchor='lm')
        draw.text((inner_right, row_y + 44), value,
                  font=fit_font(draw, theme_cfg, value, 50, width * 0.52 - 36, mono=True),
                  fill=val_col, anchor='rm')
        if nums[index] is not None:
            bar_w = inner_right - inner_left
            fill_w = max(18, round(bar_w * min(1.0, abs(nums[index]) / max_num)))
            draw.rounded_rectangle((inner_left, row_y + 84, inner_right, row_y + 94), radius=5, fill=PALETTE['bg'])
            draw.rounded_rectangle((inner_left, row_y + 84, inner_left + fill_w, row_y + 94), radius=5, fill=val_col)


def _draw_karaoke_caption(draw, theme_cfg, text, timings, t, bounds, y):
    if not text:
        return
    left, right = bounds
    center = (left + right) / 2
    max_width = right - left - 64
    tokens = [timing['word'] for timing in timings] if timings else text.split()
    base_font = load_sans_font(theme_cfg, 52)
    widest = max(tokens, key=lambda word: draw.textlength(word, font=base_font))
    font = fit_font(draw, theme_cfg, widest, 52, max_width)
    gap = 16
    lines = [[]]
    widths = [0.0]
    for index, word in enumerate(tokens):
        width = draw.textlength(word, font=font)
        if lines[-1] and widths[-1] + gap + width > max_width:
            lines.append([])
            widths.append(0.0)
        widths[-1] += width + (gap if lines[-1] else 0)
        lines[-1].append((index, word, width))

    visible = []
    line_height = 68
    top = y - (len(lines) - 1) * line_height
    for line_index, (line, line_width) in enumerate(zip(lines, widths)):
        x = center - line_width / 2
        baseline = top + line_index * line_height + 44
        for index, word, width in line:
            timing = timings[index] if timings and index < len(timings) else None
            if timing is None or t >= timing['start']:
                visible.append((word, width, x, baseline, timing))
            x += width + gap
    if not visible:
        return

    plate_box = (
        round(min(word[2] for word in visible) - 28),
        round(visible[0][3] - 54),
        round(max(word[2] + word[1] for word in visible) + 28),
        round(visible[-1][3] + 22),
    )
    draw_editorial_plate(draw, plate_box, surface='dark', radius=20)
    plate_rgb = (29, 42, 54)
    ivory_rgb = (244, 241, 234)
    gold_rgb = (224, 169, 56)
    for word, width, x, baseline, timing in visible:
        active = timing and t < timing['end']
        age = t - timing['start'] if timing else 1.0
        eased = cubic_bezier_ease(age / 0.14)
        target = gold_rgb if active else ivory_rgb
        color = tuple(round(a + (b - a) * (0.85 + 0.15 * eased)) for a, b in zip(plate_rgb, target))
        draw.text((x, baseline + (1.0 - eased) * 5), word, font=font, fill=color, anchor='ls')


def _apply_camera_motion(canvas, motion_name, beat_progress, target_w, target_h):
    ease = cubic_bezier_ease(beat_progress)
    if motion_name == 'steady':
        return canvas
    if motion_name == 'zoom_in':
        zoom, bias = 1.0 + 0.045 * ease, 0.5
    elif motion_name == 'zoom_out':
        zoom, bias = 1.045 - 0.045 * ease, 0.5
    else:
        zoom = 1.045
        bias = ease if motion_name == 'pan_right' else 1.0 - ease
    crop_w, crop_h = round(target_w / zoom), round(target_h / zoom)
    left = round((target_w - crop_w) * bias)
    top = (target_h - crop_h) // 2
    return canvas.resize((target_w, target_h), Image.Resampling.BICUBIC,
                         box=(left, top, left + crop_w, top + crop_h))


def render_frame(theme_cfg, scene_name, pose_name, badge_text, caption_text, is_speaking, frame_idx,
                 camera_motion='steady', beat_progress=0.0, prev_pose=None, pose_blend=1.0,
                 word_timings=None, current_t=0.0, is_hook=False, chart=None, pose_elapsed=0.0,
                 previous_pose_elapsed=0.0, speech_energy=None, bag_offers=None, worked_bags=0,
                 choices=None, shot_role=None, shot_time=0., shot_span=1., micro_tag=None):
    visuals = theme_cfg['visuals']
    w, h = visuals['resolution']
    safe = visuals['safe_zone']
    bounds = (safe['x_min'], safe['x_max'])
    center = sum(bounds) // 2
    canvas = Image.new('RGBA', (w, h), visuals['background_hex'])
    draw = ImageDraw.Draw(canvas, 'RGBA')
    if scene_name == 'cafe':
        _draw_cafe_scene(draw, w, h)
    elif scene_name == 'checkout_counter':
        _draw_checkout_scene(draw, w, h)
    elif scene_name == 'apartment_tour':
        _draw_slate_backdrop(draw, w, h, (20, 22, 26), (30, 34, 42))
        draw.rectangle((610, 310, 980, 900), fill='#1C2430', outline='#3B4758', width=10)
        draw.line((795, 310, 795, 900), fill='#3B4758', width=6)
        draw.polygon([(610, 900), (980, 900), (480, 1190), (80, 1190)], fill=(245, 158, 11, 20))
    elif scene_name == 'office_desk':
        _draw_office_scene(draw, w, h)
    elif scene_name == 'grocery_aisle':
        _draw_grocery_scene(draw, w, h)
    elif scene_name == 'living_room_storm':
        _draw_living_room_storm_scene(draw, w, h, frame_idx)
    elif scene_name == 'explainer':
        _draw_explainer_scene(draw, w, h)
    elif scene_name != 'thinking_pause':
        _draw_custom_scene(draw, w, h, scene_name)

    if is_hook or chart or shot_role == 'outro':
        canvas.alpha_composite(Image.new('RGBA', (w, h), (22, 32, 42, 110 if is_hook else 130)))

    canvas = _apply_camera_motion(canvas, camera_motion, beat_progress, w, h)
    motion = visuals.get('mascot_motion', {})
    prop_palette = {
        'escalation': '#E0A938',
        'payoff': '#2A8C82',
        'outro': '#F4F1EA',
    }
    prop_color = prop_palette.get(shot_role) if (shot_role == 'escalation' and (bag_offers or choices)) or shot_role in ('payoff', 'outro') else None
    rig = render_finley_rig(
        prev_pose or pose_name, pose_name, pose_blend, is_speaking, frame_idx,
        fps=visuals.get('fps', 30), pose_elapsed=pose_elapsed, previous_pose_elapsed=previous_pose_elapsed,
        pointing_period=max(0.2, float(motion.get('pointing_period_sec', 2.4))),
        speech_energy=speech_energy, tie_hex=visuals['accent_tie_hex'],
        prop_color=prop_color,
        prop_progress=shot_time,
    )
    beat_ease = cubic_bezier_ease(min(1.0, shot_time / 0.42))
    size = 1000 if is_hook else (690 if chart else 780)
    finley_x, finley_y = center, 338 if is_hook else 480
    if shot_role == 'payoff':
        size = round(760 + 36 * beat_ease)
        finley_y = 492 - round(16 * beat_ease)
    elif shot_role == 'outro':
        size = round(740 + 28 * beat_ease)
        finley_y = 430 - round(12 * beat_ease)
    if bag_offers or choices:
        size, finley_y = (900, 310) if shot_role == 'escalation' else (530, 370)
        if shot_role == 'escalation':
            finley_x -= round(56 * beat_ease)
    if chart and chart.get('equations'):
        size, finley_y = 550, 360
    elif chart:
        spread = (bounds[1] - bounds[0]) // 4
        finley_x += spread if chart['side'] == 'left' else -spread

    glow_layer = Image.new('RGBA', (w, h))
    _draw_studio_glow(ImageDraw.Draw(glow_layer, 'RGBA'), finley_x, finley_y + round(size * 0.45))
    canvas.alpha_composite(glow_layer)

    target_w = int(rig.width * size / rig.height)
    resized = rig.resize((target_w, size), Image.Resampling.LANCZOS)
    shadow = Image.new('RGBA', (round(size * 0.30), round(size * 0.045)))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.ellipse((0, 0, shadow.width - 1, shadow.height - 1), fill=(0, 0, 0, 75))
    canvas.alpha_composite(shadow, (finley_x - shadow.width // 2,
                                    finley_y + round(size * 0.928) - shadow.height // 2))
    canvas.alpha_composite(resized, (finley_x - target_w // 2, finley_y))

    frame = canvas.convert('RGB')
    if choices or bag_offers:
        counter = ImageDraw.Draw(frame)
        counter.polygon([(0, 977), (w, 947), (w, 1340), (0, 1375)], fill='#1A2633')
        counter.line((0, 1195, w, 1170), fill='#324556', width=4)
    if chart and pose_blend < 1.0:
        card_layer = Image.new('RGBA', (w, h))
        _draw_comparison(ImageDraw.Draw(card_layer), theme_cfg, chart, bounds, shot_time)
        alpha = cubic_bezier_ease(pose_blend)
        card_layer.putalpha(card_layer.getchannel('A').point(lambda value: round(value * alpha)))
        frame.paste(card_layer, (0, 0), card_layer)
    elif chart:
        _draw_comparison(ImageDraw.Draw(frame), theme_cfg, chart, bounds, shot_time)

    overlay = ImageDraw.Draw(frame)
    if bag_offers:
        _draw_bag_choice(overlay, theme_cfg, bag_offers, worked_bags, bounds, shot_time, shot_span, shot_role)
    elif choices:
        width = (bounds[1] - bounds[0] - 20) // 2
        card_u = cubic_bezier_ease(shot_time / 0.28)
        dy = round(14 * (1.0 - card_u))
        light = surface_tokens('light')
        for i, label in enumerate(choices):
            x = bounds[0] + i * (width + 20)
            draw_editorial_plate(overlay, (x, 970 + dy, x + width, 1158 + dy),
                                 surface='light', radius=20, accent_bar=light['accent'])
            overlay.rounded_rectangle((x + 20, 992 + dy, x + 64, 1028 + dy), radius=10, fill=light['accent'])
            overlay.text((x + 42, 1010 + dy), chr(65 + i), fill=PALETTE['ink'],
                         font=load_sans_font(theme_cfg, 24), anchor='mm')
            overlay.text((x + width // 2, 1090 + dy), label, fill=light['text'], anchor='mm',
                         font=fit_font(overlay, theme_cfg, label, 48, width - 36, mono=True))
    _draw_headline(overlay, theme_cfg, badge_text, bounds, safe['y_min'], is_hook, micro_tag=micro_tag)
    _draw_karaoke_caption(overlay, theme_cfg, caption_text, word_timings, current_t, bounds, safe['caption_y'])
    return frame
