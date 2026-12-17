"""Fast regression test for Finley joint smoothness across stretched inward-side transitions."""

from __future__ import annotations

from engine.pipeline import load_theme_and_models
from engine.renderer.compositor import render_frame


def test_stretched_arm_transition_does_not_snap_prev_inward_side() -> None:
    """Verify prev_inward_side does not snap when eff_blend finishes before arm_blend_t."""
    _, theme_cfg, _ = load_theme_and_models()
    prev_placement = (360, 760, 320)
    chart = {
        "side": "right",
        "title": "Cost per 100 g",
        "equations": ["$6 / 3", "$10 / 4"],
        "rows": [{"label": "300 g", "value": "$2.00"}, {"label": "400 g", "value": "$2.50"}],
    }

    frames: list[dict] = []
    fps = 60.0
    for idx in range(90):
        shot_time = idx / fps
        eff_blend = min(1.0, shot_time / 0.32)
        tele: dict = {}
        render_frame(
            theme_cfg,
            scene_name="explainer",
            pose_name="explaining_chart_right",
            badge_text="Per 100 g math",
            caption_text="Six dollars divided by three is two bucks.",
            is_speaking=True,
            frame_idx=1000 + idx,
            prev_pose="thinking",
            pose_blend=eff_blend,
            current_t=10.0 + shot_time,
            chart=chart,
            pose_elapsed=shot_time,
            previous_pose_elapsed=1.0,
            shot_role="revelation",
            shot_time=shot_time,
            shot_span=3.0,
            prev_finley_placement=prev_placement,
            move_duration=0.45,
            telemetry_sink=tele,
        )
        frames.append(tele)

    joint_keys = (
        "left_shoulder_deg",
        "left_elbow_deg",
        "left_wrist_deg",
        "right_shoulder_deg",
        "right_elbow_deg",
        "right_wrist_deg",
    )
    max_jump = 0.0
    for prev_f, cur_f in zip(frames, frames[1:]):
        ja = prev_f["joint_angles"]
        jb = cur_f["joint_angles"]
        for jk in joint_keys:
            max_jump = max(max_jump, abs(float(jb[jk]) - float(ja[jk])))

    assert max_jump <= 11.0, f"Joint jumped {max_jump:.2f} deg/frame (> 11.0)"
