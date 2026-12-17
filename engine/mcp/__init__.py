"""Open-source Python MCP client, multi-connector adapters, and MCP server for @marginofmath."""

from engine.mcp.client import MCPConnectorManager, MCPToolResult, load_mcp_config
from engine.mcp.connectors import (
    BrowserResearchConnector,
    MultiSourceAnalyticsConnector,
    WindsorAnalyticsConnector,
)
from engine.mcp.server import create_mcp_server

__all__ = [
    "BrowserResearchConnector",
    "MCPConnectorManager",
    "MCPToolResult",
    "MultiSourceAnalyticsConnector",
    "WindsorAnalyticsConnector",
    "create_mcp_server",
    "load_mcp_config",
]
