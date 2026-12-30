"""One scenario file: what it must say, what stops it, and that a run hands each part to the right model."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from oglink import cli, country, loop, match, registry, scenario

CASE, TECHS, LAYERS = "Land", ("PLANT", "WIRE", "CAR"), ("SC_0", "GREEN")


@pytest.fixture
def land(tmp_path, monkeypatch):
    """A small case in MUIOGO's storage with a solved base run and a solved policy run. ``land.policy(...)`` makes the policy run again."""
    from test_connections import INDUSTRIES, YEARS, toy

    d = tmp_path / "storage" / CASE
    (d / "view").mkdir(parents=True)

    def rows(name, group, parameter, layers):
        (d / f"{name}.json").write_text(json.dumps({parameter: {s: [group(s in layers and layers[s])] for s in LAYERS}}))
    (d / "genData.json").write_text(json.dumps({
        "osy-years": [str(y) for y in YEARS], "osy-tech": [{"Tech": t, "TechId": t} for t in TECHS],
        "osy-scenarios": [{"ScenarioId": "SC_0", "Scenario": "BASE"}, {"ScenarioId": "GREEN", "Scenario": "Green power"}],
        "osy-emis": [{"Emis": "CO2e", "EmisId": "E", "UnitId": "MTon"}], "osy-comm": []}))
    (d.parent / "Parameters.json").write_text(json.dumps({
        "R": [{"id": "DR", "default": 0.05}], "RT": [{"id": "DRI", "default": 0.05}], "RYE": [{"id": "EP", "default": 0}]}))
    (d / "R.json").write_text(json.dumps({"DR": {s: [{"value": None}] for s in LAYERS}}))
    (d / "view/resData.json").write_text(json.dumps({"osy-cases": [
        {"Case": r, "Scenarios": [{"ScenarioId": s, "Active": s in on} for s in LAYERS]} for r, on in (("NOW", LAYERS[:1]), ("LATER", LAYERS))]}))
    land = SimpleNamespace(case=d, file=tmp_path / "s.json", out=tmp_path / "out")
    land.rates = lambda **own: rows("RT", lambda x: {**dict.fromkeys(TECHS), **(x or {})}, "DRI", own)
    land.carbon = lambda **own: rows("RYE", lambda x: {"EmisId": "E", **{str(y): x or None for y in YEARS}}, "EP", own)
    land.rates()
    land.carbon()
    made = iter(range(99))

    def policy(**changes):
        folder = d / "res/LATER"
        if folder.exists():
            folder.rename(tmp_path / f"old{next(made)}")
        toy(folder, **{"plant": 500.0, "cost": {"PLANT": 10}, **changes})
    toy(d / "res/NOW", cost={"PLANT": 10})
    policy()
    land.policy = policy
    here = country.config_from_dict({"name": "Land", "un_code": "1", "og_repo": "og-land", "gdp_musd": 1000, "og_start_year": 2025, "power_prefix": "PLANT",
                                     "busbar_electricity": "GRID", "public_power_markers": ["WIRE"], "electricity_fuel": "WIRED", "demand_commodity": "HOMES",
                                     "use_map": {"HOMES": "electricity in homes", "WORKS": "Factories", "TRIPS": "whole economy"}})
    monkeypatch.setattr(country, "resolve_country", lambda selector, config_file=None: here)
    monkeypatch.setattr(registry, "lookup", lambda c, **k: "entry")
    monkeypatch.setattr(registry, "industries", lambda e: (INDUSTRIES, "Power"))
    return land


def text(clews=None, **economy):
    return {"name": "Green, homes protected!", "country": "land",
            "clews": {"case": CASE, "base_run": "NOW", "policy_run": "LATER", "carbon_price": "none", **(clews or {})},
            "economy": {"budget_pays": "none", "budget_money": "none", "incentives": "none", "carbon_money": "none", **economy}}


def go(land, what, d, *more):
    land.file.write_text(json.dumps(d))
    return cli.main(["scenario", what, str(land.file), "--datastorage", str(land.case.parent), "--out", str(land.out), *more])


# --- the file --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change, says", [
    (lambda d: d["economy"].pop("carbon_money"), "'carbon_money' is missing in 'economy'; write \"none\" if there is none"),
    (lambda d: d["clews"].pop("policy_run"), "'policy_run' is missing in 'clews'"),
    (lambda d: d.pop("economy"), "'economy' must hold: budget_pays, budget_money"),
    (lambda d: d["economy"].update(budget_pay=1), "'budget_pay' in 'economy' is not something a scenario has"),
    (lambda d: d.update(name="?!"), "cannot name a folder"),
    (lambda d: d["economy"].update(budget_pays=50), "budget_pays must say for what"),
    (lambda d: d["clews"].update(carbon_price=25), "give dollars a ton by year"),
    (lambda d: d["clews"].update(carbon_price={"2025": -1}), "give dollars a ton by year"),
    (lambda d: d["clews"].update(part_of_the_policy=["prices"]), "it can name: 'demand', 'interest rates', 'cheaper equipment'"),
])
def test_a_file_that_leaves_something_open_stops(land, change, says):
    d = text()
    change(d)
    with pytest.raises(SystemExit, match=re.escape(says)):
        go(land, "check", d)


def test_a_carbon_price_follows_a_straight_line_between_the_years_given():
    assert scenario.price_by_year({2026: 10, 2030: 30}, range(2025, 2033)) == {
        2026: 10, 2027: 15, 2028: 20, 2029: 25, 2030: 30, 2031: 30, 2032: 30}


# --- the check ------------------------------------------------------------------------------------------------

def test_a_scenario_without_contradictions_is_told_and_solves_nothing(land, capsys):
    found = go(land, "check", text(budget_pays={"electricity in homes": 50}, budget_money={"transfers": 60, "public works": 40}))
    said = capsys.readouterr().out
    assert not found.problems and "READY" in said and "NOT READY" not in said
    for part in ("The policy is the scenario Green power of Land, on top of NOW", "The budget pays 50% of the extra cost of electricity in homes",
                 "60% transfers and 40% public works"):
        assert part in said
    assert not land.out.exists()


PRICE = {"carbon_price": {"2025": 10, "2026": 20}}


@pytest.mark.parametrize("clews, economy, says", [
    (PRICE, {}, "there is a carbon price, and nobody gets the money"),
    ({}, {"carbon_money": "transfers"}, "there is no carbon price"),
    ({}, {"budget_pays": {"everything": 10}}, "does not say where it finds the money"),
    ({}, {"budget_money": "transfers"}, "the budget pays nothing"),
    ({}, {"budget_pays": {"everything": 10}, "budget_money": {"transfers": 60}}, "add up to 60%"),
    ({}, {"budget_pays": {"BOATS": 10}, "budget_money": "transfers"}, "no final use of this CLEWS case"),
    ({}, {"incentives": ["PLANT"], "budget_money": "transfers"}, "builds none of them cheaper"),
    ({"part_of_the_policy": "demand"}, {}, "changes nothing there"),
    ({"carbon_price": {"2024": 5}}, {"carbon_money": "transfers"}, "use years from 2025"),
])
def test_two_parts_that_disagree_stop(land, capsys, clews, economy, says):
    with pytest.raises(SystemExit, match="Nothing was solved"):
        go(land, "run", text(clews, **economy))
    said = capsys.readouterr().out
    assert "NOT READY: 1 thing to settle" in said and says in said and "fix:" in said


@pytest.mark.parametrize("change, name, says", [
    (lambda x: x.policy(demand={"HOMES": 90.0, "WORKS": 20.0}), "demand", "asks for another demand than the base run: HOMES"),
    (lambda x: x.rates(GREEN={"PLANT": 0.02}), "interest rates", "has its own interest rates in CLEWS: PLANT"),
    (lambda x: x.policy(cost={"PLANT": 8}), "cheaper equipment", "makes equipment cheaper to build: PLANT"),
])
def test_what_the_policy_changes_besides_its_plants_is_asked_and_can_be_kept(land, capsys, change, name, says):
    change(land)
    assert says in _stops(land, capsys, text())
    assert not go(land, "check", text({"part_of_the_policy": [name]})).problems


def _stops(land, capsys, d):
    capsys.readouterr()
    with pytest.raises(SystemExit, match="Nothing was solved"):
        go(land, "check", d)
    return capsys.readouterr().out


def test_cheaper_plants_that_the_budget_pays_for_need_no_other_answer(land):
    land.policy(cost={"PLANT": 8}, built={"PLANT": 1})
    assert not go(land, "check", text(incentives="PLANT", budget_money="transfers")).problems


def test_two_carbon_prices_stop(land, capsys):
    land.carbon(GREEN=5)
    assert "LATER has a carbon price in CLEWS already" in _stops(land, capsys, text(PRICE, carbon_money="transfers"))


# --- the run --------------------------------------------------------------------------------------------------

@pytest.fixture
def solved(land, monkeypatch):
    """What ``match`` and ``loop`` are asked, without solving."""
    asked = SimpleNamespace(match=[], loop=[])

    def run_match(args, policy_changes=()):
        copy = land.case.parent / args.copy_name
        (copy / "oglink").mkdir(parents=True, exist_ok=True)
        runs = {r: copy / "res" / f"{r}_MATCHED" / "csv" for r in (args.base_caserun, *args.policy_caserun)}
        for p in runs.values():
            p.mkdir(parents=True, exist_ok=True)
        asked.match.append((args, policy_changes))
        return {"copy": args.copy_name, "runs": {k: str(v) for k, v in runs.items()}}
    monkeypatch.setattr(match, "run_match", run_match)
    asked.rates = {"PLANT": 0.1}
    monkeypatch.setattr(match, "rates_of_the_economy", lambda c, dirs, out, cfg: asked.rates)
    monkeypatch.setattr(loop, "run_loop", lambda args, solve_reform=None: asked.loop.append(args) or {"settled": True})
    monkeypatch.setattr(scenario, "is_running", lambda url: True)
    return asked


def test_a_run_gives_each_model_its_part(land, solved):
    go(land, "run", text({**PRICE, "part_of_the_policy": []}, carbon_money="transfers"), "--each-channel")
    (args, changes), (then,) = solved.match[0], solved.loop
    assert [(c["group"], c["code"], c["year"], c["value"]) for c in changes] == [("EmissionsPenalty", "CO2e", 2025, 10), ("EmissionsPenalty", "CO2e", 2026, 20)]
    assert (args.case, args.base_caserun, args.policy_caserun) == (CASE, "NOW", ["LATER"])
    assert (then.case, then.base_caserun, then.policy_caserun) == (args.copy_name, "NOW_MATCHED", "LATER_MATCHED")
    assert then.choices == {"carbon_money": "transfers"} and then.demand is None and then.each_channel and then.experiment == "coupled"
    folder = land.out / "green-homes-protected"
    assert Path(then.out) == folder.resolve() and json.loads((folder / "scenario.json").read_text()) == json.loads(land.file.read_text())


def test_scenarios_with_the_same_clews_part_share_one_matched_copy(land, solved):
    go(land, "run", text())
    go(land, "run", {**text(budget_pays={"everything": 50}, budget_money="borrowing"), "name": "Other money"})
    assert len(solved.match) == 1 and len({a.case for a in solved.loop}) == 1
    go(land, "run", {**text(PRICE, carbon_money="transfers"), "name": "With a price"})
    land.rates(SC_0={"PLANT": 0.07})
    go(land, "run", {**text(), "name": "The case changed"})
    solved.rates = {"PLANT": 0.11}
    go(land, "run", {**text(), "name": "The economy changed"})
    assert len(solved.match) == 4 and len({a.case for a in solved.loop}) == 4


def test_results_of_another_scenario_with_the_same_name_are_kept(land, solved):
    go(land, "run", text())
    with pytest.raises(SystemExit, match="another scenario with this name"):
        go(land, "run", text(budget_pays={"everything": 50}, budget_money="borrowing"))
    go(land, "run", text())
    go(land, "run", text(budget_pays={"everything": 50}, budget_money="borrowing"), "--replace")
    assert len(solved.loop) == 3


def test_a_demand_that_is_the_policy_is_scaled_and_not_replaced(land, solved):
    land.policy(demand={"HOMES": 90.0, "WORKS": 20.0})
    go(land, "run", text({"part_of_the_policy": ["demand"]}))
    assert solved.loop[0].demand == "scale"


def test_the_file_and_not_the_countries_entry_says_who_pays():
    from dataclasses import replace
    c = replace(country.PHL, scenario=replace(country.PHL.scenario, budget_pays={"everything": 10}, budget_money="transfers"))
    s = country.with_choices(c, {"carbon_money": "borrowing"}).scenario
    assert (s.budget_pays, s.budget_money, s.incentives, s.carbon_money) == ({}, None, (), "borrowing")
    assert c.scenario.budget_pays == {"everything": 10}
