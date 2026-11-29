"""Cross-platform USB camera access.

A single :class:`CameraManager` owns the only ``cv2.VideoCapture`` of the
process.  Both the vision loop and the MJPEG endpoints use the frames produced
here, so the device is never opened twice.

Windows uses DirectShow by default (stable indexes + MJPG), Linux uses V4L2.

Robustness notes
----------------
* Opening a webcam (especially ``CAP_DSHOW``) can block for seconds when the
  index is missing or the device is wedged.  Every open/probe therefore runs
  with a wall-clock deadline (background thread + ``join(timeout)``); a timed
  out worker releases the capture as soon as the driver returns.
* ``read`` / ``switch`` / ``close`` hold ``CameraManager._lock`` while touching
  ``VideoCapture``, so a camera switch can never release a capture that a
  reader is currently using.
* A user ``close`` (pause) is sticky: the auto-reopen path re-checks the pause
  flag and will not resurrect the device.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:  # kept optional so the module can be imported on machines without OpenCV
    import cv2
except Exception:  # pragma: no cover - deployment always has OpenCV
    cv2 = None


_BACKENDS = {
    "dshow": "CAP_DSHOW",
    "msmf": "CAP_MSMF",
    "v4l2": "CAP_V4L2",
    "any": "CAP_ANY",
}


def _camera_cfg(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return cfg.get("camera", cfg) or {}


def _require_cv2():
    if cv2 is None:
        raise RuntimeError("OpenCV (cv2) chưa được cài đặt")
    return cv2


def _timeout_s(cfg: Dict[str, Any], key: str, default_ms: float) -> float:
    """Read a millisecond timeout from config as seconds (0 = no limit)."""

    cam = _camera_cfg(cfg)
    value = cam.get(key, default_ms)
    if value is None:
        value = default_ms
    try:
        return max(0.0, float(value) / 1000.0)
    except (TypeError, ValueError):
        return max(0.0, float(default_ms) / 1000.0)


def backend_id(cfg: Dict[str, Any]) -> int:
    """Return the OpenCV backend constant for the configured backend."""

    cv = _require_cv2()
    cam = _camera_cfg(cfg)
    name = str(cam.get("backend", "auto") or "auto").lower()
    if name == "auto":
        name = "dshow" if sys.platform == "win32" else "v4l2"
    attr = _BACKENDS.get(name, "CAP_ANY")
    return getattr(cv, attr, getattr(cv, "CAP_ANY", 0))


def configured_index(cfg: Dict[str, Any]):
    """Return the configured index (int) or a video-file path (str)."""

    cam = _camera_cfg(cfg)
    if sys.platform == "win32":
        return cam.get("index_windows", 1)
    return cam.get("index_linux", 0)


def _is_video_path(value: Any) -> bool:
    return isinstance(value, str) and not value.strip().isdigit() and value.strip() != ""


def _apply_timeouts(cap, cam: Dict[str, Any]) -> None:
    """Best-effort read timeout for backends that support it (MSMF)."""

    cv = _require_cv2()
    for prop_name, key in (
        ("CAP_PROP_OPEN_TIMEOUT_MSEC", "open_timeout_ms"),
        ("CAP_PROP_READ_TIMEOUT_MSEC", "read_timeout_ms"),
    ):
        ms = cam.get(key)
        if ms is None:
            continue
        prop = getattr(cv, prop_name, None)
        if prop is None:
            continue
        try:
            cap.set(prop, int(ms))
        except Exception:
            pass


def open_camera(cfg: Dict[str, Any], index: Optional[Any] = None):
    """Open the USB camera configured in ``cfg``.

    Parameters
    ----------
    cfg:
        Full configuration (a ``camera`` sub-dict is also accepted).
    index:
        Override the configured index; used by the camera switcher.  A string
        that is not a number is treated as a video file (``test/video2.mp4``).
    """

    cv = _require_cv2()
    cam = _camera_cfg(cfg)
    idx = configured_index(cfg) if index is None else index

    if _is_video_path(idx):
        cap = cv.VideoCapture(str(idx))
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Không mở được video {idx}")
        print(f"[camera] video file {idx}")
        return cap

    idx = int(idx)
    backend = backend_id(cfg)

    cap = cv.VideoCapture(idx, backend)
    if not cap.isOpened():
        # Do NOT retry with another backend: DSHOW/MSMF enumerate devices in a
        # different order, so the same index could point at another camera.
        cap.release()
        raise RuntimeError(f"Không mở được camera index {idx} (backend {cam.get('backend', 'auto')})")

    _apply_timeouts(cap, cam)

    # Order matters: FOURCC first, then resolution, then FPS.
    fourcc = str(cam.get("fourcc", "MJPG") or "MJPG")
    if fourcc:
        cap.set(cv.CAP_PROP_FOURCC, cv.VideoWriter_fourcc(*fourcc[:4]))
    native = cam.get("native", {}) or {}
    cap.set(cv.CAP_PROP_FRAME_WIDTH, int(native.get("width", 1920)))
    cap.set(cv.CAP_PROP_FRAME_HEIGHT, int(native.get("height", 1080)))
    cap.set(cv.CAP_PROP_FPS, int(cam.get("fps", 30)))
    # Best-effort: keep capture queue at 1 frame to minimize display latency.
    buf_prop = getattr(cv, "CAP_PROP_BUFFERSIZE", None)
    if buf_prop is not None:
        try:
            cap.set(buf_prop, 1)
        except Exception:
            pass

    width = int(cap.get(cv.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT) or 0)
    fps = cap.get(cv.CAP_PROP_FPS) or 0
    print(f"[camera] index={idx} backend={cam.get('backend', 'auto')} requested={width}x{height} fps={fps:.1f}")
    return cap


def _open_camera_bounded(cfg: Dict[str, Any], index: Any, timeout_s: float):
    """Open ``index`` but never block longer than ``timeout_s`` seconds."""

    if not timeout_s or timeout_s <= 0:
        return open_camera(cfg, index)

    box: Dict[str, Any] = {}
    cancelled = threading.Event()

    def worker() -> None:
        try:
            cap = open_camera(cfg, index)
        except Exception as exc:  # reported to the caller below
            box["error"] = exc
            return
        if cancelled.is_set():
            try:
                cap.release()
            except Exception:
                pass
            return
        box["cap"] = cap

    thread = threading.Thread(target=worker, name=f"camera-open-{index}", daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        cancelled.set()
        raise RuntimeError(f"Mở camera index {index} quá {timeout_s:.1f}s")
    if "error" in box:
        raise box["error"]
    cap = box.get("cap")
    if cap is None:
        raise RuntimeError(f"Không mở được camera index {index}")
    return cap


def _enumerate_dshow_windows() -> Optional[List[Tuple[int, str]]]:
    """Enumerate DirectShow video input devices in ~15ms via Windows COM.

    Uses the exact same ``ICreateDevEnum(CLSID_VideoInputDeviceCategory)`` order
    as OpenCV's ``CAP_DSHOW`` backend, without physically opening any camera or
    triggering virtual-camera driver initialization (e.g. NVIDIA Broadcast).
    Returns ``None`` on non-Windows or if COM enumeration fails.
    """

    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import POINTER, Structure, byref, c_uint, c_ulong, c_ushort, c_void_p, c_wchar_p

        class GUID(Structure):
            _fields_ = [
                ("Data1", c_ulong),
                ("Data2", c_ushort),
                ("Data3", c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]

            @classmethod
            def from_str(cls, s: str) -> "GUID":
                import uuid

                u = uuid.UUID(s)
                b = u.bytes_le
                return cls.from_buffer_copy(b)

        class VARIANT(Structure):
            _fields_ = [
                ("vt", c_ushort),
                ("wReserved1", c_ushort),
                ("wReserved2", c_ushort),
                ("wReserved3", c_ushort),
                ("bstrVal", c_void_p),
                ("_pad", c_void_p),
            ]

        ole32 = ctypes.windll.ole32
        oleaut32 = ctypes.windll.oleaut32

        CLSID_SystemDeviceEnum = GUID.from_str("{62BE5D10-60EB-11D0-BD3B-00A0C911CE86}")
        CLSID_VideoInputDeviceCategory = GUID.from_str("{860BB310-5D01-11D0-BD3B-00A0C911CE86}")
        IID_ICreateDevEnum = GUID.from_str("{29840822-5B84-11D0-BD3B-00A0C911CE86}")
        IID_IPropertyBag = GUID.from_str("{55272A00-42CB-11CE-8135-00AA004BB851}")
        CLSCTX_INPROC_SERVER = 1
        COINIT_MULTITHREADED = 0x0
        VT_BSTR = 8

        def vtbl_call(ptr: c_void_p, slot: int, restype, *argtypes):
            vtbl = ctypes.cast(ptr, POINTER(POINTER(c_void_p))).contents
            fn = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)(vtbl[slot])
            return lambda *args: fn(ptr, *args)

        def release(ptr: Optional[c_void_p]) -> None:
            if ptr and ptr.value:
                try:
                    vtbl_call(ptr, 2, c_ulong)()
                except Exception:
                    pass

        hr_init = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        did_init = hr_init in (0, 1)  # S_OK or S_FALSE
        dev_enum = c_void_p()
        enum_moniker = c_void_p()
        devices: List[Tuple[int, str]] = []
        try:
            hr = ole32.CoCreateInstance(
                byref(CLSID_SystemDeviceEnum),
                None,
                CLSCTX_INPROC_SERVER,
                byref(IID_ICreateDevEnum),
                byref(dev_enum),
            )
            if hr != 0 or not dev_enum.value:
                return None

            create_enum = vtbl_call(
                dev_enum, 3, ctypes.c_long, POINTER(GUID), POINTER(c_void_p), c_ulong
            )
            hr = create_enum(byref(CLSID_VideoInputDeviceCategory), byref(enum_moniker), 0)
            if hr != 0 or not enum_moniker.value:
                return []

            next_fn = vtbl_call(
                enum_moniker, 3, ctypes.c_long, c_ulong, POINTER(c_void_p), POINTER(c_ulong)
            )
            idx = 0
            while True:
                moniker = c_void_p()
                fetched = c_ulong(0)
                hr = next_fn(1, byref(moniker), byref(fetched))
                if hr != 0 or fetched.value == 0 or not moniker.value:
                    break
                name = f"Camera {idx}"
                prop_bag = c_void_p()
                try:
                    bind_storage = vtbl_call(
                        moniker, 9, ctypes.c_long, c_void_p, c_void_p, POINTER(GUID), POINTER(c_void_p)
                    )
                    if bind_storage(None, None, byref(IID_IPropertyBag), byref(prop_bag)) == 0 and prop_bag.value:
                        read_fn = vtbl_call(
                            prop_bag, 3, ctypes.c_long, c_wchar_p, POINTER(VARIANT), c_void_p
                        )
                        var = VARIANT()
                        if read_fn("FriendlyName", byref(var), None) == 0:
                            if var.vt == VT_BSTR and var.bstrVal:
                                name = ctypes.wstring_at(var.bstrVal).strip() or name
                            oleaut32.VariantClear(byref(var))
                finally:
                    release(prop_bag)
                    release(moniker)
                devices.append((idx, name))
                idx += 1
            return devices
        finally:
            release(enum_moniker)
            release(dev_enum)
            if did_init:
                ole32.CoUninitialize()
    except Exception as exc:
        print(f"[camera] fast DirectShow enum failed, falling back to OpenCV probe: {exc}")
        return None


def _is_virtual_camera_name(name: str) -> bool:
    low = (name or "").lower()
    return any(tok in low for tok in ("nvidia broadcast", "obs virtual", "virtual", "snap camera", "droidcam"))


def _camera_name(index: Any) -> str:
    """Best-effort friendly name.

    OpenCV has no portable device-name API.  On Linux the kernel exposes the
    name in sysfs; on Windows we keep the index and the UI also shows the
    resolution, which is enough to tell a 1080p robot camera from a 720p
    built-in one.
    """

    if isinstance(index, str) and not index.isdigit():
        return Path(index).name or index
    if sys.platform.startswith("linux"):
        try:
            name = Path(f"/sys/class/video4linux/video{index}/name").read_text(encoding="utf-8").strip()
            if name:
                return name
        except Exception:
            pass
    return f"Camera {index}"


def _describe(index: Any, cap, read_timeout_s: float = 0.0) -> Dict[str, Any]:
    """Read a few frames to learn the real resolution of ``index``.

    The first frame after opening is often dropped by UVC drivers (mode
    switch / auto-exposure), so a single read would mark a healthy camera as
    unavailable.  Try up to 4 frames and prefer a non-black one.
    """

    cv = _require_cv2()
    best = None
    best_brightness = -1.0
    deadline = time.monotonic() + read_timeout_s if read_timeout_s and read_timeout_s > 0 else None
    attempts = 0
    for _ in range(4):
        if deadline is not None and time.monotonic() > deadline:
            break
        attempts += 1
        try:
            ok, frame = cap.read()
        except Exception:
            ok, frame = False, None
        if ok and frame is not None:
            try:
                brightness = float(frame.mean())
            except Exception:
                brightness = 0.0
            if best is None or brightness > best_brightness:
                best = frame
                best_brightness = brightness
            if best_brightness >= 1.0:
                break
        time.sleep(0.03)

    width = height = 0
    if best is not None:
        height, width = best.shape[:2]
        best_brightness = max(0.0, best_brightness)
    else:
        width = int(cap.get(cv.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT) or 0)
    fps = float(cap.get(cv.CAP_PROP_FPS) or 0)
    return {
        "id": index,
        "name": _camera_name(index),
        "available": best is not None,
        "width": int(width),
        "height": int(height),
        "fps": round(fps, 1),
        "brightness": round(max(0.0, best_brightness), 1),
        # Virtual cameras (OBS/NVIDIA) often deliver a pure black frame.
        "blank": bool(best is not None and best_brightness < 1.0),
        "warmup_reads": attempts,
    }


def _probe_index(cfg: Dict[str, Any], index: int, timeout_s: float) -> Optional[Dict[str, Any]]:
    """Probe one index, bounded by ``timeout_s`` (<= 0 means no limit)."""

    read_timeout = _timeout_s(cfg, "read_timeout_ms", 1000)

    if not timeout_s or timeout_s <= 0:
        cap = None
        try:
            cap = open_camera(cfg, index)
            info = _describe(index, cap, read_timeout)
            return info if info["available"] else None
        except Exception:
            return None
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    box: Dict[str, Any] = {}
    cancelled = threading.Event()

    def worker() -> None:
        cap = None
        try:
            cap = open_camera(cfg, index)
            if cancelled.is_set():
                return
            info = _describe(index, cap, read_timeout)
            if not cancelled.is_set():
                box["info"] = info
        except Exception as exc:
            box["error"] = exc
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    thread = threading.Thread(target=worker, name=f"probe-{index}", daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        cancelled.set()
        print(f"[camera] probe index {index} timed out after {timeout_s:.1f}s")
        return None
    info = box.get("info")
    if not info or not info.get("available"):
        return None
    return info


def probe_cameras(
    cfg: Dict[str, Any],
    max_index: int = 5,
    skip: Optional[set] = None,
    per_index_timeout: Optional[float] = None,
    total_timeout: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Probe ``0..max_index-1`` in parallel with per-index and total wall-clock budgets."""

    skip = skip or set()
    if per_index_timeout is None:
        per_index_timeout = _timeout_s(cfg, "probe_timeout_ms", 8000)
    if total_timeout is None:
        total_timeout = _timeout_s(cfg, "probe_total_timeout_ms", 10000)

    indexes = [idx for idx in range(max_index) if idx not in skip]
    if not indexes:
        return []

    budget = per_index_timeout if per_index_timeout and per_index_timeout > 0 else 0.0
    if total_timeout and total_timeout > 0:
        budget = min(budget, total_timeout) if budget > 0 else total_timeout

    results: Dict[int, Optional[Dict[str, Any]]] = {}
    threads: List[threading.Thread] = []

    def run_one(idx: int) -> None:
        results[idx] = _probe_index(cfg, idx, budget)

    for idx in indexes:
        t = threading.Thread(target=run_one, args=(idx,), name=f"probe-wrap-{idx}", daemon=True)
        threads.append(t)
        t.start()

    deadline = time.monotonic() + total_timeout if total_timeout and total_timeout > 0 else None
    for t in threads:
        if deadline is None:
            t.join()
        else:
            rem = max(0.0, deadline - time.monotonic())
            t.join(timeout=rem)

    found = [results[idx] for idx in indexes if results.get(idx) is not None]
    found.sort(key=lambda item: item["id"])
    return found


def _warmup_frame(cap, attempts: int = 3) -> Tuple[int, int, Any]:
    """Read a frame or two so ``width/height`` reflects reality, returning the frame too."""

    for _ in range(max(1, attempts)):
        try:
            ok, frame = cap.read()
        except Exception:
            ok, frame = False, None
        if ok and frame is not None:
            h, w = frame.shape[:2]
            return int(w), int(h), frame
        time.sleep(0.02)
    return 0, 0, None


def _warmup_size(cap, attempts: int = 3) -> Tuple[int, int]:
    """Read a frame or two so ``width/height`` reflects reality, not requests."""

    w, h, _ = _warmup_frame(cap, attempts=attempts)
    return w, h


class CameraManager:
    """Own the one and only capture device.

    The object mimics the parts of ``cv2.VideoCapture`` used by the vision code
    (``read`` / ``release``), so it can be passed to ``getCorners`` and
    ``playChess`` unchanged.
    """

    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg
        self.cam_cfg = _camera_cfg(cfg)
        self._lock = threading.RLock()
        self._capture = None
        self._index = configured_index(cfg)
        self._last_fail = 0.0
        self._paused = False
        self._last_size = (0, 0)
        self._last_frame = None
        self._probe_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
        self._probe_lock = threading.Lock()
        self._switch_lock = threading.Lock()
        self._probe_thread: Optional[threading.Thread] = None
        self._open_timeout = _timeout_s(cfg, "open_timeout_ms", 5000)

    def _invalidate_cache(self) -> None:
        """Keep the last list visible but mark it stale for a background refresh."""

        with self._lock:
            _stamp, cached = self._probe_cache
            self._probe_cache = (0.0, cached)

    def _update_cache_entry(self, index: Any, available: bool, width: int = 0, height: int = 0) -> None:
        """Update one device in the probe cache without forcing a slow full re-probe."""

        with self._lock:
            stamp, cached = self._probe_cache
            if not cached:
                return
            updated = []
            found = False
            for item in cached:
                entry = dict(item)
                if entry.get("id") == index:
                    entry["available"] = bool(available)
                    if width and height:
                        entry["width"] = int(width)
                        entry["height"] = int(height)
                    found = True
                updated.append(entry)
            if not found:
                updated.append(
                    {
                        "id": index,
                        "name": _camera_name(index),
                        "available": bool(available),
                        "width": int(width),
                        "height": int(height),
                        "fps": 0.0,
                        "brightness": None,
                        "blank": False,
                    }
                )
            self._probe_cache = (stamp, updated)

    @property
    def probing(self) -> bool:
        with self._probe_lock:
            thread = self._probe_thread
            return bool(thread is not None and thread.is_alive())

    def cached_cameras(self) -> List[Dict[str, Any]]:
        """Return the last cached camera list without triggering a background probe."""
        with self._lock:
            return [dict(item) for item in self._probe_cache[1]]

    def last_frame(self):
        """Return the most recent frame captured during open/switch warmup or read."""
        with self._lock:
            return self._last_frame

    # -- lifecycle --------------------------------------------------------
    def _bounded_open(self, index: Any):
        return _open_camera_bounded(self.cfg, index, self._open_timeout)

    def open(self, index: Optional[Any] = None):
        t0 = time.perf_counter()
        with self._lock:
            if index is not None:
                self._index = index
            self._paused = False
            if self._capture is not None:
                return self._capture
            cap = self._bounded_open(self._index)
            w, h, frame = _warmup_frame(cap)
            self._last_size = (w, h)
            self._last_frame = frame
            self._capture = cap
            self._update_cache_entry(self._index, True, w, h)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            print(f"[camera] open index={self._index} ok in {elapsed_ms:.1f}ms ({w}x{h})")
            return cap

    def close(self):
        """Release the device on purpose; ``read`` will not auto-reopen."""

        with self._lock:
            self._paused = True
            self._last_frame = None
            cap, self._capture = self._capture, None
            self._update_cache_entry(self._index, True, self._last_size[0], self._last_size[1])
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
        print("[camera] closed by user")

    def release(self):
        self.close()

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._paused

    def is_open(self) -> bool:
        with self._lock:
            cap = self._capture
            try:
                return bool(cap is not None and cap.isOpened())
            except Exception:
                return False

    # -- VideoCapture-compatible API -------------------------------------
    def read(self) -> Tuple[bool, Any]:
        # Hold the lock while reading: ``switch``/``close`` can then never
        # release a capture in the middle of ``cap.read()``.
        with self._lock:
            if self._paused:
                return False, None
            cap = self._capture
            if cap is None:
                return self._reopen_and_read()
            try:
                ok, frame = cap.read()
            except Exception as exc:  # device removed mid-read
                print(f"[camera] read failed: {exc}")
                ok, frame = False, None
            if ok:
                if frame is not None:
                    h, w = frame.shape[:2]
                    self._last_size = (int(w), int(h))
                return True, frame
            return self._reopen_and_read()

    def _reopen_and_read(self) -> Tuple[bool, Any]:
        """Auto-recover a dropped device (caller holds ``self._lock``)."""

        if self._paused:
            # The user explicitly stopped the camera: do not resurrect it.
            return False, None
        now = time.time()
        if now - self._last_fail < 1.0:
            return False, None
        self._last_fail = now
        try:
            cap = self._bounded_open(self._index)
        except Exception as exc:
            print(f"[camera] reopen failed: {exc}")
            return False, None
        self._capture = cap
        try:
            ok, frame = cap.read()
        except Exception as exc:
            print(f"[camera] read failed after reopen: {exc}")
            return False, None
        if ok and frame is not None:
            h, w = frame.shape[:2]
            self._last_size = (int(w), int(h))
        return ok, frame

    # -- switching / listing ---------------------------------------------
    @property
    def current_id(self) -> Any:
        with self._lock:
            return self._index

    def switch(self, index: Any) -> bool:
        """Open ``index`` first, then swap. Never loses the old camera on error."""

        # Serialize switches so two concurrent HTTP requests never open the
        # same DirectShow device simultaneously.
        with self._switch_lock:
            t0 = time.perf_counter()
            with self._lock:
                prev_index = self._index
                if index == self._index and self._capture is not None and not self._paused:
                    return True

            try:
                new_cap = self._bounded_open(index)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                print(f"[camera] switch to {index} failed in {elapsed_ms:.1f}ms: {exc}")
                return False
            w, h, frame = _warmup_frame(new_cap)

            with self._lock:
                old = self._capture
                self._capture = new_cap
                self._index = index
                self._paused = False
                self._last_size = (w, h)
                self._last_frame = frame
                self._update_cache_entry(index, True, w, h)
                if old is not None:
                    # Safe: readers hold this same lock during `cap.read()`.
                    try:
                        old.release()
                    except Exception:
                        pass
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            print(f"[camera] switched {prev_index} -> {index} in {elapsed_ms:.1f}ms ({w}x{h})")
            return True

    def list_cameras(self, max_index: Optional[int] = None, refresh: bool = False) -> List[Dict[str, Any]]:
        """Return the camera list without blocking.

        Probing opens every device and can take seconds (DirectShow is slow),
        so it runs on a background thread.  The first call returns the last
        known list (possibly empty) and starts a probe; the UI polls again
        while ``probing`` is true.
        """

        if max_index is None:
            max_index = int(self.cam_cfg.get("probe_max_index", 5) or 5)
        with self._lock:
            cache_at, cached = self._probe_cache
        fresh = (time.time() - cache_at) < 60.0
        if refresh or not fresh:
            self._start_probe(max_index)
        return [dict(item) for item in cached]

    def _start_probe(self, max_index: int) -> None:
        with self._probe_lock:
            thread = self._probe_thread
            if thread is not None and thread.is_alive():
                return
            thread = threading.Thread(
                target=self._probe_worker,
                args=(max_index,),
                name="camera-probe",
                daemon=True,
            )
            self._probe_thread = thread
            thread.start()

    def _probe_worker(self, max_index: int) -> None:
        t0 = time.perf_counter()
        try:
            with self._lock:
                current = self._index
                is_open = self._capture is not None
                paused = self._paused
                last_size = self._last_size

            # Fast path on Windows DirectShow: enumerate devices via Windows COM
            # in ~15ms with real device names and ZERO camera-open overhead.
            backend_name = str(self.cam_cfg.get("backend", "auto") or "auto").lower()
            dshow_list = (
                _enumerate_dshow_windows()
                if sys.platform == "win32" and backend_name in ("auto", "dshow")
                else None
            )
            if dshow_list is not None:
                found: List[Dict[str, Any]] = []
                for idx, friendly_name in dshow_list[:max_index]:
                    w, h = last_size if idx == current else (0, 0)
                    found.append(
                        {
                            "id": idx,
                            "name": friendly_name,
                            "available": True,
                            "width": int(w),
                            "height": int(h),
                            "fps": 0.0,
                            "brightness": None,
                            "blank": False,
                            "virtual": _is_virtual_camera_name(friendly_name),
                        }
                    )
                found.sort(key=lambda item: (bool(item.get("virtual")), item["id"]))
                with self._lock:
                    self._probe_cache = (time.time(), [dict(item) for item in found])
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                summary = [f"{item['id']}({item['name']})" for item in found]
                print(f"[camera] fast enum done in {elapsed_ms:.1f}ms found={summary}")
                return

            # Skip the selected device only when it is held open or the user
            # paused it; otherwise probing it tells us whether it still works.
            skip_current = isinstance(current, int) and (is_open or paused)
            if is_open or paused:
                with self._lock:
                    if not self._probe_cache[1]:
                        # Show the selected camera immediately while probing.
                        self._probe_cache = (
                            0.0,
                            [
                                {
                                    "id": current,
                                    "name": _camera_name(current),
                                    "available": True,
                                    "width": int(last_size[0]),
                                    "height": int(last_size[1]),
                                    "fps": 0.0,
                                    "brightness": None,
                                    "blank": False,
                                }
                            ],
                        )
            found = probe_cameras(
                self.cfg,
                max_index=max_index,
                skip={current} if skip_current else set(),
            )

            ids = {item["id"] for item in found}
            if current not in ids:
                width, height = last_size
                fps = 0.0
                if is_open and not width:
                    with self._lock:
                        cap = self._capture
                    if cap is not None:
                        try:
                            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
                        except Exception:
                            pass
                found.append(
                    {
                        "id": current,
                        "name": _camera_name(current),
                        "available": bool(is_open or paused),
                        "width": int(width),
                        "height": int(height),
                        "fps": round(fps, 1),
                        "brightness": None,
                        "blank": False,
                    }
                )
            found.sort(key=lambda item: (not item.get("available", True), bool(item.get("blank")), item["id"]))
            with self._lock:
                self._probe_cache = (time.time(), [dict(item) for item in found])
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            summary = [f"{item['id']}({item['width']}x{item['height']})" for item in found]
            print(f"[camera] probe done in {elapsed_ms:.1f}ms found={summary}")
        except Exception as exc:
            print(f"[camera] probe failed: {exc}")
        finally:
            with self._probe_lock:
                self._probe_thread = None

    def info(self) -> Dict[str, Any]:
        cam = self.cam_cfg
        native = cam.get("native", {}) or {}
        ai = cam.get("ai", {}) or {}
        with self._lock:
            index = self._index
            paused = self._paused
            width, height = self._last_size
            cached_name = next(
                (item.get("name") for item in self._probe_cache[1] if item.get("id") == index and item.get("name")),
                None,
            )
        if paused:
            state = "paused"
        elif self.is_open():
            state = "live"
        else:
            state = "offline"
        return {
            "state": state,
            "paused": paused,
            "selected": index,
            "name": cached_name or _camera_name(index),
            "width": int(width),
            "height": int(height),
            "native": f"{int(native.get('width', 0))}x{int(native.get('height', 0))}",
            "ai": f"{int(ai.get('width', 0))}x{int(ai.get('height', 0))}",
            "views": ["raw", "ai"],
        }
