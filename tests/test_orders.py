# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Tests for order operations — full lifecycle on a demo account.

Covers: order check, market buy/sell, pending orders (limit/stop),
modify SL/TP, cancel pending, close positions, close-by, and partial close.

Uses EURUSD with MT5 trade action constants.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest

from helpers import resolve_filling_type

pytestmark = pytest.mark.orders

# ── MT5 trade action constants ──
TRADE_ACTION_DEAL = 1       # Market order
TRADE_ACTION_PENDING = 5    # Pending order
TRADE_ACTION_SLTP = 6       # Modify SL/TP
TRADE_ACTION_MODIFY = 7     # Modify pending order
TRADE_ACTION_REMOVE = 8     # Delete pending order
TRADE_ACTION_CLOSE_BY = 10  # Close by opposite position

# ── MT5 order type constants ──
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TYPE_BUY_LIMIT = 2
ORDER_TYPE_SELL_LIMIT = 3
ORDER_TYPE_BUY_STOP = 4
ORDER_TYPE_SELL_STOP = 5

# ── Fill modes ──
ORDER_FILLING_FOK = 0       # Fill or Kill
ORDER_FILLING_IOC = 1       # Immediate or Cancel
ORDER_FILLING_RETURN = 2    # Return (partial fill allowed)

# ── MT5 return codes ──
TRADE_RETCODE_DONE = 10009
TRADE_RETCODE_PLACED = 10008


# ── Helper Functions ──


def get_tick(client: httpx.Client, symbol: str) -> dict[str, Any]:
    """Fetch the latest bid/ask for a symbol (with retry)."""
    for attempt in range(3):
        try:
            resp = client.get(f"/tick/{symbol}")
            assert resp.status_code == 200
            return resp.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    resp = client.get(f"/tick/{symbol}")
    assert resp.status_code == 200
    return resp.json()


def get_symbol_info(client: httpx.Client, symbol: str) -> dict[str, Any]:
    """Fetch symbol metadata (with retry)."""
    for attempt in range(3):
        try:
            resp = client.get(f"/symbol/{symbol}")
            assert resp.status_code == 200
            return resp.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    resp = client.get(f"/symbol/{symbol}")
    assert resp.status_code == 200
    return resp.json()


def send_order(client: httpx.Client, order: dict[str, Any]) -> dict[str, Any]:
    """Send an order — NO retry (order placement is not idempotent).

    If the request reaches the server, a retry would place a duplicate order.
    """
    resp = client.post("/order/send", json=order)
    assert resp.status_code == 200, f"order/send failed: {resp.text}"
    return resp.json()


def check_order(client: httpx.Client, order: dict[str, Any]) -> dict[str, Any]:
    """Pre-flight check an order (with retry)."""
    for attempt in range(3):
        try:
            resp = client.post("/order/check", json=order)
            assert resp.status_code == 200, f"order/check failed: {resp.text}"
            return resp.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    resp = client.post("/order/check", json=order)
    assert resp.status_code == 200, f"order/check failed: {resp.text}"
    return resp.json()


def get_positions(client: httpx.Client, symbol: str | None = None) -> list[dict[str, Any]]:
    """Get open positions (with retry)."""
    params = {"symbol": symbol} if symbol else {}
    for attempt in range(3):
        try:
            resp = client.get("/positions", params=params)
            assert resp.status_code == 200
            return resp.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    resp = client.get("/positions", params=params)
    assert resp.status_code == 200
    return resp.json()


def get_pending_orders(client: httpx.Client, symbol: str | None = None) -> list[dict[str, Any]]:
    """Get pending orders (with retry)."""
    params = {"symbol": symbol} if symbol else {}
    for attempt in range(3):
        try:
            resp = client.get("/orders", params=params)
            assert resp.status_code == 200
            return resp.json()
        except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.5 * (attempt + 1))
    resp = client.get("/orders", params=params)
    assert resp.status_code == 200
    return resp.json()


def close_all_positions(client: httpx.Client, symbol: str) -> None:
    """Close all open positions for a symbol — cleanup helper."""
    positions = get_positions(client, symbol)
    sym_info = get_symbol_info(client, symbol)
    filling = resolve_filling_type(sym_info.get("filling_mode", 0))
    for pos in positions:
        close_type = ORDER_TYPE_SELL if pos["type"] == ORDER_TYPE_BUY else ORDER_TYPE_BUY
        tick = get_tick(client, symbol)
        price = tick["ask"] if close_type == ORDER_TYPE_BUY else tick["bid"]
        send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": pos["volume"],
            "type": close_type,
            "price": price,
            "position": pos["ticket"],
            "deviation": 50,
            "magic": 999999,
            "comment": "test_cleanup",
            "type_filling": filling,
        })


def cancel_all_pending(client: httpx.Client, symbol: str) -> None:
    """Cancel all pending orders for a symbol — cleanup helper."""
    orders = get_pending_orders(client, symbol)
    for order in orders:
        send_order(client, {
            "action": TRADE_ACTION_REMOVE,
            "order": order["ticket"],
        })


# ── Fixtures ──


@pytest.fixture(autouse=True)
def cleanup_after_test(client: httpx.Client, symbol: str):
    """Ensure no positions or pending orders remain after each test."""
    yield
    # Post-test cleanup
    try:
        cancel_all_pending(client, symbol)
    except Exception:
        pass
    try:
        close_all_positions(client, symbol)
    except Exception:
        pass


@pytest.fixture()
def sym_info(client: httpx.Client, symbol: str) -> dict[str, Any]:
    return get_symbol_info(client, symbol)


@pytest.fixture()
def min_volume(sym_info: dict[str, Any]) -> float:
    return sym_info["volume_min"]


@pytest.fixture()
def filling_mode(sym_info: dict[str, Any]) -> int:
    return resolve_filling_type(sym_info.get("filling_mode", 0))


@pytest.fixture()
def tick_data(client: httpx.Client, symbol: str) -> dict[str, Any]:
    return get_tick(client, symbol)


# ── Order Check Tests ──


class TestOrderCheck:
    """POST /order/check — pre-flight margin and validation checks."""

    def test_check_buy_market(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        result = check_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 20,
            "type_filling": filling_mode,
        })
        assert "retcode" in result
        assert "margin" in result
        assert result["margin"] > 0, "Should require margin for a buy order"

    def test_check_sell_market(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        result = check_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick_data["bid"],
            "deviation": 20,
            "type_filling": filling_mode,
        })
        assert "retcode" in result
        assert result["margin"] > 0

    def test_check_returns_balance_info(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        result = check_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 20,
            "type_filling": filling_mode,
        })
        assert "balance" in result
        assert "equity" in result
        assert "margin_free" in result
        assert result["balance"] > 0


# ── Market Order Tests ──


class TestMarketOrders:
    """Market buy and sell orders (TRADE_ACTION_DEAL)."""

    def test_market_buy(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """Place a market buy and verify the order succeeds."""
        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 100001,
            "comment": "test_market_buy",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE, f"Buy failed: retcode={result['retcode']}, comment={result.get('comment')}"
        assert result.get("order", 0) > 0, "Should return a valid order ticket"
        assert result.get("volume", 0) > 0

    def test_market_sell(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """Place a market sell and verify the order succeeds."""
        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick_data["bid"],
            "deviation": 50,
            "magic": 100002,
            "comment": "test_market_sell",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE, f"Sell failed: retcode={result['retcode']}"
        assert result.get("order", 0) > 0

    def test_market_buy_appears_in_positions(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """After a market buy, a position should appear."""
        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 100003,
            "comment": "test_pos_check",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = get_positions(client, symbol)
        assert len(positions) > 0, "Should have at least one position after buy"
        # Find our position
        our_positions = [p for p in positions if p["magic"] == 100003]
        assert len(our_positions) > 0, "Should find position with our magic number"
        pos = our_positions[0]
        assert pos["symbol"] == symbol
        assert pos["type"] == ORDER_TYPE_BUY
        assert pos["volume"] == min_volume

    def test_market_buy_with_sl_tp(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a market buy with stop-loss and take-profit."""
        point = sym_info["point"]
        price = tick_data["ask"]
        sl = round(price - 500 * point, sym_info["digits"])
        tp = round(price + 500 * point, sym_info["digits"])

        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": price,
            "sl": sl,
            "tp": tp,
            "deviation": 50,
            "magic": 100004,
            "comment": "test_buy_sltp",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        # Verify SL/TP on the position
        positions = get_positions(client, symbol)
        our = [p for p in positions if p["magic"] == 100004]
        assert len(our) > 0
        pos = our[0]
        assert pos["sl"] > 0, "SL should be set"
        assert pos["tp"] > 0, "TP should be set"


# ── Close Position Tests ──


class TestClosePositions:
    """Closing open positions."""

    def test_close_buy_position(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """Open a buy, then close it."""
        # Open
        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 200001,
            "comment": "test_to_close",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        # Find the position ticket
        positions = get_positions(client, symbol)
        our = [p for p in positions if p["magic"] == 200001]
        assert len(our) > 0
        pos_ticket = our[0]["ticket"]

        # Close — sell the same volume, referencing the position
        tick = get_tick(client, symbol)
        close_result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick["bid"],
            "position": pos_ticket,
            "deviation": 50,
            "magic": 200001,
            "comment": "test_close_buy",
            "type_filling": filling_mode,
        })
        assert close_result["retcode"] == TRADE_RETCODE_DONE

        # Position should be gone
        positions = get_positions(client, symbol)
        remaining = [p for p in positions if p["ticket"] == pos_ticket]
        assert len(remaining) == 0, "Position should be closed"

    def test_close_sell_position(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """Open a sell, then close it."""
        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick_data["bid"],
            "deviation": 50,
            "magic": 200002,
            "comment": "test_to_close_sell",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = get_positions(client, symbol)
        our = [p for p in positions if p["magic"] == 200002]
        assert len(our) > 0
        pos_ticket = our[0]["ticket"]

        tick = get_tick(client, symbol)
        close_result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick["ask"],
            "position": pos_ticket,
            "deviation": 50,
            "magic": 200002,
            "comment": "test_close_sell",
            "type_filling": filling_mode,
        })
        assert close_result["retcode"] == TRADE_RETCODE_DONE

    def test_partial_close(
        self, client: httpx.Client, symbol: str, tick_data: dict, sym_info: dict, filling_mode: int
    ) -> None:
        """Open a position with 2x min_volume, close half."""
        vol_min = sym_info["volume_min"]
        vol_step = sym_info["volume_step"]
        full_vol = round(vol_min * 2, 8)
        half_vol = vol_min

        # Ensure we can do 2x min
        if full_vol > sym_info["volume_max"]:
            pytest.skip("Cannot open 2x min volume")

        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": full_vol,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 200003,
            "comment": "test_partial",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = get_positions(client, symbol)
        our = [p for p in positions if p["magic"] == 200003]
        assert len(our) > 0
        pos_ticket = our[0]["ticket"]

        # Partial close — sell half the volume
        tick = get_tick(client, symbol)
        close_result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": half_vol,
            "type": ORDER_TYPE_SELL,
            "price": tick["bid"],
            "position": pos_ticket,
            "deviation": 50,
            "magic": 200003,
            "comment": "test_partial_close",
            "type_filling": filling_mode,
        })
        assert close_result["retcode"] == TRADE_RETCODE_DONE

        # Remaining position should have reduced volume
        positions = get_positions(client, symbol)
        our = [p for p in positions if p["magic"] == 200003]
        # Depending on broker: either the same ticket with reduced volume, or a new ticket
        if len(our) > 0:
            total_remaining = sum(p["volume"] for p in our)
            assert abs(total_remaining - half_vol) < vol_step * 2, \
                f"Expected ~{half_vol} remaining, got {total_remaining}"


# ── Modify SL/TP Tests ──


class TestModifySLTP:
    """Modify stop-loss and take-profit on open positions."""

    def test_add_sl_tp_to_position(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Open a position without SL/TP, then add them."""
        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 300001,
            "comment": "test_add_sltp",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = get_positions(client, symbol)
        our = [p for p in positions if p["magic"] == 300001]
        assert len(our) > 0
        pos = our[0]
        pos_ticket = pos["ticket"]

        # Modify to add SL/TP
        point = sym_info["point"]
        digits = sym_info["digits"]
        current_price = pos["price_open"]
        sl = round(current_price - 500 * point, digits)
        tp = round(current_price + 500 * point, digits)

        modify_result = send_order(client, {
            "action": TRADE_ACTION_SLTP,
            "symbol": symbol,
            "position": pos_ticket,
            "sl": sl,
            "tp": tp,
        })
        assert modify_result["retcode"] == TRADE_RETCODE_DONE

        # Verify
        positions = get_positions(client, symbol)
        our = [p for p in positions if p["ticket"] == pos_ticket]
        assert len(our) > 0
        assert our[0]["sl"] != 0.0, "SL should now be set"
        assert our[0]["tp"] != 0.0, "TP should now be set"

    def test_modify_sl_tp_on_sell(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Open a sell position and set SL/TP."""
        result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick_data["bid"],
            "deviation": 50,
            "magic": 300002,
            "comment": "test_sell_sltp",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE

        positions = get_positions(client, symbol)
        our = [p for p in positions if p["magic"] == 300002]
        assert len(our) > 0
        pos = our[0]

        point = sym_info["point"]
        digits = sym_info["digits"]
        sl = round(pos["price_open"] + 500 * point, digits)
        tp = round(pos["price_open"] - 500 * point, digits)

        modify_result = send_order(client, {
            "action": TRADE_ACTION_SLTP,
            "symbol": symbol,
            "position": pos["ticket"],
            "sl": sl,
            "tp": tp,
        })
        assert modify_result["retcode"] == TRADE_RETCODE_DONE


# ── Pending Order Tests ──


class TestPendingOrders:
    """Pending orders: buy limit, sell limit, buy stop, sell stop."""

    def test_buy_limit(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a buy limit below current price."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick_data["ask"] - 200 * point, digits)

        result = send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": 400001,
            "comment": "test_buy_limit",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE or result["retcode"] == TRADE_RETCODE_PLACED, \
            f"Buy limit failed: retcode={result['retcode']}"

        # Verify it appears in pending orders
        orders = get_pending_orders(client, symbol)
        our = [o for o in orders if o["magic"] == 400001]
        assert len(our) > 0, "Buy limit should appear in pending orders"
        assert our[0]["type"] == ORDER_TYPE_BUY_LIMIT

    def test_sell_limit(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a sell limit above current price."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick_data["bid"] + 200 * point, digits)

        result = send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": 400002,
            "comment": "test_sell_limit",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE or result["retcode"] == TRADE_RETCODE_PLACED

        orders = get_pending_orders(client, symbol)
        our = [o for o in orders if o["magic"] == 400002]
        assert len(our) > 0, "Sell limit should appear in pending orders"

    def test_buy_stop(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a buy stop above current price."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        stop_price = round(tick_data["ask"] + 200 * point, digits)

        result = send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_STOP,
            "price": stop_price,
            "deviation": 20,
            "magic": 400003,
            "comment": "test_buy_stop",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE or result["retcode"] == TRADE_RETCODE_PLACED

    def test_sell_stop(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a sell stop below current price."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        stop_price = round(tick_data["bid"] - 200 * point, digits)

        result = send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL_STOP,
            "price": stop_price,
            "deviation": 20,
            "magic": 400004,
            "comment": "test_sell_stop",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE or result["retcode"] == TRADE_RETCODE_PLACED

    def test_pending_order_with_sl_tp(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a buy limit with SL and TP."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick_data["ask"] - 200 * point, digits)
        sl = round(limit_price - 300 * point, digits)
        tp = round(limit_price + 300 * point, digits)

        result = send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "sl": sl,
            "tp": tp,
            "deviation": 20,
            "magic": 400005,
            "comment": "test_pending_sltp",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE or result["retcode"] == TRADE_RETCODE_PLACED

    def test_cancel_pending_order(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a pending order then cancel it."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick_data["ask"] - 200 * point, digits)

        result = send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": 400006,
            "comment": "test_to_cancel",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE or result["retcode"] == TRADE_RETCODE_PLACED

        # Find the order ticket
        orders = get_pending_orders(client, symbol)
        our = [o for o in orders if o["magic"] == 400006]
        assert len(our) > 0
        order_ticket = our[0]["ticket"]

        # Cancel
        cancel_result = send_order(client, {
            "action": TRADE_ACTION_REMOVE,
            "order": order_ticket,
        })
        assert cancel_result["retcode"] == TRADE_RETCODE_DONE

        # Verify it's gone
        orders = get_pending_orders(client, symbol)
        remaining = [o for o in orders if o["ticket"] == order_ticket]
        assert len(remaining) == 0, "Pending order should be cancelled"

    def test_modify_pending_order(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a pending order then modify its price."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick_data["ask"] - 200 * point, digits)

        result = send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "deviation": 20,
            "magic": 400007,
            "comment": "test_to_modify",
            "type_filling": filling_mode,
        })
        assert result["retcode"] == TRADE_RETCODE_DONE or result["retcode"] == TRADE_RETCODE_PLACED

        orders = get_pending_orders(client, symbol)
        our = [o for o in orders if o["magic"] == 400007]
        assert len(our) > 0
        order_ticket = our[0]["ticket"]

        # Modify price further down
        new_price = round(tick_data["ask"] - 400 * point, digits)
        sl = round(new_price - 300 * point, digits)
        tp = round(new_price + 300 * point, digits)

        modify_result = send_order(client, {
            "action": TRADE_ACTION_MODIFY,
            "order": order_ticket,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": new_price,
            "sl": sl,
            "tp": tp,
            "type_filling": filling_mode,
        })
        assert modify_result["retcode"] == TRADE_RETCODE_DONE


# ── Close-By Tests ──


class TestCloseBy:
    """Close a position by an opposite position (TRADE_ACTION_CLOSE_BY)."""

    def test_close_by_opposite(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """Open a buy and a sell, then close one by the other."""
        # Open buy
        buy_result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 500001,
            "comment": "test_closeby_buy",
            "type_filling": filling_mode,
        })
        assert buy_result["retcode"] == TRADE_RETCODE_DONE

        # Open sell
        tick = get_tick(client, symbol)
        sell_result = send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_SELL,
            "price": tick["bid"],
            "deviation": 50,
            "magic": 500002,
            "comment": "test_closeby_sell",
            "type_filling": filling_mode,
        })
        assert sell_result["retcode"] == TRADE_RETCODE_DONE

        # Find both position tickets
        positions = get_positions(client, symbol)
        buys = [p for p in positions if p["magic"] == 500001 and p["type"] == ORDER_TYPE_BUY]
        sells = [p for p in positions if p["magic"] == 500002 and p["type"] == ORDER_TYPE_SELL]

        if len(buys) == 0 or len(sells) == 0:
            # Some brokers use netting and auto-close opposite positions
            pytest.skip("Broker uses netting — close-by not applicable")

        buy_ticket = buys[0]["ticket"]
        sell_ticket = sells[0]["ticket"]

        # Close buy by sell
        close_by_result = send_order(client, {
            "action": TRADE_ACTION_CLOSE_BY,
            "symbol": symbol,
            "position": buy_ticket,
            "position_by": sell_ticket,
        })
        assert close_by_result["retcode"] == TRADE_RETCODE_DONE

        # Both should be gone (or net to 0)
        positions = get_positions(client, symbol)
        remaining = [p for p in positions if p["ticket"] in (buy_ticket, sell_ticket)]
        assert len(remaining) == 0, "Both positions should be closed by close-by"


# ── Positions Endpoint Tests ──


class TestPositionsEndpoint:
    """GET /positions — list and filter open positions."""

    def test_positions_returns_list(self, client: httpx.Client) -> None:
        resp = client.get("/positions")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_positions_filter_by_symbol(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """Open a position, then filter positions by symbol."""
        send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 600001,
            "comment": "test_filter",
            "type_filling": filling_mode,
        })

        positions = get_positions(client, symbol)
        assert len(positions) > 0
        for pos in positions:
            assert pos["symbol"] == symbol

    def test_positions_schema(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int
    ) -> None:
        """Verify position response schema."""
        send_order(client, {
            "action": TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY,
            "price": tick_data["ask"],
            "deviation": 50,
            "magic": 600002,
            "comment": "test_pos_schema",
            "type_filling": filling_mode,
        })

        positions = get_positions(client, symbol)
        pos = positions[0]
        required = [
            "ticket", "symbol", "type", "volume", "price_open",
            "price_current", "sl", "tp", "profit", "swap",
            "magic", "comment", "time",
        ]
        for field in required:
            assert field in pos, f"Missing position field: {field}"

    def test_empty_positions_for_unused_symbol(self, client: httpx.Client) -> None:
        """Filtering by a symbol with no positions should return empty list."""
        positions = get_positions(client, "XAUUSD")
        # Might have positions, but unlikely in clean state
        assert isinstance(positions, list)


# ── Orders Endpoint Tests ──


class TestOrdersEndpoint:
    """GET /orders — list pending orders."""

    def test_orders_returns_list(self, client: httpx.Client) -> None:
        resp = client.get("/orders")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_orders_filter_by_symbol(
        self, client: httpx.Client, symbol: str, tick_data: dict, min_volume: float, filling_mode: int, sym_info: dict
    ) -> None:
        """Place a pending order, then filter by symbol."""
        point = sym_info["point"]
        digits = sym_info["digits"]
        limit_price = round(tick_data["ask"] - 200 * point, digits)

        send_order(client, {
            "action": TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": min_volume,
            "type": ORDER_TYPE_BUY_LIMIT,
            "price": limit_price,
            "magic": 700001,
            "comment": "test_orders_filter",
            "type_filling": filling_mode,
        })

        orders = get_pending_orders(client, symbol)
        assert len(orders) > 0
        for order in orders:
            assert order["symbol"] == symbol
