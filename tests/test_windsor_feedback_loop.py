import analytics_loop
from engine.agents import analytics_ingestion
import engine.mcp.connectors as connectors


class _FakeWindsor:
    def __init__(self, mgr):
        self.mgr = mgr

    def is_configured(self):
        return True

    def fetch_account_metrics(self, date_preset='last_28d'):
        assert date_preset == 'last_30d'
        return [
            {'video_id': 's1', 'platform': 'youtube', 'views': 700, 'average_view_duration_sec': 18.0,
             'average_view_percentage': 59.0, 'subscribers_gained': 2, 'estimated_minutes_watched': 75.0},
            {'video_id': 'l1', 'platform': 'youtube', 'views': 20, 'average_view_duration_sec': 120.0,
             'average_view_percentage': 30.0, 'subscribers_gained': 1, 'estimated_minutes_watched': 40.0},
            {'video_id': 'ig', 'platform': 'instagram', 'views': 999},
        ]


def test_windsor_fallback_maps_metrics_by_format(monkeypatch):
    monkeypatch.setattr(connectors, 'WindsorAnalyticsConnector', _FakeWindsor)
    shorts, longs, note = analytics_loop._fetch_windsor_metrics(['s1', 'missing'], ['l1'], days=30, mcp_manager=object())
    assert note == 'windsor_rows=2'
    assert shorts['s1']['views'] == 700 and shorts['s1']['traffic_source'] == 'SHORTS_FEED'
    assert shorts['s1']['subscribersGained'] == 2 and shorts['s1']['data_source'] == 'windsor_ai'
    assert longs['l1']['estimatedMinutesWatched'] == 40.0 and longs['l1']['traffic_source'] == 'LONGFORM'
    assert 'missing' not in shorts


def test_windsor_fallback_is_silent_without_key(monkeypatch):
    monkeypatch.delenv('WINDSOR_API_KEY', raising=False)
    assert analytics_loop._fetch_windsor_metrics(['s1'], [], days=30) == ({}, {}, 'windsor_not_configured')


def test_windsor_fallback_never_raises(monkeypatch):
    class Boom(_FakeWindsor):
        def fetch_account_metrics(self, date_preset='last_28d'):
            raise RuntimeError('down')

    monkeypatch.setattr(connectors, 'WindsorAnalyticsConnector', Boom)
    assert analytics_loop._fetch_windsor_metrics(['s1'], [], days=30, mcp_manager=object())[2] == 'windsor_error:RuntimeError'


def test_scheduled_ingestion_builds_mcp_manager_only_with_key(monkeypatch):
    monkeypatch.delenv('WINDSOR_API_KEY', raising=False)
    assert analytics_ingestion.default_mcp_manager() is None
    monkeypatch.setenv('WINDSOR_API_KEY', 'test-key')
    assert analytics_ingestion.default_mcp_manager() is not None
