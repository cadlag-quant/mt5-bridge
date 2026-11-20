# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Tests for the /health endpoint and basic bridge connectivity."""

from __future__ import annotations

import httpx
import pytest


class TestHealth:
    """Health endpoint — unauthenticated, always available."""

    def test_health_returns_200(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.get("/health")
        assert resp.status_code == 200

    def test_health_schema(self, unauth_client: httpx.Client) -> None:
        data = unauth_client.get("/health").json()
        assert "connected" in data
        assert "terminal_connected" in data
        assert "trade_allowed" in data
        assert "timestamp" in data

    def test_health_connected(self, unauth_client: httpx.Client) -> None:
        data = unauth_client.get("/health").json()
        assert data["connected"] is True, "Bridge should report MT5 connected"

    def test_health_terminal_connected(self, unauth_client: httpx.Client) -> None:
        data = unauth_client.get("/health").json()
        assert data["terminal_connected"] is True, "Terminal should be connected"

    def test_health_trade_allowed(self, unauth_client: httpx.Client) -> None:
        data = unauth_client.get("/health").json()
        assert data["trade_allowed"] is True, "Trade should be allowed on demo account"

    def test_health_server_time_present(self, unauth_client: httpx.Client) -> None:
        data = unauth_client.get("/health").json()
        if data["connected"]:
            assert data.get("server_time") is not None, "Server time should be present when connected"
            assert isinstance(data["server_time"], (int, float))
            assert data["server_time"] > 0

    def test_health_no_api_key_required(self, unauth_client: httpx.Client) -> None:
        """Health must be accessible without X-API-Key."""
        resp = unauth_client.get("/health")
        assert resp.status_code == 200
        assert "error" not in resp.json()


class TestDebugLogs:
    """Debug log endpoint (requires API key)."""

    def test_debug_logs_returns_200(self, client: httpx.Client) -> None:
        resp = client.get("/debug/logs")
        assert resp.status_code == 200

    def test_debug_logs_schema(self, client: httpx.Client) -> None:
        data = client.get("/debug/logs").json()
        assert "count" in data
        assert "lines" in data
        assert isinstance(data["lines"], list)

    def test_debug_logs_with_limit(self, client: httpx.Client) -> None:
        data = client.get("/debug/logs", params={"n": 5}).json()
        assert data["count"] <= 5
