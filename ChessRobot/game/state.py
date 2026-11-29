"""Single source of truth for the current game.

The HTTP API only reads this object; the vision/Stockfish pipeline only writes
to it through the small ``on_*`` hooks.  Keeping the state machine here makes
the API deterministic and testable without a camera or a robot.

Phase diagram (``docs/ui/05-api.md`` §5)::

    MENU -> CALIBRATING -> READY -> HUMAN_TURN -> ROBOT_THINKING -> ROBOT_MOVING
                                  ^                                      |
                                  +---------- vision confirms -----------+
                                  -> GAME_OVER -> HOME / rematch
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import chess  # type: ignore
except Exception:  # pragma: no cover - chess is in requirements.txt
    chess = None


START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
PHASES = (
    "MENU",
    "CALIBRATING",
    "READY",
    "HUMAN_TURN",
    "ROBOT_THINKING",
    "ROBOT_MOVING",
    "PAUSED",
    "GAME_OVER",
    "ERROR",
)
PLAYABLE = {"READY", "HUMAN_TURN", "ROBOT_THINKING"}

ERROR_META = {
    "ROBOT_OFFLINE": (503, "Không kết nối được robot"),
    "MIDDLEWARE_OFFLINE": (503, "Không kết nối middleware"),
    "CAMERA_MISSING": (503, "Không thấy camera"),
    "CAMERA_UNAVAILABLE": (422, "Camera không khả dụng"),
    "ENGINE_FAILED": (500, "Stockfish không chạy"),
    "VISION_UNSTABLE": (409, "Vision không xác nhận được nước đi"),
    "ILLEGAL_STATE": (409, "Thao tác không hợp lệ"),
    "INVALID_ACTION": (400, "Hành động không hợp lệ"),
    "INVALID_REQUEST": (400, "Yêu cầu không hợp lệ"),
    "GAME_NOT_FOUND": (404, "Không tìm thấy ván"),
    "NOT_FOUND": (404, "Không tìm thấy tài nguyên"),
    "CALIBRATION_TIMEOUT": (408, "Không tìm thấy 4 góc"),
    "CASTLE_DISABLED": (409, "Castle đang bị khoá"),
    "ROBOT_FAULT": (500, "Robot gặp lỗi"),
    "RECORDER_UNAVAILABLE": (503, "Chức năng ghi hình chưa sẵn sàng"),
    "NOT_RECORDING": (409, "Chưa bật ghi hình"),
    "INTERNAL": (500, "Lỗi nội bộ"),
}

START_COUNTS = {
    "P": 8, "N": 2, "B": 2, "R": 2, "Q": 1, "K": 1,
    "p": 8, "n": 2, "b": 2, "r": 2, "q": 1, "k": 1,
}


def make_problem(
    code: str,
    detail: str = "",
    hints: Optional[List[str]] = None,
    status: Optional[int] = None,
    title: Optional[str] = None,
) -> Dict[str, Any]:
    default_status, default_title = ERROR_META.get(code, (500, "Lỗi"))
    slug = re.sub(r"[^a-z0-9]+", "-", code.lower()).strip("-")
    return {
        "type": f"https://chesscobot.local/errors/{slug}",
        "title": title or default_title,
        "status": int(status if status is not None else default_status),
        "code": code,
        "detail": detail or "",
        "hints": list(hints or []),
    }


def _summarise_result(result: Optional[Dict[str, Any]]) -> str:
    if not result:
        return ""
    moves = result.get("moves", 0)
    winner = result.get("winner")
    if winner == "human":
        return f"Bạn thắng · {moves} nước"
    if winner == "robot":
        return f"Robot thắng · {moves} nước"
    return f"Hòa · {moves} nước"


class GameState:
    def __init__(self, session_file: Optional[Path | str] = None) -> None:
        self._lock = threading.RLock()
        self._session_file: Optional[Path] = Path(session_file) if session_file else None
        self._game_seq = 0
        self.game_id = "game-00000"
        self.phase = "MENU"
        self.screen = "home"
        self._turn: Optional[str] = None
        self.fen = START_FEN
        self.last_move: Optional[Dict[str, Any]] = None
        self.moves: List[str] = []
        self.captured: Dict[str, List[str]] = {"human": [], "robot": []}
        self.pending: Optional[Dict[str, Any]] = None
        self.result: Optional[Dict[str, Any]] = None
        self.error: Optional[Dict[str, Any]] = None
        self.check = False
        self.hints = False
        self.dry_run = False
        self.allow_castle = False
        self.estop = False
        self.resume_phase: Optional[str] = None
        self.quit_requested = False
        self.robot_done = False
        self.last_result = ""

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @staticmethod
    def screen_for_phase(phase: str) -> str:
        return {
            "MENU": "home",
            "CALIBRATING": "calibrating",
            "GAME_OVER": "gameover",
            "ERROR": "error",
        }.get(phase, "play")

    def _set_phase(self, phase: str) -> None:
        self.phase = phase
        self.screen = self.screen_for_phase(phase)

    def _ok(self, status: int = 200, **extra: Any) -> Dict[str, Any]:
        out = {
            "ok": True,
            "phase": self.phase,
            "status": status,
            "_links": {"self": {"href": "/api/v1/games/current"}},
        }
        out.update(extra)
        return out

    def _fail(
        self,
        code: str,
        detail: str = "",
        hints: Optional[List[str]] = None,
        status: Optional[int] = None,
    ) -> Dict[str, Any]:
        problem = make_problem(code, detail, hints, status)
        return {"ok": False, "status": problem["status"], "phase": self.phase, "error": problem}

    def _new_board(self) -> None:
        self.fen = START_FEN
        self.last_move = None
        self.moves = []
        self.captured = {"human": [], "robot": []}
        self.pending = None
        self.result = None
        self.error = None
        self.check = False
        self.estop = False
        self.resume_phase = None
        self.robot_done = False

    def _start_new_game(self) -> Dict[str, Any]:
        self._game_seq += 1
        self.game_id = f"game-{self._game_seq:05d}"
        self._new_board()
        self._turn = None
        self._set_phase("CALIBRATING")
        self.clear_saved_session()
        return self._ok(200, id=self.game_id)

    # ------------------------------------------------------------------
    # session persistence (auto-save / resume across restarts)
    # ------------------------------------------------------------------
    def save_session(self) -> None:
        if self._session_file is None:
            return
        try:
            self._session_file.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "fen": self.fen,
                "turn": self._turn or "human",
                "moves": list(self.moves),
                "last_move": copy.deepcopy(self.last_move),
                "saved_at": int(time.time()),
            }
            tmp = self._session_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self._session_file)
        except Exception as exc:
            print(f"[state] save_session failed: {exc}")

    def clear_saved_session(self) -> None:
        if self._session_file is None:
            return
        try:
            if self._session_file.exists():
                self._session_file.unlink()
        except Exception:
            pass

    def load_saved_session(self) -> Optional[Dict[str, Any]]:
        if self._session_file is None or not self._session_file.is_file():
            return None
        try:
            data = json.loads(self._session_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("fen"), str) and data["fen"].strip():
                return data
        except Exception:
            return None
        return None

    def apply_custom_position(
        self,
        fen: str,
        turn: str = "human",
        keep_moves: bool = False,
        moves: Optional[List[str]] = None,
        last_move: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Load an arbitrary validated FEN position (mid-game scan, resync, or resume)."""
        with self._lock:
            turn_norm = "robot" if str(turn).strip().lower() in {"robot", "black", "b"} else "human"
            parts = str(fen or "").strip().split()
            if not parts:
                return self._fail("INVALID_REQUEST", "Thiếu chuỗi FEN")
            placement = parts[0]
            side_ch = "w" if turn_norm == "human" else "b"
            castling = parts[2] if len(parts) >= 3 else "-"
            ep = parts[3] if len(parts) >= 4 else "-"
            halfmove = parts[4] if len(parts) >= 5 else "0"
            fullmove = parts[5] if len(parts) >= 6 else "1"
            full_fen = f"{placement} {side_ch} {castling} {ep} {halfmove} {fullmove}"

            if chess is not None:
                try:
                    board = chess.Board(full_fen)
                except Exception as exc:
                    return self._fail("INVALID_REQUEST", f"FEN không hợp lệ: {exc}")
                if not board.is_valid():
                    return self._fail(
                        "INVALID_REQUEST",
                        "Thế cờ không hợp lệ (kiểm tra đủ 1 Vua Trắng, 1 Vua Đen, không có Tốt ở hàng 1/8 và bên không tới lượt không bị chiếu)",
                    )
                full_fen = board.fen()

            if not keep_moves:
                self._game_seq += 1
                self.game_id = f"game-{self._game_seq:05d}"
                self.moves = list(moves) if moves is not None else []
                self.last_move = copy.deepcopy(last_move) if last_move is not None else None
            elif moves is not None:
                self.moves = list(moves)

            self.fen = full_fen
            self.captured = self._captured_from_fen(full_fen)
            self.check = self._is_check(full_fen)
            self.pending = None
            self.result = None
            self.error = None
            self.estop = False
            self.resume_phase = None
            self.robot_done = False
            self._turn = turn_norm
            self._set_phase("HUMAN_TURN" if turn_norm == "human" else "ROBOT_THINKING")
            self.save_session()
            return self._ok(200, id=self.game_id, fen=self.fen, turn=self._turn)

    # ------------------------------------------------------------------
    # public lifecycle
    # ------------------------------------------------------------------
    def start_game(self) -> Dict[str, Any]:
        with self._lock:
            if self.phase not in {"MENU", "GAME_OVER", "ERROR"}:
                return self._fail(
                    "ILLEGAL_STATE",
                    f"Không thể bắt đầu ván mới khi đang ở {self.phase}",
                    ["Kết thúc hoặc huỷ ván hiện tại trước."],
                )
            res = self._start_new_game()
            res["status"] = 201
            return res

    def mark_calibrated(self) -> Dict[str, Any]:
        with self._lock:
            if self.phase != "CALIBRATING":
                return self._fail("ILLEGAL_STATE", "Chỉ hiệu chuẩn khi đang CALIBRATING")
            self._set_phase("READY")
            self._turn = "human"
            self.error = None
            return self._ok()

    def begin_human_turn(self) -> Dict[str, Any]:
        with self._lock:
            if self.phase not in {"READY", "HUMAN_TURN"}:
                return self._fail("ILLEGAL_STATE", "Chưa tới lượt người chơi")
            self._set_phase("HUMAN_TURN")
            self._turn = "human"
            return self._ok()

    def sync_from_fen(
        self,
        fen: str,
        side: Optional[str] = None,
        is_check: Optional[bool] = None,
    ) -> None:
        """Low-level sync used by the vision loop as a safety net."""

        with self._lock:
            if not isinstance(fen, str) or len(fen.split()) < 2:
                return
            self.fen = fen
            self.check = bool(is_check) if is_check is not None else self._is_check(fen)
            self.captured = self._captured_from_fen(fen)
            if side is not None:
                self._turn = "robot" if side == "w" else "human"

    # ------------------------------------------------------------------
    # vision / robot hooks
    # ------------------------------------------------------------------
    def on_human_move(self, fen_after: str, uci: Optional[str] = None, san: Optional[str] = None) -> None:
        with self._lock:
            if self.phase in {"MENU", "GAME_OVER", "ERROR"}:
                return
            before = self.fen
            if not san and uci:
                san = self._san(before, uci)
            self.fen = fen_after
            self.last_move = self._make_last_move(before, fen_after, uci, san)
            self._append_san(san)
            self.captured = self._captured_from_fen(fen_after)
            self.check = self._is_check(fen_after)
            self.pending = None
            self.robot_done = False
            self.error = None  # vision is working: clear a stale error
            self._set_phase("ROBOT_THINKING")
            self._turn = "robot"
            self.save_session()

    def on_robot_move_sent(self, move: Dict[str, Any]) -> None:
        with self._lock:
            if not isinstance(move, dict):
                return
            self.pending = {
                "from": move.get("from"),
                "to": move.get("to"),
                "progress": 0.0,
                "eta_ms": move.get("eta_ms"),
                "san": move.get("notation"),
                "from_piece": move.get("from_piece"),
            }
            self.robot_done = False
            self._set_phase("ROBOT_MOVING")
            self._turn = "robot"

    def on_robot_progress(self, progress: float, eta_ms: Optional[int] = None) -> None:
        with self._lock:
            if self.pending is None:
                return
            try:
                self.pending["progress"] = max(0.0, min(1.0, float(progress)))
            except (TypeError, ValueError):
                pass
            if eta_ms is not None:
                self.pending["eta_ms"] = int(eta_ms)

    def on_robot_done(self) -> None:
        """Middleware finished. Wait for vision before clearing ``pending``."""

        with self._lock:
            self.robot_done = True
            if self.pending is not None:
                self.pending["progress"] = 1.0

    def on_robot_move_confirmed(
        self,
        fen_after: str,
        uci: Optional[str] = None,
        san: Optional[str] = None,
    ) -> None:
        with self._lock:
            pending = copy.deepcopy(self.pending)
            before = self.fen
            if uci is None and pending and pending.get("from") and pending.get("to"):
                uci = f"{pending['from']}{pending['to']}"
            if not san and pending:
                san = pending.get("san")
            if not san and uci:
                san = self._san(before, uci)
            self.fen = fen_after
            self.last_move = self._make_last_move(before, fen_after, uci, san)
            self._append_san(san)
            self.captured = self._captured_from_fen(fen_after)
            self.check = self._is_check(fen_after)
            self.pending = None
            self.robot_done = False
            self.error = None  # vision confirmed the robot move

            if self._is_game_over(fen_after):
                self.set_game_over_from_board(self._board(fen_after))
            else:
                self._set_phase("HUMAN_TURN")
                self._turn = "human"
                self.save_session()

    def set_game_over(self, winner: str, reason: str) -> None:
        with self._lock:
            moves = max(1, (len(self.moves) + 1) // 2)
            self.result = {"winner": winner, "reason": reason, "moves": moves}
            self.pending = None
            self.robot_done = False
            self._set_phase("GAME_OVER")
            self._turn = None
            self.last_result = _summarise_result(self.result)
            self.clear_saved_session()

    def set_game_over_from_board(self, board) -> None:
        """End the game only when the position is actually finished."""

        with self._lock:
            if board is None or chess is None:
                return
            if not board.is_game_over():
                return
            winner, reason = "draw", "Hòa"
            if board.is_checkmate():
                winner = "robot" if board.turn == chess.WHITE else "human"
                reason = "Chiếu hết"
            elif board.is_stalemate():
                reason = "Hết nước"
            elif board.is_insufficient_material():
                reason = "Không đủ quân"
            elif board.is_seventyfive_moves() or board.is_fivefold_repetition():
                reason = "Hòa"
            self.set_game_over(winner, reason)

    def set_error(
        self,
        code: str,
        detail: str = "",
        hints: Optional[List[str]] = None,
        title: Optional[str] = None,
    ) -> None:
        with self._lock:
            if self.phase not in {"ERROR", "MENU", "GAME_OVER"}:
                self.resume_phase = self.phase
            self.error = make_problem(code, detail, hints, title=title)
            if code != "VISION_UNSTABLE":
                self.pending = None
            self._set_phase("ERROR")
            print(f"[state] ERROR {code}: {self.error.get('title')} — {detail}")

    def clear_error(self) -> None:
        with self._lock:
            self.error = None
            if self.phase == "ERROR":
                self._set_phase("MENU")
                self._turn = None

    def recover_camera(self) -> None:
        """Return from a transient ``CAMERA_MISSING`` error without ending the game."""

        with self._lock:
            if self.phase != "ERROR" or not self.error:
                return
            if self.error.get("code") != "CAMERA_MISSING":
                return
            resume = self.resume_phase if self.resume_phase in PLAYABLE else "HUMAN_TURN"
            self._set_phase(resume)
            self._turn = "robot" if resume == "ROBOT_THINKING" else "human"
            self.error = None

    # ------------------------------------------------------------------
    # intents (HTTP actions)
    # ------------------------------------------------------------------
    def apply_intent(self, action: str, **kwargs: Any) -> Dict[str, Any]:
        with self._lock:
            if not isinstance(action, str) or not action:
                return self._fail("INVALID_ACTION", "Thiếu trường 'action'")
            action = action.strip().lower()

            if action == "pause":
                if self.phase == "PAUSED":
                    return self._ok()
                if self.phase == "ROBOT_MOVING":
                    return self._fail(
                        "ILLEGAL_STATE",
                        "Không thể tạm dừng khi robot đang di chuyển",
                        ["Chờ robot đi xong rồi tạm dừng."],
                    )
                if self.phase not in PLAYABLE:
                    return self._fail("ILLEGAL_STATE", f"Không thể tạm dừng ở {self.phase}")
                self.resume_phase = self.phase
                self._set_phase("PAUSED")
                return self._ok()

            if action == "resume":
                if self.phase == "PAUSED":
                    resume = self.resume_phase if self.resume_phase in PLAYABLE else "HUMAN_TURN"
                    self._set_phase(resume)
                    self._turn = "robot" if resume == "ROBOT_THINKING" else "human"
                    self.resume_phase = None
                    self.estop = False
                    return self._ok()
                if self.phase in PLAYABLE:
                    return self._ok()  # idempotent
                return self._fail("ILLEGAL_STATE", f"Không thể tiếp tục ở {self.phase}")

            if action == "resign":
                if self.phase == "ROBOT_MOVING":
                    return self._fail(
                        "ILLEGAL_STATE",
                        "Không thể đầu hàng khi robot đang di chuyển",
                        ["Chờ robot đi xong."],
                    )
                if self.phase not in {"READY", "HUMAN_TURN", "ROBOT_THINKING", "PAUSED"}:
                    return self._fail("ILLEGAL_STATE", f"Không thể đầu hàng ở {self.phase}")
                self.set_game_over("robot", "Bạn đầu hàng")
                return self._ok()

            if action == "rematch":
                if self.phase == "ROBOT_MOVING":
                    return self._fail("ILLEGAL_STATE", "Robot đang di chuyển, chưa thể chơi lại")
                res = self._start_new_game()
                res["status"] = 201
                return res

            if action == "home":
                if self.result:
                    self.last_result = _summarise_result(self.result)
                self._set_phase("MENU")
                self._turn = None
                self.pending = None
                self.error = None
                self.result = None
                self.estop = False
                self.resume_phase = None
                return self._ok()

            if action == "quit":
                self.quit_requested = True
                if self.result:
                    self.last_result = _summarise_result(self.result)
                self._set_phase("MENU")
                self._turn = None
                self.pending = None
                self.estop = False
                return self._ok()

            if action == "estop":
                if self.phase in PLAYABLE:
                    self.resume_phase = self.phase
                self.estop = True
                self.pending = None
                self._set_phase("PAUSED")
                return self._ok(202)

            if action == "retry":
                if self.phase != "ERROR":
                    return self._ok()
                resume = self.resume_phase
                self.error = None
                self.resume_phase = None
                if resume in {"READY", "HUMAN_TURN", "ROBOT_THINKING", "ROBOT_MOVING", "PAUSED"}:
                    self._set_phase(resume)
                    if resume == "ROBOT_MOVING":
                        self.robot_done = True
                        self._turn = "robot"
                    elif resume == "ROBOT_THINKING":
                        self._turn = "robot"
                    else:
                        self._turn = "human"
                    return self._ok()
                if resume == "CALIBRATING":
                    self._set_phase("CALIBRATING")
                    self._turn = None
                    return self._ok()
                res = self._start_new_game()
                res["status"] = 201
                return res

            if action == "recalibrate":
                if self.phase == "ROBOT_MOVING":
                    return self._fail("ILLEGAL_STATE", "Robot đang di chuyển, chưa thể hiệu chuẩn")
                if self.phase in {"MENU", "GAME_OVER", "ERROR"}:
                    res = self._start_new_game()
                    res["status"] = 201
                    return res
                self.pending = None
                self.error = None
                self._turn = None
                self._set_phase("CALIBRATING")
                return self._ok(202)

            return self._fail("INVALID_ACTION", f"Hành động không tồn tại: {action}")

    def take_quit_request(self) -> bool:
        with self._lock:
            requested, self.quit_requested = self.quit_requested, False
            return requested

    # ------------------------------------------------------------------
    # queries
    # ------------------------------------------------------------------
    @property
    def turn(self) -> Optional[str]:
        with self._lock:
            return self._turn

    def in_live_game(self) -> bool:
        with self._lock:
            if self.phase in {"READY", "HUMAN_TURN", "ROBOT_THINKING", "ROBOT_MOVING"}:
                return True
            return self.phase == "PAUSED" and self.resume_phase in PLAYABLE

    def camera_switch_allowed(self) -> bool:
        return not self.in_live_game()

    def camera_control_allowed(self) -> bool:
        """Allow open/close only outside a game and outside calibration."""

        with self._lock:
            return self.phase in {"MENU", "GAME_OVER", "ERROR"}

    def snapshot(self, hints: Optional[bool] = None) -> Dict[str, Any]:
        with self._lock:
            want_hints = self.hints if hints is None else bool(hints)
            legal = self._legal_moves(self.fen) if want_hints else None
            number = max(1, (len(self.moves) + 1) // 2)
            pending = copy.deepcopy(self.pending)
            if pending is not None and pending.get("eta_ms") is None:
                pending.pop("eta_ms", None)
                pending.pop("san", None)
            saved = self.load_saved_session() if self.phase in {"MENU", "GAME_OVER"} else None
            saved_summary = (
                {
                    "moves": max(1, (len(saved.get("moves") or []) + 1) // 2) if saved.get("moves") else 0,
                    "turn": saved.get("turn", "human"),
                    "fen": saved.get("fen"),
                    "saved_at": saved.get("saved_at"),
                }
                if saved
                else None
            )
            return {
                "schema": 1,
                "id": self.game_id,
                "screen": self.screen,
                "phase": self.phase,
                "turn": self._turn,
                "number": number,
                "difficulty": "hard",
                "players": {
                    "human": "Bạn",
                    "human_color": "white",
                    "robot": "FR5",
                    "robot_color": "black",
                },
                "fen": self.fen,
                "last_move": copy.deepcopy(self.last_move),
                "moves": list(self.moves),
                "captured": copy.deepcopy(self.captured),
                "legal": legal,
                "check": self.check,
                "pending": pending,
                "result": copy.deepcopy(self.result),
                "error": copy.deepcopy(self.error),
                "estop": self.estop,
                "last_result": self.last_result,
                "saved_session": saved_summary,
                "_links": {
                    "self": {"href": "/api/v1/games/current"},
                    "actions": {"href": "/api/v1/games/current/actions"},
                    "cameras": {"href": "/api/v1/cameras"},
                    "robot": {"href": "/api/v1/robot"},
                },
            }

    # ------------------------------------------------------------------
    # chess helpers (never raise on a bad FEN)
    # ------------------------------------------------------------------
    @staticmethod
    def _board(fen: Optional[str]):
        if chess is None or not fen:
            return None
        try:
            return chess.Board(fen)
        except Exception:
            return None

    def _san(self, fen_before: str, uci: str) -> Optional[str]:
        board = self._board(fen_before)
        if board is None:
            return None
        try:
            move = chess.Move.from_uci(uci)
            if move in board.legal_moves:
                return board.san(move)
            # Fallback if stored FEN has opposite side-to-move (from FEN.currentFen)
            board.turn = not board.turn
            if move in board.legal_moves:
                return board.san(move)
        except Exception:
            return None
        return None

    def _legal_moves(self, fen: str) -> List[str]:
        board = self._board(fen)
        if board is None:
            return []
        try:
            if self._turn == "human":
                board.turn = chess.WHITE
            elif self._turn == "robot":
                board.turn = chess.BLACK
            return [move.uci() for move in board.legal_moves]
        except Exception:
            return []

    def _is_check(self, fen: str) -> bool:
        board = self._board(fen)
        try:
            return bool(board is not None and board.is_check())
        except Exception:
            return False

    def _is_game_over(self, fen: str) -> bool:
        board = self._board(fen)
        try:
            return bool(board is not None and board.is_game_over())
        except Exception:
            return False

    def _append_san(self, san: Optional[str]) -> None:
        if san:
            self.moves.append(san)

    def _make_last_move(
        self,
        fen_before: str,
        fen_after: str,
        uci: Optional[str],
        san: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        if uci and len(uci) >= 4:
            return {"from": uci[0:2], "to": uci[2:4], "san": san}
        # Fallback: derive the changed squares from the two FENs.
        derived = self._derive_uci(fen_before, fen_after)
        if derived:
            return {"from": derived[0:2], "to": derived[2:4], "san": san}
        return None

    def _derive_uci(self, fen_before: str, fen_after: str) -> Optional[str]:
        before = self._board(fen_before)
        after = self._board(fen_after)
        if before is None or after is None:
            return None
        changed = []
        for square in chess.SQUARES:
            if before.piece_at(square) != after.piece_at(square):
                changed.append(square)
        if len(changed) < 2:
            return None
        # Prefer a king move (castling changes four squares).
        for square in changed:
            piece = before.piece_at(square)
            if piece is not None and piece.piece_type == chess.KING:
                for target in changed:
                    if target != square and after.piece_at(target) == piece:
                        return chess.square_name(square) + chess.square_name(target)
        for square in changed:
            piece = before.piece_at(square)
            if piece is None:
                continue
            for target in changed:
                if target != square and after.piece_at(target) == piece:
                    return chess.square_name(square) + chess.square_name(target)
        return None

    def _captured_from_fen(self, fen: str) -> Dict[str, List[str]]:
        counts = dict(START_COUNTS)
        try:
            placement = fen.split()[0]
        except Exception:
            placement = ""
        for ch in placement:
            if ch in counts:
                counts[ch] -= 1
        human = []  # black pieces captured by the human
        robot = []  # white pieces captured by the robot
        for ch in ("q", "r", "b", "n", "p"):
            human.extend([ch] * max(0, counts.get(ch, 0)))
        for ch in ("Q", "R", "B", "N", "P"):
            robot.extend([ch] * max(0, counts.get(ch, 0)))
        return {"human": human, "robot": robot}
