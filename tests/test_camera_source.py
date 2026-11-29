import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from camera import source as camera_source


class FakeCapture:
    def __init__(self, index, opened=True, frame=None):
        self.index = index
        self.opened = opened
        self.frame = frame if frame is not None else np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.released = False
        self.props = {}

    def isOpened(self):
        return self.opened

    def set(self, prop, value):
        self.props[prop] = value
        return True

    def get(self, prop):
        return {
            camera_source.cv2.CAP_PROP_FRAME_WIDTH: 1920,
            camera_source.cv2.CAP_PROP_FRAME_HEIGHT: 1080,
            camera_source.cv2.CAP_PROP_FPS: 30,
        }.get(prop, 0)

    def read(self):
        if not self.opened:
            return False, None
        return True, self.frame.copy()

    def release(self):
        self.released = True


class FakeCv2:
    CAP_DSHOW = 700
    CAP_MSMF = 1400
    CAP_V4L2 = 200
    CAP_ANY = 0
    CAP_PROP_FOURCC = 1
    CAP_PROP_FRAME_WIDTH = 2
    CAP_PROP_FRAME_HEIGHT = 3
    CAP_PROP_FPS = 4

    def __init__(self):
        self.calls = []

    def VideoCapture(self, index, backend=None):
        self.calls.append((index, backend))
        return FakeCapture(index)

    @staticmethod
    def VideoWriter_fourcc(*code):
        return 1234


class CameraSourceTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeCv2()
        self._patch = mock.patch.object(camera_source, "cv2", self.fake)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.cfg = {
            "camera": {
                "backend": "dshow",
                "index_windows": 1,
                "index_linux": 0,
                "native": {"width": 1920, "height": 1080},
                "ai": {"width": 640, "height": 480},
                "fps": 30,
                "fourcc": "MJPG",
                "stream_width": 1280,
            }
        }

    def test_configured_index_per_platform(self):
        with mock.patch.object(camera_source.sys, "platform", "win32"):
            self.assertEqual(camera_source.configured_index(self.cfg), 1)
        with mock.patch.object(camera_source.sys, "platform", "linux"):
            self.assertEqual(camera_source.configured_index(self.cfg), 0)

    def test_backend_auto(self):
        auto_cfg = {"camera": dict(self.cfg["camera"], backend="auto")}
        with mock.patch.object(camera_source.sys, "platform", "win32"):
            self.assertEqual(camera_source.backend_id(auto_cfg), FakeCv2.CAP_DSHOW)
        with mock.patch.object(camera_source.sys, "platform", "linux"):
            self.assertEqual(camera_source.backend_id(auto_cfg), FakeCv2.CAP_V4L2)

    def test_explicit_backend(self):
        self.assertEqual(camera_source.backend_id(self.cfg), FakeCv2.CAP_DSHOW)

    def test_open_camera_sets_resolution(self):
        cap = camera_source.open_camera(self.cfg)
        self.assertTrue(cap.isOpened())
        self.assertEqual(cap.props[FakeCv2.CAP_PROP_FRAME_WIDTH], 1920)
        self.assertEqual(cap.props[FakeCv2.CAP_PROP_FRAME_HEIGHT], 1080)
        self.assertEqual(cap.props[FakeCv2.CAP_PROP_FPS], 30)

    def test_video_file_is_opened_directly(self):
        video_cfg = {"camera": dict(self.cfg["camera"], index_linux="test/video2.mp4")}
        with mock.patch.object(camera_source.sys, "platform", "linux"):
            cap = camera_source.open_camera(video_cfg)
        self.assertTrue(cap.isOpened())
        self.assertEqual(self.fake.calls[-1], ("test/video2.mp4", None))
        self.assertEqual(cap.props, {})  # resolution props are not forced on files

    def test_missing_video_file_raises(self):
        def fail(index, backend=None):
            return FakeCapture(index, opened=False)

        self.fake.VideoCapture = fail
        with self.assertRaises(RuntimeError):
            camera_source.open_camera(self.cfg, "missing.mp4")

    def test_close_pauses_and_read_does_not_reopen(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open()
        self.assertFalse(manager.paused)
        manager.close()
        self.assertTrue(manager.paused)
        self.assertFalse(manager.is_open())
        # While paused, read must not silently reopen the device.
        self.assertEqual(manager.read(), (False, None))
        manager.open()
        self.assertFalse(manager.paused)

    def test_info_reports_paused(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open()
        manager.close()
        info = manager.info()
        self.assertEqual(info["state"], "paused")
        self.assertTrue(info["paused"])

    def test_probe_reports_resolution_and_name(self):
        found = camera_source.probe_cameras(self.cfg, max_index=2)
        self.assertEqual(found[0]["width"], 1920)
        self.assertEqual(found[0]["height"], 1080)
        self.assertIn("name", found[0])
        self.assertTrue(found[0]["available"])

    def test_probe_timeout_does_not_hang(self):
        cfg = {
            "camera": dict(
                self.cfg["camera"],
                probe_timeout_ms=50,
                probe_total_timeout_ms=120,
            )
        }

        def slow(cfg_, index=None):
            time.sleep(0.4)
            return FakeCapture(index if index is not None else 0)

        with mock.patch.object(camera_source, "open_camera", slow):
            started = time.monotonic()
            found = camera_source.probe_cameras(cfg, max_index=2)
            elapsed = time.monotonic() - started
        self.assertEqual(found, [])
        self.assertLess(elapsed, 0.4, "probe must respect the deadline")

    def test_reopen_never_resurrects_paused_camera(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open()
        manager.close()
        opened = []
        with mock.patch.object(
            camera_source, "open_camera", lambda *a, **k: opened.append(1) or FakeCapture(0)
        ):
            self.assertEqual(manager.read(), (False, None))
            self.assertEqual(manager._reopen_and_read(), (False, None))
        self.assertEqual(opened, [])

    def _wait_probe(self, manager, timeout=5.0):
        deadline = time.monotonic() + timeout
        while manager.probing and time.monotonic() < deadline:
            time.sleep(0.01)
        return manager.list_cameras()

    def test_list_cameras_skips_current_even_when_paused(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open(1)
        manager.close()
        opened = []
        original = camera_source.open_camera

        def spy(cfg_, index=None):
            opened.append(index if index is not None else camera_source.configured_index(cfg_))
            return original(cfg_, index)

        with mock.patch.object(camera_source, "open_camera", spy):
            manager.list_cameras(max_index=2, refresh=True)
            items = self._wait_probe(manager)
        self.assertEqual({item["id"] for item in items}, {0, 1})
        self.assertNotIn(1, opened)
        self.assertIn(0, opened)

    def test_list_cameras_returns_immediately_while_probing(self):
        manager = camera_source.CameraManager(self.cfg)

        def slow(cfg_, index=None):
            time.sleep(0.3)
            return FakeCapture(index if index is not None else 0)

        with mock.patch.object(camera_source, "open_camera", slow):
            started = time.monotonic()
            items = manager.list_cameras(max_index=2, refresh=True)
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 0.15, "list_cameras must not block on probing")
            self.assertTrue(manager.probing)
            self.assertEqual(items, [])
            items = self._wait_probe(manager, timeout=2.0)
        self.assertFalse(manager.probing)
        self.assertEqual([item["id"] for item in items], [0, 1])

    def test_describe_retries_dropped_first_frame(self):
        class FlakyCapture(FakeCapture):
            def __init__(self, index):
                super().__init__(index)
                self.reads = 0

            def read(self):
                self.reads += 1
                if self.reads < 2:
                    return False, None
                return True, self.frame.copy()

        cap = FlakyCapture(0)
        info = camera_source._describe(0, cap)
        self.assertTrue(info["available"])
        self.assertGreaterEqual(cap.reads, 2)
        self.assertEqual(info["width"], 1920)

    def test_info_does_not_use_requested_size_before_first_frame(self):
        manager = camera_source.CameraManager(self.cfg)
        info = manager.info()
        self.assertEqual((info["width"], info["height"]), (0, 0))

    def test_open_warms_up_real_size(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open()
        info = manager.info()
        self.assertEqual((info["width"], info["height"]), (1920, 1080))

    def test_manager_read_and_release(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open()
        ok, frame = manager.read()
        self.assertTrue(ok)
        self.assertEqual(frame.shape, (1080, 1920, 3))
        self.assertTrue(manager.is_open())
        manager.release()
        self.assertFalse(manager.is_open())

    def test_manager_switch(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open(2)
        self.assertEqual(manager.current_id, 2)
        self.assertTrue(manager.switch(3))
        self.assertEqual(manager.current_id, 3)

    def test_manager_switch_failure_keeps_old(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open(1)

        def boom(cfg, index=None):
            raise RuntimeError("no device")

        with mock.patch.object(camera_source, "open_camera", boom):
            self.assertFalse(manager.switch(4))
        self.assertEqual(manager.current_id, 1)

    def test_info_shape(self):
        manager = camera_source.CameraManager(self.cfg)
        manager.open()
        info = manager.info()
        self.assertEqual(info["state"], "live")
        self.assertEqual(info["native"], "1920x1080")
        self.assertEqual(info["ai"], "640x480")
        self.assertEqual(info["views"], ["raw", "ai"])

    def test_probe_returns_open_indexes(self):
        found = camera_source.probe_cameras(self.cfg, max_index=2)
        self.assertEqual([item["id"] for item in found], [0, 1])

    def test_probe_skips_live_device(self):
        found = camera_source.probe_cameras(self.cfg, max_index=2, skip={0})
        self.assertEqual([item["id"] for item in found], [1])

    def test_missing_cv2_raises(self):
        with mock.patch.object(camera_source, "cv2", None):
            with self.assertRaises(RuntimeError):
                camera_source.open_camera(self.cfg)

    def test_fast_dshow_enum_skips_opening_cameras_and_sorts_virtual_last(self):
        manager = camera_source.CameraManager(self.cfg)
        fake_enum = [
            (0, "HD Pro Webcam C920"),
            (1, "Integrated Camera"),
            (2, "NVIDIA Broadcast"),
        ]
        opened = []
        with (
            mock.patch.object(camera_source.sys, "platform", "win32"),
            mock.patch.object(camera_source, "_enumerate_dshow_windows", return_value=fake_enum),
            mock.patch.object(camera_source, "open_camera", lambda *a, **k: opened.append(1)),
        ):
            manager.list_cameras(max_index=5, refresh=True)
            items = self._wait_probe(manager, timeout=2.0)
        self.assertEqual(opened, [], "fast enum must not physically open cameras")
        self.assertEqual([item["id"] for item in items], [0, 1, 2])
        self.assertEqual(items[0]["name"], "HD Pro Webcam C920")
        self.assertTrue(items[2]["virtual"])


if __name__ == "__main__":
    unittest.main()
