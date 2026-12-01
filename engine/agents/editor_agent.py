import math
from pathlib import Path
import subprocess
from engine.renderer.audio_mixer import build_timed_audio_and_timeline
from engine.renderer.compositor import render_frame

EXPLAINING_POOL = [f'explaining_{i}' for i in range(1, 11)]
MOTION_CYCLE = ['zoom_in', 'pan_right', 'zoom_out', 'pan_left', 'zoom_in']


def _compute_scene_fade(t, beat_start, beat_end, fade_sec=0.22):
    return min(min(1.0, max(0.0, (t - beat_start) / fade_sec)), min(1.0, max(0.0, (beat_end - t) / fade_sec)))


def render_short(theme_cfg, script_data, work_dir):
    work_dir.mkdir(parents=True, exist_ok=True)
    mixed_aac = work_dir / 'audio_mix.aac'
    out_mp4 = work_dir / 'final_short.mp4'
    beats = script_data.get('beats') or [{
        'story_role': 'hook',
        'scene': 'explainer',
        'pose': 'explaining_1',
        'camera_motion': 'zoom_in',
        'badge_text': script_data.get('hook_caption', ''),
        'spoken_text': script_data.get('narration_text', ''),
        'pause_after_sec': 0.4,
    }]
    total_duration, timed_beats = build_timed_audio_and_timeline(beats=beats, theme_cfg=theme_cfg, work_dir=work_dir, out_aac=mixed_aac)
    w, h = theme_cfg['visuals']['resolution']
    fps = int(theme_cfg['visuals']['fps'])
    total_frames = max(1, int(math.ceil(total_duration * fps)))
    ffmpeg_proc = subprocess.Popen(
        [
            'ffmpeg', '-y', '-f', 'rawvideo', '-vcodec', 'rawvideo',
            '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-', '-i', str(mixed_aac),
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast',
            '-c:a', 'aac', '-b:a', '192k', '-ar', str(theme_cfg['audio']['sample_rate']), '-shortest', str(out_mp4),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert ffmpeg_proc.stdin is not None
    last_pose = 'neutral'
    pose_switch_frame = 0
    current_pose = 'neutral'
    for idx in range(total_frames):
        t = idx / fps
        progress = min(1.0, t / max(0.001, total_duration))
        active_idx = len(timed_beats) - 1
        active_beat = timed_beats[-1]
        for b_i, b in enumerate(timed_beats):
            if b['start'] <= t <= b['end']:
                active_idx = b_i
                active_beat = b
                break
        beat_span = max(0.05, active_beat['end'] - active_beat['start'])
        beat_progress = (t - active_beat['start']) / beat_span
        scene = active_beat['scene']
        desired_pose = active_beat['pose']
        if scene == 'thinking_pause':
            desired_pose = 'thinking'
        elif desired_pose == 'explaining' or (not desired_pose.startswith('explaining_') and scene == 'explainer'):
            desired_pose = EXPLAINING_POOL[(active_idx + (idx // 24)) % len(EXPLAINING_POOL)]
        if desired_pose != current_pose:
            last_pose = current_pose
            current_pose = desired_pose
            pose_switch_frame = idx
        pose_blend = min(1.0, (idx - pose_switch_frame) / 8.0)
        motion = active_beat.get('camera_motion') or MOTION_CYCLE[active_idx % len(MOTION_CYCLE)]
        fade_factor = _compute_scene_fade(t, active_beat['start'], active_beat['end'])
        is_speaking = t <= active_beat['speech_end']
        live_caption = ''
        live_words = None
        for chunk in active_beat['caption_chunks']:
            if chunk['start'] <= t <= chunk['end']:
                live_caption = chunk['text']
                live_words = chunk.get('words')
                break
        frame = render_frame(
            theme_cfg=theme_cfg, scene_name=scene, pose_name=current_pose,
            badge_text=active_beat['badge_text'], caption_text=live_caption,
            progress_ratio=progress, is_speaking=is_speaking, frame_idx=idx,
            fade_factor=fade_factor, camera_motion=motion, beat_progress=beat_progress,
            prev_pose=last_pose, pose_blend=pose_blend,
            word_timings=live_words, current_t=t,
        )
        ffmpeg_proc.stdin.write(frame.tobytes())
    ffmpeg_proc.stdin.close()
    ret = ffmpeg_proc.wait()
    if ret != 0:
        raise RuntimeError(f'FFmpeg video pipe exited with code {ret}')
    return out_mp4
