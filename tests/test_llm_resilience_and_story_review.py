import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch

import yaml

for _mod in ('google', 'google.genai', 'google.genai.types', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google'], 'genai', sys.modules['google.genai'])
setattr(sys.modules['google.genai'], 'types', sys.modules['google.genai.types'])
setattr(sys.modules['google.genai.types'], 'GenerateContentConfig', lambda **kw: types.SimpleNamespace(**kw))
setattr(sys.modules['google.genai.types'], 'ThinkingConfig', lambda **kw: types.SimpleNamespace(**kw))
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from engine import llm_client
from engine.agents.critic_agent import validate_script
from engine.agents.director_gate import evaluate_director_gate
from engine.agents.editor_agent import _derive_mute_contrast_choices
from engine.agents.script_memory import load_recent_scripts, record_recent_script
from engine.agents.script_packaging_rules import validate_packaging
from engine.agents.topic_agent import pick_topic
from engine.renderer.design_tokens import instagram_3_4_crop_box, render_instagram_3_4_cover, shorts_safe_boxes


class _FakeModelsAPI:
    def __init__(self, handler, model_calls: list[str]):
        self._handler = handler
        self._model_calls = model_calls

    def generate_content(self, *, model, contents, config=None):
        del contents, config
        self._model_calls.append(model)
        return self._handler(model)


class _FakeClient:
    def __init__(self, handler, model_calls: list[str]):
        self.models = _FakeModelsAPI(handler, model_calls)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _StatusErr(Exception):
    def __init__(self, msg: str, status_code: int):
        super().__init__(msg)
        self.status_code = status_code


class TestLlmResilienceAndStoryReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))
        cls.models_cfg = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))

    def test_503_exponential_backoff_jitter_and_automatic_fallback(self):
        llm_client.reset_gemini_pacing()
        model_calls: list[str] = []
        sleeps: list[float] = []

        def fake_handler(model: str):
            if model == 'gemini-3.8-flash':
                raise _StatusErr('503 UNAVAILABLE: This model is currently experiencing high demand.', 503)
            return types.SimpleNamespace(text='Here is the JSON:\n```json\n{"approved": true, "reason": "ok"}\n```')

        with (
            patch('engine.llm_client._build_client', side_effect=lambda timeout_sec: _FakeClient(fake_handler, model_calls)),
            patch('engine.llm_client.time.sleep', side_effect=lambda s: sleeps.append(s)),
            patch('engine.llm_client.random.uniform', return_value=0.5),
        ):
            res = llm_client.generate_json(
                prompt='review',
                model='gemini-3.8-flash',
                fallback_model='gemini-3.5-flash-lite',
                max_retries_per_model=3,
            )

        self.assertEqual(res, {'approved': True, 'reason': 'ok'})
        self.assertEqual(
            model_calls,
            ['gemini-3.8-flash', 'gemini-3.8-flash', 'gemini-3.8-flash', 'gemini-3.5-flash-lite'],
        )
        # Exponential backoff (2s, 4s) + jitter (0.5s) -> 2.5s, 4.5s
        self.assertEqual(sleeps, [2.5, 4.5])

    def test_429_transient_retry_and_distinct_model_fallbacks_in_config(self):
        llm_client.reset_gemini_pacing()
        model_calls: list[str] = []
        sleeps: list[float] = []

        def fake_handler(model: str):
            if model in ('gemma-4-31b-it', 'gemma-4-26b-a4b-it', 'gemini-3.5-flash-lite'):
                raise RuntimeError('429 RESOURCE_EXHAUSTED: rate limit exceeded')
            return types.SimpleNamespace(text='{"ok": true}')

        with (
            patch('engine.llm_client._build_client', side_effect=lambda timeout_sec: _FakeClient(fake_handler, model_calls)),
            patch('engine.llm_client.time.sleep', side_effect=lambda s: sleeps.append(s)),
            patch('engine.llm_client.random.uniform', return_value=0.25),
        ):
            out = llm_client.generate_json(
                prompt='pick',
                model='gemini:text',
                max_retries_per_model=3,
            )
            # Immediate rotation on HTTP 429 walks the full High-Throughput Text chain with 0 retry sleeps.
            self.assertEqual(out, {'ok': True})
            self.assertEqual(
                model_calls,
                ['gemma-4-31b-it', 'gemma-4-26b-a4b-it', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'],
            )
            self.assertEqual(sleeps, [])

            # Second consecutive Gemini call within the same run enforces >= 2.5s spacing jitter.
            out2 = llm_client.generate_json(prompt='pick again', model='gemini:text')
            self.assertEqual(out2, {'ok': True})
            self.assertEqual(len(sleeps), 1)
            self.assertGreaterEqual(sleeps[0], 2.5)

        # Verify High-IQ Multimodal and High-Throughput Text chains in models.yaml & zero deprecated models.
        g_chains = self.models_cfg['gemini_chains']
        self.assertEqual(
            [g_chains['multimodal']['primary'], *g_chains['multimodal']['fallbacks']],
            ['gemini-4-hydrogen', 'gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3-flash'],
        )
        self.assertEqual(
            [g_chains['text']['primary'], *g_chains['text']['fallbacks']],
            ['gemma-4-31b-it', 'gemma-4-26b-a4b-it', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'],
        )

        # Verify multimodal chain immediate 429 rotation via generate_vision_json.
        llm_client.reset_gemini_pacing()
        vision_calls: list[str] = []
        with TemporaryDirectory() as tmp:
            img_path = Path(tmp) / 'strip.png'
            img_path.write_bytes(b'PNG')
            with (
                patch('engine.llm_client._build_client', side_effect=lambda timeout_sec: _FakeClient(
                    lambda m: (_ for _ in ()).throw(RuntimeError('429 RESOURCE_EXHAUSTED')) if m != 'gemini-3-flash' else types.SimpleNamespace(text='{"new_rules": []}'),
                    vision_calls,
                )),
                patch('engine.llm_client.time.sleep'),
            ):
                vis_out = llm_client.generate_vision_json('audit', img_path)
            self.assertEqual(vis_out, {'new_rules': []})
            self.assertEqual(
                vision_calls,
                ['gemini-4-hydrogen', 'gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3-flash'],
            )

        for agent_name, agent_cfg in self.models_cfg['agents'].items():
            self.assertNotEqual(
                agent_cfg['primary'],
                agent_cfg['fallback'],
                f'Agent {agent_name!r} primary and fallback must be distinct models.',
            )

    def test_story_short_without_choices_or_badge_and_none_badge_passes_review(self):
        script = {
            'title': 'Pay Off a 4% Loan or Keep $4,000 Cash?',
            'description': 'Finley checks whether draining a $4,000 cash buffer to clear a 4% car loan helps or hurts.',
            'tags': ['debt vs savings', 'emergency fund', 'US personal finance'],
            'margin_rule': 'Margin Rule: protect your emergency cash buffer before prepaying low-rate debt.',
            'beats': [
                {
                    'story_role': 'hook',
                    'spoken_text': 'Clearing a four percent car loan can leave you flat broke.',
                    'badge_text': '',
                    'scene': 'living_room_storm',
                    'pose': 'neutral',
                    'camera_motion': 'steady',
                    'pause_after_sec': 0.5,
                },
                {
                    'story_role': 'escalation',
                    'spoken_text': (
                        'You saved four thousand dollars while carrying four thousand on a four percent car loan. '
                        'Wiping out the balance feels great on Friday, until a two thousand dollar car repair hits '
                        'next Tuesday with zero cash left.'
                    ),
                    'badge_text': None,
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
                        'Prepaying four thousand dollars at four percent saves one hundred sixty dollars a year, '
                        'while putting two thousand on a twenty four percent card adds four hundred eighty dollars.'
                    ),
                    'badge_text': 'Annual interest risk',
                    'scene': 'explainer',
                    'pose': 'explaining_chart_left',
                    'camera_motion': 'steady',
                    'pause_after_sec': 0.25,
                    'chart': {
                        'side': 'left',
                        'title': 'Annual interest',
                        'equations': ['4% on $4,000', '24% on $2,000'],
                        'rows': [
                            {'label': 'Loan saved', 'value': '$160/yr'},
                            {'label': 'Card cost', 'value': '$480/yr'},
                        ],
                    },
                },
                {
                    'story_role': 'payoff',
                    'spoken_text': 'Keeping your four thousand cash buffer saves three times more than rushing a low-rate loan.',
                    'badge_text': '',
                    'scene': 'explainer',
                    'pose': 'confident',
                    'camera_motion': 'steady',
                    'pause_after_sec': 0.2,
                },
            ],
        }
        # Valid both with explicit story_mode=False (clear stake) and story_mode=True (when word count >=108).
        self.assertEqual(validate_script(self.theme_cfg['script'], script, story_mode=False), '')
        self.assertTrue(evaluate_director_gate(self.theme_cfg, script, check_media=False).passed)

        gemini_md = Path('GEMINI.md').read_text(encoding='utf-8')
        self.assertLessEqual(len(gemini_md.splitlines()), 35)
        self.assertNotIn('2026-12-08', gemini_md)

    def test_openweights_fallback_on_gemini_exhaustion_and_backward_compat(self):
        class ServerError(Exception):
            pass

        class ClientError(Exception):
            def __init__(self, msg: str, status_code: int):
                super().__init__(msg)
                self.status_code = status_code

        self.assertTrue(llm_client._is_transient_error(ServerError('unavailable')))
        self.assertTrue(llm_client._is_transient_error(ClientError('rate limit', 429)))
        self.assertFalse(llm_client._is_transient_error(ClientError('bad request', 400)))

        # When OPENWEIGHTS_* are unset, exhausted Gemini raises RuntimeError (backward compatible)
        with (
            patch.dict(os.environ, {'OPENWEIGHTS_API_KEY': '', 'OPENWEIGHTS_BASE_URL': '', 'OPENWEIGHTS_MODEL': ''}),
            patch('engine.llm_client._build_client', side_effect=lambda timeout_sec: _FakeClient(lambda m: (_ for _ in ()).throw(ServerError('503 UNAVAILABLE')), [])),
            patch('engine.llm_client.time.sleep'),
        ):
            with self.assertRaises(RuntimeError):
                llm_client.generate_json(prompt='hi', model='gemini-3.8-flash', max_retries_per_model=2)

        # When OPENWEIGHTS_* are configured, Gemini exhaustion triggers OpenAI-compatible fallback with JSON repair
        calls: list[dict] = []

        class _FakeHTTPResp:
            def __init__(self, payload: dict):
                self._raw = json.dumps(payload).encode('utf-8')

            def read(self) -> bytes:
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        def fake_urlopen(req, timeout=60):
            del timeout
            body = json.loads(req.data.decode('utf-8'))
            calls.append({'url': req.full_url, 'auth': req.headers.get('Authorization'), 'body': body})
            if len(calls) == 1:
                return _FakeHTTPResp({'choices': [{'message': {'content': 'not valid json'}}]})
            return _FakeHTTPResp({'choices': [{'message': {'content': '<think>ok</think>\n{"approved": true, "provider": "openweights"}'}}]})

        with (
            patch.dict(os.environ, {
                'OPENWEIGHTS_API_KEY': 'ow-secret',
                'OPENWEIGHTS_BASE_URL': 'https://openweights.example.com/v1',
                'OPENWEIGHTS_MODEL': 'qwen/qwen3-32b',
            }),
            patch('engine.llm_client._build_client', side_effect=lambda timeout_sec: _FakeClient(lambda m: (_ for _ in ()).throw(ServerError('503 UNAVAILABLE')), [])),
            patch('engine.llm_client.urlopen', side_effect=fake_urlopen),
            patch('engine.llm_client.time.sleep'),
        ):
            out = llm_client.generate_json(prompt='review', model='gemini-3.8-flash', max_retries_per_model=2)

        self.assertEqual(out, {'approved': True, 'provider': 'openweights'})
        self.assertEqual(calls[0]['url'], 'https://openweights.example.com/v1/chat/completions')
        self.assertEqual(calls[0]['auth'], 'Bearer ow-secret')
        self.assertEqual(calls[0]['body']['model'], 'qwen/qwen3-32b')
        self.assertEqual(len(calls), 2)

    def test_story_short_validation_chart_pose_k_suffix_ypp_and_ig_3_4(self):
        # 1. $4K headline matches spelled-out "four thousand" and rejects fake advisor / guaranteed-return claims
        self.assertEqual(
            validate_packaging(
                'Why $4K Cash Beats Paying a 4% Loan',
                'Clearing a four thousand dollar loan at four percent can backfire.',
                'Margin Rule: keep your emergency cash buffer before prepaying low-rate debt.',
                'Why $4K Cash Beats Paying a 4% Loan. Clearing four thousand dollars at four percent risks a $2,000 card bill.',
                video_format='short',
            ),
            '',
        )
        ypp_err = validate_packaging(
            'Why $4K Cash Beats Paying a 4% Loan',
            'As your financial advisor, I promise a guaranteed return on $4,000.',
            'Margin Rule: protect your emergency cash buffer before prepaying low-rate debt.',
            'As your financial advisor, I promise a guaranteed return on four thousand dollars at four percent.',
            video_format='short',
        )
        self.assertIn('animated educational character', ypp_err)

        # 2. Chart pose without chart data is rejected; Frame-1 mute contrast derives cleanly when choices omitted
        bad_pose_script = {
            'title': 'Why $4K Cash Beats Paying a 4% Loan',
            'description': 'Finley checks whether draining $4,000 cash for a 4% car loan helps or hurts.',
            'tags': ['debt vs savings', 'emergency fund', 'US personal finance'],
            'margin_rule': 'Margin Rule: protect your emergency cash buffer before prepaying low-rate debt.',
            'beats': [
                {
                    'story_role': 'hook',
                    'spoken_text': 'Clearing four thousand dollars on a four percent loan leaves zero cash.',
                    'badge_text': '',
                    'scene': 'living_room_storm',
                    'pose': 'neutral',
                    'camera_motion': 'steady',
                    'pause_after_sec': 0.5,
                },
                {
                    'story_role': 'escalation',
                    'spoken_text': (
                        'You saved four thousand dollars in checking while carrying four thousand on a four percent '
                        'car loan. Wiping out that balance on payday feels responsible until a surprise two thousand '
                        'dollar transmission repair hits next Tuesday with zero cash left.'
                    ),
                    'badge_text': '',
                    'scene': 'living_room_storm',
                    'pose': 'explaining_chart_left',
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
                        'Four percent on four thousand dollars saves one hundred sixty dollars a year, while putting '
                        'two thousand dollars onto a twenty four percent credit card costs four hundred eighty dollars '
                        'every year in interest.'
                    ),
                    'badge_text': '',
                    'scene': 'explainer',
                    'pose': 'explaining',
                    'camera_motion': 'steady',
                    'pause_after_sec': 0.25,
                },
                {
                    'story_role': 'payoff',
                    'spoken_text': 'Keeping your four thousand cash buffer saves three times more than rushing a low-rate loan.',
                    'badge_text': '',
                    'scene': 'explainer',
                    'pose': 'confident',
                    'camera_motion': 'steady',
                    'pause_after_sec': 0.2,
                },
            ],
        }
        self.assertIn('chart poses only with chart data', validate_script(self.theme_cfg['script'], bad_pose_script))
        derived = _derive_mute_contrast_choices(bad_pose_script['beats'], bad_pose_script)
        self.assertIsNotNone(derived)
        self.assertEqual(len(derived), 2)

        # 3. Optional Instagram 3:4 (1080x1440) center-safe zones stay inside (0, 240, 1080, 1680)
        ig_theme = {
            **self.theme_cfg,
            'visuals': {**self.theme_cfg['visuals'], 'instagram_3_4_safe': True},
        }
        ig_boxes = shorts_safe_boxes(ig_theme)
        ig_crop = instagram_3_4_crop_box(1080, 1920)
        self.assertEqual(ig_crop, (0, 240, 1080, 1680))
        for zone_box in ig_boxes.values():
            self.assertGreaterEqual(zone_box[1], ig_crop[1])
            self.assertLessEqual(zone_box[3], ig_crop[3])
        good_script = json.loads(json.dumps(bad_pose_script))
        good_script['beats'][1]['pose'] = 'stressed'
        ig_gate = evaluate_director_gate(ig_theme, good_script, check_media=False)
        self.assertTrue(ig_gate.passed, ig_gate.reasons)

        from PIL import Image
        cover = render_instagram_3_4_cover(Image.new('RGB', (1080, 1920), (250, 249, 245)))
        self.assertEqual(cover.size, (1080, 1440))

    def test_persistent_deduplication_ledger_blocks_repeated_premise_and_numbers(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            hist = tmp_dir / 'history.json'
            recent = tmp_dir / 'recent_scripts.json'
            hist.write_text('[]', encoding='utf-8')
            record_recent_script(
                {
                    'title': 'Why a $14 Filler Raises a $6 Shipping Bill to $44',
                    'description': 'Adding a $14 item to dodge a $6 shipping fee costs $8 extra.',
                    'beats': [
                        {'story_role': 'hook', 'spoken_text': 'Spend fourteen dollars to save six?', 'scene': 'checkout_counter'},
                        {'story_role': 'payoff', 'spoken_text': 'Margin Rule: pay the six dollar fee.', 'scene': 'explainer'},
                    ],
                },
                topic={'id': 'shipping-threshold', 'idea': 'Shipping fee vs filler', 'scenario': 'Cart at $30 with $6 shipping vs $14 soap'},
                path=recent,
                history_path=hist,
            )
            entries = load_recent_scripts(recent, hist)
            self.assertEqual(len(entries), 1)
            self.assertIn('premise', entries[0])
            self.assertIn('$14', entries[0]['key_numbers'])

            models_cfg = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))
            # First candidate reuses the same numbers ($14 / $6) -> rejected, second candidate accepted
            responses = [
                {
                    'title': 'Pay $6 or $14 at Checkout',
                    'contrarian_objection': 'Spend $14 to avoid $6 shipping?',
                    'scenario': 'Cart at $30 with $6 shipping vs $14 soap',
                    'math_insight': '$36 vs $44',
                },
                {
                    'title': 'Why $19 Monthly Streaming Hits $228 a Year',
                    'contrarian_objection': 'Nineteen dollars a month drains two twenty eight a year.',
                    'scenario': 'Unused gym and streaming memberships renewing at $19 monthly',
                    'math_insight': '$19 x 12 = $228 per year',
                },
            ]
            with patch('engine.agents.topic_agent.generate_json', side_effect=responses):
                picked = pick_topic(self.theme_cfg, models_cfg, hist, recent_scripts_path=recent)
            self.assertEqual(picked['title'], 'Why $19 Monthly Streaming Hits $228 a Year')

    def test_snap_paced_audio_trim_and_rhythmic_bed(self):
        from array import array
        import math
        import subprocess
        import wave
        from engine.renderer.audio_mixer import _ffprobe_duration, mix_soundtrack, trim_and_pace_segment
        from engine.renderer.design_tokens import ffmpeg_bin

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src_wav = tmp_dir / 'raw.wav'
            sr = 24000
            dur = 2.0
            samples = array('h', [0] * int(sr * dur))
            # Two spoken words at [0.10, 0.45] and [0.95, 1.35] separated by a 0.50s dead gap.
            for t0, t1 in ((0.10, 0.45), (0.95, 1.35)):
                for i in range(int(t0 * sr), int(t1 * sr)):
                    samples[i] = int(9000 * math.sin(2 * math.pi * 320 * i / sr))
            with wave.open(str(src_wav), 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(samples.tobytes())

            raw_marks = [
                {'word': 'Sentence', 'start': 0.10, 'end': 0.25},
                {'word': 'one.', 'start': 0.26, 'end': 0.45},
                {'word': 'Sentence', 'start': 0.95, 'end': 1.15},
                {'word': 'two.', 'start': 1.16, 'end': 1.35},
            ]
            out_wav = tmp_dir / 'paced.wav'
            adj_marks, adj_trim = trim_and_pace_segment(
                src_wav, out_wav, raw_marks,
                lead_pad=0.02, tail_pad=0.08, max_breath_sec=0.11, tempo=1.06, sample_rate=str(sr),
            )
            self.assertEqual(len(adj_marks), 4)
            gap_after = adj_marks[2]['start'] - adj_marks[1]['end']
            self.assertTrue(0.08 <= gap_after <= 0.14, f'Expected tight 0.08-0.14s breath, got {gap_after:.3f}s')
            wav_dur = _ffprobe_duration(out_wav)
            self.assertLess(wav_dur, 1.10)
            self.assertLessEqual(adj_marks[-1]['end'] - adj_trim, wav_dur + 0.02)

            concat_txt = tmp_dir / 'concat.txt'
            concat_txt.write_text(f"file '{out_wav.name}'\n", encoding='utf-8')
            out_m4a = tmp_dir / 'mix.m4a'
            mix_soundtrack(
                concat_txt, out_m4a, str(sr),
                [{'story_role': 'hook', 'start': 0.0, 'end': 0.5},
                 {'story_role': 'revelation', 'start': 0.5, 'end': wav_dur}],
                wav_dur, True, rhythmic_bed_db=-28.0,
            )
            self.assertTrue(out_m4a.exists() and out_m4a.stat().st_size > 1000)

    def test_ffmpeg_camera_push_in_and_reveal_punch_in(self):
        import subprocess
        from engine.renderer.compositor import build_ffmpeg_camera_vf, render_frame
        from engine.renderer.design_tokens import ffmpeg_bin

        vf = build_ffmpeg_camera_vf(1080, 1920, duration_sec=48.0, max_zoom=1.05, punch_times=[18.2, 34.5])
        self.assertIn('eval=frame', vf)
        self.assertIn('crop=w=1080:h=1920', vf)
        subprocess.run(
            [ffmpeg_bin(), '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=#FAF9F5:s=1080x1920:d=0.4', '-vf', vf, '-f', 'null', '-'],
            check=True,
        )
        frame = render_frame(
            self.theme_cfg, 'explainer', 'explaining', '10-yr cost', 'Small fees compound.', True, 12,
            camera_motion='punch_in', beat_progress=0.25, shot_role='revelation', shot_time=0.25, shot_span=2.0,
        )
        self.assertEqual(frame.size, (1080, 1920))
        for pt in ((5, 5), (1074, 5), (5, 1914), (1074, 1914)):
            r, g, b = frame.getpixel(pt)
            self.assertGreaterEqual(r, 210)
            self.assertGreaterEqual(g, 205)
            self.assertGreaterEqual(b, 195)

    def test_hybrid_title_58_limit_series_continuity_and_pre_publish_gate(self):
        from engine.agents.script_packaging_rules import validate_pre_publish_gate
        from engine.agents.uploader_agent import _build_reach_metadata

        over_58 = {
            'title': 'Why Paying Off a $4,000 Car Loan Early Can Cost Much More Than Cash',
            'description': 'Finley compares paying a $4,000 car loan at 4% against holding cash.',
            'tags': ['car loan', 'cash buffer', 'personal finance'],
            'beats': [
                {'story_role': 'hook', 'scene': 'office_desk', 'pose': 'neutral', 'camera_motion': 'steady',
                 'spoken_text': 'Pay four thousand debt or keep cash?', 'badge_text': '$4K vs 4%', 'pause_after_sec': 0.5},
                {'story_role': 'escalation', 'scene': 'office_desk', 'pose': 'stressed', 'camera_motion': 'steady',
                 'spoken_text': 'Paying off a four thousand dollar loan feels clean until an unexpected car repair forces high-rate borrowing on your credit card right next month when checking is dry.',
                 'badge_text': '', 'pause_after_sec': 0.2},
                {'story_role': 'pause', 'scene': 'thinking_pause', 'pose': 'thinking', 'camera_motion': 'steady',
                 'spoken_text': '', 'badge_text': '', 'pause_after_sec': 0.5},
                {'story_role': 'revelation', 'scene': 'explainer', 'pose': 'explaining_chart_right', 'camera_motion': 'steady',
                 'spoken_text': 'Four percent on four thousand dollars costs one hundred sixty dollars a year, while a twenty four percent card repair costs four hundred eighty dollars a year.',
                 'badge_text': '', 'pause_after_sec': 0.2,
                 'chart': {'side': 'right', 'title': 'Annual cost', 'rows': [{'label': '4% loan', 'value': '$160/yr'}, {'label': '24% card', 'value': '$480/yr'}]}},
                {'story_role': 'payoff', 'scene': 'explainer', 'pose': 'confident', 'camera_motion': 'steady',
                 'spoken_text': 'Keep your emergency reserve intact before prepaying a low four percent car balance so one sudden bill never triples your annual interest cost.',
                 'badge_text': '', 'pause_after_sec': 0.2},
            ],
        }
        err = validate_script(self.theme_cfg['script'], over_58, story_mode=True)
        self.assertIn('58 characters', err)

        bundle_meta = {
            'created_at': '2026-12-12T10:00:00+00:00',
            'script': {**over_58, 'title': 'Pay Off a 4% Loan or Keep $4,000 Cash?'},
            'topic': {'id': 'money-01', 'scenario': 'Fresh 4% loan vs $4,000 reserve dilemma'},
        }
        self.assertEqual(
            validate_pre_publish_gate(
                bundle_meta,
                recent_scripts=[{'bundle_created_at': '2026-12-12T10:00:00+00:00', 'title': 'Pay Off a 4% Loan or Keep $4,000 Cash?'}],
            ),
            '',
        )
        dup_err = validate_pre_publish_gate(
            bundle_meta,
            recent_scripts=[{'bundle_created_at': '2026-12-10T10:00:00+00:00', 'title': 'Pay Off a 4% Loan or Keep $4,000 Cash?'}],
        )
        self.assertIn('duplicate title', dup_err.lower())

        with TemporaryDirectory() as tmp:
            lf_path = Path(tmp) / 'longform.json'
            lf_path.write_text(json.dumps([{'video_id': 'prev123', 'title': 'Why Idle Cash Quietly Loses Value'}]), encoding='utf-8')
            _, long_desc, _ = _build_reach_metadata(
                {'title': 'Pay Off a $4,000 4% Loan or Keep Cash?', 'description': '3-act household study.', 'tags': ['debt vs cash'], 'scenes': [{'spoken_text': 'hi'}]},
                self.theme_cfg,
                video_format='long',
                longform_path=lf_path,
            )
            self.assertIn('Margin of Math Money Series (Episode 2)', long_desc)
            self.assertNotIn('youtu.be', long_desc)

    def test_analytics_streak_winner_3x_median_detection_and_followup_variations(self):
        from datetime import datetime, timedelta, timezone
        import analytics_loop
        from engine.agents.strategy_store import load_strategy_weights, record_video_upload

        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_path = tmp_dir / 'analytics_state.json'
            weights_path = tmp_dir / 'strategy_weights.json'
            rules_path = tmp_dir / 'learned_edit_rules.md'
            rules_path.write_text('# Rules\n\n## Active Rules\n- Locked rule.\n', encoding='utf-8')
            weights_path.write_text(Path('strategy_weights.json').read_text(encoding='utf-8'), encoding='utf-8')
            now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
            for idx, (vid, pillar) in enumerate([
                ('v_base1', 'hidden_fees'),
                ('v_base2', 'unit_price_math'),
                ('v_win', 'savings_vs_investing'),
            ]):
                record_video_upload(
                    video_id=vid,
                    publish_timestamp=(now - timedelta(days=3 + idx)).isoformat(),
                    video_format='short',
                    topic_pillar=pillar,
                    hook_pattern='binary_choice_question',
                    visual_recipe='comparison_cards',
                    duration_sec=49.0,
                    title=f'Video {vid}',
                    state_path=state_path,
                )
            csv_path = tmp_dir / 'report.csv'
            csv_path.write_text(
                'Content,Video title,Views,Engaged views,Stayed to watch (%),Average view duration,Average percentage viewed,Subscribers\n'
                'v_base1,Video v_base1,180,120,66.7,0:31,64.0,1\n'
                'v_base2,Video v_base2,200,140,70.0,0:32,66.0,2\n'
                'v_win,Video v_win,720,580,80.5,0:44,89.0,14\n',
                encoding='utf-8',
            )
            res = analytics_loop.run_analytics_loop(
                dry_run=False, state_path=state_path, weights_path=weights_path, rules_path=rules_path, csv_path=csv_path, now=now,
            )
            winners = res['streak_winners']['winners']
            self.assertEqual(len(winners), 1)
            self.assertEqual(winners[0]['video_id'], 'v_win')
            self.assertGreaterEqual(winners[0]['median_multiple'], 3.0)
            var_types = {v['variation_type'] for v in winners[0]['followup_variations']}
            self.assertIn('us_uk_currency_flip', var_types)
            self.assertIn('stakes_rung_escalation', var_types)
            self.assertIn('longform_series_deep_dive', var_types)
            persisted = load_strategy_weights(weights_path)
            self.assertEqual(persisted['streak_winners']['winners'][0]['video_id'], 'v_win')


if __name__ == '__main__':
    unittest.main()
