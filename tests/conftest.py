from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chessbot.config import find_stockfish  # noqa: E402


@pytest.fixture(scope="session")
def stockfish_path() -> Path:
    try:
        return find_stockfish()
    except FileNotFoundError as exc:
        pytest.skip(str(exc))
