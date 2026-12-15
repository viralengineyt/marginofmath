from array import array
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import types
import unittest
import wave

import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from engine.agents.director_gate import (
    check_palette_contrast,
    evaluate_director_gate,
    record_learned_rule,
)
from engine.agents.editor_agent import _sub_beat_stage
from engine.agents.script_packaging_rules import has_banned_meta_label, strip_banned_meta_labels
from engine.renderer.audio_mixer import _caption_chunks, detect_rhythm_beats, mix_soundtrack, snap_to_beat
from engine.renderer.compositor import _tick_money_text, render_frame
from engine.renderer.design_tokens import get_palette
from engine.renderer.manim_layer import build_manim_or_fallback_overlay, manim_available
from engine.renderer.shot_recipes import SHOT_RECIPES, act_backdrop_colors, resolve_shot_recipe


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _sample_valid_script() -> dict:
    return {
        'title': 'Hidden Checkout Fee: Pay $6 or Spend $14?',
        'description': 'Finley compares a $6 delivery fee against adding a $14 item for free shipping. Checking the total reveals an $8 jump.',
        'tags': ['checkout fees', 'free shipping', 'money math'],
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
                'spoken_text': 'Your online basket sits at thirty dollars and standard shipping is six dollars, so adding a fourteen dollar soap bottle waives the fee and feels like a smart win.',
                'badge_text': 'Free shipping lure',
                'scene': 'checkout_counter',
                'pose': 'stressed',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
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
                'spoken_text': 'Paying shipping totals thirty six dollars, while chasing free shipping pushes the checkout total to forty four dollars right now.',
                'badge_text': 'Compare totals',
                'scene': 'explainer',
                'pose': 'explaining_chart_left',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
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
                'spoken_text': 'Unless you already needed that item this week, chasing free shipping costs eight dollars extra.',
                'badge_text': '$8 difference',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
            },
        ],
    }


class TestBatch4MotionAndDirectorGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_live_ticking_counters_and_payoff_continuity(self):
        self.assertEqual(_tick_money_text('$434K', 0.0), '$0K')
        mid = _tick_money_text('$434K', 0.5)
        self.assertTrue(mid.startswith('$') and mid.endswith('K') and mid != '$0K' and mid != '$434K')
        self.assertEqual(_tick_money_text('$434K', 1.0), '$434K')
        self.assertEqual(_tick_money_text('$2.50', 1.0), '$2.50')

        # Render payoff with carried chart_elapsed > 1.5 so visuals stay visible and settled
        chart = {
            'side': 'left',
            'title': '25-Year Growth',
            'top_badge': 'BOTH 25 · $20,000 EACH',
            'milestones': ['Age 25', '35', '45', '65'],
            'comparison_cards': [
                {'tag': 'PERSON A', 'title': 'Starts at 25', 'steps': [{'label': 'Age 35', 'value': '$43K'}], 'result': '$434K', 'tone': 'gain'},
                {'tag': 'PERSON B', 'title': 'Waits to 35', 'steps': [{'label': 'Age 35', 'value': '$20K'}], 'result': '$201K', 'tone': 'loss'},
            ],
        }
        payoff_frame = render_frame(
            self.theme_cfg, 'explainer', 'confident', '$233K GAP', 'Starting early wins.', True, 90,
            chart=chart, shot_role='payoff', shot_time=0.4, shot_span=3.0, chart_elapsed=3.2,
            shot_recipe='payoff-hold', timeline_progress=0.92,
        )
        self.assertEqual(payoff_frame.size, (1080, 1920))

    def test_shot_recipes_and_act_background_shifts(self):
        self.assertEqual(len(SHOT_RECIPES), 5)
        self.assertNotIn('countdown-arc', SHOT_RECIPES)
        self.assertNotIn('stamp-slam', SHOT_RECIPES)
        self.assertEqual(resolve_shot_recipe({'story_role': 'hook'}), 'deck-deal-fly-in')
        self.assertEqual(resolve_shot_recipe({'story_role': 'payoff'}), 'payoff-hold')
        pal = get_palette(self.theme_cfg)
        hook_top, _ = act_backdrop_colors('hook', pal)
        rev_top, _ = act_backdrop_colors('revelation', pal)
        esc_top, _ = act_backdrop_colors('escalation', pal)
        self.assertNotEqual(hook_top, rev_top)
        self.assertNotEqual(hook_top, esc_top)

    def test_manim_optional_fallback_and_ci_safety(self):
        old_ci = os.environ.get('CI')
        try:
            os.environ['CI'] = 'true'
            self.assertFalse(manim_available(self.theme_cfg))
        finally:
            if old_ci is None:
                os.environ.pop('CI', None)
            else:
                os.environ['CI'] = old_ci

        overlay = build_manim_or_fallback_overlay(
            self.theme_cfg, [1.0, 1.4, 2.2, 3.3], [1.0, 1.0, 1.35, 1.85], (100, 420, 320, 520), 0.75
        )
        self.assertEqual(overlay.mode, 'RGBA')
        self.assertEqual(overlay.size, (220, 100))

    def test_rhythm_beat_detection_snap_and_micro_sfx_mix(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            wav_path = tmp_dir / 'pulse.wav'
            sr = 22050
            dur = 2.0
            n_samples = int(sr * dur)
            samples = array('h', [0] * n_samples)
            # Inject crisp pulses at 0.50s and 1.25s
            for pulse_t in (0.50, 1.25):
                start_i = int(pulse_t * sr)
                for k in range(int(0.08 * sr)):
                    if start_i + k < n_samples:
                        samples[start_i + k] = int(18000 * math.sin(2 * math.pi * 440 * k / sr))
            with wave.open(str(wav_path), 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(samples.tobytes())

            beats = detect_rhythm_beats(wav_path)
            self.assertTrue(len(beats) >= 2, f'Expected >= 2 detected beats, got {beats}')
            self.assertAlmostEqual(snap_to_beat(0.54, beats, max_snap=0.14), beats[0], delta=0.08)

            concat_txt = tmp_dir / 'concat.txt'
            concat_txt.write_text(f"file '{wav_path.name}'\n", encoding='utf-8')
            out_aac = tmp_dir / 'mix.m4a'
            mix_soundtrack(
                concat_txt, out_aac, str(sr),
                [{'story_role': 'hook', 'start': 0.0, 'end': 0.8},
                 {'story_role': 'revelation', 'start': 0.8, 'end': 1.6},
                 {'story_role': 'payoff', 'start': 1.6, 'end': 2.0}],
                dur, True, rhythm_beats=beats,
            )
            self.assertTrue(out_aac.exists() and out_aac.stat().st_size > 1000)

    def test_director_gate_and_learned_rules_logging(self):
        script = _sample_valid_script()
        res_ok = evaluate_director_gate(self.theme_cfg, script, check_media=False)
        self.assertTrue(res_ok.passed, res_ok.reasons)
        self.assertEqual(check_palette_contrast(self.theme_cfg), [])

        # Script-stage failure (verbal subscribe)
        bad_script = _sample_valid_script()
        bad_script['beats'][-1]['spoken_text'] = 'Subscribe for more math tips!'
        res_script = evaluate_director_gate(self.theme_cfg, bad_script, check_media=False)
        self.assertFalse(res_script.passed)
        self.assertEqual(res_script.failing_stage, 'script')

        # Banned generic labels ("LEDGER", "VERIFIED", "THE MATH", "THE CATCH", script-beat bars) are blocked and stripped
        self.assertTrue(has_banned_meta_label('• THE MATH'))
        self.assertTrue(has_banned_meta_label('the catch: hidden fee'))
        self.assertTrue(has_banned_meta_label('LEDGER'))
        self.assertTrue(has_banned_meta_label('VERIFIED'))
        self.assertTrue(has_banned_meta_label('HOOK -> TRAP -> MATH -> PAYOFF'))
        self.assertEqual(strip_banned_meta_labels('• THE MATH: $30 + $6'), '$30 + $6')
        self.assertEqual(strip_banned_meta_labels('VERIFIED Cost'), 'Cost')

        for bad_badge in ('● THE CATCH', 'LEDGER', 'VERIFIED', 'HOOK -> TRAP -> MATH -> PAYOFF'):
            bad_label_script = _sample_valid_script()
            bad_label_script['beats'][1]['badge_text'] = bad_badge
            res_label = evaluate_director_gate(self.theme_cfg, bad_label_script, check_media=False)
            self.assertFalse(res_label.passed, f'Expected rejection for {bad_badge!r}')
            self.assertEqual(res_label.failing_stage, 'script')

        # 4-word phrase splits cleanly into 2+2 chunks (no 3+1 single-word flicker)
        marks = [
            {'word': 'Pay', 'start': 0.0, 'end': 0.25},
            {'word': 'six', 'start': 0.25, 'end': 0.50},
            {'word': 'dollars', 'start': 0.50, 'end': 0.75},
            {'word': 'now.', 'start': 0.75, 'end': 1.00},
        ]
        chunks = _caption_chunks('Pay six dollars now.', marks, 0.0, 0.0, 1.2)
        self.assertEqual([len(c['words']) for c in chunks], [2, 2])

        # Sub-beat stage produces no stacked sub-pill under the top header card and never points away from right-column charts
        _, esc_tag = _sub_beat_stage(script['beats'][1], 1, 2)
        rev_pose_1, rev_tag = _sub_beat_stage(script['beats'][3], 1, 3)
        rev_pose_2, _ = _sub_beat_stage(script['beats'][3], 2, 3)
        self.assertIsNone(esc_tag)
        self.assertIsNone(rev_tag)
        self.assertNotIn(rev_pose_1, ('pointing_a', 'pointing_left'))
        self.assertNotIn(rev_pose_2, ('pointing_a', 'pointing_left'))

        # Director gate blocks internal script-stage milestone labels (HOOK/TRAP/MATH/PAYOFF)
        bad_tl_script = _sample_valid_script()
        bad_tl_script['beats'][3]['chart'] = {
            **bad_tl_script['beats'][3]['chart'],
            'milestones': ['HOOK', 'TRAP', 'MATH', 'PAYOFF'],
        }
        res_tl = evaluate_director_gate(self.theme_cfg, bad_tl_script, check_media=False)
        self.assertFalse(res_tl.passed)
        self.assertEqual(res_tl.failing_stage, 'director')

        # Director-stage failure (header overlaps stage / Finley's head)
        bad_zone_cfg = {
            **self.theme_cfg,
            'visuals': {
                **self.theme_cfg['visuals'],
                'safe_zone': {'x_min': 80, 'x_max': 900, 'y_min': 1100, 'caption_y': 1365},
            },
        }
        res_dir = evaluate_director_gate(bad_zone_cfg, script, check_media=False)
        self.assertFalse(res_dir.passed)
        self.assertEqual(res_dir.failing_stage, 'director')

        # Learned rule appending + deduplication in temp rules file
        with TemporaryDirectory() as tmp:
            rules_file = Path(tmp) / 'learned_edit_rules.md'
            added1 = record_learned_rule(
                'Header overlapped Finley head',
                'Keep header bottom at least 16 px above stage top.',
                rules_path=rules_file,
            )
            added2 = record_learned_rule(
                'Header overlapped Finley head',
                'Keep header bottom at least 16 px above stage top.',
                rules_path=rules_file,
            )
            self.assertTrue(added1)
            self.assertFalse(added2)

    def test_cadence_and_schedule_guardrails_preserved(self):
        daily = Path('.github/workflows/daily_short.yml').read_text(encoding='utf-8')
        for cron in ("'30 2 * * *'", "'0 11 * * *'", "'30 19 * * *'"):
            self.assertIn(cron, daily)

        weekly = Path('.github/workflows/weekly_episode.yml').read_text(encoding='utf-8')
        for cron in ("'17 15 * * 2'", "'17 15 * * 4'", "'17 15 * * 6'"):
            self.assertIn(cron, weekly)

        pub = self.theme_cfg['publishing']
        self.assertEqual(pub['jitter_min_minutes'], 2)
        self.assertEqual(pub['jitter_max_minutes'], 60)
        self.assertTrue(pub['schedule_publication'])

    def test_4s_pattern_interrupt_cadence_and_sub_beat_events(self):
        from engine.agents.script_agent import validate_short_ai_slop_and_purity
        from engine.renderer.compositor import VISUAL_INTERRUPT_INTERVAL_SEC, generate_sub_beat_events

        self.assertLessEqual(VISUAL_INTERRUPT_INTERVAL_SEC, 4.0)
        events = generate_sub_beat_events(20.0, interval_sec=VISUAL_INTERRUPT_INTERVAL_SEC, fps=60, shot_role='escalation')
        self.assertGreaterEqual(len(events), 5)
        for e0, e1 in zip(events, events[1:]):
            self.assertLessEqual(e1['t_sec'] - e0['t_sec'], 4.0 + 1e-6)

        bad_short = {
            'title': 'Hidden 401k Fee',
            'description': 'Furthermore, this matters.',
            'margin_rule': 'Margin Rule: check the fee',
            'beats': [{'spoken_text': 'Delve into Chase Bank math.'}],
        }
        self.assertTrue(validate_short_ai_slop_and_purity(bad_short))


if __name__ == '__main__':
    unittest.main()
