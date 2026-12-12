# Changelog

All notable changes to the MT5 bridge are listed here. Versions are semantic and describe the HTTP API: a MAJOR
change breaks an endpoint or field, a MINOR change adds one, a PATCH change fixes a defect.

## 1.1.1

- The live tests in `tests/` use `EURUSD` as their symbol instead of `EURUSD.a`, a name only some brokers list; on the
  MetaQuotes-Demo server the market-data, sweep and edge-case tests failed on it. The three `HealthResponse` model tests
  pass the `bridge_version` the model requires. `test_orders.py` and the two history cases that trade now carry the
  `orders` marker. On a terminal that lists `EURUSD`, the `orders` cases place real orders and close every `EURUSD`
  position on the account, so run them only on a demo account, or skip them with `-m "not orders"`. The
  positions-filter case in `test_orders.py` asks for `XAUUSD` instead of `XAUUSD.a`, which that server answers with a
  502. No endpoint or field changes.

## 1.1.0

- `GET /account` reports `margin_mode` (MT5's margin mode: 0 netting, 1 exchange, 2 hedging), and `GET /symbol/{symbol}`
  and `GET /symbols` report `trade_calc_mode`, `trade_tick_value` and `trade_tick_size`. Each is null when the MT5
  build gives none. No existing field changes.
- The endpoint descriptions and the README state the clock: every time the bridge returns and every range bound is on
  the broker server clock under a UTC label, not true UTC; only `timestamp` in `/health` and in error bodies is true
  UTC. The values are unchanged.
- The running version is in the log: the bridge's start line names it, and the supervisor's health-check line gives the
  version the bridge answered with. `startup.bat` prints the supervisor port it will use (from the environment or
  `.env`, else 18813) instead of a fixed default.

## 1.0.2

- The supervisor settings `SUPERVISOR_PORT`, `SUPERVISOR_HEALTH_RETRIES`, `SUPERVISOR_HEALTH_INTERVAL` and
  `SUPERVISOR_SHUTDOWN_TIMEOUT` are listed in `.env.example` and described in the README, and `startup.bat` no longer
  states a fixed supervisor port. No endpoint or field changes.

## 1.0.1

- The hermetic stub tests in `stub_tests/` no longer fail in setup on a bridge that has no `_MT5_LOCK`. Run against
  such a bridge, they now report the defects they pin (overlapping MT5 calls, a shared last error, no reported
  version) instead of an error. No endpoint or field changes.

## 1.0.0

First public release.

- MT5 access is serialized: one process-wide lock covers every call into the MetaTrader5 module, so concurrent
  requests reach MT5 one at a time, a reconnect cannot cut across another request, and a failed call reports its own
  error. A long MT5 call makes later requests, `/health` included, wait.
- `GET /health` reports `bridge_version`, read from the `VERSION` file, also while MT5 is disconnected. The API
  document carries the same version.
- Released under the Apache License 2.0.
