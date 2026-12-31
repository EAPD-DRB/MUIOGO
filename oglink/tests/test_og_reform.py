"""A reform the user made in the OG model: read from its solved run, kept as text, and put under the link's changes. No OG model."""
import json
from types import SimpleNamespace

import numpy as np
import pytest
from test_each_channel import toy
from test_loop import go, models  # noqa: F401 -- the fixture

from oglink import each_channel, framework, og_changes, serde


def model(**more):
    n = 6
    return SimpleNamespace(**{**dict(cit_rate=np.full((n, 2), 0.25), tau_b=np.full((n, 2), 0.1), T=4, debt_ratio_ss=np.float64(0.34),
                                     alpha_T=np.linspace(0.05, 0.06, n), tG1=20, budget_balance=False, tax_func_type="linear",
                                     etr_params=[[[0.1], [0.1]]] * n, empty=np.zeros((0, 2)), baseline=True, output_base="a",
                                     _data={"cit_rate": 1}), **more})


def test_only_what_the_reform_changed_and_it_comes_back_the_same():
    path = np.full((6, 2), 0.2)
    path[0], path[1] = 0.25, 0.1 + 0.2                                       # a number that text must not round
    reform = model(cit_rate=path, tau_b=np.full((6, 2), 0.08), debt_ratio_ss=np.float64(0.5), budget_balance=True, tG1=30,
                   etr_params=[[[0.1], [0.3]]] * 6, baseline=False, output_base="b", _data={"cit_rate": 2}, added_by_the_solver=np.ones(3))
    changes = json.loads(json.dumps(og_changes.between(model(), reform)))
    assert list(changes) == ["budget_balance", "cit_rate", "debt_ratio_ss", "etr_params", "tG1", "tau_b"]
    assert len(changes["cit_rate"]["rows"]) == 3 and changes["cit_rate"]["in_all"] == 6       # the last row holds on: written once
    now = og_changes.put(model(), changes)
    for k in changes:
        assert np.array_equal(np.asarray(getattr(now, k)), np.asarray(getattr(reform, k))), k
    assert type(now.debt_ratio_ss) is np.float64 and now.budget_balance is True and now.cit_rate.dtype == float
    assert now.output_base == "a" and now.baseline is True and now.alpha_T is not None


def test_a_change_that_cannot_be_written_down_stops():
    with pytest.raises(ValueError, match="cannot be written down: rule"):
        og_changes.between(model(rule=min), model(rule=max))
    with pytest.raises(ValueError, match="no setting named 'cit'"):
        og_changes.put(model(), {"cit": 0.2})


def with_own_reform(tmp_path, monkeypatch, *, solved=True):
    """The small model of test_each_channel, with a reform of the user's own that adds 3% before the link does anything."""
    begin = {}
    real = framework.context

    def context(country, prebuilt, listen=None):
        ctx = real(country, prebuilt, listen)
        ctx.og_base = begin.setdefault("base", SimpleNamespace(T=ctx.og_reform.T, M=1, Z=np.ones_like(ctx.og_reform.Z), g_n=np.zeros(ctx.og_reform.T)))
        ctx.og_reform.Z = ctx.og_reform.Z + 0.03
        ctx.start_tpi = {k: np.full(ctx.og_reform.T, 1.03) for k in "YCKLrw"} if solved else None
        return ctx
    monkeypatch.setattr(framework, "context", context)
    return toy(tmp_path, monkeypatch)


def test_the_reform_alone_is_the_first_row_of_the_table(tmp_path, monkeypatch, capsys):
    results, solved = with_own_reform(tmp_path, monkeypatch)
    rows = each_channel.parts(results)
    assert rows[0][0] == each_channel.OWN_REFORM and rows[0][1]["GDP"][5] == pytest.approx(3.0)
    assert rows[1][1]["GDP"][5] == pytest.approx(1.0) and 3.0 not in solved          # the user solved it already
    each_channel.show(results, str(tmp_path / "each"))
    assert "+34.00" in capsys.readouterr().out                                        # 3 of its own and 31 from CLEWS


def test_a_reform_that_came_as_settings_is_solved_for_the_table(tmp_path, monkeypatch):
    results, solved = with_own_reform(tmp_path, monkeypatch, solved=False)
    assert solved[0] == 3.0 and each_channel.parts(results)[0][1]["GDP"][5] == pytest.approx(3.0)


def test_a_run_starts_from_the_reform_and_keeps_the_baseline_beside_it(tmp_path):
    n, one = 6, np.ones((6, 2))
    p = SimpleNamespace(T=4, S=2, E=1, M=2, I=2, **{k: one * 0.5 for k in serde.BASELINE_ARRAY_KEYS})
    serde.save_params_npz(tmp_path / "baseline_params.npz", p)
    p.tau_b = one * 0.2
    serde.save_params_npz(tmp_path / "start_params.npz", p)
    for name, y in (("baseline", 1.0), ("start", 1.01)):
        serde.save_solution_npz(tmp_path / f"{name}_solution.npz", {"Y": np.full(n, y)})
    country = SimpleNamespace(scenario=SimpleNamespace(og_start_year=2025))

    def begin(which):
        template, tpi, arrays = serde.load_baseline_bundle(tmp_path / f"{which}_params.npz", tmp_path / "baseline_solution.npz")
        ctx = framework.context(country, (template, tpi, str(tmp_path), arrays))
        return ctx, serde.diff_against_baseline(ctx.og_reform, arrays)
    ctx, sent = begin("baseline")
    assert ctx.og_base.tau_b[0, 0] == ctx.og_reform.tau_b[0, 0] == 0.5 and ctx.start_tpi is None and not sent
    (tmp_path / "og_changes.json").write_text(json.dumps({"tau_b": 0}))
    ctx, sent = begin("start")
    assert ctx.og_base.tau_b[0, 0] == 0.5 and ctx.og_reform.tau_b[0, 0] == 0.2 and ctx.start_tpi["Y"][0] == 1.01
    assert not sent                              # the user's changes are not the link's: the solver gets them on their own


def test_a_scenario_of_the_economy_alone_keeps_the_past_of_clews(models, monkeypatch):  # noqa: F811
    from oglink import loop
    base = ["--policy-caserun", "BASE"]
    with pytest.raises(SystemExit, match="(?s)there is no policy.*--og-reform"):
        go(models, *base)
    case = json.loads((models.case / "view/resData.json").read_text())
    case["osy-cases"].append({"Case": "BASE", "Scenarios": [{"ScenarioId": "SC_0", "Active": True}]})
    (models.case / "view/resData.json").write_text(json.dumps(case))
    past = [{"group": "TotalAnnualMaxCapacityInvestment", "code": "PLANT", "year": 2024, "scenario": "SC_0", "value": 1.0}]
    monkeypatch.setattr(loop, "_own_past", lambda country, case_dir, csv, scenario: past if scenario == "SC_0" else [])
    found = go(models, *base, "--og-reform", "my_reform")
    assert found["settled"] and all(changes[-1:] == past for _, changes, _ in models.asked) and models.asked[0][0] == "BASE"
