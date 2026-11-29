#!/usr/bin/env bash
# Chess Cobot — Kiosk launcher (Linux / macOS)
# Usage:
#   ./scripts/run.sh            # real Fairino FR5 robot
#   ./scripts/run.sh --dry-run  # without physical robot
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "[launcher] Starting middleware (127.0.0.1:8080)..."
(
  cd "$ROOT_DIR/middleware"
  uv run --no-sync --project "$ROOT_DIR" python robot_middleware.py "$@"
) &
MW_PID=$!

cleanup() {
  echo "[launcher] Stopping middleware (pid=$MW_PID)..."
  kill "$MW_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

sleep 1
echo "[launcher] Starting ChessRobot AI + API + UI (http://127.0.0.1:8000/)..."
cd "$ROOT_DIR/ChessRobot"
uv run --no-sync --project "$ROOT_DIR" python main.py
