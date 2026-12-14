"""Signature 1280x720 long-form thumbnail generator with 4 deterministic archetypes and safe-zone enforcement."""
from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

from PIL import Image, ImageDraw

from engine.agents.script_packaging_rules import (
    has_banned_display_stamp,
    has_uk_only_currency,
    strip_banned_meta_labels,
)
from engine.agents.strategy_store import THUMBNAIL_ARCHETYPES, normalize_thumbnail_archetype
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
from engine.renderer.finley_rig import HEAD_TOP_NORM, render_finley_rig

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
    if not joined or joined == title_low:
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
    cleaned = re.sub(r'[?!.,:;"\'()\[\]]', ' ', cleaned)
    return [tok for tok in cleaned.split() if tok]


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
        while len(left_toks) + len(right_toks) > 4:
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
    chosen = chosen[:4]
    mid = 1 if len(chosen) <= 2 else (2 if len(chosen) == 4 else 1)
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
) -> tuple[int, int, int, int]:
    """Render chest-up Finley portrait with round glasses clearly visible and return face/body bounds."""
    rig = render_finley_rig(
        pose, pose, 1.0, False, 0,
        fps=24, pose_elapsed=0.6, speech_energy=0.0, tie_hex=tie_hex,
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


def _render_split_contrast(canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str) -> dict[str, Any]:
    # Left: Terracotta/Dark trap side; Right: Warm Ivory/Teal clarity side.
    draw.rectangle((0, 0, 640, THUMB_HEIGHT), fill='#241A19')
    draw.rectangle((640, 0, THUMB_WIDTH, THUMB_HEIGHT), fill=pal['bg'])
    draw.rectangle((0, 0, 640, 16), fill=pal['terracotta'])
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
    draw.rounded_rectangle((72, 245, 352, 305), radius=14, fill='#3B2724', outline=pal['terracotta'], width=2)
    draw.rounded_rectangle((86, 259, 324, 291), radius=10, fill=pal['terracotta'])
    draw.rounded_rectangle((928, 245, 1208, 305), radius=14, fill=pal['surface'], outline=pal['teal'], width=2)
    draw.rounded_rectangle((942, 259, 1085, 291), radius=10, fill=pal['teal'])

    finley_box = _paste_finley_portrait(canvas, pose='confident', center_x=640, top_y=252, target_height=540, tie_hex=tie_hex)
    return {'text_boxes': [left_box, right_box], 'finley_box': finley_box, 'focal_elements': 3}


def _render_bold_number_prop(canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str) -> dict[str, Any]:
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
    l1_box = _draw_outlined_text(draw, (64, 185), copy['line1'], l1_font, '#FAF9F5', stroke_fill='#0E141A', stroke_width=7, anchor='lm')
    text_boxes = [l1_box]
    if copy['line2']:
        l2_font = fit_font(draw, cfg, copy['line2'], 84, 620, mono=False)
        l2_box = _draw_outlined_text(draw, (68, 336), copy['line2'], l2_font, pal['gold'], stroke_fill='#0E141A', stroke_width=6, anchor='lm')
        text_boxes.append(l2_box)

    _draw_tangible_money_prop(draw, 76, 468, pal)
    finley_box = _paste_finley_portrait(canvas, pose='explaining', center_x=920, top_y=120, target_height=590, tie_hex=tie_hex)
    return {'text_boxes': text_boxes, 'finley_box': finley_box, 'focal_elements': 3}


def _render_triptych_arc(canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str) -> dict[str, Any]:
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
    finley_box = _paste_finley_portrait(canvas, pose='thinking', center_x=1045, top_y=120, target_height=560, tie_hex=tie_hex)
    return {'text_boxes': [h_box], 'finley_box': finley_box, 'focal_elements': 3}


def _render_diegetic_meter(canvas: Image.Image, draw: ImageDraw.ImageDraw, copy: dict, cfg: dict, pal: dict, tie_hex: str) -> dict[str, Any]:
    draw.rectangle((0, 0, THUMB_WIDTH, THUMB_HEIGHT), fill='#16202A')
    draw_editorial_plate(draw, (52, 52, 725, 668), surface='dark', radius=24, accent_bar=pal['teal'], theme_cfg=cfg)

    l1_font = fit_font(draw, cfg, copy['line1'], 92, 595, mono=False)
    l1_box = _draw_outlined_text(draw, (92, 138), copy['line1'], l1_font, '#FAF9F5', stroke_fill='#0E141A', stroke_width=5, anchor='lm')
    text_boxes = [l1_box]
    if copy['line2']:
        l2_font = fit_font(draw, cfg, copy['line2'], 74, 595, mono=False)
        l2_box = _draw_outlined_text(draw, (92, 232), copy['line2'], l2_font, pal['gold'], stroke_fill='#0E141A', stroke_width=5, anchor='lm')
        text_boxes.append(l2_box)

    _draw_margin_meter(draw, 388, 566, 222, pal, good_side=True)
    finley_box = _paste_finley_portrait(canvas, pose='confident', center_x=960, top_y=118, target_height=585, tie_hex=tie_hex)
    return {'text_boxes': text_boxes, 'finley_box': finley_box, 'focal_elements': 3}


_ARCHETYPE_RENDERERS = {
    'split_contrast': _render_split_contrast,
    'bold_number_prop': _render_bold_number_prop,
    'triptych_arc': _render_triptych_arc,
    'diegetic_meter': _render_diegetic_meter,
}


def inspect_thumbnail_geometry(layout_meta: dict[str, Any]) -> list[str]:
    """Verify safe margins, zero duration-badge/Finley/text collisions, 1-3 focal elements, and 2-4 word bounds."""
    issues: list[str] = []
    wc = int(layout_meta.get('word_count', 0))
    if not 2 <= wc <= 4:
        issues.append(f'Thumbnail word_count={wc} outside strict 2-4 bold words/numbers limit.')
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


def render_thumbnail_archetype(
    episode: dict,
    cfg: dict,
    out_path: Path,
    *,
    archetype: str | None = None,
) -> dict[str, Any]:
    """Render a 1280x720 signature thumbnail for the requested archetype and return metadata + layout checks."""
    raw_arch = archetype or str(episode.get('thumbnail_archetype') or 'split_contrast')
    chosen = normalize_thumbnail_archetype(raw_arch) or 'split_contrast'
    pal = get_palette(cfg)
    tie_hex = (cfg.get('visuals') or {}).get('accent_tie_hex', PALETTE['cobalt'])
    copy = extract_thumbnail_copy(episode)

    canvas = Image.new('RGB', (THUMB_WIDTH, THUMB_HEIGHT), pal['bg'])
    draw = ImageDraw.Draw(canvas)
    layout = _ARCHETYPE_RENDERERS[chosen](canvas, draw, copy, cfg, pal, tie_hex)
    # Subtle 2px perimeter frame ensures crisp separation against both light and dark YouTube feeds.
    draw.rectangle((0, 0, THUMB_WIDTH - 1, THUMB_HEIGHT - 1), outline='#16202A', width=2)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format='PNG')

    meta = {
        'thumbnail_path': str(out_path),
        'archetype': chosen,
        'variant_id': f'{chosen}_v1',
        'headline_tokens': copy['tokens'],
        'word_count': copy['word_count'],
        'has_target_number': bool(copy.get('has_target_number')),
        'distinct_from_title': bool(copy.get('distinct_from_title', True)),
        'repeats_title': bool(copy.get('repeats_title')),
        'focal_elements': layout.get('focal_elements', 3),
        'text_boxes': layout['text_boxes'],
        'finley_box': layout['finley_box'],
    }
    meta['geometry_issues'] = inspect_thumbnail_geometry(meta)
    return meta
