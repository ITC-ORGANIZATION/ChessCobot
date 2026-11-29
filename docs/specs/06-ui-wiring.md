# Task 06 — Đấu UI prototype vào API thật

> Model thực hiện: đọc `ui-v1/prototype/README.md`, `ui-v1/05-api.md` §8, `ui-v1/06-camera.md`
> §6 trước khi làm. Đọc kỹ `ui-v1/prototype/app.js`.
> Phụ thuộc: Task 04 (HTTP API đã chạy).

## Mục tiêu

Bỏ dữ liệu giả (`PLIES`, state mock) trong prototype, nối vào API thật của task 04. Giữ
nguyên toàn bộ phần render/giao diện.

## Hiện trạng

- `app.js` dùng hằng `PLIES` (15 nước giả) + `state` nội bộ + `getUserMedia` cho camera.
- Không có bất kỳ `fetch` nào tới backend.

## Yêu cầu

### 6.1 Poll trạng thái

- Thêm `pollState()` chạy `setInterval` **250 ms** (4 Hz): `fetch('/api/v1/games/current')`.
- Map JSON từ API vào `state` nội bộ hiện có:
  - `screen`, `phase`, `fen`, `last_move`→`last`, `moves`→`history` (SAN), `captured`,
    `pending`, `result`, `error`, `devices`, `difficulty`.
- Khi `settings.hints` bật → poll `.../games/current?hints=1` để lấy `legal`; khi tắt → không.
- Xoá `PLIES`, `renderHomeBoard` dùng FEN từ API (mặc định vị trí khởi đầu) hoặc giữ board
  mini tĩnh.
- Giữ nguyên `render()`, `renderBoardInto`, `renderPanel` (chỉ đổi nguồn dữ liệu).

### 6.2 Gửi intent (thay các hàm action hiện có)

Thay thân các hàm `startGame/resumeGame/pauseGame/resign/rematch/goHome/quitApp/estop` bằng
`POST` tương ứng (xem `05-api.md` §8):

| Hàm UI | API |
|---|---|
| start | `POST /api/v1/games` |
| pause/resume/resign/rematch/home/quit | `POST /api/v1/games/current/actions` `{action:...}` |
| estop | `POST /api/v1/robot/estop` |

- Xử lý lỗi: nếu response `409/4xx` → đọc `code`/`title`/`hints` (RFC 7807), hiện toast/error.
- Xoá panel `PROTOTYPE` (các nút `[data-demo]`) — không còn chế độ demo giả.

### 6.3 Camera: nguồn `mjpeg` + toggle view

Theo `06-camera.md` §6:

- Thêm `settings.cameraSource` (`mjpeg` mặc định / `webcam` cho dev) và `settings.cameraView`
  (`raw` mặc định / `ai`).
- `mjpeg`: dùng `<img>` thay `<video>`:
  `img.src = '/api/v1/cameras/current/stream?view=' + view`; ẩn empty state khi stream chạy.
- Toggle "Xem AI"/"Xem gốc": đổi `view`, set lại `img.src` (không gọi lại server).
- Chọn camera: `GET /api/v1/cameras` đổ select; chọn → `PUT /api/v1/cameras/current {id}`.
- `webcam`: giữ nguyên `getUserMedia` (dành cho dev/test trên file://).

### 6.4 Empty/error state

- Khi `fetch` lỗi mạng (API chưa chạy) → hiện trạng thái "Không kết nối được server" trong
  card camera + topbar dot, không crash, vẫn retry.
- Khi `state.error` ≠ null → hiện overlay error theo `title`/`hints` (đã có sẵn `#overlayError`).

## Ràng buộc

- **Không** thêm thư viện cờ vào JS; **không** gửi `{from,to}`.
- Giữ nguyên CSS/layout; chỉ sửa logic nguồn dữ liệu + vài phần tử camera.
- Vẫn chạy được mở trực tiếp `file://` ở chế độ `webcam` + mock? → **Không bắt buộc**: sau
  task này prototype chủ yếu chạy qua `http://127.0.0.1:8000`.

## Tiêu chí nghiệm thu

1. Mở `http://127.0.0.1:8000/` khi API đang chạy → Home hiển thị trạng thái thật từ `/status`.
2. Bấm BẮT ĐẦU → qua calibrating → play; bàn cờ hiện FEN từ API, đổi theo `pollState`.
3. Khi API gửi `pending` (robot đang đi) → UI hiện progress, disable Pause/Đầu hàng.
4. Camera card hiện MJPEG `raw`; bấm "Xem AI" → đổi sang `ai` (640 + overlay).
5. Chọn camera khác trong select → API nhận `PUT /cameras/current`, hình đổi.
6. Tắt API → UI hiện "không kết nối server", không crash, retry tự động.
7. Không còn nút/panel demo giả (`PROTOTYPE`).
