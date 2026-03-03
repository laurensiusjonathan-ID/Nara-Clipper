@echo off
setlocal enabledelayedexpansion
REM ============================================================
REM Nara Clipper - FULL MODE (GPU)
REM Requires: CUDA GPU, Whisper local, YOLO
REM ============================================================

echo.
echo ============================================================
echo    NARA CLIPPER - FULL MODE (GPU)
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

set "VENV_PYTHON=%~dp0venv\Scripts\python.exe"
if not exist "%VENV_PYTHON%" (
    echo [ERROR] venv python not found: %VENV_PYTHON%
    pause
    exit /b 1
)

REM Check if dependencies are installed
"%VENV_PYTHON%" -c "import whisper; import ultralytics" 2>nul
if %ERRORLEVEL% neq 0 (
    echo.
    echo [WARNING] Full mode dependencies not installed.
    echo.
    choice /C YN /M "Install dependencies now (requires ~3GB download)?"
    if !ERRORLEVEL! equ 1 (
        echo.
        echo [INFO] Installing base dependencies...
        "%VENV_PYTHON%" -m pip install -r requirements/base.txt
        echo.
        echo [INFO] Installing full mode dependencies...
        "%VENV_PYTHON%" -m pip install -r requirements/full.txt
        echo.
        echo [INFO] Installation complete!
        echo.
    ) else (
        echo [INFO] Skipping installation. App may not work correctly.
    )
)

REM Open browser after short delay (async)
start /min cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:5000"

REM Start Flask server (blocking - keeps window open)
echo [INFO] Starting Flask server at http://127.0.0.1:5000
echo [INFO] Mode: FULL (GPU-accelerated)
echo [INFO] Press Ctrl+C to stop...
echo.

"%VENV_PYTHON%" app_full.py

REM Keep window open if there's an error
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Application exited with error code %ERRORLEVEL%
    pause
)
