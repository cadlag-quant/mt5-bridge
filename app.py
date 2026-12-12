# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""MT5 HTTP Bridge — FastAPI application.

Exposes the MetaTrader5 Python module over HTTP so that Linux containers
(for example Docker containers) can access the Windows-hosted MT5 terminal.

The MT5 Python module is NOT thread-safe, and FastAPI/Starlette runs the
synchronous ``def`` endpoints on a worker thread pool.  ``MT5Client`` therefore
holds one process-wide lock around every MT5 call, so requests reach MT5 one
at a time.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse

from config import settings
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
from mt5_client import MT5Client, MT5Error

# ── Logging ──

logging.basicConfig(
    level=getattr(logging, settings.bridge_log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("mt5_bridge")

# The bridge version, read once from the VERSION file beside this module; a missing file stops the import.
BRIDGE_VERSION = (Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip()


# ── In-memory log ring buffer (accessible via /debug/logs) ──

import collections
import time as _time

_LOG_BUFFER: collections.deque[str] = collections.deque(maxlen=200)


class _RingHandler(logging.Handler):
    """Appends formatted log lines to a fixed-size deque."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            _LOG_BUFFER.append(self.format(record))
        except Exception:
            pass


_ring = _RingHandler()
_ring.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%H:%M:%S"))
logging.getLogger("mt5_bridge").addHandler(_ring)
logging.getLogger("mt5_bridge.client").addHandler(_ring)


# ── Lifespan ──


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize MT5 on startup, shut down on exit."""
    # Set process title for Task Manager identification
    try:
        import setproctitle

        setproctitle.setproctitle("mt5-bridge")
    except ImportError:
        pass
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetConsoleTitleW("MT5-Bridge")  # type: ignore[union-attr]

    client = MT5Client.get_instance()
    try:
        client.initialize()
        logger.info("MT5 bridge %s started on %s:%d", BRIDGE_VERSION, settings.bridge_host, settings.bridge_port)
    except MT5Error as e:
        logger.error(
            "MT5 bridge %s: MT5 initialization failed: %s (will start anyway, retry on request)", BRIDGE_VERSION, e
        )
    yield
    client.shutdown_mt5()
    logger.info("MT5 bridge shut down")


app = FastAPI(
    title="MT5 Bridge",
    description="HTTP bridge for a MetaTrader5 terminal",
    version=BRIDGE_VERSION,
    lifespan=lifespan,
)


# ── API Key Security ──

UNPROTECTED_PATHS = {"/health", "/docs", "/redoc", "/openapi.json"}


@app.middleware("http")
async def api_key_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Require X-API-Key header on all endpoints except health and docs."""
    if settings.bridge_api_key and request.url.path not in UNPROTECTED_PATHS:
        key = request.headers.get("X-API-Key", "")
        if key != settings.bridge_api_key:
            return JSONResponse(
                status_code=401,
                content={"error": "Invalid or missing API key"},
            )
    return await call_next(request)


# ── Request / Response Logging ──

_REQUEST_COUNTER: int = 0


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Log every request and response with timing."""
    global _REQUEST_COUNTER
    _REQUEST_COUNTER += 1
    req_id = _REQUEST_COUNTER
    method = request.method
    path = request.url.path
    qs = str(request.url.query) if request.url.query else ""

    logger.info("[req#%d] --> %s %s%s", req_id, method, path, f"?{qs}" if qs else "")

    t0 = _time.monotonic()
    response = await call_next(request)
    elapsed_ms = (_time.monotonic() - t0) * 1000

    logger.info("[req#%d] <-- %d  %.0fms  %s %s", req_id, response.status_code, elapsed_ms, method, path)
    return response


# ── Exception handler ──


@app.exception_handler(MT5Error)
async def mt5_error_handler(request: Request, exc: MT5Error) -> JSONResponse:
    return JSONResponse(
        status_code=502,
        content=ErrorResponse(
            error=str(exc),
            mt5_error_code=exc.error_code,
            mt5_error_message=exc.error_message,
        ).model_dump(mode="json"),
    )


# ── Dependencies ──


def get_client() -> MT5Client:
    return MT5Client.get_instance()


# ── Endpoints ──

# MT5 stamps its times on the broker server clock and reads a range bound on it. The bridge labels both UTC and
# shifts neither, so a range bound is the server's wall time with a UTC label.
RANGE_START_DESCRIPTION = (
    "Range start (ISO 8601) on the broker server clock: the server's wall time with a UTC label, not true UTC"
)
RANGE_END_DESCRIPTION = (
    "Range end (ISO 8601) on the broker server clock: the server's wall time with a UTC label, not true UTC"
)


@app.get("/health", response_model=HealthResponse)
def health(client: MT5Client = Depends(get_client)) -> HealthResponse:
    """Bridge and MT5 connection health check (no API key required).

    ``server_time`` is the time of the latest EURUSD tick (else GBPUSD, else USDJPY) as an epoch on the broker server
    clock, so it lags that clock while the market is closed or quiet. ``timestamp`` is the bridge host's true UTC time.
    """
    try:
        ti = client.get_terminal_info()
        server_time: float | None = None
        try:
            server_time = client.get_server_time()
        except Exception:
            pass
        return HealthResponse(
            bridge_version=BRIDGE_VERSION,
            connected=True,
            terminal_connected=ti.get("connected", False),
            trade_allowed=ti.get("trade_allowed", False),
            server_time=server_time,
        )
    except MT5Error as e:
        return HealthResponse(
            bridge_version=BRIDGE_VERSION,
            connected=False,
            terminal_connected=False,
            trade_allowed=False,
            last_error=str(e),
        )


@app.get("/account", response_model=AccountInfoResponse)
def account(client: MT5Client = Depends(get_client)) -> AccountInfoResponse:
    """Current account information."""
    info = client.get_account_info()
    return AccountInfoResponse(**info)


@app.get("/terminal", response_model=TerminalInfoResponse)
def terminal(client: MT5Client = Depends(get_client)) -> TerminalInfoResponse:
    """MT5 terminal state."""
    info = client.get_terminal_info()
    return TerminalInfoResponse(**info)


@app.get("/symbol/{symbol}", response_model=SymbolInfoResponse)
def symbol_info(
    symbol: str, client: MT5Client = Depends(get_client)
) -> SymbolInfoResponse:
    """Symbol metadata (point, digits, spread, contract size, etc.)."""
    info = client.get_symbol_info(symbol)
    return SymbolInfoResponse(**info)


@app.get("/symbols", response_model=list[SymbolInfoResponse])
def symbols(
    group: str = Query("", description="Filter group pattern (e.g. '*USD*')"),
    client: MT5Client = Depends(get_client),
) -> list[SymbolInfoResponse]:
    """List available symbols, optionally filtered by group pattern."""
    syms = client.get_symbols(group)
    return [SymbolInfoResponse(**s) for s in syms]


@app.get("/tick/{symbol}", response_model=TickResponse)
def tick(
    symbol: str, client: MT5Client = Depends(get_client)
) -> TickResponse:
    """Latest tick data (bid, ask, last, volume).

    Times are on the broker server clock under a UTC label, not true UTC.
    """
    data = client.get_tick(symbol)
    return TickResponse(**data)


@app.get("/rates/{symbol}", response_model=RatesResponse)
def rates(
    symbol: str,
    timeframe: int = Query(5, description="MT5 timeframe constant (e.g. 1=M1, 5=M5, 60=H1)"),
    start_pos: int = Query(0, description="Start position (0 = most recent)"),
    count: int = Query(100, ge=1, le=10000, description="Number of bars"),
    client: MT5Client = Depends(get_client),
) -> RatesResponse:
    """OHLCV bars by position and count.

    Times are on the broker server clock under a UTC label, not true UTC.
    """
    bars = client.get_rates(symbol, timeframe, start_pos, count)
    return RatesResponse(
        symbol=symbol,
        timeframe=timeframe,
        count=len(bars),
        bars=[BarData(**b) for b in bars],
    )


@app.get("/rates-range/{symbol}", response_model=RatesResponse)
def rates_range(
    symbol: str,
    timeframe: int = Query(5, description="MT5 timeframe constant"),
    start: datetime = Query(..., description=RANGE_START_DESCRIPTION),
    end: datetime = Query(..., description=RANGE_END_DESCRIPTION),
    client: MT5Client = Depends(get_client),
) -> RatesResponse:
    """OHLCV bars by datetime range.

    The bounds and the bar times are on the broker server clock under a UTC label, not true UTC.
    """
    bars = client.get_rates_range(symbol, timeframe, start, end)
    return RatesResponse(
        symbol=symbol,
        timeframe=timeframe,
        count=len(bars),
        bars=[BarData(**b) for b in bars],
    )


@app.post("/order/check", response_model=OrderCheckResponse)
def order_check(
    request: OrderRequest, client: MT5Client = Depends(get_client)
) -> OrderCheckResponse:
    """Pre-flight order check (margin requirements, validation)."""
    result = client.order_check(request.model_dump(exclude_defaults=False))
    return OrderCheckResponse(**result)


@app.post("/order/send", response_model=OrderSendResponse)
def order_send(
    request: OrderRequest, client: MT5Client = Depends(get_client)
) -> OrderSendResponse:
    """Submit a trade order to the broker."""
    result = client.order_send(request.model_dump(exclude_defaults=False))
    return OrderSendResponse(**result)


@app.get("/positions", response_model=list[PositionResponse])
def positions(
    symbol: str | None = Query(None, description="Filter by symbol"),
    client: MT5Client = Depends(get_client),
) -> list[PositionResponse]:
    """Open positions.

    Times are on the broker server clock under a UTC label, not true UTC.
    """
    pos = client.get_positions(symbol)
    return [PositionResponse(**p) for p in pos]


@app.get("/orders", response_model=list[OrderResponse])
def orders(
    symbol: str | None = Query(None, description="Filter by symbol"),
    client: MT5Client = Depends(get_client),
) -> list[OrderResponse]:
    """Pending orders.

    Times are on the broker server clock under a UTC label, not true UTC.
    """
    ords = client.get_orders(symbol)
    return [OrderResponse(**o) for o in ords]


@app.get("/history/orders", response_model=list[OrderResponse])
def history_orders(
    start: datetime = Query(..., description=RANGE_START_DESCRIPTION),
    end: datetime = Query(..., description=RANGE_END_DESCRIPTION),
    client: MT5Client = Depends(get_client),
) -> list[OrderResponse]:
    """Historical orders within a date range.

    The bounds and the order times are on the broker server clock under a UTC label, not true UTC.
    """
    ords = client.get_history_orders(start, end)
    return [OrderResponse(**o) for o in ords]


@app.get("/history/deals", response_model=list[DealResponse])
def history_deals(
    start: datetime = Query(..., description=RANGE_START_DESCRIPTION),
    end: datetime = Query(..., description=RANGE_END_DESCRIPTION),
    client: MT5Client = Depends(get_client),
) -> list[DealResponse]:
    """Historical deals within a date range.

    The bounds and the deal times are on the broker server clock under a UTC label, not true UTC.
    """
    deals = client.get_history_deals(start, end)
    return [DealResponse(**d) for d in deals]


# ── Debug endpoints ──


@app.get("/debug/logs")
def debug_logs(
    n: int = Query(50, ge=1, le=200, description="Number of recent log lines"),
) -> dict[str, Any]:
    """Return recent bridge log entries (requires the API key when the bridge has one set)."""
    lines = list(_LOG_BUFFER)[-n:]
    return {"count": len(lines), "lines": lines}


# ── Main entry point ──

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app:app",
        host=settings.bridge_host,
        port=settings.bridge_port,
        log_level=settings.bridge_log_level.lower(),
    )
