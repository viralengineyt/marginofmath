import math
from PIL import Image, ImageDraw

INK = (28, 28, 30, 255)
SHIRT = (255, 255, 255, 255)
HEAD_FILL = (252, 250, 245, 255)
TIE = (37, 99, 235, 255)
TIE_DARK = (29, 78, 216, 255)
SMART_GREEN = (42, 157, 143, 255)
TRAP_RED = (220, 38, 38, 255)
SWEAT_BLUE = (56, 189, 248, 255)

POSE_PARAMS: dict[str, dict] = {
    'neutral': {'lean': 0.0, 'knee': 0.0, 'head_tilt': 0.0, 'look': 0.0, 'brow': 'calm', 'mouth': 'smile', 'l_elbow': (-62, 52), 'l_hand': (-14, 78), 'l_grip': 'clasped', 'r_elbow': (62, 52), 'r_hand': (14, 78), 'r_grip': 'clasped', 'prop': None},
    'thinking': {'lean': -3.0, 'knee': 4.0, 'head_tilt': -6.0, 'look': 10.0, 'brow': 'curious', 'mouth': 'hmm', 'l_elbow': (-64, 58), 'l_hand': (-24, 96), 'l_grip': 'fist', 'r_elbow': (68, 24), 'r_hand': (24, -44), 'r_grip': 'chin_tap', 'prop': 'question'},
    'stressed': {'lean': 2.0, 'knee': 22.0, 'head_tilt': 4.0, 'look': 0.0, 'brow': 'stressed', 'mouth': 'frown', 'l_elbow': (-96, -24), 'l_hand': (-76, -118), 'l_grip': 'head_hold', 'r_elbow': (96, -24), 'r_hand': (76, -118), 'r_grip': 'head_hold', 'prop': 'trap'},
    'confident': {'lean': -2.0, 'knee': 0.0, 'head_tilt': -3.0, 'look': 4.0, 'brow': 'smirk', 'mouth': 'smirk', 'l_elbow': (-86, 36), 'l_hand': (-44, 86), 'l_grip': 'fist', 'r_elbow': (82, 8), 'r_hand': (108, -74), 'r_grip': 'point_up', 'prop': 'smart_arrow'},
    'pointing_a': {'lean': -4.0, 'knee': 4.0, 'head_tilt': -2.0, 'look': -10.0, 'brow': 'calm', 'mouth': 'smile', 'l_elbow': (-96, 12), 'l_hand': (-168, 4), 'l_grip': 'point_left', 'r_elbow': (36, 44), 'r_hand': (-48, 26), 'r_grip': 'point_left', 'prop': None},
    'pointing_b': {'lean': 4.0, 'knee': 4.0, 'head_tilt': 2.0, 'look': 10.0, 'brow': 'calm', 'mouth': 'smile', 'l_elbow': (-78, 42), 'l_hand': (-42, 86), 'l_grip': 'fist', 'r_elbow': (96, 12), 'r_hand': (168, 4), 'r_grip': 'point_right', 'prop': None},
    'explaining_1': {'lean': 0.0, 'knee': 2.0, 'head_tilt': 2.0, 'look': 2.0, 'brow': 'open', 'mouth': 'talk', 'l_elbow': (-98, 18), 'l_hand': (-152, -32), 'l_grip': 'open_left', 'r_elbow': (98, 18), 'r_hand': (152, -32), 'r_grip': 'open_right', 'prop': None},
    'explaining_2': {'lean': 3.0, 'knee': 4.0, 'head_tilt': 4.0, 'look': 8.0, 'brow': 'open', 'mouth': 'talk', 'l_elbow': (-76, 48), 'l_hand': (-40, 88), 'l_grip': 'fist', 'r_elbow': (102, 4), 'r_hand': (168, -24), 'r_grip': 'point_right', 'prop': None},
    'explaining_3': {'lean': -3.0, 'knee': 4.0, 'head_tilt': -4.0, 'look': -8.0, 'brow': 'open', 'mouth': 'talk', 'l_elbow': (-102, 4), 'l_hand': (-168, -24), 'l_grip': 'point_left', 'r_elbow': (76, 48), 'r_hand': (40, 88), 'r_grip': 'fist', 'prop': None},
    'explaining_4': {'lean': 1.5, 'knee': 0.0, 'head_tilt': 3.0, 'look': 3.0, 'brow': 'smirk', 'mouth': 'talk', 'l_elbow': (-80, 44), 'l_hand': (-42, 86), 'l_grip': 'fist', 'r_elbow': (86, -6), 'r_hand': (116, -86), 'r_grip': 'point_up', 'prop': None},
    'explaining_5': {'lean': 0.0, 'knee': 6.0, 'head_tilt': -2.0, 'look': 0.0, 'brow': 'open', 'mouth': 'talk', 'l_elbow': (-94, 4), 'l_hand': (-126, -72), 'l_grip': 'open_left', 'r_elbow': (94, 4), 'r_hand': (126, -72), 'r_grip': 'open_right', 'prop': None},
    'explaining_6': {'lean': -2.5, 'knee': 3.0, 'head_tilt': -5.0, 'look': 7.0, 'brow': 'curious', 'mouth': 'talk', 'l_elbow': (-66, 56), 'l_hand': (-22, 92), 'l_grip': 'fist', 'r_elbow': (66, 22), 'r_hand': (24, -44), 'r_grip': 'chin_tap', 'prop': None},
    'explaining_7': {'lean': 2.0, 'knee': 8.0, 'head_tilt': 5.0, 'look': -3.0, 'brow': 'curious', 'mouth': 'talk', 'l_elbow': (-96, 32), 'l_hand': (-144, 14), 'l_grip': 'open_left', 'r_elbow': (96, 32), 'r_hand': (144, 14), 'r_grip': 'open_right', 'prop': None},
    'explaining_8': {'lean': 3.5, 'knee': 0.0, 'head_tilt': 4.0, 'look': 6.0, 'brow': 'smirk', 'mouth': 'talk', 'l_elbow': (-78, 46), 'l_hand': (-38, 88), 'l_grip': 'fist', 'r_elbow': (92, -16), 'r_hand': (152, -96), 'r_grip': 'point_up', 'prop': 'smart_arrow'},
    'explaining_9': {'lean': -2.0, 'knee': 10.0, 'head_tilt': -3.0, 'look': 5.0, 'brow': 'stressed', 'mouth': 'talk', 'l_elbow': (-76, 48), 'l_hand': (-38, 88), 'l_grip': 'fist', 'r_elbow': (92, 34), 'r_hand': (150, 86), 'r_grip': 'open_right', 'prop': None},
    'explaining_10': {'lean': 0.0, 'knee': 0.0, 'head_tilt': 0.0, 'look': 0.0, 'brow': 'calm', 'mouth': 'talk', 'l_elbow': (-76, 42), 'l_hand': (-32, 74), 'l_grip': 'open_left', 'r_elbow': (76, 42), 'r_hand': (32, 74), 'r_grip': 'open_right', 'prop': None},
}


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp_pt(p1: tuple[float, float], p2: tuple[float, float], t: float) -> tuple[float, float]:
    return (_lerp(p1[0], p2[0], t), _lerp(p1[1], p2[1], t))


def blend_pose_params(pose_a: str, pose_b: str, blend_t: float) -> dict:
    pa = POSE_PARAMS.get(pose_a, POSE_PARAMS['neutral'])
    pb = POSE_PARAMS.get(pose_b, pa)
    t = max(0.0, min(1.0, blend_t))
    ease = t * t * (3.0 - 2.0 * t)
    active = pb if ease >= 0.5 else pa
    return {
        'lean': _lerp(pa['lean'], pb['lean'], ease),
        'knee': _lerp(pa['knee'], pb['knee'], ease),
        'head_tilt': _lerp(pa['head_tilt'], pb['head_tilt'], ease),
        'look': _lerp(pa['look'], pb['look'], ease),
        'brow': active['brow'],
        'mouth': active['mouth'],
        'l_elbow': _lerp_pt(pa['l_elbow'], pb['l_elbow'], ease),
        'l_hand': _lerp_pt(pa['l_hand'], pb['l_hand'], ease),
        'l_grip': active['l_grip'],
        'r_elbow': _lerp_pt(pa['r_elbow'], pb['r_elbow'], ease),
        'r_hand': _lerp_pt(pa['r_hand'], pb['r_hand'], ease),
        'r_grip': active['r_grip'],
        'prop': active['prop'],
    }


def _stroke_curve(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]], width: int = 14, fill=INK, steps: int = 20) -> None:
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
    r = width / 2.0
    for idx in range(len(sampled) - 1):
        x1, y1 = sampled[idx]
        x2, y2 = sampled[idx + 1]
        draw.line([(x1, y1), (x2, y2)], fill=fill, width=width)
        draw.ellipse([(x1 - r, y1 - r), (x1 + r, y1 + r)], fill=fill)
    ex, ey = sampled[-1]
    draw.ellipse([(ex - r, ey - r), (ex + r, ey + r)], fill=fill)


def _draw_shoe(draw: ImageDraw.ImageDraw, ankle_x: float, ankle_y: float, facing: int = 1) -> None:
    # Solid rounded cartoon shoe matching Finley's reference sheet
    if facing >= 0:
        box = [(ankle_x - 12, ankle_y - 10), (ankle_x + 36, ankle_y + 14)]
    else:
        box = [(ankle_x - 36, ankle_y - 10), (ankle_x + 12, ankle_y + 14)]
    draw.rounded_rectangle(box, radius=11, fill=INK, outline=INK, width=2)


def _draw_cartoon_hand(draw: ImageDraw.ImageDraw, hx: float, hy: float, grip: str) -> None:
    # Expressive white-gloved cartoon hands with clear fingers matching reference sheet
    if grip == 'clasped':
        draw.ellipse([(hx - 20, hy - 14), (hx + 20, hy + 14)], fill=SHIRT, outline=INK, width=4)
        draw.line([(hx - 8, hy - 6), (hx + 8, hy - 2)], fill=INK, width=3)
        draw.line([(hx - 8, hy + 4), (hx + 8, hy + 6)], fill=INK, width=3)
    elif grip == 'point_right':
        draw.ellipse([(hx - 14, hy - 12), (hx + 12, hy + 12)], fill=SHIRT, outline=INK, width=4)
        draw.rounded_rectangle([(hx + 4, hy - 9), (hx + 34, hy + 1)], radius=5, fill=SHIRT, outline=INK, width=4)
        draw.rounded_rectangle([(hx - 4, hy - 20), (hx + 6, hy - 6)], radius=4, fill=SHIRT, outline=INK, width=3)
    elif grip == 'point_left':
        draw.ellipse([(hx - 12, hy - 12), (hx + 14, hy + 12)], fill=SHIRT, outline=INK, width=4)
        draw.rounded_rectangle([(hx - 34, hy - 9), (hx - 4, hy + 1)], radius=5, fill=SHIRT, outline=INK, width=4)
        draw.rounded_rectangle([(hx - 6, hy - 20), (hx + 4, hy - 6)], radius=4, fill=SHIRT, outline=INK, width=3)
    elif grip == 'point_up':
        draw.ellipse([(hx - 13, hy - 12), (hx + 13, hy + 13)], fill=SHIRT, outline=INK, width=4)
        draw.rounded_rectangle([(hx - 6, hy - 34), (hx + 5, hy - 4)], radius=5, fill=SHIRT, outline=INK, width=4)
    elif grip == 'open_right':
        draw.ellipse([(hx - 14, hy - 13), (hx + 14, hy + 13)], fill=SHIRT, outline=INK, width=4)
        for ang in (-38, -12, 14, 38):
            rad = math.radians(ang)
            fx, fy = hx + math.cos(rad) * 26, hy + math.sin(rad) * 26
            draw.line([(hx + math.cos(rad) * 10, hy + math.sin(rad) * 10), (fx, fy)], fill=INK, width=5)
    elif grip == 'open_left':
        draw.ellipse([(hx - 14, hy - 13), (hx + 14, hy + 13)], fill=SHIRT, outline=INK, width=4)
        for ang in (142, 168, 194, 218):
            rad = math.radians(ang)
            fx, fy = hx + math.cos(rad) * 26, hy + math.sin(rad) * 26
            draw.line([(hx + math.cos(rad) * 10, hy + math.sin(rad) * 10), (fx, fy)], fill=INK, width=5)
    elif grip == 'chin_tap':
        draw.ellipse([(hx - 13, hy - 12), (hx + 13, hy + 12)], fill=SHIRT, outline=INK, width=4)
        draw.rounded_rectangle([(hx - 16, hy - 30), (hx - 5, hy - 4)], radius=5, fill=SHIRT, outline=INK, width=4)
    elif grip == 'head_hold':
        draw.ellipse([(hx - 13, hy - 15), (hx + 13, hy + 15)], fill=SHIRT, outline=INK, width=4)
        draw.line([(hx - 5, hy - 10), (hx - 5, hy + 8)], fill=INK, width=3)
        draw.line([(hx + 4, hy - 10), (hx + 4, hy + 8)], fill=INK, width=3)
    else:
        draw.ellipse([(hx - 14, hy - 13), (hx + 14, hy + 13)], fill=SHIRT, outline=INK, width=4)


def render_finley_rig(
    pose_a: str = 'neutral',
    pose_b: str | None = None,
    blend_t: float = 0.0,
    is_speaking: bool = False,
    frame_idx: int = 0,
    canvas_size: tuple[int, int] = (620, 820),
) -> Image.Image:
    params = blend_pose_params(pose_a, pose_b or pose_a, blend_t)
    img = Image.new('RGBA', canvas_size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    cx = canvas_size[0] // 2 + int(params['lean'] * 1.4)
    knee_drop = params['knee']
    head_cy = 185 + int(knee_drop * 0.45)
    head_cx = cx + int(params['head_tilt'] * 1.1)

    neck_y = head_cy + 86
    torso_top_y = neck_y + 4
    torso_bot_y = torso_top_y + 178
    hip_y = torso_bot_y - 8
    foot_y = 665
    knee_y = (hip_y + foot_y) / 2.0 + knee_drop * 0.4

    # 1. Curved legs + rounded shoes
    l_knee_x = cx - 34 - knee_drop * 0.65
    r_knee_x = cx + 34 + knee_drop * 0.65
    l_foot_x, r_foot_x = cx - 44, cx + 44
    _stroke_curve(draw, [(cx - 24, hip_y), (l_knee_x, knee_y), (l_foot_x, foot_y)], width=14, fill=INK)
    _stroke_curve(draw, [(cx + 24, hip_y), (r_knee_x, knee_y), (r_foot_x, foot_y)], width=14, fill=INK)
    _draw_shoe(draw, l_foot_x, foot_y, facing=-1)
    _draw_shoe(draw, r_foot_x, foot_y, facing=1)

    # 2. Pill-shaped white shirt torso with crisp dark outline
    torso_w = 54
    draw.rounded_rectangle(
        [(cx - torso_w, torso_top_y), (cx + torso_w, torso_bot_y)],
        radius=48,
        fill=SHIRT,
        outline=INK,
        width=7,
    )

    # 3. Pointed collar & cobalt-blue tie worn squarely on the front
    tie_sway = math.sin(frame_idx * 0.25) * 4.0 + params['lean'] * 1.1
    draw.polygon([(cx - 34, torso_top_y + 2), (cx - 10, torso_top_y + 26), (cx, torso_top_y + 8)], fill=SHIRT, outline=INK)
    draw.polygon([(cx + 34, torso_top_y + 2), (cx + 10, torso_top_y + 26), (cx, torso_top_y + 8)], fill=SHIRT, outline=INK)
    draw.polygon([(cx - 11, torso_top_y + 8), (cx + 11, torso_top_y + 8), (cx + 8, torso_top_y + 24), (cx - 8, torso_top_y + 24)], fill=TIE_DARK, outline=INK)
    tie_poly = [
        (cx - 8, torso_top_y + 24),
        (cx + 8, torso_top_y + 24),
        (cx + 21 + tie_sway * 0.7, torso_top_y + 126),
        (cx + tie_sway, torso_top_y + 154),
        (cx - 21 + tie_sway * 0.7, torso_top_y + 126),
    ]
    draw.polygon(tie_poly, fill=TIE, outline=INK)

    # 4. Curved arms + cartoon hands
    sh_y = torso_top_y + 34
    l_sh = (cx - torso_w + 4, sh_y)
    r_sh = (cx + torso_w - 4, sh_y)
    l_el = (cx + params['l_elbow'][0], sh_y + params['l_elbow'][1])
    r_el = (cx + params['r_elbow'][0], sh_y + params['r_elbow'][1])
    l_ha = (cx + params['l_hand'][0], sh_y + params['l_hand'][1])
    r_ha = (cx + params['r_hand'][0], sh_y + params['r_hand'][1])
    _stroke_curve(draw, [l_sh, l_el, l_ha], width=13, fill=INK)
    _stroke_curve(draw, [r_sh, r_el, r_ha], width=13, fill=INK)
    _draw_cartoon_hand(draw, l_ha[0], l_ha[1], params['l_grip'])
    _draw_cartoon_hand(draw, r_ha[0], r_ha[1], params['r_grip'])

    # 5. Large round head, round glasses, eyebrows & speaking mouth
    head_r = 88
    draw.ellipse([(head_cx - head_r, head_cy - head_r), (head_cx + head_r, head_cy + head_r)], fill=HEAD_FILL, outline=INK, width=8)
    look_x = params['look']
    eye_y = head_cy - 10 if params['brow'] == 'curious' else head_cy - 4
    lx_eye = head_cx - 36 + look_x * 0.6
    rx_eye = head_cx + 36 + look_x * 0.6
    for gx in (lx_eye, rx_eye):
        draw.ellipse([(gx - 26, eye_y - 24), (gx + 26, eye_y + 24)], fill=SHIRT, outline=INK, width=5)
        draw.ellipse([(gx - 6 + look_x * 0.35, eye_y - 6), (gx + 6 + look_x * 0.35, eye_y + 6)], fill=INK)
    draw.line([(lx_eye + 26, eye_y), (rx_eye - 26, eye_y)], fill=INK, width=5)

    brow = params['brow']
    if brow == 'stressed':
        draw.line([(lx_eye - 20, eye_y - 34), (lx_eye + 18, eye_y - 25)], fill=INK, width=5)
        draw.line([(rx_eye - 18, eye_y - 25), (rx_eye + 20, eye_y - 34)], fill=INK, width=5)
    elif brow == 'curious':
        draw.arc([(lx_eye - 20, eye_y - 40), (lx_eye + 20, eye_y - 22)], start=190, end=350, fill=INK, width=5)
        draw.arc([(rx_eye - 20, eye_y - 46), (rx_eye + 20, eye_y - 26)], start=190, end=350, fill=INK, width=5)
    elif brow == 'smirk':
        draw.line([(lx_eye - 20, eye_y - 32), (lx_eye + 20, eye_y - 27)], fill=INK, width=5)
        draw.arc([(rx_eye - 20, eye_y - 42), (rx_eye + 20, eye_y - 24)], start=190, end=350, fill=INK, width=5)
    elif brow == 'open':
        draw.arc([(lx_eye - 20, eye_y - 42), (lx_eye + 20, eye_y - 24)], start=190, end=350, fill=INK, width=5)
        draw.arc([(rx_eye - 20, eye_y - 42), (rx_eye + 20, eye_y - 24)], start=190, end=350, fill=INK, width=5)

    mouth = params['mouth']
    m_cx = head_cx + look_x * 0.4
    m_cy = head_cy + 34
    if is_speaking and ((frame_idx // 3) % 2 == 0):
        draw.chord([(m_cx - 22, m_cy - 10), (m_cx + 22, m_cy + 20)], start=0, end=180, fill=(239, 68, 68, 255), outline=INK, width=5)
    elif mouth == 'frown':
        draw.arc([(m_cx - 24, m_cy + 2), (m_cx + 24, m_cy + 28)], start=190, end=350, fill=INK, width=5)
    elif mouth == 'hmm':
        draw.line([(m_cx - 14, m_cy + 8), (m_cx + 14, m_cy + 4)], fill=INK, width=5)
    elif mouth == 'smirk':
        draw.arc([(m_cx - 24, m_cy - 8), (m_cx + 26, m_cy + 18)], start=10, end=165, fill=INK, width=5)
    else:
        draw.arc([(m_cx - 24, m_cy - 8), (m_cx + 24, m_cy + 18)], start=10, end=170, fill=INK, width=5)

    # 6. Signature visual accents from reference sheet (sweat drop, green arrow)
    prop = params['prop']
    if prop == 'trap':
        draw.polygon([(head_cx + 52, head_cy - 48), (head_cx + 42, head_cy - 22), (head_cx + 62, head_cy - 22)], fill=SWEAT_BLUE)
        draw.ellipse([(head_cx + 42, head_cy - 30), (head_cx + 62, head_cy - 12)], fill=SWEAT_BLUE)
    elif prop == 'smart_arrow':
        pts = [(r_ha[0] + 12, r_ha[1] - 10), (r_ha[0] + 38, r_ha[1] - 46), (r_ha[0] + 54, r_ha[1] - 32), (r_ha[0] + 84, r_ha[1] - 78)]
        draw.line(pts, fill=SMART_GREEN, width=8)
        draw.polygon([(r_ha[0] + 92, r_ha[1] - 92), (r_ha[0] + 68, r_ha[1] - 80), (r_ha[0] + 90, r_ha[1] - 64)], fill=SMART_GREEN)

    return img
