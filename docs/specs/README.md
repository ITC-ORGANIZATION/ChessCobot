# Specs — Task để triển khai (dành cho model khác thực hiện)

Đây là bộ **spec từng task**, mỗi file `.md` là một nhiệm vụ độc lập, tự mô tả đủ để một
model khác đọc và **tự viết code** mà không cần toàn bộ ngữ cảnh hội thoại.

## Nguồn thiết kế (đọc trước)

Trước khi làm bất kỳ task nào, model thực hiện **phải đọc 2 tài liệu thiết kế**:

- `ui-v1/05-api.md` — thiết kế API RESTful (resource, endpoint, schema, mã lỗi, state machine).
- `ui-v1/06-camera.md` — thiết kế luồng camera (config cross-platform, MJPEG, view raw/ai, ghi hình).
- `REVERSE_ENGINEERING_REPORT_VI.md` — báo cáo ngược mã nguồn hiện tại (bug, dead code, cấu trúc).

## Thứ tự thực hiện & phụ thuộc

```
01 camera config + capture
        │
02 FramePublisher + ghi hình (phụ thuộc 01)
        │
03 GameState machine (phụ thuộc hiểu fen.py; độc lập với 01/02)
        │
04 REST API server (phụ thuộc 01, 02, 03)
        │
06 UI wiring (phụ thuộc 04)

05 middleware TCP server (độc lập hoàn toàn — làm song song được)
```

| # | File | Nội dung |
|---|---|---|
| 01 | [01-camera-capture-config.md](01-camera-capture-config.md) | `config.yaml` + mở camera cross-platform + 1080p→640 |
| 02 | [02-frame-publisher-recording.md](02-frame-publisher-recording.md) | `FramePublisher` + ghi hình/video làm data tuning model |
| 03 | [03-game-state-machine.md](03-game-state-machine.md) | `GameState` + phase + intent, đấu vào `fen.py` |
| 04 | [04-rest-api-server.md](04-rest-api-server.md) | HTTP RESTful server + MJPEG + static UI |
| 05 | [05-middleware-tcp-server.md](05-middleware-tcp-server.md) | middleware thành TCP server |
| 06 | [06-ui-wiring.md](06-ui-wiring.md) | đấu UI prototype vào API thật |

## Quy ước chung (áp dụng mọi task)

1. **Không sửa** `middleware/fairino/` (SDK của hãng).
2. **Không viết lại** logic nhận diện cờ trong `fen.py` (FEN reconciliation, `checkFEN`,
   `updateFEN`, `isMove`, `checkQueenKing`…). Chỉ thêm "móc" (hook) phát trạng thái ra ngoài.
3. **Không đổi** toạ độ/tốc độ robot trong middleware (`PHOME`, `CELL_LENGTH=40`,
   `SetSpeed(40)`, `convert_chessboard_to_robot`, `attack_async`, `move_async`, `castle_async`).
4. **Log chỉ ra console** (`print`/`logging` ra stdout); **không** ghi file log.
5. **Độ khó duy nhất là `hard`** — không thêm easy/normal/hard.
6. Camera: **một `VideoCapture`, một `cam.read()`, chia sẻ frame** — không mở 2 lần.
7. API theo `ui-v1/05-api.md` (RESTful, `/api/v1`, RFC 7807). Không WebSocket, không npm/build.
8. Đường dẫn tuyệt đối (Stockfish, models) phải đọc từ `config.yaml`, không hardcode.
9. Mỗi task kết thúc bằng **tiêu chí nghiệm thu** — model thực hiện phải tự chạy và báo cáo
   kết quả theo đúng mục đó.
10. Không tự ý mở rộng phạm vi ngoài mục "Yêu cầu" của task.
