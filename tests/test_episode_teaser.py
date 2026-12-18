import json
from datetime import datetime, timezone
from pathlib import Path

from engine.agents import episode_teaser as et
from engine.agents.uploader_agent import select_companion_explainer, _build_reach_metadata

NOW = datetime(2026, 12, 19, 19, 30, tzinfo=timezone.utc)


def _write(path: Path, rows):
    path.write_text(json.dumps(rows), encoding='utf-8')
    return path


def _episodes(tmp_path, publish_at='2026-12-19T15:40:00Z', topic_id='money-03'):
    return _write(tmp_path / 'longform.json', [
        {'video_id': 'old1', 'title': 'Old Episode', 'topic_id': 'money-01', 'publish_at': '2026-12-16T14:59:25Z'},
        {'video_id': 'new1', 'title': 'Is a 0% Plan Really Free? | Margin of Math', 'topic_id': topic_id,
         'publish_at': publish_at, 'duration_tier': 'pilot_8_9m', 'duration_sec': 520},
    ])


def test_plans_teaser_for_newest_live_episode_once(tmp_path):
    lf = _episodes(tmp_path)
    hist = _write(tmp_path / 'history.json', [])
    plan = et.plan_teaser(lf, hist, now=NOW)
    assert plan == {'video_id': 'new1', 'title': 'Is a 0% Plan Really Free?', 'topic_id': 'money-03'}
    _write(hist, [{'video_id': 's1', 'teaser_for': 'new1'}])
    assert et.plan_teaser(lf, hist, now=NOW) is None


def test_no_teaser_when_old_unreleased_paused_or_disabled(tmp_path, monkeypatch):
    hist = _write(tmp_path / 'history.json', [])
    assert et.plan_teaser(_episodes(tmp_path, publish_at='2026-12-15T10:00:00Z'), hist, now=NOW) is None
    assert et.plan_teaser(_episodes(tmp_path, publish_at='2026-12-19T21:00:00Z'), hist, now=NOW) is None
    lf = _episodes(tmp_path, topic_id='money-25')
    assert et.plan_teaser(lf, hist, allowed_topic_ids=['money-01', 'money-03'], now=NOW) is None
    monkeypatch.setenv('SHORTS_EPISODE_TEASER', '0')
    assert et.plan_teaser(_episodes(tmp_path), hist, now=NOW) is None


def test_brief_requires_standalone_short_without_click_asks():
    line = et.brief_line({'title': 'Is a 0% Plan Really Free?', 'video_id': 'new1'})
    assert 'stand on its own' in line
    assert 'own Margin Rule' in line
    assert 'do not say "link below"' in line
    script = et.attach({'beats': []}, {'video_id': 'new1'})
    assert script['teaser_for'] == 'new1'
    assert 'teaser_for' not in et.attach({'teaser_for': 'x'}, None)


def test_teaser_short_pairs_with_its_episode_and_names_it(tmp_path):
    lf = _episodes(tmp_path)
    script = {'title': 'Unrelated words', 'teaser_for': 'new1', 'beats': [{'spoken_text': 'x'}]}
    comp = select_companion_explainer(script, longform_path=lf, analytics_state_path=None)
    assert comp['video_id'] == 'new1' and comp['match_reason'] == 'episode_teaser'
    theme_cfg = {'brand': {'name': 'Margin of Math'}, 'publishing': {'disclaimer': 'Educational math.', 'youtube': {}}}
    _, desc, _ = _build_reach_metadata(script, theme_cfg, video_format='short', companion_explainer=comp)
    assert 'on our channel: "Is a 0% Plan Really Free?"' in desc
    assert 'Latest long video' not in desc
