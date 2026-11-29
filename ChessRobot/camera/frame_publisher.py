"""Thread-safe frame store used by the MJPEG / snapshot endpoints.

Two views are kept:

* ``raw`` – full camera frame, no overlay (what the player should see)
* ``ai``  – 640x480 frame the vision pipeline is actually looking at

``publish`` is O(1) and never encodes.  Encoding happens lazily in
``latest_jpeg``, outside the frame lock and once per view (a shared lock avoids
two HTTP clients encoding the same frame twice).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Deque, Dict, Optional, Tuple

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None


VIEWS = ("raw", "ai")


class FramePublisher:
    def __init__(
        self,
        max_fps: int = 30,
        ai_width: int = 640,
        stream_width: int = 1280,
        quality: int = 80,
    ):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._encode_lock = threading.Lock()
        self._frames: Dict[str, Any] = {}
        self._frame_ts: Dict[str, float] = {}
        self._seq: Dict[str, int] = {view: 0 for view in VIEWS}
        self._jpeg: Dict[str, Optional[bytes]] = {view: None for view in VIEWS}
        self._jpeg_ts: Dict[str, float] = {view: 0.0 for view in VIEWS}
        self._publish_times: Deque[float] = deque(maxlen=60)
        self._max_fps = max(1, int(max_fps))
        self._ai_width = int(ai_width)
        self._stream_width = int(stream_width)
        self._quality = int(quality)

    # -- producer ---------------------------------------------------------
    def publish(self, view: str, frame_bgr) -> None:
        if frame_bgr is None:
            return
        if view not in VIEWS:
            raise ValueError(f"unknown view: {view}")
        now = time.time()
        with self._cond:
            self._frames[view] = frame_bgr
            self._frame_ts[view] = now
            self._seq[view] = self._seq.get(view, 0) + 1
            if view == "raw":
                self._publish_times.append(now)
            self._cond.notify_all()

    def clear(self, view: Optional[str] = None) -> None:
        """Drop cached frames/JPEGs so paused or switched cameras never serve stale images."""
        targets = VIEWS if view is None else (view,)
        with self._cond:
            for key in targets:
                if key not in VIEWS:
                    continue
                self._frames.pop(key, None)
                self._frame_ts.pop(key, None)
                self._jpeg[key] = None
                self._jpeg_ts[key] = 0.0
            if view is None or view == "raw":
                self._publish_times.clear()
            self._cond.notify_all()

    # -- consumer ---------------------------------------------------------
    def has_frame(self, view: str = "raw") -> bool:
        with self._lock:
            return view in self._frames

    def latest_frame(self, view: str = "raw"):
        with self._lock:
            return self._frames.get(view)

    def wait_for_jpeg(
        self, view: str = "raw", last_seq: int = 0, timeout: float = 0.5
    ) -> Tuple[Optional[bytes], int]:
        """Wait for a frame newer than ``last_seq`` (or timeout) and return ``(jpeg, seq)``."""
        if view not in VIEWS:
            return None, last_seq
        with self._cond:
            if self._seq.get(view, 0) <= last_seq or view not in self._frames:
                self._cond.wait(timeout=max(0.01, float(timeout)))
            seq = self._seq.get(view, 0)
            if seq <= last_seq or view not in self._frames:
                return None, seq
        data = self.latest_jpeg(view)
        return data, seq

    def latest_jpeg(self, view: str = "raw") -> Optional[bytes]:
        """Return the newest JPEG for ``view`` or ``None`` before the first frame."""

        if view not in VIEWS:
            return None
        now = time.time()
        min_interval = 0.85 / self._max_fps
        with self._lock:
            frame = self._frames.get(view)
            if frame is None:
                return None
            last_jpeg_ts = self._jpeg_ts.get(view, 0.0)
            fresh = self._frame_ts.get(view, 0.0) > last_jpeg_ts
            in_rate = last_jpeg_ts == 0.0 or (now - last_jpeg_ts) >= min_interval
            if not (fresh and in_rate):
                return self._jpeg.get(view)

        with self._encode_lock:
            # Re-check: another client may have encoded while we waited.
            with self._lock:
                frame = self._frames.get(view)
                if frame is None:
                    return None
                frame_ts = self._frame_ts.get(view, 0.0)
                last_jpeg_ts = self._jpeg_ts.get(view, 0.0)
                fresh = frame_ts > last_jpeg_ts
                in_rate = last_jpeg_ts == 0.0 or (time.time() - last_jpeg_ts) >= min_interval
                if not (fresh and in_rate):
                    return self._jpeg.get(view)
                target = self._ai_width if view == "ai" else self._stream_width
                quality = self._quality

            data = self._encode(frame, target, quality)
            with self._lock:
                if data is not None:
                    self._jpeg[view] = data
                    self._jpeg_ts[view] = frame_ts or time.time()
                return data if data is not None else self._jpeg.get(view)

    def _encode(self, frame, target_width: int, quality: int) -> Optional[bytes]:
        if cv2 is None:
            return None
        try:
            if target_width and frame.shape[1] > target_width:
                height = int(frame.shape[0] * target_width / frame.shape[1])
                frame = cv2.resize(frame, (target_width, height))
            ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
            return buf.tobytes() if ok else None
        except Exception as exc:
            print(f"[publisher] encode failed: {exc}")
            return None

    # -- diagnostics ------------------------------------------------------
    def fps(self, view: str = "raw") -> int:
        if view != "raw":
            return 0
        with self._lock:
            times = list(self._publish_times)
        if len(times) < 2:
            return 0
        span = times[-1] - times[0]
        if span <= 0:
            return 0
        return int(round((len(times) - 1) / span))

    def stats(self) -> Dict[str, Any]:
        fps = self.fps("raw")
        with self._lock:
            return {
                "frames": dict(self._frame_ts),
                "jpeg": dict(self._jpeg_ts),
                "fps": fps,
                "views": list(VIEWS),
            }
