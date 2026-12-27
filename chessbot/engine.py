"""Cliente UCI mínimo, baseado em subprocesso, usado pela arena e pelo wrapper."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Sequence


class EngineError(RuntimeError):
    """Erro genérico de comunicação com um motor UCI."""


class EngineTimeout(EngineError):
    """O motor não respondeu dentro do prazo."""


class EngineCrashed(EngineError):
    """O processo do motor terminou antes do esperado."""


_EOF = object()


def _argv(command: str | os.PathLike[str] | Sequence[str]) -> list[str]:
    if isinstance(command, (str, os.PathLike)):
        return [str(command)]
    return [str(part) for part in command]


def _option_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class UCIEngine:
    """Conversa com um motor UCI via stdin/stdout em threads separadas."""

    def __init__(
        self,
        command: str | os.PathLike[str] | Sequence[str],
        *,
        cwd: str | os.PathLike[str] | None = None,
        name: str | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.argv = _argv(command)
        self.name = name or Path(self.argv[0]).stem
        self.id_name: str | None = None
        self.id_author: str | None = None
        self.options: dict[str, str] = {}
        self._queue: queue.Queue[object] = queue.Queue()
        self._eof = False
        self._closed = False

        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            self._proc = subprocess.Popen(
                self.argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=None,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                cwd=str(cwd) if cwd is not None else None,
                env=env,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise EngineError(f"Não foi possível iniciar {self.argv[0]}: {exc}") from exc

        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            name=f"uci-reader-{self.name}",
            daemon=True,
        )
        self._reader_thread.start()

    def _reader_loop(self) -> None:
        stream = self._proc.stdout
        try:
            if stream is not None:
                for raw_line in iter(stream.readline, ""):
                    self._queue.put(raw_line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            self._queue.put(_EOF)

    @property
    def pid(self) -> int:
        return self._proc.pid

    def is_running(self) -> bool:
        return (not self._closed) and self._proc.poll() is None and not self._eof

    def send(self, command: str) -> None:
        if self._closed:
            raise EngineCrashed(f"{self.name} já foi encerrado.")
        stdin = self._proc.stdin
        if stdin is None:
            raise EngineCrashed(f"{self.name} está sem stdin.")
        try:
            stdin.write(command.rstrip("\r\n") + "\n")
            stdin.flush()
        except (OSError, ValueError) as exc:
            raise EngineCrashed(f"Falha ao enviar comando para {self.name}: {exc}") from exc

    def read_line(self, timeout: float | None = None) -> str:
        """Lê uma linha do motor; EngineTimeout se o prazo acabar."""
        if self._eof:
            raise EngineCrashed(
                f"{self.name} encerrou a saída (código {self._proc.poll()})."
            )
        try:
            item = self._queue.get(timeout=timeout)
        except queue.Empty as exc:
            raise EngineTimeout(f"{self.name} não respondeu em {timeout:.2f}s.") from exc
        if item is _EOF:
            self._eof = True
            raise EngineCrashed(
                f"{self.name} encerrou a saída (código {self._proc.poll()})."
            )
        assert isinstance(item, str)
        return item

    def read_until(
        self,
        predicate: Callable[[str], bool],
        timeout: float,
        on_line: Callable[[str], None] | None = None,
    ) -> str:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise EngineTimeout(f"{self.name} não respondeu em {timeout:.2f}s.")
            line = self.read_line(remaining)
            if on_line is not None:
                on_line(line)
            if predicate(line):
                return line

    def initialize(self, options: dict[str, object] | None = None, timeout: float = 30.0) -> None:
        """Faz o handshake UCI, aplica opções e espera por readyok."""
        self.send("uci")
        deadline = time.monotonic() + timeout
        while True:
            line = self.read_line(max(0.0, deadline - time.monotonic()))
            stripped = line.strip()
            if stripped == "uciok":
                break
            if stripped.startswith("id name "):
                self.id_name = stripped[len("id name ") :].strip()
            elif stripped.startswith("id author "):
                self.id_author = stripped[len("id author ") :].strip()
            elif stripped.startswith("option "):
                self.options[stripped] = stripped

        for name, value in (options or {}).items():
            self.setoption(name, value)
        self.sync(timeout=max(timeout, 60.0))

    def setoption(self, name: str, value: object) -> None:
        self.send(f"setoption name {name} value {_option_text(value)}")

    def sync(self, timeout: float = 60.0) -> None:
        """Envia isready e consome a saída até readyok."""
        self.send("isready")
        self.read_until(lambda line: line.strip() == "readyok", timeout)

    def new_game(self) -> None:
        self.send("ucinewgame")

    def search(
        self,
        go_command: str,
        timeout: float,
        on_line: Callable[[str], None] | None = None,
    ) -> tuple[list[str], str]:
        """Envia 'go ...' e lê até bestmove. Retorna (linhas_info, linha_bestmove)."""
        self.send(go_command)
        deadline = time.monotonic() + timeout
        lines: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise EngineTimeout(f"{self.name} não devolveu bestmove em {timeout:.2f}s.")
            line = self.read_line(remaining)
            if line.startswith("bestmove"):
                return lines, line
            lines.append(line)
            if on_line is not None:
                on_line(line)

    def stop(self) -> None:
        if self.is_running():
            try:
                self.send("stop")
            except EngineCrashed:
                pass

    def close(self, timeout: float = 3.0) -> None:
        if self._closed:
            return
        try:
            if self._proc.poll() is None:
                try:
                    self.send("quit")
                except EngineCrashed:
                    pass
                try:
                    self._proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    try:
                        self._proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        pass
        finally:
            self._closed = True
            for stream in (self._proc.stdin, self._proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def __enter__(self) -> "UCIEngine":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
