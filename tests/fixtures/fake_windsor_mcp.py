"""Tiny stand-in for the Windsor.ai MCP server, used by the MCP end-to-end tests.

It enforces the real get_data contract (one `connector`, `fields`, optional `accounts`)
and returns rows in Windsor's shape, so the client, transport and normalizer are
exercised for real instead of being mocked.
"""

from __future__ import annotations

import os
import sys
from typing import Any

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

server = _Server("fake-windsor")


@server.tool()
def get_data(
    connector: str,
    fields: list[str],
    date_preset: str | None = None,
    accounts: list[str] | None = None,
    reasoning: str | None = None,
) -> dict[str, Any]:
    """Return Windsor-shaped YouTube rows; echo whether a secret leaked into this process."""
    if connector != "youtube":
        raise ValueError(f"No {connector} accounts are configured")
    if "video" not in fields or "views" not in fields:
        raise ValueError("Unknown field list")
    return {
        "data": [
            {"date": "2026-12-15", "video": "yt1", "video_title": "Unit Price Trap", "creator_content_type": "SHORTS",
             "views": 100, "average_view_percentage": 80.0, "likes": 5},
            {"date": "2026-12-16", "video": "yt1", "video_title": "Unit Price Trap", "creator_content_type": "SHORTS",
             "views": 300, "average_view_percentage": 90.0, "likes": 7},
        ],
        "leaked_secret": bool(os.environ.get("YOUTUBE_REFRESH_TOKEN")),
        "argv": sys.argv[1:],
    }


def _run_http(port: int, token: str) -> None:
    """Serve over Streamable HTTP at /mcp and reject requests without the Bearer token."""
    import uvicorn

    app = server.streamable_http_app()

    async def auth_app(scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            if headers.get(b"authorization", b"").decode() != f"Bearer {token}":
                await send({"type": "http.response.start", "status": 401, "headers": []})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await app(scope, receive, send)

    uvicorn.run(auth_app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--http":
        _run_http(int(sys.argv[2]), sys.argv[3])
    else:
        server.run()
