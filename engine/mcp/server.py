"""Expose @marginofmath analytics, strategy weights, and YPP readiness as an MCP server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.agents.analytics_ingestion import ingest_youtube_analytics
from engine.agents.strategy_store import (
    DEFAULT_ANALYTICS_STATE_PATH,
    DEFAULT_STRATEGY_WEIGHTS_PATH,
    evaluate_ypp_readiness,
    load_analytics_state,
    load_strategy_weights,
)
from engine.mcp.client import MCPConnectorManager, load_mcp_config


def _instantiate_mcp_server(name: str) -> Any:
    """Create an MCP server compatible with both mcp 2.x (MCPServer) and 1.x (FastMCP)."""
    try:
        from mcp.server.mcpserver import MCPServer
        return MCPServer(name)
    except ImportError:
        from mcp.server.fastmcp import FastMCP
        return FastMCP(name)


def create_mcp_server(data_dir: Path = Path("data")) -> Any:
    """Build and register tools on the @marginofmath MCP server."""
    server = _instantiate_mcp_server("marginofmath-analytics")
    mcp_mgr = MCPConnectorManager(load_mcp_config())

    @server.tool()
    def get_analytics_insights(sync_mcp: bool = False) -> dict[str, Any]:
        """Return cached YouTube + multi-source MCP analytics insights."""
        ttl = 0 if sync_mcp else int(mcp_mgr.config.get("analytics_cache_ttl_seconds", 3600))
        return ingest_youtube_analytics(
            data_dir=data_dir,
            cache_ttl_seconds=ttl,
            mcp_manager=mcp_mgr if sync_mcp else None,
        )

    @server.tool()
    def get_strategy_weights() -> dict[str, Any]:
        """Return current topic_pillar, hook_pattern, and visual_recipe weights."""
        return load_strategy_weights(DEFAULT_STRATEGY_WEIGHTS_PATH)

    @server.tool()
    def get_ypp_readiness() -> dict[str, Any]:
        """Return current YouTube Partner Program (YPP) readiness metrics."""
        state = load_analytics_state(DEFAULT_ANALYTICS_STATE_PATH)
        return evaluate_ypp_readiness(state)

    @server.tool()
    def list_recent_videos(limit: int = 10) -> list[dict[str, Any]]:
        """List recent analyzed videos from data/analytics_insights.json."""
        insights_path = data_dir / "analytics_insights.json"
        if not insights_path.exists():
            return []
        try:
            payload = json.loads(insights_path.read_text(encoding="utf-8"))
            videos = payload.get("videos") or []
            return videos[: max(1, limit)]
        except (OSError, json.JSONDecodeError):
            return []

    return server


def main() -> None:
    """Run the @marginofmath MCP server over stdio."""
    server = create_mcp_server()
    server.run()


if __name__ == "__main__":
    main()
