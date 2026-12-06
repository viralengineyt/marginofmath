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
from engine.agents.director_agent import direct
from engine.agents.director_gate import evaluate_director_gate
from engine.agents.strategy_store import (
    HOOK_PATTERNS,
    LOCKED_GUARDRAILS,
    MAX_PERFORMANCE_OBSERVATIONS,
    TOPIC_PILLARS,
    VISUAL_RECIPES,
    WEIGHT_CEILING,
    WEIGHT_FLOOR,
    default_strategy_weights,
    load_analytics_state,
    load_strategy_weights,
    observation_violates_guardrails,
    record_video_upload,
    save_strategy_weights,
)
from engine.agents.topic_agent import pick_topic
from engine.agents.uploader_agent import _tag_upload_state
from engine.renderer.compositor import render_frame
from engine.renderer.shot_recipes import select_visual_recipe


class _FakeReports:
    def __init__(self, handler):
        self._handler = handler

    def query(self, **kwargs):
        return _FakeExec(self._handler(kwargs))


class _FakeExec:
    def __init__(self, result):
        self._result = result

    def execute(self):
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class _FakeYouTubeAnalytics:
    def __init__(self, handler):
        self.calls = []
        self._handler = handler

    def reports(self):
        def wrapped(kwargs):
            self.calls.append(kwargs)
            return self._handler(kwargs)

        return _FakeReports(wrapped)


def _sample_script() -> dict:
    return {
        'title': 'Why the Giant Pack Can Cost More Per Gram',
        'description': 'Finley compares a regular bag against a giant pack to check the price per hundred grams.',
        'tags': ['Margin of Math', 'unit price', 'grocery math'],
        'beats': [
            {
                'story_role': 'hook',
                'scene': 'grocery_aisle',
                'pose': 'neutral',
                'camera_motion': 'steady',
                'spoken_text': 'Pay six dollars or spend ten?',
                'badge_text': 'Compare per 100 g',
                'choices': ['300 g for $6', '400 g for $10'],
                'pause_after_sec': 0.5,
            },
            {
                'story_role': 'escalation',
                'scene': 'grocery_aisle',
                'pose': 'looking_right',
                'camera_motion': 'steady',
                'spoken_text': 'The bigger four-hundred-gram bag sits right on the end cap looking like the smart bulk buy. Most shoppers grab the larger pack without checking the smaller unit tag underneath.',
                'badge_text': 'Check the unit tag',
                'pause_after_sec': 0.25,
            },
            {
                'story_role': 'pause',
                'scene': 'thinking_pause',
                'pose': 'thinking',
                'camera_motion': 'steady',
                'spoken_text': '',
                'badge_text': '',
                'pause_after_sec': 0.5,
            },
            {
                'story_role': 'revelation',
                'scene': 'explainer',
                'pose': 'explaining_chart_right',
                'camera_motion': 'steady',
                'spoken_text': 'Three hundred grams has three portions at two dollars each. Four hundred grams has four portions at two fifty each. The giant pack actually costs twenty five percent more per hundred grams.',
                'badge_text': 'Per 100 g math',
                'chart': {
                    'side': 'right',
                    'title': 'Cost per 100 g',
                    'equations': ['$6 / 3 portions', '$10 / 4 portions'],
                    'rows': [
                        {'label': '300 g bag', 'value': '$2.00'},
                        {'label': '400 g bag', 'value': '$2.50'},
                    ],
                },
                'pause_after_sec': 0.25,
            },
            {
                'story_role': 'payoff',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'spoken_text': 'Always divide the sticker price by the weight before reaching for the giant pack.',
                'badge_text': 'Divide by weight',
                'pause_after_sec': 0.2,
            },
        ],
    }


class TestAnalyticsLoopAndGuardrails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))
        cls.models_cfg = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))

    def test_upload_time_feature_tagging_short_and_long(self):
        with TemporaryDirectory() as tmp:
            state_path = Path(tmp) / 'analytics_state.json'
            script = _sample_script()
            short_entry = _tag_upload_state(
                video_id='vid-short-1',
                title=script['title'],
                publish_timestamp='2026-12-05T03:00:00Z',
                video_path=Path(tmp) / 'missing.mp4',
                script_data=script,
                video_format='short',
                topic={'id': 'money-12', 'bucket': 'Pricing & Discount Illusions'},
                analytics_state_path=state_path,
            )
            self.assertEqual(short_entry['format'], 'short')
            self.assertEqual(short_entry['topic_pillar'], 'unit_price_math')
            self.assertEqual(short_entry['hook_pattern'], 'binary_choice_question')
            self.assertEqual(short_entry['visual_recipe'], 'shelf_props')
            self.assertGreater(short_entry['duration_sec'], 0.0)

            long_entry = _tag_upload_state(
                video_id='vid-long-1',
                title='Would You Spend $14 to Save $6 on Shipping?',
                publish_timestamp='2026-12-05T15:17:00Z',
                video_path=Path(tmp) / 'missing_long.mp4',
                script_data={'title': 'Shipping', 'scenes': [{'spoken_text': 'hello'}]},
                video_format='long',
                analytics_state_path=state_path,
            )
            self.assertEqual(long_entry['format'], 'long')
            self.assertEqual(long_entry['topic_pillar'], 'hidden_fees')

            saved = load_analytics_state(state_path)
            self.assertEqual([v['video_id'] for v in saved['videos']], ['vid-short-1', 'vid-long-1'])

    def test_shorts_feed_isolated_from_longform_and_maturity_filter(self):
        with TemporaryDirectory() as tmp:
            state_path = Path(tmp) / 'analytics_state.json'
            weights_path = Path(tmp) / 'strategy_weights.json'
            rules_path = Path(tmp) / 'learned_edit_rules.md'
            rules_path.write_text('# @marginofmath Learned Edit Rules\n\n## Active Rules\n- Locked rule.\n', encoding='utf-8')
            save_strategy_weights(default_strategy_weights(), weights_path)

            now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)
            # 4 mature Shorts (>24h) + 1 immature Short (<24h) + 1 mature longform
            records = [
                ('s1', (now - timedelta(days=10)).isoformat(), 'short', 'hidden_fees', 'hidden_cost_reveal', 'receipt_breakdown'),
                ('s2', (now - timedelta(days=8)).isoformat(), 'short', 'hidden_fees', 'hidden_cost_reveal', 'receipt_breakdown'),
                ('s3', (now - timedelta(days=5)).isoformat(), 'short', 'unit_price_math', 'binary_choice_question', 'shelf_props'),
                ('s4', (now - timedelta(days=3)).isoformat(), 'short', 'unit_price_math', 'binary_choice_question', 'shelf_props'),
                ('s_new', (now - timedelta(hours=6)).isoformat(), 'short', 'compounding', 'numeric_paradox', 'animated_curve'),
                ('l1', (now - timedelta(days=9)).isoformat(), 'long', 'hidden_fees', 'contrarian_claim', 'comparison_cards'),
            ]
            for vid, ts, fmt, pillar, hook, recipe in records:
                record_video_upload(
                    video_id=vid,
                    publish_timestamp=ts,
                    video_format=fmt,
                    topic_pillar=pillar,
                    hook_pattern=hook,
                    visual_recipe=recipe,
                    duration_sec=34.0 if fmt == 'short' else 210.0,
                    state_path=state_path,
                )

            def fake_api(params):
                flt = params.get('filters', '')
                if 'SHORTS_FEED' in flt:
                    return {
                        'columnHeaders': [
                            {'name': 'video'}, {'name': 'engagedViews'}, {'name': 'views'},
                            {'name': 'averageViewDuration'}, {'name': 'averageViewPercentage'}, {'name': 'subscribersGained'},
                        ],
                        'rows': [
                            ['s1', 420, 600, 29.0, 88.0, 5],
                            ['s2', 390, 550, 28.0, 84.0, 4],
                            ['s3', 110, 220, 14.0, 42.0, 0],
                            ['s4', 120, 240, 15.0, 44.0, 0],
                        ],
                    }
                # Longform query should never be included in SHORTS_FEED baseline
                return {
                    'columnHeaders': [
                        {'name': 'video'}, {'name': 'views'}, {'name': 'averageViewDuration'},
                        {'name': 'averageViewPercentage'}, {'name': 'estimatedMinutesWatched'}, {'name': 'subscribersGained'},
                    ],
                    'rows': [['l1', 9000, 180.0, 95.0, 27000.0, 50]],
                }

            client = _FakeYouTubeAnalytics(fake_api)
            summary = analytics_loop.run_analytics_loop(
                dry_run=False,
                state_path=state_path,
                weights_path=weights_path,
                rules_path=rules_path,
                analytics_client=client,
                now=now,
            )

            self.assertEqual(summary['mature_shorts_count'], 4)
            self.assertEqual(summary['mature_longform_count'], 1)
            self.assertTrue(summary['weights_shifted'])
            # Baseline should strictly reflect the 4 mature Shorts, NOT longform l1 (9000 views)
            self.assertEqual(summary['baseline']['sample_count'], 4)
            self.assertLess(summary['baseline']['mean_engaged_views'], 500.0)
            self.assertTrue(any('SHORTS_FEED' in c.get('filters', '') for c in client.calls))
            for c in client.calls:
                if 'SHORTS_FEED' in c.get('filters', ''):
                    self.assertNotIn('l1', c.get('filters', ''))
                    self.assertNotIn('s_new', c.get('filters', ''))

            # Verify clamped bounds [0.15, 0.45]
            w = load_strategy_weights(weights_path)['weights']
            for dim in ('topic_pillar', 'hook_pattern', 'visual_recipe'):
                for val in w[dim].values():
                    self.assertGreaterEqual(val, WEIGHT_FLOOR)
                    self.assertLessEqual(val, WEIGHT_CEILING)
            self.assertGreater(w['topic_pillar']['hidden_fees'], w['topic_pillar']['unit_price_math'])
            self.assertGreater(w['visual_recipe']['receipt_breakdown'], w['visual_recipe']['shelf_props'])

            # Locked rules preserved and performance observations deduplicated
            rules_text = rules_path.read_text(encoding='utf-8')
            self.assertIn('## Active Rules\n- Locked rule.', rules_text)
            self.assertIn(analytics_loop.PERF_SECTION_HEADER, rules_text)

            # Re-running updates in place per [dim:key] without creating duplicate lines
            lines_before = [ln for ln in rules_text.splitlines() if ln.strip().startswith('- ')]
            summary2 = analytics_loop.run_analytics_loop(
                dry_run=False,
                state_path=state_path,
                weights_path=weights_path,
                rules_path=rules_path,
                analytics_client=client,
                now=now,
            )
            lines_after = [ln for ln in rules_path.read_text(encoding='utf-8').splitlines() if ln.strip().startswith('- ')]
            self.assertEqual(len(lines_before), len(lines_after))
            changed_dup, _ = analytics_loop.update_learned_edit_rules(summary2['observations'], rules_path=rules_path, now=now)
            self.assertFalse(changed_dup)

    def test_min_sample_threshold_and_dry_run_do_not_mutate_files(self):
        with TemporaryDirectory() as tmp:
            state_path = Path(tmp) / 'analytics_state.json'
            weights_path = Path(tmp) / 'strategy_weights.json'
            rules_path = Path(tmp) / 'learned_edit_rules.md'
            initial_rules = '# Rules\n\n## Active Rules\n- Keep static.\n'
            rules_path.write_text(initial_rules, encoding='utf-8')
            save_strategy_weights(default_strategy_weights(), weights_path)

            now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)
            for idx in range(2):
                record_video_upload(
                    video_id=f'short-{idx}',
                    publish_timestamp=(now - timedelta(days=4)).isoformat(),
                    video_format='short',
                    topic_pillar='compounding',
                    hook_pattern='numeric_paradox',
                    visual_recipe='animated_curve',
                    duration_sec=33.0,
                    state_path=state_path,
                )

            def fake_api(params):
                return {
                    'columnHeaders': [{'name': 'video'}, {'name': 'engagedViews'}, {'name': 'views'}, {'name': 'averageViewPercentage'}],
                    'rows': [['short-0', 500, 600, 90.0], ['short-1', 450, 550, 88.0]],
                }

            before_weights = weights_path.read_text(encoding='utf-8')
            before_state = state_path.read_text(encoding='utf-8')

            dry_res = analytics_loop.run_analytics_loop(
                dry_run=True,
                state_path=state_path,
                weights_path=weights_path,
                rules_path=rules_path,
                analytics_client=_FakeYouTubeAnalytics(fake_api),
                now=now,
            )
            self.assertFalse(dry_res['weights_shifted'])
            self.assertEqual(weights_path.read_text(encoding='utf-8'), before_weights)
            self.assertEqual(state_path.read_text(encoding='utf-8'), before_state)
            self.assertEqual(rules_path.read_text(encoding='utf-8'), initial_rules)

    def test_missing_scope_degrades_gracefully(self):
        with TemporaryDirectory() as tmp:
            state_path = Path(tmp) / 'analytics_state.json'
            weights_path = Path(tmp) / 'strategy_weights.json'
            rules_path = Path(tmp) / 'learned_edit_rules.md'
            save_strategy_weights(default_strategy_weights(), weights_path)

            now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)
            record_video_upload(
                video_id='s-scope',
                publish_timestamp=(now - timedelta(days=3)).isoformat(),
                video_format='short',
                topic_pillar='hidden_fees',
                hook_pattern='hidden_cost_reveal',
                visual_recipe='receipt_breakdown',
                duration_sec=34.0,
                state_path=state_path,
            )

            def scope_err(_params):
                return RuntimeError('HttpError 403: insufficientPermissions for yt-analytics.readonly')

            res = analytics_loop.run_analytics_loop(
                dry_run=False,
                state_path=state_path,
                weights_path=weights_path,
                rules_path=rules_path,
                analytics_client=_FakeYouTubeAnalytics(scope_err),
                now=now,
            )
            self.assertEqual(res['status'], 'fallback_missing_scope')
            self.assertFalse(res['weights_shifted'])

    def test_observation_capping_and_guardrail_blocks(self):
        self.assertTrue(observation_violates_guardrails('Add VERIFIED badge to cards'))
        self.assertTrue(observation_violates_guardrails('Change palette to neon blue'))
        self.assertTrue(observation_violates_guardrails('Disable glasses on stressed pose'))
        self.assertFalse(observation_violates_guardrails('[topic_pillar:hidden_fees] Outperforming 30d Shorts baseline.'))

        with TemporaryDirectory() as tmp:
            rules_path = Path(tmp) / 'learned_edit_rules.md'
            rules_path.write_text('# Rules\n\n## Active Rules\n- Immutable rule.\n', encoding='utf-8')
            obs = [
                f'[topic_pillar:p{i}] Observation {i} outperformed baseline.'
                for i in range(MAX_PERFORMANCE_OBSERVATIONS + 4)
            ]
            changed, _ = analytics_loop.update_learned_edit_rules(obs, rules_path=rules_path)
            self.assertTrue(changed)
            tail = rules_path.read_text(encoding='utf-8').split(analytics_loop.PERF_SECTION_HEADER, 1)[1]
            bullet_lines = [ln for ln in tail.splitlines() if ln.strip().startswith('- ')]
            self.assertEqual(len(bullet_lines), MAX_PERFORMANCE_OBSERVATIONS)

    def test_strategy_weights_feed_topic_director_and_compositor_safely(self):
        with TemporaryDirectory() as tmp:
            weights_path = Path(tmp) / 'strategy_weights.json'
            weights = default_strategy_weights()
            weights['weights']['topic_pillar']['hidden_fees'] = 0.45
            weights['weights']['visual_recipe']['animated_curve'] = 0.45
            save_strategy_weights(weights, weights_path)

            history_path = Path(tmp) / 'history.json'
            history_path.write_text('[]', encoding='utf-8')
            recent_path = Path(tmp) / 'recent.json'

            with patch('engine.agents.topic_agent.generate_json', return_value={
                'title': 'Hidden Fee Trap',
                'contrarian_objection': 'Pay $6 or spend $14?',
                'scenario': 'Checkout basket $30 with $6 shipping',
                'math_insight': '$36 vs $44',
            }):
                picked = pick_topic(
                    self.theme_cfg,
                    self.models_cfg,
                    history_path,
                    recent_scripts_path=recent_path,
                    strategy_weights_path=weights_path,
                )
            self.assertIn(picked['topic_pillar'], TOPIC_PILLARS)
            self.assertIn(picked['target_hook_pattern'], HOOK_PATTERNS)
            self.assertIn(picked['target_visual_recipe'], VISUAL_RECIPES)

        # Director + compositor render all visual recipes within Director Gate guardrails
        for recipe in ('comparison_cards', 'animated_curve', 'receipt_breakdown', 'shelf_props'):
            script = _sample_script()
            if recipe != 'shelf_props':
                for b in script['beats']:
                    if b['story_role'] in ('hook', 'escalation'):
                        b['scene'] = 'checkout_counter'
                    elif b['story_role'] != 'pause':
                        b['scene'] = 'explainer'
            with patch('engine.agents.director_agent.generate_json', side_effect=RuntimeError('offline')):
                directed = direct(self.theme_cfg, self.models_cfg, script['beats'], 'short', visual_recipe=recipe)
            script['beats'] = directed
            gate = evaluate_director_gate(self.theme_cfg, script, check_media=False)
            self.assertTrue(gate.passed, f'{recipe} failed director gate: {gate.reasons}')

            rev = next(b for b in directed if b['story_role'] == 'revelation')
            frame = render_frame(
                theme_cfg=self.theme_cfg,
                scene_name=rev['scene'],
                pose_name=rev['pose'],
                badge_text=rev['badge_text'],
                caption_text='Two dollars per pack',
                is_speaking=True,
                frame_idx=10,
                chart=rev['chart'],
                shot_role='revelation',
                shot_time=0.8,
                visual_recipe=recipe,
            )
            self.assertEqual(frame.size, (1080, 1920))

        self.assertEqual(select_visual_recipe(_sample_script()['beats'], requested_recipe='receipt_breakdown'), 'receipt_breakdown')

    def test_github_workflow_and_locked_guardrails(self):
        wf = Path('.github/workflows/analytics_loop.yml').read_text(encoding='utf-8')
        self.assertIn("'50 1 * * *'", wf)
        self.assertIn('workflow_dispatch', wf)
        self.assertIn('analytics_loop.py', wf)
        self.assertIn('analytics_state.json', wf)
        self.assertIn('strategy_weights.json', wf)
        self.assertIn('config/learned_edit_rules.md', wf)
        self.assertIn('[skip ci]', wf)

        self.assertEqual(LOCKED_GUARDRAILS['resolution'], [1080, 1920])
        self.assertEqual(LOCKED_GUARDRAILS['palette']['canvas'], '#FAF9F5')
        self.assertEqual(LOCKED_GUARDRAILS['publishing_schedule_ist']['shorts_per_day'], 3)
        self.assertEqual(LOCKED_GUARDRAILS['publishing_schedule_ist']['longform_per_week'], 2)


if __name__ == '__main__':
    unittest.main()
