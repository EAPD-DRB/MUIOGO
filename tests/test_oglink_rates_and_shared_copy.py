"""applyPatch: the two interest rates, and several runs in one copy. Real route and datafile; the optimizer is stubbed."""
import json
import shutil
from collections import Counter
from pathlib import Path

import pytest

from Classes.Base import Config
from Classes.Case.DataFileClass import DataFile

LAYERS = ("SC_0", "POLICY", "OTHER")
RUNS = {"BASE": ("SC_0",), "POLICY_RUN": ("SC_0", "POLICY"), "OTHER_RUN": ("SC_0", "OTHER")}


@pytest.fixture
def case(client, monkeypatch, tmp_path):
    storage = tmp_path / "DataStorage"
    storage.mkdir()
    for name in ("Parameters.json", "Variables.json", "Duals.json", "Indicators.json"):
        shutil.copyfile(Path(Config.DATA_STORAGE) / name, storage / name)
    params = json.loads((storage / "Parameters.json").read_text())
    monkeypatch.setattr(Config, "DATA_STORAGE", storage)
    techs = []
    for i, name in (("T1", "SOLAR"), ("T2", "COAL")):
        tech = {"TechId": i, "Tech": name, "Desc": name}
        for group in ("RYTC", "RYTCM", "RYTEM"):
            tech.update({p["id"]: [] for p in params[group]})
        techs.append({**tech, "OAR": ["C"], "EAR": []})
    gen = {
        "osy-version": "5.7", "osy-casename": "Source", "osy-desc": "Disposable test", "osy-date": "2026-12-29",
        "osy-currency": "USD", "osy-mo": "1", "osy-years": ["2030", "2031"],
        "osy-scenarios": [{"ScenarioId": s, "Scenario": s, "Active": True} for s in LAYERS], "osy-tech": techs,
        "osy-comm": [{"CommId": "C", "Comm": "FINAL", "BalanceLevel": "Ts"}],
        "osy-emis": [{"EmisId": "E", "Emis": "CO2e"}],
        "osy-ts": [{"TsId": "L", "Ts": "L", "SE": "S", "DT": "D", "DTB": "B"}],
        "osy-se": [{"SeId": "S", "Se": "1"}], "osy-dt": [{"DtId": "D", "Dt": "1"}],
        "osy-dtb": [{"DtbId": "B", "Dtb": "1"}],
        **{k: [] for k in ("osy-stg", "osy-techGroups", "osy-constraints", "osy-indicators")},
    }
    with client.session_transaction() as session:
        session["osycase"] = None
    assert client.post("/saveCase", json={"data": gen}).get_json()["status_code"] == "created"
    for name, layers in RUNS.items():
        record = {"Case": name, "CaseId": "CS_" + name,
                  "Scenarios": [{"ScenarioId": s, "Scenario": s, "Active": s in layers} for s in LAYERS]}
        assert DataFile("Source").createCaseRun(name, record)["status_code"] == "success"
    monkeypatch.setattr(DataFile, "run", lambda self, solver, caserun: {"status_code": "success", "timer": 0})
    return storage


def ask(client, changes, base="BASE", **body):
    r = client.post("/oglink/applyPatch", json={
        "patch": {"case": "Source", "changes": changes}, "base_caserun": base, **body})
    return r.status_code, r.get_json()


def in_datafile(storage, copy, run, parameter, code=None):
    """The numbers of one parameter in the file the solver reads."""
    block = (storage / copy / "res" / run / "data.txt").read_text().split(f"param {parameter} ", 1)[1].split("\n;", 1)[0]
    lines = [line.split() for line in block.splitlines()[1:] if line.strip()]
    row = next(line for line in lines if line[0] == (code or "RE1"))
    if code or len(row) == 2:
        return [float(x) for x in row[1:]]
    return dict(zip([x for x in lines[0] if x != ":="], map(float, row[1:])))


def rate(code, value, scenario="SC_0", **more):
    return {"group": "DiscountRateIdv", "code": code, "value": value, "scenario": scenario, **more}


def limit(code, value, scenario):
    return {"group": "TotalAnnualMaxCapacityInvestment", "code": code, "year": 2030, "value": value, "scenario": scenario}


def test_both_interest_rates_reach_the_solver(case, client):
    status, out = ask(client, [rate("SOLAR", 0.1005), {"group": "DiscountRate", "value": 0.06, "scenario": "SC_0"}],
                      copy_name="Pair", caserun_name="BASE_2")
    assert status == 200, out
    assert in_datafile(case, "Pair", "BASE_2", "DiscountRateIdv") == {"SOLAR": 0.1005, "COAL": 0.05}
    assert in_datafile(case, "Pair", "BASE_2", "DiscountRate") == [0.06]
    assert json.loads((case / "Source/RT.json").read_text())["DRI"]["SC_0"][0]["T1"] == 0.05
    assert [(c["before"], c["after"], c["year"]) for c in out["changes_applied"]] == [(0.05, 0.1005, None), (0.05, 0.06, None)]


@pytest.mark.parametrize("change, why", [
    (rate("SOLAR", 0.1, year=2030), "leave out 'year'"),
    (rate("WIND", 0.1), "is not in this case"),
    ({"group": "DiscountRateIdv", "value": 0.1}, "missing 'code'"),
    ({"group": "DiscountRate", "value": 0.1, "code": "SOLAR"}, "one value for the region"),
    ({"group": "Demand", "code": "FINAL", "value": 1}, "missing 'year'"),
])
def test_a_wrong_change_is_named_and_leaves_nothing(case, client, change, why):
    status, out = ask(client, [change], copy_name="Pair")
    assert status == 422 and why in out["blocked"][0]["reason"]
    assert not (case / "Pair").exists()


def test_a_policy_run_joins_the_base_run_in_one_copy(case, client):
    assert ask(client, [rate("SOLAR", 0.1)], copy_name="Pair", caserun_name="BASE_2")[0] == 200
    for policy, layer, value in (("POLICY_RUN", "POLICY", 3), ("OTHER_RUN", "OTHER", 5)):
        status, out = ask(client, [limit("COAL", value, layer)], policy, copy_name="Pair", caserun_name=policy + "_2", add_to_copy=True)
        assert status == 200, out
        assert in_datafile(case, "Pair", policy + "_2", "TotalAnnualMaxCapacityInvestment", "COAL")[0] == value
        assert in_datafile(case, "Pair", policy + "_2", "DiscountRateIdv")["SOLAR"] == 0.1        # the base run's rate
    assert sorted(p.stem for p in (case / "Pair/oglink/applied").iterdir()) == ["BASE_2", "OTHER_RUN_2", "POLICY_RUN_2"]
    # the same name solves that run again, and the others stay
    assert ask(client, [limit("COAL", 4, "POLICY")], "POLICY_RUN_2", copy_name="Pair", caserun_name="POLICY_RUN_2", add_to_copy=True)[0] == 200
    assert in_datafile(case, "Pair", "POLICY_RUN_2", "TotalAnnualMaxCapacityInvestment", "COAL")[0] == 4
    runs = [c["Case"] for c in json.loads((case / "Pair/view/resData.json").read_text())["osy-cases"]]
    assert runs == [*RUNS, "BASE_2", "POLICY_RUN_2", "OTHER_RUN_2"]


def test_what_would_spoil_a_copy_is_refused_and_the_copy_stays_as_it_was(case, client):
    assert ask(client, [rate("SOLAR", 0.1)], copy_name="Pair", caserun_name="BASE_2")[0] == 200
    shutil.copytree(case / "Source", case / "ByHand")
    before = {p: p.read_bytes() for p in (case / "Pair").rglob("*") if p.is_file()}
    for changes, base, body, why in (
            ([rate("SOLAR", 0.2)], "POLICY_RUN", dict(copy_name="Pair", caserun_name="P"), "also used by the run 'BASE_2'"),
            ([rate("WIND", 0.2, "POLICY")], "POLICY_RUN", dict(copy_name="Pair", caserun_name="P"), "cannot be applied"),
            ([limit("COAL", 3, "POLICY")], "POLICY_RUN", dict(copy_name="Pair", caserun_name="OTHER_RUN"), "already exists"),
            ([limit("COAL", 3, "POLICY")], "POLICY_RUN", dict(copy_name="Pair", caserun_name="BASE_2"), "other scenarios"),
            ([limit("COAL", 3, "POLICY")], "POLICY_RUN", dict(copy_name="ByHand"), "not an OG-link copy"),
            ([limit("COAL", 3, "POLICY")], "POLICY_RUN", dict(copy_name="Source"), "not an OG-link copy"),
            ([limit("COAL", 3, "POLICY")], "POLICY_RUN", dict(), "needs the 'copy_name'")):
        status, out = ask(client, changes, base, add_to_copy=True, **body)
        assert status in (400, 409, 422) and why in out["message"], out
    assert {p: p.read_bytes() for p in (case / "Pair").rglob("*") if p.is_file()} == before
    assert not (case / "Pair/res/P").exists()


def test_a_changed_structure_leaves_an_existing_copy_as_it_was(case, client, monkeypatch):
    from Classes.OGLink.PatchApply import OGLinkPatch
    assert ask(client, [rate("SOLAR", 0.1)], copy_name="Pair", caserun_name="BASE_2")[0] == 200
    before = {p: p.read_bytes() for p in (case / "Pair").rglob("*") if p.is_file()}
    rows = iter((Counter({("SpecifiedAnnualDemand", "FINAL"): 1}), Counter()))
    monkeypatch.setattr(OGLinkPatch, "datafile_rows", staticmethod(lambda *a: next(rows)))
    status, out = ask(client, [limit("COAL", 3, "POLICY")], "POLICY_RUN", copy_name="Pair", caserun_name="P", add_to_copy=True)
    assert status == 422 and out["finding"] == "datafile_structure_changed"
    assert out["rows"] == ["SpecifiedAnnualDemand FINAL"]
    assert {p: p.read_bytes() for p in (case / "Pair").rglob("*") if p.is_file()} == before


def test_a_copy_in_which_clews_solves_is_not_remade(case, client, monkeypatch):
    from Classes.OGLink.PatchApply import OGLinkPatch, OGLinkPatchError
    seen = []

    def solve(self, *a):
        with pytest.raises(OGLinkPatchError, match="still solves in 'Pair'") as refused:
            OGLinkPatch.apply({}, "BASE", copy_name="Pair", overwrite_copy=True)
        seen.append(refused.value.http)
        return {"status_code": "error", "timer": ""}
    monkeypatch.setattr(DataFile, "run", solve)
    assert ask(client, [rate("SOLAR", 0.1)], copy_name="Pair")[0] == 500
    assert seen == [409] and OGLinkPatch.solving() == []


def test_a_copy_of_a_copy_starts_with_no_runs_of_its_own(case, client):
    assert ask(client, [rate("SOLAR", 0.1)], copy_name="Pair", caserun_name="BASE_2")[0] == 200
    r = client.post("/oglink/applyPatch", json={"patch": {"case": "Pair", "changes": [rate("SOLAR", 0.2)]},
                                                "base_caserun": "BASE_2", "copy_name": "Second", "caserun_name": "BASE_3"})
    assert r.status_code == 200, r.get_json()
    assert [p.stem for p in (case / "Second/oglink/applied").iterdir()] == ["BASE_3"]


def test_the_first_carbon_price_of_a_case_reaches_the_solver(case, client):
    """The generator writes no row for an emission without a price, so the first price adds one."""
    assert ask(client, [rate("SOLAR", 0.1)], copy_name="Pair", caserun_name="BASE_2")[0] == 200
    price = [{"group": "EmissionsPenalty", "code": "CO2e", "year": y, "value": v, "scenario": "POLICY"} for y, v in ((2030, 10), (2031, 12.5))]
    status, out = ask(client, price, "POLICY_RUN", copy_name="Pair", caserun_name="P", add_to_copy=True)
    assert status == 200, out
    assert in_datafile(case, "Pair", "P", "EmissionsPenalty", "CO2e") == [10, 12.5]
    assert "CO2e" not in (case / "Pair/res/BASE_2/data.txt").read_text().split("param EmissionsPenalty ", 1)[1].split("\n;", 1)[0]


def test_a_new_demand_row_is_still_a_changed_structure(case, client):
    """A final use that had no demand: only a technology's limits may add a row."""
    status, out = ask(client, [{"group": "Demand", "code": "FINAL", "year": 2030, "value": 5}], copy_name="Pair")
    assert status == 422 and "SpecifiedAnnualDemand FINAL" in out["rows"]
    assert (case / "Pair").is_dir()                                    # a new copy is kept for inspection
