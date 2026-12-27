#!/usr/bin/env python3
"""Baixa e instala o Stockfish 19 na pasta engine/ do projeto.

Uso:
    python setup_engine.py            # instala se ainda não existir
    python setup_engine.py --force    # baixa e substitui
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
ENGINE_DIR = PROJECT_ROOT / "engine"
STOCKFISH_TAG = "sf_19"
RELEASE_BASE = f"https://github.com/official-stockfish/Stockfish/releases/download/{STOCKFISH_TAG}"


def _asset_name() -> tuple[str, str]:
    """Retorna (nome_do_arquivo_no_release, tipo 'zip' ou 'tar')."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "windows":
        return "stockfish-windows-x86-64-universal.zip", "zip"
    if system == "darwin":
        return "stockfish-macos-universal.tar.gz", "tar"
    if machine in ("aarch64", "arm64"):
        return "stockfish-linux-arm64-universal.tar.gz", "tar"
    if machine.startswith("riscv"):
        return "stockfish-linux-riscv64-universal.tar.gz", "tar"
    return "stockfish-linux-x86-64-universal.tar.gz", "tar"


def _target_binary() -> Path:
    return ENGINE_DIR / ("stockfish.exe" if os.name == "nt" else "stockfish")


def _download(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "RapidBot-setup/1.0"})
    print(f"Baixando {url}")
    with urllib.request.urlopen(request, timeout=120) as response, destination.open("wb") as out:
        total_header = response.headers.get("Content-Length")
        total = int(total_header) if total_header and total_header.isdigit() else 0
        done = 0
        next_report = 0
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                percent = int(done * 100 / total)
                if percent >= next_report:
                    print(f"  {percent:3d}% ({done / 1_048_576:.1f} / {total / 1_048_576:.1f} MB)")
                    next_report = percent - (percent % 5) + 5
        if not total:
            print(f"  {done / 1_048_576:.1f} MB baixados")


def _write_doc(files: dict[str, bytes], base_name: str, destination: Path) -> None:
    for archive_name, content in files.items():
        if archive_name.rsplit("/", 1)[-1].lower() == base_name.lower():
            destination.write_bytes(content)
            return


def _extract_zip(archive: Path, binary_target: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        candidates = [
            name
            for name in names
            if name.lower().endswith(".exe") and "stockfish" in name.rsplit("/", 1)[-1].lower()
        ]
        if not candidates:
            raise RuntimeError("O arquivo baixado não contém o executável do Stockfish.")
        chosen = sorted(candidates, key=lambda name: (len(name), name))[0]
        binary_bytes = bundle.read(chosen)
        docs = {
            name: bundle.read(name)
            for name in names
            if name.rsplit("/", 1)[-1].lower() in ("copying.txt", "authors")
        }
    binary_target.write_bytes(binary_bytes)
    _write_doc(docs, "Copying.txt", binary_target.parent / "Stockfish-Copying.txt")
    _write_doc(docs, "AUTHORS", binary_target.parent / "Stockfish-AUTHORS")


def _extract_tar(archive: Path, binary_target: Path) -> None:
    with tarfile.open(archive, "r:gz") as bundle:
        members = [member for member in bundle.getmembers() if member.isfile()]
        candidates = []
        for member in members:
            parts = member.name.split("/")
            base = parts[-1].lower()
            # O release oficial traz o binário como "stockfish/stockfish-<plataforma>-universal"
            # (ou "stockfish/stockfish" em tarballs antigos/simplificados), na raiz do pacote.
            if base == "stockfish" or (len(parts) <= 2 and base.startswith("stockfish-")):
                candidates.append(member)
        if not candidates:
            raise RuntimeError("O arquivo baixado não contém o executável do Stockfish.")
        chosen = sorted(candidates, key=lambda member: (len(member.name), member.name))[0]
        source = bundle.extractfile(chosen)
        if source is None:
            raise RuntimeError("Não foi possível extrair o Stockfish do arquivo.")
        with source, binary_target.open("wb") as out:
            shutil.copyfileobj(source, out)

        for doc_name, target_name in (
            ("Copying.txt", "Stockfish-Copying.txt"),
            ("AUTHORS", "Stockfish-AUTHORS"),
        ):
            doc_member = next(
                (
                    member
                    for member in members
                    if member.name.rsplit("/", 1)[-1].lower() == doc_name.lower()
                ),
                None,
            )
            if doc_member is not None:
                doc_source = bundle.extractfile(doc_member)
                if doc_source is not None:
                    with doc_source:
                        (binary_target.parent / target_name).write_bytes(doc_source.read())


def _verify(binary: Path) -> str:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    completed = subprocess.run(
        [str(binary)],
        input="uci\nquit\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        creationflags=creationflags,
    )
    name = None
    for line in completed.stdout.splitlines():
        if line.startswith("id name "):
            name = line[len("id name ") :].strip()
            break
    if not name:
        detail = (completed.stderr or completed.stdout).strip()[:300]
        raise RuntimeError(f"O executável não respondeu ao handshake UCI. {detail}")
    return name


def install(force: bool = False) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass

    target = _target_binary()
    if target.is_file() and not force:
        try:
            detected = _verify(target)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f"Stockfish existente não passou na verificação: {exc}")
            print("Rode novamente com --force para baixar outra cópia.")
            return 1
        print(f"{detected} já está instalado em: {target}")
        return 0

    asset_name, kind = _asset_name()
    url = f"{RELEASE_BASE}/{asset_name}"
    ENGINE_DIR.mkdir(parents=True, exist_ok=True)

    temp_dir = Path(tempfile.mkdtemp(prefix="rapidbot-stockfish-"))
    archive = temp_dir / asset_name
    staged = target.with_name(target.name + ".download")
    try:
        try:
            _download(url, archive)
        except urllib.error.URLError as exc:
            print(f"Falha no download: {exc}", file=sys.stderr)
            print(
                "Verifique sua conexão ou baixe manualmente em "
                "https://github.com/official-stockfish/Stockfish/releases e extraia o "
                f"executável como {target}",
                file=sys.stderr,
            )
            return 1

        if kind == "zip":
            _extract_zip(archive, staged)
        else:
            _extract_tar(archive, staged)
        if os.name != "nt":
            staged.chmod(staged.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(staged, target)

        try:
            detected = _verify(target)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f"Stockfish baixado, mas a verificação falhou: {exc}", file=sys.stderr)
            return 1
        print(f"Instalado com sucesso: {detected}")
        print(f"Executável: {target}")
        return 0
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
        if staged.exists():
            try:
                staged.unlink()
            except OSError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Instala o Stockfish 19 em engine/.")
    parser.add_argument("--force", action="store_true", help="Baixa e substitui a instalação atual.")
    args = parser.parse_args()
    return install(force=args.force)


if __name__ == "__main__":
    raise SystemExit(main())
