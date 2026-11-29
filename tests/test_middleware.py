import asyncio
import importlib.util
import json
import unittest
from pathlib import Path

MIDDLEWARE_PATH = (
    Path(__file__).resolve().parents[1]
    / "middleware"
    / "robot_middleware.py"
)


def load_middleware():
    spec = importlib.util.spec_from_file_location("chess_middleware_under_test", MIDDLEWARE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(MIDDLEWARE_PATH.exists(), "middleware file not found")
class MiddlewareUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mw = load_middleware()

    def setUp(self):
        self.mw.set_dry_run(True)
        self.mw.set_allow_castle(False)

    def test_board_to_robot_coordinates(self):
        self.assertEqual(self.mw.convert_chessboard_to_robot("white_pawn", "a1"), (20, 20, 22))
        self.assertEqual(self.mw.convert_chessboard_to_robot("white_pawn", "e2"), (180, 60, 22))
        self.assertEqual(self.mw.convert_chessboard_to_robot("white_king", "e1"), (180, 20, 42))
        self.assertEqual(self.mw.convert_chessboard_to_robot("none_none", "h8"), (300, 300, 25))

    def test_split_piece_types_is_consistent(self):
        # Regression: labels without "_" used to return a tuple.
        self.assertEqual(self.mw.split_piece_types("white_pawn"), "pawn")
        self.assertEqual(self.mw.split_piece_types("pawn"), "pawn")
        self.assertEqual(self.mw.split_piece_types(""), "unknown")

    def test_split_piece_color(self):
        self.assertEqual(self.mw.split_piece_color("black_rook"), "black")
        self.assertEqual(self.mw.split_piece_color(""), "unknown")

    def test_invalid_position(self):
        with self.assertRaises(ValueError):
            self.mw.convert_chessboard_to_robot("white_pawn", "z9")
        with self.assertRaises(ValueError):
            self.mw.convert_chessboard_to_robot("white_pawn", "a")

    def test_piece_height_defaults(self):
        self.assertEqual(self.mw.convert_chessboard_to_robot("white_queen", "d1")[2], 43)
        self.assertEqual(self.mw.convert_chessboard_to_robot("white_knight", "b1")[2], 25)

    def test_castle_disabled(self):
        result = asyncio.run(
            self.mw.run_move(
                {"type": "castle", "from": "e1", "to": "g1", "from_piece": "white_king"}
            )
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "CASTLE_DISABLED")

    def test_move_runs_in_dry_run(self):
        result = asyncio.run(
            self.mw.run_move(
                {
                    "type": "move",
                    "from": "e2",
                    "to": "e4",
                    "from_piece": "white_pawn",
                    "to_piece": None,
                }
            )
        )
        self.assertTrue(result["ok"])

    def test_attack_runs_in_dry_run(self):
        result = asyncio.run(
            self.mw.run_move(
                {
                    "type": "attack",
                    "from": "d1",
                    "to": "d8",
                    "from_piece": "white_queen",
                    "to_piece": "black_queen",
                }
            )
        )
        self.assertTrue(result["ok"])

    def test_parse_args_defaults_to_config(self):
        args = self.mw.parse_args([])
        self.assertIn(args.host, {"127.0.0.1", "0.0.0.0"})
        self.assertIsInstance(args.port, int)
        self.assertFalse(args.dry_run)

    def test_parse_args_flags(self):
        args = self.mw.parse_args(["--dry-run", "--allow-castle", "--port", "9999"])
        self.assertTrue(args.dry_run)
        self.assertTrue(args.allow_castle)
        self.assertEqual(args.port, 9999)


@unittest.skipUnless(MIDDLEWARE_PATH.exists(), "middleware file not found")
class MiddlewareServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mw = load_middleware()
        cls.mw.set_dry_run(True)
        cls.mw.set_allow_castle(False)

    def test_identify_move_and_progress(self):
        mw = self.mw

        async def scenario():
            server = await mw.create_server("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                hello = json.loads(await asyncio.wait_for(reader.readline(), 5))
                writer.write((json.dumps({"type": "ai_identify", "ai_id": "test"}) + "\n").encode())
                await writer.drain()
                ack_identify = json.loads(await asyncio.wait_for(reader.readline(), 5))
                ack = json.loads(await asyncio.wait_for(reader.readline(), 5))

                writer.write(
                    (
                        json.dumps(
                            {
                                "goal_id": "g1",
                                "move": {
                                    "type": "move",
                                    "from": "e2",
                                    "to": "e4",
                                    "from_piece": "white_pawn",
                                    "to_piece": None,
                                    "notation": "e4",
                                },
                            }
                        )
                        + "\n"
                    ).encode()
                )
                await writer.drain()

                states = []
                while True:
                    msg = json.loads(await asyncio.wait_for(reader.readline(), 5))
                    states.append(msg.get("state") or msg.get("code"))
                    if msg.get("state") in {"done", "stopped"} or msg.get("type") == "error":
                        break
                writer.close()
                await writer.wait_closed()
                return hello, ack_identify, ack, states
            finally:
                server.close()
                await server.wait_closed()

        hello, ack_identify, ack, states = asyncio.run(scenario())
        self.assertEqual(hello["type"], "robot_identify")
        self.assertTrue(hello["dry_run"])
        self.assertEqual(ack_identify["type"], "robot_identify")
        self.assertEqual(ack_identify["robot_id"], "chess_robot_middleware")
        self.assertEqual(ack["state"], "ready")
        self.assertEqual(states[0], "moving")
        self.assertIn("moving", states)
        self.assertEqual(states[-1], "done")

    def test_castle_refused_over_socket(self):
        mw = self.mw

        async def scenario():
            server = await mw.create_server("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                await asyncio.wait_for(reader.readline(), 5)  # identify
                writer.write(
                    (
                        json.dumps(
                            {
                                "move": {
                                    "type": "castle",
                                    "from": "e1",
                                    "to": "g1",
                                    "from_piece": "white_king",
                                }
                            }
                        )
                        + "\n"
                    ).encode()
                )
                await writer.drain()
                messages = []
                while True:
                    msg = json.loads(await asyncio.wait_for(reader.readline(), 5))
                    messages.append(msg)
                    if msg.get("type") == "error":
                        break
                writer.close()
                await writer.wait_closed()
                return messages
            finally:
                server.close()
                await server.wait_closed()

        messages = asyncio.run(scenario())
        self.assertEqual(messages[-1]["code"], "CASTLE_DISABLED")

    def test_fen_message_is_ignored(self):
        mw = self.mw

        async def scenario():
            server = await mw.create_server("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                await asyncio.wait_for(reader.readline(), 5)  # identify
                writer.write((json.dumps({"type": "fen", "fen": "8/8/8/8/8/8/8/8 w - - 0 1"}) + "\n").encode())
                await writer.drain()
                got_reply = True
                try:
                    await asyncio.wait_for(reader.readline(), 0.4)
                except asyncio.TimeoutError:
                    got_reply = False

                # Server must still be alive.
                writer.write((json.dumps({"type": "ai_identify"}) + "\n").encode())
                await writer.drain()
                reply = json.loads(await asyncio.wait_for(reader.readline(), 5))
                writer.close()
                await writer.wait_closed()
                return got_reply, reply
            finally:
                server.close()
                await server.wait_closed()

        got_reply, reply = asyncio.run(scenario())
        self.assertFalse(got_reply)
        self.assertEqual(reply["type"], "robot_identify")

    def test_invalid_json_gets_error(self):
        mw = self.mw

        async def scenario():
            server = await mw.create_server("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                await asyncio.wait_for(reader.readline(), 5)  # identify
                writer.write(b"not json\n")
                await writer.drain()
                msg = json.loads(await asyncio.wait_for(reader.readline(), 5))
                writer.close()
                await writer.wait_closed()
                return msg
            finally:
                server.close()
                await server.wait_closed()

        msg = asyncio.run(scenario())
        self.assertEqual(msg["code"], "INVALID_JSON")


if __name__ == "__main__":
    unittest.main()
