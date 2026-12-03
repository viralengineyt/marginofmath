import math
import subprocess

from PIL import Image

from engine.renderer.audio_mixer import ShortRuntime, build_timed_audio_and_timeline
from engine.renderer.closing import closing_line
from engine.renderer.speech_graphics import bar_cue, progress_bar
from engine.renderer.compositor import render_frame


def _speech_energy(beat, t, fps):
    if 'speech_levels' in beat:
        index = int((t - beat['start']) * fps + 1e-7)
        levels = beat['speech_levels']
        return levels[index] if 0 <= index < len(levels) else 0.
    windows = beat.get('speech_windows') or ((beat['voice_start'], beat['voice_end']),)
    energy = 0.0
    for start, end in windows:
        if start >= end or t < start - 0.025 or t >= end + 0.055:
            continue
        attack = (t - start + 0.025) / 0.065
        release = (end + 0.055 - t) / 0.085
        energy = max(energy, min(1.0, attack, release))
    return energy


def iter_short_frames(theme_cfg, beats, duration):
    visuals = theme_cfg['visuals']
    fps = int(visuals['fps'])
    motion = visuals.get('mascot_motion', {})
    transition_sec = max(0.04, float(motion.get('transition_sec', 0.32)))
    active_idx = 0
    pose_start = beats[0]['start']
    prior_pose = beats[0]['pose']
    prior_elapsed = 0.0

    bars = [bar_cue([w for chunk in b['caption_chunks'] for w in chunk['words']]) for b in beats]
    proof_count = 0
    for idx in range(math.ceil(duration * fps - 1e-8)):
        t = idx / fps
        while active_idx + 1 < len(beats) and t >= beats[active_idx]['end']:
            prior_pose = beats[active_idx]['pose']
            prior_elapsed = beats[active_idx]['end'] - pose_start
            active_idx += 1
            if beats[active_idx].get("story_role") == "revelation":
                proof_count += 1
            if beats[active_idx]['pose'] != prior_pose:
                pose_start = beats[active_idx]['start']
        beat = beats[active_idx]
        elapsed = t - beat['start']
        span = beat['end'] - beat['start']
        first = active_idx == 0
        target_pose = beat['pose']
        blend_sec = min(beat.get("transition_sec", transition_sec), max(0.04, span * 0.64))
        blend = 1.0 if first or target_pose == prior_pose else min(1.0, elapsed / blend_sec)
        chart = beat.get('chart')
        chunk = next((c for c in beat['caption_chunks'] if c['start'] <= t < c['end']), {})
        frame = render_frame(
            theme_cfg=theme_cfg, scene_name=beat['scene'], pose_name=target_pose,
            badge_text=beat['badge_text'], caption_text=chunk.get('text', ''),
            is_speaking=beat['voice_start'] <= t < beat['voice_end'], frame_idx=idx,
            camera_motion='steady' if chart else beat['camera_motion'],
            beat_progress=elapsed / (0.8 if first else max(0.05, span)),
            prev_pose=prior_pose, pose_blend=blend, pose_elapsed=t - pose_start,
            choices=beats[0].get('choices') if active_idx < 2 else None,
            shot_role=beat.get('story_role'), shot_time=elapsed, shot_span=span,
            bag_offers=beat.get('bag_offers'), worked_bags=proof_count,
            previous_pose_elapsed=prior_elapsed, speech_energy=_speech_energy(beat, t, fps),
            word_timings=chunk.get('words'), current_t=t, is_hook=first, chart=chart,
        )
        progress_bar(frame, t, bars[active_idx], (125, 400, 855, 430))
        yield frame


def _iter_outro_frames(video_path, outgoing, frame_count, transition_sec, fps, crop_bottom=0.):
    w, h = outgoing.size
    if not 0 <= crop_bottom < 1:
        raise ValueError("crop_bottom must be a fraction in [0, 1).")
    crop = f"crop=iw:ih*{1-crop_bottom}:0:0," if crop_bottom else ""
    filters = f"{crop}scale={w}:{h}:flags=lanczos,fps={fps}"
    transition_frames = max(1, round(transition_sec * fps))
    frame_size = w * h * 3
    clip_frame = None
    with subprocess.Popen(
        [
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-i', str(video_path),
            '-map', '0:v:0', '-an', '-vf', filters,
            '-frames:v', str(frame_count), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
        ],
        stdout=subprocess.PIPE,
    ) as decoder:
        assert decoder.stdout is not None
        try:
            for index in range(frame_count):
                pixels = decoder.stdout.read(frame_size)
                if len(pixels) == frame_size:
                    clip_frame = Image.frombytes('RGB', (w, h), pixels)
                elif pixels or clip_frame is None:
                    raise RuntimeError('Outro video did not produce a complete frame.')
                # Hold the last card if the narration runs longer than its animation.
                t = min(1.0, (index + 1) / transition_frames)
                eased = t * t * (3 - 2 * t)
                yield clip_frame if t == 1.0 else Image.blend(outgoing, clip_frame, eased)
        except BaseException:
            decoder.kill()
            raise
        finally:
            decoder.stdout.close()
        if decoder.wait():
            raise RuntimeError(f'FFmpeg outro decoding failed with code {decoder.returncode}.')


def render_short(theme_cfg, script_data, work_dir):
    work_dir.mkdir(parents=True, exist_ok=True)
    if theme_cfg.get('outro'):
        spoken = ' '.join(b['spoken_text'] for b in script_data['beats'])
        closing = closing_line(theme_cfg['outro'], spoken)
        script_data['closing_line'] = closing
        theme_cfg = dict(theme_cfg, outro=dict(theme_cfg['outro'], spoken_text=closing))
    # MP4 audio preserves AAC encoder priming, unlike a raw ADTS stream.
    mixed_audio = work_dir / 'audio_mix.m4a'
    out_mp4 = work_dir / 'final_short.mp4'
    try:
        duration, beats = build_timed_audio_and_timeline(script_data['beats'], theme_cfg, work_dir, mixed_audio)
    except ShortRuntime as exc:
        audio = theme_cfg['audio']
        rate = audio.get('tts_rate', '+0%')
        adjusted = round((100 + int(rate.rstrip('%'))) * exc.rate_factor - 100)
        if adjusted < -25:
            raise
        adjusted_audio = dict(audio, hook_rate=rate, tts_rate=f'{adjusted:+d}%')
        print(f'Retiming approved narration at {adjusted:+d}% before requesting a rewrite.', flush=True)
        duration, beats = build_timed_audio_and_timeline(
            script_data['beats'], dict(theme_cfg, audio=adjusted_audio), work_dir, mixed_audio)
    body_duration = beats[-1]['end']
    w, h = theme_cfg['visuals']['resolution']
    fps = int(theme_cfg['visuals']['fps'])

    with subprocess.Popen(
        [
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo',
            '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-', '-i', str(mixed_audio),
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast',
            '-c:a', 'copy', '-movflags', '+faststart', '-shortest', str(out_mp4),
        ],
        stdin=subprocess.PIPE,
    ) as proc:
        assert proc.stdin is not None
        try:
            for frame in iter_short_frames(theme_cfg, beats, body_duration):
                proc.stdin.write(frame.tobytes())
            if outro_cfg := theme_cfg.get('outro'):
                remaining_frames = round((duration - body_duration) * fps)
                for outro_frame in _iter_outro_frames(
                    outro_cfg['video_path'], frame, remaining_frames, outro_cfg['transition_sec'], fps, outro_cfg.get('crop_bottom', 0.),
                ):
                    proc.stdin.write(outro_frame.tobytes())
            proc.stdin.close()
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise RuntimeError(f'FFmpeg video encoding failed with code {proc.returncode}.')
    return out_mp4
