from __future__ import annotations

import io
import tarfile
import zipfile

import pytest

import setup_engine


def test_extract_stockfish_from_windows_zip(tmp_path):
    archive = tmp_path / "stockfish.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("stockfish/stockfish-windows-x86-64-universal.exe", b"fake-exe")
        bundle.writestr("stockfish/Copying.txt", "GPLv3")
        bundle.writestr("stockfish/AUTHORS", "Stockfish developers")

    engine_dir = tmp_path / "engine"
    engine_dir.mkdir()
    target = engine_dir / "stockfish.exe"
    setup_engine._extract_zip(archive, target)

    assert target.read_bytes() == b"fake-exe"
    assert (engine_dir / "Stockfish-Copying.txt").read_text() == "GPLv3"
    assert (engine_dir / "Stockfish-AUTHORS").read_text() == "Stockfish developers"


@pytest.mark.parametrize(
    "binary_name",
    ["stockfish/stockfish", "stockfish/stockfish-linux-x86-64-universal"],
)
def test_extract_stockfish_from_unix_tarball(tmp_path, binary_name):
    archive = tmp_path / "stockfish.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        for name, payload in (
            (binary_name, b"fake-binary"),
            ("stockfish/README.md", b"nao e o executavel"),
            ("stockfish/src/stockfish-extra.txt", b"codigo fonte"),
            ("stockfish/Copying.txt", b"GPLv3"),
            ("stockfish/AUTHORS", b"Stockfish developers"),
        ):
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            bundle.addfile(info, io.BytesIO(payload))

    engine_dir = tmp_path / "engine"
    engine_dir.mkdir()
    target = engine_dir / "stockfish"
    setup_engine._extract_tar(archive, target)

    assert target.read_bytes() == b"fake-binary"
    assert (engine_dir / "Stockfish-Copying.txt").read_bytes() == b"GPLv3"
    assert (engine_dir / "Stockfish-AUTHORS").read_bytes() == b"Stockfish developers"


def test_archives_without_binary_are_rejected(tmp_path):
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as bundle:
        bundle.writestr("stockfish/README.md", "sem executável")
    with pytest.raises(RuntimeError):
        setup_engine._extract_zip(bad_zip, tmp_path / "stockfish.exe")

    bad_tar = tmp_path / "bad.tar.gz"
    with tarfile.open(bad_tar, "w:gz") as bundle:
        payload = b"sem executavel"
        info = tarfile.TarInfo(name="stockfish/README.md")
        info.size = len(payload)
        bundle.addfile(info, io.BytesIO(payload))
    with pytest.raises(RuntimeError):
        setup_engine._extract_tar(bad_tar, tmp_path / "stockfish")
