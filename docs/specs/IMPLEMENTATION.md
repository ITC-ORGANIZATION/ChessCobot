# Trạng thái triển khai — specs 01…06

Tất cả task trong `specs/` đã được viết thành code và có test tự động. Máy hiện tại
không có webcam/FR5 thật nên phần cứng được giả lập trong test; middleware có `--dry-run`
để chạy không cần robot.

## File → task

| Task | File chính | Test |
|---|---|---|
| 01 camera + config | `ChessRobot/config_loader.py`, `ChessRobot/camera_source.py`, `ChessRobot/config.yaml` | `tests/test_config_loader.py`, `tests/test_camera_source.py` |
| 02 publisher + ghi hình | `ChessRobot/frame_publisher.py`, `ChessRobot/video_recorder.py` | `tests/test_frame_publisher.py`, `tests/test_video_recorder.py` |
| 03 state machine | `ChessRobot/game_state.py`, hook trong `ChessRobot/fen.py` | `tests/test_game_state.py`, `tests/test_fen_sync.py` |
| 04 REST API | `ChessRobot/http_api.py`, `ChessRobot/network/middleware_client.py` | `tests/test_http_api.py` |
| 05 middleware server | `middleware/2025_09_30_robotic_middleware.py` | `tests/test_middleware.py` |
| 06 UI wiring | `ui-v1/prototype/{index.html,app.js,styles.css}` | `tests/test_ui_contract.py` |
| Ghép nối | `ChessRobot/chessrobotAI.py` | import + API smoke |

Ngoài ra: `ChessRobot/piece.py` chỉ thêm hook `last_vis` (không đổi nhận diện),
`ChessRobot/network/socket_client.py` thêm framing `\n`.

## Chạy

```bash
# 1) Middleware (cửa sổ riêng)
cd middleware
python 2025_09_30_robotic_middleware.py            # robot thật
python 2025_09_30_robotic_middleware.py --dry-run  # không cần robot

# 2) AI + API + UI
cd ChessRobot
.venv\Scripts\python.exe chessrobotAI.py     # Windows
# python chessrobotAI.py                     # Linux/macOS
```

Mở <http://127.0.0.1:8000/>. Hoặc chạy `run.bat` ở thư mục gốc.

## Test tự động

```bash
cd ChessRobot
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kết quả hiện tại: **156 test, OK** (~16 s). Không cần camera, robot hay Stockfish.

## Kiểm thử tay nhanh (API)

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/status
curl http://127.0.0.1:8000/api/v1/games/current
curl -X POST http://127.0.0.1:8000/api/v1/games
curl -X POST http://127.0.0.1:8000/api/v1/games/current/actions \
     -H "Content-Type: application/json" -d "{\"action\":\"pause\"}"
curl -X POST http://127.0.0.1:8000/api/v1/robot/estop
curl "http://127.0.0.1:8000/api/v1/cameras/current/snapshot?view=ai" -o ai.jpg
```

Kiểm tra UI:

1. Home hiển thị trạng thái thật từ `/status` (dot Robot/Engine, camera MJPEG).
2. `BẮT ĐẦU` → `POST /games` → màn calibrating → play.
3. Khi `pending` xuất hiện, Pause và Đầu hàng bị disable, progress chạy.
4. Nút **Xem AI** đổi `raw` ↔ `ai` (640×480 + bbox).
5. Select camera liệt kê `Camera <id> · <width>×<height>`; đổi → `PUT /cameras/current`, lựa chọn được lưu vào `config.yaml`.
6. Nút **Tạm dừng / Bật** → `POST /cameras/current/actions {action:close|open}`. Chỉ dùng được ở Home (trong ván trả 409).
7. Tắt tiến trình AI → UI báo “Không kết nối được server” và tự thử lại.
8. Không còn panel `PROTOTYPE`/`data-demo`.

Kiểm thử middleware không cần robot:

```bash
python - <<'PY'
import socket, json
s = socket.create_connection(("127.0.0.1", 8080))
print(s.makefile().readline())                       # robot_identify
s.sendall((json.dumps({"type":"ai_identify"})+"\n").encode())
print(s.makefile().readline())                       # status ready
PY
```

## Ghi chú

- Chỉ một độ khó `hard` (Stockfish skill 20, `think_ms: 2000`).
- `castle` bị khoá mặc định; bật bằng `--allow-castle` (toạ độ còn thực nghiệm).
- Ghi hình mặc định tắt; bật `recording.enabled: true` hoặc dùng
  `POST /api/v1/recordings`.
- File cũ `chessrobotO.py`, `abcd/`, `calib_camera.py`, `test.py` không thuộc luồng mới;
  có thể xoá khi dọn repo.
- `software/` (Node cũ) không còn được dùng; `run.bat` đã bỏ bước chạy Node.

## Camera: chọn và bật/tạm dừng

- Danh sách lấy từ `GET /api/v1/cameras`; mỗi dòng có id, tên, độ phân giải thật và cờ
  `blank` (frame đầu tiên gần như đen — thường là OBS/NVIDIA virtual camera đang tắt).
  UI ghi “không có hình” và xếp các camera đó xuống cuối. Chọn từng dòng để xem feed và
  chọn đúng camera bàn cờ; trên Windows hiển thị `Camera 3 · 1920×1080`.
- `PUT /api/v1/cameras/current {id}` đổi camera và **lưu index vào `config.yaml`**
  để lần khởi động sau dùng đúng camera.
- `POST /api/v1/cameras/current/actions {"action":"close"}` tạm dừng (nhả thiết bị),
  `{"action":"open"}` bật lại. Bị chặn (409) khi đang trong ván/đang hiệu chuẩn.
- Khi bắt đầu ván mới, nếu camera đang tạm dừng thì AI tự mở lại trước khi hiệu chuẩn.
- **Load camera không treo**: mở/probe có timeout (`open_timeout_ms`, `probe_timeout_ms`,
  `probe_total_timeout_ms`); `GET /cameras` trả cache ngay + `probing: true`, probe chạy nền,
  UI poll 1 s/lần. `?refresh=1` buộc dò lại.
- **Thread-safe**: `read`/`switch`/`close` giữ lock khi chạm `VideoCapture`; pause không bị
  auto-reopen; `_describe` đọc tới 4 frame để bỏ qua frame warm-up bị rớt.

## Model chạy theo nhu cầu (không chạy liên tục)

- Home / Game over / Error: `idle_preview()` chỉ đọc camera + publish MJPEG, **không chạy YOLO**.
- Trong ván, `VisionScheduler` chỉ cho model chạy khi:
  - phase `READY`/`HUMAN_TURN` (người chơi có thể đi quân), tối đa `vision.detect_interval_ms` (4 Hz);
  - phase `ROBOT_MOVING` **sau khi** middleware báo `done` (để xác nhận nước robot).
- Không chạy model khi `ROBOT_THINKING`, `PAUSED`, `CALIBRATING`.
- Thêm **motion gate**: ảnh xám 640×480 ít thay đổi (`vision.motion_threshold`) thì bỏ qua
  inference; chỉ chạy heartbeat mỗi `vision.heartbeat_s` giây. Bàn cờ đứng yên gần như không tốn GPU.
- Hiệu chuẩn dò góc tối đa `vision.calibration_interval_ms` (2.5 Hz), không mỗi frame.
- `debug.show_windows: false` tắt các cửa sổ OpenCV; kiosk chỉ dùng web UI.
- `Piece.detectPieces` cache `last_pieces` + `detect_gen`; `getFEN` chỉ chạy **một lần** detect
  cho mỗi tick, ảnh “AI view” dùng lại kết quả đó (trước đây detect 2 lần/frame).
