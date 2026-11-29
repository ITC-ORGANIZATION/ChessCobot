import asyncio
import threading
import time
import unittest

import numpy as np

try:
    import main

    AVAILABLE = True
except Exception:  # pragma: no cover - ultralytics missing
    AVAILABLE = False


class FakeCamera:
    def __init__(self, changing=False):
        self.changing = changing
        self.value = 0
        self.reads = 0

    def read(self):
        self.reads += 1
        if self.changing:
            self.value = (self.value + 40) % 256
        frame = np.full((480, 640, 3), self.value, dtype=np.uint8)
        time.sleep(0.002)  # ~500 fps, keeps the loop fast but bounded
        return True, frame


class FakePiece:
    detect_gen = 0
    last_pieces = []

    def prepareFrame(self, frame):
        return frame

    def visualizePieces(self, frame, pieces):
        return frame


class FakeFen:
    def __init__(self):
        self.calls = 0

    def getFEN(self, *args, **kwargs):
        self.calls += 1
        return None


class FakeState:
    def __init__(self, phase="HUMAN_TURN"):
        self.phase = phase
        self.robot_done = False
        self.error = None

    def set_error(self, *args, **kwargs):
        self.error = args[0] if args else "error"

    def recover_camera(self):
        self.error = None


CFG = {
    "camera": {"ai": {"width": 640, "height": 480}},
    "game": {"confirm_timeout_s": 10},
    "debug": {"show_windows": False},
}


@unittest.skipUnless(AVAILABLE, "main/ultralytics not importable")
class PlayChessSchedulerTests(unittest.TestCase):
    def _run(self, camera, state, duration, cfg=None):
        fen = FakeFen()
        piece = FakePiece()

        async def scenario():
            task = asyncio.create_task(
                main.playChess(
                    camera,
                    {"white_left": (0, 0), "white_right": (640, 0), "black_left": (0, 480), "black_right": (640, 480)},
                    None,
                    piece,
                    fen,
                    None,
                    None,
                    None,
                    None,
                    cfg or CFG,
                    state,
                    threading.Event(),
                )
            )
            await asyncio.sleep(duration)
            state.phase = "MENU"
            try:
                await asyncio.wait_for(task, timeout=2)
            except asyncio.TimeoutError:
                task.cancel()
            return fen.calls

        return asyncio.run(scenario())

    def test_static_board_runs_model_once(self):
        state = FakeState("HUMAN_TURN")
        calls = self._run(FakeCamera(changing=False), state, 0.2)
        self.assertEqual(calls, 1)

    def test_changing_board_keeps_detecting(self):
        cfg = dict(CFG, vision={"detect_interval_ms": 0, "motion_threshold": 0.5, "heartbeat_s": 100})
        state = FakeState("HUMAN_TURN")
        calls = self._run(FakeCamera(changing=True), state, 0.15, cfg)
        self.assertGreater(calls, 1)

    def test_robot_thinking_never_runs_model(self):
        cfg = dict(CFG, vision={"detect_interval_ms": 0, "motion_threshold": 0.0, "heartbeat_s": 0.0})
        state = FakeState("ROBOT_THINKING")
        calls = self._run(FakeCamera(changing=True), state, 0.15, cfg)
        self.assertEqual(calls, 0)

    def test_robot_moving_without_done_never_runs_model(self):
        cfg = dict(CFG, vision={"detect_interval_ms": 0, "motion_threshold": 0.0, "heartbeat_s": 0.0})
        state = FakeState("ROBOT_MOVING")
        state.robot_done = False
        calls = self._run(FakeCamera(changing=True), state, 0.15, cfg)
        self.assertEqual(calls, 0)


if __name__ == "__main__":
    unittest.main()
