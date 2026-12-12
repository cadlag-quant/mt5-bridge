# MT5 Bridge

Lightweight HTTP bridge that exposes a Windows-hosted MetaTrader5 terminal over FastAPI,
enabling Linux containers and other remote clients to access MT5 market data and trading functions.

## Architecture

```
Windows Host                                Docker (Linux)
┌─────────────┐                            ┌──────────────────────┐
│ MT5 Terminal │◄──in-process──┐           │  container          │
└─────────────┘               │           │                      │
             ┌────────────────┴────────┐  │                      │
             │ supervisor.py  :18813   │◄─┤  POST /restart       │
             │  (management API)       │  │  GET  /status        │
             │                         │  │                      │
             │  └──manages──┐          │  │                      │
             │              ▼          │  │                      │
             │  app.py (uvicorn)       │◄─┤  HTTP client         │
             │  :18812  (bridge API)   │  │  (httpx)             │
             └─────────────────────────┘  └──────────────────────┘
                    HTTP via host.docker.internal
```

The bridge runs natively on Windows using the official `MetaTrader5` Python package.
A **supervisor process** (`supervisor.py`) manages the bridge app as a child process,
providing remote restart and status monitoring.  A client connects to
`:18812` (`BRIDGE_PORT`) for market data/trading and `:18813` (`SUPERVISOR_PORT`, default) for process management.

## Prerequisites

- **Windows Python 3.11+** (native, not WSL)
- **MetaTrader5 terminal** installed and logged in to a broker
- **Docker Desktop** with WSL2 backend (for `host.docker.internal` support)

## Setup

```powershell
cd path\to\mt5-bridge

# Create virtual environment
py -m venv .venv
.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure credentials
copy .env.example .env
# Edit .env with your MT5 credentials and a generated API key
```

`MT5_PATH` in `.env` selects the MT5 terminal: the bridge starts that terminal when it connects, so set it to the
`terminal64.exe` you want (the default is `C:\Program Files\MetaTrader 5\terminal64.exe`).

### Generate API Key

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Place the key in `.env` as `BRIDGE_API_KEY` and give the same key to each client.

### Supervisor Settings

The supervisor reads four settings from `.env` too. `.env.example` lists each at its default; change one only to suit
your machine.

| Setting | Default | Effect |
|---------|---------|--------|
| `SUPERVISOR_PORT` | `18813` | Port of the management API (`/status`, `/restart`, `/shutdown`); it listens on `BRIDGE_HOST`. |
| `SUPERVISOR_HEALTH_RETRIES` | `10` | `/health` checks after a start or restart before the supervisor reports a failure. |
| `SUPERVISOR_HEALTH_INTERVAL` | `2.0` | Seconds between those checks. With the retries, it sets how long a start can take before the supervisor gives up. |
| `SUPERVISOR_SHUTDOWN_TIMEOUT` | `10` | Seconds a stop waits for the bridge to exit before it is force-killed. |

## Running

### Option A: One-click launcher (recommended)

```powershell
.\startup.bat
```

This launches the supervisor, which spawns the bridge app; the bridge starts the
MT5 terminal named by `MT5_PATH` when it connects.  The console window title is set to
**"MT5-Bridge-Supervisor"** for easy identification in Task Manager. The launcher prints the supervisor port it will
use, read from the same settings as the supervisor (the `SUPERVISOR_PORT` environment variable, then `.env`, then
18813).

### Option B: Manual start (supervisor)

1. Open MT5 terminal and log in
2. Start the supervisor:
   ```powershell
   cd path\to\mt5-bridge
   .venv\Scripts\activate
   python supervisor.py
   ```
   The supervisor starts on `SUPERVISOR_PORT` (default `:18813`) and spawns the bridge app on `BRIDGE_PORT` (default
   `:18812`).

### Option C: Direct app start (no supervisor)

1. Open MT5 terminal and log in
2. Start the bridge directly:
   ```powershell
   cd path\to\mt5-bridge
   .venv\Scripts\activate
   python -m uvicorn app:app --host 0.0.0.0 --port 18812
   ```

### Process Identification

Both processes set identifiable names visible in Task Manager:

| Process | Console Title | setproctitle |
|---------|---------------|--------------|
| Supervisor | MT5-Bridge-Supervisor | `mt5-bridge-supervisor` |
| Bridge App | MT5-Bridge | `mt5-bridge` |

## API Reference

Once running, visit **http://localhost:18812/docs** for interactive Swagger UI.

### Endpoints

| Method | Path | Description | Auth |
|--------|------|-------------|------|
| GET | `/health` | Bridge version (`bridge_version`) + MT5 status | No |
| GET | `/account` | Account info (balance, equity, margin, `margin_mode`) | Yes |
| GET | `/terminal` | Terminal state | Yes |
| GET | `/symbol/{symbol}` | Symbol metadata (including `trade_calc_mode`, `trade_tick_value`, `trade_tick_size`) | Yes |
| GET | `/symbols?group=` | Symbol list | Yes |
| GET | `/tick/{symbol}` | Latest tick (bid/ask) | Yes |
| GET | `/rates/{symbol}?timeframe=5&start_pos=0&count=100` | OHLCV bars by position | Yes |
| GET | `/rates-range/{symbol}?timeframe=5&start=...&end=...` | OHLCV bars by date range | Yes |
| POST | `/order/check` | Pre-flight margin check | Yes |
| POST | `/order/send` | Submit order | Yes |
| GET | `/positions?symbol=` | Open positions | Yes |
| GET | `/orders?symbol=` | Pending orders | Yes |
| GET | `/history/orders?start=...&end=...` | Historical orders | Yes |
| GET | `/history/deals?start=...&end=...` | Historical deals | Yes |

**Auth:** Send `X-API-Key: <your-key>` header. The `/health` endpoint is unauthenticated.

### Clocks

MT5 stamps every time it returns on the trade server's wall clock, not on UTC. The bridge passes those times on
unchanged and writes each with a UTC label (`+00:00` or `Z`), so the digits are the server's wall time:

- `time` of a tick, a bar, a position and a deal, and `time_setup` of an order, in the responses of `/tick`, `/rates`,
  `/rates-range`, `/positions`, `/orders`, `/history/orders` and `/history/deals`.
- `start` and `end` of `/rates-range`, `/history/orders` and `/history/deals`. MT5 reads a bound on the server clock,
  so pass the server's wall time with a UTC label.
- `server_time` of `/health`: the time of the latest tick of EURUSD (else GBPUSD, else USDJPY), as an epoch on the
  same clock.

Only `timestamp` in `/health` and in an error body is true UTC, read from the bridge host's clock.

To get true UTC from a returned time, subtract the server's offset from UTC; to ask for a range in true UTC, add the
offset to each bound. `server_time` can show the offset, but it is the time of the latest tick, so it lags the server
clock while that market is closed or quiet. Take the offset from it only when `server_time` advanced between two reads a
short time apart and its difference from a UTC clock is within a few seconds of a multiple of 15 minutes; otherwise keep
the last good offset. Some servers change their offset with daylight saving, so read it again when it may have changed.

### Concurrency

The MetaTrader5 Python module is not thread-safe, so the bridge takes one process-wide lock around every MT5 call:
requests reach MT5 one at a time, in any order. A long MT5 call (an order, for example) makes later requests,
`/health` included, wait. If MT5 hangs, `POST /restart` on the supervisor starts a fresh process.

### Versioning

The bridge version is in the `VERSION` file, `GET /health` reports it as `bridge_version`, and `CHANGELOG.md` lists
each release. Versions are semantic and describe the HTTP API: a MAJOR change breaks an endpoint or field, a MINOR
change adds one, a PATCH change fixes a defect. The running version is also in the console log: the bridge's start
line names it, and the supervisor's health-check line gives the version the bridge answered with.

### Supervisor Management API (port `SUPERVISOR_PORT`, default 18813)

Once running, visit **http://localhost:18813/docs** (the default port) for interactive Swagger UI.

| Method | Path | Description | Auth |
|--------|------|-------------|------|
| GET | `/status` | Supervisor + app process status | No |
| POST | `/restart` | Stop app, start fresh process, health-check | Yes |
| POST | `/shutdown` | Stop app and supervisor | Yes |

**`GET /status` response:**

```json
{
  "supervisor_pid": 1234,
  "supervisor_uptime_seconds": 3600.0,
  "app_pid": 5678,
  "app_status": "running",
  "app_uptime_seconds": 3595.0,
  "restart_count": 0,
  "last_restart_at": null,
  "last_error": ""
}
```

**`POST /restart` response (success):**

```json
{"status": "ok", "pid": 9012}
```

**`POST /restart` response (failure — supervisor stays alive):**

```json
{"status": "error", "error": "SyntaxError: invalid syntax (app.py, line 42)\n..."}
```

### MT5 Timeframe Constants

| Value | Timeframe |
|-------|-----------|
| 1 | M1 |
| 5 | M5 |
| 15 | M15 |
| 30 | M30 |
| 60 | H1 |
| 240 | H4 |
| 1440 | D1 |
| 10080 | W1 |
| 43200 | MN1 |

## Using with Cadlag

The Cadlag platform reaches this bridge through its MT5 broker adapter. Set the bridge URL and key in the
platform's `MT5_BRIDGE_URL` and `MT5_BRIDGE_API_KEY` environment variables. Any HTTP client works the same way:

```python
import httpx

client = httpx.Client(base_url="http://host.docker.internal:18812", headers={"X-API-Key": "your-key-here"})
print(client.get("/health").json())
print(client.get("/tick/EURUSD").json())
```

## Testing

### Stub tests (no terminal or running bridge needed)

`stub_tests/` replaces the MetaTrader5 module with a stand-in and checks that MT5 calls never overlap, that a
reconnect holds the lock, that `/health` reports the version, and that the account and symbol responses carry
`margin_mode`, `trade_calc_mode`, `trade_tick_value` and `trade_tick_size` (null when MT5 gives none). Run it from the
bridge folder:

```powershell
python -m pytest stub_tests
```

The suite in `tests/` runs against a live bridge (`pytest` with no path runs only that suite).

### From Windows (PowerShell)

The examples use the default ports; use your `BRIDGE_PORT` and `SUPERVISOR_PORT` if you changed them.

```powershell
# Health (no API key needed)
curl http://localhost:18812/health

# Account info
curl -H "X-API-Key: YOUR_KEY" http://localhost:18812/account

# Latest tick
curl -H "X-API-Key: YOUR_KEY" http://localhost:18812/tick/EURUSD

# OHLCV bars
curl -H "X-API-Key: YOUR_KEY" "http://localhost:18812/rates/EURUSD?timeframe=5&start_pos=0&count=10"

# Supervisor status (no API key needed)
curl http://localhost:18813/status

# Remote restart
curl -X POST -H "X-API-Key: YOUR_KEY" http://localhost:18813/restart

# Shutdown everything
curl -X POST -H "X-API-Key: YOUR_KEY" http://localhost:18813/shutdown
```

### From Docker container

```bash
# Inside a container
curl http://host.docker.internal:18812/health

# Remote restart from container (after modifying source files)
curl -X POST -H "X-API-Key: YOUR_KEY" http://host.docker.internal:18813/restart

# Check status
curl http://host.docker.internal:18813/status
```

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `MT5 initialize failed` | Ensure MT5 terminal is open and logged in. Check `.env` path and credentials. |
| `Connection refused` from container | Ensure bridge is running. Check Windows Firewall allows `BRIDGE_PORT` and `SUPERVISOR_PORT` (defaults 18812 and 18813). |
| `host.docker.internal` not resolving | Verify Docker Desktop is running. Check `extra_hosts` in `docker-compose.yml`. |
| `401 Invalid API key` | Check `X-API-Key` header matches `BRIDGE_API_KEY` in `.env`. |
| `502 symbol not found` | Symbol may require suffix (e.g., `EURUSD.a`). Check MT5 Market Watch. |
| Restart returns `{"status": "error"}` | Check the `error` field for stderr output. Fix the source file and retry `/restart`. |
| Can't identify process in Task Manager | Look for console title "MT5-Bridge-Supervisor" or process name `mt5-bridge-supervisor`. |
| App log history | Check `mt5-bridge.log` in the bridge folder for stdout from past app runs. |

## Scope

This bridge is a **development tool**. It intentionally excludes:
- gRPC / WebSocket streaming
- Async job queues / circuit breaker
- Wine / Linux-native MT5
- Production authentication
- Auto-reconnect health loops

## License

Apache License 2.0; see `LICENSE`.
