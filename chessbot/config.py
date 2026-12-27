"""Configuração compartilhada pelo bot UCI e pela arena de partidas."""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

BOT_NAME = "RapidBot"
BOT_VERSION = "1.0.0"
BOT_ID = f"{BOT_NAME} {BOT_VERSION}"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PROJECT_ROOT / "engine"
DEFAULT_GAMES_DIR = PROJECT_ROOT / "games"

STOCKFISH_MIN_ELO = 1320
STOCKFISH_MAX_ELO = 3190
DEFAULT_OPPONENT_ELO = 2800

DEFAULT_THREADS_CAP = 16
DEFAULT_HASH_MB = 512
DEFAULT_MAX_THINK_MS = 2000


def default_threads() -> int:
    """Metade dos processadores lógicos, limitada a 16 (evita saturar PCs pequenos)."""
    logical = os.cpu_count() or 2
    return min(DEFAULT_THREADS_CAP, max(1, logical // 2))


def find_stockfish(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Localiza o executável do Stockfish.

    Ordem: caminho explícito, variável STOCKFISH_PATH, pasta engine/ do projeto,
    PATH do sistema. Lança FileNotFoundError com instruções se não encontrar.
    """
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            return path.resolve()
        raise FileNotFoundError(f"Executável do Stockfish não encontrado em: {path}")

    candidates: list[Path] = []
    env_path = os.environ.get("STOCKFISH_PATH")
    if env_path:
        candidates.append(Path(env_path).expanduser())
    candidates.extend([ENGINE_DIR / "stockfish.exe", ENGINE_DIR / "stockfish"])

    if ENGINE_DIR.is_dir():
        candidates.extend(sorted(ENGINE_DIR.rglob("stockfish*.exe")))
        candidates.extend(sorted(p for p in ENGINE_DIR.rglob("stockfish") if p.is_file()))

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    from_path = shutil.which("stockfish")
    if from_path:
        return Path(from_path).resolve()

    raise FileNotFoundError(
        "Stockfish não encontrado. Rode `python setup_engine.py` na raiz do projeto "
        "ou informe o caminho com --engine / variável STOCKFISH_PATH."
    )


@dataclass
class BotSettings:
    """Força e comportamento do nosso bot (lado Stockfish de força total)."""

    engine_path: Path
    threads: int = field(default_factory=default_threads)
    hash_mb: int = DEFAULT_HASH_MB
    move_overhead_ms: int = 30
    max_think_ms: int = DEFAULT_MAX_THINK_MS
    own_book: bool = True
    book_file: str = ""

    def __post_init__(self) -> None:
        self.engine_path = Path(self.engine_path)
        if not 1 <= self.threads <= 1024:
            raise ValueError("Threads deve estar entre 1 e 1024.")
        if not 16 <= self.hash_mb <= 33_554_432:
            raise ValueError("Hash deve estar entre 16 e 33554432 MB.")
        if not 0 <= self.move_overhead_ms <= 5000:
            raise ValueError("Move Overhead deve estar entre 0 e 5000 ms.")
        if not 0 <= self.max_think_ms <= 60_000:
            raise ValueError("Max Think Time deve estar entre 0 e 60000 ms.")

    def backend_options(self) -> dict[str, object]:
        """Opções enviadas ao Stockfish que roda por trás do RapidBot."""
        return {
            "Threads": self.threads,
            "Hash": self.hash_mb,
            "Move Overhead": self.move_overhead_ms,
            "Ponder": False,
            "MultiPV": 1,
            "UCI_LimitStrength": False,
            "Skill Level": 20,
        }


@dataclass(frozen=True)
class OpponentSettings:
    """Configuração do Stockfish adversário.

    elo=None joga em força total (sem UCI_LimitStrength). Um valor entre 1320 e
    3190 usa o limitador oficial de força do Stockfish.
    """

    engine_path: Path
    elo: int | None = DEFAULT_OPPONENT_ELO
    threads: int = 1
    hash_mb: int = 64
    move_overhead_ms: int = 10

    def __post_init__(self) -> None:
        if self.elo is not None and not STOCKFISH_MIN_ELO <= self.elo <= STOCKFISH_MAX_ELO:
            raise ValueError(
                f"Elo do adversário deve estar entre {STOCKFISH_MIN_ELO} e "
                f"{STOCKFISH_MAX_ELO}, ou None para força total."
            )
        if not 1 <= self.threads <= 1024:
            raise ValueError("Threads do adversário deve estar entre 1 e 1024.")
        if not 16 <= self.hash_mb <= 33_554_432:
            raise ValueError("Hash do adversário deve estar entre 16 e 33554432 MB.")
        if not 0 <= self.move_overhead_ms <= 5000:
            raise ValueError("Move Overhead do adversário deve estar entre 0 e 5000 ms.")

    @property
    def full_strength(self) -> bool:
        return self.elo is None

    def backend_options(self) -> dict[str, object]:
        options: dict[str, object] = {
            "Threads": self.threads,
            "Hash": self.hash_mb,
            "Move Overhead": self.move_overhead_ms,
            "Ponder": False,
            "MultiPV": 1,
        }
        if self.elo is None:
            options["UCI_LimitStrength"] = False
            options["Skill Level"] = 20
        else:
            options["UCI_LimitStrength"] = True
            options["UCI_Elo"] = self.elo
            options["Skill Level"] = 20
        return options

    def display_name(self, engine_name: str = "Stockfish") -> str:
        cores = f"{self.threads} thread" + ("s" if self.threads != 1 else "")
        if self.elo is None:
            return f"{engine_name} (força total, {cores})"
        return f"{engine_name} (UCI_Elo {self.elo}, {cores})"

    def slug(self) -> str:
        return "full" if self.elo is None else f"elo{self.elo}"


@dataclass(frozen=True)
class TimeControl:
    """Controle de tempo com relógio inicial e incremento por lance (em ms)."""

    initial_ms: int
    increment_ms: int = 0

    def __post_init__(self) -> None:
        if self.initial_ms <= 0:
            raise ValueError("O tempo inicial deve ser maior que zero.")
        if self.increment_ms < 0:
            raise ValueError("O incremento não pode ser negativo.")

    @classmethod
    def parse(cls, text: str) -> "TimeControl":
        """Aceita formatos como '10+0', '15+10', '3+2' ou '0.25+0' (minutos+segundos)."""
        match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(?:\+\s*(\d+(?:[.,]\d+)?))?\s*", text)
        if not match:
            raise ValueError(f"Controle de tempo inválido: {text!r}. Use, por exemplo, 10+0.")
        minutes = float(match.group(1).replace(",", "."))
        seconds = float((match.group(2) or "0").replace(",", "."))
        initial_ms = int(round(minutes * 60_000))
        increment_ms = int(round(seconds * 1000))
        if initial_ms <= 0:
            raise ValueError("O tempo inicial deve ser maior que zero.")
        return cls(initial_ms=initial_ms, increment_ms=increment_ms)

    @property
    def label(self) -> str:
        minutes = f"{self.initial_ms / 60_000:.3f}".rstrip("0").rstrip(".")
        seconds = f"{self.increment_ms / 1000:.3f}".rstrip("0").rstrip(".")
        return f"{minutes}+{seconds}"


def format_clock(ms: float) -> str:
    """Formato PGN de relógio, por exemplo 0:09:58.3."""
    clamped = max(0, int(ms))
    tenths_total = clamped // 100
    tenths = tenths_total % 10
    total_seconds = tenths_total // 10
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{tenths}"


def format_seconds(ms: float) -> str:
    return f"{max(0.0, ms) / 1000:.1f}s"
