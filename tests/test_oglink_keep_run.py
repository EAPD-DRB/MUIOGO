"""keepRun: a run solved in a copy becomes a run of the case. Real routes and datafile; the optimizer is stubbed."""
import json

import pytest
from tests.test_oglink_rates_and_shared_copy import (  # noqa: F401
    ask,
    case,
    in_datafile,
    limit,
    rate,
)

from Classes.Case.DataFileClass import DataFile

pytestmark = pytest.mark.usefixtures("case")
CHANGES = [rate("SOLAR", 0.1005, "POLICY"), limit("COAL", 7.5, "POLICY")]


@pytest.fixture
def linked(case, client):  # noqa: F811
    """A case the link made, and a run solved in a copy of it."""
    (case / "Source/oglink").mkdir()
    (case / "Source/oglink/linked.json").write_text("{}")
    solve(case, client, CHANGES)
    return case / "Source"


def solve(storage, client, changes):
    status, out = ask(client, changes, base="POLICY_RUN", copy_name="Source_loop", caserun_name="ROUND", overwrite_copy=True)
    assert status == 200, out
    made = storage / "Source_loop/res/ROUND"
    (made / "csv").mkdir(exist_ok=True)
    (made / "csv/NewCapacity.csv").write_text("r,t,y,NewCapacity\nRE1,COAL,2030,7.5\n")
    (made / "lp.lp").write_text("large")


def keep(client, name="Coal and tax", **more):
    r = client.post("/oglink/keepRun", json={"case": "Source", "copy_name": "Source_loop", "caserun": "ROUND", "base_caserun": "POLICY_RUN",
                                             "name": name, "description": "Final plan", **more})
    return r.status_code, r.get_json()


def everything(d):
    return {p.relative_to(d): p.read_bytes() for p in d.rglob("*") if p.is_file()}


def limits(d, scenario, value):
    tables = json.loads((d / "RYT.json").read_text())
    tables["TAMaxCI"][scenario][0]["2030"] = value
    (d / "RYT.json").write_text(json.dumps(tables))


def names(d):
    return [s["Scenario"] for s in json.loads((d / "genData.json").read_text())["osy-scenarios"]]


def test_the_case_gives_the_solver_what_the_run_was_solved_with(linked, client):
    before = {}
    for run in ("BASE", "POLICY_RUN", "OTHER_RUN"):
        DataFile("Source").generateDatafile(run)
        before[run] = (linked / "res" / run / "data.txt").read_bytes()
    status, out = keep(client)
    assert status == 200, out
    DataFile("Source").generateDatafile("Coal and tax")             # what Run does first
    assert (linked / "res/Coal and tax/data.txt").read_bytes() == (linked.parent / "Source_loop/res/ROUND/data.txt").read_bytes()
    assert in_datafile(linked.parent, "Source", "Coal and tax", "DiscountRateIdv")["SOLAR"] == 0.1005
    assert (linked / "res/Coal and tax/csv/NewCapacity.csv").is_file() and not (linked / "res/Coal and tax/lp.lp").exists()
    for run, was in before.items():                                 # the runs that were there get nothing
        DataFile("Source").generateDatafile(run)
        assert (linked / "res" / run / "data.txt").read_bytes() == was


def test_it_is_a_scenario_of_its_own_on_top_of_the_policy(linked, client):
    _, out = keep(client)
    runs = {r["Case"]: r for r in json.loads((linked / "view/resData.json").read_text())["osy-cases"]}
    on = {name: [s["ScenarioId"] for s in r["Scenarios"] if s["Active"]] for name, r in runs.items()}
    assert on == {"BASE": ["SC_0"], "POLICY_RUN": ["SC_0", "POLICY"], "OTHER_RUN": ["SC_0", "OTHER"], "Coal and tax": ["SC_0", "POLICY", out["scenario"]]}
    layer = json.loads((linked / "RYT.json").read_text())["TAMaxCI"][out["scenario"]]
    assert {r["TechId"]: (r["2030"], r["2031"]) for r in layer} == {"T1": (None, None), "T2": (7.5, None)}


def test_a_scenario_run_again_replaces_its_own_plan(linked, client):
    keep(client)
    keep(client, "Second")
    solve(linked.parent, client, [rate("SOLAR", 0.07, "POLICY")])
    status, out = keep(client)
    assert status == 200, out
    assert names(linked) == ["SC_0", "POLICY", "OTHER", "Second", "Coal and tax"]
    assert in_datafile(linked.parent, "Source", "Coal and tax", "DiscountRateIdv")["SOLAR"] == 0.07
    layer = json.loads((linked / "RYT.json").read_text())["TAMaxCI"][out["scenario"]]
    assert all(r["2030"] is None for r in layer)                    # the first plan's limit is gone


@pytest.mark.parametrize("spoil, more, http, says", [
    (lambda d: None, {"name": "POLICY_RUN"}, 409, "not kept by the link"),
    (lambda d: (d / "oglink/linked.json").unlink(), {}, 409, "not made by the link"),
    (lambda d: None, {"caserun": "NOBODY"}, 404, "was not solved"),
    (lambda d: limits(d, "SC_0", 3.0), {}, 409, "other inputs"),
    (lambda d: None, {"name": "../out"}, 400, ""),
])
def test_a_run_that_cannot_be_kept_leaves_the_case_as_it_was(linked, client, spoil, more, http, says):
    spoil(linked)
    before = everything(linked)
    status, out = keep(client, **more)
    assert status == http and says in out["message"], out
    assert everything(linked) == before


def test_a_run_somebody_made_under_a_kept_name_is_not_replaced(linked, client):
    keep(client)
    path = linked / "view/resData.json"
    runs = json.loads(path.read_text())
    for s in runs["osy-cases"][-1]["Scenarios"]:
        s["Active"] = s["ScenarioId"] == "SC_0"
    path.write_text(json.dumps(runs))
    before = everything(linked)
    assert keep(client)[0] == 409 and everything(linked) == before


def test_other_sites_are_refused(client):
    r = client.post("/oglink/keepRun", json={}, headers={"Origin": "https://example.org"})
    assert r.status_code == 403
