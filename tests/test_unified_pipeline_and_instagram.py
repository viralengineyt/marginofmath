import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import types
import unittest
import urllib.error
from unittest.mock import patch

import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from engine.agents.instagram_uploader import (
    InstagramAuthError,
    InstagramPublishError,
    build_instagram_caption,
    normalize_meta_token,
    upload_instagram_reel,
    validate_meta_credentials,
    validate_instagram_caption,
)
from engine.llm_client import generate_json
from engine.open_llm import (
    OpenLLMError,
    is_open_model,
    reset_runtime_caches,
    resolve_model_entries,
)
from engine.agents.strategy_store import LOCKED_GUARDRAILS, load_analytics_state
from engine.pipeline import (
    finalize_bundle_state,
    publish_bundle_parallel,
    publish_bundle_platform,
    resolve_platform_targets,
)


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _sample_short_script() -> dict:
    return {
        'title': 'Hidden Checkout Fee: Pay $6 or Spend $14? | Margin of Math',
        'description': (
            'Finley compares a $6 shipping fee against spending $14 for free delivery. '
            'Watch the full 8-9 min explainer: https://youtu.be/8rx-tYq4nOo #Shorts '
            'Subscribe and comment below!'
        ),
        'tags': ['checkout fees', 'free shipping', 'US personal finance'],
        'margin_rule': 'Margin Rule: never spend fourteen dollars to dodge a six-dollar fee.',
        'story_arc': 'everyday_45_55s',
        'beats': [
            {
                'story_role': 'hook',
                'spoken_text': 'Pay six dollars or spend fourteen?',
                'scene': 'checkout_counter',
                'pose': 'neutral',
                'pause_after_sec': 0.5,
            },
            {
                'story_role': 'payoff',
                'spoken_text': 'Chasing free shipping adds eight extra dollars.',
                'scene': 'explainer',
                'pose': 'confident',
                'pause_after_sec': 0.2,
            },
        ],
    }


class _FakeHTTPResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode('utf-8')

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestUnifiedPipelineAndInstagram(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_instagram_skips_cleanly_on_missing_secrets_unready_media_and_longform(self):
        script = _sample_short_script()
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            vid = tmp_dir / 'short.mp4'
            vid.write_bytes(b'fake-mp4-bytes')
            ig_hist = tmp_dir / 'instagram.json'

            # 1. Missing secrets skips cleanly without raising
            with patch.dict(os.environ, {'META_ACCESS_TOKEN': '', 'META_IG_ACCOUNT_ID': ''}):
                res = upload_instagram_reel(vid, script, self.theme_cfg, history_path=ig_hist)
            self.assertEqual(res['status'], 'skipped')
            self.assertEqual(res['reason'], 'missing_meta_secrets')

            # 2. Missing / empty media skips cleanly
            with patch.dict(os.environ, {'META_ACCESS_TOKEN': 'tok', 'META_IG_ACCOUNT_ID': '12345'}):
                res_missing = upload_instagram_reel(tmp_dir / 'missing.mp4', script, self.theme_cfg, history_path=ig_hist)
                empty = tmp_dir / 'empty.mp4'
                empty.write_bytes(b'')
                res_empty = upload_instagram_reel(empty, script, self.theme_cfg, history_path=ig_hist)
            self.assertEqual(res_missing['status'], 'skipped')
            self.assertEqual(res_missing['reason'], 'missing_or_unready_media')
            self.assertEqual(res_empty['status'], 'skipped')
            self.assertEqual(res_empty['reason'], 'missing_or_unready_media')

            # 3. Long-form 16:9 skips cleanly without breaking YouTube
            with patch.dict(os.environ, {'META_ACCESS_TOKEN': 'tok', 'META_IG_ACCOUNT_ID': '12345'}):
                res_long = upload_instagram_reel(vid, script, self.theme_cfg, video_format='long', history_path=ig_hist)
            self.assertEqual(res_long['status'], 'skipped')
            self.assertEqual(res_long['reason'], 'longform_not_reels_compatible')

            # 4. Landscape probed video skips cleanly
            with (
                patch.dict(os.environ, {'META_ACCESS_TOKEN': 'tok', 'META_IG_ACCOUNT_ID': '12345'}),
                patch(
                    'engine.agents.instagram_uploader.probe_media',
                    return_value={'streams': [{'codec_type': 'video', 'width': 1920, 'height': 1080}], 'format': {'duration': '50.0'}},
                ),
            ):
                res_land = upload_instagram_reel(vid, script, self.theme_cfg, video_format='short', history_path=ig_hist)
            self.assertEqual(res_land['status'], 'skipped')
            self.assertEqual(res_land['reason'], 'landscape_media_not_reels_compatible')

    def test_instagram_caption_strips_youtube_wording_subscribe_begging_and_ctas(self):
        script = _sample_short_script()
        caption = build_instagram_caption(
            script,
            self.theme_cfg,
            topic={'id': 'shipping-threshold', 'bucket': 'Pricing & Discount Illusions'},
        )
        self.assertEqual(validate_instagram_caption(caption), '')
        self.assertNotIn('youtu.be', caption.lower())
        self.assertNotIn('youtube', caption.lower())
        self.assertNotIn('#shorts', caption.lower())
        self.assertNotIn('subscribe', caption.lower())
        self.assertNotIn('comment below', caption.lower())
        self.assertNotIn('Margin of Math', caption.splitlines()[0])
        self.assertIn('#MarginOfMath', caption)
        self.assertIn('#Reels', caption)
        self.assertIn('Margin Rule:', caption)

        self.assertIn('YouTube-specific', validate_instagram_caption('Watch on YouTube https://youtu.be/abc #Shorts'))
        self.assertIn('subscribe', validate_instagram_caption('Hit subscribe and follow for more!').lower())

    def test_instagram_resumable_upload_polls_until_finished_and_publishes(self):
        script = _sample_short_script()
        calls: list[tuple[str, str, dict, bytes | None]] = []
        poll_state = {'count': 0}

        def fake_urlopen(req, timeout=60.0):
            del timeout
            url = req.full_url
            method = req.get_method()
            headers = {k.lower(): v for k, v in req.header_items()}
            data = req.data
            calls.append((method, url, headers, data))

            if url.endswith('/1784140000/media') and method == 'POST':
                self.assertEqual(headers.get('authorization'), 'Bearer EAAG-test-token')
                return _FakeHTTPResp({
                    'id': 'cont-999',
                    'uri': 'https://rupload.facebook.com/ig-api-upload/v27.0/cont-999',
                })
            if 'rupload.facebook.com/ig-api-upload/v27.0/cont-999' in url and method == 'POST':
                self.assertEqual(req.headers.get('offset'), '0')
                self.assertEqual(req.headers.get('file_size'), str(len(b'mp4-video-payload')))
                self.assertEqual(headers.get('authorization'), 'OAuth EAAG-test-token')
                self.assertEqual(headers.get('offset'), '0')
                self.assertEqual(headers.get('file_size'), str(len(b'mp4-video-payload')))
                self.assertEqual(headers.get('content-type'), 'application/octet-stream')
                return _FakeHTTPResp({'success': True, 'offset': len(b'mp4-video-payload')})
            if '/cont-999?' in url and method == 'GET':
                self.assertEqual(headers.get('authorization'), 'Bearer EAAG-test-token')
                poll_state['count'] += 1
                status = 'IN_PROGRESS' if poll_state['count'] < 2 else 'FINISHED'
                return _FakeHTTPResp({'status_code': status, 'id': 'cont-999'})
            if url.endswith('/1784140000/media_publish') and method == 'POST':
                self.assertEqual(headers.get('authorization'), 'Bearer EAAG-test-token')
                return _FakeHTTPResp({'id': 'ig-media-777'})
            if '/ig-media-777?' in url and method == 'GET':
                return _FakeHTTPResp({'id': 'ig-media-777', 'permalink': 'https://www.instagram.com/reel/Cx123/', 'timestamp': '2026-12-11T14:30:00+0000'})
            raise AssertionError(f'Unexpected request: {method} {url}')

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            vid = tmp_dir / 'reel.mp4'
            vid.write_bytes(b'mp4-video-payload')
            ig_hist = tmp_dir / 'instagram.json'

            with (
                patch.dict(os.environ, {'META_ACCESS_TOKEN': 'Bearer EAAG-test-token', 'META_IG_ACCOUNT_ID': '1784140000'}),
                patch('engine.agents.instagram_uploader.urlopen', side_effect=fake_urlopen),
                patch('engine.agents.instagram_uploader.probe_media', side_effect=RuntimeError('mocked')),
            ):
                res = upload_instagram_reel(
                    vid,
                    script,
                    self.theme_cfg,
                    video_format='short',
                    history_path=ig_hist,
                    poll_interval_sec=0.0,
                    max_poll_attempts=5,
                )

            self.assertEqual(res['status'], 'published')
            self.assertEqual(res['media_id'], 'ig-media-777')
            self.assertEqual(res['container_id'], 'cont-999')
            self.assertEqual(res['permalink'], 'https://www.instagram.com/reel/Cx123/')
            self.assertEqual(poll_state['count'], 2)
            self.assertEqual(len(calls), 6)
            saved = json.loads(ig_hist.read_text(encoding='utf-8'))
            self.assertEqual(saved[0]['media_id'], 'ig-media-777')

            # ERROR container raises InstagramPublishError cleanly
            def fake_error_urlopen(req, timeout=60.0):
                del timeout
                url = req.full_url
                if url.endswith('/1784140000/media'):
                    return _FakeHTTPResp({'id': 'cont-err', 'uri': 'https://rupload.facebook.com/ig-api-upload/v21.0/cont-err'})
                if 'rupload.facebook.com' in url:
                    return _FakeHTTPResp({'success': True})
                return _FakeHTTPResp({'status_code': 'ERROR', 'status': 'Codec mismatch'})

            with (
                patch.dict(os.environ, {'META_ACCESS_TOKEN': 'EAAG-test-token', 'META_IG_ACCOUNT_ID': '1784140000'}),
                patch('engine.agents.instagram_uploader.urlopen', side_effect=fake_error_urlopen),
                patch('engine.agents.instagram_uploader.probe_media', side_effect=RuntimeError('mocked')),
            ):
                with self.assertRaises(InstagramPublishError):
                    upload_instagram_reel(
                        vid,
                        script,
                        self.theme_cfg,
                        history_path=ig_hist,
                        poll_interval_sec=0.0,
                        max_poll_attempts=2,
                    )

    def test_unified_login_token_normalization_and_assigned_account_validation(self):
        self.assertEqual(normalize_meta_token('Bearer EAAG123'), 'EAAG123')
        self.assertEqual(normalize_meta_token('oauth EAAG123'), 'EAAG123')

        def fake_unified_ok(req, timeout=60.0):
            del timeout
            url = req.full_url
            if '/me?' in url:
                return _FakeHTTPResp({'id': 'sys-user-1'})
            if '/me/assigned_instagram_accounts' in url:
                return _FakeHTTPResp({'data': [{'id': '1784140000', 'username': 'marginofmath'}]})
            raise AssertionError(f'Unexpected URL: {url}')

        with patch('engine.agents.instagram_uploader.urlopen', side_effect=fake_unified_ok):
            info = validate_meta_credentials(ig_account_id='1784140000', access_token='Bearer EAAG123')
        self.assertEqual(info['login_flow'], 'unified_login')
        self.assertEqual(info['system_user_id'], 'sys-user-1')
        self.assertEqual(info['username'], 'marginofmath')

        # Unassigned IG account ID raises InstagramAuthError with clear diagnostic
        with patch('engine.agents.instagram_uploader.urlopen', side_effect=fake_unified_ok):
            with self.assertRaises(InstagramAuthError):
                validate_meta_credentials(ig_account_id='9999999999', access_token='EAAG123')

    def test_script_writer_normalizes_chart_pose_and_repairs_word_count(self):
        from engine.agents.script_agent import write_script

        models_cfg = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))
        topic = {
            'id': 'shipping-threshold',
            'bucket': 'Pricing & Discount Illusions',
            'idea': 'Spend $14 to save $6 shipping',
            'opening_scene': 'checkout_counter',
            'topic_pillar': 'hidden_fees',
        }
        short_draft = _sample_short_script()
        short_draft['description'] = 'Finley compares a $6 shipping fee against spending $14 for free delivery.'
        short_draft['tags'] = ['shipping fees', 'unit math', 'personal finance']
        # Deliberately put a chart pose without chart and < 108 spoken words
        short_draft['beats'] = [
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
                'spoken_text': 'You see free shipping at forty four dollars.',
                'badge_text': 'Free shipping lure',
                'scene': 'checkout_counter',
                'pose': 'explaining_chart_right',  # mismatched pose without chart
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
                'spoken_text': 'Thirty plus six is thirty six dollars total.',
                'badge_text': 'Compare totals',
                'scene': 'explainer',
                'pose': 'explaining',
                'camera_motion': 'steady',
                'pause_after_sec': 0.25,
            },
            {
                'story_role': 'payoff',
                'spoken_text': 'Paying six dollars saves eight dollars today.',
                'badge_text': '$8 saved',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
            },
        ]
        good_draft = json.loads(json.dumps(short_draft))
        good_draft['title'] = 'Pay $6 Shipping or Spend $14 Extra?'
        good_draft['beats'][1]['spoken_text'] = (
            'Your online basket sits at thirty dollars and standard shipping costs six dollars, so adding a '
            'fourteen dollar soap bottle waives the shipping fee and feels like an easy win right at checkout '
            'until you compare what actually leaves your bank account tonight.'
        )
        good_draft['beats'][3]['spoken_text'] = (
            'Paying standard shipping totals thirty six dollars out of pocket, while chasing free shipping '
            'with the fourteen dollar bottle pushes your real checkout bill up to forty four dollars, '
            'meaning you spent eight extra dollars just to avoid a six dollar fee.'
        )
        good_draft['beats'][4]['spoken_text'] = (
            'Unless you already needed that fourteen dollar bottle this week, paying the six dollar delivery '
            'fee leaves eight dollars in your checking account.'
        )

        calls = {'n': 0}

        def fake_gen(**kwargs):
            del kwargs
            calls['n'] += 1
            return short_draft if calls['n'] == 1 else good_draft

        with (
            patch('engine.agents.script_agent.generate_json', side_effect=fake_gen),
            patch('engine.agents.script_agent.select_companion_explainer', return_value=None),
        ):
            out = write_script(self.theme_cfg, models_cfg, topic, story_mode=True)

        self.assertEqual(calls['n'], 2)
        self.assertEqual(out['beats'][1]['pose'], 'explaining')
        total_words = sum(len(b['spoken_text'].split()) for b in out['beats'])
        self.assertGreaterEqual(total_words, 108)

    def test_parallel_decoupled_publishing_isolation_and_finalize_idempotency(self):
        self.assertEqual(resolve_platform_targets('both'), (True, True))
        self.assertEqual(resolve_platform_targets('youtube'), (True, False))
        self.assertEqual(resolve_platform_targets('instagram'), (False, True))
        self.assertEqual(resolve_platform_targets('none'), (False, False))
        self.assertEqual(resolve_platform_targets('both', sample=True), (False, False))

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            bundle = tmp_dir / 'bundle'
            bundle.mkdir()
            (bundle / 'video.mp4').write_bytes(b'video-bytes')
            metadata = {
                'version': 1,
                'content_mode': 'short',
                'video_format': 'short',
                'sample': False,
                'created_at': '2026-12-11T12:00:00+00:00',
                'script': _sample_short_script(),
                'topic': {'id': 'shipping-threshold', 'bucket': 'Pricing & Discount Illusions'},
                'video_file': 'video.mp4',
                'thumbnail_file': '',
            }
            (bundle / 'metadata.json').write_text(json.dumps(metadata), encoding='utf-8')

            # 1. YouTube fails -> Instagram STILL succeeds independently
            with (
                patch('engine.pipeline.upload_video', side_effect=RuntimeError('YouTube quota exceeded')),
                patch('engine.pipeline.upload_instagram_reel', return_value={'platform': 'instagram', 'status': 'published', 'media_id': 'ig-1', 'publish_at': '2026-12-11T12:01:00+00:00'}),
            ):
                res1 = publish_bundle_parallel(bundle, platforms='both', results_dir=tmp_dir / 'r1', theme_cfg=self.theme_cfg)
            self.assertEqual(res1['youtube']['status'], 'failed')
            self.assertEqual(res1['instagram']['status'], 'published')

            hist_path = tmp_dir / 'history.json'
            lf_path = tmp_dir / 'longform.json'
            recent_path = tmp_dir / 'recent_scripts.json'
            state_path = tmp_dir / 'analytics_state.json'
            ig_path = tmp_dir / 'instagram.json'

            fin1 = finalize_bundle_state(
                bundle, res1,
                history_path=hist_path, longform_path=lf_path, recent_scripts_path=recent_path,
                analytics_state_path=state_path, instagram_history_path=ig_path,
            )
            self.assertTrue(fin1['recorded'])
            self.assertFalse(fin1['youtube_published'])
            self.assertTrue(fin1['instagram_published'])
            # Instagram-only publish must NOT pollute YouTube history.json or analytics_state.json
            self.assertFalse(hist_path.exists())
            self.assertEqual(len(json.loads(ig_path.read_text(encoding='utf-8'))), 1)
            self.assertEqual(len(json.loads(recent_path.read_text(encoding='utf-8'))), 1)

            # 2. Re-run single-platform YouTube on the same bundle without regenerating (and simulate Instagram failing)
            yt_payload = {
                'video_id': 'yt-short-99',
                'title': 'Hidden Checkout Fee: Pay $6 or Spend $14?',
                'publish_at': '2026-12-11T12:05:00+00:00',
                'analytics_tags': {
                    'video_id': 'yt-short-99',
                    'publish_timestamp': '2026-12-11T12:05:00+00:00',
                    'video_format': 'short',
                    'topic_pillar': 'hidden_fees',
                    'hook_pattern': 'binary_choice_question',
                    'visual_recipe': 'comparison_cards',
                    'duration_sec': 49.0,
                    'title': 'Hidden Checkout Fee: Pay $6 or Spend $14?',
                    'topic_id': 'shipping-threshold',
                },
            }
            with (
                patch('engine.pipeline.upload_video', return_value=yt_payload),
                patch('engine.pipeline.upload_instagram_reel', side_effect=InstagramPublishError('Meta 500')),
            ):
                res2 = publish_bundle_parallel(bundle, platforms='both', results_dir=tmp_dir / 'r2', theme_cfg=self.theme_cfg)
            self.assertEqual(res2['youtube']['status'], 'published')
            self.assertEqual(res2['instagram']['status'], 'failed')

            fin2 = finalize_bundle_state(
                bundle, res2,
                history_path=hist_path, longform_path=lf_path, recent_scripts_path=recent_path,
                analytics_state_path=state_path, instagram_history_path=ig_path,
            )
            self.assertTrue(fin2['youtube_published'])
            # recent_scripts.json is deduplicated across re-runs of the same bundle
            self.assertEqual(len(json.loads(recent_path.read_text(encoding='utf-8'))), 1)
            self.assertEqual(json.loads(hist_path.read_text(encoding='utf-8'))[0]['video_id'], 'yt-short-99')
            self.assertEqual(load_analytics_state(state_path)['videos'][0]['video_id'], 'yt-short-99')

    def test_main_cli_publish_only_reuses_bundle_without_regeneration(self):
        import main as root_main

        with TemporaryDirectory() as tmp:
            bundle = Path(tmp) / 'bundle'
            bundle.mkdir()
            (bundle / 'video.mp4').write_bytes(b'video-bytes')
            (bundle / 'metadata.json').write_text(json.dumps({
                'version': 1,
                'content_mode': 'short',
                'video_format': 'short',
                'sample': False,
                'created_at': '2026-12-11T12:00:00+00:00',
                'script': _sample_short_script(),
                'topic': {'id': 'shipping-threshold'},
                'video_file': 'video.mp4',
            }), encoding='utf-8')

            with (
                patch('engine.orchestrator.generate_short_bundle', side_effect=AssertionError('Must not regenerate!')),
                patch('engine.pipeline.upload_instagram_reel', return_value={'platform': 'instagram', 'status': 'skipped', 'reason': 'missing_meta_secrets'}) as mock_ig,
                patch.object(sys, 'argv', ['main.py', '--publish-only', '--platforms', 'instagram', '--bundle-dir', str(bundle)]),
            ):
                root_main.main()
            mock_ig.assert_called_once()

    def test_github_workflows_unified_routing_and_guardrails(self):
        unified = yaml.safe_load(Path('.github/workflows/video_pipeline.yml').read_text(encoding='utf-8'))
        daily = yaml.safe_load(Path('.github/workflows/daily_short.yml').read_text(encoding='utf-8'))
        weekly = yaml.safe_load(Path('.github/workflows/weekly_episode.yml').read_text(encoding='utf-8'))

        # Verify unified workflow triggers & selective inputs
        u_on = unified.get(True) or unified.get('on')
        self.assertIn('workflow_call', u_on)
        self.assertIn('workflow_dispatch', u_on)
        u_inputs = u_on['workflow_dispatch']['inputs']
        self.assertEqual(u_inputs['platforms']['options'], ['both', 'youtube', 'instagram', 'none'])
        self.assertEqual(u_inputs['content_mode']['options'], ['short', 'longform'])
        self.assertIn('tier', u_inputs)
        self.assertIn('source_run_id', u_inputs)

        # Verify parallel decoupled YouTube & Instagram jobs in unified workflow
        jobs = unified['jobs']
        self.assertIn('prepare', jobs)
        self.assertIn('generate', jobs)
        self.assertIn('publish_youtube', jobs)
        self.assertIn('publish_instagram', jobs)
        self.assertIn('finalize', jobs)
        self.assertEqual(jobs['publish_youtube']['needs'], ['prepare', 'generate'])
        self.assertEqual(jobs['publish_instagram']['needs'], ['prepare', 'generate'])
        self.assertEqual(jobs['finalize']['needs'], ['prepare', 'generate', 'publish_youtube', 'publish_instagram'])
        self.assertIn('always()', jobs['finalize']['if'])

        ig_text = Path('.github/workflows/video_pipeline.yml').read_text(encoding='utf-8')
        self.assertIn('META_ACCESS_TOKEN', ig_text)
        self.assertIn('META_IG_ACCOUNT_ID', ig_text)
        self.assertIn('run-id: ${{ needs.prepare.outputs.source_run_id }}', ig_text)

        # Verify daily_short.yml (3 spaced daily YouTube Shorts) and weekly_episode.yml (3x weekly YouTube long-form)
        d_on = daily.get(True) or daily.get('on')
        self.assertEqual([c['cron'] for c in d_on['schedule']], ['30 2 * * *', '0 11 * * *', '30 19 * * *'])
        self.assertEqual(daily['jobs']['pipeline']['uses'], './.github/workflows/video_pipeline.yml')
        self.assertIn("'youtube'", str(daily['jobs']['pipeline']['with']['platforms']))
        self.assertEqual(d_on['workflow_dispatch']['inputs']['platforms']['options'], ['both', 'youtube', 'instagram', 'none'])
        self.assertIn('memory/*.json', ig_text)
        self.assertIn('strategy_weights.json tmp/state_updates/strategy_weights.json', ig_text)

        w_on = weekly.get(True) or weekly.get('on')
        self.assertEqual([c['cron'] for c in w_on['schedule']], ['17 15 * * 2', '17 15 * * 4', '17 15 * * 6'])
        self.assertEqual(weekly['jobs']['pipeline']['uses'], './.github/workflows/video_pipeline.yml')
        self.assertIs(weekly['jobs']['pipeline']['with']['respect_slot_dedup'], False)

        # Verify 3-day artifact retention across generated bundles and archive commit wiring
        for step in unified['jobs']['generate']['steps']:
            if str(step.get('uses', '')).startswith('actions/upload-artifact'):
                self.assertEqual(step['with'].get('retention-days'), 3)
        self.assertIn('archive', ig_text)

        # Verify GEMINI.md concise/static and locked guardrails intact
        gemini = Path('GEMINI.md').read_text(encoding='utf-8')
        self.assertLessEqual(len(gemini.splitlines()), 35)
        self.assertNotIn('2026-12-', gemini)
        self.assertEqual(LOCKED_GUARDRAILS['resolution'], [1080, 1920])
        self.assertEqual(LOCKED_GUARDRAILS['palette']['canvas'], '#FAF9F5')

        # Verify video_pipeline.yml has no concurrency block (prevents parent-child deadlock) and models: read permission
        self.assertEqual(unified['permissions']['models'], 'read')
        self.assertNotIn('concurrency', unified)
        self.assertIn('github.run_id', str(daily['concurrency']['group']))
        self.assertIn('github.run_id', str(weekly['concurrency']['group']))
        self.assertIn('GITHUB_MODELS_TOKEN', ig_text)

    def test_open_source_llm_router_failover_json_repair_and_daily_cap_skip(self):
        reset_runtime_caches()
        self.assertTrue(is_open_model('openai/gpt-oss-120b'))
        self.assertTrue(is_open_model('meta/llama-3.3-70b-instruct'))
        self.assertFalse(is_open_model('gpt-4o'))
        from engine.open_llm import NOT_CHAT_MARKERS
        self.assertTrue(any(m in 'bge-multilingual-gemma2' for m in NOT_CHAT_MARKERS))

        entries = resolve_model_entries('open:reasoning', 'open:fast')
        self.assertTrue(any(e['provider'] == 'github' for e in entries))
        self.assertTrue(any(e['provider'] == 'groq' for e in entries))

        calls: list[tuple[str, str]] = []

        def fake_open_urlopen(req, timeout=60):
            del timeout
            url = req.full_url
            payload = json.loads(req.data.decode('utf-8'))
            calls.append((url, payload['model']))

            # 1. Groq hits TPM rate limit -> moves straight to next model/provider without wasting budget
            if 'api.groq.com' in url:
                if payload['model'] == 'openai/gpt-oss-120b':
                    self.assertEqual(payload.get('reasoning_effort'), 'medium')
                    self.assertEqual(payload.get('max_tokens'), 2500)
                raise urllib.error.HTTPError(
                    url, 429, 'Too Many Requests', {},
                    io.BytesIO(b'{"error": {"message": "Rate limit reached on tokens per minute (TPM): Limit 8000"}}'),
                )
            # 2. NVIDIA returns 410 Gone (retired model) -> cached in _retired_models without consuming answered budget
            if 'integrate.api.nvidia.com' in url:
                raise urllib.error.HTTPError(
                    url, 410, 'Gone', {},
                    io.BytesIO(b'{"status": 410, "detail": "model reached end of life"}'),
                )
            # 3. GitHub Models first returns malformed JSON, then repairs with <think> wrapper on retry
            if 'models.github.ai' in url:
                if len([c for c in calls if 'models.github.ai' in c[0]]) == 1:
                    return _FakeHTTPResp({'choices': [{'message': {'content': 'not json yet'}}]})
                return _FakeHTTPResp({'choices': [{'message': {'content': '<think>checking</think>\n{"ok": true, "provider": "github"}'}}]})
            raise AssertionError(f'Unexpected URL: {url}')

        with (
            patch.dict(os.environ, {
                'GROQ_API_KEY': 'gsk-test',
                'NVIDIA_API_KEY': 'nv-test',
                'GITHUB_MODELS_TOKEN': 'gh-tok',
                'OPENROUTER_API_KEY': '',
                'HF_TOKEN': '',
                'MISTRAL_API_KEY': '',
                'SAMBANOVA_API_KEY': '',
                'CLOUDFLARE_API_TOKEN': '',
                'CEREBRAS_API_KEY': '',
                'COHERE_API_KEY': '',
                'ZAI_API_KEY': '',
                'GEMINI_API_KEY': '',
                'AGENT_KEYLESS': '0',
            }),
            patch('engine.open_llm.urlopen', side_effect=fake_open_urlopen),
            patch('engine.open_llm.time.sleep'),
        ):
            out = generate_json(prompt='Return JSON', model='open:reasoning', fallback_model='open:fast')

        self.assertEqual(out, {'ok': True, 'provider': 'github'})
        self.assertEqual(len([c for c in calls if 'models.github.ai' in c[0]]), 2)

        # Non-open model is rejected before any HTTP call
        with self.assertRaises(OpenLLMError):
            resolve_model_entries('github:gpt-4o')

        # Verify Cerebras, Hugging Face, Cohere, and OVHcloud are registered in open_chains
        for prov in ('cerebras', 'huggingface', 'cohere', 'ovh'):
            self.assertTrue(any(e['provider'] == prov for e in entries), f'Missing provider {prov}')

    def test_agentic_studio_10_agents_and_standalone_workflow(self):
        from engine.agentic_studio import AGENT_REGISTRY, run_flow_monitor, run_plan_stage, run_produce_stage

        self.assertEqual(len(AGENT_REGISTRY), 10)
        studio_wf = yaml.safe_load(Path('.github/workflows/agentic_studio.yml').read_text(encoding='utf-8'))
        self.assertEqual(studio_wf['permissions']['models'], 'read')
        self.assertIn('plan_agents', studio_wf['jobs'])
        self.assertIn('produce_and_qa_agents', studio_wf['jobs'])
        self.assertIn('publish_youtube', studio_wf['jobs'])
        self.assertIn('publish_instagram', studio_wf['jobs'])
        self.assertIn('flow_monitor_and_finalize', studio_wf['jobs'])
        self.assertEqual(studio_wf['jobs']['publish_youtube']['needs'], 'produce_and_qa_agents')
        self.assertEqual(studio_wf['jobs']['publish_instagram']['needs'], 'produce_and_qa_agents')

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            work_dir = tmp_dir / 'studio'
            bundle_dir = tmp_dir / 'bundle'
            plan = run_plan_stage(work_dir, sample=True)
            self.assertTrue(plan['sample'])
            with (
                patch('engine.agentic_studio.render_short', side_effect=lambda cfg, sc, td: (td / 's.mp4').write_bytes(b'MP4') and (td / 's.mp4') or (td / 's.mp4')),
                patch('engine.agentic_studio.evaluate_director_gate', return_value=types.SimpleNamespace(passed=True, reasons=[])),
                patch('engine.agentic_studio.inspect_video', return_value=(True, 'OK')),
            ):
                meta = run_produce_stage(work_dir, bundle_dir)
            self.assertTrue((bundle_dir / 'video.mp4').exists())
            self.assertEqual(meta['content_mode'], 'short')
            report = run_flow_monitor(work_dir)
            self.assertTrue(report['healthy'])
            self.assertEqual(report['failed_count'], 0)
            self.assertGreaterEqual(len(report['agents_executed']), 9)

    def test_open_llm_exhausts_402_and_retires_empty_content_without_retry(self):
        from urllib.error import HTTPError
        from engine.open_llm import _exhausted_providers, _retired_models, generate_open_text, reset_runtime_caches

        reset_runtime_caches()
        seen_urls: list[str] = []

        def fake_urlopen(req, timeout=60):
            del timeout
            seen_urls.append(req.full_url)
            if 'api.mistral.ai' in req.full_url:
                raise HTTPError(req.full_url, 402, 'Payment Required', {}, io.BytesIO(b'{"error":"no budget"}'))
            if 'integrate.api.nvidia.com' in req.full_url:
                return _FakeHTTPResp({'choices': [{'message': {'content': ''}}]})
            if 'generativelanguage.googleapis.com' in req.full_url:
                return _FakeHTTPResp({'choices': [{'message': {'content': '{"ok": true}'}}]})
            raise AssertionError(f'Unexpected URL: {req.full_url}')

        with (
            patch.dict(os.environ, {'MISTRAL_API_KEY': 'm', 'NVIDIA_API_KEY': 'n', 'GEMINI_API_KEY': 'g'}, clear=True),
            patch('engine.open_llm.urlopen', side_effect=fake_urlopen),
            patch('engine.open_llm.time.sleep'),
            patch(
                'engine.open_llm.resolve_model_entries',
                return_value=[
                    {'provider': 'mistral', 'model': 'mistral-small-latest'},
                    {'provider': 'nvidia', 'model': 'minimaxai/minimax-m3.1-flash'},
                    {'provider': 'google', 'model': 'gemma-4-26b-a4b-it'},
                ],
            ),
        ):
            out = generate_open_text(prompt='Return JSON', model_spec='open:fast', response_json=True)

        self.assertEqual(json.loads(out), {'ok': True})
        self.assertIn('mistral', _exhausted_providers)
        self.assertIn(('nvidia', 'minimaxai/minimax-m3.1-flash'), _retired_models)
        # Empty content model must NOT be retried twice inside _call_openai_chat
        self.assertEqual(len([u for u in seen_urls if 'integrate.api.nvidia.com' in u]), 1)
        reset_runtime_caches()

    def test_instagram_recovers_when_container_finishes_after_rupload_timeout(self):
        from urllib.error import HTTPError
        script = _sample_short_script()
        poll_count = {'n': 0}

        def fake_urlopen(req, timeout=60.0):
            del timeout
            url = req.full_url
            method = req.get_method()
            if url.endswith('/1784140000/media') and method == 'POST':
                return _FakeHTTPResp({'id': 'cont-async', 'uri': 'https://rupload.facebook.com/ig-api-upload/v27.0/cont-async'})
            if 'rupload.facebook.com' in url and method == 'POST':
                raise HTTPError(
                    url, 400, 'Bad Request', {},
                    io.BytesIO(b'{"debug_info":{"retriable":false,"type":"ProcessingFailedError","message":"Request processing failed"}}'),
                )
            if '/cont-async?' in url and method == 'GET':
                poll_count['n'] += 1
                st = 'IN_PROGRESS' if poll_count['n'] == 1 else 'FINISHED'
                return _FakeHTTPResp({'id': 'cont-async', 'status_code': st})
            if url.endswith('/1784140000/media_publish') and method == 'POST':
                return _FakeHTTPResp({'id': 'ig-async-999'})
            if '/ig-async-999?' in url and method == 'GET':
                return _FakeHTTPResp({'id': 'ig-async-999', 'permalink': 'https://www.instagram.com/reel/AsyncOk/'})
            raise AssertionError(f'Unexpected request: {method} {url}')

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            vid = tmp_dir / 'reel.mp4'
            vid.write_bytes(b'mp4')
            with (
                patch.dict(os.environ, {'META_ACCESS_TOKEN': 'EAAG-test', 'META_IG_ACCOUNT_ID': '1784140000'}),
                patch('engine.agents.instagram_uploader.urlopen', side_effect=fake_urlopen),
                patch('engine.agents.instagram_uploader.probe_media', side_effect=RuntimeError('mocked')),
            ):
                res = upload_instagram_reel(vid, script, self.theme_cfg, history_path=tmp_dir / 'ig.json', poll_interval_sec=0.0)
        self.assertEqual(res['status'], 'published')
        self.assertEqual(res['media_id'], 'ig-async-999')

    def test_archive_saves_content_and_enforces_3_day_retention(self):
        from datetime import datetime, timedelta, timezone
        from engine.archive import DEFAULT_RETENTION_DAYS, archive_bundle, prune_archive

        self.assertEqual(DEFAULT_RETENTION_DAYS, 3)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_dir = root / 'archive'
            old_bundle = root / 'old_bundle'
            new_bundle = root / 'new_bundle'
            old_bundle.mkdir()
            new_bundle.mkdir()

            now = datetime(2026, 12, 11, 18, 0, 0, tzinfo=timezone.utc)
            old_ts = (now - timedelta(days=4)).isoformat(timespec='seconds')
            new_ts = (now - timedelta(hours=6)).isoformat(timespec='seconds')

            (old_bundle / 'video.mp4').write_bytes(b'old-mp4')
            (old_bundle / 'metadata.json').write_text(json.dumps({
                'version': 1,
                'content_mode': 'longform',
                'video_format': 'long',
                'created_at': old_ts,
                'topic': {'id': 'money-01'},
                'script': {'title': 'Old Episode'},
                'video_file': 'video.mp4',
            }), encoding='utf-8')

            (new_bundle / 'video.mp4').write_bytes(b'new-mp4')
            (new_bundle / 'thumbnail.png').write_bytes(b'png-bytes')
            (new_bundle / 'metadata.json').write_text(json.dumps({
                'version': 1,
                'content_mode': 'short',
                'video_format': 'short',
                'created_at': new_ts,
                'topic': {'id': 'money-30'},
                'script': {'title': 'Fresh Short'},
                'video_file': 'video.mp4',
                'thumbnail_file': 'thumbnail.png',
            }), encoding='utf-8')

            # Archive old item at old timestamp, then archive new item at `now` -> old item >3d is pruned.
            old_info = archive_bundle(old_bundle, archive_dir=archive_dir, now=now - timedelta(days=4))
            self.assertTrue(old_info['archived'])
            old_entry_path = Path(old_info['entry_dir'])
            self.assertTrue(old_entry_path.exists())

            new_info = archive_bundle(
                new_bundle,
                archive_dir=archive_dir,
                publish_results={'youtube': {'status': 'published', 'video_id': 'yt123'}},
                now=now,
            )
            self.assertTrue(new_info['archived'])
            self.assertFalse(old_entry_path.exists())
            new_entry_path = Path(new_info['entry_dir'])
            self.assertTrue((new_entry_path / 'video.mp4').exists())
            self.assertTrue((new_entry_path / 'thumbnail.png').exists())
            self.assertTrue((new_entry_path / 'metadata.json').exists())

            idx = json.loads((archive_dir / 'index.json').read_text(encoding='utf-8'))
            self.assertEqual(idx['retention_days'], 3)
            self.assertEqual(len(idx['entries']), 1)
            self.assertEqual(idx['entries'][0]['topic_id'], 'money-30')
            self.assertEqual(idx['entries'][0]['platforms']['youtube']['video_id'], 'yt123')

            # Re-archiving the same bundle updates it in place rather than duplicating.
            dedup_info = archive_bundle(
                new_bundle,
                archive_dir=archive_dir,
                publish_results={
                    'youtube': {'status': 'published', 'video_id': 'yt123'},
                    'instagram': {'status': 'published', 'media_id': 'ig456'},
                },
                now=now,
            )
            self.assertEqual(dedup_info['active_count'], 1)
            kept = prune_archive(archive_dir, now=now + timedelta(days=4))
            self.assertEqual(kept, [])
            self.assertFalse(new_entry_path.exists())


if __name__ == '__main__':
    unittest.main()
