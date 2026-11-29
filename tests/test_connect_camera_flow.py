"""End-to-end tests + timing logs for connect and camera test/streaming flows."""

import asyncio
import http.client
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import numpy as np

from camera import frame_publisher, source as camera_source
from game.state import GameState
from api.http_api import APIServer
from network.middleware_client import MiddlewareClient


class _Buf:
    def __init__(self, data: bytes):
        self._data = data

    def tobytes(self) -> bytes:
        return self._data


class _SimCapture:
    def __init__(self, idx, open_delay=0.02, read_delay=0.015):
        time.sleep(open_delay)
        self.idx = idx
        self.read_delay = read_delay
        self.opened = True
        self.frame_no = 0
        self.props = {}

    def isOpened(self):
        return self.opened

    def set(self, prop, value):
        self.props[prop] = value
        return True

    def get(self, prop):
        return {
            _SimCv2.CAP_PROP_FRAME_WIDTH: 1920,
            _SimCv2.CAP_PROP_FRAME_HEIGHT: 1080,
            _SimCv2.CAP_PROP_FPS: 30.0,
        }.get(prop, 0)

    def read(self):
        if not self.opened:
            return False, None
        time.sleep(self.read_delay)
        self.frame_no += 1
        tag = (int(self.idx) * 50 + self.frame_no) % 240 + 10
        return True, np.full((1080, 1920, 3), tag, dtype=np.uint8)

    def release(self):
        self.opened = False


class _SimCv2:
    CAP_DSHOW = 700
    CAP_MSMF = 1400
    CAP_V4L2 = 200
    CAP_ANY = 0
    CAP_PROP_FOURCC = 1
    CAP_PROP_FRAME_WIDTH = 2
    CAP_PROP_FRAME_HEIGHT = 3
    CAP_PROP_FPS = 4
    CAP_PROP_BUFFERSIZE = 38
    IMWRITE_JPEG_QUALITY = 1
    COLOR_BGR2GRAY = 6

    def __init__(self):
        self.open_log = []

    def VideoCapture(self, idx, backend=None):
        self.open_log.append(idx)
        return _SimCapture(idx)

    @staticmethod
    def VideoWriter_fourcc(*code):
        return 1234

    @staticmethod
    def resize(frame, size):
        w, h = size
        return np.ascontiguousarray(frame[:h, :w])

    @staticmethod
    def cvtColor(frame, code):
        return frame[:, :, 0]

    @staticmethod
    def imencode(ext, frame, params):
        time.sleep(0.002)
        tag = int(frame[0, 0, 0])
        return True, _Buf(b"\xff\xd8" + f"F{tag:03d}".encode() + b"\x00" * 1024 + b"\xff\xd9")


class ConnectAndCameraFlowTests(unittest.TestCase):
    def setUp(self):
        self.sim = _SimCv2()
        self._p1 = mock.patch.object(camera_source, "cv2", self.sim)
        self._p2 = mock.patch.object(frame_publisher, "cv2", self.sim)
        self._p1.start()
        self._p2.start()
        self.addCleanup(self._p1.stop)
        self.addCleanup(self._p2.stop)

        self.cfg = {
            "camera": {
                "backend": "auto",
                "index_windows": 0,
                "index_linux": 0,
                "probe_max_index": 3,
                "native": {"width": 1920, "height": 1080},
                "ai": {"width": 640, "height": 480},
                "fps": 30,
                "fourcc": "MJPG",
                "stream_width": 1280,
                "rotate": 0,
            },
            "server": {"host": "127.0.0.1", "port": 0},
            "middleware": {"host": "127.0.0.1", "port": 18080},
        }
        self.state = GameState()
        self.cam = camera_source.CameraManager(self.cfg)
        self.pub = frame_publisher.FramePublisher(max_fps=30, ai_width=640, stream_width=1280, quality=80)
        self.api = APIServer(
            state=self.state,
            publisher=self.pub,
            camera=self.cam,
            config=self.cfg,
        )
        self.api.start()
        self.addCleanup(self.api.stop)

    def _req(self, method, path, body=None):
        url = f"{self.api.url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def test_connect_and_mjpeg_stream_smoothness(self):
        # 1. Health + open camera + publish warmup frame
        t0 = time.perf_counter()
        status, raw = self._req("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["status"], "ok")
        health_ms = (time.perf_counter() - t0) * 1000.0

        self.cam.open()
        warmup = self.cam.last_frame()
        self.assertIsNotNone(warmup)
        self.pub.publish("raw", warmup)
        self.pub.publish("ai", warmup)

        # Verify CAP_PROP_BUFFERSIZE=1 was applied
        self.assertEqual(self.cam._capture.props.get(_SimCv2.CAP_PROP_BUFFERSIZE), 1)

        # 2. Steady-paced 30 FPS producer mimicking base-camera idle_preview
        stop = threading.Event()

        def producer():
            interval = 1.0 / 30.0
            while not stop.is_set():
                tick = time.monotonic()
                ok, frame = self.cam.read()
                if ok and frame is not None:
                    self.pub.publish("raw", frame)
                    self.pub.publish("ai", frame)
                rem = interval - (time.monotonic() - tick)
                if rem > 0:
                    stop.wait(rem)

        t_prod = threading.Thread(target=producer, daemon=True)
        t_prod.start()
        self.addCleanup(lambda: (stop.set(), t_prod.join(timeout=1.0)))

        # 3. Measure MJPEG stream TTFF + frame cadence (10 frames)
        conn = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=5)
        ts_req = time.perf_counter()
        conn.request("GET", "/api/v1/cameras/current/stream?view=raw")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        buf = b""
        times = []
        while len(times) < 10:
            chunk = resp.read1(4096)
            if not chunk:
                break
            buf += chunk
            while b"\xff\xd9" in buf and len(times) < 10:
                end = buf.index(b"\xff\xd9") + 2
                buf = buf[end:]
                times.append((time.perf_counter() - ts_req) * 1000.0)
        conn.close()

        self.assertEqual(len(times), 10)
        intervals = [times[i] - times[i - 1] for i in range(1, len(times))]
        avg_dt = sum(intervals) / len(intervals)
        eff_fps = 1000.0 / avg_dt
        print(
            f"[test] health={health_ms:.1f}ms TTFF={times[0]:.1f}ms "
            f"avg_dt={avg_dt:.1f}ms eff_fps={eff_fps:.1f} "
            f"min={min(intervals):.1f}ms max={max(intervals):.1f}ms"
        )
        # First frame should be pushed immediately from buffered warmup frame
        self.assertLess(times[0], 80.0)
        # Effective FPS should be close to 30 FPS (base camera without model)
        self.assertGreaterEqual(eff_fps, 24.0)

    def test_switch_has_no_probe_race_and_no_stale_frames(self):
        self.cam.open(0)
        self.pub.publish("raw", self.cam.last_frame())
        self.sim.open_log.clear()

        # PUT /cameras/current must NOT launch a background probe that opens index 1 twice
        status, raw = self._req("PUT", "/api/v1/cameras/current", {"id": 1})
        self.assertEqual(status, 202)
        payload = json.loads(raw)
        self.assertEqual(payload["selected"], 1)
        self.assertIn("camera", payload)
        self.assertEqual(payload["camera"]["state"], "live")
        self.assertEqual(self.sim.open_log.count(1), 1, "index 1 must be opened exactly once")

        # Immediate snapshot must come from camera 1 (tag >= 50), not stale camera 0
        s_code, snap = self._req("GET", "/api/v1/cameras/current/snapshot?view=raw")
        self.assertEqual(s_code, 200)
        self.assertTrue(snap.startswith(b"\xff\xd8F06"), f"unexpected tag: {snap[:8]!r}")

    def test_pause_clears_stale_frame_and_resume_restores_immediately(self):
        self.cam.open(0)
        self.pub.publish("raw", self.cam.last_frame())

        status, raw = self._req("POST", "/api/v1/cameras/current/actions", {"action": "close"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)["paused"])

        # Snapshot while paused must not return stale frame
        s_code, _ = self._req("GET", "/api/v1/cameras/current/snapshot?view=raw")
        self.assertEqual(s_code, 503)

        # Resume must immediately publish warmup frame
        status, raw = self._req("POST", "/api/v1/cameras/current/actions", {"action": "open"})
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(raw)["paused"])

        s_code, snap = self._req("GET", "/api/v1/cameras/current/snapshot?view=raw")
        self.assertEqual(s_code, 200)
        self.assertTrue(snap.startswith(b"\xff\xd8"))

    def test_middleware_connect_and_reconnect_flow(self):
        async def run_flow():
            received = []

            async def handle_client(reader, writer):
                line = await reader.readline()
                if line:
                    received.append(json.loads(line.decode("utf-8")))
                    writer.write(b'{"type":"robot_identify","robot_id":"fr5_test"}\n')
                    await writer.drain()
                writer.close()
                await writer.wait_closed()

            server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            got_msgs = []
            client = MiddlewareClient("127.0.0.1", port, on_message=got_msgs.append)
            try:
                ok = await client.connect()
                self.assertTrue(ok)
                await client.listen_once()
                self.assertEqual(received[0]["type"], "ai_identify")
                self.assertEqual(got_msgs[0]["robot_id"], "fr5_test")
            finally:
                await client.close()
                server.close()
                await server.wait_closed()

        asyncio.run(run_flow())

    def test_main_menu_streams_directly_without_loading_models(self):
        import sys
        import types

        # Stub optional runtime modules if running in a minimal test environment.
        stubs = {}
        if "cv2" not in sys.modules:
            stubs["cv2"] = self.sim
        if "chess" not in sys.modules:
            chess_mod = types.ModuleType("chess")
            chess_mod.engine = types.ModuleType("chess.engine")
            stubs["chess"] = chess_mod
            stubs["chess.engine"] = chess_mod.engine
        if "vision.render_fen" not in sys.modules:
            rf = types.ModuleType("vision.render_fen")
            rf.render_fen = lambda fen: None
            stubs["vision.render_fen"] = rf

        with mock.patch.dict(sys.modules, stubs):
            import main

            load_calls = []

            class DummyCorner:
                def getCorners(self, frame, n):
                    return {"ok": True}

            class DummyPiece:
                detect_gen = 0
                last_pieces = []

                def prepareFrame(self, f):
                    return f

            class DummyFen:
                def __init__(self, *a):
                    self.state = None

                def getFEN(self, *a):
                    return None

            def fake_loader(cfg):
                load_calls.append(time.perf_counter())
                time.sleep(0.15)  # simulate YOLO weight loading
                return DummyPiece(), object(), DummyCorner(), DummyFen

            async def run_supervisor():
                self.cam.open(0)
                shutdown = threading.Event()
                stop_event = asyncio.Event()
                sup = asyncio.create_task(
                    main._supervisor(
                        self.cfg,
                        self.cam,
                        None,
                        None,
                        None,
                        None,
                        self.pub,
                        None,
                        self.state,
                        None,
                        shutdown,
                        stop_event,
                        model_loader=fake_loader,
                    )
                )
                # 1. Stay in Main Menu (MENU): frames must publish, models must NOT load
                await asyncio.sleep(0.18)
                self.assertEqual(len(load_calls), 0, "Models must NOT load in Main Menu")
                self.assertTrue(self.pub.has_frame("raw"))
                seq_menu = self.pub._seq["raw"]
                self.assertGreaterEqual(seq_menu, 2)

                # 2. Start a game -> CALIBRATING: models load lazily while preview keeps pumping
                self.state.start_game()
                await asyncio.sleep(0.08)
                self.assertEqual(len(load_calls), 1, "Models must load when entering game")
                seq_during_load = self.pub._seq["raw"]
                self.assertGreater(seq_during_load, seq_menu, "Camera preview must stay live during model load")

                # Wait for load + calibration to complete -> READY
                await asyncio.sleep(0.25)
                self.assertEqual(len(load_calls), 1, "Models must only load once")
                shutdown.set()
                stop_event.set()
                await asyncio.wait_for(sup, timeout=2.0)

            asyncio.run(run_supervisor())


if __name__ == "__main__":
    unittest.main()
