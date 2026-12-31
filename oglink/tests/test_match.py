"""The match of a CLEWS pair to the economy: which scenario gets what, and what a policy run may build in the past."""
import argparse
import csv
import json
from types import SimpleNamespace

import pytest

from oglink import cli, country, match

YEARS = range(2023, 2027)
RUNS = {"BASE": ["SC_0"], "COAL_OUT": ["SC_0", "COAL"], "GREEN": ["SC_0", "RE"]}


@pytest.fixture
def case(tmp_path, monkeypatch):
    d = tmp_path / "storage/Land"
    (d / "view").mkdir(parents=True)
    layers = ["SC_0", "COAL", "RE"]
    (d / "genData.json").write_text(json.dumps({
        "osy-years": [str(y) for y in YEARS], "osy-scenarios": [{"ScenarioId": s} for s in layers],
        "osy-tech": [{"Tech": t, "TechId": i} for t, i in (("SOLAR", "T1"), ("PLANT", "T2"), ("FREE", "T3"))]}))
    (d.parent / "Parameters.json").write_text(json.dumps({
        "R": [{"id": "DR", "default": 0.05}], "RT": [{"id": "DRI", "default": 0.05}]}))
    (d / "R.json").write_text(json.dumps({"DR": {s: [{"value": None}] for s in layers}}))
    write_rates(d)
    (d / "view/resData.json").write_text(json.dumps({"osy-cases": [
        {"Case": r, "Scenarios": [{"ScenarioId": s, "Active": s in on} for s in layers]} for r, on in RUNS.items()]}))
    for r in RUNS:
        (d / "res" / r / "csv").mkdir(parents=True)
    monkeypatch.setattr(country, "resolve_country", lambda selector, config_file=None: country.PHL)
    monkeypatch.setattr(match, "rates_of_the_economy", lambda *a, **k: {"SOLAR": 0.1, "PLANT": 0.12})
    return d


def write_rates(d, **by_layer):
    none = {"T1": None, "T2": None, "T3": None}
    (d / "RT.json").write_text(json.dumps({"DRI": {
        "SC_0": [{**none, "T2": 0.12}], **{s: [{**none, **by_layer.get(s, {})}] for s in ("COAL", "RE")}}}))


def built(folder, rows):
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "NewCapacity.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["r", "t", "y", "NewCapacity"])
        w.writerows(["RE1", t, y, v] for (t, y), v in rows.items())


@pytest.fixture
def muiogo(monkeypatch, tmp_path):
    """MUIOGO's answer: a solved run whose past is ``past[run]``, and the rates it was sent."""
    s = SimpleNamespace(asked=[], past={}, rates={})

    def apply(patch, run, *, base_url, solver, **options):
        s.asked.append((run, patch["changes"], options))
        s.rates |= {c["code"]: c["value"] for c in patch["changes"] if c["group"] == "DiscountRateIdv"}
        out = tmp_path / "copy/res" / options["caserun_name"] / "csv"
        built(out, s.past.get(run, {("PLANT", 2023): 2.0, ("SOLAR", 2025): 9.0}))
        return {"csv_dir": str(out)}
    monkeypatch.setattr(match, "apply_via_muiogo", apply)
    monkeypatch.setattr(match.clews_costs, "run_inputs_file", lambda d: d)
    monkeypatch.setattr(match.clews_costs, "read_inputs", lambda *a: {
        "DiscountRateIdv": (0.12, {("RE1", t): v for t, v in s.rates.items()}), "EmissionsPenalty": (0.0, {})})
    return s


def go(case, tmp_path, *more, policies=("COAL_OUT", "GREEN")):
    return cli.main(["match", "--country", "phl", "--case", "Land", "--base-caserun", "BASE", "--policy-caserun", *policies,
                     "--datastorage", str(case.parent), "--out", str(tmp_path / "out"), *more])


def test_all_runs_get_the_rates_and_each_policy_gets_the_base_runs_past(case, tmp_path, muiogo):
    out = go(case, tmp_path)
    (first, rates, how), *policies = muiogo.asked
    assert first == "BASE" and not how.get("add_to_copy") and how["copy_name"] == "Land_matched"
    assert rates == [{"group": "DiscountRateIdv", "code": "SOLAR", "value": 0.1, "scenario": "SC_0"}]      # PLANT has it already
    for (run, limits, how), layer in zip(policies, ("COAL", "RE")):
        assert how["add_to_copy"] and how["copy_name"] == "Land_matched" and {c["scenario"] for c in limits} == {layer}
        # two technologies whose equipment costs money, the two years before 2025, a lower and an upper limit
        assert len(limits) == 8 and {c["year"] for c in limits} == {2023, 2024}
        plant = {c["group"]: c["value"] for c in limits if (c["code"], c["year"]) == ("PLANT", 2023)}
        assert 1.99 < plant["TotalAnnualMinCapacityInvestment"] < 2 < plant["TotalAnnualMaxCapacityInvestment"] < 2.01
        assert all(0 <= c["value"] < 1e-5 for c in limits if (c["code"], c["year"]) != ("PLANT", 2023))
    assert list(out["runs"]) == ["BASE", "COAL_OUT", "GREEN"] and out["past_years"] == [2023, 2024]


def test_a_policy_that_still_changes_the_past_stops(case, tmp_path, muiogo):
    muiogo.past["GREEN"] = {("PLANT", 2023): 1.5}
    with pytest.raises(SystemExit, match="GREEN still builds something else than the base run before 2025"):
        go(case, tmp_path)


def test_cheap_money_that_is_the_policy_is_kept_and_said(case, tmp_path, muiogo, capsys):
    write_rates(case, RE={"T1": 0.03})
    assert go(case, tmp_path)["keeps_its_own_rate"] == {"GREEN": ["SOLAR"]}
    assert "say who pays for it" in capsys.readouterr().out


def test_a_policy_without_a_scenario_of_its_own_stops(case, tmp_path, muiogo):
    with pytest.raises(SystemExit, match="scenario of its own"):
        go(case, tmp_path, policies=("BASE",))
    assert not muiogo.asked


def test_a_dry_run_sends_nothing(case, tmp_path, muiogo):
    assert go(case, tmp_path, "--dry-run")["status"] == "dry_run" and not muiogo.asked


def test_runs_without_results_are_named(case, tmp_path, muiogo):
    (case / "res/GREEN/csv").rmdir()
    with pytest.raises(SystemExit, match="no results in.*GREEN"):
        go(case, tmp_path)


def test_a_scenario_files_carbon_price_goes_to_the_policy_run_and_is_checked(case, tmp_path, muiogo, monkeypatch):
    args = argparse.Namespace(country="phl", countries=None, case="Land", base_caserun="BASE", policy_caserun=["GREEN"], og_baseline=None, workers=1,
                                  copy_name=None, replace_copy=False, datastorage=str(case.parent), muiogo_url="", solver="CBC", out=str(tmp_path / "out"), dry_run=False)
    price = [{"group": "EmissionsPenalty", "code": "CO2e", "year": 2026, "value": 10.0}]
    with pytest.raises(ValueError, match="did not get these changes in GREEN"):         # the stub's answer has no price
        match.run_match(args, policy_changes=price)
    (_, base, _), (_, policy, _) = muiogo.asked
    assert not [c for c in base if c["group"] == "EmissionsPenalty"]
    assert [c for c in policy if c["group"] == "EmissionsPenalty"] == [{**price[0], "scenario": "RE"}]
    read = match.clews_costs.read_inputs
    monkeypatch.setattr(match.clews_costs, "read_inputs", lambda *a: {**read(*a), "EmissionsPenalty": (0.0, {("RE1", "CO2e", 2026): 10.0})})
    assert match.run_match(args, policy_changes=price)["status"] == "solved"


def test_the_warning_gives_the_command_for_the_two_runs(case):
    from oglink.fixes import match_runs
    said = match_runs(country.PHL, str(case / "res/BASE/csv"), str(case / "res/GREEN/csv"))
    assert "--case Land --base-caserun BASE --policy-caserun GREEN" in said
    assert "one case" in match_runs(country.PHL, "/a/base", "/b/policy")
