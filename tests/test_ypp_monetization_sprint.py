from datetime import datetime, timedelta, timezone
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

import analytics_loop
from engine.agents.critic_agent import validate_script
from engine.agents.director_gate import (
    check_spoken_commentary_density,
    evaluate_director_gate,
)
from engine.agents.script_agent import write_script
from engine.agents.script_memory import (
    extract_visual_fingerprint,
    load_recent_scripts,
    record_recent_script,
)
from engine.agents.script_packaging_rules import (
    has_uk_only_currency,
    validate_longform_title,
    validate_packaging,
    validate_pre_publish_gate,
)
from engine.agents.strategy_store import load_strategy_weights, record_video_upload
from engine.agents.topic_agent import pick_topic, score_topic_candidate
from engine.agents.uploader_agent import upload_video, validate_youtube_educational_metadata
from engine.renderer.thumbnail import render_thumbnail_archetype
from engine.weekly_episode import (
    build_sample_longform_episode,
    plan_longform_episode,
    validate_longform_episode,
)


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _load_models_cfg() -> dict:
    return yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))


def _sample_short_script() -> dict:
    return {
        'title': 'Why Clearing a $4,000 4% Loan Costs $320',
        'description': 'Finley compares wiping out a $4,000 car loan at 4% against keeping a liquid emergency buffer.',
        'tags': ['debt vs cash', 'emergency fund', 'personal finance'],
        'margin_rule': 'Margin Rule: protect your liquid cash buffer before prepaying low-rate debt—which explains why',
        'story_arc': 'everyday_45_55s',
        'visual_recipe': 'comparison_cards',
        'beats': [
            {
                'story_role': 'hook',
                'scene': 'living_room_storm',
                'pose': 'neutral',
                'camera_motion': 'steady',
                'spoken_text': 'Clearing a four percent loan costs three twenty?',
                'badge_text': '$320 buffer gap',
                'choices': ['Clear $4,000 loan', 'Keep $4,000 cash'],
                'pause_after_sec': 0.5,
            },
            {
                'story_role': 'escalation',
                'scene': 'living_room_storm',
                'pose': 'stressed',
                'camera_motion': 'steady',
                'spoken_text': (
                    'You worked overtime all year to stack four thousand dollars in checking while paying a four percent '
                    'car note. Clearing that loan feels tidy on Friday, until a Tuesday repair forces two grand onto a '
                    'high-interest credit card with zero cash left.'
                ),
                'badge_text': 'One repair reverses it',
                'pause_after_sec': 0.25,
            },
            {
                'story_role': 'pause',
                'scene': 'thinking_pause',
                'pose': 'thinking',
                'camera_motion': 'steady',
                'spoken_text': '',
                'badge_text': '',
                'pause_after_sec': 0.6,
            },
            {
                'story_role': 'revelation',
                'scene': 'explainer',
                'pose': 'explaining_chart_left',
                'camera_motion': 'steady',
                'spoken_text': (
                    'Four percent on four thousand dollars saves one hundred sixty dollars a year, while putting two '
                    'thousand onto a twenty-four percent card adds four hundred eighty dollars in annual interest, a '
                    'three hundred twenty dollar net swing.'
                ),
                'badge_text': 'Compare annual risk',
                'chart': {
                    'side': 'left',
                    'title': 'Annual interest',
                    'equations': ['4% on $4,000', '24% on $2,000'],
                    'rows': [
                        {'label': 'Loan saved', 'value': '$160/yr'},
                        {'label': 'Card cost', 'value': '$480/yr'},
                    ],
                },
                'pause_after_sec': 0.25,
            },
            {
                'story_role': 'payoff',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'spoken_text': (
                    'Protecting a working four thousand dollar cash cushion beats rushing to pay low four percent debt '
                    'before your emergency floor is funded.'
                ),
                'badge_text': 'Buffer wins',
                'pause_after_sec': 0.2,
            },
        ],
    }


class TestYppMonetizationSprint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()
        cls.models_cfg = _load_models_cfg()

    def test_proven_winners_outlier_cloning_and_us_currency_enforcement(self):
        # 1. Seeded proven winners in strategy_weights.json boost winning angles in topic_agent
        strategy = load_strategy_weights(Path('strategy_weights.json'))
        self.assertIn('proven_channel_winners', strategy)
        self.assertIn('outlier_cloning', strategy)
        self.assertEqual(strategy['outlier_cloning']['engaged_views_multiplier'], 2.5)
        self.assertEqual(strategy['outlier_cloning']['stayed_to_watch_pct_threshold'], 45.0)
        self.assertEqual(strategy['outlier_cloning']['thumbnail_ctr_pct_threshold'], 4.5)

        bulk_score = score_topic_candidate({'id': 'money-12', 'bucket': 'Pricing', 'idea': 'Unit Price'}, strategy)
        generic_score = score_topic_candidate({'id': 'money-47', 'bucket': 'Behavioral', 'idea': 'Recency Bias'}, strategy)
        self.assertGreater(bulk_score, generic_score)

        # 2. >= 2.5x median engaged views or >= 45% stayed-to-watch enqueues 3 deduplicated variations
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_path = tmp_dir / 'analytics_state.json'
            weights_path = tmp_dir / 'strategy_weights.json'
            rules_path = tmp_dir / 'learned_edit_rules.md'
            recent_path = tmp_dir / 'recent_scripts.json'
            queue_path = tmp_dir / 'outlier_queue.json'
            rules_path.write_text('# Rules\n\n## Active Rules\n- Keep static.\n', encoding='utf-8')
            weights_path.write_text(Path('strategy_weights.json').read_text(encoding='utf-8'), encoding='utf-8')
            recent_path.write_text(json.dumps([{
                'title': 'Previous Short',
                'scenario': 'Prior scenario with unrelated numbers',
                'hook_line': 'Pay five dollars or ten?',
                'opening_structure': 'binary_choice',
                'key_numbers': ['$5', '$10'],
            }]), encoding='utf-8')

            now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
            for idx, (vid, pillar) in enumerate([
                ('b1', 'compounding'),
                ('b2', 'behavioral_trap'),
                ('win_eng', 'unit_price_math'),
            ]):
                record_video_upload(
                    video_id=vid,
                    publish_timestamp=(now - timedelta(days=3 + idx)).isoformat(),
                    video_format='short',
                    topic_pillar=pillar,
                    hook_pattern='contrarian_claim',
                    visual_recipe='shelf_props',
                    duration_sec=48.0,
                    title=f'Upload {vid}',
                    topic_id='money-12' if vid == 'win_eng' else 'money-47',
                    state_path=state_path,
                )

            csv_path = tmp_dir / 'report.csv'
            csv_path.write_text(
                'Content,Video title,Views,Engaged views,Stayed to watch (%),Average view duration,Average percentage viewed,Subscribers\n'
                'b1,Upload b1,100,30,30.0,0:20,40.0,0\n'
                'b2,Upload b2,100,40,40.0,0:22,42.0,0\n'
                'win_eng,Upload win_eng,250,199,79.6,0:34,59.1,2\n',
                encoding='utf-8',
            )
            res = analytics_loop.run_analytics_loop(
                dry_run=False,
                state_path=state_path,
                weights_path=weights_path,
                rules_path=rules_path,
                csv_path=csv_path,
                recent_scripts_path=recent_path,
                outlier_queue_path=queue_path,
                now=now,
            )
            self.assertTrue(res['outlier_queue_updated'])
            queue = res['outlier_cloning']['queue']
            self.assertEqual(len(queue), 3)
            self.assertEqual({q['variation_slot'] for q in queue}, {'A', 'B', 'C'})
            self.assertEqual(
                {q['variation_type'] for q in queue},
                {'distinct_scenario_numbers', 'inverse_threshold_framing', 'companion_deep_dive'},
            )
            for q in queue:
                self.assertEqual(
                    validate_pre_publish_gate(
                        {
                            'created_at': now.isoformat(),
                            'script': {'title': q['title'], 'description': q['scenario'], 'beats': [{'spoken_text': q['hook_line']}]},
                            'topic': {'scenario': q['scenario']},
                        },
                        recent_scripts=json.loads(recent_path.read_text(encoding='utf-8')),
                    ),
                    '',
                )
            self.assertTrue(queue_path.exists())

            # 3. UK-only £ titles and Frame-1 hooks are rejected while US-$ / neutral pass
            self.assertTrue(has_uk_only_currency('That £150 Bill Costs £1,800'))
            uk_title_err = validate_packaging(
                'That £150 Monthly Bill Is £1,800 Per Year',
                'Paying $150 monthly drains $1,800.',
                'Margin Rule: check annual cost.',
                'That £150 Monthly Bill Is £1,800 Per Year. Paying £150 monthly drains £1,800.',
                video_format='short',
            )
            self.assertIn('currency', uk_title_err.lower())

            uk_hook_err = validate_packaging(
                'Why $150 Monthly Bills Cost $1,800',
                'That £150 monthly bill costs £1,800 a year.',
                'Margin Rule: annualize every recurring bill.',
                'Why $150 Monthly Bills Cost $1,800. Paying $150 monthly equals $1,800.',
                video_format='short',
            )
            self.assertIn('currency', uk_hook_err.lower())

            # topic_agent rejects LLM candidate using £ in title/hook and accepts US-$ replacement
            hist_path = tmp_dir / 'history.json'
            hist_path.write_text('[]', encoding='utf-8')
            with patch('engine.agents.topic_agent.generate_json', side_effect=[
                {
                    'title': 'Why £150 Monthly Bills Drain £1,800',
                    'contrarian_objection': 'Spending £150 monthly costs £1,800.',
                    'scenario': 'A UK £150 broadband bundle renewed blindly',
                    'math_insight': '£150 x 12 = £1,800',
                },
                {
                    'title': 'Why $150 Monthly Bills Drain $1,800',
                    'contrarian_objection': 'One fifty a month quietly hits eighteen hundred.',
                    'scenario': 'An everyday $150 subscription bundle renewed blindly',
                    'math_insight': '$150 x 12 = $1,800',
                },
            ]):
                picked = pick_topic(
                    self.theme_cfg,
                    self.models_cfg,
                    hist_path,
                    recent_scripts_path=recent_path,
                    strategy_weights_path=weights_path,
                )
            self.assertEqual(picked['title'], 'Why $150 Monthly Bills Drain $1,800')

    def test_daily_short_cron_safety_spaced_cadence_and_serialized_concurrency(self):
        daily_raw = Path('.github/workflows/daily_short.yml').read_text(encoding='utf-8')
        daily = yaml.safe_load(daily_raw)
        weekly = yaml.safe_load(Path('.github/workflows/weekly_episode.yml').read_text(encoding='utf-8'))
        unified = yaml.safe_load(Path('.github/workflows/video_pipeline.yml').read_text(encoding='utf-8'))

        d_on = daily.get(True) or daily.get('on')
        crons = [c['cron'] for c in d_on['schedule']]
        self.assertEqual(crons, ['30 2 * * *', '0 11 * * *', '30 19 * * *'])
        slot_mins = sorted(int(c.split()[1]) * 60 + int(c.split()[0]) for c in crons)
        gaps = [slot_mins[1] - slot_mins[0], slot_mins[2] - slot_mins[1], 1440 - slot_mins[2] + slot_mins[0]]
        self.assertEqual(gaps, [510, 510, 420])  # 8.5h / 8.5h / 7.0h spaced gaps

        # Scheduled runs must run YouTube-only (pausing Meta without red runs) and never in sample mode
        d_with = daily['jobs']['pipeline']['with']
        self.assertIn("github.event_name == 'schedule' && 'youtube'", str(d_with['platforms']))
        self.assertEqual(d_on['workflow_dispatch']['inputs']['platforms']['options'], ['both', 'youtube', 'instagram', 'none'])
        self.assertIn("github.event_name != 'schedule'", str(d_with['sample']))
        w_with = weekly['jobs']['pipeline']['with']
        self.assertIn("github.event_name != 'schedule'", str(w_with['sample']))
        unified_raw = Path('.github/workflows/video_pipeline.yml').read_text(encoding='utf-8')
        self.assertIn('if [ "$EVENT_NAME" = "schedule" ]; then sample="false"; fi', unified_raw)
        self.assertIn('cp -f memory/*.json tmp/state_updates/memory/', unified_raw)
        self.assertIn('cp -f strategy_weights.json tmp/state_updates/strategy_weights.json', unified_raw)
        self.assertIn('cp -f tmp/state_updates/strategy_weights.json strategy_weights.json', unified_raw)

        # Weekly long-form runs 3x/week on separate windows from daily shorts
        w_on = weekly.get(True) or weekly.get('on')
        self.assertEqual(len(w_on['schedule']), 1)
        self.assertEqual(w_on['schedule'][0]['cron'], '17 15 * * 2,4,6')
        short_hours = {int(c.split()[1]) for c in crons}
        for wc in w_on['schedule']:
            self.assertNotIn(int(wc['cron'].split()[1]), short_hours)

        # Serialized concurrency groups share a single state-sync lock on schedule in caller workflows;
        # reusable video_pipeline.yml omits concurrency to prevent parent-child deadlock.
        self.assertIn('marginofmath-state-sync', str(daily['concurrency']['group']))
        self.assertIn('marginofmath-state-sync', str(weekly['concurrency']['group']))
        self.assertNotIn('concurrency', unified)

    def test_script_agent_synthesizes_save_worthy_margin_rule_without_subscribe_begging(self):
        draft_no_rule = _sample_short_script()
        draft_no_rule.pop('margin_rule', None)
        with (
            patch('engine.agents.script_agent.generate_json', return_value=draft_no_rule),
            patch('engine.agents.script_agent.select_companion_explainer', return_value=None),
        ):
            out = write_script(
                self.theme_cfg,
                self.models_cfg,
                {'id': 'money-01', 'bucket': 'Contrarian Debt & Rate Math', 'idea': '4% loan vs cash buffer'},
                story_mode=True,
            )
        self.assertTrue(out['margin_rule'].startswith('Margin Rule: '))
        self.assertNotIn('subscribe', out['margin_rule'].lower())
        self.assertEqual(validate_script(self.theme_cfg['script'], out, story_mode=True), '')

    def test_anti_template_fingerprint_commentary_density_and_ypp_metadata(self):
        script = _sample_short_script()
        fp = extract_visual_fingerprint(script, palette='warm_ivory')
        self.assertEqual(fp['chart_archetype'], 'comparison_cards')
        self.assertEqual(fp['finley_pose_sequence'], ['neutral', 'stressed', 'thinking', 'explaining_chart_left', 'confident'])
        self.assertIn('warm_ivory|', fp['palette_act_signature'])

        # 1. Consecutive identical (chart_archetype, finley_pose_sequence) is blocked by director_gate
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            recent_path = tmp_dir / 'recent_scripts.json'
            hist_path = tmp_dir / 'history.json'
            hist_path.write_text('[]', encoding='utf-8')
            record_recent_script(script, path=recent_path, history_path=hist_path)
            loaded = load_recent_scripts(recent_path, hist_path)
            self.assertEqual(loaded[0]['visual_fingerprint']['chart_archetype'], 'comparison_cards')

            same_fp_gate = evaluate_director_gate(
                self.theme_cfg, script, check_media=False, recent_scripts=loaded,
            )
            self.assertFalse(same_fp_gate.passed)
            self.assertEqual(same_fp_gate.failing_stage, 'director')
            self.assertIn('Visual fingerprint', same_fp_gate.reasons[0])

            # Rotating pose sequence passes director_gate cleanly
            rotated = json.loads(json.dumps(script))
            rotated['beats'][1]['pose'] = 'explaining'
            rotated_gate = evaluate_director_gate(
                self.theme_cfg, rotated, check_media=False, recent_scripts=loaded,
            )
            self.assertTrue(rotated_gate.passed, rotated_gate.reasons)

        # 2. Low spoken-to-onscreen word density (< 1.8x) is blocked for both Short and long-form
        low_density_short = json.loads(json.dumps(script))
        for b in low_density_short['beats']:
            if b['story_role'] != 'pause':
                b['spoken_text'] = 'Loan saved $160 card cost $480.'
                b['badge_text'] = 'Loan saved $160 card cost $480'
        short_density_issues = check_spoken_commentary_density(low_density_short)
        self.assertTrue(short_density_issues)
        gate_density = evaluate_director_gate(
            self.theme_cfg, low_density_short, check_media=False, ignore_fingerprint_history=True,
        )
        self.assertFalse(gate_density.passed)
        self.assertEqual(gate_density.failing_stage, 'script')

        low_density_long = {
            'title': 'Why Clearing a $4,000 4% Car Loan Costs $320',
            'scenes': [
                {'heading': 'Four Thousand Cash Dilemma', 'evidence': '$4,000 at 4% vs Cash', 'spoken_text': 'Four thousand at four percent vs cash.'},
            ],
        }
        long_density_issues = check_spoken_commentary_density(low_density_long)
        self.assertTrue(long_density_issues)

        # 3. Uploader enforces YouTube categoryId '27' Education and clean educational metadata
        self.assertIn(
            '27',
            validate_youtube_educational_metadata({'snippet': {'categoryId': '22', 'title': 'T', 'description': 'Educational money math.'}}),
        )
        class _FakeInsert:
            def next_chunk(self, num_retries=2):
                del num_retries
                return None, {'id': 'yt-edu-1', 'status': {'privacyStatus': 'private', 'publishAt': '2026-12-14T18:00:00Z'}}

        class _FakeVideos:
            def __init__(self):
                self.body = None

            def insert(self, part, body, media_body):
                del part, media_body
                self.body = body
                return _FakeInsert()

        class _FakeYT:
            def __init__(self):
                self.v = _FakeVideos()

            def videos(self):
                return self.v

        fake_yt = _FakeYT()
        with TemporaryDirectory() as tmp:
            vid = Path(tmp) / 'short.mp4'
            vid.write_bytes(b'00')
            lf = Path(tmp) / 'longform.json'
            lf.write_text('[]', encoding='utf-8')
            with (
                patch.dict(os.environ, {'YOUTUBE_REFRESH_TOKEN': 'rt', 'YOUTUBE_CLIENT_ID': 'cid', 'YOUTUBE_CLIENT_SECRET': 'sec'}),
                patch('engine.agents.uploader_agent.build', return_value=fake_yt),
                patch('engine.agents.uploader_agent.Credentials', side_effect=lambda *a, **kw: None),
                patch('engine.agents.uploader_agent.MediaFileUpload', side_effect=lambda *a, **kw: None),
            ):
                upload_video(
                    vid, script, self.theme_cfg, video_format='short',
                    analytics_state_path=None, longform_path=lf,
                )
        self.assertEqual(fake_yt.v.body['snippet']['categoryId'], '27')
        self.assertEqual(validate_youtube_educational_metadata(fake_yt.v.body), '')

    def test_longform_high_ctr_titles_and_thumbnail_clash_validation(self):
        # Passive yes/no question titles rejected on long-form
        for passive in (
            'Would You Spend $14 to Save $6 on Shipping?',
            'Should You Pay Off a $4,000 4% Loan Early?',
            'Can 0% Financing Save You $1,200?',
        ):
            self.assertIn('passive yes/no', validate_longform_title(passive).lower())

        # Search questions people type into YouTube pass
        for search_q in ('Is a 0% installment plan really free?', 'How much does a $6 daily coffee really cost?'):
            self.assertEqual(validate_longform_title(search_q), '')

        # High-stakes numerical paradox title passes
        good_title = 'Why Clearing a $4,000 4% Car Loan Costs $320'
        self.assertEqual(validate_longform_title(good_title, require_numbers=True), '')

        plan = plan_longform_episode([{'video_id': 'seed', 'title': 'Seed'}], self.theme_cfg, tier='pilot_8_9m')
        ep = build_sample_longform_episode(plan, self.theme_cfg)
        self.assertEqual(ep['title'], good_title)
        self.assertEqual(validate_longform_episode(ep, plan, [{'video_id': 'seed', 'title': 'Seed'}]), '')

        bad_ep = json.loads(json.dumps(ep))
        bad_ep['title'] = 'Should You Clear a $4,000 4% Car Loan Early?'
        self.assertIn('passive yes/no', validate_longform_episode(bad_ep, plan, []).lower())

        # Thumbnail pairs target numbers distinct from title and rejects £
        with TemporaryDirectory() as tmp:
            meta = render_thumbnail_archetype(
                ep, self.theme_cfg, Path(tmp) / 'good.png', archetype='split_contrast',
            )
            self.assertEqual(meta['geometry_issues'], [])
            self.assertTrue(meta['has_target_number'])
            self.assertTrue(meta['distinct_from_title'])
            self.assertFalse(meta['repeats_title'])

            no_num_meta = render_thumbnail_archetype(
                {'title': good_title, 'thumbnail_text': 'DEBT vs BUFFER', 'scenes': [{'evidence': '$4,000 vs $320'}]},
                self.theme_cfg, Path(tmp) / 'num.png', archetype='bold_number_prop',
            )
            self.assertTrue(no_num_meta['has_target_number'])
            self.assertEqual(no_num_meta['geometry_issues'], [])


if __name__ == '__main__':
    unittest.main()
