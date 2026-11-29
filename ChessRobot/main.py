"""Chess vision AI + REST API + robot middleware client.

Run from the ``ChessRobot/`` directory::

    python main.py

The process owns the camera and Stockfish.  The browser talks to
``http://127.0.0.1:8000``; the middleware (TCP server on 8080) drives the FR5.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

# Windows consoles default to cp1252 and would crash on Vietnamese log lines.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import cv2
import chess
import chess.engine

from api.http_api import APIServer
from camera.frame_publisher import FramePublisher
from camera.source import CameraManager
from camera.video_recorder import VideoRecorder
from config.loader import engine_path, load_config, model_path
from game.state import GameState, START_FEN, make_problem
from network.middleware_client import MiddlewareClient
from vision.render_fen import render_fen
from vision.scheduler import VisionScheduler, is_idle_phase


VALID_PROMOTIONS = {"q", "r", "b", "n"}


def resolve_human_ui_move(
    board: chess.Board,
    from_sq: str,
    to_sq: str,
    promotion: Optional[str] = None,
) -> chess.Move:
    """Resolve a human UI move on ``board``, honoring optional pawn promotion."""
    promo = str(promotion).strip().lower() if promotion is not None else ""
    if promo and promo not in VALID_PROMOTIONS:
        raise ValueError(f"Quân phong cấp không hợp lệ: {promo!r} (chỉ nhận q, r, b, n)")

    if promo:
        mv_promo = chess.Move.from_uci(from_sq + to_sq + promo)
        if mv_promo in board.legal_moves:
            return mv_promo
        mv_plain = chess.Move.from_uci(from_sq + to_sq)
        if mv_plain in board.legal_moves:
            return mv_plain
        raise ValueError(f"Nước đi không hợp lệ: {from_sq}{to_sq}{promo}")

    mv = chess.Move.from_uci(from_sq + to_sq)
    if mv in board.legal_moves:
        return mv
    # Auto-promote pawns to Queen when reaching rank 8 and promotion is omitted.
    mv_q = chess.Move.from_uci(from_sq + to_sq + "q")
    if mv_q in board.legal_moves:
        return mv_q
    raise ValueError(f"Nước đi không hợp lệ: {from_sq}{to_sq}")


def _load_vision_models(cfg: Dict[str, Any]):
    """Load YOLO models (Piece, Hand, Corner) lazily only when a game starts."""
    t0 = time.perf_counter()
    print("[ai] loading vision models (entering game)…")
    try:
        import torch

        if torch.cuda.is_available():
            dev_name = torch.cuda.get_device_name(0)
            print(f"[ai] torch={torch.__version__} device=cuda:0 ({dev_name})")
        else:
            print(f"[ai] torch={torch.__version__} device=cpu (CUDA unavailable)")
    except Exception:
        pass
    from vision.corners import Corner
    from vision.fen import FEN
    from vision.hand import Hand
    from vision.piece import Piece

    piece = Piece(str(model_path(cfg, "pieces")))
    piece.show_windows = bool((cfg.get("debug", {}) or {}).get("show_windows", False))
    hand = Hand(str(model_path(cfg, "hand")))
    corner = Corner(str(model_path(cfg, "corners")), 1)
    print(f"[ai] vision models ready in {(time.perf_counter() - t0) * 1000.0:.0f}ms")
    return piece, hand, corner, FEN


def _display_frame(frame, cfg: Dict[str, Any]):
    """Rotate the raw frame so the browser sees the board upright."""
    rotate = int((cfg.get("camera", {}) or {}).get("rotate", 180) or 0)
    if rotate == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if rotate == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if rotate == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def getCorners(
    cam,
    corner,
    publisher: Optional[FramePublisher] = None,
    cfg: Optional[Dict[str, Any]] = None,
    shutdown: Optional[threading.Event] = None,
    timeout_s: int = 0,
):
    """Block until the four board corners are visible.

    Frames are published to ``publisher`` so the Calibrating screen has a live
    preview while the operator positions the board.
    """

    cornersH = []
    started = time.time()
    failures = 0
    vision_cfg = (cfg or {}).get("vision", {}) or {}
    interval = max(0.0, float(vision_cfg.get("calibration_interval_ms", 400) or 0) / 1000.0)
    last_detect = 0.0
    while True:
        if shutdown is not None and shutdown.is_set():
            return None
        ok, frame = cam.read()
        if not ok:
            failures += 1
            if failures == 1 or failures % 25 == 0:
                print("[calibration] waiting for camera frame…")
            time.sleep(0.2)
            if timeout_s and time.time() - started > timeout_s:
                return None
            continue
        failures = 0
        if publisher is not None and cfg is not None:
            publisher.publish("raw", _display_frame(frame, cfg))

        now = time.monotonic()
        if now - last_detect >= interval:
            last_detect = now
            cornersH = corner.getCorners(frame, 2)
            if cornersH is not None:
                print("Corners found:", cornersH)
                return cornersH
        else:
            time.sleep(0.01)

        if timeout_s and time.time() - started > timeout_s:
            return None


async def playChess(
    cam,
    cornersH,
    hand,
    piece,
    fen,
    stockfish,
    tcp_client,
    publisher: Optional[FramePublisher] = None,
    recorder: Optional[VideoRecorder] = None,
    cfg: Optional[Dict[str, Any]] = None,
    state: Optional[GameState] = None,
    shutdown: Optional[threading.Event] = None,
):
    """Vision loop.

    The camera is read continuously so the MJPEG preview is smooth, but the
    YOLO models only run when they can change the outcome:

    * ``READY`` / ``HUMAN_TURN`` — the human may move a piece (throttled),
    * ``ROBOT_MOVING`` after middleware ``done`` — confirm the robot's move,
    * never while the engine thinks, the arm moves or the game is paused.
    """

    cfg = cfg or {}
    cam_cfg = cfg.get("camera", {}) or {}
    ai_w = int((cam_cfg.get("ai", {}) or {}).get("width", 640))
    ai_h = int((cam_cfg.get("ai", {}) or {}).get("height", 480))
    vision_cfg = cfg.get("vision", {}) or {}
    detect_interval = vision_cfg.get("detect_interval_ms", 250)
    detect_interval = 250 if detect_interval is None else int(detect_interval)
    threshold_cfg = vision_cfg.get("motion_threshold", 2.0)
    threshold_value = 2.0 if threshold_cfg is None else float(threshold_cfg)
    heartbeat_cfg = vision_cfg.get("heartbeat_s", 2.0)
    heartbeat_value = 2.0 if heartbeat_cfg is None else float(heartbeat_cfg)
    scheduler = VisionScheduler(
        detect_interval,
        motion_threshold=threshold_value,
        heartbeat_s=heartbeat_value,
    )
    show_windows = bool((cfg.get("debug", {}) or {}).get("show_windows", False))
    confirm_timeout = float((cfg.get("game", {}) or {}).get("confirm_timeout_s", 10) or 0)
    camera_error = False
    robot_done_at = None
    last_gray = None

    while True:
        if shutdown is not None and shutdown.is_set():
            break
        if state is not None and state.phase in {"MENU", "GAME_OVER", "CALIBRATING"}:
            break

        # Middleware finished but vision has not confirmed the new position.
        if state is not None:
            if state.phase == "ROBOT_MOVING" and state.robot_done:
                if robot_done_at is None:
                    robot_done_at = time.time()
                elif confirm_timeout and time.time() - robot_done_at > confirm_timeout:
                    state.set_error(
                        "VISION_UNSTABLE",
                        "Robot đã đi xong nhưng camera chưa xác nhận bàn cờ",
                        [
                            "Kiểm tra ánh sáng và góc camera.",
                            "Báo kỹ thuật viên nếu bàn cờ bị lệch.",
                        ],
                    )
                    robot_done_at = None
            else:
                robot_done_at = None

        ok, frame_raw = cam.read()
        if not ok:
            if not camera_error:
                print("[vision] camera frame unavailable, retrying…")
                if state is not None:
                    state.set_error(
                        "CAMERA_MISSING",
                        "Không đọc được khung hình từ camera",
                        ["Kiểm tra cáp USB.", "Chọn camera khác trong Cài đặt → Thiết bị."],
                    )
                camera_error = True
            await asyncio.sleep(0.5)
            continue
        if camera_error:
            print("[vision] camera recovered")
            camera_error = False
            if state is not None:
                state.recover_camera()

        # Raw view (full resolution, no overlay) for the player + recording.
        frame_display = _display_frame(frame_raw, cfg)
        if publisher is not None:
            publisher.publish("raw", frame_display)
        if recorder is not None and recorder.recording:
            recorder.write(frame_display)

        # Cheap 640x480 view: resize + rotate only, no inference.
        frame_ai = piece.prepareFrame(cv2.resize(frame_raw, (ai_w, ai_h)))

        # Pause: keep the preview alive, but do not recognise moves.
        if state is not None and state.phase == "PAUSED":
            if publisher is not None:
                publisher.publish("ai", frame_ai)
            await asyncio.sleep(0.05)
            continue

        phase = state.phase if state is not None else "HUMAN_TURN"
        robot_done = bool(state.robot_done) if state is not None else False
        now = time.monotonic()
        gray = cv2.cvtColor(frame_ai, cv2.COLOR_BGR2GRAY)

        if scheduler.should_infer(phase, robot_done, now, last_gray, gray):
            scheduler.mark(now)
            last_gray = gray
            generation = piece.detect_gen
            FEN_new = fen.getFEN(frame_ai, cornersH, hand, piece)

            # `getFEN` runs the piece model and leaves the detections behind;
            # reuse them for the "AI view" instead of inferring twice.
            ai_view = frame_ai
            if piece.detect_gen != generation and piece.last_pieces:
                try:
                    ai_view = piece.visualizePieces(frame_ai, piece.last_pieces)
                except Exception:
                    ai_view = frame_ai
            if publisher is not None:
                publisher.publish("ai", ai_view)

            if FEN_new is not None:
                try:
                    await fen.updateFEN(FEN_new, stockfish, tcp_client)
                except Exception as exc:
                    print("[vision] updateFEN failed:", exc)
                    if state is not None:
                        state.set_error("VISION_UNSTABLE", str(exc))
                if getattr(fen, "hasPendingMove", lambda: False)():
                    # Re-check on next detect_interval (~250ms) even if board is static.
                    last_gray = None

                if fen.isCheck:
                    print("Current state is check")
                if fen.isCheckmate:
                    print("Current state is checkmate")
                if fen.isStalemate:
                    print("Current state is stalemate")
                if fen.isGameover:
                    print("Current state is game over")
                if state is not None:
                    try:
                        state.set_game_over_from_board(chess.Board(fen.currentFen()))
                    except Exception as exc:
                        print("[vision] game-over check failed:", exc)
                print("Robot moves" if fen.side == "w" else "Human moves")

                if show_windows:
                    try:
                        cv2.imshow("Chess board", render_fen(fen.currentFen()))
                    except Exception:
                        pass
        else:
            # No inference this frame: keep the AI view live without boxes.
            if publisher is not None:
                publisher.publish("ai", frame_ai)

        if show_windows:
            try:
                cv2.imshow("Chess Stream", frame_ai)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
            except Exception:
                show_windows = False

        if state is not None and state.phase == "GAME_OVER":
            break

        # Let the asyncio loop (middleware reader, API callbacks) breathe.
        await asyncio.sleep(0)

    return


async def idle_preview(
    camera: CameraManager,
    publisher: Optional[FramePublisher],
    recorder: Optional[VideoRecorder],
    cfg: Dict[str, Any],
    state: GameState,
    shutdown: threading.Event,
) -> None:
    """Direct camera preview for Home / Game over: zero YOLO, zero Stockfish.

    Streams straight from ``CameraManager`` into ``FramePublisher`` so the main
    menu is instant and smooth without loading or running any vision models.
    """

    cfg = cfg or {}
    fps = max(1, int((cfg.get("vision", {}) or {}).get("idle_fps", 30) or 30))
    interval = 1.0 / fps

    while not shutdown.is_set():
        if not is_idle_phase(state.phase):
            break
        tick_start = time.monotonic()
        if camera.paused:
            await asyncio.sleep(0.1)
            continue
        ok, frame = await asyncio.to_thread(camera.read)
        if ok and frame is not None:
            if state.error and state.error.get("code") == "CAMERA_MISSING":
                state.clear_error()
            display = _display_frame(frame, cfg)
            if publisher is not None:
                publisher.publish("raw", display)
                # FramePublisher resizes lazily only if a client views `ai`.
                publisher.publish("ai", display)
            if recorder is not None and recorder.recording:
                recorder.write(display)
            remaining = interval - (time.monotonic() - tick_start)
            if remaining > 0:
                await asyncio.sleep(remaining)
            else:
                await asyncio.sleep(0)
        else:
            await asyncio.sleep(0.1)


async def _supervisor(
    cfg: Dict[str, Any],
    camera: CameraManager,
    corner,
    hand,
    piece,
    stockfish,
    publisher: FramePublisher,
    recorder: VideoRecorder,
    state: GameState,
    middleware: MiddlewareClient,
    shutdown: threading.Event,
    stop_event: asyncio.Event,
    fen_cls=None,
    model_loader=None,
    active_fen_holder: Optional[Dict[str, Any]] = None,
):
    """Stream raw camera directly in Home; load & run vision models only when a game starts."""

    current_game = None
    fen_game = None
    cornersH = None
    calib_timeout = int((cfg.get("calibration", {}) or {}).get("timeout_s", 0) or 0)
    loader = model_loader or _load_vision_models
    fps = max(1, int((cfg.get("vision", {}) or {}).get("idle_fps", 30) or 30))
    interval = 1.0 / fps

    async def ensure_models_loaded() -> bool:
        nonlocal piece, hand, corner, fen_cls
        if active_fen_holder is not None and active_fen_holder.get("piece") is not None:
            piece = active_fen_holder["piece"]
            hand = active_fen_holder["hand"]
            corner = active_fen_holder["corner"]
            fen_cls = active_fen_holder["fen_cls"]
        if piece is not None and hand is not None and corner is not None and fen_cls is not None:
            return True
        load_task = asyncio.create_task(asyncio.to_thread(loader, cfg))
        # Keep pumping live camera frames while YOLO weights load on first game.
        while not load_task.done():
            if shutdown.is_set() or stop_event.is_set():
                return False
            tick = time.monotonic()
            if not camera.paused:
                ok, frame = await asyncio.to_thread(camera.read)
                if ok and frame is not None and publisher is not None:
                    display = _display_frame(frame, cfg)
                    publisher.publish("raw", display)
                    publisher.publish("ai", display)
            rem = interval - (time.monotonic() - tick)
            await asyncio.sleep(rem if rem > 0 else 0.01)
        try:
            piece, hand, corner, fen_cls = await load_task
            if active_fen_holder is not None:
                active_fen_holder["piece"] = piece
                active_fen_holder["hand"] = hand
                active_fen_holder["corner"] = corner
                active_fen_holder["fen_cls"] = fen_cls
            return True
        except Exception as exc:
            print(f"[ai] failed to load vision models: {exc}")
            state.set_error(
                "INTERNAL",
                f"Không tải được model AI: {exc}",
                ["Kiểm tra thư mục ChessRobot/models và config.yaml."],
            )
            return False

    while not stop_event.is_set():
        if shutdown.is_set():
            break
        phase = state.phase

        if phase == "CALIBRATING":
            if camera.paused:
                try:
                    camera.open()
                except Exception as exc:
                    state.set_error(
                        "CAMERA_MISSING",
                        str(exc),
                        ["Kiểm tra cáp USB.", "Chọn camera khác trong Cài đặt → Thiết bị."],
                    )
                    await asyncio.sleep(0.5)
                    continue
            if not await ensure_models_loaded():
                await asyncio.sleep(0.2)
                continue
            if state.phase != "CALIBRATING":
                continue
            print("[ai] calibrating…")
            cornersH = await asyncio.to_thread(
                getCorners,
                camera,
                corner,
                publisher,
                cfg,
                shutdown,
                calib_timeout,
            )
            if shutdown.is_set():
                break
            if cornersH is None:
                state.set_error(
                    "CALIBRATION_TIMEOUT",
                    "Không tìm thấy đủ 4 góc bàn cờ",
                    ["Đặt bàn cờ trọn trong khung.", "Đủ sáng, không tay che góc."],
                )
            else:
                if active_fen_holder is not None:
                    active_fen_holder["corners"] = cornersH
                state.mark_calibrated()
            continue

        if phase in {"READY", "HUMAN_TURN", "ROBOT_THINKING", "ROBOT_MOVING", "PAUSED"}:
            if not await ensure_models_loaded():
                await asyncio.sleep(0.2)
                continue
            if cornersH is None and active_fen_holder is not None:
                cornersH = active_fen_holder.get("corners")
            if cornersH is None:
                state.set_error(
                    "CALIBRATION_TIMEOUT",
                    "Chưa có hiệu chuẩn bàn cờ",
                    ["Chạy lại hiệu chuẩn."],
                )
                continue
            if state.game_id != current_game:
                # New game: fresh board, fresh FEN tracker.
                current_game = state.game_id
                fen_game = fen_cls(1)
                fen_game.state = state
                vision_cfg = (cfg.get("vision", {}) or {})
                fen_game.human_confirm_frames = max(1, int(vision_cfg.get("human_confirm_frames", 2) or 2))
                fen_game.max_missing_for_move = max(1, int(vision_cfg.get("max_missing_for_move", 2) or 2))
                if state.fen and state.fen != START_FEN:
                    try:
                        fen_game.load_position(state.fen)
                    except Exception as exc:
                        print(f"[ai] load custom position failed: {exc}")
                if active_fen_holder is not None:
                    active_fen_holder["fen"] = fen_game

                def _restart_stockfish():
                    nonlocal stockfish
                    try:
                        if stockfish is not None:
                            stockfish.quit()
                    except Exception:
                        pass
                    try:
                        stockfish = chess.engine.SimpleEngine.popen_uci(engine_path(cfg))
                        print(f"[engine] Stockfish restarted: {engine_path(cfg)}")
                        return stockfish
                    except Exception as exc:
                        print(f"[engine] Stockfish restart failed: {exc}")
                        stockfish = None
                        return None

                fen_game.restart_engine = _restart_stockfish
            await playChess(
                camera,
                cornersH,
                hand,
                piece,
                fen_game,
                stockfish,
                middleware,
                publisher,
                recorder,
                cfg,
                state,
                shutdown,
            )
            continue

        if is_idle_phase(phase):
            # Home / game over: direct camera preview only, no models loaded/run.
            await idle_preview(camera, publisher, recorder, cfg, state, shutdown)
            continue

        await asyncio.sleep(0.2)


async def main():
    cfg = load_config()
    shutdown = threading.Event()
    stop_event = asyncio.Event()

    session_path = Path(cfg.get("_base_dir", ".")) / "data" / "last_session.json"
    state = GameState(session_file=session_path)
    state.dry_run = bool(cfg.get("dry_run", False))
    state.allow_castle = bool(cfg.get("allow_castle", False))
    cam_cfg = cfg.get("camera", {}) or {}
    publisher = FramePublisher(
        max_fps=int(cam_cfg.get("fps", 30) or 30),
        ai_width=int((cam_cfg.get("ai", {}) or {}).get("width", 640)),
        stream_width=int(cam_cfg.get("stream_width", 640) or 640),
        quality=int(cam_cfg.get("stream_quality", 70) or 70),
    )
    rec_cfg = dict(cfg.get("recording", {}) or {})
    rec_cfg["_base_dir"] = cfg.get("_base_dir", ".")
    recorder = VideoRecorder(rec_cfg)

    camera = CameraManager(cfg)
    # Để test bằng file video, đặt camera.index_linux (hoặc index_windows) thành
    # "test/video2.mp4" trong config.yaml — open_camera() sẽ mở file trực tiếp.
    # Tương đương cách cũ: cam = cv2.VideoCapture("test/video2.mp4")
    try:
        camera.open()
        warmup = camera.last_frame()
        if warmup is not None:
            display = _display_frame(warmup, cfg)
            publisher.publish("raw", display)
            publisher.publish("ai", display)
    except Exception as exc:
        print(f"[camera] {exc}")
        state.set_error(
            "CAMERA_MISSING",
            str(exc),
            ["Cắm USB camera.", "Kiểm tra index trong config.yaml."],
        )

    if bool(rec_cfg.get("enabled", False)):
        try:
            recorder.start()
        except Exception as exc:
            print(f"[recorder] auto-start failed: {exc}")

    mw_cfg = cfg.get("middleware", {}) or {}
    loop = asyncio.get_running_loop()
    active_fen_holder: Dict[str, Any] = {"fen": None}
    ui_move_state: Dict[str, Any] = {"active": False, "event": None}

    def on_middleware_message(msg: Dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "status":
            p = msg.get("progress")
            if p is not None:
                state.on_robot_progress(float(p), msg.get("eta_ms"))
            if msg.get("state") == "done":
                print(f"[middleware] status done move={msg.get('move')}")
                if ui_move_state["active"] and ui_move_state["event"] is not None:
                    ui_move_state["event"].set()
                else:
                    state.on_robot_done()
        elif mtype == "error":
            print(f"[middleware] error: code={msg.get('code')} message={msg.get('message')}")
            if ui_move_state["active"] and ui_move_state["event"] is not None:
                ui_move_state["active"] = False
                ui_move_state["event"].set()
            state.set_error(
                "ROBOT_FAULT",
                msg.get("message", ""),
                ["Kiểm tra robot FR5 và middleware."],
            )
        elif mtype == "robot_identify":
            print(f"[middleware] robot online: {msg.get('robot_id')}")

    middleware = MiddlewareClient(
        host=str(mw_cfg.get("host", "127.0.0.1")),
        port=int(mw_cfg.get("port", 8080)),
        on_message=on_middleware_message,
    )
    middleware_task = asyncio.create_task(middleware.run())

    def on_estop():
        if ui_move_state["active"] and ui_move_state["event"] is not None:
            ui_move_state["active"] = False
            loop.call_soon_threadsafe(ui_move_state["event"].set)
        asyncio.run_coroutine_threadsafe(middleware.send_json({"type": "estop"}), loop)

    quitting = {"value": False}

    def on_quit():
        quitting["value"] = True
        shutdown.set()
        loop.call_soon_threadsafe(stop_event.set)

    def on_config_change(values: Dict[str, Any]) -> None:
        # Only middleware-relevant switches are forwarded.
        payload: Dict[str, Any] = {"type": "config"}
        if "dry_run" in values:
            payload["dry_run"] = bool(values["dry_run"])
        if "allow_castle" in values:
            state.allow_castle = bool(values["allow_castle"])
            payload["allow_castle"] = state.allow_castle
        if len(payload) > 1:
            asyncio.run_coroutine_threadsafe(middleware.send_json(payload), loop)

    def robot_info() -> Dict[str, Any]:
        return {
            "connected": middleware.connected,
            "ip": "192.168.58.2",
            "speed": 40,
            "state": "busy" if state.phase == "ROBOT_MOVING" else ("idle" if middleware.connected else "offline"),
            "dry_run": bool(state.dry_run),
            "middleware": {"connected": middleware.connected, "address": middleware.address},
        }

    engine_lock = threading.Lock()
    best_move_cache: Dict[str, Any] = {"fen": None, "result": None}
    engine_holder: Dict[str, Any] = {"engine": None}

    def get_white_best_move() -> Dict[str, Any]:
        if state.phase not in {"READY", "HUMAN_TURN"}:
            return {"ok": True, "uci": None, "from": None, "to": None, "san": None}
        fen_str = state.fen
        if not fen_str:
            return {"ok": True, "uci": None, "from": None, "to": None, "san": None}
        with engine_lock:
            if best_move_cache["fen"] == fen_str and best_move_cache["result"] is not None:
                return dict(best_move_cache["result"])
            eng = engine_holder.get("engine")
            if eng is None:
                return {"ok": False, "uci": None, "from": None, "to": None, "san": None}
            board = chess.Board(fen_str)
            if board.turn != chess.WHITE:
                board.turn = chess.WHITE
            if not board.is_valid() or board.is_game_over():
                return {"ok": True, "uci": None, "from": None, "to": None, "san": None}
            try:
                result = eng.play(board, chess.engine.Limit(time=0.4))
            except Exception:
                # Auto-restart Stockfish if it died
                try:
                    eng = chess.engine.SimpleEngine.popen_uci(engine_path(cfg))
                    engine_holder["engine"] = eng
                    result = eng.play(board, chess.engine.Limit(time=0.4))
                except Exception as exc:
                    return {"ok": False, "error": str(exc), "uci": None, "from": None, "to": None, "san": None}
            mv = result.move
            if mv is None:
                return {"ok": True, "uci": None, "from": None, "to": None, "san": None}
            uci = mv.uci()
            try:
                san = board.san(mv)
            except Exception:
                san = uci
            payload = {
                "ok": True,
                "fen": fen_str,
                "uci": uci,
                "from": uci[:2],
                "to": uci[2:4],
                "san": san,
            }
            best_move_cache["fen"] = fen_str
            best_move_cache["result"] = payload
            return dict(payload)

    async def _execute_ui_white_move(
        fen_game,
        game_id: str,
        payload: Dict[str, Any],
        fen_after: str,
        uci: str,
        san: str,
    ) -> None:
        done_ev = asyncio.Event()
        ui_move_state["active"] = True
        ui_move_state["event"] = done_ev
        try:
            state.on_robot_move_sent(payload["move"])
            sent = await middleware.send_json(payload)
            if not sent:
                ui_move_state["active"] = False
                state.set_error(
                    "MIDDLEWARE_OFFLINE",
                    "Không gửi được lệnh nước đi quân Trắng tới middleware",
                    ["Kiểm tra kết nối middleware (cổng 8080)."],
                )
                return

            # Wait for FR5 middleware to confirm the White piece move is done.
            await done_ev.wait()
            if (
                not ui_move_state["active"]
                or shutdown.is_set()
                or state.estop
                or state.game_id != game_id
                or state.phase in {"MENU", "GAME_OVER", "ERROR"}
            ):
                return

            ui_move_state["active"] = False

            # Trust middleware 'done' directly (no vision wait for UI White move):
            # commit White's move, sync state, then ask Stockfish for Black's reply.
            fen_game.FEN_last = fen_after
            fen_game.changeSide()  # "b" -> "w" (Black/Robot to move next)
            fen_game.last_payload = None
            fen_game._pending_move_uci = None
            fen_game._pending_move_count = 0
            fen_game.showStatus()

            board_now = chess.Board(fen_game.FEN_last)
            game_over = bool(board_now.is_game_over())
            black_payload: Dict[str, Any] = {"fen_str": fen_game.FEN_last}
            engine_failed = False

            if not game_over:
                with engine_lock:
                    eng = engine_holder.get("engine")
                    try:
                        if eng is None:
                            raise RuntimeError("Stockfish unavailable")
                        black_payload = fen_game.sendOutput(eng)
                    except Exception as exc:
                        print(f"[ui-move] Stockfish failed: {exc}")
                        try:
                            eng = chess.engine.SimpleEngine.popen_uci(engine_path(cfg))
                            engine_holder["engine"] = eng
                            black_payload = fen_game.sendOutput(eng)
                        except Exception as retry_exc:
                            print(f"[ui-move] Stockfish retry failed: {retry_exc}")
                            engine_failed = True

            if engine_failed:
                state.set_error(
                    "ENGINE_FAILED",
                    "Stockfish không trả về nước đi",
                    ["Kiểm tra đường dẫn Stockfish trong config.yaml."],
                )
                return

            state.on_human_move(fen_game.currentFen(), uci=uci, san=san)
            if game_over:
                state.set_game_over_from_board(board_now)
                return

            if isinstance(black_payload, dict) and black_payload.get("move"):
                state.on_robot_move_sent(black_payload["move"])
                sent_black = await middleware.send_json(black_payload)
                if sent_black:
                    fen_game.last_payload = black_payload
                else:
                    print("[ui-move] Failed to send Black reply to middleware")
        except Exception as exc:
            print(f"[ui-move] failed: {exc}")
            state.set_error("INTERNAL", f"Lỗi thực thi nước đi qua UI: {exc}")
        finally:
            ui_move_state["active"] = False
            ui_move_state["event"] = None

    def handle_human_ui_move(
        from_sq: str,
        to_sq: str,
        promotion: Optional[str] = None,
    ) -> Dict[str, Any]:
        if state.phase not in {"READY", "HUMAN_TURN"} or ui_move_state["active"]:
            return {
                "ok": False,
                "error": make_problem(
                    "ILLEGAL_STATE",
                    "Chỉ có thể đi quân Trắng khi đang tới lượt của bạn",
                ),
            }
        fen_game = active_fen_holder.get("fen")
        if fen_game is None:
            return {
                "ok": False,
                "error": make_problem("ILLEGAL_STATE", "Ván cờ chưa sẵn sàng"),
            }
        if not middleware.connected:
            return {
                "ok": False,
                "error": make_problem(
                    "MIDDLEWARE_OFFLINE",
                    "Chưa kết nối middleware robot FR5",
                    ["Kiểm tra middleware đang chạy ở cổng 8080."],
                ),
            }
        try:
            board = chess.Board(fen_game.FEN_last)
            if board.turn != chess.WHITE:
                board.turn = chess.WHITE
            mv = resolve_human_ui_move(board, from_sq, to_sq, promotion=promotion)
            if board.is_castling(mv):
                return {
                    "ok": False,
                    "error": make_problem(
                        "CASTLE_DISABLED",
                        "Nhập thành cần đi trực tiếp bằng tay trên bàn cờ",
                    ),
                }
            payload = fen_game.build_move_payload(board, mv, fen_str=fen_game.FEN_last)
            san = payload["move"]["notation"]
            board_after = board.copy()
            board_after.push(mv)
            fen_after = board_after.fen()
        except Exception as exc:
            return {
                "ok": False,
                "error": make_problem("INVALID_REQUEST", str(exc)),
            }

        game_id = state.game_id
        asyncio.run_coroutine_threadsafe(
            _execute_ui_white_move(fen_game, game_id, payload, fen_after, mv.uci(), san),
            loop,
        )
        return {
            "ok": True,
            "status": 202,
            "uci": mv.uci(),
            "san": san,
            "move": payload["move"],
        }

    scan_lock = threading.Lock()

    def _ensure_models_and_corners_sync():
        """Ensure vision models and 4 board corners are ready (for scan / resume)."""
        if active_fen_holder.get("piece") is None:
            p, h, c, fcls = _load_vision_models(cfg)
            active_fen_holder["piece"] = p
            active_fen_holder["hand"] = h
            active_fen_holder["corner"] = c
            active_fen_holder["fen_cls"] = fcls
        if camera.paused:
            camera.open()
        if active_fen_holder.get("corners") is None:
            corners = getCorners(camera, active_fen_holder["corner"], publisher, cfg, shutdown, timeout_s=12)
            if corners is None:
                return None, make_problem(
                    "CALIBRATION_TIMEOUT",
                    "Không tìm thấy đủ 4 góc bàn cờ để quét",
                    ["Đặt bàn cờ gọn trong khung camera.", "Đủ sáng và không có tay che góc."],
                )
            active_fen_holder["corners"] = corners
        return active_fen_holder["corners"], None

    async def _trigger_robot_reply_for_fen(fen_str: str, game_id: str) -> None:
        """Compute Stockfish's Black reply and send it to middleware when resuming on Black's turn."""
        await asyncio.sleep(0.15)
        if shutdown.is_set() or state.game_id != game_id or state.phase != "ROBOT_THINKING":
            return
        fen_game = active_fen_holder.get("fen")
        if fen_game is None:
            return
        board_now = chess.Board(fen_game.FEN_last)
        if board_now.is_game_over():
            state.set_game_over_from_board(board_now)
            return
        with engine_lock:
            eng = engine_holder.get("engine")
            try:
                if eng is None:
                    raise RuntimeError("Stockfish unavailable")
                black_payload = fen_game.sendOutput(eng)
            except Exception as exc:
                print(f"[resume] Stockfish failed: {exc}")
                try:
                    eng = chess.engine.SimpleEngine.popen_uci(engine_path(cfg))
                    engine_holder["engine"] = eng
                    black_payload = fen_game.sendOutput(eng)
                except Exception as retry_exc:
                    state.set_error("ENGINE_FAILED", f"Stockfish không trả về nước đi: {retry_exc}")
                    return
        if isinstance(black_payload, dict) and black_payload.get("move"):
            state.on_robot_move_sent(black_payload["move"])
            sent = await middleware.send_json(black_payload)
            if sent:
                fen_game.last_payload = black_payload

    def handle_scan_board() -> Dict[str, Any]:
        if state.phase == "ROBOT_MOVING":
            return {
                "ok": False,
                "error": make_problem("ILLEGAL_STATE", "Robot đang di chuyển, chờ đi xong rồi quét"),
            }
        with scan_lock:
            try:
                corners, err = _ensure_models_and_corners_sync()
            except Exception as exc:
                return {"ok": False, "error": make_problem("CAMERA_UNAVAILABLE", str(exc))}
            if err is not None:
                return {"ok": False, "error": err}
            fen_cls_local = active_fen_holder["fen_cls"]
            scanner = active_fen_holder.get("fen") or fen_cls_local(1)
            ai_w = int((cam_cfg.get("ai", {}) or {}).get("width", 640))
            ai_h = int((cam_cfg.get("ai", {}) or {}).get("height", 480))
            res = scanner.scan_board_majority(
                camera,
                corners,
                active_fen_holder["hand"],
                active_fen_holder["piece"],
                ai_size=(ai_w, ai_h),
                samples=7,
                timeout_s=8.0,
            )
            if not res.get("ok"):
                return {
                    "ok": False,
                    "error": make_problem("VISION_UNSTABLE", res.get("error", "Không quét được bàn cờ")),
                }
            return res

    def handle_apply_position(fen_str: str, turn: str, mode: str) -> Dict[str, Any]:
        if state.phase == "ROBOT_MOVING":
            return {
                "ok": False,
                "error": make_problem("ILLEGAL_STATE", "Robot đang di chuyển, chưa thể cập nhật bàn cờ"),
            }
        with scan_lock:
            try:
                corners, err = _ensure_models_and_corners_sync()
            except Exception as exc:
                return {"ok": False, "error": make_problem("CAMERA_UNAVAILABLE", str(exc))}
            if err is not None:
                return {"ok": False, "error": err}

        keep_moves = (mode == "resync") and state.in_live_game()
        res = state.apply_custom_position(fen_str, turn=turn, keep_moves=keep_moves)
        if not res.get("ok"):
            return res

        if keep_moves and active_fen_holder.get("fen") is not None:
            active_fen_holder["fen"].load_position(res["fen"])

        if res.get("turn") == "robot":
            asyncio.run_coroutine_threadsafe(
                _trigger_robot_reply_for_fen(res["fen"], state.game_id),
                loop,
            )
        return res

    def handle_resume_saved() -> Dict[str, Any]:
        saved = state.load_saved_session()
        if not saved:
            return {
                "ok": False,
                "error": make_problem("GAME_NOT_FOUND", "Không có ván chơi dở nào được lưu"),
            }
        with scan_lock:
            try:
                corners, err = _ensure_models_and_corners_sync()
            except Exception as exc:
                return {"ok": False, "error": make_problem("CAMERA_UNAVAILABLE", str(exc))}
            if err is not None:
                return {"ok": False, "error": err}

        res = state.apply_custom_position(
            saved["fen"],
            turn=saved.get("turn", "human"),
            keep_moves=False,
            moves=saved.get("moves") or [],
            last_move=saved.get("last_move"),
        )
        if not res.get("ok"):
            return res
        if res.get("turn") == "robot":
            asyncio.run_coroutine_threadsafe(
                _trigger_robot_reply_for_fen(res["fen"], state.game_id),
                loop,
            )
        return res

    static_dir = Path(cfg.get("_base_dir", ".")).parent / "web"
    api = APIServer(
        state=state,
        publisher=publisher,
        camera=camera,
        recorder=recorder,
        config=cfg,
        static_dir=static_dir,
        robot_info=robot_info,
        on_estop=on_estop,
        on_quit=on_quit,
        on_config_change=on_config_change,
        best_move_fn=get_white_best_move,
        on_human_move=handle_human_ui_move,
        on_scan_board=handle_scan_board,
        on_apply_position=handle_apply_position,
        on_resume_saved=handle_resume_saved,
    )
    api.engine_ok = False
    api.start()
    print(f"[ai] UI: {api.url}/   (Ctrl+C to stop)")

    # Vision YOLO models (Piece/Hand/Corner) are loaded lazily only when a game
    # starts so the Main Menu streams directly from the camera with zero delay.
    stockfish = None
    try:
        stockfish = chess.engine.SimpleEngine.popen_uci(engine_path(cfg))
        engine_holder["engine"] = stockfish
        print(f"[engine] Stockfish: {engine_path(cfg)}")
    except Exception as exc:
        print(f"[engine] cannot start Stockfish: {exc}")
        state.set_error(
            "ENGINE_FAILED",
            str(exc),
            ["Kiểm tra engine.path_windows / engine.path_linux trong config.yaml."],
        )
    api.engine_ok = stockfish is not None
    print("[ai] main menu preview active (vision models deferred until game start)")

    try:
        await _supervisor(
            cfg,
            camera,
            None,
            None,
            None,
            stockfish,
            publisher,
            recorder,
            state,
            middleware,
            shutdown,
            stop_event,
            active_fen_holder=active_fen_holder,
        )
    except KeyboardInterrupt:
        pass
    finally:
        shutdown.set()
        api.stop()
        if quitting["value"]:
            try:
                await middleware.send_json({"type": "estop"})
            except Exception:
                pass
        try:
            await middleware.close()
        except Exception:
            pass
        middleware_task.cancel()
        try:
            await middleware_task
        except (asyncio.CancelledError, Exception):
            pass
        if recorder.recording:
            recorder.stop()
        camera.release()
        cv2.destroyAllWindows()
        if stockfish is not None:
            try:
                stockfish.quit()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
