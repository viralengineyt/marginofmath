"""The two-paths Short format: the switch, the math checks, and the timing the Remotion template gets."""
from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest
import yaml

from engine.agents import two_paths
from engine.agents.critic_agent import validate_script
from engine.agents.script_agent import validate_short_ai_slop_and_purity


def _cfg():
    with open('config/themes/money_psychology/theme.yaml', encoding='utf-8') as fh:
        return yaml.safe_load(fh)['script']


def test_switch_defaults_to_classic(monkeypatch):
    monkeypatch.delenv('SHORTS_FORMAT', raising=False)
    assert two_paths.short_format() == 'classic'
    monkeypatch.setenv('SHORTS_FORMAT', 'nonsense')
    assert two_paths.short_format() == 'classic'


def test_switch_two_paths_and_mix(monkeypatch):
    monkeypatch.setenv('SHORTS_FORMAT', 'two-paths')
    assert two_paths.short_format() == 'two_paths'
    monkeypatch.setenv('SHORTS_FORMAT', 'mix')
    assert two_paths.short_format(datetime(2026, 12, 18, 11, 3, tzinfo=timezone.utc)) == 'two_paths'
    assert two_paths.short_format(datetime(2026, 12, 18, 2, 35, tzinfo=timezone.utc)) == 'classic'
    assert two_paths.short_format(datetime(2026, 12, 18, 19, 40, tzinfo=timezone.utc)) == 'classic'


@pytest.mark.parametrize('index', [0, 1, 2])
def test_samples_are_consistent_and_pass_the_gates(index):
    script = two_paths.sample_script(index)
    tp = script['two_paths']
    for path in tp['paths']:
        assert path['end'] == tp['budget'] + sum(s['amount'] for s in path['steps'])
    assert tp['gap'] == abs(tp['paths'][0]['end'] - tp['paths'][1]['end'])
    assert script['short_format'] == 'two_paths'
    assert validate_script(_cfg(), script, story_mode=True) == ''
    assert validate_short_ai_slop_and_purity(script) == ''
    rev = next(b for b in script['beats'] if b['story_role'] == 'revelation')
    assert [r['label'] for r in rev['chart']['rows']] == [p['name'] for p in tp['paths']]


def _raw():
    return {
        'budget': 150,
        'currency': '$',
        'period': 'one month',
        'paths': [
            {'name': 'Ava', 'choice': 'Latte every workday', 'steps': [{'label': '22 lattes', 'amount': -110}]},
            {'name': 'Kai', 'choice': 'Beans + Friday treat', 'steps': [{'label': 'Beans', 'amount': -18}, {'label': 'Fridays', 'amount': '-$20'}]},
        ],
        'finley_pick': 'Kai',
        'pick_reason': 'Keeps the treat',
    }


def test_normalize_works_out_totals_and_pick():
    tp, err = two_paths.normalize(_raw())
    assert err == ''
    assert [p['end'] for p in tp['paths']] == [40, 112]
    assert tp['gap'] == 72
    assert tp['finley_pick'] == 1


@pytest.mark.parametrize(
    'mutate',
    [
        lambda r: r['paths'].pop(),
        lambda r: r.__setitem__('budget', 0),
        lambda r: r['paths'][1].__setitem__('name', 'Ava'),
        lambda r: r['paths'][0].__setitem__('steps', []),
        lambda r: r['paths'][0]['steps'][0].__setitem__('amount', 0),
    ],
)
def test_normalize_rejects_broken_blocks(mutate):
    raw = _raw()
    mutate(raw)
    tp, err = two_paths.normalize(raw)
    assert tp is None and err


def test_narration_must_say_the_worked_totals():
    script = two_paths.sample_script(0)
    tp = script['two_paths']
    assert two_paths.check_narration(tp, script['beats']) == ''
    wrong = copy.deepcopy(script['beats'])
    for b in wrong:
        b['spoken_text'] = b['spoken_text'].replace('$112', '$120')
    err = two_paths.check_narration(tp, wrong)
    assert err and '112' in err


def test_apply_drops_the_format_when_the_block_is_broken():
    script = copy.deepcopy(two_paths.SAMPLE_SCRIPTS[0])
    script['two_paths']['paths'][0]['steps'] = []
    err = two_paths.apply(script)
    assert err
    assert script.get('short_format') != 'two_paths'
    assert not two_paths.is_two_paths(script)


def _timeline(script):
    """Fake bridge beats and caption words: one word every 0.3 s, beats back to back."""
    beats, words, t = [], [], 0.0
    for b in script['beats']:
        start = t
        for w in (b['spoken_text'] or '').split():
            words.append({'word': w, 'start': round(t, 3), 'end': round(t + 0.25, 3)})
            t += 0.3
        t = max(t, start + 1.2) + 0.3
        beats.append({'story_role': b['story_role'], 'start': start, 'end': t, 'voice_start': start})
    return beats, words


def test_render_props_times_each_step_to_its_spoken_amount():
    script = two_paths.sample_script(0)
    beats, words = _timeline(script)
    props = two_paths.render_props(script, beats, words)
    assert props['budget'] == 150 and props['gap'] == 72 and props['pick'] == 1
    times = [s['at'] for p in props['paths'] for s in p['steps']]
    assert times == sorted(times)
    assert all(b - a >= 0.69 for a, b in zip(times, times[1:]))
    esc = next(b for b in beats if b['story_role'] == 'escalation')
    pause = next(b for b in beats if b['story_role'] == 'pause')
    assert all(esc['start'] <= t <= pause['start'] for t in times)
    # Ava's $110 lands when "$110" is said
    said = next(w['start'] for w in words if w['word'].startswith('$110'))
    assert abs(props['paths'][0]['steps'][0]['at'] - (said + 0.15)) < 0.01


def test_render_props_is_none_for_classic_scripts():
    script = two_paths.sample_script(0)
    script.pop('short_format')
    beats, words = _timeline(script)
    assert two_paths.render_props(script, beats, words) is None


def test_spoken_pick_decides_the_lane():
    import copy
    script = copy.deepcopy(two_paths.SAMPLE_SCRIPTS[0])
    script['two_paths']['finley_pick'] = 1  # an index the writer may mean from zero
    assert two_paths.apply(script) == ''
    names = [p['name'] for p in script['two_paths']['paths']]
    assert names[script['two_paths']['finley_pick']] == 'Kai'


def test_spelled_out_amounts_in_captions_time_the_price_cards():
    words = 'Max spends one hundred sixty dollars then about twenty eight'.split()
    got = two_paths._caption_numbers([{'word': w, 'start': float(i)} for i, w in enumerate(words)])
    assert got[2] == (2.0, [160.0])
    assert got[3][1] == [] and got[4][1] == []
    assert got[8] == (8.0, [28.0])


def test_finley_is_never_one_of_the_two_people():
    import copy
    raw = copy.deepcopy(two_paths.SAMPLE_SCRIPTS[0]['two_paths'])
    raw['paths'][1]['name'] = 'Finley'
    tp, err = two_paths.normalize(raw)
    assert tp is None and 'Finley' in err


def test_rates_and_returns_stay_out_of_two_paths():
    import copy
    script = copy.deepcopy(two_paths.SAMPLE_SCRIPTS[0])
    script['two_paths']['paths'][1]['choice'] = 'Cash at 7%'
    assert 'rates' in two_paths.apply(script)
    for s in two_paths.SAMPLE_SCRIPTS:
        assert two_paths.apply(copy.deepcopy(s)) == ''
