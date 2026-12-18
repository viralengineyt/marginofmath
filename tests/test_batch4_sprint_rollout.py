from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch

from PIL import Image
import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

import analytics_loop
from engine.agents.critic_agent import validate_script
from engine.agents.director_gate import evaluate_director_gate
from engine.agents.strategy_store import (
    BASELINE_THUMBNAIL_CTR_PCT,
    LOCKED_GUARDRAILS,
    THUMBNAIL_ARCHETYPES,
    WEIGHT_CEILING,
    WEIGHT_FLOOR,
    evaluate_ypp_readiness,
    load_analytics_state,
    load_strategy_weights,
    record_video_upload,
    select_thumbnail_archetype,
)
from engine.agents.uploader_agent import _build_reach_metadata, upload_video
from engine.renderer.thumbnail import render_thumbnail_archetype
from engine.weekly_episode import (
    build_chapters,
    build_sample_longform_episode,
    plan_longform_episode,
    render_longform_thumbnail,
    render_sample_longform_preview,
    resolve_weekly_slot,
    validate_longform_episode,
)


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _story_arc_short_script() -> dict:
    return {
        'title': 'Pay Off a 4% Loan or Keep $4,000 Cash?',
        'description': 'Finley tests whether draining a $4,000 cash buffer to clear a 4% loan actually saves money.',
        'tags': ['debt vs savings', 'emergency fund', 'US personal finance'],
        'margin_rule': 'Margin Rule: keep your emergency cash buffer before paying off low-rate debt.',
        'story_arc': 'everyday_45_55s',
        'beats': [
            {
                'story_role': 'hook',
                'spoken_text': 'Pay four percent debt or keep cash?',
                'badge_text': 'Cash buffer vs. interest',
                'choices': ['Drain $4,000 cash', 'Keep buffer'],
                'scene': 'living_room_storm',
                'pose': 'neutral',
                'camera_motion': 'steady',
                'pause_after_sec': 0.5,
            },
            {
                'story_role': 'escalation',
                'spoken_text': (
                    'You finally saved four thousand dollars in your checking account while carrying a four percent '
                    'car loan with four thousand dollars left. Seeing that monthly payment disappear feels freeing '
                    'on payday, until the transmission light turns on next Tuesday and '
                    'leaves zero cash between your rent check and a twenty-four percent credit card.'
                ),
                'badge_text': 'One repair reverses it',
                'scene': 'living_room_storm',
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
                    'Prepaying four thousand dollars at four percent saves about one hundred sixty dollars over '
                    'a full year, while putting a two thousand dollar car repair on a twenty-four percent card '
                    'adds four hundred eighty dollars in annual interest.'
                ),
                'badge_text': 'Compare annual risk',
                'scene': 'explainer',
                'pose': 'explaining_chart_left',
                'camera_motion': 'steady',
                'pause_after_sec': 0.25,
                'chart': {
                    'side': 'left',
                    'title': 'Annual interest risk',
                    'equations': ['4% on $4,000', '24% on $2,000'],
                    'rows': [
                        {'label': 'Loan saved', 'value': '$160/yr'},
                        {'label': 'Card cost', 'value': '$480/yr'},
                    ],
                },
            },
            {
                'story_role': 'payoff',
                'spoken_text': (
                    'Your cash buffer wins: one emergency on the card costs three times what early payoff saves.'
                ),
                'badge_text': 'Liquidity wins',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
            },
        ],
    }


class TestBatch4SprintRollout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_everyday_45_55s_story_arc_short_validation_and_director_gate(self):
        script = _story_arc_short_script()
        words = sum(len(b['spoken_text'].split()) for b in script['beats'])
        self.assertTrue(100 <= words <= 120, f'Expected 100-120 words, got {words}')
        self.assertEqual(validate_script(self.theme_cfg['script'], script, story_mode=True), '')
        self.assertTrue(evaluate_director_gate(self.theme_cfg, script, check_media=False).passed)

        # Story-driven 45-55s Short without `choices` and without a mandatory 2-4 word `badge_text` passes cleanly
        no_choices_story = _story_arc_short_script()
        no_choices_story['beats'][0].pop('choices', None)
        no_choices_story['beats'][0]['badge_text'] = ''
        no_choices_story['beats'][0]['spoken_text'] = 'Paying off a four percent car loan can leave you cash broke.'
        self.assertEqual(validate_script(self.theme_cfg['script'], no_choices_story, story_mode=True), '')
        self.assertTrue(evaluate_director_gate(self.theme_cfg, no_choices_story, check_media=False).passed)

        # Story Short with 5-word badge (<=34 chars) and up-to-30-char choices passes cleanly
        flex_story = _story_arc_short_script()
        flex_story['beats'][0]['badge_text'] = 'Cash buffer vs. four percent'
        flex_story['beats'][0]['choices'] = ['Pay $4,000 car loan early', 'Keep $4,000 emergency cash']
        self.assertEqual(validate_script(self.theme_cfg['script'], flex_story, story_mode=True), '')
        self.assertTrue(evaluate_director_gate(self.theme_cfg, flex_story, check_media=False).passed)

        # Anti-clutter / anti-overlap guardrails still reject oversized badges, >30-char choices, and missing opening stake
        oversized_badge = _story_arc_short_script()
        oversized_badge['beats'][0]['badge_text'] = 'This opening badge is far too long for safe header width'
        self.assertIn('34 characters', validate_script(self.theme_cfg['script'], oversized_badge, story_mode=True))

        oversized_choice = _story_arc_short_script()
        oversized_choice['beats'][0]['choices'] = ['This option label exceeds thirty characters limit', 'Keep buffer']
        self.assertIn('30 characters', validate_script(self.theme_cfg['script'], oversized_choice, story_mode=True))

        # Too-short story-arc script is rejected when story_mode=True
        short_copy = _story_arc_short_script()
        short_copy['beats'][1]['spoken_text'] = 'You owe four thousand dollars at four percent interest and want it gone.'
        for beat in short_copy['beats'][2:]:
            if beat.get('spoken_text'):
                beat['spoken_text'] = 'Keep the buffer.'
        err = validate_script(self.theme_cfg['script'], short_copy, story_mode=True)
        self.assertIn('30–40s', err)

    def test_longform_3_act_case_study_chapters_thumbnail_and_cadence_slots(self):
        history = [{'video_id': '8rx-tYq4nOo', 'title': 'Would You Spend $14 to Save $6 on Shipping?'}]
        plan = plan_longform_episode(history, self.theme_cfg)
        self.assertEqual(len(plan['acts']), 3)
        self.assertTrue(plan['acts'][0].startswith('Act I'))
        self.assertTrue(plan['acts'][1].startswith('Act II'))
        self.assertTrue(plan['acts'][2].startswith('Act III'))

        # Verify 3-act stage aliases validate cleanly alongside thumbnail_text
        scenes = []
        act_stages = ['act_1_setup_and_temptation', 'act_2_hidden_math_and_turning_point', 'act_3_decision_rule_and_edge_cases']
        words_pool = ['budget', 'commute', 'deposit', 'earning', 'grocery', 'housing', 'interest', 'payment', 'receipt', 'savings']
        for i in range(18):
            st = act_stages[i // 6]
            base = f'Scene {i + 1} tests {30 + i * 3} dollars at {4 + i % 5} percent across {i + 2} months.'
            pad = ' '.join(f'{words_pool[(i + k) % len(words_pool)]}{i}_{k}' for k in range(52))
            scenes.append({
                'stage': st,
                'heading': f'Step {i + 1} Check',
                'evidence': f'${30 + i * 3} vs ${20 + i * 2}',
                'spoken_text': f'{base} {pad}',
            })
        scenes[0]['spoken_text'] = 'Paying off $30 debt or keeping $20 cash buffer changes the whole year. ' + scenes[0]['spoken_text']
        scenes[5]['spoken_text'] += ' Wait—does that 45 dollar gap jump to 48 dollars next?'
        scenes[11]['spoken_text'] += ' Next, does 63 dollars jump to 66 dollars in the edge-case test?'
        scenes[-1]['spoken_text'] += ' Keep your emergency buffer first.'
        episode = {
            'title': 'Pay Off a $30 Debt or Keep $20 Cash Buffer?',
            'thumbnail_text': '$30 DEBT vs $20 CASH',
            'description': 'Finley walks through three acts of everyday household cash-buffer math.',
            'tags': ['debt vs cash', 'emergency fund', 'personal finance'],
            'stages': plan['acts'],
            'scenes': scenes,
        }
        self.assertEqual(validate_longform_episode(episode, plan, history), '')

        # Chapter timestamps start at 0:00 and mark Act I, II, III
        chapters = build_chapters(scenes, [27.0] * len(scenes))
        self.assertEqual(len(chapters), 3)
        self.assertEqual(chapters[0]['timestamp'], '0:00')
        self.assertIn('Act I', chapters[0]['label'])
        self.assertIn('Act II', chapters[1]['label'])
        self.assertIn('Act III', chapters[2]['label'])

        episode['chapters'] = chapters
        _, long_desc, _ = _build_reach_metadata(episode, self.theme_cfg, video_format='long')
        self.assertIn('Chapters:', long_desc)
        self.assertIn('0:00 Act I', long_desc)
        self.assertNotIn('#shorts', long_desc.lower())

        # Render 1280x720 thumbnail cleanly
        with TemporaryDirectory() as tmp:
            thumb_path = render_longform_thumbnail(episode, self.theme_cfg, Path(tmp) / 'thumb.png')
            self.assertTrue(thumb_path.exists())
            with Image.open(thumb_path) as im:
                self.assertEqual(im.size, (1280, 720))

        # Cadence slot resolution preserves Wed/Sat and supports optional 3rd bonus slot
        wed = datetime(2026, 12, 9, 15, 17, tzinfo=timezone.utc)
        sat = datetime(2026, 12, 12, 15, 17, tzinfo=timezone.utc)
        mon = datetime(2026, 12, 14, 15, 17, tzinfo=timezone.utc)
        self.assertEqual(resolve_weekly_slot(wed), 'midweek')
        self.assertEqual(resolve_weekly_slot(sat), 'weekend')
        self.assertEqual(resolve_weekly_slot(mon, enable_third_slot=True), 'bonus')
        self.assertEqual(resolve_weekly_slot(mon, explicit_slot='bonus'), 'bonus')

    def test_longform_thumbnail_upload_and_short_related_video_handoff(self):
        class _FakeExec:
            def execute(self):
                return {'items': []}

        class _FakeThumbnails:
            def __init__(self):
                self.called_video_id = None

            def set(self, videoId, media_body):
                self.called_video_id = videoId
                return _FakeExec()

        class _FakeInsert:
            def next_chunk(self, num_retries=2):
                return None, {'id': 'long-vid-42', 'status': {'privacyStatus': 'private', 'publishAt': '2026-12-09T15:17:00Z'}}

        class _FakeVideos:
            def insert(self, part, body, media_body):
                return _FakeInsert()

        class _FakeYouTube:
            def __init__(self):
                self.videos_api = _FakeVideos()
                self.thumbs_api = _FakeThumbnails()

            def videos(self):
                return self.videos_api

            def thumbnails(self):
                return self.thumbs_api

        fake_yt = _FakeYouTube()
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            vid = tmp_dir / 'long.mp4'
            vid.write_bytes(b'00')
            thumb = tmp_dir / 'thumb.png'
            thumb.write_bytes(b'PNG')
            state_path = tmp_dir / 'analytics_state.json'
            lf_path = tmp_dir / 'longform.json'
            lf_path.write_text('[]', encoding='utf-8')
            ep = {
                'title': 'Pay Off a $30 Debt or Keep $20 Cash Buffer?',
                'description': 'Three-act household math case study.',
                'tags': ['debt vs cash'],
                'chapters': [{'timestamp': '0:00', 'label': 'Act I: Setup & Temptation'}],
                'scenes': [{'spoken_text': 'Thirty dollars vs twenty dollars.'}],
            }
            env = {'YOUTUBE_REFRESH_TOKEN': 'rt', 'YOUTUBE_CLIENT_ID': 'cid', 'YOUTUBE_CLIENT_SECRET': 'sec'}
            with (
                patch.dict(os.environ, env),
                patch('engine.agents.uploader_agent.build', return_value=fake_yt),
                patch('engine.agents.uploader_agent.Credentials', side_effect=lambda *a, **kw: None),
                patch('engine.agents.uploader_agent.MediaFileUpload', side_effect=lambda *a, **kw: None),
            ):
                res = upload_video(
                    vid, ep, self.theme_cfg, video_format='long',
                    analytics_state_path=state_path, longform_path=lf_path, thumbnail_path=thumb,
                )
            self.assertTrue(res['thumbnail_uploaded'])
            self.assertEqual(fake_yt.thumbs_api.called_video_id, 'long-vid-42')

    def test_watch_hour_sprint_excludes_shorts_and_checks_ypp_readiness(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_path = tmp_dir / 'analytics_state.json'
            weights_path = tmp_dir / 'strategy_weights.json'
            rules_path = tmp_dir / 'learned_edit_rules.md'
            rules_path.write_text('# Rules\n\n## Active Rules\n', encoding='utf-8')
            weights_path.write_text(Path('strategy_weights.json').read_text(encoding='utf-8'), encoding='utf-8')

            now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
            record_video_upload(
                video_id='s1', publish_timestamp=(now - timedelta(days=3)).isoformat(),
                video_format='short', topic_pillar='savings_vs_investing',
                hook_pattern='binary_choice_question', visual_recipe='comparison_cards',
                duration_sec=50.0, state_path=state_path,
            )
            record_video_upload(
                video_id='l1', publish_timestamp=(now - timedelta(days=3)).isoformat(),
                video_format='long', topic_pillar='savings_vs_investing',
                hook_pattern='hidden_cost_reveal', visual_recipe='comparison_cards',
                duration_sec=490.0, state_path=state_path,
            )
            csv_path = tmp_dir / 'report.csv'
            csv_path.write_text(
                'Content,Video title,Views,Engaged views,Stayed to watch (%),Average view duration,Average percentage viewed,Watch time (hours),Subscribers\n'
                's1,Short One,10000,7500,75.0,0:42,84.0,116.7,15\n'
                'l1,Long One,1200,1200,,5:00,61.2,100.0,18\n',
                encoding='utf-8',
            )
            summary = analytics_loop.run_analytics_loop(
                dry_run=False, state_path=state_path, weights_path=weights_path,
                rules_path=rules_path, csv_path=csv_path, now=now,
            )
            # Only long-form's 100.0 watch hours count toward the 4,000-hour YPP target (Shorts Feed 116.7h excluded).
            self.assertAlmostEqual(summary['longform_baseline']['qualified_longform_watch_hours'], 100.0, places=1)
            self.assertAlmostEqual(summary['ypp_readiness']['qualified_longform_watch_hours'], 100.0, places=1)
            self.assertEqual(summary['ypp_readiness']['remaining_watch_hours'], 3900.0)
            self.assertFalse(summary['ypp_readiness']['shorts_feed_counts_for_watch_hours'])
            self.assertIn('Earn tab', summary['ypp_readiness']['two_step_verification_studio_earn_tab'])

            weights_saved = load_strategy_weights(weights_path)
            self.assertEqual(weights_saved['ypp_readiness']['target_monetization_date'], '2027-02-01')
            self.assertAlmostEqual(weights_saved['ypp_readiness']['qualified_longform_watch_hours'], 100.0, places=1)

        # Verify repo config/learned_edit_rules.md, strategy_weights.json, GEMINI.md, and workflows
        rules_md = Path('config/learned_edit_rules.md').read_text(encoding='utf-8')
        self.assertIn('Batch 4', rules_md)
        self.assertIn('2-Step Verification', rules_md)
        self.assertIn('4,000', rules_md)

        gemini_md = Path('GEMINI.md').read_text(encoding='utf-8')
        self.assertLessEqual(len(gemini_md.splitlines()), 35)
        self.assertNotIn('2026-12-07', gemini_md)

        ypp_now = evaluate_ypp_readiness({'videos': []})
        self.assertTrue(ypp_now['originality_non_repetitive_hygiene']['passed'])
        self.assertEqual(LOCKED_GUARDRAILS['resolution'], [1080, 1920])

    def test_sample_longform_episodes_honor_conditional_tiers_and_cli_runner(self):
        history = [{'video_id': '8rx-tYq4nOo', 'title': 'Would You Spend $14 to Save $6 on Shipping?'}]
        pilot_plan = plan_longform_episode(history, self.theme_cfg, analytics_state={'videos': []})
        pilot_ep = build_sample_longform_episode(pilot_plan, self.theme_cfg)
        self.assertEqual(pilot_ep['duration_tier'], 'pilot_8_9m')
        self.assertGreaterEqual(len(pilot_ep['scenes']), 20)
        self.assertEqual(validate_longform_episode(pilot_ep, pilot_plan, history), '')

        # Post-pilot auto default selects extended_7_9m for everyday 3-stage stories, falling back only when <3 stages.
        post_pilot = history + [{'video_id': 'p1', 'pilot_id': pilot_plan['pilot_id'], 'is_pilot_8_9m': True}]
        auto_ext_plan = plan_longform_episode(post_pilot, self.theme_cfg, analytics_state={'videos': []})
        self.assertEqual(auto_ext_plan['duration_tier'], 'extended_7_9m')
        self.assertEqual(auto_ext_plan['duration_sec'], [420, 540])
        ext_ep = build_sample_longform_episode(auto_ext_plan, self.theme_cfg)
        self.assertEqual(validate_longform_episode(ext_ep, auto_ext_plan, history), '')

        std_plan = plan_longform_episode(
            post_pilot,
            self.theme_cfg,
            analytics_state={'videos': [{'video_id': 'p1', 'metrics': {'averageViewDuration': 290.0}}]},
            topic_candidate={'id': 'shipping-threshold', 'idea': 'Spend $14 to Save $6 on Shipping', 'depth_stages': 2},
        )
        std_ep = build_sample_longform_episode(std_plan, self.theme_cfg)
        self.assertEqual(std_ep['duration_tier'], 'standard_4_5m')
        self.assertEqual(validate_longform_episode(std_ep, std_plan, history), '')

        with TemporaryDirectory() as tmp:
            out_mp4 = Path(tmp) / 'longform-preview.mp4'
            out_thumb = Path(tmp) / 'longform-thumb.png'
            with (
                patch('engine.weekly_episode.render') as mock_render,
                patch('engine.weekly_episode.HISTORY', Path(tmp) / 'empty_longform.json'),
            ):
                def _fake_render(ep, cfg, models, work, output, pilot, **kwargs):
                    ep['chapters'] = [{'start_sec': 0.0, 'timestamp': '0:00', 'label': 'Act I'}]
                    output.write_bytes(b'MP4')
                mock_render.side_effect = _fake_render
                res = render_sample_longform_preview(
                    self.theme_cfg, out_mp4, tier='auto', thumbnail_path=out_thumb,
                )
            self.assertEqual(res['duration_tier'], 'pilot_8_9m')
            self.assertTrue(out_mp4.exists())
            self.assertTrue(out_thumb.exists())

        # main.py forwards --tier to engine.weekly_episode for non-sample --longform runs.
        import main as root_main
        with patch('engine.weekly_episode.main') as mock_weekly_main, patch.object(
            sys, 'argv', ['main.py', '--longform', '--tier', 'extended_7_9m', '--palette', 'warm_ivory', '--preview', 'tmp/test.mp4'],
        ):
            def _capture_argv():
                self.assertIn('--tier', sys.argv)
                self.assertIn('extended_7_9m', sys.argv)
                self.assertIn('--palette', sys.argv)
                self.assertIn('warm_ivory', sys.argv)
            mock_weekly_main.side_effect = _capture_argv
            root_main.main()
            mock_weekly_main.assert_called_once()

    def test_clutter_free_warm_ivory_landscape_frames_and_story_closing(self):
        from PIL import ImageDraw
        from engine.renderer.closing import closing_line
        from engine.weekly_episode import (
            _draw_dynamic_stage,
            _draw_landscape_caption,
            _draw_landscape_story_backdrop,
        )

        bg = _draw_landscape_story_backdrop(self.theme_cfg, 'setup_and_trap')
        self.assertEqual(bg.size, (1920, 1080))
        # Top-left background is Warm Editorial Ivory (#FAF9F5), never dark slate #16202A.
        tl = bg.getpixel((20, 20))
        self.assertGreater(tl[0], 240)
        self.assertGreater(tl[1], 240)
        self.assertGreater(tl[2], 230)

        # Render both a vs comparison scene and a single-evidence scene cleanly with gold 2-3 word captions.
        draw = ImageDraw.Draw(bg)
        _draw_dynamic_stage(
            draw, self.theme_cfg, 0, 21, 0, 4, 0.5,
            {'stage': 'setup_and_trap', 'heading': 'Four Thousand Cash Dilemma', 'evidence': '$4,000 at 4% vs Cash'},
            scene_t=0.5,
        )
        _draw_landscape_caption(
            draw,
            self.theme_cfg,
            {
                'text': 'thousand dollars in',
                'words': [
                    {'word': 'thousand', 'start': 0.0, 'end': 0.25},
                    {'word': 'dollars', 'start': 0.25, 'end': 0.50},
                    {'word': 'in', 'start': 0.50, 'end': 0.75},
                ],
            },
            0.10,
        )
        # Top-right corner remains completely free of ACT/BEAT HUD tags/bars.
        top_right = bg.crop((1520, 30, 1890, 145))
        for r, g, b in (top_right.get_flattened_data() if hasattr(top_right, 'get_flattened_data') else top_right.getdata()):
            self.assertGreater(r, 230)
            self.assertGreater(g, 230)

        # Story-matched closing line for the sample loan-vs-cash episode picks the cash buffer question.
        history = [{'video_id': '8rx-tYq4nOo', 'title': 'Would You Spend $14 to Save $6 on Shipping?'}]
        plan = plan_longform_episode(history, self.theme_cfg, analytics_state={'videos': []})
        ep = build_sample_longform_episode(plan, self.theme_cfg)
        cl = closing_line(self.theme_cfg['outro'], ' '.join(s['spoken_text'] for s in ep['scenes']), script_data=ep)
        self.assertIn('cash buffer', cl.lower())

    def test_signature_thumbnail_archetypes_safe_zones_and_ctr_loop(self):
        self.assertEqual(
            THUMBNAIL_ARCHETYPES,
            ('split_contrast', 'bold_number_prop', 'triptych_arc', 'diegetic_meter'),
        )
        episode = {
            'title': 'Pay Off a $4,000 4% Loan or Keep Your Cash Buffer?',
            'thumbnail_text': '$4K LOAN vs BUFFER',
            'scenes': [{'evidence': '$4,000 at 4% vs Cash'}],
        }
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for arch in THUMBNAIL_ARCHETYPES:
                out_png = tmp_dir / f'{arch}.png'
                meta = render_thumbnail_archetype(episode, self.theme_cfg, out_png, archetype=arch)
                self.assertTrue(out_png.exists())
                with Image.open(out_png) as im:
                    self.assertEqual(im.size, (1280, 720))
                self.assertTrue(2 <= meta['word_count'] <= 4, f'{arch} word count {meta["word_count"]} out of 2-4 range')
                self.assertFalse(meta.get('repeats_title'))
                self.assertEqual(meta['geometry_issues'], [], f'{arch} geometry issues: {meta["geometry_issues"]}')

            # Title-repeat fallback distills to evidence tokens rather than echoing full title
            repeat_meta = render_thumbnail_archetype(
                {'title': 'Pay Off a $4,000 4% Loan?', 'thumbnail_text': 'Pay Off a $4,000 4% Loan?', 'scenes': [{'evidence': '$4,000 vs $160'}]},
                self.theme_cfg,
                tmp_dir / 'repeat_guard.png',
                archetype='bold_number_prop',
            )
            self.assertFalse(repeat_meta.get('repeats_title'))
            self.assertEqual(repeat_meta['geometry_issues'], [])

            # Variant selector respects exploration floor and avoids immediate consecutive repeats.
            weights_path = tmp_dir / 'strategy_weights.json'
            weights_path.write_text(Path('strategy_weights.json').read_text(encoding='utf-8'), encoding='utf-8')
            for _ in range(8):
                chosen, variant = select_thumbnail_archetype(weights_path=weights_path, exclude_archetype='split_contrast')
                self.assertNotEqual(chosen, 'split_contrast')
                self.assertTrue(variant.startswith(chosen))

            # CTR learning loop updates bounded thumbnail_archetype weights vs 1.49% baseline.
            state_path = tmp_dir / 'analytics_state.json'
            rules_path = tmp_dir / 'learned_edit_rules.md'
            rules_path.write_text('# Rules\n\n## Active Rules\n', encoding='utf-8')
            now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)

            for vid, arch in (
                ('lf_win1', 'split_contrast'),
                ('lf_win2', 'split_contrast'),
                ('lf_low1', 'triptych_arc'),
            ):
                record_video_upload(
                    video_id=vid,
                    publish_timestamp=(now - timedelta(days=3)).isoformat(),
                    video_format='long',
                    topic_pillar='savings_vs_investing',
                    hook_pattern='hidden_cost_reveal',
                    visual_recipe='comparison_cards',
                    duration_sec=500.0,
                    thumbnail_archetype=arch,
                    thumbnail_variant=f'{arch}_v1',
                    state_path=state_path,
                )

            csv_path = tmp_dir / 'thumb_report.csv'
            csv_path.write_text(
                'Content,Video title,Views,Impressions,Impressions click-through rate (%),Average view duration,Average percentage viewed,Watch time (hours),Subscribers\n'
                'lf_win1,Loan Win 1,900,400,3.10,5:10,62.0,77.5,14\n'
                'lf_win2,Loan Win 2,820,350,2.85,5:02,60.0,68.8,12\n'
                'lf_low1,Loan Low 1,320,450,0.72,4:15,51.0,22.7,3\n',
                encoding='utf-8',
            )
            summary = analytics_loop.run_analytics_loop(
                dry_run=False, state_path=state_path, weights_path=weights_path,
                rules_path=rules_path, csv_path=csv_path, now=now,
            )
            self.assertTrue(summary['weights_shifted'])
            self.assertEqual(summary['thumbnail_ctr']['baseline_ctr_pct'], BASELINE_THUMBNAIL_CTR_PCT)
            t_weights = summary['weights']['thumbnail_archetype']
            self.assertGreater(t_weights['split_contrast'], t_weights['triptych_arc'])
            for val in t_weights.values():
                self.assertGreaterEqual(val, WEIGHT_FLOOR)
                self.assertLessEqual(val, WEIGHT_CEILING)

            saved_state = load_analytics_state(state_path)
            self.assertEqual(saved_state['videos'][0]['thumbnail_archetype'], 'split_contrast')
            rules_txt = rules_path.read_text(encoding='utf-8')
            self.assertIn('thumbnail_archetype:split_contrast', rules_txt)


if __name__ == '__main__':
    unittest.main()
