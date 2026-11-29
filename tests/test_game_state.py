import unittest

from game.state import GameState, make_problem

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
AFTER_E4_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2"
MATE = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"


class GameStateTests(unittest.TestCase):
    def setUp(self):
        self.state = GameState()

    def _ready(self):
        self.state.start_game()
        self.state.mark_calibrated()

    def test_initial_snapshot_schema(self):
        snap = self.state.snapshot()
        for key in (
            "schema",
            "id",
            "screen",
            "phase",
            "turn",
            "number",
            "difficulty",
            "players",
            "fen",
            "last_move",
            "moves",
            "captured",
            "legal",
            "check",
            "pending",
            "result",
            "error",
            "estop",
            "last_result",
            "_links",
        ):
            self.assertIn(key, snap)
        self.assertEqual(snap["phase"], "MENU")
        self.assertEqual(snap["screen"], "home")
        self.assertEqual(snap["difficulty"], "hard")
        self.assertEqual(snap["players"]["robot"], "FR5")
        self.assertIsNone(snap["legal"])  # hints off by default

    def test_start_game_enters_calibration(self):
        res = self.state.start_game()
        self.assertTrue(res["ok"])
        self.assertEqual(res["id"], "game-00001")
        self.assertEqual(self.state.phase, "CALIBRATING")
        self.assertEqual(self.state.screen, "calibrating")
        self.assertEqual(self.state.fen, START)

    def test_start_game_twice_is_conflict(self):
        self.state.start_game()
        res = self.state.start_game()
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], 409)
        self.assertEqual(res["error"]["code"], "ILLEGAL_STATE")

    def test_mark_calibrated_then_human_turn(self):
        self._ready()
        self.assertEqual(self.state.phase, "READY")
        self.assertEqual(self.state.turn, "human")
        self.state.begin_human_turn()
        self.assertEqual(self.state.phase, "HUMAN_TURN")

    def test_human_move_moves_to_robot_thinking(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        snap = self.state.snapshot()
        self.assertEqual(snap["phase"], "ROBOT_THINKING")
        self.assertEqual(snap["turn"], "robot")
        self.assertEqual(snap["last_move"], {"from": "e2", "to": "e4", "san": "e4"})
        self.assertEqual(snap["moves"], ["e4"])

    def test_full_turn_round_trip(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        self.state.on_robot_move_sent(
            {"from": "e7", "to": "e5", "notation": "e5", "type": "move"}
        )
        self.assertEqual(self.state.phase, "ROBOT_MOVING")
        self.assertIsNotNone(self.state.pending)
        self.state.on_robot_progress(0.5)
        self.assertAlmostEqual(self.state.pending["progress"], 0.5)
        self.state.on_robot_done()
        # Vision has not confirmed yet: still ROBOT_MOVING with pending.
        self.assertEqual(self.state.phase, "ROBOT_MOVING")
        self.assertIsNotNone(self.state.pending)
        self.state.on_robot_move_confirmed(AFTER_E4_E5)
        self.assertEqual(self.state.phase, "HUMAN_TURN")
        self.assertIsNone(self.state.pending)
        self.assertEqual(self.state.moves, ["e4", "e5"])

    def test_pause_forbidden_while_robot_moving(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        self.state.on_robot_move_sent({"from": "e7", "to": "e5", "notation": "e5"})
        res = self.state.apply_intent("pause")
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], 409)

    def test_pause_and_resume(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        res = self.state.apply_intent("pause")
        self.assertTrue(res["ok"])
        self.assertEqual(self.state.phase, "PAUSED")
        res = self.state.apply_intent("resume")
        self.assertTrue(res["ok"])
        self.assertEqual(self.state.phase, "ROBOT_THINKING")

    def test_resign_while_robot_moving_forbidden(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        self.state.on_robot_move_sent({"from": "e7", "to": "e5", "notation": "e5"})
        res = self.state.apply_intent("resign")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "ILLEGAL_STATE")

    def test_resign_ends_game(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        res = self.state.apply_intent("resign")
        self.assertTrue(res["ok"])
        snap = self.state.snapshot()
        self.assertEqual(snap["phase"], "GAME_OVER")
        self.assertEqual(snap["result"]["winner"], "robot")
        self.assertTrue(snap["last_result"].startswith("Robot thắng"))

    def test_rematch_creates_new_game(self):
        self._ready()
        self.state.apply_intent("resign")
        old_id = self.state.game_id
        res = self.state.apply_intent("rematch")
        self.assertTrue(res["ok"])
        self.assertNotEqual(self.state.game_id, old_id)
        self.assertEqual(self.state.phase, "CALIBRATING")
        self.assertEqual(self.state.moves, [])

    def test_recalibrate_from_menu_starts_a_game(self):
        res = self.state.apply_intent("recalibrate")
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], 201)
        self.assertEqual(self.state.phase, "CALIBRATING")
        self.assertNotEqual(self.state.game_id, "game-00000")

    def test_recalibrate_during_game_keeps_board(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        game_id = self.state.game_id
        res = self.state.apply_intent("recalibrate")
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], 202)
        self.assertEqual(self.state.game_id, game_id)
        self.assertEqual(self.state.phase, "CALIBRATING")
        self.assertIsNone(self.state.pending)

    def test_home_keeps_last_result(self):
        self._ready()
        self.state.apply_intent("resign")
        self.state.apply_intent("home")
        snap = self.state.snapshot()
        self.assertEqual(snap["phase"], "MENU")
        self.assertTrue(snap["last_result"])

    def test_estop_pauses_and_resume_clears(self):
        self._ready()
        res = self.state.apply_intent("estop")
        self.assertEqual(res["status"], 202)
        self.assertEqual(self.state.phase, "PAUSED")
        self.assertTrue(self.state.estop)
        self.state.apply_intent("resume")
        self.assertFalse(self.state.estop)
        self.assertEqual(self.state.phase, "READY")

    def test_unknown_action(self):
        res = self.state.apply_intent("dance")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "INVALID_ACTION")

    def test_checkmate_ends_game(self):
        self._ready()
        self.state.fen = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
        self.state.on_robot_move_confirmed(MATE)
        self.assertEqual(self.state.phase, "GAME_OVER")
        self.assertEqual(self.state.result["winner"], "robot")
        self.assertEqual(self.state.result["reason"], "Chiếu hết")

    def test_set_game_over_from_board_ignores_unfinished(self):
        self._ready()
        import chess

        self.state.set_game_over_from_board(chess.Board(START))
        self.assertEqual(self.state.phase, "READY")

    def test_captured_pieces_from_fen(self):
        fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2"
        self.state.sync_from_fen(fen)
        self.assertEqual(self.state.captured, {"human": [], "robot": []})
        fen2 = "rnb1kbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2"
        self.state.sync_from_fen(fen2)
        self.assertEqual(self.state.captured["human"], ["q"])

    def test_hints_only_when_enabled(self):
        self._ready()
        self.assertIsNone(self.state.snapshot()["legal"])
        legal = self.state.snapshot(hints=True)["legal"]
        self.assertIn("e2e4", legal)

    def test_camera_switch_locked_during_game(self):
        self._ready()
        self.assertFalse(self.state.camera_switch_allowed())
        self.state.apply_intent("home")
        self.assertTrue(self.state.camera_switch_allowed())

    def test_camera_open_close_only_outside_game(self):
        self.assertTrue(self.state.camera_control_allowed())
        self.state.start_game()
        self.assertFalse(self.state.camera_control_allowed())
        self.state.apply_intent("home")
        self.assertTrue(self.state.camera_control_allowed())

    def test_pending_progress_reaches_snapshot(self):
        self._ready()
        self.state.on_human_move(AFTER_E4, uci="e2e4")
        self.state.on_robot_move_sent({"from": "e7", "to": "e5", "notation": "e5"})
        self.state.on_robot_progress(0.25)
        pending = self.state.snapshot()["pending"]
        self.assertEqual(pending["from"], "e7")
        self.assertAlmostEqual(pending["progress"], 0.25)

    def test_quit_request_flag(self):
        self._ready()
        self.state.apply_intent("quit")
        self.assertTrue(self.state.take_quit_request())
        self.assertFalse(self.state.take_quit_request())

    def test_problem_document(self):
        problem = make_problem("GAME_NOT_FOUND", "không có ván")
        self.assertEqual(problem["status"], 404)
        self.assertEqual(problem["code"], "GAME_NOT_FOUND")
        self.assertTrue(problem["type"].startswith("https://"))
        self.assertIsInstance(problem["hints"], list)

    def test_san_handles_flipped_turn_in_stored_fen(self):
        self._ready()
        # Simulate FEN.currentFen() storing 'b' turn after robot's move e7e5
        self.state.fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 2"
        self.state.on_human_move(
            "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 1 2",
            uci="g1f3",
        )
        self.assertEqual(self.state.moves, ["Nf3"])

    def test_legal_moves_uses_active_turn_even_if_fen_side_flipped(self):
        self._ready()
        # Even if FEN has 'b' side-to-move, during human turn hints must be White's moves
        self.state.fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 2"
        legal = self.state.snapshot(hints=True)["legal"]
        self.assertIn("g1f3", legal)
        self.assertNotIn("g8f6", legal)

    def test_custom_position_and_session_persistence(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            session_path = Path(tmp) / "last_session.json"
            gs = GameState(session_file=session_path)

            # Invalid position (missing black king) rejected
            bad = gs.apply_custom_position("8/8/8/8/8/8/8/4K3", turn="human")
            self.assertFalse(bad["ok"])

            # Valid mid-game position accepted & saved to disk
            good = gs.apply_custom_position(
                "6k1/3P1R2/4K3/6B1/8/3r1P2/8/8", turn="human"
            )
            self.assertTrue(good["ok"])
            self.assertEqual(gs.phase, "HUMAN_TURN")
            self.assertTrue(session_path.is_file())

            # Fresh GameState sees saved_session on Home
            gs2 = GameState(session_file=session_path)
            snap = gs2.snapshot()
            self.assertIsNotNone(snap["saved_session"])
            self.assertIn("6k1/3P1R2", snap["saved_session"]["fen"])


if __name__ == "__main__":
    unittest.main()
