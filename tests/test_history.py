# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Tests for historical orders and deals endpoints."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from helpers import resolve_filling_type

# Re-use trade constants
TRADE_ACTION_DEAL = 1
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_FILLING_FOK = 0
TRADE_RETCODE_DONE = 10009


def _get(client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
    """GET with retry on transient network errors (idempotent)."""
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            resp = client.get(url, **kwargs)
            return resp
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError) as e:
            last_err = e
            time.sleep(0.5 * (attempt + 1))
    raise last_err  # type: ignore[misc]


def _send_order(client: httpx.Client, order: dict[str, Any]) -> dict[str, Any]:
    """Send an order — NO retry (order placement is not idempotent)."""
    resp = client.post("/order/send", json=order)
    assert resp.status_code == 200, f"order/send failed: {resp.text}"
    return resp.json()


class TestHistoryOrders:
    """GET /history/orders — historical orders within a date range."""

    def test_history_orders_returns_200(self, client: httpx.Client) -> None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        resp = client.get(
            "/history/orders",
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        assert resp.status_code == 200

    def test_history_orders_returns_list(self, client: httpx.Client) -> None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        data = client.get(
            "/history/orders",
            params={"start": start.isoformat(), "end": end.isoformat()},
        ).json()
        assert isinstance(data, list)

    def test_history_orders_schema(self, client: httpx.Client) -> None:
        """If there are historical orders, verify the schema."""
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        data = client.get(
            "/history/orders",
            params={"start": start.isoformat(), "end": end.isoformat()},
        ).json()
        if len(data) > 0:
            order = data[0]
            required = [
                "ticket", "symbol", "type", "volume_initial",
                "volume_current", "price_open", "state", "magic",
                "comment", "time_setup",
            ]
            for field in required:
                assert field in order, f"Missing history order field: {field}"

    @pytest.mark.orders
    def test_history_orders_after_trade(
        self, client: httpx.Client, symbol: str
    ) -> None:
        """Execute a round-trip trade and verify it shows in history."""
        # Get symbol info for filling mode
        sym_info = _get(client, f"/symbol/{symbol}").json()
        filling = resolve_filling_type(sym_info.get("filling_mode", 0))
        vol = sym_info["volume_min"]

        # Buy
        tick = _get(client, f"/tick/{symbol}").json()
        buy = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": vol,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "deviation": 50,
            "magic": 800001,
            "comment": "test_hist",
            "type_filling": filling,
        })
        assert buy["retcode"] == TRADE_RETCODE_DONE

        # Close
        positions = _get(client, "/positions", params={"symbol": symbol}).json()
        our = [p for p in positions if p["magic"] == 800001]
        if our:
            tick = _get(client, f"/tick/{symbol}").json()
            _send_order(client, {
                "action": TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": vol,
                "type": ORDER_TYPE_SELL,
                "price": tick["bid"],
                "position": our[0]["ticket"],
                "deviation": 50,
                "magic": 800001,
                "comment": "test_hist_close",
                "type_filling": filling,
            })

        # Check history — use a wide time range to account for broker server timezone
        end = datetime.now(timezone.utc) + timedelta(days=1)
        start = end - timedelta(days=2)
        data = _get(
            client,
            "/history/orders",
            params={"start": start.isoformat(), "end": end.isoformat()},
        ).json()
        assert len(data) > 0, "Should have at least one historical order after trading"

    def test_history_orders_empty_far_past(self, client: httpx.Client) -> None:
        """Very old date range should return empty or few results."""
        start = datetime(2000, 1, 1, tzinfo=timezone.utc)
        end = datetime(2000, 1, 2, tzinfo=timezone.utc)
        data = client.get(
            "/history/orders",
            params={"start": start.isoformat(), "end": end.isoformat()},
        ).json()
        assert isinstance(data, list)
        assert len(data) == 0


class TestHistoryDeals:
    """GET /history/deals — historical deals within a date range."""

    def test_history_deals_returns_200(self, client: httpx.Client) -> None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        resp = client.get(
            "/history/deals",
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        assert resp.status_code == 200

    def test_history_deals_returns_list(self, client: httpx.Client) -> None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        data = client.get(
            "/history/deals",
            params={"start": start.isoformat(), "end": end.isoformat()},
        ).json()
        assert isinstance(data, list)

    def test_history_deals_schema(self, client: httpx.Client) -> None:
        """If there are historical deals, verify the schema."""
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        data = client.get(
            "/history/deals",
            params={"start": start.isoformat(), "end": end.isoformat()},
        ).json()
        if len(data) > 0:
            deal = data[0]
            required = [
                "ticket", "order", "symbol", "type", "volume",
                "price", "profit", "commission", "swap", "fee",
                "magic", "comment", "time",
            ]
            for field in required:
                assert field in deal, f"Missing history deal field: {field}"

    @pytest.mark.orders
    def test_history_deals_after_trade(
        self, client: httpx.Client, symbol: str
    ) -> None:
        """After a round-trip trade, deals should appear in history."""
        sym_info = _get(client, f"/symbol/{symbol}").json()
        filling = resolve_filling_type(sym_info.get("filling_mode", 0))
        vol = sym_info["volume_min"]

        tick = _get(client, f"/tick/{symbol}").json()
        buy = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": vol,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "deviation": 50,
            "magic": 800002,
            "comment": "test_deal_hist",
            "type_filling": filling,
        })
        assert buy["retcode"] == TRADE_RETCODE_DONE

        # Close
        positions = _get(client, "/positions", params={"symbol": symbol}).json()
        our = [p for p in positions if p["magic"] == 800002]
        if our:
            tick = _get(client, f"/tick/{symbol}").json()
            _send_order(client, {
                "action": TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": vol,
                "type": ORDER_TYPE_SELL,
                "price": tick["bid"],
                "position": our[0]["ticket"],
                "deviation": 50,
                "magic": 800002,
                "comment": "test_deal_hist_close",
                "type_filling": filling,
            })

        # Use a wide time range to account for broker server timezone
        end = datetime.now(timezone.utc) + timedelta(days=1)
        start = end - timedelta(days=2)
        data = client.get(
            "/history/deals",
            params={"start": start.isoformat(), "end": end.isoformat()},
        ).json()
        assert len(data) > 0, "Should have deals after a round-trip trade"
