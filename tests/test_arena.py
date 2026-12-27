from __future__ import annotations

import json
from pathlib import Path

import chess
import chess.pgn
import pytest

from chessbot.arena import (
    _color_for_game,
    _pgn_time_control,
    _state_from_forfeit,
    _state_from_outcome,
    run_match,
)
from chessbot.config import BotSettings, OpponentSettings, TimeControl


def _fools_mate() -> chess.Board:
    board = chess.Board()
    for uci in ("f2f3", "e7e5", "g2g4", "d8h4"):
        board.push_uci(uci)
    return board


def test_state_from_checkmate_outcome():
    board = _fools_mate()
    outcome = board.outcome(claim_draw=True)
    assert outcome is not None and outcome.winner == chess.BLACK

    as_white = _state_from_outcome(outcome, chess.WHITE)
    assert (as_white.result, as_white.bot_score, as_white.bot_win, as_white.draw) == (
        "0-1",
        0.0,
        False,
        False,
    )
    assert as_white.reason == "checkmate"
    assert as_white.pgn_termination == "Normal"

    as_black = _state_from_outcome(outcome, chess.BLACK)
    assert (as_black.result, as_black.bot_score, as_black.bot_win, as_black.draw) == (
        "0-1",
        1.0,
        True,
        False,
    )


def test_state_from_draw_outcomes():
    stalemate = chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    state = _state_from_outcome(stalemate.outcome(claim_draw=True), chess.WHITE)
    assert (state.result, state.bot_score, state.bot_win, state.draw) == (
        "1/2-1/2",
        0.5,
        False,
        True,
    )
    assert state.reason == "stalemate"

    bare_kings = chess.Board("7k/8/6K1/8/8/8/8/8 w - - 0 1")
    state = _state_from_outcome(bare_kings.outcome(claim_draw=True), chess.BLACK)
    assert state.draw and state.reason == "insufficient material"


def test_state_from_forfeit():
    bot_loses = _state_from_forfeit(chess.BLACK, chess.BLACK, "timeout", "Time forfeit")
    assert bot_loses.result == "1-0" and bot_loses.bot_score == 0.0 and not bot_loses.bot_win
    assert bot_loses.reason == "timeout" and bot_loses.pgn_termination == "Time forfeit"

    opp_loses = _state_from_forfeit(chess.WHITE, chess.BLACK, "illegal move", "Rules infraction")
    assert opp_loses.result == "0-1" and opp_loses.bot_score == 1.0 and opp_loses.bot_win
    assert opp_loses.pgn_termination == "Rules infraction"


def test_color_for_game():
    assert _color_for_game(0, "alternate") == chess.WHITE
    assert _color_for_game(1, "alternate") == chess.BLACK
    assert _color_for_game(2, "alternate") == chess.WHITE
    assert _color_for_game(7, "white") == chess.WHITE
    assert _color_for_game(7, "black") == chess.BLACK
    with pytest.raises(ValueError):
        _color_for_game(0, "verde")


def test_pgn_time_control():
    assert _pgn_time_control(TimeControl(600_000, 0)) == "600+0"
    assert _pgn_time_control(TimeControl(180_000, 2000)) == "180+2"
    assert _pgn_time_control(TimeControl(15_000, 100)) == "15+0.1"


@pytest.mark.integration
def test_run_match_smoke_vs_limited_stockfish(stockfish_path, tmp_path):
    settings = BotSettings(
        engine_path=stockfish_path,
        threads=4,
        hash_mb=32,
        max_think_ms=80,
        move_overhead_ms=20,
    )
    opponent = OpponentSettings(
        engine_path=stockfish_path,
        elo=1320,
        threads=4,
        hash_mb=16,
    )
    time_control = TimeControl.parse("0.2+0")  # 12 segundos + 0

    summary = run_match(
        settings,
        opponent,
        time_control,
        games=1,
        color_mode="white",
        output_dir=tmp_path,
        seed=42,
        verbose=False,
    )

    assert summary["games_played"] == 1
    assert summary["bot_wins"] == 1, summary
    assert summary["opponent_wins"] == 0
    assert summary["bot_score"] == 1.0
    assert summary["score"] == "1/1"

    summary_file = tmp_path / f"{summary['match_id']}_summary.json"
    assert summary_file.is_file()
    loaded = json.loads(summary_file.read_text(encoding="utf-8"))
    assert loaded["bot_wins"] == 1
    game_info = loaded["games"][0]
    assert game_info["bot_win"] is True
    assert game_info["error"] is None
    assert game_info["moves"] >= 1

    pgn_file = Path(game_info["pgn_path"])
    assert pgn_file.is_file()
    with pgn_file.open(encoding="utf-8") as handle:
        game = chess.pgn.read_game(handle)
    assert game is not None
    assert game.headers["Result"] == game_info["result"]
    assert game.headers["White"].startswith("RapidBot")
    assert "UCI_Elo 1320" in game.headers["Black"]
    assert sum(1 for _ in game.mainline_moves()) == game_info["moves"]
    comments = [comment for node in game.mainline() for comment in node.comments]
    assert comments and all("[%clk " in comment for comment in comments)
