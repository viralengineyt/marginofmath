"""Tests for universal money math purity, outlier packaging lock, pinned challenges, and 3,500h YPP sprint alert."""
from __future__ import annotations

from datetime import datetime, timezone
import inspect
from pathlib import Path
import unittest

from analytics_loop import (
    evaluate_outlier_packaging_lock_and_cross_pollinate,
    route_viewer_math_questions_to_queue,
)
from engine.agents.script_agent import generate_pinned_math_challenge
from engine.agents.script_packaging_rules import (
    validate_packaging,
    validate_universal_money_math_purity,
)
from engine.agents.strategy_store import (
    consume_outlier_packaging_lock,
    default_strategy_weights,
    evaluate_ypp_readiness,
    get_active_outlier_packaging_lock,
    save_strategy_weights,
    select_thumbnail_archetype,
)
from engine.agents.video_qa_gate import run_mp4_qa_gate


class TestGrowthAndYppUpgrades(unittest.TestCase):
    def test_zero_bank_and_zero_country_rule_filter(self):
        for bad in (
            'Put $500 every month into a Roth IRA instead.',
            'Max out your 401(k) match before paying 7% debt.',
            'Open a Lifetime ISA before April.',
            'Chase Bank charges $12 a month for that account.',
            'HMRC takes 20% of the gain.',
        ):
            err = validate_universal_money_math_purity(bad)
            self.assertTrue(err, msg=f'Expected rejection for: {bad}')

        clean = (
            'Paying 7% debt beats holding 4% cash on $10,000 by $300 a year. '
            'Age 25 vs. age 35 compounding at 8% creates a $260,000 gap.'
        )
        self.assertEqual(validate_universal_money_math_purity(clean), '')
        self.assertTrue(
            validate_packaging(
                '$500 in a 401k Costs $12,000',
                'Putting $500 into a 401k changes the fee drag.',
                'Margin Rule: check the percentage fee drag first, because',
                'Putting $500 into a 401k changes the fee drag to $12,000.',
                video_format='short',
            )
        )

    def test_outlier_packaging_lock_and_cross_format_cloning(self):
        now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
        videos = [
            {
                'video_id': 'short_win_1',
                'format': 'short',
                'title': 'Why $14.99 Renewals Cost $1,800',
                'topic_pillar': 'hidden_fees',
                'publish_timestamp': '2026-12-10T10:00:00+00:00',
                'metrics': {'views': 2400, 'engagedViews': 1500, 'stayedToWatchPct': 62.5},
            },
            {
                'video_id': 'long_win_1',
                'format': 'long',
                'title': 'Why $10,000 Debt Beats 4% Cash',
                'topic_pillar': 'savings_vs_investing',
                'thumbnail_archetype': 'bold_number_prop',
                'publish_timestamp': '2026-12-10T10:00:00+00:00',
                'metrics': {'views': 1200, 'engagedViews': 900, 'averageViewPercentage': 54.0, 'thumbnailCtrPct': 6.4},
            },
        ]
        lock, cross_q, changed, obs = evaluate_outlier_packaging_lock_and_cross_pollinate(
            videos, now=now, lock_episodes=7,
        )
        self.assertTrue(changed)
        self.assertTrue(lock['active'])
        self.assertEqual(lock['thumbnail_archetype'], 'bold_number_prop')
        self.assertEqual(lock['remaining_episodes'], 7)
        self.assertTrue(any('packaging_lock' in o for o in obs))

        targets = {(c['source_video_id'], c['target_format']) for c in cross_q}
        self.assertIn(('short_win_1', 'longform'), targets)
        self.assertIn(('long_win_1', 'short'), targets)

        tmp_weights = Path('tmp/test_outlier_lock_weights.json')
        tmp_weights.parent.mkdir(parents=True, exist_ok=True)
        try:
            payload = default_strategy_weights()
            payload['outlier_packaging_lock'] = lock
            save_strategy_weights(payload, tmp_weights)

            active = get_active_outlier_packaging_lock(tmp_weights)
            self.assertIsNotNone(active)
            chosen_arch, variant = select_thumbnail_archetype(weights_path=tmp_weights, exclude_archetype='bold_number_prop')
            self.assertEqual(chosen_arch, 'bold_number_prop')
            self.assertTrue(variant.endswith('_locked'))

            after_consume = consume_outlier_packaging_lock(tmp_weights)
            self.assertEqual(after_consume['remaining_episodes'], 6)
        finally:
            tmp_weights.unlink(missing_ok=True)

    def test_pinned_math_challenge_and_viewer_question_routing(self):
        challenge = generate_pinned_math_challenge(
            {'title': 'Why 1.5% Fees Cost $185,000', 'topic_pillar': 'hidden_fees'}
        )
        self.assertIn('?', challenge)
        self.assertIn('(A)', challenge)
        self.assertIn('(B)', challenge)

        q = route_viewer_math_questions_to_queue([
            {'text': 'Great video!', 'likes': 50},
            {'text': 'What happens if the loan is 0% APR for 36 months?', 'likes': 42},
            {'text': 'How much does a 2% fee cost over 30 years?', 'likes': 19},
        ])
        self.assertEqual(len(q), 2)
        self.assertEqual(q[0]['likes'], 42)
        self.assertEqual(q[0]['source'], 'viewer_math_question')

    def test_ypp_3500_hour_sprint_alert_and_checklist(self):
        res_low = evaluate_ypp_readiness({'videos': []}, now=datetime(2026, 12, 15, tzinfo=timezone.utc))
        self.assertTrue(res_low['sprint_alert_triggered'])
        self.assertEqual(res_low['sprint_alert_threshold_hours'], 3500.0)
        self.assertEqual(res_low['sprint_alert_target_date'], '2027-01-18')
        self.assertIn('3,500.0', res_low['sprint_alert_message'])

        res_high = evaluate_ypp_readiness(
            {'videos': [{'format': 'long', 'metrics': {'estimatedMinutesWatched': 3600 * 60}}]},
            now=datetime(2027, 1, 15, tzinfo=timezone.utc),
        )
        self.assertFalse(res_high['sprint_alert_triggered'])
        self.assertTrue(Path('docs/ypp_launch_checklist.md').exists())

    def test_video_qa_gate_60fps_and_av_sync_defaults(self):
        sig = inspect.signature(run_mp4_qa_gate)
        self.assertEqual(sig.parameters['expected_fps'].default, 60.0)
        self.assertLessEqual(sig.parameters['max_av_sync_drift_sec'].default, 0.10)

    def test_pipeline_step_summary_includes_studio_comments_url_and_pinned_challenge(self):
        import json as _json
        import os
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import engine.pipeline as pipeline_mod

        with TemporaryDirectory() as tmp:
            bdir = Path(tmp) / 'bundle'
            bdir.mkdir()
            (bdir / 'video.mp4').write_bytes(b'fake-mp4')
            meta = {
                'content_mode': 'longform',
                'video_format': 'long',
                'script': {
                    'title': 'Why 1.5% Fees Cost $185,000',
                    'description': 'Fee drag math over 25 years.',
                    'topic_pillar': 'hidden_fees',
                    'pinned_math_challenge': 'Quick math check: (A) $37,500 or (B) $185,000?',
                },
                'topic': {'id': 'money-10', 'topic_pillar': 'hidden_fees'},
            }
            (bdir / 'metadata.json').write_text(_json.dumps(meta), encoding='utf-8')
            summary_file = Path(tmp) / 'step_summary.md'

            with patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary_file)}), \
                 patch.object(pipeline_mod, 'upload_video', return_value={'video_id': 'VID123', 'title': meta['script']['title']}):
                res = pipeline_mod.publish_bundle_platform(bdir, 'youtube')

            self.assertEqual(res['studio_comments_url'], 'https://studio.youtube.com/video/VID123/comments')
            self.assertIn('(A) $37,500', res['pinned_math_challenge'])
            summary_txt = summary_file.read_text(encoding='utf-8')
            self.assertIn('https://studio.youtube.com/video/VID123/comments', summary_txt)
            self.assertIn('Quick math check: (A) $37,500 or (B) $185,000?', summary_txt)


if __name__ == '__main__':
    unittest.main()
