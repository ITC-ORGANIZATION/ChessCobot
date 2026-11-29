# Chess Cobot — Fairino FR5 Robotic Chess Kiosk

<p align="left">
  <strong>English</strong> | <a href="README.vi.md">Tiếng Việt</a>
</p>

A physical chess kiosk pitting a human player (White) against a **Fairino FR5** collaborative robot arm (Black). The system combines **YOLO** computer vision for board/piece/hand detection, **Stockfish** for move generation, a lightweight **REST API (`/api/v1`)**, and a zero-build static web kiosk UI (plain HTML/CSS/JS, no Node.js or npm required).

> **For AI Coding Agents:** See [AGENT-INSTALL.md](AGENT-INSTALL.md) for deterministic `uv` installation, `--dry-run` execution, test commands, and engineering invariants.

---

## Architecture & Repository Layout

```text
.
├── ChessRobot/                     # Vision AI + Stockfish + HTTP REST API (port 8000)
│   ├── main.py                     # Main entry point (AI + REST API + serves static web/)
│   ├── config.yaml                 # Camera, Stockfish, YOLO models, vision & server config
│   ├── api/
│   │   └── http_api.py             # RESTful API (/api/v1, RFC 7807) + static web UI
│   ├── camera/
│   │   ├── source.py               # Single shared VideoCapture stream for UI + AI
│   │   ├── frame_publisher.py      # Raw/AI frame sharing & MJPEG streaming
│   │   └── video_recorder.py       # Optional video/frame recorder (off by default)
│   ├── config/
│   │   └── loader.py               # Cross-platform config loader & persister (Windows/Linux)
│   ├── game/
│   │   └── state.py                # Game state machine (idle -> calibrating -> play -> gameover)
│   ├── vision/
│   │   ├── corners.py              # Board corner detector (YOLO)
│   │   ├── piece.py                # Piece detector (YOLO)
│   │   ├── hand.py                 # Human hand detector (YOLO)
│   │   ├── fen.py                  # FEN reconciliation & legal move detection
│   │   ├── scheduler.py            # Motion- and phase-aware YOLO inference scheduler
│   │   └── render_fen.py           # FEN-to-image board renderer
│   ├── network/
│   │   ├── middleware_client.py    # JSON-lines TCP client for robot middleware
│   │   └── socket_client.py        # Low-level TCP framing helper
│   ├── core/                       # Board mapping & frame processing (used by vision/fen.py)
│   ├── chess_utils/                # Detector/visualizer helpers (used by core/)
│   ├── models/                     # YOLO weights (.pt, tracked via Git LFS)
│   │   ├── pieces.pt
│   │   ├── corners.pt
│   │   └── hand.pt
│   └── resources/                  # Board & piece PNG assets
├── middleware/                     # Fairino FR5 robot controller (TCP server, port 8080)
│   ├── robot_middleware.py         # TCP server driving FR5 (supports --dry-run)
│   ├── fairino/                    # Official Fairino SDK (DO NOT MODIFY)
│   ├── config.yaml                 # Middleware configuration
│   └── test_move_piece.py          # Standalone piece motion test script
├── web/                            # Static Web Kiosk UI (plain HTML/CSS/JS, served at :8000)
│   ├── index.html
│   ├── app.js
│   ├── styles.css
│   └── assets/
├── tests/                          # Automated test suite (178 tests, no hardware required)
├── scripts/
│   ├── run.bat                     # Windows quick launcher
│   └── run.sh                      # Linux / macOS quick launcher
├── docs/                           # Design specs, architecture & technical reports
│   ├── specs/                      # Implementation specs 01..06 & IMPLEMENTATION.md
│   ├── ui/                         # UI design, REST API spec (05-api.md), Camera spec (06-camera.md)
│   ├── middleware/                 # Robot middleware high-level overview (EN/VI)
│   └── REVERSE_ENGINEERING_REPORT_VI.md
├── pyproject.toml                  # Root uv dependency config (cpu / cuda extras + dev group)
├── uv.lock                         # Locked dependency graph
├── .python-version                 # Python 3.12
├── .gitattributes                  # Git LFS rules for ChessRobot/models/*.pt
├── README.vi.md                    # Vietnamese README
└── AGENT-INSTALL.md                # Machine-readable install/run/test guide for AI agents
```

---

## Prerequisites

- **Python** `>= 3.12`
- **[uv](https://docs.astral.sh/uv/)** (Python package & virtual environment manager)
- **Git LFS** (to fetch the 3 YOLO `.pt` model weights in `ChessRobot/models/`)
- **Stockfish** binary (configure its path in `ChessRobot/config.yaml` under `engine`)
- **Fairino FR5 SDK** (`middleware/fairino/`) for physical robot operation (not needed with `--dry-run`)

---

## Quick Start with `uv`

### 1. Clone the repository & pull Git LFS model weights

```bash
git lfs install
git clone <YOUR_REPO_URL>
cd <REPO_DIR>
git lfs pull
```

Verify that all 3 active YOLO weights exist in `ChessRobot/models/`:
- `pieces.pt` (piece detection)
- `corners.pt` (board corner detection)
- `hand.pt` (human hand detection)

### 2. Install Python dependencies

- **NVIDIA GPU kiosk (CUDA 13.0 — recommended for production):**
  ```bash
  uv sync --extra cuda
  ```
- **CPU-only machine (development / testing / laptops):**
  ```bash
  uv sync --extra cpu
  ```
- **Include dev/test tools (`pytest`):**
  ```bash
  uv sync --extra cpu --dev
  ```

> **Note:** Always pass `--no-sync` to `uv run` afterwards so `uv` keeps your selected PyTorch variant (`cpu` vs `cuda`) instead of re-syncing default PyPI `torch`.

### 3. Configure Stockfish & Camera

Edit [`ChessRobot/config.yaml`](ChessRobot/config.yaml):
- `engine.path_windows` / `engine.path_linux`: path to your local Stockfish executable.
- `camera.index_windows` / `camera.index_linux`: can also be selected directly from the Home screen (automatically persisted to `config.yaml`).

---

## Running the System

### Option 1: Quick Launcher Scripts

- **Windows:**
  ```bat
  scripts\run.bat              :: physical Fairino FR5 robot
  scripts\run.bat --dry-run    :: simulated middleware (no robot required)
  ```
- **Linux / macOS:**
  ```bash
  chmod +x scripts/run.sh
  ./scripts/run.sh             # physical Fairino FR5 robot
  ./scripts/run.sh --dry-run   # simulated middleware (no robot required)
  ```

### Option 2: Run Manually in Two Terminals

**Terminal 1 — Robot Middleware (TCP `127.0.0.1:8080`):**
```bash
cd middleware
uv run --no-sync --project .. python robot_middleware.py --dry-run
# Omit --dry-run when connected to a real Fairino FR5 at 192.168.58.2
```

**Terminal 2 — AI Vision + REST API + Web UI (HTTP `http://127.0.0.1:8000`):**
```bash
cd ChessRobot
uv run --no-sync --project .. python main.py
```

Open your browser at **http://127.0.0.1:8000/**.

---

## Testing

The automated test suite mocks all hardware — **no camera, Fairino FR5 robot, or Stockfish binary is required**:

```bash
# Using standard library unittest
PYTHONPATH=ChessRobot uv run --no-sync python -m unittest discover -s tests -v

# Or using pytest (requires --dev)
uv run --no-sync pytest -v
```

---

## API Smoke Check

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/status
curl http://127.0.0.1:8000/api/v1/games/current
```

---

## Documentation

- [AGENT-INSTALL.md](AGENT-INSTALL.md) — Automated setup, run, and test guide for AI coding agents
- [docs/specs/IMPLEMENTATION.md](docs/specs/IMPLEMENTATION.md) — Implementation status & file-to-task map
- [docs/ui/05-api.md](docs/ui/05-api.md) — REST API specification (`/api/v1`), RFC 7807 errors & state machine
- [docs/ui/06-camera.md](docs/ui/06-camera.md) — Camera pipeline, MJPEG streaming & recording design
- [docs/middleware/Robot_high_level_overview_en.md](docs/middleware/Robot_high_level_overview_en.md) — Fairino FR5 middleware overview
