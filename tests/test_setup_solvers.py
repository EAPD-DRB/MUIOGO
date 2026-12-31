"""The setup puts ready-made solvers in place on macOS and Linux: no Homebrew, no password. Nothing is downloaded, but for
the last test: with MUIOGO_TEST_DOWNLOADS=1 it gets the real solvers and solves a small problem with them."""
import hashlib
import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import setup_dev

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows has its own downloads")


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """A computer without solvers, and a CBC to download that answers with ``exit_code``."""
    for var in ("SOLVER_GLPK_PATH", "SOLVER_CBC_PATH"):
        monkeypatch.setenv(var, "")
    monkeypatch.setattr(setup_dev, "SOLVERS_DIR", tmp_path / "opt")
    monkeypatch.setattr(setup_dev, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(setup_dev, "_find_solver_binary_on_path", lambda name: None)
    monkeypatch.setattr(setup_dev, "_CBC_URL", (tmp_path / "{build}.tar.gz").as_uri().replace("%7B", "{").replace("%7D", "}"))
    monkeypatch.setattr(setup_dev.platform, "machine", lambda: "toy")

    def publish(exit_code=0, checksum=None):
        program = f"#!/bin/sh\nexit {exit_code}\n".encode()
        with tarfile.open(tmp_path / "toy.tar.gz", "w:gz") as tar:
            entry = tarfile.TarInfo("Cbc-toy/bin/cbc")
            entry.size, entry.mode = len(program), 0o755
            tar.addfile(entry, io.BytesIO(program))
        found = hashlib.sha256((tmp_path / "toy.tar.gz").read_bytes()).hexdigest()
        monkeypatch.setitem(setup_dev._CBC_BUILDS, (setup_dev.SYSTEM, "toy"), ("toy", checksum or found))

    def no_glpk(tmp):
        raise RuntimeError("no internet")
    monkeypatch.setattr(setup_dev, "_get_glpk", no_glpk)
    publish()
    return publish


def test_a_missing_solver_is_put_in_place_once(computer, tmp_path, capsys, monkeypatch):
    assert setup_dev.install_solvers()
    said = capsys.readouterr().out
    assert "CBC available" in said and "Could not install glpsol  (no internet)" in said
    assert "SOLVER_CBC_PATH" in (tmp_path / ".env").read_text()
    # another MUIOGO of this user takes the same one, and downloads nothing
    (tmp_path / ".env").unlink()
    monkeypatch.setenv("SOLVER_CBC_PATH", "")
    monkeypatch.setattr(setup_dev, "_get_cbc", None)
    setup_dev.install_solvers()
    assert "CBC available" in capsys.readouterr().out and "SOLVER_CBC_PATH" in (tmp_path / ".env").read_text()


@pytest.mark.parametrize("what, says", [
    ({"checksum": "0" * 64}, "checksum mismatch"),
    ({"exit_code": 1}, "The ready-made cbc does not start on this computer"),
])
def test_a_solver_that_is_not_right_is_not_used(computer, tmp_path, capsys, what, says):
    computer(**what)
    setup_dev.install_solvers()
    said = capsys.readouterr().out
    assert says in said and "CBC not installed" in said and not (tmp_path / ".env").exists()


def test_a_damaged_solver_is_replaced(computer, tmp_path, capsys):
    setup_dev.install_solvers()
    program = tmp_path / "opt/cbc/bin/cbc"
    good = program.read_bytes()
    program.write_bytes(b"half a program")
    setup_dev.install_solvers()
    assert "CBC available" in capsys.readouterr().out and program.read_bytes() == good


def test_the_glpk_program_finds_its_library_beside_it():
    program = b"x\0/tmp/maker/whl/cmeel.prefix/lib\0y\0/tmp/maker/cmeel.prefix/lib/libglpk.40.dylib\0z"
    for system, first, second in (("Linux", b"$ORIGIN/../lib", b"$ORIGIN/../lib/libglpk.40.dylib"),
                                  ("Darwin", b"@loader_path/../lib", b"@loader_path/../lib/libglpk.40.dylib")):
        moved = setup_dev._library_beside(program, system)
        assert len(moved) == len(program) and [t for t in moved.split(b"\0") if t] == [b"x", first, b"y", second, b"z"]


@pytest.mark.skipif(os.environ.get("MUIOGO_TEST_DOWNLOADS") != "1", reason="downloads the real solvers")
def test_the_real_solvers_solve_without_anything_else_on_the_computer(tmp_path, monkeypatch):
    for var in ("SOLVER_GLPK_PATH", "SOLVER_CBC_PATH"):
        monkeypatch.setenv(var, "")
    monkeypatch.setattr(setup_dev, "SOLVERS_DIR", tmp_path / "with space")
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
