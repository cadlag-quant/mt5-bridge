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

echo [MT5 Bridge] Starting supervisor on port 18813...
.venv\Scripts\mt5-bridge-supervisor.exe supervisor.py
