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
    'google', 'google.genai', 'google.genai.types',
    'google.oauth2', 'google.oauth2.credentials',
    'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http',
):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google'], 'genai', sys.modules['google.genai'])
setattr(sys.modules['google.genai'], 'types', sys.modules['google.genai.types'])
setattr(sys.modules['google.genai.types'], 'GenerateContentConfig', lambda **kw: types.SimpleNamespace(**kw))
setattr(sys.modules['google.genai.types'], 'ThinkingConfig', lambda **kw: types.SimpleNamespace(**kw))
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from PIL import ImageChops

from engine.agents.critic_agent import critique_script, validate_short_loop_ending
from engine.agents.editor_agent import _sub_beat_stage
from engine.agents.script_agent import write_script
from engine.renderer.audio_mixer import _build_outro_audio, measure_trailing_silence_sec
from engine.renderer.closing import bridge_margin_rule_to_hook, closing_line, is_loop_bridge_ending
from engine.renderer.compositor import (
    VISUAL_INTERRUPT_INTERVAL_SEC,
    render_frame,
    resolve_visual_interrupt_state,
)


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _load_models_cfg() -> dict:
    return yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))


def _sample_loop_script() -> dict:
    return {
        'title': 'The $14 Checkout Habit Costing You $8',
        'description': 'Finley compares a $6 shipping fee against tossing a $14 item into the cart. The final total jumps by $8.',
        'tags': ['checkout fees', 'free shipping', 'money math'],
        'margin_rule': 'Margin Rule: never spend extra to dodge a fee—before deciding whether to',
        'story_arc': 'everyday_45_55s',
        'beats': [
            {
                'story_role': 'hook',
                'spoken_text': 'Pay six dollars or spend fourteen?',
                'badge_text': '$8 higher total',
                'choices': ['Pay $6 fee', 'Spend $14'],
                'scene': 'checkout_counter',
                'pose': 'neutral',
                'camera_motion': 'steady',
                'pause_after_sec': 0.5,
            },
            {
                'story_role': 'escalation',
                'spoken_text': (
                    'Your online basket sits at thirty dollars and standard shipping is six dollars, so adding a '
                    'fourteen dollar soap bottle waives the shipping fee and feels like a smart win right away until '
                    'you pause to check the final card charge actually leaving your checking account tonight.'
                ),
                'badge_text': 'Free shipping lure',
                'scene': 'checkout_counter',
                'pose': 'stressed',
                'camera_motion': 'steady',
                'pause_after_sec': 0.25,
            },
            {
                'story_role': 'pause',
                'spoken_text': '',
                'badge_text': '',
                'scene': 'thinking_pause',
                'pose': 'thinking',
                'camera_motion': 'steady',
                'pause_after_sec': 0.6,
            },
            {
                'story_role': 'revelation',
                'spoken_text': (
                    'Paying standard shipping totals thirty six dollars out of pocket, while chasing free shipping '
                    'with the fourteen dollar bottle pushes your real checkout bill straight up to forty four dollars '
                    'at the register, meaning you spent eight extra dollars just to avoid a six dollar shipping fee.'
                ),
                'badge_text': 'Compare totals',
                'scene': 'explainer',
                'pose': 'explaining_chart_left',
                'camera_motion': 'steady',
                'pause_after_sec': 0.25,
                'chart': {
                    'side': 'left',
                    'title': 'Checkout total',
                    'equations': ['$30 + $6', '$30 + $14'],
                    'rows': [
                        {'label': 'Pay fee', 'value': '$36'},
                        {'label': 'Free ship', 'value': '$44'},
                    ],
                },
            },
            {
                'story_role': 'payoff',
                'spoken_text': (
                    'Unless you already needed that fourteen dollar item this week, chasing free shipping costs '
                    'eight dollars extra at checkout.'
                ),
                'badge_text': '$8 difference',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
            },
        ],
    }


def _write_tone_with_tail_silence(wav_path: Path, *, tone_sec: float, tail_silence_sec: float, sr: int = 24000) -> None:
    n_tone = int(sr * tone_sec)
    n_sil = int(sr * tail_silence_sec)
    samples = array('h', [0] * (n_tone + n_sil))
    for i in range(n_tone):
        samples[i] = int(12000 * math.sin(2.0 * math.pi * 340.0 * i / sr))
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())


class TestShortsLoopAndPatternInterrupts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()
        cls.models_cfg = _load_models_cfg()

    def test_seamless_loop_bridge_and_critic_dead_stop_and_silence_rejections(self):
        script = _sample_loop_script()
        # Bridged margin rule leads grammatically back into Beat 1 without a dead-stop period
        self.assertTrue(is_loop_bridge_ending(script['margin_rule']))
        self.assertEqual(validate_short_loop_ending(script, trailing_silence_ms=45.0), '')

        # closing_line converts a period-ended rule into a Beat-1-matched loop bridge
        bridged = closing_line(
            self.theme_cfg['outro'],
            'Your shipping total is forty four dollars.',
            video_format='short',
            script_data={
                **script,
                'margin_rule': 'Margin Rule: never spend extra to dodge a smaller fee.',
            },
        )
        self.assertTrue(bridged.startswith('Margin Rule:'))
        self.assertTrue(is_loop_bridge_ending(bridged))
        self.assertIn('whether to', bridged.lower())

        # Declarative question hook gets 'which explains why' bridge
        q_bridge = bridge_margin_rule_to_hook(
            'Margin Rule: price the unit weight, never the size of the bag.',
            'Ten dollars costs more per gram?',
        )
        self.assertTrue(is_loop_bridge_ending(q_bridge))
        self.assertTrue(q_bridge.endswith('which explains why'))

        # Critic rejects abrupt dead-stop endings and trailing silence > 120ms
        dead_stop_script = json.loads(json.dumps(script))
        dead_stop_script['margin_rule'] = 'Margin Rule: pay the fee. That is it.'
        err_dead = validate_short_loop_ending(dead_stop_script, trailing_silence_ms=40.0)
        self.assertIn('dead-stop', err_dead.lower())

        period_only_script = json.loads(json.dumps(script))
        period_only_script['margin_rule'] = 'Margin Rule: price the unit weight, never the size of the bag.'
        err_period = validate_short_loop_ending(period_only_script, trailing_silence_ms=40.0)
        self.assertIn('dead-stop', err_period.lower())

        err_silence = validate_short_loop_ending(script, trailing_silence_ms=145.0)
        self.assertIn('120ms', err_silence)

        with TemporaryDirectory() as tmp:
            sil_wav = Path(tmp) / 'slow_tail.wav'
            _write_tone_with_tail_silence(sil_wav, tone_sec=1.5, tail_silence_sec=0.30)
            self.assertGreater(measure_trailing_silence_sec(sil_wav), 0.25)
            ok, reason = critique_script(
                self.theme_cfg,
                self.models_cfg,
                script,
                audio_path=sil_wav,
            )
            self.assertFalse(ok)
            self.assertIn('120ms', reason)

        # script_agent normalizes a draft's margin_rule into a loop bridge cleanly
        with (
            patch('engine.agents.script_agent.generate_json', return_value=period_only_script),
            patch('engine.agents.script_agent.select_companion_explainer', return_value=None),
        ):
            out = write_script(
                self.theme_cfg,
                self.models_cfg,
                {'id': 'shipping-threshold', 'bucket': 'Pricing & Discount Illusions', 'idea': 'Shipping fee vs filler'},
                story_mode=True,
            )
        self.assertTrue(is_loop_bridge_ending(out['margin_rule']))

    def test_outro_audio_trims_trailing_silence_under_80ms(self):
        with TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            sr = 24000
            raw_wav = work_dir / 'outro_raw_src.wav'
            # Simulate TTS audio ending at 1.95s followed by 0.65s of trailing silence (total 2.60s)
            _write_tone_with_tail_silence(raw_wav, tone_sec=1.95, tail_silence_sec=0.65, sr=sr)

            fake_marks = [
                {'word': 'Margin', 'start': 0.02, 'end': 0.35},
                {'word': 'Rule:', 'start': 0.36, 'end': 0.65},
                {'word': 'price', 'start': 0.66, 'end': 1.00},
                {'word': 'unit', 'start': 1.02, 'end': 1.35},
                {'word': 'weight', 'start': 1.36, 'end': 1.70},
                {'word': 'why', 'start': 1.72, 'end': 2.05},
            ]

            async def fake_synth(text, voice, rate, pitch, out_mp3):
                del text, voice, rate, pitch
                out_mp3.write_bytes(raw_wav.read_bytes())
                return fake_marks

            outro_cfg = dict(self.theme_cfg['outro'], spoken_text='Margin Rule: price unit weight why')
            audio_cfg = dict(self.theme_cfg['audio'], sample_rate=str(sr))
            with patch('engine.renderer.audio_mixer._synth_tts', side_effect=fake_synth):
                outro_wav, outro_start, outro_end = _build_outro_audio(
                    outro_cfg, audio_cfg, work_dir, body_duration=44.0, fps=30,
                )

            self.assertTrue(outro_wav.exists())
            self.assertGreater(outro_end, outro_start)
            tail_sec = measure_trailing_silence_sec(outro_wav, threshold_db=-38.0)
            self.assertLess(
                tail_sec, 0.080,
                f'Expected loop-tail silence < 80ms, got {tail_sec * 1000:.1f}ms',
            )
            tail_meta = json.loads((work_dir / 'outro_tail_silence_ms.json').read_text(encoding='utf-8'))
            self.assertLess(tail_meta['trailing_silence_ms'], 80.0)

    def test_six_second_visual_pattern_interrupts_prevent_static_frames(self):
        self.assertLessEqual(VISUAL_INTERRUPT_INTERVAL_SEC, 6.0)

        # 1. Plain escalation scene without chart/choices changes Finley pose at <= 6.0s intervals
        plain_frames = [
            render_frame(
                self.theme_cfg, 'office_desk', 'stressed', 'Check the fee', '', False, idx,
                camera_motion='steady', shot_role='escalation', shot_time=t, shot_span=20.0, current_t=t,
            )
            for idx, t in enumerate((0.0, 6.0, 12.0, 18.0))
        ]
        for a, b in zip(plain_frames, plain_frames[1:]):
            diff_bbox = ImageChops.difference(a, b).getbbox()
            self.assertIsNotNone(diff_bbox, 'Expected visual pose/state interrupt every <= 6.0s')

        # Verify state resolver cycles poses deterministically every <= 6.0s without repeating consecutive states
        states = [
            resolve_visual_interrupt_state(t, pose_name='stressed', shot_role='escalation')
            for t in (0.0, 5.5, 11.0, 16.5)
        ]
        for s0, s1 in zip(states, states[1:]):
            self.assertNotEqual(s0['pose'], s1['pose'])

        # 2. Receipt breakdown triggers line-item strike-through, active row highlight, and counter tick
        receipt_chart = {
            'side': 'right',
            'title': 'Checkout receipt',
            'receipt': [
                {'label': 'Free ship cart', 'value': '$44'},
                {'label': 'Pay shipping', 'value': '$36'},
                {'label': 'Extra cost', 'value': '+$8'},
            ],
        }
        r_early = render_frame(
            self.theme_cfg, 'explainer', 'explaining_chart_right', 'Compare totals', '', False, 10,
            shot_role='revelation', shot_time=0.8, shot_span=18.0, chart=receipt_chart, chart_elapsed=0.8,
            visual_recipe='receipt_breakdown',
        )
        r_mid = render_frame(
            self.theme_cfg, 'explainer', 'explaining_chart_right', 'Compare totals', '', False, 180,
            shot_role='revelation', shot_time=6.0, shot_span=18.0, chart=receipt_chart, chart_elapsed=6.0,
            visual_recipe='receipt_breakdown',
        )
        r_late = render_frame(
            self.theme_cfg, 'explainer', 'explaining_chart_right', 'Compare totals', '', False, 360,
            shot_role='revelation', shot_time=12.0, shot_span=18.0, chart=receipt_chart, chart_elapsed=12.0,
            visual_recipe='receipt_breakdown',
        )
        self.assertIsNotNone(ImageChops.difference(r_early, r_mid).getbbox())
        self.assertIsNotNone(ImageChops.difference(r_mid, r_late).getbbox())

        # Verify terracotta strike-through pixels (#B43C25 = 180, 60, 37) appear on receipt after strike activates
        crop_right = r_mid.crop((440, 380, 990, 900))
        pixels = crop_right.get_flattened_data() if hasattr(crop_right, 'get_flattened_data') else crop_right.getdata()
        has_strike = any(abs(r - 180) <= 10 and abs(g - 60) <= 10 and abs(b - 37) <= 10 for r, g, b in pixels)
        self.assertTrue(has_strike, 'Expected terracotta receipt line-item strike-through')

        # 3. Sub-beat staging never repeats the same escalation pose back-to-back across slices
        beat = _sample_loop_script()['beats'][1]
        p0, _ = _sub_beat_stage(beat, 0, 4, 'your basket feels trapped')
        p1, _ = _sub_beat_stage(beat, 1, 4, 'adding soap costs extra', prev_pose=p0)
        p2, _ = _sub_beat_stage(beat, 2, 4, 'fee repair penalty', prev_pose=p1)
        self.assertNotEqual(p0, p1)
        self.assertNotEqual(p1, p2)


if __name__ == '__main__':
    unittest.main()
