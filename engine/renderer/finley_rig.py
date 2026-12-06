from dataclasses import dataclass, replace
from math import cos, radians, sin, tau

from PIL import Image, ImageDraw

from engine.renderer.design_tokens import cubic_bezier_ease

INK = '#1F1E1D'
SLEEVE = '#475569'
SHIRT = '#FFFFFF'
SHIRT_SHADE = '#EAE6DC'
HEAD_FILL = '#FFFEFC'
TIE_BLUE = '#1D5CE6'
TIE_HIGHLIGHT = '#6B9BFF'
SWEAT_BLUE = '#53B5E8'
WIDTH, HEIGHT = 440, 760
CENTER = WIDTH / 2
HEAD_TOP_NORM = 62 / HEIGHT
FEET_BOT_NORM = 710 / HEIGHT

Point = tuple[float, float]


def _mix(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease_in_out_cubic(t: float) -> float:
    return cubic_bezier_ease(t)


def ease_out_back(t: float) -> float:
    # Editorial cubic-bezier(0.22, 1, 0.36, 1) with zero overshoot or static wobble.
    return cubic_bezier_ease(t)


@dataclass(frozen=True)
class Arm:
    elbow: Point
    hand: Point
    angle: float
    palm: float = 0.0
    point: float = 0.0

    def blend(self, other: 'Arm', t: float) -> 'Arm':
        return Arm(
            tuple(_mix(a, b, t) for a, b in zip(self.elbow, other.elbow)),
            tuple(_mix(a, b, t) for a, b in zip(self.hand, other.hand)),
            _mix(self.angle, other.angle, t),
            _mix(self.palm, other.palm, t),
            _mix(self.point, other.point, t),
        )


@dataclass(frozen=True)
class Pose:
    left: Arm
    right: Arm
    yaw: float = 0.0
    look_up: float = 0.0
    lean: float = 0.0
    crouch: float = 0.0
    smile: float = 0.55
    brow: float = 0.0
    sweat: float = 0.0
    gesture: float = 0.0

    def blend(self, other: 'Pose', t: float) -> 'Pose':
        return Pose(
            self.left.blend(other.left, t), self.right.blend(other.right, t),
            _mix(self.yaw, other.yaw, t), _mix(self.look_up, other.look_up, t),
            _mix(self.lean, other.lean, t), _mix(self.crouch, other.crouch, t),
            _mix(self.smile, other.smile, t), _mix(self.brow, other.brow, t),
            _mix(self.sweat, other.sweat, t), _mix(self.gesture, other.gesture, t),
        )

    def mirrored(self) -> 'Pose':
        def mirror(arm):
            return Arm((WIDTH - arm.elbow[0], arm.elbow[1]),
                       (WIDTH - arm.hand[0], arm.hand[1]), arm.angle, arm.palm, arm.point)

        return replace(self, left=mirror(self.right), right=mirror(self.left),
                       yaw=-self.yaw, lean=-self.lean)


NEUTRAL = Pose(Arm((154, 346), (210, 343), 34), Arm((286, 346), (230, 343), 34))
POINT_LEFT = Pose(
    Arm((128, 333), (86, 307), -18, point=1),
    Arm((290, 336), (251, 352), 32),
    yaw=-0.48, lean=-0.25, gesture=0.18,
)
CHART_LEFT = replace(
    POINT_LEFT, left=Arm((137, 329), (68, 276), -13, point=1),
    yaw=-0.86, lean=-0.32, brow=0.25, gesture=0.1,
)
POSE_PARAMS = {
    'neutral': NEUTRAL,
    'thinking': Pose(
        Arm((156, 350), (203, 356), 17),
        Arm((292, 325), (272, 220), -81, point=0.8),
        yaw=0.96, look_up=0.88, lean=-0.22, smile=0.22, brow=0.5, gesture=0.1,
    ),
    'explaining': Pose(
        Arm((127, 327), (75, 274), -26, palm=1),
        Arm((313, 327), (365, 273), -30, palm=1),
        smile=0.73, brow=0.48, gesture=1.0,
    ),
    'stressed': Pose(
        Arm((112, 235), (146, 166), -42, palm=0.4),
        Arm((328, 234), (294, 165), -44, palm=0.4),
        lean=-0.28, crouch=38, smile=-0.95, brow=-0.95, sweat=1.0, gesture=0.12,
    ),
    'confident': Pose(
        Arm((150, 360), (173, 367), 13),
        Arm((306, 308), (320, 234), -83, point=1),
        lean=-0.52, smile=0.88, brow=0.25, gesture=0.32,
    ),
    'pointing_left': POINT_LEFT,
    'pointing_right': POINT_LEFT.mirrored(),
    'explaining_chart_left': CHART_LEFT,
    'explaining_chart_right': CHART_LEFT.mirrored(),
    'looking_left': replace(NEUTRAL, yaw=-0.76, lean=-0.2, brow=0.28),
    'looking_right': replace(NEUTRAL, yaw=0.76, lean=0.2, brow=0.28),
}
POSE_ALIASES = {
    'thinking_pause': 'thinking', 'trap_alert': 'stressed', 'smart_move': 'confident',
    'concerned': 'stressed', 'celebrating': 'confident', 'comparing': 'explaining',
    'loop_a': 'pointing_left', 'pointing_a': 'pointing_left',
    'loop_b': 'pointing_right', 'pointing_b': 'pointing_right',
    'chart_left': 'explaining_chart_left', 'side_left': 'explaining_chart_left',
    'chart_right': 'explaining_chart_right', 'side_right': 'explaining_chart_right',
}


def _sample_pose(name: str, elapsed: float, loop_period: float) -> Pose:
    name = POSE_ALIASES.get(name, name)
    if name == 'pointing_loop':
        phase = (max(0, elapsed) / loop_period) % 1
        # Hold each direction briefly so viewers can follow the gesture.
        right_weight = ease_in_out_cubic((phase - 0.13) / 0.37) if phase < 0.5 else 1 - ease_in_out_cubic((phase - 0.63) / 0.37)
        return POINT_LEFT.blend(POSE_PARAMS['pointing_right'], right_weight)
    if name.startswith('explaining_') and name.rsplit('_', 1)[1].isdigit():
        return POSE_PARAMS['explaining']
    return POSE_PARAMS.get(name, NEUTRAL)


def _quadratic(start, control, end):
    points = []
    for i in range(13):
        t = i / 12
        u = 1 - t
        points.append(tuple(u * u * a + 2 * u * t * b + t * t * c
                            for a, b, c in zip(start, control, end)))
    return points


class _Ink:
    """Draw in rig coordinates at the same resolution throughout a shot."""

    def __init__(self, scale):
        self.scale = scale
        self.image = Image.new('RGBA', (WIDTH * scale, HEIGHT * scale))
        self.draw = ImageDraw.Draw(self.image)

    def _points(self, points):
        return [(round(x * self.scale), round(y * self.scale)) for x, y in points]

    def curve(self, start, control, end, fill, width):
        points = _quadratic(start, control, end)
        self.draw.line(self._points(points), fill=fill, width=max(1, round(width * self.scale)), joint='curve')
        for x, y in (start, end):
            self.oval(x, y, width / 2, width / 2, fill)

    def oval(self, x, y, rx, ry, fill, outline=None, width=1):
        self.draw.ellipse(self._points([(x - rx, y - ry), (x + rx, y + ry)]),
                          fill=fill, outline=outline, width=max(1, round(width * self.scale)))

    def polygon(self, points, fill, outline=None, width=1):
        self.draw.polygon(self._points(points), fill=fill, outline=outline,
                          width=max(1, round(width * self.scale)))

    def pill(self, box, radius, fill, outline=None, width=1):
        self.draw.rounded_rectangle(self._points(box), radius=round(radius * self.scale),
                                    fill=fill, outline=outline, width=max(1, round(width * self.scale)))


def _draw_leg(ink, side, hip_x, hip_y, crouch, yaw):
    shoe_x = CENTER + side * (48 + crouch * 0.49) + yaw * 8
    knee = (shoe_x + side * crouch * 0.54, 565 - crouch * 0.24)
    top = (hip_x + side * 23, hip_y - 8)
    ankle = (shoe_x, 685)
    ink.curve(top, knee, ankle, INK, 18)
    ink.curve((top[0] - 1, top[1]), (knee[0] - 1, knee[1]), (ankle[0] - 1, ankle[1] - 5), SLEEVE, 8)
    toe = shoe_x + side * 16 + yaw * 7
    ink.pill([(min(shoe_x, toe) - 12, 682), (max(shoe_x, toe) + 13, 707)], 12, SLEEVE, INK, 4)
    ink.curve((shoe_x, 688), ((shoe_x + toe) / 2, 683), (toe, 688), '#67666B', 2.4)


def _draw_arm(ink, arm, side, shoulder, move_x, move_y, tag=None):
    wrist = (arm.hand[0] + move_x, arm.hand[1] + move_y)
    elbow = (arm.elbow[0] + move_x * 0.7, arm.elbow[1] + move_y * 0.82)
    # Aim the curve through the elbow so a bent arm keeps its silhouette.
    control = tuple(2 * joint - (start + end) / 2 for start, joint, end in zip(shoulder, elbow, wrist))
    ink.curve(shoulder, control, wrist, INK, 19)
    ink.curve(shoulder, control, wrist, SLEEVE, 10)

    angle = radians(arm.angle)

    def hand(x, y):
        return (
            wrist[0] + side * (x * cos(angle) - y * sin(angle)),
            wrist[1] + x * sin(angle) + y * cos(angle),
        )

    x, y = wrist
    if tag:
        # Hang a labeled tag/slip prop from the wrist, then paint gripping fingers over its edge.
        color, progress = tag
        tilt = 4 + 9 * (1 - min(progress, 1))
        ink.polygon([(x-6, y+4), (x+26, y+tilt), (x+22, y+48), (x-12, y+41)], color, INK, 2)
        ink.oval(x + 9, y + 13, 3.2, 3.2, HEAD_FILL, INK, 1.5)
        ink.curve((x-2, y+24), (x+7, y+25), (x+16, y+27), INK, 2)
        ink.curve((x-3, y+32), (x+5, y+33), (x+13, y+34), INK, 1.8)
    ink.oval(x, y, 12, 10, SHIRT, INK, 3.3)
    # Finger length grows with the pose blend, leaving no hard swap between hands.
    reach = 13 + 18 * arm.point + 7 * arm.palm
    for offset, proportion in ((-6, 1.0), (0, 0.62), (5, 0.48)):
        extension = reach if offset == -6 else 10 - 4 * arm.point + arm.palm * 12 * proportion
        start, middle, end = hand(6, offset), hand(extension * 0.76, offset), hand(extension, offset - 2)
        ink.curve(start, middle, end, INK, 7)
        ink.curve(start, middle, end, SHIRT, 3.4)
    thumb_a, thumb_b, thumb_c = hand(-3, -3), hand(0, -9 - 4 * arm.palm), hand(6, -9 - 4 * arm.palm)
    ink.curve(thumb_a, thumb_b, thumb_c, INK, 3.4)


def _draw_shirt(ink, x, y, hip_y, lean, yaw, tie_blue, tie_swing):
    half_width = 58 - 12 * abs(yaw)
    ink.pill([(x - half_width, y), (x + half_width, hip_y)], 44, SHIRT, INK, 6)
    ink.curve((x + half_width - 11, y + 51), (x + half_width - 4, hip_y - 50),
              (x + half_width - 19, hip_y - 19), SHIRT_SHADE, 6)
    knot_x = x + 20 * yaw
    for side in (-1, 1):
        ink.polygon([(knot_x + side * 5, y + 18), (knot_x + side * 32, y + 13),
                     (knot_x + side * 25, y + 46)], SHIRT, INK, 3)
    ink.polygon([(knot_x - 11, y + 21), (knot_x + 11, y + 21),
                 (knot_x + 7, y + 38), (knot_x - 7, y + 38)], tie_blue, INK, 3)
    tip_x = knot_x + tie_swing - lean * 12
    ink.polygon([(knot_x - 6, y + 38), (knot_x + 6, y + 38), (tip_x + 13, y + 114),
                 (tip_x, y + 133), (tip_x - 13, y + 114)], tie_blue, INK, 3)
    ink.curve((knot_x - 1, y + 47), (tip_x - 1, y + 80), (tip_x - 3, y + 110), TIE_HIGHLIGHT, 2.8)


def _draw_face(ink, pose, x, y, blink, mouth, t, gaze):
    yaw = pose.yaw
    turn = abs(yaw)
    facing = 1 if yaw >= 0 else -1
    rx = 90 - 4 * turn
    # Round head silhouette that turns smoothly without losing its circular character.
    contour = []
    for i in range(72):
        angle = tau * i / 72
        horizontal, vertical = cos(angle), sin(angle)
        jaw = max(0.0, vertical)
        contour.append((x + horizontal * (rx - 5 * turn * jaw) + yaw * 11 * jaw * jaw,
                        y + vertical * (88 + 2 * jaw)))
    ink.polygon(contour, HEAD_FILL, INK, 6)

    eye_y = y - 9 - pose.look_up * 9
    face_center = x + 35 * yaw
    lenses = []
    for side in (-1, 1):
        inside_turn = side == facing
        offset = side * (30 - turn * (7 if inside_turn else 3))
        lens_rx = 24 - turn * (8 if inside_turn else 4)
        lens_y = eye_y - turn * (3 if inside_turn else 0)
        lenses.append((face_center + offset, lens_y, lens_rx))
    (left_x, left_y, left_r), (right_x, right_y, right_r) = lenses
    bridge_y = (left_y + right_y) / 2 - 2
    ink.curve((left_x + left_r, left_y - 2), (face_center, bridge_y - 5),
              (right_x - right_r, right_y - 2), INK, 3.4)
    temple_x, temple_y, temple_r = lenses[0 if facing > 0 else 1]
    temple_start = (temple_x - facing * temple_r, temple_y - 2)
    temple_end = (x - facing * (rx - 9), temple_y + 5)
    if turn > 0.06:
        extension = ease_in_out_cubic((turn - 0.06) / 0.80)
        temple_end = tuple(_mix(a, b, extension) for a, b in zip(temple_start, temple_end))
        ink.curve(temple_start, (temple_end[0], temple_start[1]), temple_end, INK, 2.7)
    for idx, (lens_x, lens_y, lens_r) in enumerate(lenses):
        ink.oval(lens_x, lens_y, lens_r, 24, HEAD_FILL, INK, 3.6)
        ink.curve((lens_x - lens_r * 0.45, lens_y - 13), (lens_x - lens_r * 0.15, lens_y - 16),
                  (lens_x + lens_r * 0.15, lens_y - 14), '#D8D4CA', 2.0)
        pupil_x = lens_x + gaze * min(10, lens_r - 6)
        pupil_y = lens_y + 2 - pose.look_up * 5
        squint = ease_in_out_cubic((pose.smile - 0.76) / 0.12)
        ink.oval(pupil_x, pupil_y, min(5, lens_r * 0.45), max(0.8, 5 * (1 - blink) - 1.7 * squint), INK)
        if squint > 0.03:
            lid = min(11, lens_r * 0.65)
            lid_y = pupil_y - (1 - squint) * 5
            ink.curve((pupil_x - lid, lid_y + 1), (pupil_x, lid_y - 1),
                      (pupil_x + lid, lid_y), INK, max(1, 2.8 * squint))
        brow_y = lens_y - 29 - 7 * pose.brow
        slope = (1 if idx == 0 else -1) * abs(pose.brow) * (10 if pose.brow < 0 else 5)
        span = min(16, lens_r)
        ink.curve((lens_x - span, brow_y + slope), (lens_x, brow_y - 6),
                  (lens_x + span, brow_y - slope), INK, 3)
    nose_x = face_center + yaw * 7
    nose_y = eye_y + 24
    ink.curve((nose_x - facing * 4, nose_y - turn * 5), (nose_x + yaw * 11, nose_y + 5),
              (nose_x + facing * 4, nose_y + turn * 3), INK, 2.8)

    # Opening the mouth moves its lips around the same smile corners.
    mouth_x = face_center + yaw * 3
    mouth_y = y + 41 - pose.look_up * 6
    span = 19 - 2.5 * turn
    left = (mouth_x - span, mouth_y + pose.smile * 1.4 * yaw)
    right = (mouth_x + span, mouth_y - pose.smile * 1.4 * yaw)
    smile_mid = mouth_y + pose.smile * 21
    opening = ease_in_out_cubic(mouth / 0.85)
    upper = (mouth_x, smile_mid - opening * 15)
    if opening < 0.035:
        ink.curve(left, upper, right, INK, 3.8)
    else:
        lower = (mouth_x, smile_mid + opening * 31)
        lips = _quadratic(left, upper, right) + _quadratic(right, lower, left)
        ink.polygon(lips, INK)
        if opening > 0.55:
            teeth_start = (mouth_x - span * 0.54, mouth_y + pose.smile * 4 - opening * 1.5)
            teeth_end = (mouth_x + span * 0.54, teeth_start[1])
            ink.curve(teeth_start, (mouth_x, teeth_start[1] + 0.9), teeth_end, SHIRT,
                      3.4 * ease_in_out_cubic((opening - 0.55) / 0.45))

    if pose.sweat > 0.03:
        for offset, size in ((3, 11), (26, 6)):
            dx = x - rx + offset
            dy = y - 39
            drop = size * pose.sweat
            ink.polygon([(dx, dy - drop), (dx + drop * 0.72, dy + drop * 0.22),
                         (dx + drop * 0.4, dy + drop), (dx - drop * 0.55, dy + drop * 0.72)],
                        SWEAT_BLUE, '#227CA6', 2)


def render_finley_rig(
    pose_a: str, pose_b: str, blend_t: float, is_speaking: bool, frame_idx: int, *,
    fps: float = 30, pose_elapsed: float = 0.0, previous_pose_elapsed: float = 0.0,
    pointing_period: float = 2.4, speech_energy: float | None = None, tie_hex: str = TIE_BLUE, prop_color=None, prop_progress=0.,
) -> Image.Image:
    t = frame_idx / fps
    to_pose = _sample_pose(pose_b, pose_elapsed, pointing_period)
    blend = ease_in_out_cubic(blend_t)
    pose = (_sample_pose(pose_a, previous_pose_elapsed, pointing_period).blend(to_pose, blend)
            if blend < 1 else to_pose)
    energy = float(is_speaking) if speech_energy is None else speech_energy
    prior = _sample_pose(pose_a, previous_pose_elapsed, pointing_period)
    gaze = _mix(prior.yaw, to_pose.yaw, ease_in_out_cubic(blend_t * 2.8))
    yaw = _mix(prior.yaw, to_pose.yaw, ease_in_out_cubic((blend_t - .17) / .83))
    reach = ease_out_back((blend_t - .1) / .9) - .045 * (1 - abs(min(1, blend_t / .1) * 2 - 1))
    pose = replace(pose, yaw=yaw, left=prior.left.blend(to_pose.left, reach),
                   right=prior.right.blend(to_pose.right, reach))
    breath = energy * .6
    sway = abs(to_pose.lean - prior.lean) * (reach - blend) * 5
    mouth = min(1, energy)
    blink_wave = ((t + 1.45 + 0.23 * sin(t * 0.7)) % 4.1) - 2.05
    blink = ease_in_out_cubic(1 - abs(blink_wave) / 0.092)
    thought = pose.look_up * (1 - ease_in_out_cubic(pose_elapsed / .65))
    nod = energy * 3.5 + breath * 2.1 - pose.look_up * 8 + thought * 3.1
    shift = pose.lean * 24 + sway * 3
    hip_y = 443 + pose.crouch + breath * 2.0
    shirt_x = CENTER + shift
    shirt_top = 259 + pose.crouch * 0.54 + breath * 2.4
    head_x = CENTER + shift * 1.22 + pose.yaw * 17 + thought * 2
    head_y = 155 + pose.crouch * 0.65 + nod
    ink = _Ink(scale=2)

    for side in (-1, 1):
        _draw_leg(ink, side, shirt_x, hip_y, pose.crouch, pose.yaw)
    neck_top = (head_x, head_y + 78)
    neck_base = (shirt_x + pose.yaw * 13, shirt_top + 15)
    ink.curve(neck_top, (neck_top[0], neck_base[1]), neck_base, INK, 25)
    ink.curve(neck_top, (neck_top[0], neck_base[1]), neck_base, SHIRT, 14)
    _draw_shirt(ink, shirt_x, shirt_top, hip_y, pose.lean, pose.yaw, tie_hex,
                8 * (reach - blend) + pose.yaw * 5)
    _draw_face(ink, pose, head_x, head_y, blink, mouth, t, gaze)
    for side, arm in ((-1, pose.left), (1, pose.right)):
        tag = None
        if prop_color and side == 1:
            lift = ease_out_back((prop_progress - .14) / .62)
            dip = ease_in_out_cubic(prop_progress / .14) * (1 - min(1, max(0, prop_progress - .14) / .22))
            arm = arm.blend(Arm((315, 355 - 25*lift), (336, 323 - 68*lift + 14*dip), -20), ease_in_out_cubic(prop_progress / .14))
            tag = (prop_color, lift) if prop_progress >= .14 else None
        gesture = pose.gesture * (8 * (reach - blend) + 3 * energy)
        shoulder = (shirt_x + side * (48 - 8 * abs(pose.yaw)), shirt_top + 36)
        _draw_arm(ink, arm, side, shoulder, shift * 0.65, pose.crouch * 0.5 + breath * 2 + thought * 2 - gesture, tag)
    return ink.image
