@echo off
title MT5-Bridge-Supervisor
REM MT5 Bridge — One-click Windows launcher
REM Starts the supervisor, which starts the bridge. The bridge launches the MT5
REM terminal named by MT5_PATH in .env when it connects.

cd /d "%~dp0"

REM Copy python.exe to a named exe so Task Manager shows "mt5-bridge-supervisor"
if not exist ".venv\Scripts\mt5-bridge-supervisor.exe" (
    copy /Y ".venv\Scripts\python.exe" ".venv\Scripts\mt5-bridge-supervisor.exe" >nul
)

REM Read the supervisor port from the same settings the supervisor uses (environment, then .env, then 18813).
set "SUPERVISOR_PORT_IN_USE="
for /f "delims=" %%p in ('.venv\Scripts\python.exe -c "from config import settings; print(settings.supervisor_port)" 2^>nul') do set "SUPERVISOR_PORT_IN_USE=%%p"

if defined SUPERVISOR_PORT_IN_USE (
    echo [MT5 Bridge] Starting supervisor on port %SUPERVISOR_PORT_IN_USE%...
) else (
    echo [MT5 Bridge] Starting supervisor; its log gives the port and the bridge version...
)
.venv\Scripts\mt5-bridge-supervisor.exe supervisor.py
