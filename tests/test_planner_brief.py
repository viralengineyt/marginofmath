"""Planner brief: built from analytics, handed to the script and critic agents, never blocks a run."""
import json

import pytest

from engine.agents import critic_agent
from engine.agents.planner_agent import build_video_brief, format_video_brief
from engine.agents.script_packaging_rules import validate_no_unsourced_statistics


def _insights(tmp_path):
    path = tmp_path / 'insights.json'
    path.write_text(json.dumps({
        'videos': [
            {'format': 'short', 'title': 'Bulk-Buy Trap', 'views': 736, 'average_view_percentage': 59.1},
            {'format': 'short', 'title': '0% Plans', 'views': 194, 'average_view_percentage': 74.4},
            {'format': 'short', 'title': 'Cheap Debt Buffer', 'views': 71, 'average_view_percentage': 31.5},
            {'format': 'short', 'title': 'Tiny sample', 'views': 6, 'average_view_percentage': 138.8},
            {'format': 'long', 'title': 'Shipping episode', 'views': 2, 'average_view_percentage': 52.6},
        ],
        'retention_insights': {'avg_end_retention_pct': 18.5, 'hook_guidance': 'Keep hooks tight.'},
    }), encoding='utf-8')
    return path


def test_brief_ranks_channel_videos_and_ignores_tiny_samples(tmp_path):
    brief = build_video_brief({'title': 'Why 0% plans cost more', 'target_visual_recipe': 'receipt_breakdown'}, _insights(tmp_path))
    proven = [r['title'] for r in brief['proven_on_this_channel']]
    assert proven[0] in ('Bulk-Buy Trap', '0% Plans')
    assert 'Tiny sample' not in proven and 'Shipping episode' not in proven
    assert any('18%' in p for p in brief['pacing'])
    assert brief['visual_template'] == 'receipt_breakdown'


def test_brief_survives_missing_analytics(tmp_path):
    brief = build_video_brief({'title': 'x'}, tmp_path / 'missing.json')
    assert brief['proven_on_this_channel'] == []
    text = format_video_brief(brief)
    assert 'central bank' in text and 'tax code' in text


def test_critic_prompt_carries_the_brief(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(critic_agent, 'validate_script', lambda *a, **k: '')
    monkeypatch.setattr(critic_agent, 'validate_short_loop_ending', lambda *a, **k: '')

    def fake_generate_json(prompt, **kwargs):
        seen.setdefault('prompt', prompt)  # the critic's call; the obviousness gate's call comes second
        return {'approved': True, 'reason': 'ok'}

    monkeypatch.setattr(critic_agent, 'generate_json', fake_generate_json)
    theme = {'script': {'critic_prompt_path': 'config/themes/money_psychology/critic_prompt.md'}, 'compliance': {}}
    models = {'agents': {'critic': {'primary': 'x'}}}
    brief = build_video_brief({'title': 'Why 0% plans cost more'}, _insights(tmp_path))
    critic_agent.critique_script(theme, models, {'beats': []}, story_mode=True, brief=brief)
    assert 'The planner set this brief' in seen['prompt']
    assert 'Why 0% plans cost more' in seen['prompt']


@pytest.mark.parametrize('text,flagged', [
    ('Studies show people overspend at checkout', True),
    ('According to one survey, prices rose', True),
    ('70% of adults carry a balance', True),
    ('The average household spends $200 on takeout', True),
    ('A 70% discount on 2 items still costs $30', False),
    ('You pay $45 more over 12 months', False),
])
def test_fact_gate_blocks_untraceable_statistics(text, flagged):
    assert bool(validate_no_unsourced_statistics(text)) is flagged
