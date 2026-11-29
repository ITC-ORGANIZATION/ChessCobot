# 01 — Foundations

## 1. Tone

**"FR5 White"** — trắng như thân robot, cam như điểm nhấn của FR5, chữ than.

| Thuộc tính | Chọn | Không chọn |
|---|---|---|
| Nền | trắng ngà `#F6F4F0`, card trắng | trắng tuyệt đối toàn màn, nền đen |
| Bàn cờ | gỗ ấm (kem + walnut) | bàn cờ xanh/cyber |
| Nhấn | **một** cam FR5 | nhiều màu nhấn, gradient |
| Chữ | than `#17181A` | xám nhạt, chữ trắng trên cam tươi |
| Chuyển động | tối thiểu, 120–240 ms | bounce, particle, animation quân |

Lý do: demo ở **triển lãm, ánh sáng hỗn hợp**. Theme sáng giữ tương phản ổn định
dưới đèn mạnh và trên projector; nền trắng ngà tránh chói; cam + trắng bám đúng
nhận diện FR5.

## 2. Bảng màu

### 2.1 Trung tính

| Token | Hex | Dùng cho | Contrast |
|---|---|---|---|
| `--bg` | `#F6F4F0` | nền toàn màn | — |
| `--surface-1` | `#FFFFFF` | card, panel, dialog | — |
| `--surface-2` | `#F0EDE7` | input, segmented, read-only | — |
| `--surface-3` | `#E6E1D8` | hover, item đang chọn | — |
| `--border` | `#E2DED6` | viền 1 px | — |
| `--border-strong` | `#C9C3B8` | viền nút phụ, focus | — |
| `--text-1` | `#17181A` | tiêu đề, nội dung | ≈ 16.3:1 trên `--bg` |
| `--text-2` | `#5E6066` | nhãn phụ, mô tả | ≈ 5.8:1 |
| `--text-3` | `#6E7076` | caption, metadata | ≈ 4.6:1 |

### 2.2 Cam FR5

| Token | Hex | Dùng cho | Ghi chú |
|---|---|---|---|
| `--accent` | `#E2661A` | icon, viền, highlight, progress | **chỉ graphic**; 3.4:1 trên trắng |
| `--accent-hover` | `#F0752A` | hover graphic / viền | |
| `--accent-press` | `#C9540F` | active graphic | |
| `--accent-strong` | `#B8430F` | **nền nút chính**, chữ nhấn | 5.4:1 với chữ trắng |
| `--accent-soft` | `#FBE9DE` | nền item đang chọn, badge | |

Quy tắc bắt buộc:

- Chữ trắng **chỉ** đặt trên `--accent-strong`, không đặt trên `--accent`.
- Chữ cam trên nền trắng dùng `--accent-strong`, không dùng `--accent`.
- `--accent` dùng cho hình (icon, viền, chấm, thanh tiến trình).
- **Đã chốt (phương án 1):** nút chính dùng nền `--accent-strong` + chữ trắng.

### 2.3 Trạng thái

| Token | Hex | Dùng cho | Contrast |
|---|---|---|---|
| `--danger` | `#B3261E` | E-Stop, lỗi, đầu hàng | ≈ 6.5:1 với trắng |
| `--danger-hover` | `#C9332A` | hover | |
| `--success` | `#1F7A4D` | chấm "đã kết nối" | ≈ 5.3:1 |
| `--warning` | `#9A6700` | cảnh báo nhẹ | ≈ 5.9:1 |

`--danger` là màu chức năng (an toàn), không dùng trang trí.

### 2.4 Bàn cờ

| Token | Hex | Dùng cho |
|---|---|---|
| `--board-light` | `#F0D9B5` | ô sáng |
| `--board-dark` | `#B58863` | ô tối |
| `--board-edge` | `#2B2118` | viền ngoài 4 px |
| `--board-coord` | `#6B5A48` | chữ a–h / 1–8 |
| `--hl-last` | `rgba(226,102,26,0.35)` | ô nguồn/đích nước vừa đi |
| `--hl-legal` | `rgba(23,24,26,0.28)` | chấm ô hợp lệ |
| `--hl-check` | `rgba(179,38,30,0.40)` | ô vua đang bị chiếu |

Quân cờ:

- Quân trắng: glyph rỗng, nét `#2B2118`, ruột `#FFFFFF`.
- Quân đen: glyph đặc `#2B2118`, viền mảnh `#F5EFE6` để tách khỏi ô tối.
- Không dùng 2 bộ glyph khác kiểu (outline vs solid lẫn lộn).

### 2.5 Lớp phủ

| Token | Giá trị |
|---|---|
| `--overlay` | `rgba(23,24,26,0.55)` |
| `--shadow-dialog` | `0 24px 64px rgba(23,24,26,0.25)` |

## 3. Typography

Font hệ thống, không tải từ CDN:

```
--font-ui: "Segoe UI Variable", "Segoe UI", Inter, system-ui, sans-serif;
--font-mono: "Cascadia Mono", Consolas, "SF Mono", monospace;
```

| Vai | Size/Line | Weight | Dùng cho |
|---|---|---|---|
| Display | 48/56 | 700 | kết quả ván, splash |
| H1 | 32/40 | 600 | tiêu đề màn |
| H2 | 24/32 | 600 | tiêu đề card, trạng thái lượt |
| Body | 16/24 | 400 | nội dung |
| Body strong | 16/24 | 600 | nhãn quan trọng |
| Small | 14/20 | 400 | caption, trạng thái thiết bị |
| Caption | 12/16 | 500 | toạ độ bàn cờ, metadata |
| Mono | 14/20 | 400 | nước đi, FEN, log |

Quy tắc: không quá **3** cỡ chữ trong một vùng; số dùng `font-variant-numeric: tabular-nums`.

## 4. Layout, spacing, bo góc

- Base spacing: **4 px**. Thang: 4, 8, 12, 16, 24, 32, 48, 64.
- Lưới menu: 12 cột, gutter 24, content tối đa 1200 px.
- Màn chơi: 2 cột — bàn cờ (`1fr`) + panel (`360px`), cách nhau 24 px.
- Bàn cờ: vuông, `min(78vh, calc(100vw - 420px))`.
- Bo góc: 6 (input), 10 (button/card nhỏ), 14 (card/dialog), 999 (pill).
- Viền: luôn 1 px; card không shadow (chỉ dialog).
- Không scroll toàn trang; chỉ scroll trong danh sách nước.

## 5. Component

| Component | Cao | Ghi chú |
|---|---|---|
| Button primary | 56 (menu 64) | nền `--accent-strong`, chữ trắng, radius 10 |
| Button secondary | 48 | nền trắng, viền `--border-strong` |
| Button danger | 48 | nền `--danger`, chữ trắng |
| Icon button | 44×44 | pause, power, close |
| Segmented | 56 | ô chọn nền `--accent-soft`, chữ `--accent-strong`, viền `--accent` |
| Toggle | 56×32 | bật = `--accent`, knob trắng |
| Card | — | `--surface-1`, viền, radius 14, padding 24 |
| Dialog | — | rộng 480–560, `--surface-1`, overlay 55% |
| Status dot | 8 | success / danger / `--text-3` |
| Pin (chỉ tài liệu) | 20 | `--accent`, không có trong sản phẩm |

### Trạng thái bắt buộc

Mọi control tương tác: `default`, `hover`, `focus-visible`, `active`, `disabled`.
Focus ring: 2 px `--accent` + offset 2 px; không bỏ outline.

## 6. Iconography

- Chỉ icon chức năng: pause, play, power, gear, warning, chevron, check.
- Inline SVG, stroke 1.5, 24×24, `currentColor`.
- Không icon trang trí, không emoji trong UI sản phẩm.
- Icon luôn đi kèm nhãn chữ hoặc `aria-label`.

## 7. Accessibility

| Yêu cầu | Mức |
|---|---|
| Touch target | ≥ 44×44 px |
| Contrast chữ | ≥ 4.5:1 (AA) |
| Không truyền đạt chỉ bằng màu | trạng thái luôn có chữ ("Lượt của bạn", "Mất kết nối") |
| Focus | luôn hiện, không phụ thuộc hover |
| Reduced motion | tôn trọng `prefers-reduced-motion` |
| Ngôn ngữ | `lang="vi"`; ô cờ có `aria-label` |

Lưu ý: `--accent` không đạt AA cho chữ thường — chỉ dùng cho hình và viền.

## 8. Kiosk & ánh sáng

- 1920×1080, scale bằng CSS `clamp()`; không scroll.
- Nền `#F6F4F0`, không dùng `#FFFFFF` toàn màn để tránh chói dưới đèn.
- Nếu màn hình bóng (glossy), ưu tiên đặt vuông góc nguồn sáng; UI không chống được chói.
- Kiểm tra tại chỗ ở khoảng cách 2 m, cả projector và TV.
- Ẩn con trỏ sau 5 s; chặn context menu, text selection, kéo ảnh.
- Không có thanh địa chỉ (kiosk mode).

## 9. CSS variables (nguồn sự thật)

```css
:root {
  --bg: #F6F4F0;
  --surface-1: #FFFFFF;
  --surface-2: #F0EDE7;
  --surface-3: #E6E1D8;
  --border: #E2DED6;
  --border-strong: #C9C3B8;

  --text-1: #17181A;
  --text-2: #5E6066;
  --text-3: #6E7076;

  --accent: #E2661A;
  --accent-hover: #F0752A;
  --accent-press: #C9540F;
  --accent-strong: #B8430F;
  --accent-soft: #FBE9DE;

  --danger: #B3261E;
  --danger-hover: #C9332A;
  --success: #1F7A4D;
  --warning: #9A6700;

  --board-light: #F0D9B5;
  --board-dark: #B58863;
  --board-edge: #2B2118;
  --board-coord: #6B5A48;
  --hl-last: rgba(226,102,26,0.35);
  --hl-legal: rgba(23,24,26,0.28);
  --hl-check: rgba(179,38,30,0.40);

  --overlay: rgba(23,24,26,0.55);
  --shadow-dialog: 0 24px 64px rgba(23,24,26,0.25);

  --font-ui: "Segoe UI Variable", "Segoe UI", Inter, system-ui, sans-serif;
  --font-mono: "Cascadia Mono", Consolas, "SF Mono", monospace;

  --radius-sm: 6px;
  --radius-md: 10px;
  --radius-lg: 14px;

  --ease: cubic-bezier(0.2, 0.7, 0.3, 1);
  --t-fast: 120ms;
  --t-med: 180ms;
  --t-slow: 240ms;
}
```

Contrast là ước tính; khi implement phải kiểm lại bằng WCAG checker trên nền thực tế.

## 10. Dark theme — "FR5 Night"

Cùng nhận diện cam + trắng, đảo phần trung tính. Dùng khi phòng tối hoặc màn hình
đặt trong góc tối của triển lãm. **Không tự theo OS** — người vận hành chọn.

### 10.1 Trung tính

| Token | Hex | Contrast trên `--bg` |
|---|---|---|
| `--bg` | `#121316` | — |
| `--surface-1` | `#1A1C20` | — |
| `--surface-2` | `#22252A` | — |
| `--surface-3` | `#2C3037` | — |
| `--border` | `#30353C` | — |
| `--border-strong` | `#464D56` | — |
| `--text-1` | `#F2F3F5` | ≈ 16:1 |
| `--text-2` | `#AEB4BC` | ≈ 8.9:1 |
| `--text-3` | `#838A94` | ≈ 5.4:1 |

### 10.2 Cam và trạng thái

| Token | Hex | Ghi chú |
|---|---|---|
| `--accent` | `#F07A2E` | sáng hơn bản light, ≈ 6.7:1 trên nền |
| `--accent-hover` | `#FF8A3D` | |
| `--accent-press` | `#D9641E` | |
| `--accent-strong` | `#B8430F` | giữ nguyên để chữ trắng vẫn đạt 5.4:1 |
| `--accent-soft` | `#3A2417` | nền item đang chọn |
| `--danger` | `#C9332A` | chữ trắng ≈ 5.3:1 |
| `--danger-hover` | `#D9443C` | |
| `--success` | `#4EA97A` | ≈ 6.5:1 |
| `--warning` | `#E0A23A` | ≈ 8.4:1 |

### 10.3 Bàn cờ

| Token | Hex | Ghi chú |
|---|---|---|
| `--board-light` | `#E8D2AE` | giảm chói so với light theme |
| `--board-dark` | `#A87B55` | |
| `--board-edge` | `#0B0908` | |
| `--board-coord` | `#A08A70` | |
| `--hl-last` | `rgba(240,122,46,0.40)` | |
| `--hl-legal` | `rgba(18,19,22,0.30)` | |
| `--hl-check` | `rgba(201,51,42,0.45)` | |

### 10.4 CSS

```css
[data-theme="dark"] {
  --bg: #121316;
  --surface-1: #1A1C20;
  --surface-2: #22252A;
  --surface-3: #2C3037;
  --border: #30353C;
  --border-strong: #464D56;

  --text-1: #F2F3F5;
  --text-2: #AEB4BC;
  --text-3: #838A94;

  --accent: #F07A2E;
  --accent-hover: #FF8A3D;
  --accent-press: #D9641E;
  --accent-strong: #B8430F;
  --accent-soft: #3A2417;

  --danger: #C9332A;
  --danger-hover: #D9443C;
  --success: #4EA97A;
  --warning: #E0A23A;

  --board-light: #E8D2AE;
  --board-dark: #A87B55;
  --board-edge: #0B0908;
  --board-coord: #A08A70;
  --hl-last: rgba(240,122,46,0.40);
  --hl-legal: rgba(18,19,22,0.30);
  --hl-check: rgba(201,51,42,0.45);

  --overlay: rgba(0,0,0,0.72);
  --shadow-dialog: 0 24px 64px rgba(0,0,0,0.60);
}
```

### 10.5 Quy tắc

- Mặc định **light**; dark là lựa chọn thủ công trong Cài đặt, lưu lại.
- Không auto `prefers-color-scheme`: ánh sáng triển lãm do người vận hành biết.
- Cả 2 theme dùng chung token semantic; component không hardcode hex.
- Ở dark, `--accent-strong` giữ nguyên để nút chính vẫn đạt AA với chữ trắng.
- Nếu muốn nút nổi hơn ở dark, thêm viền 1 px `--accent`; không đổi màu fill.

## 11. Assets

| Asset | Đường dẫn | Kích thước | Dùng cho |
|---|---|---|---|
| 12 quân cờ | `ChessRobot/resources/pieces/*.png` | 286×286 RGBA | bàn cờ, quân đã ăn, home hero |
| Bàn cờ | `ChessRobot/resources/board.png` | 720×720 RGBA | texture tham khảo |

- Prototype copy: `ui-v1/prototype/assets/pieces/` và `assets/board.png`.
- Quân trắng = nét rỗng, quân đen = khối đặc; **không** đổi màu bằng `filter`.
- Render bằng `<img>` (không dùng Unicode/emoji): rộng 84% ô, `object-fit: contain`.
- Quân đã ăn: 22 px trên chip `--board-light` để đen vẫn đọc được ở dark theme.
- Không cần SVG ở v1; PNG 286 px đủ nét ở kích thước 1280×800.

## 12. Do / Don't

| Nên | Không |
|---|---|
| Chữ trắng trên `--accent-strong` | Chữ trắng trên `#E2661A` |
| Cam cho icon/viền/chấm | Cam cho đoạn văn dài |
| Một CTA chính mỗi màn | Hai nút cam cạnh nhau |
| Nền trắng ngà, card trắng | Nền trắng tuyệt đối toàn màn |
| Viền rõ, phẳng | Gradient, glassmorphism, neon |
| Trạng thái kèm chữ | Chỉ đổi màu chấm |
