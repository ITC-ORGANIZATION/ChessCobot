# Chess Cobot — Hệ thống Kiosk Cờ Vua Robot Fairino FR5

<p align="left">
  <a href="README.md">English</a> | <strong>Tiếng Việt</strong>
</p>

Hệ thống chơi cờ vua vật lý giữa người chơi (quân Trắng) và tay máy cộng tác **Fairino FR5** (quân Đen), tích hợp nhận diện bàn cờ/quân cờ bằng **YOLO**, tính nước đi bằng **Stockfish**, giao tiếp **REST API (`/api/v1`)**, và giao diện web kiosk thuần HTML/CSS/JS (không cần Node.js/npm).

> **Dành cho AI Coding Agent:** xem hướng dẫn cài đặt, chạy và test chuẩn hoá tại [AGENT-INSTALL.md](AGENT-INSTALL.md).

---

## Kiến trúc & Cấu trúc thư mục

```text
.
├── ChessRobot/                     # Tiến trình AI Vision + Stockfish + HTTP REST API (port 8000)
│   ├── main.py                     # Entry point chính (AI + REST API + phục vụ static web/)
│   ├── config.yaml                 # Cấu hình camera, Stockfish, model YOLO, vision, server
│   ├── api/
│   │   └── http_api.py             # RESTful API (/api/v1, RFC 7807) + static web UI
│   ├── camera/
│   │   ├── source.py               # Quản lý 1 luồng VideoCapture dùng chung cho UI + AI
│   │   ├── frame_publisher.py      # Chia sẻ frame raw/AI và stream MJPEG
│   │   └── video_recorder.py       # Ghi hình/dump frame để tune model (tắt mặc định)
│   ├── config/
│   │   └── loader.py               # Nạp & lưu cấu hình cross-platform (Windows/Linux)
│   ├── game/
│   │   └── state.py                # State machine ván cờ (idle -> calibrating -> play -> gameover)
│   ├── vision/
│   │   ├── corners.py              # Nhận diện 4 góc bàn cờ (YOLO)
│   │   ├── piece.py                # Nhận diện quân cờ (YOLO)
│   │   ├── hand.py                 # Nhận diện tay người chơi (YOLO)
│   │   ├── fen.py                  # Đối chiếu FEN & nhận diện nước đi hợp lệ
│   │   ├── scheduler.py            # Lập lịch chạy YOLO theo chuyển động & phase
│   │   └── render_fen.py           # Vẽ bàn cờ từ chuỗi FEN
│   ├── network/
│   │   ├── middleware_client.py    # Client TCP kết nối middleware (JSON-lines)
│   │   └── socket_client.py        # Tiện ích framing TCP
│   ├── core/                       # Mapping bàn cờ & xử lý khung hình (dùng bởi vision/fen.py)
│   ├── chess_utils/                # Tiện ích detector/visualizer (dùng bởi core/)
│   ├── models/                     # Trọng số YOLO (.pt, quản lý qua Git LFS)
│   │   ├── pieces.pt
│   │   ├── corners.pt
│   │   └── hand.pt
│   └── resources/                  # Ảnh bàn cờ & quân cờ PNG
├── middleware/                     # Tiến trình điều khiển tay máy Fairino FR5 (TCP port 8080)
│   ├── robot_middleware.py         # TCP server điều khiển FR5 (hỗ trợ --dry-run)
│   ├── fairino/                    # SDK chính hãng Fairino (KHÔNG chỉnh sửa)
│   ├── config.yaml                 # Cấu hình middleware
│   └── test_move_piece.py          # Script kiểm thử di chuyển quân rời
├── web/                            # Giao diện Web Kiosk (HTML/CSS/JS thuần, phục vụ tại :8000)
│   ├── index.html
│   ├── app.js
│   ├── styles.css
│   └── assets/
├── tests/                          # Bộ test tự động (178 test, không cần phần cứng)
├── scripts/
│   ├── run.bat                     # Script khởi chạy nhanh trên Windows
│   └── run.sh                      # Script khởi chạy nhanh trên Linux/macOS
├── docs/                           # Toàn bộ tài liệu thiết kế & kỹ thuật
│   ├── specs/                      # Spec triển khai 01..06 & IMPLEMENTATION.md
│   ├── ui/                         # Tài liệu thiết kế UI, API (05-api.md), Camera (06-camera.md)
│   ├── middleware/                 # Tổng quan kiến trúc robot middleware (EN/VI)
│   └── REVERSE_ENGINEERING_REPORT_VI.md
├── pyproject.toml                  # Cấu hình dependency quản lý bằng uv (extra cpu / cuda)
├── uv.lock                         # Lockfile dependency
├── .python-version                 # Python 3.12
├── .gitattributes                  # Cấu hình Git LFS cho ChessRobot/models/*.pt
├── README.md                       # Tài liệu mặc định (English)
└── AGENT-INSTALL.md                # Hướng dẫn cài đặt/chạy/test cho AI coding agent
```

---

## Yêu cầu hệ thống

- **Python** `>= 3.12`
- **[uv](https://docs.astral.sh/uv/)** (trình quản lý gói & môi trường ảo)
- **Git LFS** (để tải 3 file trọng số YOLO `.pt` trong `ChessRobot/models/`)
- **Stockfish** binary (cấu hình đường dẫn trong `ChessRobot/config.yaml` mục `engine`)
- **Fairino FR5 SDK** (`middleware/fairino/`) nếu chạy với tay máy thật (không cần khi dùng `--dry-run`)

---

## Cài đặt nhanh với `uv`

### 1. Clone repo kèm model weights (Git LFS)

```bash
git lfs install
git clone <YOUR_REPO_URL>
cd <REPO_DIR>
git lfs pull
```

Đảm bảo có đủ 3 file trọng số trong `ChessRobot/models/`:
- `pieces.pt` (nhận diện quân cờ)
- `corners.pt` (nhận diện 4 góc bàn cờ)
- `hand.pt` (nhận diện tay người chơi)

### 2. Cài đặt môi trường Python

- **Máy có GPU NVIDIA (CUDA 13.0 — khuyến nghị cho kiosk thật):**
  ```bash
  uv sync --extra cuda
  ```
- **Máy chỉ có CPU (phát triển / test / chạy trên laptop):**
  ```bash
  uv sync --extra cpu
  ```
- **Kèm công cụ test (`pytest`):**
  ```bash
  uv sync --extra cpu --dev
  ```

> **Lưu ý:** Sau khi `uv sync`, luôn thêm `--no-sync` khi gọi `uv run` để giữ đúng bản PyTorch (`cpu` hoặc `cuda`) đã chọn.

### 3. Cấu hình Stockfish & Camera

Mở [`ChessRobot/config.yaml`](ChessRobot/config.yaml) và cập nhật:
- `engine.path_windows` / `engine.path_linux`: đường dẫn tới file thực thi Stockfish trên máy.
- `camera.index_windows` / `camera.index_linux`: có thể chọn trực tiếp trên giao diện Home (hệ thống tự lưu lại vào `config.yaml`).

---

## Khởi chạy hệ thống

### Cách 1: Dùng script khởi chạy nhanh

- **Windows:**
  ```bat
  scripts\run.bat              :: chạy với robot FR5 thật
  scripts\run.bat --dry-run    :: chạy giả lập không cần robot
  ```
- **Linux / macOS:**
  ```bash
  chmod +x scripts/run.sh
  ./scripts/run.sh             # chạy với robot FR5 thật
  ./scripts/run.sh --dry-run   # chạy giả lập không cần robot
  ```

### Cách 2: Chạy thủ công 2 tiến trình (2 terminal)

**Terminal 1 — Middleware điều khiển robot (TCP `127.0.0.1:8080`):**
```bash
cd middleware
uv run --no-sync --project .. python robot_middleware.py --dry-run
# Bỏ --dry-run khi kết nối tay máy Fairino FR5 thật (192.168.58.2)
```

**Terminal 2 — AI Vision + REST API + Web UI (HTTP `http://127.0.0.1:8000`):**
```bash
cd ChessRobot
uv run --no-sync --project .. python main.py
```

Sau khi khởi chạy, mở trình duyệt tại: **http://127.0.0.1:8000/**

---

## Kiểm thử (Testing)

Bộ test tự động giả lập hoàn toàn phần cứng — **không cần camera, robot FR5 hay Stockfish**:

```bash
# Chạy bằng unittest (mặc định)
PYTHONPATH=ChessRobot uv run --no-sync python -m unittest discover -s tests -v

# Hoặc chạy bằng pytest (khi đã cài --dev)
uv run --no-sync pytest -v
```

---

## Kiểm tra nhanh API

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/status
curl http://127.0.0.1:8000/api/v1/games/current
```

---

## Tài liệu tham khảo

- [AGENT-INSTALL.md](AGENT-INSTALL.md) — Hướng dẫn cài đặt, chạy và kiểm thử dành riêng cho AI Agent
- [docs/specs/IMPLEMENTATION.md](docs/specs/IMPLEMENTATION.md) — Trạng thái triển khai & bản đồ file → task
- [docs/ui/05-api.md](docs/ui/05-api.md) — Đặc tả REST API (`/api/v1`), mã lỗi RFC 7807 & state machine
- [docs/ui/06-camera.md](docs/ui/06-camera.md) — Thiết kế luồng camera, MJPEG & ghi hình
- [docs/middleware/Robot_high_level_overview_vi.md](docs/middleware/Robot_high_level_overview_vi.md) — Tổng quan middleware điều khiển FR5
