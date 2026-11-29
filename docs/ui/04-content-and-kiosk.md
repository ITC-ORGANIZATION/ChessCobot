# 04 — Content & kiosk

## 1. Giọng điệu

- Ngắn, chỉ dẫn, bình tĩnh. Không cảm thán, không emoji.
- Xưng **"bạn"**, gọi thiết bị là **"robot"** hoặc **"FR5"**. Không gọi "nó".
- Câu lỗi nói **cái gì xảy ra** + **làm gì tiếp**, không hiện mã lỗi trần.
- Thuật ngữ kỹ thuật giữ tiếng Anh khi chuẩn hơn: FEN, Stockfish, middleware,
  camera, frame. Không dịch máy móc.

| Nên | Không |
|---|---|
| "Không kết nối được robot." | "Error: connection refused" |
| "Đặt bàn cờ sao cho thấy đủ 4 góc." | "Calibration failed." |
| "Lượt của bạn" | "YOUR TURN!!!" |
| "Robot đang di chuyển e7 → e5…" | "Đang xử lý…" |

## 2. Viết hoa

- **Nhãn nút và eyebrow**: IN HOA, tối đa 3 từ ("BẮT ĐẦU", "DỪNG"). Ngoại lệ: hàng `Đầu hàng` ở footer panel dùng sentence case để giảm cảm giác "nút nguy hiểm".
- **Tiêu đề màn**: Sentence case ("Cách chơi", "Cài đặt người chơi").
- **Câu mô tả**: viết thường bình thường.
- Luôn giữ dấu tiếng Việt; không viết không dấu.

## 3. Copy deck

### H0 — Home

| Vị trí | Chuỗi |
|---|---|
| Tên | `CHESS COBOT` |
| Tiêu đề | `Đấu cờ với tay máy FR5` |
| Phụ | `Bạn đi quân thật trên bàn. Robot đi quân của nó.` |
| Nhãn độ khó | `Độ khó` |
| Giá trị | `Khó` (cố định — chỉ có một độ khó) |
| CTA | `BẮT ĐẦU` |
| Kết quả trước | `Bạn thắng · 34 nước` |
| Bàn cờ nhỏ | `Nhấn để phóng to bàn cờ` (tooltip/aria) |
| Bàn cờ lớn | `Nhấn để quay lại camera` |
| Camera chưa bật | `Chưa bật camera` · `Bật camera để xem góc nhìn bàn cờ` |
| Nút camera | `BẬT CAMERA` |
| Chọn camera | `Chọn camera` · `Bấm BẬT CAMERA` · `Không hỗ trợ camera` |
| Trạng thái camera | `Đang nhận hình` · `Chưa cấp quyền camera` · `Không tìm thấy camera` · `Camera đã ngắt` |
| Gear | `Cài đặt` (aria-label) |
| Power | `Thoát game` (aria-label) |

### D1 — Settings drawer / Cài đặt

| Nhãn | Mô tả phụ |
|---|---|
| `Cài đặt` | tiêu đề drawer |
| `Cài đặt` · `Thiết bị` · `Hướng dẫn` | tab |
| `Độ khó` | `Khó` (cố định) |
| `Giao diện` | `Sáng` / `Tối` |
| `Gợi ý nước đi` | `chấm các ô hợp lệ · nên tắt khi chơi thật` |
| `Hiện danh sách nước` | `panel phải` |
| `Hỏi lại khi đầu hàng` | `tránh bấm nhầm` |
| Footer | `Áp dụng ngay · ván đang chơi không đổi` |

### D2 — Settings drawer / Thiết bị

| Nhãn | Giá trị mẫu |
|---|---|
| `Camera` | `Chọn camera` (select) |
| `Trạng thái` | `Chưa bật` / `Đang nhận hình` |
| `BẬT CAMERA` | nút bật/quyền |
| `Robot` | `192.168.58.2 · speed 40% · ● kết nối` |
| `Middleware` | `127.0.0.1:8080 · ● kết nối` |
| `Engine` | `Stockfish · 2.0 s · skill 20` |
| Nút | `KIỂM TRA KẾT NỐI` |
| Hint | `Kỹ thuật viên: Ctrl+Shift+O` |

### D3 — Settings drawer / Hướng dẫn

1. `Đặt bàn cờ trong khung camera` — `Đủ 4 góc · không tay/vật cản`
2. `Đi quân của bạn trên bàn thật` — `Chỉ khi màn hình báo "Lượt của bạn"`
3. `Không chạm robot khi đang di chuyển` — `Nhấn DỪNG nếu cần`
4. `Bạn cầm Trắng · robot cầm Đen · robot đi sau`

### C1 — Calibrating

| Vị trí | Chuỗi |
|---|---|
| Tiêu đề | `ĐANG TÌM BÀN CỜ` |
| Hướng dẫn | `Đặt bàn cờ sao cho thấy đủ 4 góc trong khung.` |
| Gợi ý | `Đủ sáng · không tay/vật cản · camera cố định` |
| Rematch | `Xếp lại bàn cờ về thế ban đầu` |
| Nút | `HỦY` |

### P1 — Play

| Vị trí | Chuỗi |
|---|---|
| Lượt | `LƯỢT CỦA BẠN` |
| Người chơi | `Bạn · Trắng` / `FR5 · Đen` |
| Panel | `NƯỚC ĐI` · `QUÂN ĐÃ ĂN` |
| Camera panel | `CAMERA` · `Chưa bật` / `Đang nhận hình` |
| Trạng thái | `Camera: ổn định` · `Robot: sẵn sàng` |
| Nút | `Đầu hàng` (footer panel, chữ thường) · `TẠM DỪNG` · `DỪNG` |

### P2 — Robot

| Vị trí | Chuỗi |
|---|---|
| Lượt | `LƯỢT ROBOT` |
| Nước đi | `Đang đi: e7 → e5` |
| Status bar | `Robot đang di chuyển e7 → e5 …` |

### Z1 — Pause

`TẠM DỪNG` · `TIẾP TỤC` · `ĐẦU HÀNG` · `VỀ MÀN HÌNH CHÍNH` · `THOÁT GAME`

### G1 — Game over

| Kết quả | Tiêu đề |
|---|---|
| Người thắng | `BẠN THẮNG` |
| Robot thắng | `ROBOT THẮNG` |
| Hòa | `HÒA` |

Lý do: `Chiếu hết` · `Hết nước` · `Không đủ quân` · `Bạn đầu hàng` ·
`Hai bên đồng ý hòa` (tương lai).

### E1 — Error

| Mã | Tiêu đề | Gợi ý |
|---|---|---|
| `E_CAMERA` | `KHÔNG THẤY CAMERA` | `Kiểm tra cáp` · `Kiểm tra index camera` |
| `E_CALIBRATION` | `KHÔNG TÌM ĐỦ 4 GÓC BÀN CỜ` | `Đặt lại bàn cờ` · `Bỏ tay ra` · `Đủ sáng` |
| `E_ENGINE` | `KHÔNG KHỞI ĐỘNG ĐƯỢC STOCKFISH` | `Kiểm tra đường dẫn` · `Xem log` |
| `E_MIDDLEWARE` | `KHÔNG KẾT NỐI ĐƯỢC ROBOT` | `Middleware đang chạy?` · `IP robot 192.168.58.2` · `Cáp mạng` |
| `E_ROBOT_TIMEOUT` | `ROBOT KHÔNG XÁC NHẬN NƯỚC ĐI` | `Kiểm tra bàn cờ` · `Thử lại` |
| `E_UNKNOWN` | `CÓ LỖI XẢY RA` | `Xem log` · `Thử lại` |

Nút: `THỬ LẠI` · `HOME`. Chi tiết kỹ thuật chỉ hiện khi debug.

## 4. Số, ngày, toạ độ

| Loại | Định dạng | Ví dụ |
|---|---|---|
| Số nước | `Nước {n}` | `Nước 12` |
| Nước đi | `{from} → {to}` | `e7 → e5` |
| Thời gian | `{x} s`, 1 chữ số thập phân | `0.5 s` |
| Tọa độ | chữ thường, không dấu cách | `e4`, `h8` |
| Điểm | `Bạn {a} – {b} Robot` | `Bạn 3 – 1 Robot` |
| Ngày (nếu có) | `dd/MM/yyyy` | `18/11/2026` |

Ký hiệu cờ (SAN) giữ nguyên tiếng Anh: `e4`, `Nf3`, `O-O`, `Qxd5+`.

## 5. Trạng thái rỗng

| Chỗ | Hiển thị |
|---|---|
| Chưa có ván trước | ẩn thẻ "Ván trước" |
| Chưa có nước đi | `Chưa có nước đi` (14/20, text-3) |
| Chưa ăn quân | ẩn hàng quân đã ăn |
| Chưa kết nối | dot xám + `Chưa kết nối` |

Không dùng "N/A", "null", "undefined", "0".

## 6. Dialog xác nhận

| Tình huống | Tiêu đề | Nội dung | Nút |
|---|---|---|---|
| Đầu hàng | `Đầu hàng ván này?` | `Ván sẽ kết thúc và tính là bạn thua.` | `ĐẦU HÀNG` / `TIẾP TỤC CHƠI` |
| Rời ván | `Rời ván đang chơi?` | `Ván hiện tại sẽ kết thúc.` | `RỜI VÁN` / `Ở LẠI` |
| Thoát | `Thoát game?` | `Robot sẽ ngừng nhận lệnh.` | `THOÁT` / `Ở LẠI` |
| Chạy lại calibrate | `Chạy lại hiệu chuẩn?` | `Ván hiện tại sẽ dừng.` | `CHẠY LẠI` / `HỦY` |

Nút nguy hiểm đặt **dưới**, không phải nút mặc định.

## 7. Accessibility cho nội dung

- Icon button: `aria-label` trùng nhãn chữ ("Tạm dừng", "Thoát game").
- Bàn cờ: `role="grid"`, mỗi ô `aria-label="e4, tốt trắng"`.
- Vùng trạng thái lượt: `aria-live="polite"`.
- Progress: `role="progressbar"`, `aria-valuenow`.
- Không dùng "nhấn vào đây"; nhãn nói rõ hành động.

## 8. Kiosk

| Hành vi | Cách làm |
|---|---|
| Ẩn con trỏ | sau 5 s không tương tác |
| Chặn menu chuột phải | `contextmenu` preventDefault |
| Chặn bôi đen | `user-select: none` |
| Chặn kéo ảnh | `draggable=false` |
| Không scroll trang | `overflow: hidden` trên body |
| Ẩn scrollbar panel | scrollbar mảnh hoặc ẩn, vẫn cuộn được |
| Chặn zoom | `Ctrl+wheel` preventDefault |
| Toàn màn hình | Chrome/Edge `--kiosk --app=...` |

Không tự động thoát khi mất focus. Không hiện hộp thoại của trình duyệt.

## 9. Phím tắt

| Phím | Hành động |
|---|---|
| `Esc` | đóng overlay / mở pause |
| `Space` | pause/resume (khi đang chơi) |
| `Ctrl+Shift+O` | operator panel |
| `Ctrl+Shift+D` | dry-run (chỉ operator) |
| `F11` | fullscreen (nếu không kiosk) |

Không có phím tắt nào gửi lệnh robot.

## 10. Quản lý chuỗi

- Toàn bộ chuỗi nằm trong **một** file `strings.js` (object theo màn).
- Component không hardcode tiếng Việt.
- v1 chỉ tiếng Việt; số/ngày theo `vi-VN`.
- Khi thêm ngôn ngữ, chỉ thay file chuỗi, không sửa component.
