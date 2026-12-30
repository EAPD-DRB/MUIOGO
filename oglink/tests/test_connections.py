"""The connections between CLEWS and OG-Core, on a small country worked out by hand.

Two tests every connection must pass: the dollar test (what leaves one model arrives in the other) and the
units test (another unit for energy, goods or model money gives the same answer)."""
import copy
import dataclasses
import json
import pathlib
import re
from types import SimpleNamespace

import numpy as np
import pytest

from oglink import (
    clews_costs,
    clews_io,
    clews_parts,
    connections,
    contract,
    country,
    fixes,
    framework,
    run_check,
    writeback,
)

YEARS = (2025, 2026)
HOME, INDUSTRIES = connections.HOME_ELECTRICITY, ["Farms", "Power", "Factories"]


def write_run(folder, *, made, used, new=None, running=None, demand=None, travel=None, old=None, price=None,
              penalty=0.0, emitted=None, rate=0.05, plant_rate=0, life=1, bought=None, regions=("RE1",), per_unit=None,
              can_make=None, can_take=None, cost=None, built=None):
    """A solved run as MUIOGO leaves it: <folder>/data.txt and <folder>/csv/*.csv, the same every year."""
    csv = folder / "csv"
    csv.mkdir(parents=True)

    def table(stem, head, rows):
        (csv / f"{stem}.csv").write_text(f"{head},{stem}\n" + "".join(
            ",".join(map(str, ("RE1", *r[:-1], y, r[-1]))) + "\n" for r in rows for y in YEARS))
    table("ProductionByTechnologyByMode", "r,t,f,y", made)
    table("UseByTechnologyByMode", "r,t,f,y", used)
    table("AnnualizedInvestmentCost", "r,t,y", list((new or {"PLANT": 0}).items()))
    table("AnnualFixedOperatingCost", "r,t,y", list((running or {"PLANT": 0}).items()))
    table("AnnualVariableOperatingCost", "r,t,y", [("PLANT", 0)])
    table("AnnualTechnologyEmission", "r,t,e,y", [(t, "CO2e", v) for t, v in (emitted or {"PLANT": 0}).items()])
    if built:
        table("NewCapacity", "r,t,y", list(built.items()))
    if bought:
        table("CapitalInvestment", "r,t,y", list(bought.items()))
    if price:
        table("CommodityMarginalPrice", "r,f,y", list(price.items()))
    head = " ".join(map(str, YEARS))

    def block(name, rows):
        return f"param {name} default 0 :=\n" + "".join(
            f"[{r},*,*]:\n{head} :=\n" + "".join(f"{k} " + " ".join([str(v)] * len(YEARS)) + "\n" for k, v in rows.items())
            for r in regions) + ";\n"

    def by_supplier(name, x):
        """One number for all suppliers, or {supplier: number, None: the rest}."""
        x = x if isinstance(x, dict) else {None: x}
        own = {t: v for t, v in x.items() if t}
        return f"param {name} default {x[None]} :" + (
            f"\n{' '.join(own)} :=\nRE1 {' '.join(map(str, own.values()))}\n;\n" if own else "=\n;\n")
    old = old or {}
    (folder / "data.txt").write_text(
        block("SpecifiedAnnualDemand", demand or {}) + block("AccumulatedAnnualDemand", travel or {})
        + block("ResidualCapacity", {t: 1 for t in old}) + block("CapitalCost", {**old, **(cost or {})})
        + block("EmissionsPenalty", {"CO2e": penalty})
        + "param VariableCost default 0 :=\n" + "".join(
            f"[RE1,{t},*,*]:\n{head} :=\n1 " + " ".join([str(v)] * len(YEARS)) + "\n"
            for t, v in (per_unit or {}).items()) + ";\n"
        + "".join(f"param {name} default 0 :=\n" + "".join(
            f"[RE1,{t},{f},*,*]:\n{head} :=\n1 " + " ".join(["1"] * len(YEARS)) + "\n" for t, f in (pairs or {}).items())
            + ";\n" for name, pairs in (("OutputActivityRatio", can_make), ("InputActivityRatio", can_take)))
        + by_supplier("OperationalLife", life) + by_supplier("DiscountRateIdv", plant_rate)
        + f"param DiscountRate default {rate} :=\n;\n")
    return str(csv)


def toy(folder, *, plant=300.0, coal=400.0, car=100.0, fuel=200.0, home=80.0, unit=1.0, **more):
    """COAL ship -> PLANT -> GRID -> WIRE -> homes (80) and works (20). PETROL ship -> CAR -> trips (10).
    ``unit`` rescales the unit of electricity."""
    grid, works = 110.0 * unit, 20.0 * unit
    args = dict(
        made=[("COALSHIP", "COAL", 250), ("PLANT", "GRID", grid), ("WIRE", "WIRED", home * unit + works),
              ("HOMEUSE", "HOMES", home * unit), ("WORKUSE", "WORKS", works),
              ("PETROLSHIP", "PETROL", 50), ("CAR", "TRIPS", 10)],
        used=[("PLANT", "COAL", 250), ("WIRE", "GRID", grid), ("HOMEUSE", "WIRED", home * unit),
              ("WORKUSE", "WIRED", works), ("CAR", "PETROL", 50)],
        new={"PLANT": plant, "WIRE": 50, "CAR": car}, running={"COALSHIP": coal, "PETROLSHIP": fuel},
        demand={"HOMES": home * unit, "WORKS": works}, travel={"TRIPS": 10})
    args.update(more)
    return write_run(folder, **args)


def follow(tmp_path, base=None, policy=None):
    b, p = toy(tmp_path / "base", **(base or {})), toy(tmp_path / "policy", **(policy or {}))
    return clews_costs.compare(b, p, is_power=lambda t: t in ("PLANT", "WIRE"), grid=["GRID"])


# --- following the money in CLEWS ---------------------------------------------------------------------------------

def test_costs_reach_the_uses_that_pay_for_them(tmp_path):
    """Plant 300 -> 500 and coal 400 -> 350: 150 more, 80% of the power goes to homes. Cars save 30."""
    c = follow(tmp_path, policy=dict(plant=500.0, coal=350.0, car=70.0))
    assert np.allclose(c.change.loc[2025, ["HOMES", "WORKS", "TRIPS"]], [120, 30, -30])
    assert np.allclose(c.base.loc[2025, ["HOMES", "WORKS", "TRIPS"]], [600, 150, 300])
    assert np.isclose(c.total[2025], 120) and c.gap() < 1e-9 and abs(c.left_over[2025]) < 1e-9
    assert np.isclose(c.power_total[2025], 200) and np.isclose(c.power.loc[2025].sum(), 200)
    assert np.allclose(c.electricity.loc[2025, ["HOMES", "WORKS", "TRIPS"]], [88, 22, 0])


def test_a_plant_that_only_the_policy_switches_on_is_not_a_new_cost(tmp_path):
    """An old plant stands idle in the base run and runs in the policy run. Its owner is paid in both."""
    made = [("PLANT", "GRID", 100), ("USE", "HOMES", 100)]
    used = [("USE", "GRID", 100)]
    kw = dict(new={"PLANT": 300}, demand={"HOMES": 100}, old={"OLDPLANT": 1000})
    b = write_run(tmp_path / "b", made=made, used=used, **kw)
    p = write_run(tmp_path / "p", made=[("OLDPLANT", "GRID", 10), ("PLANT", "GRID", 90), made[1]], used=used, **kw)
    c = clews_costs.compare(b, p, is_power=lambda t: "PLANT" in t, grid=["GRID"])
    assert abs(c.change.loc[2025, "HOMES"]) < 1e-9 and abs(c.total[2025]) < 1e-9
    assert c.base.loc[2025, "HOMES"] > 300          # and it is part of what the power costs


def test_a_supplier_with_two_goods_splits_its_cost_by_value(tmp_path):
    kw = dict(made=[("MILL", "RICE", 10), ("MILL", "HUSK", 30)], used=[], demand={"RICE": 10, "HUSK": 30})
    c = clews_costs.compare(
        write_run(tmp_path / "b", new={"MILL": 100}, price={"RICE": 9, "HUSK": 1}, **kw),
        write_run(tmp_path / "p", new={"MILL": 140}, price={"RICE": 9, "HUSK": 1}, **kw),
        is_power=lambda t: False)
    assert np.allclose(c.change.loc[2025, ["RICE", "HUSK"]], [30, 10])


def test_a_battery_is_a_cost_of_the_power_it_stores(tmp_path):
    kw = dict(made=[("PLANT", "GRID", 120), ("USE", "HOMES", 100)], used=[("USE", "GRID", 100), ("BATTERY", "GRID", 20)],
              demand={"HOMES": 100})
    c = clews_costs.compare(write_run(tmp_path / "b", new={"PLANT": 300}, **kw),
                            write_run(tmp_path / "p", new={"PLANT": 300, "BATTERY": 60}, **kw),
                            is_power=lambda t: True, grid=["GRID"])
    assert np.isclose(c.change.loc[2025, "HOMES"], 60) and abs(c.left_over[2025]) < 1e-9


@pytest.mark.parametrize("known", ("can_make", "can_take"))
def test_a_plant_kept_in_reserve_is_a_cost_of_the_power_it_can_make(tmp_path, known):
    """Neither run ever switches the reserve plant (or the spare battery) on; the policy run builds 90 more of it."""
    more = {known: {"SPARE": "GRID"}}
    b = toy(tmp_path / "b", new={"PLANT": 300, "WIRE": 50, "CAR": 100, "SPARE": 10}, **more)
    p = toy(tmp_path / "p", new={"PLANT": 300, "WIRE": 50, "CAR": 100, "SPARE": 100}, **more)
    c = clews_costs.compare(b, p, is_power=lambda t: t in ("PLANT", "WIRE", "SPARE"), grid=["GRID"])
    assert np.allclose(c.change.loc[2025, ["HOMES", "WORKS", "TRIPS"]], [72, 18, 0])
    assert abs(c.left_over[2025]) < 1e-9 and np.isclose(c.power.loc[2025].sum(), c.power_total[2025])
    assert c.reserve == (["SPARE"] if known == "can_make" else []) and ("SPARE" in c.not_electricity) == (known != "can_make")


def test_a_cost_that_serves_nobody_is_named(tmp_path, capsys):
    ctx = economy(tmp_path, base=dict(new={"PLANT": 300, "WIRE": 50, "CAR": 100, "STATUE": 10}),
                  policy=dict(new={"PLANT": 400, "WIRE": 50, "CAR": 100, "STATUE": 100}))
    connections.service_costs(ctx)
    said = capsys.readouterr().out
    assert "up to 90 " in said and "(STATUE)" in said and "fix:" in said
    record = next(s for s in ctx.provenance if s["channel"] == "service_costs")
    assert record["left_over_musd"][2025] == 90 and record["arrived_musd"][2025] == 100


def test_runs_with_another_past_are_pointed_out(tmp_path, capsys):
    """The policy run bought 90 more plants in every year, 2025 too; the economy starts in 2025 or in 2026."""
    ctx = economy(tmp_path, base=dict(bought={"PLANT": 10, "CAR": 5}), policy=dict(bought={"PLANT": 100, "CAR": 5}))
    connections.check_before_run(ctx.country, INDUSTRIES, "Power")
    assert "already differ" not in capsys.readouterr().out
    ctx.country.scenario.og_start_year = 2026
    connections.check_before_run(ctx.country, INDUSTRIES, "Power")
    said = capsys.readouterr().out
    assert "already differ before 2026" in said and "more PLANT (90)" in said and "more CAR (" not in said and "less CAR (" not in said and "oglink match" in said


def test_more_demand_is_not_a_dearer_service(tmp_path):
    """The policy run serves twice the trips at the same cost each: nothing gets dearer."""
    twice = dict(made=[("PETROLSHIP", "PETROL", 100), ("CAR", "TRIPS", 20)], used=[("CAR", "PETROL", 100)])
    once = dict(made=[("PETROLSHIP", "PETROL", 50), ("CAR", "TRIPS", 10)], used=[("CAR", "PETROL", 50)])
    c = clews_costs.compare(
        write_run(tmp_path / "b", new={"CAR": 100}, running={"PETROLSHIP": 200}, travel={"TRIPS": 10}, **once),
        write_run(tmp_path / "p", new={"CAR": 200}, running={"PETROLSHIP": 400}, travel={"TRIPS": 20}, **twice),
        is_power=lambda t: False)
    assert abs(c.change.loc[2025, "TRIPS"]) < 1e-9 and np.isclose(c.more_served[2025], 300) and c.gap() < 1e-9


def test_carbon_payments_are_kept_apart(tmp_path):
    c = follow(tmp_path, base=dict(emitted={"PLANT": 5, "CAR": 2}),
               policy=dict(emitted={"PLANT": 4, "CAR": 2}, penalty=10.0))
    assert np.allclose(c.change.loc[2025], 0) and np.isclose(c.total[2025], 0)
    assert np.allclose(c.carbon.loc[2025, ["HOMES", "WORKS", "TRIPS"]], [32, 8, 20])


def test_a_reward_that_only_steers_clews_can_be_left_out(tmp_path, capsys):
    """CLEWS pays the forest 500 in the base run and 20 in the policy run. Nobody pays that money."""
    forest = dict(made=[("PLANT", "GRID", 100), ("USE", "HOMES", 100), ("FOREST", "WATER", 5)],
                  used=[("USE", "GRID", 100)], new={"PLANT": 300}, demand={"HOMES": 100, "WATER": 5})
    b = write_run(tmp_path / "b", running={"FOREST": -500}, per_unit={"FOREST": -100}, **forest)
    p = write_run(tmp_path / "p", running={"FOREST": -20}, per_unit={"FOREST": -4}, **forest)
    c = clews_costs.compare(b, p, is_power=lambda t: False)
    assert np.isclose(c.change.loc[2025, "WATER"], 480) and c.rewards == ["FOREST"] and c.assumed == ["FOREST"]
    c = clews_costs.compare(b, p, is_power=lambda t: False, not_money=["FOR"])
    assert np.allclose(c.change, 0) and np.allclose(c.total, 0)
    toyland = dataclasses.replace(
        country.PHL, name="Toyland", busbar_electricity=("GRID",), supplier_map={}, use_map={"HOMES": HOME, "WATER": "Farms"},
        power_prefix="PLANT",
        scenario=contract.ScenarioPair("toy", b, p, (), 2025))
    connections.check_before_run(toyland, INDUSTRIES)
    out = capsys.readouterr().out
    assert "not_money" in out and "different costs per unit" in out and "FOREST" in out


def test_what_the_reader_cannot_use_is_said(tmp_path):
    d = toy(tmp_path / "a")
    (tmp_path / "a" / "data.txt").unlink()
    with pytest.raises(FileNotFoundError, match=r"data\.txt"):
        clews_costs.compare(d, d, is_power=lambda t: False)
    two = toy(tmp_path / "b", regions=("RE1", "RE2"))
    with pytest.raises(ValueError, match="several regions"):
        clews_costs.compare(two, two, is_power=lambda t: False)


# --- the small economy ----------------------------------------------------------------------------------------------

def economy(tmp_path, *, base=None, policy=None, goods_unit=1.0, use_map=None, T=6, M=3, concordance=True, trade=1.0,
            deflator=1.0, gdp=10_000.0, by_year=False, labour_unit=1.0, choices=None):
    """``by_year``: an OG model that can change capital shares over the years. Workers earn 1 per unit of labour
    and capital costs 0.1 per unit."""
    b, p = toy(tmp_path / "base", **(base or {})), toy(tmp_path / "policy", **(policy or {}))
    c = dataclasses.replace(
        country.PHL, name="Toyland", gdp_musd=gdp, busbar_electricity=("GRID",), supplier_map={}, power_prefix="PLANT",
        use_map={"HOMES": HOME, "WORKS": "Factories", "TRIPS": ["Farms", "Factories"]} if use_map is None else use_map,
        units=contract.UnitMap(deflator=deflator),
        scenario=contract.ScenarioPair("toy", b, p, (), 2025, **{"carbon_money": "transfers", **(choices or {})}))
    # two goods: food (from farms and factories) and electricity (80% power, 20% factories)
    io = np.array([[0.6, 0.1, 0.3], [0.0, 0.8, 0.2]]) * goods_unit
    p_m = np.array([1.0, 1.1, 1.0])
    C_i = np.array([5.0, 1.0]) / goods_unit
    Y_m = np.array([4.0, 2.0, 4.0])
    n = T + 4
    adults = np.array([[0.2, 0.2], [0.15, 0.15], [0.1, 0.1], [0.05, 0.05]])         # 4 ages, 2 groups
    if M == 1:
        io, p_m, Y_m = np.array([[1.0], [1.0]]) * goods_unit, np.array([1.0]), np.array([10.0])
    rows = lambda x: np.tile(np.asarray(x, dtype=float), (T, 1))
    shares, public = np.array([0.2, 0.6, 0.4])[:M], np.full(M, 0.12)
    K, L = shares * p_m * Y_m / 0.1, (1 - shares - public) * p_m * Y_m * labour_unit
    Z = Y_m / (K ** shares * 3.0 ** public * L ** (1 - shares - public))          # 3 units of public capital
    tpi = {"K_m": rows(K), "L_m": rows(L), "Y_m": rows(Y_m), "p_m": rows(p_m), "C_i": rows(C_i), "p_i": rows(io @ p_m),
           "Y": np.full(T, float(p_m @ Y_m)), "cons_tax_revenue": np.full(T, 0.8), "r_p": np.full(T, 0.06),
           "r": np.zeros(T)}               # no interest and equipment that lasts a year: a plant costs its price
    yearly = lambda x: np.tile(x, (n, 1))
    og = SimpleNamespace(T=T, S=4, M=M, I=2, Z=yearly(Z) if by_year else np.ones((n, M)), io_matrix=io,
                         gamma=yearly(shares) if by_year else shares, gamma_g=yearly(public) if by_year else public,
                         epsilon=np.ones(M), g_y=np.array(0.02), g_n=np.full(n, 0.01),
                         fixed_exports=np.zeros((n, M)), trade_by_industry=np.array(trade), tau_c=np.full((n, 2), 0.1),
                         alpha_T=np.full(n, 0.05), alpha_G=np.full(n, 0.1), alpha_I=np.full(n, 0.04),
                         eta=np.tile(np.array([[0, 0], [0, 0], [0.25, 0.25], [0.25, 0.25]]), (n, 1, 1)),
                         omega=np.tile(adults, (n, 1, 1)), delta=np.array(0.1), tau_b=np.zeros((n, M)),
                         delta_tau=np.zeros((n, M)), inv_tax_credit=np.zeros((n, M)))
    con = contract.Concordance(1, 1) if concordance and M > 1 else contract.Concordance(None, None, {})
    return framework.ExperimentContext(country=c, concordance=con, og_reform=og, base_tpi=tpi,
                                       industry_names=INDUSTRIES if M == 3 else None, good_names=["Food", "Electricity"])


DEARER = dict(plant=500.0, coal=350.0, car=70.0)          # +120 homes, +30 works, -30 trips; plants +200


def extra_dollars(ctx, year=0):
    """Dollars of extra capital and labour the changed productivity asks for, by industry."""
    e = connections.Economy(ctx)
    return e.sales[year] * (1.0 / np.asarray(ctx.og_reform.Z)[year] - 1.0)


def sold_dollars(ctx, year=0):
    """Dollars of the extra sales, at the price each industry charges after the connections."""
    e = connections.Economy(ctx)
    return ctx.og_reform.fixed_exports[year] * e.p_m[year] * e.per_model_unit[year] * ctx.extras["money"]["bills"].dearer[year]


def test_every_dollar_arrives(tmp_path):
    ctx = economy(tmp_path, policy=DEARER)
    connections.service_costs(ctx)
    assert np.isclose(extra_dollars(ctx).sum(), 120) and np.isclose(extra_dollars(ctx, 1).sum(), 120)
    # homes pay exactly the 120 through the part of their electricity that the power industry makes
    rise = 1.0 / ctx.og_reform.Z[0, 1] - 1.0
    e = connections.Economy(ctx)
    assert np.isclose(rise * 0.8 * 1.1 * 1.0 * e.per_model_unit[0], 120)
    # after the last CLEWS year the average of the last years holds
    assert np.allclose(ctx.og_reform.Z[2:], ctx.og_reform.Z[2])


def test_gdp_counts_the_taxes_on_what_people_buy(tmp_path):
    """OG-Core's output (10.2) leaves out the taxes on what people buy (0.8); a country's GDP has both."""
    e = connections.Economy(economy(tmp_path))
    assert np.isclose(e.gdp[0], 10_000) and np.isclose(e.sales[0].sum(), 10_000 * 10.2 / 11.0)
    assert np.isclose(e.gdp[1] / e.gdp[0], np.exp(0.02) * 1.01)


def test_gdp_grows_by_each_years_own_growth(tmp_path):
    """OG-Core's g_n[t] is the growth from year t to year t + 1."""
    ctx = economy(tmp_path)
    ctx.og_reform.g_n[:3] = 0.03, 0.02, 0.01
    e = connections.Economy(ctx)
    assert np.isclose(e.gdp[1] / e.gdp[0], np.exp(0.02) * 1.03) and np.isclose(e.gdp[2] / e.gdp[1], np.exp(0.02) * 1.02)


@pytest.mark.parametrize("change", [dict(goods_unit=0.2587), dict(base=dict(unit=3.6), policy=dict(unit=3.6))])
def test_units_do_not_matter(tmp_path, change):
    one = economy(tmp_path / "one", policy=DEARER)
    merged = {**change, "policy": {**DEARER, **change.get("policy", {})}}
    two = economy(tmp_path / "two", **merged)
    for ctx in (one, two):
        connections.service_costs(ctx)
        connections.power_build(ctx)
    assert np.allclose(one.og_reform.Z, two.og_reform.Z)
    assert np.allclose(one.og_reform.fixed_exports, two.og_reform.fixed_exports)


def test_money_unit_and_size_of_the_country_go_together(tmp_path):
    """Everything in another currency: ten times the GDP and ten times each CLEWS dollar."""
    one, two = economy(tmp_path / "1", policy=DEARER), economy(tmp_path / "2", policy=DEARER, gdp=1e5, deflator=10.0)
    for ctx in (one, two):
        connections.service_costs(ctx)
        connections.power_build(ctx)
    assert np.allclose(one.og_reform.Z, two.og_reform.Z)
    assert np.allclose(one.og_reform.fixed_exports, two.og_reform.fixed_exports)


def test_same_two_runs_change_nothing(tmp_path):
    ctx = economy(tmp_path)
    before = copy.deepcopy(ctx.og_reform)
    connections.service_costs(ctx)
    connections.power_build(ctx)
    connections.carbon_payments(ctx)
    for k in ("Z", "fixed_exports", "tau_c", "alpha_T"):
        assert np.allclose(getattr(ctx.og_reform, k), getattr(before, k), atol=1e-12), k


def test_one_industry_model_takes_the_whole_cost(tmp_path):
    ctx = economy(tmp_path, policy=DEARER, M=1)
    connections.service_costs(ctx)
    assert np.isclose(extra_dollars(ctx).sum(), 120)
    assert connections.power_build(ctx)["skipped"]


def test_no_electricity_industry_still_sends_every_dollar(tmp_path):
    ctx = economy(tmp_path, policy=DEARER, concordance=False)
    connections.service_costs(ctx)
    assert np.isclose(extra_dollars(ctx).sum(), 120)


ALL_POWER_IS_ONE_DEMAND = dict(
    made=[("COALSHIP", "COAL", 250), ("PLANT", "GRID", 110), ("WIRE", "WIRED", 100), ("PETROLSHIP", "PETROL", 50),
          ("CAR", "TRIPS", 10)],
    used=[("PLANT", "COAL", 250), ("WIRE", "GRID", 110), ("CAR", "PETROL", 50)], demand={"WIRED": 100})


@pytest.mark.parametrize("behind", [HOME, "Power"])
def test_one_demand_for_all_electricity_is_not_counted_twice(tmp_path, capsys, behind):
    """This CLEWS case has no electricity inside other uses, so nothing can be taken off them. The whole
    power industry carries the 150, whichever of the two names the country gives; plants add 200 in all."""
    kw = ALL_POWER_IS_ONE_DEMAND
    ctx = economy(tmp_path, base=kw, policy={**DEARER, **kw}, use_map={"WIRED": behind, "TRIPS": "Farms"})
    record = connections.service_costs(ctx)
    assert np.allclose(extra_dollars(ctx), [-30, 150, 0]) and record["largest_gap_musd"] < 1e-9
    assert ("demand for all electricity" in capsys.readouterr().out) == (behind == HOME)
    connections.power_build(ctx)
    assert np.allclose(sold_dollars(ctx), [0, 50, 0])


# --- what a CLEWS case must have ---------------------------------------------------------------------------------

def _setting(**kw):
    def change(ctx):
        ctx.country = dataclasses.replace(ctx.country, **kw)
    return change


def _runs(ctx):
    return [pathlib.Path(d) for d in (ctx.country.scenario.base_dir, ctx.country.scenario.reform_dir)]


def _no_file(stem):
    return lambda ctx: [(d / f"{stem}.csv").unlink() for d in _runs(ctx)]


def _no_input(name):
    def change(ctx):
        for d in _runs(ctx):
            f = d.parent / "data.txt"
            f.write_text(re.sub(rf"param {name} .*?;\n", "", f.read_text(), flags=re.DOTALL))
    return change


@pytest.mark.parametrize("change, says", [
    (_setting(power_prefix=None), "no power_prefix is set.*fix: put this in"),
    (_setting(power_prefix="ELC"), "no supplier in the base and the policy run has a code that starts with 'ELC'.*fed by: PLANT.*\"power_prefix\": \"PLANT\""),
    (_setting(power_prefix="WIRE"), "'WIRE'.*feeds nothing into the grid.*PLANT"),
    (_setting(busbar_electricity=None), "no busbar_electricity is set.*fix: set busbar_electricity"),
    (_setting(busbar_electricity=("NOGRID",)), "names NOGRID, which nothing makes in the base and the policy run.*fix: set busbar.*They feed: GRID"),
    (_setting(use_map={"HOUSES": HOME}), "use_map names none.*HOMES, TRIPS, WORKS"),
    (_setting(use_map={"WORKS": "Factories"}), "names no CLEWS final use 'electricity in homes'"),
    (_no_file("AnnualizedInvestmentCost"), "base run has no AnnualizedInvestmentCost.csv.*fix: solve the run again"),
    (_no_file("UseByTechnologyByMode"), "policy run has no UseByTechnologyByMode.csv"),
    (_no_input("SpecifiedAnnualDemand"), "no .'SpecifiedAnnualDemand'"),
])
def test_a_missing_part_stops_every_way_in(tmp_path, change, says):
    ctx = economy(tmp_path, policy=DEARER)
    change(ctx)
    with pytest.raises(ValueError, match="(?s)" + says):
        connections.check_before_run(ctx.country, INDUSTRIES, "Power")
    with pytest.raises(ValueError, match="(?s)" + says):
        connections.service_costs(ctx)
    assert "money" not in ctx.extras                                    # nothing was sent


def test_everything_missing_is_said_at_once(tmp_path):
    ctx = economy(tmp_path)
    _setting(power_prefix="ELC", busbar_electricity=("NOGRID",), use_map={"HOUSES": HOME})(ctx)
    with pytest.raises(ValueError, match="(?s)NOGRID.*'ELC'.*use_map names none"):
        connections.service_costs(ctx)


def test_two_grids_need_two_names(tmp_path):
    """Homes get 60 from the grid the country names and 40 from an island grid it forgot."""
    grids = dict(made=[("PLANT", "GRID", 60), ("PLANT2", "ISLAND", 40), ("USE", "HOMES", 100)],
                 used=[("USE", "GRID", 60), ("USE", "ISLAND", 40)], demand={"HOMES": 100}, new={"PLANT": 300, "PLANT2": 200})
    ctx = economy(tmp_path, use_map={"HOMES": HOME})
    b, p = write_run(tmp_path / "b", **grids), write_run(tmp_path / "p", **grids)
    c = dataclasses.replace(ctx.country, scenario=contract.ScenarioPair("toy", b, p, (), 2025))
    (says,) = clews_parts.look(c).missing
    assert says.startswith("40% of HOMES") and '"busbar_electricity": ["GRID", "ISLAND"]' in says
    assert not clews_parts.look(dataclasses.replace(c, busbar_electricity=("GRID", "ISLAND"))).missing


def test_a_case_that_names_its_grid_differently_works_without_a_settings_file(tmp_path, capsys):
    """The Philippine settings name one grid per island. Version 36 of the case has one grid for the country."""
    c = economy(tmp_path, use_map={"HOMES": HOME}).country
    csv_dir = write_run(tmp_path / "b", made=[("PLANT", "GRID", 60), ("PLANT2", "GRID", 40), ("USE", "HOMES", 100)], used=[("USE", "GRID", 100)],
                        demand={"HOMES": 100}, new={"PLANT": 300, "PLANT2": 200})
    c = dataclasses.replace(c, scenario=contract.ScenarioPair("toy", csv_dir, csv_dir, (), 2025))
    other = dataclasses.replace(c, busbar_electricity=("NORTH", "SOUTH"))
    found = clews_parts.with_its_grid(other, csv_dir)
    assert found.busbar_electricity == ("GRID",) and not clews_parts.look(found).missing
    assert "this case has GRID, not NORTH, SOUTH" in capsys.readouterr().out
    # nothing is changed when a code is there, when none was set, or when the case leaves a doubt
    for same in (c, dataclasses.replace(c, busbar_electricity=("GRID", "SOUTH")), dataclasses.replace(c, busbar_electricity=None),
                 dataclasses.replace(other, power_prefix="ELC")):
        assert clews_parts.with_its_grid(same, csv_dir) is same
    assert clews_parts.with_its_grid(other, str(tmp_path / "nothing")) is other
    assert capsys.readouterr().out == ""


def test_a_case_may_lack_a_carbon_price_and_says_so(tmp_path, capsys):
    ctx = economy(tmp_path, policy=DEARER)
    _setting(supplier_map={"GOLD": "Factories"}, not_money=("FOREST",))(ctx)
    parts = clews_parts.look(ctx.country).require()
    assert set(parts.leaves_out) == {"carbon price", "cleaner air"}
    clews_parts.report(parts)
    out = capsys.readouterr().out
    assert "carbon price            left out: neither run has one" in out
    assert "supplier_map names GOLD" in out and "not_money names FOREST" in out


def test_a_carbon_price_on_emissions_nobody_reports_stops(tmp_path):
    ctx = economy(tmp_path, policy=dict(penalty=2.0, emitted={"PLANT": 5}))
    f = _runs(ctx)[1] / "AnnualTechnologyEmission.csv"
    f.write_text(f.read_text().replace("CO2e", "SO2"))
    with pytest.raises(ValueError, match="policy run has a carbon price on CO2e.*no such emissions"):
        connections.service_costs(ctx)


def test_money_in_another_unit_stops(tmp_path):
    """The CLEWS case is in thousands of dollars and the country is described in millions."""
    ctx = economy(tmp_path, gdp=10.0)
    with pytest.raises(ValueError, match="do not count money"):
        connections.service_costs(ctx)


def test_no_discount_rate_leaves_the_interest_rate_out(tmp_path):
    ctx = _solved(economy(tmp_path))
    _no_input("DiscountRate")(ctx)
    assert "interest rate" in clews_parts.look(ctx.country).leaves_out
    assert connections.emit_interest_rate(ctx)["skipped"] and "DiscountRate" not in ctx.clews_inputs


def test_a_saving_too_large_for_the_industry_stops_and_names_it(tmp_path):
    ctx = economy(tmp_path, base=dict(plant=9000.0), gdp=1000.0)
    with pytest.raises(ValueError, match="sales of Power .*gdp_musd"):
        connections.service_costs(ctx)


def test_a_use_nobody_named_falls_on_everyone_and_is_said(tmp_path, capsys):
    ctx = economy(tmp_path, policy=DEARER, use_map={"HOMES": HOME, "WORKS": "Factories"})
    record = connections.service_costs(ctx)
    assert np.isclose(extra_dollars(ctx).sum(), 120)
    assert record["whole_economy_uses"] == ["TRIPS"] and "TRIPS" in capsys.readouterr().out


def test_an_industry_the_model_lacks_is_named(tmp_path):
    ctx = economy(tmp_path, policy=DEARER, use_map={"HOMES": HOME, "WORKS": "Fabrics"})
    with pytest.raises(ValueError, match=r"use_map.*Fabrics.*Farms"):
        connections.service_costs(ctx)
    ctx = economy(tmp_path / "2", policy=DEARER)
    ctx.country = dataclasses.replace(ctx.country, supplier_map={"COAL": "Mines"})
    connections.service_costs(ctx)
    with pytest.raises(ValueError, match=r"supplier_map.*Mines.*Farms"):
        connections.power_build(ctx)


def test_longest_start_of_a_code_wins():
    m = {"PHL_TRA": "Transport", "PHL_TRA_CAR": "Factories"}
    got = connections.industries_behind(m, ["PHL_TRA_BUS", "PHL_TRA_CARS"], ["Transport", "Factories"], 2)
    assert got == {"PHL_TRA_BUS": [0], "PHL_TRA_CARS": [1]}


def test_plants_replace_fuel_without_adding_income(tmp_path):
    ctx = economy(tmp_path, policy=DEARER)
    connections.service_costs(ctx)
    connections.power_build(ctx)
    sold = sold_dollars(ctx)
    # PLANT is this country's power prefix, so the wire is not in it: 500 - 300 more on plants
    assert np.isclose(sold[1] + extra_dollars(ctx)[1], 200) and np.allclose(sold[[0, 2]], 0)


def test_a_country_that_digs_its_own_coal_loses_mining_not_exports(tmp_path):
    ctx = economy(tmp_path, policy=DEARER)
    ctx.country = dataclasses.replace(ctx.country, supplier_map={"COAL": "Factories"})
    connections.service_costs(ctx)
    record = connections.power_build(ctx)
    sold = sold_dollars(ctx)
    assert np.isclose(sold[2], -50) and np.isclose(sold[1] + extra_dollars(ctx)[1], 200)      # coal 400 -> 350
    assert np.isclose(record["bought_abroad_musd"][2025], -30)                               # the cars
    assert np.isclose(record["plants_and_lines_musd"][2025] + record["home_suppliers_musd"][2025]
                      + record["bought_abroad_musd"][2025], 120)


def test_plants_connection_skips_without_trade_by_industry(tmp_path):
    ctx = economy(tmp_path, policy=DEARER, trade=0.0)
    connections.service_costs(ctx)
    assert connections.power_build(ctx)["skipped"] and np.allclose(ctx.og_reform.fixed_exports, 0)


# --- shares by year: who the money goes to --------------------------------------------------------------------------

RUN_IT = dict(running={"COALSHIP": 350.0, "PETROLSHIP": 200.0, "PLANT": 60.0}, plant=440.0, car=70.0)
# against the base run: plants cost 140 more to build and 60 more to run, coal 50 less, cars 30 less


def firm(ctx, year=0, labour_unit=1.0):
    """What each industry does by its own best choice, at the baseline's wage (1) and cost of capital (0.1): its
    price, its bills and its output, found from the settings alone, the way OG-Core finds them."""
    p, e = ctx.og_reform, connections.Economy(ctx)
    g, gg, Z = (np.asarray(x)[year] for x in (p.gamma, p.gamma_g, p.Z))
    w = 1 - g - gg
    Y = e.Y_m[year] + p.fixed_exports[year]
    # Y = Z (g p Y / 0.1)^g Kg^gg (w p Y a)^w, solved for the price p
    price = (Y ** gg / (Z * (g / 0.1) ** g * 3.0 ** gg * (w * labour_unit) ** w)) ** (1 / (g + w))
    unit = e.per_model_unit[year]
    return SimpleNamespace(price=price / e.p_m[year], capital=g * price * Y * unit, workers=w * price * Y * unit,
                           public=gg * price * Y * unit, K=g * price * Y / 0.1)


def all_three(ctx):
    connections.service_costs(ctx)
    connections.power_build(ctx)
    return connections.power_capital(ctx)


def test_the_industry_pays_what_clews_says_and_to_whom(tmp_path):
    before = firm(economy(tmp_path / "0", policy=RUN_IT, by_year=True))
    ctx = economy(tmp_path, policy=RUN_IT, by_year=True)
    record = all_three(ctx)
    for year in (0, 1):
        now, V = firm(ctx, year), firm(economy(tmp_path / f"y{year}", by_year=True), year)
        assert np.isclose(now.capital[1] - V.capital[1], 140) and np.isclose(now.workers[1] - V.workers[1], 60)
        assert np.allclose(now.public, V.public)                       # CLEWS builds no roads
    rise = ctx.extras["money"]["extra_by_industry"][0] / connections.Economy(ctx).sales[0]
    assert np.allclose(firm(ctx).price, 1 + rise)                      # and no price rises for another reason
    assert np.allclose(before.price, 1)
    assert np.isclose(record["plants_and_lines_musd"][2025], 140) and np.isclose(record["running_them_musd"][2025], 60)


def test_each_connection_leaves_the_price_clews_gave(tmp_path):
    """The industry grows (power_build) and then changes what it is made of (power_capital): same price."""
    ctx = economy(tmp_path, policy=RUN_IT, by_year=True)
    connections.service_costs(ctx)
    one = firm(ctx).price
    connections.power_build(ctx)
    two, size = firm(ctx).price, firm(ctx)
    connections.power_capital(ctx)
    three = firm(ctx)
    assert np.allclose(one, two) and np.allclose(two, three.price)
    assert np.isclose(size.capital[1] + size.workers[1], three.capital[1] + three.workers[1])
    assert three.capital[1] > size.capital[1] and np.allclose(three.K[[0, 2]], size.K[[0, 2]])


def test_the_unit_of_labour_does_not_matter(tmp_path):
    one = economy(tmp_path / "1", policy=RUN_IT, by_year=True)
    two = economy(tmp_path / "2", policy=RUN_IT, by_year=True, labour_unit=40.0)
    for ctx in (one, two):
        all_three(ctx)
    assert np.allclose(one.og_reform.gamma, two.og_reform.gamma)
    a, b = firm(one), firm(two, labour_unit=40.0)
    assert np.allclose(a.price, b.price) and np.allclose(a.K, b.K) and np.allclose(a.workers, b.workers)


def test_no_change_in_clews_leaves_the_shares_untouched(tmp_path):
    ctx = economy(tmp_path, by_year=True)
    before = copy.deepcopy(ctx.og_reform)
    all_three(ctx)
    for k in ("Z", "gamma", "gamma_g", "fixed_exports"):
        assert np.array_equal(getattr(ctx.og_reform, k), getattr(before, k)), k


def test_an_og_model_with_one_share_for_all_years_says_so(tmp_path, capsys):
    ctx = economy(tmp_path, policy=RUN_IT)
    shares = ctx.og_reform.gamma.copy()
    assert all_three(ctx)["skipped"] and "the same in every year" in capsys.readouterr().out
    assert np.array_equal(ctx.og_reform.gamma, shares)
    ctx = economy(tmp_path / "2", policy=RUN_IT, by_year=True, trade=0.0)
    assert all_three(ctx)["skipped"]                                   # the plants never arrived
    ctx = economy(tmp_path / "3", policy=RUN_IT, by_year=True)
    connections.service_costs(ctx)
    with pytest.raises(ValueError, match="after power_build"):
        connections.power_capital(ctx)


def test_more_than_the_industry_can_hold_stops_and_names_it(tmp_path):
    """Running costs fall by more than the power industry pays its workers."""
    ctx = economy(tmp_path, base=dict(running={"PLANT": 700.0, "COALSHIP": 400.0, "PETROLSHIP": 200.0}),
                  policy=dict(running={"PLANT": 0.0, "COALSHIP": 400.0, "PETROLSHIP": 200.0}, plant=1000.0), by_year=True)
    with pytest.raises(ValueError, match=r"Power in 2025.*workers.*above 5%"):
        all_three(ctx)


def test_work_that_clews_ordered_is_not_new_demand_on_clews(tmp_path):
    """The power industry makes only what it made before plus the plants CLEWS asked for."""
    kw = ALL_POWER_IS_ONE_DEMAND
    ctx = economy(tmp_path, base=kw, policy={**DEARER, **kw}, use_map={"WIRED": "Power", "TRIPS": "Farms"}, by_year=True)
    all_three(ctx)
    ctx.reform_tpi = {**ctx.base_tpi, "Y_m": ctx.base_tpi["Y_m"] + ctx.og_reform.fixed_exports[:6]}
    assert np.allclose(connections.demand_ratios(ctx)["WIRED"], 1.0)


def test_carbon_money_goes_back_to_people(tmp_path):
    ctx = economy(tmp_path, base=dict(emitted={"PLANT": 5, "CAR": 2}),
                  policy=dict(emitted={"PLANT": 5, "CAR": 2}, penalty=10.0))
    connections.carbon_payments(ctx)
    e, p = connections.Economy(ctx), ctx.og_reform
    collected = ((p.tau_c[0] - 0.1) * e.spending[0]).sum()
    returned = (p.alpha_T[0] - 0.05) * e.Y[0] * e.per_model_unit[0]
    assert np.isclose(collected, 70) and np.isclose(returned, 70)


def _carbon(tmp_path, **more):
    """A price of 10 on 5 tons at the plant (40 for homes' electricity, 10 for works) and 2 tons from cars (20)."""
    return economy(tmp_path, base=dict(emitted={"PLANT": 5, "CAR": 2}),
                   policy=dict(emitted={"PLANT": 5, "CAR": 2}, penalty=10.0), **more)


def _charged(ctx):
    """Dollars each good's buyers pay in the first year, at what they buy in the baseline."""
    return (ctx.og_reform.tau_c[0] - 0.1) * connections.Economy(ctx).spending[0]


def test_carbon_is_paid_by_whoever_buys_what_contains_it(tmp_path):
    """Homes buy cars' fuel as Food here. Factories owe 10 and sell 4: 1.5 of it inside food, 0.2 inside
    electricity, the other 2.3 to buyers OG-Core cannot tax, spread by spending (food 5.05, electricity 1.08)."""
    ctx = _carbon(tmp_path)
    ctx.country = dataclasses.replace(ctx.country, home_fuels={"TRIPS": "Food"})
    record = connections.carbon_payments(ctx)
    rest = 10 * 2.3 / 4.0
    assert np.allclose(_charged(ctx), [20 + 10 * 1.5 / 4.0 + rest * 5.05 / 6.13, 40 + 10 * 0.2 / 4.0 + rest * 1.08 / 6.13])
    assert record["home_electricity_musd"][2025] == 40 and record["home_fuels_musd"][2025] == 20
    assert record["firms_musd"][2025] == 10 and record["not_bought_by_homes_pct"][2025] == round(100 * rest / 70, 1)


def test_carbon_inside_imports_is_not_charged(tmp_path):
    """Half of food is imported: homes then buy half as much of the factories' output through food."""
    ctx = _carbon(tmp_path)
    ctx.country = dataclasses.replace(ctx.country, home_fuels={"TRIPS": "Food"})
    ctx.og_reform.import_shares_c = np.array([0.5, 0.0])
    record = connections.carbon_payments(ctx)
    assert record["not_bought_by_homes_pct"][2025] == round(100 * 10 * (4.0 - 0.75 - 0.2) / 4.0 / 70, 1)
    assert np.isclose(_charged(ctx).sum(), 70)


@pytest.mark.parametrize("more", (dict(goods_unit=50.0), dict(M=1), dict(concordance=False)))
def test_every_carbon_dollar_arrives_in_any_model(tmp_path, more):
    ctx = _carbon(tmp_path, **more)
    connections.carbon_payments(ctx)
    e, p = connections.Economy(ctx), ctx.og_reform
    assert np.isclose(_charged(ctx).sum(), 70)
    assert np.isclose((p.alpha_T[0] - 0.05) * e.Y[0] * e.per_model_unit[0], 70)


def test_home_fuels_must_name_a_good_and_a_use(tmp_path, capsys):
    ctx = _carbon(tmp_path)
    ctx.country = dataclasses.replace(ctx.country, home_fuels={"TRIPS": "Fod"})
    with pytest.raises(ValueError, match="(?s)home_fuels sends TRIPS.*Its goods.*write 'Food' for 'Fod'"):
        connections.carbon_payments(ctx)
    ctx.country = dataclasses.replace(ctx.country, home_fuels={"STOVES": "Food"})
    clews_parts.report(clews_parts.look(ctx.country))
    assert "home_fuels names STOVES" in capsys.readouterr().out


def test_after_the_run_the_carbon_money_is_counted(tmp_path, capsys):
    """Nothing moves: 70 sent, paid and returned. Homes then drop half their electricity: they pay less than they get."""
    ctx = _carbon(tmp_path)
    connections.carbon_payments(ctx)
    same = run_check._money(ctx, _solved(ctx).reform_tpi, 2025, 6)["money_moved_musd"]["carbon payments"][2025]
    assert np.allclose(same, 70) and "[check]" not in capsys.readouterr().out.split("Money moved")[1]
    sent, paid, back = run_check._money(ctx, _solved(ctx, C_i=np.array([1.0, 0.5])).reform_tpi, 2025, 6)["money_moved_musd"]["carbon payments"][2025]
    assert np.isclose(sent, 70) and np.isclose(back, 70) and np.isclose(paid, 70 - _charged(ctx)[1] / 2, atol=0.1)


def test_no_carbon_price_changes_nothing(tmp_path):
    ctx = economy(tmp_path, policy=DEARER)
    before = ctx.og_reform.tau_c.copy()
    assert connections.carbon_payments(ctx)["skipped"] and np.array_equal(before, ctx.og_reform.tau_c)


# --- who pays ---------------------------------------------------------------------------------------------------------------

DEARER_POWER = dict(plant=500.0, coal=350.0)              # +120 homes, +30 works


def _pays(tmp_path, how="transfers", policy=DEARER_POWER, **choices):
    ctx = economy(tmp_path, policy=policy, choices={"budget_money": how, **choices})
    connections.service_costs(ctx)
    ctx.before = copy.deepcopy(ctx.og_reform)
    return ctx


def _tax_change(ctx):
    """Dollars of sales tax that move in the first year, at what people buy in the baseline and the plan's prices."""
    e = connections.Economy(ctx)
    return (ctx.og_reform.tau_c[0] - ctx.before.tau_c[0]) * connections._spent(ctx, e)[0]


def _of_output(ctx, name):
    e = connections.Economy(ctx)
    return (getattr(ctx.og_reform, name)[0] - getattr(ctx.before, name)[0]) * e.Y[0] * e.per_model_unit[0]


def test_the_budget_can_pay_what_homes_electricity_costs_more(tmp_path):
    """120 come off homes' electricity with the 10% sales tax on them, and 120 off transfers. The plan costs what it cost."""
    ctx = _pays(tmp_path, budget_pays={HOME: 100})
    record = connections.who_pays(ctx)
    assert np.allclose(_tax_change(ctx), [0, -132]) and np.isclose(_of_output(ctx, "alpha_T"), -120)
    assert np.array_equal(ctx.og_reform.Z, ctx.before.Z) and record["customers_still_pay_musd"][2025] == 30
    # what homes pay for a unit: the old price, plus what the factories' part of it costs more
    e, money = connections.Economy(ctx), ctx.extras["money"]["bills"]
    new = (ctx.og_reform.io_matrix[1] * e.p_m[0] * money.dearer[0]).sum() * (1 + ctx.og_reform.tau_c[0, 1])
    factories = 0.2 * (money.dearer[0, 2] - 1)
    assert np.isclose(new, (1.08 + factories) * 1.1)


@pytest.mark.parametrize("name, part, off", (({HOME: 40}, 48, 48), ({"everything": 50}, 75, 75), ({"everything": 50, "WORKS": 0}, 60, 60),
                                             ({"HOMES": 25, "everything": 100}, 60, 60)))
def test_a_part_of_the_cost_and_the_longest_name_wins(tmp_path, name, part, off):
    ctx = _pays(tmp_path, budget_pays=name)
    record = connections.who_pays(ctx)
    assert record["moved_musd"][2025] == -part and np.isclose(_tax_change(ctx).sum(), -1.1 * off)
    assert record["customers_still_pay_musd"][2025] == 150 - part


@pytest.mark.parametrize("how, setting", (("transfers", "alpha_T"), ("public services", "alpha_G"), ("public works", "alpha_I"),
                                          ("tax on purchases", None), ("borrowing", None)))
def test_the_budget_finds_the_same_dollars(tmp_path, how, setting):
    ctx = _pays(tmp_path, how, budget_pays={HOME: 100})
    connections.who_pays(ctx)
    for name in ("alpha_T", "alpha_G", "alpha_I"):
        assert np.isclose(_of_output(ctx, name), -120 if name == setting else 0)
    assert np.isclose(_tax_change(ctx).sum(), -132 + (120 if how == "tax on purchases" else 0))


def test_an_equal_amount_for_every_adult(tmp_path):
    ctx = _carbon(tmp_path, choices={"carbon_money": "equal amount per adult"})
    before = copy.deepcopy(ctx.og_reform)
    connections.carbon_payments(ctx)
    e, each = connections.Economy(ctx), lambda p: p.eta[0] * p.alpha_T[0] / p.omega[0]
    more = (each(ctx.og_reform) - each(before)) * e.Y[0] * e.per_model_unit[0]
    assert np.allclose(more, 70) and np.isclose(ctx.og_reform.eta[0].sum(), 1)          # 70 per adult, adults add up to 1


def test_a_mix_moves_each_part_its_own_way(tmp_path, capsys):
    """120: a quarter from transfers (30), half from public services (60), a quarter from a tax on purchases (30)."""
    ctx = _pays(tmp_path, {"transfers": 25, "public services": 50, "tax on purchases": 25}, budget_pays={HOME: 100})
    assert connections.who_pays(ctx)["through"] == "25% transfers + 25% tax on purchases + 50% public services"
    assert np.isclose(_of_output(ctx, "alpha_T"), -30) and np.isclose(_of_output(ctx, "alpha_G"), -60)
    assert np.isclose(_tax_change(ctx).sum(), -132 + 30)
    ctx = _solved(ctx)
    money = run_check._money(ctx, ctx.reform_tpi, 2025, 6)["money_moved_musd"]["the budget pays"][2025]
    assert np.isclose(money[2], -120, atol=2)            # the tax part is counted at the baseline's prices here


def test_a_mix_must_cover_all_of_the_money_and_no_more():
    for mix, why in (({"transfers": 40}, "nobody is named for the other 60%"),
                     ({"transfers": 70, "borrowing": 60}, "30% too much"),
                     ({"transfers": -10, "borrowing": 110}, "percentage from 0 to 100")):
        with pytest.raises(ValueError, match=why):
            connections._mix(mix, "carbon_money")
    for third in (33, 33.3, 100 / 3):                       # rounded parts are fine, and still cover all of the money
        mix = connections._mix({k: third for k in ("transfers", "borrowing", "public works")}, "x")
        assert np.allclose(list(mix.values()), 1 / 3)


@pytest.mark.parametrize("first", ("equal amount per adult", "transfers"))
def test_transfers_follow_the_countrys_own_split_whatever_came_before(tmp_path, first):
    """Half of the 70 equally and half by the country's rule: the same in one mix or as two steps, in any order."""
    ctx = _carbon(tmp_path, choices={"carbon_money": {"transfers": 50, "equal amount per adult": 50}})
    before = copy.deepcopy(ctx.og_reform)
    connections.carbon_payments(ctx)
    e, p = connections.Economy(ctx), ctx.og_reform
    dollars = (p.eta[0] * p.alpha_T[0] - before.eta[0] * before.alpha_T[0]) * e.Y[0] * e.per_model_unit[0]
    assert np.allclose(dollars, 35 * before.eta[0] + 35 * before.omega[0])
    steps = _carbon(tmp_path / "again")
    for how in sorted(("transfers", "equal amount per adult"), key=lambda x: x != first):
        connections._through_the_budget(steps, connections.Economy(steps), np.full(6, 35.0), how)
    assert np.allclose(steps.og_reform.eta[0], p.eta[0]) and np.isclose(steps.og_reform.alpha_T[0], p.alpha_T[0])


def test_a_saving_stays_with_the_customers(tmp_path):
    ctx = _pays(tmp_path, policy=dict(coal=250.0), budget_pays={"everything": 100})
    assert connections.who_pays(ctx)["moved_musd"][2025] == 0
    assert np.allclose(_tax_change(ctx), 0) and np.isclose(_of_output(ctx, "alpha_T"), 0)


def test_the_budget_pays_the_net_cost_of_what_it_is_asked_to_cover(tmp_path):
    """Homes cost 120 more, works 30 more and trips 30 less: all together 120, and nobody's bill then changes."""
    ctx = _pays(tmp_path, policy=DEARER, budget_pays={"everything": 100})
    record = connections.who_pays(ctx)
    assert record["moved_musd"][2025] == -120 and record["customers_still_pay_musd"][2025] == 0


def test_nobody_named_leaves_it_to_the_customers(tmp_path):
    ctx = _pays(tmp_path)
    assert connections.who_pays(ctx)["skipped"] and np.array_equal(ctx.og_reform.tau_c, ctx.before.tau_c)


@pytest.mark.parametrize("choices, says", (
    (dict(budget_pays={HOME: 50}, budget_money=None), "does not say where it finds the money.*public services"),
    (dict(budget_pays={HOME: 50}, budget_money="taxes"), "budget_money names .'taxes'.*choose one of"),
    (dict(budget_pays={HOME: 50}, budget_money={"transfers": 50, "borrowing": 40}), "add up to 100"),
    (dict(budget_pays={"HOUSES": 50}), "budget_pays names HOUSES.*HOMES"), (dict(budget_pays={HOME: 150}), "percentage from 0 to 100"),
    (dict(incentives=("PLANT",)), "nothing to pay.*lower their Capital Cost"),
    (dict(budget_pays={"everything": 100}, budget_money="equal amount per adult"), "some people receive less")))
def test_a_choice_that_cannot_be_used_stops_with_its_fix(tmp_path, choices, says):
    ctx = _pays(tmp_path, **{"how": "transfers", **{("how" if k == "budget_money" else k): v for k, v in choices.items()}})
    with pytest.raises(ValueError, match="(?s)" + says + ".*" if "fix" in says else "(?s)" + says):
        connections.who_pays(ctx)


def test_more_than_the_budget_line_holds_stops(tmp_path):
    ctx = _pays(tmp_path, policy=dict(plant=1500.0), budget_pays={HOME: 100})
    with pytest.raises(ValueError, match="takes 10.35% of output.*only 5.00% is spent there"):
        connections.who_pays(ctx)


def test_carbon_money_needs_a_choice(tmp_path):
    with pytest.raises(ValueError, match="(?s)who gets the money.*equal amount per adult"):
        connections.carbon_payments(_carbon(tmp_path, choices={"carbon_money": None}))


# the plant costs 100 in the base run, which builds 3; the policy pays 40 of it, and CLEWS builds 5 at 60
PAID_PLANT = dict(base=dict(plant=300.0, cost={"PLANT": 100}, built={"PLANT": 3}),
                  policy=dict(plant=300.0, cost={"PLANT": 60}, built={"PLANT": 5}))


def test_an_incentive_does_not_make_a_plant_cheaper_for_the_country(tmp_path):
    b, p = toy(tmp_path / "base", **PAID_PLANT["base"]), toy(tmp_path / "policy", **PAID_PLANT["policy"])
    read = lambda **kw: clews_costs.compare(b, p, is_power=lambda t: t in ("PLANT", "WIRE"), grid=["GRID"], **kw)
    plain, full = read(), read(incentives=("PLANT",))
    assert np.allclose(plain.change, 0) and plain.assumed == ["PLANT"] and np.allclose(plain.paid, 0)
    assert np.allclose(full.change.loc[2025, ["HOMES", "WORKS", "TRIPS"]], [160, 40, 0]) and full.assumed == []
    assert np.allclose(full.paid, full.change) and full.gap() < 1e-9
    assert np.isclose(full.power_total[2025], 200) and np.isclose(full.power_new[2025], 200)


@pytest.mark.parametrize("kw", ({}, {"incentives": ("PLANT",)}))
def test_plants_from_before_the_run_cost_the_same_in_both_runs(tmp_path, kw):
    """One old plant, worth 100. New ones are cheaper in the policy run, which builds none."""
    b = toy(tmp_path / "b", old={"PLANT": 100}, built={"PLANT": 0})
    p = toy(tmp_path / "p", old={"PLANT": 60}, built={"PLANT": 0})
    c = clews_costs.compare(b, p, is_power=lambda t: True, grid=["GRID"], **kw)
    assert np.allclose(c.change, 0) and np.allclose(c.paid, 0) and np.isclose(c.total[2025], 0)


def test_an_incentive_is_paid_over_the_life_of_the_plant(tmp_path):
    more = dict(life=2, rate=0)
    b, p = toy(tmp_path / "base", **PAID_PLANT["base"], **more), toy(tmp_path / "policy", **PAID_PLANT["policy"], **more)
    c = clews_costs.compare(b, p, is_power=lambda t: True, grid=["GRID"], incentives=("PLANT",))
    assert np.allclose(c.paid.sum(axis=1), [100, 200])      # 5 plants a year, 40 each, half of it in each of two years


def test_the_budget_pays_the_incentive_and_customers_the_rest(tmp_path):
    ctx = economy(tmp_path, **PAID_PLANT, choices=dict(incentives=("PLANT",), budget_money="public services"))
    connections.service_costs(ctx)
    ctx.before = copy.deepcopy(ctx.og_reform)
    assert np.isclose(extra_dollars(ctx).sum(), 200)
    record = connections.who_pays(ctx)
    assert record["incentives_musd"][2025] == 200 and record["customers_still_pay_musd"][2025] == 0
    assert np.isclose(_tax_change(ctx).sum(), -220) and np.isclose(_of_output(ctx, "alpha_G"), -200)


def test_after_the_run_the_budgets_part_is_counted(tmp_path, capsys):
    ctx = _solved(_pays(tmp_path, budget_pays={HOME: 100}))
    connections.who_pays(ctx)
    rise = connections._spent(ctx, connections.Economy(ctx))[0] / connections.Economy(ctx).spending[0]
    ctx.reform_tpi["p_i"] = ctx.base_tpi["p_i"] * rise                            # the prices the plan asks for
    sent, bills, budget = run_check._money(ctx, ctx.reform_tpi, 2025, 6)["money_moved_musd"]["the budget pays"][2025]
    assert (sent, bills, budget) == (-120, -132, -120) and "Money moved" in capsys.readouterr().out


def test_the_choices_are_read_from_the_countries_file(tmp_path):
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"countries": [{"like": "og-phl", "name": "Test", "scenario": {
        "budget_pays": {HOME: 30}, "budget_money": "borrowing", "incentives": ["PHL_POW_PP_SOL"], "carbon_money": "transfers"}}]}))
    sc = country.country_registry(str(f))["test"].scenario
    assert (sc.budget_pays, sc.budget_money, sc.incentives, sc.carbon_money) == ({HOME: 30}, "borrowing", ("PHL_POW_PP_SOL",), "transfers")


# --- back to CLEWS --------------------------------------------------------------------------------------------------------

def _solved(ctx, **moves):
    ctx.reform_tpi = {k: v * moves.get(k, 1.0) for k, v in ctx.base_tpi.items()}
    return ctx


def test_demand_follows_the_industry_behind_each_use(tmp_path):
    ctx = _solved(economy(tmp_path, policy=DEARER), Y_m=np.array([1.1, 1.0, 0.9]), C_i=np.array([1.0, 0.95]))
    connections.emit_demand(ctx)
    got = {(r["use"], r["year"]): r for r in ctx.clews_inputs["DemandByUse"]["rows"]}
    assert np.isclose(got["HOMES", 2025]["demand"], 80 * 0.95) and np.isclose(got["WORKS", 2025]["demand"], 20 * 0.9)
    assert np.isclose(got["TRIPS", 2026]["demand"], 10 * (4 * 1.1 + 4 * 0.9) / 8)
    assert got["TRIPS", 2025]["parameter"] == "AccumulatedAnnualDemand"


def test_a_second_round_replaces_the_first(tmp_path):
    """The policy run already carries the first round's demand; the new value starts from the base run."""
    ctx = _solved(economy(tmp_path, policy=dict(home=76.0)), C_i=np.array([1.0, 0.95]))
    connections.emit_demand(ctx)
    row = next(r for r in ctx.clews_inputs["DemandByUse"]["rows"] if r["use"] == "HOMES")
    assert np.isclose(row["demand"], 76.0)


def test_demand_counts_the_people_whose_lives_were_saved(tmp_path):
    """OG's amounts are per adult. Two percent more adults from the third year ask for two percent more."""
    ctx = _solved(economy(tmp_path, policy=DEARER))
    before = connections.demand_ratios(ctx)
    ctx.reform_tpi["g_n"] = ctx.og_reform.g_n.copy()
    assert all(np.allclose(x, before[u]) for u, x in connections.demand_ratios(ctx).items())
    ctx.reform_tpi["g_n"][1] = 1.01 * 1.02 - 1
    after = connections.demand_ratios(ctx)
    for u in before:
        assert np.allclose(after[u][:2], before[u][:2]) and np.allclose(after[u][2:], 1.02 * before[u][2:])


def test_a_use_that_the_economy_does_not_move_keeps_its_demand(tmp_path):
    """Land for a growing population. Its cost still reaches the economy, as for the whole economy."""
    kw = dict(Y_m=np.array([1.2, 1.0, 1.0]), C_i=np.array([1.0, 0.95]))
    marked, plain = (_solved(economy(tmp_path / name, policy=DEARER, use_map={"HOMES": connections.HOME_ELECTRICITY, "TRIPS": where}), **kw)
                     for name, where in (("a", connections.NOT_MOVED), ("b", connections.WHOLE_ECONOMY)))
    marked.reform_tpi["g_n"] = marked.og_reform.g_n + 0.01        # more people do not move it either
    assert np.array_equal(connections.demand_ratios(marked)["TRIPS"], np.ones(int(marked.og_reform.T)))
    assert not np.allclose(connections.demand_ratios(plain)["TRIPS"], 1.0)
    assert connections._where(marked, ["TRIPS"]) == connections._where(plain, ["TRIPS"])


def test_health_without_the_new_population_is_refused(tmp_path):
    ctx = _solved(economy(tmp_path, policy=DEARER))
    ctx.extras["health_shock"] = {"excess_deaths": -1.0}
    with pytest.raises(ValueError, match="how many adults"):
        connections.demand_ratios(ctx)


def test_only_the_change_in_the_interest_rate_goes_back(tmp_path):
    ctx = _solved(economy(tmp_path, policy=DEARER))
    ctx.reform_tpi["r_p"] = ctx.base_tpi["r_p"] + 0.001
    connections.emit_interest_rate(ctx)
    assert np.isclose(ctx.clews_inputs["DiscountRate"]["rate"], 0.051)


def test_a_second_round_replaces_the_first_interest_rate(tmp_path):
    ctx = _solved(economy(tmp_path, policy=dict(rate=0.051)))      # the policy run already carries round one
    ctx.reform_tpi["r_p"] = ctx.base_tpi["r_p"] + 0.001
    connections.emit_interest_rate(ctx)
    assert np.isclose(ctx.clews_inputs["DiscountRate"]["rate"], 0.051)


def test_both_interest_rates_go_back(tmp_path):
    """One weighs the years and follows what savers earn. The other sets what a plant costs and follows what firms pay;
    only that one decides between plants and fuel. The two can move in opposite directions."""
    kw = dict(plant_rate=0.08, life={"CAR": 10, None: 30})
    ctx = _solved(_dear_money(economy(tmp_path, base=dict(kw), policy=dict(kw))))
    ctx.reform_tpi["r_p"], ctx.reform_tpi["r"] = ctx.base_tpi["r_p"] + 0.001, ctx.base_tpi["r"] - 0.01
    connections.emit_interest_rate(ctx)
    sent = ctx.clews_inputs["DiscountRateIdv"]["by_supplier"]
    assert np.isclose(ctx.clews_inputs["DiscountRate"]["rate"], 0.051)
    # the new rate moves CLEWS's payment by what the economy's own payment moves
    for t, life in (("PLANT", 30), ("CAR", 10)):
        pays = [connections.price_of_money(ctx, x)[0]([2025], life, True)[0] / 1.05 ** 0.5 for x in (ctx.base_tpi, ctx.reform_tpi)]
        assert np.isclose(sent[t] - 0.08, clews_costs.rate_for(pays[1], life) - clews_costs.rate_for(pays[0], life))
        assert sent[t] < 0.07
    del ctx.clews_inputs["PlantRatesForBothRuns"]
    clews_io.write_all(ctx, str(tmp_path / "clews_inputs"))
    told = writeback.read_rate_feedback(tmp_path, country=ctx.country)
    assert np.allclose(told[None], (0.051, 0.05)) and np.allclose(told["PLANT"], (sent["PLANT"], 0.08), atol=1e-6)


# --- the price of money ---------------------------------------------------------------------------------------------

def _dear_money(ctx, r=0.08, wear=0.05, tax=0.1):
    p = ctx.og_reform
    ctx.base_tpi["r"], p.delta, p.tau_b = np.full(int(p.T), r), np.array(wear), np.full_like(p.tau_b, tax)
    return ctx


@pytest.mark.parametrize("life", [1, 20, 30, 60])
def test_a_plant_and_a_machine_of_the_same_price_are_worth_the_same(tmp_path, life):
    """Equal payments over a plant's life, and what OG charges for a machine that wears out by 5% a year, have the
    same value today: the price plus the tax on profits. Neither model pays for the plant twice."""
    r, wear, tax = 0.08, 0.05, 0.1
    yearly, rent = connections.price_of_money(_dear_money(economy(tmp_path), r, wear, tax))
    t = np.arange(1, 2000)
    machine = (rent[0] * (1 - wear) ** (t - 1) / (1 + r) ** t).sum()
    plant = (yearly([2025], life, True)[0] / (1 + r) ** t[:life]).sum()
    assert np.isclose(rent[0], (r + wear) / (1 - tax)) and np.isclose(machine, 1 / (1 - tax)) and np.isclose(plant, machine)


def test_equipment_is_charged_at_the_economys_price_in_both_runs(tmp_path, capsys):
    many = dict(life=30, plant_rate=0.05)
    ctx = _dear_money(economy(tmp_path, base=many, policy=dict(plant=500.0, coal=350.0, car=70.0, **many)))
    c = connections.clews_change(ctx)
    asked = float(connections.price_of_money(ctx)[0]([2025], 30, True)[0])
    dearer = asked / clews_costs.yearly_payment(0.05, 30)
    assert dearer > 1.4 and np.isclose(c.clews_total[2025], 120) and c.gap() < 1e-9
    # 200 more for plants and 30 less for cars cost more; the 50 of coal saved does not
    assert np.isclose(c.total[2025], (200 - 30) * dearer - 50) and np.isclose(c.power_new[2025], 200 * dearer)
    said = capsys.readouterr().out
    assert "CLEWS chose its plants with an interest rate of 5.0%" in said and "oglink match" in said


def test_the_offered_interest_rates_close_the_gap(tmp_path, capsys):
    """A plant of 30 years, a line of 60 and a car of 10 need three rates; one rate would fit only one of them."""
    life = {"PLANT": 30, "WIRE": 60, "CAR": 10, None: 1}
    kw = dict(life=life, plant_rate=0.05)
    ctx = _dear_money(economy(tmp_path / "a", base=dict(kw), policy=dict(kw)))
    connections.clews_change(ctx)
    said = capsys.readouterr().out
    offered = ctx.clews_inputs["PlantRatesForBothRuns"]["by_supplier"]
    assert all(f"{life[t]} years {offered[t]:.3f}" in said for t in ("PLANT", "WIRE", "CAR"))
    assert offered["CAR"] > offered["PLANT"] + 0.01 > offered["WIRE"] + 0.01
    pays = connections.price_of_money(ctx)[0]
    for t in ("PLANT", "WIRE", "CAR"):           # the solver sees a year's fuel half a year after the payment for a plant
        assert np.isclose(clews_costs.yearly_payment(offered[t], life[t]) * 1.05 ** 0.5, pays([2025], life[t], True)[0])
    clews_io.write_all(ctx, str(tmp_path / "out"))
    assert f"RE1,CAR,{offered['CAR']:.6f}" in (tmp_path / "out" / "PlantRatesForBothRuns.csv").read_text()
    # solved again with those rates, there is nothing left to say
    new = dict(life=life, plant_rate={**{t: offered[t] for t in ("PLANT", "WIRE", "CAR")}, None: 0.05})
    connections.clews_change(_dear_money(economy(tmp_path / "b", base=dict(new), policy=dict(new))))
    assert "[check] CLEWS chose" not in capsys.readouterr().out


def test_equipment_that_clews_did_not_choose_gets_a_rate_too(tmp_path):
    """Left at the old rate, it would look cheap beside everything else when CLEWS chooses again."""
    kw = dict(life=30, plant_rate=0.05)
    ctx = _dear_money(economy(tmp_path, base=dict(kw), policy=dict(kw)))
    for d in (ctx.country.scenario.base_dir, ctx.country.scenario.reform_dir):
        data = pathlib.Path(d).parent / "data.txt"
        block = "param CapitalCost default 0 :=\n"
        assert block in data.read_text()
        data.write_text(data.read_text().replace(block, block + "[RE1,*,*]:\n2025 2026 :=\nWINDMILL 900 900\n"))
    connections.clews_change(ctx)
    offered = ctx.clews_inputs["PlantRatesForBothRuns"]["by_supplier"]
    assert np.isclose(offered["WINDMILL"], offered["PLANT"]) and offered["WINDMILL"] > 0.08


def test_storage_with_a_cost_of_its_own_stops(tmp_path):
    ctx = economy(tmp_path)
    data = pathlib.Path(ctx.country.scenario.reform_dir).parent / "data.txt"
    data.write_text(data.read_text() + "param CapitalCostStorage default 0 :=\n[RE1,*,*]:\n2025 2026 :=\nDAM 5 5\n;\n")
    with pytest.raises(ValueError, match=r"storage with a cost of its own \(DAM\)[\s\S]*fix:"):
        connections.service_costs(ctx)


def test_two_power_sectors_of_another_size_are_pointed_out(tmp_path, capsys):
    connections.clews_change(economy(tmp_path / "a", gdp=3_500.0))        # 350 a year in both
    assert "times in size" not in capsys.readouterr().out
    connections.clews_change(economy(tmp_path / "b", gdp=30_000.0))
    assert "times in size" in capsys.readouterr().out


def test_an_older_baseline_is_solved_again(tmp_path):
    ctx = economy(tmp_path)
    del ctx.og_reform.delta
    with pytest.raises(ValueError, match="wear of capital.*\n.*fix"):
        connections.clews_change(ctx)


# --- before a run -----------------------------------------------------------------------------------------------------------

def test_check_before_run(tmp_path, capsys):
    ctx = economy(tmp_path, policy=DEARER)
    connections.check_before_run(ctx.country, INDUSTRIES)
    out = capsys.readouterr().out
    assert "electricity in homes" in out and "total, as CLEWS reports it" in out
    with pytest.raises(ValueError, match="use_map is empty"):
        connections.check_before_run(dataclasses.replace(ctx.country, use_map={}), INDUSTRIES)
    late = dataclasses.replace(ctx.country, scenario=dataclasses.replace(ctx.country.scenario, og_start_year=2060))
    with pytest.raises(ValueError, match="start year 2060"):
        connections.check_before_run(late, INDUSTRIES)


def test_a_fuel_hidden_in_a_running_cost_is_pointed_out(tmp_path, capsys):
    """HYDROGEN has a power code, makes no electricity, and costs 300 a year to run and 20 to build."""
    fuel = dict(made=[("PLANT", "GRID", 100), ("PLANTGAS", "HYDROGEN", 40), ("USE", "HOMES", 100)],
                used=[("USE", "GRID", 100), ("PLANT", "HYDROGEN", 40)], demand={"HOMES": 100})
    ctx = economy(tmp_path, use_map={"HOMES": HOME})
    b = write_run(tmp_path / "b", new={"PLANT": 300, "PLANTGAS": 0}, running={"PLANTGAS": 0}, **fuel)
    p = write_run(tmp_path / "p", new={"PLANT": 340, "PLANTGAS": 20}, running={"PLANTGAS": 300}, **fuel)
    c = dataclasses.replace(ctx.country, scenario=contract.ScenarioPair("toy", b, p, (), 2025))
    connections.check_before_run(c, INDUSTRIES)
    out = capsys.readouterr().out
    assert "120 pays for building them and 600 for running them" in out              # two years
    assert "more to run than to build: PLANTGAS." in out and "PLANTGAS: a power sector code, but they make no electricity" in out


# --- after the run --------------------------------------------------------------------------------------------------

def _run_economy(ctx, wage=1.0, rent=0.1, less=1.0):
    """The policy run an OG model would give: every industry's own best choice with the settings the link sent, at
    this wage and cost of capital. ``less``: old customers buy this part of what they bought."""
    p, b, T = ctx.og_reform, ctx.base_tpi, int(ctx.og_reform.T)
    g, gg, Z = (np.asarray(x)[:T] for x in (p.gamma, p.gamma_g, p.Z))
    w = 1 - g - gg
    Y = b["Y_m"] * less + p.fixed_exports[:T]
    price = (Y ** gg / (Z * (g / rent) ** g * 3.0 ** gg * (w / wage) ** w)) ** (1 / (g + w))
    ctx.reform_tpi = {**b, "Y_m": Y, "p_m": price, "K_m": g * price * Y / rent, "L_m": w * price * Y / wage,
                      "w": np.full(T, wage), "K_g": np.full(T, 3.0), "resource_constraint_error": np.zeros(T)}
    ctx.base_tpi.update(w=np.ones(T), K_g=np.full(T, 3.0))
    return ctx


def test_a_run_that_used_what_clews_sent_is_valid(tmp_path, capsys):
    ctx = economy(tmp_path, policy=RUN_IT, by_year=True)
    all_three(ctx)
    record = run_check.check(_run_economy(ctx, wage=0.98, less=0.95))
    assert record["valid"] and ctx.extras["not_valid"] == []
    price = record["price"]
    asked, given = price.pop("CLEWS asks for")[2025], price.pop("the model gives")[2025]
    assert given < asked and set(price) == {"  because of: wages", "  because of: it sells less or more than planned"}
    parts = [1 + v[2025] / 100 for v in price.values()]                  # the reasons explain all of the difference
    assert np.isclose((1 + asked / 100) * np.prod(parts), 1 + given / 100, atol=2e-4)
    assert "Is the run valid? Yes" in capsys.readouterr().out


@pytest.mark.parametrize("spoil, says", [
    (lambda ctx: ctx.reform_tpi.update(Y_m=ctx.base_tpi["Y_m"]), "output does not follow from the technology"),
    (lambda ctx: ctx.reform_tpi.update(w=ctx.reform_tpi["w"] * 1.01), "wage bill"),
    (lambda ctx: ctx.reform_tpi.update(resource_constraint_error=np.full(6, 0.5)), "accounts do not close"),
    (lambda ctx: ctx.reform_tpi.update(K_m=-ctx.reform_tpi["K_m"]), "not above zero"),
    (lambda ctx: setattr(ctx.extras["money"]["bills"], "workers", ctx.extras["money"]["bills"].workers * 0), "reached neither"),
])
def test_a_run_that_did_not_is_refused(tmp_path, spoil, says):
    ctx = economy(tmp_path, policy=RUN_IT, by_year=True)
    all_three(ctx)
    spoil(_run_economy(ctx))
    assert not run_check.check(ctx)["valid"] and any(says in x for x in ctx.extras["not_valid"])


@pytest.mark.parametrize("off, valid", [(5.2e-6, True), (2e-4, False)])
def test_a_gap_as_small_as_the_models_own_accuracy_is_no_fault(tmp_path, off, valid):
    """The official OG-PHL stops within 1e-5. Its own baseline has a wage gap of 4.7e-6, and a good policy run had 5.2e-6."""
    ctx = economy(tmp_path, policy=RUN_IT, by_year=True)
    all_three(ctx)
    _run_economy(ctx)
    ctx.reform_tpi.update(w=ctx.reform_tpi["w"] * (1 + off))
    assert run_check.check(ctx)["valid"] is valid


def test_one_share_for_all_years_shows_what_public_works_add(tmp_path):
    ctx = economy(tmp_path, policy=RUN_IT)
    ctx.og_reform.Z = np.tile(economy(tmp_path / "z", by_year=True).og_reform.Z[0], (10, 1))
    ctx.og_reform.gamma_g = np.full(3, 0.12)
    connections.service_costs(ctx)
    connections.power_build(ctx)
    p = ctx.og_reform
    p.gamma, p.gamma_g = np.tile(p.gamma, (10, 1)), np.tile(p.gamma_g, (10, 1))      # for the toy solver only
    _run_economy(ctx)
    p.gamma, p.gamma_g = p.gamma[0], p.gamma_g[0]
    record = run_check.check(ctx)
    assert record["valid"] and record["price"]["  because of: public works do not grow with it"][2025] > 0


def test_the_check_runs_with_every_solve(tmp_path):
    ctx = economy(tmp_path, policy=RUN_IT, by_year=True)
    all_three(ctx)
    solved = _run_economy(ctx).reform_tpi
    ctx.reform_tpi = None
    framework._solve_step(lambda *a, **k: solved, {}, "", "", ctx.country)(ctx)
    assert ctx.provenance[-1]["channel"] == "run_check" and ctx.provenance[-1]["valid"]


# --- a problem comes with its solution -----------------------------------------------------------------------------

def _pasted(tmp_path, text):
    """The country after pasting the settings a message offers into the file it names."""
    f = tmp_path / "oglink_countries.json"
    f.write_text(text[text.index("{"):text.rindex("}") + 1])
    return country.resolve_country("phl", config_file=str(f))


@pytest.mark.parametrize("wrong", [dict(power_prefix="ELC"), dict(busbar_electricity=("GRID",))])
def test_the_offered_setting_solves_the_problem(tmp_path, wrong):
    """Paste what the message says, change nothing else, and the case passes."""
    grids = dict(made=[("PLANT_A", "GRID", 60), ("PLANT_B", "GRID", 20), ("PLANT_C", "ISLAND", 40), ("PLANT_D", "ISLAND", 9),
                       ("USE", "HOMES", 120)], used=[("USE", "GRID", 75), ("USE", "ISLAND", 45)], demand={"HOMES": 120})
    b, p = write_run(tmp_path / "b", **grids), write_run(tmp_path / "p", **grids)
    good = dict(power_prefix="PLANT", busbar_electricity=("GRID", "ISLAND"))
    toy_country = dataclasses.replace(economy(tmp_path).country, use_map={"HOMES": HOME}, **{**good, **wrong},
                                      scenario=contract.ScenarioPair("toy", b, p, (), 2025))
    (says,) = clews_parts.look(toy_country).missing
    new = _pasted(tmp_path, says)
    changed = {k: getattr(new, k) for k in wrong}
    assert not clews_parts.look(dataclasses.replace(toy_country, **changed)).missing
    assert new.gdp_musd == country.PHL.gdp_musd and new.use_map == country.PHL.use_map            # the rest is kept


def test_a_short_entry_adds_to_the_tables_of_the_country_it_is_like(tmp_path):
    new = _pasted(tmp_path, fixes.setting(country.PHL, use_map={"PHL_BUILT_SITE": "whole economy"}, not_money=["LND"]))
    assert new.use_map == {**country.PHL.use_map, "PHL_BUILT_SITE": "whole economy"} and new.not_money == ("LND",)
    f = tmp_path / "x.json"
    f.write_text('{"countries": [{"like": "atlantis"}]}')
    with pytest.raises(ValueError, match="like 'atlantis', which the link does not know"):
        country.resolve_country("phl", config_file=str(f))


def test_a_misspelled_name_is_corrected(tmp_path):
    ctx = economy(tmp_path, policy=DEARER, use_map={"HOMES": HOME, "WORKS": "Factorys", "TRIPS": "Farms"})
    with pytest.raises(ValueError, match="fix: write 'Factories' for 'Factorys' in use_map"):
        connections.service_costs(ctx)
    ctx = economy(tmp_path / "2", policy=DEARER)
    _setting(supplier_map={"COALSHP": "Factories"})(ctx)
    assert "fix: write COALSHIP in its place" in " ".join(clews_parts.look(ctx.country).checks)


def test_a_command_is_offered_only_for_a_case_it_works_on(tmp_path, monkeypatch):
    case = tmp_path / "DataStorage" / "Toy"
    run = case / "res" / "BASE" / "csv"
    run.mkdir(parents=True)
    monkeypatch.setattr(fixes.shutil, "which", lambda name: "/bin/tool")
    for answer, offered in ((case, True), (tmp_path / "elsewhere" / "Toy", False)):
        monkeypatch.setattr(fixes.subprocess, "run", lambda *a, answer=answer, **k: SimpleNamespace(stdout=f"world: x\n{answer}\n"))
        says = fixes.solve_again(str(run))
        assert "solve run BASE of case Toy again in MUIOGO" in says
        assert ("muiogo-ai run --case Toy --run BASE" in says) == offered
    monkeypatch.setattr(fixes.shutil, "which", lambda name: None)
    assert "muiogo-ai" not in fixes.solve_again(str(run))


def test_every_stop_and_every_check_line_has_a_fix(tmp_path):
    for f in ("clews_parts", "run_check"):
        code = (pathlib.Path(connections.__file__).parent / f"{f}.py").read_text()
        for name in ("missing.append(", "checks.append(", "wrong.append("):
            assert code.count(name) == code.count(name + "fix("), f"{f}: a message without a fix ({name})"


# --- a reform of the OG model that the user made --------------------------------------------------------------------

def on_a_reform(tmp_path, **changed):
    """The economy of these tests, and beside it the settings of the user's own reform, which the connections start from."""
    ctx = economy(tmp_path, policy=DEARER, by_year=True)
    ctx.og_base = SimpleNamespace(**{k: np.copy(v) if isinstance(v, np.ndarray) else v for k, v in vars(ctx.og_reform).items()})
    for k, v in changed.items():
        setattr(ctx.og_reform, k, v)
    return ctx


def all_costs(ctx):
    for one in (connections.service_costs, connections.power_build, connections.power_capital):
        one(ctx)
    return ctx.og_reform


def test_the_plan_changes_technology_the_same_way_whatever_tax_the_user_changes(tmp_path):
    plain = all_costs(economy(tmp_path / "a", policy=DEARER, by_year=True))
    taxed = all_costs(on_a_reform(tmp_path / "b", tau_b=np.full_like(plain.tau_b, -0.1), alpha_T=plain.alpha_T * 1.2))
    for k in ("Z", "gamma", "gamma_g", "fixed_exports"):
        assert np.array_equal(getattr(plain, k), getattr(taxed, k)), k
    assert np.allclose(taxed.tau_b, -0.1) and np.allclose(taxed.alpha_T, plain.alpha_T * 1.2)      # and the user's change stays


def test_a_change_of_technology_by_the_user_is_kept(tmp_path):
    before = economy(tmp_path / "a", policy=DEARER, by_year=True).og_reform
    plain = all_costs(economy(tmp_path / "b", policy=DEARER, by_year=True))
    more = all_costs(on_a_reform(tmp_path / "c", Z=before.Z * 1.05, fixed_exports=before.fixed_exports + 0.01))
    assert np.allclose(more.Z / plain.Z, 1.05) and np.allclose(more.fixed_exports - plain.fixed_exports, 0.01)
    assert np.array_equal(more.gamma, plain.gamma)


def test_clews_hears_that_the_user_changed_the_tax_on_profits(tmp_path):
    """With the same interest rate in both runs, a lower tax still makes a plant cheaper to own, and only then."""
    def rates(ctx):
        change = connections.clews_change(ctx)
        ctx.reform_tpi = dict(ctx.base_tpi)
        connections.emit_interest_rate(ctx)
        sent = ctx.clews_inputs["DiscountRateIdv"]
        return {t: sent["by_supplier"][t] - sent["base"][t] for t in change.terms.index if change.terms.life[t] > 1}
    long = dict(life={None: 1, "PLANT": 30, "WIRE": 30, "CAR": 10})
    def ready(ctx):
        for p in (ctx.og_base, ctx.og_reform):
            p.tau_b = p.tau_b + 0.2
        ctx.base_tpi["r"] = np.full_like(ctx.base_tpi["r"], 0.06)
        return ctx
    toys = {k: economy_with(tmp_path / k, long) for k in ("same", "lower")}
    for ctx in toys.values():
        ready(ctx)
    toys["lower"].og_reform.tau_b = toys["lower"].og_base.tau_b - 0.05
    same, lower = (rates(toys[k]) for k in ("same", "lower"))
    assert same and all(abs(v) < 1e-9 for v in same.values()) and all(v < -1e-3 for v in lower.values())


def economy_with(folder, both):
    ctx = economy(folder, base=both, policy={**DEARER, **both})
    ctx.og_base = SimpleNamespace(**{k: np.copy(v) if isinstance(v, np.ndarray) else v for k, v in vars(ctx.og_reform).items()})
    return ctx
