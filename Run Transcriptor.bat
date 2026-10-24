@echo off
rem ============================================================
rem  Double-click to start Transcriptor from the source folder.
rem  (Most people should use the .exe from the Releases page.)
rem ============================================================
cd /d "%~dp0"
title Transcriptor
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"

python -c "import PySide6, faster_whisper" >nul 2>nul
if errorlevel 1 (
    echo Installing the required packages, one moment...
    python -m pip install -r requirements.txt
    if errorlevel 1 goto :failed
)

where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw -m transcriptor %*
    goto :eof
)

python -m transcriptor %*
if errorlevel 1 goto :failed
goto :eof

:failed
echo.
echo Transcriptor could not start. Make sure Python 3.10 or newer is installed
echo and on your PATH, then try:  pip install -r requirements.txt
pause
