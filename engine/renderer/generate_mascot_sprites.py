from pathlib import Path
from PIL import Image, ImageDraw

OUT_DIR = Path("config/themes/money_psychology/assets/mascot")
SIZE = (560, 760)
INK = (30, 30, 30, 255)
TIE = (37, 99, 235, 255)
SHIRT = (255, 255, 255, 255)
STRESS = (230, 57, 70, 255)
TRANSPARENT = (0, 0, 0, 0)


def _smooth_curve(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]], width: int = 12, fill=INK, steps: int = 24):
    if len(pts) < 2:
        return
    sampled: list[tuple[float, float]] = []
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
    for idx in range(len(sampled) - 1):
        x1, y1 = sampled[idx]
        x2, y2 = sampled[idx + 1]
        draw.line([(x1, y1), (x2, y2)], fill=fill, width=width)
        r = width / 2.0
        draw.ellipse([(x1 - r, y1 - r), (x1 + r, y1 + r)], fill=fill)
    ex, ey = sampled[-1]
    r = width / 2.0
    draw.ellipse([(ex - r, ey - r), (ex + r, ey + r)], fill=fill)


def _draw_head_and_tie(draw: ImageDraw.ImageDraw, pose: str, cx: int = 280, cy: int = 185):
    head_r = 88
    draw.ellipse([(cx - head_r, cy - head_r), (cx + head_r, cy + head_r)], fill=SHIRT, outline=INK, width=10)

    # Round glasses
    eye_y = cy - 6
    if pose == "thinking_tap1" or pose == "thinking_tap2":
        eye_y = cy - 16
    for gx in (cx - 38, cx + 38):
        draw.ellipse([(gx - 28, eye_y - 24), (gx + 28, eye_y + 24)], outline=INK, width=6)
        draw.ellipse([(gx - 7, eye_y - 7), (gx + 7, eye_y + 7)], fill=INK)
    draw.line([(cx - 10, eye_y), (cx + 10, eye_y)], fill=INK, width=5)

    # Mouth & eyebrows
    if pose == "storm_stressed":
        draw.arc([(cx - 28, cy + 32), (cx + 28, cy + 68)], start=180, end=360, fill=INK, width=6)
        draw.line([(cx - 60, eye_y - 34), (cx - 14, eye_y - 24)], fill=INK, width=6)
        draw.line([(cx + 14, eye_y - 24), (cx + 60, eye_y - 34)], fill=INK, width=6)
        # Sweat drop
        draw.polygon([(cx + 98, cy - 30), (cx + 86, cy), (cx + 110, cy)], fill=TIE)
        draw.ellipse([(cx + 86, cy - 10), (cx + 110, cy + 14)], fill=TIE)
    elif pose in ("thinking_tap1", "thinking_tap2"):
        draw.line([(cx - 18, cy + 44), (cx + 16, cy + 40)], fill=INK, width=6)
    else:
        draw.arc([(cx - 26, cy + 18), (cx + 26, cy + 54)], start=10, end=170, fill=INK, width=6)

    # Collar & signature cobalt-blue tie
    neck_y = cy + head_r
    draw.polygon([(cx - 32, neck_y), (cx, neck_y + 26), (cx + 32, neck_y)], fill=SHIRT, outline=INK)
    tie_pts = [(cx - 14, neck_y + 14), (cx + 14, neck_y + 14), (cx + 22, neck_y + 110), (cx, neck_y + 136), (cx - 22, neck_y + 110)]
    draw.polygon(tie_pts, fill=TIE, outline=INK)

    # Torso & curved legs
    torso_top = neck_y + 6
    torso_bot = neck_y + 150
    _smooth_curve(draw, [(cx, torso_top), (cx - 4, (torso_top + torso_bot) / 2), (cx, torso_bot)], width=14, fill=INK)

    hip_y = torso_bot
    knee_y = hip_y + 115
    foot_y = hip_y + 235
    _smooth_curve(draw, [(cx, hip_y), (cx - 38, knee_y), (cx - 46, foot_y)], width=13, fill=INK)
    _smooth_curve(draw, [(cx, hip_y), (cx + 38, knee_y), (cx + 46, foot_y)], width=13, fill=INK)

    # Arms by pose
    sh_y = torso_top + 16
    if pose == "thinking_tap1":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 75, sh_y + 70), (cx + 18, cy + 52)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 75, sh_y + 95), (cx + 55, sh_y + 165)], width=12, fill=INK)
    elif pose == "thinking_tap2":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 72, sh_y + 66), (cx + 14, cy + 46)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 75, sh_y + 95), (cx + 55, sh_y + 165)], width=12, fill=INK)
    elif pose == "storm_stressed":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 88, sh_y + 35), (cx - 72, cy - 20)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 88, sh_y + 35), (cx + 72, cy - 20)], width=12, fill=INK)
    elif pose == "explaining_b":
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 95, sh_y + 20), (cx - 125, sh_y - 45)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 95, sh_y + 45), (cx + 125, sh_y + 10)], width=12, fill=INK)
    else:
        _smooth_curve(draw, [(cx - 8, sh_y), (cx - 92, sh_y + 55), (cx - 115, sh_y + 15)], width=12, fill=INK)
        _smooth_curve(draw, [(cx + 8, sh_y), (cx + 92, sh_y + 55), (cx + 115, sh_y + 110)], width=12, fill=INK)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    poses = ["neutral", "storm_stressed", "thinking_tap1", "thinking_tap2", "explaining_a", "explaining_b"]
    for pose in poses:
        img = Image.new("RGBA", SIZE, TRANSPARENT)
        draw = ImageDraw.Draw(img)
        _draw_head_and_tie(draw, pose=pose)
        img.save(OUT_DIR / f"{pose}.png")
    print(f"Generated {len(poses)} Finley sprites in {OUT_DIR}")


if __name__ == "__main__":
    main()
