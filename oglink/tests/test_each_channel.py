"""What each channel adds: the parts add up, equal steps are solved once, a failed step does not hide. No OG model."""
import csv
from types import SimpleNamespace

import numpy as np
import pytest

from oglink import cli, each_channel, experiments, framework

T, START = 30, 2025
ADDS = {"costs": 1.0, "build": 2.0, "capital": 4.0, "pays": 0.0, "carbon": 8.0, "health": 16.0}     # % of GDP; who pays: nothing


def toy(tmp_path, monkeypatch, fail_at=()):
    """A model whose GDP follows one setting, and channels that each move that setting by a known amount."""
    def send(ctx, **left_out):
        for part, percent in ADDS.items():
            if left_out.get(part, True):
                ctx.og_reform.Z = ctx.og_reform.Z + percent / 100.0
        ctx.log("toy")
    monkeypatch.setattr(experiments, "clews_to_og", send)
    solved = []

    def solve(reform, arrays, health, base_dir, folder, country):
        z = float(reform.Z[0, 0])
        solved.append(round(100 * (z - 1), 6))
        if solved[-1] in fail_at:
            raise RuntimeError("Steady state equilibrium not found")
        return {k: np.full(T, z) for k in "YCKLrw"}
    template = SimpleNamespace(T=T, M=1, Z=np.ones((T, 1)), g_n=np.zeros(T))
    prebuilt = (template, {k: np.ones(T) for k in "YCKLrw"}, str(tmp_path), {"Z": np.ones((T, 1))})
    country = SimpleNamespace(scenario=SimpleNamespace(og_start_year=START))
    full = framework.context(country, prebuilt)
    send(full)
    full.reform_tpi = solve(full.og_reform, None, None, None, None, None)
    monkeypatch.setattr(each_channel.run_check, "_marks", lambda ctx, start, T: [2025, 2030, 2040, 2050])
    solved.clear()
    return each_channel.run(full, prebuilt, solve, str(tmp_path / "each")), solved


def test_the_parts_add_up_and_equal_steps_are_solved_once(tmp_path, monkeypatch, capsys):
    results, solved = toy(tmp_path, monkeypatch)
    assert solved == [1.0, 3.0, 7.0, 15.0]                      # not 'who pays' again, and not the full run
    rows = each_channel.parts(results)
    assert [name for name, _ in rows] == [name for name, _ in experiments.CHANNELS_IN_ORDER]
    np.testing.assert_allclose([added["GDP"][5] for _, added in rows], list(ADDS.values()), atol=1e-9)
    path = each_channel.show(results, str(tmp_path / "each"))
    said = capsys.readouterr().out
    assert "4 more solves" in said and "Adds nothing in this scenario: who pays" in said
    with open(path, encoding="utf-8") as f:
        table = list(csv.DictReader(f))
    assert len(table) == 7 * 26                                 # six channels and the total, 2025 to 2050
    in_2050 = [float(r["GDP, % added"]) for r in table if r["year"] == "2050"]
    assert sum(in_2050[:-1]) == pytest.approx(in_2050[-1]) == pytest.approx(31.0)


def test_a_step_that_does_not_solve_is_said_and_its_part_is_not_lost(tmp_path, monkeypatch, capsys):
    results, _ = toy(tmp_path, monkeypatch, fail_at=(3.0,))
    rows = dict(each_channel.parts(results))
    assert "'building plants, not buying fuel' cannot be used" in capsys.readouterr().out
    both = rows["building plants, not buying fuel and capital, not running costs"]
    assert both["GDP"][5] == pytest.approx(6.0)
    assert sum(added["GDP"][5] for added in rows.values()) == pytest.approx(31.0)


def test_people_who_live_longer_count_in_amounts_and_not_in_prices():
    more_people = np.r_[0.01, np.zeros(T - 1)]
    ctx = SimpleNamespace(og_base=None, og_reform=SimpleNamespace(T=T, g_n=np.zeros(T)), extras={}, concordance=SimpleNamespace(energy_industry_index=0, energy_good_index=None),
                          base_tpi={"Y": np.ones(T), "p_m": np.ones((T, 1))}, reform_tpi={"Y": np.ones(T), "p_m": np.ones((T, 1)), "g_n": more_people})
    found = each_channel.changes(ctx)
    np.testing.assert_allclose(found["GDP"][:3], [0.0, 1.0, 1.0])
    assert not found["price the electricity industry charges"].any()


def test_the_last_step_leaves_nothing_out():
    assert experiments.steps()[-1][1] == {}
    assert experiments.steps()[0][1] == dict.fromkeys(["build", "capital", "pays", "carbon", "health"], False)


def test_only_the_run_with_all_channels_can_be_taken_apart():
    with pytest.raises(SystemExit, match="works with 'coupled'"):
        cli.main(["run", "service_costs", "--each-channel"])
