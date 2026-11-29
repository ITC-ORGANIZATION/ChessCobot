# 05 — Thiết kế API (RESTful, đã đồng bộ)

> Bổ sung cho `ui-v1/`. Thiết kế **toàn bộ API theo chuẩn RESTful**, thống nhất
> mọi giao tiếp: **UI ↔ AI** (HTTP) và **AI ↔ middleware** (TCP JSON-lines).
>
> Đã chốt: **chỉ một độ khó — `hard`** (bỏ easy/normal/hard).

---

## 1. Kiến trúc

```
┌─────────────────────────────┐   GET /api/v1/games/current (4 Hz)   ┐
│  Trình duyệt (UI tĩnh)      │   POST /api/v1/.../actions           │
│  http://127.0.0.1:8000      │ ◄────────────────────────────────────┤
└─────────────────────────────┘   GET /api/v1/cameras/current/stream │
                                                                    ▼
                                     ┌───────────────────────────────────┐
                                     │ TIẾN TRÌNH AI (ChessRobot/)        │
                                     │ camera + vision + Stockfish + FEN  │
                                     │ REST HTTP server (:8000)           │
                                     └─────────────────┬─────────────────┘
                                                       │ TCP JSON-lines 127.0.0.1:8080
                                                       ▼
                                     ┌───────────────────────────────────┐
                                     │ MIDDLEWARE — robot FR5 192.168.58.2│
                                     └───────────────────────────────────┘
```

| Thành phần | Vai trò | Địa chỉ |
|---|---|---|
| AI HTTP server | REST API + UI + camera | `0.0.0.0:8000` |
| Middleware TCP server | nhận lệnh từ AI | `127.0.0.1:8080` |
| Robot FR5 | middleware điều khiển | `192.168.58.2` |

Nguyên tắc không đổi: UI **stateless**, poll trạng thái, chỉ gửi **intent/action**,
không bao giờ gửi `{from,to}`; AI là nguồn sự thật duy nhất.

---

## 2. Quy ước chung (RESTful)

- **Base URL:** `http://127.0.0.1:8000`
- **Versioning:** mọi endpoint nằm dưới `/api/v1`.
- **Media type:** request/response là `application/json`; lỗi là `application/problem+json` (RFC 7807).
- **Auth:** không (máy triển lãm, mạng nội bộ). Ghi chú để mở sau nếu cần.
- **Tài nguyên (resource):** `games`, `cameras`, `robot`, `config`, `health`.
- **HTTP verb đúng nghĩa:**
  - `GET` đọc, `POST` tạo/hành động, `PUT/PATCH` cập nhật, `DELETE` xoá.
- **Idempotent:** `PUT`, `DELETE`, `GET` là idempotent; các action `pause/resume` cũng nên
  idempotent (gửi lại khi đã pause thì trả 200, không lỗi).
- **HATEOAS:** mỗi response tài nguyên kèm `_links` để UI biết bước tiếp theo (xem §3).

### 2.1 Mã trạng thái HTTP

| Mã | Ý nghĩa | Ví dụ |
|---|---|---|
| `200 OK` | GET thành công / action đã áp dụng | pause thành công |
| `201 Created` | tạo tài nguyên mới | start game |
| `202 Accepted` | nhận lệnh, xử lý bất đồng bộ | estop, đổi camera |
| `204 No Content` | xoá thành công, không có body | huỷ ván |
| `400 Bad Request` | JSON sai / action không tồn tại | body thiếu trường |
| `404 Not Found` | tài nguyên không tồn tại | game id không có |
| `409 Conflict` | action sai pha hiện tại | pause khi `ROBOT_MOVING` |
| `422 Unprocessable Entity` | dữ liệu hợp lệ về cú pháp nhưng sai ngữ nghĩa | camera id không khả dụng |
| `500 Internal Server Error` | lỗi nội bộ | Stockfish crash |
| `503 Service Unavailable` | thiết bị/tiến trình con không sẵn sàng | robot/middleware offline |

### 2.2 Lỗi (RFC 7807)

Mọi lỗi trả cùng một cấu trúc:

```json
{
  "type": "https://chesscobot.local/errors/illegal-state",
  "title": "Thao tác không hợp lệ",
  "status": 409,
  "code": "ILLEGAL_STATE",
  "detail": "Không thể tạm dừng khi robot đang di chuyển",
  "hints": ["Chờ robot đi xong rồi tạm dừng."]
}
```

`code` là enum ổn định để UI phân nhánh; `hints` là các dòng gợi ý tiếng Việt; `detail`
chỉ hiện ở chế độ `?debug=1`.

---

## 3. Tài nguyên & endpoints

### 3.1 Health / status

| Method + Path | Mô tả | Trả về |
|---|---|---|
| `GET /api/v1/health` | liveness (không phụ thuộc thiết bị) | `200 {status:"ok", uptime_s}` |
| `GET /api/v1/status` | trạng thái thiết bị đầy đủ | `200` (xem §4.5) |

### 3.2 Games

| Method + Path | Mô tả | Trả về |
|---|---|---|
| `GET /api/v1/games/current` | **trạng thái ván hiện tại** (poll 4 Hz) | `200` (xem §4.1) |
| `GET /api/v1/games/current?hints=1` | kèm danh sách nước hợp lệ `legal` | `200` |
| `POST /api/v1/games` | **bắt đầu ván mới** (từ Home) | `201` + `Location` |
| `GET /api/v1/games/{id}` | chi tiết một ván (kể cả đã kết thúc) | `200` / `404` |
| `DELETE /api/v1/games/current` | huỷ ván hiện tại, về Home | `204` |
| `POST /api/v1/games/current/actions` | hành động trong ván (xem §3.3) | `200`/`202`/`409` |

### 3.3 Hành động trong ván

`POST /api/v1/games/current/actions` — body `{ "action": "<tên>" }`.

| `action` | Ý nghĩa | Kết quả |
|---|---|---|
| `pause` | tạm dừng | `200` (idempotent) |
| `resume` | tiếp tục | `200` (idempotent) |
| `resign` | đầu hàng ván hiện tại | `200` → phase `GAME_OVER` |
| `rematch` | chơi ván mới | `201` + `Location` (như `POST /games`) |
| `home` | về Home | `200` |
| `quit` | thoát game (kiosk) | `200` |

Phản hồi mẫu:

```json
{ "ok": true, "phase": "PAUSED", "_links": { "self": "/api/v1/games/current" } }
```

### 3.4 Camera

| Method + Path | Mô tả | Trả về |
|---|---|---|
| `GET /api/v1/cameras` | danh sách camera khả dụng (id, tên, độ phân giải) | `200` (xem §4.3) |
| `GET /api/v1/cameras/current` | camera đang dùng (kèm `paused`) | `200` |
| `PUT /api/v1/cameras/current` | chọn camera `{ "id": 1 }` (lưu vào config) | `200`/`202`/`409`/`422` |
| `POST /api/v1/cameras/current/actions` | `{ "action": "open" \| "close" }` — bật/tạm dừng camera | `200`/`409` |
| `GET /api/v1/cameras/current/stream?view=raw` | MJPEG — **ảnh gốc** (mặc định) | stream |
| `GET /api/v1/cameras/current/stream?view=ai` | MJPEG — **ảnh AI đang xử lý** (640×480 + overlay) | stream |
| `GET /api/v1/cameras/current/snapshot?view=raw` | một ảnh JPEG | `image/jpeg` |

`view` ∈ `raw` (mặc định) | `ai`. UI đổi view = đổi `src` của `<img>`, không cần lưu server.
`open`/`close` chỉ hợp lệ khi không ở trong ván (MENU/GAME_OVER/ERROR), nếu không trả `409
ILLEGAL_STATE`. `close` giữ nguyên lựa chọn camera và không auto-reopen; `open` mở lại đúng
index đã chọn.

### 3.5 Robot

| Method + Path | Mô tả | Trả về |
|---|---|---|
| `GET /api/v1/robot` | trạng thái robot + middleware | `200` (xem §4.4) |
| `POST /api/v1/robot/estop` | dừng khẩn cấp (dedicated, an toàn) | `202` |

### 3.6 Config

| Method + Path | Mô tả | Trả về |
|---|---|---|
| `GET /api/v1/config` | cấu hình hiện hành (đọc) | `200` (xem §4.6) |
| `PATCH /api/v1/config` | sửa `dry_run`, `hints` (operator) | `200` |

---

## 4. Schema

### 4.1 Game state — `GET /api/v1/games/current`

```json
{
  "schema": 1,
  "id": "game-00012",
  "screen": "play",
  "phase": "ROBOT_MOVING",
  "turn": "robot",
  "number": 1,
  "difficulty": "hard",

  "players": {
    "human": "Bạn",   "human_color": "white",
    "robot": "FR5",   "robot_color": "black"
  },

  "fen": "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
  "last_move": { "from": "f1", "to": "b5", "san": "Bb5" },
  "moves": ["e4", "e5", "Nf3", "Nc6", "Bb5"],
  "captured": { "human": [], "robot": [] },

  "legal": null,
  "check": false,

  "pending": { "from": "g8", "to": "f6", "progress": 0.42, "eta_ms": 1300 },

  "result": null,
  "error": null,

  "_links": {
    "self": { "href": "/api/v1/games/current" },
    "actions": { "href": "/api/v1/games/current/actions" },
    "cameras": { "href": "/api/v1/cameras" },
    "robot": { "href": "/api/v1/robot" }
  }
}
```

| Trường | Kiểu | Mô tả |
|---|---|---|
| `screen` | enum | `home/calibrating/play/gameover/error` |
| `phase` | enum | `MENU/CALIBRATING/READY/HUMAN_TURN/ROBOT_THINKING/ROBOT_MOVING/PAUSED/GAME_OVER/ERROR` |
| `turn` | `human\|robot\|null` | ai đang tới lượt |
| `difficulty` | `"hard"` | **cố định** — bỏ easy/normal |
| `fen` | str | FEN hiện tại để vẽ bàn cờ |
| `last_move` | obj\|null | ô đi trước để highlight |
| `moves` | str[] | lịch sử SAN |
| `captured` | obj | quân đã ăn theo màu |
| `legal` | str[]\|null | UCI hợp lệ, **chỉ khi** `?hints=1`, nếu không `null` |
| `pending` | obj\|null | nước robot đang chạy; bàn cờ chưa đổi |
| `result` | obj\|null | `{winner, reason, moves}` |
| `error` | obj\|null | RFC 7807 khi lỗi |

Quy tắc: AI chỉ đổi `fen`/`last_move` sau khi **vision xác nhận** nước robot; `pending ≠ null`
⇒ UI giữ bàn cờ, disable Pause/Đầu hàng.

### 4.2 `POST /api/v1/games`

Body: `{}` (không cần difficulty — luôn `hard`). Trả `201` + `Location: /api/v1/games/game-00013`
và body `{ "id": "game-00013", "phase": "CALIBRATING" }`.

### 4.3 `GET /api/v1/cameras`

```json
{
  "cameras": [
    { "id": 0, "name": "Camera 0", "available": true, "width": 1920, "height": 1080, "fps": 30.0 },
    { "id": 1, "name": "Camera 1", "available": true, "width": 1280, "height": 720, "fps": 30.0, "blank": false }
  ],
  "selected": 1,
  "state": "live",
  "probing": false,
  "_links": { "current": { "href": "/api/v1/cameras/current" } }
}
```

`GET /cameras` **không block**: lần đầu trả list đã cache (có thể rỗng) + `probing: true`,
đồng thời chạy probe nền; UI poll lại mỗi 1 s khi `probing` còn true. `?refresh=1` buộc
probe lại. Giới hạn thời gian nằm trong `camera.open_timeout_ms`, `read_timeout_ms`,
`probe_timeout_ms`, `probe_total_timeout_ms`.

`name` lấy từ sysfs trên Linux; trên Windows OpenCV không cung cấp tên nên UI hiển thị
`Camera <id> · <width>×<height>` để phân biệt. `blank: true` = frame đầu tiên gần như đen
hoàn toàn (thường là OBS/NVIDIA virtual camera đang tắt); UI ghi thêm “không có hình” và
xếp sau các camera thật. Chọn camera được lưu lại vào `config.yaml`
(`camera.index_windows` / `camera.index_linux`).

### 4.4 `GET /api/v1/robot`

```json
{
  "connected": true,
  "ip": "192.168.58.2",
  "speed": 40,
  "state": "idle",
  "middleware": { "connected": true, "address": "127.0.0.1:8080" },
  "dry_run": false
}
```

### 4.5 `GET /api/v1/status`

```json
{
  "ok": true,
  "uptime_s": 841,
  "version": "1.0.0",
  "devices": { "camera": true, "engine": true, "robot": true },
  "camera": {
    "state": "live",
    "paused": false,
    "selected": 1,
    "name": "Camera 1",
    "width": 1920,
    "height": 1080,
    "fps": 15,
    "view": "raw",
    "views": ["raw", "ai"],
    "native": "1920x1080",
    "ai": "640x480"
  }
}
```

### 4.6 `GET /api/v1/config`

```json
{
  "difficulty": "hard",
  "hints": false,
  "dry_run": false,
  "think_time_ms": 2000,
  "camera": {
    "backend": "auto",
    "index_windows": 1,
    "index_linux": 0,
    "native": { "width": 1920, "height": 1080 },
    "ai": { "width": 640, "height": 480 },
    "fps": 30,
    "fourcc": "MJPG",
    "stream_width": 1280
  }
}
```

`think_time_ms` = thời gian Stockfish suy nghĩ (chỉnh trong `config.yaml`, UI chỉ đọc).
Camera cross-platform: `backend` = `auto` (Windows→`CAP_DSHOW`, Linux→`CAP_V4L2`), index riêng
theo OS; chi tiết ở `06-camera.md` §3.

---

## 5. State machine (không đổi, chỉ 1 độ khó)

```
        POST /games (start)
   HOME ──► CALIBRATING ──► READY ──► HUMAN_TURN ──► ROBOT_THINKING ──► ROBOT_MOVING
                                    ▲                                            │
                                    └───────────── (xác nhận vision) ◄──────────┘
                                    ──► GAME_OVER (nếu hết ván) ──► HOME / rematch
```

| phase | Pause | Đầu hàng | Ghi chú |
|---|---|---|---|
| `MENU` | — | — | Home |
| `CALIBRATING` | — | — | 0→4 góc |
| `READY`/`HUMAN_TURN`/`ROBOT_THINKING` | ✓ | ✓ | |
| `ROBOT_MOVING` | ✗ | ✗ | `pending` |
| `PAUSED` | — | ✓ | overlay |
| `GAME_OVER`/`ERROR` | — | — | |

`ROBOT_MOVING` chỉ kết thúc khi **middleware báo `done` AND vision xác nhận** FEN khớp.

---

## 6. Mã lỗi (enum `code`)

| `code` | HTTP | Title |
|---|---|---|
| `ROBOT_OFFLINE` | 503 | Không kết nối được robot |
| `MIDDLEWARE_OFFLINE` | 503 | Không kết nối middleware |
| `CAMERA_MISSING` | 503 | Không thấy camera |
| `ENGINE_FAILED` | 500 | Stockfish không chạy |
| `VISION_UNSTABLE` | 409 | Vision không xác nhận được nước đi |
| `ILLEGAL_STATE` | 409 | Thao tác không hợp lệ |
| `CALIBRATION_TIMEOUT` | 408 | Không tìm thấy 4 góc |
| `CAMERA_UNAVAILABLE` | 422 | Camera id không khả dụng |
| `NOT_FOUND` | 404 | Không có route / file |
| `GAME_NOT_FOUND` | 404 | Không tìm thấy ván |
| `INVALID_REQUEST` | 400 | Body/JSON không hợp lệ |
| `INVALID_ACTION` | 400 | Action không tồn tại |
| `RECORDER_UNAVAILABLE` | 503 | Ghi hình chưa sẵn sàng |
| `NOT_RECORDING` | 409 | Chưa bật ghi hình |
| `ROBOT_BUSY` | 409 | Robot đang chạy lệnh khác (middleware) |

---

## 6b. Ghi hình (data tuning model)

| Method + Path | Hành vi |
|---|---|
| `GET /api/v1/recordings/current` | `{recording, output_dir, video, frames, dropped}` |
| `POST /api/v1/recordings` | bắt đầu ghi → `201 {recording:true, output_dir}`; body tuỳ chọn `{output_dir,width,height,fps,codec}` |
| `DELETE /api/v1/recordings/current` | dừng ghi → `200 {recording:false, video}`; chưa ghi → `409 NOT_RECORDING` |

Thư mục: `data/recordings/YYYYmmdd_HHMMSS/` gồm `video.mp4` + `meta.json`, tuỳ chọn
`frames/frame_%06d.jpg` khi `recording.dump_frames: true`. `recording.enabled: true` trong
`config.yaml` sẽ tự bật ghi khi tiến trình AI khởi động.

---

## 7. Giao thức AI ↔ Middleware (TCP JSON-lines)

Giữ nguyên như bản trước, framing `\n` + `readline()`. Middleware là **server**.

```jsonc
// AI → middleware
{ "type": "ai_identify", "ai_id": "chess_vision_ai" }
{ "type": "move", "goal_id": "g12", "move": { "type": "move", "from": "g8", "to": "f6",
    "from_piece": "black_knight", "to_piece": null, "notation": "Nf6", "results_in_check": false } }
{ "type": "fen", "fen": "..." }        // middleware bỏ qua im lặng
{ "type": "estop" }
{ "type": "config", "dry_run": true, "allow_castle": false }   // chỉ khi robot đang rảnh

// middleware → AI (ngay sau khi kết nối và sau ai_identify)
{ "type": "robot_identify", "robot_id": "chess_robot_middleware", "dry_run": false, "allow_castle": false }
{ "type": "status", "state": "ready" }
{ "type": "status", "goal_id": "g12", "state": "moving", "progress": 0.42 }
{ "type": "status", "goal_id": "g12", "state": "done" }
{ "type": "status", "state": "done", "stopped": true }         // phản hồi estop
{ "type": "error", "goal_id": "g12", "code": "ROBOT_FAULT", "message": "..." }
{ "type": "error", "code": "ROBOT_BUSY", "message": "Robot đang thực hiện nước khác" }
```

`castle` chỉ được dispatch khi middleware chạy với `--allow-castle`; nếu không sẽ trả
`{"type":"error","code":"CASTLE_DISABLED"}`. Nếu chạy `--dry-run`, middleware không gọi
Fairino mà vẫn phát `status`/`progress` để test UI.

---

## 8. Mapping bản nháp cũ → RESTful (để nối nhanh)

| Bản nháp cũ (v0) | RESTful mới |
|---|---|
| `GET /state` | `GET /api/v1/games/current` |
| `POST /intent {intent:start}` | `POST /api/v1/games` |
| `POST /intent {intent:pause/resume/...}` | `POST /api/v1/games/current/actions` |
| `GET /api/cameras` | `GET /api/v1/cameras` |
| `POST /api/camera/select` | `PUT /api/v1/cameras/current` |
| `GET /api/camera` | `GET /api/v1/cameras/current/stream?view=raw\|ai` |
| `POST /intent {intent:estop}` | `POST /api/v1/robot/estop` |

UI giữ nguyên render; chỉ đổi URL + đọc `error` theo cấu trúc RFC 7807.

---

## 9. Cấu trúc code đề xuất (AI)

```python
# game_state.py — nguồn sự thật (threading.Lock)
# frame_publisher.py — frame mới nhất cho camera (xem 06)
# http_api.py — ThreadingHTTPServer, dispatch theo method + path (một router nhỏ)
# router.py — bảng route: (method, path_pattern) -> handler
```

Không cần framework; `http.server` + router tay đủ cho ~15 route. Tránh thêm dependency.

---

## 10. Câu hỏi mở

| # | Câu hỏi | Quyết định |
|---|---|---|
| Q-A1 | Port HTTP | `8000` ✅ (đã chốt) |
| Q-A2 | Camera index lưu đâu | `config.yaml → camera.index` ✅ |
| Q-A3 | Độ khó | **chỉ `hard`** ✅ — `think_time_ms` chỉnh trong config |
| Q-A4 | `hints` (legal) lấy thế nào | query `?hints=1` trên `/games/current`; không lưu server |
| Q-A5 | `quit` vs `estop` tách nhau? | `quit` = thoát UI; `estop` = dừng robot, endpoint riêng `/robot/estop` |
