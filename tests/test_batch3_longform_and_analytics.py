from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch

import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

import analytics_loop
from engine.agents.strategy_store import (
    HOOK_PATTERNS,
    LOCKED_GUARDRAILS,
    MAX_PERFORMANCE_OBSERVATIONS,
    TOPIC_PILLARS,
    VISUAL_RECIPES,
    WEIGHT_CEILING,
    WEIGHT_FLOOR,
    load_strategy_weights,
    observation_violates_guardrails,
    record_video_upload,
)
from engine.agents.uploader_agent import _build_reach_metadata, select_companion_explainer
from engine.weekly_episode import (
    plan_longform_episode,
    validate_longform_episode,
    warrants_extended_depth,
)


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _make_scenes(count: int, *, stages: list[str], words_per_scene: int = 68) -> list[dict]:
    words_pool = [
        'alpha', 'budget', 'commute', 'deposit', 'earning', 'finance', 'grocery', 'housing',
        'interest', 'journal', 'keeping', 'lending', 'monthly', 'numbers', 'options', 'payment',
        'quarter', 'receipt', 'savings', 'tickets', 'utility', 'vehicle', 'weekend', 'yielding',
    ]
    scenes = []
    for i in range(count):
        stage = stages[min(len(stages) - 1, (i * len(stages)) // count)]
        # Make each scene lexically distinct so anti-padding similarity passes cleanly.
        base = f'Scene {i + 1} compares {20 + i * 7} dollars against {12 + i * 5} percent over {i + 2} months.'
        filler_tokens = [f'{words_pool[(i * 5 + j) % len(words_pool)]}{i}_{j}' for j in range(max(5, words_per_scene - len(base.split())))]
        spoken = base + ' ' + ' '.join(filler_tokens)
        scenes.append({
            'stage': stage,
            'heading': f'Step {i + 1}: Case {i + 10}',
            'evidence': f'${20 + i * 7} vs ${12 + i * 5}',
            'spoken_text': spoken,
        })
    return scenes


class TestBatch3LongformAndAnalytics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_conditional_longform_tiers_and_8_9m_pilot_gating(self):
        # 1. With only the initial 3-4m shipping episode in history, the next episode is flagged as the 8-9m pilot.
        history = [{'video_id': '8rx-tYq4nOo', 'title': 'Would You Spend $14 to Save $6 on Shipping?'}]
        pilot_plan = plan_longform_episode(history, self.theme_cfg, analytics_state={'videos': []})
        self.assertEqual(pilot_plan['duration_tier'], 'pilot_8_9m')
        self.assertTrue(pilot_plan['is_pilot'])
        self.assertEqual(pilot_plan['duration_sec'], [480, 540])
        self.assertGreaterEqual(pilot_plan['min_stages'], 3)
        self.assertIn(pilot_plan['topic']['id'], ('money-01', 'money-35', 'money-05'))

        # 2. With 8-9m as the primary default, post-pilot everyday 3-stage topics default to extended_7_9m (420-540s).
        post_pilot_history = history + [{
            'video_id': 'pilot-vid-1',
            'title': 'Paying Off a 4% Loan vs. Cash Buffer',
            'pilot_id': pilot_plan['pilot_id'],
            'is_pilot_8_9m': True,
            'topic_id': 'money-01',
        }]
        default_ext_plan = plan_longform_episode(
            post_pilot_history,
            self.theme_cfg,
            analytics_state={'videos': [{'video_id': 'pilot-vid-1', 'metrics': None}]},
            topic_candidate={'id': 'money-35', 'idea': 'True Hourly Rate After Commute'},
        )
        self.assertEqual(default_ext_plan['duration_tier'], 'extended_7_9m')
        self.assertEqual(default_ext_plan['duration_sec'], [420, 540])

        # Everyday topics outside the old allowlist (e.g. money-12) also default to 8-9m unless <3 stages are explicit.
        everyday_ext_plan = plan_longform_episode(
            post_pilot_history,
            self.theme_cfg,
            analytics_state={'videos': []},
            topic_candidate={'id': 'money-12', 'idea': 'Unit Price vs Package Price'},
        )
        self.assertEqual(everyday_ext_plan['duration_tier'], 'extended_7_9m')
        self.assertEqual(everyday_ext_plan['duration_sec'], [420, 540])

        # Opt-in pilot AVD gate still works when explicitly configured.
        gated_cfg = {
            **self.theme_cfg,
            'longform': {
                **self.theme_cfg['longform'],
                'rollout_approved': False,
                'pilot_8_9m': {**self.theme_cfg['longform']['pilot_8_9m'], 'require_pilot_evaluation': True},
            },
        }
        gated_plan = plan_longform_episode(
            post_pilot_history,
            gated_cfg,
            analytics_state={'videos': [{'video_id': 'pilot-vid-1', 'metrics': None}]},
            topic_candidate={'id': 'money-35', 'idea': 'True Hourly Rate After Commute'},
        )
        self.assertEqual(gated_plan['duration_tier'], 'standard_4_5m')
        self.assertEqual(gated_plan['duration_sec'], [240, 300])
        self.assertEqual(gated_plan['rollout_gate'], 'awaiting_pilot_avd_evaluation')

        # 3. Once pilot AVD meets >=240s, 3-stage topics run 7-9m while explicit <3-stage topics fall back to 4-5m.
        evaluated_state = {
            'videos': [{
                'video_id': 'pilot-vid-1',
                'format': 'long',
                'metrics': {'views': 1200, 'averageViewDuration': 295.0, 'averageViewPercentage': 58.0, 'subscribersGained': 18},
            }]
        }
        ext_plan = plan_longform_episode(
            post_pilot_history,
            gated_cfg,
            analytics_state=evaluated_state,
            topic_candidate={'id': 'money-35', 'idea': 'True Hourly Rate After Commute'},
        )
        self.assertEqual(ext_plan['duration_tier'], 'extended_7_9m')
        self.assertEqual(ext_plan['duration_sec'], [420, 540])

        tight_plan = plan_longform_episode(
            post_pilot_history,
            self.theme_cfg,
            analytics_state=evaluated_state,
            topic_candidate={'id': 'money-12', 'idea': 'Unit Price vs Package Price', 'depth_stages': 2},
        )
        self.assertEqual(tight_plan['duration_tier'], 'standard_4_5m')
        self.assertEqual(tight_plan['duration_sec'], [240, 300])
        self.assertFalse(warrants_extended_depth({'id': 'shipping-threshold'}, self.theme_cfg))
        self.assertFalse(warrants_extended_depth({'id': 'money-12', 'stages': ['Setup', 'Payoff']}, self.theme_cfg))
        self.assertFalse(warrants_extended_depth({'id': 'money-12', 'warrants_extended': False}, self.theme_cfg))
        self.assertTrue(warrants_extended_depth({'id': 'money-01'}, self.theme_cfg))
        self.assertTrue(warrants_extended_depth({'id': 'money-12'}, self.theme_cfg))

    def test_validate_longform_enforces_stages_and_blocks_padding(self):
        history = [{'video_id': '8rx-tYq4nOo', 'title': 'Would You Spend $14 to Save $6 on Shipping?'}]
        pilot_plan = plan_longform_episode(history, self.theme_cfg)

        # Valid 3-stage, 18-scene, ~1240-word pilot episode passes.
        good_scenes = _make_scenes(18, stages=['setup_and_trap', 'math_simulation', 'edge_cases_and_rule'], words_per_scene=68)
        good_scenes[0]['spoken_text'] = 'Paying off $20 vs keeping $12 cash buffer changes everything. ' + good_scenes[0]['spoken_text']
        good_scenes[5]['spoken_text'] += ' Wait—does that 55 dollar gap flip into 62 dollars next?'
        good_scenes[11]['spoken_text'] += ' Next, does 97 dollars climb to 104 dollars in the edge cases?'
        good_scenes[-1]['spoken_text'] += ' Check your cash buffer before prepaying low-rate debt.'
        good_ep = {
            'title': 'Pay Off a $20 Debt or Keep $12 Cash Buffer?',
            'description': 'Finley models a low-rate loan against liquidity across three stages.',
            'tags': ['debt vs cash', 'personal finance', 'loan math'],
            'stages': ['Setup & Trap', 'Step-by-Step Math/Simulation', 'Edge Cases & Decision Rule'],
            'scenes': good_scenes,
        }
        self.assertEqual(validate_longform_episode(good_ep, pilot_plan, history), '')

        # Rejects missing 3rd stage (even if top-level stages list claims 3 items).
        two_stage = dict(good_ep, scenes=_make_scenes(18, stages=['setup_and_trap', 'math_simulation'], words_per_scene=68))
        two_stage['scenes'][0]['spoken_text'] = good_scenes[0]['spoken_text']
        err_stages = validate_longform_episode(two_stage, pilot_plan, history)
        self.assertIn('3 distinct stages', err_stages)

        # Rejects backward stage regression (Act III jumping back to Act I/II).
        regressed_scenes = [dict(s) for s in good_scenes]
        regressed_scenes[8]['stage'] = 'edge_cases_and_rule'
        regressed_scenes[9]['stage'] = 'math_simulation'
        err_order = validate_longform_episode(dict(good_ep, scenes=regressed_scenes), pilot_plan, history)
        self.assertIn('Act I -> Act II -> Act III', err_order)

        # Rejects duplicate evidence lines.
        dup_ev_scenes = [dict(s) for s in good_scenes]
        dup_ev_scenes[5]['evidence'] = dup_ev_scenes[4]['evidence']
        err_ev = validate_longform_episode(dict(good_ep, scenes=dup_ev_scenes), pilot_plan, history)
        self.assertIn('duplicate scene evidence', err_ev.lower())

        # Rejects padded duplicate scenes.
        padded_scenes = list(good_scenes)
        padded_scenes[5] = dict(good_scenes[4], heading='Step 6: Duplicate', evidence='$999 vs $888')
        padded = dict(good_ep, scenes=padded_scenes)
        err_pad = validate_longform_episode(padded, pilot_plan, history)
        self.assertIn('anti-padding', err_pad.lower())

    def test_analytics_scorer_stayed_to_watch_sub_conversion_and_hook_vs_mid_retention(self):
        with TemporaryDirectory() as tmp:
            state_path = Path(tmp) / 'analytics_state.json'
            weights_path = Path(tmp) / 'strategy_weights.json'
            rules_path = Path(tmp) / 'learned_edit_rules.md'
            rules_path.write_text('# Rules\n\n## Active Rules\n- Locked rule.\n', encoding='utf-8')
            weights_path.write_text(Path('strategy_weights.json').read_text(encoding='utf-8'), encoding='utf-8')

            now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
            # s_debt1/2: strong stayed-to-watch + subscriber conversion -> rewarded
            # s_bulk1/2: high hook survival (stayed 75%), low mid-video retention (34%) -> distinct mid-retention diagnosis
            # s_inf1/2: low stayed-to-watch hook (35%) -> penalized
            # l_pilot: 8-9m long-form pilot scored separately with real AVD
            rows = [
                ('s_debt1', (now - timedelta(days=8)).isoformat(), 'short', 'savings_vs_investing', 'binary_choice_question', 'comparison_cards', 34.0, ''),
                ('s_debt2', (now - timedelta(days=6)).isoformat(), 'short', 'savings_vs_investing', 'binary_choice_question', 'comparison_cards', 34.0, ''),
                ('s_bulk1', (now - timedelta(days=5)).isoformat(), 'short', 'unit_price_math', 'contrarian_claim', 'shelf_props', 34.0, ''),
                ('s_bulk2', (now - timedelta(days=4)).isoformat(), 'short', 'unit_price_math', 'contrarian_claim', 'shelf_props', 34.0, ''),
                ('s_inf1', (now - timedelta(days=7)).isoformat(), 'short', 'inflation_drag', 'numeric_paradox', 'animated_curve', 34.0, ''),
                ('s_inf2', (now - timedelta(days=3)).isoformat(), 'short', 'inflation_drag', 'numeric_paradox', 'animated_curve', 34.0, ''),
                ('l_pilot', (now - timedelta(days=5)).isoformat(), 'long', 'savings_vs_investing', 'hidden_cost_reveal', 'comparison_cards', 510.0, 'pilot-8-9m-2026-12'),
            ]
            for vid, ts, fmt, pillar, hook, recipe, dur, pid in rows:
                record_video_upload(
                    video_id=vid, publish_timestamp=ts, video_format=fmt,
                    topic_pillar=pillar, hook_pattern=hook, visual_recipe=recipe,
                    duration_sec=dur, pilot_id=pid, state_path=state_path,
                )

            csv_path = Path(tmp) / 'channel_report.csv'
            csv_path.write_text(
                'Content,Video title,Views,Engaged views,Stayed to watch (%),Average view duration,Average percentage viewed,Subscribers\n'
                's_debt1,Debt vs Cash 1,1000,780,78.0,0:31,91.0,12\n'
                's_debt2,Debt vs Cash 2,1000,760,76.0,0:30,89.0,10\n'
                's_bulk1,Bulk Buy 1,1000,750,75.0,0:12,35.0,1\n'
                's_bulk2,Bulk Buy 2,1000,740,74.0,0:11,33.0,1\n'
                's_inf1,Inflation 1,1000,340,34.0,0:14,41.0,0\n'
                's_inf2,Inflation 2,1000,360,36.0,0:15,43.0,0\n'
                'l_pilot,Loan vs Cash Pilot,1500,1500,,4:52,57.2,24\n',
                encoding='utf-8',
            )

            res = analytics_loop.run_analytics_loop(
                dry_run=False,
                state_path=state_path,
                weights_path=weights_path,
                rules_path=rules_path,
                csv_path=csv_path,
                now=now,
            )

            self.assertEqual(res['csv_matched_count'], 7)
            self.assertTrue(res['weights_shifted'])
            self.assertEqual(res['baseline']['sample_count'], 6)
            self.assertAlmostEqual(res['baseline']['mean_stayed_to_watch_rate'], 0.614, places=3)
            self.assertGreater(res['baseline']['mean_subs_per_1k_engaged'], 0.0)

            # Long-form scored separately with 8-9m pilot AVD evaluation (4m 52s = 292s >= 240s).
            lf = res['longform_baseline']
            self.assertEqual(lf['sample_count'], 1)
            self.assertEqual(lf['pilot_evaluation']['pilot_video_id'], 'l_pilot')
            self.assertEqual(lf['pilot_evaluation']['average_view_duration_sec'], 292.0)
            self.assertEqual(lf['pilot_evaluation']['average_view_duration_formatted'], '4m 52s')
            self.assertTrue(lf['pilot_evaluation']['meets_rollout_threshold'])

            w = res['weights']
            self.assertGreater(w['topic_pillar']['savings_vs_investing'], w['topic_pillar']['inflation_drag'])
            self.assertGreater(w['hook_pattern']['binary_choice_question'], w['hook_pattern']['numeric_paradox'])
            for dim in ('topic_pillar', 'hook_pattern', 'visual_recipe'):
                for val in w[dim].values():
                    self.assertGreaterEqual(val, WEIGHT_FLOOR)
                    self.assertLessEqual(val, WEIGHT_CEILING)

            # Verify hook survival vs mid-video retention distinction appears in diagnostics/observations.
            loaded = load_strategy_weights(weights_path)
            bulk_diag = loaded['diagnostics']['topic_pillar']['unit_price_math']
            self.assertGreater(bulk_diag['mean_hook_survival_pct'], 70.0)
            self.assertLess(bulk_diag['mean_mid_retention_pct'], 40.0)

    def test_seeded_weights_learned_rules_gemini_static_and_companion_labels(self):
        seeded = load_strategy_weights(Path('strategy_weights.json'))
        self.assertTrue(seeded['guardrails']['longform_scored_separately'])
        self.assertGreater(seeded['weights']['topic_pillar']['savings_vs_investing'], seeded['weights']['topic_pillar']['inflation_drag'])
        self.assertGreater(seeded['weights']['topic_pillar']['hidden_fees'], seeded['weights']['topic_pillar']['unit_price_math'])
        self.assertGreater(seeded['weights']['hook_pattern']['hidden_cost_reveal'], seeded['weights']['hook_pattern']['numeric_paradox'])
        for dim_keys in (TOPIC_PILLARS, HOOK_PATTERNS, VISUAL_RECIPES):
            dim_name = {TOPIC_PILLARS: 'topic_pillar', HOOK_PATTERNS: 'hook_pattern', VISUAL_RECIPES: 'visual_recipe'}[dim_keys]
            for k in dim_keys:
                val = seeded['weights'][dim_name][k]
                self.assertGreaterEqual(val, WEIGHT_FLOOR)
                self.assertLessEqual(val, WEIGHT_CEILING)

        rules_text = Path('config/learned_edit_rules.md').read_text(encoding='utf-8')
        self.assertIn('Batch 3', rules_text)
        perf_tail = rules_text.split(analytics_loop.PERF_SECTION_HEADER, 1)[1]
        perf_bullets = [ln.strip() for ln in perf_tail.splitlines() if ln.strip().startswith('- ')]
        self.assertTrue(1 <= len(perf_bullets) <= MAX_PERFORMANCE_OBSERVATIONS)
        for line in perf_bullets:
            self.assertFalse(observation_violates_guardrails(line), f'Guardrail violation in {line!r}')

        gemini_text = Path('GEMINI.md').read_text(encoding='utf-8')
        self.assertLessEqual(len(gemini_text.splitlines()), 35)
        self.assertNotIn('2026-12-07', gemini_text)

        # Ensure no stray _analytics_input directory exists in repo.
        self.assertFalse(Path('_analytics_input').exists())

        # Companion explainer duration label adapts to 8-9m pilot vs 4-5m standard.
        with TemporaryDirectory() as tmp:
            lf_path = Path(tmp) / 'longform.json'
            lf_path.write_text(json.dumps([{
                'video_id': 'pilot89',
                'title': 'Paying Off a 4% Loan vs. Cash Buffer',
                'topic_id': 'money-01',
                'duration_tier': 'pilot_8_9m',
                'duration_sec': 510,
            }]), encoding='utf-8')
            comp = select_companion_explainer(
                {'title': 'Cheap Debt vs Cash', 'description': 'Cash buffer math', 'tags': ['debt']},
                self.theme_cfg,
                topic={'id': 'money-01'},
                longform_path=lf_path,
            )
            self.assertEqual(comp['duration_label'], '8–9 min')
            _, desc, _ = _build_reach_metadata(
                {'title': 'Cheap Debt vs Cash', 'description': 'Cash buffer math', 'tags': ['debt']},
                self.theme_cfg,
                video_format='short',
                topic={'id': 'money-01'},
                longform_path=lf_path,
            )
            self.assertIn('8–9 min', desc)

        self.assertEqual(LOCKED_GUARDRAILS['resolution'], [1080, 1920])
        self.assertEqual(LOCKED_GUARDRAILS['publishing_schedule_ist']['shorts_per_day'], 3)

    def test_six_antialiased_chart_types_render_1920x1080_and_1080x1920(self):
        from PIL import Image, ImageStat
        from engine.renderer.charts import CHART_TYPES, render_chart_image
        from engine.renderer.compositor import render_frame
        from engine.weekly_episode import assign_diverse_chart_types

        sample_specs = {
            'compound_area_curve': {
                'chart_type': 'compound_area_curve',
                'title': '25-Year Compounding Gap',
                'series_a': [4000, 7200, 13400, 24100, 42800],
                'series_b': [4000, 5100, 6400, 8100, 10200],
                'gap_badge': '+$32,600 GAP',
            },
            'fee_waterfall_chart': {
                'chart_type': 'fee_waterfall_chart',
                'title': 'Fee Drag Waterfall',
                'steps': [
                    {'label': 'Gross', 'delta': 4000, 'kind': 'start'},
                    {'label': 'Card APR', 'delta': -480, 'kind': 'drop'},
                    {'label': 'Overdraft', 'delta': -105, 'kind': 'drop'},
                    {'label': 'Net', 'delta': 3415, 'kind': 'net'},
                ],
            },
            'donut_ring_breakdown': {
                'chart_type': 'donut_ring_breakdown',
                'title': 'Total Payment Split',
                'slices': [
                    {'label': 'Interest', 'value': 64},
                    {'label': 'Principal', 'value': 36},
                ],
            },
            'unit_cost_scatter_plot': {
                'chart_type': 'unit_cost_scatter_plot',
                'title': 'Unit Price vs Fair Rate',
                'points': [
                    {'x': 300, 'y': 6.0, 'label': '300g ($6)', 'overcharge': False},
                    {'x': 400, 'y': 10.0, 'label': '400g ($10)', 'overcharge': True},
                ],
            },
            'receipt_autopsy': {
                'chart_type': 'receipt_autopsy',
                'title': 'Statement Autopsy',
                'receipt': [
                    {'label': 'Base Rate', 'value': '$160/yr'},
                    {'label': 'Penalty APR', 'value': '$480/yr', 'trap': True},
                ],
            },
            'versus_dossier': {
                'chart_type': 'versus_dossier',
                'title': 'Alpha vs Bravo',
                'comparison_cards': [
                    {'tag': 'ALPHA', 'title': 'Zero Cash', 'result': '-$320', 'tone': 'loss'},
                    {'tag': 'BRAVO', 'title': 'Liquid Buffer', 'result': '+$2,000', 'tone': 'gain'},
                ],
            },
        }
        for ctype in CHART_TYPES:
            spec = sample_specs[ctype]
            # 1920x1080 stage size
            img_lf = render_chart_image(self.theme_cfg, spec, 1100, 640, progress=0.85)
            self.assertEqual(img_lf.size, (1100, 640))
            self.assertGreater(ImageStat.Stat(img_lf.convert('RGB')).stddev[0], 10.0, f'{ctype} 1080p blank')
            # 1080x1920 Shorts frame via compositor.render_frame
            short_frame = render_frame(
                self.theme_cfg, 'explainer', 'explaining_chart_right', 'Cost breakdown', 'Compare the numbers.',
                True, 30, chart={**spec, 'side': 'right'}, shot_role='revelation', shot_time=1.0, shot_span=4.0,
            )
            self.assertEqual(short_frame.size, (1080, 1920))

        # Diverse assignment never repeats consecutive chart_type
        assigned = assign_diverse_chart_types([{'heading': f'Scene {i}'} for i in range(12)])
        for idx in range(1, len(assigned)):
            self.assertNotEqual(assigned[idx]['chart_type'], assigned[idx - 1]['chart_type'])

    def test_four_framing_modes_rotation_and_right_stage_inward_pointing(self):
        from engine.renderer.compositor import (
            FRAMING_MODES,
            assign_longform_framing_modes,
            extract_frame_kinematics_telemetry,
        )

        scenes = [
            {'stage': 'setup_and_trap'},
            {'stage': 'setup_and_trap'},
            {'stage': 'setup_and_trap'},
            {'stage': 'setup_and_trap'},
            {'stage': 'math_simulation'},
            {'stage': 'math_simulation'},
            {'stage': 'math_simulation'},
            {'stage': 'math_simulation'},
            {'stage': 'edge_cases_and_rule'},
            {'stage': 'edge_cases_and_rule'},
            {'stage': 'edge_cases_and_rule'},
            {'stage': 'edge_cases_and_rule'},
        ]
        plan = assign_longform_framing_modes(scenes)
        self.assertEqual(len(plan), len(scenes))
        modes_seen = {p['mode'] for p in plan}
        self.assertEqual(modes_seen, set(FRAMING_MODES))
        for idx in range(2, len(plan)):
            self.assertFalse(
                plan[idx]['mode'] == plan[idx - 1]['mode'] == plan[idx - 2]['mode'],
                f'Framing mode repeated >2 times consecutively at index {idx}: {plan}',
            )
        # Verify right-stage Finley (x=1580, inward_side=-1) points inward (wrist_x < finley_cx - 25)
        tele = extract_frame_kinematics_telemetry(
            frame_idx=10, t=0.4, finley_cx=1580.0, finley_y=200.0, size=760,
            pose_name='explaining_chart_left', inward_side=-1,
            aim_rig_target=(80.0, 260.0), gaze_px=-3.5, pose_elapsed=0.4,
            has_chart=True, story_role='edge_cases_and_rule', card_side='left',
        )
        self.assertLess(tele['wrist_x'], tele['finley_cx'] - 25.0)

    def test_procedural_ambient_bed_ducking_and_peak_below_minus_1_dbfs(self):
        import math
        import struct
        import subprocess
        import wave
        from array import array
        from engine.renderer.audio_mixer import (
            adjust_tts_rate,
            generate_procedural_ambient_bed,
            mix_soundtrack,
        )
        from engine.renderer.design_tokens import ffmpeg_bin

        self.assertEqual(adjust_tts_rate('+0%', 4), '+4%')
        self.assertEqual(adjust_tts_rate('+0%', -3), '-3%')

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            voice_wav = tmp_dir / 'voice.wav'
            sr = 24000
            dur = 3.0
            n = int(sr * dur)
            # Clean spoken tone at ~-12 dBFS
            samples = array('h', (int(8000 * math.sin(2 * math.pi * 220 * k / sr)) for k in range(n)))
            with wave.open(str(voice_wav), 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(samples.tobytes())

            bed_wav = tmp_dir / 'bed.wav'
            generate_procedural_ambient_bed(
                bed_wav, dur, sample_rate=sr, rms_db=-32.0,
                swell_windows=[(1.0, 1.8)], fade_sec=0.30,
            )
            with wave.open(str(bed_wav), 'rb') as wf:
                bed_pcm = array('h', wf.readframes(wf.getnframes()))
            # Continuous ambient bed never drops to digital-zero; pause swell maintains -45 <= dBFS <= -26
            mid_slice = bed_pcm[int(1.2 * sr):int(1.6 * sr)]
            mid_rms = math.sqrt(sum((v / 32768.0) ** 2 for v in mid_slice) / max(1, len(mid_slice)))
            mid_dbfs = 20.0 * math.log10(max(1e-9, mid_rms))
            self.assertGreaterEqual(mid_dbfs, -45.0)
            self.assertLessEqual(mid_dbfs, -26.0)

            concat_txt = tmp_dir / 'concat.txt'
            concat_txt.write_text("file 'voice.wav'\n", encoding='utf-8')
            out_m4a = tmp_dir / 'mix.m4a'
            mix_soundtrack(
                concat_txt, out_m4a, str(sr),
                [{'story_role': 'revelation', 'start': 1.2, 'end': 2.0}],
                dur, True,
                rhythmic_bed_db=-31.0,
                duck_windows=[(1.0, 1.8)],
                whoosh_times=[0.8],
                chime_times=[1.9],
                procedural_bed=True,
            )
            self.assertTrue(out_m4a.exists() and out_m4a.stat().st_size > 1000)
            proc = subprocess.run(
                [ffmpeg_bin(), '-v', 'error', '-i', str(out_m4a), '-ac', '1', '-ar', str(sr), '-f', 's16le', '-'],
                capture_output=True, check=True,
            )
            cnt = len(proc.stdout) // 2
            mixed_pcm = struct.unpack('<' + 'h' * cnt, proc.stdout[:cnt * 2])
            peak = max(abs(x) for x in mixed_pcm) / 32768.0
            peak_dbfs = 20.0 * math.log10(max(1e-6, peak))
            self.assertLess(peak_dbfs, -1.0)

    def test_anti_ai_slop_purity_midvideo_trigger_and_3variant_thumbnails(self):
        from engine.agents.script_packaging_rules import validate_ending_and_ctas, validate_human_voice, validate_universal_money_math_purity
        from engine.renderer.thumbnail import extract_thumbnail_copy, inspect_thumbnail_geometry, render_thumbnail_variant_kit
        from engine.weekly_episode import EARNED_MIDVIDEO_IDENTITY_TRIGGER, validate_longform_ai_slop_and_purity

        # 1. Anti-AI-slop & zero bank/country-rule filter
        for bad_phrase in (
            'Furthermore, the fee compounds.',
            'Moreover, you lose $400.',
            'It is important to note the APR.',
            'Let us delve into the math.',
            'In conclusion, save your cash.',
            "Let's dive in to this breakdown.",
            'Today we are going to compare rates.',
            'In this video we test $100.',
        ):
            self.assertTrue(validate_human_voice(bad_phrase), f'Expected AI-slop rejection for {bad_phrase!r}')

        for bad_purity in ('Open a 401k today.', 'Put it in a Roth IRA or Stocks and Shares ISA.', 'Chase Bank charges 24%.'):
            self.assertTrue(validate_universal_money_math_purity(bad_purity), f'Expected purity rejection for {bad_purity!r}')

        # 2. Earned mid-video identity trigger allowed once in Long-Form, banned at end or in Shorts
        long_full = f'Act 2 proves a $184,200 gap. {EARNED_MIDVIDEO_IDENTITY_TRIGGER} Check the next case study.'
        self.assertEqual(validate_ending_and_ctas('Check the next case study.', long_full, video_format='long'), '')
        self.assertTrue(validate_ending_and_ctas(EARNED_MIDVIDEO_IDENTITY_TRIGGER, long_full, video_format='long'))
        self.assertTrue(validate_ending_and_ctas('Subscribe now.', long_full, video_format='short'))
        self.assertEqual(validate_longform_ai_slop_and_purity({'title': '$184,200 Fee Gap', 'scenes': [{'heading': 'Act 1', 'evidence': '$184,200', 'spoken_text': long_full}]}), '')

        # 3. <= 3 word non-duplicate thumbnail rule + 3-variant thumbnail kit
        copy_meta = extract_thumbnail_copy({'title': 'Why Paying $14 Costs More', 'thumbnail_text': '$184,200 GONE NOW EXTRA'})
        self.assertLessEqual(copy_meta['word_count'], 3)
        self.assertFalse(copy_meta['repeats_title'])
        geo_issues = inspect_thumbnail_geometry({'word_count': 4, 'has_target_number': True, 'distinct_from_title': True, 'repeats_title': False})
        self.assertTrue(any('1-3' in iss for iss in geo_issues))

        with TemporaryDirectory() as tmp:
            kit = render_thumbnail_variant_kit(
                {'title': 'Why a 1.5% Fee Costs $184,200', 'thumbnail_text': '$184,200 GONE', 'scenes': [{'evidence': '$184,200 lost'}]},
                self.theme_cfg,
                Path(tmp),
                sample=True,
            )
            for fname in ('thumbnail.png', 'thumb_variant_a_versus.png', 'thumb_variant_b_autopsy.png', 'thumb_variant_c_curve.png'):
                self.assertTrue((Path(tmp) / fname).exists(), f'Missing {fname}')
            for vmeta in kit['variants'].values():
                self.assertLessEqual(vmeta['word_count'], 3)


if __name__ == '__main__':
    unittest.main()
