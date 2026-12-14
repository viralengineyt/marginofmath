import json
import math
import re
import subprocess

from PIL import Image

from engine.renderer.audio_mixer import ShortRuntime, build_timed_audio_and_timeline, snap_to_beat
from engine.renderer.closing import closing_line
from engine.renderer.design_tokens import cubic_bezier_ease, ffmpeg_bin, micro_beat_slices, shorts_safe_boxes
from engine.renderer.compositor import (
    LOOP_TAIL_CLOSE_SEC,
    MIN_MOUTH_HOLD_SEC,
    MIN_PAUSE_GAP_SEC,
    MIN_WORD_BRIDGE_GAP_SEC,
    MouthStateHysteresis,
    build_debounced_speech_windows,
    build_ffmpeg_camera_vf,
    compute_finley_placement,
    ease_in_out_cosine,
    ease_out_cubic,
    render_frame,
)
from engine.renderer.manim_layer import try_prepare_manim_cache
from engine.renderer.shot_recipes import resolve_shot_recipe

POSE_CROSSFADE_SEC = 0.16
CARD_CROSSFADE_SEC = 0.35
FINLEY_MOVE_DURATION_SEC = 0.40

_NEG_CUE_RE = re.compile(r'\b(?:trap|fee|cost|costs|drain|lose|loss|extra|debt|repair|broke|overdraft|penalty|markup)\b', re.I)
_POS_CUE_RE = re.compile(r'\b(?:save|saves|saved|cash|buffer|fix|smart|gain|wins?|keep)\b', re.I)
_MUTE_NUM_RE = re.compile(
    r'(?:[$£€]\s?\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[kKmM])?(?:/[a-z]+)?'
    r'|\b\d+(?:,\d{3})*(?:\.\d+)?(?:\s*%|\s+(?:percent|yr|yrs|years?|months?|hrs?|hours?)\b))',
    re.I,
)


def _derive_mute_contrast_choices(beats: list[dict], script_data: dict | None = None) -> list[str] | None:
    """Build a Frame-1 mute contrast pair from hook/chart data when choices are omitted."""
    if not beats:
        return None
    hook = beats[0]
    if hook.get('choices') or hook.get('bag_offers') or hook.get('chart'):
        return hook.get('choices')
    explicit = hook.get('mute_contrast')
    if isinstance(explicit, list) and len(explicit) >= 2:
        return [str(explicit[0])[:30], str(explicit[1])[:30]]
    rev_chart = next((b.get('chart') for b in beats if isinstance(b, dict) and isinstance(b.get('chart'), dict)), None)
    if rev_chart and isinstance(rev_chart.get('rows'), list) and len(rev_chart['rows']) >= 2:
        r0, r1 = rev_chart['rows'][0], rev_chart['rows'][1]
        if isinstance(r0, dict) and isinstance(r1, dict):
            l0 = f"{str(r0.get('label', '')).strip()} {str(r0.get('value', '')).strip()}".strip()
            l1 = f"{str(r1.get('label', '')).strip()} {str(r1.get('value', '')).strip()}".strip()
            if l0 and l1:
                return [l0[:30], l1[:30]]
    pool_text = ' '.join(
        [str(hook.get('spoken_text', '')), str(hook.get('badge_text', '')), str((script_data or {}).get('title', ''))]
    )
    tokens = []
    seen = set()
    for m in _MUTE_NUM_RE.findall(pool_text):
        tok = re.sub(r'\s+', ' ', m).strip()
        if tok.casefold() not in seen:
            seen.add(tok.casefold())
            tokens.append(tok[:28])
    if len(tokens) >= 2:
        return [tokens[0], tokens[1]]
    return None


def _speech_energy(beat, t, fps):
    if 'speech_levels' in beat:
        index = int((t - beat['start']) * fps + 1e-7)
        levels = beat['speech_levels']
        return levels[index] if 0 <= index < len(levels) else 0.
    windows = build_debounced_speech_windows(
        beat.get('word_timings') or beat.get('speech_windows'),
        max_bridge_gap_sec=MIN_WORD_BRIDGE_GAP_SEC,
    ) or ((beat['voice_start'], beat['voice_end']),)
    energy = 0.0
    for start, end in windows:
        if start >= end or t < start - 0.025 or t >= end + 0.055:
            continue
        attack = (t - start + 0.025) / 0.065
        release = (end + 0.055 - t) / 0.085
        energy = max(energy, min(1.0, attack, release))
    return energy


def _sub_beat_stage(beat, sub_idx, n_subs, slice_text: str = '', *, prev_pose: str | None = None):
    role = beat.get('story_role')
    pose = beat['pose']
    if role == 'escalation' and n_subs > 1:
        if slice_text and _NEG_CUE_RE.search(slice_text):
            pose = 'stressed'
        elif slice_text and _POS_CUE_RE.search(slice_text) and sub_idx < n_subs - 1:
            pose = 'explaining'
        elif sub_idx >= n_subs - 1:
            pose = 'stressed'
        elif sub_idx == 0 and pose == 'looking_right' and n_subs >= 3:
            pose = 'explaining'
        elif sub_idx == 1 and n_subs >= 3:
            pose = 'looking_right'
        if prev_pose and pose == prev_pose and sub_idx > 0:
            esc_cycle = ['explaining', 'looking_right', 'stressed', 'pointing_right']
            pose = next((p for p in esc_cycle if p != prev_pose), 'explaining')
    elif role == 'revelation' and n_subs > 1:
        chart = beat.get('chart')
        if chart:
            # Comparison cards sit in the right editorial column; always face viewer or point right toward the card.
            side = chart.get('side', 'right')
            chart_pose = 'explaining_chart_left' if side == 'left' else 'explaining_chart_right'
            cycle = [chart_pose, 'pointing_b', 'explaining']
            if sub_idx > 0:
                pose = cycle[sub_idx % len(cycle)]
        elif sub_idx > 0:
            pose = 'pointing_loop' if pose == 'explaining' else ('pointing_a' if sub_idx % 2 == 1 else 'pointing_b')
    return pose, None


def iter_short_frames(theme_cfg, beats, duration, *, script_data: dict | None = None,
                      mouth_tracker: MouthStateHysteresis | None = None):
    visuals = theme_cfg['visuals']
    fps = int(visuals['fps'])
    motion = visuals.get('mascot_motion', {})
    transition_sec = max(0.04, float(motion.get('transition_sec', 0.34)))
    active_idx = 0
    pose_start = beats[0]['start']
    prior_pose = beats[0]['pose']
    prior_elapsed = 0.0

    all_rhythm_beats = sorted(rb for b in beats for rb in b.get('rhythm_beats', []))
    beat_slices = []
    for b in beats:
        if b.get('story_role') in ('escalation', 'revelation'):
            raw_slices = micro_beat_slices(
                b['end'] - b['start'],
                [w for chunk in b['caption_chunks'] for w in chunk['words']],
                target_min=2.4,
                target_max=3.8,
            )
            snapped = []
            for idx_s, (s0, s1) in enumerate(raw_slices):
                abs_end = snap_to_beat(b['start'] + s1, all_rhythm_beats) if idx_s < len(raw_slices) - 1 else b['end']
                rel_end = max(s0 + 0.4, min(b['end'] - b['start'], abs_end - b['start']))
                snapped.append((snapped[-1][1] if snapped else s0, rel_end))
            beat_slices.append(snapped)
        else:
            beat_slices.append([(0.0, b['end'] - b['start'])])

    last_sub_idx = 0
    proof_count = 0
    active_chart = None
    chart_start_t = None
    prev_finley_placement = None
    move_duration = FINLEY_MOVE_DURATION_SEC
    out_chart = None
    out_chart_elapsed = 0.0
    out_choices = None
    out_choice_tones = None
    out_visual_recipe = None
    out_badge_text = ''
    card_tx_start_t = -10.0
    boxes = shorts_safe_boxes(theme_cfg)
    bounds = (boxes['header'][0], boxes['header'][2])
    frame1_choices = _derive_mute_contrast_choices(beats, script_data)
    beat_slice_texts = [
        [
            ' '.join(
                w['word']
                for ch in b.get('caption_chunks', [])
                for w in (ch.get('words') or [])
                if b['start'] + s0 <= w.get('start', 0.0) < b['start'] + s1
            )
            for s0, s1 in sls
        ]
        for b, sls in zip(beats, beat_slices)
    ]
    beat_slice_poses: list[list[tuple[str, str | None]]] = []
    for b, sls, txts in zip(beats, beat_slices, beat_slice_texts):
        poses_for_beat: list[tuple[str, str | None]] = []
        prev_p: str | None = None
        for si in range(len(sls)):
            stxt = txts[si] if si < len(txts) else ''
            p, tag = _sub_beat_stage(b, si, len(sls), stxt, prev_pose=prev_p)
            poses_for_beat.append((p, tag))
            prev_p = p
        beat_slice_poses.append(poses_for_beat)
    manim_frames = []
    story_milestones = next(
        (b['chart'].get('milestones') for b in beats if isinstance(b.get('chart'), dict) and b['chart'].get('milestones')),
        None,
    )
    first_chart = next((b.get('chart') for b in beats if isinstance(b.get('chart'), dict)), None)
    if first_chart:
        manim_frames = try_prepare_manim_cache(theme_cfg, first_chart)
    beat_phrases = [
        build_debounced_speech_windows(
            b.get('word_timings') or b.get('speech_windows'),
            max_bridge_gap_sec=MIN_WORD_BRIDGE_GAP_SEC,
        )
        for b in beats
    ]
    tracker = mouth_tracker or MouthStateHysteresis(
        min_hold_sec=MIN_MOUTH_HOLD_SEC, min_pause_gap_sec=MIN_PAUSE_GAP_SEC,
    )
    for idx in range(math.ceil(duration * fps - 1e-8)):
        t = idx / fps
        while active_idx + 1 < len(beats) and t >= beats[active_idx]['end']:
            prev_beat = beats[active_idx]
            prev_pose, _ = beat_slice_poses[active_idx][last_sub_idx]
            prev_chart = prev_beat.get('chart') or (active_chart if prev_beat.get('story_role') == 'payoff' else None)
            prev_choices = frame1_choices if active_idx < 2 else None
            prev_finley_placement = compute_finley_placement(
                boxes['stage'], bounds, prev_chart, prev_beat.get('bag_offers'),
                prev_choices,
                prev_beat.get('story_role'), active_idx == 0, prev_beat['end'] - prev_beat['start'],
                prev_placement=prev_finley_placement, move_duration=move_duration,
            )
            prior_pose = prev_pose
            prior_elapsed = prev_beat['end'] - pose_start
            active_idx += 1
            last_sub_idx = 0
            next_beat = beats[active_idx]
            move_duration = FINLEY_MOVE_DURATION_SEC
            if next_beat.get("story_role") == "revelation":
                proof_count += 1
            next_pose, _ = beat_slice_poses[active_idx][0]
            if next_pose != prior_pose:
                pose_start = next_beat['start']
            # Track outgoing cards so beat/pause transitions crossfade smoothly instead of flashing a blank stage.
            next_chart = next_beat.get('chart') or (active_chart if next_beat.get('story_role') == 'payoff' else None)
            next_choices = frame1_choices if active_idx < 2 else None
            if prev_chart is not None and prev_chart is not next_chart:
                out_chart = prev_chart
                out_chart_elapsed = max(0.0, prev_beat['end'] - (chart_start_t or prev_beat['start']))
                out_choices = None
                out_visual_recipe = prev_beat.get('visual_recipe')
                out_badge_text = prev_beat.get('badge_text', '')
                card_tx_start_t = next_beat['start']
            elif prev_choices and not next_choices and next_chart is None:
                out_choices = prev_choices
                out_choice_tones = beats[0].get('choice_tones')
                out_chart = None
                out_badge_text = prev_beat.get('badge_text', '')
                card_tx_start_t = next_beat['start']
            else:
                out_chart = None
                out_choices = None
        beat = beats[active_idx]
        elapsed = t - beat['start']
        span = beat['end'] - beat['start']
        slices = beat_slices[active_idx]
        sub_idx = next((si for si, (s0, s1) in enumerate(slices) if elapsed < s1 or si == len(slices) - 1), 0)
        if sub_idx != last_sub_idx:
            old_pose, _ = beat_slice_poses[active_idx][last_sub_idx]
            new_pose, _ = beat_slice_poses[active_idx][sub_idx]
            if new_pose != old_pose:
                prior_pose = old_pose
                prior_elapsed = t - pose_start
                pose_start = beat['start'] + slices[sub_idx][0]
            last_sub_idx = sub_idx

        first = active_idx == 0
        target_pose, micro_tag = beat_slice_poses[active_idx][sub_idx]
        pose_age = max(0.0, t - pose_start)
        blend = 1.0 if (first and sub_idx == 0) or target_pose == prior_pose else min(1.0, pose_age / POSE_CROSSFADE_SEC)

        next_beat_peek = beats[active_idx + 1] if active_idx + 1 < len(beats) else None
        pre_chart_alpha = 1.0
        if beat.get('chart'):
            if active_chart is not beat['chart']:
                chart_start_t = beat['start']
            active_chart = beat['chart']
        # During a pause right before a chart beat, overlap incoming card fade-in cleanly so there is zero blank stage.
        chart = beat.get('chart') or (active_chart if beat.get('story_role') == 'payoff' else None)
        if chart is None and beat.get('story_role') == 'pause' and next_beat_peek and next_beat_peek.get('chart'):
            pre_start = max(beat['start'], beat['end'] - CARD_CROSSFADE_SEC)
            if t >= pre_start:
                chart = next_beat_peek['chart']
                if active_chart is not chart:
                    chart_start_t = pre_start
                active_chart = chart
                pre_chart_alpha = ease_out_cubic(min(1.0, (t - pre_start) / CARD_CROSSFADE_SEC))

        chart_elapsed = max(0.0, t - chart_start_t) if (chart and chart_start_t is not None) else elapsed
        tx_elapsed = max(0.0, t - card_tx_start_t)
        outgoing_card_alpha = (
            max(0.0, 1.0 - ease_out_cubic(tx_elapsed / CARD_CROSSFADE_SEC))
            if (out_chart is not None or out_choices is not None) and tx_elapsed < CARD_CROSSFADE_SEC
            else 0.0
        )
        manim_frame = None
        if chart and manim_frames:
            m_idx = min(len(manim_frames) - 1, max(0, round(chart_elapsed * fps)))
            manim_frame = manim_frames[m_idx]
        chunk = next((c for c in beat['caption_chunks'] if c['start'] <= t < c['end']), {})
        hook_speaking = first and t <= beat['voice_start'] + 0.02 and beat['voice_end'] > beat['voice_start']
        energy = _speech_energy(beat, t, fps)
        if hook_speaking and t < beat['voice_start']:
            energy = max(energy, 0.58)
        phrases = beat_phrases[active_idx]
        in_phrase = (
            any(s <= t <= e for s, e in phrases)
            if phrases
            else (beat['voice_start'] <= t < beat['voice_end'] and energy > 0.05)
        )
        cam_motion = 'punch_in' if (chart and beat.get('story_role') == 'revelation') else beat['camera_motion']
        eff_badge = beat['badge_text'] or (out_badge_text if outgoing_card_alpha > 0.01 else '')
        frame = render_frame(
            theme_cfg=theme_cfg, scene_name=beat['scene'], pose_name=target_pose,
            badge_text=eff_badge, caption_text=chunk.get('text', ''),
            is_speaking=in_phrase or hook_speaking, frame_idx=idx,
            camera_motion=cam_motion,
            beat_progress=elapsed / (0.8 if first else max(0.05, span)),
            prev_pose=prior_pose, pose_blend=blend, pose_elapsed=t - pose_start,
            choices=frame1_choices if active_idx < 2 else None,
            choice_tones=beats[0].get('choice_tones') if active_idx < 2 else None,
            shot_role=beat.get('story_role'), shot_time=elapsed, shot_span=span,
            bag_offers=beat.get('bag_offers'), worked_bags=proof_count,
            previous_pose_elapsed=prior_elapsed, speech_energy=energy,
            word_timings=chunk.get('words'), current_t=t, is_hook=first, chart=chart,
            micro_tag=micro_tag, timeline_progress=t / max(0.05, duration),
            milestones=story_milestones, shot_recipe=resolve_shot_recipe(beat),
            chart_elapsed=chart_elapsed, manim_frame_path=manim_frame,
            prev_finley_placement=prev_finley_placement, move_duration=move_duration,
            chart_alpha=pre_chart_alpha,
            visual_recipe=beat.get('visual_recipe'), speech_windows=phrases or None,
            speech_word_timings=beat.get('word_timings'), mouth_tracker=tracker,
            outgoing_chart=out_chart, outgoing_chart_elapsed=out_chart_elapsed + tx_elapsed,
            outgoing_choices=out_choices, outgoing_choice_tones=out_choice_tones,
            outgoing_card_alpha=outgoing_card_alpha, outgoing_visual_recipe=out_visual_recipe,
        )
        yield frame


def _outro_chunks(marks, spoken_text, span):
    if not marks:
        words = spoken_text.split()
        if not words:
            return []
        if len(words) >= 2 and words[0].casefold() == 'margin' and words[1].casefold().rstrip(':') == 'rule':
            return [{'text': 'Margin Rule:', 'start': 0.0, 'end': span, 'words': None, 'is_margin_rule': True}]
        return [{'text': ' '.join(words[:3]), 'start': 0.0, 'end': span, 'words': None}]

    def _clean(w: str) -> str:
        return re.sub(r'[^\w]', '', (w or '').casefold())

    chunks = []
    idx = 0
    if len(marks) >= 2 and _clean(marks[0]['word']) == 'margin' and _clean(marks[1]['word']) == 'rule':
        m0 = {**marks[0]}
        m1 = {**marks[1], 'word': marks[1]['word'].rstrip(':') + ':'}
        end_mr = marks[2]['start'] if len(marks) > 2 else span
        chunks.append({
            'text': 'Margin Rule:',
            'start': m0['start'],
            'end': end_mr,
            'words': [m0, m1],
            'is_margin_rule': True,
        })
        idx = 2
    elif marks and _clean(marks[0]['word']) == 'marginrule':
        m0 = {**marks[0], 'word': 'Margin Rule:'}
        end_mr = marks[1]['start'] if len(marks) > 1 else span
        chunks.append({
            'text': 'Margin Rule:',
            'start': m0['start'],
            'end': end_mr,
            'words': [m0],
            'is_margin_rule': True,
        })
        idx = 1

    while idx < len(marks):
        remaining = len(marks) - idx
        step = 2 if remaining in (2, 4) else 3
        group = marks[idx:idx + step]
        start = group[0]['start']
        end = marks[idx + step]['start'] if idx + step < len(marks) else span
        chunks.append({'text': ' '.join(m['word'] for m in group), 'start': start, 'end': end, 'words': group})
        idx += step
    return chunks


def _iter_outro_frames(theme_cfg, last_beat, outgoing, frame_count, transition_sec, fps, spoken_text, marks,
                       outgoing_chart=None, outgoing_chart_elapsed=0.0, speech_levels_seq=None,
                       mouth_tracker: MouthStateHysteresis | None = None, start_frame_idx: int = 0):
    """Render the outro in the unified Finley world, smoothly gliding Finley from left to center."""
    del outgoing  # Continuous frame-by-frame glide avoids double-Finley crossfade ghosting.
    del transition_sec
    transition_frames = max(1, round(POSE_CROSSFADE_SEC * fps))
    span = max(0.2, frame_count / fps)
    end_word = marks[-1]['end'] if marks else span * 0.85
    chunks = _outro_chunks(marks, spoken_text, span)
    boxes = shorts_safe_boxes(theme_cfg)
    bounds = (boxes['header'][0], boxes['header'][2])
    last_span = max(0.2, last_beat['end'] - last_beat['start'])
    last_placement = compute_finley_placement(
        boxes['stage'], bounds, outgoing_chart, last_beat.get('bag_offers'),
        None, last_beat.get('story_role'), False, last_span,
    )
    move_duration = FINLEY_MOVE_DURATION_SEC
    card_fade_sec = CARD_CROSSFADE_SEC
    outro_phrases = build_debounced_speech_windows(
        marks, max_bridge_gap_sec=MIN_WORD_BRIDGE_GAP_SEC,
    )
    tracker = mouth_tracker or MouthStateHysteresis(
        min_hold_sec=MIN_MOUTH_HOLD_SEC, min_pause_gap_sec=MIN_PAUSE_GAP_SEC,
    )
    tail_cutoff_t = max(0.0, span - LOOP_TAIL_CLOSE_SEC)
    for index in range(frame_count):
        t = index / fps
        blend = min(1.0, (index + 1) / transition_frames)
        in_tail_close = t >= tail_cutoff_t - 1e-6
        in_outro_phrase = False if in_tail_close else (
            any(s <= t <= e for s, e in outro_phrases) if outro_phrases else (t < end_word)
        )
        raw_energy = (
            0.0 if in_tail_close else (
                speech_levels_seq[index]
                if speech_levels_seq and index < len(speech_levels_seq)
                else (0.72 if in_outro_phrase else 0.0)
            )
        )
        chunk = next((c for c in chunks if c['start'] <= t < c['end']), chunks[-1] if chunks else {})
        show_fading_card = outgoing_chart is not None and t < card_fade_sec
        card_alpha = 1.0 - ease_out_cubic(t / card_fade_sec) if show_fading_card else 1.0
        outro_frame = render_frame(
            theme_cfg=theme_cfg,
            scene_name=last_beat['scene'],
            pose_name='confident',
            badge_text=theme_cfg.get('channel_handle', '@marginofmath'),
            caption_text=chunk.get('text', ''),
            is_speaking=in_outro_phrase,
            frame_idx=start_frame_idx + index,
            camera_motion='steady',
            beat_progress=min(1.0, t / span),
            prev_pose=last_beat.get('pose', 'confident'),
            pose_blend=cubic_bezier_ease(blend),
            word_timings=chunk.get('words'),
            current_t=t,
            is_hook=False,
            chart=outgoing_chart if show_fading_card else None,
            pose_elapsed=t,
            speech_energy=raw_energy,
            shot_role='outro',
            shot_time=t,
            shot_span=span,
            micro_tag=None,
            chart_elapsed=outgoing_chart_elapsed + t,
            prev_finley_placement=last_placement,
            move_duration=move_duration,
            chart_alpha=card_alpha,
            visual_recipe=last_beat.get('visual_recipe'),
            speech_windows=outro_phrases or None,
            speech_word_timings=marks or None,
            mouth_tracker=tracker,
            clip_end_t=span,
        )
        yield outro_frame


def render_short(theme_cfg, script_data, work_dir):
    work_dir.mkdir(parents=True, exist_ok=True)
    if theme_cfg.get('outro'):
        spoken = ' '.join(b['spoken_text'] for b in script_data['beats'])
        closing = closing_line(theme_cfg['outro'], spoken, video_format='short', script_data=script_data)
        script_data['closing_line'] = closing
        theme_cfg = dict(theme_cfg, outro=dict(theme_cfg['outro'], spoken_text=closing))
    if script_data.get('story_arc') == 'everyday_45_55s' and theme_cfg.get('audio', {}).get('story_final_duration_sec'):
        theme_cfg = dict(
            theme_cfg,
            audio=dict(theme_cfg['audio'], final_duration_sec=theme_cfg['audio']['story_final_duration_sec']),
        )
    if script_data.get('story_arc') == 'everyday_45_55s':
        audio_overrides = dict(theme_cfg.get('audio') or {})
        if audio_overrides.get('story_hook_max_sec'):
            audio_overrides['hook_max_sec'] = audio_overrides['story_hook_max_sec']
        if audio_overrides.get('story_final_duration_sec'):
            audio_overrides['final_duration_sec'] = audio_overrides['story_final_duration_sec']
        theme_cfg = dict(theme_cfg, audio=audio_overrides)
    # MP4 audio preserves AAC encoder priming, unlike a raw ADTS stream.
    mixed_audio = work_dir / 'audio_mix.m4a'
    out_mp4 = work_dir / 'final_short.mp4'
    try:
        duration, beats = build_timed_audio_and_timeline(script_data['beats'], theme_cfg, work_dir, mixed_audio)
    except ShortRuntime as exc:
        audio = theme_cfg['audio']
        rate = audio.get('tts_rate', '+0%')
        adjusted = round((100 + int(rate.rstrip('%'))) * exc.rate_factor - 100)
        if not -25 <= adjusted <= 25:
            raise
        adjusted_audio = dict(audio, hook_rate=rate, tts_rate=f'{adjusted:+d}%')
        print(f'Retiming approved narration at {adjusted:+d}% before requesting a rewrite.', flush=True)
        duration, beats = build_timed_audio_and_timeline(
            script_data['beats'], dict(theme_cfg, audio=adjusted_audio), work_dir, mixed_audio)
    tail_file = work_dir / 'outro_tail_silence_ms.json'
    if tail_file.exists():
        try:
            script_data['trailing_silence_ms'] = float(
                json.loads(tail_file.read_text(encoding='utf-8')).get('trailing_silence_ms', 0.0)
            )
        except (ValueError, TypeError, json.JSONDecodeError):
            pass
    body_duration = beats[-1]['end']
    w, h = theme_cfg['visuals']['resolution']
    fps = int(theme_cfg['visuals']['fps'])
    reveal_punches = [float(b['start']) for b in beats if b.get('story_role') in ('revelation', 'payoff')]
    camera_vf = build_ffmpeg_camera_vf(w, h, duration_sec=duration, max_zoom=1.05, punch_times=reveal_punches)

    with subprocess.Popen(
        [
            ffmpeg_bin(), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo',
            '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-', '-i', str(mixed_audio),
            '-vf', camera_vf,
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast',
            '-c:a', 'copy', '-movflags', '+faststart', '-shortest', str(out_mp4),
        ],
        stdin=subprocess.PIPE,
    ) as proc:
        assert proc.stdin is not None
        try:
            body_frame_count = math.ceil(body_duration * fps - 1e-8)
            for frame in iter_short_frames(theme_cfg, beats, body_duration, script_data=script_data):
                proc.stdin.write(frame.tobytes())
            if outro_cfg := theme_cfg.get('outro'):
                remaining_frames = round((duration - body_duration) * fps)
                marks_file = work_dir / 'outro_marks.json'
                outro_marks = json.loads(marks_file.read_text(encoding='utf-8')) if marks_file.exists() else []
                levels_file = work_dir / 'outro_levels.json'
                outro_levels = json.loads(levels_file.read_text(encoding='utf-8')) if levels_file.exists() else []
                last_chart_beat = next((b for b in reversed(beats) if b.get('chart')), None)
                outgoing_chart = last_chart_beat['chart'] if last_chart_beat else None
                outgoing_chart_elapsed = (body_duration - last_chart_beat['start']) if last_chart_beat else 0.0
                for outro_frame in _iter_outro_frames(
                    theme_cfg, beats[-1], frame, remaining_frames, outro_cfg['transition_sec'],
                    fps, outro_cfg['spoken_text'], outro_marks,
                    outgoing_chart=outgoing_chart, outgoing_chart_elapsed=outgoing_chart_elapsed,
                    speech_levels_seq=outro_levels,
                    start_frame_idx=body_frame_count,
                ):
                    proc.stdin.write(outro_frame.tobytes())
            proc.stdin.close()
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise RuntimeError(f'FFmpeg video encoding failed with code {proc.returncode}.')
    return out_mp4
