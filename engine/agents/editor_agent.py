import math
from pathlib import Path
import subprocess
from engine.renderer.audio_mixer import build_timed_audio_and_timeline
from engine.renderer.compositor import render_frame


def _compute_scene_fade(t, beat_start, beat_end, fade_sec=0.22):
    return min(min(1.0, max(0.0, (t - beat_start) / fade_sec)), min(1.0, max(0.0, (beat_end - t) / fade_sec)))


def render_short(theme_cfg, script_data, work_dir):
    work_dir.mkdir(parents=True, exist_ok=True)
    mixed_aac = work_dir / 'audio_mix.aac'
    out_mp4 = work_dir / 'final_short.mp4'
    beats = script_data.get('beats') or [{
        'scene': 'explainer',
        'pose': 'explaining',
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
    for idx in range(total_frames):
        t = idx / fps
        progress = min(1.0, t / max(0.001, total_duration))
        active_beat = timed_beats[-1]
        for b in timed_beats:
            if b['start'] <= t <= b['end']:
                active_beat = b
                break
        scene = active_beat['scene']
        pose = active_beat['pose']
        if scene == 'thinking_pause':
            pose = 'thinking'
        elif scene == 'explainer' and pose not in ('pointing_a', 'pointing_b', 'confident'):
            pose = 'pointing_a' if (idx // 14) % 2 == 0 else 'pointing_b'
        fade_factor = _compute_scene_fade(t, active_beat['start'], active_beat['end'])
        is_speaking = t <= active_beat['speech_end']
        live_caption = ''
        for chunk in active_beat['caption_chunks']:
            if chunk['start'] <= t <= chunk['end']:
                live_caption = chunk['text']
                break
        frame = render_frame(
            theme_cfg=theme_cfg, scene_name=scene, pose_name=pose,
            badge_text=active_beat['badge_text'], caption_text=live_caption,
            progress_ratio=progress, is_speaking=is_speaking, frame_idx=idx, fade_factor=fade_factor,
        )
        ffmpeg_proc.stdin.write(frame.tobytes())
    ffmpeg_proc.stdin.close()
    ret = ffmpeg_proc.wait()
    if ret != 0:
        raise RuntimeError(f'FFmpeg video pipe exited with code {ret}')
    return out_mp4
