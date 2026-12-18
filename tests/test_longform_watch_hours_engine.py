from datetime import date
from pathlib import Path
import json

from engine.agents import uploader_agent as up
from engine.agents import channel_growth as cg


class _Exec:
    def __init__(self, fn):
        self._fn = fn

    def execute(self):
        return self._fn()


class _FakeYouTube:
    def __init__(self, existing_items=(), prev_desc='Old description.', comment_error=None):
        self.inserted = []
        self.updated = []
        self.comment_calls = 0
        self._existing = list(existing_items)
        self._prev_desc = prev_desc
        self._comment_error = comment_error

    def playlists(self):
        yt = self

        class P:
            def list(self, **kw):
                return _Exec(lambda: {'items': [{'id': 'PLDEEP', 'snippet': {'title': up.DEEP_DIVE_PLAYLIST_TITLE}}]})

            def insert(self, **kw):
                return _Exec(lambda: {'id': 'PLNEW'})

        return P()

    def playlistItems(self):
        yt = self

        class PI:
            def list(self, **kw):
                return _Exec(lambda: {'items': [{'contentDetails': {'videoId': v}} for v in yt._existing]})

            def insert(self, part, body):
                yt.inserted.append(body['snippet']['resourceId']['videoId'])
                return _Exec(lambda: {})

        return PI()

    def videos(self):
        yt = self

        class V:
            def list(self, **kw):
                return _Exec(lambda: {'items': [{'snippet': {
                    'title': 'Old', 'categoryId': '27', 'description': yt._prev_desc, 'channelId': 'X',
                }}]})

            def update(self, part, body):
                yt.updated.append(body)
                return _Exec(lambda: {})

        return V()

    def commentThreads(self):
        yt = self

        class C:
            def insert(self, **kw):
                yt.comment_calls += 1
                raise yt._comment_error

        return C()


def test_backfill_keeps_episode_order_and_skips_present():
    yt = _FakeYouTube(existing_items=['old1'])
    added = up._backfill_playlist(yt, 'PLDEEP', ['old1', 'old2', 'new'])
    assert added == ['old2', 'new']
    assert yt.inserted == ['old2', 'new']


def test_previous_episode_gets_clickable_next_link_once():
    yt = _FakeYouTube()
    assert up._link_previous_episode(yt, 'prevID', 'newID', 'Why a $5 Fee Costs $60 a Year')
    body = yt.updated[0]
    assert body['id'] == 'prevID'
    assert 'Next episode: "Why a $5 Fee Costs $60 a Year" https://youtu.be/newID' in body['snippet']['description']
    assert body['snippet']['description'].startswith('Old description.')
    assert 'channelId' not in body['snippet']
    yt2 = _FakeYouTube(prev_desc='Already links https://youtu.be/newID')
    assert up._link_previous_episode(yt2, 'prevID', 'newID', 'x')
    assert yt2.updated == []


def test_comment_insert_does_not_retry_on_missing_scope():
    err = RuntimeError('The comment thread could not be created due to insufficient permissions.')
    yt = _FakeYouTube(comment_error=err)
    cid, ok = up._post_top_level_comment(yt, 'vid', 'hello', index_wait_sec=0, sleep_fn=lambda s: None)
    assert (cid, ok) == ('', False)
    assert yt.comment_calls == 1


def test_long_description_links_previous_episode(tmp_path: Path):
    lf = tmp_path / 'longform.json'
    lf.write_text(json.dumps([{'video_id': 'ir5DZFoltIo', 'title': 'Why Paying a 3% $5K Loan Drains Your $2K Buffer'}]))
    script = {
        'video_format': 'long',
        'title': 'Why Does a $40 Subscription Cost You $480?',
        'description': 'Subscription math.',
        'beats': [{'narration': 'Small fees add up.'}],
    }
    theme_cfg = {'brand': {'name': 'Margin of Math'}, 'publishing': {'disclaimer': 'Educational math.', 'youtube': {}}}
    _, desc, _ = up._build_reach_metadata(script, theme_cfg, video_format='long', longform_path=lf)
    assert 'Watch the previous episode: https://youtu.be/ir5DZFoltIo' in desc


def test_growth_report_shows_ypp_pace_before_feb_1():
    log = [
        {'date': '2026-12-11', 'subscribers': 10, 'total_views': 1000},
        {'date': '2026-12-18', 'subscribers': 20, 'total_views': 1700},
    ]
    state = {'videos': [
        {'video_id': 'a', 'format': 'long', 'metrics': {'estimatedMinutesWatched': 600}},
        {'video_id': 'b', 'format': 'short', 'metrics': {'estimatedMinutesWatched': 300}},
    ]}
    report = cg.build_report(log, state=state, today=date(2026, 12, 18))
    assert 'Monetisation pace before 2027-02-01' in report
    assert '**Days left:** 45' in report
    assert '10.0 / 4,000' in report  # 600 long-form minutes = 10 hours; Shorts minutes don't count
    assert 'needs 88.7 hours a day' in report
    assert 'needs 21.8 a day' in report
    after = cg.build_report(log, state=state, today=date(2027, 2, 2))
    assert 'Monetisation pace' not in after
