"""Shared brand tokens, palettes, cubic-bezier easing, fonts, safe-zone boxes, and media tools."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
import shutil
import wave

from PIL import ImageFont

PALETTES = {
    'warm_ivory': {
        'bg': '#FAF9F5',
        'bg_top': (250, 249, 245),
        'bg_bot': (242, 239, 230),
        'surface': '#F0EEE6',
        'surface_alt': '#E6E2D5',
        'border': '#D5CFC0',
        'dark_surface': '#1F1E1D',
        'deep_slate': '#16202A',
        'dark_surface_alt': '#2C2A28',
        'dark_border': '#3F3C39',
        'parchment': '#FAF9F5',
        'parchment_alt': '#F0EEE6',
        'parchment_border': '#D5CFC0',
        'ink': '#1F1E1D',
        'light_ink': '#FAF9F5',
        'dark_ink': '#1F1E1D',
        'muted': '#6A655E',
        'muted_on_dark': '#C4BEB4',
        'muted_dark': '#6A655E',
        'accent': '#D97757',
        'accent_on_light': '#B85334',
        'terracotta': '#D97757',
        'gold': '#E0A938',
        'gold_on_light': '#9E680C',
        'teal': '#2A8C82',
        'teal_bright': '#47B5A9',
        'teal_on_light': '#1F6E66',
        'cobalt': '#1D5CE6',
        'cobalt_soft': '#6D9BFF',
        'gain': '#2A8C82',
        'gain_bg': '#E2F1EE',
        'loss': '#D97757',
        'loss_on_light': '#B43C25',
        'loss_bg': '#F9E6E0',
        'amber': '#E0A938',
        'shadow': '#DDD7C9',
        'shadow_soft': '#EAE5D9',
        'callout_surface': 'light',
    },
    'cobalt_ivory': {
        'bg': '#F7F5EB',
        'bg_top': (247, 245, 235),
        'bg_bot': (239, 235, 220),
        'surface': '#EFECE0',
        'surface_alt': '#E4DFCE',
        'border': '#CFC8B4',
        'dark_surface': '#1F1E1D',
        'deep_slate': '#16202A',
        'dark_surface_alt': '#2C2A28',
        'dark_border': '#3F3C39',
        'parchment': '#F7F5EB',
        'parchment_alt': '#EFECE0',
        'parchment_border': '#CFC8B4',
        'ink': '#1F1E1D',
        'light_ink': '#F7F5EB',
        'dark_ink': '#1F1E1D',
        'muted': '#635E56',
        'muted_on_dark': '#C4BEB4',
        'muted_dark': '#635E56',
        'accent': '#1D5CE6',
        'accent_on_light': '#1649BA',
        'terracotta': '#D97757',
        'gold': '#E0A938',
        'gold_on_light': '#9E680C',
        'teal': '#2A8C82',
        'teal_bright': '#47B5A9',
        'teal_on_light': '#1F6E66',
        'cobalt': '#1D5CE6',
        'cobalt_soft': '#6D9BFF',
        'gain': '#2A8C82',
        'gain_bg': '#E2F1EE',
        'loss': '#D97757',
        'loss_on_light': '#B43C25',
        'loss_bg': '#F9E6E0',
        'amber': '#E0A938',
        'shadow': '#D8D2C0',
        'shadow_soft': '#E6E1D1',
        'callout_surface': 'dark',
    },
}

PALETTE = PALETTES['warm_ivory']


def get_palette(theme_cfg: dict | None = None) -> dict:
    """Resolve the active palette ('warm_ivory' default or 'cobalt_ivory' comparison variant)."""
    variant = os.environ.get('MARGINOFMATH_PALETTE') or (theme_cfg or {}).get('visuals', {}).get('palette_variant', 'warm_ivory')
    return PALETTES.get(variant, PALETTE)


def surface_tokens(surface: str = 'light', theme_cfg: dict | None = None) -> dict[str, str]:
    """Return high-contrast text, number, and accent colors for a light or dark surface."""
    pal = get_palette(theme_cfg)
    if surface == 'dark':
        return {
            'bg': pal['dark_surface'],
            'bg_alt': pal['dark_surface_alt'],
            'border': pal['dark_border'],
            'text': pal['light_ink'],
            'muted': pal['muted_on_dark'],
            'number': pal['gold'],
            'accent': pal['accent'],
            'teal': pal['teal_bright'],
            'gain': pal['teal_bright'],
            'loss': pal['loss'],
            'shadow': '#121110',
            'shadow_soft': '#1A1917',
        }
    return {
        'bg': pal['surface'],
        'bg_alt': pal['surface_alt'],
        'border': pal['border'],
        'text': pal['dark_ink'],
        'muted': pal['muted_dark'],
        'number': pal['gold_on_light'],
        'accent': pal['accent_on_light'],
        'teal': pal['teal_on_light'],
        'gain': pal['teal_on_light'],
        'loss': pal['loss_on_light'],
        'shadow': pal['shadow'],
        'shadow_soft': pal['shadow_soft'],
    }


DEFAULT_SERIF_FONTS = (
    'config/themes/money_psychology/assets/fonts/PlayfairDisplay-Bold.ttf',
    'config/themes/money_psychology/assets/fonts/Newsreader-Bold.ttf',
    'C:/Windows/Fonts/georgiab.ttf',
    'C:/Windows/Fonts/cambriab.ttf',
    'C:/Windows/Fonts/timesbd.ttf',
    '/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf',
)

DEFAULT_SANS_FONTS = (
    'config/themes/money_psychology/assets/fonts/Montserrat-Bold.ttf',
    'config/themes/money_psychology/assets/fonts/Montserrat-SemiBold.ttf',
    'config/themes/money_psychology/assets/fonts/Poppins-Bold.ttf',
    'config/themes/money_psychology/assets/fonts/Poppins-SemiBold.ttf',
    'config/themes/money_psychology/assets/fonts/Lato-Bold.ttf',
    'C:/Windows/Fonts/segoeuib.ttf',
    'C:/Windows/Fonts/seguisb.ttf',
    'C:/Windows/Fonts/arialbd.ttf',
    '/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
)

DEFAULT_MONO_FONTS = (
    'C:/Windows/Fonts/consolab.ttf',
    'C:/Windows/Fonts/consola.ttf',
    '/usr/share/fonts/truetype/liberation2/LiberationMono-Bold.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',
)


def cubic_bezier_ease(t: float, x1: float = 0.22, y1: float = 1.0, x2: float = 0.36, y2: float = 1.0) -> float:
    """Evaluate cubic-bezier(0.22, 1, 0.36, 1) with zero overshoot and zero static wobble."""
    x = max(0.0, min(1.0, float(t)))
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    u = x
    for _ in range(14):
        u = 0.5 * (lo + hi)
        inv = 1.0 - u
        bx = 3.0 * inv * inv * u * x1 + 3.0 * inv * u * u * x2 + u * u * u
        if bx < x:
            lo = u
        else:
            hi = u
    inv = 1.0 - u
    return 3.0 * inv * inv * u * y1 + 3.0 * inv * u * u * y2 + u * u * u


@lru_cache(maxsize=160)
def _cached_font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for raw in candidates:
        path = Path(raw)
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
        try:
            return ImageFont.truetype(raw, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def load_serif_font(theme_cfg: dict | None, size: int):
    """Load the classic editorial serif font for 3-6 word hooks."""
    candidates = tuple((theme_cfg or {}).get('visuals', {}).get('serif_font_candidates', ())) + DEFAULT_SERIF_FONTS
    return _cached_font(candidates, size)


def load_sans_font(theme_cfg: dict | None, size: int):
    """Load the primary editorial sans-serif font."""
    candidates = tuple((theme_cfg or {}).get('visuals', {}).get('font_candidates', ())) + DEFAULT_SANS_FONTS
    return _cached_font(candidates, size)


def load_mono_font(theme_cfg: dict | None, size: int):
    """Load the tabular monospace font for prices, equations, and receipts."""
    candidates = tuple((theme_cfg or {}).get('visuals', {}).get('mono_font_candidates', ())) + DEFAULT_MONO_FONTS
    return _cached_font(candidates, size)


def fit_font(draw, theme_cfg: dict | None, text: str, size: int, max_width: float, *, mono: bool = False, serif: bool = False):
    """Shrink font size cleanly until text fits within max_width."""
    loader = load_mono_font if mono else (load_serif_font if serif else load_sans_font)
    while size > 14 and draw.textlength(text, font=loader(theme_cfg, size)) > max_width:
        size -= 2
    return loader(theme_cfg, size)


def tabular_text_length(draw, text: str, font) -> float:
    """Measure string width with fixed-advance tabular lining digits."""
    if not text:
        return 0.0
    digit_adv = max(draw.textlength(d, font=font) for d in '0123456789')
    return sum(digit_adv if ch.isdigit() else draw.textlength(ch, font=font) for ch in text)


def draw_tabular_text(draw, xy: tuple[float, float], text: str, font, fill, *, anchor: str = 'mm') -> None:
    """Render figures and counters with fixed-advance tabular digit alignment (tnum)."""
    if not text:
        return
    digit_adv = max(draw.textlength(d, font=font) for d in '0123456789')
    total_w = sum(digit_adv if ch.isdigit() else draw.textlength(ch, font=font) for ch in text)
    x, y = xy
    if anchor.startswith('m'):
        cursor = x - total_w / 2.0
    elif anchor.startswith('r'):
        cursor = x - total_w
    else:
        cursor = x
    v_anchor = anchor[1] if len(anchor) > 1 else 'm'
    for ch in text:
        if ch.isdigit():
            glyph_w = draw.textlength(ch, font=font)
            draw.text((cursor + (digit_adv - glyph_w) / 2.0, y), ch, font=font, fill=fill, anchor=f'l{v_anchor}')
            cursor += digit_adv
        else:
            draw.text((cursor, y), ch, font=font, fill=fill, anchor=f'l{v_anchor}')
            cursor += draw.textlength(ch, font=font)


def tracked_text_length(draw, text: str, font, tracking: float = 0.05) -> float:
    """Measure text width with proportional letter-spacing (e.g. 0.04-0.06 em)."""
    if not text:
        return 0.0
    step = getattr(font, 'size', 24) * tracking
    return sum(draw.textlength(ch, font=font) for ch in text) + step * max(0, len(text) - 1)


def draw_tracked_text(draw, xy: tuple[float, float], text: str, font, fill, *,
                      tracking: float = 0.05, anchor: str = 'mm', uppercase: bool = True) -> None:
    """Render wide-tracked uppercase headers/labels with crisp alignment."""
    rendered = text.upper() if uppercase else text
    if not rendered:
        return
    step = getattr(font, 'size', 24) * tracking
    total_w = tracked_text_length(draw, rendered, font, tracking=tracking)
    x, y = xy
    if anchor.startswith('m'):
        cursor = x - total_w / 2.0
    elif anchor.startswith('r'):
        cursor = x - total_w
    else:
        cursor = x
    v_anchor = anchor[1] if len(anchor) > 1 else 'm'
    for ch in rendered:
        draw.text((cursor, y), ch, font=font, fill=fill, anchor=f'l{v_anchor}')
        cursor += draw.textlength(ch, font=font) + step


def draw_editorial_plate(draw, box: tuple[int, int, int, int], *, surface: str = 'light',
                         radius: int = 16, accent_bar: str | None = None,
                         accent_side: str = 'top', theme_cfg: dict | None = None,
                         border_color: str | None = None, border_width: int = 1,
                         ambient_shadow: bool = False) -> dict[str, str]:
    """Draw a Pure Editorial Magazine plate with subtle paper shadow, crisp border, and surface-adaptive tokens."""
    x0, y0, x1, y1 = box
    tokens = surface_tokens(surface, theme_cfg)
    if ambient_shadow:
        # Soft ambient drop-shadow (~rgba(26, 26, 26, 0.07)) layered cleanly across alpha-capable draw targets.
        for spread, offset_y, alpha in ((14, 12, 6), (8, 7, 10), (3, 4, 18)):
            draw.rounded_rectangle(
                (x0 - spread, y0 + offset_y - spread // 2, x1 + spread, y1 + offset_y + spread // 2),
                radius=radius + spread // 2,
                fill=(26, 26, 26, alpha),
            )
    else:
        for spread, offset_y, shade in ((4, 6, tokens['shadow_soft']), (2, 3, tokens['shadow'])):
            draw.rounded_rectangle((x0 - spread // 2, y0 + offset_y, x1 + spread // 2, y1 + offset_y),
                                   radius=radius + 1, fill=shade)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=radius,
                           fill=tokens['bg'], outline=border_color or tokens['border'], width=border_width)
    if accent_bar:
        if accent_side == 'left':
            draw.rounded_rectangle((x0 + 1, y0 + 14, x0 + 5, y1 - 14), radius=2, fill=accent_bar)
        else:
            draw.rounded_rectangle((x0 + 18, y0 + 1, x1 - 18, y0 + 4), radius=2, fill=accent_bar)
    return tokens


def instagram_3_4_crop_box(width: int = 1080, height: int = 1920) -> tuple[int, int, int, int]:
    """Return centered 3:4 (1080x1440) Instagram grid/cover crop box inside a 9:16 canvas."""
    target_h = min(height, round(width * 4 / 3))
    top = max(0, (height - target_h) // 2)
    return (0, top, width, top + target_h)


def render_instagram_3_4_cover(frame_9_16):
    """Crop a 1080x1920 Shorts frame cleanly to its centered 1080x1440 (3:4) Instagram cover."""
    w, h = frame_9_16.size
    return frame_9_16.crop(instagram_3_4_crop_box(w, h))


def shorts_safe_boxes(
    theme_cfg: dict | None = None,
    *,
    instagram_safe: bool | None = None,
) -> dict[str, tuple[int, int, int, int]]:
    """Return strict non-overlapping bounding boxes for 1080x1920 Shorts (and optional 3:4 Instagram safe) layout."""
    visuals = (theme_cfg or {}).get('visuals', {})
    safe = visuals.get('safe_zone', {})
    ig_safe = bool(visuals.get('instagram_3_4_safe', False)) if instagram_safe is None else bool(instagram_safe)
    x_min = int(safe.get('x_min', 90))
    x_max = int(safe.get('x_max', 990))
    y_min = int(safe.get('y_min', 200))
    caption_y = int(safe.get('caption_y', 1460))
    if ig_safe:
        y_min = max(y_min, 256)
        caption_y = min(caption_y, 1520)
    return {
        'header': (x_min, y_min, x_max, y_min + 100),
        'stage': (x_min, y_min + 110, x_max, caption_y - 115),
        'timeline': (x_min + 16, caption_y - 98, x_max - 16, caption_y - 34),
        'caption': (x_min, caption_y - 20, x_max, caption_y + 110),
    }


def boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int = 0) -> bool:
    """Return True if two (x0, y0, x1, y1) bounding boxes overlap within pad px."""
    return not (
        a[2] + pad <= b[0]
        or b[2] + pad <= a[0]
        or a[3] + pad <= b[1]
        or b[3] + pad <= a[1]
    )


def micro_beat_slices(
    duration: float,
    marks: list[dict] | None = None,
    *,
    target_min: float = 4.0,
    target_max: float = 6.5,
) -> list[tuple[float, float]]:
    """Break a scene or beat into 4-7s visual micro-beats anchored to speech boundaries."""
    if duration <= 0:
        return [(0.0, 0.0)]
    if duration <= target_max:
        return [(0.0, duration)]

    n_slices = max(2, round(duration / 5.2))
    while duration / n_slices > 7.0:
        n_slices += 1
    while n_slices > 2 and duration / n_slices < target_min:
        n_slices -= 1

    candidates: list[float] = []
    if marks:
        base = marks[0]['start'] if marks else 0.0
        for idx, mark in enumerate(marks[:-1]):
            rel_end = mark['end'] - base
            next_start = marks[idx + 1]['start'] - base
            word = str(mark.get('word', ''))
            is_break = word.rstrip('”’"\')]}').endswith(('.', '?', '!', ',', ';', ':')) or (next_start - rel_end) >= 0.16
            if is_break and 2.5 <= rel_end <= duration - 2.5:
                candidates.append(rel_end)

    cuts = [0.0]
    for step in range(1, n_slices):
        ideal = duration * step / n_slices
        prev = cuts[-1]
        valid = [c for c in candidates if prev + 3.2 <= c <= duration - 2.8 and abs(c - ideal) <= 1.8]
        cut = min(valid, key=lambda c: abs(c - ideal)) if valid else ideal
        cuts.append(cut)
    cuts.append(duration)
    return [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)]


@lru_cache(maxsize=1)
def ffmpeg_bin() -> str:
    """Resolve system ffmpeg or fall back to imageio-ffmpeg."""
    if found := shutil.which('ffmpeg'):
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


@lru_cache(maxsize=1)
def ffprobe_bin() -> str | None:
    """Resolve ffprobe when available on PATH."""
    return shutil.which('ffprobe')


def probe_media(media_path: Path) -> dict:
    """Return duration and stream metadata via ffprobe, or fallback via wave/ffmpeg."""
    if ffprobe := ffprobe_bin():
        proc = subprocess.run(
            [ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(media_path)],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)

    if media_path.suffix.lower() == '.wav':
        with wave.open(str(media_path), 'rb') as wav:
            dur = wav.getnframes() / float(wav.getframerate())
            return {'format': {'duration': str(dur)}, 'streams': [{'codec_type': 'audio', 'channels': wav.getnchannels()}]}

    proc = subprocess.run([ffmpeg_bin(), '-i', str(media_path)], capture_output=True, text=True, check=False)
    stderr = proc.stderr or ''
    dur = 0.0
    if m := re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', stderr):
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    streams = []
    if vm := re.search(r'Video:.*?,\s*(\d+)x(\d+)', stderr):
        streams.append({'codec_type': 'video', 'width': int(vm.group(1)), 'height': int(vm.group(2))})
    if am := re.search(r'Audio:[^\n]+', stderr):
        channels = 2 if 'stereo' in am.group(0).lower() or '2 channels' in am.group(0).lower() else 1
        streams.append({'codec_type': 'audio', 'channels': channels})
    if dur <= 0 and not streams:
        raise RuntimeError(f'Could not inspect media {media_path}: {stderr.strip()}')
    return {'format': {'duration': str(dur)}, 'streams': streams}
