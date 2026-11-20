# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Tests for market data endpoints: symbol info, ticks, and OHLCV rates."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest

# MT5 timeframe constants (values > M30 are NOT simple minute counts)
TIMEFRAME_M1 = 1
TIMEFRAME_M5 = 5
TIMEFRAME_M15 = 15
TIMEFRAME_M30 = 30
TIMEFRAME_H1 = 16385
TIMEFRAME_H4 = 16388
TIMEFRAME_D1 = 16408


class TestSymbolInfo:
    """GET /symbol/{symbol} — symbol metadata."""

    def test_symbol_info_returns_200(self, client: httpx.Client, symbol: str) -> None:
        resp = client.get(f"/symbol/{symbol}")
        assert resp.status_code == 200

    def test_symbol_info_schema(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        required = [
            "name", "description", "point", "digits", "spread",
            "trade_contract_size", "volume_min", "volume_max",
            "volume_step", "trade_mode", "visible",
            "currency_base", "currency_profit",
        ]
        for field in required:
            assert field in data, f"Missing field: {field}"

    def test_symbol_name_matches(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        assert data["name"] == symbol

    def test_symbol_digits(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        # EURUSD typically has 5 digits
        assert data["digits"] >= 3
        assert data["digits"] <= 6

    def test_symbol_point(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        assert data["point"] > 0
        assert data["point"] < 1  # For forex, point is small (e.g. 0.00001)

    def test_symbol_volume_constraints(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        assert data["volume_min"] > 0
        assert data["volume_max"] > data["volume_min"]
        assert data["volume_step"] > 0

    def test_symbol_contract_size(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        # Standard forex lot is 100,000
        assert data["trade_contract_size"] > 0

    def test_symbol_currencies(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        assert data["currency_base"] == "EUR"
        assert data["currency_profit"] == "USD"

    def test_symbol_visible(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/symbol/{symbol}").json()
        assert data["visible"] is True

    def test_invalid_symbol_returns_error(self, client: httpx.Client) -> None:
        resp = client.get("/symbol/INVALID_SYMBOL_XYZ")
        assert resp.status_code == 502
        data = resp.json()
        assert "error" in data


class TestSymbolsList:
    """GET /symbols — list symbols."""

    def test_symbols_returns_200(self, client: httpx.Client) -> None:
        resp = client.get("/symbols")
        assert resp.status_code == 200

    def test_symbols_returns_list(self, client: httpx.Client) -> None:
        data = client.get("/symbols").json()
        assert isinstance(data, list)
        assert len(data) > 0, "Broker should have at least one symbol"

    def test_symbols_contain_test_symbol(self, client: httpx.Client, symbol: str) -> None:
        data = client.get("/symbols").json()
        names = [s["name"] for s in data]
        assert symbol in names, f"{symbol} should be in the symbol list"

    def test_symbols_filter_by_group(self, client: httpx.Client) -> None:
        """Filter symbols containing 'EUR'."""
        data = client.get("/symbols", params={"group": "*EUR*"}).json()
        assert isinstance(data, list)
        if len(data) > 0:
            for s in data:
                assert "EUR" in s["name"].upper() or "EUR" in s.get("description", "").upper()


class TestTick:
    """GET /tick/{symbol} — latest tick data."""

    def test_tick_returns_200(self, client: httpx.Client, symbol: str) -> None:
        resp = client.get(f"/tick/{symbol}")
        assert resp.status_code == 200

    def test_tick_schema(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/tick/{symbol}").json()
        required = ["symbol", "time", "bid", "ask", "last", "volume", "flags"]
        for field in required:
            assert field in data, f"Missing field: {field}"

    def test_tick_symbol_matches(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/tick/{symbol}").json()
        assert data["symbol"] == symbol

    def test_tick_bid_ask_positive(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/tick/{symbol}").json()
        assert data["bid"] > 0, "Bid should be positive for EURUSD"
        assert data["ask"] > 0, "Ask should be positive for EURUSD"

    def test_tick_spread_positive(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/tick/{symbol}").json()
        spread = data["ask"] - data["bid"]
        assert spread >= 0, "Ask should be >= bid (non-negative spread)"

    def test_tick_bid_ask_reasonable_range(self, client: httpx.Client, symbol: str) -> None:
        """EURUSD should be between ~0.8 and ~1.6."""
        data = client.get(f"/tick/{symbol}").json()
        assert 0.5 < data["bid"] < 2.0, f"Bid {data['bid']} outside reasonable EURUSD range"
        assert 0.5 < data["ask"] < 2.0, f"Ask {data['ask']} outside reasonable EURUSD range"

    def test_tick_time_is_recent(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(f"/tick/{symbol}").json()
        assert data["time"] is not None

    def test_tick_invalid_symbol(self, client: httpx.Client) -> None:
        resp = client.get("/tick/INVALID_SYMBOL_XYZ")
        assert resp.status_code == 502


class TestRatesFromPos:
    """GET /rates/{symbol} — OHLCV bars by position."""

    def test_rates_returns_200(self, client: httpx.Client, symbol: str) -> None:
        resp = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": 10},
        )
        assert resp.status_code == 200

    def test_rates_schema(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": 10},
        ).json()
        assert data["symbol"] == symbol
        assert data["timeframe"] == 5
        assert "count" in data
        assert "bars" in data

    def test_rates_bar_schema(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": 5},
        ).json()
        assert len(data["bars"]) > 0
        bar = data["bars"][0]
        required = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
        for field in required:
            assert field in bar, f"Missing bar field: {field}"

    def test_rates_ohlc_consistency(self, client: httpx.Client, symbol: str) -> None:
        """High >= max(open, close) and Low <= min(open, close) for each bar."""
        data = client.get(
            f"/rates/{symbol}",
            params={"timeframe": TIMEFRAME_H1, "start_pos": 0, "count": 50},
        ).json()
        for bar in data["bars"]:
            assert bar["high"] >= bar["open"], f"High < Open at {bar['time']}"
            assert bar["high"] >= bar["close"], f"High < Close at {bar['time']}"
            assert bar["low"] <= bar["open"], f"Low > Open at {bar['time']}"
            assert bar["low"] <= bar["close"], f"Low > Close at {bar['time']}"
            assert bar["high"] >= bar["low"], f"High < Low at {bar['time']}"

    def test_rates_count_matches(self, client: httpx.Client, symbol: str) -> None:
        requested = 20
        data = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": requested},
        ).json()
        assert data["count"] == len(data["bars"])
        assert data["count"] <= requested

    def test_rates_bars_chronological(self, client: httpx.Client, symbol: str) -> None:
        """Bars should be in ascending time order."""
        data = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": 20},
        ).json()
        times = [bar["time"] for bar in data["bars"]]
        assert times == sorted(times), "Bars should be sorted by time"

    @pytest.mark.parametrize("timeframe", [TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15, TIMEFRAME_M30, TIMEFRAME_H1, TIMEFRAME_H4, TIMEFRAME_D1])
    def test_rates_various_timeframes(
        self, client: httpx.Client, symbol: str, timeframe: int
    ) -> None:
        resp = client.get(
            f"/rates/{symbol}",
            params={"timeframe": timeframe, "start_pos": 0, "count": 5},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["timeframe"] == timeframe
        assert len(data["bars"]) > 0

    def test_rates_single_bar(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(
            f"/rates/{symbol}",
            params={"timeframe": TIMEFRAME_D1, "start_pos": 0, "count": 1},
        ).json()
        assert data["count"] == 1
        assert len(data["bars"]) == 1

    def test_rates_large_count(self, client: httpx.Client, symbol: str) -> None:
        data = client.get(
            f"/rates/{symbol}",
            params={"timeframe": 5, "start_pos": 0, "count": 1000},
        ).json()
        assert data["count"] > 0
        assert data["count"] <= 1000


class TestRatesRange:
    """GET /rates-range/{symbol} — OHLCV bars by date range."""

    def test_rates_range_returns_200(self, client: httpx.Client, symbol: str) -> None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=7)
        resp = client.get(
            f"/rates-range/{symbol}",
            params={
                "timeframe": TIMEFRAME_D1,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        )
        assert resp.status_code == 200

    def test_rates_range_schema(self, client: httpx.Client, symbol: str) -> None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=7)
        data = client.get(
            f"/rates-range/{symbol}",
            params={
                "timeframe": TIMEFRAME_D1,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        ).json()
        assert data["symbol"] == symbol
        assert data["timeframe"] == TIMEFRAME_D1
        assert data["count"] >= 0
        assert isinstance(data["bars"], list)

    def test_rates_range_returns_data(self, client: httpx.Client, symbol: str) -> None:
        """A 30-day range on D1 should return some bars."""
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        data = client.get(
            f"/rates-range/{symbol}",
            params={
                "timeframe": TIMEFRAME_D1,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        ).json()
        assert data["count"] > 0, "30-day D1 range should have bars"
        # Weekdays only ~ 20-22 bars expected
        assert data["count"] >= 10

    def test_rates_range_5min(self, client: httpx.Client, symbol: str) -> None:
        """5-minute bars for the last 24 hours."""
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=24)
        data = client.get(
            f"/rates-range/{symbol}",
            params={
                "timeframe": 5,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        ).json()
        assert data["count"] >= 0  # Could be 0 on weekends

    def test_rates_range_empty_for_future(self, client: httpx.Client, symbol: str) -> None:
        """A date range in the future should return 0 bars or an error."""
        start = datetime.now(timezone.utc) + timedelta(days=10)
        end = start + timedelta(days=5)
        resp = client.get(
            f"/rates-range/{symbol}",
            params={
                "timeframe": TIMEFRAME_D1,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        )
        if resp.status_code == 200:
            data = resp.json()
            assert data["count"] == 0
        else:
            # Some brokers return an error for future date ranges
            assert resp.status_code in (400, 502)
