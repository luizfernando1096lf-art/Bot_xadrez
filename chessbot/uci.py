"""Wrapper UCI do RapidBot.

O RapidBot fala UCI com a interface (Arena, CuteChess, Banksia, etc.) e delega a
busca ao Stockfish 19 em força total. Ele acrescenta livro de aberturas, opção de
teto de tempo por lance e um relógio de segurança. Nenhuma opção de limitação de
força é exposta ao adversário.
"""

from __future__ import annotations

import argparse
import queue
import random
import re
import sys
import threading
from pathlib import Path
from typing import Sequence

import chess
import chess.polyglot

from .book import BuiltinBook, choose_from_polyglot
from .config import (
    BOT_NAME,
    BOT_VERSION,
    DEFAULT_HASH_MB,
    DEFAULT_MAX_THINK_MS,
    STOCKFISH_MAX_ELO,
    BotSettings,
    default_threads,
    find_stockfish,
)
from .engine import EngineCrashed, EngineError, EngineTimeout, UCIEngine

_SETOPTION_RE = re.compile(
    r"^setoption\s+name\s+(.+?)(?:\s+value(?:\s+(.*))?)?\s*$",
    re.IGNORECASE,
)


class RapidBotUCI:
    """Máquina de estados UCI do bot."""

    def __init__(self, settings: BotSettings, seed: int | None = None) -> None:
        self.settings = settings
        self._rng = random.Random(seed)
        self._commands: queue.Queue[str | None] = queue.Queue()
        self._book = BuiltinBook()
        self._polyglot: chess.polyglot.MemoryMappedReader | None = None
        self._polyglot_path = ""
        self._position_line = "position startpos"
        self._board = chess.Board()
        self.searching = False

        self.backend = UCIEngine(settings.engine_path, name="Stockfish backend")
        try:
            self.backend.initialize(settings.backend_options(), timeout=30.0)
            self.backend_name = self.backend.id_name or "Stockfish"
            if settings.book_file:
                self._load_polyglot(settings.book_file)
        except Exception:
            self.backend.close()
            self._close_polyglot()
            raise

    # ------------------------------------------------------------------ saída
    @staticmethod
    def _out(line: str) -> None:
        try:
            print(line, flush=True)
        except OSError as exc:
            # A interface fechou o pipe (saiu ou foi encerrada).
            raise SystemExit(0) from exc

    # ------------------------------------------------------------------ livro
    def _close_polyglot(self) -> None:
        if self._polyglot is not None:
            try:
                self._polyglot.close()
            except (OSError, ValueError):
                pass
        self._polyglot = None
        self._polyglot_path = ""

    def _load_polyglot(self, raw_path: str) -> None:
        path = raw_path.strip()
        if path in ("", "<empty>"):
            self._close_polyglot()
            return
        reader = chess.polyglot.open_reader(path)
        self._close_polyglot()
        self._polyglot = reader
        self._polyglot_path = path

    def _choose_book_move(self) -> chess.Move | None:
        if not self.settings.own_book:
            return None
        if self._polyglot is not None:
            move = choose_from_polyglot(self._polyglot, self._board, self._rng)
            if move is not None:
                return move
        return self._book.choose(self._board, self._rng)

    # ------------------------------------------------------------------ UCI
    def _send_uci(self) -> None:
        self._out(f"id name {BOT_NAME} {BOT_VERSION}")
        self._out("id author Bot_xadrez")
        self._out(
            f"option name Threads type spin default {self.settings.threads} min 1 max 1024"
        )
        self._out(
            f"option name Hash type spin default {self.settings.hash_mb} "
            f"min 16 max 33554432"
        )
        self._out(
            f"option name Move Overhead type spin default {self.settings.move_overhead_ms} "
            f"min 0 max 5000"
        )
        self._out(
            f"option name Max Think Time type spin default {self.settings.max_think_ms} "
            f"min 0 max 60000"
        )
        self._out(
            f"option name OwnBook type check default "
            f"{'true' if self.settings.own_book else 'false'}"
        )
        self._out("option name BookFile type string default <empty>")
        self._out("uciok")

    def _handle_isready_idle(self) -> None:
        try:
            self.backend.send("isready")
            self.backend.read_until(
                lambda line: line.strip() == "readyok",
                timeout=90.0,
                on_line=lambda line: (
                    self._out(line)
                    if line.strip() and line.strip() != "readyok"
                    else None
                ),
            )
            self._out("readyok")
        except EngineError as exc:
            self._out(f"info string backend indisponível: {exc}")
            self._out("readyok")

    @staticmethod
    def _parse_bool(value: str) -> bool:
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"valor booleano inválido: {value!r}")

    def _handle_setoption(self, command: str) -> None:
        if self.searching:
            self._out("info string setoption ignorado durante busca")
            return
        match = _SETOPTION_RE.match(command)
        if not match:
            return
        raw_name = match.group(1).strip()
        value = (match.group(2) or "").strip()
        name = raw_name.lower()

        try:
            if name == "threads":
                number = int(value)
                if not 1 <= number <= 1024:
                    raise ValueError("Threads deve estar entre 1 e 1024")
                self.settings.threads = number
                self.backend.setoption("Threads", number)
            elif name == "hash":
                number = int(value)
                if not 16 <= number <= 33_554_432:
                    raise ValueError("Hash deve estar entre 16 e 33554432")
                self.settings.hash_mb = number
                self.backend.setoption("Hash", number)
            elif name == "move overhead":
                number = int(value)
                if not 0 <= number <= 5000:
                    raise ValueError("Move Overhead deve estar entre 0 e 5000")
                self.settings.move_overhead_ms = number
                self.backend.setoption("Move Overhead", number)
            elif name == "max think time":
                number = int(value)
                if not 0 <= number <= 60_000:
                    raise ValueError("Max Think Time deve estar entre 0 e 60000")
                self.settings.max_think_ms = number
            elif name == "ownbook":
                self.settings.own_book = self._parse_bool(value)
            elif name == "bookfile":
                try:
                    self._load_polyglot(value)
                except (OSError, ValueError) as exc:
                    self._out(f"info string BookFile inválido: {exc}")
                    return
                self.settings.book_file = "" if value in ("", "<empty>") else value
            # Opções desconhecidas são ignoradas: o RapidBot não aceita limites de força.
        except (ValueError, EngineError) as exc:
            self._out(f"info string setoption {raw_name} inválido: {exc}")

    def _handle_position(self, command: str) -> None:
        tokens = command.split()
        try:
            if len(tokens) < 2:
                raise ValueError("comando position incompleto")
            if tokens[1].lower() == "startpos":
                board = chess.Board()
                index = 2
            elif tokens[1].lower() == "fen":
                try:
                    moves_index = next(
                        i for i in range(2, len(tokens)) if tokens[i].lower() == "moves"
                    )
                except StopIteration:
                    moves_index = len(tokens)
                fen = " ".join(tokens[2:moves_index])
                board = chess.Board(fen)
                index = moves_index
            else:
                raise ValueError("position deve usar startpos ou fen")

            if index < len(tokens):
                if tokens[index].lower() != "moves":
                    raise ValueError(f"token inesperado em position: {tokens[index]!r}")
                for uci in tokens[index + 1 :]:
                    try:
                        move = board.parse_uci(uci)
                    except ValueError as exc:
                        raise ValueError(f"lance inválido {uci!r}") from exc
                    if move not in board.legal_moves:
                        raise ValueError(f"lance ilegal {uci!r}")
                    board.push(move)
        except ValueError as exc:
            self._out(f"info string position inválida: {exc}")
            return

        self._board = board
        self._position_line = " ".join(tokens)

    def _with_think_cap(self, go_command: str) -> str:
        """Adiciona um teto de tempo por lance quando o relógio está confortável."""
        cap = self.settings.max_think_ms
        if cap <= 0:
            return go_command

        tokens = go_command.split()
        params = tokens[1:]
        lower = [token.lower() for token in params]
        # Não interfere em buscas de análise, modo ponder ou limites explícitos.
        if any(
            keyword in lower
            for keyword in (
                "movetime",
                "infinite",
                "depth",
                "nodes",
                "mate",
                "perft",
                "searchmoves",
                "ponder",
            )
        ):
            return go_command

        def int_param(key: str) -> int | None:
            try:
                return int(params[lower.index(key) + 1])
            except (ValueError, IndexError):
                return None

        remaining = int_param("wtime" if self._board.turn == chess.WHITE else "btime")
        if remaining is None or remaining <= 0:
            return go_command
        # Em apuros de tempo, deixa o time manager do Stockfish decidir.
        if remaining <= max(250, 4 * self.settings.move_overhead_ms):
            return go_command

        budget = min(cap, max(1, remaining // 2))
        return f"{go_command} movetime {budget}"

    def _search_loop(self) -> bool:
        """Processa a busca em andamento. Retorna False quando o wrapper deve sair."""
        self.searching = True
        stop_sent = False
        try:
            while True:
                # Primeiro, comandos da interface (stop, quit, isready).
                while True:
                    try:
                        raw = self._commands.get_nowait()
                    except queue.Empty:
                        break
                    if raw is None:
                        return False
                    command = raw.strip()
                    if not command:
                        continue
                    lowered = command.lower()
                    if lowered == "stop":
                        if not stop_sent:
                            self.backend.send("stop")
                            stop_sent = True
                    elif lowered == "ponderhit":
                        self.backend.send("ponderhit")
                    elif lowered == "isready":
                        # A UCI exige resposta imediata mesmo durante a busca.
                        self._out("readyok")
                    elif lowered == "quit":
                        return False
                    # position/setoption/ucinewgame durante busca são violações
                    # de protocolo; são ignorados.

                try:
                    line = self.backend.read_line(timeout=0.02)
                except EngineTimeout:
                    continue
                except EngineCrashed as exc:
                    self._out(f"info string backend encerrou durante a busca: {exc}")
                    self._out("bestmove 0000")
                    return False

                if line.startswith("bestmove"):
                    self._out(line)
                    return True
                self._out(line)
        finally:
            self.searching = False

    def _handle_go(self, go_command: str) -> bool:
        tokens = go_command.split()
        params = [token.lower() for token in tokens[1:]]
        # Livro só é usado em partidas; em análise (go infinite/depth/nodes/...)
        # o comportamento precisa ser o de um motor de análise normal.
        analysis_mode = any(
            keyword in params
            for keyword in ("infinite", "depth", "nodes", "mate", "perft", "searchmoves")
        )

        if not analysis_mode:
            book_move = self._choose_book_move()
            if book_move is not None:
                uci = book_move.uci()
                self._out(f"info string book move {uci}")
                self._out(f"bestmove {uci}")
                return True

        try:
            self.backend.send(self._position_line)
            self.backend.send(self._with_think_cap(go_command))
        except EngineError as exc:
            self._out(f"info string backend indisponível: {exc}")
            self._out("bestmove 0000")
            return False
        return self._search_loop()

    def _handle_command(self, raw: str) -> bool:
        command = raw.strip()
        if not command:
            return True
        lowered = command.lower()

        if lowered == "uci":
            self._send_uci()
        elif lowered == "isready":
            self._handle_isready_idle()
        elif lowered == "ucinewgame":
            self._board = chess.Board()
            self._position_line = "position startpos"
            try:
                self.backend.send("ucinewgame")
            except EngineError as exc:
                self._out(f"info string backend indisponível: {exc}")
                return False
        elif lowered.startswith("setoption"):
            self._handle_setoption(command)
        elif lowered == "position" or lowered.startswith("position "):
            self._handle_position(command)
        elif lowered == "go" or lowered.startswith("go "):
            return self._handle_go(command)
        elif lowered.startswith("debug"):
            pass
        elif lowered == "quit":
            return False
        # stop/ponderhit quando não há busca são ignorados.
        return True

    def _stdin_loop(self) -> None:
        try:
            for line in sys.stdin:
                self._commands.put(line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            self._commands.put(None)

    def run(self) -> None:
        reader = threading.Thread(
            target=self._stdin_loop, name="stdin-reader", daemon=True
        )
        reader.start()
        while True:
            raw = self._commands.get()
            if raw is None:
                break
            if not self._handle_command(raw):
                break

    def close(self) -> None:
        self._close_polyglot()
        self.backend.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bot_uci.py",
        description=(
            "RapidBot: bot UCI com backend Stockfish 19 em força total, livro de "
            "aberturas e teto de tempo por lance."
        ),
    )
    parser.add_argument("--engine", help="Caminho do executável do Stockfish.")
    parser.add_argument(
        "--threads", type=int, default=default_threads(), help="Threads do Stockfish."
    )
    parser.add_argument(
        "--hash", type=int, default=DEFAULT_HASH_MB, help="Hash do Stockfish em MB."
    )
    parser.add_argument(
        "--max-time",
        type=int,
        default=DEFAULT_MAX_THINK_MS,
        help="Teto de tempo por lance em ms (0 desliga).",
    )
    parser.add_argument(
        "--overhead", type=int, default=30, help="Move Overhead em ms."
    )
    parser.add_argument("--book", default="", help="Livro Polyglot .bin opcional.")
    parser.add_argument("--no-book", action="store_true", help="Desliga o livro.")
    parser.add_argument("--seed", type=int, default=None, help="Semente do sorteio do livro.")
    return parser


def _validate_args(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if not 1 <= args.threads <= 1024:
        parser.error("--threads deve estar entre 1 e 1024")
    if not 16 <= args.hash <= 33_554_432:
        parser.error("--hash deve estar entre 16 e 33554432")
    if not 0 <= args.max_time <= 60_000:
        parser.error("--max-time deve estar entre 0 e 60000")
    if not 0 <= args.overhead <= 5000:
        parser.error("--overhead deve estar entre 0 e 5000")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _validate_args(args, parser)

    try:
        engine_path = find_stockfish(args.engine)
        settings = BotSettings(
            engine_path=engine_path,
            threads=args.threads,
            hash_mb=args.hash,
            move_overhead_ms=args.overhead,
            max_think_ms=args.max_time,
            own_book=not args.no_book,
            book_file=args.book,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"RapidBot: {exc}", file=sys.stderr)
        return 2

    try:
        bot = RapidBotUCI(settings, seed=args.seed)
    except Exception as exc:  # erro de inicialização do backend/livro
        print(f"RapidBot: falha ao iniciar: {exc}", file=sys.stderr)
        return 3

    try:
        bot.run()
    finally:
        bot.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
