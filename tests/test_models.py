# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Unit tests for Pydantic models — no live bridge needed."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

# Import models directly (no MT5 dependency needed)
import sys
from pathlib import Path

# Add mt5-bridge to path for direct model imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import (
    AccountInfoResponse,
    BarData,
    DealResponse,
    ErrorResponse,
    HealthResponse,
    OrderCheckResponse,
    OrderRequest,
    OrderResponse,
    OrderSendResponse,
    PositionResponse,
    RatesResponse,
    SymbolInfoResponse,
    TerminalInfoResponse,
    TickResponse,
)


class TestHealthResponseModel:
    def test_create_healthy(self) -> None:
        h = HealthResponse(
            bridge_version="1.1.1",
            connected=True,
            terminal_connected=True,
            trade_allowed=True,
        )
        assert h.connected is True
        assert h.timestamp is not None

    def test_create_unhealthy(self) -> None:
        h = HealthResponse(
            bridge_version="1.1.1",
            connected=False,
            terminal_connected=False,
            trade_allowed=False,
            last_error="MT5 not running",
        )
        assert h.connected is False
        assert h.last_error == "MT5 not running"

    def test_server_time_optional(self) -> None:
        h = HealthResponse(
            bridge_version="1.1.1",
            connected=True,
            terminal_connected=True,
            trade_allowed=True,
        )
        assert h.server_time is None


class TestErrorResponseModel:
    def test_create_error(self) -> None:
        e = ErrorResponse(error="something failed", mt5_error_code=10006)
        assert e.error == "something failed"
        assert e.mt5_error_code == 10006
        assert e.timestamp is not None

    def test_error_json_serializable(self) -> None:
        e = ErrorResponse(error="test")
        d = e.model_dump(mode="json")
        assert isinstance(d["timestamp"], str)


class TestAccountInfoModel:
    def test_create(self) -> None:
        a = AccountInfoResponse(
            login=12345, server="Demo", balance=10000.0, equity=10000.0,
            margin=0.0, margin_free=10000.0, margin_level=0.0,
            leverage=100, currency="USD", name="Test", company="Broker",
            trade_mode=0,
        )
        assert a.login == 12345
        assert a.balance == 10000.0


class TestSymbolInfoModel:
    def test_create(self) -> None:
        s = SymbolInfoResponse(
            name="EURUSD", description="Euro vs US Dollar", point=0.00001,
            digits=5, spread=10, trade_contract_size=100000.0,
            volume_min=0.01, volume_max=100.0, volume_step=0.01,
            trade_mode=4, visible=True, currency_base="EUR",
            currency_profit="USD",
        )
        assert s.name == "EURUSD"
        assert s.digits == 5


class TestTickResponseModel:
    def test_create(self) -> None:
        t = TickResponse(
            symbol="EURUSD",
            time=datetime.now(timezone.utc),
            bid=1.08500, ask=1.08510, last=0.0, volume=0.0, flags=0,
        )
        assert t.bid < t.ask
        assert t.symbol == "EURUSD"


class TestBarDataModel:
    def test_create(self) -> None:
        b = BarData(
            time=datetime.now(timezone.utc),
            open=1.085, high=1.086, low=1.084, close=1.0855,
            tick_volume=100, spread=10, real_volume=0,
        )
        assert b.high >= b.low

    def test_ohlc_consistency(self) -> None:
        b = BarData(
            time=datetime.now(timezone.utc),
            open=1.085, high=1.090, low=1.080, close=1.087,
            tick_volume=500, spread=5, real_volume=0,
        )
        assert b.high >= b.open
        assert b.high >= b.close
        assert b.low <= b.open
        assert b.low <= b.close


class TestRatesResponseModel:
    def test_create(self) -> None:
        r = RatesResponse(
            symbol="EURUSD", timeframe=5, count=1,
            bars=[BarData(
                time=datetime.now(timezone.utc),
                open=1.085, high=1.086, low=1.084, close=1.085,
                tick_volume=50, spread=10, real_volume=0,
            )],
        )
        assert r.count == 1
        assert len(r.bars) == 1


class TestOrderRequestModel:
    def test_market_buy_request(self) -> None:
        o = OrderRequest(
            action=1, symbol="EURUSD", volume=0.01, type=0,
            price=1.085, deviation=20, magic=12345,
            comment="test", type_filling=0,
        )
        assert o.action == 1
        assert o.symbol == "EURUSD"

    def test_pending_order_request(self) -> None:
        o = OrderRequest(
            action=5, symbol="EURUSD", volume=0.01, type=2,
            price=1.080, sl=1.075, tp=1.090,
        )
        assert o.action == 5
        assert o.sl == 1.075
        assert o.tp == 1.090

    def test_close_by_request(self) -> None:
        o = OrderRequest(
            action=10, symbol="EURUSD",
            position=123456, position_by=789012,
        )
        assert o.position == 123456
        assert o.position_by == 789012

    def test_defaults(self) -> None:
        o = OrderRequest(action=1)
        assert o.symbol == ""
        assert o.volume == 0.0
        assert o.deviation == 20
        assert o.type_filling == 0


class TestPositionResponseModel:
    def test_create(self) -> None:
        p = PositionResponse(
            ticket=123456, symbol="EURUSD", type=0, volume=0.01,
            price_open=1.085, price_current=1.086, sl=1.080, tp=1.090,
            profit=10.0, swap=0.0, magic=12345, comment="test",
            time=datetime.now(timezone.utc), identifier=123456,
        )
        assert p.ticket == 123456
        assert p.profit == 10.0


class TestOrderResponseModel:
    def test_create(self) -> None:
        o = OrderResponse(
            ticket=789, symbol="EURUSD", type=2, volume_initial=0.01,
            volume_current=0.01, price_open=1.080, price_current=1.085,
            sl=0.0, tp=0.0, state=1, magic=0, comment="",
            time_setup=datetime.now(timezone.utc),
        )
        assert o.ticket == 789


class TestDealResponseModel:
    def test_create(self) -> None:
        d = DealResponse(
            ticket=456, order=123, symbol="EURUSD", type=0,
            volume=0.01, price=1.085, profit=5.0, commission=-0.5,
            swap=0.0, fee=0.0, magic=12345, comment="test",
            time=datetime.now(timezone.utc),
        )
        assert d.profit == 5.0
        assert d.commission == -0.5


class TestOrderCheckResponseModel:
    def test_create(self) -> None:
        c = OrderCheckResponse(
            retcode=0, balance=10000.0, equity=10000.0,
            profit=0.0, margin=50.0, margin_free=9950.0,
            margin_level=20000.0, comment="Done",
        )
        assert c.margin == 50.0


class TestOrderSendResponseModel:
    """Test OrderSendResponse if it exists, otherwise skip."""

    def test_model_exists(self) -> None:
        # Verify the model was imported successfully
        assert OrderSendResponse is not None
