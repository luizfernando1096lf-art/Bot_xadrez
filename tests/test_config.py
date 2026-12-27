from __future__ import annotations

import pytest

from chessbot.config import (
    BotSettings,
    OpponentSettings,
    TimeControl,
    default_threads,
    find_stockfish,
    format_clock,
    format_seconds,
)


def test_default_threads_is_sane():
    assert 1 <= default_threads() <= 16


@pytest.mark.parametrize(
    ("text", "initial", "increment", "label"),
    [
        ("10+0", 600_000, 0, "10+0"),
        ("3+2", 180_000, 2000, "3+2"),
        ("15", 900_000, 0, "15+0"),
        ("0.5+0.1", 30_000, 100, "0.5+0.1"),
        ("0,25 + 1", 15_000, 1000, "0.25+1"),
    ],
)
def test_time_control_parse(text, initial, increment, label):
    tc = TimeControl.parse(text)
    assert (tc.initial_ms, tc.increment_ms, tc.label) == (initial, increment, label)


@pytest.mark.parametrize("text", ["", "abc", "0+0", "-1+0", "10+", "10+0+0"])
def test_time_control_rejects_garbage(text):
    with pytest.raises(ValueError):
        TimeControl.parse(text)


def test_time_control_validation():
    with pytest.raises(ValueError):
        TimeControl(initial_ms=0)
    with pytest.raises(ValueError):
        TimeControl(initial_ms=1000, increment_ms=-1)


def test_format_clock_and_seconds():
    assert format_clock(600_000) == "0:10:00.0"
    assert format_clock(598_300) == "0:09:58.3"
    assert format_clock(3_600_000) == "1:00:00.0"
    assert format_clock(-50) == "0:00:00.0"
    assert format_seconds(1234) == "1.2s"


def test_bot_backend_options_never_weaken_the_bot(tmp_path):
    engine = tmp_path / "stockfish.exe"
    # BotSettings não exige que o arquivo exista para ser construído.
    settings = BotSettings(engine_path=engine, threads=4, hash_mb=256, max_think_ms=500)
    options = settings.backend_options()
    assert options["Threads"] == 4
    assert options["Hash"] == 256
    assert options["UCI_LimitStrength"] is False
    assert options["Skill Level"] == 20
    assert "UCI_Elo" not in options


def test_opponent_options_limited_and_full(tmp_path):
    engine = tmp_path / "stockfish.exe"
    limited = OpponentSettings(engine_path=engine, elo=2800, threads=1, hash_mb=64)
    options = limited.backend_options()
    assert options["UCI_LimitStrength"] is True
    assert options["UCI_Elo"] == 2800
    assert options["Threads"] == 1
    assert not limited.full_strength
    assert "2800" in limited.display_name("Stockfish 19")

    full = OpponentSettings(engine_path=engine, elo=None, threads=2, hash_mb=128)
    options = full.backend_options()
    assert options["UCI_LimitStrength"] is False
    assert "UCI_Elo" not in options
    assert options["Skill Level"] == 20
    assert full.full_strength
    assert full.slug() == "full"


@pytest.mark.parametrize("elo", [1319, 3191, -5])
def test_opponent_elo_range(tmp_path, elo):
    with pytest.raises(ValueError):
        OpponentSettings(engine_path=tmp_path / "x", elo=elo)


def test_settings_validation(tmp_path):
    engine = tmp_path / "x"
    with pytest.raises(ValueError):
        BotSettings(engine_path=engine, threads=0)
    with pytest.raises(ValueError):
        BotSettings(engine_path=engine, hash_mb=8)
    with pytest.raises(ValueError):
        BotSettings(engine_path=engine, max_think_ms=-1)
    with pytest.raises(ValueError):
        BotSettings(engine_path=engine, move_overhead_ms=6000)


def test_find_stockfish_explicit_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        find_stockfish(tmp_path / "nao-existe.exe")
