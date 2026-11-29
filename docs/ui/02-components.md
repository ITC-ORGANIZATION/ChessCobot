# 02 — Components

Thư viện component dùng lại trong 12 màn. Kích thước tính bằng px ở frame 1280×800.
Token màu lấy từ [01-foundations.md](01-foundations.md).

## 1. Danh mục

| Component | Dùng ở | Ghi chú |
|---|---|---|
| Button | tất cả | 3 biến thể: primary, secondary, danger |
| Icon button | top bar, dialog | 44×44, luôn có `aria-label` |
| Segmented | M1, M2 | chọn 1 trong 3 |
| Toggle | M2, O1 | 56×32 |
| Card / Panel | H0–P1, O1 | nền `--surface-1`, viền 1 px |
| Home board | H0 | board hero 8×8, dùng PNG local |
| Corner button | H0 | gear/power 52×52 ở góc dưới |
| Settings drawer | D1–D3 | trượt từ trái, 420 px |
| Camera view | H0, C1, P1 | `<video>` + select + empty state |
| Dialog | Z1, G1, E1 | overlay 72% |
| Status dot | H0, D2, P1 | 8 px + nhãn chữ |
| Board | P1, P2 | lưới 8×8 + 3 lớp highlight |
| Move list | P1 | 2 cột, tự cuộn |
| Captured row | P1 | glyph + số lượng |
| Progress bar | P2 | 4 px, không animation |
| Inline alert | E1, C1 | icon + tiêu đề + danh sách |
| Pin (tài liệu) | wireframe | không xuất hiện trong sản phẩm |

## 2. Button

| Biến thể | Nền | Chữ | Viền | Cao | Dùng cho |
|---|---|---|---|---|---|
| Primary | `--accent-strong` | trắng | không | 56 (menu 64) | hành động chính, tối đa 1/màn |
| Secondary | trong | `--text-1` | `--border-strong` | 48 | hành động phụ |
| Danger | `--danger` | trắng | không | 48 | E-Stop, thoát |
| Danger outline | trong | `--danger` | `--danger` | 48 | xác nhận nguy hiểm trong dialog |

- Radius 10 px, padding ngang 24, font 16/24 semibold.
- Trạng thái: default, hover (+6% sáng), active (tối 6%), focus ring 2 px, disabled 0.45.
- Không đổi kích thước khi hover; không dùng icon-only cho primary.

## 3. Segmented

- Container `--surface-2`, radius 10, padding 4.
- Ô 96×56 (M1) hoặc 80×48 (O1); ô chọn nền `--accent-soft`, chữ `--accent-strong`, viền 1 px `--accent`.
- Chỉ chọn 1; bàn phím: mũi tên trái/phải di chuyển, Enter chọn.
- Không dùng segmented cho hơn 4 lựa chọn.

## 4. Toggle

- Kích thước 56×32, knob 24, radius 999.
- Bật: nền `--accent`, knob trắng. Tắt: nền `--surface-3`, knob `--text-2`.
- Nhãn nằm bên trái, cách 16 px; nhãn là vùng bấm (click cả row).
- Không dùng toggle cho hành động tức thời (dùng button).

## 5. Card / Panel

- Nền `--surface-1`, viền `--border`, radius 14, padding 24.
- Không shadow (trừ dialog).
- Tiêu đề card: H2 24/32; nội dung cách tiêu đề 16 px.
- Panel phải màn chơi rộng 360 px, tự cuộn; header và footer dính (sticky).

## 6. Dialog

- Overlay `--overlay`; dialog 480–560 px, radius 14, padding 24.
- Shadow `--shadow-dialog`.
- Nút xếp dọc, nút chính trên cùng; gap 12.
- `Esc` đóng nếu không phải dialog bắt buộc (confirm xóa/đầu hàng vẫn đóng được = hủy).
- Focus trap; focus vào nút đầu tiên.

## 7. Status dot

- 8 px, radius 999.
- Màu: `--success` (OK), `--danger` (lỗi), `--text-3` (chưa biết).
- **Luôn** đi kèm nhãn chữ; không dùng dot một mình để truyền đạt trạng thái.

## 8. Board

```
┌──────────────────────────────┐
│  toạ độ trên/dưới (a–h)      │  ← 12/16, --board-coord
│  ┌────────────────────────┐  │
│  │ 8×8 ô                  │  │  ← light/dark
│  │  + lớp highlight       │  │
│  └────────────────────────┘  │
│  toạ độ trái/phải (1–8)      │
└──────────────────────────────┘
```

- Kích thước: `min(78vh, calc(100vw - 460px))`, luôn vuông.
- Viền ngoài 4 px `--board-edge`.
- 3 lớp highlight, thứ tự vẽ: last move → legal dots → check.
- Quân: `<img>` PNG local, rộng 84% ô, `object-fit: contain`; không animate.
- Ô hợp lệ: chấm 8 px giữa ô (quân ăn được: vòng 10 px) — **mặc định tắt**.
- Không hiển thị toạ độ nếu bàn cờ < 480 px.

### 8.1 Quân cờ — assets local

- Nguồn: `ChessRobot/resources/pieces/*.png` — 12 file, 286×286 RGBA.
- Board: `ChessRobot/resources/board.png` — 720×720.
- Prototype copy: `ui-v1/prototype/assets/pieces/` + `assets/board.png`.
- Không dùng Unicode/emoji cho quân cờ.

| Quân | File | Quân | File |
|---|---|---|---|
| P | `white-pawn.png` | p | `black-pawn.png` |
| N | `white-knight.png` | n | `black-knight.png` |
| B | `white-bishop.png` | b | `black-bishop.png` |
| R | `white-rook.png` | r | `black-rook.png` |
| Q | `white-queen.png` | q | `black-queen.png` |
| K | `white-king.png` | k | `black-king.png` |

- Trắng = nét rỗng, Đen = khối đặc; **không** đổi màu bằng CSS (filter/invert sẽ phá chi tiết).
- Quân đã ăn: `<img>` 22 px trên chip `--board-light` để đen vẫn thấy trên dark theme.

### 8.2 Turn corners — signature

Ý tưởng: **hai góc chữ L bên ngoài bàn cờ, nằm về phía người đang đi**.

```
Lượt của bạn                    Lượt của robot

┌──────────────┐               ╭┄            ┄╮
│              │               ┌──────────────┐
│   8 × 8      │               │              │
│              │               │   8 × 8      │
└──────────────┘               │              │
 ⌞            ⌟                └──────────────┘
```

| Thuộc tính | Giá trị |
|---|---|
| Kích thước | mỗi góc L 56×56, stroke 4, radius 2 |
| Vị trí | ngoài viền bàn 10 px, cùng phía người đi |
| Màu | `--accent` (light và dark) |
| Chuyển lượt | fade out/in 180 ms; `prefers-reduced-motion` → tức thời |
| Bắt buộc kèm | nhãn chữ "LƯỢT CỦA BẠN" / "LƯỢT ROBOT" |

Vì sao:

- Khán giả đứng cách 3–5 m thấy ngay lượt ai mà không cần đọc chữ.
- Bắt chước vật đánh dấu đặt cạnh bàn cờ thật — đúng chất "bàn cờ", không phải dashboard.
- Cho màu cam một nhiệm vụ cụ thể, thay vì rải khắp màn hình.

Không làm:

- Không dùng góc L để báo chiếu hết / thắng.
- Không nhấp nháy, không trượt vòng quanh bàn.
- Không bỏ nhãn chữ: góc L là dấu phụ, không phải tín hiệu duy nhất.

## 9. Move list

- 2 cột: Trắng | Đen; số nước ở cột trái ngoài cùng.
- Row 36 px, mono 14/20, `font-variant-numeric: tabular-nums`.
- Nước mới nhất tự cuộn vào vùng nhìn; không nhấp nháy.
- Quá 200 nước: cuộn; không cắt bớt dữ liệu.

## 10. Captured row

- Nhãn "Bạn" / "FR5" + chuỗi glyph 24 px.
- Sắp xếp giảm dần theo giá trị quân (Q, R, B, N, P).
- Kèm chênh lệch chất (+2, −1) nếu khác 0.

## 11. Progress bar

- Cao 4 px, radius 999, nền `--surface-3`, phần chạy `--accent`.
- Không animation; cập nhật theo state.
- Chỉ dùng cho `ROBOT_MOVING`; `ROBOT_THINKING` không có progress.

## 12. Inline alert

```
⚠  TIÊU ĐỀ LỖI
   · dòng nguyên nhân 1
   · dòng nguyên nhân 2
   [ Thử lại ]  [ Thoát ]
```

- Icon 24, tiêu đề H2 24/32, danh sách 16/24.
- Tối đa 3 gạch đầu dòng; chi tiết kỹ thuật ở dòng mono 12/16, chỉ khi debug.

## 13. Pin (chỉ tài liệu)

- 20 px, accent, đặt ở góc trên-trái vùng được chú thích.
- Không dùng trong sản phẩm; không dùng màu khác.

## 14. Ma trận trạng thái

| Component | Default | Hover | Active | Focus | Disabled | Loading |
|---|---|---|---|---|---|---|
| Button | ✓ | ✓ | ✓ | ✓ | ✓ | chữ "Đang…" + giữ kích thước |
| Icon button | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| Segmented | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| Toggle | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| Card | ✓ | — | — | — | — | — |
| Dialog | ✓ | — | — | ✓ | — | — |
| Board | ✓ | — | — | ✓ (ô) | — | — |

## 15. Settings drawer

- Cố định cạnh trái, rộng **420 px** (max 92vw), cao full màn.
- Trượt vào 180 ms; scrim `--overlay` bên phải; đóng bằng ✕, `Esc`, hoặc click scrim.
- Header "Cài đặt" 24/32 + close 44×44.
- 3 tab: Cài đặt / Thiết bị / Hướng dẫn; tab active `--accent-soft` + viền `--accent`.
- Body cuộn; footer "Áp dụng ngay · ván đang chơi không đổi".
- Chỉ mở từ **gear ở góc trái dưới H0**; không nằm trong catalog/menu.
- Segmented trong drawer dùng nút 64×48 để label không xuống dòng.
- Focus trap khi mở; `aria-hidden` khi đóng.

Không dùng drawer để gửi lệnh robot hoặc sửa IP/tốc độ.

## 16. Camera view

Dùng ở Home (lớn), Calibrating (4:3), Play (thumbnail 320×150).

```
┌────────────────────────────────────┐
│ CAMERA                  [Chọn ▾]  │  ← header 15/22 + select 170×40
│ ┌────────────────────────────────┐ │
│ │                                │ │  ← stage 16:9 (hoặc 150 px trong panel)
│ │        <video> hoặc            │ │
│ │        empty state             │ │
│ └────────────────────────────────┘ │
│ ● Đang nhận hình          24 FPS   │  ← footer 12 px
└────────────────────────────────────┘
```

| Trạng thái | Hiển thị |
|---|---|
| `off` | empty state + nút `BẬT CAMERA`; dot xám |
| `starting` | "Đang bật…" |
| `live` | video; dot xanh; FPS cập nhật 1 s |
| `error` | "Chưa cấp quyền camera" / "Không tìm thấy camera"; dot đỏ |

Quy tắc:

- `<video autoplay muted playsinline>`; `object-fit: cover`; nền `#0B0D10`.
- Select liệt kê `videoinput`; trước khi cấp quyền có thể rỗng → hiện "Bấm BẬT CAMERA".
- Đổi select → `getUserMedia({ deviceId: { exact } })`; lưu `cameraId` vào settings.
- `devicechange` → làm mới danh sách.
- Không mirror (camera overhead, không phải selfie).
- Không vẽ camera vào canvas bàn cờ; luôn là `<video>` riêng.
- Camera chỉ là preview; **không** thay thế pipeline vision của AI.
- Prototype: webcam qua `getUserMedia`; production: feed MJPEG/WebRTC từ pipeline — dùng cùng component.

## 17. Home card swap

Hai card ở cột phải Home: **camera** (lớn) và **board** (160 px).

| Trạng thái | Camera | Board |
|---|---|---|
| Mặc định | chiếm cả 2 cột, stage 16:9 | 160 px, cột 1 |
| Focus board | 160 px, cao bằng cột trạng thái | cả 2 cột, board `min(46vh, 460px)` |

Quy tắc:

- Board card là `role="button"`, `tabindex="0"`; Enter/Space hoặc click để đổi.
- Hoán đổi bằng FLIP, **chỉ bay phần nhìn thấy**: bàn cờ (giữ vuông, scale đều) và khung camera 16:9; shell card tạm trong suốt trong lúc bay, status card giữ nguyên.
- Không scale chữ/trạng thái camera trong lúc bay (tránh chữ phóng to); chúng hiện lại sau 420 ms.
- Chạy trên compositor: `will-change: transform` + `backface-visibility: hidden` trước khi bay; easing `cubic-bezier(.22,1,.36,1)`, 420 ms.
- Bấm liên tiếp: huỷ frame/timeout cũ rồi đo lại từ vị trí hiện tại (không giật).
- `prefers-reduced-motion` → đổi tức thì, không animate.
- `Esc` khi đang focus board → quay lại camera.
- Icon ⤢ chỉ hiện khi hover board card; focus mode hiện header "BÀN CỜ / Nhấn để quay lại camera".
- Không đổi state ván chơi, không gọi API.

## 18. Resign row

Footer cuối panel phải màn chơi.

```
──────────────────────────────
        ⚑  Đầu hàng
──────────────────────────────
```

- Cao 44 px, full width; đường kẻ 1 px phía trên (`inset box-shadow`).
- Chữ thường 13/18, `--text-2`; icon cờ 15 px.
- Hover: chữ + nền `--danger` nhạt; không đổi layout.
- Disabled khi `ROBOT_MOVING` / `PAUSED`; luôn mở dialog xác nhận.
- **Không** đặt trong status bar, không dùng nút đỏ đặc để tránh bấm nhầm ở triển lãm.

## 19. Do / Don't

| Nên | Không |
|---|---|
| Mỗi màn tối đa 1 primary button | 2 nút accent cạnh nhau |
| Disabled + lý do bằng chữ | Disabled không giải thích |
| Icon 24 + nhãn | Icon đơn độc |
| Dialog xếp nút dọc | 3 nút ngang trong dialog hẹp |
| Dùng token | Hardcode hex trong component |
