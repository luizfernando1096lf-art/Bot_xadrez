"""Arena local: RapidBot (UCI) contra Stockfish em partidas rápidas com relógio."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence

import chess
import chess.pgn

from .config import (
    BOT_ID,
    BOT_NAME,
    BOT_VERSION,
    DEFAULT_GAMES_DIR,
    DEFAULT_HASH_MB,
    DEFAULT_MAX_THINK_MS,
    DEFAULT_OPPONENT_ELO,
    PROJECT_ROOT,
    BotSettings,
    OpponentSettings,
    TimeControl,
    default_threads,
    find_stockfish,
    format_clock,
    format_seconds,
)
from .engine import EngineError, EngineTimeout, UCIEngine

FLAG_GRACE_MS = 20.0
BOT_SCRIPT = PROJECT_ROOT / "bot_uci.py"

REASON_PT = {
    "checkmate": "xeque-mate",
    "stalemate": "afogamento",
    "insufficient material": "material insuficiente",
    "50-move rule": "regra dos 50 lances",
    "75-move rule": "regra dos 75 lances",
    "threefold repetition": "tripla repetição",
    "fivefold repetition": "repetição quíntupla",
    "timeout": "tempo esgotado",
    "illegal move": "lance ilegal",
    "no legal move": "sem lance legal",
    "engine crash": "motor encerrou inesperadamente",
}


@dataclass
class GameResult:
    round: int
    bot_color: str
    result: str
    bot_score: float
    bot_win: bool
    draw: bool
    reason: str
    pgn_termination: str
    moves: int
    pgn_path: str
    bot_name: str
    opponent_name: str
    bot_time_used_ms: int
    opponent_time_used_ms: int
    book_moves: int
    error: str | None = None


@dataclass
class _GameState:
    result: str
    bot_score: float
    bot_win: bool
    draw: bool
    reason: str
    pgn_termination: str


def _bot_command(settings: BotSettings, seed: int | None = None) -> list[str]:
    command = [
        sys.executable,
        str(BOT_SCRIPT),
        "--engine",
        str(settings.engine_path),
        "--threads",
        str(settings.threads),
        "--hash",
        str(settings.hash_mb),
        "--max-time",
        str(settings.max_think_ms),
        "--overhead",
        str(settings.move_overhead_ms),
    ]
    if not settings.own_book:
        command.append("--no-book")
    if settings.book_file:
        command.extend(["--book", settings.book_file])
    if seed is not None:
        command.extend(["--seed", str(seed)])
    return command


def _termination_label(termination: chess.Termination) -> str:
    mapping = {
        chess.Termination.CHECKMATE: "checkmate",
        chess.Termination.STALEMATE: "stalemate",
        chess.Termination.INSUFFICIENT_MATERIAL: "insufficient material",
        chess.Termination.SEVENTYFIVE_MOVES: "75-move rule",
        chess.Termination.FIVEFOLD_REPETITION: "fivefold repetition",
        chess.Termination.FIFTY_MOVES: "50-move rule",
        chess.Termination.THREEFOLD_REPETITION: "threefold repetition",
    }
    return mapping.get(termination, termination.name.lower())


def _state_from_outcome(outcome: chess.Outcome, bot_color: chess.Color) -> _GameState:
    reason = _termination_label(outcome.termination)
    if outcome.winner is None:
        return _GameState(
            result="1/2-1/2",
            bot_score=0.5,
            bot_win=False,
            draw=True,
            reason=reason,
            pgn_termination="Normal",
        )
    if outcome.winner == bot_color:
        result = "1-0" if bot_color == chess.WHITE else "0-1"
        return _GameState(result, 1.0, True, False, reason, "Normal")
    result = "0-1" if bot_color == chess.WHITE else "1-0"
    return _GameState(result, 0.0, False, False, reason, "Normal")


def _state_from_forfeit(
    loser: chess.Color,
    bot_color: chess.Color,
    reason: str,
    pgn_termination: str,
) -> _GameState:
    winner = not loser
    result = "1-0" if winner == chess.WHITE else "0-1"
    bot_won = winner == bot_color
    return _GameState(
        result=result,
        bot_score=1.0 if bot_won else 0.0,
        bot_win=bot_won,
        draw=False,
        reason=reason,
        pgn_termination=pgn_termination,
    )


def _format_seconds_tag(ms: int) -> str:
    seconds = ms / 1000.0
    if seconds.is_integer():
        return str(int(seconds))
    return f"{seconds:.3f}".rstrip("0").rstrip(".")


def _pgn_time_control(tc: TimeControl) -> str:
    return f"{_format_seconds_tag(tc.initial_ms)}+{_format_seconds_tag(tc.increment_ms)}"


def _game_stem(match_id: str, round_number: int, tc: TimeControl, opponent: OpponentSettings) -> str:
    return f"{match_id}_g{round_number:02d}_{tc.label}_vs_{opponent.slug()}"


def _safe_int(value: float) -> int:
    return int(round(max(0.0, value)))


def play_game(
    settings: BotSettings,
    opponent: OpponentSettings,
    time_control: TimeControl,
    bot_color: chess.Color,
    *,
    round_number: int = 1,
    output_dir: str | Path | None = None,
    match_id: str | None = None,
    seed: int | None = None,
    verbose: bool = True,
) -> GameResult:
    """Joga uma partida completa e grava o PGN. O relógio é controlado pela arena."""
    if bot_color not in (chess.WHITE, chess.BLACK):
        raise ValueError("bot_color deve ser chess.WHITE ou chess.BLACK.")
    if not BOT_SCRIPT.is_file():
        raise FileNotFoundError(f"Wrapper UCI não encontrado: {BOT_SCRIPT}")

    output_path = Path(output_dir) if output_dir is not None else DEFAULT_GAMES_DIR
    output_path.mkdir(parents=True, exist_ok=True)
    match_id = match_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    pgn_path = output_path / f"{_game_stem(match_id, round_number, time_control, opponent)}.pgn"

    bot: UCIEngine | None = None
    opp: UCIEngine | None = None

    try:
        bot = UCIEngine(
            _bot_command(settings, seed=seed),
            cwd=PROJECT_ROOT,
            name="RapidBot",
        )
        bot.initialize(timeout=45.0)
        opp = UCIEngine(opponent.engine_path, name="Stockfish adversário")
        opp.initialize(opponent.backend_options(), timeout=30.0)

        bot_name = bot.id_name or BOT_ID
        opp_engine_name = opp.id_name or "Stockfish"
        opp_name = opponent.display_name(opp_engine_name)
        bot_display = f"{bot_name} [{settings.threads}t/{settings.hash_mb}MB]"

        if verbose:
            color_text = "brancas" if bot_color == chess.WHITE else "pretas"
            print(
                f"\n--- Partida {round_number}: {bot_name} ({color_text}) vs {opp_name} | "
                f"{time_control.label} ---",
                flush=True,
            )

        board = chess.Board()
        clocks_ms: dict[chess.Color, float] = {
            chess.WHITE: float(time_control.initial_ms),
            chess.BLACK: float(time_control.initial_ms),
        }
        used_ms: dict[chess.Color, float] = {chess.WHITE: 0.0, chess.BLACK: 0.0}
        played_moves: list[str] = []
        book_moves = 0

        game = chess.pgn.Game()
        game.headers["Event"] = "Rapid Match: RapidBot vs Stockfish"
        game.headers["Site"] = "Local"
        game.headers["Date"] = date.today().strftime("%Y.%m.%d")
        game.headers["Round"] = str(round_number)
        game.headers["White"] = bot_display if bot_color == chess.WHITE else opp_name
        game.headers["Black"] = opp_name if bot_color == chess.WHITE else bot_display
        game.headers["TimeControl"] = _pgn_time_control(time_control)
        node: chess.pgn.GameNode = game

        state: _GameState | None = None
        error_text: str | None = None

        while state is None:
            outcome = board.outcome(claim_draw=True)
            if outcome is not None:
                state = _state_from_outcome(outcome, bot_color)
                break

            side = board.turn
            is_bot = side == bot_color
            engine = bot if is_bot else opp
            remaining = clocks_ms[side]

            # Relógio chegou a zero sem lance completo.
            if remaining <= 0:
                losing = "RapidBot" if is_bot else opp_name
                state = _state_from_forfeit(side, bot_color, "timeout", "Time forfeit")
                if verbose:
                    print(f"  Tempo esgotado para {losing}.", flush=True)
                break

            position_command = "position startpos"
            if played_moves:
                position_command += " moves " + " ".join(played_moves)
            go_command = (
                f"go wtime {_safe_int(clocks_ms[chess.WHITE])} "
                f"btime {_safe_int(clocks_ms[chess.BLACK])} "
                f"winc {time_control.increment_ms} binc {time_control.increment_ms}"
            )

            bestmove_line: str | None = None
            from_book = False
            search_started: float | None = None
            try:
                engine.send(position_command)
                search_started = time.perf_counter()
                engine.send(go_command)
                deadline = search_started + (remaining + FLAG_GRACE_MS) / 1000.0
                while True:
                    time_left = deadline - time.perf_counter()
                    if time_left <= 0:
                        raise EngineTimeout(f"{engine.name} excedeu o relógio.")
                    line = engine.read_line(timeout=time_left)
                    if line.startswith("bestmove"):
                        bestmove_line = line
                        break
                    if is_bot and line.startswith("info string book move"):
                        from_book = True
            except EngineTimeout:
                elapsed_ms = (
                    (time.perf_counter() - search_started) * 1000.0
                    if search_started is not None
                    else remaining
                )
                used_ms[side] += min(elapsed_ms, remaining)
                engine.stop()
                state = _state_from_forfeit(side, bot_color, "timeout", "Time forfeit")
                if verbose:
                    print(
                        f"  Tempo esgotado para {'RapidBot' if is_bot else opp_name} "
                        f"(limite {format_seconds(remaining)}).",
                        flush=True,
                    )
                break
            except EngineError as exc:
                elapsed_ms = (
                    (time.perf_counter() - search_started) * 1000.0
                    if search_started is not None
                    else 0.0
                )
                used_ms[side] += min(elapsed_ms, remaining)
                error_text = str(exc)
                state = _state_from_forfeit(side, bot_color, "engine crash", "Abandoned")
                if verbose:
                    print(
                        f"  Motor {'RapidBot' if is_bot else opp_name} falhou: {exc}",
                        flush=True,
                    )
                break

            assert bestmove_line is not None
            elapsed_ms = max(0.0, (time.perf_counter() - (search_started or time.perf_counter())) * 1000.0)
            used_ms[side] += elapsed_ms
            remaining_after = remaining - elapsed_ms

            # O lance só conta se foi entregue antes de o relógio estourar (com folga mínima).
            if remaining_after < -FLAG_GRACE_MS:
                state = _state_from_forfeit(side, bot_color, "timeout", "Time forfeit")
                if verbose:
                    print(
                        f"  Tempo esgotado para {'RapidBot' if is_bot else opp_name}.",
                        flush=True,
                    )
                break

            tokens = bestmove_line.split()
            move_token = tokens[1] if len(tokens) >= 2 else ""
            if move_token in ("", "0000", "(none)"):
                state = _state_from_forfeit(side, bot_color, "no legal move", "Rules infraction")
                if verbose:
                    print(
                        f"  Motor {'RapidBot' if is_bot else opp_name} não informou lance.",
                        flush=True,
                    )
                break

            try:
                move = board.parse_uci(move_token)
            except ValueError:
                move = None
            if move is None or move not in board.legal_moves:
                state = _state_from_forfeit(side, bot_color, "illegal move", "Rules infraction")
                if verbose:
                    print(
                        f"  Motor {'RapidBot' if is_bot else opp_name} devolveu lance ilegal: "
                        f"{move_token}",
                        flush=True,
                    )
                break

            clocks_ms[side] = max(0.0, remaining_after) + time_control.increment_ms
            san = board.san(move)
            fullmove = board.fullmove_number
            board.push(move)
            node = node.add_variation(move)
            node.comments = [f"[%clk {format_clock(clocks_ms[side])}]"]
            played_moves.append(move.uci())
            if from_book:
                book_moves += 1

            if verbose:
                prefix = f"{fullmove}. {san}" if side == chess.WHITE else f"{fullmove}... {san}"
                actor = "RapidBot" if is_bot else "Stockfish"
                book_tag = " livro" if from_book else ""
                print(
                    f"{prefix:<12} {actor:<9} {format_seconds(elapsed_ms):>7}"
                    f"{book_tag:<6} | {actor}: {format_seconds(clocks_ms[side])} "
                    f"| adversário: {format_seconds(clocks_ms[not side])}",
                    flush=True,
                )

        assert state is not None
        game.headers["Result"] = state.result
        game.headers["Termination"] = state.pgn_termination

        exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=True)
        pgn_text = game.accept(exporter)
        pgn_path.write_text(pgn_text, encoding="utf-8")

        if verbose:
            reason_pt = REASON_PT.get(state.reason, state.reason)
            print(
                f"  Fim: {state.result} ({reason_pt}) em {board.ply()} lances | "
                f"RapidBot {format_seconds(used_ms[bot_color])} usado(s), "
                f"Stockfish {format_seconds(used_ms[not bot_color])} usado(s) | PGN: {pgn_path}",
                flush=True,
            )

        return GameResult(
            round=round_number,
            bot_color="white" if bot_color == chess.WHITE else "black",
            result=state.result,
            bot_score=state.bot_score,
            bot_win=state.bot_win,
            draw=state.draw,
            reason=state.reason,
            pgn_termination=state.pgn_termination,
            moves=board.ply(),
            pgn_path=str(pgn_path),
            bot_name=bot_name,
            opponent_name=opp_name,
            bot_time_used_ms=_safe_int(used_ms[bot_color]),
            opponent_time_used_ms=_safe_int(used_ms[not bot_color]),
            book_moves=book_moves,
            error=error_text,
        )
    finally:
        if opp is not None:
            opp.close()
        if bot is not None:
            bot.close()


def _color_for_game(index: int, color_mode: str) -> chess.Color:
    if color_mode == "alternate":
        return chess.WHITE if index % 2 == 0 else chess.BLACK
    if color_mode == "white":
        return chess.WHITE
    if color_mode == "black":
        return chess.BLACK
    raise ValueError("color_mode deve ser 'alternate', 'white' ou 'black'.")


def _unique_match_id(output_dir: Path) -> str:
    base = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = base
    counter = 2
    while (output_dir / f"{candidate}_summary.json").exists():
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def run_match(
    settings: BotSettings,
    opponent: OpponentSettings,
    time_control: TimeControl,
    *,
    games: int = 2,
    color_mode: str = "alternate",
    output_dir: str | Path | None = None,
    seed: int | None = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Disputa uma série de partidas e grava PGNs + resumo JSON."""
    if games < 1:
        raise ValueError("O número de partidas deve ser pelo menos 1.")
    if color_mode not in ("alternate", "white", "black"):
        raise ValueError("color_mode deve ser 'alternate', 'white' ou 'black'.")

    output_path = Path(output_dir) if output_dir is not None else DEFAULT_GAMES_DIR
    output_path.mkdir(parents=True, exist_ok=True)
    match_id = _unique_match_id(output_path)

    if verbose:
        print("=" * 78)
        print(f" {BOT_NAME} {BOT_VERSION} vs {opponent.display_name('Stockfish')}")
        print(
            f" Ritmo: {time_control.label} | partidas: {games} | cores do bot: {color_mode}"
        )
        print(
            f" RapidBot: {settings.threads} threads, hash {settings.hash_mb} MB, "
            f"teto {settings.max_think_ms} ms/lance, livro={'sim' if settings.own_book else 'não'}"
        )
        print("=" * 78, flush=True)

    results: list[GameResult] = []
    for index in range(games):
        bot_color = _color_for_game(index, color_mode)
        result = play_game(
            settings,
            opponent,
            time_control,
            bot_color,
            round_number=index + 1,
            output_dir=output_path,
            match_id=match_id,
            seed=None if seed is None else seed + index,
            verbose=verbose,
        )
        results.append(result)

    bot_wins = sum(1 for result in results if result.bot_win)
    draws = sum(1 for result in results if result.draw)
    opponent_wins = len(results) - bot_wins - draws
    points = bot_wins + 0.5 * draws

    summary_path = output_path / f"{match_id}_summary.json"
    summary: dict[str, Any] = {
        "match_id": match_id,
        "date": datetime.now().isoformat(timespec="seconds"),
        "bot": {
            "name": BOT_ID,
            "threads": settings.threads,
            "hash_mb": settings.hash_mb,
            "max_think_ms": settings.max_think_ms,
            "move_overhead_ms": settings.move_overhead_ms,
            "own_book": settings.own_book,
            "book_file": settings.book_file or None,
        },
        "opponent": {
            "full_strength": opponent.full_strength,
            "elo": opponent.elo,
            "threads": opponent.threads,
            "hash_mb": opponent.hash_mb,
            "name": results[0].opponent_name if results else None,
        },
        "time_control": {
            "label": time_control.label,
            "initial_ms": time_control.initial_ms,
            "increment_ms": time_control.increment_ms,
        },
        "games_played": len(results),
        "bot_wins": bot_wins,
        "draws": draws,
        "opponent_wins": opponent_wins,
        "bot_score": points,
        "score": f"{points:g}/{len(results)}",
        "summary_path": str(summary_path),
        "games": [asdict(result) for result in results],
    }
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if verbose:
        print("\n" + "=" * 78)
        print(
            f" RESULTADO: RapidBot {bot_wins} x {opponent_wins} Stockfish | "
            f"{draws} empate(s) | placar do bot: {points:g}/{len(results)}"
        )
        print(f" Resumo JSON: {summary_path}")
        print(f" PGNs: {output_path}")
        print("=" * 78, flush=True)

    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arena.py",
        description=(
            "Disputa partidas rápidas entre o RapidBot e o Stockfish com relógio real. "
            "Por padrão o Stockfish adversário usa UCI_Elo 2800 em 1 thread; use "
            "--opponent-elo para ajustar ou --opponent-full para força total."
        ),
    )
    parser.add_argument("--games", type=int, default=2, help="Número de partidas (padrão: 2).")
    parser.add_argument(
        "--time-control",
        default="10+0",
        help="Tempo inicial em minutos + incremento em segundos (padrão: 10+0).",
    )
    parser.add_argument(
        "--bot-color",
        choices=("alternate", "white", "black"),
        default="alternate",
        help="Cor do RapidBot: alternate (padrão), white ou black.",
    )
    parser.add_argument("--engine", help="Caminho do Stockfish (padrão: engine/ do projeto).")
    parser.add_argument("--threads", type=int, default=default_threads(), help="Threads do RapidBot.")
    parser.add_argument("--hash", type=int, default=DEFAULT_HASH_MB, help="Hash do RapidBot em MB.")
    parser.add_argument(
        "--max-time",
        type=int,
        default=DEFAULT_MAX_THINK_MS,
        help="Teto de tempo por lance do RapidBot em ms (0 desliga).",
    )
    parser.add_argument("--overhead", type=int, default=30, help="Move Overhead do RapidBot em ms.")
    parser.add_argument("--no-book", action="store_true", help="Desliga o livro do RapidBot.")
    parser.add_argument("--book", default="", help="Livro Polyglot .bin opcional para o RapidBot.")
    parser.add_argument(
        "--opponent-elo",
        type=int,
        default=DEFAULT_OPPONENT_ELO,
        help="UCI_Elo do Stockfish adversário (1320 a 3190; padrão: 2800).",
    )
    parser.add_argument(
        "--opponent-full",
        action="store_true",
        help="Stockfish adversário em força total (ignora --opponent-elo).",
    )
    parser.add_argument("--opponent-threads", type=int, default=1, help="Threads do adversário.")
    parser.add_argument("--opponent-hash", type=int, default=64, help="Hash do adversário em MB.")
    parser.add_argument("--out-dir", default=str(DEFAULT_GAMES_DIR), help="Pasta de PGNs e resumos.")
    parser.add_argument(
        "--seed", type=int, default=None, help="Semente para aberturas reproduzíveis."
    )
    parser.add_argument("--quiet", action="store_true", help="Não mostra os lances no terminal.")
    parser.add_argument(
        "--require-win",
        action="store_true",
        help="Retorna código 1 se o bot não vencer a série (vitórias > derrotas).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.games < 1:
        parser.error("--games deve ser pelo menos 1")

    try:
        time_control = TimeControl.parse(args.time_control)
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
        opponent = OpponentSettings(
            engine_path=engine_path,
            elo=None if args.opponent_full else args.opponent_elo,
            threads=args.opponent_threads,
            hash_mb=args.opponent_hash,
        )
    except (FileNotFoundError, ValueError) as exc:
        parser.error(str(exc))

    try:
        summary = run_match(
            settings,
            opponent,
            time_control,
            games=args.games,
            color_mode=args.bot_color,
            output_dir=args.out_dir,
            seed=args.seed,
            verbose=not args.quiet,
        )
    except (EngineError, FileNotFoundError) as exc:
        print(f"Arena: erro: {exc}", file=sys.stderr)
        return 2

    if args.require_win and summary["bot_wins"] <= summary["opponent_wins"]:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
