"""What the link page asks for: the choices, a job, its pages. The linker is replaced by a small stand-in process."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from Classes.Base import Config
from Classes.OGCore.CalibrationRegistry import CalibrationRegistry
from Classes.OGCore.OGCoreCase import OGCoreCase
from Classes.OGCore.RunJob import RunJob
from Classes.OGLink.LinkJob import LinkJob

STAND_IN = '''
import json, pathlib, sys, time
args = sys.argv[1:]
out = pathlib.Path(args[args.index("--out") + 1])
name = args[args.index("--name") + 1] if "--name" in args else args[0]
folder = out / name
folder.mkdir(parents=True, exist_ok=True)
print("the linker was asked:", json.dumps(args), flush=True)
(folder / "loop.html").write_text("<p>rounds")
print("Watch it:", (folder / "loop.html").as_uri(), flush=True)
if name == "slow":
    time.sleep(60)
if args[0] == "preflight" and "PLAN" in args:
    print("Not ready. The page:", (folder / "loop.html").as_uri(), flush=True)
    sys.exit(1)
if name == "broken":
    sys.exit("ERROR: no such policy")
(folder / "results.html").write_text("<p>answer")
print("the results: ", (folder / "results.html").as_uri(), flush=True)
'''


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A MUIOGO with one open case, one connected case, and an economy with a solved baseline and reform."""
    storage, runs, home = tmp_path / "DataStorage", tmp_path / "runs", tmp_path / "linker"
    (home / "oglink").mkdir(parents=True)
    (home / "oglink" / "__init__.py").write_text("")
    (home / "oglink" / "__main__.py").write_text(STAND_IN)
    for name, value in (("DATA_STORAGE", storage), ("OGLINK_RUNS_DIR", runs), ("OGLINK_HOME_DIR", home),
                        ("OGC_DATA_STORAGE", tmp_path / "og"), ("OGC_CASES_DIR", tmp_path / "og/cases"),
                        ("OGC_INSTALLED_REGISTRY", tmp_path / "og/installed.json")):
        monkeypatch.setattr(Config, name, value)
    model = tmp_path / "models/OG-XYZ"
    for run in ("OUTPUT_BASELINE", "OUTPUT_REFORM"):
        solved(model / "examples/Several" / run)
    CalibrationRegistry.upsert({"country_id": "XYZ", "country_name": "Xyzland", "package_name": "ogxyz", "local_path": str(model)})
    make_case(storage / "Open", {"BASE": [], "PLAN": ["SC_1"]})
    make_case(storage / "Open_linked", {"BASE_L": [], "PLAN_L": ["SC_1"], "answer": ["SC_1"]}, linked={
        "case": "Open_linked", "base_run": "BASE_L", "og_baseline": str(model / "examples/Several/OUTPUT_BASELINE"), "country_entry": {"name": "Xyzland"}})
    make_case(storage / "Open_linked_loop", {"PLAN_L": []})
    (storage / "Open_linked_loop/oglink").mkdir()
    (storage / "Open_linked_loop/oglink/created.json").write_text("{}")
    monkeypatch.setattr(LinkJob, "_process", None)
    monkeypatch.setattr(LinkJob, "_state", None)
    monkeypatch.setattr(LinkJob, "_industries", {})
    yield tmp_path
    LinkJob.stop_active()


def solved(folder, industries=3):
    import pickle

    import numpy as np
    for part in ("SS", "TPI"):
        (folder / part).mkdir(parents=True)
    (folder / "SS/SS_vars.pkl").write_bytes(pickle.dumps({"p_m": np.ones(industries)}))
    (folder / "TPI/TPI_vars.pkl").write_bytes(b"")
    (folder / "model_params.pkl").write_bytes(b"")


def make_case(folder, runs, linked=None):
    (folder / "view").mkdir(parents=True)
    (folder / "genData.json").write_text(json.dumps({"osy-scenarios": [
        {"ScenarioId": "SC_0", "Scenario": "BASE", "Desc": "As today"}, {"ScenarioId": "SC_1", "Scenario": "PLAN", "Desc": "No coal by 2040"}]}))
    (folder / "view/resData.json").write_text(json.dumps({"osy-cases": [
        {"Case": run, "Scenarios": [{"ScenarioId": s, "Active": True} for s in ["SC_0", *layers]]} for run, layers in runs.items()]}))
    for run in runs:
        (folder / "res" / run / "csv").mkdir(parents=True)
    if linked:
        (folder / "oglink/scenarios").mkdir(parents=True)
        (folder / "oglink/linked.json").write_text(json.dumps(linked))
        (folder / "oglink/kept.json").write_text(json.dumps({"answer": "SC_2"}))
        (folder / "oglink/scenarios/first.json").write_text(json.dumps({"name": "First try", "who_pays": {"budget_pays": {"everything": 50}}}))


def post(client, command, **options):
    r = client.post("/oglink/job", json={"command": command, "options": options})
    return r.status_code, r.get_json()


def finished(client):
    for _ in range(200):
        job = client.get("/oglink/job").get_json()
        if job["state"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not end")


def asked(job):
    line = next(x for x in job["text"].splitlines() if x.startswith("the linker was asked:"))
    return json.loads(line.split(":", 1)[1])


def test_the_choices_are_what_this_muiogo_has(world, client):
    d = client.get("/oglink/choices").get_json()
    cases = {c["name"]: c for c in d["cases"]}
    assert set(cases) == {"Open", "Open_linked"}                    # not the copy the link works in
    assert {r["name"]: r["about"] for r in cases["Open"]["runs"]} == {"BASE": "", "PLAN": "No coal by 2040"}
    linked = cases["Open_linked"]
    assert linked["linked"] and linked["base"] == "BASE_L" and linked["scenarios"] == ["First try"]
    assert [r["name"] for r in linked["runs"] if r["answer"]] == ["answer"]
    (economy,) = d["economies"]
    assert economy["country"] == "og-xyz" and [(r["kind"], r["industries"]) for r in economy["runs"]] == [("baseline", 3), ("reform", 3)]


def test_an_economy_with_one_industry_is_not_offered(world, client):
    solved(world / "models/OG-XYZ/examples/One/OUTPUT_BASELINE", industries=1)
    (economy,) = client.get("/oglink/choices").get_json()["economies"]
    assert not any("/One/" in Path(r["folder"]).as_posix() for r in economy["runs"])


@pytest.fixture
def mine(world, client):
    """A baseline and a reform solved on the economy pages, and what the link page offers of them."""
    case = OGCoreCase("XYZ", "Mine")
    for run, kind in (("baseline", "baseline"), ("My reform", "reform")):
        folder = world / "og/cases/XYZ/Mine/res" / run
        solved(folder)
        (folder / "run_meta.json").write_text(json.dumps({"run_type": kind, "baseline_run_name": "baseline"}))
        (folder / "ogcParams.json").write_text("{}")
        case.update_run_status(run, "completed", time_path=True)

    def offered():
        (economy,) = client.get("/oglink/choices").get_json()["economies"]
        return {r["name"]: r for r in economy["runs"] if "example" not in r["name"]}
    offered.case = case
    return offered


def test_runs_made_on_the_economy_pages_are_offered(mine):
    assert set(mine()) == {"Mine", "My reform (Mine)"}
    assert mine()["My reform (Mine)"]["baseline"] == mine()["Mine"]["folder"]


def test_a_reform_of_a_baseline_that_changed_is_not_offered(mine):
    """The linker would take what changed in the baseline for a part of the reform."""
    (mine.case.res_path / "baseline/ogcParams.json").write_text('{"cit_rate": [[0.3]]}')
    assert set(mine()) == {"My reform (Mine)"}
    mine.case.update_run_status("baseline", "completed", time_path=True)
    assert set(mine()) == {"Mine"}


def test_a_run_of_the_long_run_only_is_not_offered(mine):
    mine.case.update_run_status("baseline", "completed", time_path=False)
    assert "Mine" not in mine()


def test_a_scenario_runs_and_its_pages_can_be_opened(world, client):
    reform = str(world / "models/OG-XYZ/examples/Several/OUTPUT_REFORM")
    status, job = post(client, "simulate", case="Open_linked", clews="PLAN_L", og=reform, name="Both", budget_percent=50,
                       budget_pays_for="electricity in homes", budget_money="transfers", each_channel=True)
    assert status == 200 and job["state"] == "running" and job["title"] == "running Both" and job["case"] == "Open_linked"
    job = finished(client)
    args = asked(job)
    assert args[0] == "simulate" and args[args.index("--clews") + 1] == "PLAN_L" and args[args.index("--og") + 1] == reform
    assert args[args.index("--budget-pays") + 1] == "electricity in homes=50" and "--each-channel" in args
    assert args[args.index("--muiogo-url") + 1].startswith("http://127.0.0.1:")
    assert args[args.index("--datastorage") + 1] == str(world / "DataStorage")
    assert job["state"] == "done" and job["page"] == "scenarios/Both/results.html"
    page = client.get("/oglink/pages/" + job["page"])
    assert page.status_code == 200 and page.data == b"<p>answer"


def test_the_last_job_is_known_after_a_restart(world, client, monkeypatch):
    post(client, "simulate", case="Open_linked", clews="PLAN_L", name="Both")
    finished(client)
    monkeypatch.setattr(LinkJob, "_process", None)
    monkeypatch.setattr(LinkJob, "_state", None)
    assert client.get("/oglink/job").get_json()["page"] == "scenarios/Both/results.html"


def test_a_linker_that_outlived_muiogo_is_ended_at_the_next_start(world, client, monkeypatch):
    post(client, "simulate", case="Open_linked", clews="PLAN_L", name="slow")
    left = LinkJob._process
    monkeypatch.setattr(LinkJob, "_process", None)
    monkeypatch.setattr(LinkJob, "_state", None)
    LinkJob.reconcile_interrupted_job()
    assert left.wait(timeout=10) != 0 and client.get("/oglink/job").get_json()["state"] == "stopped"


def test_a_job_that_ended_a_moment_ago_is_not_called_stopped(world, client, monkeypatch):
    monkeypatch.setattr(LinkJob, "_wait", lambda process: None)     # the thread that writes the end down is late
    post(client, "simulate", case="Open_linked", clews="PLAN_L", name="Both")
    assert finished(client)["state"] == "done"


def test_a_check_that_finds_something_to_fix_shows_its_page(world, client):
    post(client, "preflight", case="Open", base="PLAN", country="og-xyz")
    job = finished(client)
    assert (job["state"], job["code"], job["page"]) == ("done", 1, "preflight/preflight/loop.html")


def test_a_copy_of_a_connected_case_is_told_apart(world, client):
    import shutil
    shutil.copytree(world / "DataStorage/Open_linked", world / "DataStorage/Open_linked_copy")
    cases = {c["name"]: c for c in client.get("/oglink/choices").get_json()["cases"]}
    assert cases["Open_linked_copy"] == {"name": "Open_linked_copy", "runs": [], "linked": False, "copy_of": "Open_linked"}
    status, answer = post(client, "simulate", case="Open_linked_copy", clews="PLAN_L", name="x")
    assert status == 400 and "copy of the connected case Open_linked" in answer["message"]


def test_a_name_with_results_is_known_also_when_the_run_was_stopped(world, client):
    (world / "runs/scenarios/no-coal").mkdir(parents=True)
    (world / "runs/scenarios/no-coal/scenario.json").write_text("{}")
    assert client.get("/oglink/choices").get_json()["taken"] == ["no-coal"]


def test_one_job_at_a_time_and_it_can_be_stopped(world, client):
    post(client, "simulate", case="Open_linked", clews="PLAN_L", name="slow")
    status, answer = post(client, "preflight", case="Open", base="BASE", country="og-xyz")
    assert status == 409 and "busy with: running slow" in answer["message"]
    stopped = client.post("/oglink/stopJob", json={})
    assert stopped.status_code == 200 and finished(client)["state"] == "stopped"
    assert client.post("/oglink/stopJob", json={}).status_code == 409


def test_a_run_waits_for_the_solve_that_a_stopped_run_asked_for(world, client, monkeypatch):
    from Classes.OGLink.PatchApply import OGLinkPatch
    monkeypatch.setattr(OGLinkPatch, "_solving", {"Open_linked_loop"})
    status, answer = post(client, "simulate", case="Open_linked", clews="PLAN_L", name="Next")
    assert status == 409 and "still finishes the solve" in answer["message"]
    assert post(client, "simulate", case="Open_linked", clews="PLAN_L", name="Next", dry_run=True)[0] == 200


def test_a_second_muiogo_leaves_the_runs_of_the_first_alone(tmp_path):
    """It stops before it ends what an earlier MUIOGO left behind."""
    with socket.create_server(("127.0.0.1", 0)) as first:
        port = first.getsockname()[1]
        done = subprocess.run([sys.executable, "app.py"], cwd=Path(Config.__file__).parents[2], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PORT": str(port), "MUIOGO_OG_DATA_DIR": str(tmp_path / "og"), "MUIOGO_OGLINK_RUNS_DIR": str(tmp_path / "runs")})
    assert done.returncode == 1 and f"already answers at http://127.0.0.1:{port}" in done.stderr
    assert not (tmp_path / "og").exists()


def test_a_second_muiogo_on_another_port_leaves_the_runs_of_the_first_alone(tmp_path):
    """Each says at its start whether another one works in the same folder; one that has ended does not count."""
    says = "import sys, app; print('shared', app._shared(sys.argv[1]), flush=True); sys.stdin.read()"

    def start():
        p = subprocess.Popen([sys.executable, "-c", says, str(tmp_path / "og")], cwd=Path(Config.__file__).parents[2],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return p, next(line for line in p.stdout if line.startswith("shared")).strip()

    first, alone = start()
    second, with_first = start()
    first.kill()
    first.wait()
    third, with_second = start()                # the first has gone, and the second still works
    for p in (second, third):
        p.kill()
        p.wait()
    fourth, after_all = start()
    fourth.kill()
    fourth.wait()
    assert (alone, with_first, with_second, after_all) == ("shared False", "shared True", "shared True", "shared False")


def test_only_the_folders_of_other_muiogos_are_left_alone(world, monkeypatch):
    import app
    ended = []
    for owner, name in ((app.InstallJob, "reconcile_interrupted_jobs"), (app.OGCoreCase, "migrate_flat_cases"), (app.RunJob, "reconcile_interrupted_runs"),
                        (app.LinkJob, "reconcile_interrupted_job"), (app.ClewsInstallJob, "reconcile_interrupted_jobs")):
        def step(what=f"{owner.__name__}.{name}"):
            ended.append(what)
        step.__qualname__ = name
        monkeypatch.setattr(owner, name, step)
    monkeypatch.setattr(app, "_shared", lambda folder: folder == Config.OGC_DATA_STORAGE)
    app._end_what_was_left_behind()
    assert ended == ["LinkJob.reconcile_interrupted_job", "ClewsInstallJob.reconcile_interrupted_jobs"]


def test_a_run_that_fails_says_what_the_linker_said(world, client):
    post(client, "simulate", case="Open_linked", clews="PLAN_L", name="broken")
    job = finished(client)
    assert job["state"] == "failed" and "no such policy" in job["text"]


def test_connect_brings_the_policies_and_the_baseline(world, client):
    baseline = str(world / "models/OG-XYZ/examples/Several/OUTPUT_BASELINE")
    status, _ = post(client, "connect", case="Open", base="BASE", country="og-xyz", og_baseline=baseline, policies=["PLAN"])
    args = asked(finished(client))
    assert status == 200 and args[args.index("--policies") + 1] == "PLAN" and args[args.index("--og-baseline") + 1] == baseline
    assert args[args.index("--name") + 1] == "Open_linked_2"        # Open_linked is there already, and nothing goes over it
    status, answer = post(client, "connect", case="Open", base="BASE", country="og-xyz", og_baseline=baseline, name="Open_linked")
    assert status == 400 and "already a case" in answer["message"]
    status, answer = post(client, "connect", case="Open", base="BASE", country="og-xyz")
    assert status == 400 and "solved baseline" in answer["message"]


def test_a_repeat_can_take_a_part_out(world, client):
    post(client, "simulate", **{"from": "First try"}, case="Open_linked", og="none", name="Again")
    args = asked(finished(client))
    card = str(world / "DataStorage/Open_linked/oglink/scenarios/first.json")        # of this case, whatever others are called
    assert args[args.index("--from") + 1] == card and args[args.index("--og") + 1] == "none"
    assert "--case" not in args and "--budget-pays" not in args                       # who pays stays as it was


def test_a_repeat_can_choose_again_who_pays(world, client):
    post(client, "simulate", **{"from": "First try"}, case="Open_linked", pays="new", carbon_money="borrowing", name="Again")
    args = asked(finished(client))
    assert {f: args[args.index(f) + 1] for f in ("--budget-pays", "--budget-money", "--carbon-money", "--incentives")} == {
        "--budget-pays": "none", "--budget-money": "none", "--carbon-money": "borrowing", "--incentives": "none"}


@pytest.mark.parametrize("command, options, says", [
    ("explode", {}, "must be"),
    ("simulate", {"case": "Open_linked"}, "name of the scenario"),
    ("simulate", {"case": "Open_linked", "name": "../up"}, "not a valid name"),
    ("simulate", {"case": "Open_linked", "name": "--out"}, "not a valid name"),
    ("simulate", {"case": "Open", "name": "x"}, "not connected yet"),
    ("simulate", {"case": "Nowhere", "name": "x"}, "no CLEWS case"),
    ("simulate", {"case": "Open_linked", "name": "x", "og": "/etc"}, "not a solved run"),
    ("simulate", {"case": "Open_linked", "name": "x", "budget_money": "magic"}, "not one of"),
    ("simulate", {"case": "Open_linked", "name": "x", "budget_percent": 140, "budget_pays_for": "everything"}, "from 1 to 100"),
    ("simulate", {"case": "Open_linked", "name": "x", "from": "Elsewhere"}, "has no scenario Elsewhere"),
    ("connect", {"case": "Open_linked"}, "already connected"),
    ("preflight", {"case": "Open", "base": "PLAN2", "country": "og-xyz"}, "not a solved run"),
])
def test_what_the_page_cannot_ask(world, client, command, options, says):
    status, answer = post(client, command, **options)
    assert status in (400, 404) and says in answer["message"]
    assert client.get("/oglink/job").get_json()["state"] == "none"


def test_a_run_waits_for_an_economy_run_but_a_check_does_not(world, client, monkeypatch):
    monkeypatch.setattr(RunJob, "_active", {"country_id": "XYZ", "casename": "a", "run_name": "b"})
    status, answer = post(client, "simulate", case="Open_linked", clews="PLAN_L", name="Both")
    assert status == 409 and "economy run" in answer["message"]
    assert post(client, "simulate", case="Open_linked", clews="PLAN_L", name="Both", dry_run=True)[0] == 200
    finished(client)


def test_only_the_links_own_pages_are_served(world, client):
    runs = world / "runs"
    (runs / "scenarios/x/figures").mkdir(parents=True)
    (runs / "scenarios/x/figures/gdp.svg").write_text("<svg/>")
    (runs / "scenarios/x/model.pkl").write_text("no")
    (world / "secret.json").write_text("no")
    assert client.get("/oglink/pages/scenarios/x/figures/gdp.svg").status_code == 200
    assert b"gdp.svg" in client.get("/oglink/pages/scenarios/x/figures/").data
    for path in ("scenarios/x/model.pkl", "../secret.json", "..%2fsecret.json", "scenarios/../../secret.json", "nothing.html"):
        assert client.get("/oglink/pages/" + path).status_code == 404


def test_another_site_cannot_start_a_run(world, client):
    r = client.post("/oglink/job", json={"command": "preflight", "options": {}}, headers={"Origin": "https://example.org"})
    assert r.status_code == 403
    assert client.post("/oglink/stopJob", json={}, headers={"Origin": "https://example.org"}).status_code == 403


def test_the_stand_in_is_used(world):
    assert sys.executable and LinkJob.choices()["linker"]["installed"]
