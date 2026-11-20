# Changelog

All notable changes to the MT5 bridge are listed here. Versions are semantic and describe the HTTP API: a MAJOR
change breaks an endpoint or field, a MINOR change adds one, a PATCH change fixes a defect.

## 1.0.0

First public release.

- MT5 access is serialized: one process-wide lock covers every call into the MetaTrader5 module, so concurrent
  requests reach MT5 one at a time, a reconnect cannot cut across another request, and a failed call reports its own
  error. A long MT5 call makes later requests, `/health` included, wait.
- `GET /health` reports `bridge_version`, read from the `VERSION` file, also while MT5 is disconnected. The API
  document carries the same version.
- Released under the Apache License 2.0.
