"""Domain connectors built on MCPConnectorManager (Windsor.ai, YouTube, Instagram, GA4, Search, Browser)."""

from __future__ import annotations

import logging
import os
from typing import Any

from engine.mcp.client import MCPConnectorManager

logger = logging.getLogger(__name__)


class WindsorAnalyticsConnector:
    """Fetches and normalizes multi-channel account analytics from Windsor.ai MCP."""

    DEFAULT_FIELDS = [
        "date",
        "source",
        "campaign",
        "video_id",
        "impressions",
        "reach",
        "views",
        "video_views",
        "likes",
        "comments",
        "shares",
        "saves",
        "average_view_percentage",
        "estimated_minutes_watched",
        "subscribers_gained",
    ]

    def __init__(self, mcp_manager: MCPConnectorManager, server_name: str = "windsor_ai") -> None:
        self.mcp = mcp_manager
        self.server_name = server_name

    def is_configured(self) -> bool:
        return self.mcp.is_server_available(self.server_name)

    def fetch_account_metrics(
        self,
        date_preset: str = "last_28d",
        data_sources: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query Windsor.ai MCP and normalize rows into analytics_insights video dicts."""
        if not self.is_configured():
            return []

        cfg = self.mcp.get_server_config(self.server_name) or {}
        tool_name = cfg.get("tool_name", "get_data")
        sources = data_sources or [
            s.strip()
            for s in os.environ.get("WINDSOR_DATA_SOURCES", "youtube,instagram").split(",")
            if s.strip()
        ]
        result = self.mcp.call_tool(
            self.server_name,
            tool_name,
            {
                "date_preset": date_preset,
                "data_sources": sources,
                "fields": self.DEFAULT_FIELDS,
            },
        )
        if not result.success or result.data is None:
            logger.info("Windsor.ai MCP sync skipped/empty: %s", result.error or "no data")
            return []

        return self.normalize_rows(result.data, default_source="windsor_ai")

    @staticmethod
    def normalize_rows(payload: Any, *, default_source: str = "windsor_ai") -> list[dict[str, Any]]:
        """Normalize Windsor.ai / Instagram / GA4 MCP rows into @marginofmath video metric dicts."""
        rows: list[dict[str, Any]]
        if isinstance(payload, list):
            rows = [r for r in payload if isinstance(r, dict)]
        elif isinstance(payload, dict):
            candidate = payload.get("data") or payload.get("rows") or payload.get("records") or []
            rows = [r for r in candidate if isinstance(r, dict)] if isinstance(candidate, list) else []
        else:
            return []

        normalized: list[dict[str, Any]] = []
        for idx, row in enumerate(rows):
            vid = str(
                row.get("video_id")
                or row.get("media_id")
                or row.get("post_id")
                or row.get("id")
                or f"{default_source}-{row.get('date', 'undated')}-{idx}"
            ).strip()
            fmt = str(row.get("format") or row.get("media_type") or "short").lower()
            if fmt not in ("short", "longform"):
                fmt = "longform" if "long" in fmt or "video" == fmt else "short"

            normalized.append(
                {
                    "video_id": vid,
                    "format": fmt,
                    "title": str(row.get("title") or row.get("campaign") or row.get("caption") or ""),
                    "topic_id": str(row.get("topic_id") or ""),
                    "opening_hook": str(row.get("opening_hook") or ""),
                    "views": int(row.get("views") or row.get("video_views") or row.get("impressions") or 0),
                    "reach": int(row.get("reach") or row.get("impressions") or 0),
                    "saves": int(row.get("saves") or 0),
                    "shares": int(row.get("shares") or 0),
                    "likes": int(row.get("likes") or 0),
                    "comments": int(row.get("comments") or 0),
                    "average_view_duration_sec": round(float(row.get("average_view_duration_sec") or row.get("averageViewDuration") or 0.0), 2),
                    "average_view_percentage": round(float(row.get("average_view_percentage") or row.get("averageViewPercentage") or 0.0), 2),
                    "estimated_minutes_watched": round(float(row.get("estimated_minutes_watched") or row.get("estimatedMinutesWatched") or 0.0), 2),
                    "subscribers_gained": int(row.get("subscribers_gained") or row.get("subscribersGained") or 0),
                    "retention_summary": row.get("retention_summary") or {},
                    "source": str(row.get("source") or default_source),
                }
            )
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
                records.extend(WindsorAnalyticsConnector.normalize_rows(res.data, default_source="instagram_mcp"))

        if self.mcp.is_server_available("google_analytics"):
            cfg = self.mcp.get_server_config("google_analytics") or {}
            property_id = os.environ.get("GA4_PROPERTY_ID", "")
            res = self.mcp.call_tool(
                "google_analytics",
                cfg.get("tool_name", "run_report"),
                {"property_id": property_id, "date_range": date_preset},
            )
            if res.success and res.data is not None:
                records.extend(WindsorAnalyticsConnector.normalize_rows(res.data, default_source="google_analytics"))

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
