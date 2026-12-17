"""MCP client manager wrapping the official open-source Python MCP SDK."""

from __future__ import annotations

import asyncio
import concurrent.futures
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_MCP_CONFIG_PATH = Path("config/mcp_config.json")


def load_mcp_config(path: Path = DEFAULT_MCP_CONFIG_PATH) -> dict[str, Any]:
    """Load MCP server configuration from JSON, returning a safe default if absent."""
    if not path.exists():
        return {"version": "1.0", "analytics_cache_ttl_seconds": 3600, "servers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"version": "1.0", "servers": {}}
    except (OSError, json.JSONDecodeError):
        return {"version": "1.0", "analytics_cache_ttl_seconds": 3600, "servers": {}}


@dataclass(frozen=True)
class MCPToolResult:
    """Normalized result from calling an MCP server tool."""

    success: bool
    server_name: str
    tool_name: str
    data: Any = None
    raw_text: str = ""
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _run_coro_sync(coro: Any) -> Any:
    """Execute an async coroutine safely from synchronous code."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _extract_content(result: Any) -> tuple[Any, str]:
    """Extract structured data and text from an MCP CallToolResult."""
    # mcp 1.x uses camelCase attributes, mcp 2.x snake_case.
    structured = getattr(result, "structured_content", None)
    if structured is None:
        structured = getattr(result, "structuredContent", None)
    text_parts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text is not None:
            text_parts.append(str(text))
        elif isinstance(item, dict) and "text" in item:
            text_parts.append(str(item["text"]))

    raw_text = "\n".join(text_parts).strip()
    if structured is not None:
        return structured, raw_text

    if raw_text:
        try:
            return json.loads(raw_text), raw_text
        except json.JSONDecodeError:
            return raw_text, raw_text
    return None, ""


class MCPConnectorManager:
    """Manages connections and tool calls to configured MCP servers."""

    def __init__(self, mcp_config: dict[str, Any] | None = None) -> None:
        self.config = mcp_config if mcp_config is not None else load_mcp_config()
        self.servers: dict[str, dict[str, Any]] = self.config.get("servers", {})
        self.default_timeout = int(self.config.get("default_timeout_seconds", 20))

    @staticmethod
    def sdk_available() -> bool:
        """Return True if the official `mcp` Python SDK is importable."""
        try:
            import mcp  # noqa: F401
            return True
        except ImportError:
            return False

    def get_server_config(self, server_name: str) -> dict[str, Any] | None:
        return self.servers.get(server_name)

    def is_server_available(self, server_name: str) -> bool:
        """Check whether a server is enabled, has required env vars, and SDK is installed."""
        cfg = self.servers.get(server_name)
        if not cfg or not cfg.get("enabled", False):
            return False
        if not self.sdk_available():
            return False
        for env_key in cfg.get("required_env", []):
            if not os.environ.get(env_key, "").strip():
                return False
        return True

    def list_available_servers(self) -> list[str]:
        """Return names of all currently enabled and configured MCP servers."""
        return [name for name in self.servers if self.is_server_available(name)]

    def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        timeout_seconds: int | None = None,
    ) -> MCPToolResult:
        """Invoke a tool on a configured MCP server synchronously."""
        if server_name not in self.servers:
            return MCPToolResult(
                success=False,
                server_name=server_name,
                tool_name=tool_name,
                error=f"Unknown MCP server: {server_name}",
            )

        cfg = self.servers[server_name]
        if not cfg.get("enabled", False):
            return MCPToolResult(
                success=False,
                server_name=server_name,
                tool_name=tool_name,
                error=f"MCP server '{server_name}' is disabled.",
            )

        missing_env = [k for k in cfg.get("required_env", []) if not os.environ.get(k, "").strip()]
        if missing_env:
            return MCPToolResult(
                success=False,
                server_name=server_name,
                tool_name=tool_name,
                error=f"Missing required environment variables for '{server_name}': {', '.join(missing_env)}",
            )

        if not self.sdk_available():
            return MCPToolResult(
                success=False,
                server_name=server_name,
                tool_name=tool_name,
                error="Official `mcp` Python package is not installed.",
            )

        timeout = timeout_seconds or int(cfg.get("timeout_seconds", self.default_timeout))
        try:
            return _run_coro_sync(
                asyncio.wait_for(
                    self._call_tool_async(server_name, cfg, tool_name, arguments or {}),
                    timeout=timeout,
                )
            )
        except Exception as exc:
            logger.warning("MCP call %s.%s failed: %s", server_name, tool_name, exc)
            return MCPToolResult(
                success=False,
                server_name=server_name,
                tool_name=tool_name,
                error=str(exc),
            )

    def list_tools(self, server_name: str, timeout_seconds: int | None = None) -> list[dict[str, Any]]:
        """List tools exposed by a configured MCP server."""
        if not self.is_server_available(server_name):
            return []
        cfg = self.servers[server_name]
        timeout = timeout_seconds or int(cfg.get("timeout_seconds", self.default_timeout))
        try:
            return _run_coro_sync(
                asyncio.wait_for(self._list_tools_async(cfg), timeout=timeout)
            )
        except Exception as exc:
            logger.warning("MCP list_tools failed for %s: %s", server_name, exc)
            return []

    async def _call_tool_async(
        self,
        server_name: str,
        cfg: dict[str, Any],
        tool_name: str,
        arguments: dict[str, Any],
    ) -> MCPToolResult:
        from mcp import ClientSession

        async with self._open_transport(cfg) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                res = await session.call_tool(tool_name, arguments)
                is_error = bool(getattr(res, "is_error", False) or getattr(res, "isError", False))
                data, raw_text = _extract_content(res)
                return MCPToolResult(
                    success=not is_error,
                    server_name=server_name,
                    tool_name=tool_name,
                    data=data,
                    raw_text=raw_text,
                    error=raw_text if is_error else None,
                )

    async def _list_tools_async(self, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        from mcp import ClientSession

        async with self._open_transport(cfg) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                resp = await session.list_tools()
                return [
                    {
                        "name": t.name,
                        "description": getattr(t, "description", "") or "",
                    }
                    for t in getattr(resp, "tools", [])
                ]

    def _open_transport(self, cfg: dict[str, Any]) -> Any:
        """Create an async context manager yielding (read_stream, write_stream)."""
        transport = cfg.get("transport", "stdio").lower()

        @asynccontextmanager
        async def _cm() -> Any:
            if transport == "stdio":
                from mcp import StdioServerParameters
                from mcp.client.stdio import stdio_client

                cmd_env = cfg.get("command_env")
                command = (os.environ.get(cmd_env) if cmd_env else None) or cfg.get("command", "")
                if not command:
                    raise ValueError("Stdio MCP server missing 'command'")
                params = StdioServerParameters(
                    command=command,
                    args=list(cfg.get("args", [])),
                    env=build_server_env(cfg),
                )
                async with stdio_client(params) as streams:
                    yield streams[0], streams[1]

            elif transport in ("streamable_http", "http"):
                url = resolve_server_url(cfg)
                if not url:
                    raise ValueError("HTTP MCP server missing URL")
                async with _streamable_http_streams(url, build_auth_headers(cfg)) as streams:
                    yield streams

            elif transport == "sse":
                from mcp.client.sse import sse_client

                url = resolve_server_url(cfg)
                if not url:
                    raise ValueError("SSE MCP server missing URL")
                async with sse_client(url, headers=build_auth_headers(cfg)) as streams:
                    yield streams[0], streams[1]
            else:
                raise ValueError(f"Unsupported MCP transport: {transport}")

        return _cm()


# Environment variables every stdio MCP server may inherit (no secrets). The SDK adds
# its own safe defaults (HOME, PATH, ...); everything else must be listed per server.
_BASE_PASS_ENV = ("LANG", "LC_ALL", "TMPDIR", "XDG_CACHE_HOME", "npm_config_cache", "UV_CACHE_DIR")


def build_server_env(cfg: dict[str, Any]) -> dict[str, str]:
    """Return only the env vars a stdio MCP server needs.

    Third-party servers are fetched at run time (npx/uvx), so they must never see the
    whole CI environment (YouTube refresh token, LLM keys, Meta tokens, ...). A server
    gets its own `required_env` and `pass_env` keys plus literal `env` values only.
    """
    keys = list(_BASE_PASS_ENV) + list(cfg.get("required_env", [])) + list(cfg.get("pass_env", []))
    env = {k: os.environ[k] for k in keys if os.environ.get(k)}
    env.update({str(k): str(v) for k, v in (cfg.get("env") or {}).items()})
    return env


def resolve_server_url(cfg: dict[str, Any]) -> str:
    return (
        (os.environ.get(cfg["url_env"], "").strip() if cfg.get("url_env") else "")
        or cfg.get("default_url")
        or cfg.get("url", "")
    )


def build_auth_headers(cfg: dict[str, Any]) -> dict[str, str]:
    headers: dict[str, str] = {str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}
    api_key_env = cfg.get("api_key_env")
    key = os.environ.get(api_key_env, "").strip() if api_key_env else ""
    if key:
        headers.setdefault("Authorization", f"Bearer {key}")
    return headers


@asynccontextmanager
async def _streamable_http_streams(url: str, headers: dict[str, str]) -> Any:
    """Open a Streamable HTTP MCP connection on both mcp 1.x and 2.x.

    mcp >= 1.2x and 2.x: streamable_http_client(url, http_client=...) with the SDK's own
    HTTP client factory (httpx on 1.x, httpx2 on 2.x). Older 1.x: streamablehttp_client(url, headers=...).
    """
    from mcp.client import streamable_http as sh

    new_api = getattr(sh, "streamable_http_client", None)
    if new_api is not None:
        from mcp.shared._httpx_utils import create_mcp_http_client

        async with create_mcp_http_client(headers=headers) as http:
            async with new_api(url, http_client=http) as streams:
                yield streams[0], streams[1]
        return

    async with sh.streamablehttp_client(url, headers=headers) as streams:
        yield streams[0], streams[1]
