"""Procedural set dressing for landscape episodes in dark editorial slate."""
import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

CREAM = '#F4F1EA'
INK = '#16202A'
SLATE_EDGE = '#324556'


@lru_cache(None)
def font(size):
    for cand in (
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    ):
        try:
            return ImageFont.truetype(cand, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def bottle(canvas, x, base, size, scale=1):
    w, h = round(size * .48), size
    top = base - h
    shadow = Image.new('RGBA', canvas.size)
    ImageDraw.Draw(shadow).ellipse((x - w * .35, base - 5, x + w * 1.7, base + 11), fill=(0, 0, 0, 110))
    blurred = shadow.filter(ImageFilter.GaussianBlur(5 * scale))
    canvas.paste(blurred, mask=blurred.getchannel('A'))
    d = ImageDraw.Draw(canvas)
    mask = Image.new('L', (w, h))
    ImageDraw.Draw(mask).rounded_rectangle((0, 18 * scale, w - 1, h - 1), radius=w // 4, fill=255)
    glass = Image.new('RGB', (w, h))
    g = ImageDraw.Draw(glass)
    for j in range(w):
        light = math.sin(math.pi * j / w) ** .65
        glint = math.exp(-((j / w - .24) / .06) ** 2)
        g.line((j, 0, j, h), fill=(
            round(58 + 78 * light + 42 * glint),
            round(48 + 56 * light + 40 * glint),
            round(38 + 30 * light + 36 * glint),
        ))
    canvas.paste(glass, (x, top), mask)
    d.rounded_rectangle((x + w * .32, top + 5 * scale, x + w * .68, top + 22 * scale), 3 * scale, fill='#334155')
    d.line((x + w * .5, top + 8 * scale, x + w * .5, top - 3 * scale, x + w * .85, top - 3 * scale),
           fill='#94A3B8', width=5 * scale)
    d.rectangle((x + 4 * scale, top + h * .48, x + w - 4 * scale, top + h * .81), fill=CREAM)
    d.text((x + w / 2, top + h * .65), 'SOAP', font=font(max(10, w // 4)), anchor='mm', fill=INK)


@lru_cache(4)
def set_art(i, output_scale=1):
    """Rasterize dark editorial slate landscape scenery with crisp architectural depth."""
    k = output_scale * 2
    width, height = 640 * k, 360 * k
    im = Image.new('RGB', (width, height))
    d = ImageDraw.Draw(im)

    def coords(*values):
        return tuple(v * k for v in values)

    def polygon(points, color):
        d.polygon([coords(x, y) for x, y in points], fill=color)

    kitchen = i in (6, 7, 9, 11)
    dark = i in (0, 5, 8, 10)
    a, b = ((18, 26, 35), (26, 38, 50)) if dark else ((22, 32, 42), (30, 44, 58))
    for y in range(height):
        d.line((0, y, width, y), fill=tuple(round(v + (u - v) * y / height) for v, u in zip(a, b)))

    if kitchen:
        for x in range(0, 641, 64):
            d.line(coords(x, 0, x, 234), fill='#233140', width=k)
        for y in range(10, 235, 42):
            d.line(coords(0, y, 640, y), fill='#233140', width=k)
        d.arc(coords(460, 102, 530, 193), 180, 360, fill='#42586E', width=10 * k)
        d.rectangle(coords(520, 146, 530, 228), fill='#42586E')
    elif not dark:
        for x in range(30, 640, 119):
            polygon([(x, 0), (x + 72, 0), (x - 26, 203), (x - 103, 203)], '#1C2834')

    polygon([(0, 237), (640, 215), (640, 360), (0, 360)], '#1A2531' if dark else '#1E2B38')
    d.line(coords(0, 237, 640, 215), fill=SLATE_EDGE, width=2 * k)

    if i in (0, 1, 2, 3, 6, 7, 9, 11):
        bottle(im, 480 * k, 266 * k, (132 if kitchen else 115) * k, k)
        if not kitchen:
            polygon([(379, 183), (427, 162), (465, 180), (419, 202)], '#A88258')
            polygon([(379, 183), (419, 202), (419, 256), (379, 234)], '#85633F')
            polygon([(419, 202), (465, 180), (465, 234), (419, 256)], '#63492E')
    return im.resize((640 * output_scale, 360 * output_scale), Image.Resampling.LANCZOS)
