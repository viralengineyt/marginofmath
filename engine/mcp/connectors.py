"""Domain connectors built on MCPConnectorManager (Windsor.ai, YouTube, Instagram, GA4, Search, Browser)."""

from __future__ import annotations

import logging
import os
from typing import Any

from engine.mcp.client import MCPConnectorManager

logger = logging.getLogger(__name__)


# Windsor.ai field IDs per connector (from Windsor get_fields / docs; never guessed at run time).
# Override per connector in config/mcp_config.json -> servers.windsor_ai.connectors.<slug>.fields
WINDSOR_CONNECTOR_DEFAULTS: dict[str, dict[str, Any]] = {
    "youtube": {
        "platform": "youtube",
        "fields": [
            "date",
            "video",
            "video_title",
            "creator_content_type",
            "views",
            "likes",
            "comments",
            "shares",
            "subscribers_gained",
            "estimated_minutes_watched",
            "average_view_duration",
            "average_view_percentage",
        ],
        "id_field": "video",
        "title_field": "video_title",
    },
    "instagram": {
        "platform": "instagram",
        "fields": [
            "date",
            "media_id",
            "media_type",
            "media_caption",
            "media_reach",
            "media_views",
            "media_like_count",
            "media_comments_count",
            "media_shares",
            "media_saved",
        ],
        "id_field": "media_id",
        "title_field": "media_caption",
    },
}

# Metric aliases across Windsor connectors and other analytics MCPs -> internal keys.
_SUM_ALIASES: dict[str, tuple[str, ...]] = {
    "views": ("views", "video_views", "media_views", "plays"),
    "reach": ("reach", "media_reach"),
    "impressions": ("impressions",),
    "likes": ("likes", "media_like_count", "like_count"),
    "comments": ("comments", "media_comments_count", "comments_count"),
    "shares": ("shares", "media_shares"),
    "saves": ("saves", "saved", "media_saved"),
    "subscribers_gained": ("subscribers_gained", "subscribersGained"),
    "estimated_minutes_watched": ("estimated_minutes_watched", "estimatedMinutesWatched"),
}
_AVG_ALIASES: dict[str, tuple[str, ...]] = {
    "average_view_duration_sec": ("average_view_duration_sec", "average_view_duration", "averageViewDuration"),
    "average_view_percentage": ("average_view_percentage", "averageViewPercentage"),
}


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _first(row: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if row.get(k) not in (None, ""):
            return row[k]
    return None


def _extract_rows(payload: Any) -> list[dict[str, Any]]:
    """Pull the row list out of the shapes Windsor / other MCP servers return."""
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("data", "rows", "records", "result"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                return [r for r in candidate if isinstance(r, dict)]
            if isinstance(candidate, dict):
                nested = _extract_rows(candidate)
                if nested:
                    return nested
    return []


def _infer_format(row: dict[str, Any], platform: str) -> str:
    raw = str(row.get("format") or row.get("creator_content_type") or row.get("media_type") or "").lower()
    if "long" in raw or raw in ("video_on_demand", "video", "live_stream"):
        return "longform" if platform == "youtube" else "short"
    return "short"


class WindsorAnalyticsConnector:
    """Fetches and normalizes channel analytics from the Windsor.ai MCP server.

    Windsor's get_data takes ONE connector per call (``connector``), field IDs that
    belong to that connector, and an optional account list. A long pull comes back
    ``status: pending``; the same call is repeated (it waits server-side) until rows arrive.
    """

    DEFAULT_SOURCES = "youtube"
    MAX_PENDING_POLLS = 3

    def __init__(self, mcp_manager: MCPConnectorManager, server_name: str = "windsor_ai") -> None:
        self.mcp = mcp_manager
        self.server_name = server_name

    def is_configured(self) -> bool:
        return self.mcp.is_server_available(self.server_name)

    def _connector_settings(self, connector: str) -> dict[str, Any]:
        cfg = self.mcp.get_server_config(self.server_name) or {}
        overrides = (cfg.get("connectors") or {}).get(connector) or {}
        base = dict(WINDSOR_CONNECTOR_DEFAULTS.get(connector, {"platform": connector, "fields": []}))
        base.update(overrides)
        env_accounts = os.environ.get(f"WINDSOR_ACCOUNTS_{connector.upper()}", "")
        accounts = [a.strip() for a in env_accounts.split(",") if a.strip()] or base.get("accounts") or None
        base["accounts"] = accounts
        return base

    def requested_sources(self, data_sources: list[str] | None = None) -> list[str]:
        if data_sources:
            return [s for s in data_sources if s]
        raw = os.environ.get("WINDSOR_DATA_SOURCES", "").strip() or self.DEFAULT_SOURCES
        return [s.strip() for s in raw.split(",") if s.strip()]

    def fetch_account_metrics(
        self,
        date_preset: str = "last_28d",
        data_sources: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query Windsor.ai once per connector and return per-video metric dicts."""
        if not self.is_configured():
            return []

        cfg = self.mcp.get_server_config(self.server_name) or {}
        tool_name = cfg.get("tool_name", "get_data")
        records: list[dict[str, Any]] = []
        for connector in self.requested_sources(data_sources):
            settings = self._connector_settings(connector)
            if not settings.get("fields"):
                logger.warning("Windsor.ai connector '%s' has no field list configured; skipped.", connector)
                continue
            args: dict[str, Any] = {
                "connector": connector,
                "fields": list(settings["fields"]),
                "date_preset": date_preset,
                "reasoning": "Margin of Math daily channel analytics for topic and hook strategy",
            }
            if settings.get("accounts"):
                args["accounts"] = list(settings["accounts"])

            result = self.mcp.call_tool(self.server_name, tool_name, args)
            polls = 0
            while (
                result.success
                and isinstance(result.data, dict)
                and str(result.data.get("status", "")).lower() == "pending"
                and polls < self.MAX_PENDING_POLLS
            ):
                polls += 1
                result = self.mcp.call_tool(self.server_name, tool_name, args)

            if not result.success or result.data is None:
                logger.warning("Windsor.ai %s pull failed: %s", connector, result.error or "no data")
                continue
            if isinstance(result.data, dict) and str(result.data.get("status", "")).lower() == "pending":
                logger.warning("Windsor.ai %s pull still pending after %d polls; using cached insights.", connector, polls)
                continue

            records.extend(
                self.normalize_rows(
                    result.data,
                    default_source="windsor_ai",
                    platform=str(settings.get("platform") or connector),
                    id_field=settings.get("id_field"),
                    title_field=settings.get("title_field"),
                )
            )
        return records

    @staticmethod
    def normalize_rows(
        payload: Any,
        *,
        default_source: str = "windsor_ai",
        platform: str = "youtube",
        id_field: str | None = None,
        title_field: str | None = None,
    ) -> list[dict[str, Any]]:
        """Normalize daily rows into ONE metric dict per video (sums + view-weighted averages)."""
        rows = _extract_rows(payload)
        id_keys = tuple(k for k in (id_field, "video_id", "video", "media_id", "post_id", "id") if k)
        title_keys = tuple(k for k in (title_field, "title", "video_title", "media_caption", "caption", "campaign") if k)

        by_id: dict[str, dict[str, Any]] = {}
        weights: dict[str, dict[str, float]] = {}
        for idx, row in enumerate(rows):
            vid = str(_first(row, id_keys) or f"{default_source}-{row.get('date', 'undated')}-{idx}").strip()
            entry = by_id.get(vid)
            if entry is None:
                entry = {
                    "video_id": vid,
                    "platform": str(row.get("platform") or platform),
                    "format": _infer_format(row, platform),
                    "title": str(_first(row, title_keys) or ""),
                    "topic_id": str(row.get("topic_id") or ""),
                    "opening_hook": str(row.get("opening_hook") or ""),
                    "retention_summary": row.get("retention_summary") or {},
                    "source": str(row.get("source") or default_source),
                    **{k: 0 for k in _SUM_ALIASES},
                    **{k: 0.0 for k in _AVG_ALIASES},
                }
                by_id[vid] = entry
                weights[vid] = {k: 0.0 for k in _AVG_ALIASES}

            row_views = _num(_first(row, _SUM_ALIASES["views"]))
            for key, aliases in _SUM_ALIASES.items():
                entry[key] += _num(_first(row, aliases))
            for key, aliases in _AVG_ALIASES.items():
                val = _first(row, aliases)
                if val is None:
                    continue
                w = row_views if row_views > 0 else 1.0
                prev_w = weights[vid][key]
                entry[key] = (entry[key] * prev_w + _num(val) * w) / (prev_w + w)
                weights[vid][key] = prev_w + w

        normalized: list[dict[str, Any]] = []
        for entry in by_id.values():
            for key in _SUM_ALIASES:
                entry[key] = round(entry[key], 2) if key == "estimated_minutes_watched" else int(entry[key])
            for key in _AVG_ALIASES:
                entry[key] = round(float(entry[key]), 2)
            if not entry["reach"]:
                entry["reach"] = entry["impressions"] or entry["views"]
            normalized.append(entry)
        return normalized


class MultiSourceAnalyticsConnector:
    """Aggregates account analytics from Windsor.ai, Instagram, and Google Analytics MCPs."""

    def __init__(self, mcp_manager: MCPConnectorManager) -> None:
        self.mcp = mcp_manager
        self.windsor = WindsorAnalyticsConnector(mcp_manager)

    def available_sources(self) -> list[str]:
        return [
            name
            for name in ("windsor_ai", "instagram", "google_analytics", "youtube")
            if self.mcp.is_server_available(name)
        ]

    def fetch_all_metrics(self, date_preset: str = "last_28d") -> list[dict[str, Any]]:
        """Collect normalized analytics records from all active analytics MCP connectors."""
        records: list[dict[str, Any]] = []
        if self.windsor.is_configured():
            records.extend(self.windsor.fetch_account_metrics(date_preset=date_preset))

        if self.mcp.is_server_available("instagram"):
            cfg = self.mcp.get_server_config("instagram") or {}
            res = self.mcp.call_tool(
                "instagram",
                cfg.get("tool_name", "get_media_insights"),
                {"date_preset": date_preset},
            )
            if res.success and res.data is not None:
                records.extend(
                    WindsorAnalyticsConnector.normalize_rows(res.data, default_source="instagram_mcp", platform="instagram")
                )

        if self.mcp.is_server_available("google_analytics"):
            cfg = self.mcp.get_server_config("google_analytics") or {}
            property_id = os.environ.get("GA4_PROPERTY_ID", "")
            days = "".join(ch for ch in date_preset if ch.isdigit()) or "28"
            res = self.mcp.call_tool(
                "google_analytics",
                cfg.get("tool_name", "run_report"),
                {
                    "property_id": property_id,
                    "date_ranges": [{"start_date": f"{days}daysAgo", "end_date": "today"}],
                    "dimensions": cfg.get("dimensions", ["pagePath"]),
                    "metrics": cfg.get("metrics", ["screenPageViews", "activeUsers"]),
                },
            )
            if res.success and res.data is not None:
                records.extend(
                    WindsorAnalyticsConnector.normalize_rows(res.data, default_source="google_analytics", platform="web")
                )

        return records


class BrowserResearchConnector:
    """Fetches latest web/search/YouTube/documentation context via configured MCP servers."""

    def __init__(self, mcp_manager: MCPConnectorManager) -> None:
        self.mcp = mcp_manager

    def is_configured(self) -> bool:
        return any(
            self.mcp.is_server_available(name)
            for name in ("google_search", "web_fetch", "browser", "youtube")
        )

    def fetch_url_context(self, url: str, max_chars: int = 2000) -> str:
        """Retrieve concise text content from a URL using an available web/browser MCP."""
        if not url:
            return ""

        if self.mcp.is_server_available("web_fetch"):
            res = self.mcp.call_tool("web_fetch", "fetch", {"url": url, "max_length": max_chars})
            if res.success and res.raw_text:
                return res.raw_text[:max_chars]

        if self.mcp.is_server_available("browser"):
            nav = self.mcp.call_tool("browser", "browser_navigate", {"url": url})
            if nav.success:
                snap = self.mcp.call_tool("browser", "browser_snapshot", {})
                if snap.success and snap.raw_text:
                    return snap.raw_text[:max_chars]

        return ""

    def search_topic(self, query: str, max_chars: int = 2000) -> str:
        """Search for latest topic context via Google/Brave Search MCP."""
        if not query or not self.mcp.is_server_available("google_search"):
            return ""
        cfg = self.mcp.get_server_config("google_search") or {}
        res = self.mcp.call_tool(
            "google_search",
            cfg.get("tool_name", "brave_web_search"),
            {"query": query, "count": 5},
        )
        if res.success and res.raw_text:
            return res.raw_text[:max_chars]
        return ""
