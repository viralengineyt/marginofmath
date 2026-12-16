from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import re

from PIL import Image

from engine.renderer.audio_mixer import build_timed_audio_and_timeline, snap_to_beat
from engine.renderer.closing import closing_line
from engine.renderer.design_tokens import micro_beat_slices, shorts_safe_boxes
from engine.renderer.compositor import (
    LOOP_TAIL_CLOSE_SEC,
    MIN_MOUTH_HOLD_SEC,
    MIN_PAUSE_GAP_SEC,
    MIN_WORD_BRIDGE_GAP_SEC,
    MouthStateHysteresis,
    build_debounced_speech_windows,
    compile_keyframe_scene_clip,
    compute_finley_placement,
    concat_scene_clips_with_audio,
    ease_in_out_cosine,
    ease_out_cubic,
    generate_sub_beat_events,
    render_frame,
)
from engine.renderer.manim_layer import try_prepare_manim_cache
from engine.renderer.shot_recipes import resolve_shot_recipe

POSE_CROSSFADE_SEC = 0.32
CARD_CROSSFADE_SEC = 0.35
FINLEY_MOVE_DURATION_SEC = 0.42
LOOP_SETTLE_SEC = 0.45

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
            # Hide the final answer value at t=0.0s: show only the two competing options/labels.
            l0 = str(r0.get('label', '')).strip()
            l1 = str(r1.get('label', '')).strip()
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
            # Comparison cards sit in the right editorial column; always point inward toward the card.
            chart_pose = 'explaining_chart_right'
            cycle = [chart_pose, 'pointing_b', 'explaining']
            if sub_idx > 0:
                pose = cycle[sub_idx % len(cycle)]
        elif sub_idx > 0:
            pose = 'pointing_b' if sub_idx % 2 == 1 else 'explaining'
    return pose, None


def iter_short_frames(theme_cfg, beats, duration, *, script_data: dict | None = None,
                      mouth_tracker: MouthStateHysteresis | None = None,
                      telemetry_out: list[dict] | None = None):
    visuals = theme_cfg['visuals']
    fps = int(visuals['fps'])
    motion = visuals.get('mascot_motion', {})
    transition_sec = max(0.04, float(motion.get('transition_sec', 0.34)))
    active_idx = 0
    pose_start = beats[0]['start']
    prior_pose = 'neutral'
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
    out_is_hook = False
    badge_tx_start_t = -10.0
    card_tx_start_t = -10.0
    scene_tx_start_t = -10.0
    out_scene_name = ''
    out_shot_role = ''
    pause_out_fade_sec = CARD_CROSSFADE_SEC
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
    pre_chart_pose_start_t: float | None = None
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
            if next_beat.get('story_role') == 'revelation' and pre_chart_pose_start_t is not None:
                pose_start = pre_chart_pose_start_t
                pre_chart_pose_start_t = None
            elif next_pose != prior_pose:
                pose_start = next_beat['start']
                pre_chart_pose_start_t = None
            else:
                pre_chart_pose_start_t = None
            # Track outgoing cards & headers so beat/pause transitions crossfade smoothly with zero blank frames.
            next_chart = next_beat.get('chart') or (active_chart if next_beat.get('story_role') == 'payoff' else None)
            next_choices = frame1_choices if active_idx < 2 else None
            next_span = max(0.1, next_beat['end'] - next_beat['start'])
            pause_out_fade_sec = max(CARD_CROSSFADE_SEC, next_span * 0.85) if next_beat.get('story_role') == 'pause' else CARD_CROSSFADE_SEC
            if prev_chart is not None and prev_chart is not next_chart:
                out_chart = prev_chart
                out_chart_elapsed = max(0.0, prev_beat['end'] - (chart_start_t or prev_beat['start']))
                out_choices = None
                out_visual_recipe = prev_beat.get('visual_recipe')
                card_tx_start_t = next_beat['start']
            elif prev_choices and not next_choices and next_chart is None:
                out_choices = prev_choices
                out_choice_tones = beats[0].get('choice_tones')
                out_chart = None
                card_tx_start_t = next_beat['start']
            else:
                out_chart = None
                out_choices = None

            prev_badge = prev_beat.get('badge_text', '') or out_badge_text
            next_badge = next_beat.get('badge_text', '')
            if prev_badge and prev_badge != next_badge:
                out_badge_text = prev_badge
                out_is_hook = (active_idx - 1 == 0)
                badge_tx_start_t = next_beat['start']
            else:
                out_badge_text = ''
            if prev_beat.get('scene') != next_beat.get('scene') or prev_beat.get('story_role') != next_beat.get('story_role'):
                out_scene_name = prev_beat.get('scene') or ''
                out_shot_role = prev_beat.get('story_role') or ''
                scene_tx_start_t = next_beat['start']
            else:
                out_scene_name = ''
                out_shot_role = ''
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
        blend = 1.0 if target_pose == prior_pose else min(1.0, pose_age / POSE_CROSSFADE_SEC)

        next_beat_peek = beats[active_idx + 1] if active_idx + 1 < len(beats) else None
        pre_chart_alpha = 1.0
        if beat.get('chart'):
            if active_chart is not beat['chart']:
                chart_start_t = beat['start']
            active_chart = beat['chart']
        # During a pause right before a chart beat, overlap incoming card & header fade-in cleanly so zero blank frames occur.
        chart = beat.get('chart') or (active_chart if beat.get('story_role') == 'payoff' else None)
        pre_chart_pose_override = None
        if chart is None and beat.get('story_role') == 'pause' and next_beat_peek and next_beat_peek.get('chart'):
            pre_start = max(beat['start'], min(beat['end'] - CARD_CROSSFADE_SEC, beat['start'] + span * 0.16))
            if t >= pre_start:
                chart = next_beat_peek['chart']
                if active_chart is not chart:
                    chart_start_t = pre_start
                active_chart = chart
                pre_chart_alpha = ease_out_cubic(min(1.0, (t - pre_start) / max(0.10, beat['end'] - pre_start)))
                # Begin smooth 0.32s pre-blend into explaining_chart_right so wrist aims smoothly by Beat 3 start.
                pre_pose_start = max(pre_start, beat['end'] - POSE_CROSSFADE_SEC)
                if t >= pre_pose_start:
                    if pre_chart_pose_start_t is None:
                        pre_chart_pose_start_t = pre_pose_start
                    pre_chart_pose_override = (
                        'explaining_chart_right',
                        min(1.0, (t - pre_chart_pose_start_t) / POSE_CROSSFADE_SEC),
                        max(0.0, t - pre_chart_pose_start_t),
                    )

        chart_elapsed = max(0.0, t - chart_start_t) if (chart and chart_start_t is not None) else elapsed
        tx_elapsed = max(0.0, t - card_tx_start_t)
        outgoing_card_alpha = (
            max(0.0, 1.0 - ease_out_cubic(tx_elapsed / pause_out_fade_sec))
            if (out_chart is not None or out_choices is not None) and tx_elapsed < pause_out_fade_sec
            else 0.0
        )
        badge_tx_elapsed = max(0.0, t - badge_tx_start_t)
        badge_fade_dur = pause_out_fade_sec if beat.get('story_role') == 'pause' else CARD_CROSSFADE_SEC
        outgoing_badge_alpha = (
            max(0.0, 1.0 - ease_out_cubic(badge_tx_elapsed / badge_fade_dur))
            if out_badge_text and badge_tx_elapsed < badge_fade_dur
            else 0.0
        )
        eff_badge = beat['badge_text']
        eff_badge_alpha = ease_out_cubic(min(1.0, elapsed / CARD_CROSSFADE_SEC)) if (eff_badge and badge_tx_elapsed < CARD_CROSSFADE_SEC) else 1.0
        eff_badge_is_hook = first
        if not eff_badge and beat.get('story_role') == 'pause' and next_beat_peek and next_beat_peek.get('badge_text'):
            pre_b_start = max(beat['start'], min(beat['end'] - CARD_CROSSFADE_SEC, beat['start'] + span * 0.16))
            if t >= pre_b_start:
                eff_badge = next_beat_peek['badge_text']
                eff_badge_alpha = ease_out_cubic(min(1.0, (t - pre_b_start) / max(0.10, beat['end'] - pre_b_start)))
                eff_badge_is_hook = False

        manim_frame = None
        if chart and manim_frames:
            m_idx = min(len(manim_frames) - 1, max(0, round(chart_elapsed * fps)))
            manim_frame = manim_frames[m_idx]
        chunk = next((c for c in beat['caption_chunks'] if c['start'] <= t < c['end']), {})
        energy = _speech_energy(beat, t, fps)
        phrases = beat_phrases[active_idx]
        in_phrase = (
            any(s <= t <= e for s, e in phrases)
            if phrases
            else (beat['voice_start'] <= t < beat['voice_end'] and energy > 0.05)
        )
        cam_motion = 'punch_in' if (chart and beat.get('story_role') == 'revelation') else beat['camera_motion']
        eff_target_pose = pre_chart_pose_override[0] if pre_chart_pose_override else target_pose
        if pre_chart_pose_override:
            eff_prev_pose_arg = target_pose
            eff_blend_arg = pre_chart_pose_override[1]
            eff_pose_elapsed_arg = pre_chart_pose_override[2]
        else:
            eff_prev_pose_arg = prior_pose
            eff_blend_arg = blend
            eff_pose_elapsed_arg = t - pose_start
        frame_tele: dict = {} if telemetry_out is not None else None
        frame = render_frame(
            theme_cfg=theme_cfg, scene_name=beat['scene'], pose_name=eff_target_pose,
            badge_text=eff_badge, caption_text=chunk.get('text', ''),
            is_speaking=in_phrase, frame_idx=idx,
            camera_motion=cam_motion,
            beat_progress=elapsed / (0.8 if first else max(0.05, span)),
            prev_pose=eff_prev_pose_arg, pose_blend=eff_blend_arg, pose_elapsed=eff_pose_elapsed_arg,
            choices=frame1_choices if active_idx < 2 else None,
            choice_tones=beats[0].get('choice_tones') if active_idx < 2 else None,
            shot_role=beat.get('story_role'), shot_time=elapsed, shot_span=span,
            bag_offers=beat.get('bag_offers'), worked_bags=proof_count,
            previous_pose_elapsed=prior_elapsed, speech_energy=energy,
            word_timings=chunk.get('words'), current_t=t, is_hook=eff_badge_is_hook if not (active_idx < 2 and frame1_choices and first) else first, chart=chart,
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
            outgoing_badge_text=out_badge_text, outgoing_badge_alpha=outgoing_badge_alpha,
            outgoing_is_hook=out_is_hook, badge_alpha=eff_badge_alpha,
            telemetry_sink=frame_tele,
        )
        if telemetry_out is not None and frame_tele is not None:
            telemetry_out.append(frame_tele)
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
                       mouth_tracker: MouthStateHysteresis | None = None, start_frame_idx: int = 0,
                       hook_beat: dict | None = None, hook_choices: list | None = None,
                       telemetry_out: list[dict] | None = None):
    """Render the outro in the unified Finley world, gliding to center and settling into Frame-0 loop pose."""
    del outgoing  # Continuous frame-by-frame glide avoids double-Finley crossfade ghosting.
    del transition_sec
    transition_frames = max(1, round(POSE_CROSSFADE_SEC * fps))
    span = max(0.2, frame_count / fps)
    end_word = marks[-1]['end'] if marks else max(0.2, span - LOOP_SETTLE_SEC)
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
    settle_start = max(end_word, span - LOOP_SETTLE_SEC) if (span - end_word >= 0.30) else max(0.0, span - min(LOOP_SETTLE_SEC, span * 0.25))
    tail_cutoff_t = min(settle_start, max(0.0, span - LOOP_TAIL_CLOSE_SEC))
    hook_badge = (hook_beat or {}).get('badge_text', '')
    hook_scene = (hook_beat or {}).get('scene') or last_beat['scene']
    # Frame 0 opens in canonical 'neutral' pose, so final 0.45s settles smoothly back to 'neutral'.
    hook_pose = 'neutral'
    handle_badge = theme_cfg.get('channel_handle', '@marginofmath')
    last_badge = last_beat.get('badge_text', '')

    for index in range(frame_count):
        t = index / fps
        in_settle = t >= settle_start - 1e-6
        settle_den = max(1.0 / fps, (span - 1.0 / fps) - settle_start)
        settle_u = min(1.0, max(0.0, (t - settle_start) / settle_den)) if in_settle else 0.0
        settle_ease = ease_out_cubic(settle_u) if in_settle else 0.0

        breath_close_t = max(end_word, span - 0.28)
        in_tail_close = t >= breath_close_t - 1e-6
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
        caption_alpha = max(0.0, 1.0 - ease_out_cubic(min(1.0, (t - settle_start) / 0.16))) if in_settle else 1.0

        # Card crossfades: outgoing chart fades out cleanly before Finley settles at center.
        outro_card_fade = 0.28
        show_fading_chart = outgoing_chart is not None and t < outro_card_fade
        fading_chart_alpha = max(0.0, 1.0 - ease_out_cubic(t / outro_card_fade)) if show_fading_chart else 0.0

        if in_settle and hook_choices:
            active_choices = hook_choices
            choices_alpha = settle_ease
            choices_is_hook = True
            active_chart = None
            out_chart_arg = outgoing_chart if show_fading_chart else None
            out_chart_alpha = fading_chart_alpha
            active_chart_alpha = choices_alpha
        elif show_fading_chart:
            active_choices = None
            choices_is_hook = False
            active_chart = None
            out_chart_arg = outgoing_chart
            out_chart_alpha = fading_chart_alpha
            active_chart_alpha = 1.0
        else:
            active_choices = None
            choices_is_hook = False
            active_chart = None
            out_chart_arg = None
            out_chart_alpha = 0.0
            active_chart_alpha = 1.0

        # Header crossfade: last_badge -> @marginofmath at outro start, then @marginofmath -> hook_badge in final 0.45s settle.
        if in_settle and hook_badge:
            eff_badge = hook_badge
            eff_badge_alpha = settle_ease
            eff_badge_is_hook = True
            out_b_text = handle_badge
            out_b_alpha = max(0.0, 1.0 - settle_ease)
            out_b_hook = False
        elif last_badge and t < card_fade_sec:
            eff_badge = handle_badge
            eff_badge_alpha = ease_out_cubic(min(1.0, t / card_fade_sec))
            eff_badge_is_hook = False
            out_b_text = last_badge
            out_b_alpha = max(0.0, 1.0 - eff_badge_alpha)
            out_b_hook = False
        else:
            eff_badge = handle_badge
            eff_badge_alpha = 1.0
            eff_badge_is_hook = False
            out_b_text = ''
            out_b_alpha = 0.0
            out_b_hook = False

        if in_settle:
            eff_prev_pose = 'confident_rule'
            eff_pose = hook_pose
            pose_blend_val = min(1.0, (t - settle_start) / max(0.1, settle_den))
        else:
            eff_prev_pose = last_beat.get('pose', 'confident')
            eff_pose = 'confident_rule'
            pose_blend_val = min(1.0, (index + 1) / transition_frames)

        frame_tele: dict | None = {} if telemetry_out is not None else None
        outro_frame = render_frame(
            theme_cfg=theme_cfg,
            scene_name=last_beat['scene'],
            pose_name=eff_pose,
            badge_text=eff_badge,
            caption_text=chunk.get('text', ''),
            is_speaking=in_outro_phrase,
            frame_idx=start_frame_idx + index,
            camera_motion='steady',
            beat_progress=min(1.0, t / span),
            prev_pose=eff_prev_pose,
            pose_blend=pose_blend_val,
            word_timings=chunk.get('words'),
            current_t=t,
            is_hook=choices_is_hook if active_choices else eff_badge_is_hook,
            chart=active_chart,
            pose_elapsed=(t - settle_start) if in_settle else t,
            speech_energy=raw_energy,
            choices=active_choices,
            choice_tones=(hook_beat or {}).get('choice_tones') if active_choices else None,
            shot_role='outro',
            shot_time=max(0.0, t - 0.14) if outgoing_chart is not None else t,
            shot_span=span,
            micro_tag=None,
            chart_elapsed=outgoing_chart_elapsed + t,
            prev_finley_placement=last_placement,
            move_duration=move_duration,
            chart_alpha=active_chart_alpha,
            visual_recipe=last_beat.get('visual_recipe'),
            speech_windows=outro_phrases or None,
            speech_word_timings=marks or None,
            mouth_tracker=tracker,
            clip_end_t=span,
            outgoing_chart=out_chart_arg,
            outgoing_chart_elapsed=outgoing_chart_elapsed + t,
            outgoing_card_alpha=out_chart_alpha,
            outgoing_visual_recipe=last_beat.get('visual_recipe'),
            outgoing_shot_role=last_beat.get('story_role'),
            outgoing_badge_text=out_b_text,
            outgoing_badge_alpha=out_b_alpha,
            outgoing_is_hook=out_b_hook,
            badge_alpha=eff_badge_alpha,
            caption_alpha=caption_alpha,
            loop_settle_progress=settle_ease,
            loop_target_scene=hook_scene,
            telemetry_sink=frame_tele,
        )
        if telemetry_out is not None and frame_tele is not None:
            telemetry_out.append(frame_tele)
        yield outro_frame


def render_short(theme_cfg, script_data, work_dir, *, telemetry_path: Path | None = None):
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
    duration, beats = build_timed_audio_and_timeline(
        script_data['beats'], theme_cfg, work_dir, mixed_audio,
        tail_breath_sec=0.28, loop_settle_sec=LOOP_SETTLE_SEC,
    )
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

    kf_dir = work_dir / 'keyframes'
    kf_dir.mkdir(parents=True, exist_ok=True)
    boxes = shorts_safe_boxes(theme_cfg)
    bounds = (boxes['header'][0], boxes['header'][2])
    frame1_choices = _derive_mute_contrast_choices(beats, script_data)

    telemetry_frames: list[dict] = []
    outro_chunks_list: list[dict] = []
    compile_jobs: list[tuple[int, list[Path], float, Path]] = []

    active_chart = None
    chart_start_t = 0.0
    prev_placement = None
    prior_pose = 'neutral'
    proof_count = 0

    for idx, beat in enumerate(beats):
        span = max(0.1, float(beat['end']) - float(beat['start']))
        role = beat.get('story_role')
        if role == 'revelation':
            proof_count += 1
        if beat.get('chart'):
            active_chart = beat['chart']
            chart_start_t = float(beat['start'])
        chart = beat.get('chart') or (active_chart if role == 'payoff' else None)
        is_hook = (idx == 0)
        pose_name = str(beat.get('pose') or 'explaining')
        choices = frame1_choices if idx < 2 else None
        choice_tones = beats[0].get('choice_tones') if idx < 2 else None
        recipe = resolve_shot_recipe(beat)
        chunks = beat.get('caption_chunks') or []

        if role == 'pause' or span < 1.2:
            rel_times = [0.5 * span]
        elif role in ('revelation', 'escalation') or span >= 6.0:
            rel_times = [0.12 * span, 0.52 * span, 0.90 * span]
        else:
            rel_times = [0.18 * span, 0.85 * span]

        kf_paths: list[Path] = []
        for k_idx, rel_t in enumerate(rel_times):
            abs_t = float(beat['start']) + rel_t
            chunk = next((c for c in chunks if c['start'] <= abs_t < c['end']), chunks[min(k_idx, len(chunks) - 1)] if chunks else {})
            kf_pose = pose_name
            if role in ('revelation', 'payoff') and chart and k_idx > 0:
                kf_pose = 'explaining_chart_right' if k_idx == 1 else 'pointing_b'
            elif role == 'escalation' and k_idx > 0:
                kf_pose = 'stressed' if k_idx == len(rel_times) - 1 else 'looking_right'
            frame_tele: dict = {}
            img = render_frame(
                theme_cfg=theme_cfg,
                scene_name=beat['scene'],
                pose_name=kf_pose,
                badge_text=beat.get('badge_text', ''),
                caption_text=chunk.get('text', ''),
                is_speaking=(role != 'pause' and bool(beat.get('spoken_text'))),
                frame_idx=round(abs_t * fps),
                camera_motion='steady',
                beat_progress=min(1.0, rel_t / max(0.05, span)),
                prev_pose=prior_pose,
                pose_blend=1.0,
                pose_elapsed=max(0.4, rel_t),
                choices=choices,
                choice_tones=choice_tones,
                shot_role=role,
                shot_time=rel_t,
                shot_span=span,
                bag_offers=beat.get('bag_offers'),
                worked_bags=proof_count,
                speech_energy=0.65 if role != 'pause' else 0.0,
                word_timings=chunk.get('words'),
                current_t=abs_t,
                is_hook=is_hook,
                chart=chart,
                timeline_progress=abs_t / max(0.05, duration),
                shot_recipe=recipe,
                chart_elapsed=max(0.4, abs_t - chart_start_t) if chart else rel_t,
                prev_finley_placement=prev_placement,
                visual_recipe=beat.get('visual_recipe'),
                speech_word_timings=beat.get('word_timings'),
                wide_card=True,
                telemetry_sink=frame_tele,
            )
            telemetry_frames.append(frame_tele)
            kf_path = kf_dir / f'beat_{idx:02d}_kf_{k_idx}.png'
            img.save(kf_path, format='PNG', compress_level=1)
            kf_paths.append(kf_path)

        prev_placement = compute_finley_placement(
            boxes['stage'], bounds, chart, beat.get('bag_offers'),
            choices, role, is_hook, span, prev_placement=prev_placement,
        )
        prior_pose = pose_name
        clip_path = kf_dir / f'beat_{idx:02d}.mp4'
        compile_jobs.append((idx, kf_paths, span, clip_path))

    if outro_cfg := theme_cfg.get('outro'):
        outro_span = max(0.2, float(duration) - float(body_duration))
        marks_file = work_dir / 'outro_marks.json'
        outro_marks = json.loads(marks_file.read_text(encoding='utf-8')) if marks_file.exists() else []
        outro_chunks_list = _outro_chunks(outro_marks, outro_cfg['spoken_text'], outro_span)
        hook_beat = beats[0]
        hook_badge = hook_beat.get('badge_text', '')
        hook_scene = hook_beat.get('scene') or beats[-1]['scene']
        handle_badge = theme_cfg.get('channel_handle', '@marginofmath')
        outro_kfs: list[Path] = []

        last_chart_beat = next((b for b in reversed(beats) if b.get('chart')), None)
        persistent_chart = last_chart_beat['chart'] if last_chart_beat else None

        kf0_tele: dict = {}
        outro_kf0 = render_frame(
            theme_cfg=theme_cfg,
            scene_name=beats[-1]['scene'],
            pose_name='confident_rule',
            badge_text=handle_badge,
            caption_text=(outro_chunks_list[0].get('text', '') if outro_chunks_list else ''),
            is_speaking=True,
            frame_idx=round((body_duration + 0.15 * outro_span) * fps),
            camera_motion='steady',
            beat_progress=0.25,
            prev_pose=prior_pose,
            pose_blend=1.0,
            pose_elapsed=0.4,
            word_timings=(outro_chunks_list[0].get('words') if outro_chunks_list else None),
            current_t=0.25 * outro_span,
            is_hook=False,
            chart=persistent_chart,
            shot_role='outro',
            shot_time=0.25 * outro_span,
            shot_span=outro_span,
            speech_energy=0.6,
            wide_card=True,
            telemetry_sink=kf0_tele,
        )
        telemetry_frames.append(kf0_tele)
        kf0_path = kf_dir / 'outro_kf_0.png'
        outro_kf0.save(kf0_path, format='PNG', compress_level=1)
        outro_kfs.append(kf0_path)

        # Final outro keyframe settles into Frame 0's hook card for a seamless loop (< 0.025 diff).
        kf1_tele: dict = {}
        outro_kf1 = render_frame(
            theme_cfg=theme_cfg,
            scene_name=hook_scene,
            pose_name=str(hook_beat.get('pose') or 'explaining'),
            badge_text=hook_badge or handle_badge,
            caption_text='',
            is_speaking=False,
            frame_idx=round(duration * fps),
            camera_motion='steady',
            beat_progress=0.0,
            prev_pose='neutral',
            pose_blend=1.0,
            pose_elapsed=0.4,
            current_t=0.0,
            is_hook=bool(hook_badge),
            chart=hook_beat.get('chart'),
            choices=frame1_choices,
            choice_tones=hook_beat.get('choice_tones'),
            shot_role='outro',
            shot_time=outro_span,
            shot_span=outro_span,
            speech_energy=0.0,
            loop_settle_progress=0.0,
            wide_card=True,
            telemetry_sink=kf1_tele,
        )
        telemetry_frames.append(kf1_tele)
        kf1_path = kf_dir / 'outro_kf_1.png'
        outro_kf1.save(kf1_path, format='PNG', compress_level=1)
        outro_kfs.append(kf1_path)
        compile_jobs.append((len(beats), outro_kfs, outro_span, kf_dir / 'outro.mp4'))

    print(f'[Render] Compiling {len(compile_jobs)} Short keyframe clips at {w}x{h}@{fps}fps...', flush=True)
    compiled_clips: list[Path] = [Path()] * len(compile_jobs)

    def _compile_one(job: tuple[int, list[Path], float, Path]) -> tuple[int, Path]:
        j_idx, kfs, j_dur, j_out = job
        compile_keyframe_scene_clip(kfs, j_dur, j_out, fps=fps, transition_sec=0.30)
        print(f'[Render] Short clip {j_idx + 1}/{len(compile_jobs)} ready ({j_dur:.1f}s)', flush=True)
        return j_idx, j_out

    with ThreadPoolExecutor(max_workers=min(4, max(1, len(compile_jobs)))) as pool:
        for j_idx, j_out in pool.map(_compile_one, compile_jobs):
            compiled_clips[j_idx] = j_out

    concat_scene_clips_with_audio(compiled_clips, mixed_audio, out_mp4, work_dir=work_dir)
    print(f'[Render] Short compiled to {out_mp4} ({duration:.2f}s)', flush=True)
    caption_chunks_all = [
        str(c.get('text') or '').strip()
        for b in beats
        for c in (b.get('caption_chunks') or [])
        if str(c.get('text') or '').strip()
    ] + [
        str(c.get('text') or '').strip()
        for c in outro_chunks_list
        if str(c.get('text') or '').strip()
    ]
    sub_beat_events_all: list[dict] = []
    for b in beats:
        b_start = float(b.get('start') or 0.0)
        b_end = float(b.get('end') or b_start)
        b_dur = max(0.0, b_end - b_start)
        if b_dur > 0.0:
            sub_beat_events_all.extend(generate_sub_beat_events(
                b_dur, start_sec=b_start, fps=fps,
                shot_role=b.get('story_role'), chart=b.get('chart'), base_pose=str(b.get('pose') or 'explaining'),
            ))
    if duration > body_duration + 0.05:
        sub_beat_events_all.extend(generate_sub_beat_events(
            duration - body_duration, start_sec=body_duration, fps=fps,
            shot_role='outro', chart=None, base_pose='confident_rule',
        ))
    narration_text = ' '.join(
        str(b.get('spoken_text') or '').strip()
        for b in beats
        if isinstance(b, dict) and str(b.get('spoken_text') or '').strip()
    )
    tele_payload = {
        'content_mode': 'short',
        'width': w,
        'height': h,
        'fps': fps,
        'duration_sec': round(duration, 4),
        'title': str(script_data.get('title') or ''),
        'margin_rule': str(script_data.get('closing_line') or script_data.get('margin_rule') or ''),
        'narration_text': narration_text,
        'sub_beat_events': sub_beat_events_all,
        'caption_chunks': caption_chunks_all,
        'frames': telemetry_frames,
    }
    tele_target = Path(telemetry_path) if telemetry_path is not None else (work_dir / 'telemetry.json')
    tele_target.parent.mkdir(parents=True, exist_ok=True)
    tele_target.write_text(json.dumps(tele_payload), encoding='utf-8')
    script_data['_telemetry_path'] = str(tele_target)
    return out_mp4
