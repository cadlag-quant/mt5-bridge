# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Sweep test suite — lightweight API validation for mt5-bridge.

Hits every bridge and supervisor endpoint once to confirm the API surface
is functional.  Does NOT exercise edge cases, order lifecycles, or MT5
terminal behaviour in depth; that is the job of the full test suite.

Run:
    run_tests.bat              (sweep only, default)
    run_tests.bat --full       (full suite)
    pytest -m sweep            (sweep via pytest directly)
"""

from __future__ import annotations

import datetime as dt

import httpx
import pytest

pytestmark = pytest.mark.sweep


# ── Health & Debug ────────────────────────────────────────────────────


class TestSweepHealth:
    """Verify /health and /debug/logs respond correctly."""

    def test_health(self, client: httpx.Client) -> None:
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        assert "connected" in body
        assert "terminal_connected" in body

    def test_debug_logs(self, client: httpx.Client) -> None:
        r = client.get("/debug/logs", params={"n": 5})
        assert r.status_code == 200
        body = r.json()
        assert "lines" in body


# ── Account & Terminal ────────────────────────────────────────────────


class TestSweepAccount:
    """Verify account and terminal info endpoints."""

    def test_account_info(self, client: httpx.Client) -> None:
        r = client.get("/account")
        assert r.status_code == 200
        body = r.json()
        assert "login" in body
        assert "balance" in body
        assert "equity" in body

    def test_terminal_info(self, client: httpx.Client) -> None:
        r = client.get("/terminal")
        assert r.status_code == 200
        body = r.json()
        assert "connected" in body


# ── Market Data ───────────────────────────────────────────────────────


class TestSweepMarketData:
    """Verify symbol, tick, and rates endpoints."""

    def test_symbol_info(self, client: httpx.Client, symbol: str) -> None:
        r = client.get(f"/symbol/{symbol}")
        assert r.status_code == 200
        body = r.json()
        assert "name" in body
        assert "point" in body

    def test_symbols_list(self, client: httpx.Client) -> None:
        r = client.get("/symbols")
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, list)
        assert len(body) > 0

    def test_tick(self, client: httpx.Client, symbol: str) -> None:
        r = client.get(f"/tick/{symbol}")
        assert r.status_code == 200
        body = r.json()
        assert "bid" in body
        assert "ask" in body

    def test_rates_from_pos(self, client: httpx.Client, symbol: str) -> None:
        r = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 16385, "start_pos": 0, "count": 5},
        )
        assert r.status_code == 200
        body = r.json()
        assert "bars" in body
        assert len(body["bars"]) > 0
        bar = body["bars"][0]
        assert "open" in bar and "close" in bar

    def test_rates_range(self, client: httpx.Client, symbol: str) -> None:
        end = dt.datetime.now(dt.timezone.utc)
        start = end - dt.timedelta(days=7)
        r = client.get(
            f"/rates-range/{symbol}",
            params={
                "timeframe": 16408,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert "bars" in body


# ── Orders ────────────────────────────────────────────────────────────


class TestSweepOrders:
    """Verify order-check, positions, and orders endpoints.

    order/send is intentionally skipped — the sweep suite must be
    side-effect-free so it can run any time without risk.
    """

    def test_order_check(self, client: httpx.Client, symbol: str) -> None:
        """Pre-flight check: validates body without executing a trade."""
        payload = {
            "symbol": symbol,
            "volume": 0.01,
            "type": 0,  # ORDER_TYPE_BUY
            "price": 0.0,  # market
            "action": 1,  # TRADE_ACTION_DEAL
        }
        r = client.post("/order/check", json=payload)
        # 200 if check succeeds, 502 if MT5 rejects (still a valid bridge response)
        assert r.status_code in (200, 502)

    def test_positions_list(self, client: httpx.Client) -> None:
        r = client.get("/positions")
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, list)

    def test_orders_list(self, client: httpx.Client) -> None:
        r = client.get("/orders")
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, list)


# ── History ───────────────────────────────────────────────────────────


class TestSweepHistory:
    """Verify historical orders and deals endpoints."""

    def test_history_orders(self, client: httpx.Client) -> None:
        end = dt.datetime.now(dt.timezone.utc)
        start = end - dt.timedelta(days=30)
        r = client.get(
            "/history/orders",
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, list)

    def test_history_deals(self, client: httpx.Client) -> None:
        end = dt.datetime.now(dt.timezone.utc)
        start = end - dt.timedelta(days=30)
        r = client.get(
            "/history/deals",
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, list)


# ── Auth ──────────────────────────────────────────────────────────────


class TestSweepAuth:
    """Verify that auth rejection works on a protected endpoint."""

    def test_no_api_key_rejected(self, unauth_client: httpx.Client) -> None:
        r = unauth_client.get("/account")
        assert r.status_code in (401, 403)


# ── Supervisor ────────────────────────────────────────────────────────


class TestSweepSupervisor:
    """Verify supervisor status endpoint (read-only)."""

    def test_supervisor_status(self, supervisor_client: httpx.Client) -> None:
        r = supervisor_client.get("/status")
        assert r.status_code == 200
        body = r.json()
        assert "app_status" in body

    def test_supervisor_no_auth_rejected(
        self, supervisor_unauth_client: httpx.Client
    ) -> None:
        r = supervisor_unauth_client.post("/restart")
        assert r.status_code in (401, 403)
