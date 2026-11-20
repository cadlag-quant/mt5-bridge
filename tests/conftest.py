# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Shared fixtures for the MT5 bridge integration test suite.

These tests run against a LIVE mt5-bridge instance (app.py on :18812).
Ensure the bridge is running before executing tests.

Usage:
    cd mt5-bridge
    .venv\\Scripts\\activate
    pytest tests/ -v

Environment variables (or .env in mt5-bridge/):
    BRIDGE_API_KEY  — required, must match the running bridge
    BRIDGE_PORT     — default 18812
    SUPERVISOR_PORT — default 18813
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Generator

import httpx
import pytest

# Load .env from mt5-bridge directory so tests pick up the same config
try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# ── Constants ──

# BRIDGE_HOST in .env is the *bind* address (0.0.0.0); for connecting we need localhost
_raw_host = os.getenv("BRIDGE_HOST", "localhost")
BRIDGE_HOST = "localhost" if _raw_host == "0.0.0.0" else _raw_host
BRIDGE_PORT = int(os.getenv("BRIDGE_PORT", "18812"))
SUPERVISOR_PORT = int(os.getenv("SUPERVISOR_PORT", "18813"))
API_KEY = os.getenv("BRIDGE_API_KEY", "")
TEST_SYMBOL = "EURUSD.a"

BRIDGE_BASE_URL = f"http://{BRIDGE_HOST}:{BRIDGE_PORT}"
SUPERVISOR_BASE_URL = f"http://{BRIDGE_HOST}:{SUPERVISOR_PORT}"

# Longer timeout for order operations (MT5 order_send can block for seconds)
_TIMEOUT = httpx.Timeout(60.0, connect=10.0)

# Transport that disables keepalive pooling — each request gets a fresh
# connection so we never hit stale-connection ReadTimeout mid-suite.
_TRANSPORT = httpx.HTTPTransport(retries=2)


# ── Fixtures ──


@pytest.fixture(scope="session")
def api_key() -> str:
    """Return the configured API key; skip all tests if not set."""
    if not API_KEY:
        pytest.skip("BRIDGE_API_KEY not set — cannot run integration tests")
    return API_KEY


@pytest.fixture(scope="session")
def bridge_url() -> str:
    return BRIDGE_BASE_URL


@pytest.fixture(scope="session")
def supervisor_url() -> str:
    return SUPERVISOR_BASE_URL


@pytest.fixture(scope="session")
def auth_headers(api_key: str) -> dict[str, str]:
    """Headers dict with the X-API-Key header.

    Includes Connection: close to prevent stale keepalive connections
    that cause ReadTimeout after ~38 requests on a shared session.
    """
    return {"X-API-Key": api_key, "Connection": "close"}


@pytest.fixture(scope="session")
def client(bridge_url: str, auth_headers: dict[str, str]) -> Generator[httpx.Client, None, None]:
    """Authenticated httpx client for the bridge API.

    Uses retry-capable transport and generous timeouts to prevent
    stale-connection failures during long test runs.
    """
    with httpx.Client(
        base_url=bridge_url,
        headers=auth_headers,
        timeout=_TIMEOUT,
        transport=httpx.HTTPTransport(retries=2),
    ) as c:
        yield c


@pytest.fixture(scope="session")
def unauth_client(bridge_url: str) -> Generator[httpx.Client, None, None]:
    """Unauthenticated httpx client (no API key)."""
    with httpx.Client(
        base_url=bridge_url,
        headers={"Connection": "close"},
        timeout=_TIMEOUT,
        transport=httpx.HTTPTransport(retries=2),
    ) as c:
        yield c


@pytest.fixture(scope="session")
def supervisor_client(
    supervisor_url: str, auth_headers: dict[str, str]
) -> Generator[httpx.Client, None, None]:
    """Authenticated httpx client for the supervisor API."""
    with httpx.Client(
        base_url=supervisor_url,
        headers=auth_headers,
        timeout=_TIMEOUT,
        transport=httpx.HTTPTransport(retries=2),
    ) as c:
        yield c


@pytest.fixture(scope="session")
def supervisor_unauth_client(supervisor_url: str) -> Generator[httpx.Client, None, None]:
    """Unauthenticated httpx client for the supervisor API."""
    with httpx.Client(
        base_url=supervisor_url,
        headers={"Connection": "close"},
        timeout=_TIMEOUT,
        transport=httpx.HTTPTransport(retries=2),
    ) as c:
        yield c


@pytest.fixture(scope="session")
def symbol() -> str:
    """The test symbol to use across all tests."""
    return TEST_SYMBOL


@pytest.fixture(scope="session", autouse=True)
def _check_bridge_is_running(bridge_url: str) -> None:
    """Fail fast if the bridge is not reachable."""
    try:
        resp = httpx.get(f"{bridge_url}/health", timeout=10.0)
        resp.raise_for_status()
    except (httpx.ConnectError, httpx.TimeoutException) as e:
        pytest.skip(
            f"MT5 bridge not reachable at {bridge_url}: {e}. "
            "Start the bridge before running tests."
        )
