"""The linked baseline: made once and right for every run in it, then scenarios that need no preparation and can be repeated."""
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from oglink import (
    clews_case,
    cli,
    country,
    linked,
    loop,
    match,
    provenance,
    registry,
    runtime,
    simulate,
)
from oglink.fixes import fix, note

TECHS, LAYERS = ("PLANT", "WIRE", "CAR"), {"SC_0": "BASE", "GREEN": "Green power", "EARLY": "Early start"}
RUNS = {"NOW": ["SC_0"], "OLD": ["SC_0"], "LATER": ["SC_0", "GREEN"], "SOONER": ["SC_0", "EARLY"]}
WANTS = {"NOW": 2.0, "LATER": 3.0, "SOONER": 4.0}               # what each run builds in 2024 when nothing holds it
RATES = {"PLANT": 0.1, "WIRE": 0.09}


class Muiogo:
    """MUIOGO on small files: it copies a case, writes values, solves a run and deletes one."""

    def __init__(self, storage):
        self.storage, self.asked, self.wants, self.solved, self.edited = storage, [], dict(WANTS), [], {}

    def write(self, url, case, run):
        """The inputs of a run as the case is now: as they were, unless somebody edited them."""
        path = self.storage / case / "res" / run / "data.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.edited.get(run) or (path.read_text() if path.is_file() else ""))

    def run(self, url, case, run, solver):
        self.solved.append(run)
        self.solve(case, run)
        self.write(url, case, run)
        shutil.copy2(self.storage / case / "res" / run / "data.txt", self.storage / case / "res" / run / "data_processed.txt")

    def solve(self, case, run, **more):
        from test_connections import toy
        d = self.storage / case
        order = clews_case.read_active_scenario_order(d, run)
        limits = [r["2024"] for s in order for r in json.loads((d / "RYT.json").read_text())["TAMaxCI"][s] if r["TechId"] == "PLANT" and r["2024"] is not None]
        shutil.rmtree(d / "res" / run, ignore_errors=True)
        rates = clews_case.read_rates(d, run)
        toy(d / "res" / run, **{"cost": {"PLANT": 10, "WIRE": 5}, "built": {"PLANT": 1}, "plant_rate": {t: rates[t] for t in TECHS} | {None: 0.05},
                                "plant": 300.0 + 200.0 * (len(order) > 1), "can_make": {"PLANT": "GRID"} if order[-1] == "GREEN" else None,
                                "per_unit": {"CAR": 3} if order[-1] == "EARLY" else None, **more})
        with open(d / "res" / run / "csv/NewCapacity.csv", "a") as f:
            f.write(f"RE1,PLANT,2024,{min([self.wants[run.removesuffix(linked.ENDING)], *limits[-1:]])}\n")
        return str(d / "res" / run / "csv")

    def apply(self, patch, run, *, base_url, solver, copy_name, caserun_name, add_to_copy=False):
        self.asked.append((run, patch["changes"], add_to_copy))
        d = self.storage / copy_name
        if not add_to_copy:
            shutil.copytree(self.storage / patch["case"], d)
            (d / "oglink").mkdir()
            (d / "oglink/created.json").write_text("{}")
        runs = json.loads((d / "view/resData.json").read_text())
        if caserun_name not in [r["Case"] for r in runs["osy-cases"]]:
            runs["osy-cases"].append({**next(r for r in runs["osy-cases"] if r["Case"] == run), "Case": caserun_name})
            (d / "view/resData.json").write_text(json.dumps(runs))
        for c in patch["changes"]:
            name, key = {"DiscountRateIdv": ("RT", "DRI"), "TotalAnnualMaxCapacityInvestment": ("RYT", "TAMaxCI"),
                         "TotalAnnualMinCapacityInvestment": ("RYT", "TAMinCI")}[c["group"]]
            tables = json.loads((d / f"{name}.json").read_text())
            row = tables[key][c["scenario"]][0] if name == "RT" else next(r for r in tables[key][c["scenario"]] if r["TechId"] == c["code"])
            row[c["code"] if name == "RT" else str(c["year"])] = c["value"]
            (d / f"{name}.json").write_text(json.dumps(tables))
        return {"csv_dir": self.solve(copy_name, caserun_name)}

    def delete(self, url, case, run):
        d = self.storage / case
        shutil.rmtree(d / "res" / run)
        runs = json.loads((d / "view/resData.json").read_text())
        (d / "view/resData.json").write_text(json.dumps({"osy-cases": [r for r in runs["osy-cases"] if r["Case"] != run]}))


@pytest.fixture
def land(tmp_path, monkeypatch):
    from test_connections import INDUSTRIES
    d = tmp_path / "storage/Land"
    (d / "view").mkdir(parents=True)
    years = ("2024", "2025", "2026")
    (d / "genData.json").write_text(json.dumps({
        "osy-years": years, "osy-tech": [{"Tech": t, "TechId": t} for t in TECHS], "osy-emis": [], "osy-comm": [],
        "osy-scenarios": [{"ScenarioId": k, "Scenario": v} for k, v in LAYERS.items()]}))
    (d.parent / "Parameters.json").write_text(json.dumps({"R": [{"id": "DR", "default": 0.05}], "RT": [{"id": "DRI", "default": 0.05}]}))
    (d / "R.json").write_text(json.dumps({"DR": {s: [{"value": None}] for s in LAYERS}}))
    (d / "RT.json").write_text(json.dumps({"DRI": {s: [dict.fromkeys(TECHS)] for s in LAYERS}}))
    (d / "RYT.json").write_text(json.dumps({p: {s: [{"TechId": t, **dict.fromkeys(years)} | ({"2024": 9.0} if (p, s, t) == ("TAMaxCI", "EARLY", "PLANT") else {})
                                                    for t in TECHS] for s in LAYERS} for p in ("TAMinCI", "TAMaxCI")}))
    (d / "view/resData.json").write_text(json.dumps({"osy-cases": [
        {"Case": r, "Scenarios": [{"ScenarioId": s, "Active": s in on} for s in LAYERS]} for r, on in RUNS.items()]}))
    m = Muiogo(d.parent)
    for r in WANTS:
        m.solve("Land", r)
    here = country.config_from_dict({"name": "Land", "un_code": "1", "og_repo": "og-land", "gdp_musd": 1000, "og_start_year": 2025, "power_prefix": "PLANT",
                                     "busbar_electricity": "GRID", "public_power_markers": ["WIRE"], "electricity_fuel": "WIRED", "demand_commodity": "HOMES",
                                     "use_map": {"HOMES": "electricity in homes", "WORKS": "Factories", "TRIPS": "whole economy"}})
    out = SimpleNamespace(case=d, storage=d.parent, out=tmp_path / "out", muiogo=m, before=_files(d), baseline=1.0, loops=[], answer=0.5, og=tmp_path / "solved",
                          plan=str(tmp_path / "out/x/round2/clews/csv"), kept=[])
    out.og.mkdir()

    def export(c, folder, cfg):
        to = Path(folder) / "og"
        to.mkdir(parents=True, exist_ok=True)
        np.savez(to / "baseline_params.npz", tax=np.array([out.baseline]))
        np.savez(to / "baseline_solution.npz", Y=np.ones(3))
        changes = {"cit_rate": 0.2} if cfg.og_reform_run else json.loads(Path(cfg.og_changes).read_text()) if cfg.og_changes else None
        if changes:
            (to / "og_changes.json").write_text(json.dumps(changes))
            (to / "og_changes_in_words.json").write_text(json.dumps([f"{k} is now {v}" for k, v in changes.items()]))
        return None, None, str(to), None

    def run_loop(args, solve_reform=None):
        out.loops.append(args)
        return {"answer": {"gdp": [[2025, out.answer]]}, "use_these": {"round": 2, "gap_pct": 0.4, "interest_rates_points": 0.0, "clews_plan": out.plan}}

    def keep(url, case, copy, run, base, name, description=""):
        out.kept.append((case, copy, run, base, name))
    for where, name, what in (
            (country, "resolve_country", lambda selector, config_file=None: here), (registry, "lookup", lambda c, **k: "entry"),
            (registry, "industries", lambda e: (INDUSTRIES, "Power")), (runtime, "export_baseline", export), (match, "rates_for", lambda *a: dict(RATES)),
            (linked, "growth_in_both", lambda *a: {"from": 2025, "to": 2026, "rows": [["Factories", 1.0, 1.5], ["homes", 1.1, 1.2]]}),
            (linked, "apply_via_muiogo", m.apply), (linked, "delete_run", m.delete), (linked, "is_running", lambda url: True),
            (linked, "write_inputs", m.write), (linked, "solve_run", m.run),
            (simulate, "is_running", lambda url: True), (simulate, "keep_run", keep), (simulate, "solve_run", m.run), (loop, "run_loop", run_loop),
            (provenance, "run_versions", lambda *a: {"linker": {"commit": "abc"}, "og_model_checkout": {"commit": "def"}, "og_env": {"ogcore": {"version": "1"}}})):
        monkeypatch.setattr(where, name, what)
    return out


def _files(d):
    return {p.relative_to(d): p.read_bytes() for p in d.rglob("*") if p.is_file()}


def connect(land, *more):
    return cli.main(["connect", "--country", "land", "--case", "Land", "--base", "NOW", "--og-baseline", str(land.og), "--datastorage", str(land.storage), "--out",
                     str(land.out), *more])


def go(land, *more):
    return cli.main(["simulate", "--datastorage", str(land.storage), "--out", str(land.out), *more])


# --- connecting -----------------------------------------------------------------------------------------------

def test_every_run_in_a_linked_case_has_the_economys_price_and_one_past(land):
    made = connect(land, "--policies", "LATER", "SOONER")
    d = land.storage / "Land_linked"
    for run in ("NOW_LINKED", "LATER_LINKED", "SOONER_LINKED"):
        assert clews_case.read_rates(d, run) == {"PLANT": 0.1, "WIRE": 0.09, "CAR": 0.05, None: 0.05}
        assert match.new_capacity(d / "res" / run / "csv")["PLANT", 2024] == pytest.approx(2.0, abs=1e-4) and linked.misfit(d, made, run) is None
    # the policies get nothing they did not have, but for the one that set its own limit in 2024
    sent = {run: changes for run, changes, _ in land.muiogo.asked if run != "NOW"}
    assert len(sent["LATER"]) == 1 and [(c["code"], c["year"], c["scenario"]) for c in sent["SOONER"]] == [("PLANT", 2024, "EARLY")]


def test_the_first_case_is_as_it_was_and_old_results_are_left_out(land):
    connect(land)
    d = land.storage / "Land_linked"
    assert _files(land.case) == land.before
    assert [r["Case"] for r in clews_case.read_json(d / "view/resData.json")["osy-cases"]] == ["NOW_LINKED"]
    assert sorted(p.name for p in (d / "res").iterdir()) == ["NOW_LINKED"]
    assert not (d / "oglink/created.json").exists()                         # MUIOGO replaces only cases with this mark


def test_growth_compares_the_same_things(tmp_path):
    from test_connections import economy
    d = linked.growth(economy(tmp_path), years=1)
    rows = {what: (clews, og) for what, clews, og in d["rows"]}
    assert (d["from"], d["to"]) == (2025, 2026) and {"the power sector, in dollars", "electricity, all of it", "electricity in homes"} <= set(rows)
    assert all(clews == 1.0 for clews, _ in rows.values())                  # the toy's CLEWS run is the same every year


def test_connect_counts_its_steps_and_gives_no_advice_to_do_what_it_does(land, capsys, monkeypatch):
    def growth(*a):
        note(fix("CLEWS chose its plants with an interest rate of 5.0% a year", "python -m oglink match"))
        note(fix("another thing", "look at it"))
        return {"from": 2025, "to": 2026, "rows": [["Factories", 1.0, 1.5]]}
    monkeypatch.setattr(linked, "growth_in_both", growth)
    connect(land)
    said = capsys.readouterr().out
    steps = [x for x in said.splitlines() if x.startswith("CLEWS solves")]
    assert steps and all(x.endswith(f"{i} of {len(steps)} ...") for i, x in enumerate(steps, 1))
    assert "oglink match" not in said and "chose its plants" not in said and "[check] another thing" in said


def test_growth_far_apart_is_shown_and_kept_and_changes_nothing(land, capsys):
    made = connect(land)
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith(("  Factories", "  homes"))]
    assert [x.endswith("<- far apart") for x in lines] == [True, False] and made["growth"]["rows"][0] == ["Factories", 1.0, 1.5]


def test_a_linked_case_is_never_made_again_over_the_old_one(land):
    connect(land)
    with pytest.raises(SystemExit, match="can hold policies that somebody made"):
        connect(land)


def test_a_copy_of_a_linked_case_is_not_one(land):
    connect(land)
    shutil.copytree(land.storage / "Land_linked", land.storage / "Land_copy")
    with pytest.raises(SystemExit, match="Land_copy is not a linked baseline"):
        go(land, "--case", "Land_copy", "--clews", "NOW")


# --- a scenario -----------------------------------------------------------------------------------------------

def new_run(land, name, layer, **more):
    """A user makes a run in the linked case in MUIOGO, and solves it when ``more`` is given."""
    d = land.storage / "Land_linked"
    runs = clews_case.read_json(d / "view/resData.json")
    runs["osy-cases"].append({"Case": name, "Scenarios": [{"ScenarioId": s, "Active": s in ("SC_0", layer)} for s in LAYERS]})
    (d / "view/resData.json").write_text(json.dumps(runs))
    land.muiogo.wants[name] = 3.0
    if more:
        land.muiogo.solve("Land_linked", name, **more)


def test_a_policy_made_later_needs_no_preparation(land, capsys):
    connect(land)
    new_run(land, "MINE", "GREEN")
    solved = len(land.muiogo.asked)
    go(land, "--case", "Land_linked", "--clews", "Green power")              # by its scenario; it was never solved
    said = capsys.readouterr().out
    assert "CLEWS solves MINE: it was not solved yet, or changed since" in said and "READY" in said and len(land.muiogo.asked) == solved
    (args,) = land.loops
    assert (args.case, args.base_caserun, args.policy_caserun, args.demand) == ("Land_linked", "NOW_LINKED", "MINE", None)


def edit(land, run, value):
    """Somebody changes a value of the run in MUIOGO, and does not solve it again."""
    path = land.storage / "Land_linked/res" / run / "data.txt"
    land.muiogo.edited[run] = path.read_text() + f"param Edited default 0 :=\nRE1 {value}\n;\n"


def test_results_of_older_inputs_are_solved_again(land, capsys):
    connect(land, "--policies", "LATER")
    ask = ("--case", "Land_linked", "--clews", "LATER", "--replace")
    go(land, *ask)
    assert land.muiogo.solved == []                                         # nothing changed since: nothing is solved
    edit(land, "LATER_LINKED", 7)
    go(land, *ask, "--dry-run")
    assert land.muiogo.solved == [] and "LATER_LINKED was not solved yet, or changed since. Without --dry-run" in capsys.readouterr().out
    go(land, *ask)
    go(land, *ask)
    assert land.muiogo.solved == ["LATER_LINKED"]                           # also after the dry run wrote the new inputs, and once


def test_a_base_run_that_was_edited_stops_before_anything_is_solved(land, capsys):
    connect(land, "--policies", "LATER")
    edit(land, "NOW_LINKED", 7)
    with pytest.raises(SystemExit, match="was not run"):
        go(land, "--case", "Land_linked", "--clews", "LATER")
    assert "NOW_LINKED was changed after the models were connected" in capsys.readouterr().out and land.muiogo.solved == []


def test_the_file_holds_what_was_put_in_and_the_answer(land):
    connect(land, "--policies", "LATER")
    go(land, "--case", "Land_linked", "--clews", "LATER", "--og", str(land.out / "tax_cut/OUTPUT_REFORM"), "--budget-pays", "electricity in homes=50",
       "--budget-money", "transfers=60", "public works=40")
    d = json.loads((land.out / "later-and-tax-cut/scenario.json").read_text())
    assert d["clews"]["changes"] == {"OutputActivityRatio": {"RE1,PLANT,GRID,1": {"2025": 1.0, "2026": 1.0}}}
    assert d["og"]["changes"] == {"cit_rate": 0.2} and d["answer"] == {"gdp": {"2025": 0.5}} and d["agreed"]["round"] == 2
    assert d["who_pays"] == {"budget_pays": {"electricity in homes": 50.0}, "budget_money": {"transfers": 60.0, "public works": 40.0}}
    assert land.loops[0].choices == d["who_pays"]
    again = country.config_from_dict(d["settings"]["country"])
    assert (again.use_map, again.power_prefix, again.scenario.og_start_year) == ({"HOMES": "electricity in homes", "WORKS": "Factories", "TRIPS": "whole economy"},
                                                                               "PLANT", 2025)


def first(land, *more):
    connect(land, "--policies", "LATER", "SOONER")
    go(land, "--case", "Land_linked", "--clews", "LATER", "--og", str(land.out / "tax_cut"), "--name", "First", *more)
    return str(land.out / "first/scenario.json")


def test_a_file_repeats_the_scenario_without_the_reforms_script(land, capsys):
    file = first(land)
    go(land, "--from", file, "--name", "Again")
    said = capsys.readouterr().out
    assert "Everything is as it was" in said and "The answer is the one in the file" in said
    one, two = land.loops
    assert two.og_reform is None and json.loads(Path(two.og_changes).read_text()) == {"cit_rate": 0.2} and two.policy_caserun == one.policy_caserun
    land.answer = 0.7
    go(land, "--from", file, "--name", "Other answer")
    assert "The answer is NOT the one in the file. Largest difference: GDP, 0.20 points in 2025" in capsys.readouterr().out


def test_a_scenario_says_what_the_reform_changes_and_not_where_it_is(land):
    for file in (first(land), _again(land)):
        words = json.loads(Path(file).read_text())["in_words"]["In the economy"]
        assert words[0] == "Your reform of the OG model comes first: cit_rate is now 0.2. What CLEWS sends goes on top of it."


def _again(land):
    go(land, "--from", "First", "--name", "Again")
    return land.out / "again/scenario.json"


def test_another_option_changes_that_one_part(land, capsys):
    file = first(land)
    go(land, "--from", file, "--name", "Early", "--clews", "SOONER")
    said = capsys.readouterr().out
    assert "The policy in CLEWS is not as in the file." in said and "The change from 'First': at most" in said and "NOT the one" not in said
    go(land, "--from", file, "--name", "Tax alone", "--clews", "none")
    go(land, "--from", file, "--name", "Plan alone", "--og", "none")
    _, early, tax, plan = land.loops
    assert early.policy_caserun == "SOONER_LINKED" and early.og_changes
    assert tax.policy_caserun == tax.base_caserun and tax.og_changes and not hasattr(plan, "og_changes") and plan.policy_caserun == "LATER_LINKED"


def test_a_policy_that_changed_since_the_file_was_made_stops(land, capsys):
    file = first(land)
    land.muiogo.solve("Land_linked", "LATER_LINKED", per_unit={"PLANT": 7})
    with pytest.raises(SystemExit, match="was not run"):
        go(land, "--from", file, "--name", "Again")
    assert "is not the policy in the file any more: 2 values, the first VariableCost of PLANT,1 in 2025: not changed in the file, 7.0 now" in capsys.readouterr().out


@pytest.mark.parametrize("spoil, says", [
    (lambda land: land.muiogo.solve("Land_linked", "NOW_LINKED", per_unit={"PLANT": 7}), "NOW_LINKED was changed after the models were connected"),
    (lambda land: land.muiogo.solve("Land_linked", "LATER_LINKED", plant_rate=0.05), "LATER_LINKED was solved with another price of equipment"),
    (lambda land: new_run(land, "MINE", "EARLY", built={"PLANT": 1}), "in this policy's scenario for 2024 to 2024: TotalAnnualMaxCapacityInvestment of PLANT"),
])
def test_results_that_do_not_belong_to_the_linked_baseline_stop(land, capsys, spoil, says):
    connect(land, "--policies", "LATER")
    spoil(land)
    with pytest.raises(SystemExit, match="was not run"):
        go(land, "--case", "Land_linked", "--clews", "MINE" if "2024 to" in says else "LATER", "--dry-run")
    assert says in capsys.readouterr().out and not land.loops


def test_an_economy_that_is_not_on_this_computer_is_said_before_anything_is_solved(land, capsys):
    connect(land, "--policies", "LATER")
    land.og.rename(land.og.with_name("elsewhere"))
    with pytest.raises(SystemExit, match="was not run"):
        go(land, "--case", "Land_linked", "--clews", "LATER", "--dry-run")
    assert "name its folder with --og-baseline" in capsys.readouterr().out
    go(land, "--case", "Land_linked", "--clews", "LATER", "--og-baseline", str(land.og.with_name("elsewhere")))
    assert len(land.loops) == 1


def test_another_og_baseline_stops(land):
    connect(land, "--policies", "LATER")
    land.baseline = 2.0
    with pytest.raises(SystemExit, match="is not the OG baseline that Land_linked was connected to"):
        go(land, "--case", "Land_linked", "--clews", "LATER")
    assert not land.loops


@pytest.mark.parametrize("options, says", [
    ((), "the scenario changes nothing"),
    (("--clews", "NOW"), "is the base run, not a policy"),
    (("--clews", "LATER_LINKD"), "did you mean LATER_LINKED?"),
    (("--clews", "LATER", "--budget-pays", "half"), "is not clear"),
])
def test_what_is_missing_or_unclear_is_said(land, options, says):
    connect(land, "--policies", "LATER")
    with pytest.raises(SystemExit, match=re.escape(says)):
        go(land, "--case", "Land_linked", *options)


def test_results_with_the_same_name_are_kept(land):
    first(land)
    with pytest.raises(SystemExit, match="holds the results of a scenario with this name"):
        go(land, "--case", "Land_linked", "--clews", "SOONER", "--name", "First")
    go(land, "--case", "Land_linked", "--clews", "SOONER", "--name", "First", "--replace")
    assert len(land.loops) == 2


def test_the_final_plan_becomes_a_run_of_the_case_and_never_a_policy(land, capsys):
    first(land)
    assert land.kept == [("Land_linked", "Land_linked_loop", "LATER_LINKED_LOOP", "LATER_LINKED", "first")]
    d = land.storage / "Land_linked"
    new_run(land, "first", "GREEN")                                             # as MUIOGO does it
    (d / "oglink/kept.json").write_text(json.dumps({"first": "SC_x"}))
    assert simulate.run_named(d, "Green power") == "LATER_LINKED"
    with pytest.raises(ValueError, match="has no run 'first'"):
        simulate.run_named(d, "first")
    land.plan = str(d / "res/SOONER_LINKED/csv")                                # they agree in the first round: that plan is there already
    go(land, "--case", "Land_linked", "--clews", "SOONER", "--name", "At once")
    assert len(land.kept) == 1 and json.loads((land.out / "at-once/scenario.json").read_text())["clews"]["final_plan"] == "SOONER_LINKED"


def test_only_the_last_round_keeps_the_large_files(land):
    connect(land, "--policies", "LATER")
    out = land.out / "small"
    parts = [out / p for p in ("round1/coupled/reform", "round2/coupled/reform", "each_channel/who pays")]
    for p in parts:
        (p / "TPI").mkdir(parents=True)
        for name in ("model_params.pkl", "TPI/TPI_vars.pkl", "reform_solution.npz"):
            (p / name).write_text("x")
    (out / "each_channel/each_channel.csv").write_text("a table beside the steps")
    go(land, "--case", "Land_linked", "--clews", "LATER", "--name", "Small")
    assert [(p / "model_params.pkl").exists() for p in parts] == [False, True, False] and all((p / "reform_solution.npz").exists() for p in parts)


def test_a_scenario_is_not_lost_when_muiogo_cannot_keep_its_plan(land, capsys, monkeypatch):
    def refuse(*a, **k):
        raise RuntimeError("the case changed")
    monkeypatch.setattr(simulate, "keep_run", refuse)
    d = json.loads(Path(first(land)).read_text())
    assert "was not added to the case in MUIOGO: the case changed" in capsys.readouterr().out and d["answer"] and d["clews"]["final_plan"] == ""


# --- the list of scenarios ------------------------------------------------------------------------------------

def listed(land, *more):
    cli.main(["scenarios", "--datastorage", str(land.storage), "--out", str(land.out), *more])
    page = (land.out / "scenarios.html").read_text()
    return json.loads(re.search(r"const D = (.*?), MOST = 4", page)[1])["scenarios"]


def test_the_list_shows_every_scenario_in_plain_words(land, capsys):
    first(land)
    go(land, "--case", "Land_linked", "--clews", "SOONER", "--name", "Second")
    capsys.readouterr()
    rows = {d["name"]: d for d in listed(land)}
    said = capsys.readouterr().out
    assert set(rows) == {"First", "Second"} and "Plan for energy, land and water: Early start." in said and "0.7%" not in said
    assert rows["First"]["about"].startswith("Plan for energy, land and water: Green power. Economy:")
    assert rows["First"]["state"].endswith("differ by at most 0.4%.") and rows["First"]["again"].startswith('python -m oglink simulate --from "First"')


def test_the_numbers_have_the_shape_of_scenario_databases(land):
    first(land)
    listed(land)
    rows = [r.split(",") for r in (land.out / "scenarios.csv").read_text().splitlines()]
    assert rows[0] == ["Model", "Scenario", "Region", "Variable", "Unit", "2025"]
    assert rows[1] == ["Land_linked", "First", "Land", "GDP", "% change from no policy", "0.5"]


def test_a_case_brings_its_scenarios_to_another_computer(land, tmp_path):
    first(land)
    land.out.rename(tmp_path / "gone")                                          # only the case was given to somebody
    land.out.mkdir()
    (d,) = listed(land)
    assert d["name"] == "First" and d["figures"] and not d["pages"]
    go(land, "--from", "First", "--name", "Again")                              # and it can be run again from the case alone
    assert {d["name"] for d in listed(land)} == {"First", "Again"}


def test_a_scenario_that_came_with_the_case_is_not_replaced_by_another(land, tmp_path):
    first(land)
    land.out.rename(tmp_path / "gone")
    with pytest.raises((ValueError, SystemExit), match="holds the scenario 'First'"):
        go(land, "--case", "Land_linked", "--clews", "SOONER", "--name", "FIRST")
    go(land, "--from", "First")                                                 # the same one again is no other
    go(land, "--case", "Land_linked", "--clews", "SOONER", "--name", "FIRST", "--replace")


def test_a_scenario_is_repeated_by_its_name(land, capsys):
    first(land)
    go(land, "--from", "First", "--name", "Again")
    assert "Everything is as it was" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="did you mean First"):
        go(land, "--from", "Frist", "--name", "Again 2")


def test_the_same_economy_solved_again_is_known_and_another_one_is_not(tmp_path):
    rng = np.random.default_rng(0)
    settings, solved = {"alpha": np.array([0.2, 0.3]), "tax": np.array(["GS"])}, {"Y": 1 + rng.random((40, 8)), "resource_constraint_error": np.full(40, 1e-10)}

    def mark(name, alpha=1.0, again=0.0, turned=False, tax="GS"):
        d = tmp_path / name
        d.mkdir()
        np.savez(d / "baseline_params.npz", alpha=settings["alpha"] * alpha, tax=np.array([tax]))
        y = solved["Y"] * (1 + again * rng.standard_normal((40, 8)))
        np.savez(d / "baseline_solution.npz", Y=y[::-1] if turned else y, resource_constraint_error=solved["resource_constraint_error"] * (1 + 1e6 * again))
        return json.loads(json.dumps(linked.mark_of_baseline(d)))              # as it comes back from the file
    first = mark("first")
    assert linked.same_economy(first, mark("again", again=1e-6))
    assert not any(linked.same_economy(first, m) for m in (mark("share", alpha=1.001), mark("order", turned=True), mark("form", tax="HSV")))
    later = tmp_path / "first/baseline_params.npz"                                  # a newer link writes more tables of the same baseline
    np.savez(later, **dict(np.load(later)), tG1=np.array(3.0), budget_balance=np.array(0.0))
    assert linked.mark_of_baseline(tmp_path / "first")["exact"] == first["exact"]
    assert linked.same_economy(first["exact"], first) and not linked.same_economy("0" * 16, first) and not linked.same_economy(None, first)


def test_a_scenario_says_how_long_the_last_one_took_here(tmp_path):
    assert "most scenarios need two to four" in simulate._how_long(tmp_path)
    for name, made, minutes in (("old", "2026-12-30T10:00-05:00", 40), ("new", "2026-12-30T20:00-05:00", 7)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "scenario.json").write_text(json.dumps({"made": made, "took": {"minutes": minutes, "rounds": 2, "each_channel": False}}))
    assert simulate._how_long(tmp_path).startswith("the last one here took 7 minutes, for 2 rounds.")


def test_a_program_that_starts_the_link_names_its_own_command(monkeypatch):
    from oglink.fixes import command
    assert command("simulate") == "python -m oglink simulate"
    monkeypatch.setenv("OGLINK_COMMAND", "muiogo-ai link")
    assert command("simulate") == "muiogo-ai link simulate"
    assert command("match") == "python -m oglink match"         # not one that such a program offers
