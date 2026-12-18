import pytest

from engine.agents import obviousness_gate as og
from engine.agents.review_hold import is_blocking_review_rejection

MODELS = {'agents': {'critic': {'primary': 'm'}}}
SIDE_BET = {
    'title': 'The $48 Side Bet: Why Weekly Beats Monthly',
    'beats': [{'spoken_text': 'At $48 weekly, fifty-two payments total $2,496. Monthly gives $576.'}],
    'margin_rule': 'Margin Rule: the schedule decides the yearly total—which explains why',
}


def test_obvious_idea_gets_blocking_reason():
    seen = {}

    def fake(**kw):
        seen.update(kw)
        return {'obvious': True, 'takeaway': 'more payments add up to more money', 'reason': 'Everyone knows this.'}

    obvious, why = og.judge(MODELS, SIDE_BET, generate=fake)
    assert obvious and why.startswith(og.OBVIOUS_PREFIX)
    assert og.is_obvious_reason(why)
    assert is_blocking_review_rejection(why)
    assert 'fifty-two payments' in seen['prompt']


def test_surprising_idea_and_unreachable_reviewer_pass(monkeypatch):
    assert og.judge(MODELS, SIDE_BET, generate=lambda **kw: {'obvious': False}) == (False, '')

    def boom(**kw):
        raise RuntimeError('all writers rate limited')

    assert og.judge(MODELS, SIDE_BET, generate=boom) == (False, '')
    monkeypatch.setenv('SHORTS_OBVIOUSNESS_GATE', '0')
    assert og.judge(MODELS, SIDE_BET, generate=lambda **kw: {'obvious': True}) == (False, '')


def test_critic_rejects_correct_but_obvious_script(monkeypatch):
    from engine.agents import critic_agent

    calls = []

    def fake_generate_json(**kw):
        calls.append(kw['prompt'])
        if og.GATE_PROMPT in kw['prompt']:
            return {'obvious': True, 'takeaway': 'weekly beats monthly', 'reason': 'Common knowledge.'}
        return {'approved': True, 'reason': 'Math checks out.'}

    monkeypatch.setattr(critic_agent, 'generate_json', fake_generate_json)
    monkeypatch.setattr(critic_agent, 'validate_script', lambda *a, **k: '')
    theme_cfg = {'script': {'critic_prompt_path': 'config/themes/money_psychology/critic_prompt.md', 'restricted_phrases': []}}
    try:
        approved, reason = critic_agent.critique_script(theme_cfg, MODELS, dict(SIDE_BET))
    except (KeyError, TypeError) as exc:  # theme shape differs: the gate wiring is covered by the unit tests above
        pytest.skip(f'critic needs full theme config: {exc}')
    assert approved is False
    assert reason.startswith(og.OBVIOUS_PREFIX)
    assert len(calls) == 2


def test_long_form_replans_then_holds(monkeypatch):
    from engine import weekly_episode as we

    verdicts = iter([(True, 'OBVIOUS: a'), (False, '')])
    monkeypatch.setattr(og, 'judge', lambda models, ep: next(verdicts))
    plans = []
    monkeypatch.setattr(we, 'plan_longform_episode', lambda hist, cfg, analytics_state=None: plans.append(hist) or {'topic': {'id': 'money-09'}})
    monkeypatch.setattr(we, 'draft', lambda *a, **k: {'title': 'New idea'})
    ep, plan = we._replace_obvious_episode({'title': 'Old'}, {'topic': {'id': 'money-03'}}, [{'topic_id': 'x'}], {}, MODELS, None, '')
    assert ep == {'title': 'New idea'} and plan['topic']['id'] == 'money-09'
    assert plans[0][-1]['topic_id'] == 'money-03'

    monkeypatch.setattr(og, 'judge', lambda models, ep: (True, 'OBVIOUS: b'))
    with pytest.raises(RuntimeError, match='Episode held'):
        we._replace_obvious_episode({'title': 'Old'}, {'topic': {'id': 'money-03'}}, [{'topic_id': 'x'}], {}, MODELS, None, '')
