from pathlib import Path
from PIL import Image, ImageDraw

OUT_DIR = Path('config/themes/money_psychology/assets/mascot')
SIZE = (560, 760)
INK = (30, 30, 30, 255)
TIE = (37, 99, 235, 255)
TIE_SHADE = (29, 78, 216, 255)
HEAD_FILL = (250, 247, 240, 255)
SHIRT = (255, 255, 255, 255)
SMART_GREEN = (42, 157, 143, 255)
TRANSPARENT = (0, 0, 0, 0)


def _smooth_curve(draw, pts, width=13, fill=INK, steps=24):
    if len(pts) < 2:
        return
    sampled = []
    for i in range(len(pts) - 1):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(len(pts) - 1, i + 2)]
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            sampled.append((x, y))
    sampled.append(pts[-1])
    r = width / 2.0
    for idx in range(len(sampled) - 1):
        x1, y1 = sampled[idx]
        x2, y2 = sampled[idx + 1]
        draw.line([(x1, y1), (x2, y2)], fill=fill, width=width)
        draw.ellipse([(x1 - r, y1 - r), (x1 + r, y1 + r)], fill=fill)
    ex, ey = sampled[-1]
    draw.ellipse([(ex - r, ey - r), (ex + r, ey + r)], fill=fill)


def _draw_finley(draw, pose, cx=280, cy=175):
    neck_y = cy + 86
    hip_y = neck_y + 148
    knee_y = hip_y + 115
    foot_y = hip_y + 235
    _smooth_curve(draw, [(cx, neck_y + 8), (cx - 3, (neck_y + hip_y) / 2), (cx, hip_y)], width=15, fill=INK)
    _smooth_curve(draw, [(cx, hip_y), (cx - 36, knee_y), (cx - 44, foot_y)], width=14, fill=INK)
    _smooth_curve(draw, [(cx, hip_y), (cx + 36, knee_y), (cx + 44, foot_y)], width=14, fill=INK)
    sh_y = neck_y + 22
    if pose == 'thinking':
        _smooth_curve(draw, [(cx - 6, sh_y), (cx - 68, sh_y + 68), (cx + 12, cy + 54)], width=13, fill=INK)
        _smooth_curve(draw, [(cx + 6, sh_y), (cx + 76, sh_y + 92), (cx + 52, sh_y + 165)], width=13, fill=INK)
    elif pose == 'explaining':
        _smooth_curve(draw, [(cx - 6, sh_y), (cx - 105, sh_y + 12), (cx - 145, sh_y - 38)], width=13, fill=INK)
        _smooth_curve(draw, [(cx + 6, sh_y), (cx + 105, sh_y + 12), (cx + 145, sh_y - 38)], width=13, fill=INK)
    elif pose == 'stressed':
        _smooth_curve(draw, [(cx - 6, sh_y), (cx - 86, sh_y + 25), (cx - 72, cy - 18)], width=13, fill=INK)
        _smooth_curve(draw, [(cx + 6, sh_y), (cx + 86, sh_y + 25), (cx + 72, cy - 18)], width=13, fill=INK)
    elif pose == 'confident':
        _smooth_curve(draw, [(cx - 6, sh_y), (cx - 82, sh_y + 72), (cx - 48, sh_y + 115)], width=13, fill=INK)
        _smooth_curve(draw, [(cx + 6, sh_y), (cx + 85, sh_y + 10), (cx + 112, sh_y - 65)], width=13, fill=INK)
        draw.line([(cx + 112, sh_y - 65), (cx + 155, sh_y - 125)], fill=SMART_GREEN, width=8)
        draw.polygon([(cx + 155, sh_y - 140), (cx + 132, sh_y - 126), (cx + 158, sh_y - 112)], fill=SMART_GREEN)
    elif pose == 'pointing_a':
        _smooth_curve(draw, [(cx - 6, sh_y), (cx - 110, sh_y + 30), (cx - 165, sh_y + 22)], width=13, fill=INK)
        _smooth_curve(draw, [(cx + 6, sh_y), (cx + 76, sh_y + 88), (cx + 58, sh_y + 158)], width=13, fill=INK)
    elif pose == 'pointing_b':
        _smooth_curve(draw, [(cx - 6, sh_y), (cx - 76, sh_y + 88), (cx - 58, sh_y + 158)], width=13, fill=INK)
        _smooth_curve(draw, [(cx + 6, sh_y), (cx + 110, sh_y + 30), (cx + 165, sh_y + 22)], width=13, fill=INK)
    else:
        _smooth_curve(draw, [(cx - 6, sh_y), (cx - 62, sh_y + 74), (cx - 12, sh_y + 108)], width=13, fill=INK)
        _smooth_curve(draw, [(cx + 6, sh_y), (cx + 62, sh_y + 74), (cx + 12, sh_y + 108)], width=13, fill=INK)
    draw.polygon([(cx - 34, neck_y - 2), (cx, neck_y + 28), (cx + 34, neck_y - 2)], fill=SHIRT, outline=INK)
    draw.polygon([(cx - 12, neck_y + 8), (cx + 12, neck_y + 8), (cx + 8, neck_y + 24), (cx - 8, neck_y + 24)], fill=TIE_SHADE, outline=INK)
    draw.polygon([(cx - 8, neck_y + 24), (cx + 8, neck_y + 24), (cx + 22, neck_y + 112), (cx, neck_y + 138), (cx - 22, neck_y + 112)], fill=TIE, outline=INK)
    head_r = 86
    draw.ellipse([(cx - head_r, cy - head_r), (cx + head_r, cy + head_r)], fill=HEAD_FILL, outline=INK, width=10)
    eye_y = cy - 12 if pose == 'thinking' else cy - 5
    for gx in (cx - 38, cx + 38):
        draw.ellipse([(gx - 27, eye_y - 24), (gx + 27, eye_y + 24)], fill=SHIRT, outline=INK, width=6)
        draw.ellipse([(gx - 7, eye_y - 7), (gx + 7, eye_y + 7)], fill=INK)
    draw.line([(cx - 11, eye_y), (cx + 11, eye_y)], fill=INK, width=5)
    if pose == 'stressed':
        draw.arc([(cx - 28, cy + 34), (cx + 28, cy + 68)], start=180, end=360, fill=INK, width=6)
        draw.line([(cx - 60, eye_y - 34), (cx - 14, eye_y - 24)], fill=INK, width=6)
        draw.line([(cx + 14, eye_y - 24), (cx + 60, eye_y - 34)], fill=INK, width=6)
        draw.polygon([(cx + 96, cy - 28), (cx + 84, cy + 2), (cx + 108, cy + 2)], fill=TIE)
        draw.ellipse([(cx + 84, cy - 8), (cx + 108, cy + 16)], fill=TIE)
    elif pose == 'thinking':
        draw.line([(cx - 16, cy + 44), (cx + 14, cy + 40)], fill=INK, width=6)
    elif pose == 'confident':
        draw.arc([(cx - 30, cy + 16), (cx + 30, cy + 56)], start=10, end=170, fill=INK, width=7)
        draw.line([(cx - 58, eye_y - 32), (cx - 14, eye_y - 24)], fill=INK, width=6)
        draw.line([(cx + 14, eye_y - 22), (cx + 58, eye_y - 36)], fill=INK, width=6)
    else:
        draw.arc([(cx - 26, cy + 18), (cx + 26, cy + 54)], start=10, end=170, fill=INK, width=6)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    poses = ['neutral', 'thinking', 'explaining', 'stressed', 'confident', 'pointing_a', 'pointing_b']
    for pose in poses:
        img = Image.new('RGBA', SIZE, TRANSPARENT)
        _draw_finley(ImageDraw.Draw(img), pose=pose)
        img.save(OUT_DIR / f'{pose}.png')
    print(f'Generated {len(poses)} Finley sprites in {OUT_DIR}')


if __name__ == '__main__':
    main()
