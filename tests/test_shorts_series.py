"""Two-part Shorts: which part a Short is, what the brief asks for, and what the upload says."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import types

import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from engine.agents import series
from engine.agents.uploader_agent import _build_reach_metadata
from engine.renderer.remotion_bridge import _series_props

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def _history(tmp_path, rows):
    path = tmp_path / 'history.json'
    path.write_text(json.dumps(rows), encoding='utf-8')
    return path


def _row(hours_ago, video_id, series_info=None, **extra):
    row = {
        'video_id': video_id,
        'title': f'Title {video_id}',
        'topic_id': f'topic-{video_id}',
        'created_at': (NOW - timedelta(hours=hours_ago)).isoformat(),
        **extra,
    }
    if series_info:
        row['series'] = series_info
    return row


def test_no_history_plans_a_part_one(tmp_path):
    plan = series.plan_series(tmp_path / 'missing.json', now=NOW)
    assert plan == {'part': 1, 'id': 's202612181200'}


def test_part_two_follows_an_owed_part_one_even_after_a_normal_short(tmp_path):
    path = _history(tmp_path, [
        _row(10, 'a', {'part': 1, 'id': 's1', 'next_part': 'What if you wait ten more years?'},
             title='Why waiting costs you (Part 1) | Margin of Math'),
        _row(5, 'b'),
    ])
    plan = series.plan_series(path, now=NOW)
    assert plan['part'] == 2
    assert plan['id'] == 's1'
    assert plan['topic_id'] == 'topic-a'
    assert plan['part1_title'] == 'Why waiting costs you'
    assert plan['next_part'] == 'What if you wait ten more years?'


def test_no_new_part_one_within_twenty_hours_of_the_last(tmp_path):
    path = _history(tmp_path, [
        _row(10, 'a', {'part': 1, 'id': 's1', 'next_part': 'What if you wait?'}),
        _row(6, 'b', {'part': 2, 'id': 's1'}),
    ])
    assert series.plan_series(path, now=NOW) is None
    later = NOW + timedelta(hours=11)
    assert series.plan_series(path, now=later)['part'] == 1


def test_owed_part_two_expires_after_seventy_two_hours(tmp_path):
    path = _history(tmp_path, [_row(80, 'a', {'part': 1, 'id': 's1', 'next_part': 'What if you wait?'})])
    assert series.plan_series(path, now=NOW)['part'] == 1


def test_switch_turns_the_series_off(tmp_path, monkeypatch):
    monkeypatch.setenv('SHORTS_SERIES', '0')
    assert series.plan_series(tmp_path / 'missing.json', now=NOW) is None


def test_clean_next_part_strips_prefix_and_refuses_engagement_asks():
    assert series.clean_next_part('Part 2: what if you wait ten more years?') == 'What if you wait ten more years?'
    assert series.clean_next_part('Subscribe for part 2') == ''
    assert series.clean_next_part('x' * 80) == ''
    assert series.clean_next_part(None) == ''


def test_attach_needs_a_usable_question_for_part_one():
    plan = {'part': 1, 'id': 's1'}
    plain = series.attach({'title': 't', 'series': {'part': 9}}, plan)
    assert 'series' not in plain
    labelled = series.attach({'title': 't', 'next_part': 'What if the price doubles?'}, plan)
    assert labelled['series'] == {'part': 1, 'id': 's1', 'next_part': 'What if the price doubles?'}
    part2 = series.attach({'title': 't'}, {'part': 2, 'id': 's1', 'part1_title': 'First', 'part1_video_id': 'a'})
    assert part2['series']['part'] == 2 and part2['series']['part1_title'] == 'First'
    assert series.attach({'title': 't'}, None) == {'title': 't'}


def test_brief_lines_keep_parts_short_and_never_ask_to_subscribe():
    one = series.brief_line({'part': 1, 'id': 's1'})
    two = series.brief_line({'part': 2, 'id': 's1', 'part1_title': 'First', 'next_part': 'What if you wait?'})
    for line in (one, two):
        assert '30 to 40 seconds' in line
        assert 'Do not ask viewers to subscribe' in line
    assert 'next_part' in one
    assert 'What if you wait?' in two and 'First' in two
    assert series.brief_line(None) == ''


def test_render_props_show_the_part_and_part_two_teaser():
    assert _series_props({}) is None
    assert _series_props({'series': {'part': 1, 'id': 's', 'next_part': 'What if?'}}) == {'part': 1, 'nextPart': 'What if?'}
    assert _series_props({'series': {'part': 2, 'id': 's'}})['part'] == 2


def test_upload_title_and_description_name_the_part():
    theme_cfg = yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))
    base = {'title': 'Why waiting costs you', 'description': 'A short money math example.', 'tags': ['money math', 'saving', 'habits']}
    title, desc, _ = _build_reach_metadata(
        {**base, 'series': {'part': 1, 'id': 's1', 'next_part': 'What if you wait ten more years?'}},
        theme_cfg, video_format='short',
    )
    assert title.endswith('(Part 1)')
    assert 'Part 2 is next: What if you wait ten more years?' in desc
    title2, desc2, _ = _build_reach_metadata(
        {**base, 'series': {'part': 2, 'id': 's1', 'part1_title': 'Why waiting costs you'}},
        theme_cfg, video_format='short',
    )
    assert title2.endswith('(Part 2)')
    assert 'Part 1: Why waiting costs you' in desc2
    _, plain_desc, _ = _build_reach_metadata(base, theme_cfg, video_format='short')
    assert 'comment' not in plain_desc.lower()


class _FakeVideos:
    def __init__(self, snippets):
        self.snippets = snippets
        self.updates = []

    def list(self, part, id):
        snip = self.snippets.get(id)
        return types.SimpleNamespace(execute=lambda: {'items': [{'snippet': dict(snip)}]} if snip else {'items': []})

    def update(self, part, body):
        self.updates.append(body)
        return types.SimpleNamespace(execute=lambda: {})


class _FakeYouTube:
    def __init__(self, snippets):
        self._videos = _FakeVideos(snippets)

    def videos(self):
        return self._videos


def _part1_snippet():
    return {
        'title': 'Why waiting costs you (Part 1)',
        'description': 'A short example.\nPart 2 is next: What if you wait ten more years?\n\n#shorts',
        'categoryId': '27',
        'tags': ['money math'],
    }


def test_part_two_upload_links_part_one(tmp_path):
    path = _history(tmp_path, [_row(10, 'a', {'part': 1, 'id': 's1', 'next_part': 'What if you wait?'})])
    yt = _FakeYouTube({'a': _part1_snippet()})
    script = {'series': {'part': 2, 'id': 's1', 'part1_video_id': 'a'}}
    settled = series.close_loops(yt, path, script, 'NEW', now=NOW)
    assert settled == ['a']
    body = yt._videos.updates[0]
    assert body['id'] == 'a'
    assert 'Part 2: https://youtu.be/NEW' in body['snippet']['description']
    assert 'Part 2 is next' not in body['snippet']['description']
    assert body['snippet']['title'].endswith('(Part 1)')


def test_unanswered_part_one_is_closed_after_the_window(tmp_path):
    path = _history(tmp_path, [_row(80, 'a', {'part': 1, 'id': 's1', 'next_part': 'What if you wait?'})])
    yt = _FakeYouTube({'a': _part1_snippet()})
    settled = series.close_loops(yt, path, {'title': 'normal'}, 'NEW', now=NOW)
    assert settled == ['a']
    snip = yt._videos.updates[0]['snippet']
    assert snip['title'] == 'Why waiting costs you'
    assert 'Part 2' not in snip['description'] and '#shorts' in snip['description']
    series.mark_settled(path, settled)
    assert series.expired_part1s(path, now=NOW) == []
    assert series.plan_series(path, now=NOW)['part'] == 1


def test_answered_or_recent_part_one_is_left_alone(tmp_path):
    path = _history(tmp_path, [
        _row(100, 'a', {'part': 1, 'id': 's1', 'next_part': 'What if?'}),
        _row(90, 'b', {'part': 2, 'id': 's1'}),
        _row(10, 'c', {'part': 1, 'id': 's2', 'next_part': 'What if?'}),
    ])
    yt = _FakeYouTube({})
    assert series.close_loops(yt, path, {}, 'NEW', now=NOW) == []
    assert yt._videos.updates == []


def test_youtube_errors_never_break_an_upload(tmp_path):
    path = _history(tmp_path, [_row(80, 'a', {'part': 1, 'id': 's1', 'next_part': 'What if?'})])

    class Broken:
        def videos(self):
            raise RuntimeError('quota')

    assert series.close_loops(Broken(), path, {'series': {'part': 2, 'id': 's1', 'part1_video_id': 'a'}}, 'NEW', now=NOW) == []
