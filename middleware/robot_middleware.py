#!/usr/bin/env python3
"""FR5 robot middleware — JSON-lines TCP **server** on 127.0.0.1:8080.

The AI process connects here and sends robot moves produced by Stockfish.  The
AI also listens on the same socket for ``status`` / ``error`` messages, so the
kiosk can show real progress instead of guessing.

Design notes
------------
* The Fairino SDK is connected lazily (:func:`get_robot`).  Importing this
  module must never require a robot, otherwise tests and ``--dry-run`` break.
* Messenger framing is one JSON object per line (``readline``), matching
  ``ChessRobot/network/middleware_client.py``.
* Motion functions, coordinates and speeds are unchanged from the validated
  version.  Castle is available behind ``--allow-castle`` because its
  coordinates are experimental.
* MQTT dead code was removed; console logging only.

Usage::

    python robot_middleware.py                 # real robot
    python robot_middleware.py --dry-run        # no hardware
    python robot_middleware.py --allow-castle   # enable castle
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import threading
from datetime import datetime
from typing import Any, Dict, Optional, Set

# Windows consoles default to cp1252 and would crash on Vietnamese log lines.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# The SDK is imported lazily inside get_robot() so this module is importable on
# machines without the FR5 package.
CELL_LENGTH = 40
ROBOT_IP_ADDRESS = "192.168.58.2"
PHOME = [150.249, 194.608, 291.979, 179.195, -8, -48.775]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080

# Steps used to estimate progress for the kiosk progress bar.
STEP_TOTALS = {"move": 8, "attack": 13, "castle": 14}

log = logging.getLogger("middleware")

black_index = 0
white_index = 0

robot = None  # set by get_robot() / --dry-run
_dry_run = False
_allow_castle = False
_clients: Set[asyncio.StreamWriter] = set()
_job_lock: Optional[asyncio.Lock] = None
_current_job: Optional[asyncio.Task] = None
_progress_total = 0
_progress_step = 0
_main_loop: Optional[asyncio.AbstractEventLoop] = None
_stop_event = threading.Event()


class JobCancelled(Exception):
    """Raised between motion steps when an emergency stop was requested."""


# ---------------------------------------------------------------------------
# Robot access
# ---------------------------------------------------------------------------
class DryRunRobot:
    """Stand-in that accepts the same calls as ``fairino.Robot.RPC``."""

    def __init__(self, delay: float = 0.05):
        self.delay = delay

    def SetSpeed(self, vel):
        log.info("[dry-run] SetSpeed(%s)", vel)
        return 0

    def MoveL(self, *args, **kwargs):
        log.info("[dry-run] MoveL %s", kwargs.get("desc_pos"))
        return 0

    def MoveGripper(self, *args, **kwargs):
        log.info("[dry-run] MoveGripper %s", args[:2])
        return 0

    def ServoMoveStart(self):
        return 0

    def StopMotion(self):
        log.info("[dry-run] StopMotion")
        return 0

    def PauseMotion(self):
        return 0

    def ResumeMotion(self):
        return 0

    def CloseRPC(self):
        return 0


class StepProxy:
    """Forward every call to the real robot and count ``MoveL`` for progress.

    Also aborts the job between steps when an emergency stop was requested.
    """

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def MoveL(self, *args, **kwargs):
        if _stop_event.is_set():
            raise JobCancelled("estop")
        result = self._inner.MoveL(*args, **kwargs)
        _bump_progress()
        return result


def _unwrap(handle):
    return getattr(handle, "_inner", handle)


def set_dry_run(enabled: bool) -> None:
    global _dry_run, robot
    enabled = bool(enabled)
    if enabled == _dry_run:
        return
    # Switching modes: drop the current handle so the next job connects
    # with the right implementation (real RPC vs DryRunRobot).
    close_robot()
    _dry_run = enabled
    robot = None


def set_allow_castle(enabled: bool) -> None:
    global _allow_castle
    _allow_castle = bool(enabled)


def get_robot():
    """Return the robot handle, connecting on first use."""

    global robot
    if _dry_run:
        if robot is None:
            robot = DryRunRobot()
        return robot
    if robot is None:
        from fairino import Robot  # local import: keeps module importable

        log.info("Connecting to FR5 at %s…", ROBOT_IP_ADDRESS)
        robot = Robot.RPC(ROBOT_IP_ADDRESS)
        robot.SetSpeed(40)
        log.info("FR5 connected, speed=40")
    return robot


def close_robot() -> None:
    global robot
    if robot is not None and not _dry_run:
        try:
            robot.CloseRPC()
        except Exception as exc:  # pragma: no cover - hardware path
            log.warning("CloseRPC failed: %s", exc)
    robot = None


# ---------------------------------------------------------------------------
# Coordinates
# ---------------------------------------------------------------------------
def convert_chessboard_to_robot(piece: str, position: str):
    """Convert ``"a1"`` + piece label to robot ``(x, y, z)`` millimetres."""

    if len(position) != 2:
        raise ValueError("Position must be in format like 'a1', 'h8'")

    file_char = position[0].lower()  # a-h
    rank_char = position[1]  # 1-8

    if file_char < "a" or file_char > "h":
        raise ValueError("File must be between 'a' and 'h'")

    file_num = ord(file_char) - ord("a")

    try:
        rank_num = int(rank_char) - 1
    except ValueError:
        raise ValueError("Rank must be a number between 1 and 8")
    if rank_num < 0 or rank_num > 7:
        raise ValueError("Rank must be between 1 and 8")

    cell_size = 40
    cell_center_offset = cell_size // 2  # 20

    x = file_num * cell_size + cell_center_offset
    y = rank_num * cell_size + cell_center_offset

    piece_type = split_piece_types(piece)

    def piece_type_to_z(ptype):
        mapping = {
            "pawn": 22,
            "rook": 27,
            "king": 42,
            "bishop": 30,
            "knight": 25,
            "queen": 43,
        }
        return mapping.get(ptype.lower(), 25)  # default height if unknown

    return x, y, piece_type_to_z(piece_type)


def split_piece_types(piece_str: str) -> str:
    """``"white_pawn"`` -> ``"pawn"``; ``"pawn"`` -> ``"pawn"``.

    The old version returned a tuple for labels without ``_``, which then
    crashed inside ``piece_type_to_z``.
    """

    if not piece_str:
        return "unknown"
    if "_" in piece_str:
        return piece_str.split("_", 1)[1]
    return piece_str


def split_piece_color(piece_str: str) -> str:
    if piece_str and "_" in piece_str:
        return piece_str.split("_", 1)[0]
    return "unknown"


# ---------------------------------------------------------------------------
# Progress broadcast
# ---------------------------------------------------------------------------
def _bump_progress() -> None:
    global _progress_step
    _progress_step += 1
    if _progress_total <= 0:
        return
    progress = min(1.0, _progress_step / _progress_total)
    _broadcast({"type": "status", "state": "moving", "progress": round(progress, 3)})


def _broadcast(payload: Dict[str, Any]) -> None:
    """Send one JSON line to every connected AI client.

    May be called from the motion worker thread, so the actual ``writer.write``
    is marshalled back onto the event loop.
    """

    loop = _main_loop
    if loop is None or loop.is_closed() or not _clients:
        return
    try:
        loop.call_soon_threadsafe(_write_all, dict(payload))
    except RuntimeError:  # loop closed during shutdown
        pass


def _write_all(payload: Dict[str, Any]) -> None:
    if not _clients:
        return
    line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    for writer in list(_clients):
        if writer.is_closing():
            _clients.discard(writer)
            continue
        try:
            writer.write(line)
        except Exception:
            _clients.discard(writer)


def _timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------------------
# Motion sequences (unchanged coordinates / speeds)
# ---------------------------------------------------------------------------
async def attack_async(from_piece, _from, to_piece, to, goal_id=None):
    global black_index, white_index
    """Capture sequence: dispose the enemy piece, then move our own."""

    board_height = 19

    x1, y1, z1 = convert_chessboard_to_robot(from_piece, _from)
    x2, y2, z2 = convert_chessboard_to_robot(to_piece, to)
    log.info("attack %s %s -> %s %s", from_piece, _from, to_piece, to)

    default_z = 140
    p0 = PHOME[:]
    p3 = [x2, y2, *PHOME[2:]]
    p4 = [x2, y2, z1, *PHOME[3:]]

    p1 = [x2, y2, default_z, *PHOME[3:]]
    p2 = [x2, y2, z2, *PHOME[3:]]

    if split_piece_color(to_piece) == "white":
        p3 = [380, 20 + ((white_index % 8) * CELL_LENGTH), default_z, *PHOME[3:]]
        p4 = [380, 20 + ((white_index % 8) * CELL_LENGTH), z2 - board_height, *PHOME[3:]]
        white_index += 1
    else:
        p3 = [420, 20 + ((black_index % 8) * CELL_LENGTH), default_z, *PHOME[3:]]
        p4 = [420, 20 + ((black_index % 8) * CELL_LENGTH), z2 - board_height, *PHOME[3:]]
        black_index += 1

    p5 = [x1, y1, default_z, *PHOME[3:]]
    p6 = [x1, y1, z1, *PHOME[3:]]
    p7 = [x2, y2, z1, *PHOME[3:]]

    gripper_id = 1
    gripper_max_time = 30000
    gripper_block = 1
    tool_id = 1
    user = 1
    vel = 100.0
    blendR = 0.0

    robot.MoveL(desc_pos=list(p0), tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p2, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 80, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p4, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p5, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p6, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 80, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p5, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p7, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p0, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.ServoMoveStart()
    log.info("attack done")


async def move_async(from_piece, _from, to_piece, to, goal_id=None):
    """Quiet move: pick up at ``_from`` and place at ``to``."""

    x1, y1, z1 = convert_chessboard_to_robot(from_piece, _from)
    x2, y2, z2 = convert_chessboard_to_robot("none_none", to)
    log.info("move %s %s -> %s", from_piece, _from, to)

    p0 = PHOME
    p1 = [x1, y1, *PHOME[2:]]
    p2 = [x1, y1, z1, *PHOME[3:]]
    p3 = [x2, y2, *PHOME[2:]]
    p4 = [x2, y2, z1, *PHOME[3:]]

    gripper_id = 1
    gripper_max_time = 30000
    gripper_block = 1
    tool_id = 1
    user = 1
    vel = 100.0
    blendR = 0.0

    robot.MoveL(desc_pos=p0, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p2, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 80, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p4, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p0, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.ServoMoveStart()
    log.info("move done")


async def kingside_castle_async(from_piece, _from, to_piece, to, goal_id=None):
    """Castle sequence (experimental, gated behind --allow-castle)."""

    x1, y1, z1 = convert_chessboard_to_robot(from_piece, _from)
    x2, y2, z2 = convert_chessboard_to_robot(to_piece, to)
    log.info("kingside castle %s %s -> %s", from_piece, _from, to)

    p0 = [160, 160, 250, -179.000, -0.964, -139.097]

    if split_piece_color(from_piece) == "white":
        p1 = [x1, y1, 140, -179.000, -0.964, -139.097]
        p2 = [x1, y1, z1, -179.000, -0.964, -139.097]
        p3 = [260, 20, 140, -179.000, -0.964, -139.097]
        p4 = [260, 20, z1, -179.000, -0.964, -139.097]
        p5 = [x2, y2, 140, -179.000, -0.964, -139.097]
        p6 = [x2, y2, z2, -179.000, -0.964, -139.097]
        p7 = [220, 20, 140, -179.000, -0.964, -139.097]
        p8 = [220, 20, z2, -179.000, -0.964, -139.097]
        king_position = "g1"
        rook_position = "f1"
    else:
        p1 = [x1, y1, 140, -179.000, -0.964, -139.097]
        p2 = [x1, y1, z1, -179.000, -0.964, -139.097]
        p3 = [260, 300, 140, -179.000, -0.964, -139.097]
        p4 = [260, 300, z1, -179.000, -0.964, -139.097]
        p5 = [x2, y2, 140, -179.000, -0.964, -139.097]
        p6 = [x2, y2, z2, -179.000, -0.964, -139.097]
        p7 = [220, 300, 140, -179.000, -0.964, -139.097]
        p8 = [220, 300, z2, -179.000, -0.964, -139.097]
        king_position = "g8"
        rook_position = "f8"
    log.info("king=%s rook=%s", king_position, rook_position)

    gripper_id = 1
    gripper_max_time = 30000
    gripper_block = 1
    tool_id = 1
    user = 1
    vel = 100.0
    blendR = 0.0

    robot.MoveL(desc_pos=p0, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p2, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 80, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p4, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p5, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p6, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 80, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p5, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p7, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p8, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p7, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p0, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.ServoMoveStart()
    log.info("kingside castle done")


async def queenside_castle_async(from_piece, _from, to_piece, to, goal_id=None):
    """Queenside castle (experimental, gated behind --allow-castle)."""

    x1, y1, z1 = convert_chessboard_to_robot(from_piece, _from)
    x2, y2, z2 = convert_chessboard_to_robot(to_piece, to)
    log.info("queenside castle %s %s -> %s", from_piece, _from, to)

    p0 = [160, 160, 250, -179.000, -0.964, -139.097]

    if split_piece_color(from_piece) == "white":
        p1 = [x1, y1, 140, -179.000, -0.964, -139.097]
        p2 = [x1, y1, z1, -179.000, -0.964, -139.097]
        p3 = [100, 20, 140, -179.000, -0.964, -139.097]
        p4 = [100, 20, z1, -179.000, -0.964, -139.097]
        p5 = [x2, y2, 140, -179.000, -0.964, -139.097]
        p6 = [x2, y2, z2, -179.000, -0.964, -139.097]
        p7 = [140, 20, 140, -179.000, -0.964, -139.097]
        p8 = [140, 20, z2, -179.000, -0.964, -139.097]
        king_position = "c1"
        rook_position = "d1"
    else:
        p1 = [x1, y1, 140, -179.000, -0.964, -139.097]
        p2 = [x1, y1, z1, -179.000, -0.964, -139.097]
        p3 = [100, 300, 140, -179.000, -0.964, -139.097]
        p4 = [100, 300, z1, -179.000, -0.964, -139.097]
        p5 = [x2, y2, 140, -179.000, -0.964, -139.097]
        p6 = [x2, y2, z2, -179.000, -0.964, -139.097]
        p7 = [140, 300, 140, -179.000, -0.964, -139.097]
        p8 = [140, 300, z2, -179.000, -0.964, -139.097]
        king_position = "c8"
        rook_position = "d8"
    log.info("king=%s rook=%s", king_position, rook_position)

    gripper_id = 1
    gripper_max_time = 30000
    gripper_block = 1
    tool_id = 1
    user = 1
    vel = 100.0
    blendR = 0.0

    robot.MoveL(desc_pos=p0, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p2, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 80, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p1, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p4, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p3, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p5, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p6, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 80, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p5, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p7, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p8, tool=tool_id, user=user, vel=50, blendR=-1, blendMode=1)
    robot.MoveGripper(gripper_id, 0, 50, 50, gripper_max_time, gripper_block, 0, 0, 0, 0)

    robot.MoveL(desc_pos=p7, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.MoveL(desc_pos=p0, tool=tool_id, user=user, vel=vel, blendR=blendR)
    robot.ServoMoveStart()
    log.info("queenside castle done")


# ---------------------------------------------------------------------------
# Command dispatch
# ---------------------------------------------------------------------------
async def _install_robot_for_job(total_steps: int):
    global robot, _progress_total, _progress_step
    _progress_total = max(1, int(total_steps))
    _progress_step = 0
    base = _unwrap(get_robot())
    # Wrap even the dry-run robot so progress is simulated for the kiosk.
    robot = StepProxy(base)
    return robot


async def run_move(move: Dict[str, Any], goal_id: Optional[str] = None) -> Dict[str, Any]:
    """Execute one move payload.  Raises on invalid input or robot failure."""

    move_type = str(move.get("type") or "").lower()
    from_piece = move.get("from_piece")
    _from = move.get("from")
    to_piece = move.get("to_piece")
    to = move.get("to")

    if not _from or not to:
        raise ValueError("move cần 'from' và 'to'")
    if move_type == "castle" and not _allow_castle:
        return {
            "ok": False,
            "error": "CASTLE_DISABLED",
            "detail": "Castle đang bị khoá (chạy middleware với --allow-castle).",
        }

    step_key = "castle" if move_type == "castle" else move_type
    await _install_robot_for_job(STEP_TOTALS.get(step_key, 8))

    if move_type == "attack":
        await attack_async(from_piece, _from, to_piece, to, goal_id)
    elif move_type == "move":
        await move_async(from_piece, _from, to_piece, to, goal_id)
    elif move_type == "castle":
        if to in ("h1", "h8"):
            await kingside_castle_async(from_piece, _from, to_piece, to, goal_id)
        else:
            await queenside_castle_async(from_piece, _from, to_piece, to, goal_id)
    else:
        raise ValueError(f"Loại nước đi không hỗ trợ: {move_type!r}")

    return {"ok": True, "move": move_type}


async def _handle_job(move: Dict[str, Any], goal_id: Optional[str]) -> None:
    assert _job_lock is not None
    async with _job_lock:
        _stop_event.clear()
        _broadcast({"type": "status", "state": "moving", "progress": 0.0, "goal_id": goal_id})
        try:
            # Motion is blocking (Fairino SDK). Run it off the event loop so
            # estop / status messages are still processed while the arm moves.
            result = await asyncio.to_thread(lambda: asyncio.run(run_move(move, goal_id)))
            if not result.get("ok"):
                _broadcast(
                    {
                        "type": "error",
                        "code": result.get("error"),
                        "message": result.get("detail", ""),
                        "goal_id": goal_id,
                    }
                )
                return
            _broadcast(
                {
                    "type": "status",
                    "state": "done",
                    "progress": 1.0,
                    "goal_id": goal_id,
                    "move": move,
                    "finished_at": _timestamp(),
                }
            )
        except JobCancelled:
            _broadcast({"type": "status", "state": "stopped", "progress": 0.0, "goal_id": goal_id})
        except Exception as exc:
            log.exception("move failed")
            _broadcast({"type": "error", "code": "ROBOT_FAULT", "message": str(exc), "goal_id": goal_id})


def _request_stop() -> bool:
    _stop_event.set()
    return True


# ---------------------------------------------------------------------------
# TCP server
# ---------------------------------------------------------------------------
def _send(writer: asyncio.StreamWriter, payload: Dict[str, Any]) -> None:
    if writer.is_closing():
        return
    try:
        writer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    except Exception:
        return


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    global _current_job
    peer = writer.get_extra_info("peername")
    log.info("client connected: %s", peer)
    _clients.add(writer)
    _send(
        writer,
        {
            "type": "robot_identify",
            "robot_id": "chess_robot_middleware",
            "dry_run": _dry_run,
            "allow_castle": _allow_castle,
            "timestamp": _timestamp(),
        },
    )

    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                _send(writer, {"type": "error", "code": "INVALID_JSON", "message": "JSON không hợp lệ"})
                continue
            if not isinstance(payload, dict):
                _send(writer, {"type": "error", "code": "INVALID_MESSAGE", "message": "Cần JSON object"})
                continue

            msg_type = str(payload.get("type") or "").lower()

            if msg_type in {"ai_identify", "robot_identify"}:
                log.info("identify from %s", peer)
                _send(
                    writer,
                    {
                        "type": "robot_identify",
                        "robot_id": "chess_robot_middleware",
                        "dry_run": _dry_run,
                        "allow_castle": _allow_castle,
                        "timestamp": _timestamp(),
                    },
                )
                _send(
                    writer,
                    {
                        "type": "status",
                        "state": "ready",
                        "dry_run": _dry_run,
                        "allow_castle": _allow_castle,
                        "timestamp": _timestamp(),
                    },
                )
                continue

            if msg_type == "fen":
                # FEN snapshots are informational only; ignore silently.
                continue

            if msg_type in {"estop", "stop"}:
                _request_stop()
                _broadcast(
                    {
                        "type": "status",
                        "state": "done",
                        "progress": 0.0,
                        "stopped": True,
                        "timestamp": _timestamp(),
                    }
                )
                log.warning("ESTOP from %s", peer)
                continue

            if msg_type in {"cancel", "pause"}:
                _request_stop()
                _broadcast({"type": "status", "state": "cancelled"})
                continue

            if msg_type == "config":
                if _job_lock is not None and _job_lock.locked():
                    _send(
                        writer,
                        {"type": "error", "code": "ROBOT_BUSY", "message": "Robot đang chạy, chưa đổi cấu hình"},
                    )
                    continue
                if "allow_castle" in payload:
                    set_allow_castle(bool(payload["allow_castle"]))
                if "dry_run" in payload:
                    set_dry_run(bool(payload["dry_run"]))
                    log.info("dry_run -> %s", _dry_run)
                _broadcast(
                    {
                        "type": "status",
                        "state": "ready",
                        "dry_run": _dry_run,
                        "allow_castle": _allow_castle,
                        "timestamp": _timestamp(),
                    }
                )
                continue

            if "fen_str" in payload and "move" not in payload:
                continue

            move = payload.get("move")
            if not isinstance(move, dict):
                _send(
                    writer,
                    {"type": "error", "code": "INVALID_MESSAGE", "message": "Thiếu 'move'"},
                )
                continue

            if _job_lock is not None and _job_lock.locked():
                _send(
                    writer,
                    {"type": "error", "code": "ROBOT_BUSY", "message": "Robot đang thực hiện nước khác"},
                )
                continue

            goal_id = payload.get("goal_id")
            log.info("move request: %s", move)
            _current_job = asyncio.create_task(_handle_job(move, goal_id))
    except (ConnectionResetError, BrokenPipeError, asyncio.IncompleteReadError):
        pass
    except Exception:  # pragma: no cover - defensive
        log.exception("client loop failed")
    finally:
        _clients.discard(writer)
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass
        log.info("client disconnected: %s", peer)


async def create_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
    """Create the listening server (also used by tests on port ``0``)."""

    global _job_lock, _main_loop
    _job_lock = asyncio.Lock()
    _main_loop = asyncio.get_running_loop()
    return await asyncio.start_server(handle_client, host, port)


async def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    server = await create_server(host, port)
    addrs = ", ".join(str(sock.getsockname()) for sock in server.sockets or [])
    log.info("middleware listening on %s (dry_run=%s, allow_castle=%s)", addrs, _dry_run, _allow_castle)
    if not _dry_run:
        try:
            get_robot()
        except Exception as exc:  # keep serving so the kiosk can show the error
            log.error("cannot connect FR5: %s", exc)
    async with server:
        await server.serve_forever()


def _file_defaults() -> Dict[str, Any]:
    """Read ``middleware/config.yaml`` if available; never fail on it."""

    try:
        from pathlib import Path

        import yaml  # type: ignore

        path = Path(__file__).with_name("config.yaml")
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def parse_args(argv=None) -> argparse.Namespace:
    defaults = _file_defaults()
    server = defaults.get("server", {}) or {}
    parser = argparse.ArgumentParser(description="FR5 chess middleware (JSON-lines TCP server)")
    parser.add_argument("--host", default=str(server.get("host", DEFAULT_HOST)))
    parser.add_argument("--port", type=int, default=int(server.get("port", DEFAULT_PORT)))
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=None,
        help="không điều khiển robot thật",
    )
    parser.add_argument(
        "--allow-castle",
        action="store_true",
        default=None,
        help="bật nước nhập thành (thử nghiệm)",
    )
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)
    if args.dry_run is None:
        args.dry_run = bool(defaults.get("dry_run", False))
    if args.allow_castle is None:
        args.allow_castle = bool(defaults.get("allow_castle", False))
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="[%(asctime)s] %(levelname)s %(name)s - %(message)s",
    )
    set_dry_run(args.dry_run)
    set_allow_castle(args.allow_castle)
    try:
        asyncio.run(serve(args.host, args.port))
    except KeyboardInterrupt:
        log.info("stopping…")
    finally:
        close_robot()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
