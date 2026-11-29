# 06 — Kế hoạch luồng camera (Vision → UI)

> Bổ sung cho `ui-v1/`. Trả lời: làm sao lấy hình từ camera overhead của pipeline
> và show lên UI thật (thay webcam `getUserMedia` của prototype).

---

## 1. Mục tiêu

- UI hiển thị **đúng khung hình camera mà vision đang xử lý** (không phải webcam máy).
- Người chơi / kỹ thuật viên chọn được camera (OpenCV index) ngay trên web.
- Độ trễ thấp (~1–2 khung), mượt (≥15 FPS), không kéo theo WebSocket/npm.

**Chọn công nghệ: MJPEG over HTTP** (`multipart/x-mixed-replace`).

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| **MJPEG** | `<img>` nhận tự nhiên, không lib, độ trễ thấp | tốn băng thông hơn WebRTC | ✅ chọn |
| JPEG snapshot poll | đơn giản nhất | 10–15 req/s, kém mượt | dự phòng |
| WebRTC | mượt, nén tốt | cần signaling, phức tạp, thừa với kiosk | bỏ |

---

## 2. Pipeline hiện tại → đích

Hiện tại (`chessrobotAI.py`):

```python
cam = cv2.VideoCapture(1)                 # camera overhead, index 1
...
ok, frame = cam.read()                    # mỗi vòng vision
frame = piece.processFrame(frame)         # vẽ bbox/lưới lên frame
cv2.imshow("Chess Stream", frame)         # chỉ hiện cửa sổ local
```

Đích: đọc camera **1080p gốc**, thu nhỏ **640×480 cho AI**, và publish **cả hai** khung để
UI tuỳ chọn xem.

```
 VideoCapture (1080p native)
      │  cam.read()
      ▼
 frame_raw (1920×1080)
      │
      ├──► resize 640×480 ──► vision (piece/hand/corner → FEN) ──► game state
      │                              │
      │                              └──► publish("ai",  frame_ai)      ← 640×480 + overlay
      │
      └──► publish("raw", frame_raw)                                   ← 1080p gốc (thu nhỏ khi stream)

   FramePublisher (giữ 2 frame: raw + ai)
      │
      ▼
   GET /api/v1/cameras/current/stream?view=raw|ai  ──► <img> trong UI
```

- **AI chỉ dùng 640×480** (đúng kích thước chuẩn pipeline đang giả định).
- **UI mặc định xem `raw`** (ảnh gốc 1080p), **đổi sang `ai`** để thấy bbox/góc AI đang xử lý.
- Publish **không chặn** vision: chỉ ghi tham chiếu ndarray + timestamp vào lock.

---

## 2b. Một webcam — vừa show UI vừa cho AI nhận diện

Câu hỏi cốt lõi: **cùng một webcam** vừa phải hiện lên màn hình, vừa là nguồn ảnh cho
AI nhận diện. Có hai cách nghĩ, và đây là điểm dễ sai nhất:

| Cách | Hệ quả | Kết luận |
|---|---|---|
| Mở webcam **2 lần** (1 cho UI, 1 cho AI) | DirectShow/Windows khoá thiết bị vào 1 handle → "device busy", hoặc 2 luồng lệch timestamp, CPU x2 | ❌ |
| Mở **1 lần**, mỗi frame chia cho **cả hai** người dùng | UI xem đúng khung hình AI đang xử lý, cùng timestamp, rẻ CPU | ✅ chọn |

**Thiết kế chọn:** một `VideoCapture`, một vòng `cam.read()` duy nhất; mỗi frame đi hai
ngả:

```
            ┌──────────── cam.read() (1 vòng duy nhất) ────────────┐
            ▼                                                       ▼
   vision (piece/hand/corner → FEN)              FramePublisher (frame mới nhất)
            │                                                       │
   game state (AI nhận diện)                       MJPEG ──► <img> (UI show)
```

Nhờ vậy, **không lệch, không tốn thêm camera**, và UI có thể xem **một trong hai** khung từ
cùng một nguồn:

| View | Ảnh | Dùng cho |
|---|---|---|
| `raw` (mặc định) | 1080p gốc, sạch | người chơi xem bàn cờ |
| `ai` | 640×480 + overlay (bbox/lưới/góc) | operator/debug, màn Calibrating |

Đổi view chỉ là đổi `src` của `<img>` (không mở thêm camera, không ảnh hưởng vision).

---

## 2c. Vấn đề có thể xảy ra & cách giải quyết

| # | Vấn đề | Hậu quả nếu bỏ qua | Cách giải quyết |
|---|---|---|---|
| 1 | Mở camera 2 lần | "device busy" / 2 luồng lệch nhau | 1 read loop, chia sẻ frame |
| 2 | Encode JPEG ngay trong vòng vision | FPS vision tụt → nhận diện sai, robot chậm | `FramePublisher` giữ frame bằng lock; **encode ngoài lock**, ở thread HTTP |
| 3 | Nhiều client (tab) cùng xem | mỗi client encode riêng → CPU nổ | **cache 1 JPEG mới nhất**, mọi client đọc chung bytes |
| 4 | UI 15 FPS vs vision 30 FPS | lãng phí CPU/bandwidth | throttle stream 15 FPS; vision vẫn đọc đủ frame |
| 5 | Camera bị rút giữa ván | `cam.read()` = False, code hiện tại `break` (thoát game) | phát hiện → reopen có backoff → báo `CAMERA_MISSING`, không crash |
| 6 | Đổi camera giữa ván | homography sai → nhận diện lệch | chỉ cho đổi khi **không** đang chơi; nếu đang chơi trả `409`, hoặc bắt `recalibrate` + ván mới |
| 7 | `processFrame` vẽ lên frame **in-place** | ảnh đã annotate nhiễm vào frame cho vision | vision dùng **raw**; copy trước khi vẽ overlay cho UI |
| 8 | 4:3 (640×480) vs card 16:9 | méo / letterbox | `object-fit: cover` + resize 640 cho stream |
| 9 | Autofocus/exposure lúc khởi động | 4 góc không ổn định | warmup vài frame, cố định exposure nếu camera hỗ trợ |
| 10 | Ánh sáng triển lãm (mixed) | nhận diện kém | UI show đúng frame để operator thấy; threshold trong vision |
| 11 | GIL: encode (C, release GIL) cạnh tranh YOLO | frame chậm nhẹ | chấp nhận (encode giải phóng GIL); nếu cần đẩy encode sang worker thread |
| 12 | Latency/stale | UI thấy bàn cũ | `Cache-Control: no-store`, không buffer, 15 FPS |
| 13 | Bảo mật (mở camera + API ra mạng) | bị xem trộm | v1 bind localhost / LAN nội bộ, chưa cần auth |

Ba vấn đề hay gặp nhất ở triển lãm là **#5 (camera rớt)**, **#6 (đổi camera giữa ván)** và
**#9 (chưa ổn định lúc khởi động)** — nên xử lý trước.

---

## 2d. Cấu hình camera cross-platform (Windows + Linux)

USB camera đọc qua OpenCV, nhưng **index và backend khác nhau giữa Windows và Linux**.
Đưa hết vào `config.yaml` (đã có sẵn trong `ChessRobot/`):

```yaml
camera:
  backend: auto            # auto | dshow | msmf | v4l2
  index_windows: 1         # index trên Windows (DirectShow)
  index_linux: 0           # index trên Linux (V4L2)
  native: { width: 1920, height: 1080 }   # độ phân giải camera gốc
  ai:     { width: 640,  height: 480  }   # kích thước AI xử lý
  fps: 30
  fourcc: MJPG             # bắt buộc MJPG để 1080p@30 qua USB2
  stream_width: 1280       # thu nhỏ raw trước khi đẩy MJPEG

engine:
  path_windows: "D:\\...\\stockfish-windows-x86-64-avx2.exe"
  path_linux: "/usr/local/bin/stockfish"
  think_ms: 2000

server:
  host: 0.0.0.0
  port: 8000
```

Khởi tạo camera (trong `chessrobotAI.py`):

```python
import sys, os, cv2

def open_camera(cfg):
    # chọn backend theo OS
    if cfg["backend"] == "auto":
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_V4L2
    else:
        backend = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF,
                   "v4l2": cv2.CAP_V4L2}.get(cfg["backend"], cv2.CAP_ANY)

    idx = cfg["index_windows"] if sys.platform == "win32" else cfg["index_linux"]
    cap = cv2.VideoCapture(idx, backend)

    # đặt 1080p + MJPG (đủ băng thông USB cho 30fps)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*cfg["fourcc"]))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  cfg["native"]["width"])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg["native"]["height"])
    cap.set(cv2.CAP_PROP_FPS, cfg["fps"])
    return cap
```

Lưu ý cross-platform:

- **Windows** nên dùng `CAP_DSHOW` (index USB ổn định, hỗ trợ MJPG); `CAP_MSMF` đôi khi chậm/lệch index.
- **Linux** dùng `CAP_V4L2` (mặc định); index thường `0` cho webcam đầu tiên.
- **1080p@30 qua USB2 bắt buộc MJPG** — nếu chỉ YUY2 thì USB2 chỉ kịp ~5 FPS. Nếu camera không
  hỗ trợ MJPG, hạ `fps` hoặc `native` xuống.
- AI luôn `resize` xuống 640×480 trước khi đưa vào vision (đúng kích thước pipeline giả định).

---

## 3. Thành phần `FramePublisher`

Trách nhiệm: giữ **hai** frame mới nhất (`raw` + `ai`) + encode JPEG theo yêu cầu, thread-safe.

```python
import threading, time, cv2

class FramePublisher:
    def __init__(self, max_fps=15, ai_width=640, stream_width=1280, quality=80):
        self._lock = threading.Lock()
        self._frames = {}            # {"raw": ndarray, "ai": ndarray}
        self._ts = {}                # timestamp theo view
        self._jpeg = {}              # cache bytes JPEG theo view
        self._jpeg_ts = {}
        self._max_fps = max_fps
        self._ai_width = ai_width
        self._stream_width = stream_width
        self._quality = quality

    def publish(self, view, frame_bgr):          # view = "raw" | "ai"
        with self._lock:
            self._frames[view] = frame_bgr
            self._ts[view] = time.time()

    def latest_jpeg(self, view="raw"):
        with self._lock:
            f = self._frames.get(view)
            if f is None:
                return None
            fresh = self._ts[view] > self._jpeg_ts.get(view, 0)
            in_rate = time.time() - self._jpeg_ts.get(view, 0) >= 1.0 / self._max_fps
            if not (fresh and in_rate):
                return self._jpeg.get(view)      # trả cache cũ cho mọi client
        # encode ngoài lock để không chặn vision
        target = self._ai_width if view == "ai" else self._stream_width
        if f.shape[1] > target:
            f = cv2.resize(f, (target, int(f.shape[0] * target / f.shape[1])))
        ok, buf = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, self._quality])
        if ok:
            data = buf.tobytes()
            with self._lock:
                self._jpeg[view] = data
                self._jpeg_ts[view] = time.time()
            return data
        with self._lock:
            return self._jpeg.get(view)
```

Điểm mấu chốt:

- `publish(view, frame)` chỉ ghi biến (O(1)), gọi **mỗi vòng** trong `playChess`.
  Trong vòng lặp: `publisher.publish("raw", frame_raw)` và `publisher.publish("ai", frame_ai)`.
- `latest_jpeg(view)` encode ngoài lock, cache riêng theo `view` → không encode trùng (vấn đề #3).
- `ai` thu nhỏ 640, `raw` thu nhỏ `stream_width` (1280) khi stream để đỡ tốn băng thông.

---

## 4. Endpoint MJPEG

Handler HTTP ghi luồng `multipart/x-mixed-replace`:

```
HTTP/1.1 200 OK
Content-Type: multipart/x-mixed-replace; boundary=frame

--frame
Content-Type: image/jpeg
Content-Length: <n>

<bytes jpeg>
--frame
Content-Type: image/jpeg
...
```

```python
def do_GET_camera(self):
    view = self.query.get("view", "raw")
    if view not in ("raw", "ai"):
        view = "raw"
    self.send_response(200)
    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
    self.end_headers()
    last_sent = b""
    try:
        while True:
            data = publisher.latest_jpeg(view)
            if data and data != last_sent:      # chỉ gửi khi có khung MỚI
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n"
                                 b"Content-Length: %d\r\n\r\n" % len(data))
                self.wfile.write(data + b"\r\n")
                last_sent = data
            time.sleep(1.0 / 15)                # nhịp 15 FPS, không busy-loop
    except (BrokenPipeError, ConnectionResetError):
        pass                                   # client ngắt → thoát luồng
```

- `view=raw` (mặc định) → ảnh gốc 1080p thu nhỏ; `view=ai` → 640×480 + overlay.
- Chỉ gửi khi bytes **khác** khung vừa gửi (tránh lặp cùng JPEG khi không có frame mới).
- Sleep `1/fps` để không busy-loop; client ngắt ⇒ handler thoát, không ảnh hưởng vision.
- Nhiều client: mỗi client một thread (dùng `ThreadingHTTPServer`), cùng đọc `publisher`.

### Snapshot (debug / fallback)

`GET /api/v1/cameras/current/snapshot?view=raw` trả 1 JPEG `image/jpeg`, hữu ích khi UI chỉ
cần làm mới hình thủ công (kiosk ít cấu hình).

---

## 5. Chọn camera trên web

Production không dùng webcam trình duyệt — chọn **OpenCV device index** phía server.

| Endpoint | Mô tả |
|---|---|
| `GET /api/v1/cameras` | probe index `0..N`, trả danh sách + index đang chọn |
| `PUT /api/v1/cameras/current` | `{ "id": 1 }` → đóng `VideoCapture` cũ, mở index mới |

```json
// GET /api/v1/cameras
{
  "cameras": [
    { "id": 0, "name": "USB2.0 Camera", "available": true },
    { "id": 1, "name": "Integrated Camera", "available": true }
  ],
  "selected": 1
}
```

Probe: thử `cv2.VideoCapture(i).isOpened()` cho `i in range(4)`. Lưu index vào
`ChessRobot/config.yaml` (mục `camera.index_windows` / `index_linux`) để lần sau khởi động
dùng đúng camera theo OS.

Đổi camera = reopen `VideoCapture` + **chạy lại hiệu chuẩn 4 góc** (vì homography thay đổi).
UI báo "Đang đổi camera…" rồi sang `CALIBRATING`.

---

## 6. Thay đổi ở UI (component camera)

Component camera hiện có (`camera-*`) cần thêm **nguồn** (source) và **chế độ xem** (view):

| Nguồn | Dùng khi | Cách lấy hình |
|---|---|---|
| `mjpeg` | **production (mặc định)** | `<img src="/api/v1/cameras/current/stream">` |
| `webcam` | dev/test | `<video>` + `getUserMedia` (như prototype hiện tại) |

| View | `src` của `<img>` | Thấy gì |
|---|---|---|
| `raw` (mặc định) | `.../stream?view=raw` | ảnh gốc 1080p (thu nhỏ) |
| `ai` | `.../stream?view=ai` | 640×480 + bbox/lưới/góc |

Thay đổi tối thiểu trong `app.js`:

```js
function cameraStart() {
  if (settings.cameraSource === "mjpeg") {
    applyCameraView();                       // set <img src> theo view
    setCameraState("ok", "Đang nhận hình");
  } else {
    /* giữ nguyên getUserMedia hiện tại */
  }
}

function applyCameraView() {
  const view = settings.cameraView || "raw";           // raw | ai
  img.src = `/api/v1/cameras/current/stream?view=${view}`;
  img.hidden = false;                                  // <img> tự nhận MJPEG
}
```

- `cameraRefreshDevices()`: với `mjpeg` gọi `GET /api/v1/cameras`; với `webcam` giữ `enumerateDevices`.
- `<select data-camera-select>`: đổ từ `/api/v1/cameras` khi nguồn là `mjpeg`.
- Chọn camera ⇒ `PUT /api/v1/cameras/current` (không phải `getUserMedia({deviceId})`).
- **Toggle view**: thêm nút "Xem AI" / "Xem gốc" trên card camera (và trong Cài đặt → Thiết bị);
  đổi view chỉ đổi `src`, không gọi lại server.
- FPS hiển thị: đếm frame nhận được trên `<img>` (event `load`), hoặc đọc `status.camera.fps`.

---

## 7. Chế độ xem (raw / ai)

Đã chốt theo góp ý của anh: **mặc định `raw`**, tuỳ chọn đổi sang `ai`.

| View | Thấy gì | Dùng cho |
|---|---|---|
| `raw` (mặc định) | 1080p gốc, sạch, không overlay | người chơi xem bàn cờ |
| `ai` | 640×480 + overlay (bbox quân, lưới ô, 4 góc) | operator/debug, màn Calibrating |

- Cả hai lấy từ **cùng một** `VideoCapture`, chỉ khác frame publish (`raw` vs `ai`).
- Vision luôn xử lý `raw` đã thu nhỏ 640×480; overlay **chỉ** vẽ cho bản `ai` (copy trước khi
  vẽ để không nhiễm frame gốc).

---

## 8. Độ trễ & hiệu năng (mục tiêu)

| Chỉ số | Mục tiêu |
|---|---|
| Độ trễ camera→UI | ≤ 2 khung (~130 ms @ 15 FPS) |
| FPS UI | ≥ 15 (đủ mượt cho xem bàn cờ tĩnh) |
| `raw` gửi | 1280×720 JPEG q=80 (~60–120 KB/khung) |
| `ai` gửi | 640×480 JPEG q=80 (~40–80 KB/khung) |
| CPU encode | chỉ khi có client xem camera; cache theo view |
| Vision | không bị chặn bởi encode (encode ngoài lock) |

---

## 9. Kế hoạch triển khai (theo bước)

| Bước | Việc | Kết quả kiểm chứng |
|---|---|---|
| 1 | Thêm `camera`/`engine`/`server` vào `config.yaml` + `open_camera()` cross-platform | mở được 1080p trên cả Win/Linux |
| 2 | Thêm `FramePublisher` (raw + ai) + `publish()` vào vòng `playChess` | log FPS publish |
| 3 | Thêm endpoint snapshot `?view=raw|ai` | mở trình duyệt thấy ảnh tĩnh |
| 4 | Thêm MJPEG `?view=raw|ai` | `<img>` chạy mượt |
| 5 | Thêm `/cameras` + `PUT /cameras/current` | đổi index → hình đổi |
| 6 | UI: nguồn `mjpeg` + toggle view + đấu select vào API | đổi view/camera trên web |
| 7 | Đổi camera → auto `recalibrate` | homography cập nhật |
| 8 | Tối ưu (resize/q, multi-client, cache theo view) | CPU ổn định khi 2 client |

**Test nhanh không cần robot:** chạy AI với file video (`cam = VideoCapture("test/video2.mp4")`)
thay vì camera thật, rồi mở `/api/v1/cameras/current/stream` — toàn bộ luồng HTTP/MJPEG vẫn chạy.

---

## 10. Câu hỏi mở

| # | Câu hỏi | Quyết định |
|---|---|---|
| Q-C1 | View mặc định | `raw` ✅ (tuỳ chọn đổi sang `ai`) |
| Q-C2 | Camera index lưu đâu | `config.yaml → camera.index_windows/index_linux` ✅ |
| Q-C3 | Có cần WebRTC về sau | chỉ khi nhiều viewer/thấp latency hơn nữa |
| Q-C4 | USB camera + cross-platform | dùng `CAP_DSHOW` (Win) / `CAP_V4L2` (Linux), MJPG 1080p ✅ |
| Q-C4 | FPS gửi | 15 mặc định, chỉnh trong config |
