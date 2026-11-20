# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Tests for API key authentication and security middleware."""

from __future__ import annotations

import httpx
import pytest


class TestAuthMiddleware:
    """Verify API key enforcement on protected endpoints."""

    PROTECTED_ENDPOINTS = [
        ("GET", "/account"),
        ("GET", "/terminal"),
        ("GET", "/tick/EURUSD.a"),
        ("GET", "/symbol/EURUSD.a"),
        ("GET", "/symbols"),
        ("GET", "/rates/EURUSD.a"),
        ("GET", "/positions"),
        ("GET", "/orders"),
    ]

    @pytest.mark.parametrize("method,path", PROTECTED_ENDPOINTS)
    def test_protected_endpoint_rejects_no_key(
        self, unauth_client: httpx.Client, method: str, path: str
    ) -> None:
        """All protected endpoints should return 401 without an API key."""
        resp = unauth_client.request(method, path)
        assert resp.status_code == 401, f"{method} {path} should require API key"
        assert "error" in resp.json()

    @pytest.mark.parametrize("method,path", PROTECTED_ENDPOINTS)
    def test_protected_endpoint_rejects_wrong_key(
        self, bridge_url: str, method: str, path: str
    ) -> None:
        """All protected endpoints should return 401 with a wrong API key."""
        with httpx.Client(
            base_url=bridge_url,
            headers={"X-API-Key": "definitely-wrong-key"},
            timeout=10.0,
        ) as c:
            resp = c.request(method, path)
            assert resp.status_code == 401, f"{method} {path} should reject wrong key"

    @pytest.mark.parametrize("method,path", PROTECTED_ENDPOINTS)
    def test_protected_endpoint_accepts_valid_key(
        self, client: httpx.Client, method: str, path: str
    ) -> None:
        """All protected endpoints should accept a valid API key (not return 401)."""
        if path == "/rates/EURUSD.a":
            resp = client.request(
                method, path, params={"timeframe": 5, "start_pos": 0, "count": 1}
            )
        else:
            resp = client.request(method, path)
        assert resp.status_code != 401, f"{method} {path} should accept valid key"

    UNPROTECTED_ENDPOINTS = [
        ("GET", "/health"),
        ("GET", "/docs"),
        ("GET", "/openapi.json"),
    ]

    @pytest.mark.parametrize("method,path", UNPROTECTED_ENDPOINTS)
    def test_unprotected_endpoint_no_key_needed(
        self, unauth_client: httpx.Client, method: str, path: str
    ) -> None:
        """Unprotected endpoints should not return 401."""
        resp = unauth_client.request(method, path)
        assert resp.status_code != 401, f"{method} {path} should be open"

    def test_order_check_rejects_no_key(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.post("/order/check", json={"action": 1, "symbol": "EURUSD.a"})
        assert resp.status_code == 401

    def test_order_send_rejects_no_key(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.post("/order/send", json={"action": 1, "symbol": "EURUSD.a"})
        assert resp.status_code == 401

    def test_history_orders_rejects_no_key(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.get(
            "/history/orders",
            params={"start": "2025-01-01T00:00:00Z", "end": "2025-01-02T00:00:00Z"},
        )
        assert resp.status_code == 401

    def test_history_deals_rejects_no_key(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.get(
            "/history/deals",
            params={"start": "2025-01-01T00:00:00Z", "end": "2025-01-02T00:00:00Z"},
        )
        assert resp.status_code == 401
