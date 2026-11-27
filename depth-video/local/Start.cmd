@echo off
setlocal
cd /d "%~dp0"
curl.exe -fsI --max-time 1 "http://127.0.0.1:18757/" >nul 2>&1
if not errorlevel 1 (
  start "" "http://127.0.0.1:18757/"
  exit /b
)
if not defined DEPTH_PYTHON for /d %%D in ("D:\app\ComfyUI*") do if exist "%%~fD\ComfyUI-aki-v2\ComfyUI-aki-v2\python\python.exe" set "DEPTH_PYTHON=%%~fD\ComfyUI-aki-v2\ComfyUI-aki-v2\python\python.exe"
if not exist "%DEPTH_PYTHON%" set "DEPTH_PYTHON=%USERPROFILE%\Documents\ComfyUI\.venv\Scripts\python.exe"
if not exist "%DEPTH_PYTHON%" set "DEPTH_PYTHON=python"
if not exist "models\video-depth-anything-small.pth" call Get-model.cmd
if not exist "models\video-depth-anything-small.pth" exit /b 1
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
"%DEPTH_PYTHON%" server.py --open
if errorlevel 1 (
  echo Could not start Depth Video Studio. See README.md for requirements.
  pause
)
