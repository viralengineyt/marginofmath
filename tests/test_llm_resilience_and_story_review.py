import json
from pathlib import Path
import sys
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
        model_calls: list[str] = []
        sleeps: list[float] = []
        attempts_429 = {'count': 0}

        def fake_handler(model: str):
            if model == 'gemini-3.5-flash-lite' and attempts_429['count'] < 2:
                attempts_429['count'] += 1
                raise RuntimeError('429 RESOURCE_EXHAUSTED: rate limit exceeded')
            return types.SimpleNamespace(text='{"ok": true}')

        with (
            patch('engine.llm_client._build_client', side_effect=lambda timeout_sec: _FakeClient(fake_handler, model_calls)),
            patch('engine.llm_client.time.sleep', side_effect=lambda s: sleeps.append(s)),
            patch('engine.llm_client.random.uniform', return_value=1.0),
        ):
            out = llm_client.generate_json(
                prompt='pick',
                model='gemini-3.5-flash-lite',
                fallback_model='gemini-3.5-flash-lite',  # identical fallback deduplicated; still keeps distinct default
                max_retries_per_model=3,
            )

        self.assertEqual(out, {'ok': True})
        self.assertEqual(len(model_calls), 3)
        self.assertEqual(sleeps, [3.0, 5.0])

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


if __name__ == '__main__':
    unittest.main()
