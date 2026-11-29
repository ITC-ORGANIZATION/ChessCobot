import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from game.state import GameState
from api.http_api import APIServer


class FakeCamera:
    current_id = 0

    def __init__(self):
        self.paused = False
        self.opened = True

    def info(self):
        return {
            "state": "paused" if self.paused else ("live" if self.opened else "offline"),
            "paused": self.paused,
            "selected": 0,
            "name": "Logi Webcam C920e",
            "width": 1920,
            "height": 1080,
            "native": "1920x1080",
            "ai": "640x480",
            "views": ["raw", "ai"],
        }

    def open(self):
        self.paused = False
        self.opened = True
        return True

    def close(self):
        self.paused = True
        self.opened = False

    def list_cameras(self, max_index=None, refresh=False):
        return [
            {"id": 0, "name": "Logi Webcam C920e", "available": not self.paused, "width": 1920, "height": 1080, "fps": 30.0},
            {"id": 1, "name": "Integrated Camera", "available": True, "width": 1280, "height": 720, "fps": 30.0},
        ]

    def switch(self, index):
        if index == 0:
            self.paused = False
            self.opened = True
            return True
        return False


class FakePublisher:
    def has_frame(self, view="raw"):
        return True

    def fps(self, view="raw"):
        return 15

    def latest_jpeg(self, view="raw"):
        return b"\xff\xd8FAKE\xff\xd9"


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        static = Path(self.tmp.name)
        (static / "index.html").write_text("<html><body>kiosk</body></html>", encoding="utf-8")
        (static / "app.js").write_text("console.log(1)", encoding="utf-8")

        self.state = GameState()
        self.api = APIServer(
            state=self.state,
            publisher=FakePublisher(),
            camera=FakeCamera(),
            config={"server": {"host": "127.0.0.1", "port": 0}, "camera": {}, "engine": {}},
            static_dir=static,
        )
        self.api.start()

    def tearDown(self):
        self.api.stop()

    # -- helpers ---------------------------------------------------------
    def request(self, method, path, body=None):
        url = f"{self.api.url}{path}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read()
                return resp.status, dict(resp.headers), raw
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def json_of(self, method, path, body=None):
        status, headers, raw = self.request(method, path, body)
        return status, headers, json.loads(raw.decode("utf-8"))

    # -- tests -----------------------------------------------------------
    def test_health(self):
        status, _, payload = self.json_of("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")

    def test_status(self):
        status, _, payload = self.json_of("GET", "/api/v1/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["devices"]["camera"])
        self.assertEqual(payload["camera"]["views"], ["raw", "ai"])

    def test_current_game(self):
        status, _, payload = self.json_of("GET", "/api/v1/games/current")
        self.assertEqual(status, 200)
        self.assertEqual(payload["phase"], "MENU")
        self.assertEqual(payload["difficulty"], "hard")

    def test_create_game(self):
        status, headers, payload = self.json_of("POST", "/api/v1/games")
        self.assertEqual(status, 201)
        self.assertIn("Location", headers)
        self.assertEqual(payload["phase"], "CALIBRATING")
        self.assertTrue(payload["id"].startswith("game-"))

    def test_create_game_conflict_is_problem_json(self):
        self.json_of("POST", "/api/v1/games")
        status, headers, payload = self.json_of("POST", "/api/v1/games")
        self.assertEqual(status, 409)
        self.assertIn("application/problem+json", headers["Content-Type"])
        self.assertEqual(payload["code"], "ILLEGAL_STATE")
        self.assertEqual(payload["status"], 409)

    def test_actions_flow(self):
        self.json_of("POST", "/api/v1/games")
        status, _, payload = self.json_of(
            "POST", "/api/v1/games/current/actions", {"action": "pause"}
        )
        # CALIBRATING cannot be paused
        self.assertEqual(status, 409)
        self.assertEqual(payload["code"], "ILLEGAL_STATE")

    def test_action_missing_body(self):
        status, _, payload = self.json_of("POST", "/api/v1/games/current/actions", {})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "INVALID_ACTION")

    def test_action_unknown(self):
        status, _, payload = self.json_of(
            "POST", "/api/v1/games/current/actions", {"action": "dance"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "INVALID_ACTION")

    def test_estop_returns_202(self):
        status, _, payload = self.json_of("POST", "/api/v1/robot/estop")
        self.assertEqual(status, 202)
        self.assertEqual(self.state.estop, True)

    def test_delete_current_game(self):
        self.json_of("POST", "/api/v1/games")
        status, _, _ = self.request("DELETE", "/api/v1/games/current")
        self.assertEqual(status, 204)
        self.assertEqual(self.state.phase, "MENU")

    def test_unknown_game_404(self):
        status, headers, payload = self.json_of("GET", "/api/v1/games/game-99999")
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "GAME_NOT_FOUND")

    def test_cameras_list(self):
        status, _, payload = self.json_of("GET", "/api/v1/cameras")
        self.assertEqual(status, 200)
        self.assertEqual(payload["selected"], 0)
        self.assertEqual(len(payload["cameras"]), 2)
        self.assertEqual(payload["cameras"][0]["name"], "Logi Webcam C920e")
        self.assertEqual(payload["cameras"][0]["width"], 1920)

    def test_camera_pause_and_resume(self):
        status, _, payload = self.json_of(
            "POST", "/api/v1/cameras/current/actions", {"action": "close"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["paused"])
        status, _, payload = self.json_of(
            "POST", "/api/v1/cameras/current/actions", {"action": "open"}
        )
        self.assertEqual(status, 200)
        self.assertFalse(payload["paused"])

    def test_camera_control_blocked_during_game(self):
        self.json_of("POST", "/api/v1/games")
        status, _, payload = self.json_of(
            "POST", "/api/v1/cameras/current/actions", {"action": "close"}
        )
        self.assertEqual(status, 409)
        self.assertEqual(payload["code"], "ILLEGAL_STATE")

    def test_camera_control_invalid_action(self):
        status, _, payload = self.json_of(
            "POST", "/api/v1/cameras/current/actions", {"action": "explode"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "INVALID_ACTION")

    def test_camera_current(self):
        status, _, payload = self.json_of("GET", "/api/v1/cameras/current")
        self.assertEqual(status, 200)
        self.assertEqual(payload["id"], 0)
        self.assertEqual(payload["views"], ["raw", "ai"])

    def test_switch_camera_available(self):
        status, _, payload = self.json_of("PUT", "/api/v1/cameras/current", {"id": 0})
        self.assertEqual(status, 202)
        self.assertEqual(payload["selected"], 0)

    def test_switch_camera_works_while_list_is_still_empty(self):
        # The list is populated by a background probe; a switch must not be
        # rejected just because the cache is empty.
        self.api.camera.list_cameras = lambda **kwargs: []
        status, _, payload = self.json_of("PUT", "/api/v1/cameras/current", {"id": 0})
        self.assertEqual(status, 202)
        self.assertEqual(payload["selected"], 0)

    def test_switch_camera_unavailable(self):
        status, _, payload = self.json_of("PUT", "/api/v1/cameras/current", {"id": 9})
        self.assertEqual(status, 422)
        self.assertEqual(payload["code"], "CAMERA_UNAVAILABLE")

    def test_switch_camera_bad_body(self):
        status, _, payload = self.json_of("PUT", "/api/v1/cameras/current", {"id": "x"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "INVALID_REQUEST")

    def test_snapshot(self):
        status, headers, raw = self.request("GET", "/api/v1/cameras/current/snapshot")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/jpeg")
        self.assertTrue(raw.startswith(b"\xff\xd8"))

    def test_snapshot_bad_view(self):
        status, _, payload = self.json_of("GET", "/api/v1/cameras/current/snapshot?view=xray")
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "INVALID_REQUEST")

    def test_mjpeg_stream(self):
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=5)
        conn.request("GET", "/api/v1/cameras/current/stream?view=raw")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        self.assertIn("multipart/x-mixed-replace", resp.getheader("Content-Type"))
        chunk = resp.read(64)
        self.assertIn(b"--frame", chunk)
        conn.close()

    def test_robot_payload(self):
        status, _, payload = self.json_of("GET", "/api/v1/robot")
        self.assertEqual(status, 200)
        self.assertIn("middleware", payload)
        self.assertFalse(payload["connected"])

    def test_config_get(self):
        status, _, payload = self.json_of("GET", "/api/v1/config")
        self.assertEqual(status, 200)
        self.assertEqual(payload["difficulty"], "hard")
        self.assertFalse(payload["hints"])
        self.assertIn("camera", payload)

    def test_config_patch_hints(self):
        status, _, payload = self.json_of("PATCH", "/api/v1/config", {"hints": True})
        self.assertEqual(status, 200)
        self.assertTrue(payload["hints"])
        self.assertTrue(self.state.hints)

    def test_config_patch_unknown_key(self):
        status, _, payload = self.json_of("PATCH", "/api/v1/config", {"engine": "x"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "INVALID_REQUEST")

    def test_config_patch_bad_type(self):
        status, _, payload = self.json_of("PATCH", "/api/v1/config", {"hints": "yes"})
        self.assertEqual(status, 400)

    def test_static_index(self):
        status, headers, raw = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn(b"kiosk", raw)

    def test_static_js(self):
        status, headers, _ = self.request("GET", "/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])

    def test_static_traversal_blocked(self):
        status, _, payload = self.json_of("GET", "/%2e%2e/%2e%2e/etc/passwd")
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "NOT_FOUND")

    def test_unknown_api_route(self):
        status, headers, payload = self.json_of("GET", "/api/v1/nope")
        self.assertEqual(status, 404)
        self.assertIn("application/problem+json", headers["Content-Type"])

    def test_recordings_without_recorder(self):
        status, _, payload = self.json_of("GET", "/api/v1/recordings/current")
        self.assertEqual(status, 503)
        self.assertEqual(payload["code"], "RECORDER_UNAVAILABLE")

    def test_legal_moves_and_ui_human_move_endpoint(self):
        self.state.start_game()
        self.state.mark_calibrated()
        status, _, payload = self.json_of("GET", "/api/v1/games/current/legal-moves")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertIsInstance(payload["moves"], list)

        called = []

        def fake_move(f, t):
            called.append((f, t))
            return {"ok": True, "status": 202, "uci": f + t, "san": "e4"}

        self.api.on_human_move = fake_move
        status, _, res = self.json_of("POST", "/api/v1/games/current/move", {"from": "e2", "to": "e4"})
        self.assertEqual(status, 202)
        self.assertEqual(res["uci"], "e2e4")
        self.assertEqual(called, [("e2", "e4")])

        status, _, err = self.json_of("POST", "/api/v1/games/current/move", {"from": "", "to": "e4"})
        self.assertEqual(status, 400)
        self.assertEqual(err["code"], "INVALID_REQUEST")

    def test_ui_human_move_promotion_choices(self):
        import chess
        from main import resolve_human_ui_move

        promo_fen = "8/4P3/8/8/8/8/8/4K2k w - - 0 1"
        received = []

        def fake_promo_move(from_sq, to_sq, promotion=None):
            received.append((from_sq, to_sq, promotion))
            board = chess.Board(promo_fen)
            mv = resolve_human_ui_move(board, from_sq, to_sq, promotion=promotion)
            return {"ok": True, "status": 202, "uci": mv.uci(), "san": board.san(mv)}

        self.api.on_human_move = fake_promo_move

        # Explicit q/r/b/n (including uppercase to check case-insensitivity)
        for req_promo, expected_promo, expected_san in [
            ("n", "n", "e8=N"),
            ("R", "r", "e8=R"),
            ("b", "b", "e8=B"),
            ("Q", "q", "e8=Q"),
        ]:
            status, _, res = self.json_of(
                "POST",
                "/api/v1/games/current/move",
                {"from": "e7", "to": "e8", "promotion": req_promo},
            )
            self.assertEqual(status, 202)
            self.assertEqual(res["uci"], f"e7e8{expected_promo}")
            self.assertEqual(res["san"], expected_san)

        # Omitted or empty promotion defaults to Queen for pawn promotion
        for body in (
            {"from": "e7", "to": "e8"},
            {"from": "e7", "to": "e8", "promotion": ""},
        ):
            status, _, res = self.json_of("POST", "/api/v1/games/current/move", body)
            self.assertEqual(status, 202)
            self.assertEqual(res["uci"], "e7e8q")
            self.assertEqual(res["san"], "e8=Q")

        self.assertEqual(
            received,
            [
                ("e7", "e8", "n"),
                ("e7", "e8", "r"),
                ("e7", "e8", "b"),
                ("e7", "e8", "q"),
                ("e7", "e8", None),
                ("e7", "e8", None),
            ],
        )

        # Non-promotion move ignores promotion field cleanly
        normal_board = chess.Board()
        mv = resolve_human_ui_move(normal_board, "e2", "e4", promotion="q")
        self.assertEqual(mv.uci(), "e2e4")

    def test_ui_human_move_invalid_promotion_returns_400(self):
        called = []

        def fake_move(from_sq, to_sq, promotion=None):
            called.append((from_sq, to_sq, promotion))
            return {"ok": True, "status": 202, "uci": from_sq + to_sq}

        self.api.on_human_move = fake_move

        for body in (
            {"from": "e7", "to": "e8", "promotion": "k"},
            {"from": "e7", "to": "e8", "promotion": "p"},
            {"from": "e7", "to": "e8", "promotion": "queen"},
            {"from": "e7", "to": "e8", "promotion": 123},
            {"uci": "e7e8k"},
        ):
            status, headers, err = self.json_of("POST", "/api/v1/games/current/move", body)
            self.assertEqual(status, 400, f"Expected 400 for {body!r}, got {status}")
            self.assertIn("application/problem+json", headers["Content-Type"])
            self.assertEqual(err["code"], "INVALID_REQUEST")

        self.assertEqual(called, [])

    def test_scan_apply_position_and_resume_endpoints(self):
        self.api.on_scan_board = lambda: {
            "ok": True,
            "fen": "6k1/3P1R2/4K3/6B1/8/3r1P2/8/8 w - - 0 1",
            "frames": 7,
            "valid": True,
            "reason": "",
        }
        status, _, res = self.json_of("POST", "/api/v1/games/scan")
        self.assertEqual(status, 200)
        self.assertEqual(res["frames"], 7)

        self.api.on_apply_position = lambda fen, turn, mode: {
            "ok": True,
            "status": 200,
            "fen": fen,
            "turn": turn,
            "mode": mode,
        }
        status, _, res = self.json_of(
            "POST",
            "/api/v1/games/current/position",
            {"fen": "6k1/3P1R2/4K3/6B1/8/3r1P2/8/8 w - - 0 1", "turn": "human", "mode": "new"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["mode"], "new")

        self.api.on_resume_saved = lambda: {"ok": True, "status": 200, "phase": "HUMAN_TURN"}
        status, _, res = self.json_of("POST", "/api/v1/games/resume-saved")
        self.assertEqual(status, 200)
        self.assertEqual(res["phase"], "HUMAN_TURN")


if __name__ == "__main__":
    unittest.main()
