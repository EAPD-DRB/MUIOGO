"""What a policy costs or saves in CLEWS, and who it costs or saves for.

CLEWS serves a list of final uses: electricity in homes, truck transport, cooking, rice, and so on. This
module compares a policy run with a base run and follows every cost, from the mine, the port or the power
plant, down to the use it finally serves. The result adds up to the change in the cost CLEWS itself reports:

    change in total cost = change for every final use + left over (paid for, but serves nothing)

How a cost is followed, year by year:
  * a supplier's own cost is its new equipment (spread over its life), its running cost, and the equipment
    that existed before the run starts. CLEWS charges nothing for that last part, but its owner is still
    paid, so it is counted at the price of a new one. It is the same in both runs, so it cancels in the
    total; it matters for how costs are shared.
  * a supplier passes on its own cost and the cost of what it buys to the goods it makes. With several
    useful goods, by their value (one price per good for all years and both runs, so a price that jumps in
    one year moves nothing).
  * a supplier that stands idle in a year is still paid for. Its cost goes to the goods it makes in other
    years, or in the other run.
  * a store that only takes a good (a battery that charges) is a cost of that good.

What equipment costs a year depends on the price of money. CLEWS uses its own interest rate; an economy has
another. ``compare(finance=...)`` charges all equipment, in both runs, at the economy's price.

Carbon payments are kept apart: they are a transfer to the government, not a use of resources.
Money is in the CLEWS model's own unit (million USD in MUIOGO cases), quantities in the model's units.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import lcoe

RUN_INPUTS = "data.txt"      # MUIOGO writes a run's inputs here, in the folder that holds its csv folder
NEW_STEM = "CapitalInvestment"
BUILT_STEM = "NewCapacity"
EMISSION_STEM = "AnnualTechnologyEmission"
MAKES = ("OutputActivityRatio", "InputActivityRatio")    # what a supplier can make, and what it takes
_TINY = 1e-9


# --- reading one run ----------------------------------------------------------------------------------

def run_inputs_file(csv_dir: str) -> str:
    """The run's input file: beside the csv folder, or inside it."""
    for folder in (os.path.dirname(os.path.abspath(csv_dir)), csv_dir):
        path = os.path.join(folder, RUN_INPUTS)
        if os.path.isfile(path):
            return path
    raise FileNotFoundError(
        f"clews costs: no {RUN_INPUTS} for {csv_dir}. It holds the run's demands and the equipment that "
        "existed before the run; MUIOGO keeps it in the run's folder, beside its csv folder. Point the link "
        "at the csv folder inside the run's folder.")


def read_inputs(path: str, names: set | None, optional: set = frozenset()) -> dict:
    """{parameter: (default, {(region, row[, year]): value})} for the named parameters, or for all (None); a table kept for
    each supplier (running cost by mode) gives {(region, supplier, row, year): value}; one value for a region, such
    as the DiscountRate, gives {(region,): value}. ``optional`` ones that the file does not have come back empty."""
    out, name, region, head, plain = {}, None, None, None, False
    everything, names = names is None, set(names or ()) | set(optional)
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("param "):
                words = line.replace(":=", " ").replace(":", " ").split()
                name, region, head = (words[1] if everything or words[1] in names else None), None, None
                plain = line.rstrip().endswith(":=")                # no line with columns follows
                if name:
                    out[name] = (float(words[words.index("default") + 1]) if "default" in words else 0.0, {})
                continue
            if name is None:
                continue
            words = line.replace(":=", " ").rstrip(": \n").split()
            if not words:
                continue
            if words[0].startswith(";"):
                name = None
            elif words[0].startswith("["):
                region, head = [w for w in "".join(words).strip("[]:").split(",") if w != "*"], None
            elif plain and region is None:
                out[name][1][(words[0],)] = float(words[1])
            elif head is None:
                head = words
            else:
                values = out[name][1]
                for column, v in zip(head, words[1:]):
                    if region is None:           # region x row
                        values[(words[0], column)] = float(v)
                    else:                        # row x year, one block per region
                        values[(*region, words[0], int(column))] = float(v)
    missing = names - set(out)
    if missing - set(optional):
        raise ValueError(f"clews costs: {path} has no {sorted(missing - set(optional))}")
    out.update({n: (0.0, {}) for n in missing})
    return out


@dataclass
class Run:
    """One solved CLEWS run as year x supplier x good tables, on lists shared by both runs."""
    made: np.ndarray
    used: np.ndarray
    own: np.ndarray             # year x supplier: own yearly cost
    build: np.ndarray           # year x supplier: the part of ``own`` that pays for its equipment
    tax: np.ndarray             # year x supplier: carbon payments
    price: np.ndarray           # year x supplier: what the equipment in use would cost to buy
    clews_total: np.ndarray     # year: all costs at CLEWS's own interest rate
    new: np.ndarray             # year x supplier: spending on new equipment in the year it is bought
    paid: np.ndarray            # year x supplier: the part of ``own`` that incentives pay
    demand: np.ndarray          # year x good: what final users take


def yearly_payment(rate, life):
    """What a dollar of equipment costs each year of its life in CLEWS: equal payments, the first one at once."""
    return (1 - 1 / (1 + rate)) / (1 - (1 + rate) ** -life) if rate > 1e-9 else 1 / life


def rate_for(payment, life) -> float:
    """The interest rate at which CLEWS charges this ``payment`` a year for a dollar of equipment. Equipment that
    lasts a year is paid at once: no rate changes what it costs, so ``life`` must be longer."""
    low, high = 0.0, 1.0
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if yearly_payment(middle, life) < payment else (low, middle)
    return (low + high) / 2


def _series(csv_dir, stem, keys):
    d = lcoe._read_long(csv_dir, stem)
    return d.groupby(keys)["v"].sum()


def _largest(ratios) -> dict:
    """{(supplier, good): the largest ratio in any mode and year}."""
    out = {}
    for (_, t, f, *_), v in ratios.items():
        if v > out.get((t, f), 0.0):
            out[(t, f)] = v
    return out


def _run_tables(csv_dir: str, old_prices=None) -> dict:
    """One run's flows, costs and demands. ``old_prices``: the base run's inputs. Equipment from before the run was
    bought once, so it is worth the same in both runs, also when the policy run changes the price of new equipment."""
    d = read_inputs(run_inputs_file(csv_dir),
                    {"ResidualCapacity", "CapitalCost", "OperationalLife", "SpecifiedAnnualDemand",
                     "AccumulatedAnnualDemand"},
                    {"DiscountRateIdv", "DiscountRate", "EmissionsPenalty", "FixedCost", "VariableCost", *MAKES})
    regions = {k[0] for n in ("SpecifiedAnnualDemand", "AccumulatedAnnualDemand") for k in d[n][1]}
    if len(regions) > 1:
        raise ValueError(f"clews costs: {csv_dir} has several regions {sorted(regions)}; costs can be "
                         "followed in a case with one region")
    demand = {}
    for n in ("SpecifiedAnnualDemand", "AccumulatedAnnualDemand"):
        for (_, f, y), v in d[n][1].items():
            demand[(f, y)] = demand.get((f, y), 0.0) + v
    # equipment from before the run, spread over its life the way MUIOGO spreads new investment
    # (equal yearly payments made in advance)
    cost0, cost = d["CapitalCost"]
    life0, life = d["OperationalLife"]
    idv0, idv = d["DiscountRateIdv"]
    base0, base_rate = d["DiscountRate"]

    def terms(r, t):
        return (idv.get((r, t), idv0) or next(iter(base_rate.values()), base0), life.get((r, t), life0) or 1.0)
    region = next(iter(regions), "RE1")
    own = lcoe._load_costs(csv_dir).groupby(["t", "y"])["cost"].sum().to_dict()
    build = _series(csv_dir, lcoe.COST_STEMS[0], ["t", "y"]).to_dict()
    for (r, t, y), capacity in d["ResidualCapacity"][1].items():
        value = capacity * (old_prices or {}).get(("CapitalCost", r, t, y), cost.get((r, t, y), cost0))
        if value:
            yearly = yearly_payment(*terms(r, t))
            own[(t, y)] = own.get((t, y), 0.0) + value * yearly
            build[(t, y)] = build.get((t, y), 0.0) + value * yearly
    tax = {}
    penalty = {k[1:]: v for k, v in d["EmissionsPenalty"][1].items() if v}
    if penalty:
        e = lcoe._read_long(csv_dir, EMISSION_STEM)
        for t, s, y, v in e[["t", "e", "y", "v"]].itertuples(index=False):
            if (s, int(y)) in penalty:
                tax[(t, int(y))] = tax.get((t, int(y)), 0.0) + v * penalty[(s, int(y))]
    price = (lcoe._read_long(csv_dir, lcoe.PRICE_STEM) if lcoe._find(csv_dir, lcoe.PRICE_STEM) else None)
    return {"made": _series(csv_dir, lcoe.PROD_STEM, ["t", "f", "y"]),
            "used": _series(csv_dir, lcoe.USE_STEM, ["t", "f", "y"]),
            "own": own, "build": build, "tax": tax, "demand": demand, "price": price,
            "terms": {t: terms(region, t) for t in {k[0] for k, v in build.items() if v} | {k[1] for k, v in cost.items() if v}},
            "can": [_largest(d[n][1]) for n in MAKES],
            "new": _series(csv_dir, NEW_STEM, ["t", "y"]).to_dict() if lcoe._find(csv_dir, NEW_STEM) else {},
            "built": _series(csv_dir, BUILT_STEM, ["t", "y"]).to_dict() if lcoe._find(csv_dir, BUILT_STEM) else None,
            "assumed": {(n, *k): v for n in ("CapitalCost", "FixedCost", "VariableCost") for k, v in d[n][1].items()}}


def _incentives(base: dict, policy: dict, starts, years, techs) -> tuple:
    """What the policy run's new equipment would have cost more at the base run's prices, for the suppliers whose
    codes start with ``starts``: (for all equipment in use, for what is bought in the year), year x supplier."""
    in_use, bought = np.zeros((len(years), len(techs))), np.zeros((len(years), len(techs)))
    prices = [{k[2:]: v for k, v in t["assumed"].items() if k[0] == "CapitalCost"} for t in (base, policy)]
    less = {k: prices[0].get(k, 0.0) - v for k, v in prices[1].items()} | {k: v for k, v in prices[0].items() if k not in prices[1]}
    named = [t for t in techs if starts and t.startswith(tuple(starts)) and any(less.get((t, y)) for y in years)]
    if named and policy["built"] is None:
        raise ValueError(f"clews costs: the policy run has no {BUILT_STEM}.csv, needed to follow incentives; solve it "
                         "again in MUIOGO")
    for t in named:
        i, life = techs.index(t), policy["terms"].get(t, (0, 1))[1]
        for k, y in enumerate(years):
            money = less.get((t, y), 0.0) * policy["built"].get((t, y), 0.0)
            bought[k, i] = money
            in_use[[j for j, z in enumerate(years) if y <= z < y + life], i] += money
    return in_use, bought


def _load(dirs, not_money=(), is_power=None, finance=None, incentives=()):
    """Both runs on one shared list of years, suppliers and goods, and one value per good."""
    first = _run_tables(dirs[0])
    tabs = [first, _run_tables(dirs[1], first["assumed"])]
    for t in tabs:
        for kind in ("own", "build", "new"):
            t[kind] = {k: v for k, v in t[kind].items() if not k[0].startswith(tuple(not_money))}
    years = sorted(set.intersection(*({int(y) for y in t["made"].index.get_level_values("y")} for t in tabs)))
    if not years:
        raise ValueError(f"clews costs: the two runs share no year: {dirs}")
    goods, techs = set(), set()
    for t in tabs:
        for k in ("made", "used"):
            goods |= set(t[k].index.get_level_values("f"))
            techs |= set(t[k].index.get_level_values("t"))
        goods |= {f for (f, _), v in t["demand"].items() if v}
        techs |= {k[0] for k in t["own"]}
    goods, techs = sorted(goods), sorted(techs)
    yi, fi, ti = ({k: i for i, k in enumerate(x)} for x in (years, goods, techs))

    def cube(s):
        a = np.zeros((len(years), len(techs), len(goods)))
        for (t, f, y), v in s.items():
            if int(y) in yi:
                a[yi[int(y)], ti[t], fi[f]] += v
        return a

    def table(d, index):
        a = np.zeros((len(years), len(index)))
        for (k, y), v in d.items():
            if int(y) in yi and k in index:
                a[yi[int(y)], index[k]] += v
        return a

    runs = []
    in_use, bought = _incentives(*tabs, incentives, years, techs)
    for side, t in enumerate(tabs):
        own, build, terms = table(t["own"], ti), table(t["build"], ti), t["terms"]
        yearly = np.array([yearly_payment(*terms[k]) if k in terms else 1.0 for k in techs])
        clews_total, price = own.sum(1), build / yearly
        if finance:
            asked = np.column_stack([finance(years, terms[k][1], bool(is_power(k))) if k in terms else np.ones(len(years))
                                     for k in techs])
            own, build = own + price * asked - build, price * asked
        # an incentive makes a plant cheaper for its builder, not for the country: count the full price
        paid, extra = (in_use * (asked if finance else yearly), bought) if side else (np.zeros_like(own), 0.0)
        own, build, price = own + paid, build + paid, price + (in_use if side else 0.0)
        runs.append(Run(made=cube(t["made"]), used=cube(t["used"]), own=own, build=build, tax=table(t["tax"], ti),
                        demand=table(t["demand"], fi), price=price, clews_total=clews_total,
                        new=table(t["new"], ti) + extra, paid=paid))
    value = np.zeros(len(goods))
    prices = [t["price"] for t in tabs if t["price"] is not None]
    if len(prices) == len(tabs):
        p = pd.concat(prices)
        value = p[p["v"] > _TINY].groupby("f")["v"].median().reindex(goods).fillna(0.0).to_numpy()
    a, b = (t["assumed"] for t in tabs)
    assumed = sorted({k[2] for k in set(a) | set(b) if k[-1] in yi
                      and not (k[0] == "CapitalCost" and incentives and k[2].startswith(tuple(incentives))) and abs(a.get(k, 0.0) - b.get(k, 0.0))
                      > 1e-6 * max(abs(a.get(k, 0.0)), abs(b.get(k, 0.0)), _TINY)})
    can = []
    for kind in range(len(MAKES)):
        can.append(np.zeros((len(techs), len(goods))))
        for t in tabs:
            for (tech, good), v in t["can"][kind].items():
                if tech in ti and good in fi:
                    can[kind][ti[tech], fi[good]] = max(can[kind][ti[tech], fi[good]], v)
    return runs, years, techs, goods, value, assumed, {**tabs[1]["terms"], **tabs[0]["terms"]}, can


# --- following the costs --------------------------------------------------------------------------------

def _follow(run: Run, mix, takes, value, charges: list):
    """For each table in ``charges`` (year x supplier), the amount per unit of every good, by year, plus
    what serves nothing, in total and (for the first table) by supplier. ``mix``: the goods a supplier makes over
    all years and both runs."""
    ny, nt, nf = run.made.shape
    out = [np.zeros((ny, nf)) for _ in charges]
    lost, by_supplier = [np.zeros(ny) for _ in charges], np.zeros((ny, nt))
    for k in range(ny):
        used, store = run.used[k].copy(), np.zeros((nt, nf))
        store[takes] = used[takes]                     # a store: not a user, a cost of what it takes
        used[takes] = 0.0
        wanted = used.sum(0) + run.demand[k]
        live = wanted > _TINY
        useful = run.made[k] * live
        share = useful * value
        total = share.sum(1)
        share = np.where(total[:, None] > _TINY, share, useful)
        idle = share.sum(1) <= _TINY
        share[idle] = mix[idle] * live
        share[takes] = store[takes] * live
        total = share.sum(1, keepdims=True)
        share = np.divide(share, total, out=np.zeros_like(share), where=total > _TINY)
        per = np.divide(1.0, wanted, out=np.zeros(nf), where=live)
        solve = np.linalg.inv(np.eye(nf) - (share.T @ used) * per[:, None])
        for i, charge in enumerate(charges):
            out[i][k] = solve @ (per * (share.T @ charge[k]))
            lost[i][k] = charge[k].sum() - out[i][k] @ run.demand[k]
        by_supplier[k] = (charges[0][k] + used @ out[0][k]) * (total[:, 0] <= _TINY)
    return out, lost, by_supplier


@dataclass
class CostChange:
    """Policy run against base run, by year (rows) and final use (columns). Money is per year."""
    change: pd.DataFrame        # extra cost of serving the base run's demand for each use
    base: pd.DataFrame          # the base run's cost of each use
    demand: pd.DataFrame        # the base run's demand, in the use's own unit
    electricity: pd.DataFrame   # electricity from the power plants inside each use, base run (energy unit)
    power: pd.DataFrame         # the part of ``change`` that is spending on power plants and lines
    power_total: pd.Series      # change in all spending on power plants and lines, idle ones included
    power_new: pd.Series        # the part of ``power_total`` that pays for the plants and lines; the rest runs them
    work: pd.DataFrame          # the same for each entry of ``supplier_map`` (power plants left out)
    carbon: pd.DataFrame        # change in carbon payments inside each use (not part of ``change``)
    carbon_left: pd.Series      # change in carbon payments by suppliers that serve no use
    carbon_total: pd.Series     # change in all carbon payments, as CLEWS counts them
    paid: pd.DataFrame          # what incentives pay inside each use (part of ``change``, which is the full cost)
    left_over: pd.Series        # change in cost that serves no use
    left_with: pd.DataFrame     # the same by supplier: those that make nothing anybody uses
    more_served: pd.Series      # cost of serving more (or less) than the base run's demand
    total: pd.Series            # change in total cost, equipment charged as asked for
    clews_total: pd.Series      # the same as CLEWS reports it, at its own interest rate
    power_plants: pd.Series     # base run: what all power plants and lines cost a year (running them apart)
    power_built: pd.Series      # change in spending on new power plants and lines, in the year they are bought
    bought: pd.DataFrame        # the same for each supplier, power or not
    terms: pd.DataFrame         # for each supplier with equipment that costs money, built or not: CLEWS's ``rate``, its
                                # ``life`` in years, whether it is ``power``, its ``size`` (cost to buy, all years)
    suppliers: pd.DataFrame     # change in each supplier's own cost
    supplier_costs: pd.DataFrame    # each supplier's own cost in the base run
    equipment: pd.DataFrame     # the part of ``suppliers`` that pays for equipment; the rest runs it
    not_electricity: list       # suppliers of the power sector that neither make nor carry grid electricity
    reserve: list               # suppliers of the power sector that could make it, are paid for and never run
    rewards: list               # suppliers CLEWS pays for running (a cost below zero in some year)
    assumed: list               # suppliers whose cost per unit is not the same in the two runs' inputs

    def clews_rate(self) -> float:
        """The interest rate CLEWS charges equipment, on average."""
        return float((self.terms["rate"] * self.terms["size"]).sum() / max(self.terms["size"].sum(), _TINY))

    def gap(self) -> float:
        """The largest yearly amount the parts miss the total by. It must be zero, up to rounding."""
        parts = self.change.sum(axis=1) + self.left_over + self.more_served
        return float((parts - self.total).abs().max())


def compare(base_dir: str, policy_dir: str, *, is_power, grid=(), not_money=(), supplier_map=(),
            finance=None, incentives=()) -> CostChange:
    """Follow the costs of both runs. ``is_power(code)`` says whether a supplier belongs to the power
    sector; ``grid`` lists the goods the power plants feed (CountryConfig.busbar_electricity). Suppliers
    whose code starts with an entry of ``not_money`` count as free: their cost only steers the CLEWS
    solution (a reward for forest land, a penalty that keeps something out) and nobody pays it.
    ``supplier_map`` holds the starts of the codes of suppliers whose spending is wanted on its own.
    ``finance(years, life, power)`` gives what a dollar of equipment costs in each of these years; without it
    equipment is charged at CLEWS's own interest rate. ``incentives``: starts of the codes of suppliers that are cheaper to
    build in the policy run because somebody pays the builder; they are counted at the base run's price."""
    (base, policy), years, techs, goods, value, assumed, terms, can = _load((base_dir, policy_dir), not_money,
                                                                           is_power, finance, incentives)
    mix = np.zeros((len(techs), len(goods)))
    for run in (base, policy):
        wanted = run.used.sum(1) + run.demand
        useful = (run.made * (wanted[:, None, :] > _TINY)).sum(0)
        mix += useful * value if value.any() else useful
    plain = sum(run.made.sum(0) for run in (base, policy))
    mix = np.where(mix.sum(1, keepdims=True) > _TINY, mix, plain)
    # a supplier that never runs (a plant kept in reserve) is a cost of what it can make, or else of what it takes
    for able in can:
        able = np.where((able * value).sum(1, keepdims=True) > _TINY, able * value, able)
        mix = np.where(mix.sum(1, keepdims=True) > _TINY, mix, able)
    takes = np.array([sum(r.used[:, i].sum() for r in (base, policy)) > _TINY and plain[i].sum() <= _TINY
                      for i in range(len(techs))])
    power = np.array([bool(is_power(t)) for t in techs])
    on_grid = np.isin(goods, lcoe.supply_codes(grid))
    starts = sorted(supplier_map, key=len)                     # the longest matching start wins
    owner = [max((k for k in starts if t.startswith(k)), key=len, default=None) for t in techs]
    work = {k: np.array([o == k for o in owner]) & ~power for k in starts}
    result = []
    for run in (base, policy):
        # electricity that enters the grid: made by suppliers that take none from it
        plants = run.used[:, :, on_grid].sum(2) <= _TINY
        enters = run.made[:, :, on_grid].sum(2) * plants
        result.append(_follow(run, mix, takes, value, [run.own, run.own * power, run.tax, enters, run.build * power]
                              + [run.own * w for w in work.values()] + [run.paid]))
    (b, b_lost, b_who), (p, p_lost, p_who) = result
    size = dict(zip(techs, base.price.sum(0) + policy.price.sum(0)))
    uses = [f for i, f in enumerate(goods) if max(base.demand[:, i].max(), policy.demand[:, i].max()) > _TINY]
    pick = [goods.index(f) for f in uses]

    def table(a):
        return pd.DataFrame(a[:, pick], index=years, columns=uses)

    def line(a):
        return pd.Series(a, index=years)

    def spending(i, mine, kind="own"):
        """Change in all spending on these suppliers, without what serves more (or less) demand."""
        moved = getattr(policy, kind) - getattr(base, kind)
        return line((moved * mine).sum(1) - (p[i] * (policy.demand - base.demand)).sum(1))

    more = (p[0] * (policy.demand - base.demand)).sum(1)
    left = p_lost[0] - b_lost[0]
    return CostChange(
        change=table((p[0] - b[0]) * base.demand), base=table(b[0] * base.demand), demand=table(base.demand),
        electricity=table(b[3] * base.demand), power=table((p[1] - b[1]) * base.demand),
        power_total=spending(1, power), power_new=spending(4, power, "build"),
        work=pd.DataFrame({k: spending(5 + i, w) for i, (k, w) in enumerate(work.items())}, index=years),
        carbon=table((p[2] - b[2]) * base.demand), carbon_left=line(p_lost[2] - b_lost[2]), paid=table(p[-1] * base.demand),
        carbon_total=line(policy.tax.sum(1) - base.tax.sum(1)), left_over=line(left), more_served=line(more),
        total=line(policy.own.sum(1) - base.own.sum(1)), clews_total=line(policy.clews_total - base.clews_total),
        power_plants=line((base.build * power).sum(1)), power_built=line(((policy.new - base.new) * power).sum(1)),
        bought=pd.DataFrame(policy.new - base.new, index=years, columns=techs),
        terms=pd.DataFrame([(*terms[t], bool(is_power(t)), size.get(t, 0.0)) for t in sorted(terms)],
                           index=sorted(terms), columns=["rate", "life", "power", "size"]),
        suppliers=pd.DataFrame(policy.own - base.own, index=years, columns=techs),
        supplier_costs=pd.DataFrame(base.own, index=years, columns=techs),
        equipment=pd.DataFrame(policy.build - base.build, index=years, columns=techs),
        not_electricity=[t for i, t in enumerate(techs) if power[i] and on_grid.any() and not can[0][i, on_grid].any()
                         and sum(float((r.made[:, i] + r.used[:, i])[:, on_grid].sum()) for r in (base, policy)) <= _TINY],
        reserve=[t for i, t in enumerate(techs) if power[i] and can[0][i, on_grid].any()
                 and sum(float(r.made[:, i].sum()) for r in (base, policy)) <= _TINY < float(policy.own[:, i].sum())],
        rewards=[t for i, t in enumerate(techs) if min(base.own[:, i].min(), policy.own[:, i].min()) < -_TINY],
        left_with=pd.DataFrame(p_who - b_who, index=years, columns=techs), assumed=assumed)
