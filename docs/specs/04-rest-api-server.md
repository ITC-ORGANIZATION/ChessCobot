# Task 04 — REST HTTP API server

> Model thực hiện: đọc `ui-v1/05-api.md` (toàn bộ) và `ui-v1/06-camera.md` §4 trước khi làm.
> Phụ thuộc: Task 01 (camera), 02 (FramePublisher + recorder), 03 (GameState).

## Mục tiêu

Tạo HTTP server **RESTful** trong tiến trình AI, phục vụ UI + API + camera, theo đúng
`ui-v1/05-api.md`. Không dùng framework (chỉ `http.server` + router tay), **không WebSocket**.

## Yêu cầu

### 4.1 Module `ChessRobot/http_api.py`

Dùng `http.server.ThreadingHTTPServer` + `BaseHTTPRequestHandler`, chạy ở **thread daemon**
(server chính vẫn là asyncio loop của AI). Router nhỏ: `(method, path_pattern) -> handler`.

Serve tĩnh: `GET /` → `ui-v1/prototype/index.html`, các file `styles.css`, `app.js`,
`assets/**` từ `ui-v1/prototype/`.

### 4.2 Danh sách endpoint (đầy đủ — theo `05-api.md` §3)

| Method + Path | Hành vi |
|---|---|
| `GET /api/v1/health` | `{status:"ok", uptime_s}` |
| `GET /api/v1/status` | devices + camera (schema §4.5) |
| `GET /api/v1/games/current` | `GameState.snapshot()` + `_links`; `?hints=1` → kèm `legal` |
| `POST /api/v1/games` | start game → `201` + `Location` + body |
| `GET /api/v1/games/{id}` | `404` nếu không tồn tại (v1: chỉ lưu game hiện tại) |
| `DELETE /api/v1/games/current` | huỷ ván → `204` |
| `POST /api/v1/games/current/actions` | body `{action}` → `GameState.apply_intent` |
| `GET /api/v1/cameras` | probe `0..3` bằng `VideoCapture(i).isOpened()` |
| `GET /api/v1/cameras/current` | camera đang dùng |
| `PUT /api/v1/cameras/current` | body `{id}` → đổi camera + báo recalibrate |
| `GET /api/v1/cameras/current/stream?view=raw\|ai` | MJPEG từ `FramePublisher` |
| `GET /api/v1/cameras/current/snapshot?view=raw\|ai` | 1 JPEG |
| `GET /api/v1/robot` | trạng thái robot/middleware (đọc từ middleware hoặc biến cache) |
| `POST /api/v1/robot/estop` | gửi `estop` tới middleware → `202` |
| `GET /api/v1/config` | config đọc-only (schema §4.6) |
| `PATCH /api/v1/config` | sửa `dry_run`, `hints` |

Thêm resource **recordings** (task 02):

| Method + Path | Hành vi |
|---|---|
| `POST /api/v1/recordings` | `VideoRecorder.start()` → `201` + đường dẫn |
| `DELETE /api/v1/recordings/current` | `VideoRecorder.stop()` → `200` + đường dẫn file |
| `GET /api/v1/recordings/current` | trạng thái `{recording, output_dir}` |

### 4.3 Chi tiết bắt buộc

- **MJPEG** (`§4` của `06-camera.md`): header `multipart/x-mixed-replace; boundary=frame`,
  `Cache-Control: no-store`; chỉ gửi khi bytes khác frame trước; sleep `1/fps`; bắt
  `BrokenPipeError/ConnectionResetError`.
- **Lỗi RFC 7807**: trả `application/problem+json` `{type,title,status,code,detail,hints}`.
  Bảng code ↔ HTTP ở `05-api.md` §6. JSON sai → `400`; action sai pha → `409`; camera id
  không khả dụng → `422`; robot offline → `503`.
- **CORS**: không cần (UI cùng origin). Nếu UI mở từ IP khác thì thêm `Access-Control-Allow-Origin: *`
  chỉ cho `GET`.
- `Content-Type: application/json` cho mọi phản hồi JSON; `_links` theo §4.1.
- `POST /games/current/actions` action không hợp lệ → `400`; hợp lệ nhưng sai pha → `409`.
- `estop` phải **idempotent** và không bao giờ lỗi do phase.

### 4.4 Khởi động server

Trong `chessrobotAI.py main()`: tạo `GameState`, `FramePublisher`, `VideoRecorder`, khởi động
HTTP server ở thread daemon trên `server.host:server.port` (đọc config), rồi chạy asyncio
loop như cũ. In ra console: `HTTP API listening on http://<host>:<port>`.

## Ràng buộc

- Không thêm dependency (không FastAPI/Flask/aiohttp).
- Mọi access vào `GameState`/`FramePublisher`/`VideoRecorder` phải qua lock của chúng.
- Không ghi log ra file.

## Tiêu chí nghiệm thu

Chạy AI (file video), rồi kiểm tra bằng `curl`:

1. `curl http://127.0.0.1:8000/api/v1/health` → `200 {"status":"ok",...}`.
2. `curl http://127.0.0.1:8000/api/v1/games/current` → JSON đủ key, `_links` đúng.
3. `curl -X POST .../games/current/actions -d '{"action":"pause"}'` khi ở `MENU` → `409`
   body RFC 7807 có `code: ILLEGAL_STATE`.
4. `curl -X POST .../games -d '{}'` → `201` + `Location`.
5. `curl http://127.0.0.1:8000/api/v1/cameras/current/snapshot?view=ai` → ảnh JPEG; mở được.
6. Mở `http://127.0.0.1:8000/` trong trình duyệt → ra UI prototype.
7. Mở `.../stream?view=raw` trong `<img>` → chạy MJPEG mượt, không busy-loop CPU.
8. `POST /recordings` → tạo thư mục ghi hình; `DELETE` → file `video.mp4` hợp lệ.
