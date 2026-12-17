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
    monkeypatch.delenv("SEARCH_API_KEY", raising=False)
    mgr = MCPConnectorManager(load_mcp_config(Path("config/mcp_config.json")))
    browser = BrowserResearchConnector(mgr)
    assert browser.search_topic("grocery unit pricing") == ""

    monkeypatch.setenv("SEARCH_API_KEY", "test-search")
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
