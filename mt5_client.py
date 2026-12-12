# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Singleton wrapper around the MetaTrader5 Python module.

All MT5 calls go through this class so that connection management,
error handling, and result normalization happen in one place.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

import MetaTrader5 as mt5

from config import settings

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger("mt5_bridge.client")

# The MetaTrader5 module is process-global and not thread-safe, so one re-entrant lock covers every call into it.
_MT5_LOCK = threading.RLock()

# MT5 stamps every time it returns (ticks, bars, positions, orders and deals) on the broker server clock, and reads a
# range bound on it. The bridge labels those times UTC and shifts none of them, so a client that needs true UTC
# subtracts the server's offset. A label changed here would break clients that already correct for the offset.
_P = ParamSpec("_P")
_R = TypeVar("_R")


def _serialized(method: Callable[_P, _R]) -> Callable[_P, _R]:
    """Run a method that calls into MetaTrader5 while holding the process-wide lock."""

    @functools.wraps(method)
    def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with _MT5_LOCK:
            return method(*args, **kwargs)

    return wrapper


class MT5Error(Exception):
    """Raised when an MT5 operation fails."""

    def __init__(self, message: str, error_code: int = 0, error_message: str = ""):
        super().__init__(message)
        self.error_code = error_code
        self.error_message = error_message


class MT5Client:
    """Process-global singleton wrapping the MetaTrader5 module.

    Every method that calls into MetaTrader5 holds one process-wide re-entrant lock, so concurrent requests reach
    the module one at a time and a failed call reads its own last error.
    """

    _instance: MT5Client | None = None

    def __init__(self) -> None:
        self._initialized = False

    @classmethod
    def get_instance(cls) -> MT5Client:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ── Lifecycle ──

    @_serialized
    def initialize(self) -> None:
        """Connect to the MT5 terminal."""
        kwargs: dict[str, Any] = {
            "path": settings.mt5_path,
            "login": settings.mt5_login,
            "password": settings.mt5_password,
            "server": settings.mt5_server,
            "timeout": settings.mt5_timeout,
            "portable": settings.mt5_portable,
        }
        if not mt5.initialize(**kwargs):
            code, msg = mt5.last_error()
            raise MT5Error(f"MT5 initialize failed: {msg}", code, msg)

        self._initialized = True
        info = mt5.account_info()
        if info is not None:
            logger.info(
                "MT5 connected: login=%d server=%s balance=%.2f",
                info.login,
                info.server,
                info.balance,
            )

    @_serialized
    def ensure_connected(self) -> None:
        """Check initialized flag; re-initialize if needed.

        We intentionally do NOT call mt5.terminal_info() here.
        The MT5 C extension is not thread-safe, and running
        terminal_info() on a timeout thread (to guard against hangs)
        corrupts internal state, causing later attribute access on
        result objects to deadlock.  Instead we rely on operations
        returning None when disconnected and reconnect at that point.
        """
        if not self._initialized:
            self.initialize()

    @_serialized
    def shutdown_mt5(self) -> None:
        """Cleanly shut down the MT5 connection."""
        mt5.shutdown()
        self._initialized = False
        logger.info("MT5 connection shut down")

    # ── Server Time ──

    @_serialized
    def get_server_time(self) -> float | None:
        """Return the broker server's last known time as a Unix epoch float.

        Queries the most recent tick from a liquid reference symbol to
        obtain a timestamp sourced from the MT5 broker server.  Returns
        ``None`` if no tick can be retrieved.
        """
        self.ensure_connected()
        for symbol in ("EURUSD", "GBPUSD", "USDJPY"):
            tick = mt5.symbol_info_tick(symbol)
            if tick is not None:
                return float(tick.time)
        return None

    # ── Account / Terminal ──

    @_serialized
    def get_account_info(self) -> dict[str, Any]:
        self.ensure_connected()
        t0 = time.monotonic()
        info = mt5.account_info()
        elapsed = time.monotonic() - t0
        if info is None:
            logger.warning("account_info returned None (%.3fs)", elapsed)
            raise self._make_error("account_info")
        logger.debug("account_info %.3fs login=%s", elapsed, getattr(info, 'login', '?'))
        return self._named_tuple_to_dict(info)

    @_serialized
    def get_terminal_info(self) -> dict[str, Any]:
        self.ensure_connected()
        t0 = time.monotonic()
        info = mt5.terminal_info()
        elapsed = time.monotonic() - t0
        if info is None:
            logger.warning("terminal_info returned None (%.3fs)", elapsed)
            raise self._make_error("terminal_info")
        logger.debug("terminal_info %.3fs", elapsed)
        return self._named_tuple_to_dict(info)

    # ── Symbol / Tick ──

    @_serialized
    def get_symbol_info(self, symbol: str) -> dict[str, Any]:
        self.ensure_connected()
        t0 = time.monotonic()
        info = mt5.symbol_info(symbol)
        elapsed = time.monotonic() - t0
        if info is None:
            logger.warning("symbol_info(%s) returned None (%.3fs)", symbol, elapsed)
            raise self._make_error(f"symbol_info({symbol})")
        logger.debug("symbol_info(%s) %.3fs", symbol, elapsed)
        return self._named_tuple_to_dict(info)

    @_serialized
    def get_symbols(self, group: str = "") -> list[dict[str, Any]]:
        self.ensure_connected()
        if group:
            syms = mt5.symbols_get(group=group)
        else:
            syms = mt5.symbols_get()
        if syms is None:
            raise self._make_error("symbols_get")
        return [self._named_tuple_to_dict(s) for s in syms]

    @_serialized
    def get_tick(self, symbol: str) -> dict[str, Any]:
        self.ensure_connected()
        t0 = time.monotonic()
        tick = mt5.symbol_info_tick(symbol)
        elapsed = time.monotonic() - t0
        if tick is None:
            logger.warning("symbol_info_tick(%s) returned None (%.3fs)", symbol, elapsed)
            raise self._make_error(f"symbol_info_tick({symbol})")
        logger.debug("tick(%s) %.3fs bid=%.5f ask=%.5f", symbol, elapsed, tick.bid, tick.ask)
        d = self._named_tuple_to_dict(tick)
        d["symbol"] = symbol
        # Convert Unix timestamp to ISO 8601
        if "time" in d and isinstance(d["time"], (int, float)):
            d["time"] = datetime.fromtimestamp(d["time"], tz=timezone.utc).isoformat()
        return d

    # ── Rates ──

    @_serialized
    def get_rates(
        self, symbol: str, timeframe: int, start_pos: int, count: int
    ) -> list[dict[str, Any]]:
        self.ensure_connected()
        t0 = time.monotonic()
        rates = mt5.copy_rates_from_pos(symbol, timeframe, start_pos, count)
        elapsed = time.monotonic() - t0
        if rates is None or len(rates) == 0:
            code, msg = mt5.last_error()
            if code != 1:  # 1 = success / no error
                logger.warning("copy_rates_from_pos(%s, tf=%d) failed (%.3fs): %s", symbol, timeframe, elapsed, msg)
                raise MT5Error(
                    f"copy_rates_from_pos({symbol}) failed: {msg}", code, msg
                )
            logger.debug("rates(%s, tf=%d) %.3fs -> 0 bars", symbol, timeframe, elapsed)
            return []
        logger.debug("rates(%s, tf=%d) %.3fs -> %d bars", symbol, timeframe, elapsed, len(rates))
        return self._rates_to_dicts(rates)

    @_serialized
    def get_rates_range(
        self, symbol: str, timeframe: int, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        self.ensure_connected()
        t0 = time.monotonic()
        rates = mt5.copy_rates_range(symbol, timeframe, start, end)
        elapsed = time.monotonic() - t0
        if rates is None or len(rates) == 0:
            code, msg = mt5.last_error()
            if code != 1:
                logger.warning("copy_rates_range(%s, tf=%d) failed (%.3fs): %s", symbol, timeframe, elapsed, msg)
                raise MT5Error(
                    f"copy_rates_range({symbol}) failed: {msg}", code, msg
                )
            logger.debug("rates_range(%s, tf=%d) %.3fs -> 0 bars", symbol, timeframe, elapsed)
            return []
        logger.debug("rates_range(%s, tf=%d) %.3fs -> %d bars", symbol, timeframe, elapsed, len(rates))
        return self._rates_to_dicts(rates)

    # ── Order Execution ──

    @_serialized
    def order_check(self, request: dict[str, Any]) -> dict[str, Any]:
        self.ensure_connected()
        t0 = time.monotonic()
        result = mt5.order_check(request)
        elapsed = time.monotonic() - t0
        if result is None:
            logger.warning("order_check returned None (%.3fs) req=%s", elapsed, request)
            raise self._make_error("order_check")
        d = self._named_tuple_to_dict(result)
        logger.info("order_check %.3fs retcode=%s margin=%s", elapsed, d.get('retcode'), d.get('margin'))
        return d

    @_serialized
    def order_send(self, request: dict[str, Any]) -> dict[str, Any]:
        self.ensure_connected()
        t0 = time.monotonic()
        result = mt5.order_send(request)
        elapsed = time.monotonic() - t0

        if result is None:
            # May be disconnected — attempt reconnect and retry once
            logger.warning("order_send returned None (%.3fs), reconnecting...", elapsed)
            self._reconnect()
            result = mt5.order_send(request)
            if result is None:
                raise self._make_error("order_send")

        d = self._order_result_to_dict(result)
        logger.info(
            "order_send %.3fs retcode=%s order=%s",
            elapsed, d.get("retcode"), d.get("order"),
        )
        return d

    # ── Positions / Orders / History ──

    @_serialized
    def get_positions(self, symbol: str | None = None) -> list[dict[str, Any]]:
        self.ensure_connected()
        t0 = time.monotonic()
        if symbol:
            positions = mt5.positions_get(symbol=symbol)
        else:
            positions = mt5.positions_get()
        elapsed = time.monotonic() - t0
        if positions is None:
            # No positions is not an error
            code, _ = mt5.last_error()
            if code != 1:
                logger.warning("positions_get(%s) failed (%.3fs)", symbol, elapsed)
                raise self._make_error("positions_get")
            logger.debug("positions(%s) %.3fs -> 0", symbol, elapsed)
            return []
        logger.debug("positions(%s) %.3fs -> %d", symbol, elapsed, len(positions))
        return [self._position_to_dict(p) for p in positions]

    @_serialized
    def get_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        self.ensure_connected()
        t0 = time.monotonic()
        if symbol:
            orders = mt5.orders_get(symbol=symbol)
        else:
            orders = mt5.orders_get()
        elapsed = time.monotonic() - t0
        if orders is None:
            code, _ = mt5.last_error()
            if code != 1:
                logger.warning("orders_get(%s) failed (%.3fs)", symbol, elapsed)
                raise self._make_error("orders_get")
            logger.debug("orders(%s) %.3fs -> 0", symbol, elapsed)
            return []
        logger.debug("orders(%s) %.3fs -> %d", symbol, elapsed, len(orders))
        return [self._named_tuple_to_dict(o) for o in orders]

    @_serialized
    def get_history_orders(
        self, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        self.ensure_connected()
        t0 = time.monotonic()
        orders = mt5.history_orders_get(start, end)
        elapsed = time.monotonic() - t0
        if orders is None:
            code, _ = mt5.last_error()
            if code != 1:
                logger.warning("history_orders_get failed (%.3fs)", elapsed)
                raise self._make_error("history_orders_get")
            logger.debug("history_orders %.3fs -> 0", elapsed)
            return []
        logger.debug("history_orders %.3fs -> %d", elapsed, len(orders))
        return [self._named_tuple_to_dict(o) for o in orders]

    @_serialized
    def get_history_deals(
        self, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        self.ensure_connected()
        t0 = time.monotonic()
        deals = mt5.history_deals_get(start, end)
        elapsed = time.monotonic() - t0
        if deals is None:
            code, _ = mt5.last_error()
            if code != 1:
                logger.warning("history_deals_get failed (%.3fs)", elapsed)
                raise self._make_error("history_deals_get")
            logger.debug("history_deals %.3fs -> 0", elapsed)
            return []
        logger.debug("history_deals %.3fs -> %d", elapsed, len(deals))
        return [self._named_tuple_to_dict(d) for d in deals]

    # ── Helpers ──

    @_serialized
    def _reconnect(self) -> None:
        """Shut down and re-initialize the MT5 connection."""
        logger.warning("MT5 reconnecting...")
        self.shutdown_mt5()
        self.initialize()

    @staticmethod
    def _order_result_to_dict(result: Any) -> dict[str, Any]:
        """Convert an OrderSendResult to a plain dict."""
        if hasattr(result, "_asdict"):
            d = dict(result._asdict())
        else:
            attrs = [k for k in dir(result) if not k.startswith("_")]
            d = {k: getattr(result, k) for k in attrs}
        # Convert nested 'request' TradeRequest to dict if present
        if "request" in d and not isinstance(d["request"], dict):
            d["request"] = MT5Client._named_tuple_to_dict(d["request"])
        return d

    @_serialized
    def _make_error(self, operation: str) -> MT5Error:
        code, msg = mt5.last_error()
        return MT5Error(f"{operation} failed: {msg}", code, msg)

    @staticmethod
    def _named_tuple_to_dict(obj: Any) -> dict[str, Any]:
        """Convert an MT5 named tuple to a plain dict."""
        if hasattr(obj, "_asdict"):
            return dict(obj._asdict())
        # TradeResult and similar objects don't have _asdict
        return {k: getattr(obj, k) for k in dir(obj) if not k.startswith("_")}

    @staticmethod
    def _rates_to_dicts(rates: Any) -> list[dict[str, Any]]:
        """Convert numpy structured array from copy_rates_* to list of dicts."""
        result = []
        for row in rates:
            result.append(
                {
                    "time": datetime.fromtimestamp(
                        int(row["time"]), tz=timezone.utc
                    ).isoformat(),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "tick_volume": int(row["tick_volume"]),
                    "spread": int(row["spread"]),
                    "real_volume": int(row["real_volume"]),
                }
            )
        return result

    @staticmethod
    def _position_to_dict(pos: Any) -> dict[str, Any]:
        """Convert a position named tuple, normalizing timestamps."""
        d = dict(pos._asdict()) if hasattr(pos, "_asdict") else {
            k: getattr(pos, k) for k in dir(pos) if not k.startswith("_")
        }
        if "time" in d and isinstance(d["time"], (int, float)):
            d["time"] = datetime.fromtimestamp(
                int(d["time"]), tz=timezone.utc
            ).isoformat()
        return d
