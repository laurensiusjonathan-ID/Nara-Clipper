@echo off
setlocal enabledelayedexpansion
REM ============================================================
REM Nara Clipper - LITE MODE (API/Local Whisper)
REM No GPU required
REM ============================================================

echo.
echo ============================================================
echo    NARA CLIPPER - LITE MODE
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

REM Check if base dependencies are installed
python -c "import flask; import cv2" 2>nul
if %ERRORLEVEL% neq 0 (
    echo.
    echo [WARNING] Base dependencies not installed.
    echo.
    choice /C YN /M "Install base dependencies now?"
    if !ERRORLEVEL! equ 1 (
        echo.
        echo [INFO] Installing base dependencies...
        pip install -r requirements/base.txt
        echo.
    )
)

REM Check transcription options
set HAS_WHISPER=0
set HAS_OPENAI_KEY=0

python -c "import whisper" 2>nul
if %ERRORLEVEL% equ 0 set HAS_WHISPER=1

python -c "import os; exit(0 if os.getenv('OPENAI_API_KEY') else 1)" 2>nul
if %ERRORLEVEL% equ 0 set HAS_OPENAI_KEY=1

if !HAS_WHISPER! equ 0 if !HAS_OPENAI_KEY! equ 0 (
    echo.
    echo [WARNING] No transcription method available!
    echo.
    echo Options:
    echo   1. Install local Whisper (openai-whisper) - ~1GB download, uses CPU
    echo   2. Set OPENAI_API_KEY in .env file - uses cloud API
    echo.
    choice /C 12S /M "Choose option (1=Install Whisper, 2=Skip for now)"
    if !ERRORLEVEL! equ 1 (
        echo.
        echo [INFO] Installing openai-whisper...
        pip install openai-whisper
        echo.
        echo [INFO] Installation complete!
    )
    if !ERRORLEVEL! equ 2 (
        echo.
        echo [INFO] Please set OPENAI_API_KEY in .env file and restart.
        pause
        exit /b 1
    )
)

REM Check MediaPipe (optional)
python -c "import mediapipe" 2>nul
if %ERRORLEVEL% neq 0 (
    echo.
    echo [INFO] MediaPipe not installed. Installing for better face detection...
    pip install mediapipe
)

REM Open browser after short delay (async)
start /min cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:5000"

REM Start Flask server
echo.
echo [INFO] Starting Flask server at http://127.0.0.1:5000
echo [INFO] Mode: LITE
echo [INFO] Press Ctrl+C to stop...
echo.

python app_lite.py

REM Keep window open if there's an error
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Application exited with error code %ERRORLEVEL%
    pause
)
