"""The results page of one scenario: its numbers are those of the solved models, and its figures can be read alone."""
import csv
import json
import re
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import numpy as np
import pytest
import test_connections

from oglink import cli, connections, country, each_channel, figure, loop, results
from oglink.country import as_entry

YEARS = range(2025, 2031)
INDUSTRIES = ["Farms", "Power", "Factories"]
GDP = 100 * ((4.04 + 2 + 3.8 + 0.25 * 0.92) / (4 + 2 + 4 + 0.25) - 1), 100 * (1.02 * (4.04 + 2 + 3.8 + 0.25 * 0.92) / (4 + 2 + 4 + 0.25) - 1)  # to 2029; 2030, with more adults


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A finished scenario of a small country: output 1.6% lower for each adult (4.04 + 2 + 3.8 against 10), electricity +10%, homes use 8% less of it, and 2% more adults by the last year."""
    n = len(YEARS)
    d = tmp_path / "scenarios/plan"
    inputs = d / "round2/coupled/clews_inputs"
    inputs.mkdir(parents=True)
    monkeypatch.setattr(test_connections, "YEARS", (2025, 2030))
    dirs = [test_connections.toy(tmp_path / f"storage/Land/res/{run}", plant=p, emitted={"PLANT": e}) for run, p, e in (("NOW", 300.0, 10.0), ("LATER", 500.0, 5.0))]
    (tmp_path / "storage/Land/genData.json").write_text(json.dumps({"osy-tech": [{"Tech": "PLANT", "TechId": "a", "Desc": "Hydropower dam"}]}))
    here = country.config_from_dict({"name": "Land", "un_code": "1", "og_repo": "og-land", "gdp_musd": 1000, "og_start_year": 2025, "power_prefix": "PLANT",
                                     "busbar_electricity": "GRID", "electricity_fuel": "WIRED", "demand_commodity": "HOMES", "home_fuels": {"COOK": ["Cooking", 1.0]},
                                     "use_map": {"HOMES": "electricity in homes", "WORKS": "Factories", "TRIPS": ["Farms", "Factories"], "FLY": connections.NOT_MOVED}})
    rows = lambda *x: np.tile(np.array(x, dtype=float), (n + 3, 1))
    base = {"Y": np.full(n + 3, 10.0), "C": np.full(n + 3, 7.0), "C_i": rows(5, 1), "p_i": rows(1, 1), "p_m": rows(1, 1, 1), "Y_m": rows(4, 2, 4),
            "K_m": rows(1, 1, 1), "L_m": rows(1, 1, 1), "r_p": np.full(n + 3, 0.06), "cons_tax_revenue": np.full(n + 3, 1.0), "debt_rule": np.r_[0, 0, 0, np.full(n, -0.01)]}
    more = {**base, "Y": base["Y"] * 0.989, "C_i": rows(5, 0.92), "p_i": rows(1, 1.1), "Y_m": rows(4.04, 2, 3.8), "r_p": np.full(n + 3, 0.061),
            "g_n": np.r_[np.zeros(n - 2), 0.02, np.zeros(4)], "debt_rule": np.r_[0, 0, 0, np.full(n, -0.0135)]}
    cache = d / "_og_baseline_cache/x"
    cache.mkdir(parents=True)
    np.savez(cache / "baseline_solution.npz", **base)
    np.savez(cache / "baseline_params.npz", g_n=np.zeros(n + 3), tau_c=rows(0, 0.25), tG1=np.array(3.0), budget_balance=np.array(0.0))
    (cache / "baseline_meta.json").write_text(json.dumps({"industry_names": INDUSTRIES}))
    (d / "round2/coupled/reform").mkdir()
    (d / "round2/coupled/reform/reform_overrides.json").write_text("{}")
    np.savez(d / "round2/coupled/reform/reform_solution.npz", **more)
    money = lambda v: {str(y): v for y in (2025, 2030)}
    said = [{"channel": "service_costs", "sent_musd": money(1500.0)}, {"channel": "power_build", "plants_and_lines_musd": money(900.0)},
            {"channel": "power_capital", "skipped": True, "reason": "the shares do not change: nothing to send"},
            {"channel": "emit_interest_rate", "clews_base_rate": 0.05, "clews_discount_rate": 0.051}, {"channel": "emit_demand"},
            {"channel": "health", "mortality_deaths_by_year": money(-40.0), "morbidity_benefit_by_year": money(0.001)},
            {"channel": "who_pays", "skipped": True, "reason": "customers pay all of it"}]
    (d / "round2/coupled/oglink_manifest.json").write_text(json.dumps({
        "provenance": said, "scenario": {"base_dir": dirs[0], "reform_dir": dirs[1], "og_start_year": 2025},
        "concordance": {"energy_industry_index": 1, "energy_good_index": 1}}))
    with open(inputs / "demand_by_use.csv", "w", newline="") as f:
        csv.writer(f).writerows([["COMMODITY", "YEAR", "RATIO"], *([u, y, r] for u, r in (("HOMES", 0.92), ("WORKS", 0.95), ("TRIPS", 0.99), ("COOK", 1.01), ("FLY", 0.5)) for y in YEARS)])
    (d / "scenario.json").write_text(json.dumps({
        "name": "Dams & <wind>", "country": "Land", "clews": {"case": "Land", "policy_run": "LATER_LINKED"}, "og": {}, "who_pays": {}, "policy": {"clews": "Build dams"},
        "settings": {"country": as_entry(here)}, "agreed": {"round": 2, "gap_pct": 0.42}, "answer": {"gdp": {str(y): -1.0 for y in YEARS}}}))
    return d


def last(f, line=0):
    return f["series"][line][1][-1]


def test_the_figures_hold_what_the_models_solved(folder):
    d = results.collect(folder)
    main, nine = {f["title"]: f for f in d["main"]}, {c["name"]: c for c in d["nine"]}
    assert last(main["GDP"]) == [2030, pytest.approx(GDP[1], abs=1e-4)] and last(main["Price homes pay for electricity"]) == [2030, pytest.approx(10.0)]
    assert last(main["Greenhouse gas emissions"]) == [2030, -50.0]
    assert last(nine["Cost of supply"]["figures"][0]) == [2030, 1.5]                                    # billions, from millions
    made, needed = nine["Production"]["figures"]
    assert [(n, p[-1][1]) for n, p in made["series"]] == [("Factories", pytest.approx(-3.1)), ("Farms", pytest.approx(3.02))]     # with 2% more people
    assert [n for n, _ in needed["series"]] == ["Factories", "Farms and 1 more industry"]
    homes = nine["Consumption"]["figures"]
    assert last(homes[0])[1] == pytest.approx(0.92 * 1.02 * 100 - 100) and [(n, round(p[-1][1], 1)) for n, p in homes[1]["series"]] == [("electricity", -8.0), ("cooking", 1.0)]
    assert nine["Interest rate"]["figures"][1]["numbers"] == [["Weight of later years (discount rate)", 5.0, pytest.approx(5.1)]]
    assert last(nine["Air pollution"]["figures"][0]) == [2030, -40.0]


def test_a_connection_that_sent_nothing_says_why(folder):
    off = {c["name"]: c["off"] for c in results.collect(folder)["nine"] if c["off"]}
    assert off == {"Capital intensity": "the shares do not change", "Carbon price": "this version of the link did not have it", "Subsidies": "customers pay all of it"}


def test_the_files_beside_the_page(folder):
    cli.main(["results", str(folder)])
    page = (folder / "results.html").read_text()
    assert "Dams &amp; &lt;wind&gt;" in page and "Plan for energy, land and water: Build dams." in page and "LATER_LINKED" not in page and not re.search(r"<!--[A-Z]+-->", page)
    drawn = sorted(p.name for p in (folder / "figures").iterdir())
    assert {"main-gdp.svg", "1-cost-of-supply-sent.svg", "7-air-pollution-sent.svg"} <= set(drawn) and all(f'href="figures/{name}"' in page for name in drawn)
    for p in (folder / "figures").iterdir():
        text = " ".join(ET.fromstring(p.read_text()).itertext())
        assert "change" in text or "%" in text, p.name                                                 # its unit is on the figure
    rows = list(csv.DictReader(open(folder / "results.csv")))
    gdp = next(r for r in rows if r["Figure"] == "GDP")
    assert (gdp["Part"], gdp["Unit"], float(gdp["2030"])) == ("Main results", "% change from no policy, at constant prices", pytest.approx(GDP[1], abs=1e-4))


def test_the_years_of_the_debt_rule_are_marked(folder):
    d = results.collect(folder)
    main, nine = {f["title"]: f for f in d["main"]}, {c["name"]: c for c in d["nine"]}
    assert main["GDP"]["since"] == 2028 and "since" not in main["Greenhouse gas emissions"] and "since" not in nine["Cost of supply"]["figures"][0]
    assert d["debt_rule"].startswith("From 2028 (shaded)") and d["debt_rule"].endswith("In 2030 the scenario adds a cut of 0.35% of GDP to that.")
    results.write(folder)
    drawn = (folder / "figures/main-gdp.svg").read_text(encoding="utf-8")
    assert "debt rule from 2028" in drawn and f"2027: \u2212{-GDP[0]:.2f}%" in drawn and "a cut of 0.35% of GDP" in (folder / "results.html").read_text(encoding="utf-8")


def test_an_economy_without_a_debt_rule_marks_nothing(folder):
    np.savez(next(folder.glob("_og_baseline_cache/*/baseline_params.npz")), g_n=np.zeros(9), tau_c=np.zeros((9, 2)), tG1=np.array(3.0), budget_balance=np.array(1.0))
    d = results.collect(folder)
    assert d["debt_rule"] == "" and not any("since" in f for f in d["main"])


def test_a_reform_can_change_the_debt_rule_itself(folder):
    params = next(folder.glob("_og_baseline_cache/*/baseline_params.npz"))
    for rule, balance, since, says in ((1.0, 0.0, 2026, "from 2026 with the scenario and from 2028 without it."), (3.0, 1.0, 2028, "only without the scenario."),
                                       (99.0, 0.0, 2028, "only without the scenario."), (3.0, 0.0, 2028, "with the scenario and without it.")):
        np.savez(params.with_name("start_params.npz"), g_n=np.zeros(9), tau_c=np.zeros((9, 2)), tG1=np.array(rule), budget_balance=np.array(balance))
        d = results.collect(folder)
        assert d["main"][0]["since"] == since and says in d["debt_rule"]


def test_electricity_is_told_by_its_source(folder):
    mix = next(f for f in results.collect(folder)["main"] if "groups" in f)
    assert mix["order"] == ["Hydro"] and mix["groups"] == [[2030, [["without", {"Hydro": pytest.approx(100.0)}], ["with", {"Hydro": pytest.approx(100.0)}]]]]
    assert [results._source(w) for w in ("Coal power plant with gas cofiring", "Onshore wind", "Imports")] == ["Other", "Wind", "Other"]


def test_the_sources_that_a_plan_moves_most_are_said_in_words(monkeypatch):
    made = {"base": {2025: {"Coal": 1.0}, 2030: {"Coal": 8.0, "Gas": 1.0, "Solar": 1.0}, 2040: {"Coal": 5.0, "Hydro": 5.0}},
            "plan": {2025: {"Coal": 1.0}, 2030: {"Coal": 8.0, "Gas": 1.0, "Solar": 1.0}, 2040: {"Coal": 1.0, "Hydro": 5.0, "Wind": 4.0}}}
    monkeypatch.setattr(results, "electricity", lambda *a: made)
    assert results.mix_in_words("", "", None, 2025, 2040) == "in 2040 coal 50% -> 10%, wind 0% -> 40%"       # nothing moves in 2030


def test_the_page_shows_what_customers_and_the_budget_pay(folder):
    path = folder / "round2/coupled/oglink_manifest.json"
    d = json.loads(path.read_text())
    d["provenance"][-1] = {"channel": "who_pays", "customers_still_pay_musd": {"2030": 3000.0}, "moved_musd": {"2030": -800.0}, "home_electricity_musd": {"2030": -800.0}}
    path.write_text(json.dumps(d))
    pay, bills = results.collect(folder)["nine"][8]["figures"]
    assert pay["series"] == [["customers", [[2030, 3.0]]], ["the public budget", [[2030, 0.8]]]]
    assert bills["unit"] == "homes, electricity, billion US$ a year" and bills["series"] == [["homes, electricity", [[2030, 0.8]]]]


def test_what_each_connection_adds(folder):
    (folder / "each_channel").mkdir()
    with open(folder / "each_channel/each_channel.csv", "w", newline="") as f:
        csv.writer(f).writerows([["year", "channel", "GDP, % added", "price homes pay for electricity, % added"], [2030, "cost of each use", -0.8, 9.0],
                                 [2030, "building plants, not buying fuel and cleaner air", -0.2, 1.0], [2030, "all together", -1.0, 10.0]])
    d = results.collect(folder)["adds"]
    assert d["year"] == 2030 and d["rows"] == [["Cost of supply", -0.8, 9.0], ["Power plant spending and Air pollution", -0.2, 1.0], ["All together", -1.0, 10.0]]
    results.write(folder)
    assert "What each connection adds, in 2030" in (folder / "results.html").read_text()


def test_a_folder_without_a_finished_scenario_says_so(tmp_path):
    with pytest.raises(ValueError, match="holds no finished scenario"):
        results.write(tmp_path)


def test_a_subsidy_lowers_the_price_people_pay_and_is_not_a_loss_of_gdp():
    """The price a home pays has the subsidy in it. The same goods at other prices are the same GDP. On the page of a run too."""
    rows = lambda *x: np.tile(np.array(x, dtype=float), (3, 1))
    tax = lambda x: SimpleNamespace(T=3, tau_c=rows(0.0, x), g_n=np.zeros(3))
    before = {"Y": np.full(3, 10.0), "p_m": rows(1, 1), "Y_m": rows(8, 2), "p_i": rows(1, 1), "C_i": rows(5, 1), "r": np.full(3, 0.05)}
    after = {**before, "Y": np.full(3, 10.2), "p_m": rows(1, 1.1), "p_i": rows(1, 1.1)}
    ctx = SimpleNamespace(og_base=tax(0.25), og_reform=tax(1.25 / 1.1 - 1), base_tpi=before, reform_tpi=after, extras={},
                          concordance=SimpleNamespace(energy_industry_index=1, energy_good_index=1),
                          country=SimpleNamespace(scenario=SimpleNamespace(og_start_year=2025)))
    table, page = each_channel.changes(ctx), loop.answers(ctx, 2027)
    assert np.allclose(table["GDP"], 0.0) and np.allclose([v for _, v in page["gdp"]["path"]], 0.0)
    assert np.allclose(table["price homes pay for electricity"], 0.0) and np.allclose([v for _, v in page["price"]["path"]], 0.0)
    assert np.allclose(table["price the electricity industry charges"], 10.0)


def test_the_page_of_a_scenario_has_the_tax_of_that_scenario(folder):
    price = lambda: next(f for f in results.collect(folder)["main"] if f["title"].startswith("Price homes"))["series"][0][1][-1][1]
    assert price() == pytest.approx(10.0)
    own = next(folder.glob("round2/coupled/reform")) / "reform_overrides.json"
    own.write_text(json.dumps({"tau_c": np.tile([0.0, 1.25 / 1.1 - 1], (12, 1)).tolist()}))
    assert price() == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("path", [[[2025, 0.0], [2030, 0.0]], [[2025, -3.0], [2030, 12000.0]], [[2025, 1e-4], [2030, -2e-4]], [[2025, 5.0]]])
def test_any_line_fits_in_its_figure(path):
    svg = figure.lines("Title", "unit", [["a", path], ["b", path]], digits=2, suffix="%")
    root = ET.fromstring(svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1) if "xmlns" not in svg else svg)
    wide = float(root.attrib["viewBox"].split()[2])
    for t in (e for e in root.iter() if e.tag.endswith("text")):
        x, size = float(t.attrib["x"]), 6.0 * len(t.text)
        a = {"end": x - size, "middle": x - size / 2}.get(t.attrib.get("text-anchor"), x)
        assert a >= -1 and a + size <= wide + 1, t.text
