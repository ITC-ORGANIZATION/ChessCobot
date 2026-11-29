# Task 03 — GameState machine (nguồn sự thật)

> Model thực hiện: đọc `ui-v1/05-api.md` §4.1, §5 và `REVERSE_ENGINEERING_REPORT_VI.md`
> (mục liên quan `fen.py`) trước khi làm. Đọc kỹ `ChessRobot/fen.py` và `chessrobotAI.py`.

## Mục tiêu

Tạo một **state machine tường minh** là nguồn sự thật duy nhất của ván cờ, để HTTP API
(task 04) và UI (task 06) đọc. Hiện tại trạng thái nằm rải rác trong `fen.side`,
`fen.isCheck*`, `fen.FEN_last`.

## Hiện trạng

- `fen.py` giữ `side` ("w"/"b"), `FEN_last`, `isCheck/isCheckmate/isStalemate/isGameover`,
  `last_payload`, và `updateFEN()` là nơi đổi FEN + gửi nước đi qua `tcp_publish`.
- `chessrobotAI.py` điều khiển vòng lặp `playChess` và `getCorners`.

## Yêu cầu

### 3.1 `ChessRobot/game_state.py`

Định nghĩa phase (enum chuỗi) **đúng** theo `05-api.md` §5:

`MENU, CALIBRATING, READY, HUMAN_TURN, ROBOT_THINKING, ROBOT_MOVING, PAUSED, GAME_OVER, ERROR`

```python
class GameState:
    # fields: phase, screen, turn, number, difficulty("hard"),
    #         fen, last_move, moves[], captured{}, legal[]|None, check,
    #         pending{from,to,progress,eta_ms}|None, result|None, error|None
    def snapshot(self) -> dict          # trả dict đúng schema 05-api §4.1 (có _links để task 04 thêm)
    def apply_intent(self, intent: str, **kw) -> dict   # trả {"ok":bool, "phase":..., "error":...}
    def set_phase(self, phase) ...
    def set_error(self, code, title, hints) ...
```

Quy tắc chuyển pha (đúng `05-api.md` §5):

- `start` (từ MENU/GAME_OVER) → `CALIBRATING`; `recalibrate` → `CALIBRATING`.
- Calibrating xong (4 góc) → `READY`.
- Vision thấy nước người → `ROBOT_THINKING` → (engine chọn xong) → `ROBOT_MOVING`.
- `ROBOT_MOVING` kết thúc khi middleware báo `done` **và** vision xác nhận FEN khớp → `HUMAN_TURN`.
- `pause`/`resume`/`resign`/`rematch`/`home`/`quit`/`estop` — validate theo phase:
  - `pause` chỉ hợp lệ `READY/HUMAN_TURN/ROBOT_THINKING` (idempotent).
  - `resume` chỉ khi `PAUSED` (idempotent).
  - `resign` khi đang chơi (không khi `ROBOT_MOVING`) → `GAME_OVER`.
  - `rematch`/`home`/`quit` hợp lệ gần như mọi lúc.
  - `estop` mọi lúc → `PAUSED` + cờ `estop`.
- Intent sai pha → trả `{"ok":false, "error":{"code":"ILLEGAL_STATE", ...}}` (HTTP 409 do task 04 ánh xạ).

### 3.2 Đấu vào `fen.py` / `chessrobotAI.py`

- `fen.updateFEN()` khi đổi FEN → cập nhật `GameState` (`fen`, `side`, `turn`, `moves`,
  `last_move`, `captured`, `check`).
- `fen.sendOutput()` trả move → set `pending` khi bắt đầu gửi; clear `pending` khi xác nhận.
- **Sửa bug `last_payload`:** hiện `last_payload` bị gán cả khi gửi lỗi (dòng 488). Sửa: chỉ
  gán `self.last_payload = payload` **sau khi** `tcp_publish` thành công (có try/except quanh send).
- Chỉ gửi `legal` (nước hợp lệ) khi được yêu cầu (`?hints=1` ở task 04); `fen.getMoves()`
  đã có sẵn `board.legal_moves`.

### 3.3 Pending & xác nhận vision

- Khi AI gửi `move` cho middleware → `pending = {from,to,progress:0,eta_ms:null}`.
- Middleware gửi `status` progress → cập nhật `pending.progress`.
- Middleware `done` + `updateFEN` thấy FEN đã khớp nước dự kiến → clear `pending`, về `HUMAN_TURN`.
- Nếu `done` mà vision **không** khớp → set `error = VISION_UNSTABLE`.

## Ràng buộc

- **Không viết lại** logic `checkFEN`/`checkRecog`/`isMove`/`checkQueenKing`/`getFEN`.
  Chỉ thêm cập nhật `GameState` quanh chúng.
- `GameState` phải thread-safe (lock) vì HTTP server (task 04) đọc từ thread khác.
- `difficulty` luôn `"hard"`.

## Tiêu chí nghiệm thu

1. Unit-test đơn giản (script tạm, không cần framework): `GameState` chuyển đúng các phase
   theo bảng; intent sai phase trả `ILLEGAL_STATE`.
2. Chạy `chessrobotAI.py` với file video: `GameState.snapshot()` đổi `fen`/`moves`/`turn`
   đúng khi vision phát hiện nước.
3. `last_payload` không còn gán khi gửi lỗi (in log kiểm chứng).
4. `snapshot()` ra dict có đủ các key trong `05-api.md` §4.1 (trừ `_links`).
