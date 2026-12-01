from pathlib import Path

path = Path("engine/renderer/compositor.py")
text = path.read_text(encoding="utf-8")

old_caption = """def _draw_lower_third_caption(draw, text, font, w, max_width, ink_hex):
    if not text:
        return
    words = text.split()
    lines = []
    current = ''
    for word in words:
        trial = f'{current} {word}'.strip()
        bbox = draw.textbbox((0, 0), trial, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    lines = lines[:2]
    line_h = 62
    y_cursor = 1535
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        lx = (w - lw) // 2
        draw.text((lx + 2, y_cursor + 2), line, font=font, fill='#FFFFFF')
        draw.text((lx, y_cursor), line, font=font, fill=ink_hex)
        y_cursor += line_h"""

new_caption = """def _draw_lower_third_caption(draw, text, font, w, max_width, ink_hex):
    if not text:
        return
    words = text.split()
    lines = []
    current = ''
    for word in words:
        trial = f'{current} {word}'.strip()
        bbox = draw.textbbox((0, 0), trial, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    lines = lines[:2]
    line_h = 72
    y_cursor = 1430
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        lx = (w - lw) // 2
        draw.text(
            (lx, y_cursor),
            line,
            font=font,
            fill='#FFFFFF',
            stroke_width=6,
            stroke_fill='#0F172A',
        )
        y_cursor += line_h"""

if old_caption not in text:
    raise RuntimeError("Could not find _draw_lower_third_caption in compositor.py")

text = text.replace(old_caption, new_caption, 1).replace(
    "caption_font = _load_font(theme_cfg, 48)",
    "caption_font = _load_font(theme_cfg, 58)",
    1,
)
path.write_text(text, encoding="utf-8")
print("Updated caption styling to crisp white stroked text at y=1430.")
