"""Livro de aberturas embutido (e suporte opcional a livros Polyglot)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

import chess
import chess.polyglot


@dataclass(frozen=True)
class BookLine:
    """Uma linha de aberturas em notação UCI e seu peso no sorteio."""

    moves: tuple[str, ...]
    weight: int = 1


def _line(text: str, weight: int = 1) -> BookLine:
    return BookLine(moves=tuple(text.split()), weight=weight)


# Linhas curtas e sólidas. Todas são validadas lance a lance ao construir o livro.
BUILTIN_LINES: tuple[BookLine, ...] = (
    # --- nosso bot de brancas / repertório de brancas ---
    _line("e2e4 e7e5 g1f3 b8c6 f1c4 f8c5 c2c3 g8f6 d2d3 d7d6 e1g1"),  # Italiana
    _line("e2e4 e7e5 g1f3 b8c6 f1c4 g8f6 d2d3 f8c5 c2c3 d7d6 e1g1"),  # Dois Cavalos
    _line(
        "e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1 f8e7 "
        "f1e1 b7b5 a4b3 d7d6 c2c3 e8g8 h2h3"
    ),  # Ruy Lopez fechada
    _line(
        "e2e4 e7e5 g1f3 b8c6 d2d4 e5d4 f3d4 g8f6 d4c6 b7c6 "
        "e4e5 d8e7 d1e2 f6d5 c2c4 c8a6 b2b3"
    ),  # Escocesa
    _line(
        "e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6 b1c3 a7a6 "
        "f1e2 e7e5 d4b3 f8e7 e1g1 e8g8"
    ),  # Siciliana Najdorf (6.Be2)
    _line(
        "e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6 b1c3 g7g6 "
        "c1e3 f8g7 f2f3 e8g8 d1d2 b8c6"
    ),  # Siciliana Dragão (Ataque Iugoslavo)
    _line(
        "e2e4 c7c6 d2d4 d7d5 e4e5 c8f5 g1f3 e7e6 f1e2 c6c5 e1g1 b8c6 c2c3"
    ),  # Caro-Kann Clássica
    _line(
        "e2e4 e7e6 d2d4 d7d5 b1c3 g8f6 e4e5 f6d7 f2f4 c7c5 g1f3 b8c6 f1e2"
    ),  # Francesa Steinitz
    _line(
        "e2e4 d7d6 d2d4 g8f6 b1c3 g7g6 g1f3 f8g7 f1e2 e8g8 e1g1"
    ),  # Pirc Clássica
    _line(
        "d2d4 d7d5 c2c4 e7e6 b1c3 g8f6 c1g5 f8e7 e2e3 e8g8 "
        "g1f3 h7h6 g5h4 b7b6 f1d3 c8b7"
    ),  # Gambito da Dama Ortodoxo/Tartakower
    _line(
        "d2d4 d7d5 c2c4 e7e6 b1c3 g8f6 c4d5 e6d5 c1g5 c7c6 "
        "e2e3 f8e7 g1f3 e8g8 f1d3"
    ),  # Gambito da Dama trocado
    _line(
        "d2d4 g8f6 c2c4 e7e6 g2g3 d7d5 f1g2 f8e7 g1f3 e8g8 "
        "e1g1 d5c4 d1c2 a7a6 a2a4"
    ),  # Catalã fechada
    _line(
        "d2d4 d7d5 g1f3 g8f6 c1f4 e7e6 e2e3 c7c5 c2c3 b8c6 "
        "b1d2 f8d6 f4g3 e8g8 f1d3"
    ),  # Sistema Londres
    _line(
        "d2d4 g8f6 c2c4 g7g6 b1c3 f8g7 e2e4 d7d6 f2f3 e8g8 c1e3 e7e5 d4d5"
    ),  # Índia do Rei (Sämisch)
    _line(
        "d2d4 g8f6 c2c4 g7g6 b1c3 f8g7 e2e4 d7d6 g1f3 e8g8 "
        "f1e2 e7e5 e1g1 b8c6 d4d5 c6e7"
    ),  # Índia do Rei (Clássica)
    _line(
        "d2d4 g8f6 c2c4 e7e6 b1c3 f8b4 e2e3 e8g8 f1d3 d7d5 g1f3 c7c5 e1g1"
    ),  # Nimzo-Índia Rubinstein
    _line("c2c4 c7c5 g1f3 g8f6 b1c3 b8c6 g2g3 d7d5 c4d5 f6d5 "
          "f1g2 g7g6 e1g1 f8g7 d2d3 e8g8"),  # Inglesa simétrica
    _line("g1f3 d7d5 c2c4 e7e6 g2g3 g8f6 f1g2 f8e7 e1g1 e8g8 "
          "b2b3 c7c5 c1b2 b8c6"),  # Reti
    # --- respostas de pretas (também usadas quando o bot joga de pretas) ---
    _line("e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1 f8e7"),  # Ruy Lopez
    _line("e2e4 e7e5 g1f3 b8c6 f1c4 f8c5 c2c3 g8f6 d2d3 d7d6"),  # Italiana
    _line(
        "e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6 b1c3 a7a6 "
        "f1e2 e7e5 d4b3 f8e7"
    ),  # Najdorf
    _line(
        "e2e4 d7d5 e4d5 d8d5 b1c3 d5a5 d2d4 g8f6 g1f3 c8f5 f1c4 e7e6"
    ),  # Escandinava
    _line("g1f3 d7d5 g2g3 g8f6 f1g2 e7e6 e1g1 f8e7 d2d4 e8g8"),  # Reti/Nf3
    _line(
        "c2c4 e7e5 b1c3 g8f6 g2g3 d7d5 c4d5 f6d5 f1g2 b8c6 g1f3 c8g4"
    ),  # Inglesa Four Knights
    _line(
        "d2d4 d7d5 c2c4 c7c6 g1f3 g8f6 b1c3 d5c4 a2a4 c8f5 "
        "e2e3 e7e6 f1c4 f8b4"
    ),  # Eslava
)


@dataclass
class _Node:
    children: dict[str, "_Node"] = field(default_factory=dict)
    edge_weights: dict[str, int] = field(default_factory=dict)
    terminal_weight: int = 0


class BuiltinBook:
    """Trie de linhas UCI. Só joga enquanto a partida segue exatamente uma linha."""

    def __init__(self, lines: tuple[BookLine, ...] | list[BookLine] | None = None) -> None:
        self.lines: tuple[BookLine, ...] = tuple(BUILTIN_LINES if lines is None else lines)
        self._root = _Node()
        for index, line in enumerate(self.lines):
            if line.weight <= 0:
                raise ValueError(f"Linha {index} tem peso inválido: {line.weight}")
            self._add_line(index, line)

    def _add_line(self, index: int, line: BookLine) -> None:
        board = chess.Board()
        node = self._root
        for ply, uci in enumerate(line.moves):
            try:
                move = board.parse_uci(uci)
            except ValueError as exc:
                raise ValueError(f"Linha {index}, lance {ply + 1}: UCI inválido {uci!r}.") from exc
            if move not in board.legal_moves:
                raise ValueError(
                    f"Linha {index}, lance {ply + 1}: {uci!r} é ilegal em {board.fen()}."
                )
            node.edge_weights[uci] = node.edge_weights.get(uci, 0) + line.weight
            node = node.children.setdefault(uci, _Node())
            board.push(move)
        node.terminal_weight += line.weight

    @staticmethod
    def _started_from_initial_position(board: chess.Board) -> bool:
        """Evita usar o livro para FENs arbitrárias que por acaso tenham um histórico parecido."""
        probe = chess.Board()
        for move in board.move_stack:
            try:
                parsed = probe.parse_uci(move.uci())
            except ValueError:
                return False
            if parsed not in probe.legal_moves:
                return False
            probe.push(parsed)
        return probe.fen() == board.fen()

    def choose(self, board: chess.Board, rng: random.Random) -> chess.Move | None:
        """Sorteia (por peso) o próximo lance do livro, ou None se saiu da linha."""
        if not self._started_from_initial_position(board):
            return None

        node = self._root
        for move in board.move_stack:
            uci = move.uci()
            child = node.children.get(uci)
            if child is None:
                return None
            node = child

        if not node.children:
            return None

        moves = sorted(node.children)
        weights = [node.edge_weights[move] for move in moves]
        chosen = rng.choices(moves, weights=weights, k=1)[0]
        try:
            move = board.parse_uci(chosen)
        except ValueError:
            return None
        return move if move in board.legal_moves else None

    def __len__(self) -> int:
        return len(self.lines)


def choose_from_polyglot(
    reader: chess.polyglot.MemoryMappedReader,
    board: chess.Board,
    rng: random.Random,
) -> chess.Move | None:
    """Sorteia um lance de um livro Polyglot (.bin), ignorando lances ilegais."""
    candidates: list[tuple[chess.Move, int]] = []
    try:
        entries = list(reader.find_all(board))
    except (KeyError, IndexError):
        entries = []
    for entry in entries:
        move = entry.move
        if move in board.legal_moves:
            candidates.append((move, max(1, int(entry.weight))))
    if not candidates:
        return None
    weights = [weight for _, weight in candidates]
    return rng.choices(candidates, weights=weights, k=1)[0][0]
