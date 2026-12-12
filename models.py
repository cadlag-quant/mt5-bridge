# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Pydantic v2 request/response schemas for the MT5 bridge."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ── Error envelope ──


class ErrorResponse(BaseModel):
    """Standard error response returned by all endpoints on failure."""

    error: str
    mt5_error_code: int | None = None
    mt5_error_message: str | None = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


# ── Health / Account / Terminal ──


class HealthResponse(BaseModel):
    bridge_version: str
    connected: bool
    terminal_connected: bool
    trade_allowed: bool
    last_error: str | None = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    server_time: float | None = None


class AccountInfoResponse(BaseModel):
    login: int
    server: str
    balance: float
    equity: float
    margin: float
    margin_free: float
    margin_level: float
    leverage: int
    currency: str
    name: str
    company: str
    trade_mode: int
    # The account's margin mode as MT5 reports it: 0 netting, 1 exchange, 2 hedging. Null when the build gives none.
    margin_mode: int | None = None


class TerminalInfoResponse(BaseModel):
    connected: bool
    trade_allowed: bool
    path: str
    community_account: bool
    build: int


# ── Symbol / Tick ──


class SymbolInfoResponse(BaseModel):
    name: str
    description: str
    point: float
    digits: int
    spread: int
    trade_contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    trade_mode: int
    filling_mode: int = 0
    order_mode: int = 0
    visible: bool
    currency_base: str
    currency_profit: str
    # How MT5 computes profit for the symbol (its calculation mode, 0 for forex) and the tick size and tick value
    # that mode uses. Each is null when the build gives none.
    trade_calc_mode: int | None = None
    trade_tick_value: float | None = None
    trade_tick_size: float | None = None


class TickResponse(BaseModel):
    symbol: str
    time: datetime
    bid: float
    ask: float
    last: float
    volume: float
    flags: int


# ── OHLCV Rates ──


class BarData(BaseModel):
    time: datetime
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread: int
    real_volume: int


class RatesResponse(BaseModel):
    symbol: str
    timeframe: int
    count: int
    bars: list[BarData]


# ── Positions / Orders / Deals ──


class PositionResponse(BaseModel):
    ticket: int
    symbol: str
    type: int
    volume: float
    price_open: float
    price_current: float
    sl: float
    tp: float
    profit: float
    swap: float
    magic: int
    comment: str
    time: datetime
    identifier: int


class OrderResponse(BaseModel):
    ticket: int
    symbol: str
    type: int
    volume_initial: float
    volume_current: float
    price_open: float
    price_current: float
    sl: float
    tp: float
    state: int
    magic: int
    comment: str
    time_setup: datetime


class DealResponse(BaseModel):
    ticket: int
    order: int
    symbol: str
    type: int
    volume: float
    price: float
    profit: float
    commission: float
    swap: float
    fee: float
    magic: int
    comment: str
    time: datetime


# ── Order Requests ──


class OrderRequest(BaseModel):
    """Matches MT5 TradeRequest structure.

    Required fields vary by action type, so all fields have defaults.
    The MT5 module itself validates that required fields are present.
    """

    action: int
    symbol: str = ""
    volume: float = 0.0
    type: int = 0
    price: float = 0.0
    sl: float = 0.0
    tp: float = 0.0
    deviation: int = 20
    magic: int = 0
    comment: str = ""
    type_time: int = 0  # ORDER_TIME_GTC
    type_filling: int = 0  # ORDER_FILLING_FOK
    order: int = 0  # Order ticket (for modify/cancel operations)
    position: int = 0  # For close operations
    position_by: int = 0  # For close-by operations


class OrderCheckResponse(BaseModel):
    retcode: int
    balance: float
    equity: float
    profit: float
    margin: float
    margin_free: float
    margin_level: float
    comment: str


class OrderSendResponse(BaseModel):
    retcode: int
    deal: int
    order: int
    volume: float
    price: float
    bid: float
    ask: float
    comment: str
    request_id: int
    retcode_external: int = 0
    request: dict[str, Any] = Field(default_factory=dict)
