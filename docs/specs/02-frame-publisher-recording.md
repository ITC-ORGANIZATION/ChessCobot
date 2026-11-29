# Task 02 — FramePublisher + ghi hình (data tuning model)

> Model thực hiện: đọc `ui-v1/06-camera.md` §2, §3, §4 trước khi làm.
> Phụ thuộc: Task 01 (đã có `camera_source.open_camera` + cấu hình).

## Mục tiêu

1. `FramePublisher` giữ **2 frame** (`raw` + `ai`) cho luồng MJPEG (task 04 dùng).
2. **Ghi hình camera** để lưu lại làm **data huấn luyện/tuning model** — đây là yêu cầu
   quan trọng: ghi lại luồng camera thật, đầy đủ, sạch, có tổ chức để sau này gán nhãn.

## Yêu cầu

### 2.1 `ChessRobot/frame_publisher.py`

```python
class FramePublisher:
    def __init__(self, max_fps=15, ai_width=640, stream_width=1280, quality=80): ...
    def publish(self, view: str, frame_bgr): ...        # view ∈ {"raw","ai"}
    def latest_jpeg(self, view: str = "raw") -> bytes | None: ...
```

Yêu cầu chi tiết (theo đúng `06-camera.md` §3):

- `publish` chỉ ghi tham chiếu ndarray + timestamp, **O(1)**, có `threading.Lock`.
- `latest_jpeg` encode JPEG **ngoài lock**; cache riêng theo `view` (không encode trùng khi
  nhiều client); resize: `ai`→`ai_width`, `raw`→`stream_width`; trả `None` nếu chưa có frame.
- Throttle `max_fps`; nếu frame chưa mới thì trả cache cũ (không block client).

### 2.2 `ChessRobot/video_recorder.py` — ghi hình làm data

```python
class VideoRecorder:
    def start(self, output_dir, width, height, fps, codec="mp4v") -> None
    def write(self, frame_bgr) -> None      # frame gốc (raw, chưa annotate)
    def stop(self) -> str                   # trả đường dẫn file đã ghi
    @property
    def recording(self) -> bool
```

Cấu hình thêm vào `config.yaml` (task 01):

```yaml
recording:
  enabled: false           # mặc định tắt
  output_dir: "data/recordings"
  width: 1920              # ghi theo native (ảnh gốc để gán nhãn)
  height: 1080
  fps: 15                  # ghi 15fps là đủ cho data
  codec: "mp4v"            # mp4v (Win) / x264 nếu có; chấp nhận avi/MJPG
  dump_frames: false       # nếu true: dump thêm ảnh frame_%06d.jpg
  dump_interval: 1         # dump mỗi N frame
```

Hành vi:

- `start()` tạo thư mục phiên theo timestamp: `data/recordings/YYYYmmdd_HHMMSS/`.
- Ghi video `video.mp4` (codec theo config) bằng `cv2.VideoWriter`.
- Nếu `dump_frames: true`: dump ảnh `frames/frame_%06d.jpg` (chất lượng 95) mỗi `dump_interval`.
- Ghi kèm `meta.json`: `{started_at, width, height, fps, codec, source:"raw"}`.
- `write()` nhận frame **raw 1080p chưa annotate** (để gán nhãn cho YOLO). Nếu `recording` false
  thì bỏ qua (no-op). Ghi ở **worker thread + queue có giới hạn** để không kéo FPS vision;
  nếu queue đầy thì **bỏ frame** (không block, không crash).
- `stop()` đóng `VideoWriter`, ghi `ended_at` vào meta, trả đường dẫn.

### 2.3 Đấu vào `chessrobotAI.py`

Trong vòng `playChess`, sau `cam.read()` và resize:

```python
frame_ai = cv2.resize(frame_raw, (ai_w, ai_h))      # cho AI
# ... vision dùng frame_ai (như cũ)
publisher.publish("raw", frame_raw)
publisher.publish("ai", frame_ai)                   # frame_ai sau khi processFrame (có overlay)
if recorder.recording:
    recorder.write(frame_raw)
```

- `publish("ai", ...)` nhận frame **sau khi** `piece.processFrame` (đã vẽ bbox/lưới) — đây là
  ảnh "AI nhìn thấy".
- `publish("raw", ...)` nhận frame gốc.
- Khởi tạo `FramePublisher`/`VideoRecorder` trong `main()` (đọc config).

## Ràng buộc

- `VideoRecorder.write` **không** được chặn vòng vision (dùng queue + thread, hoặc tối thiểu
  là `VideoWriter.write` nhanh + bỏ frame khi chậm).
- Ghi **raw** (không overlay) — mục đích là data sạch cho tuning.
- Không ghi log ra file.

## Tiêu chí nghiệm thu

1. Chạy AI với file video `test/video2.mp4`: bật `recording.enabled: true` → tạo được
   `data/recordings/<timestamp>/video.mp4` mở lại được, `meta.json` hợp lệ.
2. Bật `dump_frames: true` → có `frames/frame_000001.jpg`, ... đúng nhịp.
3. Đo FPS vision khi đang ghi hình **và** có 1 client lấy MJPEG → FPS không tụt quá 20%.
4. `FramePublisher.latest_jpeg("ai")` trả JPEG 640×480, `("raw")` trả JPEG 1280-wide.
5. Không có exception khi `write` được gọi mà chưa `start()`.
