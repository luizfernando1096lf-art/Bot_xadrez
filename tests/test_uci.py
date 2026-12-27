from __future__ import annotations

import struct
import sys
import time
from pathlib import Path

import chess
import pytest

from chessbot.config import BOT_ID, PROJECT_ROOT
from chessbot.engine import EngineCrashed, UCIEngine

BOT_SCRIPT = PROJECT_ROOT / "bot_uci.py"


def _write_mini_polyglot(path: Path, uci: str, weight: int = 10) -> None:
    board = chess.Board()
    key = chess.polyglot.zobrist_hash(board)
    move = chess.Move.from_uci(uci)
    raw = move.to_square | (move.from_square << 6)
    if move.promotion is not None:
        raw |= (move.promotion - 1) << 12
    path.write_bytes(struct.pack(">QHHI", key, raw, weight, 0))


def _position(ucis: str) -> chess.Board:
    board = chess.Board()
    for uci in ucis.split():
        board.push_uci(uci)
    return board


def test_uci_wrapper_end_to_end(stockfish_path, tmp_path):
    command = [
        sys.executable,
        str(BOT_SCRIPT),
        "--engine",
        str(stockfish_path),
        "--threads",
        "1",
        "--hash",
        "16",
        "--max-time",
        "120",
        "--seed",
        "5",
    ]
    engine = UCIEngine(command, name="wrapper-teste")
    try:
        engine.initialize(timeout=45.0)
        assert engine.id_name == BOT_ID

        declared = "\n".join(engine.options)
        for option in ("Threads", "Hash", "Move Overhead", "Max Think Time", "OwnBook", "BookFile"):
            assert f"option name {option} " in declared
        # O RapidBot não pode expor opções que enfraqueçam o próprio bot.
        assert "UCI_LimitStrength" not in declared
        assert "UCI_Elo" not in declared

        # 1) Posição inicial: deve sair do livro instantaneamente.
        engine.send("position startpos")
        lines, bestmove = engine.search("go wtime 60000 btime 60000 winc 0 binc 0", 5.0)
        assert any(line.startswith("info string book move ") for line in lines)
        assert bestmove.split()[1] in {"e2e4", "d2d4", "g1f3", "c2c4"}

        # 2) Fora do livro: o backend Stockfish busca de verdade, respeitando o teto.
        opening = (
            "e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1 f8e7 f1e1 b7b5 "
            "a4b3 d7d6 c2c3 e8g8 h2h3 c8e6"
        )
        board = _position(opening)
        engine.send("position startpos moves " + opening)
        started = time.monotonic()
        lines, bestmove = engine.search("go wtime 60000 btime 60000 winc 0 binc 0", 5.0)
        elapsed = time.monotonic() - started
        assert not any("book move" in line for line in lines)
        assert elapsed < 2.0, f"busca demorou {elapsed:.2f}s com teto de 120ms"
        move = board.parse_uci(bestmove.split()[1])
        assert move in board.legal_moves

        # 3) OwnBook=false desliga o livro.
        engine.send("setoption name OwnBook value false")
        engine.sync(30.0)
        engine.send("position startpos")
        started = time.monotonic()
        lines, bestmove = engine.search("go wtime 60000 btime 60000 winc 0 binc 0", 5.0)
        elapsed = time.monotonic() - started
        assert not any("book move" in line for line in lines)
        assert elapsed < 2.0
        assert chess.Move.from_uci(bestmove.split()[1]) in chess.Board().legal_moves

        # 4) Livro Polyglot externo (caminho com espaço) tem prioridade.
        book_path = tmp_path / "mini book.bin"
        _write_mini_polyglot(book_path, "g1f3", weight=10)
        engine.send(f"setoption name BookFile value {book_path}")
        engine.send("setoption name OwnBook value true")
        engine.sync(30.0)
        engine.send("position startpos")
        lines, bestmove = engine.search("go wtime 60000 btime 60000 winc 0 binc 0", 5.0)
        assert any("book move g1f3" in line for line in lines)
        assert bestmove.split()[1] == "g1f3"

        # 5) Modo análise (go depth) não usa livro.
        engine.send("position startpos")
        lines, bestmove = engine.search("go depth 6", 5.0)
        assert not any("book move" in line for line in lines)
        assert chess.Move.from_uci(bestmove.split()[1]) in chess.Board().legal_moves

        # 6) Busca infinita: isready responde durante a busca e stop devolve bestmove.
        engine.send("position startpos moves e2e4 e7e5")
        engine.send("go infinite")
        time.sleep(0.15)
        engine.send("isready")
        engine.read_until(lambda line: line.strip() == "readyok", 3.0)
        engine.send("stop")
        best = engine.read_until(lambda line: line.startswith("bestmove"), 5.0)
        reply = _position("e2e4 e7e5").parse_uci(best.split()[1])
        assert reply in _position("e2e4 e7e5").legal_moves
    finally:
        engine.close()


def test_wrapper_rejects_invalid_engine_without_hanging(tmp_path):
    command = [
        sys.executable,
        str(BOT_SCRIPT),
        "--engine",
        str(tmp_path / "nao_existe.exe"),
    ]
    with pytest.raises(EngineCrashed):
        bad = UCIEngine(command, name="wrapper-invalido")
        try:
            bad.initialize(timeout=10.0)
        finally:
            bad.close()
