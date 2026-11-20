# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Order test suite — exercises the full order lifecycle via mt5-bridge.

╔══════════════════════════════════════════════════════════════════════╗
║  WARNING: This suite places REAL ORDERS on your MT5 account.       ║
║  Use a DEMO account only.  Positions and pending orders created    ║
║  during tests are cleaned up automatically, but failures or        ║
║  interruptions may leave residual positions.                       ║
╚══════════════════════════════════════════════════════════════════════╝

Covers:
  - Pre-flight order check (margin validation)
  - Market buy / sell
  - Close position (buy & sell)
  - Modify SL/TP on open positions
  - Pending orders: buy limit, sell limit, cancel, modify
  - Close-by opposite positions

Run:
    run_tests.bat -m orders          (order tests only)
    pytest -m orders -v              (via pytest directly)
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest

from helpers import resolve_filling_type

pytestmark = pytest.mark.orders

# ── MT5 trade action constants ──
TRADE_ACTION_DEAL = 1
TRADE_ACTION_PENDING = 5
TRADE_ACTION_SLTP = 6
TRADE_ACTION_MODIFY = 7
TRADE_ACTION_REMOVE = 8
TRADE_ACTION_CLOSE_BY = 10

# ── MT5 order type constants ──
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TYPE_BUY_LIMIT = 2
ORDER_TYPE_SELL_LIMIT = 3
ORDER_TYPE_BUY_STOP = 4
ORDER_TYPE_SELL_STOP = 5

# ── MT5 return codes ──
TRADE_RETCODE_DONE = 10009
TRADE_RETCODE_PLACED = 10008

# Magic number prefix for this suite (avoid collision with full test suite)
_MAGIC_BASE = 800000


# ── Helpers ──


def _get_tick(client: httpx.Client, symbol: str) -> dict[str, Any]:
    for attempt in range(3):
        try:
            r = client.get(f"/tick/{symbol}")
            assert r.status_code == 200
            return r.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    r = client.get(f"/tick/{symbol}")
    assert r.status_code == 200
    return r.json()


def _get_symbol_info(client: httpx.Client, symbol: str) -> dict[str, Any]:
    for attempt in range(3):
        try:
            r = client.get(f"/symbol/{symbol}")
            assert r.status_code == 200
            return r.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    r = client.get(f"/symbol/{symbol}")
    assert r.status_code == 200
    return r.json()


def _send_order(client: httpx.Client, order: dict[str, Any]) -> dict[str, Any]:
    """Send order — no retry (not idempotent)."""
    r = client.post("/order/send", json=order)
    assert r.status_code == 200, f"order/send HTTP error: {r.text}"
    return r.json()


def _get_positions(client: httpx.Client, symbol: str | None = None) -> list[dict[str, Any]]:
    params = {"symbol": symbol} if symbol else {}
    for attempt in range(3):
        try:
            r = client.get("/positions", params=params)
            assert r.status_code == 200
            return r.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    r = client.get("/positions", params=params)
    assert r.status_code == 200
    return r.json()


def _get_pending_orders(client: httpx.Client, symbol: str | None = None) -> list[dict[str, Any]]:
    params = {"symbol": symbol} if symbol else {}
    for attempt in range(3):
        try:
            r = client.get("/orders", params=params)
            assert r.status_code == 200
            return r.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    r = client.get("/orders", params=params)
    assert r.status_code == 200
    return r.json()


def _close_all_positions(client: httpx.Client, symbol: str, filling: int) -> None:
    positions = _get_positions(client, symbol)
    for pos in positions:
        close_type = ORDER_TYPE_SELL if pos["type"] == ORDER_TYPE_BUY else ORDER_TYPE_BUY
        tick = _get_tick(client, symbol)
        price = tick["ask"] if close_type == ORDER_TYPE_BUY else tick["bid"]
        try:
            _send_order(client, {
                "action": TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": pos["volume"],
                "type": close_type,
                "price": price,
                "position": pos["ticket"],
                "deviation": 50,
                "magic": _MAGIC_BASE,
                "comment": "order_test_cleanup",
                "type_filling": filling,
            })
        except Exception:
            pass


def _cancel_all_pending(client: httpx.Client, symbol: str) -> None:
    orders = _get_pending_orders(client, symbol)
    for order in orders:
        try:
            _send_order(client, {
                "action": TRADE_ACTION_REMOVE,
                "order": order["ticket"],
            })
        except Exception:
            pass


# ── Fixtures ──


@pytest.fixture()
def sym_info(client: httpx.Client, symbol: str) -> dict[str, Any]:
    return _get_symbol_info(client, symbol)


@pytest.fixture()
def min_volume(sym_info: dict[str, Any]) -> float:
    return sym_info["volume_min"]


@pytest.fixture()
def filling(sym_info: dict[str, Any]) -> int:
    return resolve_filling_type(sym_info.get("filling_mode", 0))


@pytest.fixture()
def tick(client: httpx.Client, symbol: str) -> dict[str, Any]:
    return _get_tick(client, symbol)


@pytest.fixture(autouse=True)
def _cleanup(client: httpx.Client, symbol: str, sym_info: dict[str, Any]) -> Any:
    """Cleanup positions and pending orders after each test."""
    fill = resolve_filling_type(sym_info.get("filling_mode", 0))
    yield
    _cancel_all_pending(client, symbol)
    _close_all_positions(client, symbol, fill)


# ── 1. Order Check ──


class TestOrdersCheck:
    """POST /order/check — pre-flight validation without execution."""

    def test_check_buy(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float, filling: int
    ) -> None:
        r = client.post("/order/check", json={
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "deviation": 20,
            "type_filling": filling,
        })
        assert r.status_code == 200
        body = r.json()
        assert "retcode" in body
        assert "margin" in body
        assert body["margin"] > 0

    def test_check_sell(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float, filling: int
    ) -> None:
        r = client.post("/order/check", json={
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick["bid"],
            "deviation": 20,
            "type_filling": filling,
        })
        assert r.status_code == 200
        body = r.json()
        assert "retcode" in body
        assert body["margin"] > 0


# ── 2. Market Orders ──


class TestOrdersMarket:
    """POST /order/send — market buy and sell."""

    def test_market_buy(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float, filling: int
    ) -> None:
        result = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "deviation": 50,
            "magic": _MAGIC_BASE + 1,
            "comment": "ord_test_buy",
            "type_filling": filling,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE
        assert result.get("order", 0) > 0

        # Verify position exists
        positions = _get_positions(client, symbol)
        ours = [p for p in positions if p["magic"] == _MAGIC_BASE + 1]
        assert len(ours) > 0
        assert ours[0]["type"] == ORDER_TYPE_BUY

    def test_market_sell(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float, filling: int
    ) -> None:
        result = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick["bid"],
            "deviation": 50,
            "magic": _MAGIC_BASE + 2,
            "comment": "ord_test_sell",
            "type_filling": filling,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE
        assert result.get("order", 0) > 0

    def test_market_buy_with_sl_tp(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float,
        filling: int, sym_info: dict
    ) -> None:
        point = sym_info["point"]
        digits = sym_info["digits"]
        price = tick["ask"]
        sl = round(price - 500 * point, digits)
        tp = round(price + 500 * point, digits)

        result = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": price,
            "sl": sl,
            "tp": tp,
            "deviation": 50,
            "magic": _MAGIC_BASE + 3,
            "comment": "ord_test_buy_sltp",
            "type_filling": filling,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = _get_positions(client, symbol)
        ours = [p for p in positions if p["magic"] == _MAGIC_BASE + 3]
        assert len(ours) > 0
        assert ours[0]["sl"] > 0
        assert ours[0]["tp"] > 0


# ── 3. Close Positions ──


class TestOrdersClose:
    """Close open positions via counter-trade."""

    def test_close_buy(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float, filling: int
    ) -> None:
        """Open a buy then close it."""
        result = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "deviation": 50,
            "magic": _MAGIC_BASE + 10,
            "comment": "ord_test_to_close",
            "type_filling": filling,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = _get_positions(client, symbol)
        ours = [p for p in positions if p["magic"] == _MAGIC_BASE + 10]
        assert len(ours) > 0
        ticket = ours[0]["ticket"]

        # Close
        fresh_tick = _get_tick(client, symbol)
        close = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": fresh_tick["bid"],
            "position": ticket,
            "deviation": 50,
            "magic": _MAGIC_BASE + 10,
            "comment": "ord_test_close",
            "type_filling": filling,
        })
        assert close["retcode"] == TRADE_RETCODE_DONE

        positions = _get_positions(client, symbol)
        remaining = [p for p in positions if p["ticket"] == ticket]
        assert len(remaining) == 0


# ── 4. Modify SL/TP ──


class TestOrdersModifySLTP:
    """TRADE_ACTION_SLTP — add or change SL/TP on an open position."""

    def test_add_sl_tp(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float,
        filling: int, sym_info: dict
    ) -> None:
        result = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "deviation": 50,
            "magic": _MAGIC_BASE + 20,
            "comment": "ord_test_sltp",
            "type_filling": filling,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = _get_positions(client, symbol)
        ours = [p for p in positions if p["magic"] == _MAGIC_BASE + 20]
        assert len(ours) > 0
        pos = ours[0]

        point = sym_info["point"]
        digits = sym_info["digits"]
        sl = round(pos["price_open"] - 500 * point, digits)
        tp = round(pos["price_open"] + 500 * point, digits)

        modify = _send_order(client, {
            "action": TRADE_ACTION_SLTP,
            "symbol": symbol,
            "position": pos["ticket"],
            "sl": sl,
            "tp": tp,
        })
        assert modify["retcode"] == TRADE_RETCODE_DONE

        positions = _get_positions(client, symbol)
        updated = [p for p in positions if p["ticket"] == pos["ticket"]]
        assert len(updated) > 0
        assert updated[0]["sl"] != 0.0
        assert updated[0]["tp"] != 0.0


# ── 5. Pending Orders ──


class TestOrdersPending:
    """TRADE_ACTION_PENDING — place, verify, modify, and cancel."""

    def test_buy_limit(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float,
        filling: int, sym_info: dict
    ) -> None:
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick["ask"] - 200 * point, digits)

        result = _send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": _MAGIC_BASE + 30,
            "comment": "ord_test_blimit",
            "type_filling": filling,
        })
        assert result["retcode"] in (TRADE_RETCODE_DONE, TRADE_RETCODE_PLACED)

        orders = _get_pending_orders(client, symbol)
        ours = [o for o in orders if o["magic"] == _MAGIC_BASE + 30]
        assert len(ours) > 0
        assert ours[0]["type"] == ORDER_TYPE_BUY_LIMIT

    def test_sell_limit(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float,
        filling: int, sym_info: dict
    ) -> None:
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick["bid"] + 200 * point, digits)

        result = _send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": _MAGIC_BASE + 31,
            "comment": "ord_test_slimit",
            "type_filling": filling,
        })
        assert result["retcode"] in (TRADE_RETCODE_DONE, TRADE_RETCODE_PLACED)

    def test_cancel_pending(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float,
        filling: int, sym_info: dict
    ) -> None:
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick["ask"] - 200 * point, digits)

        result = _send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": _MAGIC_BASE + 32,
            "comment": "ord_test_to_cancel",
            "type_filling": filling,
        })
        assert result["retcode"] in (TRADE_RETCODE_DONE, TRADE_RETCODE_PLACED)

        orders = _get_pending_orders(client, symbol)
        ours = [o for o in orders if o["magic"] == _MAGIC_BASE + 32]
        assert len(ours) > 0
        order_ticket = ours[0]["ticket"]

        cancel = _send_order(client, {
            "action": TRADE_ACTION_REMOVE,
            "order": order_ticket,
        })
        assert cancel["retcode"] == TRADE_RETCODE_DONE

        orders = _get_pending_orders(client, symbol)
        remaining = [o for o in orders if o["ticket"] == order_ticket]
        assert len(remaining) == 0

    def test_modify_pending(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float,
        filling: int, sym_info: dict
    ) -> None:
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick["ask"] - 200 * point, digits)

        result = _send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": _MAGIC_BASE + 33,
            "comment": "ord_test_to_modify",
            "type_filling": filling,
        })
        assert result["retcode"] in (TRADE_RETCODE_DONE, TRADE_RETCODE_PLACED)

        orders = _get_pending_orders(client, symbol)
        ours = [o for o in orders if o["magic"] == _MAGIC_BASE + 33]
        assert len(ours) > 0
        order_ticket = ours[0]["ticket"]

        new_price = round(tick["ask"] - 400 * point, digits)
        sl = round(new_price - 300 * point, digits)
        tp = round(new_price + 300 * point, digits)

        modify = _send_order(client, {
            "action": TRADE_ACTION_MODIFY,
            "order": order_ticket,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": new_price,
            "sl": sl,
            "tp": tp,
            "type_filling": filling,
        })
        assert modify["retcode"] == TRADE_RETCODE_DONE


# ── 6. Close-By ──


class TestOrdersCloseBy:
    """TRADE_ACTION_CLOSE_BY — close a position using an opposite one."""

    def test_close_by_opposite(
        self, client: httpx.Client, symbol: str, tick: dict, min_volume: float, filling: int
    ) -> None:
        buy = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "deviation": 50,
            "magic": _MAGIC_BASE + 40,
            "comment": "ord_test_cb_buy",
            "type_filling": filling,
        })
        assert buy["retcode"] == TRADE_RETCODE_DONE

        fresh_tick = _get_tick(client, symbol)
        sell = _send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": fresh_tick["bid"],
            "deviation": 50,
            "magic": _MAGIC_BASE + 41,
            "comment": "ord_test_cb_sell",
            "type_filling": filling,
        })
        assert sell["retcode"] == TRADE_RETCODE_DONE

        positions = _get_positions(client, symbol)
        buys = [p for p in positions if p["magic"] == _MAGIC_BASE + 40 and p["type"] == ORDER_TYPE_BUY]
        sells = [p for p in positions if p["magic"] == _MAGIC_BASE + 41 and p["type"] == ORDER_TYPE_SELL]

        if not buys or not sells:
            pytest.skip("Broker uses netting — close-by not applicable")

        close_by = _send_order(client, {
            "action": TRADE_ACTION_CLOSE_BY,
            "symbol": symbol,
            "position": buys[0]["ticket"],
            "position_by": sells[0]["ticket"],
        })
        assert close_by["retcode"] == TRADE_RETCODE_DONE
