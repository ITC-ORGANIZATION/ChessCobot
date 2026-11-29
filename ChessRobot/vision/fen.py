from ultralytics import YOLO
import numpy as np
import cv2
import re
import json
import time
from collections import Counter
import chess
import chess.engine
import asyncio
from typing import Any, Dict, List, Tuple, Optional

from core.chess_mapping import ChessMapper
from core.chess_processing import ChessProcessor
from network.socket_client import TCPClient


def infer_castling_rights(placement: str) -> str:
    """Infer plausible castling rights from King/Rook positions on a scanned board."""
    try:
        board = chess.Board(f"{placement} w - - 0 1")
    except Exception:
        return "-"
    rights = []
    if board.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE):
        if board.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights.append("K")
        if board.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights.append("Q")
    if board.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK):
        if board.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights.append("k")
        if board.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights.append("q")
    return "".join(rights) or "-"

class FEN():
    def __init__(self, id):
        self.NAME_TO_SYM: Dict[str, str] = {
            "white_pawn": "P", "white_knight": "N", "white_bishop": "B",
            "white_rook": "R", "white_queen": "Q", "white_king": "K",
            "black_pawn": "p", "black_knight": "n", "black_bishop": "b",
            "black_rook": "r", "black_queen": "q", "black_king": "k",
        }
        self.processor = ChessProcessor()
        self.mapper = ChessMapper()
        self.proc_size = self.processor.get_processing_size()

        self.checkMove, self.isValid, self.isCheck, self.isCheckmate, self.isStalemate, self.isGameover = False, False, False, False, False, False
        self.id = id
        if self.id == 1:  # Standard: Human plays White and goes first
            self.FEN_last = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
            self.side = "b"
        elif self.id == 2:  # Human plays White and goes second
            self.FEN_last = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1"
            self.side = "w"
        elif self.id == 3:  # Human plays Black and goes second
            self.FEN_last = "RNBQKBNR/PPPPPPPP/8/8/8/8/pppppppp/rnbqkbnr w - - 0 1"
            self.side = "b"
        elif self.id == 4:  # Human plays Black and goes first
            self.FEN_last = "RNBQKBNR/PPPPPPPP/8/8/8/8/pppppppp/rnbqkbnr b - - 0 1"
            self.side = "w"

        self.change = {}
        self.showStatus()

        self.tcp_client = None

        self.last_payload = None
        # Whether Stockfish (robot) is allowed to pick castling moves.
        # Human castling is always allowed according to chess rules.
        self.allow_castle = False
        # Stability & occlusion guards so a moving hand/arm never commits a
        # transient intermediate square (e.g. sliding Queen c3 -> d3 -> ...).
        self.human_confirm_frames = 1
        self.max_missing_for_move = 2
        self._pending_move_uci: Optional[str] = None
        self._pending_move_count: int = 0
        # Optional hook: a GameState instance (see game_state.py).  Vision keeps
        # working unchanged when this is None.
        self.state = None

    def hasPendingMove(self) -> bool:
        """True while waiting for consecutive frames to confirm a human move."""
        return self._pending_move_count > 0

    def load_position(self, fen_str: str) -> None:
        """Load an arbitrary valid FEN position (mid-game scan or saved session)."""
        board = chess.Board(fen_str)
        self.FEN_last = board.fen()
        # Remember: self.side is the *next* side after the current turn moves.
        self.side = "b" if board.turn == chess.WHITE else "w"
        self.change = {0: [], 1: [], 2: []}
        self.last_payload = None
        self._pending_move_uci = None
        self._pending_move_count = 0
        self.showStatus()

    def scan_board_majority(
        self,
        cam,
        cornersH,
        hand,
        piece,
        ai_size: Tuple[int, int] = (640, 480),
        samples: int = 7,
        timeout_s: float = 8.0,
    ) -> Dict[str, Any]:
        """Capture multiple clean frames and majority-vote each of the 64 squares."""
        if cornersH is None:
            return {"ok": False, "error": "Chưa hiệu chuẩn được 4 góc bàn cờ"}

        boards: List[List[List[str]]] = []
        started = time.monotonic()
        ai_w, ai_h = ai_size
        while len(boards) < max(1, int(samples)) and (time.monotonic() - started) < timeout_s:
            ok, frame_raw = cam.read()
            if not ok or frame_raw is None:
                time.sleep(0.05)
                continue
            frame_ai = piece.prepareFrame(cv2.resize(frame_raw, (ai_w, ai_h)))
            try:
                if hand.detectHand(frame_ai, cornersH):
                    time.sleep(0.08)
                    continue
                pieces = piece.detectPieces(frame_ai)
                H, _grid = self.mapper.create_homography_mapping(cornersH, frame_ai, self.proc_size)
                mapped = self.mapper.map_pieces_to_board_space(pieces, H)
                mapping_result = self.mapper.assign_pieces_to_cells(mapped)
                cand_board = self.normalBoard(mapping_result.chess_board)
                boards.append(cand_board)
            except Exception as exc:
                print(f"[scan] frame failed: {exc}")
            time.sleep(0.05)

        if not boards:
            return {
                "ok": False,
                "error": "Không quét được khung hình sạch (kiểm tra tay/vật cản trên bàn cờ)",
            }

        voted: List[List[str]] = []
        for r in range(8):
            row_chars: List[str] = []
            for c in range(8):
                counts = Counter(b[r][c] for b in boards)
                row_chars.append(counts.most_common(1)[0][0])
            voted.append(row_chars)

        placement = self.Board2FEN(voted)
        castling = infer_castling_rights(placement)
        fen_str = f"{placement} w {castling} - 0 1"
        board = chess.Board(fen_str)
        valid = board.is_valid()
        reason = "" if valid else str(board.status())
        print(f"[scan] majority voted {len(boards)} frames -> {fen_str} (valid={valid})")
        return {
            "ok": True,
            "fen": fen_str,
            "frames": len(boards),
            "valid": valid,
            "reason": reason,
        }

# TCP Client Config and Publish
    def tcp_config(self, host: str, port: int):
        self.tcp_client = TCPClient(host, port)
        return self.tcp_client

    async def tcp_publish(self, tcp_client, payload: Dict[str, Any]) -> bool:
        if tcp_client is None:
            return True
        try:
            result = await tcp_client.send(json.dumps(payload))
            await asyncio.sleep(0)
            return bool(result is not False)
        except Exception as exc:
            print(f"TCP publish failed: {exc}")
            return False

    @staticmethod
    def build_move_payload(board: chess.Board, move: chess.Move, fen_str: Optional[str] = None) -> Dict[str, Any]:
        """Build the middleware JSON payload for a legal ``chess.Move`` on ``board``."""
        if board.is_castling(move):
            mv_type = "castle"
        elif board.is_capture(move) or board.is_en_passant(move):
            mv_type = "attack"
        else:
            mv_type = "move"

        from_sq, to_sq = move.from_square, move.to_square
        from_piece = board.piece_at(from_sq)
        if board.is_en_passant(move):
            captured_sq = chess.square(chess.square_file(to_sq), chess.square_rank(from_sq))
            to_piece = board.piece_at(captured_sq)
        else:
            to_piece = board.piece_at(to_sq)
        san = board.san(move)

        board_after = board.copy()
        board_after.push(move)
        results_in_check = board_after.is_check()

        def piece_label(p):
            if p is None:
                return None
            color = "white" if p.color == chess.WHITE else "black"
            names = {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen", 6: "king"}
            return f"{color}_{names[p.piece_type]}"

        return {
            "fen_str": fen_str if fen_str is not None else board.fen(),
            "move": {
                "type": mv_type,
                "from": chess.square_name(from_sq),
                "to": chess.square_name(to_sq),
                "from_piece": piece_label(from_piece),
                "to_piece": piece_label(to_piece),
                "notation": san,
                "results_in_check": results_in_check,
            },
        }

# Message processing
    def sendOutput(self, stockfish):
        fen_str = self.FEN_last
        board = chess.Board(self.FEN_last)
        limit = chess.engine.Limit(time=0.1)
        allow_castle = (
            bool(getattr(self.state, "allow_castle", self.allow_castle))
            if self.state is not None
            else bool(self.allow_castle)
        )
        root_moves = None
        if not allow_castle:
            non_castle = [m for m in board.legal_moves if not board.is_castling(m)]
            if non_castle:
                root_moves = non_castle
        if root_moves is not None:
            result = stockfish.analyse(board, limit, root_moves=root_moves)
        else:
            result = stockfish.analyse(board, limit)

        bestmove = result["pv"][0]
        return self.build_move_payload(board, bestmove, fen_str=fen_str)

############################## 
    def normalBoard(self, raw_board: List[List[str]]) -> List[List[str]]:
        out: List[List[str]] = []
        for r in range(8):
            row_chars: List[str] = []
            for c in range(8):
                name = raw_board[r][c]
                row_chars.append(self.NAME_TO_SYM.get(name, ".") if name else ".")
            if len(row_chars) != 8:
                raise ValueError(f"Row {r} width != 8")
            out.append(row_chars)
        if len(out) != 8:
            raise ValueError("Board height != 8")
        return out

    def compressRow2FEN(self, row_chars: List[str]) -> str:
        fen_row, run = [], 0
        for ch in row_chars:
            if ch == ".":
                run += 1
            else:
                if run:
                    fen_row.append(str(run))
                    run = 0
                fen_row.append(ch)
        if run:
            fen_row.append(str(run))
        return "".join(fen_row)

    def Board2FEN(self, board_chars: List[List[str]]) -> str:
        if len(board_chars) != 8 or any(len(r) != 8 for r in board_chars):
            raise ValueError("Invalid board size")
        rows = [self.compressRow2FEN(row) for row in board_chars]
        return "/".join(rows)

    def changeSide(self):
        if self.side == "w":
            self.side = "b"
        else:
            self.side = "w" 
        return

    def getPiece(self, board, sq):
        piece = board.piece_at(sq)
        if piece != None:
            return piece.symbol()
        return ""

    def getMoves(self):
        board = chess.Board(self.FEN_last)
        return board.legal_moves

    def isMove(self, sq1, piece11, piece12, sq2, piece21, piece22):
        if (piece12 == "" and piece21 == "" and piece11 == piece22):
            return 1  # Move
        if (piece11 == "" and piece22 == "" and piece12 == piece21):
            return 1  # Move

        # Quiet pawn promotion (e.g. P on d7 -> Q on d8, or p on d2 -> q on d1)
        if (
            (piece11 == "P" and piece12 == "" and piece21 == "" and piece22 in ("Q", "R", "B", "N") and sq2[1] == "8")
            or (piece21 == "P" and piece22 == "" and piece11 == "" and piece12 in ("Q", "R", "B", "N") and sq1[1] == "8")
            or (piece11 == "p" and piece12 == "" and piece21 == "" and piece22 in ("q", "r", "b", "n") and sq2[1] == "1")
            or (piece21 == "p" and piece22 == "" and piece11 == "" and piece12 in ("q", "r", "b", "n") and sq1[1] == "1")
        ):
            return 1  # Move (Promotion)

        if (piece11 == "" and piece22 == piece12 and piece21 == ""):
            return 2  # Attack
        if (piece22 == "" and piece12 == piece21):
            return 2  # Attack
        if (piece12 == "" and piece11 == piece22):
            return 2  # Attack

        # Capture pawn promotion (e.g. P on d7 captures piece on e8 -> Q on e8)
        if (
            (piece11 == "P" and piece12 == "" and piece21 != "" and piece21.islower() and piece22 in ("Q", "R", "B", "N") and sq2[1] == "8")
            or (piece21 == "P" and piece22 == "" and piece11 != "" and piece11.islower() and piece12 in ("Q", "R", "B", "N") and sq1[1] == "8")
            or (piece11 == "p" and piece12 == "" and piece21 != "" and piece21.isupper() and piece22 in ("q", "r", "b", "n") and sq2[1] == "1")
            or (piece21 == "p" and piece22 == "" and piece11 != "" and piece11.isupper() and piece12 in ("q", "r", "b", "n") and sq1[1] == "1")
        ):
            return 2  # Attack (Promotion)
        
        if (piece12 == "" and piece21 == "" and 
            ((piece11 in ["K", "Q"] and piece22 in ["K", "Q"]) or
            (piece11 in ["k", "q"] and piece22 in ["k", "q"]))
            ):
            return 3  # Move Recog Error
        if (piece11 == "" and piece22 == "" and 
            ((piece12 in ["K", "Q"] and piece21 in ["K", "Q"]) or
            (piece12 in ["k", "q"] and piece21 in ["k", "q"]))
            ):
            return 5  # Move Recog Error
        
        if (piece11 == "" and piece21 == "" and 
            ((piece12 in ["K", "Q"] and piece22 in ["K", "Q"]) or
            (piece12 in ["k", "q"] and piece22 in ["k", "q"]))
            ):
            return 4  # Attack Recog Error
        if (piece22 == "" and 
            ((piece12 in ["K", "Q"] and piece21 in ["K", "Q"]) or
            (piece12 in ["k", "q"] and piece21 in ["k", "q"]))
            ):
            return 6  # Attack Recog Error
        if (piece21 == "" and
            ((piece11 in ["K", "Q"] and piece22 in ["K", "Q"]) or
            (piece11 in ["k", "q"] and piece22 in ["k", "q"]))
            ):
           return 8  # Attack Recog Error
        if (piece12 == "" and
            ((piece11 in ["K", "Q"] and piece22 in ["K", "Q"]) or
            (piece11 in ["k", "q"] and piece22 in ["k", "q"]))
            ):
           return 10  # Attack Recog Error
        return 0

    def getChange(self, fen: str):
        change = []
        board = chess.Board(self.FEN_last)
        boardN = chess.Board(fen)
        for c in ["a", "b", "c", "d", "e", "f", "g", "h"]:
            for i in range(1, 9):
                sq = str(c) + str(i)
                square = chess.parse_square(sq)
                piece = self.getPiece(board, square)
                pieceN = self.getPiece(boardN, square)
                if piece != pieceN:
                    change.append((sq, piece, pieceN))
        return len(change), change
    
    def checkChange(self, fen: str):
        lC, change = self.getChange(fen)
        self.change = {0: [], 1: [], 2: []}
        check = {}
        for i in range(lC):
            if i in check:
                continue
            (sqI, pieceI, pieceIN) = change[i]
            check[i] = 1
            state = 0
            for j in range(lC):
                if j not in check:
                    (sqJ, pieceJ, pieceJN) = change[j]
                    mv = self.isMove(sqI, pieceI, pieceIN, sqJ, pieceJ, pieceJN)
                    if mv == 1:
                        self.change[1].append((sqI, pieceI, pieceIN, sqJ, pieceJ, pieceJN))
                        check[j] = 1
                        state = 1
                        break
                    elif mv == 2:
                        self.change[2].append((sqI, pieceI, pieceIN, sqJ, pieceJ, pieceJN))
                        check[j] = 1
                        state = 1
                        break
            if state == 0:
                self.change[0].append((sqI, pieceI, pieceIN))

        return

    def checkLegalMove(self, sqI, sqJ, moves):
        move1 = chess.Move.from_uci(sqI + sqJ)
        move2 = chess.Move.from_uci(sqJ + sqI)
        if move1 in moves:
            print("Legal Move: " + str(move1))
            return True
        elif move2 in moves:
            print("Legal Move: " + str(move2))
            return True
        else:
            print("Illegal Move: " + str(move1))
            return False

    def checkQueenKing(self, fen: str):
        board = chess.Board(self.FEN_last)
        boardN = chess.Board(fen)
        nQ, nK, nq, nk = 0, 0, 0, 0
        for c in ["a", "b", "c", "d", "e", "f", "g", "h"]:
            for i in range(1, 9):
                sq = str(c) + str(i)
                square = chess.parse_square(sq)
                pieceN = self.getPiece(boardN, square)
                if pieceN == "Q":
                    nQ += 1
                if pieceN == "K":
                    nK += 1
                if pieceN == "q":
                    nq += 1
                if pieceN == "k":
                    nk += 1
        if (((nK > 1 or nk > 1) and (nQ == 0 or nq == 0)) or 
            ((nK == 0 or nk == 0) and (nQ > 1 or nq > 1))
            ):
            print("Error: More than one King and missing Queen")        
            for c in ["a", "b", "c", "d", "e", "f", "g", "h"]:
                for i in range(1, 9):
                    sq = str(c) + str(i)
                    square = chess.parse_square(sq)
                    piece = self.getPiece(board, square)
                    pieceN = self.getPiece(boardN, square)
                    if piece != pieceN:
                        if piece in ["K", "k", "Q", "q"] and pieceN in ["K", "k", "Q", "q"]:
                            boardN.set_piece_at(chess.parse_square(sq), chess.Piece.from_symbol(piece))
                            print("Fix: " + sq + " " + pieceN + " to " + piece)

        return boardN.fen()

    def checkRecog(self, fen: str):
        fenC = self.checkQueenKing(fen)
        board = chess.Board(self.FEN_last)
        boardN = chess.Board(fenC)
        for c in ["a", "b", "c", "d", "e", "f", "g", "h"]:
            for i in range(1, 9):
                sq = str(c) + str(i)
                square = chess.parse_square(sq)
                piece = self.getPiece(board, square)
                pieceN = self.getPiece(boardN, square)
                if piece != pieceN:
                    if ((piece in ["K", "Q", "B", "P", "N", "R"] and pieceN in ["K", "Q", "B", "P", "N", "R"]) or
                       (piece in ["k", "q", "b", "p", "n", "r"] and pieceN in ["k", "q", "b", "p", "n", "r"])):
                        boardN.set_piece_at(chess.parse_square(sq), chess.Piece.from_symbol(piece))
                        print("Fix: " + sq + " " + pieceN + " to " + piece)
        return boardN.fen()

    def getFigure(self, fen: str):
        fenF = re.match(r'(.*?) ', fen).group(1)
        return fenF

    def getFEN(self, frame, cornersH, hand, piece):
        FEN_new = None
        try:
            if cornersH is None:
                raise RuntimeError("Corners not found")
            handBoard = hand.detectHand(frame, cornersH)
            if handBoard:
                self._pending_move_uci = None
                self._pending_move_count = 0
                return None

            pieces = piece.detectPieces(frame)
            H, _grid = self.mapper.create_homography_mapping(cornersH, frame, self.proc_size)
            mapped = self.mapper.map_pieces_to_board_space(pieces, H)
            mapping_result = self.mapper.assign_pieces_to_cells(mapped)

            cand_board = self.normalBoard(mapping_result.chess_board)
            FEN_board = self.Board2FEN(cand_board)

            FEN_new = f"{FEN_board} {self.side} - - 0 1"
            print(f"[DEBUG] Detected FEN: {FEN_new}")
        except Exception as e:
            print("FEN detection error:", e)
        return FEN_new

    def _match_legal_pair(
        self,
        sqI: str,
        pieceI: str,
        pieceIN: str,
        sqJ: str,
        pieceJ: str,
        pieceJN: str,
        moves_set,
        allow_same_color_recog: bool = False,
    ):
        """Return ``(from_sq, to_sq, piece_from, piece_to, is_attack)`` if the
        two square changes form a legal move in ``moves_set``, else ``None``.

        When ``allow_same_color_recog`` is True, accepts a move where YOLO
        misclassified the moved piece as another piece of the *same color*
        (e.g. black pawn ``p`` on ``a7`` detected as black knight ``n`` on ``a6``).
        """
        candidates = (
            (sqI, pieceI, pieceIN, sqJ, pieceJ, pieceJN),
            (sqJ, pieceJ, pieceJN, sqI, pieceI, pieceIN),
        )
        for f_sq, f_old, f_new, t_sq, t_old, t_new in candidates:
            # Origin square must have had a piece and is now empty;
            # destination square must now have a piece.
            if not f_old or f_new != "" or not t_new:
                continue
            # Destination piece must be same color as origin piece.
            if f_old.isupper() != t_new.isupper():
                continue
            # If destination was occupied, it must have been an opponent piece.
            is_attack = bool(t_old)
            if is_attack and (t_old.isupper() == f_old.isupper()):
                continue
            if not allow_same_color_recog and f_old != t_new:
                continue
            # Check legality (normal move or promotion).
            mv = chess.Move.from_uci(f_sq + t_sq)
            if mv in moves_set:
                return (f_sq, t_sq, f_old, t_new, is_attack)
            # Pawn promotion check (e.g. e7e8q)
            if f_old in ("P", "p") and t_sq[1] in ("1", "8"):
                promo = t_new.lower() if t_new.lower() in ("q", "r", "b", "n") else "q"
                mv_p = chess.Move.from_uci(f_sq + t_sq + promo)
                if mv_p in moves_set:
                    return (f_sq, t_sq, f_old, t_new, is_attack)
        return None

    def checkFEN(self, fen: str):
        checkMove = False
        moves_set = set(self.getMoves())
        fenC = self.checkRecog(fen)
        print("[DEBUG] After checking check recog error, fen2:", fenC)

        lC, change = self.getChange(fenC)
        print("[DEBUG] Detected changes:", change)
        boardN = chess.Board(fenC)

        # If vision sees a 4-square castling pattern (king 2-square jump + rook jump)
        # but the castling move is NOT legal in the current position, reject the whole
        # castling attempt instead of accepting only the rook's half-move.
        if lC == 4:
            _CASTLE_PATTERNS = (
                ({"e1", "g1", "h1", "f1"}, "e1g1"),
                ({"e1", "c1", "a1", "d1"}, "e1c1"),
                ({"e8", "g8", "h8", "f8"}, "e8g8"),
                ({"e8", "c8", "a8", "d8"}, "e8c8"),
            )
            changed_sqs = {sq for sq, _p1, _p2 in change}
            for sq_set, castle_uci in _CASTLE_PATTERNS:
                if changed_sqs == sq_set:
                    if chess.Move.from_uci(castle_uci) not in moves_set:
                        print(f"Illegal Castling: {castle_uci}")
                        self.change = {0: [], 1: [], 2: []}
                        return self.FEN_last, False
                    break

        matched = set()

        # Pass 1: Match exact-piece legal moves & captures first so missing
        # pieces earlier alphabetically (e.g. a7, g2) never steal the
        # destination square from a real legal move (e.g. c7c5, h2h4).
        # Pass 2: Match same-color misclassified legal moves & captures
        # (e.g. black pawn a7 -> a6 misclassified as black knight 'n').
        for allow_recog in (False, True):
            for i in range(lC):
                if i in matched:
                    continue
                (sqI, pieceI, pieceIN) = change[i]
                for j in range(i + 1, lC):
                    if j in matched:
                        continue
                    (sqJ, pieceJ, pieceJN) = change[j]
                    hit = self._match_legal_pair(
                        sqI, pieceI, pieceIN, sqJ, pieceJ, pieceJN,
                        moves_set, allow_same_color_recog=allow_recog,
                    )
                    if hit is None:
                        continue
                    from_sq, to_sq, piece_from, piece_to, is_attack = hit
                    kind = "Attack" if is_attack else "Move"
                    if allow_recog and piece_from != piece_to:
                        is_promo = piece_from in ("P", "p") and to_sq[1] in ("1", "8")
                        if is_promo:
                            promo_sym = piece_to.lower() if piece_to.lower() in ("q", "r", "b", "n") else "q"
                            print(f"{kind} Promotion: {from_sq}{to_sq}{promo_sym}")
                        else:
                            print(f"{kind} Recog Fix: {from_sq}{to_sq} ({piece_to} -> {piece_from})")
                            boardN.set_piece_at(
                                chess.parse_square(to_sq),
                                chess.Piece.from_symbol(piece_from),
                            )
                    else:
                        print(f"{kind}: {change[i]} - {change[j]}")
                        print(f"Legal Move: {from_sq}{to_sq}")
                    checkMove = True
                    matched.add(i)
                    matched.add(j)
                    break

        # Pass 3: Restore missing pieces and revert stray/premature/illegal changes
        # so transient vision drops (e.g. missing g2 or a7) do not pollute boardN.
        missing_count = 0
        for i in range(lC):
            if i in matched:
                continue
            (sqI, pieceI, pieceIN) = change[i]
            if pieceIN == "":
                missing_count += 1
                print("Missing: " + str(change[i]))
                boardN.set_piece_at(
                    chess.parse_square(sqI),
                    chess.Piece.from_symbol(pieceI),
                )
            else:
                print("Recog Err: " + str(change[i]))
                boardN.set_piece_at(
                    chess.parse_square(sqI),
                    chess.Piece.from_symbol(pieceI) if pieceI else None,
                )

        if checkMove and missing_count > self.max_missing_for_move:
            print(
                f"[vision] Hand/arm occlusion suspected ({missing_count} missing pieces), "
                "ignoring frame."
            )
            self._pending_move_uci = None
            self._pending_move_count = 0
            self.change = {0: [], 1: [], 2: []}
            return self.FEN_last, False

        fenN = boardN.fen()
        self.checkChange(fenN)
        print(self.change)
        return fenN, checkMove

    def getMoveUci(self):
        """Return the UCI string of the move detected by the last ``checkFEN``.

        ``self.change[1]`` holds quiet moves, ``self.change[2]`` captures.
        Castling produces two entries, so the king is preferred.
        Note: squares in ``change`` are ordered alphabetically, so ``sqI`` may
        be the destination (``pieceI == ""``) while ``sqJ`` is the origin
        (``pieceJN == ""``), e.g. ``c5`` before ``c7`` for ``c7c5``.
        """
        def _pair_to_uci(item) -> str:
            sqI, pieceI, pieceIN, sqJ, pieceJ, pieceJN = item
            if pieceI == "" or (pieceJN == "" and pieceIN != ""):
                from_sq, to_sq, from_p, to_p = sqJ, sqI, pieceJ, pieceIN
            else:
                from_sq, to_sq, from_p, to_p = sqI, sqJ, pieceI, pieceJN
            if (
                (from_p == "P" and to_sq[1] == "8" and to_p in ("Q", "R", "B", "N"))
                or (from_p == "p" and to_sq[1] == "1" and to_p in ("q", "r", "b", "n"))
            ):
                return from_sq + to_sq + to_p.lower()
            return from_sq + to_sq

        for group in (self.change.get(1, []), self.change.get(2, [])):
            for item in group:
                sqI, pieceI, pieceIN, sqJ, pieceJ, pieceJN = item
                if pieceI in ("K", "k") or pieceJ in ("K", "k"):
                    return _pair_to_uci(item)
        for group in (self.change.get(1, []), self.change.get(2, [])):
            if group:
                return _pair_to_uci(group[0])
        return None

    def currentFen(self) -> str:
        """``FEN_last`` with the side-to-move field corrected.

        ``getFEN`` labels the position with the side that was to move *before*
        the detected move, so after ``changeSide`` the stored string points at
        the wrong player.  Everything downstream (game over, hints, UI) needs
        the real side to move.
        """

        parts = str(self.FEN_last).split()
        if len(parts) >= 2:
            parts[1] = self.side
        return " ".join(parts)

    def _sync_state(self, payload, game_over: bool, engine_failed: bool = False) -> None:
        """Push the detected position into an optional GameState."""
        if self.state is None:
            return
        if engine_failed:
            self.state.set_error(
                "ENGINE_FAILED",
                "Stockfish không trả về nước đi",
                ["Kiểm tra đường dẫn Stockfish trong config.yaml."],
            )
            return

        uci = self.getMoveUci()
        human_moved = self.side == "w"  # after changeSide: w => robot to move
        fen_now = self.currentFen()
        try:
            if human_moved:
                self.state.on_human_move(fen_now, uci=uci)
            else:
                self.state.on_robot_move_confirmed(fen_now, uci=uci)

            if game_over:
                self.state.set_game_over_from_board(chess.Board(fen_now))
            elif human_moved and isinstance(payload, dict) and payload.get("move"):
                self.state.on_robot_move_sent(payload["move"])
        except Exception as exc:
            print(f"GameState sync failed: {exc}")

    async def updateFEN(self, fen: str, stockfish, tcp_client):
        FEN_check, self.checkMove = self.checkFEN(fen)
        payload = {}

        FEN_lastF = self.getFigure(self.FEN_last)
        FEN_checkF = self.getFigure(FEN_check)
        check = True
        if len(self.change[0]) > 1 or len(self.change[1]) > 1 or len(self.change[2]) > 1:
            check = False
            if len(self.change[0]) == 0 and len(self.change[2]) == 0 and len(self.change[1]) == 2:
                (sq1, piece1, piece1N, sq2, piece2, piece2N) = self.change[1][0]
                (sq3, piece3, piece3N, sq4, piece4, piece4N) = self.change[1][1]
                if ((piece1 in ["K", "k", "R", "r"] or piece2 in ["K", "k", "R", "r"]) and 
                    (piece3 in ["K", "k", "R", "r"] or piece4 in ["K", "k", "R", "r"])):
                    print("Castling detected, FEN updated.")
                    check = True            
            if not check:
                print("Multiple changes detected, FEN not updated.")
        elif not self.checkMove:
            check = False
            print("No valid move detected, FEN not updated.")

        if FEN_checkF != FEN_lastF and check:
            # Push the detected legal move onto the authoritative previous board
            # so castling rights (KQkq), en passant target square, and move
            # counters are preserved accurately across the entire game.
            final_fen = FEN_check
            uci = self.getMoveUci()

            # Require N consecutive stable frames for human moves (self.side == "b"
            # before changeSide) so sliding a piece over intermediate squares never
            # commits prematurely.
            if self.side == "b" and self.human_confirm_frames > 1 and uci:
                if uci == self._pending_move_uci:
                    self._pending_move_count += 1
                else:
                    self._pending_move_uci = uci
                    self._pending_move_count = 1
                if self._pending_move_count < self.human_confirm_frames:
                    print(
                        f"[vision] Move {uci} seen "
                        f"({self._pending_move_count}/{self.human_confirm_frames}), "
                        "waiting for stability…"
                    )
                    return
            self._pending_move_uci = None
            self._pending_move_count = 0

            if uci:
                try:
                    prev_board = chess.Board(self.FEN_last)
                    mv = chess.Move.from_uci(uci)
                    if mv in prev_board.legal_moves:
                        prev_board.push(mv)
                        final_fen = prev_board.fen()
                    elif len(uci) == 4:
                        mv_q = chess.Move.from_uci(uci + "q")
                        if mv_q in prev_board.legal_moves:
                            prev_board.push(mv_q)
                            final_fen = prev_board.fen()
                except Exception:
                    pass

            candidate_board = chess.Board(final_fen)
            if not candidate_board.is_valid():
                print(
                    f"[vision] invalid board position ({candidate_board.status()}), "
                    "ignoring frame instead of sending to Stockfish."
                )
                return

            self.FEN_last = final_fen
            self.changeSide()
            self.showStatus()

            # A finished position must not ask Stockfish for another move.
            board_now = chess.Board(self.currentFen())
            game_over = bool(board_now.is_game_over())
            engine_failed = False
            if game_over:
                payload = {"fen_str": self.FEN_last}
            elif self.side == "w":
                try:
                    payload = self.sendOutput(stockfish)
                except Exception as exc:
                    print(f"Stockfish failed: {exc}")
                    restart = getattr(self, "restart_engine", None)
                    retried = False
                    if callable(restart):
                        try:
                            new_engine = restart()
                            if new_engine is not None:
                                payload = self.sendOutput(new_engine)
                                retried = True
                        except Exception as retry_exc:
                            print(f"Stockfish restart/retry failed: {retry_exc}")
                    if not retried:
                        engine_failed = True
                        payload = {"fen_str": self.FEN_last}
            elif self.side == "b":
                payload = {"fen_str": self.FEN_last}
                # payload = self.sendOutput(stockfish)

            # Sync GameState BEFORE awaiting tcp_publish so a fast middleware
            # "done" status can never be overwritten back to robot_done=False.
            self._sync_state(payload, game_over, engine_failed)

            # Only send actual robot move commands to the middleware; FEN-only
            # updates (after black's move is confirmed or game over) must not
            # be sent as robot commands or middleware replies INVALID_MESSAGE.
            if isinstance(payload, dict) and payload.get("move"):
                if payload != self.last_payload:
                    sent = await self.tcp_publish(tcp_client, payload)
                    if sent:
                        self.last_payload = payload
                    else:
                        print("Payload not acknowledged, will retry on next update.")
                else:
                    print("Same payload, not sending.")
        else:
            self._pending_move_uci = None
            self._pending_move_count = 0

        return

    def showStatus(self):
        board = chess.Board(self.FEN_last)
        self.isValid = board.is_valid()
        self.isCheck = board.is_check()
        self.isCheckmate = board.is_checkmate()
        self.isStalemate = board.is_stalemate()
        self.isGameover = board.is_game_over()
        print('')
        print("Board:")
        print(board)
        print('')
        print("Is valid:", board.is_valid())
        print("Is check:", board.is_check())
        print("Is checkmate:", board.is_checkmate())
        print("Is stalemate:", board.is_stalemate())
        print("Is game over:", board.is_game_over())
        print("Legal moves:", list(board.legal_moves))
        print('')
        return


