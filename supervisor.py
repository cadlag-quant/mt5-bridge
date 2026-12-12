# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""MT5 Bridge Supervisor — manages the uvicorn app process with remote restart.

Runs a lightweight management API on a separate port and spawns the MT5 bridge
app as a child process.  Provides error-proof restart: if the new app fails to
start, the supervisor captures stderr and reports the failure while staying alive.
"""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from config import settings

# ── Logging ──

logging.basicConfig(
    level=getattr(logging, settings.bridge_log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("mt5_supervisor")

# ── Process identification ──

try:
    import setproctitle

    setproctitle.setproctitle("mt5-bridge-supervisor")
except ImportError:
    pass

if sys.platform == "win32":
    ctypes.windll.kernel32.SetConsoleTitleW("MT5-Bridge-Supervisor")  # type: ignore[union-attr]

# ── Constants ──

APP_DIR = Path(__file__).resolve().parent
LOG_FILE = APP_DIR / "mt5-bridge.log"
STDERR_BUFFER_LINES = 200

# ── Child process state ──


class _ChildState:
    """Mutable state tracking the managed child process."""

    def __init__(self) -> None:
        self.process: subprocess.Popen[bytes] | None = None
        self.status: str = "stopped"  # running | stopped | starting | failed | restarting
        self.started_at: datetime | None = None
        self.restart_count: int = 0
        self.last_restart_at: datetime | None = None
        self.last_error: str = ""
        self.stderr_buffer: deque[str] = deque(maxlen=STDERR_BUFFER_LINES)
        self.log_file_handle: object | None = None


child = _ChildState()
supervisor_started_at = datetime.now(timezone.utc)


# ── Child process management ──


def _ensure_named_exe(name: str) -> Path:
    """Copy python.exe to a named exe so Task Manager shows a recognisable name."""
    scripts_dir = Path(sys.executable).resolve().parent
    # Find the original python.exe (sys.executable may already be a renamed copy)
    python_exe = scripts_dir / "python.exe"
    if not python_exe.exists():
        # Fallback: use whatever executable we're running as
        return Path(sys.executable)
    target = scripts_dir / f"{name}.exe"
    if not target.exists() or target.stat().st_size != python_exe.stat().st_size:
        shutil.copy2(python_exe, target)
        logger.info("Created named executable: %s", target)
    return target


def _build_child_cmd() -> list[str]:
    exe = _ensure_named_exe("mt5-bridge")
    return [
        str(exe),
        "-m",
        "uvicorn",
        "app:app",
        "--host",
        settings.bridge_host,
        "--port",
        str(settings.bridge_port),
        "--log-level",
        settings.bridge_log_level.lower(),
    ]


def _open_log_file() -> object:
    return open(LOG_FILE, "a", encoding="utf-8")  # noqa: SIM115


def _start_child() -> None:
    """Spawn the uvicorn child process."""
    child.status = "starting"
    child.last_error = ""
    child.stderr_buffer.clear()

    log_fh = _open_log_file()
    child.log_file_handle = log_fh

    cmd = _build_child_cmd()
    logger.info("Starting child: %s", " ".join(cmd))

    child.process = subprocess.Popen(
        cmd,
        cwd=str(APP_DIR),
        stdout=log_fh,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
    )
    child.started_at = datetime.now(timezone.utc)

    # Stream child stderr to supervisor terminal + log file in real-time
    _start_stderr_forwarder()


def _stop_child(timeout: int | None = None) -> None:
    """Gracefully stop the child process; force-kill after timeout."""
    if child.process is None or child.process.poll() is not None:
        child.status = "stopped"
        return

    timeout = timeout or settings.supervisor_shutdown_timeout
    logger.info("Stopping child (PID %d), timeout=%ds", child.process.pid, timeout)

    # Send graceful termination signal
    if sys.platform == "win32":
        # CTRL_BREAK_EVENT works for processes in their own process group
        try:
            os.kill(child.process.pid, signal.CTRL_BREAK_EVENT)
        except OSError:
            child.process.terminate()
    else:
        child.process.terminate()

    try:
        child.process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        logger.warning("Child did not exit in %ds, force-killing", timeout)
        child.process.kill()
        child.process.wait(timeout=5)

    _drain_stderr()
    _close_log_file()
    child.status = "stopped"
    logger.info("Child stopped")


def _start_stderr_forwarder() -> None:
    """Spawn a daemon thread that reads child stderr line-by-line and forwards
    each line to: (1) the supervisor terminal, (2) the log file, and
    (3) the in-memory stderr buffer for error reporting."""
    proc = child.process
    if proc is None or proc.stderr is None:
        return

    pipe = proc.stderr

    def _forward() -> None:
        try:
            for raw_line in iter(pipe.readline, b""):
                line = raw_line.decode("utf-8", errors="replace").rstrip("\n\r")
                if not line:
                    continue
                # 1. Print to supervisor terminal (real-time visibility)
                sys.stderr.write(line + "\n")
                sys.stderr.flush()
                # 2. Append to log file
                fh = child.log_file_handle
                if fh:
                    try:
                        fh.write(line + "\n")  # type: ignore[union-attr]
                        fh.flush()  # type: ignore[union-attr]
                    except Exception:
                        pass
                # 3. Keep in stderr ring buffer
                child.stderr_buffer.append(line)
        except (OSError, ValueError):
            # Pipe closed — child exited
            pass

    t = threading.Thread(target=_forward, name="stderr-forwarder", daemon=True)
    t.start()


def _drain_stderr() -> None:
    """Read remaining stderr from child into the buffer."""
    if child.process and child.process.stderr:
        try:
            remaining = child.process.stderr.read()
            if remaining:
                for line in remaining.decode("utf-8", errors="replace").splitlines():
                    child.stderr_buffer.append(line)
        except Exception:
            pass


def _close_log_file() -> None:
    if child.log_file_handle:
        try:
            child.log_file_handle.close()  # type: ignore[union-attr]
        except Exception:
            pass
        child.log_file_handle = None


def _reported_version(resp: httpx.Response) -> str:
    """The bridge version a /health response reports, or "unknown" when it reports none."""
    try:
        return str(resp.json()["bridge_version"])
    except (ValueError, KeyError, TypeError):
        return "unknown"


def _check_health(retries: int | None = None, interval: float | None = None) -> bool:
    """Poll the child's /health endpoint until it responds or retries exhausted."""
    retries = retries or settings.supervisor_health_retries
    interval = interval or settings.supervisor_health_interval
    url = f"http://127.0.0.1:{settings.bridge_port}/health"

    for attempt in range(1, retries + 1):
        # Check if process died before we could health-check
        if child.process and child.process.poll() is not None:
            _drain_stderr()
            return False

        try:
            resp = httpx.get(url, timeout=5.0)
            if resp.status_code == 200:
                logger.info("Health check passed on attempt %d: bridge version %s", attempt, _reported_version(resp))
                return True
        except httpx.ConnectError:
            pass
        except Exception as e:
            logger.debug("Health check attempt %d error: %s", attempt, e)

        time.sleep(interval)

    return False


def _collect_stderr_text() -> str:
    _drain_stderr()
    return "\n".join(child.stderr_buffer) if child.stderr_buffer else ""


# ── Response models ──


class StatusResponse(BaseModel):
    supervisor_pid: int
    supervisor_uptime_seconds: float
    app_pid: int | None = None
    app_status: str
    app_uptime_seconds: float | None = None
    restart_count: int
    last_restart_at: str | None = None
    last_error: str = ""


class RestartResponse(BaseModel):
    status: str
    pid: int | None = None
    error: str = ""


class ShutdownResponse(BaseModel):
    status: str


# ── FastAPI app ──


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the child on supervisor startup; stop on shutdown."""
    _start_child()

    if not _check_health():
        stderr_text = _collect_stderr_text()
        child.status = "failed"
        child.last_error = stderr_text
        logger.error("Initial child startup failed: %s", stderr_text[:500])
    else:
        child.status = "running"

    yield

    _stop_child()


sup_app = FastAPI(
    title="MT5 Bridge Supervisor",
    description="Management API for the MT5 Bridge process",
    version="0.1.0",
    lifespan=lifespan,
)


# ── Auth middleware ──


@sup_app.middleware("http")
async def api_key_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Require API key on mutating endpoints; /status and /docs are open."""
    open_paths = {"/status", "/docs", "/redoc", "/openapi.json"}
    if settings.bridge_api_key and request.url.path not in open_paths:
        key = request.headers.get("X-API-Key", "")
        if key != settings.bridge_api_key:
            return JSONResponse(
                status_code=401,
                content={"error": "Invalid or missing API key"},
            )
    return await call_next(request)


# ── Endpoints ──


@sup_app.get("/status", response_model=StatusResponse)
async def status() -> StatusResponse:
    """Current status of the supervisor and managed app process."""
    now = datetime.now(timezone.utc)

    app_pid = None
    app_uptime = None
    current_status = child.status

    if child.process is not None:
        poll = child.process.poll()
        if poll is not None and current_status == "running":
            _drain_stderr()
            child.status = "failed"
            child.last_error = _collect_stderr_text() or f"Process exited with code {poll}"
            current_status = child.status
        elif poll is None:
            app_pid = child.process.pid
            if child.started_at:
                app_uptime = (now - child.started_at).total_seconds()

    return StatusResponse(
        supervisor_pid=os.getpid(),
        supervisor_uptime_seconds=(now - supervisor_started_at).total_seconds(),
        app_pid=app_pid,
        app_status=current_status,
        app_uptime_seconds=app_uptime,
        restart_count=child.restart_count,
        last_restart_at=child.last_restart_at.isoformat() if child.last_restart_at else None,
        last_error=child.last_error,
    )


@sup_app.post("/restart", response_model=RestartResponse)
async def restart() -> RestartResponse:
    """Stop the app, start a fresh process, and health-check it."""
    logger.info("Restart requested")
    child.status = "restarting"

    _stop_child()
    _start_child()
    child.restart_count += 1
    child.last_restart_at = datetime.now(timezone.utc)

    if _check_health():
        child.status = "running"
        pid = child.process.pid if child.process else None
        logger.info("Restart succeeded, new PID: %s", pid)
        return RestartResponse(status="ok", pid=pid)
    else:
        stderr_text = _collect_stderr_text()
        child.status = "failed"
        child.last_error = stderr_text
        logger.error("Restart failed: %s", stderr_text[:500])

        # Kill the failed child to free the port
        if child.process and child.process.poll() is None:
            child.process.kill()
            child.process.wait(timeout=5)
            _close_log_file()

        return RestartResponse(status="error", error=stderr_text)


@sup_app.post("/shutdown", response_model=ShutdownResponse)
async def shutdown() -> ShutdownResponse:
    """Gracefully stop the app and shut down the supervisor."""
    logger.info("Shutdown requested")
    _stop_child()

    # Schedule supervisor exit after response is sent
    import threading

    def _exit_soon() -> None:
        time.sleep(0.5)
        os._exit(0)

    threading.Thread(target=_exit_soon, daemon=True).start()
    return ShutdownResponse(status="ok")


# ── Main entry point ──

if __name__ == "__main__":
    uvicorn.run(
        "supervisor:sup_app",
        host=settings.bridge_host,
        port=settings.supervisor_port,
        log_level=settings.bridge_log_level.lower(),
    )
