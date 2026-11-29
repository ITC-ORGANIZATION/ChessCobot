import time
import unittest
from unittest import mock

import numpy as np

from camera import frame_publisher


class _Buf:
    def __init__(self, data):
        self._data = data

    def tobytes(self):
        return self._data


class FakeCv2:
    IMWRITE_JPEG_QUALITY = 1
    INTER_LINEAR = 1

    @staticmethod
    def resize(frame, size):
        # Cheap stand-in: crop/pad the frame instead of real interpolation.
        w, h = size
        out = np.zeros((h, w, 3), dtype=np.uint8)
        hh = min(h, frame.shape[0])
        ww = min(w, frame.shape[1])
        out[:hh, :ww] = frame[:hh, :ww]
        return out

    @staticmethod
    def imencode(ext, frame, params):
        return True, _Buf(b"JPEG:" + bytes([int(frame.mean()) % 256]) + ext.encode())


class FramePublisherTests(unittest.TestCase):
    def setUp(self):
        self._patch = mock.patch.object(frame_publisher, "cv2", FakeCv2)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_publish_and_latest(self):
        pub = frame_publisher.FramePublisher(max_fps=1000)
        self.assertFalse(pub.has_frame("raw"))
        self.assertIsNone(pub.latest_jpeg("raw"))

        frame = np.full((480, 640, 3), 100, dtype=np.uint8)
        pub.publish("raw", frame)
        self.assertTrue(pub.has_frame("raw"))
        data = pub.latest_jpeg("raw")
        self.assertIsInstance(data, bytes)
        self.assertTrue(data.startswith(b"JPEG:"))

    def test_jpeg_is_cached_between_calls(self):
        pub = frame_publisher.FramePublisher(max_fps=1)
        pub.publish("raw", np.zeros((480, 640, 3), dtype=np.uint8))
        first = pub.latest_jpeg("raw")
        second = pub.latest_jpeg("raw")
        self.assertIs(first, second)

    def test_new_frame_refreshes_after_rate_window(self):
        pub = frame_publisher.FramePublisher(max_fps=1000)
        pub.publish("raw", np.zeros((480, 640, 3), dtype=np.uint8))
        first = pub.latest_jpeg("raw")
        time.sleep(0.01)
        pub.publish("raw", np.full((480, 640, 3), 50, dtype=np.uint8))
        second = pub.latest_jpeg("raw")
        self.assertNotEqual(first, second)

    def test_ai_view_is_resized(self):
        pub = frame_publisher.FramePublisher(max_fps=1000, ai_width=320)
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        pub.publish("ai", frame)
        data = pub.latest_jpeg("ai")
        self.assertIsNotNone(data)

    def test_unknown_view_rejected(self):
        pub = frame_publisher.FramePublisher()
        with self.assertRaises(ValueError):
            pub.publish("thermal", np.zeros((10, 10, 3), dtype=np.uint8))
        self.assertIsNone(pub.latest_jpeg("thermal"))

    def test_none_frame_ignored(self):
        pub = frame_publisher.FramePublisher()
        pub.publish("raw", None)
        self.assertFalse(pub.has_frame("raw"))

    def test_stats_shape(self):
        pub = frame_publisher.FramePublisher()
        pub.publish("raw", np.zeros((10, 10, 3), dtype=np.uint8))
        stats = pub.stats()
        self.assertEqual(stats["views"], ["raw", "ai"])
        self.assertIn("raw", stats["frames"])
        self.assertIn("fps", stats)


if __name__ == "__main__":
    unittest.main()
