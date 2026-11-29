"""Decides *when* the YOLO models are allowed to run.

The expensive part of the pipeline is ``Piece`` / ``Hand`` / ``Corner``
inference.  Leaving it on every camera frame burns GPU/CPU for nothing:

* at Home the player is not moving pieces and no board has to be validated,
* while Stockfish thinks the board cannot change,
* while the FR5 arm moves the scene is dominated by the robot itself.

Two gates are applied:

1. **phase** — ``MENU / GAME_OVER / ERROR / PAUSED / ROBOT_THINKING`` never
   run the model; ``READY / HUMAN_TURN`` may; ``ROBOT_MOVING`` only after the
   middleware said the move is done (to confirm it).
2. **scene change** — even in a valid phase, the model only runs when the
   640x480 frame actually changed (mean absolute difference above a
   threshold) or when a heartbeat interval expired.  A player thinking for a
   minute costs almost nothing.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

DETECT_PHASES = frozenset({"READY", "HUMAN_TURN"})
IDLE_PHASES = frozenset({"MENU", "GAME_OVER", "ERROR"})


def mean_abs_diff(previous, current) -> float:
    """Mean absolute difference between two grayscale frames (0..255)."""

    if previous is None or current is None:
        return 255.0
    try:
        a = np.asarray(previous, dtype=np.int16)
        b = np.asarray(current, dtype=np.int16)
        if a.shape != b.shape:
            return 255.0
        return float(np.abs(a - b).mean())
    except Exception:
        return 255.0


class VisionScheduler:
    def __init__(
        self,
        interval_ms: int = 250,
        motion_threshold: float = 2.0,
        heartbeat_s: float = 2.0,
    ):
        try:
            interval_ms = int(interval_ms)
        except (TypeError, ValueError):
            interval_ms = 250
        try:
            self.motion_threshold = float(motion_threshold)
        except (TypeError, ValueError):
            self.motion_threshold = 2.0
        try:
            self.heartbeat_s = max(0.0, float(heartbeat_s))
        except (TypeError, ValueError):
            self.heartbeat_s = 2.0
        self.interval_s = max(0.0, interval_ms / 1000.0)
        self._last = 0.0

    # -- phase gate ----------------------------------------------------
    @staticmethod
    def allowed(phase: str, robot_done: bool = False) -> bool:
        if phase in DETECT_PHASES:
            return True
        if phase == "ROBOT_MOVING":
            return bool(robot_done)
        return False

    def due(self, phase: str, robot_done: bool, now: float) -> bool:
        if not self.allowed(phase, robot_done):
            return False
        return (now - self._last) >= self.interval_s

    # -- full decision -------------------------------------------------
    def should_infer(
        self,
        phase: str,
        robot_done: bool,
        now: float,
        previous_gray,
        current_gray,
    ) -> bool:
        if not self.due(phase, robot_done, now):
            return False
        if previous_gray is None or current_gray is None:
            return True
        if mean_abs_diff(previous_gray, current_gray) >= self.motion_threshold:
            return True
        # Nothing moved: run a low-rate heartbeat so slow/occluded changes are
        # still picked up eventually.
        return (now - self._last) >= self.heartbeat_s

    # -- bookkeeping ---------------------------------------------------
    def mark(self, now: float) -> None:
        self._last = float(now)

    def reset(self) -> None:
        self._last = 0.0

    @property
    def last_run(self) -> float:
        return self._last


def is_idle_phase(phase: Optional[str]) -> bool:
    """True when only the cheap camera preview should run (no model)."""

    return phase in IDLE_PHASES
