# Báo cáo Reverse Engineering — chessRobot / E2E Chess Cobot

- **Ngày:** 14/11/2026
- **Phạm vi:** `/mnt/d/Workspaces/25_10_16 chessRobot`
- **Phương pháp:** sequential-thinking (phân rã 5 nhóm việc) + đọc source + đối chiếu git history + REA trên artifact đóng gói (`.pt`, `.pyd`, `.so`, `.pyc`, JS bundle).
- **Nguyên tắc trình bày:** mọi kết luận được gắn nhãn **[Quan sát]**, **[Suy luận]** hoặc **[Chưa xác minh]**. Không có quan sát runtime với phần cứng thật trong báo cáo này.

> **Lưu ý về bằng chứng REA:** các `evidence_id` bên dưới chỉ tồn tại trong phiên MCP hiện tại. Toàn bộ evidence đã được export sang `rea_tmp/rea-evidence-bundle.json` (35.7 MB, 15 records). REA chỉ chứng minh sự tồn tại/cấu trúc tĩnh của artifact, không chứng minh hành vi runtime.

> **Cập nhật sau báo cáo:** pipeline A-B-C-D đã được dựng lại trong `ChessRobot/abcd/` + `ChessRobot/chessrobotABCD.py`. Các file cũ (`server.js`, middleware, frontend) đã được **revert về đúng trạng thái trước khi tích hợp**, nên các finding #1/#2/#7 dưới đây vẫn đúng với code hiện tại. Pipeline mới tự tương thích với relay/middleware gốc bằng cách tách FEN-only và robot command thành hai TCP write cách nhau ~0.2 s.

---

## 1. TL;DR

**[Quan sát]** Repo là một hệ thống cờ vua tự động gồm **3 tiến trình chính** và **1 UI tùy chọn**:

1. **ChessRobot (Python/OpenCV/YOLOv8/Stockfish)** — nhìn bàn cờ, nhận diện quân, tạo FEN, tính nước đi, gửi JSON qua TCP `127.0.0.1:8080`.
2. **robot-chess backend (Node.js)** — TCP hub cổng `8080`, WebSocket hub cổng `8081` (fallback `8083/8084` và `8085–8087`), chuyển message giữa AI, robot middleware và frontend.
3. **middleware (Python asyncio + Fairino SDK)** — nhận lệnh di chuyển, đổi toạ độ bàn cờ sang toạ độ Cartesian, điều khiển tay máy Fairino FR5 qua XML-RPC `20003` + realtime socket `20004`.
4. **Vue 3 + chess.js frontend (tùy chọn)** — hiển thị bàn cờ/FEN/lịch sử, có thể gửi lệnh robot. Frontend **không được track trong git** ở working tree hiện tại.

**[Suy luận]** Luồng end-to-end đầy đủ **chỉ được nối đúng cho mode 1** (người chơi cầm Trắng đi trước, robot cầm Đen). Các mode 2–4 không kích hoạt được nước đi đầu của robot hoặc không gọi Stockfish. Castling bị comment ở middleware; promotion và en passant không có đường xử lý đầy đủ.

**[Quan sát]** Có nhiều lỗi tích hợp nghiêm trọng nếu bật frontend:
- `RobotCommand.vue` nhận `ai_move_executed` rồi **gửi lại** lệnh robot, trong khi server đã gửi lệnh đó → mỗi nước AI có thể chạy 2–3 lần (1 từ server + 1–2 từ frontend).
- `ChessBoard.vue` và `RobotCommand.vue` **mỗi component gọi `webSocketService.connect()`**, tạo 2 WebSocket và làm sự kiện bị nhân đôi.
- TCP framing không buffer theo newline → dữ liệu bị chia/gộp chunk có thể làm `JSON.parse`/`json.loads` thất bại và middleware thoát.

**[Quan sát]** Artifact đáng chú ý:
- 4 model YOLO: corner (4 class), pieces (12 class), hand (2 class: `human`, `robot`), best25e (12 class).
- Bản build Cython `Robot.cp312-win_amd64.pyd` chỉ **35,328 byte**, không chứa chuỗi method (`MoveL`, `MoveGripper`, ...), trong khi bản `cp310` là **3,420,160 byte** và có đủ method → bản CPython 3.12 nhiều khả năng là **stub/incomplete build**.
- File `.so` Linux 32 MB trong git HEAD exports `PyInit_Robot` và `__pyx_module_is_main_Robot`.
- Bundle `frontend/dist` **không khớp** với `frontend/src` hiện tại (bundle dùng logic bàn cờ đơn giản, không có chess.js).

---

## 2. Phương pháp và mức độ tin cậy

### 2.1 Nguồn bằng chứng

| Nguồn | Dùng để | Độ tin cậy |
|---|---|---|
| Source code hiện tại | Hành vi dự kiến, luồng điều khiển, hằng số | Cao, nhưng có thể khác runtime |
| Git HEAD / git history | Phiên bản gốc, file đã xóa, README gốc | Cao |
| REA static analysis | Cấu trúc `.pt`, `.pyd`, `.so`, `.pyc`, JS bundle | Cao cho cấu trúc tĩnh; không chứng minh runtime |
| Trích xuất pickle trực tiếp | Class names, epoch, batch, imgsz, dataset path | Trung bình–cao (metadata self-reported) |
| Chạy thử | Không chạy camera/robot thật | — |

### 2.2 Những gì **không** được chứng minh

- Không chứng minh robot thực sự chạy đúng quỹ đạo.
- Không chứng minh model detect đúng trên bàn cờ thật.
- Không chứng minh frontend đã từng được deploy.
- Không chứng minh `cp312.pyd` được dùng (rất có thể không).
- Không đo được độ chính xác (mAP, precision/recall) của model.

### 2.3 Phân rã công việc (sequential-thinking)

Pipeline phân tích được chia thành 5 nhóm việc, có kiểm tra chéo và reflect lại:

1. **Inventory repo & component map** — liệt kê file, git state, entry point, phân loại source/generated/artifact.
2. **Reverse vision/AI pipeline** — camera → YOLO → homography → FEN → Stockfish → TCP payload.
3. **Reverse robot middleware & Fairino SDK** — TCP loop, coordinate transform, motion sequences, SDK channels.
4. **Reverse web stack & protocol** — Node TCP/WS routing, message catalog, Vue/chess.js state.
5. **Inspect shipped artifacts with REA & report** — `.pt`, `.pyd`, `.so`, `.pyc`, JS bundle; đối chiếu với source.

Sau khi hoàn thành, `reflect_task` được dùng để kiểm tra tính nhất quán: các kết luận đều được gắn nhãn quan sát/suy luận/chưa xác minh, và các unknown được giữ lại thay vì suy đoán quá mức.

---

## 3. Bản đồ repo

### 3.1 Cây thư mục và vai trò

| Đường dẫn | Vai trò | Entry point | Trạng thái git |
|---|---|---|---|
| `ChessRobot/` | AI thị giác + Stockfish + TCP client | `chessrobotAI.py` | Có file tracked + nhiều file untracked |
| `ChessRobot/models/` | 4 model YOLO `.pt` | — | Untracked / bị ignore |
| `ChessRobot/core/` | Module chess mapping/processing/stockfish/reasoner | — | Tracked |
| `ChessRobot/chess_utils/` | Pipeline module hóa (detection/processing/visualization) | — | Tracked (15 file) |
| `ChessRobot/network/` | TCP client, WebRTC/WebSocket client (gần như không dùng) | — | Tracked |
| `middleware/` | Điều khiển tay máy Fairino | `2025_09_30_robotic_middleware.py` | Tracked + modified |
| `middleware/fairino/` | Fairino SDK (Python + build Cython) | `Robot.py` | Tracked + modified |
| `middleware/fairino.bak/` | Bản SDK backup, **mới hơn** bản chính | `Robot.py` | Untracked/backup |
| `middleware/models/` | Bản sao 4 model YOLO | — | Untracked |
| `software/robot-chess/backend/` | Node TCP/WS relay | `server.js` | Tracked + modified |
| `software/robot-chess/frontend/` | Vue 3 + chess.js UI | `src/main.ts` | **Untracked** (không có trong git) |
| `run.bat` | Khởi động 3 cửa sổ Windows | — | Tracked |
| `README.md` (root) | README gốc upstream | — | **Bị xóa ở working tree**, còn trong HEAD |

### 3.2 Kích thước và trùng lặp

**[Quan sát]**
- `ChessRobot/` ~1.2 GB, trong đó `.venv` ~968 MB, models ~155 MB, test videos ~54 MB.
- `middleware/` ~347 MB, trong đó `models` ~155 MB và build Cython ~80 MB.
- `software/` ~83 MB (chủ yếu `node_modules` + `dist`).
- 4 model trong `ChessRobot/models/` và `middleware/models/` **trùng hash tuyệt đối**:

| Model | SHA-256 | Kích thước |
|---|---|---|
| `modelCorner.pt` | `8b99428bf74dc26995d72cdf31ee4c0fab46a7dfd4dc549d675ef3bce798b657` | 52,032,587 B |
| `modelPiece.pt` | `0c3aade917711f3f7c4459f66bfccce210bee9e48517f46a93bdda1ede52bf9e` | 52,018,443 B |
| `best25e_2712.pt` | `566f7ec59ec69398c8b6d3858454c6149ea7be950fa21b4828ac620ac8dfa5f2` | 52,015,051 B |
| `modelHand.pt` | `c72726700b2aaf01dcd19db331b0f96d76472a617a6d961c9f8f06f344cdce47` | 6,235,811 B |

**[Suy luận]** `middleware/models/` là bản copy không được middleware dùng (middleware không import YOLO). Có thể xóa để giảm ~155 MB.

### 3.3 Trạng thái git

**[Quan sát]**
- Remote: `https://github.com/WHT413/E2E_ChessCobotSystem`.
- 3 commit gần nhất đều ngày `2026-03-04`: initial commit + 2 fix README.
- Working tree có **61 mục dirty/untracked** tại thời điểm khảo sát (trước khi thêm báo cáo này và evidence bundle).
- Root `.gitignore` và `ChessRobot/.gitignore` bị xóa ở working tree → nhiều file local (models, `.venv`, `__pycache__`, frontend) trở thành untracked.
- `middleware/chess_game_show.py` (2,090 dòng) và `middleware/socket_server_manager.py` (210 dòng) có trong HEAD nhưng bị xóa ở working tree.
- `middleware/fairino/Robot.cpython-36m-x86_64-linux-gnu.so` (32 MB, ELF) có trong HEAD nhưng bị xóa ở working tree.
- Frontend hiện tại **không có trong git** (`git ls-files software/robot-chess/frontend` = 0). README gốc nói frontend "excluded from this repository".

### 3.4 Các thay đổi local đáng chú ý (so với HEAD)

**[Quan sát]** `git diff --ignore-space-at-eol` cho thấy các thay đổi thực chất:
- `ChessRobot/chessrobotAI.py`: đổi comment sang tiếng Việt; camera index `2 → 1`.
- `middleware/2025_09_30_robotic_middleware.py`:
  - Thêm `PHOME = [150.249, 194.608, 291.979, 179.195, -8, -48.775]`.
  - Thay toạ độ `p0..p7` cũ bằng `PHOME`/`default_z`.
  - **Comment toàn bộ nhánh `castle`** trong TCP loop.
- `middleware/fairino/Robot.py`: SDK version `2.1.4 → 2.1.7`, robot `3.8.4 → 3.8.7`; nhiều thay đổi API.
- `middleware/fairino.bak/Robot.py`: SDK `2.2.0`, robot `3.9.0` (mới hơn bản chính).
- `software/robot-chess/backend/server.js`: chủ yếu đổi comment sang tiếng Việt.

**[Suy luận]** Đây là một bản clone đang được hiệu chỉnh tại chỗ (calibration + SDK upgrade), chưa commit. `PHOME` mới và việc tắt castle cho thấy nhóm đang chuyển sang một hệ toạ độ/pose khác và chưa hiệu chỉnh lại castle.

### 3.5 Tiến hóa theo git/working tree

**[Suy luận]** Dựa trên file hiện có, file bị xóa trong HEAD và cấu trúc module, có thể phác họa lịch sử:

1. **Prototype all-in-one:** `middleware/chess_game_show.py` — OpenCV UI, 3 YOLO model, A-B-C-D protocol, digital twin, Stockfish, TCP client.
2. **Tách module:** `ChessRobot/chessrobotO.py` + `core/` + `chess_utils/` — board/piece detector, mapper, FEN converter, visualizer; vẫn còn `fixed_corners` (missing).
3. **Production đơn giản hóa:** `ChessRobot/chessrobotAI.py` + `fen.py` + `corners.py` + `hand.py` + `piece.py` — pipeline hiện tại, ít module hơn.
4. **Middleware:** `socket_server_manager.py` (CLI thủ công) → `middleware.py` (move đơn giản, không gripper) → `2025_09_30_robotic_middleware.py` (move/attack/castle đầy đủ).
5. **Relay:** test client `test-client.js` / `test-ai-move-client.js` → `server.js` TCP+WS.
6. **UI:** `dist` (board đơn giản) → `src` (chess.js, promotion, external FEN) — frontend không được track.

---

## 4. Kiến trúc runtime

### 4.1 Sơ đồ

```
┌──────────────────────────────┐
│ Camera (USB/IP)              │
│  cv2.VideoCapture(1)         │
└──────────────┬───────────────┘
               │ frame 640x480, rotate 180
               ▼
┌──────────────────────────────┐
│ ChessRobot/chessrobotAI.py   │
│  Corner YOLO → Piece YOLO    │
│  Hand YOLO → pause           │
│  Homography → 8x8 grid       │
│  FEN + python-chess          │
│  Stockfish → JSON            │
└──────────────┬───────────────┘
               │ TCP JSON :8080
               ▼
┌──────────────────────────────┐        WebSocket :8081
│ robot-chess/backend/server.js│◄──────────────────────────┐
│  TCP hub + WS hub            │                           │
└──────────────┬───────────────┘                           │
               │ TCP JSON :8080 (robot command)            │
               ▼                                           │
┌──────────────────────────────┐                           │
│ middleware/2025_09_30...py   │                           │
│  asyncio TCP client          │                           │
│  chess → Cartesian           │                           │
│  MoveL / MoveGripper         │                           │
└──────────────┬───────────────┘                           │
               │ Fairino SDK                               │
               │ XML-RPC :20003, realtime :20004           │
               ▼                                           │
┌──────────────────────────────┐                           │
│ Fairino FR5 robot arm        │                           │
└──────────────────────────────┘                           │
                                                           │
┌──────────────────────────────┐                           │
│ Vue frontend (tùy chọn)      │───────────────────────────┘
│  ChessBoard, MoveHistory,    │
│  RobotCommand, CameraView    │
└──────────────────────────────┘
```

### 4.2 Port và giao thức

| Thành phần | Port | Giao thức | Ghi chú |
|---|---|---|---|
| Node TCP hub | `8080` | TCP, JSON xuống dòng | AI + middleware + test client |
| Node TCP fallback | `8083`, `8084` | TCP | Nếu 8080 bận |
| Node WebSocket | `8081` | WS | Frontend |
| Node WS fallback | `8085`, `8086`, `8087` | WS | Nếu 8081 bận |
| Fairino RPC | `20003` | XML-RPC | Gửi lệnh điều khiển |
| Fairino realtime | `20004` | TCP binary | Nhận state packet, header `0x5A5A` |
| Fairino text command | `8080` (trên IP robot) | TCP text | Một số lệnh JOG/stop/pause |
| Fairino file transfer | `20010`, `20011` | TCP file | Upload/download Lua, log, firmware |

### 4.3 Khởi động

`run.bat` mở 3 cửa sổ:

```bat
start "SERVER JS" /D "%WORK_DIR%\software\robot-chess\backend" cmd /k "node server.js"
start "MIDDLEWARE" /D "%WORK_DIR%\middleware" cmd /k "python 2025_09_30_robotic_middleware.py"
start "BACKEND AI" /D "%WORK_DIR%\ChessRobot1" cmd /k "call conda activate chess_board && python chessrobotAI.py"
```

**[Quan sát]** `%WORK_DIR%\ChessRobot1` **không tồn tại**; thư mục thật là `ChessRobot`. Đây là lỗi path rõ ràng.

**[Suy luận]** Vì 3 tiến trình được start song song, middleware có thể kết nối TCP trước khi Node server listen xong. Middleware không có retry → có thể thoát ngay với `ConnectionRefusedError`.

---

## 5. Subsystem A — Vision/AI (`ChessRobot`)

### 5.1 Entry point và vòng lặp

**`ChessRobot/chessrobotAI.py`** (167 dòng) là entry point hiện tại.

- `main()` (dòng 127–166):
  - Load `Piece("models/best25e_2712.pt")`.
  - Load `Hand("models/modelHand.pt")`.
  - Load `Corner("models/modelCorner.pt", 1)`.
  - `FEN(1)` — mode 1.
  - Stockfish path hardcode `D:\Workspaces\chess - Copy\stockfish\stockfish-windows-x86-64-avx2.exe`.
  - TCP client `127.0.0.1:8080`; gửi `ai_identify`.
  - `cv2.VideoCapture(1)`.
  - `getCorners()` lặp đến khi đủ 4 góc.
  - `playChess()`.

- `playChess()` (dòng 88–125):
  1. Đọc frame.
  2. `piece.processFrame(frame)` → resize 640×480 + rotate 180 + vẽ detection.
  3. `fen.getFEN(...)` → FEN mới hoặc `None` nếu tay/robot che bàn.
  4. `await fen.updateFEN(...)` → reconcile + gửi TCP.
  5. Render FEN bằng `render_fen`.
  6. In trạng thái check/checkmate/stalemate/gameover.
  7. `cv2.imshow` + `q` để thoát.

**[Quan sát]** `sendOutput()` trong `chessrobotAI.py` (dòng 38–86) là bản trùng lặp và **không được dùng**; logic thật nằm trong `fen.py`.

### 5.2 Tiền xử lý camera

**[Quan sát]**
- `Corners.processFrame` (dòng 12–23): resize `(640, 480)`, rotate `ROTATE_180`, rồi resize theo `ratio` (hiện `ratio=1`).
- `Piece.processFrame` (dòng 57–64): resize `(640, 480)`, rotate `ROTATE_180`, vẽ detection.
- `Hand.detectHand` không resize/rotate; nó nhận frame đã qua `Piece.processFrame`.
- `calib_camera.py` rotate `ROTATE_90_CLOCKWISE` — **khác** với pipeline chính (180°). Đây là tool calibration riêng, có thể gây nhầm.

### 5.3 Corner detection

**`ChessRobot/corners.py`**

- Model classes: `white_left`, `white_right`, `black_left`, `black_right` (từ `modelCorner.pt`).
- `getCorners(frame, id)` (dòng 100–149):
  - `xC = 300 / ratio`, `yC = 250 / ratio` — tâm gần đúng của ảnh 640×480.
  - Chạy YOLO với `conf=0.5`, `iou=0.5`.
  - Mỗi box lấy tâm `((x1+x2)//2, (y1+y2)//2)`.
  - Nếu `id == 1`: `normalCorners1`; ngược lại `normalCorners2`.
- `normalCorners2` (dòng 60–90) map theo góc phần tư:
  - `x<xC, y<yC` → `top_right`
  - `x<xC, y>yC` → `top_left`
  - `x>xC, y<yC` → `bottom_right`
  - `x>xC, y>yC` → `bottom_left`
- Yêu cầu **đủ 4 label**, nếu không trả `None`.

**[Suy luận]** `normalCorners2` giả định camera bị xoay 180° so với hướng bàn cờ chuẩn. Nếu camera không xoay 180°, nhãn góc sẽ sai và homography sẽ lật bàn.

### 5.4 Hand detection

**`ChessRobot/hand.py`**

- Model classes: `human`, `robot` (từ `modelHand.pt`).
- `calBoardArea` (dòng 11–31):
  - Lấy bounding box của 4 góc, mở rộng **20%** mỗi phía.
- `detectHand` (dòng 41–58):
  - Chạy YOLO `conf=0.5`, `iou=0.5`.
  - Nếu **bất kỳ** box nào (human hoặc robot) giao với board area → `True`.
- `FEN.getFEN` (dòng 320–341) trả `None` nếu `handBoard` → **dừng cập nhật FEN** khi có tay/robot trong vùng bàn.

**[Suy luận]** Vì model có class `robot`, tay máy cũng được coi là "hand". Đây là thiết kế có chủ ý: tránh đọc bàn cờ khi robot đang di chuyển. Nhưng nếu model không nhận ra tay máy ở một số pose, AI có thể đọc trạng thái trung gian.

### 5.5 Piece detection

**`ChessRobot/piece.py`**

- 12 class: `white_pawn`, `white_knight`, `white_bishop`, `white_rook`, `white_queen`, `white_king`, `black_*`.
- `detectPieces` (dòng 29–44):
  - YOLO `conf=0.50`, `iou=0.5`.
  - Trả list `{class_name, confidence, box:[x1,y1,x2,y2]}`.
- `processFrame` (dòng 57–64): resize/rotate + visualize.

### 5.6 Homography và grid mapping

**`ChessRobot/core/chess_mapping.py`**

- `create_homography_mapping(corners, orig_img, proc_size)` (dòng 75–119):
  - `dst_pts` = `[0,0]`, `[W,0]`, `[W,H]`, `[0,H]` với `proc_size` mặc định `(640, 640)`.
  - `src_pts` = `top_left`, `top_right`, `bottom_right`, `bottom_left`.
  - `homography` = `findHomography(dst, src)` (board → image).
  - `inv_homography` = `findHomography(src, dst)` (image → board).
- `map_pieces_to_board_space` (dòng 121–169):
  - Lấy **bottom-center** của box: `(x1+x2)/2, y2` (dòng 256–269).
  - `perspectiveTransform` bằng `inv_homography`.
  - Lưu `board_coords`.
- `assign_pieces_to_cells` (dòng 171–235):
  - `cell_col = int(board_x / (W/8))`, `cell_row = int(board_y / (H/8))` (dòng 287–310).
  - Nếu cell đã có quân: giữ quân có **confidence cao hơn** (dòng 352–368).
  - Hỗ trợ xoay 0/90/180/270 (dòng 429–440).
- `proc_size` lấy từ `ChessProcessor.get_processing_size()` → `config.yaml` `processing.output_size` = `[640, 640]` (dòng 164–171).

**[Suy luận]** Bottom-center là điểm neo hợp lý cho quân cờ đứng, vì tâm box bị lệch theo chiều cao quân. Tuy nhiên, với quân bị che một phần, bottom-center có thể rơi vào ô bên cạnh.

### 5.7 FEN generation

**`ChessRobot/fen.py`**

- `FEN.__init__(id)` (dòng 16–47):
  - `NAME_TO_SYM`: map 12 class → ký hiệu FEN.
  - `self.side` khởi tạo:
    - mode 1: FEN trắng đi trước, `side="b"`.
    - mode 2: FEN đen đi trước, `side="w"`.
    - mode 3: FEN bàn lật, trắng đi trước, `side="b"`.
    - mode 4: FEN bàn lật, đen đi trước, `side="w"`.
- `getFEN(frame, cornersH, hand, piece)` (dòng 320–341):
  - Nếu corner `None` → lỗi.
  - Nếu hand trong bàn → `None`.
  - Detect pieces → homography → assign cells.
  - `normalBoard` → 8×8 ký hiệu.
  - `Board2FEN` → phần board.
  - **FEN đầy đủ:** `f"{FEN_board} {self.side} - - 0 1"` — side lấy từ `self.side`, không lấy từ `chess.Board.turn`.

**[Quan sát]** FEN được tạo với **castling `-`, en passant `-`, halfmove `0`, fullmove `1`** cố định. Không có thông tin castling/en passant thật.

### 5.8 FEN reconciliation — trái tim của pipeline

Đây là phần phức tạp nhất và cũng nhiều heuristic nhất.

#### `getChange(fen)` (dòng 209–221)

So sánh từng ô giữa `self.FEN_last` và FEN mới:
- Trả `(len(change), change)` với `change = [(square, old_piece, new_piece), ...]`.
- Chỉ so sánh **piece placement**, bỏ qua side/castling/en passant.

#### `checkQueenKing(fen)` (dòng 265–297)

- Đếm `Q`, `K`, `q`, `k` trong FEN mới.
- Nếu phát hiện bất thường (nhiều king / thiếu queen / nhiều queen), in cảnh báo.
- Với các ô thay đổi mà cả quân cũ và quân mới đều là `K/k/Q/q`, **khôi phục quân cũ** từ `FEN_last`.
- Trả FEN đã sửa.

#### `checkRecog(fen)` (dòng 299–314)

- Gọi `checkQueenKing`.
- Với mọi ô thay đổi mà cả quân cũ và mới **cùng màu** (cùng tập `KQBNRP` hoặc `kqbnrp`), khôi phục quân cũ.
- Mục đích: sửa lỗi nhận diện quân cùng màu (ví dụ white_rook bị nhận thành white_bishop).

#### `isMove(sq1, p11, p12, sq2, p21, p22)` (dòng 163–207)

Phân loại cặp ô thay đổi:

| Điều kiện | Kết quả | Ý nghĩa |
|---|---|---|
| `p12=="" && p21=="" && p11==p22` | `1` | Move |
| `p11=="" && p22=="" && p12==p21` | `1` | Move (ngược chiều) |
| `p11=="" && p22==p12 && p21==""` | `2` | Attack |
| `p22=="" && p12==p21` | `2` | Attack |
| `p12=="" && p11==p22` | `2` | Attack |
| `p12=="" && p21=="" && (p11,p22 là K/Q)` | `3` | Move recog error |
| `p11=="" && p22=="" && (p12,p21 là K/Q)` | `5` | Move recog error |
| `p11=="" && p21=="" && (p12,p22 là K/Q)` | `4` | Attack recog error |
| `p22=="" && (p12,p21 là K/Q)` | `6` | Attack recog error |
| `p21=="" && (p11,p22 là K/Q)` | `8` | Attack recog error |
| `p12=="" && (p11,p22 là K/Q)` | `10` | Attack recog error |
| còn lại | `0` | Không phân loại |

#### `checkFEN(fen)` (dòng 343–448)

1. `moves = self.getMoves()` — legal moves từ `FEN_last`.
2. `fenC = self.checkRecog(fen)` — sửa lỗi nhận diện.
3. `getChange(fenC)` — danh sách ô thay đổi.
4. Duyệt từng cặp `(i,j)` chưa dùng:
   - `isMove(...)` → `1/2/3/4/5/6/8/10`.
   - Gọi `checkLegalMove(sqI, sqJ, moves)` — thử `UCI(sqI+sqJ)` và `UCI(sqJ+sqI)`.
   - Với recog error (3/5/4/6/8/10): patch `boardN` bằng quân cũ ở ô đích/nguồn.
   - Đánh dấu cặp đã dùng, `state=1`, break.
5. Nếu còn ô lẻ (`state==0`):
   - Nếu `pieceIN == ""` → "Missing" → khôi phục quân cũ.
   - Ngược lại → "Recog Err" → chấp nhận quân mới.
6. `fenN = boardN.fen()`.
7. `self.checkChange(fenN)` — phân loại lại change theo `change[0]/[1]/[2]`.
8. Trả `(fenN, checkMove)`.

**[Quan sát]** `checkMove` chỉ phản ánh lần kiểm tra **cuối cùng**, không phải "tất cả các cặp đều hợp lệ". Nếu có nhiều cặp, kết quả có thể phụ thuộc thứ tự.

#### `updateFEN(fen, stockfish, tcp_client)` (dòng 450–490)

Điều kiện chấp nhận:
- `len(change[0]) > 1` hoặc `len(change[1]) > 1` hoặc `len(change[2]) > 1` → **không** cập nhật.
- Ngoại lệ castling: nếu `change[0]` và `change[2]` rỗng, `change[1]` có đúng **2** cặp, và trong 4 quân có `K/k/R/r` → cho phép.
- Nếu `not self.checkMove` → **không** cập nhật.
- Nếu board part thay đổi và `check`:
  - `self.FEN_last = FEN_check`.
  - `self.changeSide()`.
  - `showStatus()`.
  - Nếu `self.side == "w"` → `payload = self.sendOutput(stockfish)`.
  - Nếu `self.side == "b"` → `payload = {"fen_str": self.FEN_last}`.
  - Nếu `payload != self.last_payload` → gửi TCP.
  - Lưu `last_payload`.

**[Suy luận quan trọng]** `self.side` là một **cờ parity**, không phải "lượt của ai" theo đúng nghĩa:
- Mode 1: `side` bắt đầu `"b"`; sau nước người chơi → `"w"` → gọi Stockfish. FEN gửi cho Stockfish có side `"b"` (lấy từ `self.side` trước khi flip), nên Stockfish tính nước cho **Đen** — đúng với robot Đen.
- Mode 4 (người chơi Đen): sau nước người chơi → `side` `"b"` → **không** gọi Stockfish → robot không đi.
- Mode 2/3 (robot đi trước): không có thay đổi bàn cờ lúc khởi động → không có trigger → robot không đi.

**Kết luận:** chỉ mode 1 có đường đi đầy đủ. Đây là **[Suy luận]** dựa trên luồng code, rất mạnh nhưng chưa test runtime.

#### Castling heuristic

- `updateFEN` cho phép 2 cặp move nếu có `K/k/R/r`.
- Không kiểm tra:
  - King và rook có đúng ô không.
  - Có quyền castling không.
  - Đường đi có bị chặn/chiếu không.
- `sendOutput` gửi `to` = ô đích của **king** (g1/c1/g8/c8), không phải ô rook.
- Middleware castle (bị comment) lại kỳ vọng `to` = ô rook (h1/a1/h8/a8) theo comment trong `chess_game_show.py`.

**Kết luận:** castling bị sai protocol ở ít nhất 2 chỗ, và hiện bị disable ở middleware.

#### En passant

- `sendOutput` phân loại `board.is_en_passant(bestmove)` là `"attack"`.
- `to_piece = board.piece_at(to_sq)` — với en passant, ô đích trống → `None`.
- Middleware `attack_async` gọi `split_piece_color(to_piece)` → `None.split("_")` → **AttributeError**.

**Kết luận:** en passant sẽ crash middleware nếu Stockfish chọn.

#### Promotion

- `sendOutput` không có nhánh `promotion`; nếu nước là promotion không capture, `mv_type="move"`; nếu capture, `"attack"`.
- Payload không chứa quân promotion.
- Middleware chỉ di chuyển quân pawn đến ô cuối, không đặt quân mới.
- **Quan trọng:** `checkRecog` (dòng 299–314) khôi phục mọi ô mà quân cũ và quân mới **cùng màu**. Promotion `P → Q` cùng màu nên bị khôi phục về `P`; do đó promotion bị chặn ngay ở tầng FEN reconciliation, trước cả middleware.

**Kết luận:** promotion không được hỗ trợ end-to-end, và thực tế còn bị logic `checkRecog` vô hiệu hóa.

### 5.9 Stockfish payload

**`FEN.sendOutput(stockfish)`** (dòng 61–109):

```python
board = chess.Board(self.FEN_last)
limit = chess.engine.Limit(time=0.1)
result = stockfish.analyse(board, limit)
bestmove = result["pv"][0]
```

- Phân loại:
  - `board.is_castling(bestmove)` → `"castle"`.
  - `board.is_capture(bestmove)` hoặc `is_en_passant` → `"attack"`.
  - còn lại → `"move"`.
- `piece_label(p)` → `"white_pawn"`, `"black_knight"`, ...
- Payload:

```json
{
  "fen_str": "<FEN trước nước đi>",
  "move": {
    "type": "move | attack | castle",
    "from": "e2",
    "to": "e4",
    "from_piece": "white_pawn",
    "to_piece": null,
    "notation": "e4",
    "results_in_check": false
  }
}
```

**[Quan sát]** `fen_str` là FEN **trước** khi robot đi (vị trí hiện tại với robot là bên đi). Frontend sẽ load FEN này; chỉ khi camera nhận ra nước robot đi thì FEN mới được cập nhật tiếp.

**[Quan sát]** `Limit(time=0.1)` — Stockfish chỉ suy nghĩ 100 ms. Trình độ thực tế rất thấp so với danh nghĩa "Stockfish AI".

### 5.10 Game modes

| Mode | Mô tả trong code | FEN khởi tạo | `side` ban đầu | Hành vi thực tế |
|---|---|---|---|---|
| 1 | Human White đi trước | chuẩn, `w` | `b` | **Chạy được**: human đi → robot (Đen) đi |
| 2 | Human White đi sau | chuẩn, `b` | `w` | Không có trigger cho nước đầu của robot → **không chạy** |
| 3 | Human Black đi sau | bàn lật, `w` | `b` | Không có trigger cho nước đầu của robot → **không chạy** |
| 4 | Human Black đi trước | bàn lật, `b` | `w` | Sau nước human, `side` thành `b` → chỉ gửi FEN, không gọi Stockfish → **robot không đi** |

**[Suy luận]** Nếu muốn hỗ trợ mode 2–4, cần tách biệt rõ:
- `human_color`
- `robot_color`
- `board.turn`
- Trạng thái "đang chờ robot" / "đang chờ người"
- Kích hoạt nước đi đầu của robot khi bàn cờ ở trạng thái ban đầu.

**[Quan sát]** README gốc (trong git HEAD) quảng cáo "Full move type support — Handles regular moves, captures, and kingside/queenside castling". Code hiện tại **không đáp ứng**: castle bị comment ở middleware, promotion/en passant không có xử lý. Đây là khoảng cách giữa tài liệu và implementation.

### 5.11 Pipeline module hóa cũ (`chessrobotO.py`, `core/`, `chess_utils/`)

**[Quan sát]** `ChessRobot/chessrobotO.py` (874 dòng) là một phiên bản monolithic cũ, import:

```python
from fixed_corners import FixedCornerDetector
```

`fixed_corners.py` **không tồn tại** → import fail.

Ngoài ra:
- `BOARD_MODEL = "best_50e_2s_0.08_t.pt"`, `PIECE_MODEL = "pieces_fintuning.pt"`, `HAND_MODEL = "best_50e_hand_t.pt"` — **không có trong `models/`**.
- `detect_pieces(piece_model, frame)` (dòng 233) — **sai thứ tự tham số** so với định nghĩa `detect_pieces(img, piece_model)`.
- `getCornerModel` gọi `detect_corners_fallback(detectionsN, board_bbox)`; hàm này yêu cầu **đúng 4 detection**, nếu không raise.
- `getFENnewO` dùng `corner_detector.get_corners(frame)` — không thể xác minh vì `fixed_corners.py` missing.
- `main()` dùng `cv2.VideoCapture(1)` và Stockfish path Linux `/home/student/...`.

**[Kết luận]** `chessrobotO.py` là **dead/broken path**; không dùng được nếu không bổ sung file/model.

**`ChessRobot/core/`:**

- `chess_mapping.py`: mapper hoạt động, được `fen.py` dùng.
- `chess_processing.py`: `ChessProcessor` load config; `convert_with_reasoner` bị **indent sai** nằm trong `enable_debug_output` (dòng 183–214) và import `build_partial_observation` **không tồn tại** trong `reasoner_wrapper.py` → dead code.
- `reasoner_wrapper.py`: có `OneMoveFilter` (validator "unique legal move") nhưng **không được nối** vào pipeline chính.
- `stockfish_wrapper.py`: `StockfishUCI` (subprocess UCI) không được dùng bởi `chessrobotAI.py` (dùng `chess.engine`).
- `results_builder.py`, `display_manager.py`, `data_structures.py`: dùng cho pipeline phân tích ảnh tĩnh, không dùng trong loop hiện tại.

**`ChessRobot/chess_utils/`:**

- `BoardDetector`, `PieceDetector`, `FenConverter`, `BoardMapper`, `ChessVisualizer`, `FenRenderer`.
- `ConfigManager.get_model_path` (dòng 49–56) trả `project_root / relative_path`; config paths là `best_50e_2s_0.08_t.pt` (không có `models/`) → trỏ sai `ChessRobot/best_50e_2s_0.08_t.pt`.
- `BoardDetector.get_corners` fallback gọi `detect_corners_fallback(img)` **sai signature** (`detections, board_bbox=None`).
- `PieceDetector.process_detections` dùng `CLASS_NAMES` cứng — cần kiểm tra thứ tự class có khớp model không.

**[Kết luận]** `chess_utils/` là pipeline module hóa dang dở, không được entry point hiện tại dùng.

### 5.12 `chess_game_show.py` — prototype đã bị xóa (trong git HEAD)

**[Quan sát]** File 2,090 dòng, tác giả "Antigravity AI", mô tả:

> A complete chess vision system with:
> - 3 YOLO models (corners, pieces, obstacles)
> - A-B-C-D Protocol for robust chess logic
> - OpenCV-only UI (no Pygame/PyQt/Tkinter)

Các protocol:
- **A — CornerDetector:** filter/merge/order/lazy matrix; `CORNER_MERGE_DISTANCE=30`, `CORNER_DRIFT_THRESHOLD=10`; `detect_orientation_by_scoring`, `auto_detect_orientation`.
- **B — PieceMapper:** bottom-center anchor, grid mapping.
- **C — ObstacleDetector:** state machine, motion filter; `MOTION_THRESHOLD=25`, `STABLE_FRAMES_REQUIRED=5`; interaction zone.
- **D — ChessLogic:** "Moves Only" policy:
  - Board là source of truth; không sửa board trực tiếp từ vision.
  - Tính **Hamming distance** giữa occupancy bitboard dự đoán và vision.
  - So sánh với "null hypothesis" (không đi) — nếu move không tốt hơn null thì coi là occlusion/glitch.
  - Strict turn enforcement bằng `board.legal_moves`.
  - Xử lý promotion tie-break.
  - `sync_from_vision` để calibration ban đầu.

**[Suy luận]** Đây là một thiết kế **tốt hơn** về mặt chess logic so với `fen.py` hiện tại (bitboard + null hypothesis + turn enforcement). Nó bị xóa khỏi working tree, có thể vì quá phức tạp hoặc chưa hoàn thiện. Nếu muốn làm lại pipeline, đây là nguồn tham khảo quan trọng.

### 5.13 Lỗi/rủi ro trong pipeline vision

1. **`getCorners` fail-open:** nếu camera không đọc được frame, trả `[]`; `playChess` vẫn chạy và `create_homography_mapping` sẽ KeyError mỗi frame.
2. **Corner labels phụ thuộc góc xoay 180°**; `calib_camera.py` xoay 90° → dễ nhầm khi calibration.
3. **Hand model có class `robot`** — robot có thể làm pause FEN; nếu model miss, AI đọc trạng thái trung gian.
4. **FEN side field tổng hợp**, không lấy từ board; mode 2–4 hỏng.
5. **Castling/en passant/promotion** không được xử lý đầy đủ.
6. **`checkFEN` heuristic** có thể chấp nhận nước đi sai nếu nhiều ô thay đổi; `checkMove` không accumulate.
7. **`checkChange` chỉ phân loại mã 1/2**; các mã recog-error 3–10 rơi vào `change[0]`, nên `updateFEN` có thể reject oan khi có recog-error.
8. **`updateFEN` dedupe `last_payload`** có thể bỏ qua payload hợp lệ nếu trùng chuỗi.
9. **`render_fen` load ảnh từ đĩa mỗi frame** — chậm, không cần thiết.
10. **Stockfish 100 ms** — nước đi yếu, không phù hợp demo "AI mạnh".
11. **Không có lưu lịch sử game** (PGN) ở backend AI; frontend tự dựng.

---

## 6. Subsystem B — Robot middleware (`middleware/`)

### 6.1 Entry point và biến toàn cục

**`middleware/2025_09_30_robotic_middleware.py`** (813 dòng)

- `CELL_LENGTH = 40` (mm).
- `ROBOT_IP_ADDRESS = '192.168.58.2'`.
- `tcp_ip = 'localhost'`.
- `robot = Robot.RPC(ROBOT_IP_ADDRESS)` — **kết nối ngay khi import module**.
- `robot.SetSpeed(40)`.
- `PHOME = [150.249, 194.608, 291.979, 179.195, -8, -48.775]` (local change).
- `black_index = 0`, `white_index = 0` — bộ đếm quân bị ăn.

**[Suy luận]** Kết nối robot ở import-time làm module không thể import để test nếu không có robot; cũng làm lỗi kết nối xuất hiện trước khi vào `main`.

### 6.2 TCP client loop

`tcp_client()` (dòng 742–805):

1. `asyncio.open_connection(tcp_ip, 8080)`.
2. Gửi `{"type":"robot_identify","robot_id":"chess_robot_middleware"}\n`.
3. Loop:
   - `data = await reader.read(1024)`.
   - `payload = json.loads(data)`.
   - Nếu không có `move` → bỏ qua.
   - Lấy `from_piece`, `from`, `to_piece`, `to`, `goal_id`, `type`.
   - `type == 'attack'` → `attack_async`.
   - `type == 'move'` → `move_async`.
   - `type == 'castle'` → **bị comment** (dòng 786–793).
4. Sau loop: `robot.CloseRPC()`.

**[Quan sát]** Không có:
- Buffer theo newline.
- Xử lý `json.JSONDecodeError`.
- Xử lý `reader.read()` trả `b''` (disconnect).
- Retry/reconnect.
- Gửi response `{goal_id, success}` về server.
- Kiểm tra `type` lạ.

### 6.3 Toạ độ bàn cờ → robot

`convert_chessboard_to_robot(piece, position)` (dòng 88–158):

```python
file_num = ord(file_char) - ord('a')       # a..h -> 0..7
rank_num = int(rank_char) - 1             # 1..8 -> 0..7
x = file_num * 40 + 20                    # 20..300 mm
y = rank_num * 40 + 20                    # 20..300 mm
z = PIECE_Z[piece_type]                   # 22..43 mm
```

| Quân | `z` (mm) |
|---|---|
| pawn | 22 |
| rook | 27 |
| king | 42 |
| bishop | 30 |
| knight | 25 |
| queen | 43 |
| unknown | 25 |

**[Quan sát]** `split_piece_types` (dòng 135–141) trả `"unknown", piece_str` (tuple) nếu không có `_`; sau đó `piece_type_to_z` gọi `.lower()` trên tuple → lỗi. Trong thực tế mọi lời gọi đều có `_` (`white_pawn`, `none_none`), nên không xảy ra.

**[Suy luận]** Công thức giả định:
- Gốc toạ độ user frame trùng góc a1.
- Trục X robot trùng file a→h.
- Trục Y robot trùng rank 1→8.
- Ô 40×40 mm, tâm ô +20 mm.
- Không có rotation/offset.

Nếu user frame bị xoay hoặc gốc lệch, toàn bộ nước đi sẽ sai. Không có calibration động từ camera.

### 6.4 `move_async` — nước đi thường

`move_async(from_piece, _from, to_piece, to, goal_id)` (dòng 338–424):

```
p0 = PHOME
p1 = [x1, y1, *PHOME[2:]]        # trên nguồn
p2 = [x1, y1, z1, *PHOME[3:]]    # gắp nguồn
p3 = [x2, y2, *PHOME[2:]]        # trên đích
p4 = [x2, y2, z1, *PHOME[3:]]    # đặt đích
```

Thứ tự:
1. `MoveL(p0)` — về home.
2. `MoveGripper(open)`.
3. `MoveL(p1)` — trên nguồn.
4. `MoveL(p2, vel=50, blendR=-1, blendMode=1)` — hạ gắp.
5. `MoveGripper(close 80)`.
6. `MoveL(p1)` — nâng.
7. `MoveL(p3)` — trên đích.
8. `MoveL(p4, vel=50, blendR=-1, blendMode=1)` — hạ đặt.
9. `MoveGripper(open)`.
10. `MoveL(p3)` — nâng.
11. `MoveL(p0)` — home.
12. `robot.ServoMoveStart()` — **[Quan sát]** gọi ở cuối, có vẻ sai (bật servo mode sau khi đã xong).

### 6.5 `attack_async` — nước ăn quân

`attack_async(from_piece, _from, to_piece, to, goal_id)` (dòng 183–336):

```
p0 = PHOME
p1 = [x2, y2, 140, *PHOME[3:]]        # trên quân bị ăn
p2 = [x2, y2, z2, *PHOME[3:]]         # hạ gắp quân bị ăn
p3, p4 = nghĩa địa (x=380 white / 420 black, y=20+index*40)
p5 = [x1, y1, 140, *PHOME[3:]]        # trên quân mình
p6 = [x1, y1, z1, *PHOME[3:]]         # hạ gắp quân mình
p7 = [x2, y2, z1, *PHOME[3:]]         # hạ đặt quân mình
```

Thứ tự:
1. Home + mở gripper.
2. Trên quân bị ăn → hạ `z2` → đóng gripper.
3. Nâng lên → di chuyển nghĩa địa `p3`.
4. Hạ `p4` (`z2 - 19`) → mở gripper → nâng `p3`.
5. Trên quân mình `p5` → hạ `p6` → đóng gripper → nâng `p5`.
6. Trên đích `p1` → hạ `p7` → mở gripper.
7. Home.
8. `ServoMoveStart()`.

**Nghĩa địa:**
- Quân trắng bị ăn: `x=380`, `y=20 + (white_index % 8)*40`.
- Quân đen bị ăn: `x=420`, `y=20 + (black_index % 8)*40`.
- `z = z2 - board_height` với `board_height=19`.

**[Suy luận]** Với pawn `z2=22`, `z=3` mm — có thể quá thấp, chạm bàn hoặc va chạm. Cần kiểm tra thực tế. Với king `z2=42`, `z=23` — hợp lý hơn.

**[Quan sát]** `white_index`/`black_index` chỉ tăng, `% 8`; sau 8 quân bị ăn sẽ ghi đè lên ô nghĩa địa cũ. Không kiểm tra ô trống.

### 6.6 Castle sequences (bị disable)

`kingside_castle_async` (dòng 426–569) và `queenside_castle_async` (dòng 571–713):

- Dùng toạ độ **cứng** cho king/rook:
  - Kingside trắng: king `g1`, rook `f1`; p3=`[260,20,...]`, p7=`[220,20,...]`.
  - Kingside đen: king `g8`, rook `f8`; p3=`[260,300,...]`, p7=`[220,300,...]`.
  - Queenside trắng: king `c1`, rook `d1`; p3=`[100,20,...]`, p7=`[140,20,...]`.
  - Queenside đen: king `c8`, rook `d8`; p3=`[100,300,...]`, p7=`[140,300,...]`.
- Dùng orientation cũ `[-179.000, -0.964, -139.097]`, **không** dùng `PHOME` mới.
- Trong TCP loop, nhánh castle bị comment.

**Kết luận:** castle code là **dead code** và không tương thích calibration hiện tại.

### 6.7 Gripper

`robot.MoveGripper(index, pos, vel, force, maxtime, block, type, rotNum, rotVel, rotTorque)`:

- `index=1`.
- `pos=0` → mở; `pos=80` → đóng.
- `vel=50`, `force=50`.
- `maxtime=30000` ms.
- `block=1` → chờ hoàn tất.
- Các tham số còn lại `0`.

**[Quan sát]** Không kiểm tra `error` trả về từ `MoveGripper` (gán vào `error` nhưng không dùng). Không kiểm tra `GetGripperMotionDone`.

### 6.8 Fairino SDK

**`middleware/fairino/Robot.py`** (14,109 dòng; 495 KB)

- Version hiện tại: `SDK:V2.1.7`, `Robot:V3.8.7` (dòng ~880).
- `fairino.bak/Robot.py`: `SDK:V2.2.0`, `Robot:V3.9.0` (mới hơn).
- HEAD: `SDK:V2.1.4`, `Robot:V3.8.4`.

**Kiến trúc SDK:**
- XML-RPC `http://<ip>:20003` — gửi lệnh (`xmlrpc.client.ServerProxy`).
- Realtime TCP `20004` — thread `robot_state_routine_thread` đọc packet:
  - Header `0x5A5A`.
  - Checksum `sum(state_pkg[:index])`.
  - Parse vào `RobotStatePkg`.
- Text socket `8080` — một số lệnh JOG/stop/pause.
- File transfer `20010/20011` — upload/download Lua, point table, log, firmware; MD5.
- `@xmlrpc_timeout` — block nếu SDK disconnected.
- `@log_call` — log method call/return.
- `RobotError` — mã lỗi.

**Các method middleware dùng:**
- `RPC(ip)` — khởi tạo, connect, start state thread.
- `SetSpeed(vel)`.
- `MoveL(desc_pos, tool, user, vel, blendR, ...)`.
- `MoveGripper(...)`.
- `ServoMoveStart()`.
- `CloseRPC()`.

**[Quan sát]** `MoveL` (dòng 1157) có nhánh:
- Nếu `joint_pos` toàn 0 → gọi `GetInverseKin(0, desc_pos, config)`.
- Gọi `self.robot.MoveL([...32 args...])` trong `while flag: try/except socket.error` **không có timeout**.
- `MoveGripper` (dòng 5017) cũng `while flag: try/except socket.error` không timeout.

**[Suy luận]** Nếu mất kết nối robot, các vòng lặp này có thể treo vô hạn. Không có cơ chế cancel.

### 6.9 Calibration inconsistencies (quan trọng)

**[Quan sát]** Có **3 hệ toạ độ/home pose khác nhau** trong repo:

| File | Hằng số | Giá trị |
|---|---|---|
| `middleware/2025_09_30...py` | `PHOME` (local change) | `[150.249, 194.608, 291.979, 179.195, -8, -48.775]` |
| `middleware/2025_09_30...py` (HEAD) | `p0` cũ | `[160, 160, 250, -179.000, -0.964, -139.097]` |
| `middleware/2025_09_30...py` | castle orientation | `[-179.000, -0.964, -139.097]` |
| `middleware/test_move_piece.py` | `HOME_POSE` | `[-162.524, -72.947, 432.375, 178.429, 0.744, 173.252]` |
| `middleware/test_move_piece.py` | `MIDDLEWARE_HOME_POSE` | `[145.527, 329.086, 217.976, 178.467, 1.849, -136.785]` |
| `middleware/middleware.py` | `xyz` (simulator) | `[-250, -140, 342]` + wrist hiện tại |
| `middleware/middleware.py` | `ROBOT_IP_ADDRESS` | `192.168.1.5` |
| `middleware/2025_09_30...py` | `ROBOT_IP_ADDRESS` | `192.168.58.2` |
| `middleware/test_move_piece.py` | `ROBOT_IP_ADDRESS` | `100.99.88.2` |

**[Suy luận]** Đây là các môi trường/calibration khác nhau (simulator, phòng lab, robot thật). Không có file cấu hình trung tâm; các script không đồng bộ. Đây là **rủi ro an toàn** lớn: chạy sai script có thể di chuyển robot đến toạ độ không mong muốn.

### 6.10 `middleware.py` — biến thể đơn giản

**`middleware/middleware.py`** (250 dòng):

- `ROBOT_IP_ADDRESS = '192.168.1.5'`, `SetSpeed(20)`.
- `get_home()`: lấy TCP pose hiện tại, thay xyz bằng `[-250, -140, 342]` (simulator), giữ wrist orientation.
- `move_async`:
  - `source_above = [x1,y1,140] + wrist`.
  - `source_pick = [x1,y1,z_pick] + wrist`.
  - Home → above source → pick → above source → home.
  - **Không** di chuyển đến đích; gripper bị comment.
- `__main__`: `move_to_home()` + `move_async("white_pawn","e2","white_pawn","e4")` (test).

**[Kết luận]** Đây là script test/simulator, không phải middleware production.

### 6.11 `test_move_piece.py` — test tool

**`middleware/test_move_piece.py`** (325 dòng):

- Hằng số:
  - `SAFE_Z = 217.976`.
  - `HOME_POSE = [-162.524, -72.947, 432.375, 178.429, 0.744, 173.252]`.
  - `MIDDLEWARE_HOME_POSE = [145.527, 329.086, 217.976, 178.467, 1.849, -136.785]`.
  - `TCP_ORIENTATION = HOME_POSE[3:]`.
- `chess_square_to_robot_pose` — cùng công thức 40 mm.
- Các mode:
  - `--get-home` — đọc TCP pose hiện tại.
  - `--sim-smoke` — di chuyển nhỏ từ HOME_POSE.
  - `--sim-chess` — di chuyển theo delta bàn cờ, neo tại HOME_POSE.
  - `--middleware-coords` — dùng toạ độ tuyệt đối kiểu middleware.
- `move_piece` — home → above from → pick → above from → above to → place → above to → home.
- Gripper bị comment.

**[Suy luận]** Đây là tool để hiệu chỉnh/kiểm tra an toàn trước khi chạy middleware thật. Nên dùng `--get-home` để xác định frame thực tế.

### 6.12 Rủi ro an toàn và robustness

1. **Không authentication/authorization:** bất kỳ TCP client nào kết nối `8080` và gửi `{"move":...}` đều có thể điều khiển robot.
2. **Không validate toạ độ:** `convert_chessboard_to_robot` chỉ validate a–h/1–8; không kiểm tra workspace, collision, hay quân có tồn tại.
3. **Không validate luật cờ:** server/AI có thể gửi nước sai; middleware vẫn chạy.
4. **Không feedback:** middleware không gửi `success`/`goal_id`; server có nhánh `robot_response` nhưng **không có producer**.
5. **Unbounded retry:** `MoveL`/`MoveGripper` loop vô hạn khi socket error.
6. **Import-time connect:** khó test, dễ treo.
7. **TCP framing:** `read(1024)` + `json.loads` không buffer.
8. **Không kiểm tra `MoveGripper` error**; không kiểm tra `GetGripperMotionDone`.
9. **`ServoMoveStart()` ở cuối** mỗi sequence — có vẻ sai; có thể ảnh hưởng trạng thái robot.
10. **`attack_async` z có thể quá thấp** (`z2 - 19`).
11. **Nghĩa địa ghi đè** sau 8 quân.
12. **Castle dùng orientation cũ** — nếu bật lại sẽ nguy hiểm.

---

## 7. Subsystem C — Relay server + Frontend

### 7.1 Node TCP/WS server (`software/robot-chess/backend/server.js`)

**Cấu hình:**
- `PRIMARY_IP`, `FALLBACK_IP` từ `.env` (mặc định `127.0.0.1`).
- `TCP_PORT=8080`, `WS_PORT=8081`.
- `ALT_TCP_PORTS=8083,8084`, `ALT_WS_PORTS=8085,8086,8087`.
- `CONNECTION_TIMEOUT=3000`.

**TCP server** (`net.createServer`, dòng 66–285):
- Nhận mọi TCP client, thêm vào `tcpClients`.
- `socket.setEncoding('utf8')`.
- `socket.on('data')`:
  - `JSON.parse(message)`.
  - `type === 'robot_identify'` → thêm vào `robotClients`, trả `robot_registered`.
  - `type === 'ai_identify'` → thêm vào `aiClients`, trả `ai_registered`.
  - `parsed.goal_id && parsed.success !== undefined` → coi là robot response, broadcast `robot_response`.
  - `parsed.fen_str && parsed.move` → AI response:
    1. Broadcast FEN (`source:'ai'`).
    2. Tạo robot command `{goal_id:"ai_cmd_xxxxxx", header, move}`.
    3. `sendCommandToRobotClients`.
    4. Broadcast `ai_move_executed`.
    5. Trả `ai_command_processed`.
  - `parsed.best_move && parsed.evaluation !== undefined` → legacy AI response, broadcast `ai_response`.
  - Nếu không phải JSON: thử regex FEN `^[rnbqkpRNBQKP1-8\/\s\-]+$` → broadcast FEN.
  - Nếu không nhận dạng → trả `error`.
- `socket.on('end'/'error')` → remove khỏi sets.

**WS server** (`new WebSocket.Server`, dòng 372–486):
- `connection` → thêm vào `webSocketClients`.
- `message`:
  - `data.goal_id && data.move` → gửi đến robot clients, trả `command_sent`.
  - `data.type === 'ai_request' && data.fen_position` → gửi đến AI clients, trả `ai_request_sent`.
  - Còn lại → broadcast cho tất cả WS clients.
- `close/error` → remove.

**Startup** (dòng 489–530):
- Start WS trước, TCP sau.
- `SIGINT` → close cả hai.
- Log status mỗi 30 s.

### 7.2 Message catalog

#### TCP client → server

| Message | Producer | Ý nghĩa |
|---|---|---|
| `{"type":"ai_identify","ai_id":"chess_vision_ai"}` | AI | Đăng ký AI |
| `{"type":"robot_identify","robot_id":"chess_robot_middleware"}` | Middleware | Đăng ký robot |
| `{"fen_str":"...","move":{...}}` | AI | FEN + nước đi |
| `{"fen_str":"..."}` | AI/test | Chỉ FEN |
| `"<FEN string>"` | test | Plain FEN |
| `{"goal_id":"...","success":true/false}` | Không có producer | Robot response (dead path) |
| `{"best_move":"...","evaluation":...}` | Không có producer | Legacy AI response |

#### TCP server → client

| Message | Consumer | Ý nghĩa |
|---|---|---|
| `{"status":"ai_registered","ai_id":...}` | AI | Xác nhận |
| `{"status":"robot_registered","robot_id":...}` | Middleware | Xác nhận |
| `{"status":"ai_command_processed","goal_id":...}` | AI | Đã xử lý |
| `{"status":"success","message":...}` | FEN sender | Đã broadcast |
| `{"status":"error",...}` | client | Lỗi |
| `{"goal_id":"ai_cmd_...","header":{"timestamp":...},"move":{...}}\n` | Robot | Lệnh di chuyển |

#### WebSocket server → frontend

| Message | Ý nghĩa |
|---|---|
| `{"fen_str":"...","timestamp":...,"source":"ai" hoặc "tcp"}` | Cập nhật bàn cờ |
| `{"type":"ai_move_executed","goal_id":...,"move":{...}}` | AI vừa đi |
| `{"type":"command_sent","goal_id":...}` | Lệnh đã gửi robot |
| `{"type":"robot_response","success":...,"goal_id":...}` | Robot phản hồi (không có producer) |
| `{"type":"ai_response",...}` | Legacy |
| `{"type":"error",...}` | Lỗi |

#### Frontend → WebSocket server

| Message | Producer | Ý nghĩa |
|---|---|---|
| `{"goal_id":...,"header":...,"move":{...}}` | RobotCommand | Gửi lệnh robot |
| `{"type":"ai_request","fen_position":...,"request_id":...}` | Không có UI producer | Yêu cầu AI |
| `{"type":"robot_status_request"}` | webSocketService | Không có handler riêng → bị broadcast |

### 7.3 Frontend architecture (working tree)

**Stack:**
- Vue 3.5, TypeScript, Vite 7.
- `chess.js` 1.4.
- Không có router (router/index.ts rỗng); `App.vue` mount trực tiếp `ChessRobotScreen.vue`.

**Components:**
- `ChessRobotScreen.vue`: layout 3 cột — CameraView, ChessBoard, sidebar (MoveHistory + RobotCommand); GameStatus modal.
- `ChessBoard.vue`: 8×8 grid, selection, possible moves, check/checkmate highlight, PromotionDialog.
- `MoveHistory.vue`: props moveHistory/currentTurn/...; PGN export; fake timestamps (`new Date(Date.now() - ...)`).
- `RobotCommand.vue`: hiển thị AI move, robot command JSON, FEN, robot response; nút test command; auto-send.
- `CameraView.vue`: `getUserMedia` — **webcam của trình duyệt**, không phải camera overhead của robot.
- `GameStatus.vue`: modal checkmate/stalemate.
- `PromotionDialog.vue`: chọn q/r/b/n.

**Composables:**
- `useFenLogic.ts`: FEN ↔ board array; `updateFromFen`.
- `useChessBoardLogic.ts`: chess.js state; legal moves; promotion; `updateFromExternalFen`.
- `useWebSocketLogic.ts`: connect + subscribe `'fen'`.

**Service:**
- `webSocketService.ts`: singleton; fallback IP/port; reconnect; subscribers; `send`, `sendRobotCommand`, `createRobotCommand`.

### 7.4 FEN state và move detection

**`useChessBoardLogic.updateFromExternalFen(fen)`** (dòng 351–427):

1. Set `isReceivingExternalMove = true` (khóa interaction).
2. Nếu `lastProcessedFen === fen` → bỏ qua.
3. So sánh `currentFen` (chess.js) với `fen`:
   - Tạo `testChess = new Chess(currentFen)`.
   - Duyệt `testChess.moves({verbose:true})`.
   - Với mỗi move, `tempChess.move(move)`.
   - So sánh **board part** (`fen.split(' ')[0]`) với target.
   - Nếu khớp → `detectedMove = move.san`, push vào `persistentMoveHistory`.
4. `chess.load(fen)`.
5. `updateGameState()`.
6. `syncBoardFromChess()`.
7. Clear selection/promotion.
8. Sau 500 ms → `isReceivingExternalMove = false`.

**[Suy luận]** Cách này suy ra nước đi từ **delta FEN**, không cần server gửi move. Nó hoạt động nếu FEN hợp lệ và chỉ một nước đi giữa hai lần cập nhật. Nếu AI bỏ lỡ một nước hoặc FEN sai, history sẽ sai.

**[Quan sát]** `MoveHistory.vue` tạo timestamp giả (`Date.now() - ...`), không có timestamp thật từ server. PGN export dùng `moveHistory()` từ chess.js (SAN), không có metadata.

### 7.5 Critical bug: duplicate robot command

**[Quan sát]** `RobotCommand.vue`:

```ts
webSocketService.subscribe('ai_move_executed', (data) => {
  const aiMoveData = { fen_str: '', move: data.move, timestamp: data.timestamp }
  handleAIMove(aiMoveData)
})

const handleAIMove = (aiMoveData) => {
  lastAIMove.value = aiMoveData
  const robotCommand = {
    goal_id: `ai_auto_${Date.now().toString().slice(-6)}`,
    header: { timestamp: new Date().toISOString() },
    move: aiMoveData.move
  }
  lastRobotCommand.value = robotCommand
  if (isConnected.value) {
    webSocketService.sendRobotCommand(robotCommand)
  }
}
```

**[Quan sát]** Server đã gửi robot command trước khi broadcast `ai_move_executed`:

```js
sendCommandToRobotClients(robotCommand);
broadcastToWebSocketClients({
  type: 'ai_move_executed',
  goal_id: robotCommand.goal_id,
  move: parsed.move,
  ...
});
```

**[Kết luận]** Nếu frontend đang mở, mỗi nước AI có thể tạo **2 lệnh robot**:
1. Lệnh gốc từ server.
2. Lệnh `ai_auto_...` từ frontend.

Middleware sẽ thực hiện cả hai → nước đi thứ hai từ ô nguồn đã trống, có thể gắp không khí hoặc va chạm.

### 7.6 Critical bug: double WebSocket connection

**[Quan sát]**
- `ChessBoard.vue` `onMounted` → `initializeWebSocket(chessBoardLogic)` → `webSocketService.connect()`.
- `RobotCommand.vue` `onMounted` → `connectToRobot()` → `webSocketService.connect()`.
- `WebSocketService.connect()` tạo `this.ws = new WebSocket(...)` **mà không đóng `this.ws` cũ**.
- Cả hai WebSocket đều có `onmessage` → `notifySubscribers('message', data)` và các event.
- Subscribers là global, nên mỗi message được xử lý **2 lần**.

**[Kết luận]** Có 2 kết nối WS song song; `ai_move_executed` được xử lý 2 lần → thêm 2 lệnh `ai_auto_...` → tổng cộng **3 lệnh robot** cho mỗi nước AI (1 từ server + 2 từ frontend). Đây là lỗi nghiêm trọng nếu frontend được dùng.

### 7.7 CameraView

**[Quan sát]** `CameraView.vue` dùng:

```ts
navigator.mediaDevices.getUserMedia({ video: { width: 1280, height: 720 } })
```

Đây là webcam của máy tính/trình duyệt, **không phải** camera overhead được dùng bởi `chessrobotAI.py` (`cv2.VideoCapture(1)`).

**[Quan sát]** `ChessRobot/network/webrtc_stream.py` có `WebRTCStreamer` (aiortc), nhưng **không được import** ở đâu. `network/websocket_client.py` cũng không được dùng.

**[Kết luận]** UI camera là demo/local webcam, không phải feed từ robot. Nếu muốn hiển thị camera thật, cần tích hợp WebRTC hoặc MJPEG.

### 7.8 Dist bundle stale

**[Quan sát]** `frontend/dist/assets/index-BSrNy3xf.js` (90,767 byte, 2025-10-23):
- Chứa `CameraView`, `useFenLogic`, một logic bàn cờ đơn giản (`Wl` + `Xl`) **không dùng chess.js**.
- `ChessBoard` trong bundle chỉ di chuyển quân trực tiếp trên mảng, không có legal move/check/checkmate/promotion.
- `MoveHistory` trong bundle có **hardcoded demo moves** (e4, e5, Nf3, Nc6).

**[Quan sát]** `src/` hiện tại:
- `useChessBoardLogic.ts` 515 dòng, dùng `chess.js`, có legal moves, check/checkmate, promotion, external FEN.
- `MoveHistory.vue` dùng props, không hardcode moves (chỉ fake timestamp).

**[Kết luận]** `dist/` là build cũ/khác nguồn, không phản ánh `src/` hiện tại. Không nên dùng `dist/` để đánh giá hành vi UI hiện tại.

### 7.9 Các lỗi frontend khác

1. `RobotCommand.onUnmounted` gọi `webSocketService.disconnect()` — đóng kết nối dùng chung, làm ChessBoard mất FEN.
2. `webSocketService.connect()` không guard `if (this.isConnected) return true`.
3. `webSocketService.tryConnect` mở/đóng test socket cho mỗi candidate → server log nhiều connection.
4. `MoveHistory` timestamp giả.
5. `ChessRobotScreen` truyền `chessBoardRef?.moveHistory()` trực tiếp vào prop; mỗi render gọi lại method (không có computed cache), nên khó theo dõi nếu history thay đổi thường xuyên.
6. `RobotCommand` auto-send có thể là thiết kế cũ; nếu server đã gửi thì nên xóa.
7. `GameStatus` chỉ hiện checkmate/stalemate, không hiện draw/insufficient material.
8. `CameraView` dùng webcam local.

---

## 8. Artifact đóng gói — REA evidence

### 8.1 Model `.pt` (PyTorch/YOLO checkpoint)

**[Quan sát]** Cả 4 file là **ZIP archive** (PyTorch `torch.save`), mỗi file có entry `best/data.pkl`, `best/byteorder`, và nhiều `best/data/N` (tensor storage). ZIP của `modelCorner.pt` có **483 entry**; REA manifest ghi **408 node / 484 occurrence** (chênh 1 do root/manifest).

**REA evidence:**
- `open_binary` → bind target `modelCorner.pt` (format `zip`, sha256 `8b99428b...`); `open_binary` không trả evidence ID.
- `inspect_artifact` summary → view `ev_c093d362...`, parent `ev_990f431a...`; `node_count: 408`, `occurrence_count: 484`, `edge_count: 483`, `integrity_contradictions: 0`.
- `inspect_analysis_view` inventory → `best/data.pkl` 127,877 byte, `best/byteorder` 6 byte (`ev_fd18136e...`).

**Metadata trích từ pickle (direct):**

| Model | Base | Classes | Epoch | Batch | Imgsz | Dataset path |
|---|---|---|---|---|---|---|
| `modelCorner.pt` | `yolov8m.pt` | `white_left`, `white_right`, `black_left`, `black_right` | 50 | 16 | 640 | `/kaggle/working/chess_corner_bbox_ds/data.yaml` |
| `modelPiece.pt` | `yolov8m` (run `yolov8m-det2`) | 12 chess classes | 50 | 32 | 640 | `/home/student/Desktop/chess_render_train/chess_pieces_without_hand(Long)-12/data.yaml` |
| `best25e_2712.pt` | YOLOv8 (size ~m) | 12 chess classes | 25 | 64 | 640 | `/kaggle/working/chess_pieces_without_hand-long-drop-3/data.yaml` |
| `modelHand.pt` | `yolov8n.pt` | `human`, `robot` | 50 | 16 | 640 | `/kaggle/working/human_robot_hand_H1H8-13/data.yaml` |

**[Quan sát]** `ultralytics` version trong checkpoint: `8.3.200`; license `AGPL-3.0`.

**[Suy luận]** `modelCorner` và `modelPiece` là YOLOv8m (~52 MB), `modelHand` là YOLOv8n (~6 MB), `best25e` cùng kích thước ~52 MB nên nhiều khả năng cũng là YOLOv8m; pickle không ghi rõ base name.

**[Chưa xác minh]** Không có mAP/precision/recall trong metadata; không biết dataset size hoặc chất lượng model.

### 8.2 Native builds — Fairino SDK

**[Quan sát]** `middleware/fairino/build/lib.win-amd64-cpython-*`:

| Build | File | Size | Ghi chú |
|---|---|---|---|
| cp38 | `Robot.cp38-win_amd64.pyd` | 3,070,464 | Có method strings |
| cp39 | `Robot.cp39-win_amd64.pyd` | 3,016,192 | Có method strings |
| cp310 | `Robot.cp310-win_amd64.pyd` | 3,420,160 | Có `MoveL`, `MoveGripper`, ... |
| cp311 | `Robot.cp311-win_amd64.pyd` | 3,569,152 | Có method strings |
| cp312 | `Robot.cp312-win_amd64.pyd` | **35,328** | **Không** có `MoveL`/`MoveGripper` strings |
| cp312 | `Robot_v1.cp312-win_amd64.pyd` | **35,328** | Bản rename, cũng stub |

**REA evidence:**
- `inspect_native_exports` cp312 → `ev_aaf0b38a...`: only `PyInit_Robot`.
- `inspect_pe_imports` cp312 → `ev_7dcda0fa...`: imports `python312.dll`, `KERNEL32.dll`, `VCRUNTIME140.dll`, CRT; 115 imports.
- `inspect_native_exports` cp310 → `ev_80b7fdfd...`: `PyInit_Robot`.
- `temp.win-amd64-cpython-312/Release/Robot.obj` = 688 KB; các bản khác ~13 MB.

**[Kết luận]** Bản cp312 `.pyd` **không đầy đủ**. Nếu venv Python 3.12 dùng `.pyd` này thay cho `Robot.py`, các method sẽ không tồn tại. Tuy nhiên repo import `from fairino import Robot` → Python sẽ ưu tiên `fairino/Robot.py` (source) nếu package path trỏ đến thư mục `fairino`, nên `.pyd` có thể không được dùng. **[Chưa xác minh]** cần kiểm tra `sys.path`/site-packages.

**Linux `.so` (git HEAD, đã xóa ở working tree):**
- 32,223,944 byte ELF x86-64, build ID `dca83464...`, `with debug_info, not stripped`.
- `inspect_native_exports` → `ev_6f7815e4...` / `ev_aaa2ec0c...`: exports `PyInit_Robot` (0x32234e, size 12) và `__pyx_module_is_main_Robot`.
- **[Suy luận]** Đây là Cython build cho CPython 3.6 Linux; không dùng được với Python 3.10/3.12 hiện tại.

### 8.3 Python bytecode cache

**REA evidence:** `inspect_python_pyc` trên `ChessRobot/__pycache__/fen.cpython-312.pyc` → `ev_cead3634...`
- Magic `3531`, Python **3.12**, code layout `py311`, hash-based `false`.
- Source path: `D:\Workspaces\25_10_16 chessRobot\ChessRobot\fen.py`.
- Source mtime `2026-03-04 06:46:19`, source size `21,693`.
- Nested code objects: `FEN`, `__init__`, `tcp_config`, `tcp_publish`, `sendOutput`, `normalBoard`, `compressRow2FEN`, `Board2FEN`, `changeSide`, `getPiece`, `getMoves`, `isMove`, `getChange`, `checkChange`, `checkLegalMove`, `checkQueenKing`, `checkRecog`, `getFigure`, `getFEN`, `checkFEN`, `updateFEN`, `showStatus`.

**[Quan sát]** Có cache cho Python 3.10, 3.12, 3.14 trong `ChessRobot/__pycache__` và `chess_utils/*/__pycache__`. Venv hiện tại là Python **3.12.9** (`pyvenv.cfg`).

### 8.4 Frontend JS bundle

**REA evidence:** `analyze_javascript_application` trên `frontend/dist` → parent `ev_ba76df75...`, summary `ev_a24ca29f...`.
- 2 file relevant, 1 JS parsed, 91,241 text bytes, 32,180 AST nodes, 0 parse failures, 10 findings.
- Semantic graph partial: 2,348 call-flow, 2,483 closure, 12,886 data-flow, 1,191 object-flow; 7,364 unknowns.
- Routes: empty (no static routes; SPA mount trực tiếp).
- Electron: không áp dụng.

**[Quan sát]** Bundle chứa các đoạn `ws://${this.primaryIP}:${n}`, `command_sent`, `fen_str`, `robot_response` — khớp `webSocketService.ts`, nhưng logic bàn cờ khác `src/` hiện tại.

---

## 9. Findings xếp theo mức độ

| # | Mức | Finding | Bằng chứng | Tác động |
|---|---|---|---|---|
| 1 | **Critical** | Frontend gửi lại lệnh robot khi nhận `ai_move_executed` | `RobotCommand.vue:214-240`, `server.js:140-161` | Robot chạy 2–3 lần mỗi nước AI; có thể gắp không khí/va chạm |
| 2 | **Critical** | 2 WebSocket connection do mỗi component tự `connect()` | `ChessBoard.vue:99-105`, `RobotCommand.vue:307`, `webSocketService.ts:100-193` | Nhân đôi event/FEN/lệnh; trạng thái UI sai |
| 3 | **High** | Chỉ mode 1 chạy; mode 2–4 không kích hoạt robot | `fen.py:16-47, 450-490`, `chessrobotAI.py:88-125` | Không thể chơi human Black hoặc robot đi trước |
| 4 | **High** | Castling bị disable + sai protocol `to` (king vs rook) | `middleware...:786-793`, `fen.py:74-85` | Stockfish chọn castle → robot không đi |
| 5 | **High** | En passant crash middleware (`to_piece=None`) | `fen.py:76-85`, `middleware...:179-181` | Middleware exception, dừng hệ thống |
| 6 | **High** | Promotion không được hỗ trợ; `checkRecog` còn khôi phục `P → Q` cùng màu | `fen.py:299-314`, `fen.py:74-85`, `middleware...:338-424` | Pawn đến cuối bàn không thành queen |
| 7 | **High** | TCP framing không buffer newline | `server.js:74-77`, `middleware...:764-768` | JSON parse fail khi chunk split/coalesce; middleware exit |
| 8 | **High** | Không authentication/validate/feedback robot | `server.js:66-285`, `middleware...:742-805` | Ai cũng có thể điều khiển robot; open-loop |
| 9 | **High** | Calibration không nhất quán (3+ home pose/frame) | `PHOME`, `HOME_POSE`, `MIDDLEWARE_HOME_POSE`, castle orientation | Robot đi sai toạ độ/va chạm |
| 10 | **Medium** | `run.bat` trỏ `ChessRobot1` không tồn tại | `run.bat:14` | One-click startup fail |
| 11 | **Medium** | `chessrobotO.py` import `fixed_corners` missing; model paths missing; swapped args | `chessrobotO.py:27,233,772-774` | Legacy pipeline không chạy |
| 12 | **Medium** | `config.yaml` model paths thiếu `models/` | `config.yaml:1-7`, `chess_utils/utils/config.py:49-56` | `ChessProcessor` load sai path |
| 13 | **Medium** | cp312 `.pyd` là stub 35 KB | REA `ev_aaf0b38a...`, size/obj compare | Nếu dùng `.pyd` sẽ thiếu method |
| 14 | **Medium** | `CameraView` dùng webcam local, không phải camera robot | `CameraView.vue:68-101` | UI camera không đúng |
| 15 | **Medium** | `dist/` stale vs `src/` | Bundle logic vs `useChessBoardLogic.ts` | Deploy dist sẽ chạy UI cũ |
| 16 | **Medium** | `dotenv` không khai báo trong package.json | `server.js:3`, `package.json` | `npm ci` có thể thiếu dependency |
| 17 | **Medium** | `MoveGripper`/`MoveL` retry vô hạn | `fairino/Robot.py:1157,5017` | Treo khi mất kết nối |
| 18 | **Low** | `ServoMoveStart()` ở cuối sequence | `middleware...:334,422` | Trạng thái robot bất thường |
| 19 | **Low** | `attack_async` z có thể quá thấp | `middleware...:209,213` | Va chạm bàn |
| 20 | **Low** | Nghĩa địa ghi đè sau 8 quân | `middleware...:208-214` | Quân bị ăn chồng lên nhau |
| 21 | **Low** | `MoveHistory` timestamp giả | `MoveHistory.vue:119` | Lịch sử không chính xác |
| 22 | **Low** | Repo hygiene: 61 dirty/untracked, `.gitignore` deleted, frontend untracked | `git status` | Dễ commit nhầm model/venv/frontend |

---

## 10. Unknowns và cách xác minh

| Unknown | Cách xác minh |
|---|---|
| Frame/user tool thật của robot | Chạy `python test_move_piece.py --get-home` với robot ở vị trí an toàn; so sánh với `PHOME`/`MIDDLEWARE_HOME_POSE` |
| Camera orientation có đúng 180° không | Chạy `test.py` với `modelCorner.pt`, xem label 4 góc; hoặc replay `test/video*.mp4` và vẽ corner |
| Model accuracy | Chạy `yolo val` trên dataset gốc (không có trong repo) hoặc tạo test set từ video |
| Frontend có được deploy không | Kiểm tra `run.bat` (không start frontend), `dist` stale, root README nói frontend excluded |
| cp312 `.pyd` có được import không | In `fairino.Robot.__file__` trong venv; kiểm tra `sys.path` |
| Castling/en passant/promotion có từng chạy không | Không có test; cần viết test FEN + mock middleware |
| Robot feedback có tồn tại không | Grep `success`/`goal_id` trong middleware; không có producer |
| `PHOME` mới đã calibrate chưa | So sánh với `GetActualTCPPose` và chạy dry-run `--sim-chess` |

---

## 11. Nếu muốn sửa/rebuilt — thứ tự ưu tiên

1. **An toàn trước:** thêm validate toạ độ workspace, giới hạn tốc độ, emergency stop, xác nhận trước khi move; không bind TCP ra LAN nếu không cần.
2. **Single WebSocket:** sửa `webSocketService.connect()` guard; bỏ auto-send trong `RobotCommand.vue`; đảm bảo chỉ 1 subscriber xử lý `ai_move_executed`.
3. **Line-buffered JSON:** dùng `readline()`/`split('\n')` ở middleware; dùng `readline` interface hoặc buffer ở Node server.
4. **Robot feedback:** middleware gửi `{goal_id, success, message}` sau mỗi sequence; server broadcast `robot_response`; UI hiển thị.
5. **Tách state game:** `human_color`, `robot_color`, `board.turn`, `waiting_for_robot`; hỗ trợ mode 1–4.
6. **Castling/promotion/en passant:** thống nhất protocol `move` (king/rook squares, promotion piece); middleware xử lý; test FEN.
7. **Calibration tập trung:** một file `robot_config.yaml` chứa `PHOME`, `SAFE_Z`, `CELL_SIZE`, `TOOL/USER`, `ROBOT_IP`; tất cả script đọc chung.
8. **Clean dead code:** xóa/khôi phục `chessrobotO.py`, `chess_game_show.py`, `socket_server_manager.py`, `fairino.bak`, `middleware/models`; sửa `config.yaml`; sửa `run.bat`.
9. **Test harness:** replay video + FEN unit tests cho `isMove/checkFEN/updateFEN`; mock robot TCP server.
10. **Build lại `.pyd` cp312** nếu muốn dùng Cython; kiểm tra `PyInit_Robot` + method strings.

---

## Appendix A — Ví dụ message

### A.1 AI identify

```json
{"type":"ai_identify","ai_id":"chess_vision_ai"}
```

### A.2 AI move + FEN

```json
{
  "fen_str": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1",
  "move": {
    "type": "move",
    "from": "e2",
    "to": "e4",
    "from_piece": "white_pawn",
    "to_piece": null,
    "notation": "e4",
    "results_in_check": false
  }
}
```

### A.3 Robot command từ server

```json
{
  "goal_id": "ai_cmd_123456",
  "header": {"timestamp": "2026-11-14T04:00:00.000Z"},
  "move": {
    "type": "move",
    "from": "e2",
    "to": "e4",
    "from_piece": "white_pawn",
    "to_piece": null,
    "notation": "e4",
    "results_in_check": false
  }
}
```

### A.4 FEN broadcast

```json
{
  "fen_str": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1",
  "timestamp": "2026-11-14T04:00:00.000Z",
  "source": "ai"
}
```

### A.5 Robot response (dead path — không có producer)

```json
{"goal_id":"ai_cmd_123456","success":true}
```

---

## Appendix B — Chỉ mục file/dòng quan trọng

| File | Dòng | Nội dung |
|---|---|---|
| `ChessRobot/chessrobotAI.py` | 26–36 | `getCorners` |
| | 88–125 | `playChess` |
| | 127–166 | `main` |
| `ChessRobot/fen.py` | 16–47 | `FEN.__init__`, mode 1–4 |
| | 61–109 | `sendOutput` (Stockfish) |
| | 163–207 | `isMove` |
| | 209–221 | `getChange` |
| | 265–314 | `checkQueenKing`, `checkRecog` |
| | 320–341 | `getFEN` |
| | 343–448 | `checkFEN` |
| | 450–490 | `updateFEN` |
| `ChessRobot/corners.py` | 60–90 | `normalCorners2` |
| | 100–149 | `getCorners` |
| `ChessRobot/hand.py` | 11–58 | board area + `detectHand` |
| `ChessRobot/piece.py` | 29–44 | `detectPieces` |
| `ChessRobot/core/chess_mapping.py` | 75–119 | homography |
| | 121–169 | map pieces |
| | 171–235 | assign cells |
| | 256–269 | bottom-center |
| | 287–310 | cell indices |
| | 429–440 | rotation |
| `ChessRobot/core/chess_processing.py` | 164–171 | processing size |
| | 183–214 | dead `convert_with_reasoner` |
| `ChessRobot/network/socket_client.py` | 11–26 | send (no newline) |
| `middleware/2025_09_30_robotic_middleware.py` | 11–27 | constants + `PHOME` |
| | 88–158 | coordinate mapping |
| | 183–336 | `attack_async` |
| | 338–424 | `move_async` |
| | 426–713 | castle (disabled) |
| | 742–805 | TCP loop |
| `middleware/test_move_piece.py` | 25–42 | poses/constants |
| | 66–84 | square → pose |
| | 151–181 | move sequence |
| `middleware/fairino/Robot.py` | 234–260 | ports/XML-RPC |
| | 467+ | realtime state thread |
| | 1157 | `MoveL` |
| | 2470 | `SetSpeed` |
| | 3454 | `GetActualTCPPose` |
| | 5017 | `MoveGripper` |
| | 11007 | `CloseRPC` |
| `software/robot-chess/backend/server.js` | 66–285 | TCP handler |
| | 372–486 | WS handler |
| | 489–530 | startup |
| `frontend/src/services/webSocketService.ts` | 100–193 | connect |
| | 242–253 | reconnect |
| | 287–317 | send |
| `frontend/src/composables/useChessBoardLogic.ts` | 351–427 | external FEN |
| `frontend/src/components/RobotCommand.vue` | 214–240 | auto-send |
| | 243–313 | subscriptions |
| `frontend/src/components/CameraView.vue` | 68–101 | getUserMedia |
| `run.bat` | 4, 10–14 | paths + `ChessRobot1` |

---

## Appendix C — REA evidence IDs

| Evidence ID | Tool | Nội dung |
|---|---|---|
| `ev_990f431a24a51930ad5e182b87d1719b41e611205933e8ce3e10d7ed74946899` | `inspect_artifact` | `modelCorner.pt` ZIP inventory (483 ZIP entry; 484 occurrence) |
| `ev_fd18136e3c0369202fbd8b498b31c8f3a91c83770878373a459db770a6711c3d` | `inspect_analysis_view` | `best/data.pkl` 127,877 B |
| `ev_aaf0b38adb69f2dfebbc0612b80808259fafcae8c17da495f3c38712b84fdb63` | `inspect_native_exports` | cp312 `.pyd` — `PyInit_Robot` |
| `ev_7dcda0faa4b05c16baeedf3190fed3220b0120d67af198b0e7d77385ed7b2b28` | `inspect_pe_imports` | cp312 `.pyd` — `python312.dll` |
| `ev_80b7fdfdbefe7d3775e92badaff89f0f3e8f56146a86cf794f409e5035351a91` | `inspect_native_exports` | cp310 `.pyd` 3,420,160 B |
| `ev_6f7815e430e20bb705e087a1e6770fd3786e55074c07c45ecc867aa0e41e49a8` | `inspect_native_exports` | Linux `.so` 32 MB |
| `ev_aaa2ec0c3117f537456b0d2b328c85a5b1bf027daa2271c38f37e63d0472e900` | `inspect_analysis_view` | Linux `.so` exports (`PyInit_Robot`, `__pyx_module_is_main_Robot`) |
| `ev_cead36341c68f685eb14c363843b5cee22aa914633abbafd7c2d3ddfba447ec6` | `inspect_python_pyc` | `fen.cpython-312.pyc` |
| `ev_ba76df75ca402a8af334a5a087257d0b7dea95e4affb3d7a29e8a340f230dff4` | `analyze_javascript_application` | `frontend/dist` parent |
| `ev_a24ca29fcf6e5cb3d8c6d80d1ec776626e278035817229774445c000507ea3bb` | `inspect_analysis_view` | `frontend/dist` summary (32,180 AST nodes) |

---

## Appendix D — Pipeline A-B-C-D dựng lại

Sau báo cáo này, một pipeline A-B-C-D mới đã được thêm vào repo:

- Entry point: `ChessRobot/chessrobotABCD.py`
- Package: `ChessRobot/abcd/`
- Tài liệu: `ChessRobot/ABCD_PIPELINE.md`
- Launcher: `run_abcd.bat`
- Test logic: `python chessrobotABCD.py --logic-test` (14 case)

Khác biệt chính so với `fen.py`:
- `chess.Board` là nguồn sự thật; vision chỉ giải thích **một nước hợp lệ**.
- Null hypothesis + occupancy bitboard thay cho heuristic `checkRecog`.
- Hỗ trợ logic promotion/castling/en passant; payload có `promotion`, `to_piece` cho en passant.
- Auto-orientation 4 hướng; interaction zone + motion filter.
- Relay `server.js` và middleware được giữ nguyên theo bản gốc; pipeline mới tự tương thích bằng cách tách FEN-only và robot command thành hai TCP write cách nhau ~0.2 s.

---

## Appendix E — Những điểm cần hỏi chủ repo

1. Mode chơi thực tế đang dùng là gì? Nếu chỉ mode 1, có thể xóa mode 2–4.
2. `PHOME` mới đã calibrate trên robot thật hay simulator?
3. Có cần frontend không? Nếu có, có biết lỗi duplicate command chưa?
4. Castling/promotion/en passant có nằm trong scope không?
5. `fairino.bak` (SDK 2.2.0) có phải bản muốn dùng không?
6. Có dùng `.pyd` Cython hay chỉ dùng `Robot.py`?
7. Camera thật là USB/IP nào, index nào, gắn cố định hay di động?
8. Có log/anchor nào từ lần chạy thật để đối chiếu FEN không?

---

*Hết báo cáo.*
