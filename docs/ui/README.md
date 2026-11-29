# UI v2 — Chess Cobot

Bộ tài liệu **giao diện** cho game đấu cờ với tay máy Fairino FR5.

- **Ngày:** 21/11/2026
- **Trạng thái:** v2 — đã có prototype chạy được trong `prototype/`
- **Phạm vi:** UI (màu, component, màn hình, nội dung, kiosk) + thiết kế API & luồng camera
- **Không gồm:** middleware/robot (không đụng `middleware/fairino/`)

---

## 1. Bối cảnh (3 dòng)

Người chơi đi quân thật trên bàn; camera nhận diện; robot FR5 đi quân của nó.
Màn hình là sân khấu của trận đấu: bàn cờ, lượt, lịch sử, trạng thái robot.
UI chỉ hiển thị trạng thái và gửi intent — **không** giữ luật cờ, **không** tạo lệnh robot.

## 2. Bộ tài liệu

| # | File | Nội dung |
|---|---|---|
| 01 | [01-foundations.md](01-foundations.md) | Tone màu, palette, typography, spacing, motion, accessibility |
| 02 | [02-components.md](02-components.md) | Button, segmented, toggle, dialog, bàn cờ, move list, trạng thái |
| 03 | [03-screens.md](03-screens.md) | Bản đồ 11 màn, wireframe, spec từng pin |
| 04 | [04-content-and-kiosk.md](04-content-and-kiosk.md) | Copy tiếng Việt, lỗi, xác nhận, aria, hành vi kiosk |
| 05 | [05-api.md](05-api.md) | Thiết kế API HTTP + TCP (state, intent, lỗi, state machine) |
| 06 | [06-camera.md](06-camera.md) | Kế hoạch luồng camera: MJPEG, chọn camera, đấu vào UI |
| — | [prototype/](prototype/) | Bản chạy được: 11 màn, light/dark, quân PNG local |

Thứ tự đọc: **01 → 02 → 03 → 04**. API/camera: đọc **05 → 06** khi nối hệ thật.

> **Triển khai:** các task cắt sẵn để model khác thực hiện nằm trong thư mục
> [`../specs/`](../specs/) (đọc `specs/README.md` trước).

## 3. Quyết định UI đã chốt

| # | Quyết định |
|---|---|
| U1 | Theme sáng "FR5 White": nền trắng ngà, bàn cờ gỗ ấm, **một** màu nhấn cam FR5 `#E2661A` (chữ/nút dùng `#B8430F`) |
| U1b | Có thêm dark theme "FR5 Night"; mặc định vẫn là sáng, đổi trong Cài đặt |
| U2 | Web local, HTML/CSS/JS thuần, không framework, không npm |
| U3 | Polling `GET /state` 4 Hz — không WebSocket |
| U4 | UI chỉ vẽ FEN + gửi intent; không giữ `chess.js`, không gửi `{from,to}` |
| U5 | Người chơi đi quân thật; UI không có kéo-thả quân |
| U6 | Bàn cờ chỉ đổi sau khi vision xác nhận nước robot |
| U7 | Home là màn duy nhất trước ván; Settings là **drawer trái**, không có catalog/menu hub |
| U8 | Settings áp dụng ngay, chỉ cho ván sau |
| U9 | Operator panel ẩn (`Ctrl+Shift+O`), chỉ đọc + 3 hành động |
| U10 | E-Stop trên top bar (soft stop); khuyến nghị thêm nút vật lý |
| U11 | v1: người chơi cầm Trắng; không âm thanh, không animation quân |
| U12 | Frame chuẩn 1280×800, kiosk 16:9 |
| U13 | Gear Cài đặt ở góc trái dưới Home; Power ở topbar |
| U14 | Quân cờ dùng **PNG local** trong `ChessRobot/resources/pieces/` |
| U15 | Gợi ý nước đi (chấm ô hợp lệ) **mặc định tắt** |
| U16 | Home có **camera preview** + chọn thiết bị (prototype: `getUserMedia`) |
| U17 | Camera cũng hiện trong panel Play và màn Calibrating |
| U18 | Camera không tự xin quyền khi mở; bấm `BẬT CAMERA` mới xin |
| U19 | Home: bấm board card → **hoán đổi FLIP** với camera (420 ms); `Esc`/bấm lại để về |
| U20 | Đầu hàng là **footer row** cuối panel phải (không nằm ở status bar) |
| U21 | **Chỉ một độ khó: `Khó`** (bỏ Dễ/Vừa/Khó) |
| U22 | API theo **chuẩn RESTful** (`/api/v1/...`, RFC 7807, HATEOAS) — xem `05-api.md` |
| U23 | Một webcam vừa show UI vừa cho AI nhận diện (1 read loop, chia sẻ frame) — xem `06-camera.md` |
| U24 | Camera view: mặc định `raw` (1080p gốc), toggle sang `ai` (640×480 + overlay) |
| U25 | USB camera **cross-platform**: `CAP_DSHOW` (Win) / `CAP_V4L2` (Linux), MJPG 1080p, AI 640×480 |

**Signature:** "Turn corners" — 2 góc L cam ngoài bàn cờ, nằm về phía người đang đi.
Chi tiết ở [02-components.md](02-components.md) mục 8.2.

## 4. Cách đọc wireframe

- 11 frame: `H0`, `D1–D3`, `C1`, `P1–P2`, `Z1`, `G1`, `E1`, `O1`.
- Pin `①…⑧` đánh số trong từng frame; spec nằm cuối `03-screens.md`.
- `▓` = màu nhấn; `░` = overlay; `·` = ô trống. Quân cờ dùng PNG local.
- Wireframe là **mid-fi grayscale**: bàn cấu trúc, không bàn style.

## 5. Điều tài liệu này cố tình không làm

- Không mô tả `GameState`, HTTP endpoint, intent payload.
- Không mô tả middleware, robot SDK, hiệu chuẩn.
- Không có kế hoạch code, estimate, thứ tự triển khai.
- Không chọn framework hay thư viện.

Những phần đó nằm ngoài phạm vi UI và sẽ tách thành tài liệu riêng khi cần.

## 6. Việc còn treo (UI)

| # | Câu hỏi | Ảnh hưởng |
|---|---|---|
| Q1 | Có cần xem camera trực tiếp trong UI không (ngoài C1)? | thêm vùng ảnh / MJPEG |
| Q2 | Có cần chế độ toàn màn hình trên màn hình phụ? | bố cục 2 màn |
| Q3 | Có cần hiển thị đồng hồ hoặc số nước tối đa? | thanh trạng thái |
| Q4 | Ngôn ngữ: chỉ tiếng Việt, hay cần tiếng Anh? | file chuỗi |
| Q5 | Có cần màn "thống kê nhiều ván"? | thêm frame |
