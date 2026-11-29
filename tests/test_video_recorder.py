import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from camera import video_recorder


class _Writer:
    instances = []

    def __init__(self, path, fourcc, fps, size):
        self.path = path
        self.fps = fps
        self.size = size
        self.frames = []
        self.opened = True
        self.released = False
        _Writer.instances.append(self)

    def isOpened(self):
        return self.opened

    def write(self, frame):
        self.frames.append(frame)

    def release(self):
        self.released = True

    def __del__(self):
        pass


class FakeCv2:
    IMWRITE_JPEG_QUALITY = 1

    @staticmethod
    def VideoWriter_fourcc(*code):
        return sum(ord(c) for c in "".join(code))

    @staticmethod
    def VideoWriter(path, fourcc, fps, size):
        return _Writer(path, fourcc, fps, size)

    @staticmethod
    def resize(frame, size):
        import numpy as np

        w, h = size
        out = np.zeros((h, w, 3), dtype=np.uint8)
        out[: min(h, frame.shape[0]), : min(w, frame.shape[1])] = frame[
            : min(h, frame.shape[0]), : min(w, frame.shape[1])
        ]
        return out

    @staticmethod
    def imwrite(path, frame, params=None):
        Path(path).write_bytes(b"jpg")
        return True


class VideoRecorderTests(unittest.TestCase):
    def setUp(self):
        _Writer.instances.clear()
        self._patch = mock.patch.object(video_recorder, "cv2", FakeCv2)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _recorder(self, **overrides):
        cfg = {
            "output_dir": str(Path(self.tmp.name) / "recordings"),
            "width": 640,
            "height": 480,
            "fps": 10,
            "codec": "mp4v",
            "queue_size": 4,
        }
        cfg.update(overrides)
        return video_recorder.VideoRecorder(cfg)

    def test_start_write_stop(self):
        rec = self._recorder()
        out = rec.start()
        self.assertTrue(rec.recording)
        self.assertTrue(Path(out).is_dir())
        for i in range(3):
            rec.write(np.full((480, 640, 3), i, dtype=np.uint8))
        time.sleep(0.2)
        video = rec.stop()
        self.assertFalse(rec.recording)
        self.assertTrue(video.endswith(".mp4"))
        self.assertEqual(len(_Writer.instances), 1)
        self.assertEqual(len(_Writer.instances[0].frames), 3)
        self.assertTrue(_Writer.instances[0].released)

        meta = json.loads((Path(out) / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["frames"], 3)
        self.assertEqual(meta["width"], 640)
        self.assertIsNotNone(meta["ended_at"])

    def test_double_start_raises(self):
        rec = self._recorder()
        rec.start()
        with self.assertRaises(RuntimeError):
            rec.start()
        rec.stop()

    def test_stop_when_idle_is_noop(self):
        rec = self._recorder()
        self.assertEqual(rec.stop(), "")
        self.assertFalse(rec.recording)

    def test_write_when_idle_ignored(self):
        rec = self._recorder()
        rec.write(np.zeros((10, 10, 3), dtype=np.uint8))
        self.assertEqual(rec.status()["frames"], 0)

    def test_dump_frames(self):
        rec = self._recorder(dump_frames=True, dump_interval=1)
        out = rec.start()
        for _ in range(2):
            rec.write(np.zeros((480, 640, 3), dtype=np.uint8))
        time.sleep(0.2)
        rec.stop()
        frames = list((Path(out) / "frames").glob("frame_*.jpg"))
        self.assertEqual(len(frames), 2)

    def test_frames_are_resized_to_configured_size(self):
        rec = self._recorder(width=640, height=480)
        rec.start()
        rec.write(np.zeros((240, 320, 3), dtype=np.uint8))
        time.sleep(0.2)
        rec.stop()
        self.assertEqual(_Writer.instances[0].frames[0].shape, (480, 640, 3))

    def test_status_shape(self):
        rec = self._recorder()
        status = rec.status()
        self.assertEqual(
            set(status), {"recording", "output_dir", "video", "frames", "dropped"}
        )


if __name__ == "__main__":
    unittest.main()
