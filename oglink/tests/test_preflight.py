"""The check of both models before a run: what works, what does not, and what to do next."""
import dataclasses
import json
import re
from types import SimpleNamespace

import pytest
from test_connections import DEARER, INDUSTRIES, economy

from oglink import cli, connections, preflight, registry, runtime


def report(tmp_path, monkeypatch, *, solved=True, year=2025, names=INDUSTRIES, change=None, refuse=None, **toy):
    """The report for the toy country, with the OG model of ``economy`` behind it."""
    ctx = economy(tmp_path, **{"policy": DEARER, **toy})
    M = ctx.og_reform.M
    if change:
        ctx.country = dataclasses.replace(ctx.country, **change)
    ctx.baseline_dir, ctx.industry_names = str(tmp_path / "og"), names
    (tmp_path / "og").mkdir()
    (tmp_path / "og/baseline_meta.json").write_text(json.dumps({"start_year": year, "M": M, "I": 2}))
    model = (ctx.og_reform, ctx.base_tpi if solved else None, ctx.baseline_dir, {})
    if not solved:
        ctx.base_tpi = None
    monkeypatch.setattr(preflight.registry, "lookup", lambda c, require_env=True: SimpleNamespace(key="og-toy"))
    monkeypatch.setattr(preflight.registry, "industries", lambda entry: (names, "Power" if names and "Power" in names else None))
    monkeypatch.setattr(preflight.runtime, "export_baseline", refuse or (lambda c, out, cfg: model))
    monkeypatch.setattr(preflight.runtime, "describe", lambda c, out: model)
    monkeypatch.setattr(preflight.framework, "context", lambda c, m: ctx)
    d = preflight.result(preflight.look(ctx.country, og_baseline=str(tmp_path / "solved") if solved else None, out=str(tmp_path)))
    return d, {x["id"]: x for x in d["connections"]}, {x["id"]: x for x in d["steps"]}, ctx


def test_two_models_that_fit(tmp_path, monkeypatch):
    d, lines, steps, ctx = report(tmp_path, monkeypatch, by_year=True)
    assert d["verdict"] == "ready"
    assert {k for k, x in lines.items() if x["state"] == "works"} >= {"service_costs", "power_build", "power_capital", "who_pays", "emit_demand"}
    assert lines["carbon_payments"]["state"] == "not used"
    # the money on the lines is the money that the run itself sends: +120 homes, +30 works, -30 trips; plants +200
    assert lines["service_costs"]["flow"]["musd"] == pytest.approx(120, abs=1) and lines["service_costs"]["flow"]["pct_gdp"] == pytest.approx(1.2, abs=.01)
    assert lines["power_build"]["flow"]["musd"] == pytest.approx(float(ctx.extras["clews_change"].power_total.abs().max()), abs=.1)
    assert steps["fix"]["state"] == steps["economy"]["state"] == "done" and steps["connect"]["state"] == "next"
    assert d["same_country"][0]["what"] == "the power sector, in dollars"


def test_the_report_and_the_run_say_the_same(tmp_path, monkeypatch):
    _, lines, _, ctx = report(tmp_path, monkeypatch, trade=0.0)
    left_out = {x["channel"] for x in ctx.provenance if x.get("skipped")} & set(lines)
    assert {"power_build", "power_capital"} <= left_out
    assert all(lines[k]["state"] in ("left out", "not used") for k in left_out - {"who_pays"})


ONE, SEVERAL = {"file": "ogtoy_default_parameters.json", "M": 1}, {"file": "ogtoy_multi_industry_parameters.json", "M": 7}


def toy_model(calibration=None, files=(ONE,)):
    return registry.ModelEntry(key="og-toy", package="ogtoy", env_python="/py", calibration=calibration, source_dir="/models/OG-TOY/ogtoy",
                               discovered={"candidates": list(files)})


@pytest.mark.parametrize("model, solved, how", [
    (toy_model(), None, "make a calibration of og-toy with several industries"),
    (toy_model(files=(ONE, SEVERAL)), None, "--path '/models/OG-TOY' --key og-toy --calibration ogtoy_multi_industry_parameters.json$"),
    (toy_model(SEVERAL["file"], (ONE, SEVERAL)), 1, "solve the baseline with ogtoy_multi_industry_parameters.json"),
])
def test_one_industry_is_refused_with_a_way_on(model, solved, how):
    with pytest.raises(registry.OneIndustryError, match=f"(?s)og-toy has one industry, and the link needs several.*fix: .*{how}"):
        registry.refuse_one_industry(model, solved)


def test_several_industries_or_not_known_yet_is_not_refused():
    registry.refuse_one_industry(toy_model(SEVERAL["file"], (ONE, SEVERAL)))
    registry.refuse_one_industry(toy_model(SEVERAL["file"], (ONE, SEVERAL)), 7)
    registry.refuse_one_industry(toy_model(files=()))                       # the loaded model says it later


@pytest.mark.parametrize("ask", (runtime.export_baseline, runtime.describe))
def test_one_industry_is_refused_before_anything_starts(tmp_path, monkeypatch, ask):
    monkeypatch.setattr(runtime.registry, "lookup", lambda c, path=None: toy_model())
    monkeypatch.setattr(runtime, "_run", lambda *a, **k: pytest.fail("started the OG model"))
    with pytest.raises(registry.OneIndustryError):
        ask(SimpleNamespace(), str(tmp_path))


def test_one_industry_on_the_page(tmp_path, monkeypatch):
    def refuse(c, out, cfg):
        registry.refuse_one_industry(toy_model())
    d, lines, steps, _ = report(tmp_path, monkeypatch, refuse=refuse)
    assert d["verdict"] == "not ready" and d["og_industries"] == 1
    assert [x["side"] for x in steps["fix"]["items"]] == ["OG"] and steps["connect"]["command"] is None
    assert all(lines[k]["state"] == "not checked" for k in ("service_costs", "power_build", "who_pays", "emit_demand", "emit_interest_rate"))


def test_no_electricity_industry(tmp_path, monkeypatch):
    names = ["Farms", "Utilities", "Factories"]
    _, lines, steps, _ = report(tmp_path, monkeypatch, names=names, concordance=False)
    assert lines["power_build"]["why"] == lines["power_capital"]["why"] == connections.NO_ELECTRICITY
    assert lines["service_costs"]["state"] == "in part"
    assert sum(x["fix"] == connections.SPLIT_ELECTRICITY for x in steps["improve"]["items"]) == 1            # said once, not for each line


def test_without_a_solved_baseline(tmp_path, monkeypatch):
    d, lines, steps, _ = report(tmp_path, monkeypatch, solved=False, by_year=True)
    assert lines["power_build"]["state"] == "works" and lines["service_costs"]["flow"]["pct_gdp"] is None
    assert steps["economy"]["state"] == "next" and steps["connect"]["command"] is None and d["same_country"] == []


@pytest.mark.parametrize("more, words", [
    ({"year": 2026}, "starts in 2026, and the settings say 2025.*\"og_start_year\": 2026"),
    ({"use_map": {"HOMES": "electricity in homes", "WORKS": "Mines"}}, "Mines"),
    ({"change": {"power_prefix": "ELC"}}, "No supplier in the base and the policy run has a code"),
])
def test_what_stops_a_run_comes_first(tmp_path, monkeypatch, capsys, more, words):
    d, _, steps, _ = report(tmp_path, monkeypatch, **more)
    assert d["verdict"] == "not ready" and steps["fix"]["state"] == "next" and steps["run"]["command"] is steps["connect"]["command"] is None
    preflight.tell(d)
    assert re.search(words, capsys.readouterr().out, re.DOTALL)
    assert all(x["problem"] and x["fix"] for x in steps["fix"]["items"])


def test_no_model_installed(tmp_path, monkeypatch):
    ctx = economy(tmp_path, policy=DEARER)
    def gone(c, require_env=True):
        raise registry.ModelNotInstalledError(c.og_repo)
    monkeypatch.setattr(preflight.registry, "lookup", gone)
    d = preflight.result(preflight.look(ctx.country, out=str(tmp_path)))
    assert d["verdict"] == "not ready" and "models register" in d["steps"][0]["items"][0]["fix"]


def test_numbers_that_cannot_be_true(tmp_path, monkeypatch):
    d, _, steps, _ = report(tmp_path, monkeypatch, solved=False, gdp=900.0)
    assert d["clews_cost_pct_gdp"] > 40
    assert any(x["side"] == "both" and "% of GDP" in x["problem"] and "gdp_musd" in x["fix"] for x in steps["improve"]["items"])
    assert any(x["side"] == "CLEWS" and "CLEWS ends in" in x["problem"] for x in steps["improve"]["items"])


def test_the_page_and_the_file(tmp_path, monkeypatch):
    d, *_ = report(tmp_path, monkeypatch)
    d["country"] = "</script><b>"
    page = preflight.save(d, tmp_path / "out").read_text()
    assert "</script><b>" not in page and preflight.HOLD not in page and "http://" not in page.replace("http://www.w3.org/2000/svg", "") and "https://" not in page
    assert json.loads((tmp_path / "out/preflight.json").read_text())["steps"][3]["id"] == "connect"


def test_the_command_needs_results(tmp_path):
    with pytest.raises(SystemExit, match="solve the run in MUIOGO first"):
        cli.main(["preflight", "--country", "og-phl", "--clews-base", str(tmp_path / "nothing")])
    with pytest.raises(SystemExit, match="--case and --base"):
        cli.main(["preflight", "--country", "og-phl"])


def test_a_linked_case_is_checked_with_the_economy_it_was_linked_to(tmp_path, monkeypatch):
    (tmp_path / "Land_linked/res/NOW/csv").mkdir(parents=True)
    (tmp_path / "Land_linked/oglink").mkdir()
    (tmp_path / "solved").mkdir()
    (tmp_path / "Land_linked/genData.json").write_text("{}")
    (tmp_path / "Land_linked/oglink/linked.json").write_text(json.dumps({"case": "Land_linked", "og_baseline": str(tmp_path / "solved")}))
    asked = []
    monkeypatch.setattr(preflight, "look", lambda c, og_baseline, out: asked.append(og_baseline) or (_ for _ in ()).throw(ValueError("enough")))
    monkeypatch.setattr(preflight.clews_parts, "with_its_grid", lambda c, base: c)
    command = ["preflight", "--country", "og-phl", "--case", "Land_linked", "--base", "NOW", "--datastorage", str(tmp_path), "--out", str(tmp_path / "out")]
    for more in ([], ["--og-baseline", "mine"]):
        with pytest.raises(SystemExit, match="enough"):
            cli.main([*command, *more])
    assert asked == [str(tmp_path / "solved"), "mine"]
