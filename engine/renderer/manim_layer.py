"""Optional Manim transparent math curve/morph overlay with deterministic Pillow fallback."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from engine.renderer.design_tokens import cubic_bezier_ease, ffmpeg_bin, get_palette


def manim_available(theme_cfg: dict | None = None) -> bool:
    """Return True only when manim is explicitly enabled and installed on PATH."""
    visuals = (theme_cfg or {}).get('visuals', {})
    enabled = bool(visuals.get('manim_enabled', False) or os.environ.get('MARGINOFMATH_MANIM') == '1')
    if not enabled or os.environ.get('CI') == 'true':
        return False
    return shutil.which('manim') is not None


def render_manim_transparent_frames(
    spec: dict,
    out_dir: Path,
    *,
    width: int = 760,
    height: int = 240,
    fps: int = 30,
    duration: float = 2.0,
    timeout_sec: float = 20.0,
) -> list[Path]:
    """Render an optional Manim curve/equation morph with --transparent alpha and decode RGBA frames."""
    manim_exe = shutil.which('manim')
    if not manim_exe:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    scene_py = out_dir / 'math_overlay.py'
    a_vals = spec.get('curve_a', [1.0, 1.4, 2.1, 3.2])
    b_vals = spec.get('curve_b', [1.0, 1.1, 1.35, 1.7])
    scene_py.write_text(
        f"""from manim import *
config.pixel_width = {width}
config.pixel_height = {height}
config.frame_rate = {fps}

class MarginCurveScene(Scene):
    def construct(self):
        ax = Axes(x_range=[0, 3, 1], y_range=[0, 4, 1], x_length=6.4, y_length=2.2, tips=False)
        ax.set_color('#1F1E1D')
        pts_a = {[(i, float(v)) for i, v in enumerate(a_vals)]}
        pts_b = {[(i, float(v)) for i, v in enumerate(b_vals)]}
        g_a = ax.plot_line_graph([p[0] for p in pts_a], [p[1] for p in pts_a], add_vertex_dots=False, line_color='#2A8C82')
        g_b = ax.plot_line_graph([p[0] for p in pts_b], [p[1] for p in pts_b], add_vertex_dots=False, line_color='#D97757')
        self.play(Create(ax), run_time=0.35)
        self.play(Create(g_a), Create(g_b), run_time={max(0.5, duration - 0.5):.2f})
        self.wait(0.15)
""",
        encoding='utf-8',
    )
    media_dir = out_dir / 'manim_media'
    proc = subprocess.run(
        [
            manim_exe, '-ql', '--transparent', '--format=webm',
            '--media_dir', str(media_dir), str(scene_py), 'MarginCurveScene',
        ],
        capture_output=True, text=True, timeout=timeout_sec, check=False,
    )
    if proc.returncode != 0:
        return []
    videos = list(media_dir.rglob('*.webm')) + list(media_dir.rglob('*.mov'))
    if not videos:
        return []
    frames_dir = out_dir / 'frames'
    frames_dir.mkdir(exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin(), '-hide_banner', '-loglevel', 'error', '-y',
            '-i', str(videos[0]), '-pix_fmt', 'rgba', str(frames_dir / 'frame_%04d.png'),
        ],
        timeout=timeout_sec, check=False,
    )
    return sorted(frames_dir.glob('frame_*.png'))


def build_manim_or_fallback_overlay(
    theme_cfg: dict | None,
    series_a: list[float],
    series_b: list[float] | None,
    box: tuple[int, int, int, int],
    progress: float,
    *,
    manim_frame_path: Path | None = None,
) -> Image.Image:
    """Return a transparent RGBA quantitative curve overlay (Manim frame if available, else Pillow curve)."""
    x0, y0, x1, y1 = box
    w = max(40, x1 - x0)
    h = max(30, y1 - y0)
    if manim_frame_path and manim_frame_path.exists():
        img = Image.open(manim_frame_path).convert('RGBA')
        return img.resize((w, h), Image.Resampling.LANCZOS)

    overlay = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, 'RGBA')
    pal = get_palette(theme_cfg)
    u = cubic_bezier_ease(max(0.0, min(1.0, progress)))
    if not series_a:
        return overlay

    all_vals = list(series_a) + (list(series_b) if series_b else [])
    max_v = max(max(all_vals), 1e-6)
    min_v = min(min(all_vals), 0.0)
    span_v = max(1e-6, max_v - min_v)

    pad_x, pad_y = 14, 10
    plot_w = max(10, w - 2 * pad_x)
    plot_h = max(10, h - 2 * pad_y)

    # Subtle baseline axis
    draw.line((pad_x, h - pad_y, w - pad_x, h - pad_y), fill=pal['border'], width=2)

    def _draw_curve(vals: list[float], color: str, width_px: int):
        if len(vals) < 2:
            return
        pts = []
        n = len(vals)
        max_idx = (n - 1) * u
        for i, v in enumerate(vals):
            if i <= max_idx:
                px = pad_x + round(plot_w * (i / (n - 1)))
                py = h - pad_y - round(plot_h * ((v - min_v) / span_v))
                pts.append((px, py))
        if len(pts) == 1:
            # Interpolate partial first segment
            frac = max_idx
            v0, v1 = vals[0], vals[1]
            vi = v0 + (v1 - v0) * frac
            px = pad_x + round(plot_w * (frac / (n - 1)))
            py = h - pad_y - round(plot_h * ((vi - min_v) / span_v))
            pts.append((px, py))
        elif 0 < max_idx < n - 1:
            lo = int(max_idx)
            frac = max_idx - lo
            if lo + 1 < n and frac > 0.01:
                vi = vals[lo] + (vals[lo + 1] - vals[lo]) * frac
                px = pad_x + round(plot_w * ((lo + frac) / (n - 1)))
                py = h - pad_y - round(plot_h * ((vi - min_v) / span_v))
                pts.append((px, py))
        if len(pts) >= 2:
            draw.line(pts, fill=color, width=width_px, joint='curve')
            lx, ly = pts[-1]
            draw.ellipse((lx - 5, ly - 5, lx + 5, ly + 5), fill=color, outline=pal['bg'], width=2)

    if series_b:
        _draw_curve(series_b, pal['terracotta'], 3)
    _draw_curve(series_a, pal['teal'], 4)
    return overlay


def try_prepare_manim_cache(theme_cfg: dict | None, spec: dict) -> list[Path]:
    """Safely attempt Manim transparent rendering only when explicitly enabled; never stalls CI."""
    if not manim_available(theme_cfg):
        return []
    try:
        with TemporaryDirectory(prefix='marginofmath-manim-') as tmp:
            return render_manim_transparent_frames(spec, Path(tmp))
    except Exception:
        return []
