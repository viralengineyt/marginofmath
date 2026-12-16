"""Signature 1280x720 long-form thumbnail generator with 4 deterministic archetypes and safe-zone enforcement."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
from typing import Any

from PIL import Image, ImageDraw, ImageStat

from engine.agents.script_packaging_rules import (
    has_banned_display_stamp,
    has_uk_only_currency,
    strip_banned_meta_labels,
)
from engine.agents.strategy_store import (
    THUMBNAIL_ARCHETYPES,
    get_active_outlier_packaging_lock,
    load_json_safe,
    normalize_thumbnail_archetype,
)
from engine.llm_client import GEMINI_MULTIMODAL_CHAIN, generate_json, generate_vision_json
from engine.renderer.design_tokens import (
    PALETTE,
    boxes_overlap,
    draw_editorial_plate,
    fit_font,
    get_palette,
    load_mono_font,
    load_sans_font,
    surface_tokens,
)
from engine.renderer.finley_rig import CENTER as RIG_CENTER, HEAD_TOP_NORM, HEIGHT as RIG_HEIGHT, render_finley_rig

THUMB_WIDTH = 1280
THUMB_HEIGHT = 720
THUMB_SAFE_MARGIN = 48
THUMB_SAFE_BOX = (THUMB_SAFE_MARGIN, 44, THUMB_WIDTH - THUMB_SAFE_MARGIN, THUMB_HEIGHT - 44)
DURATION_BADGE_SAFE_ZONE = (1060, 610, THUMB_WIDTH, THUMB_HEIGHT)

_FILLER_WORDS = frozenset({
    'the', 'a', 'an', 'to', 'of', 'for', 'and', 'or', 'in', 'on', 'at', 'with',
    'your', 'you', 'is', 'are', 'why', 'how', 'when', 'what', 'can', 'actually',
})
_TARGET_NUM_RE = re.compile(r'(?:\$\s*\d|\d+\s*%|\d+\s*x\b|\d)', re.IGNORECASE)


def _has_target_number(tokens: list[str]) -> bool:
    return any(bool(_TARGET_NUM_RE.search(t)) for t in tokens)


def _is_distinct_from_title(tokens: list[str], title_str: str) -> bool:
    joined = ' '.join(tokens).casefold()
    title_low = title_str.casefold()
    if not joined or joined == title_low or joined in title_low:
        return False
    title_words = {t.casefold() for t in _clean_tokens(title_str) if t.casefold() not in _FILLER_WORDS}
    thumb_words = {t.casefold() for t in tokens if t.casefold() not in _FILLER_WORDS}
    if title_words and thumb_words and thumb_words == title_words:
        return False
    return True


def _extract_numeric_anchor(episode: dict) -> str:
    pools = [
        str(sc.get('evidence') or '')
        for sc in (episode.get('scenes') or [])[:3]
        if isinstance(sc, dict)
    ] + [str(episode.get('title') or '')]
    for blob in pools:
        for tok in _clean_tokens(blob):
            if not has_uk_only_currency(tok) and _TARGET_NUM_RE.search(tok):
                return tok
    return ''


def _clean_tokens(text: str) -> list[str]:
    cleaned = strip_banned_meta_labels(text or '')
    cleaned = re.sub(r'(?<!\d)[.,]|[.,](?!\d)|[?!:;"\'()\[\]]', ' ', cleaned)
    return [tok for tok in cleaned.split() if tok]


def clamp_thumbnail_text(text: str, *, title: str = '', max_words: int = 3) -> str:
    """Deterministically clamp thumbnail copy to <= max_words punchy words, stripping trailing connectors."""
    cleaned = strip_banned_meta_labels(str(text or '').strip())
    tokens = [t for t in cleaned.split() if t]
    connectors = {'vs', 'vs.', 'versus', 'and', 'or', 'the', 'a', 'an', 'to', 'of', 'for', 'in', 'on', 'at', 'with'}
    tokens = tokens[:max(1, int(max_words))]
    while len(tokens) > 1 and tokens[-1].casefold() in connectors:
        tokens.pop()
    out = ' '.join(tokens).strip()
    if title and out.casefold() == str(title).strip().casefold():
        out = ' '.join(tokens[:-1]).strip() if len(tokens) > 1 else 'MONEY MATH'
    return out or 'MONEY MATH'


def extract_thumbnail_copy(episode: dict) -> dict[str, Any]:
    """Extract a punchy 2-4 word/number headline (never repeating the video title) with zero meta-stamps."""
    title_str = strip_banned_meta_labels(str(episode.get('title') or 'Money Math').strip())
    raw = strip_banned_meta_labels(str(episode.get('thumbnail_text') or '').strip())
    if not raw or raw.casefold() == title_str.casefold() or has_banned_display_stamp(raw) or has_uk_only_currency(raw):
        raw = ''
        for sc in (episode.get('scenes') or [])[:2]:
            if isinstance(sc, dict) and str(sc.get('evidence') or '').strip():
                cand = strip_banned_meta_labels(str(sc['evidence']).strip())
                if not has_uk_only_currency(cand):
                    raw = cand
                    break
        if not raw:
            raw = title_str

    vs_match = re.match(r'^(.+?)\s+(?:vs\.?|versus)\s+(.+)$', raw, re.IGNORECASE)
    if vs_match:
        left_raw = [t for t in _clean_tokens(vs_match.group(1)) if t.casefold() not in _FILLER_WORDS] or _clean_tokens(vs_match.group(1))
        right_raw = [t for t in _clean_tokens(vs_match.group(2)) if t.casefold() not in _FILLER_WORDS] or _clean_tokens(vs_match.group(2))
        left_toks = left_raw[:2]
        right_toks = right_raw[:2]
        while len(left_toks) + len(right_toks) > 3:
            if len(left_toks) >= len(right_toks) and len(left_toks) > 1:
                left_toks.pop()
            elif len(right_toks) > 1:
                right_toks.pop()
            else:
                break
        if not left_toks:
            left_toks = ['TRAP']
        if not right_toks:
            right_toks = ['CASH']
        tokens = left_toks + right_toks
        if not _has_target_number(tokens):
            anchor = _extract_numeric_anchor(episode)
            if anchor:
                left_toks = [anchor] + ([left_toks[0]] if len(left_toks) > 0 and left_toks[0] != anchor else [])
                left_toks = left_toks[:2]
                tokens = left_toks + right_toks
        return {
            'mode': 'vs',
            'left': ' '.join(left_toks).upper(),
            'right': ' '.join(right_toks).upper(),
            'line1': ' '.join(left_toks).upper(),
            'line2': ' '.join(right_toks).upper(),
            'tokens': tokens,
            'word_count': len(tokens),
            'has_target_number': _has_target_number(tokens),
            'distinct_from_title': _is_distinct_from_title(tokens, title_str),
            'repeats_title': ' '.join(tokens).casefold() == title_str.casefold(),
        }

    raw_tokens = _clean_tokens(raw)
    priority = [t for t in raw_tokens if any(c.isdigit() or c in '$£€%' for c in t) or t.casefold() not in _FILLER_WORDS]
    chosen = (priority or raw_tokens)[:3]
    if not _has_target_number(chosen):
        anchor = _extract_numeric_anchor(episode)
        if anchor and anchor not in chosen:
            chosen = ([anchor] + chosen)[:3]
    if len(chosen) < 2:
        ev_tokens = _clean_tokens(str((episode.get('scenes') or [{}])[0].get('evidence') or ''))
        for tok in ev_tokens:
            if tok not in chosen and not has_uk_only_currency(tok):
                chosen.append(tok)
            if len(chosen) >= 2:
                break
    if len(chosen) < 2:
        chosen = (chosen + ['MONEY', 'MATH'])[:2]
    chosen = chosen[:3]
    while len(chosen) > 1 and chosen[-1].casefold() in _FILLER_WORDS:
        chosen.pop()
    mid = 1
    line1 = ' '.join(chosen[:mid]).upper()
    line2 = ' '.join(chosen[mid:]).upper()
    return {
        'mode': 'stack',
        'left': line1,
        'right': line2,
        'line1': line1,
        'line2': line2,
        'tokens': chosen,
        'word_count': len(chosen),
        'has_target_number': _has_target_number(chosen),
        'distinct_from_title': _is_distinct_from_title(chosen, title_str),
        'repeats_title': ' '.join(chosen).casefold() == title_str.casefold(),
    }


def _draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: Any,
    fill: str,
    *,
    stroke_fill: str = '#11161C',
    stroke_width: int = 5,
    anchor: str = 'lm',
) -> tuple[int, int, int, int]:
    """Draw crisp bold thumbnail typography with subtle drop shadow and high-contrast outline."""
    x, y = xy
    draw.text((x + 3, y + 4), text, font=font, fill='#0A0E12', anchor=anchor)
    draw.text(
        (x, y),
        text,
        font=font,
        fill=fill,
        anchor=anchor,
        stroke_width=stroke_width,
        stroke_fill=stroke_fill,
    )
    bbox = draw.textbbox(
        (x, y),
        text,
        font=font,
        anchor=anchor,
        stroke_width=stroke_width,
    )
    return tuple(int(v) for v in bbox)


def _paste_finley_portrait(
    canvas: Image.Image,
    *,
    pose: str,
    center_x: int,
    top_y: int,
    target_height: int,
    tie_hex: str,
    gaze_target: tuple[float, float] | None = None,
    expression: str = '',
) -> tuple[int, int, int, int]:
    """Render chest-up Finley portrait with round glasses, expression, gaze, and finger aimed at hero number."""
    pose_map = {
        'shocked_math': 'stressed_pointing',
        'skeptical_pointing': 'pointing_a',
        'urgent_warning': 'pointing_b',
    }
    eff_pose = pose_map.get(expression, pose)
    gaze_px = 0.0
    inward_side = 0
    aim_rig = None
    if gaze_target is not None:
        tx, ty = float(gaze_target[0]), float(gaze_target[1])
        dx = tx - float(center_x)
        if abs(dx) > 40:
            inward_side = -1 if dx < 0 else 1
            gaze_px = 3.5 * inward_side
            est_scale = max(0.3, (target_height / 0.72) / RIG_HEIGHT)
            aim_rig = (
                RIG_CENTER + dx / est_scale,
                max(120.0, (ty - top_y) / est_scale),
            )
            if eff_pose in ('confident', 'thinking'):
                eff_pose = 'pointing_a' if inward_side < 0 else 'pointing_b'

    rig = render_finley_rig(
        eff_pose, eff_pose, 1.0, False, 0,
        fps=24, pose_elapsed=0.6, speech_energy=0.0, tie_hex=tie_hex,
        inward_side=inward_side,
        prev_inward_side=inward_side,
        aim_rig_target=aim_rig,
        gaze_px=gaze_px,
    )
    crop_h = round(rig.height * 0.72)
    portrait = rig.crop((0, 0, rig.width, crop_h))
    scale = target_height / max(1, portrait.height)
    new_w = max(1, round(portrait.width * scale))
    portrait = portrait.resize((new_w, target_height), Image.Resampling.LANCZOS)
    paste_x = round(center_x - new_w / 2)
    paste_y = round(top_y - round(rig.height * scale * HEAD_TOP_NORM * 0.75))
    canvas.paste(portrait, (paste_x, paste_y), portrait)
    tight = portrait.getbbox()
    if tight is not None:
        return (
            paste_x + tight[0],
            paste_y + tight[1],
            paste_x + tight[2],
            min(THUMB_HEIGHT, paste_y + tight[3]),
        )
    return (paste_x, paste_y, paste_x + new_w, min(THUMB_HEIGHT, paste_y + target_height))


def _draw_tangible_money_prop(draw: ImageDraw.ImageDraw, x: int, y: int, pal: dict) -> None:
    """Draw a tangible editorial receipt + stacked currency bills/coins prop without text clutter."""
    # Stacked banknotes / receipt slip
    draw.rounded_rectangle((x, y + 18, x + 230, y + 150), radius=16, fill='#24313E', outline=pal['teal'], width=3)
    draw.rounded_rectangle((x + 18, y, x + 248, y + 132), radius=16, fill='#FAF9F5', outline=pal['border'], width=2)
    draw.rounded_rectangle((x + 36, y + 20, x + 156, y + 34), radius=6, fill=pal['teal'])
    draw.rounded_rectangle((x + 36, y + 48, x + 196, y + 60), radius=5, fill=pal['terracotta'])
    draw.rounded_rectangle((x + 36, y + 74, x + 136, y + 86), radius=5, fill=pal['border'])
    # Gold coin stack beside the receipt prop
    for k in range(4):
        cy = y + 122 - k * 14
        draw.ellipse((x + 258, cy - 11, x + 318, cy + 11), fill=pal['gold'], outline='#16202A', width=3)


def _draw_margin_meter(draw: ImageDraw.ImageDraw, cx: int, cy: int, radius: int, pal: dict, *, good_side: bool = True) -> None:
    """Draw a clean editorial semicircular margin gauge + slider bar without clutter."""
    bbox = (cx - radius, cy - radius, cx + radius, cy + radius)
    draw.pieslice(bbox, 180, 240, fill=pal['terracotta'], outline='#16202A', width=4)
    draw.pieslice(bbox, 240, 300, fill=pal['gold'], outline='#16202A', width=4)
    draw.pieslice(bbox, 300, 360, fill=pal['teal'], outline='#16202A', width=4)
    inner_r = round(radius * 0.56)
    draw.pieslice((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), 180, 360, fill='#16202A')
    angle_deg = 332 if good_side else 208
    rad = math.radians(angle_deg)
    nx = cx + round(radius * 0.80 * math.cos(rad))
    ny = cy + round(radius * 0.80 * math.sin(rad))
    draw.line((cx, cy, nx, ny), fill='#FAF9F5', width=9)
    draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=pal['gold'], outline='#16202A', width=4)
    # Clean diegetic threshold slider track below the dial
    sy = cy + 28
    sx0, sx1 = cx - radius + 14, cx + radius - 14
    draw.rounded_rectangle((sx0, sy, sx1, sy + 14), radius=7, fill='#24313E', outline='#384A5C', width=2)
    fill_x = round(sx0 + (sx1 - sx0) * (0.76 if good_side else 0.28))
    draw.rounded_rectangle((sx0, sy, fill_x, sy + 14), radius=7, fill=pal['teal'] if good_side else pal['terracotta'])
    draw.ellipse((fill_x - 13, sy - 6, fill_x + 13, sy + 20), fill=pal['gold'], outline='#16202A', width=3)


def _render_split_contrast(
    canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str,
    *, art_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    theme = (art_plan or {}).get('accent_theme', 'ivory_terracotta')
    dark_side = '#16202A' if theme == 'deep_navy_gold' else '#241A19'
    left_bar = pal['gold'] if theme == 'deep_navy_gold' else pal['terracotta']
    draw.rectangle((0, 0, 640, THUMB_HEIGHT), fill=dark_side)
    draw.rectangle((640, 0, THUMB_WIDTH, THUMB_HEIGHT), fill=pal['bg'])
    draw.rectangle((0, 0, 640, 16), fill=left_bar)
    draw.rectangle((640, 0, THUMB_WIDTH, 16), fill=pal['teal'])
    draw.line((640, 0, 640, THUMB_HEIGHT), fill=pal['gold'], width=6)

    left_font = fit_font(draw, cfg, copy['left'], 84, 480, mono=False)
    right_font = fit_font(draw, cfg, copy['right'], 84, 480, mono=False)
    left_box = _draw_outlined_text(draw, (295, 118), copy['left'], left_font, '#FAF9F5', stroke_fill='#110C0B', stroke_width=6, anchor='mm')
    right_box = _draw_outlined_text(draw, (985, 118), copy['right'], right_font, pal['teal_on_light'], stroke_fill=pal['bg'], stroke_width=4, anchor='mm')

    # Crisp gold VS medallion bridging the split divider above Finley's head
    draw.ellipse((602, 80, 678, 156), fill='#16202A', outline=pal['gold'], width=4)
    draw.text((640, 118), 'VS', font=load_sans_font(cfg, 34), fill=pal['gold'], anchor='mm')

    # Clean visual comparison bars (clear of Finley & bottom-right duration badge)
    draw.rounded_rectangle((72, 245, 352, 305), radius=14, fill='#28323D' if theme == 'deep_navy_gold' else '#3B2724', outline=left_bar, width=2)
    draw.rounded_rectangle((86, 259, 324, 291), radius=10, fill=left_bar)
    draw.rounded_rectangle((928, 245, 1208, 305), radius=14, fill=pal['surface'], outline=pal['teal'], width=2)
    draw.rounded_rectangle((942, 259, 1085, 291), radius=10, fill=pal['teal'])

    gaze_tgt = _resolve_gaze_target(art_plan, (left_box[2] - 40, (left_box[1] + left_box[3]) // 2))
    finley_box = _paste_finley_portrait(
        canvas, pose='confident', center_x=640, top_y=252, target_height=540, tie_hex=tie_hex,
        gaze_target=gaze_tgt, expression=str((art_plan or {}).get('finley_expression') or ''),
    )
    return {'text_boxes': [left_box, right_box], 'finley_box': finley_box, 'focal_elements': 3}


def _render_bold_number_prop(
    canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str,
    *, art_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    theme = (art_plan or {}).get('accent_theme', 'deep_navy_gold')
    is_ivory = theme == 'ivory_terracotta'
    if is_ivory:
        draw.rectangle((0, 0, THUMB_WIDTH, THUMB_HEIGHT), fill=pal['bg'])
        draw.rectangle((0, 0, THUMB_WIDTH, 18), fill='#C84B31')
    else:
        for y in range(THUMB_HEIGHT):
            shade = round(20 + 14 * y / THUMB_HEIGHT)
            draw.line((0, y, THUMB_WIDTH, y), fill=(shade, shade + 10, shade + 20))

        glow = Image.new('RGBA', (THUMB_WIDTH, THUMB_HEIGHT))
        gd = ImageDraw.Draw(glow, 'RGBA')
        for step in range(6, 0, -1):
            frac = step / 6.0
            gd.ellipse(
                (920 - 340 * frac, 380 - 320 * frac, 920 + 340 * frac, 380 + 320 * frac),
                fill=(224, 169, 56, round(24 * (1.0 - frac * 0.65))),
            )
        canvas.paste(Image.alpha_composite(canvas.convert('RGBA'), glow).convert('RGB'))
        draw = ImageDraw.Draw(canvas)

    l1_font = fit_font(draw, cfg, copy['line1'], 136, 620, mono=False)
    l1_fill = '#C84B31' if is_ivory else '#FAF9F5'
    l1_stroke = pal['bg'] if is_ivory else '#0E141A'
    l1_box = _draw_outlined_text(draw, (64, 185), copy['line1'], l1_font, l1_fill, stroke_fill=l1_stroke, stroke_width=7, anchor='lm')
    text_boxes = [l1_box]
    if copy['line2']:
        line2_disp = f"VS {copy['line2']}" if (copy.get('mode') == 'vs' and not copy['line2'].lower().startswith('vs ')) else copy['line2']
        l2_font = fit_font(draw, cfg, line2_disp, 84, 620, mono=False)
        l2_fill = '#1F1E1D' if is_ivory else pal['gold']
        l2_box = _draw_outlined_text(draw, (68, 336), line2_disp, l2_font, l2_fill, stroke_fill=l1_stroke, stroke_width=6, anchor='lm')
        text_boxes.append(l2_box)

    _draw_tangible_money_prop(draw, 76, 468, pal)
    gaze_tgt = _resolve_gaze_target(art_plan, ((l1_box[0] + l1_box[2]) // 2, (l1_box[1] + l1_box[3]) // 2))
    finley_box = _paste_finley_portrait(
        canvas, pose='explaining', center_x=920, top_y=120, target_height=590, tie_hex=tie_hex,
        gaze_target=gaze_tgt, expression=str((art_plan or {}).get('finley_expression') or 'shocked_math'),
    )
    return {'text_boxes': text_boxes, 'finley_box': finley_box, 'focal_elements': 3}


def _render_triptych_arc(
    canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str,
    *, art_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    draw.rectangle((0, 0, THUMB_WIDTH, THUMB_HEIGHT), fill=pal['bg'])
    draw.rectangle((0, 560, THUMB_WIDTH, THUMB_HEIGHT), fill=pal['surface'])
    draw.line((0, 560, THUMB_WIDTH, 560), fill=pal['border'], width=2)

    panel_specs = [
        (56, 188, 312, 540, pal['terracotta'], [0.85, 0.72, 0.45]),
        (338, 188, 594, 540, pal['gold'], [0.55, 0.65, 0.42]),
        (620, 188, 876, 540, pal['teal'], [0.32, 0.58, 0.88]),
    ]
    for idx, (x0, y0, x1, y1, accent, heights) in enumerate(panel_specs):
        draw_editorial_plate(draw, (x0, y0, x1, y1), surface='light', radius=20, accent_bar=accent, theme_cfg=cfg)
        draw.ellipse((x0 + 22, y0 + 26, x0 + 64, y0 + 68), fill=accent)
        draw.text((x0 + 43, y0 + 47), str(idx + 1), font=load_mono_font(cfg, 24), fill='#FAF9F5', anchor='mm')
        if idx < 2:
            ax = x1 + 4
            ay = (y0 + y1) // 2
            draw.polygon([(ax, ay - 10), (ax + 16, ay), (ax, ay + 10)], fill=pal['ink'])
        chart_base_y = y1 - 44
        chart_top_y = y0 + 128
        col_w = 50
        gap = 18
        start_cx = x0 + 34
        for bi, frac in enumerate(heights):
            bx0 = start_cx + bi * (col_w + gap)
            bh = round((chart_base_y - chart_top_y) * frac)
            col_fill = accent if bi == len(heights) - 1 else pal['surface_alt']
            draw.rounded_rectangle((bx0, chart_base_y - bh, bx0 + col_w, chart_base_y), radius=10, fill=col_fill)
        draw.line((x0 + 26, chart_base_y, x1 - 26, chart_base_y), fill=pal['border'], width=2)

    headline = f"{copy['line1']} {copy['line2']}".strip()
    h_font = fit_font(draw, cfg, headline, 80, 760, mono=False)
    h_box = _draw_outlined_text(draw, (64, 110), headline, h_font, '#1F1E1D', stroke_fill=pal['bg'], stroke_width=4, anchor='lm')
    gaze_tgt = _resolve_gaze_target(art_plan, ((h_box[0] + h_box[2]) // 2, (h_box[1] + h_box[3]) // 2))
    finley_box = _paste_finley_portrait(
        canvas, pose='thinking', center_x=1045, top_y=120, target_height=560, tie_hex=tie_hex,
        gaze_target=gaze_tgt, expression=str((art_plan or {}).get('finley_expression') or 'skeptical_pointing'),
    )
    return {'text_boxes': [h_box], 'finley_box': finley_box, 'focal_elements': 3}


def _render_diegetic_meter(
    canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str,
    *, art_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    draw.rectangle((0, 0, THUMB_WIDTH, THUMB_HEIGHT), fill='#16202A')
    draw_editorial_plate(draw, (52, 52, 725, 668), surface='dark', radius=24, accent_bar=pal['teal'], theme_cfg=cfg)

    l1_font = fit_font(draw, cfg, copy['line1'], 92, 595, mono=False)
    l1_box = _draw_outlined_text(draw, (92, 138), copy['line1'], l1_font, '#FAF9F5', stroke_fill='#0E141A', stroke_width=5, anchor='lm')
    text_boxes = [l1_box]
    if copy['line2']:
        line2_disp = f"VS {copy['line2']}" if (copy.get('mode') == 'vs' and not copy['line2'].lower().startswith('vs ')) else copy['line2']
        l2_font = fit_font(draw, cfg, line2_disp, 74, 595, mono=False)
        l2_box = _draw_outlined_text(draw, (92, 232), line2_disp, l2_font, pal['gold'], stroke_fill='#0E141A', stroke_width=5, anchor='lm')
        text_boxes.append(l2_box)

    _draw_margin_meter(draw, 388, 566, 222, pal, good_side=True)
    gaze_tgt = _resolve_gaze_target(art_plan, ((l1_box[0] + l1_box[2]) // 2, (l1_box[1] + l1_box[3]) // 2))
    finley_box = _paste_finley_portrait(
        canvas, pose='confident', center_x=960, top_y=118, target_height=585, tie_hex=tie_hex,
        gaze_target=gaze_tgt, expression=str((art_plan or {}).get('finley_expression') or 'urgent_warning'),
    )
    return {'text_boxes': text_boxes, 'finley_box': finley_box, 'focal_elements': 3}


_ARCHETYPE_RENDERERS = {
    'split_contrast': _render_split_contrast,
    'bold_number_prop': _render_bold_number_prop,
    'triptych_arc': _render_triptych_arc,
    'diegetic_meter': _render_diegetic_meter,
}


def inspect_thumbnail_geometry(layout_meta: dict[str, Any]) -> list[str]:
    """Verify safe margins, zero duration-badge/Finley/text collisions, 1-3 focal elements, and 1-3 word bounds."""
    issues: list[str] = []
    wc = int(layout_meta.get('word_count', 0))
    if not 1 <= wc <= 3:
        issues.append(f'Thumbnail word_count={wc} outside strict 1-3 bold words/numbers limit.')
    if layout_meta.get('repeats_title') or layout_meta.get('distinct_from_title') is False:
        issues.append('Thumbnail copy must stay distinct from the video title for complementary CTR hooks.')
    if layout_meta.get('has_target_number') is False:
        issues.append('Thumbnail must pair clash typography with a high-contrast target number ($ / % / 2x).')
    tokens = layout_meta.get('headline_tokens') or []
    if tokens and has_uk_only_currency(' '.join(str(t) for t in tokens)):
        issues.append('Thumbnail uses UK-only "£" currency; use US "$" or currency-neutral target numbers.')
    focal = int(layout_meta.get('focal_elements', 3))
    if not 1 <= focal <= 3:
        issues.append(f'Thumbnail focal_elements={focal} outside 1-3 limit.')

    text_boxes = layout_meta.get('text_boxes') or []
    for idx, box in enumerate(text_boxes):
        x0, y0, x1, y1 = box
        if x0 < THUMB_SAFE_BOX[0] - 4 or y0 < THUMB_SAFE_BOX[1] - 4 or x1 > THUMB_SAFE_BOX[2] + 4 or y1 > THUMB_SAFE_BOX[3] + 4:
            issues.append(f'Text box {idx} {box} exceeds safe margins {THUMB_SAFE_BOX}.')
        if boxes_overlap(box, DURATION_BADGE_SAFE_ZONE, pad=8):
            issues.append(f'Text box {idx} {box} overlaps bottom-right duration badge zone {DURATION_BADGE_SAFE_ZONE}.')
        for j in range(idx + 1, len(text_boxes)):
            if boxes_overlap(box, text_boxes[j], pad=4):
                issues.append(f'Text boxes {idx} and {j} overlap ({box} vs {text_boxes[j]}).')

    finley_box = layout_meta.get('finley_box')
    if finley_box:
        fx0, fy0, fx1, fy1 = finley_box
        face_box = (fx0 + 24, fy0, fx1 - 24, fy0 + round((fy1 - fy0) * 0.56))
        for idx, box in enumerate(text_boxes):
            if boxes_overlap(box, face_box, pad=4):
                issues.append(f'Text box {idx} {box} overlaps Finley face/glasses zone {face_box}.')
    return issues


_DIRECTOR_ARCHETYPES = ('receipt_shock', 'split_paradox', 'diegetic_meter', 'cash_leak_ledger')
_CANONICAL_TO_DIRECTOR = {
    'bold_number_prop': 'receipt_shock',
    'split_contrast': 'split_paradox',
    'diegetic_meter': 'diegetic_meter',
    'triptych_arc': 'cash_leak_ledger',
}
_VALID_EXPRESSIONS = frozenset({'shocked_math', 'skeptical_pointing', 'urgent_warning'})
_VALID_ACCENT_THEMES = frozenset({'ivory_terracotta', 'deep_navy_gold'})


def _load_recent_thumbnail_archetypes(history_path: Path = Path('memory/longform.json')) -> list[str]:
    entries = load_json_safe(history_path, []) or []
    recent = [
        str(r.get('thumbnail_archetype') or '').strip()
        for r in entries[-6:]
        if isinstance(r, dict) and r.get('thumbnail_archetype')
    ]
    return recent


def _resolve_gaze_target(art_plan: dict[str, Any] | None, fallback_xy: tuple[float, float]) -> tuple[float, float]:
    tgt = (art_plan or {}).get('gaze_and_point_target')
    if isinstance(tgt, dict) and 'x' in tgt and 'y' in tgt:
        try:
            return float(tgt['x']), float(tgt['y'])
        except (TypeError, ValueError):
            pass
    elif isinstance(tgt, (list, tuple)) and len(tgt) >= 2:
        try:
            return float(tgt[0]), float(tgt[1])
        except (TypeError, ValueError):
            pass
    return fallback_xy


def art_direct_thumbnail(
    episode: dict,
    *,
    recent_archetypes: list[str] | None = None,
    sample: bool = False,
    target_audience: str = 'US and UK adults',
    model: str = GEMINI_MULTIMODAL_CHAIN[0],
    history_path: Path = Path('memory/longform.json'),
) -> dict[str, Any]:
    """Call Gemini Packaging Art Director (>6% CTR) with offline deterministic fallback when sample/no key."""
    recent = list(recent_archetypes) if recent_archetypes is not None else _load_recent_thumbnail_archetypes(history_path)
    last_norm = normalize_thumbnail_archetype(recent[-1]) if recent else ''
    fallback_arch = next(
        (d for d in _DIRECTOR_ARCHETYPES if normalize_thumbnail_archetype(d) != last_norm),
        'receipt_shock',
    )
    copy_info = extract_thumbnail_copy(episode)
    default_badge = f"{copy_info['line1']} {copy_info['line2']}".strip()
    default_theme = 'ivory_terracotta' if normalize_thumbnail_archetype(fallback_arch) in ('split_contrast', 'triptych_arc') else 'deep_navy_gold'
    fallback_plan = {
        'archetype': fallback_arch,
        'canonical_archetype': normalize_thumbnail_archetype(fallback_arch) or 'bold_number_prop',
        'clash_badge': default_badge,
        'finley_expression': 'shocked_math' if fallback_arch == 'receipt_shock' else 'skeptical_pointing',
        'gaze_and_point_target': {'x': 300, 'y': 190},
        'accent_theme': default_theme,
        'source': 'deterministic_fallback',
    }
    if sample or not os.environ.get('GEMINI_API_KEY'):
        return fallback_plan

    title = str(episode.get('title') or '').strip()
    math_cue = ' | '.join(
        str(sc.get('evidence') or '')
        for sc in (episode.get('scenes') or [])[:3]
        if isinstance(sc, dict) and sc.get('evidence')
    )
    prompt = (
        'Act as an elite YouTube Packaging Art Director optimizing @marginofmath thumbnails for >6% browse CTR.\n'
        f'Episode title: {title!r}\n'
        f'Core math contradiction: {math_cue!r}\n'
        f'Target audience: {target_audience}\n'
        f'Recently used archetypes (MUST rotate away from most recent): {json.dumps(recent)}\n\n'
        'Return strict JSON with keys:\n'
        '- "archetype": one of ["receipt_shock", "split_paradox", "diegetic_meter", "cash_leak_ledger"] (avoid last used)\n'
        '- "clash_badge": 2 to 3 bold words/numbers contrasting the financial stake (e.g. "-$18,400 LOST", "$44 vs $6", "3% TRAP"); MUST stay strictly different from the video title and use "$" or "%" (never "£")\n'
        '- "finley_expression": one of ["shocked_math", "skeptical_pointing", "urgent_warning"]\n'
        '- "gaze_and_point_target": {"x": 280, "y": 185} pointing directly at the hero number on 1280x720\n'
        '- "accent_theme": one of ["ivory_terracotta", "deep_navy_gold"]'
    )
    try:
        raw = generate_json(
            prompt=prompt,
            model=model,
            thinking_level='low',
            timeout_sec=45,
            fallback_model=GEMINI_MULTIMODAL_CHAIN[1:],
        )
    except Exception:
        return fallback_plan

    raw_arch = str(raw.get('archetype') or '').strip()
    canon = normalize_thumbnail_archetype(raw_arch)
    if not canon or (last_norm and canon == last_norm):
        canon = fallback_plan['canonical_archetype']
        raw_arch = fallback_arch
    badge = strip_banned_meta_labels(str(raw.get('clash_badge') or '').strip())
    test_copy = extract_thumbnail_copy({**episode, 'thumbnail_text': badge})
    if not (2 <= test_copy['word_count'] <= 3 and test_copy.get('has_target_number') and not test_copy.get('repeats_title')):
        badge = default_badge
    expr = str(raw.get('finley_expression') or '').strip()
    if expr not in _VALID_EXPRESSIONS:
        expr = fallback_plan['finley_expression']
    accent = str(raw.get('accent_theme') or '').strip()
    if accent not in _VALID_ACCENT_THEMES:
        accent = default_theme
    tgt_raw = raw.get('gaze_and_point_target')
    tgt = _resolve_gaze_target({'gaze_and_point_target': tgt_raw}, (300, 190))
    return {
        'archetype': raw_arch if raw_arch in _DIRECTOR_ARCHETYPES else _CANONICAL_TO_DIRECTOR.get(canon, 'receipt_shock'),
        'canonical_archetype': canon,
        'clash_badge': badge,
        'finley_expression': expr,
        'gaze_and_point_target': {'x': round(tgt[0]), 'y': round(tgt[1])},
        'accent_theme': accent,
        'source': 'gemini_art_director',
    }


def audit_mobile_thumbnail_contrast(thumb_img: Image.Image, *, min_mobile_std: float = 32.0) -> dict[str, Any]:
    """Downscale thumbnail to 168x94 mobile feed size and verify high visual contrast."""
    mobile = thumb_img.convert('RGB').resize((168, 94), Image.Resampling.LANCZOS)
    std_l = float(ImageStat.Stat(mobile.convert('L')).stddev[0])
    return {
        'mobile_size': [168, 94],
        'mobile_contrast_std': round(std_l, 2),
        'passed': std_l >= float(min_mobile_std),
    }


def render_thumbnail_archetype(
    episode: dict,
    cfg: dict,
    out_path: Path,
    *,
    archetype: str | None = None,
    sample: bool = False,
    recent_archetypes: list[str] | None = None,
    use_art_director: bool = True,
) -> dict[str, Any]:
    """Render a 1280x720 Art-Directed thumbnail, audit 168x94 mobile contrast & safe zones, and return metadata."""
    art_plan = (
        art_direct_thumbnail(episode, recent_archetypes=recent_archetypes, sample=sample)
        if use_art_director
        else None
    )
    active_lock = get_active_outlier_packaging_lock() if archetype is None else None
    locked_arch = normalize_thumbnail_archetype(str((active_lock or {}).get('thumbnail_archetype') or ''))
    raw_arch = archetype or locked_arch or (art_plan or {}).get('canonical_archetype') or str(episode.get('thumbnail_archetype') or 'split_contrast')
    chosen = normalize_thumbnail_archetype(raw_arch) or 'split_contrast'
    pal = get_palette(cfg)
    tie_hex = (cfg.get('visuals') or {}).get('accent_tie_hex', PALETTE['cobalt'])

    # Honor explicit valid clash badge from Art Director when live or when episode lacks a curated thumbnail_text.
    effective_ep = dict(episode)
    if art_plan and art_plan.get('clash_badge'):
        if art_plan.get('source') == 'gemini_art_director' or not str(episode.get('thumbnail_text') or '').strip():
            effective_ep['thumbnail_text'] = art_plan['clash_badge']
    copy = extract_thumbnail_copy(effective_ep)

    canvas = Image.new('RGB', (THUMB_WIDTH, THUMB_HEIGHT), pal['bg'])
    draw = ImageDraw.Draw(canvas)
    layout = _ARCHETYPE_RENDERERS[chosen](canvas, draw, copy, cfg, pal, tie_hex, art_plan=art_plan)
    # Subtle 2px perimeter frame ensures crisp separation against both light and dark YouTube feeds.
    draw.rectangle((0, 0, THUMB_WIDTH - 1, THUMB_HEIGHT - 1), outline='#16202A', width=2)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format='PNG')

    mobile_audit = audit_mobile_thumbnail_contrast(canvas, min_mobile_std=32.0)
    vision_ctr_check: dict[str, Any] = {'skipped': True}
    if not sample and os.environ.get('GEMINI_API_KEY'):
        try:
            vision_ctr_check = generate_vision_json(
                f"Evaluate this YouTube thumbnail at mobile scale for CTR legibility on title {episode.get('title', '')!r}. "
                'Return JSON {"ctr_score_1_to_10": number, "mobile_legible": boolean, "note": string}.',
                out_path,
                model=GEMINI_MULTIMODAL_CHAIN[0],
                thinking_level='low',
                timeout_sec=35,
            )
        except Exception as exc:
            vision_ctr_check = {'skipped': False, 'error': str(exc)}

    meta = {
        'thumbnail_path': str(out_path),
        'archetype': chosen,
        'director_archetype': (art_plan or {}).get('archetype', _CANONICAL_TO_DIRECTOR.get(chosen, chosen)),
        'variant_id': f'{chosen}_v1',
        'headline_tokens': copy['tokens'],
        'word_count': copy['word_count'],
        'has_target_number': bool(copy.get('has_target_number')),
        'distinct_from_title': bool(copy.get('distinct_from_title', True)),
        'repeats_title': bool(copy.get('repeats_title')),
        'focal_elements': layout.get('focal_elements', 3),
        'text_boxes': layout['text_boxes'],
        'finley_box': layout['finley_box'],
        'art_director_plan': art_plan,
        'mobile_contrast_std': mobile_audit['mobile_contrast_std'],
        'mobile_audit_passed': mobile_audit['passed'],
        'vision_ctr_check': vision_ctr_check,
    }
    meta['geometry_issues'] = inspect_thumbnail_geometry(meta)
    if not mobile_audit['passed']:
        meta['geometry_issues'].append(
            f"Mobile 168x94 contrast std {mobile_audit['mobile_contrast_std']:.1f} < 32.0."
        )
    return meta


def render_thumbnail_variant_kit(
    episode: dict,
    cfg: dict,
    out_dir: Path,
    *,
    sample: bool = False,
    recent_archetypes: list[str] | None = None,
) -> dict[str, Any]:
    """Generate 3 distinct thumbnail variants (versus, autopsy, curve) and set variant_a as primary."""
    from concurrent.futures import ThreadPoolExecutor
    from shutil import copyfile

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    specs = (
        ('variant_a', 'thumb_variant_a_versus.png', 'split_contrast'),
        ('variant_b', 'thumb_variant_b_autopsy.png', 'bold_number_prop'),
        ('variant_c', 'thumb_variant_c_curve.png', 'triptych_arc'),
    )

    def _build_variant(item: tuple[str, str, str]) -> tuple[str, dict[str, Any]]:
        key, fname, arch = item
        v_path = out_dir / fname
        meta = render_thumbnail_archetype(
            episode,
            cfg,
            v_path,
            archetype=arch,
            sample=sample,
            recent_archetypes=recent_archetypes,
            use_art_director=(not sample),
        )
        meta['variant_key'] = key
        return key, meta

    variants: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for key, meta in pool.map(_build_variant, specs):
            variants[key] = meta

    primary_path = out_dir / 'thumbnail.png'
    copyfile(out_dir / 'thumb_variant_a_versus.png', primary_path)
    return {
        'primary_path': str(primary_path),
        'primary_variant': 'variant_a',
        'primary_archetype': 'split_contrast',
        'variants': variants,
    }


def ensure_thumbnail_under_limit(thumbnail_path: Path, max_bytes: int = 1_900_000) -> Path:
    """Compress thumbnail to JPEG if it exceeds max_bytes (1.9 MB) so YouTube never rejects >2MB."""
    if not thumbnail_path.exists() or thumbnail_path.stat().st_size <= max_bytes:
        return thumbnail_path
    from PIL import Image
    img = Image.open(thumbnail_path).convert('RGB')
    jpg_path = thumbnail_path.with_suffix('.jpg')
    for quality in (92, 85, 78, 70, 60):
        img.save(jpg_path, format='JPEG', quality=quality, optimize=True)
        if jpg_path.stat().st_size <= max_bytes:
            return jpg_path
    return jpg_path
