import unittest

try:
    from vision.fen import FEN

    FEN_AVAILABLE = True
except Exception as exc:  # pragma: no cover - only without ultralytics
    FEN_AVAILABLE = False
    FEN_ERROR = str(exc)


class FakeState:
    def __init__(self):
        self.calls = []

    def on_human_move(self, fen, uci=None, san=None):
        self.calls.append(("human", fen, uci))

    def on_robot_move_confirmed(self, fen, uci=None, san=None):
        self.calls.append(("robot", fen, uci))

    def on_robot_move_sent(self, move):
        self.calls.append(("sent", move))

    def set_game_over_from_board(self, board):
        self.calls.append(("game_over", board.is_game_over()))

    def set_error(self, code, detail="", hints=None):
        self.calls.append(("error", code))


@unittest.skipUnless(FEN_AVAILABLE, "ultralytics/fen.py not importable")
class FenSyncTests(unittest.TestCase):
    def test_current_fen_corrects_side(self):
        fen = FEN(1)
        self.assertEqual(fen.side, "b")
        self.assertEqual(fen.currentFen().split()[1], "b")
        fen.side = "w"
        self.assertEqual(fen.currentFen().split()[1], "w")
        # placement is untouched
        self.assertEqual(fen.currentFen().split()[0], fen.FEN_last.split()[0])

    def test_get_move_uci_quiet_move(self):
        fen = FEN(1)
        fen.change = {0: [], 1: [("e2", "P", "P", "e4", "P", "P")], 2: []}
        self.assertEqual(fen.getMoveUci(), "e2e4")

    def test_get_move_uci_capture(self):
        fen = FEN(1)
        fen.change = {0: [], 1: [], 2: [("d1", "Q", "Q", "d8", "q", "q")]}
        self.assertEqual(fen.getMoveUci(), "d1d8")

    def test_get_move_uci_prefers_king_for_castle(self):
        fen = FEN(1)
        fen.change = {
            0: [],
            1: [
                ("e1", "K", "K", "g1", "K", "K"),
                ("h1", "R", "R", "f1", "R", "R"),
            ],
            2: [],
        }
        self.assertEqual(fen.getMoveUci(), "e1g1")

    def test_get_move_uci_empty(self):
        fen = FEN(1)
        fen.change = {0: [], 1: [], 2: []}
        self.assertIsNone(fen.getMoveUci())

    def test_sync_state_human_move(self):
        fen = FEN(1)
        fake = FakeState()
        fen.state = fake
        fen.FEN_last = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
        fen.side = "w"
        fen.change = {0: [], 1: [("e2", "P", "P", "e4", "P", "P")], 2: []}

        payload = {"move": {"type": "move", "from": "e2", "to": "e4", "notation": "e4"}}
        fen._sync_state(payload, game_over=False)

        self.assertEqual(fake.calls[0][0], "human")
        self.assertEqual(fake.calls[0][2], "e2e4")
        self.assertEqual(fake.calls[0][1].split()[1], "w")
        self.assertEqual(fake.calls[1][0], "sent")

    def test_sync_state_robot_confirmed(self):
        fen = FEN(1)
        fake = FakeState()
        fen.state = fake
        fen.FEN_last = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2"
        fen.side = "b"
        fen.change = {0: [], 1: [("e7", "p", "p", "e5", "p", "p")], 2: []}

        fen._sync_state({"fen_str": fen.FEN_last}, game_over=False)
        self.assertEqual(fake.calls[0][0], "robot")
        self.assertEqual(fake.calls[0][2], "e7e5")

    def test_sync_state_engine_failure(self):
        fen = FEN(1)
        fake = FakeState()
        fen.state = fake
        fen._sync_state({}, game_over=False, engine_failed=True)
        self.assertEqual(fake.calls[0], ("error", "ENGINE_FAILED"))

    def test_sync_state_without_hook_is_noop(self):
        fen = FEN(1)
        fen.state = None
        fen._sync_state({}, game_over=False)  # must not raise

    def test_sync_state_flags_game_over(self):
        import chess

        fen = FEN(1)
        fake = FakeState()
        fen.state = fake
        fen.FEN_last = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
        fen.side = "w"
        fen.change = {0: [], 1: [("h4", "q", "q", "h4", "q", "q")], 2: []}
        fen._sync_state({"fen_str": fen.FEN_last}, game_over=True)
        self.assertEqual(fake.calls[0][0], "human")
        self.assertEqual(fake.calls[1], ("game_over", True))

    def test_initial_fen_preserves_castling_rights(self):
        fen = FEN(1)
        self.assertEqual(fen.FEN_last.split()[2], "KQkq")

    def test_human_kingside_castling_accepted_not_split(self):
        import asyncio

        fen = FEN(1)
        # Exact board position from production log before White castles O-O
        fen.FEN_last = "r3k2r/1pq1bpp1/p3p3/4P1Pp/bP1QpP1P/P3B3/2PRB3/4K2R w Kkq - 1 25"
        fen.side = "b"
        detected = "r3k2r/1pq1bpp1/p3p3/4P1Pp/bP1QpP1P/P3B3/2PRB3/5RK1 b - - 0 1"

        class DummyStockfish:
            def __init__(self):
                self.seen_root_moves = None

            def analyse(self, board, limit, root_moves=None):
                self.seen_root_moves = root_moves
                mv = next(iter(root_moves or board.legal_moves))
                return {"pv": [mv]}

        sf = DummyStockfish()
        asyncio.run(fen.updateFEN(detected, sf, None))
        # Both King (g1) and Rook (f1) must move together, and White loses K right
        self.assertEqual(
            fen.FEN_last.split()[0],
            "r3k2r/1pq1bpp1/p3p3/4P1Pp/bP1QpP1P/P3B3/2PRB3/5RK1",
        )
        self.assertEqual(fen.FEN_last.split()[1], "b")
        self.assertEqual(fen.FEN_last.split()[2], "kq")
        # Default allow_castle=False must filter out Black castling from Stockfish
        self.assertIsNotNone(sf.seen_root_moves)
        self.assertTrue(all(m.uci() not in ("e8g8", "e8c8") for m in sf.seen_root_moves))

    def test_illegal_castling_rejected_whole_not_rook_only(self):
        fen = FEN(1)
        # White already lost castling rights ('kq' only)
        fen.FEN_last = "r3k2r/1pq1bpp1/p3p3/4P1Pp/bP1QpP1P/P3B3/2PRB3/4K2R w kq - 1 25"
        fen.side = "b"
        detected = "r3k2r/1pq1bpp1/p3p3/4P1Pp/bP1QpP1P/P3B3/2PRB3/5RK1 b - - 0 1"
        fen_out, ok = fen.checkFEN(detected)
        self.assertFalse(ok)
        self.assertEqual(fen_out, fen.FEN_last)
        self.assertEqual(fen.change, {0: [], 1: [], 2: []})

    def test_misclassified_pawn_move_a7a6_with_missing_g2(self):
        # Exact scenario from production log lines 2735-2885:
        # Black pawn a7 -> a6 misclassified as 'n' on a6, while g2 white pawn is missing.
        fen = FEN(1)
        fen.FEN_last = "r1bqk2r/pp2bppp/2nppn2/8/2BNP3/P1N1B3/1PP2PPP/R2QK2R b KQkq - 0 10"
        fen.side = "w"
        detected = "r1bqk2r/1n2bppp/n1nppn2/8/2BNP3/P1N1B3/1PP2P1P/R2QK2R w - - 0 1"
        fen_out, ok = fen.checkFEN(detected)
        self.assertTrue(ok)
        self.assertEqual(fen.getMoveUci(), "a7a6")
        # a6 must be corrected to 'p' and missing g2 must be restored to 'P'
        self.assertEqual(
            fen_out.split()[0],
            "r1bqk2r/1p2bppp/p1nppn2/8/2BNP3/P1N1B3/1PP2PPP/R2QK2R",
        )

    def test_missing_piece_earlier_alphabetically_does_not_steal_destination(self):
        # Exact scenario from production log line 815:
        # Missing a7 ('p') + missing g2 ('P') + phantom c4 ('P') while real move is c7c5.
        fen = FEN(1)
        fen.FEN_last = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
        fen.side = "w"
        detected = "rnbqkbnr/1p1ppppp/8/2p5/2P1P3/8/PPPP1P1P/RNBQKBNR w - - 0 1"
        fen_out, ok = fen.checkFEN(detected)
        self.assertTrue(ok)
        self.assertEqual(fen.getMoveUci(), "c7c5")
        self.assertEqual(
            fen_out.split()[0],
            "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR",
        )

    def test_hand_occlusion_with_many_missing_pieces_rejected(self):
        # Exact scenario from log line 465: hand covering f2,g1,g2,h2 (4 missing)
        # while Queen passes through d3 -> must be rejected as occluded!
        fen = FEN(1)
        fen.FEN_last = "r7/p2pq1k1/1p3bp1/1Bp1Bp1p/3Pb3/2Q5/PPP2PPP/4R1K1 w - - 0 30"
        fen.side = "b"
        detected = "r7/p2pq1k1/1p3bp1/1Bp1Bp1p/3Pb3/3R4/PPP5/4R3 b - - 0 1"
        fen_out, ok = fen.checkFEN(detected)
        self.assertFalse(ok)
        self.assertEqual(fen_out, fen.FEN_last)

    def test_human_move_requires_consecutive_stable_frames(self):
        import asyncio

        fen = FEN(1)
        fen.human_confirm_frames = 2
        fen.FEN_last = "r7/p2pq1k1/1p3bp1/1Bp1Bp1p/3Pb3/2Q5/PPP2PPP/4R1K1 w - - 0 30"
        fen.side = "b"

        class DummyStockfish:
            def analyse(self, board, limit, root_moves=None):
                mv = next(iter(root_moves or board.legal_moves))
                return {"pv": [mv]}

        sf = DummyStockfish()
        # Frame 1: transient c3 -> d3 while sliding Queen
        transient_d3 = "r7/p2pq1k1/1p3bp1/1Bp1Bp1p/3Pb3/3Q4/PPP2PPP/4R1K1 b - - 0 1"
        asyncio.run(fen.updateFEN(transient_d3, sf, None))
        self.assertTrue(fen.hasPendingMove())
        self.assertIn("2Q5", fen.FEN_last)  # NOT committed yet!

        # Frame 2: Queen actually lands on e3 -> resets counter to 1/2
        land_e3 = "r7/p2pq1k1/1p3bp1/1Bp1Bp1p/3Pb3/4Q3/PPP2PPP/4R1K1 b - - 0 1"
        asyncio.run(fen.updateFEN(land_e3, sf, None))
        self.assertTrue(fen.hasPendingMove())
        self.assertIn("2Q5", fen.FEN_last)  # Still waiting for 2nd stable frame

        # Frame 3: Stable on e3 (2/2) -> commits c3e3!
        asyncio.run(fen.updateFEN(land_e3, sf, None))
        self.assertFalse(fen.hasPendingMove())
        self.assertIn("4Q3", fen.FEN_last)

    def test_pawn_promotion_d7d8q_detected_and_committed(self):
        import asyncio

        # Exact endgame position from production log line 899
        fen = FEN(1)
        fen.FEN_last = "6k1/3P1R2/4K3/6B1/8/3r1P2/8/8 w - - 0 50"
        fen.side = "b"
        detected = "3Q2k1/5R2/4K3/6B1/8/3r1P2/8/8 b - - 0 1"

        class DummyStockfish:
            def analyse(self, board, limit, root_moves=None):
                mv = next(iter(root_moves or board.legal_moves))
                return {"pv": [mv]}

        sf = DummyStockfish()
        asyncio.run(fen.updateFEN(detected, sf, None))
        self.assertEqual(fen.getMoveUci(), "d7d8q")
        self.assertEqual(
            fen.FEN_last.split()[0],
            "3Q2k1/5R2/4K3/6B1/8/3r1P2/8/8",
        )

    def test_load_position_and_infer_castling(self):
        from vision.fen import infer_castling_rights

        self.assertEqual(infer_castling_rights("r3k2r/8/8/8/8/8/8/4K2R"), "Kkq")
        self.assertEqual(infer_castling_rights("6k1/3P1R2/4K3/6B1/8/3r1P2/8/8"), "-")

        fen = FEN(1)
        fen.load_position("6k1/3P1R2/4K3/6B1/8/3r1P2/8/8 b - - 0 50")
        self.assertEqual(fen.side, "w")  # next side after Black moves
        self.assertEqual(fen.FEN_last.split()[1], "b")


if __name__ == "__main__":
    unittest.main()
