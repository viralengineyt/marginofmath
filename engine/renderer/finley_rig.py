import math
from PIL import Image, ImageDraw

INK = '#111827'
SKIN = '#FFFFFF'
TIE_BLUE = '#2563EB'
TIE_DARK = '#1D4ED8'
TRAP_RED = '#EF4444'
SMART_GREEN = '#16A34A'
SWEAT_BLUE = '#38BDF8'


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * max(0.0, min(1.0, t))


def _pose_params(pose_name: str) -> dict:
    p = (pose_name or 'neutral').lower()
    base = {
        'head_dx': 0.0,
        'head_dy': 0.0,
        'gaze_dx': 0.0,
        'gaze_dy': 0.0,
        'side_turn': 0.0,  # -1.0 looks left toward chart, +1.0 looks right
        'mouth': 'smile',  # smile, open, worried, smirk
        'brow': 'calm',    # calm, raised, worried, confident
        'sweat': False,
        'left_hand': (145, 345),
        'right_hand': (275, 345),
        'left_elbow': (120, 295),
        'right_elbow': (300, 295),
        'hip_shift': 0.0,
        'point_dir': 0,    # -1 left, +1 right, 0 none
    }
    if p in ('neutral',):
        base['left_hand'] = (196, 338)
        base['right_hand'] = (224, 338)
        base['left_elbow'] = (152, 300)
        base['right_elbow'] = (268, 300)
    elif p in ('thinking', 'thinking_pause'):
        base['side_turn'] = -0.65
        base['head_dy'] = -6.0
        base['gaze_dx'] = -6.0
        base['gaze_dy'] = -4.0
        base['brow'] = 'raised'
        base['mouth'] = 'smirk'
        base['right_hand'] = (232, 222)  # chin touch
        base['right_elbow'] = (286, 305)
        base['left_hand'] = (178, 355)
        base['left_elbow'] = (146, 305)
    elif p in ('explaining_chart_left', 'chart_left', 'side_left'):
        base['side_turn'] = -0.82
        base['gaze_dx'] = -8.0
        base['mouth'] = 'open'
        base['brow'] = 'raised'
        base['left_hand'] = (78, 225)   # gesturing toward left chart
        base['left_elbow'] = (125, 285)
        base['right_hand'] = (285, 295)
        base['right_elbow'] = (310, 330)
        base['point_dir'] = -1
    elif p in ('explaining_chart_right', 'chart_right', 'side_right'):
        base['side_turn'] = 0.82
        base['gaze_dx'] = 8.0
        base['mouth'] = 'open'
        base['brow'] = 'raised'
        base['right_hand'] = (342, 225) # gesturing toward right visual
        base['right_elbow'] = (295, 285)
        base['left_hand'] = (135, 295)
        base['left_elbow'] = (110, 330)
        base['point_dir'] = 1
    elif p in ('stressed', 'trap_alert'):
        base['mouth'] = 'worried'
        base['brow'] = 'worried'
        base['sweat'] = True
        base['head_dy'] = 8.0
        base['left_hand'] = (145, 132)  # hands on temples/head
        base['right_hand'] = (275, 132)
        base['left_elbow'] = (108, 215)
        base['right_elbow'] = (312, 215)
    elif p in ('confident', 'smart_move'):
        base['mouth'] = 'smirk'
        base['brow'] = 'confident'
        base['hip_shift'] = 8.0
        base['right_hand'] = (292, 330) # hand on hip
        base['right_elbow'] = (326, 295)
        base['left_hand'] = (118, 175)  # raised smart index finger
        base['left_elbow'] = (135, 265)
        base['point_dir'] = -1
    elif p in ('pointing_left', 'loop_a'):
        base['side_turn'] = -0.45
        base['mouth'] = 'smile'
        base['left_hand'] = (72, 255)
        base['left_elbow'] = (128, 285)
        base['right_hand'] = (288, 332)
        base['right_elbow'] = (322, 295)
        base['point_dir'] = -1
    elif p in ('pointing_right', 'loop_b'):
        base['side_turn'] = 0.45
        base['mouth'] = 'smile'
        base['right_hand'] = (348, 255)
        base['right_elbow'] = (292, 285)
        base['left_hand'] = (132, 332)
        base['left_elbow'] = (98, 295)
        base['point_dir'] = 1
    else:
        # Active explaining palms-up pose matching reference sheet
        idx_num = 1
        if '_' in p:
            tail = p.split('_')[-1]
            if tail.isdigit():
                idx_num = int(tail)
        base['mouth'] = 'open'
        base['brow'] = 'raised' if (idx_num % 2 == 1) else 'calm'
        base['side_turn'] = -0.35 if (idx_num % 3 == 0) else (0.35 if (idx_num % 4 == 0) else 0.0)
        base['left_hand'] = (96, 238 - (idx_num % 3) * 14)
        base['right_hand'] = (324, 238 - ((idx_num + 1) % 3) * 14)
        base['left_elbow'] = (126, 296)
        base['right_elbow'] = (294, 296)
    return base


def _blend_params(a: dict, b: dict, t: float) -> dict:
    s = max(0.0, min(1.0, t))
    smooth = s * s * (3.0 - 2.0 * s)
    out = dict(b if smooth >= 0.5 else a)
    for k in ('head_dx', 'head_dy', 'gaze_dx', 'gaze_dy', 'side_turn', 'hip_shift'):
        out[k] = _lerp(float(a[k]), float(b[k]), smooth)
    for pt_k in ('left_hand', 'right_hand', 'left_elbow', 'right_elbow'):
        ax, ay = a[pt_k]
        bx, by = b[pt_k]
        out[pt_k] = (_lerp(ax, bx, smooth), _lerp(ay, by, smooth))
    return out


def render_finley_rig(pose_a: str, pose_b: str, blend_t: float, is_speaking: bool, frame_idx: int) -> Image.Image:
    w, h = 420, 760
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, 'RGBA')

    pa = _pose_params(pose_a)
    pb = _pose_params(pose_b)
    st = _blend_params(pa, pb, blend_t)

    breath = math.sin(frame_idx * 0.16) * 4.0
    talk_bob = math.sin(frame_idx * 0.55) * 4.5 if is_speaking else 0.0
    hip_x = 210.0 + st['hip_shift']
    torso_top_y = 248.0 + breath * 0.4
    torso_bot_y = 435.0 + breath * 0.4

    # Legs & shoes (smooth curved limbs)
    for side, leg_dx in ((-1.0, -34.0), (1.0, 34.0)):
        kx = hip_x + leg_dx * 1.15
        ky = 555.0 + breath * 0.2
        fx = hip_x + leg_dx * 1.25
        fy = 692.0
        draw.line([(hip_x + side * 22, torso_bot_y - 6), (kx, ky), (fx, fy)], fill=INK, width=14)
        shoe_x1 = fx - (34 if side < 0 else 18)
        shoe_x2 = fx + (18 if side < 0 else 34)
        draw.rounded_rectangle([(shoe_x1, fy - 12), (shoe_x2, fy + 14)], radius=10, fill=INK)

    # Torso (white pill/shirt matching reference sheet)
    draw.rounded_rectangle(
        [(hip_x - 46, torso_top_y), (hip_x + 46, torso_bot_y)],
        radius=42,
        fill=SKIN,
        outline=INK,
        width=7,
    )

    # Cobalt-blue tie
    tie_x = hip_x + st['side_turn'] * 8.0
    draw.polygon([(tie_x - 11, torso_top_y + 18), (tie_x + 11, torso_top_y + 18), (tie_x + 6, torso_top_y + 34), (tie_x - 6, torso_top_y + 34)], fill=TIE_BLUE, outline=INK)
    draw.polygon([(tie_x - 6, torso_top_y + 34), (tie_x + 6, torso_top_y + 34), (tie_x + 15, torso_top_y + 112), (tie_x, torso_top_y + 132), (tie_x - 15, torso_top_y + 112)], fill=TIE_BLUE, outline=INK)

    # Arms & hands
    for shoulder_x, elbow_pt, hand_pt, p_dir in (
        (hip_x - 42, st['left_elbow'], st['left_hand'], -1 if st['point_dir'] == -1 else 0),
        (hip_x + 42, st['right_elbow'], st['right_hand'], 1 if st['point_dir'] == 1 else 0),
    ):
        hx, hy = hand_pt[0] + st['hip_shift'], hand_pt[1] + talk_bob * 0.5
        ex, ey = elbow_pt[0] + st['hip_shift'], elbow_pt[1] + breath * 0.3
        draw.line([(shoulder_x, torso_top_y + 26), (ex, ey), (hx, hy)], fill=INK, width=13)
        if p_dir != 0:
            # Extended pointer finger
            tip_x = hx + p_dir * 26
            draw.line([(hx, hy), (tip_x, hy - 4)], fill=SKIN, width=9)
            draw.line([(hx, hy), (tip_x, hy - 4)], fill=INK, width=3)
        draw.ellipse([(hx - 14, hy - 14), (hx + 14, hy + 14)], fill=SKIN, outline=INK, width=5)

    # Head & face (supports smooth side-turn for charts)
    head_cx = hip_x + st['head_dx'] + st['side_turn'] * 14.0
    head_cy = 136.0 + st['head_dy'] + talk_bob * 0.45
    head_rx = 74.0 - abs(st['side_turn']) * 8.0
    head_ry = 76.0
    draw.ellipse(
        [(head_cx - head_rx, head_cy - head_ry), (head_cx + head_rx, head_cy + head_ry)],
        fill=SKIN,
        outline=INK,
        width=7,
    )

    # Subtle nose profile when turned sideways toward a chart
    if abs(st['side_turn']) > 0.25:
        nose_dir = -1.0 if st['side_turn'] < 0 else 1.0
        nx = head_cx + nose_dir * (head_rx - 2.0)
        ny = head_cy + 4.0
        draw.polygon([(nx, ny - 9), (nx + nose_dir * 16, ny + 2), (nx, ny + 9)], fill=SKIN, outline=INK)

    # Glasses & eyes shifted smoothly along side_turn
    turn_shift = st['side_turn'] * 24.0 + st['gaze_dx']
    eye_y = head_cy - 6.0 + st['gaze_dy']
    left_eye_x = head_cx - 26.0 + turn_shift
    right_eye_x = head_cx + 26.0 + turn_shift
    draw.ellipse([(left_eye_x - 21, eye_y - 21), (left_eye_x + 21, eye_y + 21)], fill=(255, 255, 255, 190), outline=INK, width=4)
    draw.ellipse([(right_eye_x - 21, eye_y - 21), (right_eye_x + 21, eye_y + 21)], fill=(255, 255, 255, 190), outline=INK, width=4)
    draw.line([(left_eye_x + 21, eye_y - 2), (right_eye_x - 21, eye_y - 2)], fill=INK, width=4)
    draw.ellipse([(left_eye_x - 6, eye_y - 6), (left_eye_x + 6, eye_y + 6)], fill=INK)
    draw.ellipse([(right_eye_x - 6, eye_y - 6), (right_eye_x + 6, eye_y + 6)], fill=INK)

    # Eyebrows
    brow_y = eye_y - 28
    if st['brow'] == 'worried':
        draw.line([(left_eye_x - 16, brow_y + 6), (left_eye_x + 14, brow_y - 4)], fill=INK, width=4)
        draw.line([(right_eye_x - 14, brow_y - 4), (right_eye_x + 16, brow_y + 6)], fill=INK, width=4)
    elif st['brow'] == 'confident':
        draw.line([(left_eye_x - 16, brow_y + 2), (left_eye_x + 16, brow_y + 2)], fill=INK, width=4)
        draw.line([(right_eye_x - 16, brow_y - 6), (right_eye_x + 16, brow_y - 2)], fill=INK, width=4)
    else:
        draw.arc([(left_eye_x - 18, brow_y - 6), (left_eye_x + 18, brow_y + 10)], start=190, end=350, fill=INK, width=4)
        draw.arc([(right_eye_x - 18, brow_y - 6), (right_eye_x + 18, brow_y + 10)], start=190, end=350, fill=INK, width=4)

    # Mouth
    mouth_x = head_cx + st['side_turn'] * 14.0
    mouth_y = head_cy + 36.0
    if st['mouth'] == 'worried':
        draw.arc([(mouth_x - 18, mouth_y - 4), (mouth_x + 18, mouth_y + 18)], start=190, end=350, fill=INK, width=5)
    elif st['mouth'] == 'open':
        open_h = 14 + int(abs(math.sin(frame_idx * 0.65)) * 10) if is_speaking else 10
        draw.rounded_rectangle([(mouth_x - 15, mouth_y - 6), (mouth_x + 15, mouth_y + open_h)], radius=8, fill='#E11D48', outline=INK, width=4)
    elif st['mouth'] == 'smirk':
        draw.arc([(mouth_x - 16, mouth_y - 12), (mouth_x + 20, mouth_y + 10)], start=15, end=165, fill=INK, width=5)
    else:
        draw.arc([(mouth_x - 18, mouth_y - 12), (mouth_x + 18, mouth_y + 10)], start=15, end=165, fill=INK, width=5)

    if st['sweat']:
        sw_x = head_cx + head_rx - 8.0
        sw_y = head_cy - 22.0 + (frame_idx % 12) * 1.5
        draw.ellipse([(sw_x - 8, sw_y - 10), (sw_x + 8, sw_y + 12)], fill=SWEAT_BLUE, outline=INK, width=3)

    return img
