from __future__ import annotations

import random
import struct

import chess
import chess.polyglot
import pytest

from chessbot.book import (
    BUILTIN_LINES,
    BookLine,
    BuiltinBook,
    choose_from_polyglot,
)


def _all_prefixes(lines):
    prefixes = set()
    for line in lines:
        path = []
        for uci in line.moves:
            path.append(uci)
            prefixes.add(tuple(path))
    return prefixes


def test_builtin_book_is_valid_and_reasonable():
    book = BuiltinBook()
    assert len(book) == len(BUILTIN_LINES) >= 20
    assert all(line.weight > 0 for line in BUILTIN_LINES)
    # Todas as linhas precisam começar com lance de brancas.
    for line in BUILTIN_LINES:
        assert len(line.moves) >= 6
        # UCI de brancas: casa de origem na 1ª ou 2ª fileira (peões ou cavalo g1).
        first = chess.Move.from_uci(line.moves[0])
        assert chess.square_rank(first.from_square) in (0, 1)


def test_builtin_book_never_suggests_illegal_or_out_of_book_moves():
    book = BuiltinBook()
    valid_prefixes = _all_prefixes(BUILTIN_LINES)
    for seed in range(25):
        rng = random.Random(seed)
        board = chess.Board()
        history: list[str] = []
        for _ in range(60):
            move = book.choose(board, rng)
            if move is None:
                break
            assert move in board.legal_moves
            board.push(move)
            history.append(move.uci())
            # Enquanto o livro responde, o histórico tem de ser prefixo de alguma linha.
            assert tuple(history) in valid_prefixes
        assert len(history) >= 6
        # Em algum momento a linha termina e o motor assume.
        assert book.choose(board, rng) is None


def test_deviation_ends_book_usage():
    book = BuiltinBook()
    rng = random.Random(1)
    board = chess.Board()
    board.push_uci("e2e4")
    reply = book.choose(board, rng)
    assert reply is not None
    board.push(reply)
    board.push_uci("a2a3")  # sai de todas as linhas
    assert book.choose(board, rng) is None


def test_book_weights_are_respected_with_custom_lines():
    lines = [
        BookLine(moves=("e2e4",), weight=9),
        BookLine(moves=("d2d4",), weight=1),
    ]
    book = BuiltinBook(lines)
    rng = random.Random(1234)
    counts = {"e2e4": 0, "d2d4": 0}
    for _ in range(500):
        move = book.choose(chess.Board(), rng)
        assert move is not None
        counts[move.uci()] += 1
    assert counts["e2e4"] > counts["d2d4"] * 4
    assert counts["d2d4"] > 0


@pytest.mark.parametrize(
    "moves",
    [
        ("e2e5",),
        ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6", "e1g1", "f8e7", "f1f5"),
        ("e2e4", "not_a_move"),
        ("e2e4", "e7e5", "e1e3"),
    ],
)
def test_invalid_custom_lines_are_rejected(moves):
    with pytest.raises(ValueError):
        BuiltinBook([BookLine(moves=moves)])


def test_zero_weight_line_rejected():
    with pytest.raises(ValueError):
        BuiltinBook([BookLine(moves=("e2e4",), weight=0)])


def test_book_ignores_fen_positions_that_did_not_start_from_initial_position():
    board = chess.Board()
    board.push_uci("e2e4")
    fen_board = chess.Board(board.fen())
    assert BuiltinBook().choose(fen_board, random.Random(1)) is None


def _raw_move(move: chess.Move) -> int:
    raw = move.to_square | (move.from_square << 6)
    if move.promotion is not None:
        raw |= (move.promotion - 1) << 12
    return raw


def _write_mini_polyglot(path, weighted_moves):
    board = chess.Board()
    key = chess.polyglot.zobrist_hash(board)
    entries = []
    for uci, weight in weighted_moves:
        move = chess.Move.from_uci(uci)
        entries.append(struct.pack(">QHHI", key, _raw_move(move), weight, 0))
    # O leitor exige entradas ordenadas pela chave.
    entries.sort(key=lambda raw: struct.unpack(">Q", raw[:8])[0])
    path.write_bytes(b"".join(entries))


def test_polyglot_book_is_read_and_respects_weights(tmp_path):
    book_path = tmp_path / "mini.bin"
    _write_mini_polyglot(book_path, [("e2e4", 9), ("d2d4", 1)])

    reader = chess.polyglot.open_reader(book_path)
    try:
        rng = random.Random(7)
        board = chess.Board()
        counts = {"e2e4": 0, "d2d4": 0}
        for _ in range(300):
            move = choose_from_polyglot(reader, board, rng)
            assert move is not None and move in board.legal_moves
            counts[move.uci()] += 1
        assert counts["e2e4"] > counts["d2d4"] * 3
        # Sem entradas para a posição depois de 1.e4.
        board.push_uci("e2e4")
        assert choose_from_polyglot(reader, board, rng) is None
    finally:
        reader.close()
