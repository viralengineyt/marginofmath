from pathlib import Path
import subprocess
from engine.renderer.audio_mixer import mix_audio_tracks, synthesize_narration
from engine.renderer.compositor import render_frame


def render_short(theme_cfg: dict, script_data: dict, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    vo_mp3 = work_dir / "narration.mp3"
    mixed_aac = work_dir / "audio_mix.aac"
    out_mp4 = work_dir / "final_short.mp4"

    synthesize_narration(
        text=script_data["narration_text"],
        voice=theme_cfg["audio"]["tts_voice"],
        out_mp3=vo_mp3,
    )
    mix_audio_tracks(
        narration_mp3=vo_mp3,
        theme_cfg=theme_cfg,
        work_dir=work_dir,
        out_aac=mixed_aac,
    )

    fps = theme_cfg["visuals"]["fps"]
    frames_dir = work_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    total_frames = fps * 35
    for idx in range(total_frames):
        t = idx / fps
        progress = idx / max(1, total_frames - 1)
        storm_active = 2.5 <= t <= 7.5
        lightning_flash = storm_active and (idx % (fps * 2) in (12, 13))

        if t < 2.5:
            pose = "neutral"
            caption = script_data.get("hook_caption", "")
        elif storm_active:
            pose = "storm_stressed"
            caption = script_data.get("consequence_caption", "")
        elif t < 9.0:
            pose = "thinking_tap1" if (idx // 8) % 2 == 0 else "thinking_tap2"
            caption = ""
        else:
            pose = "explaining_a" if (idx // 15) % 2 == 0 else "explaining_b"
            caption = script_data.get("takeaway_caption", "")

        frame = render_frame(
            theme_cfg=theme_cfg,
            pose_name=pose,
            caption_text=caption,
            progress_ratio=progress,
            storm_active=storm_active,
            lightning_flash=lightning_flash,
            frame_idx=idx,
        )
        frame.save(frames_dir / f"frame_{idx:05d}.png")

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-framerate", str(fps),
            "-i", str(frames_dir / "frame_%05d.png"),
            "-i", str(mixed_aac),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(theme_cfg["audio"]["sample_rate"]),
            "-shortest",
            str(out_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return out_mp4
