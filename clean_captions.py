from pathlib import Path

path = Path("engine/renderer/compositor.py")
text = path.read_text(encoding="utf-8")

old_func = """def _draw_lower_third_caption(draw, text, font, w, max_width, ink_hex):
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
    y_top = 1525
    block_h = len(lines) * line_h + 24
    card_x1 = (w - max_width) // 2 - 22
    card_x2 = (w + max_width) // 2 + 22
    draw.rounded_rectangle([(card_x1 + 4, y_top - 6), (card_x2 + 4, y_top + block_h + 4)], radius=22, fill='#0F172A')
    draw.rounded_rectangle([(card_x1, y_top - 10), (card_x2, y_top + block_h)], radius=22, fill='#FFFFFF', outline='#CBD5E1', width=3)
    y_cursor = y_top + 2
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        draw.text(((w - lw) // 2, y_cursor), line, font=font, fill=ink_hex)
        y_cursor += line_h"""

new_func = """def _draw_lower_third_caption(draw, text, font, w, max_width, ink_hex):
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

if old_func not in text:
    raise RuntimeError("Could not locate _draw_lower_third_caption in engine/renderer/compositor.py")

path.write_text(text.replace(old_func, new_func, 1), encoding="utf-8")
print("Removed caption card outline from engine/renderer/compositor.py")
