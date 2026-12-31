"""Both places that solve a transition path use the accelerator in oglink/, and say what it did."""
import sys
import types
from pathlib import Path

import pytest

OGLINK = Path(__file__).resolve().parents[2] / "oglink"


@pytest.fixture
def economy(monkeypatch):
    """A stand-in for OG-Core: too different for the accelerator, so OG-Core's own runner solves."""
    solved = []
    ogcore = types.ModuleType("ogcore")
    ogcore.__version__ = "0"
    ogcore.execute = types.ModuleType("ogcore.execute")
    ogcore.execute.runner = lambda p, time_path, client: solved.append((p, time_path, client))
    for part in ("SS", "TPI", "household", "pensions", "tax"):
        setattr(ogcore, part, types.ModuleType(f"ogcore.{part}"))
    numba = types.ModuleType("numba")
    numba.njit = lambda *args, **options: args[0] if args else lambda fn: fn
    distributed = types.ModuleType("distributed")
    distributed.Client = lambda **options: types.SimpleNamespace(close=lambda: None)
    for module in (ogcore, ogcore.execute, numba, distributed):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield solved
    for name in [n for n in sys.modules if n.split(".")[0] == "ogaccelerator" or n.endswith("ogc_worker")]:
        del sys.modules[name]


def test_the_economy_pages_use_it(economy):
    pytest.importorskip("scipy")
    from Classes.OGCore import ogc_worker
    status = types.SimpleNamespace(provenance={})
    ogc_worker._solve("model", True, status)
    assert [(p, path) for p, path, _ in economy] == [("model", True)]
    assert Path(sys.modules["ogaccelerator"].__file__).is_relative_to(OGLINK)
    assert status.provenance["accelerator"]["reason"] == "unknown transition call path"


def test_the_link_uses_it(economy, monkeypatch, capsys):
    pytest.importorskip("scipy")
    monkeypatch.syspath_prepend(str(OGLINK))
    from oglink import og_runner
    monkeypatch.setattr(og_runner, "_read_solution", lambda folder, ss: "solution")
    model = types.SimpleNamespace(output_base="folder", mindist_TPI=1e-5)
    assert og_runner._solve(model, 1, False, False, "reform") == "solution"
    assert [(p, path) for p, path, _ in economy] == [(model, True)]
    assert "accelerator: RunReport(accepted=0" in capsys.readouterr().err
