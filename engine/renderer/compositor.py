from functools import lru_cache
import hashlib
import math
from pathlib import Path
import random
from PIL import Image, ImageDraw, ImageFont
from engine.renderer.finley_rig import ease_out_back, render_finley_rig


def _load_font(theme_cfg, size):
    return _cached_font(tuple(theme_cfg['visuals'].get('font_candidates', [])), size)


@lru_cache(maxsize=64)
def _cached_font(candidates, size):
    candidates += (
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    )
    for raw in candidates:
        p = Path(raw)
        if p.exists():
            return ImageFont.truetype(str(p), size=size)
    return ImageFont.load_default(size=size)


def _draw_bright_backdrop(draw, w, h, top_rgb, bot_rgb):
    for band in range(0, h, 16):
        ratio = min(1.0, band / max(1, h))
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.rectangle([(0, band), (w, band + 16)], fill=(r, g, b, 255))


def _draw_cafe_scene(draw, w, h):
    _draw_bright_backdrop(draw, w, h, (255, 251, 235), (253, 230, 138))
    draw.rectangle([(0, 1235), (w, 1272)], fill='#F59E0B', outline='#0F172A', width=5)
    draw.rectangle([(0, 1272), (w, h)], fill='#D97706')
    cup_x, cup_y = 770, 1118
    draw.polygon([(cup_x, cup_y), (cup_x + 82, cup_y), (cup_x + 68, cup_y + 115), (cup_x + 14, cup_y + 115)], fill='#FFFFFF', outline='#0F172A')
    draw.polygon([(cup_x + 6, cup_y + 34), (cup_x + 76, cup_y + 34), (cup_x + 70, cup_y + 82), (cup_x + 12, cup_y + 82)], fill='#EA580C')


def _draw_living_room_storm_scene(draw, w, h, frame_idx):
    _draw_bright_backdrop(draw, w, h, (219, 234, 254), (191, 219, 254))
    for wx in (640,):
        draw.rectangle([(wx, 390), (wx + 350, 790)], fill='#FFFFFF', outline='#0F172A', width=6)
        rng = random.Random(wx)
        for _ in range(16):
            rx = rng.randint(wx + 24, wx + 320)
            ry = 410 + (rng.randrange(340) + frame_idx * 10) % 340
            draw.line([(rx, ry), (rx - 10, ry + 28)], fill='#2563EB', width=4)
    draw.rectangle([(0, 1090), (w, h)], fill='#CFE0F7')
    draw.rounded_rectangle([(650, 876), (1025, 1070)], radius=32, fill='#8FB2E1', outline='#426389', width=4)
    draw.rounded_rectangle([(615, 963), (1045, 1085)], radius=24, fill='#A8C5EA', outline='#426389', width=4)
    draw.line([(660, 1025), (1010, 1025)], fill='#6F94BF', width=4)


def _draw_checkout_scene(draw, w, h):
    _draw_bright_backdrop(draw, w, h, (255, 247, 224), (228, 207, 177))
    draw.rounded_rectangle([(700, 1045), (945, 1260)], radius=22, fill='#0284C7', outline='#0F172A', width=5)
    draw.rectangle([(726, 1072), (919, 1175)], fill='#FEF08A')
    draw.rectangle([(0, 1260), (w, h)], fill='#B68C68')


def _draw_office_scene(draw, w, h):
    _draw_bright_backdrop(draw, w, h, (240, 253, 244), (213, 239, 224))
    draw.rectangle([(0, 1050), (w, h)], fill='#C5E4D4')
    draw.rectangle([(730, 1005), (750, 1160)], fill='#90B3A3')
    draw.rectangle([(971, 1005), (991, 1160)], fill='#90B3A3')
    draw.rounded_rectangle([(710, 986), (1012, 1012)], radius=8, fill='#90B3A3', outline='#597C70', width=3)
    draw.rounded_rectangle([(764, 876), (955, 983)], radius=12, fill='#597C70', outline='#456259', width=4)
    draw.rounded_rectangle([(774, 886), (945, 973)], radius=7, fill='#E8F6EC')


def _draw_grocery_scene(draw, w, h):
    _draw_bright_backdrop(draw, w, h, (252, 249, 241), (235, 230, 218))
    packs = [('#9FB6BB', '#526C73'), ('#DCC49A', '#8F7149'), ('#BCC4A6', '#737E62')]
    for row, shelf in enumerate((620, 910, 1200)):
        for column, x in enumerate((95, 223, 364, 623, 767, 905)):
            fill, edge = packs[(column + row) % len(packs)]
            pack_w = 76 + 10 * ((column + 2 * row) % 3)
            top = shelf - 98 - 13 * ((column + row) % 3)
            draw.rounded_rectangle((x, top, x + pack_w, shelf + 1),
                                   radius=10, fill=fill, outline=edge, width=2)
            draw.rectangle((x + 2, top + 15, x + pack_w - 2, top + 24), fill=edge)
            draw.rounded_rectangle((x + 12, top + 43, x + pack_w - 12, top + 76),
                                   radius=4, fill='#F8F4E9')
            draw.line((x + 19, top + 56, x + pack_w - 19, top + 56), fill=edge, width=2)
        draw.rectangle((0, shelf, w, shelf + 14), fill='#CAC0AA')
        draw.rectangle((0, shelf + 14, w, shelf + 21), fill='#DDD4C2')


def _draw_explainer_scene(draw, w, h):
    _draw_bright_backdrop(draw, w, h, (251, 249, 244), (240, 237, 229))


def _draw_custom_scene(draw, w, h, scene_name):
    palettes = [((254, 249, 195), (254, 215, 170)), ((255, 247, 224), (228, 207, 177)), ((220, 252, 231), (134, 239, 172)), ((254, 226, 226), (254, 202, 202))]
    digest = int(hashlib.md5(scene_name.encode('utf-8')).hexdigest(), 16)
    top_c, bot_c = palettes[digest % len(palettes)]
    _draw_bright_backdrop(draw, w, h, top_c, bot_c)


def _fit_font(draw, theme_cfg, text, size, max_width):
    while size > 12 and draw.textlength(text, font=_load_font(theme_cfg, size)) > max_width:
        size -= 2
    return _load_font(theme_cfg, size)


def _draw_headline(draw, theme_cfg, text, bounds, y, is_hook):
    if not text:
        return
    left, right = bounds
    center = (left + right) // 2
    max_width = right - left - 72
    ink = theme_cfg['visuals'].get('ink_hex', '#171B24')
    accent = theme_cfg['visuals']['accent_tie_hex']
    if not is_hook:
        font = _fit_font(draw, theme_cfg, text, 44, max_width)
        half = round(draw.textlength(text, font=font) / 2) + 27
        draw.rounded_rectangle((center - half, y, center + half, y + 67),
                               radius=17, fill='#FDFCF8', outline='#D7D4CF', width=2)
        draw.text((center, y + 34), text, font=font, fill=ink, anchor='mm')
        return

    words = text.split()
    font = _load_font(theme_cfg, 72)
    lines = [text]
    if draw.textlength(text, font=font) > max_width and len(words) > 1:
        pairs = [(' '.join(words[:i]), ' '.join(words[i:])) for i in range(1, len(words))]
        lines = min(pairs, key=lambda pair: max(draw.textlength(line, font=font) for line in pair))
    widest = max(lines, key=lambda line: draw.textlength(line, font=font))
    font = _fit_font(draw, theme_cfg, widest, 72 if len(lines) == 1 else 64, max_width)
    draw.rounded_rectangle((center - 21, y, center + 21, y + 5), radius=2, fill=accent)
    for i, line in enumerate(lines):
        draw.text((center, y + 53 + i * 64), line, font=font, fill=ink, anchor='mm')


def _draw_bag_choice(draw, theme_cfg, offers, worked, bounds, elapsed, span, role):
    left, right = bounds
    width = (right - left - 24) // 2
    for index, offer in enumerate(offers):
        x = left + index * (width + 24)
        mid = x + width // 2
        active = index == worked - 1 and role == 'revelation'
        lift = ease_out_back((elapsed - .10) / .44) if active else 0
        top = 835 - round(18 * lift)
        grams, price = offer['grams'], offer['price']
        portions = grams // 100
        cheaper = price / grams < offers[1-index]['price'] / offers[1-index]['grams']
        edge = ('#755134', '#344D6C')[index]
        paper = ('#F7DFB5', '#DEEBF7')[index]
        draw.polygon([(x, top + 24), (x + 18, top), (x + width - 18, top),
                      (x + width, top + 24), (x + width - 6, 1220), (x + 6, 1220)],
                     fill=paper, outline=edge, width=3)
        draw.line((x + 16, top + 22, x + width - 16, top + 22), fill=edge, width=3)
        draw.polygon([(x + width - 22, top + 28), (x + width - 5, top + 40),
                      (x + width - 7, 1216), (x + width - 22, 1202)], fill=edge)
        for notch in range(x + 24, x + width - 28, 12):
            draw.line((notch, top + 6, notch + 2, top + 15), fill=edge, width=2)
        panel_y = top + 44
        draw.rounded_rectangle((x + 22, panel_y, x + width - 27, 1034), radius=12,
                               fill='#FFFCF5', outline=edge, width=2)
        draw.text((mid, panel_y + 36), f'{grams} g', font=_load_font(theme_cfg, 54), fill=edge, anchor='mm')
        price_size = 88 if role == 'escalation' and index == 1 else 70
        draw.text((mid, 979), f'${price}', font=_load_font(theme_cfg, price_size), fill='#0F172A', anchor='mm')
        if index < worked and (not active or elapsed >= min(.4, span * .1)):
            draw.rounded_rectangle((x + 13, 1042, x + width - 18, 1210), radius=10, fill='#0F172A')
            for y, text, size in [(1072, f'{portions} × 100 g', 42),
                                  (1127, f'${price} ÷ {portions} = ${price / portions:.2f}', 52),
                                  (1180, 'per 100 g', 36)]:
                if active and y >= 1127 and elapsed < span * .48:
                    continue
                color = '#ADF0CB' if cheaper and y == 1180 else '#FFFFFF'
                draw.text((mid, y), text, font=_fit_font(draw, theme_cfg, text, size, width - 48),
                          fill=color, anchor='mm')


def _draw_comparison(draw, theme_cfg, chart, bounds, elapsed=0.):
    left, right = bounds
    width = min(402, (right - left) // 2)
    x = left if chart['side'] == 'left' else right - width
    y = 493
    if receipt := chart.get('receipt'):
        inner_left, inner_right = x + 22, x + width - 22
        bottom = y + 101 + 73 * len(receipt)
        paper = '#FFFCF3'
        draw.rectangle((x, y, x + width, bottom), fill=paper)
        for tooth in range(x, x + width - 15, 16):
            draw.polygon([(tooth, bottom), (tooth + 8, bottom + 9),
                          (tooth + 16, bottom)], fill=paper)
        draw.rectangle((x, y, x + width, y + 8), fill='#2563EB')
        draw.text((inner_left, y + 49), 'Takeout receipt', font=_load_font(theme_cfg, 36),
                  fill='#111827', anchor='lm')
        for index, row in enumerate(receipt):
            row_y = y + 101 + index * 73
            if index == 2:
                for dash in range(inner_left, inner_right - 7, 15):
                    draw.line((dash, row_y - 18, dash + 7, row_y - 18), fill='#6B7280', width=2)
            label_font = _fit_font(draw, theme_cfg, row['label'], 32, width * 0.59)
            draw.text((inner_left, row_y + 13), row['label'], font=label_font, fill='#111827', anchor='lm')
            draw.text((inner_right, row_y + 13), row['value'], font=_load_font(theme_cfg, 43),
                      fill='#2563EB' if index >= 2 else '#111827', anchor='rm')
        return
    if steps := chart.get('equations'):
        right = bounds[1]
        left = bounds[0]
        mid = (left + right) // 2
        draw.rounded_rectangle((left, 943, right, 1215), radius=22, fill='#0F172A')
        draw.text((mid, 986), chart['title'], font=_load_font(theme_cfg, 36), fill='#BBD2FF', anchor='mm')
        for i, (row, equation) in enumerate(zip(chart['rows'], steps)):
            cx = left + (right-left) * (2*i+1) // 4
            draw.text((cx, 1044), row['label'], font=_load_font(theme_cfg, 39), fill='white', anchor='mm')
            if elapsed >= .18*i:
                draw.text((cx, 1100), equation, font=_fit_font(draw, theme_cfg, equation, 46, mid-left-38), fill='#BBD2FF', anchor='mm')
            if elapsed >= .45 + .18*i:
                draw.text((cx, 1170), row['value'], font=_fit_font(draw, theme_cfg, row['value'], 54, mid-left-30), fill='white', anchor='mm')
        draw.line((mid, 1024, mid, 1190), fill='#475569', width=2)
        return
    bottom = y + 330
    accent = theme_cfg['visuals']['accent_tie_hex']
    ink = theme_cfg['visuals'].get('ink_hex', '#171B24')
    draw.rounded_rectangle((x + 1, y + 7, x + width + 1, bottom + 7), radius=23, fill='#E5E0D6')
    draw.rounded_rectangle((x, y, x + width, bottom), radius=23, fill='#FDFCF8', outline='#D6D3CC', width=2)

    inner_left, inner_right = x + 25, x + width - 25
    title = chart['title']
    font = _fit_font(draw, theme_cfg, title, 39, inner_right - inner_left)
    draw.text((inner_left, y + 52), title, font=font, fill=ink, anchor='lm')
    for index, row in enumerate(chart['rows']):
        row_y = y + 92 + index * 109
        draw.line((inner_left, row_y, inner_right, row_y), fill='#DEDAD3', width=2)
        label, value = row['label'], row['value']
        label_font = _fit_font(draw, theme_cfg, label, 33, width * 0.47 - 25)
        value_font = _fit_font(draw, theme_cfg, value, 59, width * 0.53 - 40)
        draw.text((inner_left, row_y + 55), label, font=label_font, fill='#414957', anchor='lm')
        draw.text((inner_right, row_y + 55), value, font=value_font, fill=accent, anchor='rm')


def _draw_karaoke_caption(draw, theme_cfg, text, timings, t, bounds, y):
    if not text:
        return
    left, right = bounds
    center = (left + right) / 2
    max_width = right - left - 64
    tokens = [timing['word'] for timing in timings] if timings else text.split()
    base_font = _load_font(theme_cfg, 54)
    widest = max(tokens, key=lambda word: draw.textlength(word, font=base_font))
    font = _fit_font(draw, theme_cfg, widest, 54, max_width)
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
    line_height = 70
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

    plate = (23, 29, 42)
    draw.rounded_rectangle((
        min(word[2] for word in visible) - 25,
        visible[0][3] - 54,
        max(word[2] + word[1] for word in visible) + 25,
        visible[-1][3] + 23,
    ), radius=19, fill=plate)
    for word, width, x, baseline, timing in visible:
        active = timing and t < timing['end']
        age = t - timing['start'] if timing else 1.0
        entrance = min(1.0, age / 0.11)
        eased = 1.0 - (1.0 - entrance) ** 2
        target = (201, 218, 255) if active else (252, 250, 246)
        color = tuple(round(a + (b - a) * (0.82 + 0.18 * eased)) for a, b in zip(plate, target))
        draw.text((x, baseline + (1 - eased) * 7), word, font=font, fill=color, anchor='ls')
        if active:
            progress = age / (timing['end'] - timing['start'])
            end_x = x + width * (0.20 + 0.80 * progress)
            draw.rounded_rectangle((x, baseline + 14, end_x, baseline + 18), radius=2, fill='#799FFF')


def _apply_camera_motion(canvas, motion_name, beat_progress, target_w, target_h):
    p = max(0.0, min(1.0, beat_progress))
    ease = p * p * (3.0 - 2.0 * p)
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
                 choices=None, shot_role=None, shot_time=0., shot_span=1.):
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
        _draw_bright_backdrop(draw, w, h, (255, 246, 223), (218, 201, 174))
        draw.rectangle((610, 310, 980, 900), fill='#EDF5EF', outline='#BBA689', width=12)
        draw.line((795, 310, 795, 900), fill='#CFBCA0', width=8)
        draw.polygon([(610, 900), (980, 900), (480, 1190), (80, 1190)], fill='#F9E7C7')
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

    if is_hook or chart:
        canvas.alpha_composite(Image.new('RGBA', (w, h), (250, 247, 240, 172 if is_hook else 195)))

    # Camera reframes the distant set first; foreground type stays in screen space.
    canvas = _apply_camera_motion(canvas, camera_motion, beat_progress, w, h)
    motion = visuals.get('mascot_motion', {})
    rig = render_finley_rig(
        prev_pose or pose_name, pose_name, pose_blend, is_speaking, frame_idx,
        fps=visuals.get('fps', 30), pose_elapsed=pose_elapsed, previous_pose_elapsed=previous_pose_elapsed,
        pointing_period=max(0.2, float(motion.get('pointing_period_sec', 2.4))),
        speech_energy=speech_energy, tie_hex=visuals['accent_tie_hex'],
        prop_color='#E8D2AC' if shot_role == 'escalation' and (bag_offers or choices) else None,
        prop_progress=shot_time,
    )
    size = 1000 if is_hook else (690 if chart else 780)
    finley_x, finley_y = center, 338 if is_hook else 480
    if bag_offers or choices:
        size, finley_y = (900, 310) if shot_role == 'escalation' else (530, 370)
        if shot_role == 'escalation':
            finley_x -= 56
    if chart and chart.get('equations'):
        size, finley_y = 550, 370
    elif chart:
        spread = (bounds[1] - bounds[0]) // 4
        finley_x += spread if chart['side'] == 'left' else -spread
    target_w = int(rig.width * size / rig.height)
    resized = rig.resize((target_w, size), Image.Resampling.LANCZOS)
    shadow = Image.new('RGBA', (round(size * 0.29), round(size * 0.045)))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.ellipse((0, 0, shadow.width - 1, shadow.height - 1), fill=(23, 25, 31, 23))
    inset = shadow.width // 10
    shadow_draw.ellipse((inset, 4, shadow.width - inset - 1, shadow.height - 5), fill=(23, 25, 31, 31))
    canvas.alpha_composite(shadow, (finley_x - shadow.width // 2,
                                    finley_y + round(size * 0.928) - shadow.height // 2))
    canvas.alpha_composite(resized, (finley_x - target_w // 2, finley_y))

    frame = canvas.convert('RGB')
    if choices or bag_offers:
        counter = ImageDraw.Draw(frame)
        counter.polygon([(0, 977), (w, 947), (w, 1340), (0, 1375)], fill='#DDCEB9')
        counter.line((0, 1195, w, 1170), fill='#AF8D68', width=4)
    if chart and pose_blend < 1.0:
        card_layer = Image.new('RGBA', (w, h))
        _draw_comparison(ImageDraw.Draw(card_layer), theme_cfg, chart, bounds, shot_time)
        alpha = pose_blend * pose_blend * (3 - 2 * pose_blend)
        card_layer.putalpha(card_layer.getchannel('A').point(lambda value: round(value * alpha)))
        frame.paste(card_layer, (0, 0), card_layer)
    elif chart:
        _draw_comparison(ImageDraw.Draw(frame), theme_cfg, chart, bounds, shot_time)
    overlay = ImageDraw.Draw(frame)
    if bag_offers:
        _draw_bag_choice(overlay, theme_cfg, bag_offers, worked_bags, bounds, shot_time, shot_span, shot_role)
    elif choices:
        width = (bounds[1] - bounds[0] - 20) // 2
        for i, label in enumerate(choices):
            x = bounds[0] + i * (width + 20)
            overlay.rounded_rectangle((x, 970, x + width, 1158), radius=20, fill='#0F172A')
            overlay.text((x + 25, 1007), chr(65 + i), fill='#AFC7FF', font=_load_font(theme_cfg, 30), anchor='lm')
            overlay.text((x + width // 2, 1085), label, fill='white', anchor='mm',
                         font=_fit_font(overlay, theme_cfg, label, 54, width - 36))
    _draw_headline(overlay, theme_cfg, badge_text, bounds, safe['y_min'], is_hook)
    _draw_karaoke_caption(overlay, theme_cfg, caption_text, word_timings, current_t, bounds, safe['caption_y'])
    return frame
