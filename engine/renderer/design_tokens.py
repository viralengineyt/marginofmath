"""Shared brand tokens, cubic-bezier easing, fonts, micro-beat slicing, and media tools."""
from functools import lru_cache
import json
from pathlib import Path
import re
import shutil
import subprocess
import wave

from PIL import ImageFont

PALETTE = {
    'bg': '#16202A',
    'bg_top': (22, 32, 42),
    'bg_bot': (30, 44, 58),
    'surface': '#1D2A36',
    'surface_alt': '#243442',
    'border': '#324556',
    'parchment': '#F4F1EA',
    'parchment_alt': '#EAE4D7',
    'parchment_border': '#CFC7B6',
    'ink': '#F4F1EA',
    'dark_ink': '#16202A',
    'muted': '#B5C0CA',
    'muted_dark': '#4A5968',
    'gold': '#E0A938',
    'gold_on_light': '#B87D14',
    'teal': '#2A8C82',
    'teal_bright': '#47B5A9',
    'teal_on_light': '#1F6E66',
    'cobalt': '#2A8C82',
    'cobalt_soft': '#E0A938',
    'gain': '#2A8C82',
    'gain_bg': '#174E49',
    'loss': '#E06C65',
    'loss_on_light': '#B42318',
    'loss_bg': '#6E2626',
    'amber': '#E0A938',
}


def surface_tokens(surface: str = 'dark') -> dict[str, str]:
    """Return high-contrast text, number, and accent colors for a dark or light surface."""
    if surface == 'light':
        return {
            'bg': PALETTE['parchment'],
            'bg_alt': PALETTE['parchment_alt'],
            'border': PALETTE['parchment_border'],
            'text': PALETTE['dark_ink'],
            'muted': PALETTE['muted_dark'],
            'number': PALETTE['gold_on_light'],
            'accent': PALETTE['teal_on_light'],
            'gain': PALETTE['teal_on_light'],
            'loss': PALETTE['loss_on_light'],
        }
    return {
        'bg': PALETTE['surface'],
        'bg_alt': PALETTE['surface_alt'],
        'border': PALETTE['border'],
        'text': PALETTE['ink'],
        'muted': PALETTE['muted'],
        'number': PALETTE['gold'],
        'accent': PALETTE['teal_bright'],
        'gain': PALETTE['teal_bright'],
        'loss': PALETTE['loss'],
    }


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
)

DEFAULT_MONO_FONTS = (
    'C:/Windows/Fonts/consolab.ttf',
    'C:/Windows/Fonts/consola.ttf',
    '/usr/share/fonts/truetype/liberation2/LiberationMono-Bold.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf',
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


@lru_cache(maxsize=128)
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
    return ImageFont.load_default(size=size)


def load_sans_font(theme_cfg: dict | None, size: int):
    """Load the primary editorial sans-serif font."""
    candidates = tuple((theme_cfg or {}).get('visuals', {}).get('font_candidates', ())) + DEFAULT_SANS_FONTS
    return _cached_font(candidates, size)


def load_mono_font(theme_cfg: dict | None, size: int):
    """Load the tabular monospace font for prices, equations, and receipts."""
    candidates = tuple((theme_cfg or {}).get('visuals', {}).get('mono_font_candidates', ())) + DEFAULT_MONO_FONTS
    return _cached_font(candidates, size)


def fit_font(draw, theme_cfg: dict | None, text: str, size: int, max_width: float, *, mono: bool = False):
    """Shrink font size cleanly until text fits within max_width."""
    loader = load_mono_font if mono else load_sans_font
    while size > 14 and draw.textlength(text, font=loader(theme_cfg, size)) > max_width:
        size -= 2
    return loader(theme_cfg, size)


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


def draw_editorial_plate(draw, box: tuple[int, int, int, int], *, surface: str = 'dark',
                         radius: int = 18, accent_bar: str | None = None,
                         accent_side: str = 'top') -> dict[str, str]:
    """Draw a layered editorial plate with soft drop shadow, crisp border, and surface-adaptive tokens."""
    x0, y0, x1, y1 = box
    tokens = surface_tokens(surface)
    # Soft multi-step drop shadow
    for spread, offset_y, shade in ((10, 10, '#0B1117'), (5, 5, '#0D151D')):
        draw.rounded_rectangle((x0 - spread // 3, y0 + offset_y, x1 + spread // 3, y1 + offset_y),
                               radius=radius + 2, fill=shade)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=radius,
                           fill=tokens['bg'], outline=tokens['border'], width=2)
    if accent_bar:
        if accent_side == 'left':
            draw.rounded_rectangle((x0, y0 + 12, x0 + 8, y1 - 12), radius=4, fill=accent_bar)
        else:
            draw.rounded_rectangle((x0 + 16, y0, x1 - 16, y0 + 6), radius=3, fill=accent_bar)
    return tokens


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
