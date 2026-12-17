"""Unit tests for open-source Python MCP client, connectors, caching, and server in @marginofmath."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from engine.agents.analytics_ingestion import ingest_youtube_analytics
from engine.agents.topic_agent import load_retention_context
from engine.mcp.client import MCPConnectorManager, MCPToolResult, load_mcp_config
from engine.mcp.connectors import (
    BrowserResearchConnector,
    MultiSourceAnalyticsConnector,
    WindsorAnalyticsConnector,
)
from engine.mcp.server import create_mcp_server


def test_mcp_config_and_sdk_available() -> None:
    cfg = load_mcp_config(Path("config/mcp_config.json"))
    servers = cfg.get("servers", {})
    for key in ("windsor_ai", "youtube", "instagram", "google_analytics", "google_search", "browser", "web_fetch"):
        assert key in servers

    mgr = MCPConnectorManager(cfg)
    assert mgr.sdk_available() is True


def test_mcp_manager_handles_missing_env_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WINDSOR_API_KEY", raising=False)
    mgr = MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json")))
    assert mgr.is_server_available("windsor_ai") is False
    res = mgr.call_tool("windsor_ai", "get_data", {})
    assert res.success is False
    assert "WINDSOR_API_KEY" in (res.error or "")


def test_windsor_connector_normalizes_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINDSOR_API_KEY", "test-key")
    mgr = MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json")))

    def fake_call_tool(server: str, tool: str, args: dict[str, Any] | None = None, timeout_seconds: int | None = None) -> MCPToolResult:
        return MCPToolResult(
            success=True,
            server_name=server,
            tool_name=tool,
            data={
                "data": [
                    {
                        "video_id": "yt-abc",
                        "title": "Why the Bigger Pack Costs More",
                        "format": "short",
                        "views": 4200,
                        "averageViewPercentage": 88.5,
                        "subscribersGained": 14,
                    }
                ]
            },
        )

    monkeypatch.setattr(mgr, "call_tool", fake_call_tool)
    connector = WindsorAnalyticsConnector(mgr)
    assert connector.is_configured() is True
    rows = connector.fetch_account_metrics()
    assert len(rows) == 1
    assert rows[0]["video_id"] == "yt-abc"
    assert rows[0]["views"] == 4200
    assert rows[0]["average_view_percentage"] == 88.5


def test_analytics_ingestion_uses_mcp_and_ttl_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINDSOR_API_KEY", "test-key")
    monkeypatch.delenv("YOUTUBE_REFRESH_TOKEN", raising=False)
    mgr = MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json")))

    calls = 0

    def fake_call_tool(server: str, tool: str, args: dict[str, Any] | None = None, timeout_seconds: int | None = None) -> MCPToolResult:
        nonlocal calls
        calls += 1
        return MCPToolResult(
            success=True,
            server_name=server,
            tool_name=tool,
            data=[
                {
                    "video_id": "windsor-short-1",
                    "title": "Unit Price Trap",
                    "format": "short",
                    "views": 3100,
                    "averageViewPercentage": 91.2,
                }
            ],
        )

    monkeypatch.setattr(mgr, "call_tool", fake_call_tool)

    # First call hits MCP and writes cache
    res1 = ingest_youtube_analytics(data_dir=tmp_path, cache_ttl_seconds=3600, mcp_manager=mgr)
    assert calls == 1
    assert res1["status"] == "ok_mcp"
    assert len(res1["videos"]) == 1

    # Second call within TTL returns cached payload without calling MCP again
    res2 = ingest_youtube_analytics(data_dir=tmp_path, cache_ttl_seconds=3600, mcp_manager=mgr)
    assert calls == 1
    assert res2["videos"][0]["video_id"] == "windsor-short-1"

    ctx = load_retention_context(tmp_path / "analytics_insights.json", tmp_path / "analytics_insights.md")
    assert ctx["videos_analyzed"] == 1
    assert "windsor_ai" in ctx["mcp_sources"]


def test_browser_and_search_connectors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    mgr = MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json")))
    browser = BrowserResearchConnector(mgr)
    assert browser.search_topic("grocery unit pricing") == ""

    cfg = load_mcp_config(Path("config/mcp_config.json"))
    cfg["servers"]["google_search"]["enabled"] = True
    mgr = MCPConnectorManager(cfg)
    browser = BrowserResearchConnector(mgr)
    monkeypatch.setenv("BRAVE_API_KEY", "test-search")
    monkeypatch.setattr(
        mgr,
        "call_tool",
        lambda s, t, a=None, timeout_seconds=None: MCPToolResult(
            success=True, server_name=s, tool_name=t, raw_text="CPI food inflation 2.4%"
        ),
    )
    assert "2.4%" in browser.search_topic("grocery unit pricing")


def test_mcp_server_instantiation(tmp_path: Path) -> None:
    server = create_mcp_server(data_dir=tmp_path)
    assert server is not None
    multi = MultiSourceAnalyticsConnector(MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json"))))
    assert isinstance(multi.available_sources(), list)


# --- Windsor contract, platform separation, secret isolation, and real transport ---------------

import sys

from engine.mcp.client import build_auth_headers, build_server_env

FAKE_SERVER = Path(__file__).parent / "fixtures" / "fake_windsor_mcp.py"


def test_windsor_get_data_uses_real_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINDSOR_API_KEY", "k")
    monkeypatch.setenv("WINDSOR_DATA_SOURCES", "youtube,instagram")
    monkeypatch.setenv("WINDSOR_ACCOUNTS_YOUTUBE", "UC123")
    mgr = MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json")))
    seen: list[dict[str, Any]] = []
    pending_once = {"youtube": True}

    def fake_call(server: str, tool: str, args: dict[str, Any] | None = None, timeout_seconds: int | None = None) -> MCPToolResult:
        args = args or {}
        seen.append(args)
        if args["connector"] == "youtube" and pending_once["youtube"]:
            pending_once["youtube"] = False
            return MCPToolResult(True, server, tool, data={"status": "pending", "job_id": "j1"})
        if args["connector"] == "youtube":
            rows = [{"video": "yt9", "video_title": "T", "views": 10, "creator_content_type": "VIDEO_ON_DEMAND"}]
        else:
            rows = [{"media_id": "ig1", "media_caption": "Reel", "media_views": 50, "media_saved": 3}]
        return MCPToolResult(True, server, tool, data={"result": rows})

    monkeypatch.setattr(mgr, "call_tool", fake_call)
    rows = WindsorAnalyticsConnector(mgr).fetch_account_metrics()

    assert all("data_sources" not in a for a in seen)
    assert [a["connector"] for a in seen] == ["youtube", "youtube", "instagram"]
    assert seen[0]["accounts"] == ["UC123"]
    assert "video" in seen[0]["fields"] and "media_id" in seen[-1]["fields"]
    by_id = {r["video_id"]: r for r in rows}
    assert by_id["yt9"]["platform"] == "youtube" and by_id["yt9"]["format"] == "longform"
    assert by_id["ig1"]["platform"] == "instagram" and by_id["ig1"]["saves"] == 3


def test_normalize_aggregates_daily_rows_per_video() -> None:
    rows = WindsorAnalyticsConnector.normalize_rows(
        {"data": [
            {"video": "a", "views": 100, "average_view_percentage": 80, "likes": 1},
            {"video": "a", "views": 300, "average_view_percentage": 90, "likes": 2},
        ]},
        id_field="video",
    )
    assert len(rows) == 1
    assert rows[0]["views"] == 400 and rows[0]["likes"] == 3
    assert rows[0]["average_view_percentage"] == 87.5  # view-weighted


def test_instagram_rows_never_enter_youtube_guidance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINDSOR_API_KEY", "k")
    monkeypatch.delenv("YOUTUBE_REFRESH_TOKEN", raising=False)
    mgr = MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json")))
    monkeypatch.setattr(
        "engine.mcp.connectors.MultiSourceAnalyticsConnector.fetch_all_metrics",
        lambda self, date_preset="last_28d": [
            {"video_id": "yt1", "platform": "youtube", "views": 10, "format": "short"},
            {"video_id": "ig1", "platform": "instagram", "views": 999, "format": "short"},
        ],
    )
    res = ingest_youtube_analytics(data_dir=tmp_path, mcp_manager=mgr)
    assert [v["video_id"] for v in res["videos"]] == ["yt1"]
    assert [v["video_id"] for v in res["cross_platform_videos"]] == ["ig1"]


def test_stdio_servers_only_get_their_own_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "super-secret")
    monkeypatch.setenv("BRAVE_API_KEY", "brave")
    env = build_server_env({"required_env": ["BRAVE_API_KEY"], "env": {"X": "1"}})
    assert env == {"BRAVE_API_KEY": "brave", "X": "1"} or set(env) - {"LANG", "LC_ALL", "TMPDIR"} == {"BRAVE_API_KEY", "X"}
    assert "YOUTUBE_REFRESH_TOKEN" not in env


def test_bearer_header_from_api_key_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINDSOR_API_KEY", " abc ")
    assert build_auth_headers({"api_key_env": "WINDSOR_API_KEY"}) == {"Authorization": "Bearer abc"}


def test_config_points_at_documented_windsor_endpoint() -> None:
    cfg = load_mcp_config(Path("config/mcp_config.json"))["servers"]["windsor_ai"]
    assert cfg["default_url"] == "https://mcp.windsor.ai/"
    assert cfg["timeout_seconds"] >= 60  # Windsor waits ~30 s server-side on long pulls


def test_end_to_end_stdio_call_through_real_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spawns a real MCP server process and calls it through MCPConnectorManager (no mocks)."""
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "must-not-leak")
    mgr = MCPConnectorManager({
        "servers": {
            "fake_windsor": {
                "enabled": True,
                "transport": "stdio",
                "command": sys.executable,
                "args": [str(FAKE_SERVER)],
                "timeout_seconds": 60,
            }
        }
    })
    res = mgr.call_tool("fake_windsor", "get_data", {"connector": "youtube", "fields": ["date", "video", "views"]})
    assert res.success, res.error
    assert res.data["leaked_secret"] is False
    rows = WindsorAnalyticsConnector.normalize_rows(res.data, id_field="video")
    assert rows[0]["video_id"] == "yt1" and rows[0]["views"] == 400

    bad = mgr.call_tool("fake_windsor", "get_data", {"connector": "instagram", "fields": ["video", "views"]})
    assert bad.success is False


def test_end_to_end_streamable_http_with_bearer_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same transport and auth the Windsor.ai server uses: Streamable HTTP + Authorization: Bearer."""
    import socket
    import subprocess
    import time

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(FAKE_SERVER), "--http", str(port), "good-key"])
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        cfg = {
            "servers": {
                "w": {
                    "enabled": True,
                    "transport": "streamable_http",
                    "default_url": f"http://127.0.0.1:{port}/mcp",
                    "api_key_env": "WINDSOR_API_KEY",
                    "required_env": ["WINDSOR_API_KEY"],
                    "timeout_seconds": 30,
                }
            }
        }
        monkeypatch.setenv("WINDSOR_API_KEY", "good-key")
        ok = MCPConnectorManager(cfg).call_tool("w", "get_data", {"connector": "youtube", "fields": ["video", "views"]})
        assert ok.success, ok.error
        assert WindsorAnalyticsConnector.normalize_rows(ok.data, id_field="video")[0]["views"] == 400

        monkeypatch.setenv("WINDSOR_API_KEY", "wrong-key")
        denied = MCPConnectorManager(cfg).call_tool("w", "get_data", {"connector": "youtube", "fields": ["video", "views"]})
        assert denied.success is False
    finally:
        proc.terminate()
        proc.wait(timeout=10)
