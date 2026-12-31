"""The demand loop: when it settles, when it gives up, that every plan starts from the policy run, and what its page says."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from oglink import cli, country, loop, runtime, writeback

YEARS = (2025, 2030, 2031)


def plan(folder, demand):
    """A CLEWS result: the demand it was solved for, beside its csv folder."""
    (folder / "csv").mkdir(parents=True, exist_ok=True)
    (folder / "data.txt").write_text("param SpecifiedAnnualDemand default 0 :=\n[RE1,*,*]:\n" + " ".join(map(str, YEARS)) + " :=\nELC "
                                     + " ".join(str(demand) for _ in YEARS) + "\n;\nparam AccumulatedAnnualDemand default 0 :=\n;\n")
    return str(folder / "csv")


@pytest.fixture
def models(tmp_path, monkeypatch):
    """Two small models. ``wants(planned)`` is the economy's demand for a plan; CLEWS then plans for what it is asked."""
    case = tmp_path / "storage/Land"
    (case / "view").mkdir(parents=True)
    (case / "genData.json").write_text(json.dumps({"osy-years": [str(y) for y in reversed(YEARS)]}))
    (case / "view/resData.json").write_text(json.dumps({"osy-cases": [
        {"Case": "POLICY", "Scenarios": [{"ScenarioId": "SC_0", "Active": True}, {"ScenarioId": "OWN", "Active": True}]}]}))
    for run in ("BASE", "POLICY"):
        plan(case / "res" / run, 100)
    s = SimpleNamespace(case=case, out=tmp_path / "out", wants=lambda planned: 85 + 0.05 * planned, solved=[], asked=[], baselines=0,
                        answer_in=case.parent)

    def one_pass(args, *, export_baseline, solve_reform, listen):
        export_baseline(None, None)
        Path(args.out, args.experiment).mkdir(parents=True)
        s.solved.append(args.clews_reform)
        listen({"channel": "service_costs", "sent_musd": {2030: 1500.0}})
        listen({"channel": "health", "skipped": True, "reason": "no data on deaths (see DATA.md)"})
        return SimpleNamespace(clews_inputs={"DemandByUse": {"rows": [1]}}, extras={})

    def feedback(run_dir, c, case_dir, caserun, scenario, mode, send):
        now = loop.demand_in(s.solved[-1])["ELC", "SpecifiedAnnualDemand", 2030]
        rows = [{"commodity": "ELC", "parameter": "SpecifiedAnnualDemand", "year": y, "demand": s.wants(now)} for y in YEARS]
        s.next = send(rows)[0]["demand"]
        return [{"scenario": scenario, "value": s.next}], rows, {}

    def apply(patch, run, *, base_url, solver, copy_name, caserun_name, overwrite_copy):
        s.asked.append((run, patch["changes"], overwrite_copy))
        return {"csv_dir": plan(s.answer_in / copy_name / "res" / caserun_name, s.next)}

    def export_baseline(*a):
        s.baselines += 1
    monkeypatch.setattr(country, "resolve_country", lambda selector, config_file=None: country.PHL)
    monkeypatch.setattr(cli, "run_pass", one_pass)
    monkeypatch.setattr(runtime, "export_baseline", lambda *a: export_baseline() or "baseline")
    monkeypatch.setattr(writeback, "feedback", feedback)
    monkeypatch.setattr(loop, "apply_via_muiogo", apply)
    monkeypatch.setattr(loop, "is_running", lambda url: True)
    monkeypatch.setattr(loop, "answers", lambda ctx, year: {"gdp": {"path": [[2030, -0.1]]}})
    return s


def go(s, *more):
    return cli.main(["loop", "--country", "phl", "--case", "Land", "--base-caserun", "BASE", "--policy-caserun", "POLICY",
                     "--datastorage", str(s.case.parent), "--out", str(s.out), *more])


def page(s):
    """What a browser would show: the data inside the page, which must be the last data written beside it."""
    text = (s.out / "loop.html").read_text()
    data = json.loads(text.split("let S = ", 1)[1].split(", drawn = ", 1)[0])
    beside = json.loads((s.out / "loop_data.js").read_text()[len("oglinkLoop("):-len(");\n")])
    assert {**data, "updated": 0} == {**beside, "updated": 0}
    return data


def test_it_settles_and_says_which_two_results_belong_together(models):
    found = go(models)
    assert [round(r["gap_pct"], 2) for r in found["rounds"]] == [-10.0, -0.56] and found["settled"]
    use = json.loads((models.out / "loop.json").read_text())["use_these"]
    assert use["round"] == 2 and use["clews_plan"] == str(models.out / "round2/clews/csv")
    assert loop.demand_in(use["clews_plan"])["ELC", "SpecifiedAnnualDemand", 2030] == 90
    assert models.baselines == 1                                  # one baseline for all rounds


def test_what_each_channel_adds_comes_once_and_after_the_models_agree(models, monkeypatch):
    from oglink import each_channel
    asked, rounds = [], []
    one_pass = cli.run_pass
    monkeypatch.setattr(cli, "run_pass", lambda args, **how: rounds.append(args.each_channel) or one_pass(args, **how))
    during = []

    def run(ctx, prebuilt, solve, folder, tell):
        tell("2 of 5")
        during.append(page(models))
        return asked.append((prebuilt, folder)) or "steps"
    monkeypatch.setattr(each_channel, "run", run)
    monkeypatch.setattr(each_channel, "show", lambda results, folder: asked.append((results, folder)))
    go(models, "--each-channel")
    folder = str(models.out / "each_channel")
    assert asked == [("baseline", folder), ("steps", folder)] and rounds == [False, False]
    assert during[0]["after"].endswith("what each connection adds (2 of 5)") and during[0]["outcome"] == "settled" and page(models)["after"] is None


def test_every_plan_starts_from_the_policy_run_itself(models):
    models.wants = lambda planned: 60 + 0.3 * planned             # needs several rounds
    go(models)
    assert len(models.asked) >= 3 and {run for run, *_ in models.asked} == {"POLICY"}
    assert [again for *_, again in models.asked] == [False] + [True] * (len(models.asked) - 1)
    assert {c["scenario"] for _, changes, _ in models.asked for c in changes} == {"OWN"}


def test_it_stops_when_it_jumps_back_and_forth(models):
    models.wants = lambda planned: 190 - planned
    with pytest.raises(SystemExit, match="came no closer in the last two rounds"):
        go(models)
    assert len(models.solved) == 3 and page(models)["outcome"] == "stopped"
    assert not json.loads((models.out / "loop.json").read_text())["settled"]


def test_the_most_rounds(models):
    models.wants = lambda planned: 20 + 0.7 * planned
    with pytest.raises(SystemExit, match="(?s)did not settle in 2 rounds.*--rounds"):
        go(models, "--rounds", "2")


def test_it_can_begin_with_another_plan(models, tmp_path):
    other = plan(tmp_path / "other", 40)
    found = go(models, "--start-plan", other)
    assert models.solved[0] == other and found["settled"]
    assert loop.demand_in(models.solved[-1])["ELC", "SpecifiedAnnualDemand", 2030] == pytest.approx(89.5, abs=0.5)


def test_what_is_missing_is_said_before_anything_is_solved(models, monkeypatch):
    (models.case.parent / "Land_loop").mkdir()
    with pytest.raises(SystemExit, match="Land_loop exists already.*\n.*--replace-copy"):
        go(models)
    monkeypatch.setattr(loop, "is_running", lambda url: False)
    with pytest.raises(SystemExit, match="MUIOGO does not answer"):
        go(models, "--replace-copy")
    with pytest.raises(SystemExit, match="solve these runs"):
        go(models, "--start-plan", "nowhere")
    assert not models.solved


def test_a_muiogo_with_another_storage_is_refused(models, tmp_path):
    models.answer_in = tmp_path / "elsewhere"
    with pytest.raises(SystemExit, match="another place"):
        go(models)


def test_the_page_shows_each_round_and_is_closed_at_the_end(models):
    go(models)
    data = page(models)
    assert data["outcome"] == "settled" and [r["done"] for r in data["rounds"]] == [True, True]
    assert data["rounds"][0]["cells"] == {"service_costs": {"path": [[2030, 1.5]]}, "health": {"off": "no data on deaths"},
                                          "gdp": {"path": [[2030, -0.1]]}}
    assert set(data["rounds"][0]["cells"]) <= {row[1] for row in data["rows"]}


def test_the_page_does_not_wait_for_a_run_that_failed(models, monkeypatch):
    def fail(*a, **k):
        raise ValueError("the solve </script> broke")
    monkeypatch.setattr(cli, "run_pass", fail)
    with pytest.raises(SystemExit, match="broke"):
        go(models)
    assert page(models)["message"] == "the solve </script> broke"
    assert (models.out / "loop.html").read_text().count("</script>") == 1


def test_the_solve_is_followed_in_its_log(tmp_path):
    log = tmp_path / "solve.log"
    log.write_text("it  9 | dist 1.0e-09 -> thr 1e-05\n")
    os.utime(log, (1, 1))
    look = loop._OGLog(log)
    assert look() == {}                                           # left by an earlier run
    log.write_text("it  1 | dist 5.0e+00 -> thr 1e-05\nit  2 | dist 1.0e-01 -> thr 1e-05\nit  1 | dist 1.0e-01 -> thr 1e-05\nit  2 | dist 1.0")
    assert look() == {"stage": "step 1", "part": 0.02}             # a new solve began; the half line waits
    with open(log, "a") as f:
        f.write("e-03 -> thr 1e-05\n")
    assert look() == {"stage": "step 2", "part": 0.5}
    with open(log, "a") as f:
        f.write("Iteration: 3\nDistance: 1e-06\n")
    assert look() == {"stage": "step 3", "part": 1.0}


def test_the_gap_says_which_way_and_where():
    planned = {("A", "SpecifiedAnnualDemand", 2030): 100.0, ("B", "SpecifiedAnnualDemand", 2031): 50.0}
    rows = [{"commodity": "A", "parameter": "SpecifiedAnnualDemand", "year": 2030, "demand": 97.0},
            {"commodity": "B", "parameter": "SpecifiedAnnualDemand", "year": 2031, "demand": 52.0}]
    assert loop.in_words(*loop.largest(loop.demand_gap(rows, planned))) == "demand is up to 4.00% above the CLEWS plan (B, 2031)"


def test_the_general_interest_rate_of_a_run_is_read(tmp_path):
    """MUIOGO writes it as one line for the region, without a line of names. Its default is not the run's own rate."""
    (tmp_path / "run/csv").mkdir(parents=True)
    (tmp_path / "run/data.txt").write_text(
        "param DiscountRate default 0.05 := \nRE1 0.0521 \n; \nparam DiscountRateIdv default 0.05 : \nPLANT WIRE :=\nRE1 0.1 0.09 \n; \n")
    run = str(tmp_path / "run/csv")
    assert loop.rate_gap({None: 0.0521, "PLANT": 0.1, "WIRE": 0.09}, run) == pytest.approx(0.0)
    assert loop.rate_gap({None: 0.08, "PLANT": 0.1}, run) == pytest.approx(2.79)


def test_a_demand_within_the_goal_is_left_as_it_is():
    def row(use, year, demand):
        return {"commodity": use, "parameter": "SpecifiedAnnualDemand", "year": year, "demand": demand}
    planned = {(u, "SpecifiedAnnualDemand", y): 100.0 for u in ("AIR", "ELC") for y in (2030, 2040)}
    wanted = [row("AIR", 2030, 100.5), row("AIR", 2040, 99.1), row("ELC", 2030, 100.5), row("ELC", 2040, 97.0)]
    assert [r["demand"] for r in loop.keep_what_agrees(wanted, planned, 1.0)] == [100, 100, 100.5, 97]
    assert [r["demand"] for r in loop.keep_what_agrees(wanted, planned, 0.2)] == [100.5, 99.1, 100.5, 97]
    assert loop.raised(wanted, planned) == "ELC +0.5% (2030), AIR +0.5% (2030)"


def test_a_demand_that_clews_cannot_meet_is_named(models, monkeypatch):
    models.wants = lambda planned: 103.0
    monkeypatch.setattr(loop, "apply_via_muiogo", lambda *a, **k: (_ for _ in ()).throw(loop.NoSolution("no solution")))
    with pytest.raises(SystemExit, match=r"(?s)no plan that meets this demand.*ELC \+3.0%.*fix: .*Max Capacity"):
        go(models)
    assert page(models)["outcome"] == "stopped"


@pytest.mark.parametrize("distances, more_will_not_help", [
    ([10, 9.5], False), ([10, 9.5, 9.4], True), ([10, 12, 5], False), ([10, 1.2, 1.3, 1.1], True), ([28, 3, 0.8], False)])
def test_when_more_rounds_do_not_help(distances, more_will_not_help):
    assert loop.stuck(distances) is more_will_not_help


def test_one_pass_says_how_far_demand_is(models):
    def ctx(wanted):
        sc = SimpleNamespace(base_dir=str(models.case / "res/BASE/csv"), reform_dir=str(models.case / "res/POLICY/csv"))
        rows = [{"use": "ELC", "parameter": "SpecifiedAnnualDemand", "year": 2030, "demand": wanted}]
        return SimpleNamespace(clews_inputs={"DemandByUse": {"rows": rows}}, country=SimpleNamespace(scenario=sc, og_repo="og-phl"))
    assert "demand is up to 12.00% below the CLEWS plan (ELC, 2030)" in loop.after_one_pass(ctx(88))
    assert "oglink loop --country og-phl --case Land --base-caserun BASE --policy-caserun POLICY" in loop.after_one_pass(ctx(88))
    assert loop.after_one_pass(ctx(99.5)) is None
    plan(models.case / "res/POLICY", 50)                          # the policy itself changes this demand
    assert loop.after_one_pass(ctx(88)) is None
