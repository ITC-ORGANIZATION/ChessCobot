# Task 05 — Middleware thành TCP server

> Model thực hiện: đọc `REVERSE_ENGINEERING_REPORT_VI.md` (phần middleware) và
> `ui-v1/05-api.md` §7 trước khi làm. Đọc kỹ `middleware/2025_09_30_robotic_middleware.py`.

## Mục tiêu

Biến middleware từ **TCP client** thành **TCP server** lắng nghe `127.0.0.1:8080`, để tiến
trình AI nối vào gửi lệnh nước đi. Giữ nguyên phần điều khiển robot.

## Hiện trạng

- `tcp_client()` (dòng ~742) đang `asyncio.open_connection(tcp_ip, 8080)` và `reader.read(1024)`.
- Đây là **client**, không phải server — cần đổi hướng.
- Có nhiều code MQTT chết (comment) + castle bị khoá (comment).
- Có bug en-passant (xem `REVERSE_ENGINEERING_REPORT_VI.md`).

## Yêu cầu

### 5.1 Server + framing

- Thay `asyncio.run(tcp_client())` bằng `asyncio.run(serve())` dùng `asyncio.start_server`
  trên `127.0.0.1:8080`.
- Mỗi message là **một dòng JSON kết thúc `\n`**: dùng `await reader.readline()`, bỏ dòng
  trống, `json.loads`, bọc try/except (dòng JSON hỏng → log + bỏ qua, **không crash**).
- Cho phép nhiều kết nối (mỗi client một task `handle_client`); v1 chỉ có 1 client (AI).

### 5.2 Xử lý message (theo `05-api.md` §7)

| type | Xử lý |
|---|---|
| `ai_identify` | log, gửi lại `{"type":"robot_identify","robot_id":"chess_robot_middleware"}` |
| `move` | đọc `move.type`, `from`, `to`, `from_piece`, `to_piece`, `goal_id`; dispatch |
| `fen` | **bỏ qua im lặng** |
| `estop` | dừng robot (gọi hàm dừng sẵn có / `robot.Stop()`), gửi `status: done` |

Dispatch theo `move.type` (giữ nguyên hàm hiện có):

- `move` → `await move_async(from_piece, _from, to_piece, to, goal_id)`
- `attack` → `await attack_async(from_piece, _from, to_piece, to, goal_id)`
- `castle` → **chỉ khi** chạy với flag `--allow-castle`; nếu không có flag → log "castle bị
  khoá" và gửi `error`; khi có flag thì `kingside_castle_async`/`queenside_castle_async` theo `to`.

### 5.3 Phản hồi về AI

Sau khi nhận `move`, gửi tuần tự (mỗi dòng JSON):

```jsonc
{"type":"status","goal_id":"...","state":"moving","progress":0.0}
{"type":"status","goal_id":"...","state":"done"}          // khi hàm move trả về
{"type":"error","goal_id":"...","code":"ROBOT_FAULT","message":"..."}  // nếu lỗi
```

- `progress` là ước lượng (có thể gửi 1–2 mốc trung gian), không bắt buộc chính xác.
- Dùng `writer.write(json.dumps(msg) + "\n")` + `await writer.drain()`.

### 5.4 Dọn dẹp & sửa bug

- Xoá toàn bộ **code MQTT chết** (các block comment `amqtt`/`pub_feedback`/`sub_robot_topics`…).
- Xoá `websockets` import nếu không dùng.
- **Giữ nguyên** các hàm điều khiển robot: `convert_chessboard_to_robot`,
  `attack_async`, `move_async`, `kingside_castle_async`, `queenside_castle_async`,
  `split_piece_color`, hằng số `PHOME`, `CELL_LENGTH`, `ROBOT_IP_ADDRESS`, `robot.SetSpeed(40)`.
- Sửa **bug suy luận màu quân khi en-passant** (chi tiết ở `REVERSE_ENGINEERING_REPORT_VI.md`);
  không đổi toạ độ.

### 5.5 Config

Thêm vào `middleware/config.yaml` (giữ key `cobot_parameters` hiện có):

```yaml
server:
  host: 127.0.0.1
  port: 8080
```

## Ràng buộc

- **Không sửa** `middleware/fairino/`.
- Không đổi toạ độ/speed.
- Log ra console.

## Tiêu chí nghiệm thu

1. Chạy `python 2025_09_30_robotic_middleware.py` → log "listening 127.0.0.1:8080", không nối
   ra ngoài như client cũ.
2. Gửi thử bằng script/`nc`:
   - `{"type":"ai_identify","ai_id":"chess_vision_ai"}` → nhận `robot_identify`.
   - `{"type":"fen","fen":"..."}` → không có phản hồi, không crash.
   - `{"type":"move","goal_id":"g1","move":{"type":"move","from":"e2","to":"e4","from_piece":"white_pawn","to_piece":null,"notation":"e4","results_in_check":false}}`
     → nhận `status moving` rồi `status done` (hoặc `error` nếu không có robot).
3. `{"type":"move", ..., "move":{"type":"castle", "to":"g1"}}` khi **không** `--allow-castle` →
   nhận `error`, không điều khiển robot.
4. Dòng JSON hỏng (`{bad json`) → log + bỏ qua, server vẫn sống.
5. Chạy `--allow-castle` → castle được dispatch tới `castle_async`.
