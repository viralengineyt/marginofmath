import hashlib
import math
import random
import re
import subprocess
from typing import Any, Callable

from pathlib import Path
from PIL import Image, ImageDraw

from engine.agents.script_packaging_rules import strip_banned_meta_labels
from engine.agents.strategy_store import DEFAULT_LEARNED_RULES_PATH, load_learned_edit_rules
from engine.renderer.charts import CHART_TYPES, render_chart_image
from engine.renderer.design_tokens import (
    cubic_bezier_ease,
    draw_editorial_plate,
    draw_tabular_text,
    draw_tracked_text,
    ffmpeg_bin,
    fit_font,
    get_palette,
    load_mono_font,
    load_sans_font,
    load_serif_font,
    probe_media,
    shorts_safe_boxes,
    surface_tokens,
    tabular_text_length,
    tracked_text_length,
)
from engine.renderer.finley_rig import (
    CENTER as RIG_CENTER,
    FEET_BOT_NORM,
    GROUND_SHADOW_RGBA,
    HEAD_TOP_NORM,
    HEIGHT as RIG_HEIGHT,
    get_finley_joint_state,
    get_finley_wrist_positions,
    recommended_transition_sec,
    render_finley_rig,
)
from engine.renderer.manim_layer import build_manim_or_fallback_overlay
from engine.renderer.shot_recipes import (
    act_backdrop_colors,
    deck_deal_offset,
    draw_paper_cutout_prop,
    resolve_shot_recipe,
)


def _draw_ivory_backdrop(draw, w, h, top_rgb=(244, 241, 234), bot_rgb=(244, 241, 234)):
    draw.rectangle([(0, 0), (w, h)], fill=(top_rgb[0], top_rgb[1], top_rgb[2], 255))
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


def _draw_living_room_storm_scene(draw, w, h, frame_idx, pal, theme_cfg, fps: float = 60.0):
    _draw_ivory_backdrop(draw, w, h, pal['bg_top'], pal['bg_bot'])
    wx = 640
    draw.rectangle([(wx, 390), (wx + 340, 780)], fill='#E7EDF0', outline=pal['border'], width=2)
    draw.line([(wx + 170, 390), (wx + 170, 780)], fill=pal['border'], width=1)
    rng = random.Random(wx)
    drop_shift = round((frame_idx * 300.0) / max(1.0, float(fps)))
    for _ in range(14):
        rx = rng.randint(wx + 24, wx + 310)
        ry = 410 + (rng.randrange(330) + drop_shift) % 330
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
        # Clean editorial headline with centered 48x4 terracotta dash and 1px hairline divider.
        draw.rounded_rectangle((center - 24, top_y + 4, center + 24, top_y + 8), radius=2, fill='#C84B31')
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
    draw.rounded_rectangle((center - 24, top_y, center + 24, top_y + 4), radius=2, fill='#C84B31')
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


VISUAL_INTERRUPT_INTERVAL_SEC = 3.8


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
    """Return deterministic <=4.0s-cadence pattern-interrupt phase and Finley pose shift."""
    t = max(0.0, float(t_sec or 0.0))
    interval = min(4.0, max(1.0, float(interval_sec)))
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


_SUB_BEAT_EVENT_TYPES = (
    'waterfall_step',
    'highlighter_sweep',
    'spotlight_pulse',
    'delta_pop',
    'donut_sweep',
    'pose_shift',
)


def generate_sub_beat_events(
    duration_sec: float,
    *,
    interval_sec: float = VISUAL_INTERRUPT_INTERVAL_SEC,
    start_sec: float = 0.0,
    fps: int = 60,
    shot_role: str | None = None,
    chart: dict | None = None,
    base_pose: str = 'explaining',
) -> list[dict]:
    """Emit scheduled sub_beat_events every 3.5-4.0s so no frame sequence stays static > 4.0s."""
    dur = max(0.0, float(duration_sec or 0.0))
    if dur <= 0.0:
        return []
    step = min(4.0, max(3.5, float(interval_sec)))
    events: list[dict] = []
    local_t = 0.0
    while local_t < dur - 1e-6:
        st = resolve_visual_interrupt_state(
            local_t, pose_name=base_pose, shot_role=shot_role, chart=chart, interval_sec=step,
        )
        idx = len(events)
        abs_t = round(float(start_sec) + local_t, 3)
        events.append({
            't_sec': abs_t,
            'local_t_sec': round(local_t, 3),
            'frame_idx': round(abs_t * max(1, int(fps))),
            'phase_idx': st['phase_idx'],
            'event_type': _SUB_BEAT_EVENT_TYPES[idx % len(_SUB_BEAT_EVENT_TYPES)],
            'pose': st['pose'],
            'spotlight_opacity': 1.0 if idx % 2 == 0 else 0.45,
            'delta_pop': (idx % 2 == 1),
            'interval_sec': round(step, 3),
        })
        local_t += step
    return events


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


def stage_card_bounds(stage_box, bounds, chart, bag_offers, choices, *, is_hook: bool = False, wide_upper: bool = False) -> tuple[int, int, int, int] | None:
    """Return the bounding box of active editorial cards/choices, or None when absent."""
    if not (bag_offers or choices or chart):
        return None
    stage_top, stage_bot = stage_box[1], stage_box[3]
    if is_hook and choices and not (chart or bag_offers):
        hook_top = stage_top
        return (80, hook_top, 1000, hook_top + 340)
    if wide_upper:
        # Acts 2-4: place vertical COMPARE OPTIONS / breakdown card beside Finley (x=36%..95%, y=25%..66%).
        col_left = 389 if bounds[0] <= 120 else max(bounds[0] + 300, 389)
        col_right = 1026
        top = max(stage_top, 480)
        bot = min(stage_bot - 16, max(top + 520, 1267))
        return (col_left, top, col_right, bot)
    col_left = 390 if bounds[0] <= 120 else max(bounds[0] + 300, 390)
    col_right = 1030 if col_left == 390 else bounds[1]
    top = stage_top
    bot = min(stage_bot - 16, top + 660)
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


def _sanitize_editorial_ops(text: str) -> str:
    """Replace programming operators with clean editorial text and normalize unit weights."""
    s = str(text or '')
    s = s.replace('!=', ' vs. ').replace('==', ' = ').replace('<=', ' at most ').replace('>=', ' at least ')
    s = re.sub(r'(\d+(?:\.\d+)?)\s+([gGkKmMlL])\b', r'\1\2', s)
    return re.sub(r'\s{2,}', ' ', s).strip()


def _split_clash_anchor(label: str) -> tuple[str, str]:
    """Split a choice label into (context_text, primary_dollar_or_percent_anchor)."""
    cleaned = _sanitize_editorial_ops(label)
    matches = list(_CLASH_NUM_RE.finditer(cleaned))
    if not matches:
        return '', cleaned
    # Prefer currency or percentage tokens over weight/count numbers when multiple exist.
    primary = next(
        (m for m in matches if any(sym in m.group(0) for sym in ('$', '£', '€', '%'))),
        matches[-1],
    )
    anchor = primary.group(0).strip()
    ctx = (cleaned[:primary.start()] + ' ' + cleaned[primary.end():]).strip()
    ctx = re.sub(r'\b(?:for|at)\s*$', '', ctx, flags=re.IGNORECASE).strip()
    ctx = re.sub(r'\s{2,}', ' ', ctx).strip(' ·:-')
    return ctx, anchor


def _draw_bag_choice(draw, theme_cfg, offers, worked, col_box, elapsed, span, role):
    col_left, col_top, col_right, col_bot = col_box
    col_mid = (col_left + col_right) // 2
    width = col_right - col_left
    card_h = min(370, (col_bot - col_top - 24) // 2)
    light = surface_tokens('light', theme_cfg)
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
            box_edge = light['gain'] if cheaper else light['loss']
            draw_editorial_plate(draw, (col_left + 16, y0 + 96, col_right - 16, y1 - 16),
                                 surface='light', radius=12, accent_bar=box_edge, theme_cfg=theme_cfg)
            draw_tabular_text(draw, (col_mid, y0 + 138), f'{portions} x 100 g',
                              fit_font(draw, theme_cfg, f'{portions} x 100 g', 28, width - 64, mono=True),
                              light['text'], anchor='mm')
            if not active or elapsed >= span * .45:
                eq = f'${price} / {portions} = ${price / portions:.2f}'
                draw_tabular_text(draw, (col_mid, y0 + 194), eq,
                                  fit_font(draw, theme_cfg, eq, 38, width - 56, mono=True),
                                  light['number'], anchor='mm')
                draw_tracked_text(draw, (col_mid, y1 - 44), 'PER 100 G',
                                  load_sans_font(theme_cfg, 20),
                                  light['gain'] if cheaper else light['loss'],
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
    """Return an explicit or derived payoff delta callout (e.g. '+$0.50 / 100g  •  +25% HIDDEN MARKUP') for Beat 4."""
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
            title_low = str(chart.get('title', '')).lower()
            unit_suffix = ' / 100g' if ('100 g' in title_low or '100g' in title_low) else ''
            has_cents = any('.' in rv for rv in raw_vals) or abs(diff - round(diff)) > 1e-4
            amt = f'{diff:.2f}' if has_cents else f'{round(diff)}'
            base_min = min(abs(vals[0]), abs(vals[1]))
            if base_min > 1e-6:
                pct = round(diff / base_min * 100)
                return f'+{sym}{amt}{unit_suffix}  •  +{pct}% HIDDEN MARKUP'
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


def _compute_spoken_row_timeline(
    item_texts: list[str],
    word_timings: list[dict] | None,
    *,
    shot_role: str | None = None,
    delta_callout: str = '',
) -> tuple[list[tuple[float, int | None]], float | None, list[float | None]]:
    """Compute speech-synced switch timeline [(time, row_idx_or_None)], delta_start_t, and first_mention."""
    n = len(item_texts)
    if n == 0:
        return [], None, []
    valid_words = [
        w for w in (word_timings or [])
        if isinstance(w, dict) and 'start' in w and 'end' in w and str(w.get('word', '')).strip()
    ]
    if not valid_words:
        return [], None, [None] * n

    item_sets = [_extract_sync_tokens(txt) for txt in item_texts]
    common_tokens = set.intersection(*item_sets) if n >= 2 else set()
    unique_sets = [s - common_tokens for s in item_sets]
    delta_tokens = _extract_sync_tokens(delta_callout) if delta_callout else set()

    first_mention: list[float | None] = [None] * n
    switches: list[tuple[float, int | None]] = []
    delta_start_t: float | None = None
    cur_active: int | None = None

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

    return switches, delta_start_t, first_mention


def resolve_spoken_row_sync(
    item_texts: list[str],
    word_timings: list[dict] | None,
    current_t: float,
    *,
    shot_role: str | None = None,
    delta_callout: str = '',
) -> tuple[int | None, bool, list[float | None]]:
    """Bind chart rows/choices to exact word_timings spans so only the currently spoken item highlights."""
    switches, delta_start_t, first_mention = _compute_spoken_row_timeline(
        item_texts, word_timings, shot_role=shot_role, delta_callout=delta_callout,
    )
    if not item_texts:
        return None, False, []
    t = float(current_t or 0.0)
    active_row: int | None = None
    for sw_t, sw_idx in switches:
        if sw_t <= t + 1e-6:
            active_row = sw_idx
        else:
            break
    delta_active = bool(delta_start_t is not None and t + 1e-6 >= delta_start_t)
    return active_row, delta_active, first_mention


def resolve_spoken_row_weights(
    item_texts: list[str],
    word_timings: list[dict] | None,
    current_t: float,
    *,
    shot_role: str | None = None,
    delta_callout: str = '',
    transition_sec: float = 0.25,
) -> dict:
    """Return 0.25s cubic ease-out spotlight weights & opacities (0.55 preview -> 1.0 active / 0.45 dimmed)."""
    n = len(item_texts)
    switches, delta_start_t, first_mention = _compute_spoken_row_timeline(
        item_texts, word_timings, shot_role=shot_role, delta_callout=delta_callout,
    )
    t = float(current_t or 0.0)
    past = [(sw_t, sw_idx) for sw_t, sw_idx in switches if sw_t <= t + 1e-6]
    active_row = past[-1][1] if past else None
    prev_row = past[-2][1] if len(past) >= 2 else None
    last_sw_t = past[-1][0] if past else None
    delta_active = bool(delta_start_t is not None and t + 1e-6 >= delta_start_t)
    delta_u = ease_out_cubic(min(1.0, max(0.0, t - delta_start_t) / max(0.05, transition_sec))) if delta_active else 0.0

    if not past:
        return {
            'active_row': None,
            'delta_active': False,
            'delta_start_t': delta_start_t,
            'delta_u': 0.0,
            'spot_weights': [0.0] * n,
            'opacities': [0.55] * n,
            'any_spoken': False,
            'first_mention': first_mention,
        }

    u = ease_out_cubic(min(1.0, max(0.0, t - last_sw_t) / max(0.05, transition_sec)))
    prev_opacities = [0.55] * n if len(past) == 1 else [1.0 if i == prev_row else 0.45 for i in range(n)]
    prev_spots = [1.0 if i == prev_row else 0.0 for i in range(n)]
    if delta_active:
        target_opacities = [0.58] * n
        target_spots = [0.0] * n
    elif active_row is None:
        target_opacities = [0.55] * n
        target_spots = [0.0] * n
    else:
        target_opacities = [1.0 if i == active_row else 0.45 for i in range(n)]
        target_spots = [1.0 if i == active_row else 0.0 for i in range(n)]

    opacities = [p + (tgt - p) * u for p, tgt in zip(prev_opacities, target_opacities)]
    spot_weights = [p + (tgt - p) * u for p, tgt in zip(prev_spots, target_spots)]
    return {
        'active_row': active_row,
        'delta_active': delta_active,
        'delta_start_t': delta_start_t,
        'delta_u': delta_u,
        'spot_weights': spot_weights,
        'opacities': opacities,
        'any_spoken': True,
        'first_mention': first_mention,
    }


# Frame check (Dec 18): every card or text layer composited onto a full video frame must stay inside it.
# Issues are collected per render; editor_agent fails the render when any are found.
_FRAME_SIZES = {(1080, 1920), (1920, 1080)}
_FRAME_AUDIT: dict[str, int] = {}


def reset_frame_audit() -> None:
    _FRAME_AUDIT.clear()


def frame_audit_issues() -> list[str]:
    return [f'{msg} ({n} frames)' for msg, n in sorted(_FRAME_AUDIT.items())]


def _record_frame_issue(msg: str) -> None:
    _FRAME_AUDIT[msg] = _FRAME_AUDIT.get(msg, 0) + 1


def _audit_layer_in_frame(target: Image.Image, layer: Image.Image, dest: tuple[int, int], label: str = 'card') -> None:
    if target.size not in _FRAME_SIZES or layer.mode != 'RGBA' or layer.size == target.size:
        return
    box = layer.getchannel('A').point(lambda v: 255 if v > 96 else 0).getbbox()
    if not box:
        return
    x0, y0, x1, y1 = box[0] + dest[0], box[1] + dest[1], box[2] + dest[0], box[3] + dest[1]
    W, H = target.size
    if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
        _record_frame_issue(f'{label} {layer.size[0]}x{layer.size[1]} at {dest} runs past the frame edge')


def _composite_rgba_onto(target_draw_or_img, layer: Image.Image, dest: tuple[int, int] = (0, 0)) -> None:
    """Alpha-composite an RGBA layer onto either an RGBA/RGB PIL Image or ImageDraw target."""
    target = target_draw_or_img._image if isinstance(target_draw_or_img, ImageDraw.ImageDraw) else target_draw_or_img
    _audit_layer_in_frame(target, layer, dest)
    if target.mode == 'RGBA':
        if dest == (0, 0) and layer.size == target.size:
            target.alpha_composite(layer)
        else:
            target.alpha_composite(layer, dest)
    else:
        target.paste(layer, dest, layer)


def _draw_editorial_card_shell(
    card_img: Image.Image,
    box: tuple[int, int, int, int],
    theme_cfg: dict,
    *,
    surface: str = 'light',
    radius: int = 24,
    border_color: str | None = '#D8D3C8',
    border_width: int = 2,
    accent_bar: str | None = None,
) -> dict[str, str]:
    """Draw a high-craft editorial card plate with soft ambient shadow (rgba(26,26,26,0.07)) and 2px border."""
    draw = ImageDraw.Draw(card_img, 'RGBA')
    return draw_editorial_plate(
        draw,
        box,
        surface=surface,
        radius=radius,
        accent_bar=accent_bar,
        theme_cfg=theme_cfg,
        border_color=border_color,
        border_width=border_width,
        ambient_shadow=True,
    )


def _draw_row_spotlight_layer(
    row_w: int,
    row_h: int,
    *,
    spot_weight: float,
    opacity: float,
    draw_fn,
) -> Image.Image:
    """Render an isolated row sub-card, apply 1.02x active lift and smooth opacity (0.45/0.55/1.0)."""
    pad = 20
    canvas = Image.new('RGBA', (row_w + pad * 2, row_h + pad * 2), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(canvas, 'RGBA'), pad, pad, pad + row_w, pad + row_h)
    scale = 1.0 + 0.02 * max(0.0, min(1.0, spot_weight))
    if scale > 1.001:
        nw = max(1, round(canvas.width * scale))
        nh = max(1, round(canvas.height * scale))
        scaled = canvas.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - canvas.width) // 2
        top = (nh - canvas.height) // 2
        canvas = scaled.crop((left, top, left + canvas.width, top + canvas.height))
    op = max(0.0, min(1.0, float(opacity)))
    if op < 0.999:
        canvas.putalpha(canvas.getchannel('A').point(lambda v: round(v * op)))
    return canvas


def _draw_comparison(draw, theme_cfg, chart, col_box, elapsed=0., visual_recipe=None,
                     *, speech_word_timings=None, current_t=0.0, shot_role=None):
    col_left, col_top, col_right, col_bot = col_box
    col_mid = (col_left + col_right) // 2
    col_w = col_right - col_left
    col_h = col_bot - col_top
    if isinstance(chart, dict) and chart.get('chart_type') in CHART_TYPES:
        chart_img = render_chart_image(
            theme_cfg,
            chart,
            max(64, col_w),
            max(64, col_h),
            elapsed=float(elapsed or 0.0),
            word_timings=speech_word_timings,
            current_t=float(current_t or 0.0),
            shot_role=shot_role,
        )
        _composite_rgba_onto(draw, chart_img, (col_left, col_top))
        return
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

    teal_editorial = '#1B6B63' if callout_surface == 'light' else card_tok['gain']
    terra_editorial = '#C84B31' if callout_surface == 'light' else card_tok['loss']
    card_border = '#D8D3C8' if callout_surface == 'light' else card_tok['border']
    card_bg = '#FAF9F5' if callout_surface == 'light' else card_tok['bg']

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
        margin = 18
        layer = Image.new('RGBA', (col_w + margin * 2, col_h + margin * 2), (0, 0, 0, 0))
        ldraw = ImageDraw.Draw(layer, 'RGBA')
        pad = 36
        inner_left, inner_right = margin + pad, margin + col_w - pad
        bottom = min(margin + col_h - 10, margin + 128 + 86 * len(receipt))
        light = _draw_editorial_card_shell(
            layer, (margin, margin, margin + col_w, bottom), theme_cfg,
            surface='light', radius=24, border_color='#D8D3C8', border_width=2, accent_bar=teal_editorial,
        )
        title = strip_banned_meta_labels(chart.get('title', 'Receipt breakdown')).upper()
        draw_tracked_text(ldraw, (inner_left, margin + 54), title,
                          fit_font(ldraw, theme_cfg, title, 24, col_w - pad * 2),
                          light['text'], tracking=0.05, anchor='lm', uppercase=True)
        ldraw.line((inner_left, margin + 86, inner_right, margin + 86), fill='#D8D3C8', width=1)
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

        tick_p = min(1.0, max(0.0, elapsed_t / 0.50))
        for index, row in enumerate(receipt):
            age = elapsed_t - index * 0.12
            if age < 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            row_y = margin + 114 + index * 82 + round(14 * (1.0 - u))
            if index == 2:
                for dash in range(inner_left, inner_right - 7, 15):
                    ldraw.line((dash, row_y - 16, dash + 7, row_y - 16), fill=light['border'], width=1)
            is_active = (active_row == index) and not (shot_role == 'payoff' and delta_active)
            if is_active:
                ldraw.rounded_rectangle(
                    (inner_left - 12, row_y - 14, inner_right + 12, row_y + 42),
                    radius=12, fill='#F3ECD9', outline=pal['gold_on_light'], width=3,
                )
            label_font = fit_font(ldraw, theme_cfg, row['label'], 25, (inner_right - inner_left) * 0.54)
            val_color = teal_editorial if index >= 2 else (pal['loss_on_light'] if index in strike_rows else light['number'])
            val_text = _tick_money_text(row['value'], tick_p)
            if interrupt_phase >= 1 and is_active:
                pulse_u = cubic_bezier_ease(min(1.0, phase_age / 0.35))
                under_w = round((inner_right - inner_left) * (0.45 + 0.55 * pulse_u))
                ldraw.rounded_rectangle(
                    (inner_left, row_y + 38, inner_left + under_w, row_y + 41),
                    radius=1, fill=pal['gold_on_light'],
                )
            ldraw.text((inner_left, row_y + 14), row['label'], font=label_font,
                       fill=light['text'] if is_active else light['muted'], anchor='lm')
            draw_tabular_text(ldraw, (inner_right, row_y + 14), val_text,
                              fit_font(ldraw, theme_cfg, row['value'], 40, (inner_right - inner_left) * 0.38, mono=True),
                              val_color, anchor='rm')
            if index in strike_rows and elapsed_t >= 1.2:
                strike_u = cubic_bezier_ease(min(1.0, (elapsed_t - 1.2) / 0.35))
                strike_x1 = round(inner_left + (inner_right - inner_left) * strike_u)
                if strike_x1 > inner_left + 8:
                    ldraw.line((inner_left, row_y + 14, strike_x1, row_y + 14), fill=pal['loss_on_light'], width=3)
        _composite_rgba_onto(draw, layer, (col_left - margin, col_top - margin))
        return

    # Side-by-side / stacked A-vs-B comparison cards in right editorial column
    if cards := chart.get('comparison_cards'):
        y_cursor = col_top
        if top_badge := chart.get('top_badge'):
            _draw_top_comparison_badge(draw, theme_cfg, top_badge, col_mid, y_cursor, col_left, col_right)
            y_cursor += 46
        cards_bottom = min(col_bot - 190, y_cursor + 460)
        gap = 20
        card_h = max(172, (cards_bottom - y_cursor - gap) // 2)
        u_card = cubic_bezier_ease(elapsed_t / 0.35)
        dy = round(16 * (1.0 - u_card))
        tick_p = min(1.0, max(0.0, elapsed_t / 0.50))
        card_vals = [_numeric_value(c.get('result', '')) for c in cards[:2]]
        max_card_val = max((abs(v) for v in card_vals if v is not None), default=1.0) or 1.0
        card_texts = [
            f"{c.get('tag', '')} {c.get('title', '')} {c.get('result', '')} "
            + ' '.join(f"{st.get('label', '')} {st.get('value', '')}" for st in (c.get('steps') or []))
            for c in cards[:2]
        ]
        rw_info = resolve_spoken_row_weights(
            card_texts, speech_word_timings, current_t, shot_role=shot_role, delta_callout=delta_callout,
        )
        delta_active = rw_info['delta_active']
        fallback_card = (interrupt_phase % min(2, len(cards))) if (interrupt_phase >= 1 or elapsed_t >= 1.4) else None
        for i, card in enumerate(cards[:2]):
            if has_timings:
                spot_w = rw_info['spot_weights'][i]
                row_op = rw_info['opacities'][i]
            else:
                is_act_fb = (fallback_card == i) and not (shot_role == 'payoff' and delta_active)
                spot_w = 1.0 if is_act_fb else 0.0
                row_op = 1.0 if (is_act_fb or fallback_card is None) else 0.55
            tone = card.get('tone', 'gain' if i == 0 else 'loss')
            accent_c = teal_editorial if tone == 'gain' else terra_editorial
            outline_c = accent_c if spot_w > 0.35 else card_border
            outline_w = 3 if spot_w > 0.35 else 2

            def _render_comp_subcard(cdraw, rx0, ry0, rx1, ry1, _card=card, _accent=accent_c, _out=outline_c, _ow=outline_w, _spot=spot_w):
                draw_editorial_plate(
                    cdraw, (rx0, ry0, rx1, ry1), surface=callout_surface, radius=20,
                    accent_bar=_accent, theme_cfg=theme_cfg, border_color=_out, border_width=_ow, ambient_shadow=True,
                )
                tag = strip_banned_meta_labels(_card.get('tag', f'OPTION {chr(65 + i)}')).upper()
                draw_tracked_text(cdraw, (rx0 + 28, ry0 + 30), tag,
                                  fit_font(cdraw, theme_cfg, tag, 20, (rx1 - rx0) * 0.45),
                                  _accent if _spot > 0.35 else card_tok['muted'], tracking=0.05, anchor='lm', uppercase=True)
                title = _card.get('title', '')
                if title:
                    cdraw.text((rx1 - 28, ry0 + 30), title,
                               font=fit_font(cdraw, theme_cfg, title, 23, (rx1 - rx0) * 0.48),
                               fill=card_tok['text'], anchor='rm')
                cdraw.line((rx0 + 24, ry0 + 52, rx1 - 24, ry0 + 52), fill=card_tok['border'], width=1)
                for j, step in enumerate(_card.get('steps', [])[:2]):
                    sy = ry0 + 76 + j * 32
                    step_val = _tick_money_text(step.get('value', ''), tick_p)
                    cdraw.text((rx0 + 28, sy), step.get('label', ''),
                               font=fit_font(cdraw, theme_cfg, step.get('label', ''), 21, (rx1 - rx0) * 0.48),
                               fill=card_tok['muted'], anchor='lm')
                    draw_tabular_text(cdraw, (rx1 - 28, sy), step_val,
                                      fit_font(cdraw, theme_cfg, step.get('value', ''), 23, (rx1 - rx0) * 0.40, mono=True),
                                      card_tok['text'], anchor='rm')
                if result := _card.get('result'):
                    res_y = ry1 - 36
                    cdraw.line((rx0 + 24, res_y - 26, rx1 - 24, res_y - 26), fill=card_tok['border'], width=1)
                    live_res = _tick_money_text(result, tick_p)
                    draw_tabular_text(cdraw, (rx0 + 28, res_y), live_res,
                                      fit_font(cdraw, theme_cfg, result, 44, (rx1 - rx0) - 120, mono=True),
                                      _accent, anchor='lm')
                    if card_vals[i] is not None:
                        coins = max(1, round(5 * cubic_bezier_ease(tick_p) * abs(card_vals[i]) / max_card_val))
                        _draw_coin_stack(cdraw, rx1 - 44, res_y + 10, coins, _accent, pal)

            sub_layer = _draw_row_spotlight_layer(
                col_w, card_h, spot_weight=spot_w, opacity=row_op, draw_fn=_render_comp_subcard,
            )
            cy0 = y_cursor + i * (card_h + gap) + dy
            _composite_rgba_onto(draw, sub_layer, (col_left - 20, cy0 - 20))

        if delta_callout:
            pill_y0 = y_cursor + 2 * (card_h + gap) + dy
            if pill_y0 + 56 <= col_bot:
                d_u = rw_info['delta_u'] if has_timings else (1.0 if elapsed_t >= 0.6 else 0.0)
                if d_u > 0.01 or not has_timings:
                    p_layer = Image.new('RGBA', (col_w, 56), (0, 0, 0, 0))
                    pdraw = ImageDraw.Draw(p_layer, 'RGBA')
                    pdraw.rounded_rectangle((0, 0, col_w - 1, 55), radius=28, fill='#FFF6E0', outline=pal['gold'], width=2)
                    draw_tabular_text(pdraw, (col_w // 2, 28), delta_callout,
                                      fit_font(pdraw, theme_cfg, delta_callout, 24, col_w - 40, mono=True),
                                      surface_tokens('light', theme_cfg)['number'], anchor='mm')
                    if has_timings and d_u < 0.999:
                        p_layer.putalpha(p_layer.getchannel('A').point(lambda v: round(v * d_u)))
                    _composite_rgba_onto(draw, p_layer, (col_left, pill_y0 + round(12 * (1.0 - d_u))))
        return

    # Unified high-craft editorial card stacked strictly with cumulative cursor_y (zero overlaps)
    margin = 20
    pad = 32
    u_card = cubic_bezier_ease(elapsed_t / 0.35)
    card_dy = round(16 * (1.0 - u_card)) if elapsed_t < 0.35 else 0
    inner_left = margin + pad
    inner_right = margin + col_w - pad
    inner_w = inner_right - inner_left

    steps = chart.get('equations')
    rows = chart['rows'][:2]
    nums = [_numeric_value(r['value']) for r in rows]
    max_num = max((abs(n) for n in nums if n is not None), default=1.0) or 1.0
    row_texts = [
        f"{r.get('label', '')} {eq} {r.get('value', '')}" if steps else f"{r.get('label', '')} {r.get('value', '')}"
        for r, eq in (zip(rows, steps) if steps else [(r, '') for r in rows])
    ]
    rw_info = resolve_spoken_row_weights(
        row_texts, speech_word_timings, current_t, shot_role=shot_role, delta_callout=delta_callout,
    )
    delta_active = rw_info['delta_active']
    fallback_row = (interrupt_phase % max(1, len(rows))) if (interrupt_phase >= 1 or elapsed_t >= 0.75) else None

    header_h = 54
    cursor_y = margin + pad + header_h + 14
    has_delta = bool(delta_callout or shot_role == 'payoff')
    pill_h = 56
    pill_reserve = (pill_h + 20) if has_delta else 20
    avail_rows_h = max(220, (col_h - pad - header_h - 14 - pill_reserve))
    row_h = min(148, max(108, (avail_rows_h - 14 * max(0, len(rows) - 1)) // max(1, len(rows))))

    row_positions: list[int] = []
    for i in range(len(rows)):
        row_positions.append(cursor_y)
        cursor_y += row_h + (14 if i < len(rows) - 1 else 16)
    pill_y0 = cursor_y
    if delta_callout:
        cursor_y += pill_h + 20
    # Hug the content: a fixed-height shell left the lower half of the card empty.
    card_bot = cursor_y + 4
    layer_h = card_bot + margin

    card_layer = Image.new('RGBA', (col_w + margin * 2, layer_h), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(card_layer, 'RGBA')
    _draw_editorial_card_shell(
        card_layer, (margin, margin, margin + col_w, card_bot), theme_cfg,
        surface='light' if callout_surface == 'light' else callout_surface,
        radius=24, border_color='#DED9CE', border_width=2, accent_bar=None,
    )
    title = _sanitize_editorial_ops(strip_banned_meta_labels(chart['title'])).upper()
    draw_tracked_text(cdraw, (inner_left, margin + pad + 18), title,
                      fit_font(cdraw, theme_cfg, title, 22, inner_w - 16),
                      card_tok['text'], tracking=0.06, anchor='lm', uppercase=True)
    cdraw.line((inner_left, margin + pad + header_h, inner_right, margin + pad + header_h), fill=card_border, width=1)

    tick_p = min(1.0, max(0.0, elapsed_t / 0.50))
    bar_scale = cubic_bezier_ease(tick_p)

    for i, row in enumerate(rows):
        equation = _sanitize_editorial_ops(steps[i]) if (steps and i < len(steps)) else ''
        if has_timings:
            spot_w = rw_info['spot_weights'][i]
            row_op = rw_info['opacities'][i]
        else:
            is_act_fb = (fallback_row == i) and not (shot_role == 'payoff' and delta_active)
            spot_w = 1.0 if is_act_fb else 0.0
            row_op = 1.0 if (is_act_fb or fallback_row is None) else 0.55

        is_higher = len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1] and nums[i] > nums[1 - i]
        if len(nums) == 2 and all(n is not None for n in nums) and nums[0] != nums[1]:
            row_col = terra_editorial if is_higher else teal_editorial
        else:
            row_col = teal_editorial if i == 0 else terra_editorial

        border_c = row_col if spot_w > 0.35 else card_border
        border_w = 2 if spot_w > 0.35 else 1
        live_val = _tick_money_text(row['value'], tick_p)
        row_label = _sanitize_editorial_ops(row['label']).upper()

        def _render_row_box(rdraw, rx0, ry0, rx1, ry1, _lbl=row_label, _val=row['value'], _eq=equation, _col=row_col,
                            _bc=border_c, _bw=border_w, _lv=live_val, _num=nums[i]):
            rdraw.rounded_rectangle((rx0, ry0, rx1, ry1), radius=16, fill='#FAF9F5' if callout_surface == 'light' else card_bg, outline=_bc, width=_bw)
            pad_x = 24
            max_lbl_w = max(80, (rx1 - rx0) * 0.52 - 12)
            rdraw.text((rx0 + pad_x, ry0 + 30), _lbl,
                       font=fit_font(rdraw, theme_cfg, _lbl, 20, max_lbl_w),
                       fill=card_tok['text'], anchor='lm')
            if _eq:
                draw_tabular_text(rdraw, (rx0 + pad_x, ry0 + 64), _eq,
                                  fit_font(rdraw, theme_cfg, _eq, 21, max_lbl_w, mono=True),
                                  card_tok['muted'], anchor='lm')
            draw_tabular_text(rdraw, (rx1 - pad_x, ry0 + 46), _lv,
                              fit_font(rdraw, theme_cfg, _val, 40, (rx1 - rx0) * 0.40, mono=True),
                              _col, anchor='rm')
            bar_x0 = rx0 + pad_x
            bar_x1 = rx1 - pad_x
            bar_y0 = ry1 - 34
            bar_y1 = bar_y0 + 18
            bar_w = bar_x1 - bar_x0
            rdraw.rounded_rectangle((bar_x0, bar_y0, bar_x1, bar_y1), radius=9, fill='#E6E2D5')
            if _num is not None:
                fill_w = max(20, round(bar_w * bar_scale * min(1.0, abs(_num) / max_num)))
                rdraw.rounded_rectangle((bar_x0, bar_y0, bar_x0 + fill_w, bar_y1), radius=9, fill=_col)

        row_layer = _draw_row_spotlight_layer(
            inner_w, row_h, spot_weight=spot_w, opacity=row_op, draw_fn=_render_row_box,
        )
        card_layer.alpha_composite(row_layer, (inner_left - 20, row_positions[i] - 20))

    if delta_callout:
        d_u = rw_info['delta_u'] if has_timings else (1.0 if elapsed_t >= 0.4 else 0.0)
        if d_u > 0.01 or not has_timings:
            pill_layer = Image.new('RGBA', (inner_w, pill_h), (0, 0, 0, 0))
            pdraw = ImageDraw.Draw(pill_layer, 'RGBA')
            pdraw.rounded_rectangle((0, 0, inner_w - 1, pill_h - 1), radius=12, fill='#FFF6E0', outline=pal['gold'], width=2)
            draw_tabular_text(pdraw, (inner_w // 2, pill_h // 2), delta_callout,
                              fit_font(pdraw, theme_cfg, delta_callout, 23, inner_w - 36, mono=True),
                              surface_tokens('light', theme_cfg)['number'], anchor='mm')
            if has_timings and d_u < 0.999:
                pill_layer.putalpha(pill_layer.getchannel('A').point(lambda v: round(v * d_u)))
            card_layer.alpha_composite(pill_layer, (inner_left, pill_y0 + round(10 * (1.0 - d_u))))

    _composite_rgba_onto(draw, card_layer, (col_left - margin, col_top - margin + card_dy))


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

    gap = 16
    font_size = 40 if canvas_w <= 1200 else 36
    font = load_sans_font(theme_cfg, font_size)
    while font_size > 22:
        font = load_sans_font(theme_cfg, font_size)
        w_try = [tabular_text_length(draw, w, font) for w in tokens]
        if sum(w_try) + gap * max(0, len(tokens) - 1) <= max_width:
            break
        font_size -= 2

    word_widths = [tabular_text_length(draw, w, font) for w in tokens]
    total_w = sum(word_widths) + gap * max(0, len(tokens) - 1)
    x = (canvas_w - total_w) / 2.0
    cy = (top_y + bot_y) / 2.0
    words_layout = []
    for (word, (_, timing)), w_len in zip(zip(tokens, paired), word_widths):
        words_layout.append((word, w_len, x, cy, timing))
        x += w_len + gap

    text_left = min(item[2] for item in words_layout)
    text_right = max(item[2] + item[1] for item in words_layout)
    if text_left < 24 or text_right > canvas_w - 24:
        _record_frame_issue(f'caption "{" ".join(tokens)[:40]}" runs past the frame edge')
    plate_w = (text_right - text_left) + 56
    plate_x0 = round((canvas_w - plate_w) / 2.0)
    half_h = round(font_size * 0.55) + 14
    plate_box = (
        plate_x0,
        round(cy - half_h),
        round(plate_x0 + plate_w),
        round(cy + half_h),
    )
    pal = get_palette(theme_cfg)
    draw_editorial_plate(
        draw, plate_box, surface='dark', radius=16,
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

    ivory_rgb = '#FAF9F5'
    gold_rgb = '#E0A938'
    for idx_w, (word, _, wx, w_cy, _) in enumerate(words_layout):
        color = gold_rgb if idx_w <= highlight_upto else ivory_rgb
        draw_tabular_text(draw, (wx, w_cy), word, font, color, anchor='lm')


def _apply_camera_motion(canvas, motion_name, beat_progress, target_w, target_h):
    """Strictly locked 1.000 camera scale across every frame, act transition, and loop bridge."""
    del motion_name, beat_progress, target_w, target_h
    return canvas


def build_ffmpeg_camera_vf(
    w: int,
    h: int,
    *,
    duration_sec: float = 10.0,
    max_zoom: float = 1.0,
    punch_times: list[float] | None = None,
    loop_return_sec: float = 0.45,
) -> str:
    """Return a strictly locked 1.000x FFmpeg scale+crop filter (zero zoom-ins or zoom-outs)."""
    del duration_sec, max_zoom, punch_times, loop_return_sec
    iw, ih = int(w), int(h)
    return (
        f"scale=w='trunc(iw*(1.0000)/2)*2':h='trunc(ih*(1.0000)/2)*2':eval=frame:flags=bilinear,"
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


def compute_finley_glide_motion(
    cur_x: float,
    prev_placement: tuple[int, int, int] | None,
    shot_time: float,
    move_duration: float = 0.42,
) -> tuple[float, float, float]:
    """Return (torso_lean_deg, step_bounce_y, arm_lag_sec) during 0.42s horizontal stage glides."""
    if prev_placement is None or move_duration <= 0.0 or shot_time >= move_duration or shot_time < 0.0:
        return 0.0, 0.0, 0.0
    dx = float(cur_x) - float(prev_placement[0])
    if abs(dx) < 8.0:
        return 0.0, 0.0, 0.0
    u = max(0.0, min(1.0, float(shot_time) / float(move_duration)))
    dir_sign = 1.0 if dx > 0 else -1.0
    arc = math.sin(math.pi * u)
    # Lean torso 4 deg into horizontal movement with subtle 5px step bounce and 0.06s overlapping arm lag.
    lean_deg = 4.0 * dir_sign * arc
    step_bounce_y = -5.0 * abs(math.sin(2.0 * math.pi * u))
    return lean_deg, step_bounce_y, 0.06


def compute_finley_placement(stage_box, bounds, chart, bag_offers, choices, shot_role, is_hook, shot_time,
                             prev_placement=None, move_duration: float = 0.42):
    """Center Finley at (540, 1260) on hook/outro, and cubic ease-out glide to x~215 on left during card beats."""
    left, right = bounds
    center = (left + right) // 2
    stage_top, stage_bot = stage_box[1], stage_box[3]
    beat_ease = ease_out_cubic(min(1.0, shot_time / max(0.05, float(move_duration))))
    has_right_cards = bool(bag_offers or choices or chart)

    if shot_role == 'outro' or (is_hook and not bag_offers and not chart):
        # Exact centered placement (x=540, feet baseline y=1260) for invisible Frame N-1 == Frame 0 loop.
        avail_h = stage_bot - stage_top
        size = 648 if avail_h >= 960 else min(610, max(500, round(avail_h * 0.62)))
        finley_x = center
        feet_y = min(stage_bot - 14, 1260) if stage_top <= 320 else min(stage_bot - 14, stage_top + round(avail_h * 0.94))
        finley_y = feet_y - round(size * FEET_BOT_NORM)
    elif has_right_cards:
        size = 516
        finley_x = 215 if left <= 120 else left + 125
        rise = round(6 * (1.0 - beat_ease))
        finley_y = stage_bot - round(size * FEET_BOT_NORM) - 10 + rise
    elif shot_role == 'payoff':
        size = 540
        finley_x = 215 if left <= 120 else left + 125
        finley_y = stage_bot - round(size * FEET_BOT_NORM) - 10
    else:
        size = 540
        finley_x = 215 if left <= 120 else left + 125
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
    del bounds
    pal = get_palette(theme_cfg)
    # Dec 18: option cards are light plates with dark ink (Sathwik disliked the near-black boxes and the
    # grey wash they got when dimmed). A dimmed light card fades toward the cream page instead.
    plate = surface_tokens('light', theme_cfg)
    col_left, col_top, col_right, col_bot = col_box
    col_w = col_right - col_left
    col_h = col_bot - col_top
    hero_x0, hero_y0, hero_x1, hero_y1 = 80, stage_top, 1000, stage_top + 340
    hero_pad = 36
    hero_sub_gap = 28
    hero_sub_w = (920 - hero_pad * 2 - hero_sub_gap) // 2
    hook_boxes = [
        (hero_x0 + hero_pad, hero_y0 + hero_pad, hero_x0 + hero_pad + hero_sub_w, hero_y1 - hero_pad),
        (hero_x1 - hero_pad - hero_sub_w, hero_y0 + hero_pad, hero_x1 - hero_pad, hero_y1 - hero_pad),
    ]
    tones = _infer_hook_choice_tones(choices, choice_tones=choice_tones)
    choice_t = max(0.0, float(shot_time or current_t or 0.0))
    choice_phase = int(choice_t // VISUAL_INTERRUPT_INTERVAL_SEC)
    has_timings = bool(
        speech_word_timings
        and any(isinstance(w, dict) and 'start' in w and 'end' in w for w in speech_word_timings)
    )
    choice_texts = [str(c.get('label', c) if isinstance(c, dict) else c) for c in choices[:2]]
    rw_info = resolve_spoken_row_weights(
        choice_texts, speech_word_timings, current_t, shot_role=shot_role,
    )
    fallback_choice = (choice_phase % max(1, min(2, len(choices)))) if ((not is_hook) and choice_phase >= 1) else None

    margin = 20
    glide_u = 1.0
    if is_hook:
        shell_x0, shell_y0, shell_x1, shell_y1 = hero_x0, hero_y0 + slide_dy, hero_x1, hero_y1 + slide_dy
        layer_w = (shell_x1 - shell_x0) + margin * 2
        layer_h = (shell_y1 - shell_y0) + margin * 2
        layer = Image.new('RGBA', (layer_w, layer_h), (0, 0, 0, 0))
        _draw_editorial_card_shell(
            layer, (margin, margin, margin + (shell_x1 - shell_x0), margin + (shell_y1 - shell_y0)),
            theme_cfg, surface='light', radius=24, border_color='#D8D3C8', border_width=2,
        )
        ldraw = ImageDraw.Draw(layer, 'RGBA')
        ox, oy = shell_x0 - margin, shell_y0 - margin
    else:
        is_gliding = prev_finley_placement is not None and move_duration > 0.0 and shot_time < move_duration
        glide_u = ease_out_cubic(shot_time / move_duration) if is_gliding else 1.0
        sx0 = round(hero_x0 + (col_left - hero_x0) * glide_u)
        sy0 = round(hero_y0 + (col_top - hero_y0) * glide_u) + slide_dy
        sx1 = round(hero_x1 + (col_right - hero_x1) * glide_u)
        sy1 = round(hero_y1 + (col_bot - hero_y1) * glide_u) + slide_dy
        sw, sh = sx1 - sx0, sy1 - sy0
        layer = Image.new('RGBA', (sw + margin * 2, sh + margin * 2), (0, 0, 0, 0))
        _draw_editorial_card_shell(
            layer, (margin, margin, margin + sw, margin + sh),
            theme_cfg, surface='light', radius=24, border_color='#D8D3C8', border_width=2,
        )
        ldraw = ImageDraw.Draw(layer, 'RGBA')
        pad = 36
        if glide_u > 0.45:
            hdr_alpha = min(1.0, (glide_u - 0.45) / 0.55)
            hdr_layer = Image.new('RGBA', (sw + margin * 2, sh + margin * 2), (0, 0, 0, 0))
            hdraw = ImageDraw.Draw(hdr_layer, 'RGBA')
            draw_tracked_text(hdraw, (margin + pad, margin + pad + 16), 'COMPARE OPTIONS',
                              load_sans_font(theme_cfg, 22), pal['muted'], tracking=0.06, anchor='lm', uppercase=True)
            hdraw.line((margin + pad, margin + pad + 44, margin + sw - pad, margin + pad + 44),
                       fill='#D8D3C8', width=1)
            if hdr_alpha < 0.999:
                hdr_layer.putalpha(hdr_layer.getchannel('A').point(lambda v: round(v * hdr_alpha)))
            layer.alpha_composite(hdr_layer)
        ox, oy = sx0 - margin, sy0 - margin

    # Compute relative numeric bar ratios for chunky 24px pill bars inside choice cards.
    parsed_vals = []
    for raw_c in choices[:2]:
        lbl = str(raw_c.get('label', '') if isinstance(raw_c, dict) else raw_c)
        _, anc = _split_clash_anchor(lbl)
        parsed_vals.append(_numeric_value(anc) or 1.0)
    max_choice_val = max(parsed_vals, default=1.0) or 1.0

    for i, raw_choice in enumerate(choices[:2]):
        if isinstance(raw_choice, dict):
            label = str(raw_choice.get('label', ''))
            tag_label = str(raw_choice.get('tag', f'OPTION {chr(65 + i)}')).upper()
        else:
            label = str(raw_choice)
            tag_label = f'OPTION {chr(65 + i)}'

        if is_hook:
            spot_w, row_op = 0.0, 1.0
            sx0, sy0, sx1, sy1 = hook_boxes[i]
            x0, y0, x1, y1 = sx0 - ox, sy0 + slide_dy - oy, sx1 - ox, sy1 + slide_dy - oy
        else:
            if has_timings:
                spot_w = rw_info['spot_weights'][i]
                target_op = rw_info['opacities'][i]
            else:
                is_sp = fallback_choice == i
                spot_w = 1.0 if is_sp else 0.0
                target_op = 1.0 if (is_sp or fallback_choice is None) else 0.58
            # Smoothly blend from Hero Card full opacity (1.0) into calm preview/spotlight opacity across glide.
            row_op = 1.0 + (target_op - 1.0) * glide_u
            pad = 36
            stack_top = col_top + pad + 62
            stack_h = (col_h - pad * 2 - 62 - 22) // 2
            ty0 = stack_top + i * (stack_h + 22) + slide_dy
            tx0, ty0, tx1, ty1 = col_left + pad, ty0, col_right - pad, ty0 + stack_h
            if prev_finley_placement is not None and move_duration > 0.0 and shot_time < move_duration:
                u = ease_out_cubic(shot_time / move_duration)
                hx0, hy0, hx1, hy1 = hook_boxes[i]
                x0 = round(hx0 + (tx0 - hx0) * u) - ox
                y0 = round(hy0 + (ty0 - hy0) * u) - oy
                x1 = round(hx1 + (tx1 - hx1) * u) - ox
                y1 = round(hy1 + (ty1 - hy1) * u) - oy
            else:
                x0, y0, x1, y1 = tx0 - ox, ty0 - oy, tx1 - ox, ty1 - oy

        tone = tones[i]
        accent_c = plate['loss'] if tone == 'loss' else plate['teal']
        outline_c = plate['number'] if spot_w > 0.35 else accent_c
        outline_w = 3 if spot_w > 0.35 else 2
        ctx_text, anchor_text = _split_clash_anchor(label)
        fill_ratio = max(0.20, min(1.0, abs(parsed_vals[i]) / max_choice_val))

        def _render_choice_plate(cdraw, rx0, ry0, rx1, ry1, _tag=tag_label, _ctx=ctx_text, _anc=anchor_text,
                                 _ac=accent_c, _oc=outline_c, _ow=outline_w, _ratio=fill_ratio):
            draw_editorial_plate(cdraw, (rx0, ry0, rx1, ry1),
                                 surface='light', radius=18, accent_bar=_oc, theme_cfg=theme_cfg)
            cdraw.rounded_rectangle((rx0, ry0, rx1, ry1), radius=18, outline=_oc, width=_ow)
            cdraw.rounded_rectangle((rx0 + 18, ry0 + 1, rx1 - 18, ry0 + 6), radius=3, fill=_oc)
            draw_tracked_text(cdraw, (rx0 + 24, ry0 + 26), _tag,
                              load_sans_font(theme_cfg, 20), _ac, tracking=0.06, anchor='lm', uppercase=True)
            cdraw.line((rx0 + 24, ry0 + 44, rx1 - 24, ry0 + 44), fill=plate['border'], width=1)
            inner_w = (rx1 - rx0) - 52
            cx = (rx0 + rx1) // 2
            bar_h = 16
            bar_y0 = ry1 - 14 - bar_h
            avail_mid = max(44, bar_y0 - (ry0 + 44) - 12)
            if _ctx:
                ctx_y = ry0 + 44 + 12 + round((avail_mid - 24) * 0.24)
                anc_y = ry0 + 44 + 12 + round((avail_mid - 24) * 0.76)
                max_anc_sz = min(64, max(22, round((avail_mid - 24) * 0.42)))
                cdraw.text((cx, ctx_y), _ctx,
                           font=fit_font(cdraw, theme_cfg, _ctx, 32, inner_w),
                           fill=plate['text'], anchor='mm')
                draw_tabular_text(cdraw, (cx, anc_y), _anc,
                                  fit_font(cdraw, theme_cfg, _anc, max_anc_sz, inner_w, mono=True),
                                  _ac, anchor='mm')
            else:
                anc_y = ry0 + 44 + avail_mid // 2 + 2
                max_anc_sz = min(64, max(22, round(avail_mid * 0.48)))
                draw_tabular_text(cdraw, (cx, anc_y), _anc,
                                  fit_font(cdraw, theme_cfg, _anc, max_anc_sz, inner_w, mono=True),
                                  _ac, anchor='mm')
            bar_x0, bar_x1 = rx0 + 26, rx1 - 26
            cdraw.rounded_rectangle((bar_x0, bar_y0, bar_x1, bar_y0 + bar_h), radius=9, fill=plate['bg_alt'])
            fill_w = max(20, round((bar_x1 - bar_x0) * _ratio))
            cdraw.rounded_rectangle((bar_x0, bar_y0, bar_x0 + fill_w, bar_y0 + bar_h), radius=9, fill=_ac)

        if is_hook:
            _render_choice_plate(ldraw, x0, y0, x1, y1)
        else:
            sub_w, sub_h = max(40, x1 - x0), max(40, y1 - y0)
            sub_layer = _draw_row_spotlight_layer(
                sub_w, sub_h, spot_weight=spot_w, opacity=row_op, draw_fn=_render_choice_plate,
            )
            layer.alpha_composite(sub_layer, (x0 - 20, y0 - 20))

    if (is_hook or glide_u < 0.85) and len(choices) >= 2:
        vs_alpha = 1.0 if is_hook else max(0.0, 1.0 - glide_u / 0.85)
        vs_cx = ((hero_x0 + hero_x1) // 2) - ox
        vs_cy = ((hook_boxes[0][1] + hook_boxes[0][3]) // 2 + slide_dy) - oy
        if is_hook:
            ldraw.rounded_rectangle((vs_cx - 30, vs_cy - 22, vs_cx + 30, vs_cy + 22),
                                    radius=14, fill=plate['bg'], outline=plate['number'], width=2)
            ldraw.text((vs_cx, vs_cy), 'VS', font=load_sans_font(theme_cfg, 22),
                       fill=plate['number'], anchor='mm')
        elif vs_alpha > 0.02:
            vs_layer = Image.new('RGBA', (72, 56), (0, 0, 0, 0))
            vdraw = ImageDraw.Draw(vs_layer, 'RGBA')
            vdraw.rounded_rectangle((6, 6, 66, 50), radius=14, fill=plate['bg'], outline=plate['number'], width=2)
            vdraw.text((36, 28), 'VS', font=load_sans_font(theme_cfg, 22), fill=plate['number'], anchor='mm')
            vs_layer.putalpha(vs_layer.getchannel('A').point(lambda v: round(v * vs_alpha)))
            layer.alpha_composite(vs_layer, (vs_cx - 36, vs_cy - 28))

    _composite_rgba_onto(draw, layer, (ox, oy))


def _resolve_card_aim_and_gaze(
    col_box: tuple[int, int, int, int] | None,
    finley_x: int,
    finley_y: int,
    size: int,
    center_x: int,
    *,
    chart: dict | None,
    bag_offers: list | None,
    choices: list | None,
    is_hook: bool,
    shot_role: str | None,
    eff_pose: str,
    caption_text: str,
    speech_word_timings: list[dict] | None,
    current_t: float,
) -> tuple[int, tuple[float, float] | None, float]:
    """Compute inward pointing direction, rig-space target (card_cx, active_row_cy), and pupil gaze offset."""
    if is_hook or shot_role == 'outro' or abs(finley_x - center_x) <= 8 or not col_box or not (chart or bag_offers or choices):
        return 0, None, 0.0

    inward_side = 1 if finley_x < center_x else -1
    card_cx = (col_box[0] + col_box[2]) / 2.0
    active_cy = (col_box[1] + col_box[3]) / 2.0
    if isinstance(chart, dict) and chart.get('rows'):
        rows = chart['rows']
        steps = chart.get('equations')
        delta_callout = _derive_payoff_delta_callout(chart) if shot_role == 'payoff' else str(chart.get('delta_callout') or '').strip()
        row_texts = [
            f"{r.get('label', '')} {eq} {r.get('value', '')}" if steps else f"{r.get('label', '')} {r.get('value', '')}"
            for r, eq in (zip(rows, steps) if steps else [(r, '') for r in rows])
        ]
        rw = resolve_spoken_row_weights(
            row_texts, speech_word_timings, current_t, shot_role=shot_role, delta_callout=delta_callout,
        )
        row0_cy = col_box[1] + 205.0
        row1_cy = col_box[1] + 415.0
        delta_cy = col_box[1] + 580.0
        w0 = rw['spot_weights'][0] if len(rw['spot_weights']) > 0 else 0.0
        w1 = rw['spot_weights'][1] if len(rw['spot_weights']) > 1 else 0.0
        if rw['delta_active']:
            active_cy = row1_cy + (delta_cy - row1_cy) * rw['delta_u']
        elif w0 + w1 > 1e-4:
            active_cy = (row0_cy * w0 + row1_cy * w1) / (w0 + w1)
        else:
            active_cy = (row0_cy + row1_cy) * 0.5
    elif choices:
        rw = resolve_spoken_row_weights(
            [str(c.get('label', c) if isinstance(c, dict) else c) for c in choices[:2]],
            speech_word_timings, current_t, shot_role=shot_role,
        )
        c0_cy = col_box[1] + 220.0
        c1_cy = col_box[1] + 455.0
        w0 = rw['spot_weights'][0] if len(rw['spot_weights']) > 0 else 0.0
        w1 = rw['spot_weights'][1] if len(rw['spot_weights']) > 1 else 0.0
        if w0 + w1 > 1e-4:
            active_cy = (c0_cy * w0 + c1_cy * w1) / (w0 + w1)

    scale_rig = max(0.2, float(size) / RIG_HEIGHT)
    aim_rig = (
        RIG_CENTER + (card_cx - finley_x) / scale_rig,
        (active_cy - finley_y) / scale_rig,
    )
    is_question = '?' in (caption_text or '')
    non_chart_pose = eff_pose in ('stressed', 'thinking', 'thinking_chin', 'welcoming_open_hands', 'confident_rule')
    gaze_px = 0.0 if (is_question or non_chart_pose) else (3.5 * inward_side)
    return inward_side, aim_rig, gaze_px


def apply_learned_rules_to_cfg(
    theme_cfg: dict,
    *,
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
) -> list[str]:
    """Load config/learned_edit_rules.md once per render config and return active QA/edit rules."""
    cached = theme_cfg.get('_loaded_learned_rules') if isinstance(theme_cfg, dict) else None
    if isinstance(cached, list) and rules_path == DEFAULT_LEARNED_RULES_PATH:
        return cached
    rules = load_learned_edit_rules(rules_path, max_rules=40)
    if isinstance(theme_cfg, dict):
        theme_cfg['_loaded_learned_rules'] = rules
    return rules


def extract_frame_kinematics_telemetry(
    *,
    frame_idx: int,
    t: float,
    finley_cx: float,
    finley_y: float,
    size: int,
    pose_name: str,
    inward_side: int,
    aim_rig_target: tuple[float, float] | None,
    gaze_px: float,
    pose_elapsed: float,
    has_chart: bool,
    story_role: str | None = None,
    card_side: str | None = None,
    prev_pose: str | None = None,
    pose_blend: float = 1.0,
    is_speaking: bool = False,
    fps: float = 60.0,
    speech_energy: float | None = None,
    previous_pose_elapsed: float = 0.0,
    prev_inward_side: int | None = None,
    loop_settle_progress: float = 0.0,
    word_timings: list[dict] | None = None,
    torso_lean_override_deg: float = 0.0,
    step_bounce_y: float = 0.0,
    framing_mode: str = '',
    text_boxes: list[tuple[int, int, int, int]] | None = None,
    caption_cx: float | None = None,
    caption_y: float | None = None,
) -> dict:
    """Compute crisp stage wrist coordinates, joint angles, head box, and caption telemetry."""
    lw, rw = get_finley_wrist_positions(
        pose_name,
        finley_cx=finley_cx,
        finley_y=finley_y,
        size=size,
        inward_side=inward_side,
        aim_rig_target=aim_rig_target,
        pose_elapsed=pose_elapsed,
    )
    joints = get_finley_joint_state(
        prev_pose or pose_name,
        pose_name,
        pose_blend,
        is_speaking,
        frame_idx,
        fps=fps,
        pose_elapsed=pose_elapsed,
        previous_pose_elapsed=previous_pose_elapsed,
        speech_energy=speech_energy,
        inward_side=inward_side,
        prev_inward_side=prev_inward_side,
        aim_rig_target=aim_rig_target,
        gaze_px=gaze_px,
        loop_settle_progress=loop_settle_progress,
        word_timings=word_timings,
        current_t=t,
        torso_lean_override_deg=torso_lean_override_deg,
        step_bounce_y=step_bounce_y,
    )
    scale = float(size) / RIG_HEIGHT
    head_cx = float(finley_cx)
    head_cy = float(finley_y) + 174.0 * scale
    head_r = 92.0 * scale
    finley_head_box = (
        round(head_cx - head_r),
        round(head_cy - head_r),
        round(head_cx + head_r),
        round(head_cy + head_r),
    )
    pointing_wrist = rw if inward_side >= 0 else lw
    out = {
        'frame_idx': int(frame_idx),
        't': round(float(t), 4),
        'story_role': str(story_role or ''),
        'framing_mode': str(framing_mode or ''),
        'has_chart': bool(has_chart),
        'card_side': str(card_side or ''),
        'finley_cx': round(float(finley_cx), 1),
        'finley_y': round(float(finley_y), 1),
        'finley_size': int(size),
        'finley_head_box': list(finley_head_box),
        'pose': str(pose_name),
        'inward_side': int(inward_side),
        'left_wrist_x': round(float(lw[0]), 1),
        'right_wrist_x': round(float(rw[0]), 1),
        'wrist_x': round(float(pointing_wrist[0]), 1),
        'gaze_px': round(float(gaze_px), 2),
        'joint_angles': joints,
    }
    if text_boxes:
        out['text_boxes'] = [list(b) for b in text_boxes]
    if caption_cx is not None:
        out['caption_cx'] = round(float(caption_cx), 1)
    if caption_y is not None:
        out['caption_y'] = round(float(caption_y), 1)
    return out


# ---------------------------------------------------------------------------
# 4-Mode Dynamic Camera & Framing Engine (1920x1080 Long-Form)
# ---------------------------------------------------------------------------
FRAMING_MODES = ('fullscreen_data', 'center_stage', 'split_stage', 'pip_reaction')
PIP_REACTIONS = ('shocked_math', 'skeptical_brow', 'thinking_chin', 'confident_rule')
PIP_REACTION_TO_POSE = {
    'shocked_math': 'surprised',
    'skeptical_brow': 'stressed',
    'thinking_chin': 'thinking',
    'confident_rule': 'confident',
}
ACT_PROGRESS_LABELS = {
    'setup_and_trap': 'ACT 1: THE HOOK',
    'math_simulation': 'ACT 2: THE AUTOPSY',
    'edge_cases_and_rule': 'ACT 3: THE MARGIN RULE',
}


def assign_longform_framing_modes(scenes: list[dict]) -> list[dict]:
    """Rotate long-form scenes across 4 camera framing modes without >2 consecutive repeats."""
    n = len(scenes)
    if n <= 0:
        return []
    # Base rotation weighted ~45% fullscreen_data, ~25% split_stage, ~15% center_stage, ~15% pip_reaction
    cycle = [
        'fullscreen_data',
        'split_stage',
        'fullscreen_data',
        'pip_reaction',
        'fullscreen_data',
        'split_stage',
        'fullscreen_data',
    ]
    out: list[dict] = []
    prev_stage = None
    cycle_pos = 0
    for idx, sc in enumerate(scenes):
        stage = str(sc.get('stage') or 'setup_and_trap')
        explicit = str(sc.get('framing_mode') or '').strip()
        is_act_transition = (prev_stage is not None and stage != prev_stage)
        if explicit in FRAMING_MODES:
            mode = explicit
        elif idx == 0 or idx == n - 1 or is_act_transition:
            mode = 'center_stage'
        else:
            mode = cycle[cycle_pos % len(cycle)]
            cycle_pos += 1

        # Enforce never >2 consecutive identical modes
        if len(out) >= 2 and out[-1]['mode'] == mode and out[-2]['mode'] == mode:
            mode = next((m for m in ('fullscreen_data', 'split_stage', 'pip_reaction') if m != mode), 'split_stage')

        split_side = str(sc.get('split_side') or '').strip()
        if split_side not in ('left', 'right'):
            if 'edge_cases' in stage or idx >= max(1, (2 * n) // 3):
                split_side = 'right'
            elif 'math_simulation' in stage:
                split_side = 'left' if (idx % 2 == 0) else 'right'
            else:
                split_side = 'left'

        pip_react = str(sc.get('pip_reaction') or PIP_REACTIONS[idx % len(PIP_REACTIONS)])
        out.append({
            'mode': mode,
            'split_side': split_side,
            'pip_reaction': pip_react,
        })
        prev_stage = stage
    return out


def render_top_act_progress_bar(
    canvas: Image.Image,
    theme_cfg: dict,
    *,
    stage_key: str,
    episode_progress: float,
    act_elapsed: float = 0.0,
) -> None:
    """Draw a sleek transient chapter pill for the first 3.5s of each Act (0.35s fade in/out)."""
    del episode_progress
    dur_total = 3.5
    fade_sec = 0.35
    elapsed = float(act_elapsed or 0.0)
    if elapsed < 0.0 or elapsed > dur_total:
        return
    if elapsed < fade_sec:
        alpha = cubic_bezier_ease(elapsed / fade_sec)
    elif elapsed > dur_total - fade_sec:
        alpha = max(0.0, 1.0 - cubic_bezier_ease((elapsed - (dur_total - fade_sec)) / fade_sec))
    else:
        alpha = 1.0
    if alpha <= 0.01:
        return

    act_lbl = ACT_PROGRESS_LABELS.get(stage_key, 'ACT 1: THE HOOK')
    layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer, 'RGBA')
    font = load_sans_font(theme_cfg, 18)
    lbl_w = tracked_text_length(ld, act_lbl, font, tracking=0.07)
    pill_x1 = canvas.width - 88
    pill_x0 = round(pill_x1 - lbl_w - 48)
    pill_y0 = 36
    pill_y1 = pill_y0 + 38
    ld.rounded_rectangle(
        (pill_x0, pill_y0, pill_x1, pill_y1),
        radius=19,
        fill=(240, 238, 230, 240),
        outline=(27, 107, 99, 220),
        width=2,
    )
    draw_tracked_text(
        ld,
        (pill_x0 + 24, (pill_y0 + pill_y1) // 2),
        act_lbl,
        font,
        '#1B6B63',
        tracking=0.07,
        anchor='lm',
        uppercase=True,
    )
    if alpha < 0.99:
        layer.putalpha(layer.getchannel('A').point(lambda v: round(v * alpha)))
    _composite_rgba_onto(canvas, layer)


_KINETIC_HEADER_CACHE: dict[tuple, tuple[Image.Image, list[tuple[int, int, int, int]]]] = {}


def render_center_stage_kinetic_backdrop(
    canvas: Image.Image,
    theme_cfg: dict,
    phrase: str,
    *,
    progress: float = 1.0,
    subtitle: str = '',
    return_boxes: list[tuple[int, int, int, int]] | None = None,
) -> None:
    """Render crisp #1A1A1A editorial headline typography cleanly ABOVE center_stage Finley (y=150..310)."""
    clean = strip_banned_meta_labels(str(phrase or '')).strip()
    if not clean:
        return
    u = cubic_bezier_ease(min(1.0, max(0.0, float(progress))))
    if u <= 0.01:
        return
    clean_sub = strip_banned_meta_labels(str(subtitle or '')).strip()
    if u >= 0.999:
        ckey = (canvas.size, clean, clean_sub)
        hit = _KINETIC_HEADER_CACHE.get(ckey)
        if hit is not None:
            cached_layer, cached_boxes = hit
            if return_boxes is not None:
                return_boxes.extend(cached_boxes)
            _composite_rgba_onto(canvas, cached_layer)
            return
    boxes_out: list[tuple[int, int, int, int]] = []
    layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer, 'RGBA')
    cx = canvas.width // 2
    dy = round(12 * (1.0 - u))

    # Centered @MARGINOFMATH eyebrow cleanly at top-center
    mark_font = load_sans_font(theme_cfg, 20)
    draw_tracked_text(ld, (cx, 122 + dy), '@MARGINOFMATH', mark_font, '#6A655E', tracking=0.08, anchor='mm', uppercase=True)

    # Crisp #1A1A1A serif headline strictly inside y=150..310 (well above Finley head at y>=400)
    h_font = fit_font(ld, theme_cfg, clean, 68, canvas.width - 320, serif=True)
    h_y = 198 + dy
    ld.text((cx, h_y), clean, font=h_font, fill=(26, 26, 26, round(255 * u)), anchor='mm')
    hb = ld.textbbox((cx, h_y), clean, font=h_font, anchor='mm')
    boxes_out.append((int(hb[0]), int(hb[1]), int(hb[2]), int(hb[3])))

    if clean_sub and clean_sub.casefold() != clean.casefold():
        sub_font = fit_font(ld, theme_cfg, clean_sub, 30, canvas.width - 420, mono=True)
        s_y = 268 + dy
        draw_tabular_text(ld, (cx, s_y), clean_sub, sub_font, (27, 107, 99, round(255 * u)), anchor='mm')
        sb = ld.textbbox((cx, s_y), clean_sub, font=sub_font, anchor='mm')
        boxes_out.append((int(sb[0]), int(sb[1]), int(sb[2]), int(sb[3])))
    else:
        ld.line((cx - 180, 250 + dy, cx + 180, 250 + dy), fill=(216, 211, 200, round(255 * u)), width=2)

    if u >= 0.999:
        if len(_KINETIC_HEADER_CACHE) >= 32:
            _KINETIC_HEADER_CACHE.clear()
        _KINETIC_HEADER_CACHE[(canvas.size, clean, clean_sub)] = (layer, boxes_out)
    if return_boxes is not None:
        return_boxes.extend(boxes_out)
    _composite_rgba_onto(canvas, layer)


def render_pip_reaction_badge(
    canvas: Image.Image,
    rig: Image.Image,
    *,
    cx: int = 1720,
    cy: int = 880,
    radius: int = 125,
    border_hex: str = '#1B6B63',
    border_px: int = 3,
) -> None:
    """Composite Finley inside a circular Picture-in-Picture badge with a 3px #1B6B63 border."""
    d = radius * 2
    badge = Image.new('RGBA', (d, d), (250, 249, 245, 255))
    # Crop upper-body / head reaction framing from rig
    crop_h = max(1, int(rig.height * 0.56))
    upper = rig.crop((0, 0, rig.width, crop_h))
    scale = (d * 1.06) / max(1, min(upper.width, upper.height))
    resized = upper.resize((max(1, round(upper.width * scale)), max(1, round(upper.height * scale))), Image.Resampling.LANCZOS)
    px = (d - resized.width) // 2
    py = max(-round(d * 0.08), (d - resized.height) // 2)
    badge.alpha_composite(resized, (px, py))

    mask = Image.new('L', (d, d), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, d - 1, d - 1), fill=255)
    badge.putalpha(mask)

    bd = ImageDraw.Draw(badge, 'RGBA')
    bd.ellipse((1, 1, d - 2, d - 2), outline=border_hex, width=border_px)

    # Soft shadow behind circular PiP
    sh = Image.new('RGBA', (d + 16, d + 16), (0, 0, 0, 0))
    ImageDraw.Draw(sh, 'RGBA').ellipse((4, 6, d + 12, d + 14), fill=(26, 26, 26, 36))
    _composite_rgba_onto(canvas, sh, (cx - radius - 8, cy - radius - 4))
    _composite_rgba_onto(canvas, badge, (cx - radius, cy - radius))


_BACKDROP_LAYER_CACHE: dict[tuple, Image.Image] = {}


def _render_scene_backdrop(canvas: Image.Image, scene_name: str, w: int, h: int, frame_idx: int,
                           act_pal: dict, pal: dict, theme_cfg: dict, *, fps: float = 60.0) -> None:
    if scene_name == 'living_room_storm':
        draw = ImageDraw.Draw(canvas, 'RGBA')
        _draw_living_room_storm_scene(draw, w, h, frame_idx, act_pal, theme_cfg, fps=fps)
        return
    cache_key = (
        scene_name, w, h,
        str(act_pal.get('bg_top', '')), str(act_pal.get('bg_bot', '')),
        str(pal.get('bg', '')), str(theme_cfg.get('visuals', {}).get('palette_variant', 'warm_ivory')),
    )
    cached = _BACKDROP_LAYER_CACHE.get(cache_key)
    if cached is None:
        cached = Image.new('RGBA', (w, h), pal['bg'])
        draw = ImageDraw.Draw(cached, 'RGBA')
        act_top, act_bot = act_pal['bg_top'], act_pal['bg_bot']
        if scene_name == 'cafe':
            _draw_cafe_scene(draw, w, h, act_pal, theme_cfg)
        elif scene_name == 'checkout_counter':
            _draw_checkout_scene(draw, w, h, act_pal, theme_cfg)
        elif scene_name == 'apartment_tour':
            _draw_ivory_backdrop(draw, w, h, act_top, act_bot)
            draw.rectangle((610, 310, 980, 900), fill='#ECE8DC', outline=pal['border'], width=2)
            draw.line((795, 310, 795, 900), fill=pal['border'], width=1)
            draw.polygon([(610, 900), (980, 900), (480, 1190), (80, 1190)], fill=(224, 169, 56, 18))
        elif scene_name == 'grocery_aisle':
            _draw_grocery_scene(draw, w, h, act_pal, theme_cfg)
        else:
            _draw_ivory_backdrop(draw, w, h, act_top, act_bot)
            for gy in range(280, h - 220, 200):
                draw.line((0, gy, w, gy), fill='#E5E0D5', width=1)
        if len(_BACKDROP_LAYER_CACHE) >= 32:
            _BACKDROP_LAYER_CACHE.clear()
        _BACKDROP_LAYER_CACHE[cache_key] = cached
    canvas.paste(cached, (0, 0))


def render_frame(theme_cfg, scene_name, pose_name, badge_text, caption_text, is_speaking, frame_idx,
                 camera_motion='steady', beat_progress=0.0, prev_pose=None, pose_blend=1.0,
                 word_timings=None, current_t=0.0, is_hook=False, chart=None, pose_elapsed=0.0,
                 previous_pose_elapsed=0.0, speech_energy=None, bag_offers=None, worked_bags=0,
                 choices=None, shot_role=None, shot_time=0., shot_span=1., micro_tag=None,
                 timeline_progress=None, milestones=None, shot_recipe=None, chart_elapsed=None,
                 manim_frame_path=None, prev_finley_placement=None, move_duration=0.42,
                 chart_alpha=1.0, visual_recipe=None, choice_tones=None, speech_windows=None,
                 speech_word_timings=None, mouth_tracker=None, clip_end_t=None,
                 outgoing_chart=None, outgoing_chart_elapsed=0.0, outgoing_choices=None,
                 outgoing_choice_tones=None, outgoing_card_alpha=0.0, outgoing_visual_recipe=None,
                 outgoing_badge_text='', outgoing_badge_alpha=0.0, outgoing_is_hook=False,
                 badge_alpha=1.0, caption_alpha=1.0, loop_settle_progress=0.0, loop_target_scene=None,
                 outgoing_shot_role=None, outgoing_scene_name=None, scene_tx_alpha: float = 1.0,
                 wide_card: bool = False,
                 telemetry_sink: dict | None = None):
    visuals = theme_cfg['visuals']
    apply_learned_rules_to_cfg(theme_cfg)
    w, h = visuals['resolution']
    pal = get_palette(theme_cfg)
    act_top, act_bot = act_backdrop_colors(shot_role, pal)
    act_pal = {**pal, 'bg_top': act_top, 'bg_bot': act_bot}
    boxes = shorts_safe_boxes(theme_cfg)
    bounds = (boxes['header'][0], boxes['header'][2])
    center_x = (bounds[0] + bounds[1]) // 2
    col_box = stage_card_bounds(boxes['stage'], bounds, chart, bag_offers, choices, is_hook=is_hook, wide_upper=wide_card)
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
    if pose_elapsed <= 0.0 and prev_pose is None and float(pose_blend) >= 0.999 and interrupt_state['phase_idx'] > 0:
        eff_pose = interrupt_state['pose']
        int_tx = recommended_transition_sec(interrupt_state['prev_pose'], eff_pose, fps=float(visuals.get('fps', 60)), base_sec=0.42, max_deg_per_frame=8.5)
        if interrupt_state['phase_elapsed'] < int_tx and interrupt_state['prev_pose'] != eff_pose:
            eff_prev_pose = interrupt_state['prev_pose']
            eff_blend = interrupt_state['phase_elapsed'] / max(0.01, int_tx)
            eff_pose_elapsed = interrupt_state['phase_elapsed']
        elif eff_pose != pose_name:
            eff_prev_pose = interrupt_state['prev_pose']
            eff_blend = 1.0
            eff_pose_elapsed = interrupt_state['phase_elapsed']
    fps_val = float(visuals.get('fps', 60))
    canvas = Image.new('RGBA', (w, h), pal['bg'])
    _render_scene_backdrop(canvas, scene_name, w, h, frame_idx, act_pal, pal, theme_cfg, fps=fps_val)
    sc_alpha = max(0.0, min(1.0, float(scene_tx_alpha)))
    if sc_alpha < 0.99 and (outgoing_scene_name or outgoing_shot_role):
        out_sc_name = outgoing_scene_name or scene_name
        out_sc_role = outgoing_shot_role or shot_role
        out_top, out_bot = act_backdrop_colors(out_sc_role, pal)
        out_pal = {**pal, 'bg_top': out_top, 'bg_bot': out_bot}
        out_bg = Image.new('RGBA', (w, h), pal['bg'])
        _render_scene_backdrop(out_bg, out_sc_name, w, h, frame_idx, out_pal, pal, theme_cfg, fps=fps_val)
        canvas = Image.blend(out_bg, canvas, sc_alpha)
    settle_u = max(0.0, min(1.0, float(loop_settle_progress)))
    if settle_u > 0.01 and (loop_target_scene or shot_role == 'outro'):
        hook_top, hook_bot = act_backdrop_colors('hook', pal)
        hook_pal = {**pal, 'bg_top': hook_top, 'bg_bot': hook_bot}
        target_canvas = Image.new('RGBA', (w, h), pal['bg'])
        _render_scene_backdrop(target_canvas, loop_target_scene or scene_name, w, h, 0, hook_pal, pal, theme_cfg, fps=fps_val)
        canvas = Image.blend(canvas, target_canvas, settle_u)

    canvas = _apply_camera_motion(canvas, camera_motion, beat_progress, w, h)
    motion = visuals.get('mascot_motion', {})
    prop_color = (
        pal['gold']
        if (
            shot_role == 'escalation'
            and bag_offers
            and eff_pose not in ('stressed', 'thinking', 'thinking_chin', 'confident', 'confident_rule',
                                 'welcoming_open_hands', 'pointing_a', 'pointing_b', 'pointing_loop')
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
    has_any_outgoing_cards = bool(outgoing_card_alpha > 0.01 and (outgoing_chart or outgoing_choices))
    finley_x, finley_y, size = compute_finley_placement(
        boxes['stage'], bounds, chart or (outgoing_chart if has_any_outgoing_cards else None),
        bag_offers, choices or (outgoing_choices if has_any_outgoing_cards else None),
        shot_role, is_hook, shot_time,
        prev_placement=prev_finley_placement, move_duration=move_duration,
    )
    sync_words = speech_word_timings if speech_word_timings is not None else word_timings
    aim_chart = chart or (outgoing_chart if float(outgoing_card_alpha or 0.0) > 0.01 else None)
    aim_col_box = col_box or (
        stage_card_bounds(boxes['stage'], bounds, aim_chart, None, None, is_hook=False, wide_upper=wide_card)
        if aim_chart else None
    )
    aim_role = (outgoing_shot_role or 'payoff') if (aim_chart and not chart) else shot_role
    inward_side, aim_rig_target, gaze_px = _resolve_card_aim_and_gaze(
        aim_col_box, finley_x, finley_y, size, center_x,
        chart=aim_chart, bag_offers=bag_offers, choices=choices,
        is_hook=is_hook, shot_role=aim_role, eff_pose=eff_pose,
        caption_text=caption_text, speech_word_timings=sync_words, current_t=current_t,
    )
    # Only use prev_finley_placement's inward side if this pose transition began at the beat boundary while gliding.
    is_beat_entry_swap = (prev_finley_placement is not None) and (eff_pose_elapsed >= max(0.0, shot_time - 0.05))
    prev_inward_side = (
        inward_side
        if (not is_beat_entry_swap)
        else (0 if abs(prev_finley_placement[0] - center_x) <= 8 else (1 if prev_finley_placement[0] < center_x else -1))
    )
    glide_lean_deg, glide_bounce_y, raw_arm_lag_sec = compute_finley_glide_motion(
        finley_x, prev_finley_placement, shot_time, move_duration=move_duration,
    )
    arm_lag_sec = raw_arm_lag_sec if abs(float(eff_pose_elapsed) - float(shot_time)) <= 0.04 else 0.0
    inward_changed = prev_inward_side != inward_side
    rec_tx_sec = recommended_transition_sec(
        eff_prev_pose or eff_pose,
        eff_pose,
        fps=float(visuals.get('fps', 60)),
        inward_side_a=prev_inward_side,
        inward_side_b=inward_side,
        aim_rig_target=aim_rig_target,
        base_sec=(0.32 if shot_role == 'pause' else 0.42),
        max_deg_per_frame=(None if shot_role == 'pause' else 8.5),
    )
    if ((eff_prev_pose and eff_prev_pose != eff_pose) or inward_changed) and eff_pose_elapsed > 0.0 and (rec_tx_sec > 0.325 or (arm_lag_sec > 0.0 and eff_blend < 0.999)):
        arm_blend_t = max(0.0, min(1.0, max(0.0, eff_pose_elapsed - arm_lag_sec) / rec_tx_sec))
    else:
        arm_blend_t = max(0.0, min(1.0, eff_blend))
    eff_prev_inward_side = prev_inward_side if arm_blend_t < 0.999 else inward_side
    rig = render_finley_rig(
        eff_prev_pose or eff_pose, eff_pose, arm_blend_t, active_speaking, frame_idx,
        fps=visuals.get('fps', 60), pose_elapsed=eff_pose_elapsed, previous_pose_elapsed=previous_pose_elapsed,
        pointing_period=max(0.2, float(motion.get('pointing_period_sec', 2.4))),
        speech_energy=active_energy, tie_hex=visuals.get('accent_tie_hex', '#1D5CE6'),
        prop_color=prop_color,
        prop_progress=shot_time,
        inward_side=inward_side,
        prev_inward_side=eff_prev_inward_side,
        aim_rig_target=aim_rig_target,
        gaze_px=gaze_px,
        loop_settle_progress=settle_u,
        word_timings=sync_words,
        current_t=current_t,
        torso_lean_override_deg=glide_lean_deg,
        step_bounce_y=glide_bounce_y,
    )
    if telemetry_sink is not None:
        cap_cx = (w / 2.0) if (caption_text and max(0.0, min(1.0, float(caption_alpha))) > 0.01) else None
        cap_y = (boxes['caption'][1] + boxes['caption'][3]) / 2.0 if cap_cx is not None else None
        tele_text_boxes = [boxes['header']] if (badge_text and max(0.0, min(1.0, float(badge_alpha))) > 0.01) else None
        outro_arrived = shot_role == 'outro' and (abs(finley_x - center_x) <= 5.0 or prev_finley_placement is None)
        tele_framing_mode = (
            'center_stage' if (is_hook or outro_arrived)
            else ('transition_to_center' if shot_role == 'outro' else 'split_stage')
        )
        telemetry_sink.update(
            extract_frame_kinematics_telemetry(
                frame_idx=frame_idx,
                t=current_t,
                finley_cx=finley_x,
                finley_y=finley_y,
                size=size,
                pose_name=eff_pose,
                inward_side=inward_side,
                aim_rig_target=aim_rig_target,
                gaze_px=gaze_px,
                pose_elapsed=eff_pose_elapsed,
                has_chart=bool(chart and (shot_role in ('revelation', 'payoff'))),
                story_role=shot_role,
                card_side=(chart.get('side', 'right') if isinstance(chart, dict) else ''),
                prev_pose=eff_prev_pose or eff_pose,
                pose_blend=arm_blend_t,
                is_speaking=active_speaking,
                fps=visuals.get('fps', 60),
                speech_energy=active_energy,
                previous_pose_elapsed=previous_pose_elapsed,
                prev_inward_side=eff_prev_inward_side,
                loop_settle_progress=settle_u,
                word_timings=sync_words,
                torso_lean_override_deg=glide_lean_deg,
                step_bounce_y=glide_bounce_y,
                framing_mode=tele_framing_mode,
                text_boxes=tele_text_boxes,
                caption_cx=cap_cx,
                caption_y=cap_y,
            )
        )

    target_w = int(rig.width * size / rig.height)
    resized = rig.resize((target_w, size), Image.Resampling.LANCZOS)
    shadow = Image.new('RGBA', (round(size * 0.30), round(size * 0.045)))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.ellipse((0, 0, shadow.width - 1, shadow.height - 1), fill=GROUND_SHADOW_RGBA)
    canvas.alpha_composite(shadow, (finley_x - shadow.width // 2,
                                    finley_y + round(size * FEET_BOT_NORM) - shadow.height // 2))
    canvas.alpha_composite(resized, (finley_x - target_w // 2, finley_y))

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

    # Clean 0.20s outgoing card crossfade (alpha: 1.0 -> 0.0) without ghosting behind incoming card.
    out_alpha = max(0.0, min(1.0, float(outgoing_card_alpha)))
    out_role = outgoing_shot_role or shot_role
    if out_alpha > 0.01 and effective_chart_t < 0.20:
        out_slide_y = -round(14 * (1.0 - out_alpha))
        if outgoing_chart:
            out_box = stage_card_bounds(boxes['stage'], bounds, outgoing_chart, None, None, is_hook=False)
            if out_box:
                shifted_out = (out_box[0], out_box[1] + out_slide_y, out_box[2], out_box[3] + out_slide_y)
                out_layer = Image.new('RGBA', (w, h))
                _draw_comparison(
                    ImageDraw.Draw(out_layer), theme_cfg, outgoing_chart, shifted_out, outgoing_chart_elapsed,
                    visual_recipe=outgoing_visual_recipe, speech_word_timings=sync_words, current_t=current_t, shot_role=out_role,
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
        fade_in = 1.0 if is_hook else ease_out_cubic(min(1.0, effective_chart_t / 0.20))
        alpha = fade_in * card_opacity
        if alpha < 0.99:
            slide_dy = round(16 * (1.0 - alpha)) if fade_in < 0.99 else -round(14 * (1.0 - card_opacity))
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
            c_slide = round(16 * (1.0 - card_opacity))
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

    # Sequential header crossfade (old_alpha 1->0, then new_alpha 0->1) so two serif headlines never overlap.
    out_b_alpha = max(0.0, min(1.0, float(outgoing_badge_alpha)))
    in_b_alpha = max(0.0, min(1.0, float(badge_alpha)))
    if outgoing_badge_text and out_b_alpha > 0.01:
        if out_b_alpha > 0.5:
            seq_out_a = (out_b_alpha - 0.5) * 2.0
            ob_layer = Image.new('RGBA', (w, h))
            _draw_headline(ImageDraw.Draw(ob_layer), theme_cfg, outgoing_badge_text, boxes['header'], outgoing_is_hook, micro_tag=micro_tag, canvas_w=w)
            ob_layer.putalpha(ob_layer.getchannel('A').point(lambda v: round(v * seq_out_a)))
            frame.paste(ob_layer, (0, 0), ob_layer)
        elif badge_text:
            seq_in_a = (0.5 - out_b_alpha) * 2.0
            ib_layer = Image.new('RGBA', (w, h))
            _draw_headline(ImageDraw.Draw(ib_layer), theme_cfg, badge_text, boxes['header'], is_hook, micro_tag=micro_tag, canvas_w=w)
            ib_layer.putalpha(ib_layer.getchannel('A').point(lambda v: round(v * seq_in_a)))
            frame.paste(ib_layer, (0, 0), ib_layer)
    elif badge_text and in_b_alpha > 0.01:
        if in_b_alpha < 0.99:
            ib_layer = Image.new('RGBA', (w, h))
            _draw_headline(ImageDraw.Draw(ib_layer), theme_cfg, badge_text, boxes['header'], is_hook, micro_tag=micro_tag, canvas_w=w)
            ib_layer.putalpha(ib_layer.getchannel('A').point(lambda v: round(v * in_b_alpha)))
            frame.paste(ib_layer, (0, 0), ib_layer)
        else:
            _draw_headline(ImageDraw.Draw(frame), theme_cfg, badge_text, boxes['header'], is_hook, micro_tag=micro_tag, canvas_w=w)

    overlay = ImageDraw.Draw(frame)
    if timeline_progress is not None:
        tl_milestones = milestones or (chart.get('milestones') if isinstance(chart, dict) else None)
        _draw_editorial_timeline(overlay, theme_cfg, boxes['timeline'], timeline_progress, tl_milestones)

    cap_a = max(0.0, min(1.0, float(caption_alpha)))
    if caption_text and cap_a > 0.01:
        # Gentle 3-frame (0.09s) entrance soften on new caption chunks after a silent pause.
        chunk_start_t = word_timings[0]['start'] if (word_timings and isinstance(word_timings[0], dict) and 'start' in word_timings[0]) else None
        if chunk_start_t is not None and 0.0 <= current_t - chunk_start_t < 0.09:
            cap_a *= ease_out_cubic(max(0.20, (current_t - chunk_start_t) / 0.09))
        if cap_a < 0.99:
            cap_layer = Image.new('RGBA', (w, h))
            _draw_karaoke_caption(ImageDraw.Draw(cap_layer), theme_cfg, caption_text, word_timings, current_t, boxes['caption'], canvas_w=w)
            cap_layer.putalpha(cap_layer.getchannel('A').point(lambda v: round(v * cap_a)))
            frame.paste(cap_layer, (0, 0), cap_layer)
        else:
            _draw_karaoke_caption(overlay, theme_cfg, caption_text, word_timings, current_t, boxes['caption'], canvas_w=w)
    return frame


SCENE_CROSS_DISSOLVE_FRAMES = 8  # ~0.13s at 60fps


def build_libx264_encode_args(fps: int) -> list[str]:
    """Return libx264 FFmpeg encoding flags tuned for fast, crisp 2D chart/vector animation."""
    if int(fps) >= 48:
        return [
            '-r', str(fps), '-fps_mode', 'cfr',
            '-c:v', 'libx264', '-profile:v', 'high', '-level', '4.2', '-pix_fmt', 'yuv420p',
            '-g', '300', '-keyint_min', '150', '-sc_threshold', '0',
            '-preset', 'faster', '-crf', '20', '-tune', 'animation',
        ]
    return [
        '-r', str(fps), '-fps_mode', 'cfr',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
        '-preset', 'faster', '-crf', '20', '-tune', 'animation',
    ]


def compute_scene_cross_dissolve_alpha(
    frame_in_scene: int,
    cross_dissolve_frames: int = SCENE_CROSS_DISSOLVE_FRAMES,
) -> float:
    """Return 0..1 alpha across an 8-frame (~0.13s at 60fps) scene/chapter cross-dissolve."""
    if cross_dissolve_frames <= 1 or frame_in_scene >= cross_dissolve_frames:
        return 1.0
    if frame_in_scene <= 0:
        return 1.0 / cross_dissolve_frames
    return max(0.0, min(1.0, (frame_in_scene + 1) / cross_dissolve_frames))


def blend_cross_dissolve(prev_frame: Image.Image, cur_frame: Image.Image, alpha: float) -> Image.Image:
    """Alpha-blend two same-size RGB/RGBA frames for a smooth scene or chapter transition."""
    a = max(0.0, min(1.0, float(alpha)))
    if a >= 0.999:
        return cur_frame
    if a <= 0.001:
        return prev_frame
    return Image.blend(prev_frame, cur_frame, a)


class FrameByteCache:
    """Cache the last rendered raw RGB bytes buffer during static chart/frame holds."""

    def __init__(self) -> None:
        self._last_key: Any = None
        self._last_bytes: bytes | None = None
        self.hits: int = 0
        self.misses: int = 0

    def get_or_render(self, state_key: Any, render_fn: Callable[[], Image.Image]) -> bytes:
        if state_key is not None and self._last_bytes is not None and state_key == self._last_key:
            self.hits += 1
            return self._last_bytes
        frame = render_fn()
        raw = frame.tobytes()
        if state_key is not None:
            self._last_key = state_key
            self._last_bytes = raw
        else:
            self._last_key = None
            self._last_bytes = None
        self.misses += 1
        return raw


def log_render_progress(frame_idx: int, total_frames: int) -> None:
    """Print a live progress heartbeat every 900 frames (15s at 60fps)."""
    if frame_idx > 0 and frame_idx % 900 == 0:
        pct = (frame_idx / max(1, total_frames)) * 100.0
        print(f"[Render] Encoded {frame_idx}/{total_frames} frames ({pct:.0f}%)", flush=True)


def render_frame_bytes(
    *args,
    frame_cache: FrameByteCache | None = None,
    state_key: Any = None,
    frame_idx_progress: int | None = None,
    total_frames_progress: int | None = None,
    **kwargs,
) -> bytes:
    """Render a frame to raw RGB bytes, reusing the cached buffer when visual state is unchanged."""
    if frame_idx_progress is not None and total_frames_progress is not None:
        log_render_progress(frame_idx_progress, total_frames_progress)
    if frame_cache is None:
        return render_frame(*args, **kwargs).tobytes()
    return frame_cache.get_or_render(state_key, lambda: render_frame(*args, **kwargs))


def compile_keyframe_scene_clip(
    keyframe_paths: list[Path],
    duration_sec: float,
    out_mp4: Path,
    *,
    fps: int = 60,
    transition_sec: float = 0.35,
    subtle_motion: bool = True,
) -> Path:
    """Compile 1-3 1080p PNG keyframes into a smooth 60fps H.264 clip with cross-dissolve transitions."""
    del subtle_motion
    valid = [Path(p) for p in keyframe_paths if Path(p).exists()]
    if not valid:
        raise FileNotFoundError('No valid keyframe PNGs supplied for scene compilation.')

    eff_fps = max(1, int(fps))
    total_frames = max(2, round(max(0.05, float(duration_sec)) * eff_fps))
    exact_dur = total_frames / eff_fps
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg_bin()
    enc_args = build_libx264_encode_args(eff_fps)

    if len(valid) == 1 or exact_dur <= max(0.5, float(transition_sec) * 1.6):
        cmd = [
            ff, '-y', '-v', 'error',
            '-loop', '1', '-framerate', str(eff_fps), '-t', f'{exact_dur:.6f}',
            '-i', str(valid[0]),
            *enc_args,
            '-t', f'{exact_dur:.6f}',
            str(out_mp4),
        ]
        subprocess.run(cmd, check=True)
        return out_mp4

    # Chain xfade across all k keyframes with 15fps intermediate -> target 60fps CFR output.
    kfs = valid
    k = len(kfs)
    fade_d = min(float(transition_sec), exact_dur / (k + 0.5))
    seg = (exact_dur + (k - 1) * fade_d) / k
    xfade_fps = min(15, eff_fps)

    cmd = [ff, '-y', '-v', 'error']
    for kf in kfs:
        cmd.extend(['-loop', '1', '-framerate', str(xfade_fps), '-t', f'{seg + 0.15:.6f}', '-i', str(kf)])

    if k == 2:
        off1 = max(0.05, seg - fade_d)
        vf = (
            f'[0:v][1:v]xfade=transition=fade:duration={fade_d:.4f}:offset={off1:.4f},'
            f'fps={eff_fps},format=yuv420p[v]'
        )
    else:
        parts: list[str] = []
        prev_lbl = '[0:v]'
        for idx_k in range(1, k):
            off_k = max(0.05 * idx_k, idx_k * seg - idx_k * fade_d)
            out_lbl = f'[v{idx_k:02d}]' if idx_k < k - 1 else '[v]'
            tail_fps = f',fps={eff_fps},format=yuv420p' if idx_k == k - 1 else ''
            parts.append(
                f'{prev_lbl}[{idx_k}:v]xfade=transition=fade:duration={fade_d:.4f}:offset={off_k:.4f}{tail_fps}{out_lbl}'
            )
            prev_lbl = out_lbl
        vf = ';'.join(parts)

    cmd.extend([
        '-filter_complex', vf,
        '-map', '[v]',
        *enc_args,
        '-threads', '2',
        '-t', f'{exact_dur:.6f}',
        str(out_mp4),
    ])
    subprocess.run(cmd, check=True)
    return out_mp4


def concat_scene_clips_with_audio(
    clip_paths: list[Path],
    audio_path: Path,
    out_mp4: Path,
    *,
    work_dir: Path | None = None,
) -> Path:
    """Concatenate 60fps H.264 scene clips and mux with master audio so abs(video_dur - audio_dur) <= 0.08s."""
    clips = [Path(p) for p in clip_paths if Path(p).exists()]
    if not clips:
        raise FileNotFoundError('No compiled scene clips to concatenate.')
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    wdir = Path(work_dir) if work_dir is not None else out_mp4.parent
    wdir.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg_bin()

    concat_list = wdir / 'scene_clips_concat.txt'
    concat_list.write_text(
        '\n'.join(f"file '{p.resolve().as_posix()}'" for p in clips) + '\n',
        encoding='utf-8',
    )
    tmp_video = wdir / '_concat_video_only.mp4'
    subprocess.run(
        [ff, '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(concat_list), '-c:v', 'copy', str(tmp_video)],
        check=True,
    )

    mux_audio = Path(audio_path)
    try:
        v_dur = float(probe_media(tmp_video).get('format', {}).get('duration', 0.0))
        a_dur = float(probe_media(mux_audio).get('format', {}).get('duration', 0.0))
        if v_dur > 0.0 and a_dur > 0.0 and abs(v_dur - a_dur) > 0.05:
            aligned_audio = wdir / '_aligned_audio.m4a'
            subprocess.run(
                [
                    ff, '-y', '-v', 'error', '-i', str(mux_audio),
                    '-af', f'apad,atrim=end={v_dur:.6f}',
                    '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '192k',
                    str(aligned_audio),
                ],
                check=True,
            )
            mux_audio = aligned_audio
    except Exception:
        pass

    subprocess.run(
        [
            ff, '-y', '-v', 'error',
            '-i', str(tmp_video), '-i', str(mux_audio),
            '-c:v', 'copy', '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '192k',
            '-movflags', '+faststart', '-shortest',
            str(out_mp4),
        ],
        check=True,
    )
    for cleanup in (tmp_video, wdir / '_aligned_audio.m4a', concat_list):
        if cleanup.exists():
            try:
                cleanup.unlink()
            except OSError:
                pass
    return out_mp4
