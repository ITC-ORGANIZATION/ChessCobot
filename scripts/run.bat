@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
REM ============================================================
REM  Chess Cobot — Khoi dong kiosk (Windows)
REM  1) Middleware (TCP server 127.0.0.1:8080, dieu khien FR5)
REM  2) ChessRobot AI + REST API + UI (http://127.0.0.1:8000)
REM
REM  Dung --dry-run cho middleware de test khong can robot that:
REM    scripts\run.bat --dry-run
REM ============================================================

for %%I in ("%~dp0..") do set "WORK_DIR=%%~fI"
set "MW_ARGS=%*"

REM --- 1. Middleware (Python he thong co cai fairino, hoac uv khi --dry-run) ---
start "MIDDLEWARE" /D "%WORK_DIR%\middleware" cmd /k "python robot_middleware.py %MW_ARGS%"

REM --- 2. Backend AI + REST API + Web UI (uv venv tai thu muc goc) ---
start "CHESS AI + API" /D "%WORK_DIR%\ChessRobot" cmd /k "uv run --no-sync --project "%WORK_DIR%" python main.py"

echo.
echo   UI:  http://127.0.0.1:8000/
echo   API: http://127.0.0.1:8000/api/v1/health
echo.
exit /b 0
