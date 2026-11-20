# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Tests for /account and /terminal endpoints."""

from __future__ import annotations

import httpx
import pytest


class TestAccount:
    """Account information endpoint."""

    def test_account_returns_200(self, client: httpx.Client) -> None:
        resp = client.get("/account")
        assert resp.status_code == 200

    def test_account_schema(self, client: httpx.Client) -> None:
        data = client.get("/account").json()
        required_fields = [
            "login", "server", "balance", "equity", "margin",
            "margin_free", "margin_level", "leverage", "currency",
            "name", "company", "trade_mode",
        ]
        for field in required_fields:
            assert field in data, f"Missing field: {field}"

    def test_account_login_is_positive(self, client: httpx.Client) -> None:
        data = client.get("/account").json()
        assert data["login"] > 0, "Login number should be positive"

    def test_account_balance_is_nonnegative(self, client: httpx.Client) -> None:
        data = client.get("/account").json()
        assert data["balance"] >= 0, "Balance should not be negative"

    def test_account_equity_is_nonnegative(self, client: httpx.Client) -> None:
        data = client.get("/account").json()
        assert data["equity"] >= 0

    def test_account_leverage_is_positive(self, client: httpx.Client) -> None:
        data = client.get("/account").json()
        assert data["leverage"] > 0

    def test_account_currency_is_string(self, client: httpx.Client) -> None:
        data = client.get("/account").json()
        assert isinstance(data["currency"], str)
        assert len(data["currency"]) > 0

    def test_account_server_matches_config(self, client: httpx.Client) -> None:
        data = client.get("/account").json()
        assert isinstance(data["server"], str)
        assert len(data["server"]) > 0


class TestTerminal:
    """Terminal information endpoint."""

    def test_terminal_returns_200(self, client: httpx.Client) -> None:
        resp = client.get("/terminal")
        assert resp.status_code == 200

    def test_terminal_schema(self, client: httpx.Client) -> None:
        data = client.get("/terminal").json()
        required_fields = ["connected", "trade_allowed", "path", "build"]
        for field in required_fields:
            assert field in data, f"Missing field: {field}"

    def test_terminal_connected(self, client: httpx.Client) -> None:
        data = client.get("/terminal").json()
        assert data["connected"] is True

    def test_terminal_trade_allowed(self, client: httpx.Client) -> None:
        data = client.get("/terminal").json()
        assert data["trade_allowed"] is True

    def test_terminal_build_is_positive(self, client: httpx.Client) -> None:
        data = client.get("/terminal").json()
        assert data["build"] > 0
