@echo off
REM ============================================================
REM Nara Clipper - Startup Script
REM Automatically activates venv, starts Flask, and opens browser
REM ============================================================

echo.
echo ============================================================
echo    NARA CLIPPER - Starting...
echo ============================================================
echo.

REM Check if venv exists
if not exist "venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found!
    echo Please run: python -m venv venv
    pause
    exit /b 1
)

REM Activate virtual environment
call venv\Scripts\activate.bat

REM Open browser after short delay (async)
start /min cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:5000"

REM Start Flask server (blocking - keeps window open)
echo [INFO] Starting Flask server at http://127.0.0.1:5000
echo [INFO] Press Ctrl+C to stop...
echo.

python main.py
