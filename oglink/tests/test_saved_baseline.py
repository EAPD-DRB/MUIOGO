"""Coupling to a solved OG baseline run as is (--og-baseline): the link copies the run's saved model
instead of rebuilding the country from its files, and changes it only by direct assignment."""
import json
import os
import pickle
from types import SimpleNamespace

import numpy as np
import pytest

from oglink import cli, og_runner, runtime, serde
from oglink.registry import ModelEntry


class FakeSpecs:
    """Stands in for a saved ogcore Specifications: plain attributes, and -- like a reloaded one -- an
    update_specifications that cannot be used."""
    def __init__(self, baseline=True):
        self.baseline = baseline
        self.baseline_dir = self.output_base = "/old"
        self.num_workers = 1
        self.M, self.I, self.S, self.start_year = 2, 2, 3, 2025
        self.gamma = np.array([0.3, 0.5])
        self.rho = np.full((4, 3, 1), 0.01)
        self.omega = np.full((4, 3, 1), 0.2)
        self.constant_demographics = False

    def update_specifications(self, revision):
        raise AssertionError("a saved model must never go through update_specifications")


def _saved_run(tmp_path, baseline=True):
    run = tmp_path / "OUTPUT_BASELINE"
    (run / "SS").mkdir(parents=True)
    (run / "SS" / "SS_vars.pkl").write_bytes(b"")
    with open(run / "model_params.pkl", "wb") as f:
        pickle.dump(FakeSpecs(baseline=baseline), f)
    return run


def test_reform_base_is_a_copy_of_the_saved_model(tmp_path, monkeypatch):
    run = _saved_run(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    rates = {"pop_dist": np.ones((3, 3)), "mort_rates": np.full((3, 3), 0.01)}
    serde.save_health_rates_npz(str(cache / "baseline_health_rates.npz"), rates)
    monkeypatch.setattr(og_runner, "_package_un_code", lambda pkg: "231")
    a = SimpleNamespace(baseline_run=str(run), baseline_dir=str(cache), og_package="ogx", num_workers=4)

    r = og_runner._saved_reform_base(a, "/reform", str(run))

    assert (r.baseline, r.baseline_dir, r.output_base, r.num_workers) == (False, str(run), "/reform", 4)
    assert r._un_code == "231" and r._demog_spec is None
    assert np.array_equal(r._pop_aux["mort_rates"], rates["mort_rates"])
    r.gamma[0] = 0.9                                   # changing the reform ...
    assert og_runner._load_saved_baseline(str(run)).gamma[0] == 0.3   # ... never changes the saved run


def test_health_rates_absent_means_the_shock_skips(tmp_path, monkeypatch):
    run = _saved_run(tmp_path)
    monkeypatch.setattr(og_runner, "_package_un_code", lambda pkg: "231")
    a = SimpleNamespace(baseline_run=str(run), baseline_dir=str(tmp_path), og_package="ogx", num_workers=1)
    assert og_runner._saved_reform_base(a, "/reform", str(run))._pop_aux is None


def test_a_reform_run_is_refused_as_a_baseline(tmp_path):
    run = _saved_run(tmp_path, baseline=False)
    with pytest.raises(ValueError, match="reform run"):
        og_runner._load_saved_baseline(str(run))


def _health_case(monkeypatch, p):
    p._pop_aux, p._un_code = {"x": 1}, "231"
    p.omega, p.omega_SS = np.full((4, 3, 1), 1 / 3), np.full((3, 1), 1 / 3)
    p.rho, p.imm_rates = np.full((4, 3, 1), 0.01), np.full((4, 3, 1), 0.01)
    p.g_n, p.g_n_ss = np.zeros(4), np.array(0.0)
    zero = {"rho": np.full((4, 3, 1), 0.02), "omega": np.full((4, 3, 1), 0.3), "g_n": np.zeros(4), "g_n_ss": 0.0}
    shocked = {**zero, "rho": np.full((4, 3, 1), 0.019)}
    calls = iter([(zero, 0.0), (shocked, 1.0)])
    monkeypatch.setattr(og_runner.health_pop, "disease_pop", lambda *a, **k: next(calls))
    return {"excess_deaths": -10.0, "profile": [1.0, 1.0, 1.0]}


def test_health_shock_writes_by_direct_assignment(monkeypatch):
    p = FakeSpecs()
    health = _health_case(monkeypatch, p)
    og_runner._apply_health(p, health)                  # FakeSpecs.update_specifications would raise
    assert np.allclose(p.rho, 0.01 - 0.001)             # baseline + (shocked - unshocked)
    assert np.allclose(p.imm_rates[:, 1:], 0.009)       # and the arrivals that keep the population settled


def test_health_shock_refuses_constant_demographics(monkeypatch):
    p = FakeSpecs()
    p.constant_demographics = True
    with pytest.raises(ValueError, match="constant-demographics"):
        og_runner._apply_health(p, _health_case(monkeypatch, p))


def test_health_rates_file_round_trip(tmp_path):
    path = str(tmp_path / "r.npz")
    serde.save_health_rates_npz(path, {"a": [1.0, 2.0]})
    assert serde.load_health_rates_npz(path)["a"].tolist() == [1.0, 2.0]
    assert serde.load_health_rates_npz(str(tmp_path / "absent.npz")) is None


def _entry():
    return ModelEntry(key="og-x", package="ogx", env_python="/py")


def test_link_loads_the_saved_run_instead_of_building(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(runtime.registry, "lookup", lambda c, path=None: _entry())
    monkeypatch.setattr(runtime, "_run", lambda entry, args, label, log_path=None: seen.append(args))
    monkeypatch.setattr(runtime.serde, "load_baseline_bundle", lambda a, b: (SimpleNamespace(M=8), "tpi", "arrays"))
    cfg = runtime.RunnerConfig(og_baseline_run=str(tmp_path / "RUN"))

    out = runtime.export_baseline(SimpleNamespace(), out_root=str(tmp_path / "out"), cfg=cfg)

    assert seen[0][:3] == ["load-baseline", "--run-dir", str(tmp_path / "RUN")]
    assert "export-baseline" not in seen[0]
    assert out[2].startswith(str(tmp_path / "out" / "_og_baseline_cache" / "og-x-run-"))


def test_reform_is_pointed_at_the_saved_run(tmp_path, monkeypatch):
    base = tmp_path / "cache"
    base.mkdir()
    (base / "baseline_meta.json").write_text(json.dumps({"source_run": "/runs/OUTPUT_BASELINE"}))
    seen = []

    def stop(entry, args, label, log_path=None):
        seen.append(args)
        raise RuntimeError("stop before reading a solution")

    monkeypatch.setattr(runtime.registry, "lookup", lambda c, path=None: _entry())
    monkeypatch.setattr(runtime, "_run", stop)
    monkeypatch.setattr(runtime.serde, "diff_against_baseline", lambda og, arr: {})
    country = SimpleNamespace(scenario=SimpleNamespace(og_start_year=2025))
    with pytest.raises(RuntimeError, match="stop"):
        runtime.solve_reform(None, None, None, str(base), str(tmp_path / "reform"), country)
    i = seen[0].index("--baseline-run")
    assert seen[0][i + 1] == "/runs/OUTPUT_BASELINE"


def test_cli_rejects_a_folder_that_is_not_a_solved_baseline(tmp_path):
    os.makedirs(tmp_path / "empty")
    with pytest.raises(SystemExit, match="not a solved OG baseline run"):
        cli.main(["run", "energy_price_tfp", "--og-baseline", str(tmp_path / "empty"),
                  "--out", str(tmp_path / "out")])


def test_country_warm_start_is_switched_on(monkeypatch):
    import sys
    import types
    calls = []
    mod = types.ModuleType("ogfake.warm_start")
    mod.enable = lambda: calls.append(1) or True
    monkeypatch.setitem(sys.modules, "ogfake", types.ModuleType("ogfake"))
    monkeypatch.setitem(sys.modules, "ogfake.warm_start", mod)
    assert og_runner._enable_country_warm_start("ogfake") is True and calls == [1]


def test_country_without_a_warm_start_keeps_default_guesses():
    assert og_runner._enable_country_warm_start("json") is False      # json has no warm_start module


def _reform_args(tmp_path, monkeypatch, cfg):
    seen = []

    def stop(entry, args, label, log_path=None):
        seen.append(args)
        raise RuntimeError("stop")

    monkeypatch.setattr(runtime.registry, "lookup", lambda c, path=None: _entry())
    monkeypatch.setattr(runtime, "_run", stop)
    monkeypatch.setattr(runtime.serde, "diff_against_baseline", lambda og, arr: {})
    country = SimpleNamespace(scenario=SimpleNamespace(og_start_year=2025))
    with pytest.raises(RuntimeError):
        runtime.solve_reform(None, None, None, str(tmp_path), str(tmp_path / "r"), country, cfg=cfg)
    return seen[0]


def test_warm_start_is_on_by_default_and_can_be_switched_off(tmp_path, monkeypatch):
    assert "--no-warm-start" not in _reform_args(tmp_path, monkeypatch, runtime.RunnerConfig())
    assert "--no-warm-start" in _reform_args(tmp_path, monkeypatch, runtime.RunnerConfig(warm_start=False))
