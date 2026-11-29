"""Record the camera stream as training data.

The recorder deliberately writes the *raw* (unannotated) frames.  A bounded
queue plus a worker thread keep ``VideoWriter`` away from the vision loop; when
the queue is full frames are dropped instead of slowing recognition.

Output layout::

    data/recordings/20261121_153000/
        video.mp4
        meta.json
        frames/frame_000001.jpg      # only when dump_frames is enabled
"""

from __future__ import annotations

import json
import queue
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None


class VideoRecorder:
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = dict(config or {})
        self._lock = threading.RLock()
        self._queue: "queue.Queue[Any]" = queue.Queue(
            maxsize=int(self.config.get("queue_size", 8) or 8)
        )
        self._thread: Optional[threading.Thread] = None
        self._writer = None
        self._recording = False
        self._output_dir: Optional[Path] = None
        self._video_path: Optional[Path] = None
        self._meta: Dict[str, Any] = {}
        self._frame_index = 0
        self._dropped = 0
        self._dump_frames = bool(self.config.get("dump_frames", False))
        self._dump_interval = max(1, int(self.config.get("dump_interval", 1) or 1))

    # -- lifecycle --------------------------------------------------------
    def start(
        self,
        output_dir: Optional[str | Path] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        fps: Optional[int] = None,
        codec: Optional[str] = None,
    ) -> str:
        if cv2 is None:
            raise RuntimeError("OpenCV (cv2) chưa được cài đặt")
        with self._lock:
            if self._recording:
                raise RuntimeError("Đang ghi hình rồi")

            base = Path(output_dir or self.config.get("output_dir", "data/recordings"))
            if not base.is_absolute():
                root = Path(self.config.get("_base_dir") or ".")
                base = root / base
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out = base / stamp
            out.mkdir(parents=True, exist_ok=True)

            w = int(width or self.config.get("width", 1920))
            h = int(height or self.config.get("height", 1080))
            f = int(fps or self.config.get("fps", 15))
            code = str(codec or self.config.get("codec", "mp4v") or "mp4v")

            video_path, writer = self._make_writer(out, w, h, f, code)
            if writer is None or not writer.isOpened():
                raise RuntimeError("Không tạo được VideoWriter (codec không hỗ trợ?)")

            if self._dump_frames:
                (out / "frames").mkdir(exist_ok=True)

            self._writer = writer
            self._output_dir = out
            self._video_path = video_path
            self._frame_index = 0
            self._dropped = 0
            self._meta = {
                "started_at": datetime.now().isoformat(timespec="seconds"),
                "ended_at": None,
                "width": w,
                "height": h,
                "fps": f,
                "codec": code,
                "source": "raw",
                "video": video_path.name,
                "dump_frames": self._dump_frames,
                "dump_interval": self._dump_interval,
                "frames": 0,
                "dropped": 0,
            }
            self._write_meta()

            self._recording = True
            self._thread = threading.Thread(target=self._worker, name="video-recorder", daemon=True)
            self._thread.start()
            print(f"[recorder] recording -> {video_path}")
            return str(out)

    def _make_writer(self, out: Path, width: int, height: int, fps: int, codec: str):
        fourcc = cv2.VideoWriter_fourcc(*codec[:4])
        path = out / "video.mp4"
        writer = cv2.VideoWriter(str(path), fourcc, float(fps), (width, height))
        if writer.isOpened():
            return path, writer
        writer.release()
        # Fallback that works on almost every OpenCV build.
        path = out / "video.avi"
        writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"MJPG"), float(fps), (width, height)
        )
        return path, writer

    def write(self, frame_bgr) -> None:
        """Queue one raw frame. No-op when not recording."""

        if not self._recording or frame_bgr is None:
            return
        try:
            # Copy because VideoCapture buffers may be reused by the next read.
            self._queue.put_nowait(frame_bgr.copy())
        except queue.Full:
            with self._lock:
                self._dropped += 1

    def stop(self) -> str:
        with self._lock:
            if not self._recording:
                return str(self._video_path or "")
            self._recording = False
            thread = self._thread
        # Put the sentinel *outside* the lock: the worker needs the lock while
        # draining a full queue.
        self._queue.put(None)

        if thread is not None:
            thread.join(timeout=10.0)

        with self._lock:
            writer, self._writer = self._writer, None
            if writer is not None:
                try:
                    writer.release()
                except Exception:
                    pass
            self._thread = None
            if self._meta:
                self._meta["ended_at"] = datetime.now().isoformat(timespec="seconds")
                self._meta["frames"] = self._frame_index
                self._meta["dropped"] = self._dropped
            self._write_meta()
            path = str(self._video_path or "")
        print(f"[recorder] stopped -> {path}")
        return path

    # -- worker -----------------------------------------------------------
    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                with self._lock:
                    writer = self._writer
                    if writer is None:
                        continue
                    self._frame_index += 1
                    index = self._frame_index
                    dump = self._dump_frames and (index % self._dump_interval == 0)
                    out = self._output_dir
                    width = int(self._meta.get("width") or 0)
                    height = int(self._meta.get("height") or 0)
                # The camera may deliver a different resolution than configured
                # (driver fallback). Resize so VideoWriter never drops frames.
                if width and height and (item.shape[1] != width or item.shape[0] != height):
                    try:
                        item = cv2.resize(item, (width, height))
                    except Exception:
                        pass
                writer.write(item)
                if dump and out is not None:
                    cv2.imwrite(
                        str(out / "frames" / f"frame_{index:06d}.jpg"),
                        item,
                        [int(cv2.IMWRITE_JPEG_QUALITY), 95],
                    )
            finally:
                self._queue.task_done()

    def _write_meta(self) -> None:
        if self._output_dir is None or not self._meta:
            return
        try:
            (self._output_dir / "meta.json").write_text(
                json.dumps(self._meta, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as exc:
            print(f"[recorder] meta write failed: {exc}")

    # -- state ------------------------------------------------------------
    @property
    def recording(self) -> bool:
        return bool(self._recording)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "recording": self._recording,
                "output_dir": str(self._output_dir) if self._output_dir else None,
                "video": str(self._video_path) if self._video_path else None,
                "frames": self._frame_index,
                "dropped": self._dropped,
            }
