import json
from datetime import date, datetime, timezone
from pathlib import Path

from engine.agents import channel_growth as cg


class _Exec:
    def __init__(self, payload):
        self.payload = payload

    def execute(self):
        return self.payload


class _Channels:
    def list(self, **kwargs):
        assert kwargs.get('mine') is True
        return _Exec({'items': [{'id': 'UC1', 'snippet': {'title': 'Margin of Math'},
                                 'statistics': {'subscriberCount': '42', 'viewCount': '2500', 'videoCount': '30'}}]})


class _Videos:
    def __init__(self):
        self.calls = []

    def list(self, **kwargs):
        ids = kwargs['id'].split(',')
        self.calls.append(ids)
        return _Exec({'items': [{'id': i, 'statistics': {'viewCount': str(10 * (n + 1)), 'likeCount': '1', 'commentCount': '0'}}
                                for n, i in enumerate(ids)]})


class _YT:
    def __init__(self):
        self._videos = _Videos()

    def channels(self):
        return _Channels()

    def videos(self):
        return self._videos


def test_snapshot_batches_videos_and_reads_channel_totals():
    yt = _YT()
    ids = [f'v{i}' for i in range(120)]
    snap = cg.fetch_channel_snapshot(yt, ids, now=datetime(2026, 12, 18, 2, 0, tzinfo=timezone.utc))
    assert snap['subscribers'] == 42 and snap['total_views'] == 2500 and snap['video_count'] == 30
    assert [len(c) for c in yt._videos.calls] == [50, 50, 20]
    assert len(snap['videos']) == 120


def test_merge_keeps_one_snapshot_per_day():
    log = [{'date': '2026-12-17', 'subscribers': 1}]
    log = cg.merge_snapshot(log, {'date': '2026-12-18', 'subscribers': 2})
    log = cg.merge_snapshot(log, {'date': '2026-12-18', 'subscribers': 3})
    assert [s['subscribers'] for s in log] == [1, 3]


def test_report_shows_deltas_and_daily_need():
    log = [
        {'date': '2026-12-11', 'fetched_at': 'x', 'subscribers': 10, 'total_views': 1000, 'video_count': 20, 'videos': {}},
        {'date': '2026-12-17', 'fetched_at': 'y', 'subscribers': 30, 'total_views': 2000, 'video_count': 25, 'videos': {}},
        {'date': '2026-12-18', 'fetched_at': 'z', 'subscribers': 40, 'total_views': 2400, 'video_count': 26,
         'videos': {'a': {'views': 5, 'likes': 0, 'comments': 0}}},
    ]
    report = cg.build_report(log, state={'videos': [{'video_id': 'a', 'title': 'T', 'format': 'short'}]}, today=date(2026, 12, 18))
    assert 'subscribers +10, views +400' in report
    assert 'subscribers +30, views +1400' in report
    assert 'Subscribers needed per day:** 113' in report  # (5000-40)/44 days
    assert 'T (short' in report


def test_run_never_raises_and_writes_files(tmp_path: Path):
    state = tmp_path / 'state.json'
    state.write_text(json.dumps({'videos': [{'video_id': 'a', 'title': 'T', 'format': 'short'}]}))
    out = cg.run_growth_snapshot(youtube=_YT(), state_path=state, log_path=tmp_path / 'log.json',
                                 report_path=tmp_path / 'r.md', now=datetime(2026, 12, 18, tzinfo=timezone.utc))
    assert out['status'] == 'ok' and (tmp_path / 'log.json').exists() and (tmp_path / 'r.md').exists()

    class Broken:
        def channels(self):
            raise RuntimeError('boom')

    out = cg.run_growth_snapshot(youtube=Broken(), state_path=state, log_path=tmp_path / 'log2.json', report_path=tmp_path / 'r2.md')
    assert out['status'] == 'error:RuntimeError'
    assert not (tmp_path / 'log2.json').exists()


def test_report_sums_windsor_watch_minutes():
    log = [{'date': '2026-12-18', 'subscribers': 0, 'total_views': 10, 'video_count': 2}]
    state = {'videos': [
        {'video_id': 'a', 'title': 'S', 'format': 'short', 'metrics': {'estimatedMinutesWatched': 120.0, 'data_source': 'windsor_ai'}},
        {'video_id': 'b', 'title': 'L', 'format': 'long', 'metrics': {'estimatedMinutesWatched': 30.0}},
    ]}
    report = cg.build_report(log, state=state, today=date(2026, 12, 18))
    assert 'long-form 0.5 h' in report
    assert 'Shorts 2.0 h' in report
