# 03 — Screens (v2)

## Bản đồ màn hình

```
H0 Home
 ├─ BẮT ĐẦU ─▶ C1 Calibrating ─▶ P1 Play ─⇄─ P2 Robot
 │                                  │  └─▶ Z1 Pause
 │                                  └─▶ G1 Game over ─▶ H0 / C1
 ├─ ⚙ (góc trái dưới) ─▶ D1 Settings drawer
 │                          ├─ D1 Cài đặt
 │                          ├─ D2 Thiết bị
 │                          └─ D3 Hướng dẫn
 └─ ⏻ (góc phải dưới) ─▶ thoát

Bất kỳ màn ─▶ E1 Error (overlay)
Ctrl+Shift+O ─▶ O1 Operator (overlay)
```

**Thay đổi so với v1:** bỏ Splash + Main menu hub. `H0` làm cả hai. Settings là
**drawer trượt từ trái**, không còn là mục trong catalog.

## Quy ước

- Frame **1280×800**, scale cho kiosk 16:9.
- Grayscale. `▓` = màu nhấn duy nhất (cam FR5), chỉ ở CTA / lựa chọn đang chọn.
- `░` = lớp phủ overlay.
- `①…⑧` = pin annotation; spec ở phần **Spec từng màn** cuối file.
- Quân cờ render từ **PNG local** (`assets/pieces/*.png`), không dùng Unicode.
- Không vẽ style; đây là bản để bàn cấu trúc và thứ bậc.

```
chess-cobot / wireframe v2 · 11/2026 · mid-fi · 1280×800 · 11 frames
```

---

## H0 — Home

```
── H0 / HOME ────────────────────────────────────────────── 1/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│ ♞ CHESS COBOT                            ⑧ ● Cam ● Bot ● AI   ⏻ ⑨   │
├──────────────────────────────────────────────────────────────────────────┤
│   ♞ CHESS COBOT                       ┌───────────────────────────────┐   │
│   ① Đấu cờ với                        │ CAMERA               [Chọn ▾] │②  │
│      tay máy FR5                      │ ┌───────────────────────────┐ │   │
│       Bạn đi quân thật trên bàn.      │ │                           │ │   │
│       Robot đi quân của nó.           │ │    [ live camera feed ]   │ │   │
│                                       │ │                           │ │   │
│   ③ Độ khó: Khó (cố định)            │ └───────────────────────────┘ │   │
│   ④ ▐     BẮT ĐẦU     ▌               │ ● Đang nhận hình      24 FPS  │   │
│                                       └───────────────────────────────┘   │
│   ⑤ 1 Đặt bàn cờ trong khung          ┌───────┐ ┌───────────────────┐   │
│      2 Đi quân thật khi tới lượt      │ board │ │ ROBOT    ● ...    │⑥  │
│      3 Robot tự di chuyển             │ 160px │ │ ENGINE   ● ...    │   │
│                                       └───────┘ │ VÁN TRƯỚC ...     │   │
│  ⑦ ⚙                                                                     │
└──────────────────────────────────────────────────────────────────────────┘
```

- Không còn màn "Chơi" riêng. Bấm BẮT ĐẦU → calibrating → play.
- ② camera preview: prototype dùng webcam (`getUserMedia`); bản thật dùng feed camera overhead. Có chọn thiết bị; khi chưa bật hiện nút BẬT CAMERA.
- ⑤ ba bước chơi; ⑥ ba thẻ trạng thái.
- ⑦ mở settings drawer; ⑨ thoát.
- Board 160 px có icon ⤢ khi hover; `role="button"`, Enter/Space kích hoạt.

### H0b — Home / board focus

Bấm board card → hai card **hoán đổi chỗ** bằng FLIP 420 ms: bàn cờ phóng lên ô camera (fit `min(46vh, 460px)`), camera thu xuống ô board 160 px. Bấm lại (hoặc `Esc`) để về.

```
┌──────────────────────────────────────────────────────────────────────────┐
│ ♞ CHESS COBOT                            ⑧ ● Cam ● Bot ● AI   ⏻ ⑨   │
├──────────────────────────────────────────────────────────────────────────┤
│   ♞ CHESS COBOT                       ┌───────────────────────────────┐   │
│   ① Đấu cờ với                        │ BÀN CỜ     Nhấn để quay lại   │   │
│      tay máy FR5                      │   ┌───────────────────────┐   │   │
│                                       │   │      board 460        │   │   │
│   ③ Độ khó: Khó (cố định)            │   └───────────────────────┘   │   │
│   ④ ▐     BẮT ĐẦU     ▌               └───────────────────────────────┘   │
│                                       ┌───────┐ ┌───────────────────┐   │
│   ⑤ 1 Đặt bàn cờ trong khung          │CAMERA │ │ ROBOT    ● ...    │⑥  │
│      2 Đi quân thật khi tới lượt      │ [▶]   │ │ ENGINE   ● ...    │   │
│      3 Robot tự di chuyển             └───────┘ │ VÁN TRƯỚC ...     │   │
│  ⑦ ⚙                                                                     │
└──────────────────────────────────────────────────────────────────────────┘
```

- Transition: bàn cờ (ô 160 px) và khung camera bay bằng FLIP `transform 420ms cubic-bezier(.22,1,.36,1)`; `will-change`/`backface-visibility` để chạy trên compositor; shell card trong suốt lúc bay; tôn trọng `prefers-reduced-motion`.
- Không đổi state game; chỉ đổi bố cục Home.
- Camera tile giữ tỉ lệ theo chiều cao cột trạng thái; có nhãn `CAMERA` nhỏ.

---

## D1 — Settings drawer / Cài đặt

```
── D1 / SETTINGS DRAWER ─────────────────────────────────── 2/11 · 1280×800 ──
┌──────────────────────────────────────────┬───────────────────────────────┐
│ Cài đặt                             ✕ ① │  ░░░ Home bị làm mờ ░░░       │
│                                          │                               │
│ ┌──────────┬──────────┬──────────┐  ②   │                               │
│ │ Cài đặt▓ │ Thiết bị │ Hướng dẫn│      │                               │
│ └──────────┴──────────┴──────────┘      │                               │
│                                          │                               │
│ Độ khó            Khó (cố định)    ③   │                               │
│ Giao diện          [Sáng▓][Tối]     ④   │                               │
│ Gợi ý nước đi      [TẮT▓][BẬT]      ⑤   │                               │
│ Hiện danh sách     [BẬT▓][TẮT]      ⑥   │                               │
│ Hỏi lại đầu hàng   [BẬT▓][TẮT]      ⑦   │                               │
│                                          │                               │
│ Áp dụng ngay · ván đang chơi không đổi   │                               │
└──────────────────────────────────────────┴───────────────────────────────┘
```

- Drawer rộng **420 px**, cao full màn, trượt từ trái; scrim bên phải.
- Đóng bằng ✕, `Esc`, hoặc click scrim.
- ⑤ mặc định **TẮT**.

## D2 — Settings drawer / Thiết bị

```
── D2 / DEVICE ──────────────────────────────────────────── 3/11 · 1280×800 ──
┌──────────────────────────────────────────┬───────────────────────────────┐
│ Cài đặt                             ✕   │  ░░░ Home bị làm mờ ░░░       │
│ ┌──────────┬──────────┬──────────┐      │                               │
│ │ Cài đặt  │Thiết bị▓ │ Hướng dẫn│      │                               │
│ └──────────┴──────────┴──────────┘      │                               │
│                                          │                               │
│ Camera      [ HD Webcam ▾ ]             │                               │
│ Trạng thái  ● Đang nhận hình            │                               │
│ Robot       192.168.58.2 · 40%      ●   │                               │
│ Middleware  127.0.0.1:8080          ●   │                               │
│ Engine      Stockfish · 0.5s · 10   ●   │                               │
│                                          │                               │
│ [ BẬT CAMERA ]  [ KIỂM TRA KẾT NỐI ]    │                               │
│                                          │                               │
│ Kỹ thuật viên: Ctrl+Shift+O             │                               │
└──────────────────────────────────────────┴───────────────────────────────┘
```

Camera chọn được; IP/tốc độ chỉ đọc.

## D3 — Settings drawer / Hướng dẫn

```
── D3 / HOW TO ──────────────────────────────────────────── 4/11 · 1280×800 ──
┌──────────────────────────────────────────┬───────────────────────────────┐
│ Cài đặt                             ✕   │  ░░░ Home bị làm mờ ░░░       │
│ ┌──────────┬──────────┬──────────┐      │                               │
│ │ Cài đặt  │ Thiết bị │Hướng dẫn▓│      │                               │
│ └──────────┴──────────┴──────────┘      │                               │
│                                          │                               │
│ ① Đặt bàn cờ trong khung camera          │                               │
│    Đủ 4 góc · không tay/vật cản          │                               │
│                                          │                               │
│ ② Đi quân của bạn trên bàn thật          │                               │
│    Chỉ khi báo "Lượt của bạn"            │                               │
│                                          │                               │
│ ③ Không chạm robot khi đang di chuyển    │                               │
│    Nhấn DỪNG nếu cần                     │                               │
│                                          │                               │
│ Bạn cầm Trắng · robot cầm Đen            │                               │
└──────────────────────────────────────────┴───────────────────────────────┘
```

---

## C1 — Calibrating

```
── C1 / CALIBRATING ─────────────────────────────────────── 5/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│ ♞ CHESS COBOT                                             ● Cam  ○ Bot    │
├──────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│      ┌──────────────────────────────┐      ④ ĐANG TÌM BÀN CỜ             │
│      │                              │                                      │
│      │   ①  [ live camera ]     │      ②  ● ● ○ ○   2/4 góc           │
│      │      khung 640×480           │                                      │
│      │                              │      ③  Đặt bàn cờ sao cho thấy     │
│      └──────────────────────────────┘         đủ 4 góc trong khung.       │
│                                                                          │
│      ⑤  (sau ván trước) Xếp lại bàn cờ về thế ban đầu                    │
│                                                                          │
│      Đủ sáng · không tay/vật cản · camera cố định        [ HỦY ]         │
└──────────────────────────────────────────────────────────────────────────┘
```

---

## P1 — Play / Human turn

```
── P1 / PLAY — HUMAN TURN ──────────────────────────────── 6/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│ ♞ CHESS COBOT       Ván 1 · Nước 6        ①      ⏸ 44   [■ DỪNG]   ⏻ 44 │
├───────────────────────────────────────────────────┬──────────────────────┤
│   a   b   c   d   e   f   g   h                   │ CAMERA       ● Chưa   │
│ ┌───┬───┬───┬───┬───┬───┬───┬───┐                 │ ┌──────────────────┐ │②
│ │ r │ n │ b │ q │ k │ b │ n │ r │ 8               │ │                  │ │
│ ├───┼───┼───┼───┼───┼───┼───┼───┤                 │ │  [ camera feed ] │ │
│ │ p │ p │ p │ p │ p │ p │ p │ p │ 7               │ │                  │ │
│ ├───┼───┼───┼───┼───┼───┼───┼───┤                 │ └──────────────────┘ │
│ │   │   │   │   │   │   │   │   │ 6               ├──────────────────────┤
│ ├───┼───┼───┼───┼───┼───┼───┼───┤                 │ LƯỢT CỦA BẠN     ④   │
│ │   │   │   │   │   │   │   │   │ 5               │ Bạn  ·  Trắng        │
│ ├───┼───┼───┼───┼───┼───┼───┼───┤                 │ FR5  ·  Đen          │
│ │   │   │   │   │ P │   │   │   │ 4 ◀ nước vừa đi ├──────────────────────┤
│ ├───┼───┼───┼───┼───┼───┼───┼───┤                 │ NƯỚC ĐI          ⑤  │
│ │   │   │   │   │   │   │   │   │ 3               │ 1. e4      e5        │
│ ├───┼───┼───┼───┼───┼───┼───┼───┤                 │ 2. Nf3     Nc6       │
│ │ P │ P │ P │ P │   │ P │ P │ P │ 2               │ 3. Bb5     a6        │
│ ├───┼───┼───┼───┼───┼───┼───┼───┤                 │ 4. Ba4     Nf6       │
│ │ R │ N │ B │ Q │ K │ B │ N │ R │ 1               │ 5. Bxc6    dxc6       │
│ └───┴───┴───┴───┴───┴───┴───┴───┘                 ├──────────────────────┤
│              ③  PNG local · hint tắt mặc định      │ QUÂN ĐÃ ĂN       ⑥  │
│                                                   │ Bạn ♞    FR5 ♝       │
│                                                   ├──────────────────────┤
│                                                   │      ⚑  Đầu hàng  ⑧  │
├───────────────────────────────────────────────────┴──────────────────────┤
│ Camera: đang nhận hình · Robot: sẵn sàng · Khó                       ⑦  │
└──────────────────────────────────────────────────────────────────────────┘
```

- ② panel camera 320×150 ở trên cùng panel phải.
- ③ quân render bằng `<img>` từ `assets/pieces/`; không dùng glyph.
- ⑧ hàng footer cuối panel, tách bằng đường 1 px; chữ thường, màu `--text-2`, hover đỏ; xác nhận trước khi đầu hàng.
- Chấm ô hợp lệ **tắt mặc định** (bật trong D1 nếu muốn học luật).

## P2 — Play / Robot moving

```
── P2 / PLAY — ROBOT MOVING ─────────────────────────────── 7/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│  (top bar + bàn cờ không đổi — chưa hiển thị nước mới)                    │
├───────────────────────────────────────────────────┬──────────────────────┤
│                                                   │ LƯỢT ROBOT        ⑧  │
│                                                   │ FR5 · Đen            │
│                                                   │                      │
│                                                   │ Đang đi: f8 → d6     │
│                                                   │ ▓▓▓▓▓▓░░░░  60%      │
│                                                   │                      │
├───────────────────────────────────────────────────┴──────────────────────┤
│ Robot đang di chuyển f8 → d6 …                              (TẠM DỪNG)   │
└──────────────────────────────────────────────────────────────────────────┘
```

- Đầu hàng nằm ở footer panel (disabled mờ, không đổi chỗ).

---

## Z1 — Pause

```
── Z1 / PAUSE ───────────────────────────────────────────── 8/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░┌──────────────────────────────────┐░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│            TẠM DỪNG             │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│                                  │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│   ① [ TIẾP TỤC ]                │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│   ② [ ĐẦU HÀNG ]                │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│   ③ [ VỀ MÀN HÌNH CHÍNH ]       │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│   ④ [ THOÁT GAME ]              │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░└──────────────────────────────────┘░░░░░░░░░░░░░░░░░░░  │
└──────────────────────────────────────────────────────────────────────────┘
```

---

## G1 — Game over

```
── G1 / GAME OVER ──────────────────────────────────────── 9/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░┌──────────────────────────────────┐░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│            BẠN THẮNG             │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│                                  │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│   ②  Chiếu hết · 34 nước          │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│       Bạn (Trắng) vs FR5 (Đen)   │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│                                  │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│   ③ [ CHƠI LẠI ]   [ HOME ]      │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░└──────────────────────────────────┘░░░░░░░░░░░░░░░░░░░  │
└──────────────────────────────────────────────────────────────────────────┘
```

---

## E1 — Error

```
── E1 / ERROR ─────────────────────────────────────────── 10/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░┌──────────────────────────────────┐░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│  ⚠  KHÔNG KẾT NỐI ĐƯỢC ROBOT   │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│                                  │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│  ②  · middleware đang chạy?      │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│      · IP robot 192.168.58.2     │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│      · cáp mạng                 │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│                                  │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░│  ③ [ THỬ LẠI ]    [ HOME ]      │░░░░░░░░░░░░░░░░░░░  │
│  ░░░░░░░░░░░░░░░└──────────────────────────────────┘░░░░░░░░░░░░░░░░░░░  │
└──────────────────────────────────────────────────────────────────────────┘
```

④ chi tiết kỹ thuật chỉ hiện khi `?debug=1` hoặc operator mở.

---

## O1 — Operator

```
── O1 / OPERATOR ──────────────────────────────────────── 11/11 · 1280×800 ──
┌──────────────────────────────────────────────────────────────────────────┐
│ ⚙ BẢNG ĐIỀU KHIỂN KỸ THUẬT                            ✕ ĐÓNG        ①   │
├────────────────────────────────────┬─────────────────────────────────────┤
│ ② CAMERA                            │ ④ ROBOT                            │
│   Index        1                    │   Middleware   127.0.0.1:8080  ●   │
│   Rotate       180°                 │   Robot IP     192.168.58.2    ●   │
│   FPS          24                   │   Speed        40%                 │
│   [ KIỂM TRA KẾT NỐI ]              │   [ KIỂM TRA KẾT NỐI ]             │
│                                     │                                     │
│ ③ ENGINE                            │ ⑤ HIỆU CHUẨN (chỉ đọc)             │
│   Path         stockfish.exe        │   PHOME   150.2, 194.6, 292.0 ...  │
│   Think time   0.5 s                │   Safe Z  140 mm · Ô 40 mm          │
│   Skill        1 / 10 / 20          │   [ CHẠY LẠI HIỆU CHUẨN ]          │
│                                     │                                     │
│ ⑥ CHẨN ĐOÁN                         │ ⑦ NHẬT KÝ                          │
│   [ ] Dry-run — không gửi lệnh      │   Mức  [ INFO ▾ ]                  │
│   Trạng thái: SẴN SÀNG              │   [ MỞ THƯ MỤC LOG ]               │
└────────────────────────────────────┴─────────────────────────────────────┘
```

---

## Spec từng màn

### H0 — Home

| Pin | Spec |
|---|---|
| ① | Brand 14/20 letter-spacing 0.12em; H1 52/60; sub 18/28 `--text-2` |
| ② | Camera card tối đa 600 px: stage 16:9, select 170×40, footer trạng thái + FPS |
| — | Board card 160 px cạnh camera; click → H0b (FLIP 420 ms) |
| ③ | Độ khó: `Khó` (cố định, chỉ đọc) |
| ④ | Start 320×64 primary; disabled nếu thiếu service |
| ⑤ | 3 bước chơi: số 24 px + text 14/20, cách 10 px |
| ⑥ | 3 status card: Robot / Engine / Ván trước; cao ~50, padding 10×12 |
| ⑦ | Gear 52×52, bottom-left 24; mở D1 |
| ⑧ | 3 dot 8 px + nhãn ở topbar; dot camera xám khi chưa bật |
| ⑨ | Power 44×44 ở topbar; confirm |

### D1–D3 — Settings drawer

| Pin | Spec |
|---|---|
| ① | Header 24/32 + close 44×44 |
| ② | Tabs 3 cột, cao 44; active `--accent-soft` + viền `--accent` |
| ③–⑦ | Row cao 64; segmented thu nhỏ (64×48) để label không xuống dòng |
| — | Drawer 420 px; scrim `--overlay`; `Esc` đóng |
| ⑤ | Gợi ý nước đi **mặc định tắt** |
| D2 | Camera select 170×40 + trạng thái; 3 dòng read-only; nút BẬT CAMERA + kiểm tra |
| D3 | 3 bước, số 30 px, mô tả 13/19 |

### C1 — Calibrating

| Pin | Spec |
|---|---|
| ① | Live camera (prototype `getUserMedia`; production feed pipeline), khung 4:3; viền 1 px; nút BẬT CAMERA khi chưa bật |
| ② | 4 dot 10 px + "n/4 góc" |
| ③ | Hướng dẫn 18/28, tối đa 2 dòng |
| ④ | H1 32/40 |
| ⑤ | Nhắc xếp lại bàn `--warning`, chỉ khi rematch |

### P1 — Play

| Pin | Spec |
|---|---|
| ① | Top bar 64: logo, context, pause 44, E-Stop 120×44, power 44 |
| ② | Camera panel 320×150 ở đầu panel phải; trạng thái + nút BẬT CAMERA khi chưa bật |
| ③ | Board `min(78vh, 100vw-460px)`; grid 8×8; quân `<img>` 84%; last-move 3 px; hint tắt mặc định |
| ④ | Turn card: nhãn 24/32, 2 dòng người chơi 16/24 |
| ⑤ | Move list 2 cột, row 36, mono 14; auto-scroll; flex phần còn lại |
| ⑥ | Quân đã ăn: `<img>` 22 px trên chip `--board-light`; nhãn 40 px rồi tới quân |
| ⑦ | Status bar 48: camera / robot / độ khó (Khó) |
| ⑧ | Đầu hàng: footer panel 44 px, đường kẻ 1 px phía trên, chữ thường + icon cờ; disable khi `ROBOT_MOVING`; hover `--danger` |

### P2 — Robot moving

| Pin | Spec |
|---|---|
| ⑧ | Pending card thay ④; nước đi mono 18; progress 4 px |
| — | Camera panel giữ nguyên ở đầu panel phải |
| — | Pause disabled; Đầu hàng disabled; bàn cờ chưa đổi |

### Z1 — Pause

| Pin | Spec |
|---|---|
| ① | Resume 320×56 primary |
| ② | Resign 320×48 secondary |
| ③ | Về màn hình chính 320×48 secondary; confirm nếu đang chơi |
| ④ | Thoát 320×48 danger-outline |

### G1 — Game over

| Pin | Spec |
|---|---|
| ① | Kết quả Display 48/56 |
| ② | Lý do 18/28 + người chơi 16/24 |
| ③ | Chơi lại 240×56 primary; Home 200×48 secondary |

### E1 — Error

| Pin | Spec |
|---|---|
| ① | Tiêu đề H2 24/32 + icon 24 |
| ② | Checklist tối đa 3 dòng 16/24 |
| ③ | Thử lại 200×48 primary; Home 200×48 secondary |
| ④ | Debug mono 12/16; chỉ hiện khi `?debug=1` |

### O1 — Operator

| Pin | Spec |
|---|---|
| ① | Close 44×44 |
| ②–⑤ | Read-only; label 12/16, value 14 mono, nền `--surface-2` |
| ⑥ | Dry-run toggle 56×32; trạng thái bằng chữ |
| ⑦ | Log level select 160×40; mở thư mục log 200×48 |

---

## Ghi chú

- Không scroll toàn trang; drawer và move list tự cuộn.
- Board và panel cách 24 px; ở 1366×768 board co theo công thức.
- Disabled: opacity 0.45, giữ layout.
