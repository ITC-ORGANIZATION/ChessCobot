# AGENT-INSTALL.md — Automated Setup, Run, and Test Guide for AI Agents

This document provides deterministic, copy-paste-ready instructions for AI coding agents to install dependencies with `uv`, verify the environment, run automated tests, and launch the Chess Cobot services in hardware-free (`--dry-run`) or kiosk mode.

---

## 1. Repository Layout

- `pyproject.toml` — Root `uv` project (`package = false`, Python `>=3.12`, mutually exclusive `cpu` / `cuda` PyTorch extras, `dev` group with `pytest`).
- `ChessRobot/` — Vision AI (`vision/`), camera (`camera/`), game state (`game/`), config (`config/`), REST API (`api/`), TCP client (`network/`), and entry point `ChessRobot/main.py` (`http://127.0.0.1:8000`).
- `ChessRobot/models/` — YOLO `.pt` weights tracked via Git LFS (`pieces.pt`, `corners.pt`, `hand.pt`).
- `middleware/` — Fairino FR5 JSON-lines TCP server (`middleware/robot_middleware.py`, port `8080`) and vendor SDK (`middleware/fairino/`).
- `web/` — Static HTML/CSS/JS kiosk frontend served directly by `ChessRobot/api/http_api.py` (no Node.js / npm build step).
- `tests/` — Root unit & integration test suite (no physical camera, robot, or Stockfish binary required).
- `scripts/` — Launcher scripts (`scripts/run.bat`, `scripts/run.sh`).
- `docs/` — Architecture, API spec (`docs/ui/05-api.md`), camera spec (`docs/ui/06-camera.md`), and task specs (`docs/specs/`).

---

## 2. Prerequisites Check

Run from the repository root:

```bash
uv --version          # Requires uv >= 0.5 (tested on 0.12+)
python3 --version     # Python 3.12+ (uv will auto-download 3.12 if missing)
git lfs version       # Required to fetch ChessRobot/models/*.pt
```

If `uv` is not installed:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

## 3. Install Dependencies with `uv`

Always run `uv sync` from the **repository root**.

### Option A — CPU / Headless / CI / Sandbox Agent (Default for Agents)

```bash
uv sync --extra cpu --dev
```

### Option B — NVIDIA GPU Kiosk (CUDA 13.0)

```bash
uv sync --extra cuda --dev
```

> **Note:** `cpu` and `cuda` are declared as conflicting extras in `pyproject.toml`. Never pass both `--extra cpu` and `--extra cuda` in the same command.

### Verify Model Weights (Git LFS)

```bash
ls -lh ChessRobot/models/pieces.pt \
       ChessRobot/models/corners.pt \
       ChessRobot/models/hand.pt
```

If files are tiny (~130 bytes LFS pointer text files), pull the actual binaries:

```bash
git lfs pull
```

---

## 4. Run Automated Tests

All tests mock hardware (camera, Fairino FR5 robot, Stockfish) and run in ~25 seconds.

> **Important:** Always pass `--no-sync` to `uv run` after `uv sync --extra cpu|cuda` so `uv` preserves your chosen PyTorch variant (`cpu` vs `cuda`) instead of re-syncing default PyPI `torch`.

### Using `unittest` (standard library)

```bash
PYTHONPATH=ChessRobot uv run --no-sync python -m unittest discover -s tests -v
```

### Using `pytest`

```bash
uv run --no-sync pytest -v
```

Expected result: all tests pass (`178 passed` / `OK`).

---

## 5. Run Services Locally (Hardware-Free `--dry-run`)

### 5.1 Start Robot Middleware (TCP `127.0.0.1:8080`)

```bash
cd middleware
uv run --no-sync --project .. python robot_middleware.py --dry-run
```

Quick TCP handshake verification (from another shell):

```bash
uv run --no-sync python - <<'PY'
import json, socket
s = socket.create_connection(("127.0.0.1", 8080), timeout=3)
f = s.makefile("r", encoding="utf-8")
print("greeting:", f.readline().strip())
s.sendall((json.dumps({"type": "ai_identify"}) + "\n").encode("utf-8"))
print("reply:", f.readline().strip())
s.close()
PY
```

### 5.2 Start ChessRobot AI + REST API + Static UI (HTTP `127.0.0.1:8000`)

Ensure `ChessRobot/config.yaml` points `engine.path_linux` (or `engine.path_windows`) to a valid Stockfish executable if you want full engine moves.

```bash
cd ChessRobot
uv run --no-sync --project .. python main.py
```

### 5.3 Smoke-Test HTTP Endpoints

```bash
curl -sf http://127.0.0.1:8000/api/v1/health
curl -sf http://127.0.0.1:8000/api/v1/status
curl -sf http://127.0.0.1:8000/api/v1/games/current
```

Web UI URL: `http://127.0.0.1:8000/`

---

## 6. Strict Engineering Invariants (Do Not Break)

When making changes to this repository, agents MUST preserve the following rules:

1. **Never edit `middleware/fairino/`** — vendor Fairino FR5 SDK.
2. **Never rewrite core chess vision reconciliation in `ChessRobot/vision/fen.py`** (`checkFEN`, `updateFEN`, `isMove`, `checkQueenKing`); only add non-invasive hooks if needed.
3. **Never alter robot kinematics/coordinates/speeds** in `middleware/robot_middleware.py` (`PHOME`, `CELL_LENGTH=40`, `SetSpeed(40)`, `convert_chessboard_to_robot`, `attack_async`, `move_async`, `castle_async`).
4. **Single camera capture rule** — one `VideoCapture`, one read loop, shared via `FramePublisher`.
5. **No frontend build toolchain** — `web/` must remain pure static HTML/CSS/JS using REST `/api/v1` (no WebSocket, no npm/Vite).
6. **Single difficulty (`hard`)** — do not reintroduce `easy`/`normal` UI options.
7. **Always run the full test suite** (`uv run --no-sync pytest -v`) after any code or path change.
