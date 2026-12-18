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

from engine.agents.critic_agent import validate_script
from engine.agents.director_gate import evaluate_director_gate
from engine.agents.strategy_store import TOPIC_PILLARS, infer_topic_pillar, load_analytics_state
from engine.agents.topic_agent import pick_topic
from engine.agents.uploader_agent import _build_reach_metadata, select_companion_explainer, upload_video
from engine.renderer.closing import closing_line


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _load_models_cfg() -> dict:
    return yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))


def _short_script(
    *,
    title: str = 'Hidden Checkout Fee: Pay $6 or Spend $14?',
    description: str = 'Finley compares a $6 delivery fee against adding a $14 item for free shipping. The total jumps by $8.',
    tags: list[str] | None = None,
    margin_rule: str | None = 'Margin Rule: never spend fourteen dollars to dodge a six-dollar fee.',
    payoff_text: str = 'Unless you already needed that item this week, chasing free shipping costs eight dollars extra.',
) -> dict:
    data = {
        'title': title,
        'description': description,
        'tags': tags or ['checkout fees', 'free shipping', 'US personal finance'],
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
                'spoken_text': 'Your online basket sits at thirty dollars and standard shipping is six dollars, so adding a fourteen dollar soap bottle waives the fee and feels like a smart win right away.',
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
                'spoken_text': 'Paying standard shipping totals thirty six dollars out of pocket, while chasing free shipping pushes your real checkout total up to forty four dollars right now.',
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
                'spoken_text': payoff_text,
                'badge_text': '$8 difference',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
            },
        ],
    }
    if margin_rule is not None:
        data['margin_rule'] = margin_rule
    return data


class TestBatch2ConversionAndFunnel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()
        cls.models_cfg = _load_models_cfg()

    def test_short_closing_lands_margin_rule_never_passive_question(self):
        outro_cfg = self.theme_cfg['outro']
        script = _short_script()
        explicit = closing_line(outro_cfg, 'Your shipping total is forty four dollars.', video_format='short', script_data=script)
        self.assertTrue(explicit.startswith('Margin Rule:'))
        self.assertFalse(explicit.endswith('?'))

        # Keyword fallback when script_data has no margin_rule still lands a crisp Margin Rule statement
        no_rule_script = _short_script(margin_rule=None)
        matched = closing_line(outro_cfg, 'Four hundred grams costs two fifty per hundred grams.', video_format='short', script_data=no_rule_script)
        self.assertTrue(matched.startswith('Margin Rule:'))
        self.assertFalse(matched.endswith('?'))
        self.assertNotIn('subscribe', matched.lower())

        # Long-form format still preserves binary-choice question ending
        long_q = closing_line(outro_cfg, 'Your shipping total is forty four dollars.', video_format='long')
        self.assertTrue(long_q.endswith('?'))

    def test_passive_question_endings_and_bad_margin_rule_rejected_for_shorts(self):
        cfg = self.theme_cfg['script']
        bad_payoff = _short_script(payoff_text='So which option would you pick at checkout?')
        err = validate_script(cfg, bad_payoff)
        self.assertIn('Margin Rule', err)

        bad_rule = _short_script(margin_rule='Do you pay the fee or add the soap?')
        err2 = validate_script(cfg, bad_rule)
        self.assertIn('Margin Rule', err2)

        sub_rule = _short_script(margin_rule='Margin Rule: subscribe for more daily math.')
        err3 = validate_script(cfg, sub_rule)
        self.assertIn('subscribe', err3.lower())

        good = _short_script()
        self.assertEqual(validate_script(cfg, good), '')
        self.assertTrue(evaluate_director_gate(self.theme_cfg, good, check_media=False).passed)

    def test_topic_variety_covers_all_six_pillars_and_blocks_back_to_back_angles(self):
        catalog = json.loads(Path(self.theme_cfg['topic']['catalog_path']).read_text(encoding='utf-8'))
        catalog_map = {row['id']: row for row in catalog}
        story_ids = self.theme_cfg['topic']['story_topics']
        self.assertTrue(set(story_ids).issubset(catalog_map.keys()))

        pillars = {
            infer_topic_pillar(tid, catalog_map[tid]['bucket'], catalog_map[tid]['idea'])
            for tid in story_ids
        }
        self.assertEqual(pillars, set(TOPIC_PILLARS))

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            history_path = tmp_dir / 'history.json'
            recent_path = tmp_dir / 'recent_scripts.json'
            # Simulate all story_topics already appearing in history, with last video in hidden_fees
            history = [
                {
                    'video_id': f'v{i}',
                    'topic_id': tid,
                    'bucket': catalog_map[tid]['bucket'],
                    'opening_scene': catalog_map[tid]['opening_scene'],
                    'title': catalog_map[tid]['idea'],
                }
                for i, tid in enumerate(story_ids)
            ]
            # Put a hidden_fees topic last
            history.append({
                'video_id': 'v-last',
                'topic_id': 'shipping-threshold',
                'bucket': catalog_map['shipping-threshold']['bucket'],
                'opening_scene': 'checkout_counter',
                'title': 'The Shipping Threshold Trap',
            })
            history_path.write_text(json.dumps(history), encoding='utf-8')
            recent_path.write_text(json.dumps([
                {'topic_id': 'shipping-threshold', 'title': 'The Shipping Threshold Trap', 'closing_line': 'Margin Rule: never spend extra dollars just to dodge a smaller fee.'}
            ]), encoding='utf-8')

            with patch('engine.agents.topic_agent.generate_json', return_value={
                'title': 'Why Idle Cash Quietly Loses Value',
                'contrarian_objection': 'Keep ten thousand cash or beat inflation?',
                'scenario': 'Ten thousand sitting at zero percent while prices rise four percent',
                'math_insight': '$400 purchasing power lost in year one',
            }):
                picked = pick_topic(
                    self.theme_cfg,
                    self.models_cfg,
                    history_path,
                    recent_scripts_path=recent_path,
                )
            self.assertNotEqual(picked['id'], 'shipping-threshold')
            self.assertNotEqual(picked['topic_pillar'], 'hidden_fees')
            self.assertTrue(picked.get('blocked_closings'))

    def test_companion_explainer_pairing_and_varied_us_uk_metadata(self):
        with TemporaryDirectory() as tmp:
            longform_path = Path(tmp) / 'longform.json'
            longform_path.write_text(json.dumps([
                {
                    'video_id': '8rx-tYq4nOo',
                    'title': 'Would You Spend $14 to Save $6 on Shipping?',
                    'topic_pillar': 'hidden_fees',
                },
                {
                    'video_id': 'cmp-1234567',
                    'title': 'How 7% Compounding Changes $200 a Month',
                    'topic_pillar': 'compounding',
                },
            ]), encoding='utf-8')

            shipping_short = _short_script()
            pair_ship = select_companion_explainer(
                shipping_short,
                self.theme_cfg,
                topic={'id': 'shipping-threshold', 'bucket': 'Pricing & Discount Illusions', 'topic_pillar': 'hidden_fees'},
                longform_path=longform_path,
            )
            self.assertIsNotNone(pair_ship)
            self.assertEqual(pair_ship['video_id'], '8rx-tYq4nOo')
            self.assertEqual(pair_ship['url'], 'https://youtu.be/8rx-tYq4nOo')

            comp_short = _short_script(
                title='Why Starting at 25 Beats Waiting Until 35',
                description='Finley compares $200 a month at 7% compounding from age 25 versus age 35.',
                tags=['compound interest', 'retirement math', 'UK personal finance'],
                margin_rule='Margin Rule: time in compounding beats bigger late deposits.',
            )
            pair_comp = select_companion_explainer(
                comp_short,
                self.theme_cfg,
                topic={'id': 'money-17', 'bucket': 'Compounding, Cash & Time Math', 'topic_pillar': 'compounding'},
                longform_path=longform_path,
            )
            self.assertIsNotNone(pair_comp)
            self.assertEqual(pair_comp['video_id'], 'cmp-1234567')

            _, desc1, tags1 = _build_reach_metadata(
                shipping_short,
                self.theme_cfg,
                video_format='short',
                topic={'id': 'shipping-threshold', 'topic_pillar': 'hidden_fees'},
                longform_path=longform_path,
            )
            _, desc2, tags2 = _build_reach_metadata(
                comp_short,
                self.theme_cfg,
                video_format='short',
                topic={'id': 'money-17', 'topic_pillar': 'compounding'},
                longform_path=longform_path,
            )

            self.assertNotIn('https://youtu.be/', desc1)
            self.assertNotIn('https://youtu.be/', desc2)
            self.assertNotIn('full full', desc1.casefold())
            self.assertNotIn('full full', desc2.casefold())
            self.assertIn('Would You Spend $14 to Save $6 on Shipping?', desc1)
            self.assertIn('on our channel', desc1)
            self.assertIn('How 7% Compounding Changes $200 a Month', desc2)
            self.assertIn('#Shorts', desc1)
            self.assertNotEqual(desc1.splitlines()[-1], desc2.splitlines()[-1])
            self.assertNotEqual(tags1, tags2)
            self.assertTrue(any('personal finance' in t.lower() for t in tags1))
            self.assertTrue(any('personal finance' in t.lower() for t in tags2))

            # Long-form upload omits #Shorts and does not attach a Short companion line
            _, long_desc, _ = _build_reach_metadata(
                {'title': 'Weekly Breakdown', 'description': 'Full three minute receipt breakdown.', 'tags': ['money math'], 'scenes': [{'spoken_text': 'hi'}]},
                self.theme_cfg,
                video_format='long',
                longform_path=longform_path,
            )
            self.assertNotIn('#shorts', long_desc.lower())
            self.assertIn('Watch the previous episode: https://youtu.be/', long_desc)

    def test_upload_video_wires_companion_explainer_into_result_and_state(self):
        class _FakeInsert:
            def next_chunk(self, num_retries=2):
                return None, {'id': 'short-vid-99', 'status': {'privacyStatus': 'private', 'publishAt': '2026-12-07T18:00:00Z'}}

        class _FakeVideos:
            def __init__(self):
                self.captured_body = None

            def insert(self, part, body, media_body):
                self.captured_body = body
                return _FakeInsert()

        class _FakeYouTube:
            def __init__(self):
                self.videos_api = _FakeVideos()

            def videos(self):
                return self.videos_api

        fake_yt = _FakeYouTube()
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            vid_file = tmp_dir / 'short.mp4'
            vid_file.write_bytes(b'00')
            longform_path = tmp_dir / 'longform.json'
            longform_path.write_text(json.dumps([
                {'video_id': '8rx-tYq4nOo', 'title': 'Would You Spend $14 to Save $6 on Shipping?'}
            ]), encoding='utf-8')
            state_path = tmp_dir / 'analytics_state.json'

            env = {
                'YOUTUBE_REFRESH_TOKEN': 'rt',
                'YOUTUBE_CLIENT_ID': 'cid',
                'YOUTUBE_CLIENT_SECRET': 'sec',
            }
            step_summary_file = tmp_dir / 'step_summary.md'
            env['GITHUB_STEP_SUMMARY'] = str(step_summary_file)
            with (
                patch.dict(os.environ, env),
                patch('engine.agents.uploader_agent.build', return_value=fake_yt),
                patch('engine.agents.uploader_agent.Credentials', side_effect=lambda *a, **kw: None),
                patch('engine.agents.uploader_agent.MediaFileUpload', side_effect=lambda *a, **kw: None),
            ):
                res = upload_video(
                    vid_file,
                    _short_script(),
                    self.theme_cfg,
                    video_format='short',
                    topic={'id': 'shipping-threshold', 'bucket': 'Pricing & Discount Illusions'},
                    analytics_state_path=state_path,
                    longform_path=longform_path,
                )

            self.assertEqual(res['video_id'], 'short-vid-99')
            self.assertEqual(res['companion_explainer']['video_id'], '8rx-tYq4nOo')
            short_desc = fake_yt.videos_api.captured_body['snippet']['description']
            self.assertNotIn('https://youtu.be/', short_desc)
            self.assertNotIn('full full', short_desc.casefold())
            self.assertIn('Would You Spend $14 to Save $6 on Shipping?', short_desc)
            summary_txt = step_summary_file.read_text(encoding='utf-8')
            self.assertIn('https://studio.youtube.com/video/short-vid-99/edit', summary_txt)
            self.assertIn('Would You Spend $14 to Save $6 on Shipping?', summary_txt)

            saved = load_analytics_state(state_path)
            self.assertEqual(saved['videos'][0]['companion_video_id'], '8rx-tYq4nOo')


if __name__ == '__main__':
    unittest.main()
