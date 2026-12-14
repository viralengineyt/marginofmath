import json
import os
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

from engine.agents.strategy_store import record_video_upload
from engine.agents.uploader_agent import (
    build_pinned_comment_hook,
    select_companion_explainer,
    upload_video,
)
from engine.weekly_episode import (
    build_sample_longform_episode,
    plan_longform_episode,
    validate_act_transition_bridges,
    validate_longform_episode,
)


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


class TestLongformBingeAndChapterBridges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_act_transition_open_loops_required_and_wrap_up_summaries_rejected(self):
        history = [{'video_id': '8rx-tYq4nOo', 'title': 'Would You Spend $14 to Save $6 on Shipping?'}]
        plan = plan_longform_episode(history, self.theme_cfg, analytics_state={'videos': []}, tier='pilot_8_9m')
        ep = build_sample_longform_episode(plan, self.theme_cfg)
        self.assertEqual(validate_act_transition_bridges(ep['scenes']), '')
        self.assertEqual(validate_longform_episode(ep, plan, history), '')

        # Reject wrap-up summary at end of Act I
        act1_end_idx = max(i for i, s in enumerate(ep['scenes']) if s['stage'] == 'setup_and_trap')
        bad_summary_ep = json.loads(json.dumps(ep))
        bad_summary_ep['scenes'][act1_end_idx]['spoken_text'] = (
            'Paying off four thousand dollars early leaves checking at zero when emergencies happen. '
            'In summary, keeping cash feels much safer.'
        )
        err_sum = validate_longform_episode(bad_summary_ep, plan, history)
        self.assertIn('wrap-up summary', err_sum.lower())

        # Reject Act I closing sentence with no numerical curiosity gap
        bad_no_num_ep = json.loads(json.dumps(ep))
        bad_no_num_ep['scenes'][act1_end_idx]['spoken_text'] = (
            'Paying off four thousand dollars early leaves checking at zero before rent hits. '
            'Wait until you see what happens next?'
        )
        err_num = validate_longform_episode(bad_no_num_ep, plan, history)
        self.assertIn('numerical curiosity gap', err_num.lower())

        # Reject Act II closing sentence that fails to resolve in the first 10s of Act III
        act2_end_idx = max(i for i, s in enumerate(ep['scenes']) if s['stage'] == 'math_simulation')
        bad_mismatch_ep = json.loads(json.dumps(ep))
        bad_mismatch_ep['scenes'][act2_end_idx]['spoken_text'] = (
            'Rebuilding a four thousand dollar reserve at two hundred fifty dollars a month takes sixteen months. '
            'Wait—what happens when an overdraft hits ninety nine dollars next?'
        )
        err_res = validate_longform_episode(bad_mismatch_ep, plan, history)
        self.assertIn('act iii opening 10 seconds', err_res.lower())

    def test_short_to_longform_related_video_picks_highest_retention_8_9m_or_latest_fallback(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            lf_path = tmp_dir / 'longform.json'
            state_path = tmp_dir / 'analytics_state.json'

            longform_entries = [
                {
                    'video_id': 'short_3m_same',
                    'title': 'Pay Off a $4,000 4% Loan Fast?',
                    'topic_id': 'money-01',
                    'topic_pillar': 'savings_vs_investing',
                    'duration_tier': 'standard_4_5m',
                    'duration_sec': 240,
                    'publish_at': '2026-12-01T15:00:00Z',
                },
                {
                    'video_id': 'ep_8_9m_high_ret',
                    'title': 'Loan vs Cash Buffer Deep Dive',
                    'topic_id': 'money-05',
                    'topic_pillar': 'savings_vs_investing',
                    'duration_tier': 'pilot_8_9m',
                    'duration_sec': 510,
                    'publish_at': '2026-12-04T15:00:00Z',
                },
                {
                    'video_id': 'ep_8_9m_low_ret_newer',
                    'title': 'Emergency Fund vs Investing Returns',
                    'topic_id': 'money-01',
                    'topic_pillar': 'savings_vs_investing',
                    'duration_tier': 'extended_7_9m',
                    'duration_sec': 495,
                    'publish_at': '2026-12-10T15:00:00Z',
                },
                {
                    'video_id': 'ep_8_9m_other_pillar_latest',
                    'title': 'Why $14 Shipping Costs $416 a Year',
                    'topic_id': 'money-14',
                    'topic_pillar': 'hidden_fees',
                    'duration_tier': 'extended_7_9m',
                    'duration_sec': 500,
                    'publish_at': '2026-12-12T15:00:00Z',
                },
            ]
            lf_path.write_text(json.dumps(longform_entries), encoding='utf-8')

            for vid, pillar, pct, avd in (
                ('ep_8_9m_high_ret', 'savings_vs_investing', 64.5, 329.0),
                ('ep_8_9m_low_ret_newer', 'savings_vs_investing', 41.0, 203.0),
                ('ep_8_9m_other_pillar_latest', 'hidden_fees', 58.0, 290.0),
            ):
                record_video_upload(
                    video_id=vid,
                    publish_timestamp='2026-12-05T15:00:00Z',
                    video_format='long',
                    topic_pillar=pillar,
                    hook_pattern='hidden_cost_reveal',
                    visual_recipe='comparison_cards',
                    duration_sec=500.0,
                    state_path=state_path,
                )
                state = json.loads(state_path.read_text(encoding='utf-8'))
                state['videos'][-1]['metrics'] = {'averageViewPercentage': pct, 'averageViewDuration': avd}
                state_path.write_text(json.dumps(state), encoding='utf-8')

            # 1. Matching pillar prefers highest-retention 8-9m episode over newer low-retention 8-9m and 4-5m
            short_savings = {
                'title': 'Pay Off a 4% Loan or Keep $4,000 Cash?',
                'description': 'Comparing 4% car loan payoff vs cash buffer.',
                'tags': ['debt vs savings'],
                'topic_pillar': 'savings_vs_investing',
                'beats': [{'story_role': 'hook', 'spoken_text': 'Pay four percent loan or keep cash?'}],
            }
            comp = select_companion_explainer(
                short_savings,
                self.theme_cfg,
                topic={'id': 'money-01', 'topic_pillar': 'savings_vs_investing'},
                longform_path=lf_path,
                analytics_state_path=state_path,
            )
            self.assertIsNotNone(comp)
            self.assertEqual(comp['video_id'], 'ep_8_9m_high_ret')
            self.assertTrue(comp['is_8_9m'])
            self.assertEqual(comp['match_reason'], 'highest_retention_8_9m_same_pillar')

            # 2. Pillar with zero 8-9m episodes falls back to the latest 8-9m episode
            short_compounding = {
                'title': 'Starting at 25 vs 35 Compounding Math',
                'description': 'Why ten years early matters.',
                'tags': ['compound interest'],
                'topic_pillar': 'compounding',
                'beats': [{'story_role': 'hook', 'spoken_text': 'Start at twenty five or thirty five?'}],
            }
            comp_fallback = select_companion_explainer(
                short_compounding,
                self.theme_cfg,
                topic={'id': 'money-17', 'topic_pillar': 'compounding'},
                longform_path=lf_path,
                analytics_state_path=state_path,
            )
            self.assertEqual(comp_fallback['video_id'], 'ep_8_9m_other_pillar_latest')
            self.assertEqual(comp_fallback['match_reason'], 'latest_8_9m_fallback')

            # 3. Pinned comment curiosity hook is clean, non-spammy, and points to the companion deep dive
            pinned = build_pinned_comment_hook(short_savings, comp)
            self.assertIn('https://youtu.be/ep_8_9m_high_ret', pinned)
            self.assertIn('8–9 min', pinned)
            for spam in ('subscribe', 'like and', 'smash', 'comment below', 'guaranteed'):
                self.assertNotIn(spam, pinned.lower())

            # 4. upload_video wires related_video, pinned_comment, and posts via commentThreads when available
            class _FakeExec:
                def execute(self):
                    return {'id': 'cmt-1'}

            class _FakeComments:
                def __init__(self):
                    self.inserted_body = None

                def insert(self, part, body):
                    del part
                    self.inserted_body = body
                    return _FakeExec()

            class _FakeInsert:
                def next_chunk(self, num_retries=2):
                    del num_retries
                    return None, {'id': 'short-binge-1', 'status': {'privacyStatus': 'private', 'publishAt': '2026-12-14T18:00:00Z'}}

            class _FakeVideos:
                def insert(self, part, body, media_body):
                    del part, body, media_body
                    return _FakeInsert()

            class _FakeYouTube:
                def __init__(self):
                    self.videos_api = _FakeVideos()
                    self.comments_api = _FakeComments()

                def videos(self):
                    return self.videos_api

                def commentThreads(self):
                    return self.comments_api

            fake_yt = _FakeYouTube()
            vid_file = tmp_dir / 'short.mp4'
            vid_file.write_bytes(b'00')
            env = {'YOUTUBE_REFRESH_TOKEN': 'rt', 'YOUTUBE_CLIENT_ID': 'cid', 'YOUTUBE_CLIENT_SECRET': 'sec'}
            with (
                patch.dict(os.environ, env),
                patch('engine.agents.uploader_agent.build', return_value=fake_yt),
                patch('engine.agents.uploader_agent.Credentials', side_effect=lambda *a, **kw: None),
                patch('engine.agents.uploader_agent.MediaFileUpload', side_effect=lambda *a, **kw: None),
            ):
                res = upload_video(
                    vid_file,
                    short_savings,
                    self.theme_cfg,
                    video_format='short',
                    topic={'id': 'money-01', 'topic_pillar': 'savings_vs_investing'},
                    analytics_state_path=state_path,
                    longform_path=lf_path,
                )

            self.assertEqual(res['related_video'], 'ep_8_9m_high_ret')
            self.assertEqual(res['related_video_handoff']['related_video'], 'ep_8_9m_high_ret')
            self.assertTrue(res['pinned_comment_posted'])
            self.assertIn('https://youtu.be/ep_8_9m_high_ret', res['pinned_comment'])
            self.assertEqual(
                fake_yt.comments_api.inserted_body['snippet']['topLevelComment']['snippet']['textOriginal'],
                res['pinned_comment'],
            )


if __name__ == '__main__':
    unittest.main()
