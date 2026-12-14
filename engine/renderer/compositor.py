import hashlib
import math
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
    tabular_text_length,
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


def _draw_studio_glow(draw, cx, cy, rx=300, ry=350):
    for step in range(6, 0, -1):
        frac = step / 6.0
        alpha = round(14 * (1.0 - frac * 0.7))
        draw.ellipse(
            (cx - rx * frac, cy - ry * frac, cx + rx * frac, cy + ry * frac),
            fill=(224, 169, 56, alpha),
        )


def _draw_cafe_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    draw.ellipse((680, 240, 1020, 580), fill=(224, 169, 56, 18))
    draw.rectangle([(0, 1236), (w, 1266)], fill='#ECE8DC', outline=pal['border'], width=1)
    draw.rectangle([(0, 1266), (w, h)], fill='#F2EFE6')
    cup_x, cup_y = 770, 1118
    draw.polygon([(cup_x, cup_y), (cup_x + 82, cup_y), (cup_x + 68, cup_y + 115), (cup_x + 14, cup_y + 115)],
                 fill='#FAF9F5', outline=pal['ink'], width=1)
    draw.polygon([(cup_x + 6, cup_y + 34), (cup_x + 76, cup_y + 34), (cup_x + 70, cup_y + 82), (cup_x + 12, cup_y + 82)],
                 fill=pal['terracotta'])
    draw.text((cup_x + 41, cup_y + 58), 'CAFE', font=load_sans_font(theme_cfg, 16), fill='#FAF9F5', anchor='mm')


def _draw_living_room_storm_scene(draw, w, h, frame_idx, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    wx = 640
    draw.rectangle([(wx, 390), (wx + 340, 780)], fill='#E7EDF0', outline=pal['border'], width=2)
    draw.line([(wx + 170, 390), (wx + 170, 780)], fill=pal['border'], width=1)
    rng = random.Random(wx)
    for _ in range(14):
        rx = rng.randint(wx + 24, wx + 310)
        ry = 410 + (rng.randrange(330) + frame_idx * 10) % 330
        draw.line([(rx, ry), (rx - 10, ry + 24)], fill=pal['teal'], width=2)
    draw.rectangle([(0, 1110), (w, h)], fill='#F2EFE6')
    draw.line([(0, 1110), (w, 1110)], fill=pal['border'], width=1)
    draw.rounded_rectangle([(650, 896), (1015, 1085)], radius=26, fill='#ECE8DC', outline=pal['border'], width=1)
    draw.rounded_rectangle([(620, 980), (1035, 1098)], radius=20, fill='#E3DEC9', outline=pal['border'], width=1)
    draw.line([(660, 1038), (1000, 1038)], fill=pal['border'], width=1)


def _draw_checkout_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    draw.rounded_rectangle([(690, 1055), (935, 1255)], radius=18, fill=pal['surface'], outline=pal['border'], width=1)
    draw.rectangle([(716, 1080), (909, 1174)], fill=pal['dark_surface'], outline=pal['dark_border'], width=1)
    draw.line([(744, 1112), (880, 1112)], fill=pal['teal_bright'], width=2)
    draw.line([(744, 1142), (840, 1142)], fill=pal['gold'], width=2)
    draw.rectangle([(0, 1255), (w, h)], fill='#EFECE3')
    draw.line([(0, 1255), (w, 1255)], fill=pal['border'], width=1)


def _draw_office_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    draw.rectangle([(0, 1060), (w, h)], fill='#F2EFE6')
    draw.line([(0, 1060), (w, 1060)], fill=pal['border'], width=1)
    draw.rectangle([(730, 1015), (748, 1165)], fill='#C9C3B6')
    draw.rectangle([(971, 1015), (989, 1165)], fill='#C9C3B6')
    draw.rounded_rectangle([(710, 996), (1010, 1018)], radius=6, fill='#E6E2D5', outline=pal['border'], width=1)
    draw.rounded_rectangle([(764, 886), (955, 992)], radius=10, fill=pal['dark_surface'], outline=pal['dark_border'], width=1)
    draw.rounded_rectangle([(774, 896), (945, 982)], radius=6, fill='#252321')
    draw.line([(794, 926), (912, 926)], fill=pal['gold'], width=2)
    draw.line([(794, 952), (884, 952)], fill=pal['teal_bright'], width=2)


def _draw_grocery_scene(draw, w, h, pal, theme_cfg):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    packs = [('#ECE8DC', pal['border'], '300G'), ('#F0EEE6', '#CFC8B4', '400G'), ('#E5EFEC', '#B3CEC8', '100G')]
    lbl_font = load_sans_font(theme_cfg, 14)
    cx = w // 2
    offsets = (-410, -260, -110, 110, 260, 410)
    for row, shelf in enumerate((640, 960, 1280)):
        for column, dx in enumerate(offsets):
            fill, edge, tag = packs[(column + row) % len(packs)]
            pack_w = 74 + 10 * ((column + 2 * row) % 3)
            x = cx + dx - pack_w // 2
            top = shelf - 94 - 12 * ((column + row) % 3)
            draw.rounded_rectangle((x, top, x + pack_w, shelf + 1), radius=8, fill=fill, outline=edge, width=1)
            draw.rectangle((x + 1, top + 14, x + pack_w - 1, top + 20), fill=edge)
            draw.rounded_rectangle((x + 10, top + 38, x + pack_w - 10, top + 70), radius=4, fill='#FAF9F5', outline=edge, width=1)
            draw_tabular_text(draw, (x + pack_w // 2, top + 54), tag, lbl_font, pal['ink'], anchor='mm')
        draw.rectangle((0, shelf, w, shelf + 10), fill='#E6E2D5')
        draw.line((0, shelf + 10, w, shelf + 10), fill=pal['border'], width=1)


def _draw_explainer_scene(draw, w, h, pal):
    # Pure Warm Editorial Ivory canvas with zero heavy background graph grids.
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])


def _draw_custom_scene(draw, w, h, scene_name, pal):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    digest = int(hashlib.md5(scene_name.encode('utf-8')).hexdigest(), 16)
    accent = pal['teal'] if digest % 2 == 0 else pal['terracotta']
    draw.ellipse((740, 260, 1040, 560), fill=(*tuple(int(accent.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4)), 14))


def _draw_headline(draw, theme_cfg, text, header_box, is_hook, micro_tag=None, canvas_w: int = 1080):
    """Render Option A Pure Editorial Magazine headlines and subtle @MARGINOFMATH mark centered via true bbox math."""
    del micro_tag  # Stacked sub-pills beneath top headers are permanently disabled.
    left, top_y, right, bot_y = header_box
    center = canvas_w // 2
    max_width = right - left - 32
    pal = get_palette(theme_cfg)
    text = strip_banned_meta_labels(text) if text else ''
    if not text:
        return

    # Subtle, understated editorial channel mark centered via exact tracked bounding-box width.
    if text.strip().lower().startswith('@marginofmath'):
        mark_font = load_sans_font(theme_cfg, 22)
        upper_mark = text.strip().upper()
        mark_w = tracked_text_length(draw, upper_mark, mark_font, tracking=0.08)
        start_x = (canvas_w - mark_w) / 2.0
        draw_tracked_text(draw, (start_x, top_y + 38), upper_mark, mark_font, pal['muted'],
                          tracking=0.08, anchor='lm', uppercase=True)
        rule_half = max(96, round(mark_w * 0.56))
        draw.line((center - rule_half, top_y + 62, center + rule_half, top_y + 62), fill=pal['border'], width=1)
        return

    if not is_hook:
        # Clean editorial headline with thin 1px hairline divider instead of a heavy banner pill.
        draw.rounded_rectangle((center - 28, top_y + 4, center + 28, top_y + 7), radius=2, fill=pal['accent'])
        font = fit_font(draw, theme_cfg, text, 46, max_width, serif=True)
        draw_tabular_text(draw, (center, top_y + 48), text, font, pal['ink'], anchor='mm')
        draw.line((left, top_y + 88, right, top_y + 88), fill=pal['border'], width=1)
        return

    # Classic editorial serif for 3-6 word hooks
    words = text.split()
    font = load_serif_font(theme_cfg, 62)
    lines = [text]
    if draw.textlength(text, font=font) > max_width and len(words) > 1:
        pairs = [(' '.join(words[:i]), ' '.join(words[i:])) for i in range(1, len(words))]
        lines = min(pairs, key=lambda pair: max(draw.textlength(line, font=font) for line in pair))
    widest = max(lines, key=lambda line: draw.textlength(line, font=font))
    font = fit_font(draw, theme_cfg, widest, 62 if len(lines) == 1 else 46, max_width, serif=True)
    draw.rounded_rectangle((center - 36, top_y, center + 36, top_y + 4), radius=2, fill=pal['accent'])
    line_start_y = top_y + (44 if len(lines) == 1 else 38)
    line_step_y = 48 if len(lines) > 1 else 56
    for i, line in enumerate(lines):
        draw_tabular_text(draw, (center, line_start_y + i * line_step_y), line, font, pal['ink'], anchor='mm')
    rule_y = min(bot_y - 6, line_start_y + (len(lines) - 1) * line_step_y + 34)
    draw.line((left, rule_y, right, rule_y), fill=pal['border'], width=1)


def _numeric_value(text: str) -> float | None:
    cleaned = re.sub(r'[^0-9.\-]', '', str(text))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


VISUAL_INTERRUPT_INTERVAL_SEC = 5.0


def _tick_money_range(target_text: str, progress: float, start_ratio: float = 0.0) -> str:
    """Interpolate a currency/numeric figure smoothly with cubic-bezier easing for live-ticking counters."""
    p = max(0.0, min(1.0, float(progress)))
    if p >= 0.999:
        return target_text
    m = re.match(r'^([^\d\-]*?)(\-?\d+(?:,\d{3})*(?:\.\d+)?)(.*)$', str(target_text).strip())
    if not m:
        return target_text
    prefix, num_str, suffix = m.group(1), m.group(2), m.group(3)
    raw = float(num_str.replace(',', ''))
    ratio = max(0.0, min(1.0, float(start_ratio)))
    cur = raw * (ratio + (1.0 - ratio) * cubic_bezier_ease(p))
    decimals = len(num_str.split('.')[1]) if '.' in num_str else 0
    has_comma = ',' in num_str
    if decimals > 0:
        formatted = f'{cur:,.{decimals}f}' if has_comma else f'{cur:.{decimals}f}'
    else:
        formatted = f'{round(cur):,}' if has_comma else f'{round(cur)}'
    return f'{prefix}{formatted}{suffix}'


def _tick_money_text(target_text: str, progress: float) -> str:
    """Interpolate a currency/numeric figure from zero with cubic-bezier easing."""
    return _tick_money_range(target_text, progress, start_ratio=0.0)


def resolve_visual_interrupt_state(
    t_sec: float,
    *,
    pose_name: str = 'explaining',
    shot_role: str | None = None,
    chart: dict | None = None,
    interval_sec: float = VISUAL_INTERRUPT_INTERVAL_SEC,
) -> dict:
    """Return deterministic 6s-cadence pattern-interrupt phase and Finley pose shift."""
    t = max(0.0, float(t_sec or 0.0))
    interval = min(6.0, max(1.0, float(interval_sec)))
    phase_idx = int(t // interval)
    phase_elapsed = t - phase_idx * interval

    if isinstance(chart, dict) or str(pose_name).startswith('explaining_chart_'):
        side = chart.get('side', 'right') if isinstance(chart, dict) else ('left' if 'left' in str(pose_name) else 'right')
        chart_pose = f'explaining_chart_{side}'
        candidates = [pose_name, chart_pose, 'pointing_b', 'explaining']
    elif shot_role == 'escalation':
        candidates = [pose_name, 'explaining', 'looking_right', 'stressed', 'pointing_right']
    elif shot_role in ('payoff', 'outro'):
        candidates = [pose_name, 'explaining', 'pointing_right', 'confident']
    elif shot_role == 'hook':
        candidates = [pose_name, 'explaining', 'confident']
    else:
        candidates = [pose_name, 'explaining', 'looking_right']

    pose_cycle: list[str] = []
    for cand in candidates:
        if cand and cand not in pose_cycle:
            pose_cycle.append(cand)
    target_pose = pose_cycle[phase_idx % len(pose_cycle)]
    prev_phase_pose = pose_cycle[(phase_idx - 1) % len(pose_cycle)] if phase_idx > 0 else pose_name
    return {
        'phase_idx': phase_idx,
        'phase_elapsed': phase_elapsed,
        'pose': target_pose,
        'prev_pose': prev_phase_pose,
    }


def _draw_coin_stack(draw, cx: int, base_y: int, count: int, fill_hex: str, pal: dict) -> None:
    """Draw a crisp paper-cutout stack of coins/bills that scales cleanly with balance."""
    n = max(1, min(6, count))
    for k in range(n):
        cy = base_y - k * 6
        draw.ellipse((cx - 16, cy - 5, cx + 16, cy + 5), fill=fill_hex, outline=pal['ink'], width=1)


def _draw_top_comparison_badge(draw, theme_cfg, text, center_x, top_y, col_left, col_right):
    cleaned = strip_banned_meta_labels(text)
    if not cleaned:
        return
    pal = get_palette(theme_cfg)
    upper = cleaned.upper()
    font = fit_font(draw, theme_cfg, upper, 20, max(160, col_right - col_left - 24))
    draw_tracked_text(draw, (center_x, top_y + 14), upper, font, pal['muted'],
                      tracking=0.06, anchor='mm', uppercase=True)
    draw.line((col_left, top_y + 32, col_right, top_y + 32), fill=pal['border'], width=1)


def stage_card_bounds(stage_box, bounds, chart, bag_offers, choices, *, is_hook: bool = False) -> tuple[int, int, int, int] | None:
    """Return the bounding box of active editorial cards/choices, or None when absent."""
    if not (bag_offers or choices or chart):
        return None
    stage_top, stage_bot = stage_box[1], stage_box[3]
    if is_hook and choices and not (chart or bag_offers):
        return (bounds[0], stage_top + 16, bounds[1], stage_top + 236)
    col_left = max(bounds[0] + 350, 440)
    col_right = bounds[1]
    top = stage_top + 24
    bot = stage_bot - 16
    return (col_left, top, col_right, bot)


_LOSS_CUE_RE = re.compile(r'\b(?:debt|apr|interest|fee|trap|loss|cost|waste|minimum|penalty|markup|late)\b', re.I)
_GAIN_CUE_RE = re.compile(r'\b(?:cash|save|saved|buffer|smart|gain|invest|yield|all-in|early|compound)\b', re.I)
_CLASH_NUM_RE = re.compile(r'(?:[$£€]\s*)?\d+(?:,\d{3})*(?:\.\d+)?(?:\s*%|[KkMmBb]|x)?')


def _infer_hook_choice_tones(choices: list, choice_tones: list[str] | None = None) -> tuple[str, str]:
    """Resolve terracotta ('loss') vs teal ('gain') tones for the two Frame-1 clash cards."""
    if isinstance(choice_tones, (list, tuple)) and len(choice_tones) >= 2:
        t0 = 'loss' if str(choice_tones[0]).lower() == 'loss' else 'gain'
        t1 = 'loss' if str(choice_tones[1]).lower() == 'loss' else 'gain'
        return t0, t1
    if len(choices) >= 2 and isinstance(choices[0], dict) and isinstance(choices[1], dict):
        t0 = 'loss' if choices[0].get('tone') == 'loss' else 'gain'
        t1 = 'loss' if choices[1].get('tone') == 'loss' else 'gain'
        return t0, t1
    c0 = str(choices[0]) if len(choices) > 0 else ''
    c1 = str(choices[1]) if len(choices) > 1 else ''
    if _LOSS_CUE_RE.search(c0) and _GAIN_CUE_RE.search(c1):
        return 'loss', 'gain'
    return 'gain', 'loss'


def _split_clash_anchor(label: str) -> tuple[str, str]:
    """Split a choice label into (context_text, primary_dollar_or_percent_anchor)."""
    matches = list(_CLASH_NUM_RE.finditer(label))
    if not matches:
        return '', label.strip()
    # Prefer currency or percentage tokens over weight/count numbers when multiple exist.
    primary = next(
        (m for m in matches if any(sym in m.group(0) for sym in ('$','£','€','%'))),
        matches[-1],
    )
    anchor = primary.group(0).strip()
    ctx = (label[:primary.start()] + ' ' + label[primary.end():]).strip()
    ctx = re.sub(r'\s{2,}', ' ', ctx).strip(' ·:-')
    return ctx, anchor


def _draw_bag_choice(draw, theme_cfg, offers, worked, col_box, elapsed, span, role):
    col_left, col_top, col_right, col_bot = col_box
    col_mid = (col_left + col_right) // 2
    width = col_right - col_left
    card_h = min(370, (col_bot - col_top - 24) // 2)
    light = surface_tokens('light', theme_cfg)
    dark = surface_tokens('dark', theme_cfg)
    pal = get_palette(theme_cfg)
    for index, offer in enumerate(offers[:2]):
        active = index == worked - 1 and role == 'revelation'
        lift = cubic_bezier_ease((elapsed - .08) / .34) if active else 0.0
        y0 = col_top + index * (card_h + 24) - round(10 * lift)
        y1 = y0 + card_h
        grams, price = offer['grams'], offer['price']
        portions = grams // 100
        cheaper = price / grams < offers[1 - index]['price'] / offers[1 - index]['grams']
        edge = pal['teal_on_light'] if index == 0 else pal['accent']
        draw_editorial_plate(draw, (col_left, y0, col_right, y1), surface='light',
                             radius=16, accent_bar=edge, theme_cfg=theme_cfg)
        draw_tracked_text(draw, (col_left + 24, y0 + 34), f'{grams} G PACK',
                          fit_font(draw, theme_cfg, f'{grams} G PACK', 24, width * 0.52),
                          light['teal'], tracking=0.05, anchor='lm', uppercase=True)
        price_size = 64 if role == 'escalation' and index == 1 else 54
        draw_tabular_text(draw, (col_right - 24, y0 + 44), f'${price}',
                          load_mono_font(theme_cfg, price_size), light['text'], anchor='rm')
        draw.line((col_left + 22, y0 + 82, col_right - 22, y0 + 82), fill=light['border'], width=1)
        if index < worked and (not active or elapsed >= min(.36, span * .1)):
            box_edge = dark['gain'] if cheaper else dark['loss']
            draw_editorial_plate(draw, (col_left + 16, y0 + 96, col_right - 16, y1 - 16),
                                 surface='dark', radius=12, accent_bar=box_edge, theme_cfg=theme_cfg)
            draw_tabular_text(draw, (col_mid, y0 + 138), f'{portions} x 100 g',
                              fit_font(draw, theme_cfg, f'{portions} x 100 g', 28, width - 64, mono=True),
                              dark['text'], anchor='mm')
            if not active or elapsed >= span * .45:
                eq = f'${price} / {portions} = ${price / portions:.2f}'
                draw_tabular_text(draw, (col_mid, y0 + 194), eq,
                                  fit_font(draw, theme_cfg, eq, 38, width - 56, mono=True),
                                  dark['number'], anchor='mm')
                draw_tracked_text(draw, (col_mid, y1 - 44), 'PER 100 G',
                                  load_sans_font(theme_cfg, 20),
                                  dark['gain'] if cheaper else dark['loss'],
                                  tracking=0.05, anchor='mm', uppercase=True)


_DIGIT_WORDS = {
    0: ('zero',), 1: ('one',), 2: ('two', 'bucks', 'buck'), 3: ('three',), 4: ('four',),
    5: ('five',), 6: ('six',), 7: ('seven',), 8: ('eight',), 9: ('nine',),
    10: ('ten',), 11: ('eleven',), 12: ('twelve',), 13: ('thirteen',), 14: ('fourteen',),
    15: ('fifteen',), 16: ('sixteen',), 17: ('seventeen',), 18: ('eighteen',), 19: ('nineteen',),
    20: ('twenty',), 30: ('thirty',), 40: ('forty',), 50: ('fifty',),
    60: ('sixty',), 70: ('seventy',), 80: ('eighty',), 90: ('ninety',),
    100: ('hundred',), 300: ('300', 'three'), 400: ('400', 'four'),
}
_SYNC_STOPWORDS = frozenset({
    'for', 'the', 'and', 'per', 'bag', 'pack', 'option', 'cost', 'price', 'total',
    'portions', 'portion', 'pay', 'spend', 'get', 'with', 'out', 'dollars', 'dollar', 'grams', 'gram',
})
_PAYOFF_DELTA_RE = re.compile(
    r'^(?:fifty|cents|adds?|extra|difference|markup|gap|more|less|cheaper|saves?|costs?|costing|double|twice|three)$',
    re.IGNORECASE,
)


def _extract_sync_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw_tok in re.findall(r'[a-z0-9]+(?:\.[0-9]+)?', (text or '').casefold()):
        if raw_tok in _SYNC_STOPWORDS:
            continue
        tokens.add(raw_tok)
        if re.fullmatch(r'\d+(?:\.\d+)?', raw_tok):
            val = float(raw_tok)
            whole = int(val)
            frac = round((val - whole) * 100)
            if whole in _DIGIT_WORDS:
                tokens.update(_DIGIT_WORDS[whole])
            if frac > 0 and frac in _DIGIT_WORDS:
                tokens.update(_DIGIT_WORDS[frac])
            elif whole > 20 and whole % 10 != 0 and whole < 100:
                tens, ones = (whole // 10) * 10, whole % 10
                if tens in _DIGIT_WORDS:
                    tokens.update(_DIGIT_WORDS[tens])
                if ones in _DIGIT_WORDS:
                    tokens.update(_DIGIT_WORDS[ones])
    return tokens


def _derive_payoff_delta_callout(chart: dict) -> str:
    """Return an explicit or derived payoff delta callout (e.g. '+$0.50 / 100 g') for Beat 4 highlight."""
    explicit = str(chart.get('delta_callout') or '').strip()
    if explicit:
        return explicit
    rows = chart.get('rows') or []
    if len(rows) >= 2:
        vals = [_numeric_value(r.get('value', '')) for r in rows[:2]]
        raw_vals = [str(r.get('value', '')) for r in rows[:2]]
        if vals[0] is not None and vals[1] is not None and abs(vals[1] - vals[0]) > 1e-6:
            diff = abs(vals[1] - vals[0])
            sym = '$' if any('$' in rv for rv in raw_vals) else ('£' if any('£' in rv for rv in raw_vals) else '')
            unit_suffix = ' / 100 g' if '100 g' in str(chart.get('title', '')).lower() else ''
            has_cents = any('.' in rv for rv in raw_vals) or abs(diff - round(diff)) > 1e-4
            amt = f'{diff:.2f}' if has_cents else f'{round(diff)}'
            return f'+{sym}{amt}{unit_suffix}'
    cards = chart.get('comparison_cards') or []
    if len(cards) >= 2:
        cvals = [_numeric_value(c.get('result', '')) for c in cards[:2]]
        raw_cvals = [str(c.get('result', '')) for c in cards[:2]]
        if cvals[0] is not None and cvals[1] is not None and abs(cvals[1] - cvals[0]) > 1e-6:
            diff = abs(cvals[1] - cvals[0])
            sym = '$' if any('$' in rv for rv in raw_cvals) else ('£' if any('£' in rv for rv in raw_cvals) else '')
            return f'+{sym}{diff:,.0f} gap'
    return ''


def resolve_spoken_row_sync(
    item_texts: list[str],
    word_timings: list[dict] | None,
    current_t: float,
    *,
    shot_role: str | None = None,
    delta_callout: str = '',
) -> tuple[int | None, bool, list[float | None]]:
    """Bind chart rows/choices to exact word_timings spans so only the currently spoken item highlights."""
    n = len(item_texts)
    if n == 0:
        return None, False, []
    valid_words = [
        w for w in (word_timings or [])
        if isinstance(w, dict) and 'start' in w and 'end' in w and str(w.get('word', '')).strip()
    ]
    if not valid_words:
        return None, False, [None] * n

    item_sets = [_extract_sync_tokens(txt) for txt in item_texts]
    common_tokens = set.intersection(*item_sets) if n >= 2 else set()
    unique_sets = [s - common_tokens for s in item_sets]
    delta_tokens = _extract_sync_tokens(delta_callout) if delta_callout else set()

    t = float(current_t or 0.0)
    first_mention: list[float | None] = [None] * n
    switches: list[tuple[float, int | None]] = []
    delta_start_t: float | None = None
    cur_active: int | None = None

    # Expand multi-part words (e.g. "four-hundred-gram") so compound numbers map to individual word timestamps.
    for w in valid_words:
        w_start = float(w['start'])
        sub_tokens = set(re.findall(r'[a-z0-9]+', str(w.get('word', '')).casefold())) - _SYNC_STOPWORDS
        if not sub_tokens:
            continue
        if shot_role == 'payoff' and delta_start_t is not None:
            continue
        if shot_role == 'payoff' and delta_start_t is None and (
            any(_PAYOFF_DELTA_RE.match(tok) for tok in sub_tokens) or bool(sub_tokens & delta_tokens)
        ):
            delta_start_t = w_start
            switches.append((w_start, None))
            cur_active = None
            continue

        scores = [len(sub_tokens & u_set) for u_set in unique_sets]
        best_score = max(scores)
        if best_score > 0 and scores.count(best_score) == 1:
            winner = scores.index(best_score)
            if first_mention[winner] is None:
                first_mention[winner] = w_start
            if cur_active != winner:
                cur_active = winner
                switches.append((w_start, winner))

    active_row: int | None = None
    for sw_t, sw_idx in switches:
        if sw_t <= t + 1e-6:
            active_row = sw_idx
        else:
            break
    delta_active = bool(delta_start_t is not None and t + 1e-6 >= delta_start_t)
    return active_row, delta_active, first_mention


def _draw_comparison(draw, theme_cfg, chart, col_box, elapsed=0., visual_recipe=None,
                     *, speech_word_timings=None, current_t=0.0, shot_role=None):
    col_left, col_top, col_right, col_bot = col_box
    col_mid = (col_left + col_right) // 2
    col_w = col_right - col_left
    pal = get_palette(theme_cfg)
    callout_surface = 'dark' if pal.get('callout_surface') == 'dark' else 'light'
    card_tok = surface_tokens(callout_surface, theme_cfg)
    elapsed_t = max(0.0, float(elapsed or 0.0))
    interrupt_phase = int(elapsed_t // VISUAL_INTERRUPT_INTERVAL_SEC)
    phase_age = elapsed_t - interrupt_phase * VISUAL_INTERRUPT_INTERVAL_SEC
    has_timings = bool(
        speech_word_timings
        and any(isinstance(w, dict) and 'start' in w and 'end' in w for w in speech_word_timings)
    )
    delta_callout = _derive_payoff_delta_callout(chart) if shot_role == 'payoff' else str(chart.get('delta_callout') or '').strip()

    receipt = chart.get('receipt')
    if not receipt and visual_recipe == 'receipt_breakdown' and not chart.get('comparison_cards') and chart.get('rows'):
        eqs = chart.get('equations') or []
        receipt = [
            {'label': str(r.get('label', '')), 'value': str(r.get('value', ''))}
            for r in chart['rows'][:2]
        ]
        if len(eqs) == 2:
            receipt = [
                {'label': f"{chart['rows'][0].get('label', 'Option A')} ({eqs[0]})"[:24], 'value': str(chart['rows'][0].get('value', ''))},
                {'label': f"{chart['rows'][1].get('label', 'Option B')} ({eqs[1]})"[:24], 'value': str(chart['rows'][1].get('value', ''))},
            ]

    if receipt:
        y = col_top + 18
        inner_left, inner_right = col_left + 24, col_right - 24
        bottom = min(col_bot - 10, y + 104 + 74 * len(receipt))
        light = draw_editorial_plate(draw, (col_left, y, col_right, bottom), surface='light',
                                     radius=16, accent_bar=pal['teal_on_light'], theme_cfg=theme_cfg)
        title = strip_banned_meta_labels(chart.get('title', 'Receipt breakdown')).upper()
        draw_tracked_text(draw, (inner_left, y + 42), title,
                          fit_font(draw, theme_cfg, title, 24, col_w - 56),
                          light['text'], tracking=0.05, anchor='lm', uppercase=True)
        draw.line((inner_left, y + 72, inner_right, y + 72), fill=light['border'], width=1)
        row_texts = [f"{r.get('label', '')} {r.get('value', '')}" for r in receipt]
        synced_row, delta_active, _ = resolve_spoken_row_sync(
            row_texts, speech_word_timings, current_t, shot_role=shot_role, delta_callout=delta_callout,
        )
        fallback_row = (interrupt_phase % len(receipt)) if (elapsed_t >= 0.45 or interrupt_phase >= 1) else None
        active_row = synced_row if has_timings else fallback_row
        explicit_strikes = [idx for idx, r in enumerate(receipt) if isinstance(r, dict) and r.get('strike')]
        if explicit_strikes:
            strike_rows = set(explicit_strikes)
        elif len(receipt) >= 2:
            r_vals = [_numeric_value(r.get('value', '')) for r in receipt[:2]]
            if all(v is not None for v in r_vals) and r_vals[0] != r_vals[1]:
                strike_rows = {0 if r_vals[0] > r_vals[1] else 1}
            else:
                strike_rows = {0}
        else:
            strike_rows = set()

        for index, row in enumerate(receipt):
            age = elapsed_t - index * 0.14
            if age < 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            row_y = y + 98 + index * 70 + round(14 * (1.0 - u))
            if index == 2:
                for dash in range(inner_left, inner_right - 7, 15):
                    draw.line((dash, row_y - 16, dash + 7, row_y - 16), fill=light['border'], width=1)
            is_active = (active_row == index) and not (shot_role == 'payoff' and delta_active)
            if is_active:
                draw.rounded_rectangle(
                    (inner_left - 10, row_y - 12, inner_right + 10, row_y + 36),
                    radius=8, fill='#F3ECD9', outline=pal['gold_on_light'], width=2,
                )
                draw.rounded_rectangle(
                    (inner_left - 10, row_y - 6, inner_left - 5, row_y + 30),
                    radius=2, fill=pal['gold_on_light'],
                )
            label_font = fit_font(draw, theme_cfg, row['label'], 25, col_w * 0.54)
            val_color = light['teal'] if index >= 2 else (pal['loss_on_light'] if index in strike_rows else light['number'])
            val_text = _tick_money_text(row['value'], min(1.0, elapsed_t / 0.55))
            if interrupt_phase >= 1 and is_active:
                pulse_u = cubic_bezier_ease(min(1.0, phase_age / 0.35))
                under_w = round((inner_right - inner_left) * (0.45 + 0.55 * pulse_u))
                draw.rounded_rectangle(
                    (inner_left, row_y + 32, inner_left + under_w, row_y + 35),
                    radius=1, fill=pal['gold_on_light'],
                )
            draw.text((inner_left, row_y + 12), row['label'], font=label_font,
                      fill=light['text'] if is_active else light['muted'], anchor='lm')
            draw_tabular_text(draw, (inner_right, row_y + 12), val_text,
                              fit_font(draw, theme_cfg, row['value'], 36, col_w * 0.38, mono=True),
                              val_color, anchor='rm')
            if index in strike_rows and elapsed_t >= 1.2:
                strike_u = cubic_bezier_ease(min(1.0, (elapsed_t - 1.2) / 0.35))
                strike_x1 = round(inner_left + (inner_right - inner_left) * strike_u)
                if strike_x1 > inner_left + 8:
                    draw.line((inner_left, row_y + 12, strike_x1, row_y + 12), fill=pal['loss_on_light'], width=3)
        return

    # Side-by-side / stacked A-vs-B comparison cards in right editorial column
    if cards := chart.get('comparison_cards'):
        y_cursor = col_top
        if top_badge := chart.get('top_badge'):
            _draw_top_comparison_badge(draw, theme_cfg, top_badge, col_mid, y_cursor, col_left, col_right)
            y_cursor += 46
        cards_bottom = min(col_bot - 240, y_cursor + 506)
        gap = 20
        card_h = max(180, (cards_bottom - y_cursor - gap) // 2)
        u_card = cubic_bezier_ease(elapsed_t / 0.35)
        dy = round(18 * (1.0 - u_card))
        tick_p = min(1.0, max(0.0, elapsed_t / 0.55))
        card_vals = [_numeric_value(c.get('result', '')) for c in cards[:2]]
        max_card_val = max((abs(v) for v in card_vals if v is not None), default=1.0) or 1.0
        card_texts = [
            f"{c.get('tag', '')} {c.get('title', '')} {c.get('result', '')} "
            + ' '.join(f"{st.get('label', '')} {st.get('value', '')}" for st in (c.get('steps') or []))
            for c in cards[:2]
        ]
        synced_card, delta_active, _ = resolve_spoken_row_sync(
            card_texts, speech_word_timings, current_t, shot_role=shot_role, delta_callout=delta_callout,
        )
        fallback_card = (interrupt_phase % min(2, len(cards))) if (interrupt_phase >= 1 or elapsed_t >= 1.4) else None
        active_card = synced_card if has_timings else fallback_card
        for i, card in enumerate(cards[:2]):
            is_active = (active_card == i) and not (shot_role == 'payoff' and delta_active)
            lift_y = -4 if is_active else 0
            cy0 = y_cursor + i * (card_h + gap) + dy + lift_y
            cy1 = cy0 + card_h
            tone = card.get('tone', 'gain' if i == 0 else 'loss')
            accent_c = card_tok['gain'] if tone == 'gain' else card_tok['loss']
            draw_editorial_plate(draw, (col_left, cy0, col_right, cy1),
                                 surface=callout_surface, radius=16, accent_bar=accent_c, theme_cfg=theme_cfg)
            if is_active:
                draw.rounded_rectangle((col_left, cy0, col_right, cy1), radius=16, outline=pal['gold'], width=3)
            tag = strip_banned_meta_labels(card.get('tag', f'OPTION {chr(65 + i)}')).upper()
            draw_tracked_text(draw, (col_left + 24, cy0 + 30), tag,
                              fit_font(draw, theme_cfg, tag, 20, col_w * 0.45),
                              pal['gold'] if is_active else accent_c, tracking=0.05, anchor='lm', uppercase=True)
            title = card.get('title', '')
            if title:
                draw.text((col_right - 24, cy0 + 30), title,
                          font=fit_font(draw, theme_cfg, title, 24, col_w * 0.48),
                          fill=card_tok['text'], anchor='rm')
            draw.line((col_left + 22, cy0 + 54, col_right - 22, cy0 + 54), fill=card_tok['border'], width=1)
            for j, step in enumerate(card.get('steps', [])[:2]):
                sy = cy0 + 82 + j * 36
                step_val = _tick_money_text(step.get('value', ''), tick_p)
                draw.text((col_left + 24, sy), step.get('label', ''),
                          font=fit_font(draw, theme_cfg, step.get('label', ''), 22, col_w * 0.48),
                          fill=card_tok['muted'], anchor='lm')
                draw_tabular_text(draw, (col_right - 24, sy), step_val,
                                  fit_font(draw, theme_cfg, step.get('value', ''), 24, col_w * 0.40, mono=True),
                                  card_tok['text'], anchor='rm')
            if result := card.get('result'):
                res_y = cy1 - 38
                draw.line((col_left + 22, res_y - 28, col_right - 22, res_y - 28), fill=card_tok['border'], width=1)
                if is_active:
                    draw.rounded_rectangle(
                        (col_left + 22, res_y - 29, col_right - 22, res_y - 26),
                        radius=1, fill=pal['gold'],
                    )
                live_res = _tick_money_text(result, tick_p)
                draw_tabular_text(draw, (col_left + 24, res_y), live_res,
                                  fit_font(draw, theme_cfg, result, 40, col_w - 110, mono=True),
                                  accent_c, anchor='lm')
                if card_vals[i] is not None:
                    coins = max(1, round(5 * cubic_bezier_ease(tick_p) * abs(card_vals[i]) / max_card_val))
                    _draw_coin_stack(draw, col_right - 40, res_y + 10, coins, accent_c, pal)
        if delta_callout:
            pill_y0 = y_cursor + 2 * (card_h + gap) + dy
            if pill_y0 + 48 <= col_bot:
                pill_bg = '#2A2723' if delta_active else card_tok['bg_alt']
                pill_out = pal['gold'] if delta_active else card_tok['border']
                draw.rounded_rectangle((col_left, pill_y0, col_right, pill_y0 + 48), radius=12, fill=pill_bg, outline=pill_out, width=3 if delta_active else 1)
                draw_tabular_text(draw, (col_mid, pill_y0 + 24), delta_callout,
                                  fit_font(draw, theme_cfg, delta_callout, 26, col_w - 32, mono=True),
                                  pal['gold'] if delta_active else card_tok['muted'], anchor='mm')
        return

    if steps := chart.get('equations'):
        y_cursor = col_top
        if top_badge := chart.get('top_badge'):
            _draw_top_comparison_badge(draw, theme_cfg, top_badge, col_mid, y_cursor, col_left, col_right)
            y_cursor += 46
        u_card = cubic_bezier_ease(elapsed_t / 0.35)
        card_y = y_cursor + round(18 * (1.0 - u_card))
        card_h = min(500, col_bot - card_y - (64 if delta_callout else 16))
        draw_editorial_plate(draw, (col_left, card_y, col_right, card_y + card_h), surface=callout_surface,
                             radius=16, accent_bar=pal['accent'], theme_cfg=theme_cfg)
        inner_left, inner_right = col_left + 26, col_right - 26
        title = strip_banned_meta_labels(chart['title']).upper()
        draw_tracked_text(draw, (inner_left, card_y + 38), title,
                          fit_font(draw, theme_cfg, title, 24, col_w - 60),
                          card_tok['number'], tracking=0.05, anchor='lm', uppercase=True)
        draw.line((inner_left, card_y + 68, inner_right, card_y + 68), fill=card_tok['border'], width=1)

        nums = [_numeric_value(r['value']) for r in chart['rows']]
        max_num = max((abs(n) for n in nums if n is not None), default=1.0) or 1.0
        row_span = (card_h - 86) // 2
        row_texts = [f"{r.get('label', '')} {eq} {r.get('value', '')}" for r, eq in zip(chart['rows'], steps)]
        synced_row, delta_active, _ = resolve_spoken_row_sync(
            row_texts, speech_word_timings, current_t, shot_role=shot_role, delta_callout=delta_callout,
        )
        fallback_row = (interrupt_phase % max(1, len(chart['rows']))) if (interrupt_phase >= 1 or elapsed_t >= 0.75) else None
        active_row = synced_row if has_timings else fallback_row
        for i, (row, equation) in enumerate(zip(chart['rows'], steps)):
            is_active = (active_row == i) and not (shot_role == 'payoff' and delta_active)
            lift_y = -4 if is_active else 0
            ry = card_y + 82 + i * row_span + lift_y
            if i > 0:
                draw.line((inner_left, ry - 10, inner_right, ry - 10), fill=card_tok['border'], width=1)
            if is_active:
                draw.rounded_rectangle((inner_left - 12, ry - 4, inner_right + 12, ry + row_span - 16),
                                       radius=12, fill=card_tok['bg_alt'], outline=pal['gold'], width=3)
                draw.rounded_rectangle((inner_left - 12, ry + 8, inner_left - 6, ry + row_span - 28),
                                       radius=2, fill=pal['gold'])
            row_u = cubic_bezier_ease((elapsed_t - 0.08 * i) / 0.28)
            dy = round(10 * (1.0 - row_u))
            lbl_col = card_tok['text'] if is_active else card_tok['muted']
            draw_tracked_text(draw, (inner_left, ry + 20 + dy), row['label'].upper(),
                              fit_font(draw, theme_cfg, row['label'].upper(), 22, col_w - 60),
                              lbl_col, tracking=0.05, anchor='lm', uppercase=True)
            draw_tabular_text(draw, (inner_left, ry + 72 + dy), equation,
                              fit_font(draw, theme_cfg, equation, 28, col_w * 0.56, mono=True),
                              card_tok['text'] if is_active else card_tok['muted'], anchor='lm')
            row_delay = 0.08 * i
            tick_p = min(1.0, max(0.0, (elapsed_t - row_delay) / (0.55 - row_delay)))
            is_higher = len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1] and nums[i] > nums[1 - i]
            val_col = card_tok['loss'] if is_higher else card_tok['gain'] if (len(nums) == 2 and nums[0] != nums[1]) else card_tok['number']
            live_val = _tick_money_text(row['value'], tick_p)
            bar_scale = cubic_bezier_ease(tick_p)
            # Bright value badge when row is actively spoken; calm secondary state otherwise.
            if is_active:
                val_font = fit_font(draw, theme_cfg, row['value'], 44, col_w * 0.36, mono=True)
                vw = tabular_text_length(draw, row['value'], val_font)
                draw.rounded_rectangle((inner_right - vw - 18, ry + 48, inner_right + 6, ry + 96),
                                       radius=10, fill=card_tok['bg'], outline=val_col, width=2)
            draw_tabular_text(draw, (inner_right - (4 if is_active else 0), ry + 72), live_val,
                              fit_font(draw, theme_cfg, row['value'], 44, col_w * 0.36, mono=True),
                              val_col if (is_active or not has_timings) else card_tok['muted'], anchor='rm')
            bar_w = inner_right - inner_left
            draw.rounded_rectangle((inner_left, ry + 118, inner_right, ry + 128),
                                   radius=5, fill=card_tok['bg_alt'])
            if nums[i] is not None:
                bar_col = val_col if (is_active or not has_timings) else card_tok['border']
                fill_w = max(16, round(bar_w * bar_scale * min(1.0, abs(nums[i]) / max_num)))
                draw.rounded_rectangle((inner_left, ry + 118, inner_left + fill_w, ry + 128),
                                       radius=5, fill=bar_col)
            if is_active and interrupt_phase >= 1:
                pulse_u = cubic_bezier_ease(min(1.0, phase_age / 0.35))
                draw.rounded_rectangle(
                    (inner_left, ry + 102, inner_left + round(bar_w * (0.35 + 0.65 * pulse_u)), ry + 105),
                    radius=1, fill=pal['gold'],
                )
        if delta_callout:
            pill_y0 = card_y + card_h + 12
            if pill_y0 + 50 <= col_bot:
                pill_bg = '#2A2723' if delta_active else card_tok['bg_alt']
                pill_out = pal['gold'] if delta_active else card_tok['border']
                draw.rounded_rectangle((col_left, pill_y0, col_right, pill_y0 + 50),
                                       radius=12, fill=pill_bg, outline=pill_out, width=3 if delta_active else 1)
                draw_tracked_text(draw, (col_left + 22, pill_y0 + 25), 'EXTRA COST',
                                  load_sans_font(theme_cfg, 18),
                                  pal['gold'] if delta_active else card_tok['muted'], tracking=0.06, anchor='lm', uppercase=True)
                draw_tabular_text(draw, (col_right - 22, pill_y0 + 25), delta_callout,
                                  fit_font(draw, theme_cfg, delta_callout, 28, col_w * 0.45, mono=True),
                                  pal['gold'] if delta_active else card_tok['muted'], anchor='rm')
        return

    u_card = cubic_bezier_ease(elapsed_t / 0.35)
    card_y = col_top + 24 + round(18 * (1.0 - u_card))
    card_h = min(400, col_bot - card_y - (64 if delta_callout else 12))
    draw_editorial_plate(draw, (col_left, card_y, col_right, card_y + card_h), surface=callout_surface,
                         radius=16, accent_bar=pal['teal'], theme_cfg=theme_cfg)
    inner_left, inner_right = col_left + 24, col_right - 24
    title = strip_banned_meta_labels(chart['title']).upper()
    draw_tracked_text(draw, (inner_left, card_y + 42), title,
                      fit_font(draw, theme_cfg, title, 24, inner_right - inner_left - 16),
                      card_tok['number'], tracking=0.05, anchor='lm', uppercase=True)
    nums = [_numeric_value(r['value']) for r in chart['rows']]
    max_num = max((abs(n) for n in nums if n is not None), default=1.0) or 1.0
    row_texts = [f"{r.get('label', '')} {r.get('value', '')}" for r in chart['rows']]
    synced_row, delta_active, _ = resolve_spoken_row_sync(
        row_texts, speech_word_timings, current_t, shot_role=shot_role, delta_callout=delta_callout,
    )
    fallback_row = (interrupt_phase % max(1, len(chart['rows']))) if (interrupt_phase >= 1 or elapsed_t >= 0.75) else None
    active_row = synced_row if has_timings else fallback_row
    for index, row in enumerate(chart['rows']):
        age = elapsed_t - index * 0.14
        if age < 0:
            continue
        is_active = (active_row == index) and not (shot_role == 'payoff' and delta_active)
        lift_y = -4 if is_active else 0
        row_u = cubic_bezier_ease(age / 0.26)
        row_y = card_y + 84 + index * 124 + round(10 * (1.0 - row_u)) + lift_y
        draw.line((inner_left, row_y, inner_right, row_y), fill=card_tok['border'], width=1)
        if is_active:
            draw.rounded_rectangle((inner_left - 8, row_y + 6, inner_right + 8, row_y + 110),
                                   radius=10, fill=card_tok['bg_alt'], outline=pal['gold'], width=3)
            draw.rounded_rectangle((inner_left - 8, row_y + 16, inner_left - 3, row_y + 100),
                                   radius=2, fill=pal['gold'])
        label, value = row['label'], row['value']
        val_col = card_tok['number']
        if len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1]:
            val_col = card_tok['loss'] if nums[index] > nums[1 - index] else card_tok['gain']
        draw.text((inner_left, row_y + 42), label,
                  font=fit_font(draw, theme_cfg, label, 25, col_w * 0.48 - 20),
                  fill=card_tok['text'] if is_active else card_tok['muted'], anchor='lm')
        tick_p = min(1.0, max(0.0, elapsed_t / 0.55))
        live_val = _tick_money_text(value, tick_p)
        bar_scale = cubic_bezier_ease(tick_p)
        draw_tabular_text(draw, (inner_right, row_y + 42), live_val,
                          fit_font(draw, theme_cfg, value, 44, col_w * 0.46 - 24, mono=True),
                          val_col if (is_active or not has_timings) else card_tok['muted'], anchor='rm')
        if nums[index] is not None:
            bar_w = inner_right - inner_left
            bar_col = val_col if (is_active or not has_timings) else card_tok['border']
            fill_w = max(18, round(bar_w * bar_scale * min(1.0, abs(nums[index]) / max_num)))
            draw.rounded_rectangle((inner_left, row_y + 84, inner_right, row_y + 94), radius=5, fill=card_tok['bg_alt'])
            draw.rounded_rectangle((inner_left, row_y + 84, inner_left + fill_w, row_y + 94), radius=5, fill=bar_col)
    if delta_callout:
        pill_y0 = card_y + card_h + 12
        if pill_y0 + 48 <= col_bot:
            pill_bg = '#2A2723' if delta_active else card_tok['bg_alt']
            pill_out = pal['gold'] if delta_active else card_tok['border']
            draw.rounded_rectangle((col_left, pill_y0, col_right, pill_y0 + 48),
                                   radius=12, fill=pill_bg, outline=pill_out, width=3 if delta_active else 1)
            draw_tabular_text(draw, (col_mid, pill_y0 + 24), delta_callout,
                              fit_font(draw, theme_cfg, delta_callout, 26, col_w - 32, mono=True),
                              pal['gold'] if delta_active else card_tok['muted'], anchor='mm')


_SCRIPT_STAGE_LABELS = frozenset({
    'HOOK', 'TRAP', 'MATH', 'PAYOFF', 'PAUSE', 'ESCALATION',
    'REVELATION', 'OUTRO', 'LEDGER', 'VERIFIED', 'THE MATH', 'THE CATCH',
})


def _draw_editorial_timeline(draw, theme_cfg, timeline_box, progress: float, milestones: list[str] | None = None):
    """Draw a thin (2 px) timeline bar ONLY for explicit real story time/age milestones (never script beats)."""
    if not milestones or len(milestones) < 2:
        return
    if any(
        str(m).strip().upper() in _SCRIPT_STAGE_LABELS or '->' in str(m)
        for m in milestones
    ):
        return
    x0, y0, x1, y1 = timeline_box
    pal = get_palette(theme_cfg)
    nodes = milestones
    p = max(0.0, min(1.0, float(progress)))
    track_y = y0 + 14
    track_h = 2
    draw.rounded_rectangle((x0, track_y, x1, track_y + track_h), radius=1, fill=pal['border'])
    fill_w = round((x1 - x0) * p)
    if fill_w > 2:
        draw.rounded_rectangle((x0, track_y, x0 + fill_w, track_y + track_h), radius=1, fill=pal['accent'])

    n = len(nodes)
    active_node = min(n - 1, int(p * n)) if p < 1.0 else n - 1
    lbl_font = load_sans_font(theme_cfg, 20)
    for idx, label in enumerate(nodes):
        frac = idx / max(1, n - 1)
        nx = round(x0 + (x1 - x0) * frac)
        ny = track_y + track_h // 2
        if idx == active_node:
            draw.ellipse((nx - 8, ny - 8, nx + 8, ny + 8), fill=pal['bg'], outline=pal['accent'], width=2)
            draw.ellipse((nx - 4, ny - 4, nx + 4, ny + 4), fill=pal['accent'])
            lbl_col = pal['ink']
        elif frac <= p:
            draw.ellipse((nx - 5, ny - 5, nx + 5, ny + 5), fill=pal['accent'])
            lbl_col = pal['muted']
        else:
            draw.ellipse((nx - 5, ny - 5, nx + 5, ny + 5), fill=pal['bg'], outline=pal['border'], width=1)
            lbl_col = pal['muted']

        anchor = 'lm' if idx == 0 else ('rm' if idx == n - 1 else 'mm')
        draw_tabular_text(draw, (nx, track_y + 28), str(label), lbl_font, lbl_col, anchor=anchor)


def _chunk_caption_pairs(paired: list[tuple[str, dict | None]]) -> list[list[tuple[str, dict | None]]]:
    """Group caption word pairs into stable 2-3 word chunks, breaking cleanly after 'Margin Rule:'."""
    def _clean(w: str) -> str:
        return re.sub(r'[^\w]', '', (w or '').casefold())

    # Isolate leading 'Margin Rule:' as its own standalone header pill before chunking remaining words.
    if len(paired) >= 2 and _clean(paired[0][0]) == 'margin' and _clean(paired[1][0]) == 'rule':
        w0 = paired[0][0]
        w1 = paired[1][0].rstrip(':') + ':'
        mr_pair = [(w0, paired[0][1]), (w1, paired[1][1])]
        rest = paired[2:]
        return [mr_pair] + (_chunk_caption_pairs(rest) if rest else [])
    if paired and _clean(paired[0][0]) in ('marginrule', 'margin') and ':' in paired[0][0]:
        mr_pair = [(paired[0][0], paired[0][1])]
        rest = paired[1:]
        return [mr_pair] + (_chunk_caption_pairs(rest) if rest else [])

    if len(paired) <= 3:
        return [paired]
    chunks: list[list[tuple[str, dict | None]]] = []
    i = 0
    while i < len(paired):
        remaining = len(paired) - i
        step = 2 if remaining in (2, 4) else 3
        chunks.append(paired[i:i + step])
        i += step
    if len(chunks) >= 2 and len(chunks[-1]) == 1:
        if len(chunks[-2]) == 2:
            chunks[-2].append(chunks.pop()[0])
        elif len(chunks[-2]) == 3:
            chunks[-1].insert(0, chunks[-2].pop())
    return chunks


def _draw_karaoke_caption(draw, theme_cfg, text, timings, t, caption_box, canvas_w: int = 1080):
    """Render stable 2-3 word chunks centered via true bbox width with #E0A938 emphasis (and standalone Margin Rule: pill)."""
    text = strip_banned_meta_labels(text) if text else ''
    if not text:
        return
    left, top_y, right, bot_y = caption_box
    max_width = right - left - 64
    if timings:
        paired = [(strip_banned_meta_labels(tm['word']), tm) for tm in timings]
        paired = [(w, tm) for w, tm in paired if w]
    else:
        paired = [(w, None) for w in text.split() if w]
    if not paired:
        return

    # Anti wall-of-text guard: window to a single 2-3 word phrase (or isolated 'Margin Rule:') around current_t.
    groups = _chunk_caption_pairs(paired)
    if len(groups) > 1 or len(paired) > 3:
        chosen = groups[0]
        if timings:
            for grp in groups:
                end_tm = next((tm for _, tm in reversed(grp) if tm), None)
                if end_tm is None or t < end_tm['end']:
                    chosen = grp
                    break
            else:
                chosen = groups[-1]
        paired = chosen

    tokens = [w for w, _ in paired]
    is_margin_rule_pill = (
        [re.sub(r'[^\w]', '', w.casefold()) for w in tokens] == ['margin', 'rule']
        or (len(tokens) == 1 and re.sub(r'[^\w]', '', tokens[0].casefold()) == 'marginrule')
    )
    if is_margin_rule_pill and len(tokens) == 2 and not tokens[1].endswith(':'):
        tokens[1] = tokens[1] + ':'

    gap = 18
    font_size = 54
    font = load_sans_font(theme_cfg, font_size)
    while font_size > 24:
        font = load_sans_font(theme_cfg, font_size)
        w_try = [tabular_text_length(draw, w, font) for w in tokens]
        if sum(w_try) + gap * max(0, len(tokens) - 1) <= max_width:
            break
        font_size -= 2

    word_widths = [tabular_text_length(draw, w, font) for w in tokens]
    total_w = sum(word_widths) + gap * max(0, len(tokens) - 1)
    x = (canvas_w - total_w) / 2.0
    baseline = (top_y + bot_y) / 2.0 + 14.0
    words_layout = []
    for (word, (_, timing)), w_len in zip(zip(tokens, paired), word_widths):
        words_layout.append((word, w_len, x, baseline, timing))
        x += w_len + gap

    text_left = min(item[2] for item in words_layout)
    text_right = max(item[2] + item[1] for item in words_layout)
    plate_w = (text_right - text_left) + 64
    plate_x0 = round((canvas_w - plate_w) / 2.0)
    plate_box = (
        plate_x0,
        round(baseline - 52),
        round(plate_x0 + plate_w),
        round(baseline + 20),
    )
    pal = get_palette(theme_cfg)
    draw_editorial_plate(
        draw, plate_box, surface='dark', radius=18,
        accent_bar=pal['gold'] if is_margin_rule_pill else None, theme_cfg=theme_cfg,
    )

    n_words = len(words_layout)
    if is_margin_rule_pill:
        highlight_upto = n_words - 1
    elif timings and any(item[4] is not None for item in words_layout):
        active_idx = None
        for idx_w, (_, _, _, _, timing) in enumerate(words_layout):
            if timing and timing['start'] <= t < timing['end']:
                active_idx = idx_w
                break
        if active_idx is None:
            started = [idx_w for idx_w, (_, _, _, _, timing) in enumerate(words_layout) if timing and timing['start'] <= t]
            active_idx = started[-1] if started else 0
        # Highlight 2-3 words at a time in #E0A938 gold (minimum 2 when >= 2 words exist).
        highlight_upto = min(n_words - 1, max(1, active_idx)) if n_words >= 2 else 0
    else:
        highlight_upto = n_words - 1

    ivory_rgb = pal['light_ink']
    gold_rgb = pal['gold']
    for idx_w, (word, _, wx, w_base, _) in enumerate(words_layout):
        color = gold_rgb if idx_w <= highlight_upto else ivory_rgb
        draw_tabular_text(draw, (wx, w_base), word, font, color, anchor='ls')


def _apply_camera_motion(canvas, motion_name, beat_progress, target_w, target_h):
    ease = cubic_bezier_ease(beat_progress)
    if motion_name == 'steady':
        return canvas
    if motion_name == 'zoom_in':
        zoom, bias = 1.0 + 0.05 * ease, 0.5
    elif motion_name == 'zoom_out':
        zoom, bias = 1.05 - 0.05 * ease, 0.5
    elif motion_name == 'punch_in':
        snap = cubic_bezier_ease(min(1.0, max(0.0, beat_progress) * 4.2))
        zoom, bias = 1.0 + 0.035 * snap + 0.015 * ease, 0.5
    else:
        zoom = 1.05
        bias = ease if motion_name == 'pan_right' else 1.0 - ease
    crop_w, crop_h = round(target_w / zoom), round(target_h / zoom)
    left = round((target_w - crop_w) * bias)
    top = (target_h - crop_h) // 2
    return canvas.resize((target_w, target_h), Image.Resampling.BICUBIC,
                         box=(left, top, left + crop_w, top + crop_h))


def build_ffmpeg_camera_vf(
    w: int,
    h: int,
    *,
    duration_sec: float = 10.0,
    max_zoom: float = 1.05,
    punch_times: list[float] | None = None,
) -> str:
    """Return a deterministic FFmpeg crop+scale push-in (1.00x -> max_zoom) with snap punch-ins on math reveals."""
    dur = max(0.5, float(duration_sec))
    z_max = max(1.0, min(1.06, float(max_zoom)))
    base_span = max(0.0, min(0.035, z_max - 1.0))
    punch_amp = max(0.0, z_max - 1.0 - base_span)
    terms = [f'1+{base_span:.4f}*min(1\\,t/{dur:.2f})']
    if punch_times and punch_amp > 0.001:
        # Capped snap punch-ins at key reveal timestamps (e.g. +0.025 ease over 0.35s, decaying smoothly).
        for pt in list(punch_times)[:6]:
            t0 = max(0.0, float(pt))
            terms.append(
                f"{punch_amp:.4f}*between(t\\,{t0:.2f}\\,{t0 + 2.40:.2f})*min(1\\,(t-{t0:.2f})/0.25)*max(0\\,1-(t-{t0:.2f})/2.40)"
            )
    z_expr = '+'.join(terms)
    iw, ih = int(w), int(h)
    return (
        f"scale=w='trunc(iw*({z_expr})/2)*2':h='trunc(ih*({z_expr})/2)*2':eval=frame:flags=bilinear,"
        f"crop=w={iw}:h={ih}:x='(iw-{iw})/2':y='(ih-{ih})/2'"
    )


def ease_out_cubic(t: float) -> float:
    """Smooth cubic ease-out 1 - (1 - t)**3 for stage placement slides and card entrances."""
    u = max(0.0, min(1.0, float(t)))
    return 1.0 - (1.0 - u) ** 3


def ease_in_out_cosine(t: float) -> float:
    """Smooth cosine ease-in-out with zero-velocity start and end for horizontal character glides."""
    u = max(0.0, min(1.0, float(t)))
    return 0.5 * (1.0 - math.cos(math.pi * u))


def compute_finley_placement(stage_box, bounds, chart, bag_offers, choices, shot_role, is_hook, shot_time,
                             prev_placement=None, move_duration: float = 0.40):
    """Center Finley on hook, cubic ease-out glide to left lane for comparison, and glide back to center on outro."""
    left, right = bounds
    center = (left + right) // 2
    stage_top, stage_bot = stage_box[1], stage_box[3]
    beat_ease = ease_out_cubic(min(1.0, shot_time / 0.40))
    has_right_cards = bool(bag_offers or choices or chart)

    if shot_role == 'outro':
        size = round(656 + 16 * beat_ease)
        finley_x = center
        finley_y = stage_bot - round(size * FEET_BOT_NORM) - 14
    elif is_hook and not bag_offers and not chart:
        size = 668
        finley_x = center
        finley_y = stage_bot - round(size * FEET_BOT_NORM) - 14
    elif has_right_cards:
        has_top_badge = bool(chart and chart.get('top_badge'))
        size = 520 if has_top_badge else 540
        finley_x = left + 156
        rise = round(8 * (1.0 - beat_ease))
        finley_y = stage_bot - round(size * FEET_BOT_NORM) - 10 + rise
    elif shot_role == 'payoff':
        size = round(610 + 18 * beat_ease)
        finley_x = left + 195
        finley_y = stage_bot - round(size * FEET_BOT_NORM) - 10
    else:
        size = 610
        finley_x = left + 195
        finley_y = stage_bot - round(size * FEET_BOT_NORM) - 10

    if prev_placement is not None and move_duration > 0.0 and shot_time < move_duration:
        px, py, psize = prev_placement
        u = ease_out_cubic(shot_time / move_duration)
        finley_x = round(px + (finley_x - px) * u)
        finley_y = round(py + (finley_y - py) * u)
        size = round(psize + (size - psize) * u)

    max_finley_y = stage_bot - round(size * FEET_BOT_NORM) - 6
    finley_y = min(finley_y, max_finley_y)
    min_finley_y = stage_top - round(size * HEAD_TOP_NORM) + 4
    finley_y = max(finley_y, min_finley_y)
    return finley_x, finley_y, size


MIN_WORD_BRIDGE_GAP_SEC = 0.140
MIN_MOUTH_HOLD_SEC = 0.150
MIN_PAUSE_GAP_SEC = 0.220
LOOP_TAIL_CLOSE_SEC = 0.150


def build_debounced_speech_windows(
    word_timings: list[dict] | list[tuple[float, float]] | tuple[tuple[float, float], ...] | None,
    *,
    max_bridge_gap_sec: float = MIN_WORD_BRIDGE_GAP_SEC,
    min_pause_gap_sec: float | None = None,
    min_hold_sec: float = 0.0,
) -> list[tuple[float, float]]:
    """Bridge intra-sentence word gaps < 140ms while preserving >= 220ms inter-sentence closed-mouth pauses."""
    if not word_timings:
        return []
    raw: list[tuple[float, float]] = []
    for item in word_timings:
        if isinstance(item, dict):
            if 'start' not in item or 'end' not in item:
                continue
            s, e = float(item['start']), float(item['end'])
        else:
            s, e = float(item[0]), float(item[1])
        if e > s:
            raw.append((s, e))
    if not raw:
        return []
    raw.sort(key=lambda pair: (pair[0], pair[1]))

    gap_thresh = max(0.0, float(min_pause_gap_sec if min_pause_gap_sec is not None else max_bridge_gap_sec))
    hold = max(0.0, float(min_hold_sec))
    merged: list[list[float]] = [[raw[0][0], raw[0][1]]]
    for s, e in raw[1:]:
        if s - merged[-1][1] < gap_thresh - 1e-6:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    if hold <= 0.0:
        return [(round(s, 6), round(e, 6)) for s, e in merged]

    held: list[list[float]] = []
    for idx_m, (s, e) in enumerate(merged):
        next_s = merged[idx_m + 1][0] if idx_m + 1 < len(merged) else None
        # Never allow minimum-hold extension to bleed into a >= 220ms inter-sentence pause.
        max_allowed_e = (next_s - MIN_PAUSE_GAP_SEC) if (next_s is not None and next_s - e >= MIN_PAUSE_GAP_SEC - 1e-6) else e
        eff_e = max(e, min(s + hold, max_allowed_e)) if max_allowed_e >= e else e
        if held and (s - held[-1][1] < gap_thresh - 1e-6):
            held[-1][1] = max(held[-1][1], eff_e)
        else:
            held.append([s, eff_e])
    return [(round(s, 6), round(e, 6)) for s, e in held]


class MouthStateHysteresis:
    """Temporal hysteresis gate enforcing >= 150ms state hold so Finley's mouth never flickers mid-word."""

    def __init__(
        self,
        *,
        min_hold_sec: float = MIN_MOUTH_HOLD_SEC,
        min_pause_gap_sec: float = MIN_PAUSE_GAP_SEC,
    ):
        self.min_hold_sec = float(min_hold_sec)
        self.min_pause_gap_sec = float(min_pause_gap_sec)
        self._active: bool = False
        self._last_switch_t: float | None = None

    def update(
        self,
        desired_active: bool,
        speech_energy: float,
        current_t: float,
        *,
        force: bool = False,
    ) -> tuple[bool, float]:
        t = float(current_t or 0.0)
        desired = bool(desired_active)
        if force or self._last_switch_t is None or t < self._last_switch_t - 1e-6:
            self._active = desired
            self._last_switch_t = t
        elif desired != self._active and (t - self._last_switch_t) + 1e-6 >= self.min_hold_sec:
            self._active = desired
            self._last_switch_t = t
        if not self._active:
            return False, 0.0
        return True, max(0.24, float(speech_energy))


def resolve_active_speech_state(
    is_speaking: bool,
    speech_energy: float | None,
    current_t: float,
    *,
    word_timings: list[dict] | None = None,
    speech_windows: list[tuple[float, float]] | tuple[tuple[float, float], ...] | None = None,
    max_bridge_gap_sec: float = MIN_WORD_BRIDGE_GAP_SEC,
    min_pause_gap_sec: float | None = None,
    min_hold_sec: float = 0.0,
    energy_threshold: float = 0.05,
    tracker: MouthStateHysteresis | None = None,
    clip_end_t: float | None = None,
    tail_close_sec: float = LOOP_TAIL_CLOSE_SEC,
    _precomputed_windows: list[tuple[float, float]] | tuple[tuple[float, float], ...] | None = None,
) -> tuple[bool, float]:
    """Drive mouth_open from word_timings (<140ms bridged, >=220ms closed) and force closed during final 150ms tail."""
    t = float(current_t or 0.0)
    if clip_end_t is not None and float(tail_close_sec) > 0.0 and t >= float(clip_end_t) - float(tail_close_sec) - 1e-6:
        if tracker is not None:
            tracker.update(False, 0.0, t, force=True)
        return False, 0.0

    debounced = (
        list(_precomputed_windows)
        if _precomputed_windows is not None
        else build_debounced_speech_windows(
            word_timings if word_timings else speech_windows,
            max_bridge_gap_sec=max_bridge_gap_sec,
            min_pause_gap_sec=min_pause_gap_sec,
            min_hold_sec=min_hold_sec,
        )
    )
    if not is_speaking:
        desired_active = False
    elif debounced:
        desired_active = any(s <= t <= e for s, e in debounced)
    else:
        desired_active = True if speech_energy is None else (max(0.0, float(speech_energy)) > energy_threshold)

    if tracker is not None:
        eff_e = 0.65 if speech_energy is None else max(0.0, float(speech_energy))
        # When word_timings explicitly enter a pause outside debounced windows, close promptly (no open overhang).
        force_switch = bool(debounced and not desired_active)
        return tracker.update(desired_active, eff_e, t, force=force_switch)

    if not desired_active:
        return False, 0.0
    eff_energy = 1.0 if speech_energy is None else max(0.0, float(speech_energy))
    if debounced:
        return True, max(0.24, eff_energy)
    if eff_energy <= energy_threshold:
        return False, 0.0
    return True, eff_energy


def _draw_choices_cards(
    draw, theme_cfg, choices, choice_tones, col_box, bounds, stage_top, shot_time, current_t, is_hook,
    prev_finley_placement, move_duration, speech_word_timings=None, shot_role=None, slide_dy=0,
):
    pal = get_palette(theme_cfg)
    dark = surface_tokens('dark', theme_cfg)
    col_left, col_top, col_right, _ = col_box
    hook_card_w = (bounds[1] - bounds[0] - 28) // 2
    hook_boxes = [
        (bounds[0], stage_top + 16, bounds[0] + hook_card_w, stage_top + 236),
        (bounds[1] - hook_card_w, stage_top + 16, bounds[1], stage_top + 236),
    ]
    card_h = 186
    gap = 24
    tones = _infer_hook_choice_tones(choices, choice_tones=choice_tones)
    choice_t = max(0.0, float(shot_time or current_t or 0.0))
    choice_phase = int(choice_t // VISUAL_INTERRUPT_INTERVAL_SEC)
    choice_phase_age = choice_t - choice_phase * VISUAL_INTERRUPT_INTERVAL_SEC
    has_timings = bool(
        speech_word_timings
        and any(isinstance(w, dict) and 'start' in w and 'end' in w for w in speech_word_timings)
    )
    choice_texts = [str(c.get('label', c) if isinstance(c, dict) else c) for c in choices[:2]]
    synced_choice, _, _ = resolve_spoken_row_sync(
        choice_texts, speech_word_timings, current_t, shot_role=shot_role,
    )
    fallback_choice = (choice_phase % max(1, min(2, len(choices)))) if ((not is_hook) and choice_phase >= 1) else None
    active_choice = synced_choice if (has_timings and not is_hook) else fallback_choice
    for i, raw_choice in enumerate(choices[:2]):
        if isinstance(raw_choice, dict):
            label = str(raw_choice.get('label', ''))
            tag_label = str(raw_choice.get('tag', f'OPTION {chr(65 + i)}')).upper()
        else:
            label = str(raw_choice)
            tag_label = f'OPTION {chr(65 + i)}'
        is_spotlight = (not is_hook) and active_choice == i
        if is_hook:
            x0, y0, x1, y1 = hook_boxes[i]
            y0 += slide_dy
            y1 += slide_dy
        else:
            lift_c = -4 if is_spotlight else 0
            ty0 = col_top + 48 + i * (card_h + gap) + lift_c + slide_dy
            tx0, ty0, tx1, ty1 = col_left, ty0, col_right, ty0 + card_h
            if prev_finley_placement is not None and move_duration > 0.0 and shot_time < move_duration:
                u = ease_out_cubic(shot_time / move_duration)
                hx0, hy0, hx1, hy1 = hook_boxes[i]
                x0 = round(hx0 + (tx0 - hx0) * u)
                y0 = round(hy0 + (ty0 - hy0) * u)
                x1 = round(hx1 + (tx1 - hx1) * u)
                y1 = round(hy1 + (ty1 - hy1) * u)
            else:
                x0, y0, x1, y1 = tx0, ty0, tx1, ty1

        tone = tones[i]
        accent_c = pal['loss'] if tone == 'loss' else pal['teal']
        outline_c = pal['gold'] if is_spotlight else accent_c
        outline_w = 3 if is_spotlight else 2
        draw_editorial_plate(draw, (x0, y0, x1, y1),
                             surface='dark', radius=18, accent_bar=outline_c, theme_cfg=theme_cfg)
        draw.rounded_rectangle((x0, y0, x1, y1), radius=18, outline=outline_c, width=outline_w)
        draw.rounded_rectangle((x0 + 18, y0 + 1, x1 - 18, y0 + 7), radius=3, fill=outline_c)
        draw_tracked_text(draw, (x0 + 24, y0 + 34), tag_label,
                          load_sans_font(theme_cfg, 20), accent_c, tracking=0.06, anchor='lm', uppercase=True)
        draw.line((x0 + 24, y0 + 58, x1 - 24, y0 + 58), fill=dark['border'], width=1)

        ctx_text, anchor_text = _split_clash_anchor(label)
        if is_spotlight:
            pulse_u = cubic_bezier_ease(min(1.0, choice_phase_age / 0.35))
            u_span = round((x1 - x0 - 48) * (0.40 + 0.60 * pulse_u))
            draw.rounded_rectangle((x0 + 24, y1 - 12, x0 + 24 + u_span, y1 - 8), radius=2, fill=pal['gold'])
        inner_w = (x1 - x0) - 64
        cx = (x0 + x1) // 2
        if ctx_text:
            ctx_y = y0 + round((y1 - y0 - 58) * 0.29) + 58
            num_y = y0 + round((y1 - y0 - 58) * 0.68) + 58
            draw.text((cx, ctx_y), ctx_text,
                      font=fit_font(draw, theme_cfg, ctx_text, 26, inner_w),
                      fill=pal['light_ink'], anchor='mm')
            draw_tabular_text(draw, (cx, num_y), anchor_text,
                              fit_font(draw, theme_cfg, anchor_text, 56, inner_w, mono=True),
                              accent_c, anchor='mm')
        else:
            draw_tabular_text(draw, (cx, (y0 + 58 + y1) // 2), anchor_text,
                              fit_font(draw, theme_cfg, anchor_text, 48, inner_w, mono=True),
                              accent_c, anchor='mm')

    if is_hook and len(choices) >= 2:
        vs_cx = (bounds[0] + bounds[1]) // 2
        vs_cy = (hook_boxes[0][1] + hook_boxes[0][3]) // 2 + slide_dy
        draw.rounded_rectangle((vs_cx - 28, vs_cy - 22, vs_cx + 28, vs_cy + 22),
                               radius=14, fill=pal['dark_surface'], outline=pal['gold'], width=2)
        draw.text((vs_cx, vs_cy), 'VS', font=load_sans_font(theme_cfg, 22),
                  fill=pal['gold'], anchor='mm')


def render_frame(theme_cfg, scene_name, pose_name, badge_text, caption_text, is_speaking, frame_idx,
                 camera_motion='steady', beat_progress=0.0, prev_pose=None, pose_blend=1.0,
                 word_timings=None, current_t=0.0, is_hook=False, chart=None, pose_elapsed=0.0,
                 previous_pose_elapsed=0.0, speech_energy=None, bag_offers=None, worked_bags=0,
                 choices=None, shot_role=None, shot_time=0., shot_span=1., micro_tag=None,
                 timeline_progress=None, milestones=None, shot_recipe=None, chart_elapsed=None,
                 manim_frame_path=None, prev_finley_placement=None, move_duration=0.40,
                 chart_alpha=1.0, visual_recipe=None, choice_tones=None, speech_windows=None,
                 speech_word_timings=None, mouth_tracker=None, clip_end_t=None,
                 outgoing_chart=None, outgoing_chart_elapsed=0.0, outgoing_choices=None,
                 outgoing_choice_tones=None, outgoing_card_alpha=0.0, outgoing_visual_recipe=None):
    visuals = theme_cfg['visuals']
    w, h = visuals['resolution']
    pal = get_palette(theme_cfg)
    act_top, act_bot = act_backdrop_colors(shot_role, pal)
    act_pal = {**pal, 'bg_top': act_top, 'bg_bot': act_bot}
    boxes = shorts_safe_boxes(theme_cfg)
    bounds = (boxes['header'][0], boxes['header'][2])
    col_box = stage_card_bounds(boxes['stage'], bounds, chart, bag_offers, choices, is_hook=is_hook)
    recipe = resolve_shot_recipe(shot_role, shot_recipe)
    interrupt_t = max(float(current_t or 0.0), float(shot_time or 0.0))
    effective_chart_t = (
        interrupt_t
        if (chart_elapsed is None and not shot_time and current_t)
        else (shot_time if chart_elapsed is None else chart_elapsed)
    )
    interrupt_state = resolve_visual_interrupt_state(
        interrupt_t,
        pose_name=pose_name,
        shot_role=shot_role,
        chart=chart,
    )
    eff_pose = pose_name
    eff_prev_pose = prev_pose
    eff_blend = pose_blend
    eff_pose_elapsed = pose_elapsed
    if (pose_elapsed <= 0.0 or pose_elapsed >= VISUAL_INTERRUPT_INTERVAL_SEC - 0.2) and interrupt_state['phase_idx'] > 0:
        eff_pose = interrupt_state['pose']
        if interrupt_state['phase_elapsed'] < 0.16 and interrupt_state['prev_pose'] != eff_pose:
            eff_prev_pose = interrupt_state['prev_pose']
            eff_blend = cubic_bezier_ease(interrupt_state['phase_elapsed'] / 0.16)
            eff_pose_elapsed = interrupt_state['phase_elapsed']
        elif eff_pose != pose_name:
            eff_prev_pose = pose_name
            eff_blend = 1.0
            eff_pose_elapsed = interrupt_state['phase_elapsed']
    canvas = Image.new('RGBA', (w, h), pal['bg'])
    draw = ImageDraw.Draw(canvas, 'RGBA')

    if scene_name == 'cafe':
        _draw_cafe_scene(draw, w, h, act_pal, theme_cfg)
    elif scene_name == 'checkout_counter':
        _draw_checkout_scene(draw, w, h, act_pal, theme_cfg)
    elif scene_name == 'apartment_tour':
        _draw_ivory_backdrop(draw, w, h, act_top, act_bot)
        draw.rectangle((610, 310, 980, 900), fill='#ECE8DC', outline=pal['border'], width=2)
        draw.line((795, 310, 795, 900), fill=pal['border'], width=1)
        draw.polygon([(610, 900), (980, 900), (480, 1190), (80, 1190)], fill=(224, 169, 56, 18))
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
    prop_color = (
        pal['gold']
        if (
            shot_role == 'escalation'
            and bag_offers
            and eff_pose not in ('stressed', 'thinking', 'confident', 'pointing_a', 'pointing_b', 'pointing_loop')
        )
        else None
    )
    active_speaking, active_energy = resolve_active_speech_state(
        bool(is_speaking),
        speech_energy,
        current_t,
        word_timings=speech_word_timings if speech_word_timings is not None else word_timings,
        speech_windows=speech_windows,
        tracker=mouth_tracker,
        clip_end_t=clip_end_t,
    )
    rig = render_finley_rig(
        eff_prev_pose or eff_pose, eff_pose, eff_blend, active_speaking, frame_idx,
        fps=visuals.get('fps', 30), pose_elapsed=eff_pose_elapsed, previous_pose_elapsed=previous_pose_elapsed,
        pointing_period=max(0.2, float(motion.get('pointing_period_sec', 2.4))),
        speech_energy=active_energy, tie_hex=visuals.get('accent_tie_hex', '#1D5CE6'),
        prop_color=prop_color,
        prop_progress=shot_time,
    )
    has_any_outgoing_cards = bool(outgoing_card_alpha > 0.01 and (outgoing_chart or outgoing_choices))
    finley_x, finley_y, size = compute_finley_placement(
        boxes['stage'], bounds, chart or (outgoing_chart if has_any_outgoing_cards else None),
        bag_offers, choices or (outgoing_choices if has_any_outgoing_cards else None),
        shot_role, is_hook, shot_time,
        prev_placement=prev_finley_placement, move_duration=move_duration,
    )

    glow_layer = Image.new('RGBA', (w, h))
    _draw_studio_glow(ImageDraw.Draw(glow_layer, 'RGBA'), finley_x, finley_y + round(size * 0.45))
    canvas.alpha_composite(glow_layer)

    target_w = int(rig.width * size / rig.height)
    resized = rig.resize((target_w, size), Image.Resampling.LANCZOS)
    shadow = Image.new('RGBA', (round(size * 0.30), round(size * 0.045)))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.ellipse((0, 0, shadow.width - 1, shadow.height - 1), fill=(31, 30, 29, 36))
    canvas.alpha_composite(shadow, (finley_x - shadow.width // 2,
                                    finley_y + round(size * FEET_BOT_NORM) - shadow.height // 2))
    canvas.alpha_composite(resized, (finley_x - target_w // 2, finley_y))

    sync_words = speech_word_timings if speech_word_timings is not None else word_timings

    # Optional Manim transparent math curve overlay (or deterministic Pillow curve fallback) in lower-right column
    card_opacity = max(0.0, min(1.0, float(chart_alpha)))
    if col_box and chart and card_opacity > 0.01 and (
        chart.get('curve_a') or chart.get('comparison_cards') or visual_recipe == 'animated_curve'
    ):
        curve_a = chart.get('curve_a') or [1.0, 1.45, 2.15, 3.2]
        curve_b = chart.get('curve_b') or [1.0, 1.0, 1.4, 2.0]
        curve_box = (col_box[0], max(col_box[1] + 540, col_box[3] - 210), col_box[2], col_box[3])
        curve_prog = min(1.0, effective_chart_t / 1.4)
        curve_img = build_manim_or_fallback_overlay(
            theme_cfg, curve_a, curve_b, curve_box, curve_prog, manim_frame_path=manim_frame_path
        )
        if card_opacity < 1.0:
            curve_img.putalpha(curve_img.getchannel('A').point(lambda v: round(v * card_opacity)))
        canvas.alpha_composite(curve_img, (curve_box[0], curve_box[1]))

    frame = canvas.convert('RGB')

    # Seamless 0.35s outgoing card crossfade + 18px ease-out vertical slide (prevents 1s blank-card stage gaps).
    out_alpha = max(0.0, min(1.0, float(outgoing_card_alpha)))
    if out_alpha > 0.01:
        out_slide_y = -round(18 * (1.0 - out_alpha))
        if outgoing_chart:
            out_box = stage_card_bounds(boxes['stage'], bounds, outgoing_chart, None, None, is_hook=False)
            if out_box:
                shifted_out = (out_box[0], out_box[1] + out_slide_y, out_box[2], out_box[3] + out_slide_y)
                out_layer = Image.new('RGBA', (w, h))
                _draw_comparison(
                    ImageDraw.Draw(out_layer), theme_cfg, outgoing_chart, shifted_out, outgoing_chart_elapsed,
                    visual_recipe=outgoing_visual_recipe, speech_word_timings=sync_words, current_t=current_t, shot_role=shot_role,
                )
                out_layer.putalpha(out_layer.getchannel('A').point(lambda value: round(value * out_alpha)))
                frame.paste(out_layer, (0, 0), out_layer)
        elif outgoing_choices:
            out_box = stage_card_bounds(boxes['stage'], bounds, None, None, outgoing_choices, is_hook=False)
            if out_box:
                out_layer = Image.new('RGBA', (w, h))
                _draw_choices_cards(
                    ImageDraw.Draw(out_layer), theme_cfg, outgoing_choices, outgoing_choice_tones,
                    out_box, bounds, boxes['stage'][1], max(0.6, shot_time), current_t, False,
                    None, move_duration, speech_word_timings=None, shot_role=shot_role, slide_dy=out_slide_y,
                )
                out_layer.putalpha(out_layer.getchannel('A').point(lambda value: round(value * out_alpha)))
                frame.paste(out_layer, (0, 0), out_layer)

    if col_box and chart and card_opacity > 0.01:
        fade_in = 1.0 if is_hook else ease_out_cubic(min(1.0, effective_chart_t / 0.35))
        alpha = fade_in * card_opacity
        if alpha < 0.99:
            slide_dy = round(18 * (1.0 - alpha)) if fade_in < 0.99 else -round(18 * (1.0 - card_opacity))
            shifted_box = (col_box[0], col_box[1] + slide_dy, col_box[2], col_box[3] + slide_dy)
            card_layer = Image.new('RGBA', (w, h))
            _draw_comparison(
                ImageDraw.Draw(card_layer), theme_cfg, chart, shifted_box, effective_chart_t,
                visual_recipe=visual_recipe, speech_word_timings=sync_words, current_t=current_t, shot_role=shot_role,
            )
            card_layer.putalpha(card_layer.getchannel('A').point(lambda value: round(value * alpha)))
            frame.paste(card_layer, (0, 0), card_layer)
        else:
            _draw_comparison(
                ImageDraw.Draw(frame), theme_cfg, chart, col_box, effective_chart_t,
                visual_recipe=visual_recipe, speech_word_timings=sync_words, current_t=current_t, shot_role=shot_role,
            )

    overlay = ImageDraw.Draw(frame)
    draw_paper_cutout_prop(overlay, theme_cfg, recipe, shot_role, boxes['stage'], shot_time, shot_span)
    if col_box and bag_offers:
        _draw_bag_choice(overlay, theme_cfg, bag_offers, worked_bags, col_box, shot_time, shot_span, shot_role)
    elif col_box and choices:
        if card_opacity < 0.99:
            c_layer = Image.new('RGBA', (w, h))
            c_slide = round(18 * (1.0 - card_opacity))
            _draw_choices_cards(
                ImageDraw.Draw(c_layer), theme_cfg, choices, choice_tones,
                col_box, bounds, boxes['stage'][1], shot_time, current_t, is_hook,
                prev_finley_placement, move_duration, speech_word_timings=sync_words,
                shot_role=shot_role, slide_dy=c_slide,
            )
            c_layer.putalpha(c_layer.getchannel('A').point(lambda value: round(value * card_opacity)))
            frame.paste(c_layer, (0, 0), c_layer)
            overlay = ImageDraw.Draw(frame)
        else:
            _draw_choices_cards(
                overlay, theme_cfg, choices, choice_tones,
                col_box, bounds, boxes['stage'][1], shot_time, current_t, is_hook,
                prev_finley_placement, move_duration, speech_word_timings=sync_words,
                shot_role=shot_role,
            )

    _draw_headline(overlay, theme_cfg, badge_text, boxes['header'], is_hook, micro_tag=micro_tag, canvas_w=w)
    if timeline_progress is not None:
        tl_milestones = milestones or (chart.get('milestones') if isinstance(chart, dict) else None)
        _draw_editorial_timeline(overlay, theme_cfg, boxes['timeline'], timeline_progress, tl_milestones)
    _draw_karaoke_caption(overlay, theme_cfg, caption_text, word_timings, current_t, boxes['caption'], canvas_w=w)
    return frame
