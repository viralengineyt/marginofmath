"""Unit tests for dual-format MP4 QA gates, Gemini Vision self-upgrading rules, Thumbnail Art Director, and Long-Form polish."""
from __future__ import annotations

from array import array
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from PIL import Image, ImageDraw
import yaml

from engine.agents import director_gate
from engine.agents.strategy_store import (
    AUTO_QA_RULES_HEADER,
    PERF_SECTION_HEADER,
    append_auto_learned_qa_rules,
    load_learned_edit_rules,
)
from engine.agents.video_qa_gate import run_gemini_vision_rule_learner, run_mp4_qa_gate
from engine.renderer.compositor import apply_learned_rules_to_cfg
from engine.renderer.design_tokens import ffmpeg_bin
from engine.renderer.thumbnail import (
    art_direct_thumbnail,
    audit_mobile_thumbnail_contrast,
    render_thumbnail_archetype,
)
from engine.weekly_episode import _draw_dynamic_stage, _draw_landscape_story_backdrop


def _synth_mp4(
    out_mp4: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 15,
    frame_drawer,
    num_frames: int = 75,
    pause_intervals_ms: list[tuple[int, int]] | None = None,
    tail_silence_ms: int = 150,
    ambient_floor_db: float | None = -32.0,
) -> Path:
    """Render a deterministic real H.264 + AAC test MP4 using FFmpeg + Pillow."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    sr = 16000
    total_dur = num_frames / fps
    total_samples = round(total_dur * sr)
    pauses = pause_intervals_ms if pause_intervals_ms is not None else []
    tail_start_sample = max(0, total_samples - round(tail_silence_ms * sr / 1000.0))
    bed_amp = (
        round(32768.0 * math.sqrt(2.0) * (10.0 ** (float(ambient_floor_db) / 20.0)))
        if ambient_floor_db is not None
        else 0
    )

    pcm = array('h')
    for s_idx in range(total_samples):
        if s_idx >= tail_start_sample:
            pcm.append(0)
            continue
        t_ms = s_idx * 1000.0 / sr
        if any(a <= t_ms < b for a, b in pauses):
            pcm.append(round(bed_amp * math.sin(2.0 * math.pi * 110.0 * s_idx / sr)) if bed_amp else 0)
        else:
            pcm.append(round(9000 * math.sin(2.0 * math.pi * 220.0 * s_idx / sr)))

    wav_path = out_mp4.with_suffix('.wav')
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    ff = ffmpeg_bin()
    cmd = [
        ff, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
        '-s', f'{width}x{height}', '-framerate', str(fps), '-i', '-', '-i', str(wav_path),
        '-r', str(fps), '-fps_mode', 'cfr',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '192k', '-shortest', str(out_mp4),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        assert proc.stdin is not None
        for i in range(num_frames):
            img = frame_drawer(i, num_frames, width, height)
            proc.stdin.write(img.tobytes())
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError('Synthetic test MP4 encode failed.')
    return out_mp4


def _draw_clean_short_frame(
    idx: int,
    total: int,
    w: int,
    h: int,
    *,
    blank_idx: int | None = None,
    spike_idx: int | None = None,
    broken_loop: bool = False,
    static_finley: bool = False,
) -> Image.Image:
    im = Image.new('RGB', (w, h), '#FAF9F5')
    if idx == blank_idx:
        return im
    d = ImageDraw.Draw(im)
    if broken_loop and idx == total - 1:
        d.rectangle((0, 0, w, h), fill='#16202A')
        return im
    # Smooth card bar gently sliding (identical on frame 0 and total-1 for clean loop!)
    phase = math.sin(math.pi * idx / max(1, total - 1))
    shift = round(45 * phase)
    d.rounded_rectangle((140 + shift, 320, 940 + shift, 880), radius=24, fill='#F0EEE6', outline='#1B6B63', width=4)
    d.rounded_rectangle((190 + shift, 440, 880 + shift, 520), radius=12, fill='#C84B31')
    fin_bob = 0 if static_finley else round(8 * math.sin(2.0 * math.pi * idx / max(1, total - 1)))
    d.rounded_rectangle((220, 1020 + fin_bob, 340, 1340 + fin_bob), radius=20, fill='#3464AF')
    if idx == spike_idx:
        d.rectangle((80, 180, 1000, 1700), fill='#111111')
    return im


class TestVideoQAGateAndArtDirector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))

    def test_video_qa_gate_passes_clean_short_and_catches_all_failures(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            clean_pauses = [(500, 900), (1300, 1700), (2100, 2500), (2900, 3300), (3700, 4100)]
            clean_mp4 = _synth_mp4(
                tmp_dir / 'clean.mp4',
                fps=15,
                num_frames=75,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h),
                pause_intervals_ms=clean_pauses,
                tail_silence_ms=120,
            )
            clean_tele = {
                'width': 1080,
                'height': 1920,
                'caption_chunks': ['Price every', 'Margin Rule:', 'price the', 'unit weight.'],
                'frames': [
                    {'frame_idx': 0, 'finley_cx': 540, 'wrist_x': 540, 'has_chart': False},
                    {'frame_idx': 30, 'finley_cx': 215, 'wrist_x': 295, 'has_chart': True, 'card_side': 'right'},
                ],
            }
            tele_path = tmp_dir / 'clean_tele.json'
            tele_path.write_text(json.dumps(clean_tele), encoding='utf-8')
            ok_res = run_mp4_qa_gate(
                clean_mp4, telemetry_path=tele_path, content_mode='short',
                filmstrip_path=tmp_dir / 'clean_strip.png',
                strict_fps=False,
            )
            self.assertTrue(ok_res.passed, f'Expected clean render to pass: {ok_res.reasons}')
            self.assertTrue((tmp_dir / 'clean_strip.png').exists())

            # Gate 1: Blank frame inside card zone
            blank_mp4 = _synth_mp4(
                tmp_dir / 'blank.mp4', fps=15, num_frames=75,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h, blank_idx=35),
                pause_intervals_ms=clean_pauses, tail_silence_ms=120,
            )
            r_blank = run_mp4_qa_gate(blank_mp4, telemetry_path=tele_path, content_mode='short', strict_fps=False)
            self.assertFalse(r_blank.passed)
            self.assertIn('gate1_blank_frame', r_blank.failed_gates)

            # Gate 2: Single-frame teleport spike
            spike_mp4 = _synth_mp4(
                tmp_dir / 'spike.mp4', fps=15, num_frames=75,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h, spike_idx=40),
                pause_intervals_ms=clean_pauses, tail_silence_ms=120,
            )
            r_spike = run_mp4_qa_gate(spike_mp4, telemetry_path=tele_path, content_mode='short', strict_fps=False)
            self.assertFalse(r_spike.passed)
            self.assertIn('gate2_motion_spike', r_spike.failed_gates)

            # Gate 3: Left-stage outward pointing
            bad_point_tele = dict(
                clean_tele,
                frames=[{'frame_idx': 20, 'finley_cx': 215, 'wrist_x': 190, 'has_chart': True, 'card_side': 'right'}],
            )
            r_point = run_mp4_qa_gate(clean_mp4, telemetry_path=bad_point_tele, content_mode='short', strict_fps=False)
            self.assertFalse(r_point.passed)
            self.assertIn('gate3_outward_pointing', r_point.failed_gates)

            # Gate 4: Merged "Margin Rule:" caption
            merged_mr_tele = dict(clean_tele, caption_chunks=['Margin Rule: price the', 'unit weight.'])
            r_mr = run_mp4_qa_gate(clean_mp4, telemetry_path=merged_mr_tele, content_mode='short', strict_fps=False)
            self.assertFalse(r_mr.passed)
            self.assertIn('gate4_margin_rule_pill', r_mr.failed_gates)

            # Gate 5: Missing breath pauses, long trailing silence, & digital-zero pause dropouts
            no_breath_mp4 = _synth_mp4(
                tmp_dir / 'nobreath.mp4', fps=15, num_frames=75,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h),
                pause_intervals_ms=[], tail_silence_ms=520,
            )
            r_audio = run_mp4_qa_gate(no_breath_mp4, telemetry_path=tele_path, content_mode='short', strict_fps=False)
            self.assertFalse(r_audio.passed)
            self.assertIn('gate5_breath_pauses', r_audio.failed_gates)
            self.assertIn('gate5_trailing_silence', r_audio.failed_gates)

            dropout_mp4 = _synth_mp4(
                tmp_dir / 'dropout.mp4', fps=15, num_frames=75,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h),
                pause_intervals_ms=clean_pauses, tail_silence_ms=120, ambient_floor_db=None,
            )
            r_drop = run_mp4_qa_gate(dropout_mp4, telemetry_path=tele_path, content_mode='short', strict_fps=False)
            self.assertFalse(r_drop.passed)
            self.assertIn('gate5_continuous_audio_floor', r_drop.failed_gates)

            # Upgraded Gates: Joint smoothness, Anti-Statue, Center-stage symmetry/occlusion, Caption centering, Chart metric sync
            joint_jump_tele = dict(
                clean_tele,
                frames=[
                    {'frame_idx': 0, 'finley_cx': 540, 'wrist_x': 540, 'joint_angles': {'left_shoulder_deg': 10.0}},
                    {'frame_idx': 1, 'finley_cx': 540, 'wrist_x': 540, 'joint_angles': {'left_shoulder_deg': 62.0}},
                ],
            )
            r_joint = run_mp4_qa_gate(clean_mp4, telemetry_path=joint_jump_tele, content_mode='short', strict_fps=False)
            self.assertIn('gate_joint_smoothness', r_joint.failed_gates)

            center_bad_tele = dict(
                clean_tele,
                frames=[
                    {
                        'frame_idx': 0,
                        'framing_mode': 'center_stage',
                        'finley_cx': 480,
                        'finley_head_box': [410, 260, 550, 400],
                        'text_boxes': [[300, 200, 780, 310]],
                        'caption_cx': 620,
                    },
                ],
            )
            r_cs = run_mp4_qa_gate(clean_mp4, telemetry_path=center_bad_tele, content_mode='short', strict_fps=False)
            self.assertIn('gate_center_stage_symmetry', r_cs.failed_gates)
            self.assertIn('gate_center_stage_occlusion', r_cs.failed_gates)
            self.assertIn('gate_caption_centering', r_cs.failed_gates)

            mismatch_tele = dict(
                clean_tele,
                chart_sync_checks=[{'scene_idx': 2, 'spoken_hero_metric': '64%', 'chart_hero_metric': '36%'}],
            )
            r_sync = run_mp4_qa_gate(clean_mp4, telemetry_path=mismatch_tele, content_mode='short', strict_fps=False)
            self.assertIn('gate_spoken_chart_consistency', r_sync.failed_gates)

            static_mp4 = _synth_mp4(
                tmp_dir / 'static.mp4', fps=15, num_frames=45,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h, static_finley=True),
                pause_intervals_ms=[(500, 900), (1400, 1800)], tail_silence_ms=120,
            )
            static_tele = dict(
                clean_tele,
                frames=[
                    {'frame_idx': i, 'framing_mode': 'split_stage', 'finley_cx': 280, 'finley_y': 1000, 'finley_size': 640}
                    for i in range(45)
                ],
            )
            r_statue = run_mp4_qa_gate(static_mp4, telemetry_path=static_tele, content_mode='short', min_pauses_override=1, strict_fps=False)
            self.assertIn('gate_anti_statue', r_statue.failed_gates)

            # Gate 6: Broken Short loop seam & low-contrast Longform thumbnail
            loop_bad_mp4 = _synth_mp4(
                tmp_dir / 'loopbad.mp4', fps=15, num_frames=75,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h, broken_loop=True),
                pause_intervals_ms=clean_pauses, tail_silence_ms=120,
            )
            r_loop = run_mp4_qa_gate(loop_bad_mp4, telemetry_path=tele_path, content_mode='short', strict_fps=False)
            self.assertFalse(r_loop.passed)
            self.assertIn('gate6_loop_seam', r_loop.failed_gates)

            # Long-form 1920x1080 thumbnail contrast failure check
            def _lf_drawer(i, n, w, h):
                im = Image.new('RGB', (w, h), '#FAF9F5')
                d = ImageDraw.Draw(im)
                phase = math.sin(math.pi * i / max(1, n - 1))
                sh = round(20 * phase)
                d.rounded_rectangle((680, 205 + sh, 1800, 845 + sh), radius=24, fill='#FFFFFF', outline='#1B6B63', width=4)
                d.ellipse((300, 340 + sh // 2, 420, 460 + sh // 2), fill='#FAF8F3', outline='#1C1B19', width=4)
                return im

            lf_pauses = [(300 + k * 500, 620 + k * 500) for k in range(15)]
            lf_mp4 = _synth_mp4(
                tmp_dir / 'lf.mp4', width=1920, height=1080, fps=10, num_frames=85,
                frame_drawer=_lf_drawer, pause_intervals_ms=lf_pauses, tail_silence_ms=100,
            )
            blank_thumb = tmp_dir / 'blank_thumb.png'
            Image.new('RGB', (1280, 720), '#FAF9F5').save(blank_thumb)
            lf_tele = {
                'width': 1920,
                'height': 1080,
                'chapters': [
                    {'start_sec': 0.0, 'label': 'Act I: Setup'},
                    {'start_sec': 2.5, 'label': 'Act II: Math'},
                    {'start_sec': 5.5, 'label': 'Act III: Rule'},
                ],
                'frames': [{'frame_idx': 0, 'finley_cx': 360, 'wrist_x': 460, 'has_chart': True, 'card_side': 'right'}],
            }
            r_lf_bad = run_mp4_qa_gate(lf_mp4, telemetry_path=lf_tele, content_mode='longform', thumb_path=blank_thumb, strict_fps=False)
            self.assertFalse(r_lf_bad.passed)
            self.assertIn('gate6_thumbnail_contrast', r_lf_bad.failed_gates)

    def test_60fps_metadata_av_sync_and_fps_scaled_joint_gate(self):
        from engine.agents.video_qa_gate import probe_video_stream

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            pauses_2s = [(300, 620), (1100, 1450)]
            mp4_60 = _synth_mp4(
                tmp_dir / 'clean60.mp4',
                width=1080,
                height=1920,
                fps=60,
                num_frames=120,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h),
                pause_intervals_ms=pauses_2s,
                tail_silence_ms=80,
            )
            stream = probe_video_stream(mp4_60)
            self.assertEqual(stream['r_frame_rate'], '60/1')
            self.assertGreaterEqual(stream['fps'], 59.5)
            self.assertLessEqual(stream['fps'], 60.5)

            tele_60 = {
                'width': 1080,
                'height': 1920,
                'caption_chunks': ['Margin Rule:', 'check totals.'],
                'frames': [
                    {'frame_idx': 0, 'finley_cx': 540, 'wrist_x': 540, 'joint_angles': {'left_shoulder_deg': 20.0}},
                    {'frame_idx': 1, 'finley_cx': 540, 'wrist_x': 540, 'joint_angles': {'left_shoulder_deg': 28.5}},
                ],
            }
            res_60 = run_mp4_qa_gate(
                mp4_60, telemetry_path=tele_60, content_mode='short',
                min_pauses_override=2,
            )
            self.assertTrue(res_60.passed, f'Expected 60fps clean render to pass: {res_60.reasons}')
            self.assertEqual(res_60.metrics['r_frame_rate'], '60/1')
            self.assertEqual(res_60.metrics['max_joint_jump_limit_deg'], 11.0)
            self.assertLessEqual(res_60.metrics['av_sync_diff_sec'], 0.15)

            # 14 deg/frame jump passes 30fps (<=22) but fails 60fps (>11.0 deg/frame)
            bad_60_tele = dict(
                tele_60,
                frames=[
                    {'frame_idx': 0, 'finley_cx': 540, 'wrist_x': 540, 'joint_angles': {'left_shoulder_deg': 20.0}},
                    {'frame_idx': 1, 'finley_cx': 540, 'wrist_x': 540, 'joint_angles': {'left_shoulder_deg': 34.0}},
                ],
            )
            res_bad_j = run_mp4_qa_gate(mp4_60, telemetry_path=bad_60_tele, content_mode='short', min_pauses_override=2)
            self.assertIn('gate_joint_smoothness', res_bad_j.failed_gates)

            # 25fps MP4 fails strict 60fps check
            mp4_25 = _synth_mp4(
                tmp_dir / 'bad25.mp4',
                width=1080, height=1920, fps=25, num_frames=50,
                frame_drawer=lambda i, n, w, h: _draw_clean_short_frame(i, n, w, h),
                pause_intervals_ms=pauses_2s, tail_silence_ms=80,
            )
            res_25 = run_mp4_qa_gate(mp4_25, telemetry_path=tele_60, content_mode='short', min_pauses_override=2)
            self.assertIn('gate6_fps', res_25.failed_gates)

    def test_self_upgrading_rule_persistence_dedup_cap_and_gemini_md_untouched(self):
        gemini_before = Path('GEMINI.md').read_text(encoding='utf-8')
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            rules_path = tmp_dir / 'learned_edit_rules.md'
            rules_path.write_text(
                '# @marginofmath Learned Edit Rules\n\n## Active Rules\n'
                '- **Permanent Rule:** Existing permanent rule kept.\n\n'
                f'{PERF_SECTION_HEADER}\n'
                '- `2026-12-07` [topic_pillar:hidden_fees] Existing perf note.\n',
                encoding='utf-8',
            )
            strip_path = tmp_dir / 'strip.png'
            Image.new('RGB', (320, 180), '#1F1E1D').save(strip_path)

            mock_resp = {
                'critique_summary': 'Caption slightly close to bottom border.',
                'new_rules': [
                    'Raise caption baseline 18px above safe lower third.',
                    'Hold numeric reveal at full opacity for 0.6s before transitioning.',
                    'Existing permanent rule kept.',  # duplicate ignored
                ],
            }
            with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'}), patch(
                'engine.agents.video_qa_gate.generate_vision_json', return_value=mock_resp,
            ):
                changed, added = run_gemini_vision_rule_learner(
                    strip_path, content_mode='short', rules_path=rules_path, sample=False,
                )
            self.assertTrue(changed)
            self.assertEqual(len(added), 2)
            text_after = rules_path.read_text(encoding='utf-8')
            self.assertIn(AUTO_QA_RULES_HEADER, text_after)
            # AUTO_QA_RULES_HEADER must stay strictly BEFORE PERF_SECTION_HEADER!
            self.assertLess(text_after.index(AUTO_QA_RULES_HEADER), text_after.index(PERF_SECTION_HEADER))
            self.assertIn('Existing perf note.', text_after.split(PERF_SECTION_HEADER, 1)[1])
            self.assertNotIn('Raise caption baseline', text_after.split(PERF_SECTION_HEADER, 1)[1])

            # Test dedup & 40-rule cap
            many = [f'Unique QA refinement rule number {k}.' for k in range(55)]
            changed2, added2 = append_auto_learned_qa_rules(many, scope='Shorts', rules_path=rules_path, max_rules=40)
            self.assertTrue(changed2)
            self.assertEqual(len(added2), 55)
            # Duplicate batch against retained rules returns False
            changed3, added3 = append_auto_learned_qa_rules(many[-5:], scope='Shorts', rules_path=rules_path, max_rules=40)
            self.assertFalse(changed3)
            self.assertEqual(added3, [])

            loaded = load_learned_edit_rules(rules_path, max_rules=50)
            qa_sec = rules_path.read_text(encoding='utf-8').split(AUTO_QA_RULES_HEADER, 1)[1].split(PERF_SECTION_HEADER, 1)[0]
            qa_bullets = [ln for ln in qa_sec.splitlines() if ln.strip().startswith('- ')]
            self.assertEqual(len(qa_bullets), 40)
            self.assertTrue(any('Unique QA refinement rule number 54' in r for r in loaded))

            # compositor applies rules & director_gate inserts before PERF_SECTION_HEADER
            cfg_copy = dict(self.theme_cfg)
            compositor_rules = apply_learned_rules_to_cfg(cfg_copy, rules_path=rules_path)
            self.assertGreaterEqual(len(compositor_rules), 40)
            director_gate.record_learned_rule(
                'Unit test rule', 'Keep 360ms sentence pauses.', scope='Shorts', rules_path=rules_path,
            )
            final_text = rules_path.read_text(encoding='utf-8')
            self.assertLess(final_text.index('Keep 360ms sentence pauses.'), final_text.index(PERF_SECTION_HEADER))

        self.assertEqual(Path('GEMINI.md').read_text(encoding='utf-8'), gemini_before)

    def test_gemini_thumbnail_art_director_rotation_json_fallback_and_mobile_audit(self):
        episode = {
            'title': 'Why Clearing a $4,000 4% Car Loan Costs $320',
            'thumbnail_text': '',
            'scenes': [{'evidence': '$4,000 at 4% vs $480'}],
        }
        mock_plan = {
            'archetype': 'receipt_shock',
            'clash_badge': '-$320 TRAP',
            'finley_expression': 'shocked_math',
            'gaze_and_point_target': {'x': 290, 'y': 195},
            'accent_theme': 'deep_navy_gold',
        }
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'}), patch(
            'engine.renderer.thumbnail.generate_json', return_value=mock_plan,
        ), patch(
            'engine.renderer.thumbnail.generate_vision_json', return_value={'ctr_score_1_to_10': 8.5, 'mobile_legible': True},
        ):
            plan = art_direct_thumbnail(episode, recent_archetypes=['split_contrast'], sample=False)
            self.assertEqual(plan['archetype'], 'receipt_shock')
            self.assertEqual(plan['canonical_archetype'], 'bold_number_prop')
            self.assertEqual(plan['clash_badge'], '-$320 TRAP')
            self.assertEqual(plan['accent_theme'], 'deep_navy_gold')

            # Rotate away if last archetype matched receipt_shock ('bold_number_prop')
            rotated = art_direct_thumbnail(episode, recent_archetypes=['bold_number_prop'], sample=False)
            self.assertNotEqual(rotated['canonical_archetype'], 'bold_number_prop')

            with TemporaryDirectory() as tmp:
                out_png = Path(tmp) / 'art_dir_thumb.png'
                meta = render_thumbnail_archetype(episode, self.theme_cfg, out_png, sample=False, recent_archetypes=['split_contrast'])
                self.assertTrue(out_png.exists())
                self.assertTrue(meta['mobile_audit_passed'])
                self.assertGreaterEqual(meta['mobile_contrast_std'], 32.0)
                self.assertEqual(meta['geometry_issues'], [])

        # Offline fallback (--sample or no key) works deterministically
        with patch.dict(os.environ, {'GEMINI_API_KEY': ''}):
            off_plan = art_direct_thumbnail(episode, recent_archetypes=['bold_number_prop'], sample=True)
            self.assertEqual(off_plan['source'], 'deterministic_fallback')
            self.assertNotEqual(off_plan['canonical_archetype'], 'bold_number_prop')
            with Image.new('RGB', (1280, 720), '#FAF9F5') as flat:
                mob = audit_mobile_thumbnail_contrast(flat, min_mobile_std=32.0)
                self.assertFalse(mob['passed'])

    def test_longform_editorial_card_spotlight_and_centered_chapter_layout(self):
        bg = _draw_landscape_story_backdrop(self.theme_cfg, 'setup_and_trap')
        draw = ImageDraw.Draw(bg)
        marks = [
            {'word': 'Alpha', 'start': 0.0, 'end': 0.3},
            {'word': '$0', 'start': 0.35, 'end': 0.7},
            {'word': 'cash', 'start': 0.75, 'end': 1.0},
            {'word': 'Bravo', 'start': 2.0, 'end': 2.3},
            {'word': '$4,000', 'start': 2.35, 'end': 2.8},
        ]
        target = {}
        _draw_dynamic_stage(
            draw, self.theme_cfg, 0, 12, 0, 3, 0.5,
            {'stage': 'setup_and_trap', 'heading': 'Two Household Paths', 'evidence': 'Alpha $0 cash vs Bravo $4,000'},
            scene_t=0.5, marks=marks, card_alpha=0.85, canvas_img=bg, row_target_out=target,
        )
        self.assertEqual(target['card_cx'], 1240)
        top_right = bg.crop((1520, 30, 1890, 145))
        for r, g, _ in (top_right.get_flattened_data() if hasattr(top_right, 'get_flattened_data') else top_right.getdata()):
            self.assertGreater(r, 230)
            self.assertGreater(g, 230)

        target_c = {}
        _draw_dynamic_stage(
            draw, self.theme_cfg, 0, 12, 0, 3, 0.5,
            {'stage': 'math_simulation', 'heading': 'Turn Point', 'evidence': 'Net gain = $320'},
            scene_t=2.5, marks=marks, centered=True, canvas_img=bg, row_target_out=target_c,
        )
        self.assertEqual(target_c['card_cx'], 960)

    def test_pipeline_generate_bundle_self_healing_rerender_loop(self):
        from engine import pipeline
        from engine.agents.video_qa_gate import QAGateResult

        with TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / 'bundle'
            bad = QAGateResult(passed=False, failed_gates=['gate2_motion_spike'], reasons=['Spike at frame 10'])
            good = QAGateResult(
                passed=True, metrics={'decoded_frames': 75},
                filmstrip_path=str(bundle_dir / 'qa_filmstrip.png'),
            )

            def _fake_render_sample(cfg, bdir):
                bdir.mkdir(parents=True, exist_ok=True)
                (bdir / 'video.mp4').write_bytes(b'fake-mp4')
                (bdir / 'telemetry.json').write_text(json.dumps({'caption_chunks': ['Margin Rule:']}), encoding='utf-8')
                (bdir / 'qa_filmstrip.png').write_bytes(b'fake-png')
                return {'sample': True, 'video_file': 'video.mp4', 'thumbnail_file': '', 'script': {'title': 'T'}}

            with patch('engine.pipeline._render_sample_short_bundle', side_effect=_fake_render_sample) as mock_gen, patch(
                'engine.pipeline.run_mp4_qa_gate', side_effect=[bad, good],
            ), patch('engine.pipeline.run_gemini_vision_rule_learner', return_value=(False, [])):
                meta = pipeline.generate_bundle(content_mode='short', bundle_dir=bundle_dir, sample=True, max_video_qa_rerenders=2)
                self.assertEqual(mock_gen.call_count, 2)
                self.assertIn('mp4_qa_metrics', meta)

            with patch('engine.pipeline._render_sample_short_bundle', side_effect=_fake_render_sample), patch(
                'engine.pipeline.run_mp4_qa_gate', side_effect=[bad, bad, bad],
            ):
                with self.assertRaises(RuntimeError):
                    pipeline.generate_bundle(content_mode='short', bundle_dir=bundle_dir, sample=True, max_video_qa_rerenders=2)


if __name__ == '__main__':
    unittest.main()
