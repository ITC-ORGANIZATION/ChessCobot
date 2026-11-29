# Task 01 — Camera config + capture cross-platform

> Model thực hiện: đọc `ui-v1/06-camera.md` §2, §2d trước khi làm.

## Mục tiêu

Thay việc mở camera **hardcode** (`cv2.VideoCapture(1)`) bằng cấu hình trong `config.yaml`,
chạy được trên cả **Windows và Linux**, đọc 1080p gốc và **thu nhỏ 640×480 cho AI**.

## Hiện trạng

- `ChessRobot/chessrobotAI.py` dòng 153: `cam = cv2.VideoCapture(1)` — hardcode index.
- Engine Stockfish dòng 140: đường dẫn `.exe` hardcode cho Windows.
- `ChessRobot/config.yaml` đã tồn tại (models, resources, processing, fen_mapping…).

## Yêu cầu

### 1.1 Thêm cấu hình vào `ChessRobot/config.yaml`

**Giữ nguyên các key hiện có**, chỉ thêm 3 section mới:

```yaml
camera:
  backend: auto            # auto | dshow | msmf | v4l2
  index_windows: 1         # index trên Windows (DirectShow)
  index_linux: 0           # index trên Linux (V4L2)
  native: { width: 1920, height: 1080 }   # độ phân giải gốc của camera
  ai:     { width: 640,  height: 480  }   # kích thước AI xử lý
  fps: 30
  fourcc: MJPG             # MJPG để 1080p@30 qua USB2
  stream_width: 1280       # thu nhỏ ảnh gốc trước khi stream (dùng ở task 02/04)

engine:
  path_windows: "D:\\Workspaces\\chess - Copy\\stockfish\\stockfish-windows-x86-64-avx2.exe"
  path_linux: "/usr/local/bin/stockfish"
  think_ms: 2000

server:
  host: 0.0.0.0
  port: 8000
```

Ghi chú: đường dẫn `engine.path_windows` giữ giá trị hiện đang hardcode trong code.

### 1.2 Hàm nạp config

Tạo `ChessRobot/config_loader.py` với hàm:

```python
def load_config(path: str = "config.yaml") -> dict:
    """yaml.safe_load; trả dict. Không throw nếu thiếu key — trả giá trị mặc định hợp lý."""
```

- Dùng `pathlib` để tìm file tương đối theo thư mục chạy script.
- Có `__main__` để test: `python config_loader.py` in ra dict đã nạp.

### 1.3 Hàm mở camera cross-platform

Tạo `ChessRobot/camera_source.py`:

```python
def open_camera(cfg: dict) -> cv2.VideoCapture:
    """Chọn backend + index theo OS, đặt 1080p + MJPG + fps, trả VideoCapture đã mở."""
```

Quy tắc bắt buộc:

- Backend `auto` → Windows dùng `cv2.CAP_DSHOW`, còn lại dùng `cv2.CAP_V4L2`.
- Backend tường minh: `dshow→CAP_DSHOW`, `msmf→CAP_MSMF`, `v4l2→CAP_V4L2`, khác → `CAP_ANY`.
- Index: `sys.platform == "win32"` → `camera.index_windows`, ngược lại `camera.index_linux`.
- Đặt theo thứ tự: `CAP_PROP_FOURCC` (dùng `cv2.VideoWriter_fourcc(*fourcc)`),
  `CAP_PROP_FRAME_WIDTH/HEIGHT` (native), `CAP_PROP_FPS`.
- Nếu `isOpened()` false → ném ngoại lệ rõ ràng (message: `"Không mở được camera index X"`).
- Log ra console: backend, index, kích thước thực tế đọc được
  (`cap.get(CAP_PROP_FRAME_WIDTH/HEIGHT/FPS/FOURCC)`).

### 1.4 Đấu vào `chessrobotAI.py`

- Thay `engine_path` hardcode bằng `cfg["engine"]` (chọn theo OS) qua `config_loader`.
- Thay `cam = cv2.VideoCapture(1)` bằng `cam = open_camera(cfg)`.
- **Thu nhỏ 1080p → 640×480** trước khi đưa vào vision: thêm bước
  `frame = cv2.resize(frame, (cfg["camera"]["ai"]["width"], cfg["camera"]["ai"]["height"]))`
  ngay sau `cam.read()` thành công (trước `piece.processFrame` và `getCorners`).
- `getCorners(cam, corner)` và `playChess(...)` phải giữ nguyên chữ ký (nhận `cam`).

## Ràng buộc

- Không đổi logic `getCorners`/`playChess`/`getFEN`.
- Không xoá comment `# cam = cv2.VideoCapture("test/video2.mp4")` (giữ để test file video).
- Không import thêm thư viện ngoài `cv2`, `yaml`, `sys`, `pathlib` (đã có trong env).

## Tiêu chí nghiệm thu

1. `python config_loader.py` in dict có đủ `camera/engine/server`.
2. Trên máy có webcam USB: chạy `chessrobotAI.py` mở được camera ở 1080p, log kích thước
   thực tế ≈ 1920×1080 (hoặc kích thước camera hỗ trợ), AI xử lý frame 640×480.
3. Đổi `camera.index_windows`/`index_linux` trong config → code dùng index mới, không cần sửa code.
4. Chạy với file video (`cam = cv2.VideoCapture("test/video2.mp4")`) vẫn chạy không lỗi.
5. Không còn chuỗi hardcode `cv2.VideoCapture(1)` và đường dẫn `.exe` trong code.
