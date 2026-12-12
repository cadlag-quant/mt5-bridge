# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Hermetic tests of the bridge's MT5 access: serialization, reconnect, the version report, the response fields and
the version in the start logs.

A stand-in ``MetaTrader5`` module replaces the real one for the whole module, so these tests need no terminal,
no running bridge and no ``.env``. They sit apart from ``tests/``, which runs against a live bridge and skips
itself when none answers. Run them from the bridge folder with ``python -m pytest stub_tests``.
"""

from __future__ import annotations

import importlib
import inspect
import logging
import re
import sys
import threading
import time
import types
from collections import namedtuple
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

BRIDGE_DIR = Path(__file__).resolve().parents[1]
VERSION_FILE = BRIDGE_DIR / "VERSION"
SEMVER_RE = re.compile(r"\d+\.\d+\.\d+")
ISOLATED_MODULES = ("MetaTrader5", "mt5_client", "app", "config", "models")

CALLS = (
    "initialize",
    "shutdown",
    "last_error",
    "account_info",
    "terminal_info",
    "symbol_info",
    "symbols_get",
    "symbol_info_tick",
    "copy_rates_from_pos",
    "copy_rates_range",
    "order_check",
    "order_send",
    "positions_get",
    "orders_get",
    "history_orders_get",
    "history_deals_get",
)
ERROR_CODES = {name: 100 + index for index, name in enumerate(CALLS)}

Account = namedtuple("Account", "login server balance")
Terminal = namedtuple("Terminal", "connected trade_allowed")
Symbol = namedtuple("Symbol", "name digits")
Tick = namedtuple("Tick", "time bid ask last volume")
Check = namedtuple("Check", "retcode margin")
Sent = namedtuple("Sent", "retcode order")
BAR = {
    "time": 1700000000,
    "open": 1.0,
    "high": 1.0,
    "low": 1.0,
    "close": 1.0,
    "tick_volume": 1,
    "spread": 1,
    "real_volume": 0,
}
RESULTS: dict[str, Any] = {
    "initialize": True,
    "shutdown": True,
    "account_info": Account(1, "stub", 1.0),
    "terminal_info": Terminal(True, True),
    "symbol_info": Symbol("EURUSD", 5),
    "symbols_get": [Symbol("EURUSD", 5)],
    "symbol_info_tick": Tick(1700000000, 1.0, 1.1, 0.0, 1),
    "copy_rates_from_pos": [BAR],
    "copy_rates_range": [BAR],
    "order_check": Check(0, 1.0),
    "order_send": Sent(10009, 7),
    "positions_get": [],
    "orders_get": [],
    "history_orders_get": [],
    "history_deals_get": [],
}


class FakeMT5(types.ModuleType):
    """A ``MetaTrader5`` stand-in that counts the calls in flight at once and records their order.

    When ``lock`` is set it also records, in ``unguarded``, every call made by a thread that does not hold it. A
    re-entrant lock reports its owner; a plain lock cannot, so there the check only sees whether it is held.
    """

    def __init__(self, delay: float = 0.02) -> None:
        super().__init__("MetaTrader5")
        self.delay = delay
        self.in_flight = 0
        self.max_in_flight = 0
        self.events: list[str] = []
        self.failing: set[str] = set()
        self.fail_once: set[str] = set()
        self.error: tuple[int, str] = (1, "Success")
        self.lock: Any = None
        self.unguarded: list[str] = []
        self._guard = threading.Lock()
        for name in RESULTS:
            setattr(self, name, self._make(name))

    def _holds_lock(self) -> bool:
        if self.lock is None:
            return True
        owned = getattr(self.lock, "_is_owned", None)
        return bool(owned()) if owned is not None else bool(self.lock.locked())

    def _enter(self, name: str) -> None:
        if not self._holds_lock():
            self.unguarded.append(name)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        self.events.append(name)

    def _make(self, name: str) -> Callable[..., Any]:
        def call(*_args: Any, **_kwargs: Any) -> Any:
            with self._guard:
                self._enter(name)
                fails = name in self.failing or name in self.fail_once
                self.fail_once.discard(name)
                self.error = (ERROR_CODES[name], f"{name} failed") if fails else (1, "Success")
            time.sleep(self.delay)
            with self._guard:
                self.in_flight -= 1
            return None if fails else RESULTS[name]

        return call

    def last_error(self) -> tuple[int, str]:
        with self._guard:
            self._enter("last_error")
            value = self.error
        with self._guard:
            self.in_flight -= 1
        return value


def run_together(jobs: list[Callable[[], Any]], timeout: float = 5.0) -> list[Any]:
    """Run each job on its own thread, started together; return the results, an exception in place of a failed one.

    A job still running after ``timeout`` seconds fails the test; the ``bridge`` fixture gives each test its own
    lock, so a deadlocked daemon thread cannot hold the lock into a later test.
    """

    barrier = threading.Barrier(len(jobs))
    outcomes: list[Any] = [None] * len(jobs)

    def target(index: int, job: Callable[[], Any]) -> None:
        barrier.wait()
        try:
            outcomes[index] = job()
        except BaseException as exc:  # the test inspects what each thread raised
            outcomes[index] = exc

    threads = [threading.Thread(target=target, args=(i, job), daemon=True) for i, job in enumerate(jobs)]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    hung = sum(thread.is_alive() for thread in threads)
    assert not hung, f"{hung} of {len(jobs)} MT5 calls did not finish within {timeout} s (a deadlock)"
    return outcomes


def get_path(bridge: types.SimpleNamespace, path: str) -> Any:
    """Return the response to a GET of ``path``; a request that does not finish within 5 s fails the test."""

    client = TestClient(bridge.app.app)
    headers = {"X-API-Key": bridge.app.settings.bridge_api_key}
    (response,) = run_together([lambda: client.get(path, headers=headers)])
    if isinstance(response, BaseException):
        raise response
    return response


def get_health(bridge: types.SimpleNamespace) -> Any:
    """Return the ``/health`` response."""

    return get_path(bridge, "/health")


def raised(outcomes: list[Any]) -> list[BaseException]:
    return [outcome for outcome in outcomes if isinstance(outcome, BaseException)]


def version() -> str:
    return VERSION_FILE.read_text(encoding="utf-8").strip()


@pytest.fixture(scope="module")
def loaded() -> Iterator[types.SimpleNamespace]:
    """Import the bridge once against a stand-in ``MetaTrader5``, then put ``sys.modules`` back as it was."""

    saved = {name: sys.modules.pop(name, None) for name in ISOLATED_MODULES}
    sys.modules["MetaTrader5"] = FakeMT5()
    sys.path.insert(0, str(BRIDGE_DIR))
    try:
        client_module = importlib.import_module("mt5_client")
        # A plain lock has no owner check, so each test gets a fresh lock of the kind the module uses. A bridge
        # without the lock is judged against a re-entrant one, so its tests fail on the defect.
        lock = getattr(client_module, "_MT5_LOCK", threading.RLock())
        lock_factory = threading.RLock if hasattr(lock, "_is_owned") else threading.Lock
        yield types.SimpleNamespace(
            app=importlib.import_module("app"), client_module=client_module, lock_factory=lock_factory
        )
    finally:
        sys.path.remove(str(BRIDGE_DIR))
        for name, module in saved.items():
            sys.modules.pop(name, None)
            if module is not None:
                sys.modules[name] = module


@pytest.fixture
def bridge(loaded: types.SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> types.SimpleNamespace:
    """A fresh stand-in, a fresh lock, a fresh client wired in as the process singleton, and the app."""

    fake = FakeMT5()
    module = loaded.client_module
    client = module.MT5Client()
    fake.lock = loaded.lock_factory()
    monkeypatch.setattr(module, "mt5", fake)
    monkeypatch.setattr(module, "_MT5_LOCK", fake.lock, raising=False)
    monkeypatch.setattr(module.MT5Client, "_instance", client)
    return types.SimpleNamespace(fake=fake, client=client, app=loaded.app, error_type=module.MT5Error)


METHOD_CALLS: dict[str, Callable[[Any], Any]] = {
    "initialize": lambda c: c.initialize(),
    "ensure_connected": lambda c: c.ensure_connected(),
    "shutdown_mt5": lambda c: c.shutdown_mt5(),
    "get_server_time": lambda c: c.get_server_time(),
    "get_account_info": lambda c: c.get_account_info(),
    "get_terminal_info": lambda c: c.get_terminal_info(),
    "get_symbol_info": lambda c: c.get_symbol_info("EURUSD"),
    "get_symbols": lambda c: c.get_symbols(),
    "get_tick": lambda c: c.get_tick("EURUSD"),
    "get_rates": lambda c: c.get_rates("EURUSD", 5, 0, 10),
    "get_rates_range": lambda c: c.get_rates_range("EURUSD", 5, 0, 1),
    "order_check": lambda c: c.order_check({}),
    "order_send": lambda c: c.order_send({}),
    "get_positions": lambda c: c.get_positions(),
    "get_orders": lambda c: c.get_orders(),
    "get_history_orders": lambda c: c.get_history_orders(0, 1),
    "get_history_deals": lambda c: c.get_history_deals(0, 1),
}
LIFECYCLE = {"initialize", "ensure_connected", "shutdown_mt5"}


def test_concurrent_requests_never_overlap_in_mt5(bridge: types.SimpleNamespace) -> None:
    client = bridge.client
    client.initialize()
    calls = [
        lambda: client.get_tick("EURUSD"),
        lambda: client.get_symbol_info("EURUSD"),
        lambda: client.get_account_info(),
        lambda: client.get_rates("EURUSD", 5, 0, 10),
        lambda: client.order_check({}),
        lambda: client.get_positions(),
    ]
    outcomes = run_together([lambda call=call: [call() for _ in range(3)] for call in calls])
    assert not raised(outcomes)
    assert bridge.fake.max_in_flight == 1
    assert bridge.fake.unguarded == []


def test_every_public_method_has_an_exclusion_case(bridge: types.SimpleNamespace) -> None:
    public = {name for name, _ in inspect.getmembers(type(bridge.client), inspect.isfunction) if name[0] != "_"}
    assert public == set(METHOD_CALLS)


@pytest.mark.parametrize("name", sorted(METHOD_CALLS))
def test_each_mt5_method_excludes_a_concurrent_call(bridge: types.SimpleNamespace, name: str) -> None:
    client = bridge.client
    if name not in LIFECYCLE:
        client.initialize()
    outcomes = run_together([lambda: METHOD_CALLS[name](client), lambda: client.get_tick("EURUSD")])
    assert not raised(outcomes)
    assert bridge.fake.unguarded == []
    assert bridge.fake.max_in_flight == 1


def test_a_failed_call_reads_its_own_last_error(bridge: types.SimpleNamespace) -> None:
    client = bridge.client
    client.initialize()
    cases = [
        (lambda: client.get_symbol_info("EURUSD"), "symbol_info"),
        (lambda: client.get_tick("EURUSD"), "symbol_info_tick"),
        (lambda: client.get_account_info(), "account_info"),
        (lambda: client.get_terminal_info(), "terminal_info"),
        (lambda: client.order_check({}), "order_check"),
        (lambda: client.get_symbols(), "symbols_get"),
    ]
    bridge.fake.failing = {name for _call, name in cases}
    outcomes = run_together([call for call, _name in cases])
    assert [getattr(outcome, "error_code", None) for outcome in outcomes] == [ERROR_CODES[name] for _c, name in cases]
    assert all(isinstance(outcome, bridge.error_type) for outcome in outcomes)


def test_reconnect_inside_order_send_neither_deadlocks_nor_interleaves(bridge: types.SimpleNamespace) -> None:
    client, fake = bridge.client, bridge.fake
    client.initialize()
    fake.events.clear()
    fake.fail_once.add("order_send")
    outcomes = run_together([lambda: client.order_send({}), lambda: [client.get_tick("EURUSD") for _ in range(4)]])
    assert not raised(outcomes)
    assert outcomes[0]["retcode"] == 10009
    shutdown = fake.events.index("shutdown")
    assert fake.events[shutdown + 1] == "initialize"
    assert fake.max_in_flight == 1


def test_health_reports_the_version_in_the_version_file(bridge: types.SimpleNamespace) -> None:
    body = get_health(bridge).json()
    assert "bridge_version" in body
    assert body["bridge_version"] == version()
    assert SEMVER_RE.fullmatch(body["bridge_version"])


def test_health_reports_the_version_while_mt5_is_down(bridge: types.SimpleNamespace) -> None:
    bridge.fake.failing.add("initialize")
    response = get_health(bridge)
    body = response.json()
    assert response.status_code == 200
    assert body["connected"] is False
    assert body.get("bridge_version") == version()


def test_the_api_document_carries_the_version_file_version(bridge: types.SimpleNamespace) -> None:
    assert bridge.app.app.version == version()


ACCOUNT_FIELDS: dict[str, Any] = {
    "login": 1,
    "server": "stub",
    "balance": 1.0,
    "equity": 1.0,
    "margin": 0.0,
    "margin_free": 1.0,
    "margin_level": 0.0,
    "leverage": 100,
    "currency": "USD",
    "name": "stub",
    "company": "stub",
    "trade_mode": 0,
}
SYMBOL_FIELDS: dict[str, Any] = {
    "name": "EURUSD",
    "description": "Euro vs US Dollar",
    "point": 1e-05,
    "digits": 5,
    "spread": 10,
    "trade_contract_size": 100000.0,
    "volume_min": 0.01,
    "volume_max": 100.0,
    "volume_step": 0.01,
    "trade_mode": 4,
    "visible": True,
    "currency_base": "EUR",
    "currency_profit": "USD",
}
SYMBOL_ADDED: dict[str, Any] = {"trade_calc_mode": 0, "trade_tick_value": 1.0, "trade_tick_size": 1e-05}
# endpoint, MT5 call, the fields an older MT5 build returns, the fields added to the response
ADDED_FIELDS = {
    "account": ("/account", "account_info", ACCOUNT_FIELDS, {"margin_mode": 2}),
    "symbol": ("/symbol/EURUSD", "symbol_info", SYMBOL_FIELDS, SYMBOL_ADDED),
    "symbols": ("/symbols", "symbols_get", SYMBOL_FIELDS, SYMBOL_ADDED),
}


def serve_fields(
    bridge: types.SimpleNamespace, monkeypatch: pytest.MonkeyPatch, kind: str, fields: dict[str, Any]
) -> dict[str, Any]:
    """Answer the endpoint of ``kind`` with an MT5 reply holding ``fields``; return its one JSON row."""

    path, call, _older, _added = ADDED_FIELDS[kind]
    reply = namedtuple("Reply", fields)(**fields)
    monkeypatch.setitem(RESULTS, call, [reply] if kind == "symbols" else reply)
    response = get_path(bridge, path)
    assert response.status_code == 200
    body = response.json()
    row: dict[str, Any] = body[0] if isinstance(body, list) else body
    return row


@pytest.mark.parametrize("kind", sorted(ADDED_FIELDS))
def test_the_added_fields_are_reported_when_mt5_gives_them(
    bridge: types.SimpleNamespace, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    _path, _call, older, added = ADDED_FIELDS[kind]
    row = serve_fields(bridge, monkeypatch, kind, {**older, **added})
    assert {name: row[name] for name in added} == added


@pytest.mark.parametrize("kind", sorted(ADDED_FIELDS))
def test_the_added_fields_are_null_when_the_mt5_build_gives_none(
    bridge: types.SimpleNamespace, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    _path, _call, older, added = ADDED_FIELDS[kind]
    row = serve_fields(bridge, monkeypatch, kind, dict(older))
    assert {name: row.get(name, "missing") for name in added} == dict.fromkeys(added)


@pytest.mark.parametrize("mt5_up", [True, False])
def test_the_bridge_start_log_names_the_version(
    bridge: types.SimpleNamespace, caplog: pytest.LogCaptureFixture, mt5_up: bool
) -> None:
    if not mt5_up:
        bridge.fake.failing.add("initialize")
    with caplog.at_level(logging.INFO, logger="mt5_bridge"), TestClient(bridge.app.app):
        pass
    lines = [record.getMessage() for record in caplog.records if record.name == "mt5_bridge"]
    assert any(version() in line for line in lines)


@pytest.fixture
def supervisor_module() -> Iterator[types.ModuleType]:
    """Import the supervisor, which needs no MT5, then put ``sys.modules`` back as it was."""

    names = ("supervisor", "config")
    saved = {name: sys.modules.pop(name, None) for name in names}
    sys.path.insert(0, str(BRIDGE_DIR))
    try:
        yield importlib.import_module("supervisor")
    finally:
        sys.path.remove(str(BRIDGE_DIR))
        for name, module in saved.items():
            sys.modules.pop(name, None)
            if module is not None:
                sys.modules[name] = module


@pytest.mark.parametrize(
    ("answer", "named"),
    [({"bridge_version": "9.9.9"}, "9.9.9"), ({"status": "ok"}, "unknown"), ("not json", "unknown")],
)
def test_the_supervisor_health_line_names_the_version_the_bridge_answered(
    supervisor_module: types.ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    answer: Any,
    named: str,
) -> None:
    http = supervisor_module.httpx
    reply = http.Response(200, text=answer) if isinstance(answer, str) else http.Response(200, json=answer)
    monkeypatch.setattr(http, "get", lambda *_args, **_kwargs: reply)
    monkeypatch.setattr(supervisor_module.child, "process", None)
    with caplog.at_level(logging.INFO, logger="mt5_supervisor"):
        assert supervisor_module._check_health(retries=1, interval=0.01)
    assert any(named in record.getMessage() for record in caplog.records if record.name == "mt5_supervisor")
