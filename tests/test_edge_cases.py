# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Edge case and error handling tests for the MT5 bridge."""

from __future__ import annotations

import httpx
import pytest


class TestInvalidRequests:
    """Invalid inputs and edge cases."""

    def test_rates_count_zero(self, client: httpx.Client, symbol: str) -> None:
        """Count < 1 should be rejected by FastAPI validation."""
        resp = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": 0},
        )
        assert resp.status_code == 422  # Validation error

    def test_rates_count_exceeds_max(self, client: httpx.Client, symbol: str) -> None:
        """Count > 10000 should be rejected."""
        resp = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": 99999},
        )
        assert resp.status_code == 422

    def test_rates_range_missing_params(self, client: httpx.Client, symbol: str) -> None:
        """Missing required start/end params."""
        resp = client.get(
            f"/rates-range/{symbol}",
            params={"timeframe": 5},
        )
        assert resp.status_code == 422

    def test_order_send_empty_body(self, client: httpx.Client) -> None:
        """Empty body should fail validation (action is required)."""
        resp = client.post("/order/send", json={})
        assert resp.status_code == 422

    def test_order_check_empty_body(self, client: httpx.Client) -> None:
        resp = client.post("/order/check", json={})
        assert resp.status_code == 422

    def test_history_orders_missing_dates(self, client: httpx.Client) -> None:
        resp = client.get("/history/orders")
        assert resp.status_code == 422

    def test_history_deals_missing_dates(self, client: httpx.Client) -> None:
        resp = client.get("/history/deals")
        assert resp.status_code == 422

    def test_invalid_symbol_tick(self, client: httpx.Client) -> None:
        resp = client.get("/tick/TOTALLY_FAKE_SYMBOL_12345")
        assert resp.status_code == 502
        data = resp.json()
        assert "error" in data

    def test_invalid_symbol_info(self, client: httpx.Client) -> None:
        resp = client.get("/symbol/NOEXIST_XYZ")
        assert resp.status_code == 502

    def test_invalid_symbol_rates(self, client: httpx.Client) -> None:
        resp = client.get(
            "/rates/NOEXIST_XYZ",
            params={"timeframe": 5, "start_pos": 0, "count": 10},
        )
        # Could return 502 or 200 with 0 bars depending on MT5 behavior
        assert resp.status_code in (200, 502)

    def test_nonexistent_endpoint(self, client: httpx.Client) -> None:
        resp = client.get("/nonexistent_endpoint")
        assert resp.status_code == 404


class TestOpenAPIDoc:
    """Verify OpenAPI/Swagger documentation is available."""

    def test_docs_returns_200(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.get("/docs")
        assert resp.status_code == 200

    def test_redoc_returns_200(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.get("/redoc")
        assert resp.status_code == 200

    def test_openapi_json(self, unauth_client: httpx.Client) -> None:
        resp = unauth_client.get("/openapi.json")
        assert resp.status_code == 200
        data = resp.json()
        assert "paths" in data
        assert "info" in data
        assert data["info"]["title"] == "MT5 Bridge"

    def test_openapi_lists_all_endpoints(self, unauth_client: httpx.Client) -> None:
        data = unauth_client.get("/openapi.json").json()
        paths = list(data["paths"].keys())
        expected_paths = [
            "/health", "/account", "/terminal",
            "/tick/{symbol}", "/symbol/{symbol}", "/symbols",
            "/rates/{symbol}", "/rates-range/{symbol}",
            "/order/check", "/order/send",
            "/positions", "/orders",
            "/history/orders", "/history/deals",
        ]
        for ep in expected_paths:
            assert ep in paths, f"Missing endpoint in OpenAPI: {ep}"


class TestConcurrentRequests:
    """Basic concurrency — multiple rapid requests shouldn't crash the bridge."""

    def test_rapid_tick_requests(self, client: httpx.Client, symbol: str) -> None:
        """Fire several tick requests in quick succession."""
        responses = []
        for _ in range(10):
            resp = client.get(f"/tick/{symbol}")
            responses.append(resp)
        for resp in responses:
            assert resp.status_code == 200

    def test_rapid_health_checks(self, unauth_client: httpx.Client) -> None:
        """Fire several health checks rapidly."""
        for _ in range(20):
            resp = unauth_client.get("/health")
            assert resp.status_code == 200
