"""Anti-aliased 2x-supersampled financial data visualization library for @marginofmath."""
from __future__ import annotations

import math
import re
from typing import Any, Callable

from PIL import Image, ImageDraw

from engine.agents.script_packaging_rules import strip_banned_meta_labels
from engine.renderer.design_tokens import (
    cubic_bezier_ease,
    draw_tabular_text,
    draw_tracked_text,
    fit_font,
    get_palette,
    load_mono_font,
    load_sans_font,
    surface_tokens,
)

CHART_TYPES = (
    'compound_area_curve',
    'fee_waterfall_chart',
    'donut_ring_breakdown',
    'unit_cost_scatter_plot',
    'receipt_autopsy',
    'versus_dossier',
)

TEAL_HEX = '#1B6B63'
TERRA_HEX = '#C84B31'
GOLD_HEX = '#E0A938'
GOLD_DARK_HEX = '#9E680C'
BORDER_HEX = '#D8D3C8'
IVORY_HEX = '#FAF9F5'
SURFACE_HEX = '#F0EEE6'
INK_HEX = '#1F1E1D'
MUTED_HEX = '#6A655E'


def _hex_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = str(hex_color or '#1F1E1D').lstrip('#')
    if len(h) == 3:
        h = ''.join(ch * 2 for ch in h)
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return (r, g, b, max(0, min(255, int(alpha))))


def _num(val: Any) -> float | None:
    cleaned = re.sub(r'[^0-9.\-]', '', str(val or ''))
    if not cleaned or cleaned in ('-', '.'):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _fmt_money(val: float, prefix: str = '$') -> str:
    sign = '-' if val < 0 else ''
    av = abs(val)
    if av >= 1000:
        return f'{sign}{prefix}{round(av):,}'
    if abs(av - round(av)) < 0.05:
        return f'{sign}{prefix}{round(av)}'
    return f'{sign}{prefix}{av:,.2f}'


def render_supersampled_chart(
    width: int,
    height: int,
    draw_fn: Callable[[ImageDraw.ImageDraw, int, int, int], None],
    *,
    scale: int = 2,
) -> Image.Image:
    """Render a chart layer at 2x resolution and downsample with LANCZOS for razor-sharp curves and arcs."""
    w = max(64, int(width))
    h = max(64, int(height))
    s = max(1, int(scale))
    hi = Image.new('RGBA', (w * s, h * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(hi, 'RGBA')
    draw_fn(draw, w * s, h * s, s)
    if s == 1:
        return hi
    return hi.resize((w, h), Image.Resampling.LANCZOS)


def _draw_card_frame(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    s: int,
    theme_cfg: dict,
    title: str,
    subtitle: str = '',
    accent_hex: str = TEAL_HEX,
) -> tuple[int, int, int, int]:
    """Draw clean Warm Editorial Ivory card shell at supersampled scale and return inner content box."""
    pad = 24 * s
    radius = 22 * s
    # Soft ambient shadow
    draw.rounded_rectangle(
        (8 * s, 10 * s, w - 4 * s, h - 2 * s),
        radius=radius,
        fill=(26, 26, 26, 18),
    )
    draw.rounded_rectangle(
        (4 * s, 4 * s, w - 8 * s, h - 8 * s),
        radius=radius,
        fill=_hex_rgba(IVORY_HEX, 252),
        outline=_hex_rgba(BORDER_HEX, 255),
        width=max(2, 2 * s),
    )
    draw.rounded_rectangle(
        (6 * s, 22 * s, 12 * s, h - 24 * s),
        radius=3 * s,
        fill=_hex_rgba(accent_hex, 255),
    )
    clean_title = strip_banned_meta_labels(title or 'DATA BREAKDOWN').upper()
    title_sz = max(16 * s, min(26 * s, int(w * 0.024)))
    title_font = fit_font(draw, theme_cfg, clean_title, title_sz, w - pad * 3)
    draw_tracked_text(
        draw,
        (pad + 6 * s, pad + 14 * s),
        clean_title,
        title_font,
        INK_HEX,
        tracking=0.05,
        anchor='lm',
        uppercase=True,
    )
    if subtitle:
        sub_sz = max(13 * s, int(title_sz * 0.72))
        sub_font = fit_font(draw, theme_cfg, subtitle, sub_sz, int(w * 0.40))
        draw.text((w - pad - 4 * s, pad + 14 * s), subtitle, font=sub_font, fill=MUTED_HEX, anchor='rm')
    rule_y = pad + 40 * s
    draw.line((pad + 6 * s, rule_y, w - pad - 4 * s, rule_y), fill=_hex_rgba(BORDER_HEX, 255), width=max(1, s))
    return (pad + 6 * s, rule_y + 18 * s, w - pad - 6 * s, h - pad - 8 * s)


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    p0: tuple[float, float],
    p1: tuple[float, float],
    fill: Any,
    width: int,
    dash_len: float,
    gap_len: float,
) -> None:
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    step = dash_len + gap_len
    while pos < dist:
        seg_end = min(dist, pos + dash_len)
        draw.line(
            [(x0 + ux * pos, y0 + uy * pos), (x0 + ux * seg_end, y0 + uy * seg_end)],
            fill=fill,
            width=width,
        )
        pos += step


def _catmull_rom_points(pts: list[tuple[float, float]], subdivisions: int = 10) -> list[tuple[float, float]]:
    if len(pts) < 2:
        return list(pts)
    ext = [pts[0]] + list(pts) + [pts[-1]]
    out: list[tuple[float, float]] = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for k in range(subdivisions):
            t = k / subdivisions
            t2, t3 = t * t, t * t * t
            x = 0.5 * (
                (2 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
            )
            out.append((x, y))
    out.append(pts[-1])
    return out


# ---------------------------------------------------------------------------
# 1. compound_area_curve (Time-Series & Compounding)
# ---------------------------------------------------------------------------
def _render_compound_area_curve(
    theme_cfg: dict,
    chart: dict,
    w: int,
    h: int,
    progress: float,
) -> Image.Image:
    p = max(0.08, min(1.0, cubic_bezier_ease(progress)))

    def _draw(draw: ImageDraw.ImageDraw, sw: int, sh: int, s: int) -> None:
        ix0, iy0, ix1, iy1 = _draw_card_frame(
            draw, sw, sh, s, theme_cfg,
            chart.get('title', 'COMPOUND TRAJECTORY'),
            subtitle=str(chart.get('subtitle', '')),
            accent_hex=TEAL_HEX,
        )
        series_a = [float(v) for v in (chart.get('series_a') or chart.get('curve_a') or [4000, 5600, 8200, 12400, 18900, 28400])]
        series_b = [float(v) for v in (chart.get('series_b') or chart.get('curve_b') or [4000, 4600, 5400, 6500, 7900, 9600])]
        n = max(len(series_a), len(series_b), 2)
        while len(series_a) < n:
            series_a.append(series_a[-1])
        while len(series_b) < n:
            series_b.append(series_b[-1])

        x_labels = list(chart.get('x_labels') or [f'Yr {k + 1}' for k in range(n)])
        label_a = str(chart.get('label_a') or 'Scenario A')
        label_b = str(chart.get('label_b') or 'Scenario B')

        pad_l = 78 * s
        pad_r = 36 * s
        pad_t = 34 * s
        pad_b = 46 * s
        px0, py0 = ix0 + pad_l, iy0 + pad_t
        px1, py1 = ix1 - pad_r, iy1 - pad_b
        pw = max(40, px1 - px0)
        ph = max(40, py1 - py0)

        max_v = max(max(series_a), max(series_b), 1.0) * 1.12
        min_v = min(0.0, min(series_a), min(series_b))
        span_v = max(1e-3, max_v - min_v)

        axis_font = load_mono_font(theme_cfg, max(11 * s, int(14 * s)))
        # Horizontal dashed gridlines
        for g_idx in range(5):
            frac = g_idx / 4.0
            gy = py1 - frac * ph
            _draw_dashed_line(draw, (px0, gy), (px1, gy), _hex_rgba(BORDER_HEX, 220), max(1, s), 8 * s, 6 * s)
            g_val = min_v + frac * span_v
            lbl = _fmt_money(g_val) if abs(g_val) < 10000 else f'${round(g_val / 1000):,}K'
            draw_tabular_text(draw, (px0 - 10 * s, gy), lbl, axis_font, MUTED_HEX, anchor='rm')

        # X-axis labels
        for idx in range(n):
            tx = px0 + (idx / max(1, n - 1)) * pw
            xl = str(x_labels[idx] if idx < len(x_labels) else f'Yr {idx + 1}')
            draw.text((tx, py1 + 18 * s), xl, font=axis_font, fill=MUTED_HEX, anchor='mm')

        def _to_xy(vals: list[float]) -> list[tuple[float, float]]:
            return [
                (px0 + (idx / max(1, n - 1)) * pw, py1 - ((v - min_v) / span_v) * ph)
                for idx, v in enumerate(vals)
            ]

        smooth_a = _catmull_rom_points(_to_xy(series_a), 12)
        smooth_b = _catmull_rom_points(_to_xy(series_b), 12)

        vis_a = max(2, round(len(smooth_a) * p))
        vis_b = max(2, round(len(smooth_b) * p))
        pa = smooth_a[:vis_a]
        pb = smooth_b[:vis_b]

        # Translucent teal area fill under Scenario A
        area_poly = [(pa[0][0], py1)] + pa + [(pa[-1][0], py1)]
        draw.polygon(area_poly, fill=_hex_rgba(TEAL_HEX, 38))
        # Subtle terracotta area under Scenario B
        area_b = [(pb[0][0], py1)] + pb + [(pb[-1][0], py1)]
        draw.polygon(area_b, fill=_hex_rgba(TERRA_HEX, 22))

        line_w = max(3, 4 * s)
        draw.line(pb, fill=_hex_rgba(TERRA_HEX, 255), width=line_w, joint='curve')
        draw.line(pa, fill=_hex_rgba(TEAL_HEX, 255), width=line_w + s, joint='curve')

        # Legend pills at top-left of plot
        leg_font = load_sans_font(theme_cfg, max(12 * s, int(15 * s)))
        draw.ellipse((px0 + 6 * s, py0 - 18 * s, px0 + 18 * s, py0 - 6 * s), fill=_hex_rgba(TEAL_HEX, 255))
        draw.text((px0 + 26 * s, py0 - 12 * s), label_a, font=leg_font, fill=TEAL_HEX, anchor='lm')
        bx_off = px0 + 170 * s
        draw.ellipse((bx_off, py0 - 18 * s, bx_off + 12 * s, py0 - 6 * s), fill=_hex_rgba(TERRA_HEX, 255))
        draw.text((bx_off + 20 * s, py0 - 12 * s), label_b, font=leg_font, fill=TERRA_HEX, anchor='lm')

        # Midpoint & Final Divergence Callout Pins
        if p >= 0.55:
            mid_idx = min(len(pa) - 1, len(smooth_a) // 2)
            mx, my = smooth_a[mid_idx]
            r_pin = 6 * s
            draw.ellipse((mx - r_pin, my - r_pin, mx + r_pin, my + r_pin), fill=_hex_rgba(TEAL_HEX, 255), outline=IVORY_HEX, width=2 * s)

        end_a = pa[-1]
        end_b = pb[-1]
        r_end = 8 * s
        draw.ellipse((end_b[0] - r_end, end_b[1] - r_end, end_b[0] + r_end, end_b[1] + r_end), fill=_hex_rgba(TERRA_HEX, 255), outline=IVORY_HEX, width=2 * s)
        draw.ellipse((end_a[0] - r_end, end_a[1] - r_end, end_a[0] + r_end, end_a[1] + r_end), fill=_hex_rgba(TEAL_HEX, 255), outline=IVORY_HEX, width=2 * s)

        if p >= 0.78:
            gap_val = abs(series_a[-1] - series_b[-1])
            gap_txt = str(chart.get('gap_badge') or f'+{_fmt_money(gap_val)} GAP')
            badge_font = load_mono_font(theme_cfg, max(13 * s, int(16 * s)))
            tw = draw.textlength(gap_txt, font=badge_font)
            bw = int(tw + 28 * s)
            bh = 34 * s
            bx = min(px1 - bw, max(px0, int(end_a[0] - bw - 12 * s)))
            by = max(py0, int((end_a[1] + end_b[1]) / 2 - bh / 2))
            draw.rounded_rectangle((bx, by, bx + bw, by + bh), radius=10 * s, fill=_hex_rgba(INK_HEX, 240), outline=_hex_rgba(GOLD_HEX, 255), width=2 * s)
            draw_tabular_text(draw, (bx + bw // 2, by + bh // 2), gap_txt, badge_font, GOLD_HEX, anchor='mm')

    return render_supersampled_chart(w, h, _draw)


# ---------------------------------------------------------------------------
# 2. fee_waterfall_chart (Step-by-Step Deductions & Cash Leaks)
# ---------------------------------------------------------------------------
def _render_fee_waterfall_chart(
    theme_cfg: dict,
    chart: dict,
    w: int,
    h: int,
    progress: float,
) -> Image.Image:
    steps = list(chart.get('steps') or [
        {'label': 'Gross', 'delta': 4000, 'kind': 'start'},
        {'label': 'Loan Fee', 'delta': -480, 'kind': 'drop'},
        {'label': 'Overdraft', 'delta': -105, 'kind': 'drop'},
        {'label': 'Net Left', 'delta': 3415, 'kind': 'net'},
    ])
    n = max(2, len(steps))
    p = max(0.05, min(1.0, float(progress)))

    def _draw(draw: ImageDraw.ImageDraw, sw: int, sh: int, s: int) -> None:
        ix0, iy0, ix1, iy1 = _draw_card_frame(
            draw, sw, sh, s, theme_cfg,
            chart.get('title', 'CASH LEAK WATERFALL'),
            subtitle=str(chart.get('subtitle', '')),
            accent_hex=TERRA_HEX,
        )
        pad_l = 64 * s
        pad_r = 24 * s
        pad_t = 34 * s
        pad_b = 52 * s
        px0, py0 = ix0 + pad_l, iy0 + pad_t
        px1, py1 = ix1 - pad_r, iy1 - pad_b
        pw = max(60, px1 - px0)
        ph = max(60, py1 - py0)

        # Compute cumulative running levels
        bars: list[tuple[float, float, str, str, float]] = []
        running = 0.0
        max_val = 1.0
        for idx, st in enumerate(steps):
            kind = str(st.get('kind') or ('start' if idx == 0 else ('net' if idx == n - 1 else 'drop')))
            val = float(st.get('delta', 0.0))
            if kind == 'start':
                lo, hi = 0.0, max(0.0, val)
                running = hi
            elif kind == 'net':
                lo, hi = 0.0, max(0.0, val if val > 0 else running)
            else:
                if val < 0:
                    hi = running
                    lo = max(0.0, running + val)
                    running = lo
                else:
                    lo = running
                    hi = running + val
                    running = hi
            max_val = max(max_val, hi, lo)
            bars.append((lo, hi, kind, str(st.get('label', '')), val))

        max_val *= 1.15
        for g_idx in range(4):
            gy = py1 - (g_idx / 3.0) * ph
            _draw_dashed_line(draw, (px0, gy), (px1, gy), _hex_rgba(BORDER_HEX, 200), max(1, s), 7 * s, 6 * s)

        col_slot = pw / n
        col_w = max(24 * s, int(col_slot * 0.56))
        lbl_font = load_sans_font(theme_cfg, max(11 * s, int(14 * s)))
        val_font = load_mono_font(theme_cfg, max(12 * s, int(15 * s)))

        prev_top_right: tuple[float, float] | None = None
        for idx, (lo, hi, kind, label, raw_val) in enumerate(bars):
            reveal_start = idx / n
            reveal_span = 1.0 / n
            local_p = cubic_bezier_ease(max(0.0, min(1.0, (p - reveal_start) / max(0.05, reveal_span))))
            if local_p <= 0.01 and idx > 0:
                continue
            cx = px0 + (idx + 0.5) * col_slot
            bx0 = int(cx - col_w / 2)
            bx1 = int(cx + col_w / 2)
            y_lo = py1 - (lo / max_val) * ph
            y_hi_full = py1 - (hi / max_val) * ph
            y_hi = y_lo + (y_hi_full - y_lo) * (local_p if idx > 0 else max(0.25, local_p))

            if kind == 'start':
                fill_c = INK_HEX
            elif kind == 'net':
                fill_c = TEAL_HEX
            elif raw_val < 0:
                fill_c = TERRA_HEX
            else:
                fill_c = TEAL_HEX

            if prev_top_right is not None:
                _draw_dashed_line(
                    draw,
                    prev_top_right,
                    (bx0, y_lo if raw_val >= 0 else y_hi),
                    _hex_rgba(MUTED_HEX, 180),
                    max(1, s),
                    5 * s,
                    4 * s,
                )

            top_y = min(y_lo, y_hi)
            bot_y = max(y_lo, y_hi)
            if bot_y - top_y < 4 * s:
                bot_y = top_y + 4 * s
            draw.rounded_rectangle((bx0, top_y, bx1, bot_y), radius=8 * s, fill=_hex_rgba(fill_c, 245))

            # Value callout above bar
            val_txt = _fmt_money(raw_val) if kind in ('start', 'net') else f'{"-" if raw_val < 0 else "+"}{_fmt_money(abs(raw_val))}'
            draw_tabular_text(draw, (cx, top_y - 14 * s), val_txt, val_font, fill_c, anchor='mm')
            draw.text((cx, py1 + 20 * s), label[:14], font=lbl_font, fill=INK_HEX, anchor='mm')

            bridge_y = y_lo if kind == 'drop' and raw_val < 0 else y_hi
            prev_top_right = (bx1, bridge_y)

    return render_supersampled_chart(w, h, _draw)


# ---------------------------------------------------------------------------
# 3. donut_ring_breakdown (Proportions, Interest vs Principal, Markup Share)
# ---------------------------------------------------------------------------
def _render_donut_ring_breakdown(
    theme_cfg: dict,
    chart: dict,
    w: int,
    h: int,
    progress: float,
) -> Image.Image:
    slices = list(chart.get('slices') or [
        {'label': 'Interest', 'value': 64, 'color': TERRA_HEX},
        {'label': 'Principal', 'value': 36, 'color': TEAL_HEX},
    ])
    total = sum(max(0.01, float(sl.get('value', 0.0))) for sl in slices) or 100.0
    p = max(0.06, min(1.0, cubic_bezier_ease(progress)))

    def _draw(draw: ImageDraw.ImageDraw, sw: int, sh: int, s: int) -> None:
        ix0, iy0, ix1, iy1 = _draw_card_frame(
            draw, sw, sh, s, theme_cfg,
            chart.get('title', 'COST BREAKDOWN'),
            subtitle=str(chart.get('subtitle', '')),
            accent_hex=TEAL_HEX,
        )
        cx = (ix0 + ix1) // 2
        cy = (iy0 + iy1) // 2 + 8 * s
        avail_r = min((ix1 - ix0) // 2 - 120 * s, (iy1 - iy0) // 2 - 24 * s)
        outer_r = max(72 * s, avail_r)
        ring_w = max(24 * s, min(44 * s, int(outer_r * 0.34)))

        # Background track ring
        bbox = (cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r)
        draw.arc(bbox, start=0, end=360, fill=_hex_rgba(SURFACE_HEX, 255), width=ring_w)

        max_sweep = 360.0 * p
        cur_angle = -90.0
        swept = 0.0
        lbl_font = load_sans_font(theme_cfg, max(12 * s, int(15 * s)))
        palette_cycle = [TERRA_HEX, TEAL_HEX, GOLD_HEX, '#1D5CE6']

        for idx, sl in enumerate(slices):
            val = max(0.01, float(sl.get('value', 0.0)))
            frac = val / total
            slice_deg = frac * 360.0
            draw_deg = min(slice_deg, max(0.0, max_sweep - swept))
            col = str(sl.get('color') or palette_cycle[idx % len(palette_cycle)])
            if draw_deg > 0.5:
                draw.arc(bbox, start=cur_angle, end=cur_angle + draw_deg, fill=_hex_rgba(col, 255), width=ring_w)
            # Leader line & label
            if p >= 0.45:
                mid_rad = math.radians(cur_angle + slice_deg * 0.5)
                lx0 = cx + math.cos(mid_rad) * (outer_r + 4 * s)
                ly0 = cy + math.sin(mid_rad) * (outer_r + 4 * s)
                lx1 = cx + math.cos(mid_rad) * (outer_r + 28 * s)
                ly1 = cy + math.sin(mid_rad) * (outer_r + 28 * s)
                side_dir = 1 if math.cos(mid_rad) >= 0 else -1
                lx2 = lx1 + side_dir * 32 * s
                draw.line([(lx0, ly0), (lx1, ly1), (lx2, ly1)], fill=_hex_rgba(col, 230), width=max(2, int(2 * s)))
                pct = round(frac * 100)
                txt = f"{sl.get('label', '')} {pct}%"
                draw.text(
                    (lx2 + side_dir * 8 * s, ly1),
                    txt,
                    font=lbl_font,
                    fill=INK_HEX,
                    anchor='lm' if side_dir > 0 else 'rm',
                )
            cur_angle += slice_deg
            swept += slice_deg

        # Center bold tabular readout
        primary = slices[0]
        pct0 = round(max(0.0, float(primary.get('value', 0.0))) / total * 100)
        center_main = str(chart.get('center_value') or f'{pct0}%')
        center_sub = str(chart.get('center_label') or primary.get('label', '')).upper()[:14]
        big_font = load_mono_font(theme_cfg, max(22 * s, int(outer_r * 0.34)))
        sub_font = load_sans_font(theme_cfg, max(11 * s, int(outer_r * 0.14)))
        draw_tabular_text(draw, (cx, cy - 18 * s), center_main, big_font, INK_HEX, anchor='mm')
        draw_tracked_text(draw, (cx, cy + 28 * s), center_sub, sub_font, MUTED_HEX, tracking=0.06, anchor='mm', uppercase=True)

    return render_supersampled_chart(w, h, _draw)


# ---------------------------------------------------------------------------
# 4. unit_cost_scatter_plot (Shrinkflation, Bulk Traps & Tier Pricing)
# ---------------------------------------------------------------------------
def _render_unit_cost_scatter_plot(
    theme_cfg: dict,
    chart: dict,
    w: int,
    h: int,
    progress: float,
) -> Image.Image:
    points = list(chart.get('points') or [
        {'x': 300, 'y': 6.0, 'label': '300g ($6)', 'overcharge': False},
        {'x': 400, 'y': 10.0, 'label': '400g ($10)', 'overcharge': True},
        {'x': 600, 'y': 12.0, 'label': '600g ($12)', 'overcharge': False},
    ])
    p = max(0.08, min(1.0, cubic_bezier_ease(progress)))

    def _draw(draw: ImageDraw.ImageDraw, sw: int, sh: int, s: int) -> None:
        ix0, iy0, ix1, iy1 = _draw_card_frame(
            draw, sw, sh, s, theme_cfg,
            chart.get('title', 'UNIT PRICE VS FAIR RATE'),
            subtitle=str(chart.get('subtitle', '')),
            accent_hex=TERRA_HEX,
        )
        pad_l = 74 * s
        pad_r = 36 * s
        pad_t = 34 * s
        pad_b = 50 * s
        px0, py0 = ix0 + pad_l, iy0 + pad_t
        px1, py1 = ix1 - pad_r, iy1 - pad_b
        pw = max(60, px1 - px0)
        ph = max(60, py1 - py0)

        max_x = max([float(pt['x']) for pt in points], default=100.0) * 1.15
        max_y = max([float(pt['y']) for pt in points], default=10.0) * 1.20
        fair_slope = float(chart.get('fair_slope') or (
            min(float(pt['y']) / max(1e-6, float(pt['x'])) for pt in points)
        ))

        axis_font = load_mono_font(theme_cfg, max(11 * s, int(13 * s)))
        # Axes & grid
        for g_idx in range(4):
            gy = py1 - (g_idx / 3.0) * ph
            _draw_dashed_line(draw, (px0, gy), (px1, gy), _hex_rgba(BORDER_HEX, 200), max(1, s), 7 * s, 6 * s)
            draw_tabular_text(draw, (px0 - 10 * s, gy), _fmt_money((g_idx / 3.0) * max_y), axis_font, MUTED_HEX, anchor='rm')
        draw.line((px0, py1, px1, py1), fill=_hex_rgba(INK_HEX, 200), width=max(2, 2 * s))
        draw.line((px0, py0, px0, py1), fill=_hex_rgba(INK_HEX, 200), width=max(2, 2 * s))

        # Dashed Fair Unit Rate slope
        fair_end_y = min(max_y, fair_slope * max_x)
        fair_end_x = fair_end_y / max(1e-6, fair_slope)
        fx1 = px0 + (fair_end_x / max_x) * pw * p
        fy1 = py1 - (fair_end_y / max_y) * ph * p
        _draw_dashed_line(draw, (px0, py1), (fx1, fy1), _hex_rgba(TEAL_HEX, 230), max(2, 3 * s), 10 * s, 7 * s)
        if p > 0.65:
            draw.text((fx1 - 8 * s, fy1 - 14 * s), 'FAIR UNIT RATE', font=axis_font, fill=TEAL_HEX, anchor='rm')

        lbl_font = load_sans_font(theme_cfg, max(11 * s, int(14 * s)))
        for idx, pt in enumerate(points):
            px = px0 + (float(pt['x']) / max_x) * pw
            py = py1 - (float(pt['y']) / max_y) * ph
            is_over = bool(pt.get('overcharge')) or (float(pt['y']) > fair_slope * float(pt['x']) * 1.05)
            col = TERRA_HEX if is_over else TEAL_HEX
            pulse = 1.0 + (0.18 * math.sin(progress * math.pi * 4.0) if is_over else 0.0)
            r = int(10 * s * pulse * min(1.0, p * 1.3))
            if is_over:
                draw.ellipse((px - r - 6 * s, py - r - 6 * s, px + r + 6 * s, py + r + 6 * s), fill=_hex_rgba(TERRA_HEX, 42))
            draw.ellipse((px - r, py - r, px + r, py + r), fill=_hex_rgba(col, 255), outline=IVORY_HEX, width=2 * s)
            draw.text((px, py + r + 14 * s), str(pt.get('label', '')), font=lbl_font, fill=INK_HEX, anchor='mm')

        if p >= 0.72:
            badge_txt = str(chart.get('overcharge_badge') or '+25% ABOVE FAIR RATE')
            bw = int(draw.textlength(badge_txt, font=axis_font) + 26 * s)
            bh = 32 * s
            draw.rounded_rectangle((px1 - bw, py0, px1, py0 + bh), radius=10 * s, fill=_hex_rgba(TERRA_HEX, 245))
            draw_tabular_text(draw, (px1 - bw // 2, py0 + bh // 2), badge_txt, axis_font, IVORY_HEX, anchor='mm')

    return render_supersampled_chart(w, h, _draw)


# ---------------------------------------------------------------------------
# 5. receipt_autopsy (Fine-Print & Statement Breakdown)
# ---------------------------------------------------------------------------
def _render_receipt_autopsy(
    theme_cfg: dict,
    chart: dict,
    w: int,
    h: int,
    progress: float,
    *,
    word_timings: list[dict] | None = None,
    current_t: float = 0.0,
) -> Image.Image:
    rows = list(chart.get('receipt') or chart.get('rows') or [
        {'label': 'Base Car Note', 'value': '$160/yr'},
        {'label': 'Emergency Repair', 'value': '$2,000'},
        {'label': '24% Card Interest', 'value': '$480/yr', 'trap': True},
    ])
    n = max(1, len(rows))
    p = max(0.05, min(1.0, float(progress)))

    # Determine active highlighted row from word_timings or progress
    active_idx = min(n - 1, int(p * n))
    if word_timings:
        spoken_so_far = ' '.join(
            str(m.get('word', '')).casefold()
            for m in word_timings
            if isinstance(m, dict) and float(m.get('start', 0.0)) <= current_t
        )
        for idx, r in enumerate(rows):
            toks = [t for t in re.findall(r'[a-z0-9]+', str(r.get('label', '')).casefold()) if len(t) > 2]
            if any(tok in spoken_so_far for tok in toks):
                active_idx = idx

    def _draw(draw: ImageDraw.ImageDraw, sw: int, sh: int, s: int) -> None:
        ix0, iy0, ix1, iy1 = _draw_card_frame(
            draw, sw, sh, s, theme_cfg,
            chart.get('title', 'STATEMENT AUTOPSY'),
            subtitle=str(chart.get('subtitle', '')),
            accent_hex=GOLD_DARK_HEX,
        )
        avail_h = max(120 * s, iy1 - iy0)
        row_h = min(92 * s, (avail_h - 14 * s * max(0, n - 1)) // n)
        lbl_font = load_sans_font(theme_cfg, max(14 * s, int(20 * s)))
        val_font = load_mono_font(theme_cfg, max(16 * s, int(24 * s)))

        for idx, row in enumerate(rows):
            ry0 = iy0 + idx * (row_h + 12 * s)
            ry1 = ry0 + row_h
            is_trap = bool(row.get('trap') or row.get('strike'))
            is_active = (idx == active_idx)
            bg_c = _hex_rgba('#F9E6E0' if is_trap else '#F5EBD2', 235) if is_active else _hex_rgba(SURFACE_HEX, 210)
            out_c = _hex_rgba(TERRA_HEX if is_trap else GOLD_HEX, 255) if is_active else _hex_rgba(BORDER_HEX, 220)
            draw.rounded_rectangle((ix0, ry0, ix1, ry1), radius=12 * s, fill=bg_c, outline=out_c, width=(3 * s if is_active else s))
            if is_active:
                # Marker sweep across active row
                sweep_w = int((ix1 - ix0) * min(1.0, (p * n - idx) if not word_timings else 1.0))
                if sweep_w > 12 * s:
                    draw.rounded_rectangle((ix0 + 2 * s, ry0 + 2 * s, ix0 + sweep_w - 2 * s, ry1 - 2 * s), radius=10 * s, fill=_hex_rgba(GOLD_HEX, 32))
            draw.text((ix0 + 20 * s, (ry0 + ry1) // 2), str(row.get('label', '')), font=lbl_font, fill=INK_HEX, anchor='lm')
            val_col = TERRA_HEX if is_trap else TEAL_HEX
            draw_tabular_text(draw, (ix1 - 20 * s, (ry0 + ry1) // 2), str(row.get('value', '')), val_font, val_col, anchor='rm')

    return render_supersampled_chart(w, h, _draw)


# ---------------------------------------------------------------------------
# 6. versus_dossier (Scenario A vs. Scenario B Comparison)
# ---------------------------------------------------------------------------
def _render_versus_dossier(
    theme_cfg: dict,
    chart: dict,
    w: int,
    h: int,
    progress: float,
    *,
    word_timings: list[dict] | None = None,
    current_t: float = 0.0,
) -> Image.Image:
    cards = list(chart.get('comparison_cards') or [])
    if len(cards) < 2:
        rows = chart.get('rows') or [
            {'label': 'Option A', 'value': '$160'},
            {'label': 'Option B', 'value': '$480'},
        ]
        cards = [
            {'tag': 'OPTION A', 'title': str(rows[0].get('label', 'Option A')), 'result': str(rows[0].get('value', '')), 'tone': 'gain'},
            {'tag': 'OPTION B', 'title': str(rows[1].get('label', 'Option B')), 'result': str(rows[1].get('value', '')), 'tone': 'loss'},
        ]

    active_side = 0 if progress < 0.5 else 1
    if word_timings:
        spoken = ' '.join(
            str(m.get('word', '')).casefold()
            for m in word_timings
            if isinstance(m, dict) and float(m.get('start', 0.0)) <= current_t
        )
        b_tokens = [t for t in re.findall(r'[a-z0-9]+', f"{cards[1].get('tag', '')} {cards[1].get('title', '')}".casefold()) if len(t) > 2]
        if any(tok in spoken for tok in b_tokens):
            active_side = 1

    def _draw(draw: ImageDraw.ImageDraw, sw: int, sh: int, s: int) -> None:
        ix0, iy0, ix1, iy1 = _draw_card_frame(
            draw, sw, sh, s, theme_cfg,
            chart.get('title', 'SCENARIO COMPARISON'),
            subtitle=str(chart.get('subtitle', '')),
            accent_hex=TEAL_HEX,
        )
        gap = 20 * s
        col_w = (ix1 - ix0 - gap) // 2
        card_bot = iy1 - 56 * s
        tag_font = load_sans_font(theme_cfg, max(11 * s, int(14 * s)))
        title_font = load_sans_font(theme_cfg, max(14 * s, int(18 * s)))
        num_font = load_mono_font(theme_cfg, max(24 * s, int(38 * s)))

        for idx, card in enumerate(cards[:2]):
            cx0 = ix0 + idx * (col_w + gap)
            cx1 = cx0 + col_w
            is_act = (idx == active_side)
            alpha_v = 255 if is_act else 115
            tone = str(card.get('tone') or ('gain' if idx == 0 else 'loss'))
            acc = TEAL_HEX if tone == 'gain' else TERRA_HEX
            draw.rounded_rectangle(
                (cx0, iy0, cx1, card_bot),
                radius=16 * s,
                fill=_hex_rgba('#FFFFFF', alpha_v),
                outline=_hex_rgba(acc if is_act else BORDER_HEX, alpha_v),
                width=(3 * s if is_act else s),
            )
            tag = strip_banned_meta_labels(str(card.get('tag', f'OPTION {chr(65 + idx)}'))).upper()
            draw_tracked_text(draw, (cx0 + 20 * s, iy0 + 26 * s), tag, tag_font, _hex_rgba(acc, alpha_v), tracking=0.05, anchor='lm', uppercase=True)
            draw.text((cx0 + 20 * s, iy0 + 60 * s), str(card.get('title', '')), font=title_font, fill=_hex_rgba(INK_HEX, alpha_v), anchor='lm')
            draw_tabular_text(draw, (cx0 + 20 * s, (iy0 + card_bot) // 2 + 24 * s), str(card.get('result', '')), num_font, _hex_rgba(acc, alpha_v), anchor='lm')

        # Bottom payoff delta badge
        delta_txt = str(chart.get('delta_callout') or '')
        if not delta_txt:
            n0, n1 = _num(cards[0].get('result')), _num(cards[1].get('result'))
            if n0 is not None and n1 is not None and n0 != n1:
                delta_txt = f'{_fmt_money(abs(n0 - n1))} NET DIFFERENCE'
        if delta_txt:
            by0 = card_bot + 12 * s
            draw.rounded_rectangle((ix0, by0, ix1, iy1), radius=14 * s, fill=_hex_rgba(INK_HEX, 245), outline=_hex_rgba(GOLD_HEX, 255), width=2 * s)
            draw_tabular_text(draw, ((ix0 + ix1) // 2, (by0 + iy1) // 2), delta_txt, title_font, GOLD_HEX, anchor='mm')

    return render_supersampled_chart(w, h, _draw)


def infer_chart_spec(data: dict[str, Any], *, preferred_type: str | None = None) -> dict[str, Any]:
    """Select and normalize a rich chart spec from beat/scene data."""
    spec = dict(data or {})
    explicit = str(spec.get('chart_type') or preferred_type or '').strip()
    if explicit in CHART_TYPES:
        spec['chart_type'] = explicit
        return spec
    if spec.get('series_a') or spec.get('curve_a'):
        spec['chart_type'] = 'compound_area_curve'
    elif spec.get('steps'):
        spec['chart_type'] = 'fee_waterfall_chart'
    elif spec.get('slices'):
        spec['chart_type'] = 'donut_ring_breakdown'
    elif spec.get('points'):
        spec['chart_type'] = 'unit_cost_scatter_plot'
    elif spec.get('receipt'):
        spec['chart_type'] = 'receipt_autopsy'
    else:
        spec['chart_type'] = 'versus_dossier'
    return spec


def render_chart_image(
    theme_cfg: dict,
    chart_spec: dict[str, Any],
    width: int,
    height: int,
    *,
    elapsed: float = 0.0,
    progress: float | None = None,
    word_timings: list[dict] | None = None,
    current_t: float = 0.0,
    shot_role: str | None = None,
) -> Image.Image:
    """Render any of the 6 anti-aliased chart types into an RGBA image of (width, height)."""
    del shot_role
    spec = infer_chart_spec(chart_spec)
    ctype = spec['chart_type']
    prog = float(progress) if progress is not None else min(1.0, max(0.08, float(elapsed or 0.0) / 1.4))

    if ctype == 'compound_area_curve':
        return _render_compound_area_curve(theme_cfg, spec, width, height, prog)
    if ctype == 'fee_waterfall_chart':
        return _render_fee_waterfall_chart(theme_cfg, spec, width, height, prog)
    if ctype == 'donut_ring_breakdown':
        return _render_donut_ring_breakdown(theme_cfg, spec, width, height, prog)
    if ctype == 'unit_cost_scatter_plot':
        return _render_unit_cost_scatter_plot(theme_cfg, spec, width, height, prog)
    if ctype == 'receipt_autopsy':
        return _render_receipt_autopsy(
            theme_cfg, spec, width, height, prog, word_timings=word_timings, current_t=current_t
        )
    return _render_versus_dossier(
        theme_cfg, spec, width, height, prog, word_timings=word_timings, current_t=current_t
    )
