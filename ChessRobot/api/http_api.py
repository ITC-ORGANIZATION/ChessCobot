"""RESTful HTTP API + static UI + MJPEG camera.

Runs in a daemon thread inside the AI process (``http.server`` only, no
FastAPI/Flask).  The API is the only thing the browser talks to; the browser
never sends ``{from, to}`` robot commands.

Routes are documented in ``docs/ui/05-api.md``.
"""

from __future__ import annotations

import inspect
import json
import mimetypes
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

from config.loader import persist_camera_index
from game.state import GameState, make_problem


VERSION = "1.0.0"
API_PREFIX = "/api/v1"
VALID_PROMOTIONS = {"q", "r", "b", "n"}


def _call_human_move(
    fn: Callable[..., Dict[str, Any]],
    from_sq: str,
    to_sq: str,
    promotion: Optional[str],
) -> Dict[str, Any]:
    """Invoke ``on_human_move``, staying backward-compatible with 2-arg callbacks."""
    try:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        positional = [
            p
            for p in params
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
        if has_varargs or len(positional) >= 3:
            return fn(from_sq, to_sq, promotion)
        if "promotion" in sig.parameters or has_varkw:
            return fn(from_sq, to_sq, promotion=promotion)
        return fn(from_sq, to_sq)
    except (TypeError, ValueError):
        return fn(from_sq, to_sq, promotion)


class _HTTPProblem(Exception):
    def __init__(self, problem: Dict[str, Any]):
        self.problem = problem


class APIServer:
    def __init__(
        self,
        state: GameState,
        publisher=None,
        camera=None,
        recorder=None,
        config: Optional[Dict[str, Any]] = None,
        static_dir: Optional[str | Path] = None,
        robot_info: Optional[Callable[[], Dict[str, Any]]] = None,
        on_estop: Optional[Callable[[], Any]] = None,
        on_quit: Optional[Callable[[], Any]] = None,
        on_config_change: Optional[Callable[[Dict[str, Any]], Any]] = None,
        best_move_fn: Optional[Callable[[], Dict[str, Any]]] = None,
        on_human_move: Optional[Callable[..., Dict[str, Any]]] = None,
        on_scan_board: Optional[Callable[[], Dict[str, Any]]] = None,
        on_apply_position: Optional[Callable[[str, str, str], Dict[str, Any]]] = None,
        on_resume_saved: Optional[Callable[[], Dict[str, Any]]] = None,
        verbose: bool = False,
    ):
        self.state = state
        self.publisher = publisher
        self.camera = camera
        self.recorder = recorder
        self.config = dict(config or {})
        self.static_dir = Path(static_dir) if static_dir else None
        self.robot_info = robot_info
        self.on_estop = on_estop
        self.on_quit = on_quit
        self.on_config_change = on_config_change
        self.best_move_fn = best_move_fn
        self.on_human_move = on_human_move
        self.on_scan_board = on_scan_board
        self.on_apply_position = on_apply_position
        self.on_resume_saved = on_resume_saved
        self.verbose = verbose

        self.started_at = time.time()
        self.stopping = False
        self.engine_ok = True
        self.server: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[threading.Thread] = None
        self.host = "0.0.0.0"
        self.port = 8000

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def start(self, host: Optional[str] = None, port: Optional[int] = None) -> "APIServer":
        server_cfg = self.config.get("server", {}) or {}
        self.host = host if host is not None else str(server_cfg.get("host", "0.0.0.0"))
        self.port = int(port if port is not None else server_cfg.get("port", 8000))

        api = self

        class Handler(_Handler):
            pass

        Handler.api = api
        self.server = ThreadingHTTPServer((self.host, self.port), Handler)
        self.server.daemon_threads = True
        self.server.allow_reuse_address = True
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, name="http-api", daemon=True)
        self.thread.start()
        print(f"[api] HTTP API listening on http://{self.host}:{self.port}")
        return self

    def stop(self) -> None:
        self.stopping = True
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=2.0)
        self.server = None
        self.thread = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    # ------------------------------------------------------------------
    # payload helpers
    # ------------------------------------------------------------------
    def uptime(self) -> int:
        return int(time.time() - self.started_at)

    def camera_info(self) -> Dict[str, Any]:
        if self.camera is not None:
            try:
                info = dict(self.camera.info())
            except Exception:
                info = {}
        else:
            info = {"state": "offline", "selected": None, "views": ["raw", "ai"]}
        info.setdefault("views", ["raw", "ai"])
        info["view"] = "raw"
        info["fps"] = int(self.publisher.fps("raw")) if self.publisher is not None else 0
        return info

    def robot_payload(self) -> Dict[str, Any]:
        if self.robot_info is not None:
            try:
                payload = dict(self.robot_info())
            except Exception as exc:
                payload = {"connected": False, "state": "error", "detail": str(exc)}
        else:
            mw = self.config.get("middleware", {}) or {}
            payload = {
                "connected": False,
                "ip": "192.168.58.2",
                "speed": 40,
                "state": "unknown",
                "middleware": {
                    "connected": False,
                    "address": f"{mw.get('host', '127.0.0.1')}:{mw.get('port', 8080)}",
                },
            }
        payload["dry_run"] = bool(self.state.dry_run or self.config.get("dry_run", False))
        return payload

    def status_payload(self) -> Dict[str, Any]:
        camera = self.camera_info()
        robot = self.robot_payload()
        camera_state = str(camera.get("state") or "offline")
        camera_ok = camera_state == "live"
        if (
            not camera_ok
            and camera_state != "paused"
            and self.publisher is not None
            and self.publisher.has_frame("raw")
        ):
            camera_ok = True
        return {
            "ok": True,
            "uptime_s": self.uptime(),
            "version": VERSION,
            "devices": {
                "camera": camera_ok,
                "engine": bool(self.engine_ok),
                "robot": bool(robot.get("connected")),
            },
            "camera": camera,
        }

    def config_payload(self) -> Dict[str, Any]:
        cam = self.config.get("camera", {}) or {}
        engine = self.config.get("engine", {}) or {}
        native = cam.get("native", {}) or {}
        ai = cam.get("ai", {}) or {}
        return {
            "difficulty": "hard",
            "hints": bool(self.state.hints),
            "dry_run": bool(self.state.dry_run or self.config.get("dry_run", False)),
            "think_time_ms": int(engine.get("think_ms", 2000)),
            "camera": {
                "backend": cam.get("backend", "auto"),
                "index_windows": int(cam.get("index_windows", 1)),
                "index_linux": int(cam.get("index_linux", 0)),
                "native": {
                    "width": int(native.get("width", 1920)),
                    "height": int(native.get("height", 1080)),
                },
                "ai": {
                    "width": int(ai.get("width", 640)),
                    "height": int(ai.get("height", 480)),
                },
                "fps": int(cam.get("fps", 30)),
                "fourcc": cam.get("fourcc", "MJPG"),
                "stream_width": int(cam.get("stream_width", 1280)),
            },
        }

    def apply_config_patch(self, body: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {"hints", "dry_run"}
        unknown = [key for key in body if key not in allowed]
        if unknown:
            raise _HTTPProblem(
                make_problem(
                    "INVALID_REQUEST",
                    f"Không thể sửa: {', '.join(unknown)}",
                    ["Chỉ sửa được hints và dry_run."],
                )
            )
        if "hints" in body:
            if not isinstance(body["hints"], bool):
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "hints phải là boolean"))
            self.state.hints = body["hints"]
        if "dry_run" in body:
            if not isinstance(body["dry_run"], bool):
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "dry_run phải là boolean"))
            self.state.dry_run = body["dry_run"]
        payload = self.config_payload()
        if self.on_config_change is not None:
            try:
                self.on_config_change({"hints": self.state.hints, "dry_run": self.state.dry_run})
            except Exception as exc:
                print(f"[api] config callback failed: {exc}")
        return payload

    # ------------------------------------------------------------------
    # MJPEG / snapshot
    # ------------------------------------------------------------------
    def _publish_warmup(self) -> None:
        """Immediately publish the camera's warmup frame so TTFF after open/switch is ~0ms."""
        if self.publisher is None or self.camera is None:
            return
        last_frame_fn = getattr(self.camera, "last_frame", None)
        publish_fn = getattr(self.publisher, "publish", None)
        if last_frame_fn is None or publish_fn is None:
            return
        frame = last_frame_fn()
        if frame is None:
            return
        try:
            import cv2  # optional in minimal test envs
            rotate = int((self.config.get("camera", {}) or {}).get("rotate", 180) or 0)
            if rotate == 180:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            elif rotate == 90:
                frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
            elif rotate == 270:
                frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        except Exception:
            pass
        try:
            publish_fn("raw", frame)
            publish_fn("ai", frame)
        except Exception:
            pass

    def mjpeg_stream(self, handler: BaseHTTPRequestHandler, view: str) -> None:
        if self.publisher is None:
            raise _HTTPProblem(make_problem("CAMERA_MISSING", "Chưa có nguồn hình"))
        try:
            handler.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass

        started = time.perf_counter()
        client_addr = getattr(handler, "client_address", ("?", 0))
        print(f"[stream] connected client={client_addr[0]}:{client_addr[1]} view={view}")

        handler.send_response(200)
        handler.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        handler.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        handler.send_header("Pragma", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("Access-Control-Allow-Origin", "*")
        handler.end_headers()

        wait_fn = getattr(self.publisher, "wait_for_jpeg", None)
        last_seq = 0
        last_bytes = b""
        frames_sent = 0
        first_sent_at: Optional[float] = None
        try:
            # Fast path: push already-buffered frame immediately if present.
            if wait_fn is not None:
                data, last_seq = wait_fn(view, 0, timeout=0.05)
                if data:
                    packet = (
                        b"--frame\r\nContent-Type: image/jpeg\r\n"
                        b"Content-Length: %d\r\n\r\n" % len(data)
                        + data
                        + b"\r\n"
                    )
                    handler.wfile.write(packet)
                    handler.wfile.flush()
                    last_bytes = data
                    frames_sent += 1
                    first_sent_at = time.perf_counter()
                    print(
                        f"[stream] first frame view={view} in "
                        f"{(first_sent_at - started) * 1000.0:.1f}ms ({len(data)} bytes)"
                    )

            while not self.stopping:
                if wait_fn is not None:
                    data, new_seq = wait_fn(view, last_seq, timeout=0.5)
                    if not data or new_seq == last_seq:
                        continue
                    last_seq = new_seq
                    if data is last_bytes:
                        continue
                    last_bytes = data
                else:
                    data = self.publisher.latest_jpeg(view)
                    if not data or data == last_bytes:
                        time.sleep(1.0 / 15.0)
                        continue
                    last_bytes = data

                packet = (
                    b"--frame\r\nContent-Type: image/jpeg\r\n"
                    b"Content-Length: %d\r\n\r\n" % len(data)
                    + data
                    + b"\r\n"
                )
                handler.wfile.write(packet)
                handler.wfile.flush()
                frames_sent += 1
                if first_sent_at is None:
                    first_sent_at = time.perf_counter()
                    print(
                        f"[stream] first frame view={view} in "
                        f"{(first_sent_at - started) * 1000.0:.1f}ms ({len(data)} bytes)"
                    )
                if wait_fn is None:
                    time.sleep(1.0 / 15.0)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        finally:
            elapsed = max(1e-6, time.perf_counter() - started)
            avg_fps = frames_sent / elapsed if frames_sent > 1 else 0.0
            print(
                f"[stream] disconnected view={view} frames={frames_sent} "
                f"duration={elapsed:.2f}s avg_fps={avg_fps:.1f}"
            )

    def snapshot(self, view: str) -> bytes:
        if self.publisher is None:
            raise _HTTPProblem(make_problem("CAMERA_MISSING", "Chưa có nguồn hình"))
        data = self.publisher.latest_jpeg(view)
        if not data:
            raise _HTTPProblem(make_problem("CAMERA_MISSING", "Chưa nhận được khung hình nào"))
        return data


class _Handler(BaseHTTPRequestHandler):
    api: APIServer = None  # type: ignore[assignment]
    protocol_version = "HTTP/1.1"

    # -- logging ---------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:
        if self.api is not None and self.api.verbose:
            super().log_message(fmt, *args)

    # -- HTTP verbs ------------------------------------------------------
    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_PATCH(self) -> None:
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    # -- dispatch --------------------------------------------------------
    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path == API_PREFIX or path.startswith(API_PREFIX + "/"):
                self._api(method, path, query)
            else:
                if method == "GET":
                    self._static(path)
                else:
                    raise _HTTPProblem(make_problem("NOT_FOUND", f"Không có route {method} {path}"))
        except _HTTPProblem as exc:
            self._send_problem(exc.problem)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as exc:
            print(f"[api] {method} {path} failed: {exc}")
            self._send_problem(make_problem("INTERNAL", str(exc)))

    def _api(self, method: str, path: str, query: Dict[str, List[str]]) -> None:
        api = self.api
        state = api.state

        # health / status
        if method == "GET" and path == f"{API_PREFIX}/health":
            return self._json(200, {"status": "ok", "uptime_s": api.uptime()})
        if method == "GET" and path == f"{API_PREFIX}/status":
            return self._json(200, api.status_payload())

        # games
        if method == "GET" and path == f"{API_PREFIX}/games/current":
            hints = query.get("hints", ["0"])[0] in {"1", "true", "yes"}
            return self._json(200, state.snapshot(hints=hints or state.hints))
        if method == "GET" and path == f"{API_PREFIX}/games/current/best-move":
            if api.best_move_fn is None:
                return self._json(200, {"ok": False, "uci": None, "from": None, "to": None, "san": None})
            try:
                res = api.best_move_fn()
            except Exception as exc:
                raise _HTTPProblem(make_problem("ENGINE_FAILED", str(exc)))
            return self._json(200, res)
        if method == "GET" and path == f"{API_PREFIX}/games/current/legal-moves":
            moves = state._legal_moves(state.fen) if state.phase in {"READY", "HUMAN_TURN"} else []
            return self._json(200, {"ok": True, "fen": state.fen, "moves": moves})
        if method == "POST" and path == f"{API_PREFIX}/games/current/move":
            body = self._read_json(required=True)
            from_sq = str((body or {}).get("from") or "").strip().lower()
            to_sq = str((body or {}).get("to") or "").strip().lower()
            uci_raw = str((body or {}).get("uci") or "").strip().lower()
            if (not from_sq or not to_sq) and len(uci_raw) >= 4:
                from_sq, to_sq = uci_raw[:2], uci_raw[2:4]
            if len(from_sq) != 2 or len(to_sq) != 2:
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "Thiếu ô đi/đến hợp lệ ('from', 'to')"))
            promo_raw = (body or {}).get("promotion")
            if promo_raw is None:
                promotion: Optional[str] = None
            elif isinstance(promo_raw, str):
                promotion = promo_raw.strip().lower() or None
            else:
                raise _HTTPProblem(
                    make_problem("INVALID_REQUEST", "Trường 'promotion' phải là chuỗi ('q', 'r', 'b', 'n')")
                )
            if promotion is None and len(uci_raw) >= 5:
                promotion = uci_raw[4:]
            if promotion is not None and promotion not in VALID_PROMOTIONS:
                raise _HTTPProblem(
                    make_problem(
                        "INVALID_REQUEST",
                        f"Quân phong cấp không hợp lệ: {promotion!r} (chỉ nhận q, r, b, n)",
                    )
                )
            if api.on_human_move is None:
                raise _HTTPProblem(make_problem("ILLEGAL_STATE", "Tính năng đi quân qua UI chưa sẵn sàng"))
            res = _call_human_move(api.on_human_move, from_sq, to_sq, promotion)
            if not res.get("ok"):
                return self._send_problem(res["error"])
            return self._json(res.get("status", 202), res)
        if method == "POST" and path == f"{API_PREFIX}/games/scan":
            self._read_json(required=False)
            if api.on_scan_board is None:
                raise _HTTPProblem(make_problem("ILLEGAL_STATE", "Chức năng quét thế cờ chưa sẵn sàng"))
            res = api.on_scan_board()
            if not res.get("ok"):
                return self._send_problem(res["error"])
            return self._json(200, res)
        if method == "POST" and path == f"{API_PREFIX}/games/current/position":
            body = self._read_json(required=True)
            fen_str = str((body or {}).get("fen") or "").strip()
            turn = str((body or {}).get("turn") or "human").strip().lower()
            mode = str((body or {}).get("mode") or "new").strip().lower()
            if not fen_str:
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "Thiếu chuỗi 'fen'"))
            if api.on_apply_position is None:
                raise _HTTPProblem(make_problem("ILLEGAL_STATE", "Chức năng nạp thế cờ chưa sẵn sàng"))
            res = api.on_apply_position(fen_str, turn, mode)
            if not res.get("ok"):
                return self._send_problem(res["error"])
            return self._json(res.get("status", 200), res)
        if method == "POST" and path == f"{API_PREFIX}/games/resume-saved":
            self._read_json(required=False)
            if api.on_resume_saved is None:
                raise _HTTPProblem(make_problem("ILLEGAL_STATE", "Chức năng khôi phục ván chưa sẵn sàng"))
            res = api.on_resume_saved()
            if not res.get("ok"):
                return self._send_problem(res["error"])
            return self._json(res.get("status", 200), res)
        if method == "POST" and path == f"{API_PREFIX}/games":
            self._read_json(required=False)
            res = state.start_game()
            if not res.get("ok"):
                return self._send_problem(res["error"])
            return self._json(
                201,
                {"id": res["id"], "phase": res["phase"], "_links": {"self": {"href": f"{API_PREFIX}/games/{res['id']}"}}},
                extra={"Location": f"{API_PREFIX}/games/{res['id']}"},
            )
        if method == "DELETE" and path == f"{API_PREFIX}/games/current":
            state.apply_intent("home")
            return self._empty(204)
        if method == "POST" and path == f"{API_PREFIX}/games/current/actions":
            body = self._read_json(required=True)
            action = body.get("action") if isinstance(body, dict) else None
            if not action:
                raise _HTTPProblem(make_problem("INVALID_ACTION", "Thiếu trường 'action'"))
            res = state.apply_intent(str(action))
            if not res.get("ok"):
                return self._send_problem(res["error"])
            payload = {
                "ok": True,
                "phase": res.get("phase"),
                "_links": {"self": {"href": f"{API_PREFIX}/games/current"}},
            }
            if res.get("id"):
                payload["id"] = res["id"]
            status = res.get("status", 200)
            status = status if status in {200, 201, 202} else 200
            if action.lower() == "quit" and api.on_quit is not None:
                threading.Timer(0.25, api.on_quit).start()
            return self._json(status, payload)

        if method == "GET" and path.startswith(f"{API_PREFIX}/games/"):
            game_id = path[len(f"{API_PREFIX}/games/"):]
            if game_id == state.game_id:
                return self._json(200, state.snapshot(hints=state.hints))
            raise _HTTPProblem(make_problem("GAME_NOT_FOUND", f"Không có ván {game_id}"))

        # camera
        if method == "GET" and path == f"{API_PREFIX}/cameras":
            if api.camera is None:
                raise _HTTPProblem(make_problem("CAMERA_MISSING", "Chưa cấu hình camera"))
            refresh = (query.get("refresh", ["0"])[0] or "").lower() in {"1", "true", "yes"}
            cameras = list(api.camera.list_cameras(refresh=refresh))
            return self._json(
                200,
                {
                    "cameras": cameras,
                    "selected": api.camera.current_id,
                    "state": api.camera_info().get("state"),
                    "probing": bool(getattr(api.camera, "probing", False)),
                    "_links": {"current": {"href": f"{API_PREFIX}/cameras/current"}},
                },
            )
        if method == "GET" and path == f"{API_PREFIX}/cameras/current":
            if api.camera is None:
                raise _HTTPProblem(make_problem("CAMERA_MISSING", "Chưa cấu hình camera"))
            info = api.camera_info()
            info.update({"id": api.camera.current_id, "name": f"Camera {api.camera.current_id}", "available": True})
            return self._json(200, info)
        if method == "PUT" and path == f"{API_PREFIX}/cameras/current":
            body = self._read_json(required=True)
            if not isinstance(body, dict) or "id" not in body:
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "Thiếu trường 'id'"))
            try:
                camera_id = int(body["id"])
            except (TypeError, ValueError):
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "id phải là số nguyên"))
            if camera_id < 0:
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "id phải >= 0"))
            if api.camera is None:
                raise _HTTPProblem(make_problem("CAMERA_MISSING", "Chưa cấu hình camera"))
            if not state.camera_switch_allowed():
                raise _HTTPProblem(
                    make_problem(
                        "ILLEGAL_STATE",
                        "Không đổi camera khi đang chơi",
                        ["Kết thúc ván hoặc về Home trước.", "Đổi camera sẽ phải hiệu chuẩn lại."],
                    )
                )
            # Check only already-known cached entries so we never launch a
            # background probe that races with CameraManager.switch().
            cached_fn = getattr(api.camera, "cached_cameras", None)
            known_list = cached_fn() if cached_fn is not None else api.camera.list_cameras()
            known = {item["id"]: item for item in known_list}
            entry = known.get(camera_id)
            if entry is not None and entry.get("available") is False:
                raise _HTTPProblem(
                    make_problem(
                        "CAMERA_UNAVAILABLE",
                        f"Camera id {camera_id} không khả dụng",
                        ["Chọn camera khác hoặc kiểm tra cáp USB."],
                    )
                )
            t0 = time.perf_counter()
            if not api.camera.switch(camera_id):
                raise _HTTPProblem(make_problem("CAMERA_UNAVAILABLE", f"Không mở được camera {camera_id}"))
            if api.publisher is not None and hasattr(api.publisher, "clear"):
                api.publisher.clear()
            api._publish_warmup()
            # Remember the choice so the next start uses the right camera.
            persist_camera_index(api.config, camera_id)
            if state.phase != "MENU":
                state.apply_intent("recalibrate")
            cam_info = api.camera_info()
            print(
                f"[connect] PUT /cameras/current -> id={api.camera.current_id} "
                f"in {(time.perf_counter() - t0) * 1000.0:.1f}ms state={cam_info.get('state')}"
            )
            return self._json(
                202,
                {
                    "ok": True,
                    "selected": api.camera.current_id,
                    "phase": state.phase,
                    "camera": cam_info,
                    "_links": {"current": {"href": f"{API_PREFIX}/cameras/current"}},
                },
            )
        if method == "POST" and path == f"{API_PREFIX}/cameras/current/actions":
            if api.camera is None:
                raise _HTTPProblem(make_problem("CAMERA_MISSING", "Chưa cấu hình camera"))
            body = self._read_json(required=True)
            action = str((body or {}).get("action") or "").strip().lower()
            if action not in {"open", "close", "resume", "pause"}:
                raise _HTTPProblem(
                    make_problem("INVALID_ACTION", f"Hành động camera không hợp lệ: {action!r}")
                )
            if not state.camera_control_allowed():
                raise _HTTPProblem(
                    make_problem(
                        "ILLEGAL_STATE",
                        "Không bật/tắt camera khi đang chơi",
                        ["Kết thúc ván hoặc về Home trước."],
                    )
                )
            t0 = time.perf_counter()
            if action in {"open", "resume"}:
                try:
                    api.camera.open()
                except Exception as exc:
                    raise _HTTPProblem(make_problem("CAMERA_UNAVAILABLE", str(exc)))
                api._publish_warmup()
            else:
                api.camera.close()
                if api.publisher is not None and hasattr(api.publisher, "clear"):
                    api.publisher.clear()
            info = api.camera_info()
            print(
                f"[connect] POST /cameras/current/actions action={action} "
                f"in {(time.perf_counter() - t0) * 1000.0:.1f}ms state={info.get('state')}"
            )
            return self._json(
                200,
                {
                    "ok": True,
                    **info,
                    "_links": {"current": {"href": f"{API_PREFIX}/cameras/current"}},
                },
            )
        if method == "GET" and path == f"{API_PREFIX}/cameras/current/stream":
            view = self._view(query)
            return api.mjpeg_stream(self, view)
        if method == "GET" and path == f"{API_PREFIX}/cameras/current/snapshot":
            view = self._view(query)
            data = api.snapshot(view)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)
            return

        # robot
        if method == "GET" and path == f"{API_PREFIX}/robot":
            return self._json(200, api.robot_payload())
        if method == "POST" and path == f"{API_PREFIX}/robot/estop":
            state.apply_intent("estop")
            if api.on_estop is not None:
                try:
                    api.on_estop()
                except Exception as exc:
                    print(f"[api] estop callback failed: {exc}")
            return self._json(
                202,
                {"ok": True, "phase": state.phase, "_links": {"robot": {"href": f"{API_PREFIX}/robot"}}},
            )

        # config
        if method == "GET" and path == f"{API_PREFIX}/config":
            return self._json(200, api.config_payload())
        if method == "PATCH" and path == f"{API_PREFIX}/config":
            body = self._read_json(required=True)
            if not isinstance(body, dict):
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "Body phải là JSON object"))
            return self._json(200, api.apply_config_patch(body))

        # recordings
        if method == "GET" and path == f"{API_PREFIX}/recordings/current":
            if api.recorder is None:
                raise _HTTPProblem(make_problem("RECORDER_UNAVAILABLE", "Chưa cấu hình ghi hình"))
            return self._json(200, api.recorder.status())
        if method == "POST" and path == f"{API_PREFIX}/recordings":
            if api.recorder is None:
                raise _HTTPProblem(make_problem("RECORDER_UNAVAILABLE", "Chưa cấu hình ghi hình"))
            if api.recorder.recording:
                raise _HTTPProblem(make_problem("ILLEGAL_STATE", "Đang ghi hình rồi"))
            body = self._read_json(required=False)
            body = body if isinstance(body, dict) else {}
            try:
                out = api.recorder.start(
                    output_dir=body.get("output_dir"),
                    width=body.get("width"),
                    height=body.get("height"),
                    fps=body.get("fps"),
                    codec=body.get("codec"),
                )
            except Exception as exc:
                raise _HTTPProblem(make_problem("INTERNAL", str(exc)))
            return self._json(
                201,
                {"recording": True, "output_dir": out, "_links": {"self": {"href": f"{API_PREFIX}/recordings/current"}}},
            )
        if method == "DELETE" and path == f"{API_PREFIX}/recordings/current":
            if api.recorder is None:
                raise _HTTPProblem(make_problem("RECORDER_UNAVAILABLE", "Chưa cấu hình ghi hình"))
            if not api.recorder.recording:
                raise _HTTPProblem(make_problem("NOT_RECORDING", "Chưa bật ghi hình"))
            path_out = api.recorder.stop()
            return self._json(200, {"recording": False, "video": path_out})

        raise _HTTPProblem(make_problem("NOT_FOUND", f"Không có route {method} {path}"))

    # -- request helpers -------------------------------------------------
    def _read_json(self, required: bool = True) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            if required:
                raise _HTTPProblem(make_problem("INVALID_REQUEST", "Thiếu JSON body"))
            return {}
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            raise _HTTPProblem(make_problem("INVALID_REQUEST", "JSON không hợp lệ"))
        if required and not isinstance(body, dict):
            raise _HTTPProblem(make_problem("INVALID_REQUEST", "Body phải là JSON object"))
        return body if isinstance(body, dict) else {}

    def _view(self, query: Dict[str, List[str]]) -> str:
        view = (query.get("view", ["raw"])[0] or "raw").lower()
        if view not in {"raw", "ai"}:
            raise _HTTPProblem(make_problem("INVALID_REQUEST", "view phải là raw hoặc ai"))
        return view

    # -- responses -------------------------------------------------------
    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")

    def _json(self, status: int, payload: Any, extra: Optional[Dict[str, str]] = None) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._cors_headers()
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def _empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self._cors_headers()
        self.end_headers()

    def _send_problem(self, problem: Dict[str, Any]) -> None:
        status = int(problem.get("status", 500))
        raw = json.dumps(problem, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/problem+json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(raw)

    # -- static files ----------------------------------------------------
    def _static(self, path: str) -> None:
        static_dir = self.api.static_dir
        if static_dir is None:
            raise _HTTPProblem(make_problem("NOT_FOUND", "Static UI chưa được cấu hình"))
        rel = unquote(path.lstrip("/")) or "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        target = (static_dir / rel).resolve()
        try:
            target.relative_to(static_dir.resolve())
        except ValueError:
            raise _HTTPProblem(make_problem("NOT_FOUND", "Đường dẫn không hợp lệ"))
        if not target.is_file():
            raise _HTTPProblem(make_problem("NOT_FOUND", f"Không thấy {rel}"))
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in {"application/javascript", "application/json"}:
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(data)
