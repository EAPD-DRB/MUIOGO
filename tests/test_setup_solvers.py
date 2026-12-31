"""The setup puts the solvers in place on macOS and Linux: no Homebrew, no password. Nothing is downloaded, but for
the last test: with MUIOGO_TEST_DOWNLOADS=1 it gets the real solvers and solves a small problem with them."""
import hashlib
import io
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import setup_dev

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows has its own downloads")


def _pack(archive, kind, programs):
    with tarfile.open(archive, f"w:{kind}") as tar:
        for name, text in programs.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(text), 0o755
            tar.addfile(entry, io.BytesIO(text.encode()))


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """A computer without solvers, and a micromamba to download that brings two solvers which answer with ``exit_code``."""
    for var in ("SOLVER_GLPK_PATH", "SOLVER_CBC_PATH"):
        monkeypatch.setenv(var, "")
    monkeypatch.setattr(setup_dev, "SOLVERS_DIR", tmp_path / "my home" / "solvers")
    monkeypatch.setattr(setup_dev, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(setup_dev, "_find_solver_binary_on_path", lambda name: None)
    monkeypatch.setattr(setup_dev, "_MICROMAMBA_URL", tmp_path.as_uri() + "/{}.tar.bz2")
    monkeypatch.setattr(setup_dev.platform, "machine", lambda: "toy")

    def publish(exit_code=0, checksum=None):
        answer = f"#!/bin/sh\nexit {exit_code}\n"
        _pack(tmp_path / "solvers.tar.gz", "gz", {"bin/glpsol": answer, "bin/cbc": answer})
        _pack(tmp_path / "toy.tar.bz2", "bz2", {"bin/micromamba": (
            '#!/bin/sh\nwhile [ "$1" != "--prefix" ]; do shift; done\n'
            f'mkdir -p "$2" && tar -xzf "{tmp_path}/solvers.tar.gz" -C "$2"\n')})
        found = hashlib.sha256((tmp_path / "toy.tar.bz2").read_bytes()).hexdigest()
        monkeypatch.setitem(setup_dev._MICROMAMBA, (setup_dev.SYSTEM, "toy"), ("toy", checksum or found))
    publish()
    return publish


def _install(capsys):
    assert setup_dev.install_solvers()
    return capsys.readouterr().out


def test_missing_solvers_are_put_in_place_once(computer, tmp_path, capsys, monkeypatch):
    said = _install(capsys)
    assert "Downloading" in said and "GLPK (glpsol) available" in said and "CBC available" in said
    assert "Downloading" not in _install(capsys)
    # another MUIOGO of this user takes the same ones, and downloads nothing
    (tmp_path / ".env").unlink()
    for var in ("SOLVER_GLPK_PATH", "SOLVER_CBC_PATH"):
        monkeypatch.setenv(var, "")
    assert "Downloading" not in _install(capsys)
    assert all(var in (tmp_path / ".env").read_text() for var in ("SOLVER_GLPK_PATH", "SOLVER_CBC_PATH"))


def test_a_solver_that_is_there_stays_in_use(computer, tmp_path, capsys, monkeypatch):
    with tarfile.open(tmp_path / "solvers.tar.gz") as tar:
        tar.extractall(tmp_path / "homebrew", filter="data")
    monkeypatch.setattr(setup_dev, "_find_solver_binary_on_path",
                        lambda name: tmp_path / "homebrew/bin/glpsol" if name == "glpsol" else None)
    assert "CBC available" in _install(capsys)
    env = (tmp_path / ".env").read_text()
    assert "SOLVER_CBC_PATH" in env and "SOLVER_GLPK_PATH" not in env


@pytest.mark.parametrize("what, says", [
    ({"checksum": "0" * 64}, "checksum mismatch"),
    ({"exit_code": 1}, "they do not start on this computer"),
])
def test_solvers_that_are_not_right_are_not_used(computer, tmp_path, capsys, what, says):
    computer(**what)
    said = _install(capsys)
    assert says in said and "CBC not installed" in said and not (tmp_path / ".env").exists()


def test_a_damaged_solver_is_replaced(computer, tmp_path, capsys):
    _install(capsys)
    program = tmp_path / "my home/solvers/bin/cbc"
    good = program.read_bytes()
    program.write_bytes(b"half a program")
    assert "Downloading" in _install(capsys) and program.read_bytes() == good


def test_every_computer_has_its_list_of_files():
    for computer, _ in setup_dev._MICROMAMBA.values():
        lines = (setup_dev.PROJECT_ROOT / "scripts/solvers" / f"{computer}.txt").read_text().splitlines()
        files = lines[lines.index("@EXPLICIT") + 1:]
        assert all(re.fullmatch(rf"https://conda\.anaconda\.org/conda-forge/({computer}|noarch)/[^/#]+#sha256:[0-9a-f]{{64}}", f)
                   for f in files)
        assert [sum(name in f for f in files) for name in ("/coin-or-cbc-2.10.13-", "/glpk-5.0-")] == [1, 1]


@pytest.mark.skipif(os.environ.get("MUIOGO_TEST_DOWNLOADS") != "1", reason="downloads the real solvers")
def test_the_real_solvers_solve_without_anything_else_on_the_computer(tmp_path, monkeypatch):
    for var in ("SOLVER_GLPK_PATH", "SOLVER_CBC_PATH"):
        monkeypatch.setenv(var, "")
    monkeypatch.setattr(setup_dev, "SOLVERS_DIR", tmp_path / "with space" / "solvers")
    monkeypatch.setattr(setup_dev, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(setup_dev, "_find_solver_binary_on_path", lambda name: None)
    setup_dev.install_solvers()
    (tmp_path / "toy.mod").write_text("var x >= 0; var y >= 0; minimize cost: 2*x + 3*y; s.t. need: x + y >= 4; s.t. most: x <= 3; end;")

    def run(solver, *args):
        done = subprocess.run([str(setup_dev._resolve_solver_binary(*solver)), *args], cwd=tmp_path, capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", "DYLD_PRINT_LIBRARIES": "1"}, timeout=60)
        assert done.returncode == 0, done.stdout + done.stderr
        for place in ("/opt/homebrew", "/usr/local"):               # a library that only this computer has
            assert place not in done.stderr

    run(("glpsol", "SOLVER_GLPK_PATH"), "--check", "-m", "toy.mod", "--wlp", "toy.lp")
    run(("cbc", "SOLVER_CBC_PATH"), "toy.lp", "solve", "-solu", "toy.txt")
    assert "Optimal - objective value 9.0" in (tmp_path / "toy.txt").read_text()
