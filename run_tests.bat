@echo off
REM MT5 Bridge Test Suite Runner
REM
REM Prerequisites:
REM   1. MT5 terminal running and logged in
REM   2. MT5 bridge running (startup.bat or supervisor.py)
REM   3. .env configured with BRIDGE_API_KEY
REM
REM Usage:
REM   run_tests.bat                          -- sweep tests (fast, default)
REM   run_tests.bat --full                   -- full test suite
REM   run_tests.bat tests/test_health.py     -- run specific test file
REM   run_tests.bat -k "market"              -- run tests matching keyword
REM   run_tests.bat --no-header -q           -- quiet mode

title MT5-Bridge-Tests
cd /d "%~dp0"

REM Activate virtual environment
if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) else (
    echo [ERROR] Virtual environment not found. Run: py -m venv .venv
    exit /b 1
)

REM Check if pytest is installed
python -m pytest --version >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing test dependencies...
    pip install pytest httpx python-dotenv
)

REM Check bridge is running
curl -s http://localhost:18812/health >nul 2>&1
if errorlevel 1 (
    echo [WARN] MT5 bridge not reachable on port 18812.
    echo [WARN] Start the bridge first: startup.bat
    echo.
)

REM Determine run mode: --full runs everything, default runs sweep only
set "RUN_MODE=sweep"
set "EXTRA_ARGS="

for %%A in (%*) do (
    if /i "%%A"=="--full" (
        set "RUN_MODE=full"
    ) else (
        if defined EXTRA_ARGS (
            set "EXTRA_ARGS=!EXTRA_ARGS! %%A"
        ) else (
            set "EXTRA_ARGS=%%A"
        )
    )
)

REM If user passed specific files or -k, run those directly (not sweep)
if defined EXTRA_ARGS (
    if "%RUN_MODE%"=="sweep" (
        REM User passed explicit args but not --full: run exactly what they asked
        echo ============================================
        echo   MT5 Bridge Tests (custom)
        echo ============================================
        echo.
        setlocal EnableDelayedExpansion
        python -m pytest !EXTRA_ARGS!
        endlocal
        goto :done
    )
)

if "%RUN_MODE%"=="full" (
    echo ============================================
    echo   MT5 Bridge Full Test Suite
    echo ============================================
    echo.
    if defined EXTRA_ARGS (
        setlocal EnableDelayedExpansion
        python -m pytest !EXTRA_ARGS!
        endlocal
    ) else (
        python -m pytest
    )
) else (
    echo ============================================
    echo   MT5 Bridge Sweep Tests (quick validation)
    echo ============================================
    echo.
    python -m pytest -m sweep
)

:done
echo.
echo ============================================
echo   Tests complete.
echo ============================================
