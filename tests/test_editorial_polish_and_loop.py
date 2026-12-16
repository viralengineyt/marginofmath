from array import array
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch
import wave

import yaml

for _mod in (
    'google', 'google.oauth2', 'google.oauth2.credentials',
    'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http',
):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from PIL import ImageChops

from engine.agents.editor_agent import _iter_outro_frames, iter_short_frames
from engine.renderer.audio_mixer import _build_outro_audio
from engine.renderer.compositor import (
    _derive_payoff_delta_callout,
    _resolve_card_aim_and_gaze,
    build_ffmpeg_camera_vf,
    compute_finley_placement,
    render_frame,
    resolve_spoken_row_weights,
    stage_card_bounds,
)
from engine.renderer.design_tokens import shorts_safe_boxes
from engine.renderer.finley_rig import (
    POSE_PARAMS,
    get_finley_wrist_positions,
    render_finley_rig,
    resolve_inward_pose_name,
)
from main import SAMPLE_SCRIPT


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _write_tone_wav(wav_path: Path, tone_sec: float, tail_sec: float = 0.05, sr: int = 24000) -> None:
    n_tone = int(sr * tone_sec)
    n_tail = int(sr * tail_sec)
    samples = array('h', [0] * (n_tone + n_tail))
    for i in range(n_tone):
        samples[i] = int(12000 * math.sin(2.0 * math.pi * 340.0 * i / sr))
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())


class TestEditorialPolishAndLoop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_editorial_card_dimensions_spotlight_weights_and_delta_callout(self):
        boxes = shorts_safe_boxes(self.theme_cfg)
        bounds = (boxes['header'][0], boxes['header'][2])
        chart = SAMPLE_SCRIPT['beats'][3]['chart']

        hook_box = stage_card_bounds(boxes['stage'], bounds, None, None, ['300 g for $6', '400 g for $10'], is_hook=True)
        self.assertEqual(hook_box, (80, 310, 1000, 650))
        self.assertEqual((hook_box[2] - hook_box[0], hook_box[3] - hook_box[1]), (920, 340))

        right_box = stage_card_bounds(boxes['stage'], bounds, chart, None, None, is_hook=False)
        self.assertEqual(right_box, (390, 310, 1030, 970))
        self.assertEqual((right_box[2] - right_box[0], right_box[3] - right_box[1]), (640, 660))

        # Payoff delta badge derives both dollar gap and hidden markup percentage
        self.assertEqual(_derive_payoff_delta_callout(chart), '+$0.50 / 100g  •  +25% HIDDEN MARKUP')

        # Sequential 0.25s cubic ease-out row spotlight weights: 0.55 preview -> 1.0 active / 0.45 dimmed
        row_texts = ['300 g bag $6 / 3 portions $2.00', '400 g bag $10 / 4 portions $2.50']
        words = [
            {'word': 'Look', 'start': 18.0, 'end': 18.3},
            {'word': 'Three', 'start': 18.5, 'end': 18.9},
            {'word': 'hundred', 'start': 18.9, 'end': 19.3},
            {'word': 'grams', 'start': 19.3, 'end': 19.7},
            {'word': 'two', 'start': 19.8, 'end': 20.1},
            {'word': 'bucks.', 'start': 20.1, 'end': 20.5},
            {'word': 'Four-hundred-gram', 'start': 21.0, 'end': 21.5},
            {'word': 'two', 'start': 21.6, 'end': 21.8},
            {'word': 'fifty.', 'start': 21.8, 'end': 22.2},
        ]
        pre = resolve_spoken_row_weights(row_texts, words, 18.2, shot_role='revelation')
        self.assertFalse(pre['any_spoken'])
        self.assertEqual(pre['opacities'], [0.55, 0.55])

        r0 = resolve_spoken_row_weights(row_texts, words, 18.9, shot_role='revelation')
        self.assertEqual(r0['active_row'], 0)
        self.assertAlmostEqual(r0['opacities'][0], 1.0, places=3)
        self.assertAlmostEqual(r0['opacities'][1], 0.45, places=3)

        # Mid-glide at 0.125s after Row 1 starts (21.125s) smoothly interpolates spotlight
        mid = resolve_spoken_row_weights(row_texts, words, 21.125, shot_role='revelation')
        self.assertTrue(0.45 < mid['opacities'][0] < 1.0)
        self.assertTrue(0.45 < mid['opacities'][1] < 1.0)

        r1 = resolve_spoken_row_weights(row_texts, words, 21.5, shot_role='revelation')
        self.assertEqual(r1['active_row'], 1)
        self.assertAlmostEqual(r1['opacities'][0], 0.45, places=3)
        self.assertAlmostEqual(r1['opacities'][1], 1.0, places=3)

    def test_finley_kinematics_inward_pointing_gaze_and_symmetric_poses(self):
        for pose_name in ('welcoming_open_hands', 'thinking_chin', 'confident_rule'):
            self.assertIn(pose_name, POSE_PARAMS)

        # Confident pose must never put a finger straight up next to Finley's ear
        conf = POSE_PARAMS['confident']
        self.assertGreater(conf.right.hand[1], 270)
        self.assertGreater(conf.right.angle, -45)

        # Left-half stage rule remaps any outward-left pose inward and aims viewer-right wrist > finley_cx + 30
        self.assertEqual(resolve_inward_pose_name('pointing_a', inward_side=1), 'pointing_b')
        self.assertEqual(resolve_inward_pose_name('explaining_chart_left', inward_side=1), 'explaining_chart_right')
        self.assertEqual(resolve_inward_pose_name('pointing_b', inward_side=-1), 'pointing_a')

        boxes = shorts_safe_boxes(self.theme_cfg)
        bounds = (boxes['header'][0], boxes['header'][2])
        chart = SAMPLE_SCRIPT['beats'][3]['chart']
        fx, fy, size = compute_finley_placement(boxes['stage'], bounds, chart, None, None, 'revelation', False, 1.0)
        self.assertEqual(fx, 215)
        col_box = stage_card_bounds(boxes['stage'], bounds, chart, None, None, is_hook=False)
        inward_side, aim_rig, gaze_explain = _resolve_card_aim_and_gaze(
            col_box, fx, fy, size, 540,
            chart=chart, bag_offers=None, choices=None, is_hook=False,
            shot_role='revelation', eff_pose='explaining_chart_right',
            caption_text='Six dollars divided', speech_word_timings=None, current_t=20.0,
        )
        self.assertEqual(inward_side, 1)
        self.assertAlmostEqual(gaze_explain, 3.5, places=2)
        for p in ('explaining_chart_right', 'explaining_chart_left', 'pointing_a', 'pointing_b', 'explaining', 'confident'):
            lw, rw = get_finley_wrist_positions(p, finley_cx=fx, finley_y=fy, size=size, inward_side=1, aim_rig_target=aim_rig)
            self.assertGreater(rw[0], fx + 30, f'{p} viewer-right wrist {rw[0]} did not point inward past {fx + 30}')
            self.assertGreater(lw[0], 110, f'{p} left wrist {lw[0]} drifted outward left')

        # Mirror rule when standing on right half (finley_cx > 540)
        lw_m, _ = get_finley_wrist_positions('explaining_chart_right', finley_cx=865, finley_y=fy, size=size, inward_side=-1, aim_rig_target=(50.0, 260.0))
        self.assertLess(lw_m[0], 865 - 30)

        # Eye contact returns to 0.0px during hooks, rhetorical questions, and outro Margin Rule
        _, _, gaze_q = _resolve_card_aim_and_gaze(
            col_box, fx, fy, size, 540,
            chart=chart, bag_offers=None, choices=None, is_hook=False,
            shot_role='escalation', eff_pose='looking_right',
            caption_text='Bulk usually wins, right?', speech_word_timings=None, current_t=10.0,
        )
        self.assertEqual(gaze_q, 0.0)
        _, _, gaze_hook = _resolve_card_aim_and_gaze(
            col_box, 540, 693, 648, 540,
            chart=None, bag_offers=None, choices=['300 g for $6', '400 g for $10'],
            is_hook=True, shot_role='hook', eff_pose='welcoming_open_hands',
            caption_text='', speech_word_timings=None, current_t=0.0,
        )
        self.assertEqual(gaze_hook, 0.0)

        # Premultiplied RGBA pose crossfade leaves zero dark-fringe RGB=(0,0,0) semi-transparent halo pixels
        rig_blend = render_finley_rig('welcoming_open_hands', 'explaining_chart_right', 0.5, False, 10, inward_side=1)
        pxs = rig_blend.get_flattened_data() if hasattr(rig_blend, 'get_flattened_data') else rig_blend.getdata()
        dark_fringe = sum(1 for r, g, b, a in pxs if 20 < a < 200 and r == 0 and g == 0 and b == 0)
        self.assertEqual(dark_fringe, 0)

    def test_zero_blank_pause_at_800ms_and_exact_frame0_loop_match(self):
        chart = SAMPLE_SCRIPT['beats'][3]['chart']
        choices = SAMPLE_SCRIPT['beats'][0]['choices']
        # 0.80s pause (maximum configured thinking_pause_sec) must still have zero blank card/header frames
        beats = [
            {
                **SAMPLE_SCRIPT['beats'][0],
                'start': 0.0, 'end': 1.0, 'voice_start': 0.08, 'voice_end': 0.8,
                'word_timings': [{'word': 'Ten', 'start': 0.08, 'end': 0.35}],
                'speech_windows': [(0.08, 0.35)],
                'caption_chunks': [{'text': 'Ten', 'start': 0.08, 'end': 0.8, 'words': [{'word': 'Ten', 'start': 0.08, 'end': 0.35}]}],
                'rhythm_beats': [],
            },
            {
                **SAMPLE_SCRIPT['beats'][1],
                'start': 1.0, 'end': 2.0, 'voice_start': 1.04, 'voice_end': 1.8,
                'word_timings': [{'word': 'Bulk', 'start': 1.04, 'end': 1.5}],
                'speech_windows': [(1.04, 1.5)],
                'caption_chunks': [], 'rhythm_beats': [],
            },
            {
                **SAMPLE_SCRIPT['beats'][2],
                'pause_after_sec': 0.8,
                'start': 2.0, 'end': 2.8, 'voice_start': 2.0, 'voice_end': 2.0,
                'word_timings': [], 'speech_windows': [], 'caption_chunks': [], 'rhythm_beats': [],
            },
            {
                **SAMPLE_SCRIPT['beats'][3],
                'start': 2.8, 'end': 4.0, 'voice_start': 2.84, 'voice_end': 3.8,
                'word_timings': [{'word': 'Three', 'start': 2.84, 'end': 3.4}],
                'speech_windows': [(2.84, 3.4)],
                'caption_chunks': [], 'rhythm_beats': [],
            },
        ]
        frames = list(iter_short_frames(self.theme_cfg, beats, 4.0, script_data=SAMPLE_SCRIPT))
        # Every frame in [2.0s, 2.8s] pause must have visible card/header contrast (no blank stage)
        for f_idx in range(60, 84):
            lo, hi = frames[f_idx].crop((80, 200, 1030, 970)).convert('L').getextrema()
            self.assertGreater(hi - lo, 35, f'Blank frame inside 0.80s pause at idx={f_idx}')

        # Frame 0 (t=0.0s) vs final loop settle frame in _iter_outro_frames matches within < 1.5%
        marks = [
            {'word': 'Margin', 'start': 0.0, 'end': 0.30},
            {'word': 'Rule:', 'start': 0.31, 'end': 0.62},
            {'word': 'price', 'start': 1.02, 'end': 1.32},
            {'word': 'unit', 'start': 1.35, 'end': 1.65},
            {'word': 'weight.', 'start': 1.68, 'end': 2.00},
        ]
        outro_frames = list(_iter_outro_frames(
            self.theme_cfg, beats[-1], frames[-1], 75, 0.36, 30,
            'Margin Rule: price unit weight.', marks,
            outgoing_chart=chart, outgoing_chart_elapsed=1.2,
            hook_beat=beats[0], hook_choices=choices,
        ))
        diff = ImageChops.difference(frames[0], outro_frames[-1]).convert('L').histogram()
        norm_diff_pct = (sum(val * cnt for val, cnt in enumerate(diff)) / (1080 * 1920 * 255.0)) * 100.0
        self.assertLess(norm_diff_pct, 1.5, f'Expected seamless loop match < 1.5%, got {norm_diff_pct:.3f}%')

        # FFmpeg camera VF stays locked at 1.000x across every frame (no zoom-ins or zoom-outs)
        vf = build_ffmpeg_camera_vf(1080, 1920, duration_sec=46.0, max_zoom=1.0, punch_times=[18.0, 35.0])
        self.assertIn('1.0000', vf)

        # _build_outro_audio with tail_breath_sec=0.28 and loop_settle_sec=0.45 adds 0.45s settle after last word
        with TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            sr = 24000
            raw_wav = work_dir / 'raw.wav'
            _write_tone_wav(raw_wav, tone_sec=1.50, tail_sec=0.35, sr=sr)
            fake_marks = [
                {'word': 'Margin', 'start': 0.02, 'end': 0.32},
                {'word': 'Rule:', 'start': 0.34, 'end': 0.64},
                {'word': 'price', 'start': 0.66, 'end': 1.00},
                {'word': 'weight', 'start': 1.02, 'end': 1.45},
            ]

            async def fake_synth(text, voice, rate, pitch, out_mp3):
                del text, voice, rate, pitch
                out_mp3.write_bytes(raw_wav.read_bytes())
                return fake_marks

            outro_cfg = dict(self.theme_cfg['outro'], spoken_text='Margin Rule: price weight')
            audio_cfg = dict(self.theme_cfg['audio'], sample_rate=str(sr))
            with patch('engine.renderer.audio_mixer._synth_tts', side_effect=fake_synth):
                _, outro_start, outro_end = _build_outro_audio(
                    outro_cfg, audio_cfg, work_dir, body_duration=44.0, fps=30,
                    tail_breath_sec=0.28, loop_settle_sec=0.45,
                )
            saved_marks = json.loads((work_dir / 'outro_marks.json').read_text(encoding='utf-8'))
            span = outro_end - outro_start
            self.assertGreaterEqual(span - saved_marks[-1]['end'], 0.42)


if __name__ == '__main__':
    unittest.main()
