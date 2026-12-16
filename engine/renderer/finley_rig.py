"""Parametric 2x-supersampled Finley character rig matching the official 6-pose model sheet."""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import atan2, cos, degrees, radians, sin, tau

from PIL import Image, ImageDraw

from engine.renderer.design_tokens import cubic_bezier_ease

# Official Finley Model Sheet Palette
INK = '#1C1B19'
HEAD_FILL = '#FAF8F3'
HEAD_SHADE = '#E6E2D8'
SHIRT = '#FAF8F3'
SHIRT_SHADE = '#E6E2D8'
LIMB_DARK = '#484847'
LIMB_CHARCOAL = '#484847'
TIE_BLUE = '#3464AF'
TIE_SHADOW = '#264C8A'
MOUTH_DARK = '#2B2623'
TONGUE = '#C86D5B'
SWEAT_BLUE = '#6BAED6'
SWEAT_EDGE = '#1C1B19'
GROUND_SHADOW_RGBA = (28, 27, 25, 36)  # rgba(28, 27, 25, 0.14)

STROKE_1X = 3.5
UPPER_ARM_LEN = 62.0
FOREARM_LEN = 58.0

WIDTH, HEIGHT = 480, 760
CENTER = WIDTH / 2
HEAD_TOP_NORM = 80 / HEIGHT
FEET_BOT_NORM = 665 / HEIGHT

Point = tuple[float, float]


def _mix(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def ease_in_out_cubic(t: float) -> float:
    return cubic_bezier_ease(t)


def ease_out_back(t: float) -> float:
    return cubic_bezier_ease(t)


def hermite_follow_through(t: float, follow_through: float = 0.05) -> float:
    """Critically-damped cubic Hermite curve with subtle 5% follow-through settling to 1.0."""
    u = _clamp(t, 0.0, 1.0)
    base = u * u * (3.0 - 2.0 * u)
    if follow_through <= 0.0:
        return base
    # 9.4 * u^4 * (1 - u)^2 peaks cleanly at +0.050 around u=0.82 with zero slope at u=0 and u=1.
    coeff = 9.4 * (follow_through / 0.05)
    return base + coeff * (u ** 4) * ((1.0 - u) ** 2)


@dataclass(frozen=True)
class Arm:
    """Compatibility & FK arm view exposing hand coords, wrist angle, and hand-shape weights."""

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


@dataclass(frozen=True)
class Pose:
    """Continuous parametric joint-angle specification for Finley."""

    left_shoulder_deg: float
    left_elbow_deg: float
    left_wrist_deg: float
    left_hand_shape: str
    right_shoulder_deg: float
    right_elbow_deg: float
    right_wrist_deg: float
    right_hand_shape: str
    head_tilt_deg: float = 0.0
    head_nod_y: float = 0.0
    torso_bob_y: float = 0.0
    torso_lean_deg: float = 0.0
    tie_swing_deg: float = 0.0
    brow_raise: float = 0.1
    eye_openness: float = 1.0
    pupil_dx: float = 0.0
    yaw: float = 0.0
    look_up: float = 0.0
    crouch: float = 0.0
    knee_inward: float = 0.0
    smile: float = 0.55
    brow_asym: float = 0.0
    brow_worry: float = 0.0
    confident_eyes: float = 0.0
    sweat: float = 0.0
    gesture: float = 0.0
    cross_right_arm: bool = False
    mouth_open_bias: float = 0.0

    @property
    def lean(self) -> float:
        return self.torso_lean_deg / 18.0

    @property
    def brow(self) -> float:
        return -self.brow_worry if self.brow_worry > 0.1 else self.brow_raise

    def _arm_fk(self, side: int) -> Arm:
        sh_deg = self.left_shoulder_deg if side < 0 else self.right_shoulder_deg
        el_deg = self.left_elbow_deg if side < 0 else self.right_elbow_deg
        wr_deg = self.left_wrist_deg if side < 0 else self.right_wrist_deg
        shape = self.left_hand_shape if side < 0 else self.right_hand_shape

        shift_x = sin(radians(self.torso_lean_deg)) * 22.0
        shirt_x = CENTER + shift_x
        shirt_top = 262.0 + self.crouch * 0.65 + self.torso_bob_y
        sx = shirt_x + side * (44.0 - 7.0 * abs(self.yaw))
        sy = shirt_top + 30.0

        r_sh = radians(sh_deg)
        ex = sx + UPPER_ARM_LEN * side * sin(r_sh)
        ey = sy + UPPER_ARM_LEN * cos(r_sh)

        fore_deg = sh_deg + el_deg
        r_fo = radians(fore_deg)
        hx = ex + FOREARM_LEN * side * sin(r_fo)
        hy = ey + FOREARM_LEN * cos(r_fo)

        return Arm(
            elbow=(ex, ey),
            hand=(hx, hy),
            angle=wr_deg,
            palm=1.0 if shape == 'palm' else 0.0,
            point=1.0 if shape in ('point', 'point_cross') else 0.0,
            clasp=1.0 if shape == 'clasp' else 0.0,
            hip=1.0 if shape == 'hip' else 0.0,
            chin=1.0 if shape == 'chin' else 0.0,
            cup_head=1.0 if shape == 'cup_head' else 0.0,
            relaxed=1.0 if shape == 'relaxed' else 0.0,
            cross_point=1.0 if (shape == 'point_cross' or (side > 0 and self.cross_right_arm)) else 0.0,
        )

    @property
    def left(self) -> Arm:
        return self._arm_fk(-1)

    @property
    def right(self) -> Arm:
        return self._arm_fk(1)

    def blend(self, other: 'Pose', t: float, *, primary_t: float | None = None) -> 'Pose':
        """Interpolate continuously across all joint angles without bitmap crossfading."""
        u = _clamp(t, 0.0, 1.3)
        pu = _clamp(primary_t if primary_t is not None else t, 0.0, 1.05)

        # Keep primary arm swing bounded cleanly while secondary tilt/tie/wrist carry follow-through.
        def _mix_arm_deg(a: float, b: float) -> float:
            delta = abs(b - a)
            eff_u = pu if delta <= 105.0 else _clamp(pu, 0.0, 1.0)
            return _mix(a, b, eff_u)

        return Pose(
            left_shoulder_deg=_mix_arm_deg(self.left_shoulder_deg, other.left_shoulder_deg),
            left_elbow_deg=_mix_arm_deg(self.left_elbow_deg, other.left_elbow_deg),
            left_wrist_deg=_mix(self.left_wrist_deg, other.left_wrist_deg, u),
            left_hand_shape=self.left_hand_shape if pu < 0.5 else other.left_hand_shape,
            right_shoulder_deg=_mix_arm_deg(self.right_shoulder_deg, other.right_shoulder_deg),
            right_elbow_deg=_mix_arm_deg(self.right_elbow_deg, other.right_elbow_deg),
            right_wrist_deg=_mix(self.right_wrist_deg, other.right_wrist_deg, u),
            right_hand_shape=self.right_hand_shape if pu < 0.5 else other.right_hand_shape,
            head_tilt_deg=_mix(self.head_tilt_deg, other.head_tilt_deg, u),
            head_nod_y=_mix(self.head_nod_y, other.head_nod_y, u),
            torso_bob_y=_mix(self.torso_bob_y, other.torso_bob_y, _clamp(pu, 0.0, 1.0)),
            torso_lean_deg=_mix(self.torso_lean_deg, other.torso_lean_deg, u),
            tie_swing_deg=_mix(self.tie_swing_deg, other.tie_swing_deg, u),
            brow_raise=_mix(self.brow_raise, other.brow_raise, _clamp(pu, 0.0, 1.0)),
            eye_openness=_mix(self.eye_openness, other.eye_openness, _clamp(pu, 0.0, 1.0)),
            pupil_dx=_mix(self.pupil_dx, other.pupil_dx, _clamp(pu, 0.0, 1.0)),
            yaw=_mix(self.yaw, other.yaw, _clamp(pu, 0.0, 1.0)),
            look_up=_mix(self.look_up, other.look_up, _clamp(pu, 0.0, 1.0)),
            crouch=_mix(self.crouch, other.crouch, _clamp(pu, 0.0, 1.0)),
            knee_inward=_mix(self.knee_inward, other.knee_inward, _clamp(pu, 0.0, 1.0)),
            smile=_mix(self.smile, other.smile, _clamp(pu, 0.0, 1.0)),
            brow_asym=_mix(self.brow_asym, other.brow_asym, _clamp(pu, 0.0, 1.0)),
            brow_worry=_mix(self.brow_worry, other.brow_worry, _clamp(pu, 0.0, 1.0)),
            confident_eyes=_mix(self.confident_eyes, other.confident_eyes, _clamp(pu, 0.0, 1.0)),
            sweat=_mix(self.sweat, other.sweat, _clamp(pu, 0.0, 1.0)),
            gesture=_mix(self.gesture, other.gesture, _clamp(pu, 0.0, 1.0)),
            cross_right_arm=(self.cross_right_arm if pu < 0.5 else other.cross_right_arm),
            mouth_open_bias=_mix(self.mouth_open_bias, other.mouth_open_bias, _clamp(pu, 0.0, 1.0)),
        )

    def mirrored(self) -> 'Pose':
        return replace(
            self,
            left_shoulder_deg=self.right_shoulder_deg,
            left_elbow_deg=self.right_elbow_deg,
            left_wrist_deg=self.right_wrist_deg,
            left_hand_shape='point' if self.right_hand_shape == 'point_cross' else self.right_hand_shape,
            right_shoulder_deg=self.left_shoulder_deg,
            right_elbow_deg=self.left_elbow_deg,
            right_wrist_deg=self.left_wrist_deg,
            right_hand_shape=self.left_hand_shape,
            head_tilt_deg=-self.head_tilt_deg,
            torso_lean_deg=-self.torso_lean_deg,
            tie_swing_deg=-self.tie_swing_deg,
            pupil_dx=-self.pupil_dx,
            yaw=-self.yaw,
            cross_right_arm=False,
        )


# ---------------------------------------------------------------------------
# Official 6 Canonical Poses + Supporting Editorial Poses
# ---------------------------------------------------------------------------
NEUTRAL = Pose(
    left_shoulder_deg=34.0, left_elbow_deg=-94.0, left_wrist_deg=12.0, left_hand_shape='clasp',
    right_shoulder_deg=34.0, right_elbow_deg=-94.0, right_wrist_deg=12.0, right_hand_shape='clasp',
    smile=0.55, brow_raise=0.10, eye_openness=1.0, pupil_dx=0.0,
)

THINKING = Pose(
    left_shoulder_deg=12.0, left_elbow_deg=-8.0, left_wrist_deg=5.0, left_hand_shape='relaxed',
    right_shoulder_deg=34.0, right_elbow_deg=158.0, right_wrist_deg=-15.0, right_hand_shape='chin',
    head_tilt_deg=-4.0, yaw=0.72, look_up=0.45, torso_lean_deg=-1.5,
    brow_raise=0.45, eye_openness=1.0, pupil_dx=4.2, smile=0.06, gesture=0.10,
)

EXPLAINING = Pose(
    left_shoulder_deg=72.0, left_elbow_deg=44.0, left_wrist_deg=-26.0, left_hand_shape='palm',
    right_shoulder_deg=72.0, right_elbow_deg=44.0, right_wrist_deg=-26.0, right_hand_shape='palm',
    brow_raise=0.42, eye_openness=1.04, pupil_dx=0.0, smile=0.74,
    tie_swing_deg=11.0, gesture=1.0, mouth_open_bias=0.36,
)

STRESSED = Pose(
    left_shoulder_deg=108.0, left_elbow_deg=88.0, left_wrist_deg=0.0, left_hand_shape='cup_head',
    right_shoulder_deg=108.0, right_elbow_deg=88.0, right_wrist_deg=0.0, right_hand_shape='cup_head',
    head_tilt_deg=-2.0, torso_lean_deg=-1.5, crouch=18.0, knee_inward=1.0,
    brow_raise=0.0, brow_worry=1.0, eye_openness=1.18, smile=-0.95, sweat=1.0, gesture=0.15,
)

CONFIDENT = Pose(
    left_shoulder_deg=44.0, left_elbow_deg=-96.0, left_wrist_deg=15.0, left_hand_shape='hip',
    right_shoulder_deg=66.0, right_elbow_deg=76.0, right_wrist_deg=-38.0, right_hand_shape='point',
    head_tilt_deg=2.0, yaw=0.16, torso_lean_deg=-1.5,
    brow_raise=0.25, brow_asym=1.0, confident_eyes=1.0, eye_openness=0.92,
    pupil_dx=1.5, smile=0.72, gesture=0.30,
)

WELCOMING_OPEN_HANDS = Pose(
    left_shoulder_deg=66.0, left_elbow_deg=34.0, left_wrist_deg=-18.0, left_hand_shape='palm',
    right_shoulder_deg=66.0, right_elbow_deg=34.0, right_wrist_deg=-18.0, right_hand_shape='palm',
    brow_raise=0.20, smile=0.66, gesture=0.45,
)

CONFIDENT_RULE = Pose(
    left_shoulder_deg=64.0, left_elbow_deg=32.0, left_wrist_deg=-16.0, left_hand_shape='palm',
    right_shoulder_deg=64.0, right_elbow_deg=32.0, right_wrist_deg=-16.0, right_hand_shape='palm',
    brow_raise=0.25, brow_asym=1.0, confident_eyes=1.0, eye_openness=0.94, smile=0.70, gesture=0.35,
)

# Pointing Loop A (Right-Stage pointing left: viewer-left horizontal -x, viewer-right across chest -x)
POINT_A = Pose(
    left_shoulder_deg=88.0, left_elbow_deg=8.0, left_wrist_deg=-4.0, left_hand_shape='point',
    right_shoulder_deg=-18.0, right_elbow_deg=-72.0, right_wrist_deg=-4.0, right_hand_shape='point_cross',
    yaw=-0.42, torso_lean_deg=-2.5, brow_raise=0.24, pupil_dx=-3.5, smile=0.56, gesture=0.20,
    cross_right_arm=True,
)

# Pointing Loop B (Left-Stage pointing right: viewer-left on hip, viewer-right horizontal +x)
POINT_B = Pose(
    left_shoulder_deg=44.0, left_elbow_deg=-96.0, left_wrist_deg=15.0, left_hand_shape='hip',
    right_shoulder_deg=88.0, right_elbow_deg=8.0, right_wrist_deg=-4.0, right_hand_shape='point',
    yaw=0.42, torso_lean_deg=2.5, brow_raise=0.24, pupil_dx=3.5, smile=0.56, gesture=0.20,
)

CHART_RIGHT = Pose(
    left_shoulder_deg=44.0, left_elbow_deg=-96.0, left_wrist_deg=15.0, left_hand_shape='hip',
    right_shoulder_deg=82.0, right_elbow_deg=20.0, right_wrist_deg=-14.0, right_hand_shape='point',
    yaw=0.62, torso_lean_deg=3.2, brow_raise=0.30, pupil_dx=3.5, smile=0.66, gesture=0.24,
)

CHART_LEFT = CHART_RIGHT.mirrored()

SURPRISED = Pose(
    left_shoulder_deg=86.0, left_elbow_deg=60.0, left_wrist_deg=-34.0, left_hand_shape='palm',
    right_shoulder_deg=86.0, right_elbow_deg=60.0, right_wrist_deg=-34.0, right_hand_shape='palm',
    yaw=0.05, crouch=-3.0, brow_raise=0.90, eye_openness=1.18, smile=0.14, gesture=0.80,
)

POSE_PARAMS = {
    'neutral': NEUTRAL,
    'thinking': THINKING,
    'thinking_chin': THINKING,
    'explaining': EXPLAINING,
    'welcoming_open_hands': WELCOMING_OPEN_HANDS,
    'stressed': STRESSED,
    'stressed_pointing': replace(POINT_B, smile=-0.85, brow_worry=0.95, sweat=0.65, crouch=10.0, knee_inward=0.5),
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
    'looking_left': replace(NEUTRAL, yaw=-0.65, torso_lean_deg=-2.5, brow_raise=0.26, pupil_dx=-3.5),
    'looking_right': replace(NEUTRAL, yaw=0.65, torso_lean_deg=2.5, brow_raise=0.26, pupil_dx=3.5),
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
    """Aim Finley's inward arm cleanly in FK joint space toward the target card's active row."""
    if inward_side == 0:
        return pose
    resolved = resolve_inward_pose_name(pose_name, inward_side)
    if resolved not in _INWARD_AIM_POSES:
        return pose

    shift_x = sin(radians(pose.torso_lean_deg)) * 22.0
    shirt_top = 262.0 + pose.crouch * 0.65 + pose.torso_bob_y
    if inward_side > 0:
        sx = CENTER + shift_x + (44.0 - 7.0 * abs(pose.yaw))
        sy = shirt_top + 30.0
        if aim_rig_target is not None:
            dx = max(40.0, aim_rig_target[0] - sx)
            dy = aim_rig_target[1] - sy
            aim_deg = _clamp(degrees(atan2(dy, dx)), -48.0, 18.0)
        else:
            aim_deg = -14.0
        # Convert screen angle (0=+x, -90=up) to FK angle (0=+y down, +90=+x horizontal, +135=up-right)
        fk_aim = 90.0 - aim_deg
        sh_deg = _clamp(fk_aim - 16.0, 58.0, 108.0)
        el_deg = _clamp(fk_aim - sh_deg + 8.0, 4.0, 32.0)
        hand_shape = 'palm' if resolved == 'explaining' else 'point'
        return replace(
            pose,
            left_shoulder_deg=44.0, left_elbow_deg=-96.0, left_wrist_deg=15.0, left_hand_shape='hip',
            right_shoulder_deg=sh_deg, right_elbow_deg=el_deg, right_wrist_deg=aim_deg, right_hand_shape=hand_shape,
            yaw=max(0.32, abs(pose.yaw) if pose.yaw != 0.0 else 0.45),
            torso_lean_deg=max(1.4, pose.torso_lean_deg),
            pupil_dx=max(2.0, pose.pupil_dx),
        )

    # Mirror for right-stage standing (inward_side < 0 -> extend viewer-left arm -x)
    sx = CENTER + shift_x - (44.0 - 7.0 * abs(pose.yaw))
    sy = shirt_top + 30.0
    if aim_rig_target is not None:
        dx = max(40.0, sx - aim_rig_target[0])
        dy = aim_rig_target[1] - sy
        aim_deg = _clamp(degrees(atan2(dy, dx)), -48.0, 18.0)
    else:
        aim_deg = -14.0
    fk_aim = 90.0 - aim_deg
    sh_deg = _clamp(fk_aim - 16.0, 58.0, 108.0)
    el_deg = _clamp(fk_aim - sh_deg + 8.0, 4.0, 32.0)
    hand_shape = 'palm' if resolved == 'explaining' else 'point'
    if resolved in ('pointing_a', 'pointing_left'):
        return replace(
            pose,
            left_shoulder_deg=sh_deg, left_elbow_deg=el_deg, left_wrist_deg=aim_deg, left_hand_shape=hand_shape,
            right_shoulder_deg=POINT_A.right_shoulder_deg,
            right_elbow_deg=POINT_A.right_elbow_deg,
            right_wrist_deg=POINT_A.right_wrist_deg,
            right_hand_shape=POINT_A.right_hand_shape,
            cross_right_arm=True,
            yaw=-max(0.32, abs(pose.yaw) if pose.yaw != 0.0 else 0.45),
            torso_lean_deg=-max(1.4, abs(pose.torso_lean_deg)),
            pupil_dx=-max(2.0, abs(pose.pupil_dx)),
        )
    return replace(
        pose,
        left_shoulder_deg=sh_deg, left_elbow_deg=el_deg, left_wrist_deg=aim_deg, left_hand_shape=hand_shape,
        right_shoulder_deg=44.0, right_elbow_deg=-96.0, right_wrist_deg=15.0, right_hand_shape='hip',
        yaw=-max(0.32, abs(pose.yaw) if pose.yaw != 0.0 else 0.45),
        torso_lean_deg=-max(1.4, abs(pose.torso_lean_deg)),
        pupil_dx=-max(2.0, abs(pose.pupil_dx)),
    )


def _sample_pose(name: str, elapsed: float, loop_period: float) -> Pose:
    name = POSE_ALIASES.get(name, name)
    if name == 'pointing_loop':
        phase = (max(0.0, elapsed) / max(0.2, loop_period)) % 1.0
        right_weight = (
            ease_in_out_cubic((phase - 0.13) / 0.37)
            if phase < 0.5
            else 1.0 - ease_in_out_cubic((phase - 0.63) / 0.37)
        )
        return POINT_A.blend(POINT_B, right_weight, primary_t=right_weight)
    if name.startswith('explaining_') and name.rsplit('_', 1)[1].isdigit():
        return EXPLAINING
    return POSE_PARAMS.get(name, NEUTRAL)


def recommended_transition_sec(
    pose_a: str,
    pose_b: str,
    *,
    fps: float = 60.0,
    inward_side_a: int = 0,
    inward_side_b: int = 0,
    aim_rig_target: Point | None = None,
    base_sec: float = 0.32,
    max_deg_per_frame: float | None = None,
) -> float:
    """Return 0.32s for normal swaps and safely stretch >115deg elbow flips to stay <=585deg/sec."""
    ra = resolve_inward_pose_name(pose_a, inward_side_a)
    rb = resolve_inward_pose_name(pose_b, inward_side_b)
    if ra == rb and inward_side_a == inward_side_b:
        return base_sec
    pa = _apply_inward_arm_aim(_sample_pose(ra, 0.0, 2.4), ra, inward_side=inward_side_a, aim_rig_target=aim_rig_target)
    pb = _apply_inward_arm_aim(_sample_pose(rb, 0.0, 2.4), rb, inward_side=inward_side_b, aim_rig_target=aim_rig_target)
    max_delta = max(
        abs(pb.left_shoulder_deg - pa.left_shoulder_deg),
        abs(pb.left_elbow_deg - pa.left_elbow_deg),
        abs(pb.right_shoulder_deg - pa.right_shoulder_deg),
        abs(pb.right_elbow_deg - pa.right_elbow_deg),
        abs(pb.left_wrist_deg - pa.left_wrist_deg),
        abs(pb.right_wrist_deg - pa.right_wrist_deg),
    )
    eff_max_per_frame = float(max_deg_per_frame) if max_deg_per_frame is not None else (585.0 / max(1.0, float(fps)))
    # Hermite curve max derivative is ~1.56; require peak delta/frame <= eff_max_per_frame.
    need_sec = (max_delta * 1.56) / max(1.0, eff_max_per_frame * max(1.0, float(fps)))
    return max(float(base_sec), need_sec)


def _resolve_active_joint_pose(
    pose_a: str,
    pose_b: str,
    blend_t: float,
    is_speaking: bool,
    frame_idx: int,
    *,
    fps: float = 60.0,
    pose_elapsed: float = 0.0,
    previous_pose_elapsed: float = 0.0,
    pointing_period: float = 2.4,
    speech_energy: float | None = None,
    inward_side: int = 0,
    prev_inward_side: int | None = None,
    aim_rig_target: Point | None = None,
    gaze_px: float | None = None,
    loop_settle_progress: float = 0.0,
    word_timings: list[dict] | None = None,
    current_t: float | None = None,
    torso_lean_override_deg: float = 0.0,
    step_bounce_y: float = 0.0,
) -> tuple[Pose, str, float, float, float, bool]:
    """Compute final interpolated FK joint pose + living idle breathing, blinks, and speech nods."""
    t = frame_idx / max(1.0, float(fps))
    raw_energy = float(is_speaking) if speech_energy is None else max(0.0, float(speech_energy))
    active_speech = bool(is_speaking) and raw_energy > 0.05
    energy = raw_energy if active_speech else 0.0
    if active_speech:
        syllable = 0.50 + 0.50 * sin(t * 21.0 + 0.75 * sin(t * 8.2))
        mouth = _clamp(energy * (0.42 + 0.68 * syllable), 0.0, 1.0)
    else:
        mouth = 0.0

    side_a = inward_side if prev_inward_side is None else prev_inward_side
    resolved_a = resolve_inward_pose_name(pose_a, side_a)
    resolved_b = resolve_inward_pose_name(pose_b, inward_side)
    pa = _apply_inward_arm_aim(_sample_pose(resolved_a, previous_pose_elapsed, pointing_period), resolved_a,
                               inward_side=side_a, aim_rig_target=aim_rig_target)
    pb = _apply_inward_arm_aim(_sample_pose(resolved_b, pose_elapsed, pointing_period), resolved_b,
                               inward_side=inward_side, aim_rig_target=aim_rig_target)

    u = _clamp(blend_t, 0.0, 1.0)
    if resolved_a == resolved_b and side_a == inward_side:
        pose = pb
    elif u >= 0.999:
        pose = pb
    elif u <= 0.001:
        pose = pa
    else:
        follow = hermite_follow_through(u, follow_through=0.05)
        prim = hermite_follow_through(u, follow_through=0.0)
        pose = pa.blend(pb, follow, primary_t=prim)

    # Continuous living idle motion (3.2s sinusoidal breathing +/-2.2px, 3.6s 4-frame eye blinks, speech stress nods)
    settle_damp = max(0.0, 1.0 - _clamp(loop_settle_progress, 0.0, 1.0))
    # Smooth envelope at t=0 (frame 0) so Frame 0 == Frame N-1 exact seamless loop
    start_damp = _clamp(t / 0.35, 0.0, 1.0) if t < 0.35 else 1.0
    env_damp = settle_damp * start_damp

    breath_bob = 2.2 * sin(tau * t / 3.2) * env_damp
    # 3.6s natural 0.14s eye blink, suppressed during stressed wide-eye beats and loop endpoints
    blink_dur = 0.14
    blink_phase = (t + 1.35) % 3.6
    if pose.sweat > 0.30 or pose.eye_openness > 1.08 or env_damp < 0.5:
        blink = 0.0
    elif blink_phase < blink_dur:
        blink = sin(3.14159265 * blink_phase / blink_dur) * env_damp
    else:
        blink = 0.0

    # Speech-driven 3.5 deg head nods & 4.0 deg wrist emphasis pulses on stressed words in word_timings
    stress_pulse = 0.0
    if active_speech:
        t_eval = float(current_t) if current_t is not None else t
        if word_timings:
            for wt in word_timings:
                if not isinstance(wt, dict) or 'start' not in wt or 'end' not in wt:
                    continue
                ws, we = float(wt['start']), float(wt['end'])
                word_s = str(wt.get('word', ''))
                is_stressed = (
                    any(ch.isdigit() or ch in '$£%!' for ch in word_s)
                    or len(word_s.strip('.,!?;:')) >= 5
                )
                if is_stressed and ws - 0.03 <= t_eval <= we + 0.08:
                    local_u = _clamp((t_eval - ws) / max(0.08, we - ws), 0.0, 1.0)
                    stress_pulse = max(stress_pulse, sin(3.14159265 * local_u))
        if stress_pulse <= 0.01 and energy > 0.35:
            stress_pulse = max(0.0, sin(t * 9.5)) * energy

    nod_deg = 1.0 * stress_pulse * env_damp
    nod_y = (1.6 * energy + 2.0 * stress_pulse) * env_damp
    wrist_pulse_deg = 4.0 * stress_pulse * env_damp

    eff_lean = _clamp(pose.torso_lean_deg + float(torso_lean_override_deg) * env_damp, -8.0, 8.0)
    # Tie pendulum swing (+/-14 deg) proportional to torso lean/velocity and gestures
    tie_dyn = _clamp(
        pose.tie_swing_deg - eff_lean * 1.45 + pose.gesture * 5.0 * sin(tau * t / 2.6) * env_damp,
        -14.0,
        14.0,
    )
    eff_pupil_dx = float(gaze_px) if gaze_px is not None else pose.pupil_dx
    # Calm, steady head posture: 75% less face wobble, max angle <= +/-1.5 degrees.
    eff_head_tilt = _clamp(pose.head_tilt_deg * 0.25 + nod_deg, -1.5, 1.5)
    eff_pose = replace(
        pose,
        head_tilt_deg=eff_head_tilt,
        head_nod_y=pose.head_nod_y + nod_y,
        torso_bob_y=pose.torso_bob_y + breath_bob + float(step_bounce_y) * env_damp,
        torso_lean_deg=eff_lean,
        tie_swing_deg=tie_dyn,
        left_wrist_deg=pose.left_wrist_deg + (wrist_pulse_deg if pose.left_hand_shape in ('palm', 'point') else 0.0),
        right_wrist_deg=pose.right_wrist_deg + (wrist_pulse_deg if pose.right_hand_shape in ('palm', 'point', 'point_cross') else 0.0),
        pupil_dx=eff_pupil_dx,
    )
    return eff_pose, resolved_b, energy, mouth, blink, active_speech


def get_finley_joint_state(
    pose_a: str,
    pose_b: str = '',
    blend_t: float = 1.0,
    is_speaking: bool = False,
    frame_idx: int = 0,
    *,
    fps: float = 60.0,
    pose_elapsed: float = 0.0,
    previous_pose_elapsed: float = 0.0,
    pointing_period: float = 2.4,
    speech_energy: float | None = None,
    inward_side: int = 0,
    prev_inward_side: int | None = None,
    aim_rig_target: Point | None = None,
    gaze_px: float | None = None,
    loop_settle_progress: float = 0.0,
    word_timings: list[dict] | None = None,
    current_t: float | None = None,
    torso_lean_override_deg: float = 0.0,
    step_bounce_y: float = 0.0,
) -> dict:
    """Return all 16 continuous parametric joint fields for telemetry & smoothness QA."""
    pb_name = pose_b or pose_a
    eff_pose, _, _, _, _, _ = _resolve_active_joint_pose(
        pose_a, pb_name, blend_t, is_speaking, frame_idx,
        fps=fps, pose_elapsed=pose_elapsed, previous_pose_elapsed=previous_pose_elapsed,
        pointing_period=pointing_period, speech_energy=speech_energy,
        inward_side=inward_side, prev_inward_side=prev_inward_side,
        aim_rig_target=aim_rig_target, gaze_px=gaze_px,
        loop_settle_progress=loop_settle_progress,
        word_timings=word_timings, current_t=current_t,
        torso_lean_override_deg=torso_lean_override_deg, step_bounce_y=step_bounce_y,
    )
    return {
        'left_shoulder_deg': round(eff_pose.left_shoulder_deg, 3),
        'left_elbow_deg': round(eff_pose.left_elbow_deg, 3),
        'left_wrist_deg': round(eff_pose.left_wrist_deg, 3),
        'left_hand_shape': eff_pose.left_hand_shape,
        'right_shoulder_deg': round(eff_pose.right_shoulder_deg, 3),
        'right_elbow_deg': round(eff_pose.right_elbow_deg, 3),
        'right_wrist_deg': round(eff_pose.right_wrist_deg, 3),
        'right_hand_shape': eff_pose.right_hand_shape,
        'head_tilt_deg': round(eff_pose.head_tilt_deg, 3),
        'head_nod_y': round(eff_pose.head_nod_y, 3),
        'torso_bob_y': round(eff_pose.torso_bob_y, 3),
        'torso_lean_deg': round(eff_pose.torso_lean_deg, 3),
        'tie_swing_deg': round(eff_pose.tie_swing_deg, 3),
        'brow_raise': round(eff_pose.brow_raise, 3),
        'eye_openness': round(eff_pose.eye_openness, 3),
        'pupil_dx': round(eff_pose.pupil_dx, 3),
    }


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
    lw_rig = pose.left.hand
    rw_rig = pose.right.hand
    scale = float(size) / HEIGHT
    lw = (finley_cx + (lw_rig[0] - CENTER) * scale, finley_y + lw_rig[1] * scale)
    rw = (finley_cx + (rw_rig[0] - CENTER) * scale, finley_y + rw_rig[1] * scale)
    return lw, rw


def _quadratic(start: Point, control: Point, end: Point, steps: int = 24) -> list[Point]:
    points = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        points.append((
            u * u * start[0] + 2.0 * u * t * control[0] + t * t * end[0],
            u * u * start[1] + 2.0 * u * t * control[1] + t * t * end[1],
        ))
    return points


class _Ink:
    """2x supersampled anti-aliased vector drawing helper in canonical rig coordinates."""

    def __init__(self, scale: int = 2):
        self.scale = scale
        self.image = Image.new('RGBA', (WIDTH * scale, HEIGHT * scale), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)

    def _pt(self, p: Point) -> tuple[float, float]:
        return (p[0] * self.scale, p[1] * self.scale)

    def _pts(self, points) -> list[tuple[float, float]]:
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
        pts = self._pts(points)
        if fill is not None:
            self.draw.polygon(pts, fill=fill)
        if outline is not None and len(pts) >= 2:
            w_px = max(1, round(width * self.scale))
            self.draw.line(pts + [pts[0]], fill=outline, width=w_px, joint='curve')

    def pill(self, box: list[Point], radius: float, fill: str | None,
             outline: str | None = None, width: float = 1.0) -> None:
        self.draw.rounded_rectangle(
            self._pts(box),
            radius=round(radius * self.scale),
            fill=fill,
            outline=outline,
            width=max(1, round(width * self.scale)),
        )

    def _sweep_tapered_path(self, pts: list[Point], radii: list[float], color: str) -> None:
        """Draw a smooth tapered capsule chain using tangent quads and rounded node caps."""
        if not pts:
            return
        for (px, py), r in zip(pts, radii):
            self.oval(px, py, r, r, color)
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            r0, r1 = radii[i], radii[i + 1]
            dx, dy = x1 - x0, y1 - y0
            dist = (dx * dx + dy * dy) ** 0.5
            if dist < 1e-4:
                continue
            nx, ny = -dy / dist, dx / dist
            quad = [
                (x0 + nx * r0, y0 + ny * r0),
                (x1 + nx * r1, y1 + ny * r1),
                (x1 - nx * r1, y1 - ny * r1),
                (x0 - nx * r0, y0 - ny * r0),
            ]
            self.draw.polygon(self._pts(quad), fill=color)

    def tube(self, start: Point, control: Point, end: Point,
             r_start: float, r_end: float, fill_color: str,
             outline_color: str = INK, outline_px: float = STROKE_1X) -> None:
        """Render a thick tapered tubular limb with uniform rounded-cap outline."""
        pts = _quadratic(start, control, end, steps=26)
        n = len(pts) - 1
        inner_r = [_mix(r_start, r_end, i / max(1, n)) for i in range(n + 1)]
        outer_r = [r + outline_px for r in inner_r]
        self._sweep_tapered_path(pts, outer_r, outline_color)
        self._sweep_tapered_path(pts, inner_r, fill_color)


def _rotate_pt(pt: Point, pivot: Point, deg: float) -> Point:
    r = radians(deg)
    c, s = cos(r), sin(r)
    dx, dy = pt[0] - pivot[0], pt[1] - pivot[1]
    return (pivot[0] + dx * c - dy * s, pivot[1] + dx * s + dy * c)


def _draw_leg(ink: _Ink, side: int, hip_x: float, hip_y: float,
              crouch: float, knee_inward: float, yaw: float) -> None:
    """Draw tapered tubular charcoal legs (13px hip -> 10px ankle) + flat-bottomed shoes."""
    stance = 36.0 + crouch * 0.25
    shoe_x = CENTER + side * stance + yaw * 6.0
    inward_pull = -side * (16.0 * knee_inward)
    outward_bow = side * (3.0 * (1.0 - knee_inward))
    knee_x = (hip_x + side * 20.0 + shoe_x) * 0.5 + inward_pull + outward_bow
    knee_y = (hip_y + 642.0) * 0.5 - crouch * 0.15
    top = (hip_x + side * 20.0, hip_y - 6.0)
    ankle = (shoe_x, 642.0)

    ink.tube(top, (knee_x, knee_y), ankle, 6.5, 5.0, LIMB_DARK, INK, STROKE_1X)

    # Rounded flat-bottomed charcoal shoes resting cleanly at sole_y=662
    heel_x = shoe_x - side * 12.0
    toe_x = shoe_x + side * 36.0 + yaw * 3.0
    sole_y = 662.0
    shoe_poly = [
        (heel_x, sole_y - 16.0),
        (shoe_x + side * 8.0, sole_y - 18.0),
        (shoe_x + side * 24.0, sole_y - 15.0),
        (toe_x + side * 4.0, sole_y - 8.0),
        (toe_x + side * 2.5, sole_y),
        (heel_x - side * 3.0, sole_y),
        (heel_x - side * 5.0, sole_y - 7.0),
    ]
    ink.polygon(shoe_poly, LIMB_DARK, INK, STROKE_1X)


def _draw_shirt(ink: _Ink, x: float, y: float, hip_y: float, yaw: float,
                tie_blue: str, tie_swing_deg: float) -> None:
    """Draw warm off-white torso pill with crescent shading, folded collar flaps, and cobalt tie."""
    half_width = 52.0 - 7.0 * abs(yaw)
    radius = 38.0
    ink.pill([(x - half_width, y), (x + half_width, hip_y)], radius, SHIRT, None)

    # Subtle #E6E2D8 crescent shading along lower/back edge of torso
    crescent_pts = [
        (x - half_width + 4.0, y + 48.0),
        (x - half_width + 4.0, hip_y - 26.0),
        (x - half_width + 18.0, hip_y - 8.0),
        (x + half_width - 14.0, hip_y - 4.0),
        (x + half_width - 28.0, hip_y - 16.0),
        (x - half_width + 20.0, hip_y - 24.0),
        (x - half_width + 16.0, y + 54.0),
    ]
    ink.polygon(crescent_pts, SHIRT_SHADE)
    ink.pill([(x - half_width, y), (x + half_width, hip_y)], radius, None, INK, STROKE_1X)

    knot_x = x + 18.0 * yaw
    knot_y = y + 8.0

    # Folded crisp white V-collar flaps framing the Windsor knot
    for side in (-1, 1):
        turn_scale = 1.0 - (0.32 * abs(yaw) if side * yaw > 0 else 0.0)
        flap = [
            (knot_x + side * 4.0, knot_y - 1.0),
            (knot_x + side * 33.0 * turn_scale, y + 3.0),
            (knot_x + side * 22.0 * turn_scale, knot_y + 22.0),
        ]
        ink.polygon(flap, SHIRT, INK, STROKE_1X)

    # Dynamic cobalt-blue 5-sided pointed necktie blade (#3464AF + #264C8A shadow facet)
    pivot = (knot_x, knot_y + 15.0)
    swing = _clamp(tie_swing_deg + yaw * 5.0, -14.0, 14.0)
    blade_local = [
        (pivot[0] - 6.5, pivot[1]),
        (pivot[0] + 6.5, pivot[1]),
        (pivot[0] + 13.5, pivot[1] + 94.0),
        (pivot[0], pivot[1] + 118.0),
        (pivot[0] - 13.5, pivot[1] + 94.0),
    ]
    facet_local = [
        (pivot[0] + 0.5, pivot[1]),
        (pivot[0] + 6.5, pivot[1]),
        (pivot[0] + 13.5, pivot[1] + 94.0),
        (pivot[0], pivot[1] + 118.0),
        (pivot[0] + 3.5, pivot[1] + 92.0),
    ]
    blade_pts = [_rotate_pt(p, pivot, -swing) for p in blade_local]
    facet_pts = [_rotate_pt(p, pivot, -swing) for p in facet_local]
    ink.polygon(blade_pts, tie_blue)
    ink.polygon(facet_pts, TIE_SHADOW)
    ink.polygon(blade_pts, None, INK, STROKE_1X)

    # Trapezoid Windsor knot on top
    knot_pts = [
        (knot_x - 10.5, knot_y),
        (knot_x + 10.5, knot_y),
        (knot_x + 7.0, knot_y + 16.0),
        (knot_x - 7.0, knot_y + 16.0),
    ]
    knot_shade = [
        (knot_x + 1.0, knot_y),
        (knot_x + 10.5, knot_y),
        (knot_x + 7.0, knot_y + 16.0),
        (knot_x + 1.0, knot_y + 16.0),
    ]
    ink.polygon(knot_pts, tie_blue)
    ink.polygon(knot_shade, TIE_SHADOW)
    ink.polygon(knot_pts, None, INK, STROKE_1X)


def _draw_face(ink: _Ink, pose: Pose, x: float, y: float, blink: float, mouth: float,
               active_speech: bool = False) -> None:
    """Draw Finley's circular head with crescent shade, round glasses, brows, mouth, and sweat."""
    yaw = pose.yaw
    turn = abs(yaw)
    facing = 1 if yaw >= 0 else -1
    rx = 90.0 - 4.0 * turn
    ry = 88.0

    # Clean circular head contour (tilted subtly by head_tilt_deg)
    contour: list[Point] = []
    for i in range(96):
        angle = tau * i / 96.0
        hx, vy = cos(angle), sin(angle)
        px = x + hx * rx
        py = y + vy * ry
        contour.append(_rotate_pt((px, py), (x, y), pose.head_tilt_deg))

    ink.polygon(contour, HEAD_FILL)

    # Subtle crescent shading (#E6E2D8) along lower/back inner rim
    shade_dir = -facing if turn > 0.2 else -1
    outer_pts: list[Point] = []
    inner_pts: list[Point] = []
    for step in range(28):
        u = step / 27.0
        ang = _mix(0.45 * tau if shade_dir < 0 else 0.05 * tau,
                   0.82 * tau if shade_dir < 0 else 0.42 * tau, u)
        ox = x + cos(ang) * (rx - 1.5)
        oy = y + sin(ang) * (ry - 1.5)
        ix = x + cos(ang) * (rx - 11.5) - shade_dir * 4.5
        iy = y + sin(ang) * (ry - 10.5) - 4.0
        outer_pts.append(_rotate_pt((ox, oy), (x, y), pose.head_tilt_deg))
        inner_pts.append(_rotate_pt((ix, iy), (x, y), pose.head_tilt_deg))
    ink.polygon(outer_pts + list(reversed(inner_pts)), HEAD_SHADE)
    ink.polygon(contour, None, INK, STROKE_1X)

    def _head_pt(px: float, py: float) -> Point:
        return _rotate_pt((px, py), (x, y), pose.head_tilt_deg)

    eye_y = y - 10.0 - pose.look_up * 7.0
    face_center = x + 32.0 * yaw

    lenses: list[tuple[float, float, float]] = []
    for side in (-1, 1):
        inside_turn = side == facing
        offset = side * (29.0 - turn * (9.0 if inside_turn else 5.0))
        lens_rx = 22.5 - turn * (6.2 if inside_turn else 2.0)
        lens_y = eye_y - turn * (2.0 if inside_turn else 0.0)
        lenses.append((face_center + offset, lens_y, lens_rx))

    (left_x, left_y, left_r), (right_x, right_y, right_r) = lenses
    bridge_y = (left_y + right_y) * 0.5

    # Thin temple side-arms
    if turn <= 0.16:
        ink.line(_head_pt(left_x - left_r, left_y - 1.0), _head_pt(x - rx + 4.0, left_y + 1.0), INK, 2.8)
        ink.line(_head_pt(right_x + right_r, right_y - 1.0), _head_pt(x + rx - 4.0, right_y + 1.0), INK, 2.8)
    else:
        near_x, near_y, near_r = lenses[0 if facing > 0 else 1]
        ink.line(_head_pt(near_x - facing * near_r, near_y - 1.0), _head_pt(x - facing * (rx - 6.0), near_y + 6.0), INK, 2.8)

    # Straight horizontal glasses bridge
    ink.line(_head_pt(left_x + left_r - 1.0, bridge_y), _head_pt(right_x - right_r + 1.0, bridge_y), INK, STROKE_1X)

    conf = pose.confident_eyes
    for idx, (lens_x, lens_y, lens_r) in enumerate(lenses):
        lens_ry = 22.5
        # Fill lens cleanly with head fill
        c_pts = [_head_pt(lens_x + lens_r * cos(tau * k / 32), lens_y + lens_ry * sin(tau * k / 32)) for k in range(32)]
        ink.polygon(c_pts, HEAD_FILL)

        max_gaze = max(0.0, lens_r - 6.5)
        gaze_offset = _clamp(pose.pupil_dx, -max_gaze, max_gaze)
        pupil_x = lens_x + gaze_offset
        pupil_y = lens_y + 1.5 - pose.look_up * 5.0 - 0.8 * conf
        pupil_rx = min(4.6, lens_r * 0.42)
        pupil_ry = max(0.8, 4.9 * (1.0 - blink) * _clamp(pose.eye_openness, 0.85, 1.22))
        px_c, py_c = _head_pt(pupil_x, pupil_y)
        ink.oval(px_c, py_c, pupil_rx, pupil_ry, INK)

        if conf > 0.05:
            lid_base = lens_y - 6.0 - (1.0 - conf) * 5.0
            tilt = (1.5 if idx == 0 else -1.8) * conf
            upper_cap = [
                _head_pt(lens_x + lens_r * cos(a), lens_y + lens_ry * sin(a))
                for a in [tau * k / 36 for k in range(18, 37)]
                if lens_y + lens_ry * sin(a) <= lid_base + 2.5
            ]
            if len(upper_cap) >= 3:
                ink.polygon(
                    upper_cap + [_head_pt(lens_x + lens_r * 0.96, lid_base - tilt),
                                 _head_pt(lens_x - lens_r * 0.96, lid_base + tilt)],
                    HEAD_FILL,
                )
            ink.line(
                _head_pt(lens_x - lens_r * 0.94, lid_base + tilt),
                _head_pt(lens_x + lens_r * 0.94, lid_base - tilt),
                INK,
                3.0 * conf,
            )

        # Always re-stroke the full circular rim at 3.5px
        ink.polygon(c_pts, None, INK, STROKE_1X)

        # Eyebrows
        span = min(14.5, lens_r * 0.84)
        if pose.brow_asym > 0.25 or conf > 0.25:
            a_w = max(pose.brow_asym, conf)
            if idx == 0:
                brow_y = lens_y - 31.0 - 4.0 * a_w
                ink.curve(
                    _head_pt(lens_x - span, brow_y + 3.0),
                    _head_pt(lens_x, brow_y - 7.0 * a_w),
                    _head_pt(lens_x + span, brow_y + 1.0),
                    INK, 3.0,
                )
            else:
                brow_y = lens_y - 26.5 + 1.0 * a_w
                ink.line(
                    _head_pt(lens_x - span, brow_y + 1.0),
                    _head_pt(lens_x + span, brow_y - 2.0),
                    INK, 3.0,
                )
        elif pose.brow_worry > 0.15:
            worry = pose.brow_worry
            brow_y = lens_y - 29.0
            outer_dx = -span if idx == 0 else span
            inner_dx = span if idx == 0 else -span
            ink.curve(
                _head_pt(lens_x + outer_dx, brow_y + 5.5 * worry),
                _head_pt(lens_x, brow_y - 1.5),
                _head_pt(lens_x + inner_dx, brow_y - 5.5 * worry),
                INK, 3.0,
            )
        else:
            brow_y = lens_y - 28.0 - 5.0 * max(0.0, pose.brow_raise)
            arch = 4.5 + 3.2 * max(0.0, pose.brow_raise)
            ink.curve(
                _head_pt(lens_x - span, brow_y + 1.5),
                _head_pt(lens_x, brow_y - arch),
                _head_pt(lens_x + span, brow_y + 1.5),
                INK, 2.8,
            )

    # Mouth (active open mouth with #2B2623 interior + #C86D5B tongue; closed relaxed smile or inverted frown)
    mouth_x = face_center + yaw * 6.0
    mouth_y = y + 36.0 - pose.look_up * 4.0
    effective_mouth = mouth if active_speech else 0.0
    span = 18.0 - 3.0 * turn
    left_c = (mouth_x - span + 2.5 * conf, mouth_y + pose.smile * 1.2 * yaw - 1.0 * conf)
    right_c = (mouth_x + span, mouth_y - pose.smile * 1.2 * yaw - 3.5 * conf)
    smile_mid = mouth_y + pose.smile * 14.0
    opening = ease_in_out_cubic(_clamp(effective_mouth / 0.85, 0.0, 1.0))

    if pose.smile < -0.3:
        # Inverted frown (stressed)
        frown_peak = (mouth_x, mouth_y - 13.0)
        if opening < 0.22:
            ink.curve(_head_pt(*left_c), _head_pt(*frown_peak), _head_pt(*right_c), INK, STROKE_1X)
        else:
            f_bot = (mouth_x, mouth_y + opening * 10.0)
            w_lips = _quadratic(left_c, frown_peak, right_c) + _quadratic(right_c, f_bot, left_c)
            ink.polygon([_head_pt(px, py) for px, py in w_lips], MOUTH_DARK, INK, 2.6)
    elif opening < 0.05:
        ink.curve(_head_pt(*left_c), _head_pt(mouth_x + 1.5 * conf, smile_mid), _head_pt(*right_c), INK, STROKE_1X)
    else:
        upper = (mouth_x + 1.5 * conf, mouth_y - opening * 9.0)
        lower_y = smile_mid + opening * 19.0
        lower = (mouth_x, lower_y)
        lips = _quadratic(left_c, upper, right_c) + _quadratic(right_c, lower, left_c)
        ink.polygon([_head_pt(px, py) for px, py in lips], MOUTH_DARK)
        if opening > 0.30:
            cav_h = max(2.0, lower_y - upper[1])
            tx, ty = _head_pt(mouth_x, lower_y - max(4.0, cav_h * 0.36))
            ink.oval(tx, ty, span * 0.38, max(2.0, cav_h * 0.22), TONGUE)
        ink.polygon([_head_pt(px, py) for px, py in lips], None, INK, 3.0)

    # Glossy blue sweat drop (#6BAED6) on temple for stressed pose
    if pose.sweat > 0.03:
        dx = x - rx * 0.42
        dy = y - 44.0
        s = 12.0 * pose.sweat
        drop_pts = [
            _head_pt(dx, dy - s * 1.35),
            _head_pt(dx + s * 0.78, dy - s * 0.10),
            _head_pt(dx + s * 0.88, dy + s * 0.62),
            _head_pt(dx + s * 0.38, dy + s * 1.08),
            _head_pt(dx - s * 0.42, dy + s * 1.06),
            _head_pt(dx - s * 0.85, dy + s * 0.55),
            _head_pt(dx - s * 0.72, dy - s * 0.15),
        ]
        ink.polygon(drop_pts, SWEAT_BLUE, SWEAT_EDGE, 2.6)
        sx_d, sy_d = _head_pt(dx - s * 0.20, dy + s * 0.22)
        ink.oval(sx_d, sy_d, s * 0.18, s * 0.30, SHIRT)


def _draw_clasped_hands(ink: _Ink, left_wrist: Point, right_wrist: Point) -> None:
    """Draw neutral clasped white hands in front of midsection with overlapping fingers."""
    cx = (left_wrist[0] + right_wrist[0]) * 0.5
    cy = (left_wrist[1] + right_wrist[1]) * 0.5
    ink.oval(cx, cy, 20.0, 14.0, SHIRT, INK, STROKE_1X)
    for dy in (-5.0, 0.0, 5.0):
        ink.curve((cx - 8.0, cy + dy), (cx + 1.0, cy + dy - 1.5), (cx + 9.5, cy + dy), INK, 2.4)
    ink.curve((cx - 11.5, cy - 8.0), (cx - 3.5, cy - 11.5), (cx + 4.5, cy - 8.5), INK, 2.4)


def _draw_hand(ink: _Ink, shape: str, angle_deg: float, side: int, wrist: Point,
               *, cross_point: bool = False, tag=None) -> None:
    """Draw articulated white cartoon hands (#FAF8F3 + #1C1B19 outline) for each pose."""
    x, y = wrist
    if tag:
        color, progress = tag
        tilt = 4.0 + 9.0 * (1.0 - min(progress, 1.0))
        ink.polygon([(x - 6, y + 4), (x + 26, y + tilt), (x + 22, y + 48), (x - 12, y + 41)], color, INK, 2.2)
        ink.oval(x + 9, y + 13, 3.2, 3.2, HEAD_FILL, INK, 1.5)
        ink.curve((x - 2, y + 24), (x + 7, y + 25), (x + 16, y + 27), INK, 2.0)

    if shape == 'cup_head':
        inward = -side
        palm_pts = [
            (x - inward * 7.0, y + 20.0),
            (x + inward * 9.0, y + 22.0),
            (x + inward * 15.5, y + 3.0),
            (x + inward * 13.5, y - 19.0),
            (x + inward * 2.0, y - 28.0),
            (x - inward * 11.0, y - 16.0),
            (x - inward * 13.5, y + 5.0),
        ]
        ink.polygon(palm_pts, SHIRT, INK, STROKE_1X)
        for fy in (-12.0, -4.0, 4.0, 12.0):
            ink.curve((x + inward * 1.5, y + fy), (x + inward * 8.0, y + fy - 1.5), (x + inward * 12.0, y + fy + 1.0), INK, 2.4)
        return

    if shape == 'chin':
        # Curled fingers + articulated index finger touching chin
        ink.oval(x, y + 4.0, 13.5, 12.5, SHIRT, INK, STROKE_1X)
        ink.curve((x - 4.0, y - 4.0), (x - 10.0, y - 14.0), (x - 15.0, y - 24.0), INK, 11.0)
        ink.curve((x - 4.0, y - 4.0), (x - 10.0, y - 14.0), (x - 15.0, y - 24.0), SHIRT, 5.2)
        ink.curve((x - 5.0, y + 2.0), (x + 2.0, y - 1.0), (x + 6.5, y + 4.0), INK, 2.4)
        ink.oval(x + 7.0, y + 7.0, 5.2, 4.5, SHIRT, INK, 2.5)
        return

    if shape == 'hip':
        inward = -side
        ink.oval(x + inward * 2.0, y, 12.0, 11.0, SHIRT, INK, STROKE_1X)
        ink.curve((x - inward * 4.0, y - 6.0), (x + inward * 5.0, y - 8.0), (x + inward * 9.0, y + 2.0), INK, 2.5)
        return

    if shape == 'relaxed':
        ink.oval(x, y + 2.0, 10.5, 11.5, SHIRT, INK, STROKE_1X)
        ink.curve((x - 3.0, y + 2.0), (x, y + 5.5), (x + 3.0, y + 2.0), INK, 2.2)
        return

    ang = radians(angle_deg)
    dir_sign = -1 if (shape == 'point_cross' or cross_point) else side

    def hand_pt(hx: float, hy: float) -> Point:
        return (
            x + dir_sign * (hx * cos(ang) - hy * sin(ang)),
            y + hx * sin(ang) + hy * cos(ang),
        )

    if shape == 'palm':
        # Upturned open white palm showing separated thumb and 4 fingers
        palm_poly = [
            hand_pt(-8, -7), hand_pt(4, -10), hand_pt(13, -7),
            hand_pt(13, 7), hand_pt(3, 10), hand_pt(-8, 7),
        ]
        ink.polygon(palm_poly, SHIRT, INK, 3.2)
        t0, t1, t2 = hand_pt(-1, -8), hand_pt(2, -19), hand_pt(8, -21)
        ink.curve(t0, t1, t2, INK, 9.2)
        ink.curve(t0, t1, t2, SHIRT, 4.0)
        for fy, length in ((-6.0, 22.0), (-0.5, 25.0), (4.5, 22.0), (9.0, 17.5)):
            f0, f1, f2 = hand_pt(10, fy), hand_pt(10 + length * 0.55, fy - 0.5), hand_pt(10 + length, fy - 1.5)
            ink.curve(f0, f1, f2, INK, 8.2)
            ink.curve(f0, f1, f2, SHIRT, 3.4)
        ink.oval(*hand_pt(2, 0), 9.5, 8.5, SHIRT)
        ink.curve(hand_pt(-2, 1), hand_pt(4, 2), hand_pt(8, 0), INK, 2.1)
    else:
        # Cartoon pointing hand: extended index finger, raised thumb, 3 curled fingers
        idx_reach = 31.0
        p0, p1, p2 = hand_pt(5, -5.0), hand_pt(idx_reach * 0.6, -6.0), hand_pt(idx_reach, -6.5)
        ink.curve(p0, p1, p2, INK, 9.4)
        ink.curve(p0, p1, p2, SHIRT, 4.0)
        ink.oval(*hand_pt(1, 1.5), 11.5, 10.5, SHIRT, INK, 3.3)
        th0, th1, th2 = hand_pt(-2, -5.5), hand_pt(2, -14.0), hand_pt(7, -12.0)
        ink.curve(th0, th1, th2, INK, 7.8)
        ink.curve(th0, th1, th2, SHIRT, 3.4)
        for ky in (-0.5, 4.0, 8.2):
            ink.oval(*hand_pt(7.5, ky), 4.6, 3.3, SHIRT, INK, 2.4)


def _draw_arm(ink: _Ink, side: int, shoulder: Point, elbow: Point, wrist: Point,
              shape: str, wrist_deg: float, *, cross_point: bool = False, tag=None) -> Point:
    """Draw tapered tubular charcoal arm (13px shoulder -> 10px wrist) and articulated white hand."""
    control = (
        2.0 * elbow[0] - (shoulder[0] + wrist[0]) * 0.5,
        2.0 * elbow[1] - (shoulder[1] + wrist[1]) * 0.5,
    )
    ink.tube(shoulder, control, wrist, 6.5, 5.0, LIMB_DARK, INK, STROKE_1X)
    if shape != 'clasp':
        _draw_hand(ink, shape, wrist_deg, side, wrist, cross_point=cross_point, tag=tag)
    return wrist


def _render_resolved_pose(
    pose: Pose,
    pose_name: str,
    energy: float,
    active_speech: bool,
    mouth: float,
    blink: float,
    tie_hex: str,
    prop_color,
    prop_progress: float,
    *,
    inward_side: int = 0,
) -> Image.Image:
    shift_x = sin(radians(pose.torso_lean_deg)) * 22.0
    hip_y = 434.0 + pose.crouch + pose.torso_bob_y * 0.35
    shirt_x = CENTER + shift_x
    shirt_top = 262.0 + pose.crouch * 0.65 + pose.torso_bob_y
    head_x = CENTER + shift_x * 1.15 + pose.yaw * 8.0
    head_y = 174.0 + pose.crouch * 0.68 + pose.torso_bob_y + pose.head_nod_y

    ink = _Ink(scale=2)
    for side in (-1, 1):
        _draw_leg(ink, side, shirt_x, hip_y, pose.crouch, pose.knee_inward, pose.yaw)

    _draw_shirt(ink, shirt_x, shirt_top, hip_y, pose.yaw, tie_hex, pose.tie_swing_deg)
    _draw_face(ink, pose, head_x, head_y, blink, mouth, active_speech=active_speech)

    protected_pose = POSE_ALIASES.get(pose_name, pose_name) in (
        'stressed', 'stressed_pointing', 'thinking', 'confident', 'confident_rule', 'welcoming_open_hands',
        'pointing_a', 'pointing_b', 'pointing', 'pointing_left', 'pointing_right', 'pointing_loop', 'surprised',
    ) or (inward_side != 0 and pose_name in _INWARD_AIM_POSES)

    wrists: list[Point] = []
    for side in (-1, 1):
        sh_deg = pose.left_shoulder_deg if side < 0 else pose.right_shoulder_deg
        el_deg = pose.left_elbow_deg if side < 0 else pose.right_elbow_deg
        wr_deg = pose.left_wrist_deg if side < 0 else pose.right_wrist_deg
        shape = pose.left_hand_shape if side < 0 else pose.right_hand_shape
        cross = (side > 0 and pose.cross_right_arm) or shape == 'point_cross'

        sx = shirt_x + side * (44.0 - 7.0 * abs(pose.yaw))
        sy = shirt_top + 30.0
        r_sh = radians(sh_deg)
        ex = sx + UPPER_ARM_LEN * side * sin(r_sh)
        ey = sy + UPPER_ARM_LEN * cos(r_sh)
        r_fo = radians(sh_deg + el_deg)
        hx = ex + FOREARM_LEN * side * sin(r_fo)
        hy = ey + FOREARM_LEN * cos(r_fo)

        tag = None
        if prop_color and side == 1 and not protected_pose:
            lift = ease_out_back((prop_progress - 0.14) / 0.62)
            dip = ease_in_out_cubic(prop_progress / 0.14) * (1.0 - min(1.0, max(0.0, prop_progress - 0.14) / 0.22))
            t_prop = ease_in_out_cubic(prop_progress / 0.14)
            ex = _mix(ex, 338.0, t_prop)
            ey = _mix(ey, 356.0 - 24.0 * lift, t_prop)
            hx = _mix(hx, 366.0, t_prop)
            hy = _mix(hy, 326.0 - 62.0 * lift + 14.0 * dip, t_prop)
            tag = (prop_color, lift) if prop_progress >= 0.14 else None

        gesture_lift = pose.gesture * (2.2 * energy)
        wrists.append(
            _draw_arm(
                ink, side, (sx, sy), (ex, ey), (hx, hy - gesture_lift),
                shape, wr_deg, cross_point=cross, tag=tag,
            )
        )

    if pose.left_hand_shape == 'clasp' and pose.right_hand_shape == 'clasp' and len(wrists) == 2:
        _draw_clasped_hands(ink, wrists[0], wrists[1])

    return ink.image


def render_finley_rig(
    pose_a: str,
    pose_b: str,
    blend_t: float,
    is_speaking: bool,
    frame_idx: int,
    *,
    fps: float = 60,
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
    word_timings: list[dict] | None = None,
    current_t: float | None = None,
    torso_lean_override_deg: float = 0.0,
    step_bounce_y: float = 0.0,
) -> Image.Image:
    """Render 2x supersampled Finley using continuous joint-angle interpolation (zero alpha-ghosting)."""
    eff_pose, resolved_b, energy, mouth, blink, active_speech = _resolve_active_joint_pose(
        pose_a, pose_b, blend_t, is_speaking, frame_idx,
        fps=fps, pose_elapsed=pose_elapsed, previous_pose_elapsed=previous_pose_elapsed,
        pointing_period=pointing_period, speech_energy=speech_energy,
        inward_side=inward_side, prev_inward_side=prev_inward_side,
        aim_rig_target=aim_rig_target, gaze_px=gaze_px,
        loop_settle_progress=loop_settle_progress,
        word_timings=word_timings, current_t=current_t,
        torso_lean_override_deg=torso_lean_override_deg, step_bounce_y=step_bounce_y,
    )
    return _render_resolved_pose(
        eff_pose,
        resolved_b,
        energy,
        active_speech,
        mouth,
        blink,
        tie_hex,
        prop_color,
        prop_progress,
        inward_side=inward_side,
    )
