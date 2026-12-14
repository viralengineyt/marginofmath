from dataclasses import dataclass, replace
from math import atan2, cos, degrees, radians, sin, tau

from PIL import Image, ImageDraw

from engine.renderer.design_tokens import cubic_bezier_ease

INK = '#1F1E1D'
LIMB_DARK = '#3B3E44'
LIMB_HIGHLIGHT = '#555A63'
SHIRT = '#FFFFFF'
SHIRT_SHADE = '#EAE6DC'
HEAD_FILL = '#FFFEFC'
HEAD_SHADE = '#EBE7DD'
TIE_BLUE = '#1D5CE6'
TIE_HIGHLIGHT = '#5B8DF5'
TONGUE = '#D97757'
SWEAT_BLUE = '#53B5E8'
SWEAT_EDGE = '#1F5F82'
LENS_TINT = '#FFFFFF'
LENS_GLINT = '#E6E3DA'

WIDTH, HEIGHT = 480, 760
CENTER = WIDTH / 2
HEAD_TOP_NORM = 80 / HEIGHT
FEET_BOT_NORM = 665 / HEIGHT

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
    clasp: float = 0.0
    hip: float = 0.0
    chin: float = 0.0
    cup_head: float = 0.0
    relaxed: float = 0.0
    cross_point: float = 0.0

    def blend(self, other: 'Arm', t: float) -> 'Arm':
        return Arm(
            tuple(_mix(a, b, t) for a, b in zip(self.elbow, other.elbow)),
            tuple(_mix(a, b, t) for a, b in zip(self.hand, other.hand)),
            _mix(self.angle, other.angle, t),
            _mix(self.palm, other.palm, t),
            _mix(self.point, other.point, t),
            _mix(self.clasp, other.clasp, t),
            _mix(self.hip, other.hip, t),
            _mix(self.chin, other.chin, t),
            _mix(self.cup_head, other.cup_head, t),
            _mix(self.relaxed, other.relaxed, t),
            _mix(self.cross_point, other.cross_point, t),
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
    confident_eyes: float = 0.0
    tie_swing: float = 0.0
    mouth_open_bias: float = 0.0
    profile_nose: float = 0.0

    def blend(self, other: 'Pose', t: float) -> 'Pose':
        return Pose(
            self.left.blend(other.left, t),
            self.right.blend(other.right, t),
            _mix(self.yaw, other.yaw, t),
            _mix(self.look_up, other.look_up, t),
            _mix(self.lean, other.lean, t),
            _mix(self.crouch, other.crouch, t),
            _mix(self.smile, other.smile, t),
            _mix(self.brow, other.brow, t),
            _mix(self.sweat, other.sweat, t),
            _mix(self.gesture, other.gesture, t),
            _mix(self.confident_eyes, other.confident_eyes, t),
            _mix(self.tie_swing, other.tie_swing, t),
            _mix(self.mouth_open_bias, other.mouth_open_bias, t),
            _mix(self.profile_nose, other.profile_nose, t),
        )

    def mirrored(self) -> 'Pose':
        def mirror(arm: Arm) -> Arm:
            return Arm(
                (WIDTH - arm.elbow[0], arm.elbow[1]),
                (WIDTH - arm.hand[0], arm.hand[1]),
                arm.angle,
                arm.palm,
                arm.point,
                arm.clasp,
                arm.hip,
                arm.chin,
                arm.cup_head,
                arm.relaxed,
                arm.cross_point,
            )

        return replace(
            self,
            left=mirror(self.right),
            right=mirror(self.left),
            yaw=-self.yaw,
            lean=-self.lean,
            tie_swing=-self.tie_swing,
        )


# Canonical Reference Sheet Poses (1 : 0.92 : 1.08 head : torso : legs)
NEUTRAL = Pose(
    Arm((162, 356), (232, 372), 14, clasp=1.0),
    Arm((318, 356), (248, 372), 14, clasp=1.0),
    smile=0.58,
    brow=0.08,
)

THINKING = Pose(
    Arm((184, 356), (178, 430), 86, relaxed=1.0),
    Arm((316, 350), (288, 272), -114, chin=1.0),
    yaw=0.88,
    look_up=0.58,
    lean=-0.06,
    smile=0.06,
    brow=0.45,
    gesture=0.08,
    profile_nose=1.0,
)

EXPLAINING = Pose(
    Arm((138, 368), (68, 286), -22, palm=1.0),
    Arm((342, 368), (412, 286), -22, palm=1.0),
    smile=0.78,
    brow=0.45,
    gesture=1.0,
    tie_swing=26.0,
    mouth_open_bias=0.34,
)

STRESSED = Pose(
    Arm((104, 270), (144, 170), -62, cup_head=1.0),
    Arm((376, 270), (336, 170), -62, cup_head=1.0),
    yaw=-0.05,
    lean=-0.08,
    crouch=24.0,
    smile=-0.95,
    brow=-0.95,
    sweat=1.0,
    gesture=0.10,
)

CONFIDENT = Pose(
    Arm((142, 348), (184, 404), 26, hip=1.0),
    Arm((342, 356), (404, 314), -16, palm=1.0),
    yaw=0.14,
    lean=-0.06,
    smile=0.76,
    brow=0.25,
    gesture=0.28,
    confident_eyes=1.0,
)

WELCOMING_OPEN_HANDS = Pose(
    Arm((144, 366), (82, 310), -16, palm=1.0),
    Arm((336, 366), (398, 310), -16, palm=1.0),
    yaw=0.0,
    lean=0.0,
    smile=0.68,
    brow=0.18,
    gesture=0.45,
    confident_eyes=0.0,
    tie_swing=0.0,
)

CONFIDENT_RULE = Pose(
    Arm((146, 356), (88, 312), -14, palm=1.0),
    Arm((334, 356), (392, 312), -14, palm=1.0),
    yaw=0.0,
    lean=0.0,
    smile=0.72,
    brow=0.25,
    gesture=0.35,
    confident_eyes=1.0,
    tie_swing=0.0,
)

POINT_A = Pose(
    Arm((134, 354), (64, 304), -12, point=1.0),
    Arm((314, 356), (174, 336), -6, point=0.95, cross_point=1.0),
    yaw=-0.48,
    lean=-0.12,
    smile=0.56,
    brow=0.22,
    gesture=0.18,
)

POINT_B = Pose(
    Arm((142, 346), (184, 404), 26, hip=1.0),
    Arm((346, 354), (416, 304), -12, point=1.0),
    yaw=0.48,
    lean=0.12,
    smile=0.56,
    brow=0.22,
    gesture=0.18,
)

CHART_RIGHT = Pose(
    Arm((144, 346), (184, 404), 26, hip=1.0),
    Arm((342, 348), (412, 288), -18, point=0.95),
    yaw=0.72,
    lean=0.18,
    smile=0.66,
    brow=0.32,
    gesture=0.22,
)

CHART_LEFT = CHART_RIGHT.mirrored()

SURPRISED = Pose(
    Arm((118, 340), (74, 248), -36, palm=1.0),
    Arm((362, 340), (406, 248), -36, palm=1.0),
    yaw=0.06,
    lean=-0.04,
    crouch=-4.0,
    smile=0.12,
    brow=0.95,
    gesture=0.85,
)

POSE_PARAMS = {
    'neutral': NEUTRAL,
    'thinking': THINKING,
    'thinking_chin': THINKING,
    'explaining': EXPLAINING,
    'welcoming_open_hands': WELCOMING_OPEN_HANDS,
    'stressed': STRESSED,
    'stressed_pointing': replace(POINT_B, smile=-0.85, brow=-0.95, sweat=0.65, crouch=10.0),
    'surprised': SURPRISED,
    'confident': CONFIDENT,
    'confident_rule': CONFIDENT_RULE,
    'pointing_a': POINT_A,
    'pointing_b': POINT_B,
    'pointing': POINT_B,
    'pointing_left': POINT_A,
    'pointing_right': POINT_B,
    'explaining_chart_left': CHART_LEFT,
    'explaining_chart_right': CHART_RIGHT,
    'looking_left': replace(NEUTRAL, yaw=-0.70, lean=-0.14, brow=0.28),
    'looking_right': replace(NEUTRAL, yaw=0.70, lean=0.14, brow=0.28),
}

POSE_ALIASES = {
    'thinking_pause': 'thinking',
    'trap_alert': 'stressed',
    'smart_move': 'confident',
    'concerned': 'stressed',
    'celebrating': 'confident',
    'comparing': 'explaining',
    'loop_a': 'pointing_a',
    'loop_b': 'pointing_b',
    'chart_left': 'explaining_chart_left',
    'side_left': 'explaining_chart_left',
    'chart_right': 'explaining_chart_right',
    'side_right': 'explaining_chart_right',
}

_LEFT_TO_RIGHT_INWARD = {
    'pointing_a': 'pointing_b',
    'pointing_left': 'pointing_b',
    'explaining_chart_left': 'explaining_chart_right',
    'looking_left': 'looking_right',
}
_RIGHT_TO_LEFT_INWARD = {
    'pointing_b': 'pointing_a',
    'pointing': 'pointing_a',
    'pointing_right': 'pointing_a',
    'explaining_chart_right': 'explaining_chart_left',
    'looking_right': 'looking_left',
}
_INWARD_AIM_POSES = frozenset({
    'explaining', 'pointing_b', 'pointing', 'pointing_right',
    'explaining_chart_right', 'explaining_chart_left',
    'pointing_a', 'pointing_left', 'confident', 'stressed_pointing',
})


def resolve_inward_pose_name(pose_name: str, inward_side: int = 0) -> str:
    """Enforce the Left/Right Half Stage Rule so Finley never points away from the active chart."""
    resolved = POSE_ALIASES.get(pose_name, pose_name)
    if inward_side > 0:
        if resolved == 'pointing_loop':
            return 'pointing_b'
        return _LEFT_TO_RIGHT_INWARD.get(resolved, resolved)
    if inward_side < 0:
        if resolved == 'pointing_loop':
            return 'pointing_a'
        return _RIGHT_TO_LEFT_INWARD.get(resolved, resolved)
    return resolved


def _apply_inward_arm_aim(
    pose: Pose,
    pose_name: str,
    *,
    inward_side: int = 0,
    aim_rig_target: Point | None = None,
) -> Pose:
    """Extend Finley's inward arm cleanly toward the target card's active row center (never outward or up at ear)."""
    if inward_side == 0:
        return pose
    resolved = resolve_inward_pose_name(pose_name, inward_side)
    if resolved not in _INWARD_AIM_POSES:
        return pose
    if inward_side > 0:
        shoulder = (CENTER + pose.lean * 22.0 + 46.0 - 8.0 * abs(pose.yaw), 304.0 + pose.crouch * 0.65)
        if aim_rig_target is not None:
            dx = max(40.0, aim_rig_target[0] - shoulder[0])
            dy = aim_rig_target[1] - shoulder[1]
            aim_deg = max(-52.0, min(18.0, degrees(atan2(dy, dx))))
        else:
            aim_deg = -22.0
        rad = radians(aim_deg)
        hand_x = 414.0
        hand_y = max(246.0, min(346.0, 304.0 + sin(rad) * 52.0))
        elbow_x = 344.0
        elbow_y = max(320.0, min(374.0, 352.0 + sin(rad) * 18.0))
        use_palm = 0.85 if resolved == 'explaining' else 0.0
        use_point = 0.25 if resolved == 'explaining' else 1.0
        left_hip = Arm((144.0, 348.0), (184.0, 404.0), 26.0, hip=1.0)
        right_aim = Arm((elbow_x, elbow_y), (hand_x, hand_y), aim_deg, palm=use_palm, point=use_point)
        return replace(
            pose,
            left=left_hip,
            right=right_aim,
            yaw=max(0.28, abs(pose.yaw) if pose.yaw != 0.0 else 0.45),
            lean=max(0.06, pose.lean),
        )
    # Mirror rule when standing on right half (finley_cx > 540): extend viewer-left arm (-x) toward left card.
    shoulder = (CENTER + pose.lean * 22.0 - 46.0 + 8.0 * abs(pose.yaw), 304.0 + pose.crouch * 0.65)
    if aim_rig_target is not None:
        dx = max(40.0, shoulder[0] - aim_rig_target[0])
        dy = aim_rig_target[1] - shoulder[1]
        aim_deg = max(-52.0, min(18.0, degrees(atan2(dy, dx))))
    else:
        aim_deg = -22.0
    rad = radians(aim_deg)
    hand_x = WIDTH - 414.0
    hand_y = max(246.0, min(346.0, 304.0 + sin(rad) * 52.0))
    elbow_x = WIDTH - 344.0
    elbow_y = max(320.0, min(374.0, 352.0 + sin(rad) * 18.0))
    use_palm = 0.85 if resolved == 'explaining' else 0.0
    use_point = 0.25 if resolved == 'explaining' else 1.0
    left_aim = Arm((elbow_x, elbow_y), (hand_x, hand_y), aim_deg, palm=use_palm, point=use_point)
    right_hip = Arm((WIDTH - 144.0, 348.0), (WIDTH - 184.0, 404.0), 26.0, hip=1.0)
    return replace(
        pose,
        left=left_aim,
        right=right_hip,
        yaw=-max(0.28, abs(pose.yaw) if pose.yaw != 0.0 else 0.45),
        lean=-max(0.06, abs(pose.lean)),
    )


def get_finley_wrist_positions(
    pose_name: str,
    *,
    finley_cx: float,
    finley_y: float,
    size: int,
    inward_side: int = 0,
    aim_rig_target: Point | None = None,
    pose_elapsed: float = 0.5,
    pointing_period: float = 2.4,
) -> tuple[Point, Point]:
    """Return exact stage (left_wrist, right_wrist) coordinates for kinematic verification."""
    eff_name = resolve_inward_pose_name(pose_name, inward_side)
    pose = _sample_pose(eff_name, pose_elapsed, pointing_period)
    pose = _apply_inward_arm_aim(pose, eff_name, inward_side=inward_side, aim_rig_target=aim_rig_target)
    shift = pose.lean * 22.0
    move_x = shift * 0.72
    move_y = pose.crouch * 0.65
    scale = float(size) / HEIGHT
    lw = (finley_cx + (pose.left.hand[0] + move_x - CENTER) * scale, finley_y + (pose.left.hand[1] + move_y) * scale)
    rw = (finley_cx + (pose.right.hand[0] + move_x - CENTER) * scale, finley_y + (pose.right.hand[1] + move_y) * scale)
    return lw, rw


def _sample_pose(name: str, elapsed: float, loop_period: float) -> Pose:
    name = POSE_ALIASES.get(name, name)
    if name == 'pointing_loop':
        phase = (max(0.0, elapsed) / max(0.2, loop_period)) % 1.0
        # Hold briefly at A and B so viewers can follow the A <-> B comparison cleanly.
        right_weight = (
            ease_in_out_cubic((phase - 0.13) / 0.37)
            if phase < 0.5
            else 1.0 - ease_in_out_cubic((phase - 0.63) / 0.37)
        )
        return POINT_A.blend(POINT_B, right_weight)
    if name.startswith('explaining_') and name.rsplit('_', 1)[1].isdigit():
        return EXPLAINING
    return POSE_PARAMS.get(name, NEUTRAL)


def _quadratic(start: Point, control: Point, end: Point, steps: int = 16) -> list[Point]:
    points = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        points.append(
            (
                u * u * start[0] + 2.0 * u * t * control[0] + t * t * end[0],
                u * u * start[1] + 2.0 * u * t * control[1] + t * t * end[1],
            )
        )
    return points


class _Ink:
    """Supersampled vector-style Pillow drawing helper in canonical rig coordinates."""

    def __init__(self, scale: int = 2):
        self.scale = scale
        self.image = Image.new('RGBA', (WIDTH * scale, HEIGHT * scale), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)

    def _pt(self, p: Point) -> tuple[int, int]:
        return (round(p[0] * self.scale), round(p[1] * self.scale))

    def _pts(self, points) -> list[tuple[int, int]]:
        return [self._pt(p) for p in points]

    def line(self, p1: Point, p2: Point, fill: str, width: float) -> None:
        self.draw.line([self._pt(p1), self._pt(p2)], fill=fill, width=max(1, round(width * self.scale)))
        r = width / 2.0
        self.oval(p1[0], p1[1], r, r, fill)
        self.oval(p2[0], p2[1], r, r, fill)

    def curve(self, start: Point, control: Point, end: Point, fill: str, width: float, cap_ends: bool = True) -> None:
        points = _quadratic(start, control, end)
        self.draw.line(self._pts(points), fill=fill, width=max(1, round(width * self.scale)), joint='curve')
        if cap_ends:
            r = width / 2.0
            for x, y in (start, end):
                self.oval(x, y, r, r, fill)

    def oval(self, x: float, y: float, rx: float, ry: float, fill: str | None,
             outline: str | None = None, width: float = 1.0) -> None:
        self.draw.ellipse(
            self._pts([(x - rx, y - ry), (x + rx, y + ry)]),
            fill=fill,
            outline=outline,
            width=max(1, round(width * self.scale)),
        )

    def polygon(self, points, fill: str | None, outline: str | None = None, width: float = 1.0) -> None:
        self.draw.polygon(
            self._pts(points),
            fill=fill,
            outline=outline,
            width=max(1, round(width * self.scale)),
        )

    def pill(self, box: list[Point], radius: float, fill: str | None,
             outline: str | None = None, width: float = 1.0) -> None:
        self.draw.rounded_rectangle(
            self._pts(box),
            radius=round(radius * self.scale),
            fill=fill,
            outline=outline,
            width=max(1, round(width * self.scale)),
        )


def _draw_leg(ink: _Ink, side: int, hip_x: float, hip_y: float, crouch: float, yaw: float) -> None:
    """Draw compact cartoon legs with outward-bowed crouch and outward-pointing shoes."""
    stance = 42.0 + crouch * 0.42
    shoe_x = CENTER + side * stance + yaw * 8.0
    knee_x = (hip_x + side * 22.0 + shoe_x) * 0.5 + side * (5.0 + crouch * 0.78)
    knee_y = 542.0 - crouch * 0.10
    top = (hip_x + side * 22.0, hip_y - 8.0)
    ankle = (shoe_x, 642.0)

    ink.curve(top, (knee_x, knee_y), ankle, INK, 20.5)
    ink.curve(
        (top[0], top[1] + 1.0),
        (knee_x, knee_y),
        (ankle[0], ankle[1] - 2.0),
        LIMB_DARK,
        11.5,
    )

    # Outward-pointing rounded shoes matching the canonical reference sheet
    heel_x = shoe_x - side * 13.0
    toe_x = shoe_x + side * 38.0 + yaw * 4.0
    sole_y = 662.0
    shoe_poly = [
        (heel_x, sole_y - 17.0),
        (shoe_x + side * 9.0, sole_y - 19.0),
        (shoe_x + side * 25.0, sole_y - 16.0),
        (toe_x + side * 4.0, sole_y - 9.0),
        (toe_x + side * 3.0, sole_y - 1.0),
        (toe_x - side * 5.0, sole_y + 1.5),
        (heel_x - side * 1.0, sole_y + 1.5),
        (heel_x - side * 5.0, sole_y - 4.0),
        (heel_x - side * 4.0, sole_y - 11.0),
    ]
    ink.polygon(shoe_poly, LIMB_DARK, INK, 4.4)
    ink.curve(
        (shoe_x + side * 6.0, sole_y - 13.0),
        (shoe_x + side * 20.0, sole_y - 11.5),
        (toe_x - side * 2.0, sole_y - 7.5),
        LIMB_HIGHLIGHT,
        2.1,
        cap_ends=False,
    )


def _draw_shirt(ink: _Ink, x: float, y: float, hip_y: float, lean: float, yaw: float,
                tie_blue: str, tie_swing: float) -> None:
    """Draw the crisp white collared shirt and cobalt-blue tie nestled directly below the head."""
    half_width = 55.0 - 9.0 * abs(yaw)
    ink.pill([(x - half_width, y), (x + half_width, hip_y)], 40.0, SHIRT, INK, 5.8)

    # Subtle interior shirt shading along the left/bottom rim
    ink.curve(
        (x - half_width + 10.0, y + 34.0),
        (x - half_width + 6.0, hip_y - 30.0),
        (x - half_width + 26.0, hip_y - 14.0),
        SHIRT_SHADE,
        6.5,
        cap_ends=False,
    )

    knot_x = x + 22.0 * yaw
    knot_y = y + 12.0

    # Subtle neck shadow crescent tucked inside the collar V
    ink.polygon(
        [
            (knot_x - 24.0, y + 2.0),
            (knot_x + 24.0, y + 2.0),
            (knot_x + 11.0, knot_y + 6.0),
            (knot_x - 11.0, knot_y + 6.0),
        ],
        SHIRT_SHADE,
    )

    # Crisp collared shirt flaps hugging the chin
    for side in (-1, 1):
        turn_scale = 1.0 - (0.35 * abs(yaw) if side * yaw > 0 else 0.0)
        ink.polygon(
            [
                (knot_x + side * 4.0, knot_y - 3.0),
                (knot_x + side * 34.0 * turn_scale, y + 5.0),
                (knot_x + side * 24.0 * turn_scale, knot_y + 24.0),
            ],
            SHIRT,
            INK,
            3.2,
        )

    # Cobalt-blue tie knot + dynamic slightly curved blade
    swing = tie_swing - lean * 14.0 + yaw * 6.0
    tip_x = knot_x + swing
    mid_x = knot_x + swing * 0.42
    blade_pts = [
        (knot_x - 7.0, knot_y + 17.0),
        (knot_x + 7.0, knot_y + 17.0),
        (mid_x + 11.0, y + 66.0),
        (tip_x + 15.0, y + 116.0),
        (tip_x, y + 139.0),
        (tip_x - 15.0, y + 116.0),
        (mid_x - 11.0, y + 66.0),
    ]
    ink.polygon(blade_pts, tie_blue, INK, 3.4)
    ink.curve(
        (knot_x - 2.0, knot_y + 24.0),
        (mid_x - 3.0, y + 70.0),
        (tip_x - 5.0, y + 112.0),
        TIE_HIGHLIGHT,
        2.8,
        cap_ends=False,
    )
    ink.polygon(
        [
            (knot_x - 11.0, knot_y + 1.0),
            (knot_x + 11.0, knot_y + 1.0),
            (knot_x + 7.5, knot_y + 18.0),
            (knot_x - 7.5, knot_y + 18.0),
        ],
        tie_blue,
        INK,
        3.4,
    )


def _draw_face(ink: _Ink, pose: Pose, x: float, y: float, blink: float, mouth: float, gaze: float,
               active_speech: bool = False, gaze_px: float | None = None) -> None:
    """Draw Finley's round head, intact round glasses on ALL poses, soft 3/4 nose profile, and expressions."""
    yaw = pose.yaw
    turn = abs(yaw)
    facing = 1 if yaw >= 0 else -1
    rx = 96.0 - 4.0 * turn
    ry = 94.0
    nose_out = pose.profile_nose

    # Pure round head contour with smooth 3/4 jaw turn (no protruding nose spike)
    contour: list[Point] = []
    for i in range(96):
        angle = tau * i / 96.0
        hx, vy = cos(angle), sin(angle)
        jaw = max(0.0, vy) * (1.0 - 0.5 * nose_out)
        px = x + hx * (rx - 4.0 * turn * jaw) + yaw * 6.0 * jaw * jaw
        py = y + vy * (ry + 2.0 * jaw)
        contour.append((px, py))

    ink.polygon(contour, HEAD_FILL, INK, 5.8)

    # Subtle crescent shading on the back/bottom edge of the skull matching the sheet
    shade_dir = -facing if turn > 0.25 else -1
    ink.curve(
        (x + shade_dir * (rx - 14.0), y - 28.0),
        (x + shade_dir * (rx - 6.0), y + 48.0),
        (x + shade_dir * 26.0, y + ry - 8.0),
        HEAD_SHADE,
        7.0,
        cap_ends=False,
    )
    ink.polygon(contour, None, INK, 5.8)

    eye_y = y - 10.0 - pose.look_up * 8.0
    face_center = x + 37.0 * yaw

    # Always compute BOTH round glasses lenses cleanly inside the head boundary
    lenses: list[tuple[float, float, float]] = []
    for side in (-1, 1):
        inside_turn = side == facing
        offset = side * (30.0 - turn * (10.0 if inside_turn else 5.5))
        lens_rx = 24.5 - turn * (7.2 if inside_turn else 2.5)
        lens_y = eye_y - turn * (2.5 if inside_turn else 0.0)
        lenses.append((face_center + offset, lens_y, lens_rx))

    (left_x, left_y, left_r), (right_x, right_y, right_r) = lenses
    bridge_y = (left_y + right_y) * 0.5 - 1.5

    # Temple arms attaching the round glasses cleanly to the sides of the head
    if turn <= 0.16:
        ink.line((left_x - left_r, left_y - 1.0), (x - rx + 5.0, left_y + 2.0), INK, 3.0)
        ink.line((right_x + right_r, right_y - 1.0), (x + rx - 5.0, right_y + 2.0), INK, 3.0)
    else:
        near_x, near_y, near_r = lenses[0 if facing > 0 else 1]
        temple_start = (near_x - facing * near_r, near_y - 1.0)
        temple_end = (x - facing * (rx - 8.0), near_y + 8.0)
        ink.curve(temple_start, ((temple_start[0] + temple_end[0]) * 0.5, temple_start[1] + 2.0), temple_end, INK, 3.0)

    # Glasses bridge
    ink.curve(
        (left_x + left_r - 1.0, left_y - 1.0),
        (face_center, bridge_y - 4.0),
        (right_x - right_r + 1.0, right_y - 1.0),
        INK,
        3.6,
    )

    conf = pose.confident_eyes
    for idx, (lens_x, lens_y, lens_r) in enumerate(lenses):
        lens_ry = 24.5
        ink.oval(lens_x, lens_y, lens_r, lens_ry, LENS_TINT, INK, 3.8)
        ink.curve(
            (lens_x - lens_r * 0.45, lens_y - 13.0),
            (lens_x - lens_r * 0.15, lens_y - 16.0),
            (lens_x + lens_r * 0.18, lens_y - 14.0),
            LENS_GLINT,
            2.0,
        )

        max_gaze = max(0.0, lens_r - 7.0)
        gaze_offset = (
            max(-max_gaze, min(max_gaze, float(gaze_px)))
            if gaze_px is not None
            else gaze * min(8.5, max_gaze)
        )
        pupil_x = lens_x + gaze_offset
        pupil_y = lens_y + 1.5 - pose.look_up * 7.0 - 1.0 * conf
        pupil_rx = min(4.8, lens_r * 0.42)
        pupil_ry = max(0.9, 5.4 * (1.0 - blink))
        ink.oval(pupil_x, pupil_y, pupil_rx, pupil_ry, INK)
        if blink < 0.4 and conf < 0.5:
            ink.oval(pupil_x - 1.5, pupil_y - 1.8, 1.3, 1.3, SHIRT)

        # Signature confident glasses expression: upper ~26% lid line with crisp visible pupil & intact round frame
        if conf > 0.03:
            lid_base = lens_y - 7.0 - (1.0 - conf) * 6.0
            tilt = (1.5 if idx == 0 else -1.8) * conf
            upper_cap = [
                (lens_x + lens_r * cos(a), lens_y + lens_ry * sin(a))
                for a in [tau * k / 36 for k in range(18, 37)]
                if lens_y + lens_ry * sin(a) <= lid_base + 3.0
            ]
            if len(upper_cap) >= 3:
                ink.polygon(
                    upper_cap
                    + [
                        (lens_x + lens_r * 0.96, lid_base - tilt),
                        (lens_x - lens_r * 0.96, lid_base + tilt),
                    ],
                    HEAD_FILL,
                )
            ink.curve(
                (lens_x - lens_r * 0.96, lid_base + tilt),
                (lens_x, lid_base - 0.8),
                (lens_x + lens_r * 0.96, lid_base - tilt),
                INK,
                3.2 * conf,
            )

        # Always re-stroke the full circular glasses rim so the round frame is never clipped or broken
        ink.oval(lens_x, lens_y, lens_r, lens_ry, fill=None, outline=INK, width=3.8)

        # Eyebrows
        span = min(15.0, lens_r * 0.85)
        if conf > 0.03:
            # Signature sheet confident brows: raised arched LEFT brow (idx==0), lowered angled RIGHT brow (idx==1)
            if idx == 0:
                brow_y = lens_y - 34.0 - 4.0 * conf
                ink.curve(
                    (lens_x - span, brow_y + 3.0),
                    (lens_x, brow_y - 7.5 * conf),
                    (lens_x + span, brow_y + 1.0),
                    INK,
                    3.2,
                )
            else:
                brow_y = lens_y - 29.0 + 1.0 * conf
                ink.curve(
                    (lens_x - span, brow_y + 2.5 * conf),
                    (lens_x, brow_y - 0.5),
                    (lens_x + span, brow_y - 3.5 * conf),
                    INK,
                    3.2,
                )
        else:
            brow_y = lens_y - 30.0 - 5.5 * max(0.0, pose.brow)
            if pose.brow < -0.1:
                worried = abs(pose.brow)
                outer_dx = -span if idx == 0 else span
                inner_dx = span if idx == 0 else -span
                ink.curve(
                    (lens_x + outer_dx, brow_y + 5.5 * worried),
                    (lens_x, brow_y - 2.0),
                    (lens_x + inner_dx, brow_y - 5.5 * worried),
                    INK,
                    3.2,
                )
            else:
                arch = 5.5 + 3.5 * max(0.0, pose.brow)
                ink.curve(
                    (lens_x - span, brow_y + 1.5),
                    (lens_x, brow_y - arch),
                    (lens_x + span, brow_y + 1.5),
                    INK,
                    3.0,
                )

    # Mouth (dynamic syllable animation when speaking; strict closed-lip hold during pauses)
    mouth_x = face_center + yaw * 8.0
    mouth_y = y + 38.0 - pose.look_up * 5.0
    effective_mouth = mouth if active_speech else 0.0
    if pose.profile_nose > 0.5 and effective_mouth < 0.15:
        # 3/4 Thinking mouth tucked neatly below the soft nose profile
        tx_m = face_center + yaw * 13.0
        ty_m = y + 32.0 - pose.look_up * 4.0
        ink.curve(
            (tx_m - 6.0, ty_m + 2.0),
            (tx_m + 2.0, ty_m - 1.0),
            (tx_m + 10.0, ty_m + 1.0),
            INK,
            3.4,
        )
    else:
        span = 19.0 - 3.5 * turn
        left_corner = (mouth_x - span + 3.0 * conf, mouth_y + pose.smile * 1.4 * yaw - 1.0 * conf)
        right_corner = (mouth_x + span, mouth_y - pose.smile * 1.4 * yaw - 4.0 * conf)
        smile_mid = mouth_y + pose.smile * 17.0
        opening = ease_in_out_cubic(min(1.0, effective_mouth / 0.85))
        upper = (mouth_x + 2.0 * conf, smile_mid - opening * 14.0)
        if pose.smile < -0.3:
            if opening < 0.25:
                ink.curve(left_corner, upper, right_corner, INK, 3.8)
            else:
                # Worried open talking mouth on stressed beat
                w_top = (mouth_x, smile_mid - 2.0)
                w_bot = (mouth_x, smile_mid + opening * 16.0)
                w_lips = _quadratic(left_corner, w_top, right_corner) + _quadratic(right_corner, w_bot, left_corner)
                ink.polygon(w_lips, INK, INK, 2.4)
        elif opening < 0.04:
            ink.curve(left_corner, upper, right_corner, INK, 3.8)
        else:
            lower_y = smile_mid + opening * 22.0
            lower = (mouth_x, lower_y)
            lips = _quadratic(left_corner, upper, right_corner) + _quadratic(right_corner, lower, left_corner)
            ink.polygon(lips, INK)
            if opening > 0.35:
                top_mid_y = (mouth_y + upper[1]) * 0.5
                bot_mid_y = (mouth_y + lower_y) * 0.5
                cav_h = max(1.0, bot_mid_y - top_mid_y)
                # Keep tongue tucked strictly INSIDE the lower half of the open Bezier mouth cavity
                ty = bot_mid_y - max(2.2, cav_h * 0.28)
                ink.oval(mouth_x, ty, span * 0.36, max(1.4, cav_h * 0.20), TONGUE)
                if opening > 0.55 and cav_h > 6.0:
                    teeth_y = top_mid_y + 1.6
                    ink.curve(
                        (mouth_x - span * 0.44, teeth_y),
                        (mouth_x, teeth_y + 0.6),
                        (mouth_x + span * 0.44, teeth_y),
                        SHIRT,
                        2.6 * ease_in_out_cubic((opening - 0.55) / 0.45),
                    )
            ink.polygon(lips, None, INK, 2.8)

    # Sweat drop accent for Stressed pose (clean single teardrop on upper-left forehead)
    if pose.sweat > 0.03:
        dx = x - rx * 0.40
        dy = y - 48.0
        s = 12.5 * pose.sweat
        drop_pts = [
            (dx, dy - s * 1.35),
            (dx + s * 0.78, dy - s * 0.10),
            (dx + s * 0.88, dy + s * 0.62),
            (dx + s * 0.38, dy + s * 1.08),
            (dx - s * 0.42, dy + s * 1.06),
            (dx - s * 0.85, dy + s * 0.55),
            (dx - s * 0.72, dy - s * 0.15),
        ]
        ink.polygon(drop_pts, SWEAT_BLUE, SWEAT_EDGE, 2.4)
        ink.oval(dx - s * 0.22, dy + s * 0.25, s * 0.18, s * 0.32, SHIRT)


def _draw_clasped_hands(ink: _Ink, left_wrist: Point, right_wrist: Point) -> None:
    """Draw unified clasped hands in front of Finley's tie for Neutral."""
    cx = (left_wrist[0] + right_wrist[0]) * 0.5
    cy = (left_wrist[1] + right_wrist[1]) * 0.5
    ink.oval(cx, cy, 21.0, 14.5, SHIRT, INK, 3.6)
    for dy in (-5.5, 0.0, 5.5):
        ink.curve((cx - 8.5, cy + dy), (cx + 1.0, cy + dy - 1.5), (cx + 10.5, cy + dy), INK, 2.4)
    ink.curve((cx - 12.5, cy - 8.5), (cx - 4.0, cy - 12.5), (cx + 4.5, cy - 9.5), INK, 2.6)


def _draw_hand(ink: _Ink, arm: Arm, side: int, wrist: Point, tag=None) -> None:
    """Draw expressive, pose-matched white cartoon hands cleanly."""
    x, y = wrist
    if tag:
        color, progress = tag
        tilt = 4.0 + 9.0 * (1.0 - min(progress, 1.0))
        ink.polygon([(x - 6, y + 4), (x + 26, y + tilt), (x + 22, y + 48), (x - 12, y + 41)], color, INK, 2.2)
        ink.oval(x + 9, y + 13, 3.2, 3.2, HEAD_FILL, INK, 1.5)
        ink.curve((x - 2, y + 24), (x + 7, y + 25), (x + 16, y + 27), INK, 2.0)
        ink.curve((x - 3, y + 32), (x + 5, y + 33), (x + 13, y + 34), INK, 1.8)

    if arm.cup_head > 0.52:
        # Fuller rounded cupping palm & fingers overlapping the left/right temple of the head
        inward = -side
        palm_pts = [
            (x - inward * 8.0, y + 22.0),
            (x + inward * 9.0, y + 24.0),
            (x + inward * 16.5, y + 3.0),
            (x + inward * 14.5, y - 20.0),
            (x + inward * 2.5, y - 30.0),
            (x - inward * 11.5, y - 18.0),
            (x - inward * 14.5, y + 5.0),
        ]
        ink.polygon(palm_pts, SHIRT, INK, 3.5)
        for fy in (-13.0, -4.0, 5.0, 13.0):
            ink.curve(
                (x + inward * 1.5, y + fy),
                (x + inward * 8.5, y + fy - 2.0),
                (x + inward * 13.0, y + fy + 1.5),
                INK,
                2.5,
            )
        return

    if arm.chin > 0.52:
        # Thinking hand: rounded curled fist tucked just right of chin, index finger resting cleanly onto jaw
        ink.oval(x, y + 4.0, 14.5, 13.5, SHIRT, INK, 3.4)
        ink.curve((x - 5.0, y - 5.0), (x - 11.0, y - 16.0), (x - 16.0, y - 26.0), INK, 10.2)
        ink.curve((x - 5.0, y - 5.0), (x - 11.0, y - 16.0), (x - 16.0, y - 26.0), SHIRT, 5.2)
        ink.curve((x - 6.0, y + 2.0), (x + 2.0, y - 1.0), (x + 7.0, y + 5.0), INK, 2.5)
        ink.oval(x + 7.5, y + 8.0, 5.5, 4.8, SHIRT, INK, 2.6)
        return

    if arm.hip > 0.52:
        inward = -side
        ink.oval(x + inward * 2.0, y, 12.5, 11.5, SHIRT, INK, 3.4)
        ink.curve((x - inward * 4.0, y - 7.0), (x + inward * 6.0, y - 9.0), (x + inward * 10.0, y + 2.0), INK, 2.6)
        ink.curve((x + inward * 2.0, y + 3.0), (x + inward * 6.0, y + 6.0), (x + inward * 8.0, y + 9.0), INK, 2.2)
        return

    if arm.relaxed > 0.52:
        ink.oval(x, y + 2.0, 11.0, 12.0, SHIRT, INK, 3.4)
        ink.curve((x - 3.0, y + 2.0), (x, y + 6.0), (x + 3.0, y + 2.0), INK, 2.2)
        return

    # Dynamic rotation frame for open palm & pointing hands (supports cross-body left pointing cleanly)
    angle = radians(arm.angle)
    dir_sign = -1 if arm.cross_point > 0.5 else side

    def hand_pt(hx: float, hy: float) -> Point:
        return (
            x + dir_sign * (hx * cos(angle) - hy * sin(angle)),
            y + hx * sin(angle) + hy * cos(angle),
        )

    if arm.palm >= arm.point:
        # Expressive open palm (Explaining Active)
        palm_poly = [
            hand_pt(-9, -8),
            hand_pt(4, -11),
            hand_pt(14, -7),
            hand_pt(14, 7),
            hand_pt(3, 11),
            hand_pt(-9, 8),
        ]
        ink.polygon(palm_poly, SHIRT, INK, 3.2)
        t0, t1, t2 = hand_pt(-1, -9), hand_pt(2, -21), hand_pt(8, -23)
        ink.curve(t0, t1, t2, INK, 8.6)
        ink.curve(t0, t1, t2, SHIRT, 4.2)
        for fy, length in ((-6.0, 24.0), (-0.5, 27.0), (5.0, 24.0), (9.5, 19.0)):
            f0, f1, f2 = hand_pt(11, fy), hand_pt(11 + length * 0.55, fy - 0.5), hand_pt(11 + length, fy - 1.5)
            ink.curve(f0, f1, f2, INK, 7.6)
            ink.curve(f0, f1, f2, SHIRT, 3.6)
        ink.oval(*hand_pt(2, 0), 10.5, 9.5, SHIRT)
        ink.curve(hand_pt(-2, 1), hand_pt(4, 2), hand_pt(9, 0), INK, 2.1)
    else:
        # Crisp pointing hand: curled palm/knuckles + clear extended index finger + thumb
        idx_reach = 17.0 + 18.0 * min(1.0, arm.point)
        p0, p1, p2 = hand_pt(6, -5.5), hand_pt(idx_reach * 0.65, -6.5), hand_pt(idx_reach, -7.0)
        ink.curve(p0, p1, p2, INK, 8.6)
        ink.curve(p0, p1, p2, SHIRT, 4.2)
        ink.oval(*hand_pt(1, 1), 12.0, 11.0, SHIRT, INK, 3.4)
        th0, th1, th2 = hand_pt(-2, -6), hand_pt(2, -14), hand_pt(7, -12)
        ink.curve(th0, th1, th2, INK, 7.2)
        ink.curve(th0, th1, th2, SHIRT, 3.4)
        for ky in (1.5, 6.5):
            ink.oval(*hand_pt(8, ky), 5.2, 3.8, SHIRT, INK, 2.6)


def _draw_arm(ink: _Ink, arm: Arm, side: int, shoulder: Point, move_x: float, move_y: float, tag=None) -> Point:
    """Draw smooth dark charcoal arm tube and hand, returning wrist position."""
    wrist = (arm.hand[0] + move_x, arm.hand[1] + move_y)
    elbow = (arm.elbow[0] + move_x * 0.72, arm.elbow[1] + move_y * 0.82)
    control = tuple(2.0 * j - (s + e) * 0.5 for s, j, e in zip(shoulder, elbow, wrist))
    ink.curve(shoulder, control, wrist, INK, 20.0)
    ink.curve(shoulder, control, wrist, LIMB_DARK, 11.0)
    if arm.clasp <= 0.55:
        _draw_hand(ink, arm, side, wrist, tag=tag)
    return wrist


def _premultiplied_rgba_crossfade(img_a: Image.Image, img_b: Image.Image, alpha: float) -> Image.Image:
    """Crossfade two isolated RGBA layers cleanly without dark-fringe haloing or opacity dips."""
    a = max(0.0, min(1.0, float(alpha)))
    if a <= 0.001:
        return img_a
    if a >= 0.999:
        return img_b
    mask_a = img_a.getchannel('A')
    mask_b = img_b.getchannel('A')
    bin_a = mask_a.point(lambda v: 255 if v > 0 else 0)
    bin_b = mask_b.point(lambda v: 255 if v > 0 else 0)
    rgb_a_raw = img_a.convert('RGB')
    rgb_b_raw = img_b.convert('RGB')
    clean_a = Image.composite(rgb_a_raw, rgb_b_raw, bin_a).convert('RGBA')
    clean_a.putalpha(mask_a)
    clean_b = Image.composite(rgb_b_raw, rgb_a_raw, bin_b).convert('RGBA')
    clean_b.putalpha(mask_b)
    return Image.blend(clean_a, clean_b, a)


def _render_single_finley_pose(
    pose_name: str,
    pose_elapsed: float,
    pointing_period: float,
    t: float,
    energy: float,
    active_speech: bool,
    mouth: float,
    blink: float,
    tie_hex: str,
    prop_color,
    prop_progress: float,
    *,
    inward_side: int = 0,
    aim_rig_target: Point | None = None,
    gaze_px: float | None = None,
    loop_settle_progress: float = 0.0,
) -> Image.Image:
    eff_name = resolve_inward_pose_name(pose_name, inward_side)
    pose = _sample_pose(eff_name, pose_elapsed, pointing_period)
    pose = _apply_inward_arm_aim(pose, eff_name, inward_side=inward_side, aim_rig_target=aim_rig_target)
    settle_damp = max(0.0, 1.0 - max(0.0, min(1.0, float(loop_settle_progress))))
    idle_drift = 2.5 * sin(tau * (t / 2.2)) * settle_damp
    breath = energy * 0.55
    thought = pose.look_up * (1.0 - ease_in_out_cubic(pose_elapsed / 0.65))
    nod = energy * 2.8 + breath * 1.4 - pose.look_up * 6.0 + thought * 2.8 + idle_drift

    shift = pose.lean * 22.0
    hip_y = 448.0 + pose.crouch + idle_drift * 0.35
    shirt_x = CENTER + shift
    shirt_top = 270.0 + pose.crouch * 0.65 + idle_drift * 0.85
    head_x = CENTER + shift * 1.15 + pose.yaw * 10.0 + thought * 1.5
    head_y = 180.0 + pose.crouch * 0.72 + nod

    ink = _Ink(scale=2)
    for side in (-1, 1):
        _draw_leg(ink, side, shirt_x, hip_y, pose.crouch, pose.yaw)

    _draw_shirt(
        ink,
        shirt_x,
        shirt_top,
        hip_y,
        pose.lean,
        pose.yaw,
        tie_hex,
        pose.tie_swing + pose.yaw * 4.0,
    )
    _draw_face(ink, pose, head_x, head_y, blink, mouth, pose.yaw, active_speech=active_speech, gaze_px=gaze_px)

    protected_pose = POSE_ALIASES.get(eff_name, eff_name) in (
        'stressed', 'stressed_pointing', 'thinking', 'confident', 'confident_rule', 'welcoming_open_hands',
        'pointing_a', 'pointing_b', 'pointing', 'pointing_loop', 'surprised',
    ) or (inward_side != 0 and eff_name in _INWARD_AIM_POSES)
    wrists: list[Point] = []
    for side, arm in ((-1, pose.left), (1, pose.right)):
        tag = None
        if prop_color and side == 1 and not protected_pose:
            lift = ease_out_back((prop_progress - 0.14) / 0.62)
            dip = ease_in_out_cubic(prop_progress / 0.14) * (1.0 - min(1.0, max(0.0, prop_progress - 0.14) / 0.22))
            arm = arm.blend(
                Arm((338, 356 - 24 * lift), (366, 326 - 62 * lift + 14 * dip), -20, palm=0.4),
                ease_in_out_cubic(prop_progress / 0.14),
            )
            tag = (prop_color, lift) if prop_progress >= 0.14 else None
        gesture = pose.gesture * (2.5 * energy)
        shoulder = (shirt_x + side * (46.0 - 8.0 * abs(pose.yaw)), shirt_top + 34.0)
        move_y = pose.crouch * 0.65 + idle_drift * 0.85 + thought * 1.8 - gesture
        wrists.append(_draw_arm(ink, arm, side, shoulder, shift * 0.72, move_y, tag))

    if (pose.left.clasp + pose.right.clasp) * 0.5 > 0.55 and len(wrists) == 2:
        _draw_clasped_hands(ink, wrists[0], wrists[1])

    return ink.image


def render_finley_rig(
    pose_a: str,
    pose_b: str,
    blend_t: float,
    is_speaking: bool,
    frame_idx: int,
    *,
    fps: float = 30,
    pose_elapsed: float = 0.0,
    previous_pose_elapsed: float = 0.0,
    pointing_period: float = 2.4,
    speech_energy: float | None = None,
    tie_hex: str = TIE_BLUE,
    prop_color=None,
    prop_progress: float = 0.0,
    inward_side: int = 0,
    prev_inward_side: int | None = None,
    aim_rig_target: Point | None = None,
    gaze_px: float | None = None,
    loop_settle_progress: float = 0.0,
) -> Image.Image:
    t = frame_idx / fps
    raw_energy = float(is_speaking) if speech_energy is None else max(0.0, float(speech_energy))
    active_speech = bool(is_speaking) and raw_energy > 0.05
    energy = raw_energy if active_speech else 0.0
    if active_speech:
        syllable = 0.50 + 0.50 * sin(t * 21.0 + 0.75 * sin(t * 8.2))
        mouth = max(0.0, min(1.0, energy * (0.42 + 0.68 * syllable)))
    else:
        mouth = 0.0
    settle_damp = max(0.0, 1.0 - max(0.0, min(1.0, float(loop_settle_progress))))
    blink_wave = ((t + 1.45 + 0.23 * sin(t * 0.7)) % 4.1) - 2.05
    blink = ease_in_out_cubic(1.0 - abs(blink_wave) / 0.092) * settle_damp

    side_a = inward_side if prev_inward_side is None else prev_inward_side
    resolved_a = resolve_inward_pose_name(pose_a, side_a)
    resolved_b = resolve_inward_pose_name(pose_b, inward_side)
    if resolved_a == resolved_b or blend_t >= 0.999:
        return _render_single_finley_pose(
            pose_b, pose_elapsed, pointing_period, t, energy, active_speech, mouth, blink,
            tie_hex, prop_color, prop_progress,
            inward_side=inward_side, aim_rig_target=aim_rig_target, gaze_px=gaze_px,
            loop_settle_progress=loop_settle_progress,
        )
    if blend_t <= 0.001:
        return _render_single_finley_pose(
            pose_a, previous_pose_elapsed, pointing_period, t, energy, active_speech, mouth, blink,
            tie_hex, prop_color, prop_progress,
            inward_side=side_a, aim_rig_target=aim_rig_target, gaze_px=gaze_px,
            loop_settle_progress=loop_settle_progress,
        )

    img_a = _render_single_finley_pose(
        pose_a, previous_pose_elapsed, pointing_period, t, energy, active_speech, mouth, blink,
        tie_hex, prop_color, prop_progress,
        inward_side=side_a, aim_rig_target=aim_rig_target, gaze_px=gaze_px,
        loop_settle_progress=loop_settle_progress,
    )
    img_b = _render_single_finley_pose(
        pose_b, pose_elapsed, pointing_period, t, energy, active_speech, mouth, blink,
        tie_hex, prop_color, prop_progress,
        inward_side=inward_side, aim_rig_target=aim_rig_target, gaze_px=gaze_px,
        loop_settle_progress=loop_settle_progress,
    )
    alpha = max(0.0, min(1.0, ease_in_out_cubic(blend_t)))
    return _premultiplied_rgba_crossfade(img_a, img_b, alpha)
