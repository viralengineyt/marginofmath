import hashlib
import random
import re

from PIL import Image, ImageDraw

from engine.agents.script_packaging_rules import strip_banned_meta_labels
from engine.renderer.design_tokens import (
    cubic_bezier_ease,
    draw_editorial_plate,
    draw_tabular_text,
    draw_tracked_text,
    fit_font,
    get_palette,
    load_mono_font,
    load_sans_font,
    load_serif_font,
    shorts_safe_boxes,
    surface_tokens,
    tracked_text_length,
)
from engine.renderer.finley_rig import FEET_BOT_NORM, HEAD_TOP_NORM, render_finley_rig
from engine.renderer.manim_layer import build_manim_or_fallback_overlay
from engine.renderer.shot_recipes import (
    act_backdrop_colors,
    deck_deal_offset,
    draw_paper_cutout_prop,
    resolve_shot_recipe,
)


def _draw_ivory_backdrop(draw, w, h, top_rgb=(250, 249, 245), bot_rgb=(242, 239, 230)):
    for band in range(0, h, 16):
        ratio = min(1.0, band / max(1, h))
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.rectangle([(0, band), (w, band + 16)], fill=(r, g, b, 255))


def _draw_studio_glow(draw, cx, cy, rx=320, ry=380):
    for step in range(6, 0, -1):
        frac = step / 6.0
        alpha = round(18 * (1.0 - frac * 0.7))
        draw.ellipse(
            (cx - rx * frac, cy - ry * frac, cx + rx * frac, cy + ry * frac),
            fill=(224, 169, 56, alpha),
        )


def _draw_cafe_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    draw.ellipse((680, 240, 1020, 580), fill=(224, 169, 56, 22))
    draw.rectangle([(0, 1235), (w, 1270)], fill='#E6E0D3', outline=pal['border'], width=3)
    draw.rectangle([(0, 1270), (w, h)], fill='#EFECE3')
    cup_x, cup_y = 770, 1118
    draw.polygon([(cup_x, cup_y), (cup_x + 82, cup_y), (cup_x + 68, cup_y + 115), (cup_x + 14, cup_y + 115)],
                 fill='#FFFFFF', outline=pal['ink'])
    draw.polygon([(cup_x + 6, cup_y + 34), (cup_x + 76, cup_y + 34), (cup_x + 70, cup_y + 82), (cup_x + 12, cup_y + 82)],
                 fill=pal['terracotta'])
    draw.text((cup_x + 41, cup_y + 58), 'CAFE', font=load_sans_font(theme_cfg, 16), fill='#FAF9F5', anchor='mm')


def _draw_living_room_storm_scene(draw, w, h, frame_idx, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    wx = 640
    draw.rectangle([(wx, 390), (wx + 350, 790)], fill='#E3EAEF', outline='#B8C2CC', width=6)
    rng = random.Random(wx)
    for _ in range(14):
        rx = rng.randint(wx + 24, wx + 320)
        ry = 410 + (rng.randrange(340) + frame_idx * 10) % 340
        draw.line([(rx, ry), (rx - 10, ry + 26)], fill='#2A8C82', width=4)
    draw.rectangle([(0, 1090), (w, h)], fill='#EFECE3')
    draw.rounded_rectangle([(650, 876), (1025, 1070)], radius=32, fill='#E6E0D3', outline=pal['border'], width=4)
    draw.rounded_rectangle([(615, 963), (1045, 1085)], radius=24, fill='#DCD5C5', outline=pal['border'], width=4)
    draw.line([(660, 1025), (1010, 1025)], fill=pal['muted'], width=4)


def _draw_checkout_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    draw.rounded_rectangle([(700, 1045), (945, 1260)], radius=22, fill=pal['surface'], outline=pal['border'], width=4)
    draw.rectangle([(726, 1072), (919, 1175)], fill=pal['dark_surface'], outline=pal['dark_border'], width=2)
    draw.text((822, 1102), 'CHECKOUT', font=load_sans_font(theme_cfg, 18), fill=pal['teal_bright'], anchor='mm')
    draw_tabular_text(draw, (822, 1142), '$TOTAL', load_mono_font(theme_cfg, 24), pal['gold'], anchor='mm')
    draw.rectangle([(0, 1260), (w, h)], fill='#EAE5D9')


def _draw_office_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    draw.rectangle([(0, 1050), (w, h)], fill='#EFECE3')
    draw.rectangle([(730, 1005), (750, 1160)], fill='#B8B2A6')
    draw.rectangle([(971, 1005), (991, 1160)], fill='#B8B2A6')
    draw.rounded_rectangle([(710, 986), (1012, 1012)], radius=8, fill='#DED8C8', outline=pal['border'], width=3)
    draw.rounded_rectangle([(764, 876), (955, 983)], radius=12, fill=pal['dark_surface'], outline=pal['dark_border'], width=4)
    draw.rounded_rectangle([(774, 886), (945, 973)], radius=7, fill='#252321')
    draw.text((860, 930), 'LEDGER', font=load_sans_font(theme_cfg, 20), fill=pal['gold'], anchor='mm')


def _draw_grocery_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    packs = [('#E6E0D3', pal['border'], '300G'), ('#EDE5D5', '#C8BA9F', '400G'), ('#E2ECE9', '#A8C9C3', 'UNIT')]
    lbl_font = load_sans_font(theme_cfg, 15)
    for row, shelf in enumerate((620, 910, 1200)):
        for column, x in enumerate((95, 223, 364, 623, 767, 905)):
            fill, edge, tag = packs[(column + row) % len(packs)]
            pack_w = 76 + 10 * ((column + 2 * row) % 3)
            top = shelf - 98 - 13 * ((column + row) % 3)
            draw.rounded_rectangle((x, top, x + pack_w, shelf + 1), radius=10, fill=fill, outline=edge, width=2)
            draw.rectangle((x + 2, top + 15, x + pack_w - 2, top + 24), fill=edge)
            draw.rounded_rectangle((x + 10, top + 40, x + pack_w - 10, top + 74), radius=4, fill='#FAF9F5', outline=edge, width=1)
            draw.text((x + pack_w // 2, top + 57), tag, font=lbl_font, fill=pal['ink'], anchor='mm')
        draw.rectangle((0, shelf, w, shelf + 14), fill='#DED8C8')
        draw.rectangle((0, shelf + 14, w, shelf + 21), fill='#CFC8B6')


def _draw_explainer_scene(draw, w, h, pal):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    for gx in range(120, w, 140):
        draw.line([(gx, 220), (gx, 1340)], fill=(213, 207, 192, 95), width=2)
    for gy in range(280, 1320, 140):
        draw.line([(60, gy), (w - 60, gy)], fill=(213, 207, 192, 95), width=2)


def _draw_custom_scene(draw, w, h, scene_name, pal):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    digest = int(hashlib.md5(scene_name.encode('utf-8')).hexdigest(), 16)
    accent = pal['teal'] if digest % 2 == 0 else pal['terracotta']
    draw.ellipse((740, 260, 1040, 560), fill=(*tuple(int(accent.lstrip('#')[i:i+2], 16) for i in (0, 2, 4)), 18))


def _draw_headline(draw, theme_cfg, text, header_box, is_hook, micro_tag=None):
    left, top_y, right, _ = header_box
    center = (left + right) // 2
    max_width = right - left - 48
    pal = get_palette(theme_cfg)
    tokens = surface_tokens('light', theme_cfg)
    text = strip_banned_meta_labels(text) if text else ''

    if text and not is_hook:
        upper = text.upper()
        font = fit_font(draw, theme_cfg, upper, 32, max_width - 40)
        half = round(tracked_text_length(draw, upper, font, tracking=0.05) / 2) + 30
        draw_editorial_plate(draw, (center - half, top_y, center + half, top_y + 62),
                             surface='light', radius=18, accent_bar=pal['accent'], theme_cfg=theme_cfg)
        draw_tracked_text(draw, (center, top_y + 34), upper, font, tokens['text'],
                          tracking=0.05, anchor='mm', uppercase=True)
        if micro_tag:
            _draw_micro_pill(draw, theme_cfg, micro_tag, center, top_y + 62 + 24)
        return

    if not text:
        if micro_tag:
            _draw_micro_pill(draw, theme_cfg, micro_tag, center, top_y + 14)
        return

    # Classic editorial serif for short 3-6 word hooks
    words = text.split()
    font = load_serif_font(theme_cfg, 64)
    lines = [text]
    if draw.textlength(text, font=font) > max_width and len(words) > 1:
        pairs = [(' '.join(words[:i]), ' '.join(words[i:])) for i in range(1, len(words))]
        lines = min(pairs, key=lambda pair: max(draw.textlength(line, font=font) for line in pair))
    widest = max(lines, key=lambda line: draw.textlength(line, font=font))
    font = fit_font(draw, theme_cfg, widest, 64 if len(lines) == 1 else 56, max_width, serif=True)
    draw.rounded_rectangle((center - 40, top_y, center + 40, top_y + 6), radius=3, fill=pal['accent'])
    for i, line in enumerate(lines):
        draw.text((center, top_y + 48 + i * 58), line, font=font, fill=pal['ink'], anchor='mm')


def _draw_micro_pill(draw, theme_cfg, micro_tag, center, top_y):
    label, tone = micro_tag
    label = strip_banned_meta_labels(label)
    if not label:
        return
    upper = label.upper()
    pal = get_palette(theme_cfg)
    edge = pal['loss'] if tone == 'loss' else pal['teal'] if tone in ('gain', 'teal', 'cobalt') else pal['gold']
    font = load_sans_font(theme_cfg, 22)
    half = round(tracked_text_length(draw, upper, font, tracking=0.05) / 2) + 30
    draw_editorial_plate(draw, (center - half, top_y, center + half, top_y + 42),
                         surface='dark', radius=21, theme_cfg=theme_cfg)
    draw.rounded_rectangle((center - half, top_y, center + half, top_y + 42),
                           radius=21, outline=edge, width=2)
    draw.ellipse((center - half + 14, top_y + 15, center - half + 26, top_y + 27), fill=edge)
    draw_tracked_text(draw, (center + 8, top_y + 21), upper, font, pal['light_ink'],
                      tracking=0.05, anchor='mm', uppercase=True)


def _numeric_value(text: str) -> float | None:
    cleaned = re.sub(r'[^0-9.\-]', '', str(text))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _tick_money_text(target_text: str, progress: float) -> str:
    """Interpolate a currency/numeric figure smoothly with cubic-bezier easing for live-ticking counters."""
    p = max(0.0, min(1.0, float(progress)))
    if p >= 0.999:
        return target_text
    m = re.match(r'^([^\d\-]*?)(\-?\d+(?:,\d{3})*(?:\.\d+)?)(.*)$', str(target_text).strip())
    if not m:
        return target_text
    prefix, num_str, suffix = m.group(1), m.group(2), m.group(3)
    raw = float(num_str.replace(',', ''))
    cur = raw * cubic_bezier_ease(p)
    decimals = len(num_str.split('.')[1]) if '.' in num_str else 0
    has_comma = ',' in num_str
    if decimals > 0:
        formatted = f'{cur:,.{decimals}f}' if has_comma else f'{cur:.{decimals}f}'
    else:
        formatted = f'{round(cur):,}' if has_comma else f'{round(cur)}'
    return f'{prefix}{formatted}{suffix}'


def _draw_coin_stack(draw, cx: int, base_y: int, count: int, fill_hex: str, pal: dict) -> None:
    """Draw a crisp paper-cutout stack of coins/bills that scales cleanly with balance."""
    n = max(1, min(6, count))
    for k in range(n):
        cy = base_y - k * 7
        draw.ellipse((cx - 18, cy - 6, cx + 18, cy + 6), fill=fill_hex, outline=pal['ink'], width=2)


def _draw_top_comparison_badge(draw, theme_cfg, text, center_x, top_y):
    pal = get_palette(theme_cfg)
    upper = text.upper()
    font = fit_font(draw, theme_cfg, upper, 22, 740)
    half = round(tracked_text_length(draw, upper, font, tracking=0.05) / 2) + 28
    draw_editorial_plate(draw, (center_x - half, top_y, center_x + half, top_y + 40),
                         surface='dark', radius=20, theme_cfg=theme_cfg)
    draw_tracked_text(draw, (center_x, top_y + 20), upper, font, pal['gold'],
                      tracking=0.05, anchor='mm', uppercase=True)


def _draw_bag_choice(draw, theme_cfg, offers, worked, bounds, elapsed, span, role):
    left, right = bounds
    width = (right - left - 24) // 2
    light = surface_tokens('light', theme_cfg)
    dark = surface_tokens('dark', theme_cfg)
    pal = get_palette(theme_cfg)
    for index, offer in enumerate(offers):
        x = left + index * (width + 24)
        mid = x + width // 2
        active = index == worked - 1 and role == 'revelation'
        lift = cubic_bezier_ease((elapsed - .08) / .34) if active else 0.0
        top = 840 - round(14 * lift)
        grams, price = offer['grams'], offer['price']
        portions = grams // 100
        cheaper = price / grams < offers[1 - index]['price'] / offers[1 - index]['grams']
        edge = pal['teal_on_light'] if index == 0 else pal['accent']
        draw_editorial_plate(draw, (x, top, x + width, 1220), surface='light', radius=20, accent_bar=edge, theme_cfg=theme_cfg)
        panel_y = top + 36
        draw.rounded_rectangle((x + 18, panel_y, x + width - 18, 1028), radius=14,
                               fill=light['bg_alt'], outline=light['border'], width=2)
        draw_tracked_text(draw, (mid, panel_y + 34), f'{grams} G PACK',
                          fit_font(draw, theme_cfg, f'{grams} G PACK', 28, width - 56),
                          light['teal'], tracking=0.05, anchor='mm', uppercase=True)
        price_size = 80 if role == 'escalation' and index == 1 else 66
        draw_tabular_text(draw, (mid, 974), f'${price}', load_mono_font(theme_cfg, price_size), light['text'], anchor='mm')
        if index < worked and (not active or elapsed >= min(.36, span * .1)):
            box_edge = dark['gain'] if cheaper else dark['loss']
            draw.rounded_rectangle((x + 14, 1040, x + width - 14, 1206), radius=14,
                                   fill=dark['bg'], outline=box_edge, width=2)
            for y, text, size in [(1070, f'{portions} x 100 g', 34),
                                  (1124, f'${price} / {portions} = ${price / portions:.2f}', 42),
                                  (1176, 'PER 100 G', 24)]:
                if active and y >= 1124 and elapsed < span * .45:
                    continue
                if y == 1176:
                    color = dark['gain'] if cheaper else dark['loss']
                    draw_tracked_text(draw, (mid, y), text, load_sans_font(theme_cfg, size), color,
                                      tracking=0.05, anchor='mm', uppercase=True)
                else:
                    color = dark['number'] if y == 1124 else dark['text']
                    draw_tabular_text(draw, (mid, y), text,
                                      fit_font(draw, theme_cfg, text, size, width - 48, mono=True),
                                      color, anchor='mm')


def _draw_comparison(draw, theme_cfg, chart, bounds, stage_box, elapsed=0.):
    left, right = bounds
    pal = get_palette(theme_cfg)
    callout_surface = 'dark' if pal.get('callout_surface') == 'dark' else 'light'
    card_tok = surface_tokens(callout_surface, theme_cfg)
    dark = surface_tokens('dark', theme_cfg)
    stage_top = stage_box[1]
    stage_bot = stage_box[3]

    if receipt := chart.get('receipt'):
        width = min(410, (right - left) // 2)
        x = left if chart.get('side', 'left') == 'left' else right - width
        y = max(stage_top + 28, 490)
        inner_left, inner_right = x + 24, x + width - 24
        bottom = min(stage_bot - 10, y + 104 + 74 * len(receipt))
        light = draw_editorial_plate(draw, (x, y, x + width, bottom), surface='light',
                                     radius=18, accent_bar=pal['teal_on_light'], theme_cfg=theme_cfg)
        title = chart.get('title', 'Receipt breakdown').upper()
        draw_tracked_text(draw, (inner_left, y + 46), title,
                          fit_font(draw, theme_cfg, title, 26, width - 56),
                          light['text'], tracking=0.05, anchor='lm', uppercase=True)
        for index, row in enumerate(receipt):
            age = elapsed - index * 0.22
            if age < 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            row_y = y + 98 + index * 72 + round(14 * (1.0 - u))
            if index == 2:
                for dash in range(inner_left, inner_right - 7, 15):
                    draw.line((dash, row_y - 16, dash + 7, row_y - 16), fill=light['border'], width=2)
            label_font = fit_font(draw, theme_cfg, row['label'], 26, width * 0.56)
            val_color = light['teal'] if index >= 2 else light['number']
            draw.text((inner_left, row_y + 13), row['label'], font=label_font, fill=light['muted'], anchor='lm')
            draw_tabular_text(draw, (inner_right, row_y + 13), row['value'],
                              fit_font(draw, theme_cfg, row['value'], 36, width * 0.40, mono=True),
                              val_color, anchor='rm')
        return

    # Side-by-side A-vs-B / two-person comparison cards
    if cards := chart.get('comparison_cards'):
        mid = (left + right) // 2
        if top_badge := chart.get('top_badge'):
            _draw_top_comparison_badge(draw, theme_cfg, top_badge, mid, 816)
        card_top = 870 if chart.get('top_badge') else 835
        card_bot = min(stage_bot - 10, 1230)
        card_w = (right - left - 22) // 2
        u_card = cubic_bezier_ease(elapsed / 0.30)
        dy = round(14 * (1.0 - u_card))
        tick_p = min(1.0, max(0.0, (elapsed - 0.15) / 1.25))
        card_vals = [_numeric_value(c.get('result', '')) for c in cards[:2]]
        max_card_val = max((abs(v) for v in card_vals if v is not None), default=1.0) or 1.0
        for i, card in enumerate(cards[:2]):
            cx0 = left + i * (card_w + 22)
            cx1 = cx0 + card_w
            cx_mid = (cx0 + cx1) // 2
            tone = card.get('tone', 'gain' if i == 0 else 'loss')
            accent_c = card_tok['gain'] if tone == 'gain' else card_tok['loss']
            draw_editorial_plate(draw, (cx0, card_top + dy, cx1, card_bot + dy),
                                 surface=callout_surface, radius=20, accent_bar=accent_c, theme_cfg=theme_cfg)
            tag = card.get('tag', f'OPTION {chr(65 + i)}').upper()
            draw_tracked_text(draw, (cx_mid, card_top + 36 + dy), tag,
                              fit_font(draw, theme_cfg, tag, 22, card_w - 36),
                              accent_c, tracking=0.05, anchor='mm', uppercase=True)
            title = card.get('title', '')
            if title:
                draw.text((cx_mid, card_top + 74 + dy), title,
                          font=fit_font(draw, theme_cfg, title, 28, card_w - 32),
                          fill=card_tok['text'], anchor='mm')
            for j, step in enumerate(card.get('steps', [])[:3]):
                sy = card_top + 124 + j * 42 + dy
                step_p = min(1.0, max(0.0, (elapsed - 0.10 * j) / 0.85))
                step_val = _tick_money_text(step.get('value', ''), step_p)
                draw.text((cx0 + 22, sy), step.get('label', ''),
                          font=fit_font(draw, theme_cfg, step.get('label', ''), 22, card_w * 0.48),
                          fill=card_tok['muted'], anchor='lm')
                draw_tabular_text(draw, (cx1 - 22, sy), step_val,
                                  fit_font(draw, theme_cfg, step.get('value', ''), 24, card_w * 0.44, mono=True),
                                  card_tok['text'], anchor='rm')
            if result := card.get('result'):
                res_y = card_bot - 52 + dy
                draw.line((cx0 + 20, res_y - 34, cx1 - 20, res_y - 34), fill=card_tok['border'], width=2)
                live_res = _tick_money_text(result, tick_p)
                draw_tabular_text(draw, (cx_mid - 16, res_y), live_res,
                                  fit_font(draw, theme_cfg, result, 42, card_w - 76, mono=True),
                                  accent_c, anchor='mm')
                if card_vals[i] is not None:
                    coins = max(1, round(5 * cubic_bezier_ease(tick_p) * abs(card_vals[i]) / max_card_val))
                    _draw_coin_stack(draw, cx1 - 36, res_y + 12, coins, accent_c, pal)
        return

    if steps := chart.get('equations'):
        mid = (left + right) // 2
        u_card = cubic_bezier_ease(elapsed / 0.30)
        if top_badge := chart.get('top_badge'):
            _draw_top_comparison_badge(draw, theme_cfg, top_badge, mid, 822)
        card_y = (876 if chart.get('top_badge') else 860) + round(14 * (1.0 - u_card))
        card_h = min(330, stage_bot - card_y - 8)
        draw_editorial_plate(draw, (left, card_y, right, card_y + card_h), surface=callout_surface,
                             radius=22, accent_bar=pal['accent'], theme_cfg=theme_cfg)
        title = chart['title'].upper()
        draw_tracked_text(draw, (mid, card_y + 42), title,
                          fit_font(draw, theme_cfg, title, 28, right - left - 64),
                          card_tok['number'], tracking=0.05, anchor='mm', uppercase=True)
        nums = [_numeric_value(r['value']) for r in chart['rows']]
        max_num = max((abs(n) for n in nums if n is not None), default=1.0) or 1.0
        for i, (row, equation) in enumerate(zip(chart['rows'], steps)):
            cx = left + (right - left) * (2 * i + 1) // 4
            row_u = cubic_bezier_ease((elapsed - 0.10 * i) / 0.28)
            dy = round(10 * (1.0 - row_u))
            draw_tracked_text(draw, (cx, card_y + 92 + dy), row['label'].upper(),
                              fit_font(draw, theme_cfg, row['label'].upper(), 26, mid - left - 44),
                              card_tok['text'], tracking=0.04, anchor='mm', uppercase=True)
            if elapsed >= 0.16 * i:
                draw_tabular_text(draw, (cx, card_y + 144 + dy), equation,
                                  fit_font(draw, theme_cfg, equation, 36, mid - left - 36, mono=True),
                                  card_tok['muted'], anchor='mm')
            if elapsed >= 0.35 + 0.16 * i:
                tick_p = min(1.0, max(0.0, (elapsed - (0.35 + 0.16 * i)) / 0.95))
                is_higher = len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1] and nums[i] > nums[1 - i]
                val_col = card_tok['loss'] if is_higher else card_tok['gain'] if (len(nums) == 2 and nums[0] != nums[1]) else card_tok['number']
                live_val = _tick_money_text(row['value'], tick_p)
                draw_tabular_text(draw, (cx, card_y + 204), live_val,
                                  fit_font(draw, theme_cfg, row['value'], 48, mid - left - 30, mono=True),
                                  val_col, anchor='mm')
                bar_w = mid - left - 68
                bar_x0 = cx - bar_w // 2
                draw.rounded_rectangle((bar_x0, card_y + 244, bar_x0 + bar_w, card_y + 256),
                                       radius=6, fill=card_tok['bg_alt'])
                if nums[i] is not None:
                    fill_w = max(16, round(bar_w * cubic_bezier_ease(tick_p) * min(1.0, abs(nums[i]) / max_num)))
                    draw.rounded_rectangle((bar_x0, card_y + 244, bar_x0 + fill_w, card_y + 256),
                                           radius=6, fill=val_col)
        draw.line((mid, card_y + 78, mid, card_y + card_h - 24), fill=card_tok['border'], width=2)
        return

    width = min(410, (right - left) // 2)
    x = left if chart.get('side', 'left') == 'left' else right - width
    y = max(stage_top + 28, 490)
    u_card = cubic_bezier_ease(elapsed / 0.28)
    card_y = y + round(14 * (1.0 - u_card))
    draw_editorial_plate(draw, (x, card_y, x + width, min(stage_bot - 10, card_y + 344)), surface=callout_surface,
                         radius=22, accent_bar=pal['teal'], theme_cfg=theme_cfg)
    inner_left, inner_right = x + 24, x + width - 24
    title = chart['title'].upper()
    draw_tracked_text(draw, (inner_left, card_y + 46), title,
                      fit_font(draw, theme_cfg, title, 26, inner_right - inner_left - 16),
                      card_tok['number'], tracking=0.05, anchor='lm', uppercase=True)
    nums = [_numeric_value(r['value']) for r in chart['rows']]
    max_num = max((abs(n) for n in nums if n is not None), default=1.0) or 1.0
    for index, row in enumerate(chart['rows']):
        age = elapsed - index * 0.20
        if age < 0:
            continue
        row_u = cubic_bezier_ease(age / 0.26)
        row_y = card_y + 92 + index * 114 + round(10 * (1.0 - row_u))
        draw.line((inner_left, row_y, inner_right, row_y), fill=card_tok['border'], width=2)
        label, value = row['label'], row['value']
        val_col = card_tok['number']
        if len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1]:
            val_col = card_tok['loss'] if nums[index] > nums[1 - index] else card_tok['gain']
        draw.text((inner_left, row_y + 44), label,
                  font=fit_font(draw, theme_cfg, label, 26, width * 0.48 - 22),
                  fill=card_tok['muted'], anchor='lm')
        draw_tabular_text(draw, (inner_right, row_y + 44), value,
                          fit_font(draw, theme_cfg, value, 46, width * 0.52 - 36, mono=True),
                          val_col, anchor='rm')
        if nums[index] is not None:
            bar_w = inner_right - inner_left
            fill_w = max(18, round(bar_w * min(1.0, abs(nums[index]) / max_num)))
            draw.rounded_rectangle((inner_left, row_y + 84, inner_right, row_y + 94), radius=5, fill=card_tok['bg_alt'])
            draw.rounded_rectangle((inner_left, row_y + 84, inner_left + fill_w, row_y + 94), radius=5, fill=val_col)


def _draw_editorial_timeline(draw, theme_cfg, timeline_box, progress: float, milestones: list[str] | None = None):
    """Draw a thin (3 px) Claude-inspired editorial timeline bar with crisp milestone nodes and tabular labels."""
    x0, y0, x1, y1 = timeline_box
    pal = get_palette(theme_cfg)
    nodes = milestones if milestones and len(milestones) >= 2 else ['HOOK', 'TRAP', 'MATH', 'PAYOFF']
    p = max(0.0, min(1.0, float(progress)))
    track_y = y0 + 14
    track_h = 3
    draw.rounded_rectangle((x0, track_y, x1, track_y + track_h), radius=2, fill=pal['border'])
    fill_w = round((x1 - x0) * p)
    if fill_w > 2:
        draw.rounded_rectangle((x0, track_y, x0 + fill_w, track_y + track_h), radius=2, fill=pal['accent'])

    n = len(nodes)
    active_node = min(n - 1, int(p * n)) if p < 1.0 else n - 1
    lbl_font = load_sans_font(theme_cfg, 20)
    for idx, label in enumerate(nodes):
        frac = idx / max(1, n - 1)
        nx = round(x0 + (x1 - x0) * frac)
        ny = track_y + track_h // 2
        if idx == active_node:
            draw.ellipse((nx - 10, ny - 10, nx + 10, ny + 10), fill=pal['bg'], outline=pal['accent'], width=3)
            draw.ellipse((nx - 5, ny - 5, nx + 5, ny + 5), fill=pal['accent'])
            lbl_col = pal['ink']
        elif frac <= p:
            draw.ellipse((nx - 6, ny - 6, nx + 6, ny + 6), fill=pal['accent'])
            lbl_col = pal['muted']
        else:
            draw.ellipse((nx - 6, ny - 6, nx + 6, ny + 6), fill=pal['bg'], outline=pal['border'], width=2)
            lbl_col = pal['muted']

        anchor = 'lm' if idx == 0 else ('rm' if idx == n - 1 else 'mm')
        draw_tabular_text(draw, (nx, track_y + 28), str(label), lbl_font, lbl_col, anchor=anchor)


def _draw_karaoke_caption(draw, theme_cfg, text, timings, t, caption_box):
    """Render stable 2-3 word chunks in the lower safe zone with the active spoken word in #E0A938."""
    text = strip_banned_meta_labels(text) if text else ''
    if not text:
        return
    left, top_y, right, bot_y = caption_box
    center = (left + right) / 2
    max_width = right - left - 64
    tokens = [strip_banned_meta_labels(timing['word']) for timing in timings] if timings else text.split()
    tokens = [tok for tok in tokens if tok]
    if not tokens:
        return
    # Keep chunks stable at 2-3 words without word-by-word pop-in flicker.
    font = load_sans_font(theme_cfg, 48)
    joined = ' '.join(tokens)
    font = fit_font(draw, theme_cfg, joined, 48, max_width)
    gap = 16
    words_layout = []
    total_w = sum(draw.textlength(w, font=font) for w in tokens) + gap * max(0, len(tokens) - 1)
    if total_w <= max_width:
        x = center - total_w / 2
        baseline = (top_y + bot_y) / 2 + 12
        for index, word in enumerate(tokens):
            w_len = draw.textlength(word, font=font)
            timing = timings[index] if timings and index < len(timings) else None
            words_layout.append((word, w_len, x, baseline, timing))
            x += w_len + gap
    else:
        lines = [[]]
        widths = [0.0]
        for index, word in enumerate(tokens):
            w_len = draw.textlength(word, font=font)
            if lines[-1] and widths[-1] + gap + w_len > max_width:
                lines.append([])
                widths.append(0.0)
            widths[-1] += w_len + (gap if lines[-1] else 0)
            lines[-1].append((index, word, w_len))
        line_h = 56
        start_y = (top_y + bot_y) / 2 - (len(lines) - 1) * line_h / 2 + 12
        for li, (line, lw) in enumerate(zip(lines, widths)):
            x = center - lw / 2
            baseline = start_y + li * line_h
            for index, word, w_len in line:
                timing = timings[index] if timings and index < len(timings) else None
                words_layout.append((word, w_len, x, baseline, timing))
                x += w_len + gap

    plate_box = (
        round(min(item[2] for item in words_layout) - 28),
        round(min(item[3] for item in words_layout) - 48),
        round(max(item[2] + item[1] for item in words_layout) + 28),
        round(max(item[3] for item in words_layout) + 18),
    )
    draw_editorial_plate(draw, plate_box, surface='dark', radius=20, theme_cfg=theme_cfg)
    pal = get_palette(theme_cfg)
    ivory_rgb = pal['light_ink']
    gold_rgb = pal['gold']
    for word, _, x, baseline, timing in words_layout:
        active = bool(timing and timing['start'] <= t < timing['end'])
        color = gold_rgb if active else ivory_rgb
        draw.text((x, baseline), word, font=font, fill=color, anchor='ls')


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


def compute_finley_placement(stage_box, bounds, chart, bag_offers, choices, shot_role, is_hook, shot_time):
    """Compute Finley's size and top-left anchor so his head and feet stay strictly inside stage_box."""
    center = sum(bounds) // 2
    stage_top, stage_bot = stage_box[1], stage_box[3]
    beat_ease = cubic_bezier_ease(min(1.0, shot_time / 0.42))

    has_bottom_cards = bool(
        bag_offers or choices or (chart and (chart.get('equations') or chart.get('comparison_cards')))
    )
    if has_bottom_cards:
        has_top_badge = bool(chart and chart.get('top_badge'))
        size = 470 if has_top_badge else (510 if shot_role != 'escalation' else 530)
        finley_x = center - (round(36 * beat_ease) if shot_role == 'escalation' else 0)
        finley_y = stage_top - round(size * HEAD_TOP_NORM) + 6
    elif chart:
        size = 660
        spread = (bounds[1] - bounds[0]) // 4
        finley_x = center + (spread if chart.get('side', 'left') == 'left' else -spread)
        finley_y = stage_top - round(size * HEAD_TOP_NORM) + 42
    elif is_hook:
        size = 860
        finley_x = center
        finley_y = stage_top - round(size * HEAD_TOP_NORM) + 18
    elif shot_role == 'payoff':
        size = round(760 + 28 * beat_ease)
        finley_x = center
        finley_y = stage_top - round(size * HEAD_TOP_NORM) + 32
    elif shot_role == 'outro':
        size = round(740 + 24 * beat_ease)
        finley_x = center
        finley_y = stage_top - round(size * HEAD_TOP_NORM) + 28
    else:
        size = 760
        finley_x = center
        finley_y = stage_top - round(size * HEAD_TOP_NORM) + 36

    # Clamp feet inside stage_bot
    max_finley_y = stage_bot - round(size * FEET_BOT_NORM) - 6
    finley_y = min(finley_y, max_finley_y)
    min_finley_y = stage_top - round(size * HEAD_TOP_NORM) + 4
    finley_y = max(finley_y, min_finley_y)
    return finley_x, finley_y, size


def render_frame(theme_cfg, scene_name, pose_name, badge_text, caption_text, is_speaking, frame_idx,
                 camera_motion='steady', beat_progress=0.0, prev_pose=None, pose_blend=1.0,
                 word_timings=None, current_t=0.0, is_hook=False, chart=None, pose_elapsed=0.0,
                 previous_pose_elapsed=0.0, speech_energy=None, bag_offers=None, worked_bags=0,
                 choices=None, shot_role=None, shot_time=0., shot_span=1., micro_tag=None,
                 timeline_progress=None, milestones=None, shot_recipe=None, chart_elapsed=None,
                 manim_frame_path=None):
    visuals = theme_cfg['visuals']
    w, h = visuals['resolution']
    pal = get_palette(theme_cfg)
    act_top, act_bot = act_backdrop_colors(shot_role, pal)
    act_pal = {**pal, 'bg_top': act_top, 'bg_bot': act_bot}
    boxes = shorts_safe_boxes(theme_cfg)
    bounds = (boxes['header'][0], boxes['header'][2])
    recipe = resolve_shot_recipe(shot_role, shot_recipe)
    effective_chart_t = shot_time if chart_elapsed is None else chart_elapsed
    canvas = Image.new('RGBA', (w, h), pal['bg'])
    draw = ImageDraw.Draw(canvas, 'RGBA')

    if scene_name == 'cafe':
        _draw_cafe_scene(draw, w, h, act_pal, theme_cfg)
    elif scene_name == 'checkout_counter':
        _draw_checkout_scene(draw, w, h, act_pal, theme_cfg)
    elif scene_name == 'apartment_tour':
        _draw_ivory_backdrop(draw, w, h, act_top, act_bot)
        draw.rectangle((610, 310, 980, 900), fill='#EAE6DA', outline=pal['border'], width=8)
        draw.line((795, 310, 795, 900), fill=pal['border'], width=5)
        draw.polygon([(610, 900), (980, 900), (480, 1190), (80, 1190)], fill=(224, 169, 56, 22))
    elif scene_name == 'office_desk':
        _draw_office_scene(draw, w, h, act_pal, theme_cfg)
    elif scene_name == 'grocery_aisle':
        _draw_grocery_scene(draw, w, h, act_pal, theme_cfg)
    elif scene_name == 'living_room_storm':
        _draw_living_room_storm_scene(draw, w, h, frame_idx, act_pal, theme_cfg)
    elif scene_name == 'explainer':
        _draw_explainer_scene(draw, w, h, act_pal)
    elif scene_name != 'thinking_pause':
        _draw_custom_scene(draw, w, h, scene_name, act_pal)
    else:
        _draw_ivory_backdrop(draw, w, h, act_top, act_bot)

    canvas = _apply_camera_motion(canvas, camera_motion, beat_progress, w, h)
    motion = visuals.get('mascot_motion', {})
    prop_palette = {
        'escalation': pal['gold'],
        'payoff': pal['teal'],
        'outro': pal['surface'],
    }
    prop_color = prop_palette.get(shot_role) if (shot_role == 'escalation' and (bag_offers or choices)) or shot_role in ('payoff', 'outro') else None
    rig = render_finley_rig(
        prev_pose or pose_name, pose_name, pose_blend, is_speaking, frame_idx,
        fps=visuals.get('fps', 30), pose_elapsed=pose_elapsed, previous_pose_elapsed=previous_pose_elapsed,
        pointing_period=max(0.2, float(motion.get('pointing_period_sec', 2.4))),
        speech_energy=speech_energy, tie_hex=visuals.get('accent_tie_hex', '#1D5CE6'),
        prop_color=prop_color,
        prop_progress=shot_time,
    )
    finley_x, finley_y, size = compute_finley_placement(
        boxes['stage'], bounds, chart, bag_offers, choices, shot_role, is_hook, shot_time
    )

    glow_layer = Image.new('RGBA', (w, h))
    _draw_studio_glow(ImageDraw.Draw(glow_layer, 'RGBA'), finley_x, finley_y + round(size * 0.45))
    canvas.alpha_composite(glow_layer)

    target_w = int(rig.width * size / rig.height)
    resized = rig.resize((target_w, size), Image.Resampling.LANCZOS)
    shadow = Image.new('RGBA', (round(size * 0.30), round(size * 0.045)))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.ellipse((0, 0, shadow.width - 1, shadow.height - 1), fill=(31, 30, 29, 42))
    canvas.alpha_composite(shadow, (finley_x - shadow.width // 2,
                                    finley_y + round(size * FEET_BOT_NORM) - shadow.height // 2))
    canvas.alpha_composite(resized, (finley_x - target_w // 2, finley_y))

    # Optional Manim transparent math curve overlay (or deterministic Pillow curve fallback)
    if chart and (chart.get('curve_a') or chart.get('comparison_cards')):
        curve_a = chart.get('curve_a') or [1.0, 1.45, 2.15, 3.2]
        curve_b = chart.get('curve_b') or [1.0, 1.0, 1.4, 2.0]
        curve_box = (bounds[0] + 18, boxes['stage'][1] + 50, bounds[0] + 240, boxes['stage'][1] + 150)
        curve_prog = min(1.0, effective_chart_t / 1.4)
        curve_img = build_manim_or_fallback_overlay(
            theme_cfg, curve_a, curve_b, curve_box, curve_prog, manim_frame_path=manim_frame_path
        )
        canvas.alpha_composite(curve_img, (curve_box[0], curve_box[1]))

    frame = canvas.convert('RGB')
    if chart and pose_blend < 1.0:
        card_layer = Image.new('RGBA', (w, h))
        _draw_comparison(ImageDraw.Draw(card_layer), theme_cfg, chart, bounds, boxes['stage'], effective_chart_t)
        alpha = cubic_bezier_ease(pose_blend)
        card_layer.putalpha(card_layer.getchannel('A').point(lambda value: round(value * alpha)))
        frame.paste(card_layer, (0, 0), card_layer)
    elif chart:
        _draw_comparison(ImageDraw.Draw(frame), theme_cfg, chart, bounds, boxes['stage'], effective_chart_t)

    overlay = ImageDraw.Draw(frame)
    draw_paper_cutout_prop(overlay, theme_cfg, recipe, shot_role, boxes['stage'], shot_time, shot_span)
    if bag_offers:
        _draw_bag_choice(overlay, theme_cfg, bag_offers, worked_bags, bounds, shot_time, shot_span, shot_role)
    elif choices:
        width = (bounds[1] - bounds[0] - 20) // 2
        light = surface_tokens('light', theme_cfg)
        for i, label in enumerate(choices):
            dx, dy = deck_deal_offset(i, shot_time) if recipe == 'deck-deal-fly-in' else (0, round(14 * (1.0 - cubic_bezier_ease(shot_time / 0.28))))
            x = bounds[0] + i * (width + 20) + dx
            draw_editorial_plate(overlay, (x, 960 + dy, x + width, 1148 + dy),
                                 surface='light', radius=20, accent_bar=light['accent'], theme_cfg=theme_cfg)
            overlay.rounded_rectangle((x + 20, 982 + dy, x + 64, 1018 + dy), radius=10, fill=light['accent'])
            overlay.text((x + 42, 1000 + dy), chr(65 + i), fill=pal['light_ink'],
                         font=load_sans_font(theme_cfg, 24), anchor='mm')
            draw_tabular_text(overlay, (x + width // 2, 1080 + dy), label,
                              fit_font(overlay, theme_cfg, label, 46, width - 36, mono=True),
                              light['text'], anchor='mm')

    _draw_headline(overlay, theme_cfg, badge_text, boxes['header'], is_hook, micro_tag=micro_tag)
    if timeline_progress is not None:
        tl_milestones = milestones or (chart.get('milestones') if isinstance(chart, dict) else None)
        _draw_editorial_timeline(overlay, theme_cfg, boxes['timeline'], timeline_progress, tl_milestones)
    _draw_karaoke_caption(overlay, theme_cfg, caption_text, word_timings, current_t, boxes['caption'])
    return frame
