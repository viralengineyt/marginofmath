from __future__ import annotations

from urllib.error import HTTPError

import engine.open_llm as open_llm
import engine.weekly_episode as weekly_episode


def _sample_plan() -> dict:
    return {
        'duration_tier': 'standard_longform',
        'stages': '4 acts',
        'min_stages': 4,
        'duration_sec': [480, 540],
        'target_words': 1350,
        'word_count': [1200, 1500],
        'scene_count': [8, 12],
        'target_mid_sec': 510,
        'pilot_id': '',
        'is_pilot': False,
        'topic': {
            'id': 'free_shipping_threshold',
            'title': 'Why Free Shipping Costs You $320 a Year',
            'topic_pillar': 'everyday_traps',
        },
        'thumbnail_archetype': 'split_contrast',
        'thumbnail_variant': 'split_contrast_v1',
    }


def _sample_models() -> dict:
    return {
        'agents': {
            'script': {'primary': 'open:reasoning', 'fallback': 'open:fast'},
            'critic': {'primary': 'open:reasoning', 'fallback': 'open:fast'},
        }
    }


def test_weekly_episode_draft_falls_back_on_429_and_timeout(monkeypatch):
    def always_fail(*args, **kwargs):
        raise TimeoutError('Read timed out after 120s')

    monkeypatch.setattr(weekly_episode, 'generate_json', always_fail)

    episode = weekly_episode.draft([{'title': 'Prev Episode'}], {}, _sample_models(), plan=_sample_plan())
    assert episode['title']
    assert episode['duration_tier'] == 'standard_longform'
    assert len(episode['scenes']) >= 4
    total_dur = sum(s['duration_sec'] for s in episode['scenes'])
    assert 480 <= total_dur <= 540


def test_weekly_episode_draft_auto_repairs_soft_failures(monkeypatch):
    candidate = {
        'title': 'The $36 vs $44 Delivery Math Trap',
        'scenes': [
            {'act': 1, 'duration_sec': 60, 'spoken_text': 'Furthermore, imagine this: you spend $44.'},
            {'act': 2, 'duration_sec': 60, 'spoken_text': 'Moreover, in conclusion, you lose $320.'},
        ],
    }

    calls = {'n': 0}

    def fake_generate_json(*args, **kwargs):
        calls['n'] += 1
        if calls['n'] % 2 == 1:
            return candidate
        raise HTTPError('https://api.example.com', 429, 'Too Many Requests', {}, None)

    monkeypatch.setattr(weekly_episode, 'generate_json', fake_generate_json)
    monkeypatch.setattr(weekly_episode, 'validate_longform_episode', lambda *a, **kw: None)
    monkeypatch.setattr(weekly_episode, 'validate_title_variety', lambda *a, **kw: None)
    monkeypatch.setattr(weekly_episode, 'validate_opening_variety', lambda *a, **kw: None)

    episode = weekly_episode.draft([{'title': 'Prev Episode'}], {}, _sample_models(), plan=_sample_plan())
    joined = ' '.join(s['spoken_text'] for s in episode['scenes']).lower()
    assert 'furthermore' not in joined
    assert 'moreover' not in joined
    assert 'in conclusion' not in joined
    total_dur = sum(s['duration_sec'] for s in episode['scenes'])
    assert 480 <= total_dur <= 540


def test_open_llm_bypasses_gpt_oss_20b_on_longform(monkeypatch):
    called_models: list[tuple[str, str]] = []

    monkeypatch.setattr(
        open_llm,
        'resolve_model_entries',
        lambda *a, **kw: [
            {'provider': 'groq', 'model': 'openai/gpt-oss-20b'},
            {'provider': 'nvidia', 'model': 'z-ai/glm-5.3-flash'},
        ],
    )
    monkeypatch.setattr(open_llm, '_exhausted_providers', set())
    monkeypatch.setattr(open_llm, '_retired_models', set())
    monkeypatch.setattr(open_llm, '_provider_token', lambda p: 'tok')

    def fake_call(prov, mid, messages, **kwargs):
        called_models.append((prov, mid))
        return '{"ok": true}'

    monkeypatch.setattr(open_llm, '_call_openai_chat', fake_call)

    res = open_llm.generate_open_text(
        prompt='x' * 7000,
        model_spec='open:reasoning',
        response_json=True,
    )
    assert res == '{"ok": true}'
    assert ('groq', 'openai/gpt-oss-20b') not in called_models
    assert ('nvidia', 'z-ai/glm-5.3-flash') in called_models
