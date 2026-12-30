"""What a CLEWS case must have before the link uses it.

Every country's CLEWS model has its own codes and its own detail. The link asks for the parts the connections
stand on, the same way it asks the OG model for an electricity industry and an electricity good:

  must have       the link stops, and lists everything that is missing at once: the result files and inputs that
                  hold costs, flows and demand; a power sector; the electricity it feeds into the grid; a final
                  use the country's settings name
  may lack        the connection that needs it is left out, and says so: a carbon price, air pollution, a
                  discount rate
  looks odd       a ``[check]`` line for a person to read: a setting that names something this case does not
                  have, a supplier outside the power sector that feeds the grid

``look(country)`` reads the two runs and solves nothing. ``python -m oglink check`` prints it for a modeller.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace

from . import clews_costs, lcoe
from .fixes import fix, nearest, note, setting, solve_again, split

FLOWS = (lcoe.PROD_STEM, lcoe.USE_STEM)
INPUTS = ("ResidualCapacity", "CapitalCost", "OperationalLife", "SpecifiedAnnualDemand", "AccumulatedAnnualDemand")
MAY_LACK = ("EmissionsPenalty", "DiscountRate", "DiscountRateIdv", "CapitalCostStorage")
SMALL = 0.01                    # a part of the electricity too small to mention


@dataclass
class Parts:
    missing: list = field(default_factory=list)     # the link cannot run
    checks: list = field(default_factory=list)      # a person should look
    leaves_out: dict = field(default_factory=dict)  # {connection: why it cannot be used}

    def require(self):
        if self.missing:
            raise ValueError("this CLEWS case lacks what the link needs:\n  - " + "\n  - ".join(self.missing))
        return self


def _some(codes, n=8) -> str:
    codes = sorted(codes)
    return ", ".join(codes[:n]) + (f" and {len(codes) - n} more" if len(codes) > n else "")


def _read(csv_dir, side, parts):
    """One run's flows, final uses, carbon prices, reported emissions and rates; None when files are missing."""
    lost = [f"{s}.csv" for s in (*FLOWS, *lcoe.COST_STEMS) if lcoe._find(csv_dir, s) is None]
    if lost:
        parts.missing.append(fix(f"the {side} run has no {', '.join(lost)} ({csv_dir})", solve_again(csv_dir)))
    try:
        inputs = clews_costs.read_inputs(clews_costs.run_inputs_file(csv_dir), set(INPUTS), set(MAY_LACK))
    except (FileNotFoundError, ValueError) as e:
        parts.missing.append(fix(f"the {side} run: {e}", solve_again(csv_dir)))
        return None
    if lost:
        return None
    makers, uses = lcoe._flows(csv_dir)
    demand = {k[1] for n in ("SpecifiedAnnualDemand", "AccumulatedAnnualDemand")
              for k, v in inputs[n][1].items() if v}
    if not demand:
        parts.missing.append(fix(f"the {side} run has no demand for any final use", "enter Specified or Accumulated "
                                 "Annual Demand in MUIOGO, then " + solve_again(csv_dir)))
    stores = {k[1] for k, v in inputs["CapitalCostStorage"][1].items() if v}
    if stores or inputs["CapitalCostStorage"][0]:
        parts.missing.append(fix(f"the {side} run has storage with a cost of its own ({_some(stores) or 'all'}), which the "
                                 "link does not read", "in MUIOGO move Capital Cost Storage into the Capital Cost of the "
                                 "technology that fills the storage, and " + solve_again(csv_dir)))
    emitted = None
    if lcoe._find(csv_dir, clews_costs.EMISSION_STEM):
        emitted = set(lcoe._read_long(csv_dir, clews_costs.EMISSION_STEM)["e"].astype(str))
    rate = {n: inputs[n][0] or any(inputs[n][1].values()) for n in ("DiscountRate", "DiscountRateIdv")}
    return {"dir": csv_dir, "makers": makers, "uses": uses, "demand": demand, "emitted": emitted, "rate": rate,
            "priced": {k[1] for k, v in inputs["EmissionsPenalty"][1].items() if v},
            "old": any(inputs["ResidualCapacity"][1].values()),
            "suppliers": {t for m in makers.values() for t in m} | set(uses),
            "values": lcoe._find(csv_dir, lcoe.PRICE_STEM) is not None}


def _grid_here(c, run) -> list:
    """The electricity most power plants feed: the goods that at least half as many power suppliers make as make the
    most common one. Empty when that list does not cover what homes take from a grid."""
    if not c.power_prefix:
        return []
    count = {f: sum(c.is_power(t) for t in m) for f, m in run["makers"].items()}
    most = max(count.values(), default=0)
    grid = sorted(f for f, n in count.items() if n and n >= most / 2)
    return grid if most > 1 and _covers(c, run, grid) else []


def _covers(c, run, grid) -> bool:
    """Whether this list would pass: each use of homes comes from it or from plants of its own, and one does."""
    part = _not_from(c, run, grid).values()
    return not part or (min(part) <= SMALL and all(x <= SMALL or x > 1 - SMALL for x in part))


def _not_from(c, run, grid) -> dict:
    """{final use named electricity in homes: the part of it that does not come from this grid}."""
    return {u: sum(v for v, _ in lcoe.unlisted_supply(run["dir"], grid, u).values()) for u in _home_uses(c, run)}


def _home_uses(c, run) -> list:
    from .connections import HOME_ELECTRICITY
    named = {u: max((k for k in c.use_map if u.startswith(k)), key=len, default=None) for u in run["demand"]}
    return sorted(u for u, k in named.items() if k and c.use_map[k] == HOME_ELECTRICITY and u in run["makers"])


def with_its_grid(country, csv_dir):
    """The country with the grid of this CLEWS case. Versions of one country's model can name the grid's electricity differently (one
    code, or one per island). When the settings name none that this run makes and the run leaves no doubt, the link takes the run's
    own and says so. In doubt nothing changes, and ``look`` stops the run with what to write."""
    named = lcoe.supply_codes(country.busbar_electricity)
    if not named or not csv_dir or any(lcoe._find(csv_dir, s) is None for s in FLOWS):
        return country
    if set(named) & set(lcoe._flows(csv_dir)[0]):
        return country
    run = _read(csv_dir, "base", Parts())
    grid = _grid_here(country, run) if run else []
    if not grid:
        return country
    print(f"Electricity grid: this case has {', '.join(grid)}, not {', '.join(named)}; the link uses {'it' if len(grid) == 1 else 'them'}")
    return replace(country, busbar_electricity=tuple(grid))


def _name_the_grid(c, run) -> str:
    grid = _grid_here(c, run)
    if grid:
        return setting(c, busbar_electricity=grid)
    fed = {f: sum(q for t, q in m.items() if c.power_prefix and c.is_power(t)) for f, m in run["makers"].items()}
    most = sorted((f for f in fed if fed[f] > 0), key=fed.get, reverse=True)[:5]
    return ("set busbar_electricity to the electricity the power plants feed, one code per grid"
            + (f". They feed: {', '.join(most)}" if most else ""))


def _add_to_the_grid(c, run, outside) -> str:
    """The setting that covers what the present list leaves out, tried before it is offered."""
    grid = lcoe.supply_codes(c.busbar_electricity)
    more = {i for _, inputs in outside.values() for i in inputs if any(c.is_power(t) for t in run["makers"].get(i, {}))}
    for wider in ([*grid, *sorted(more - set(grid))], _grid_here(c, run)):
        if wider and set(wider) != set(grid) and _covers(c, run, wider):
            return setting(c, busbar_electricity=wider)
    return (f"add to busbar_electricity the electricity that {_some(outside)} takes in, or the good it feeds if it "
            "makes electricity itself")


def _name_the_power_sector(c, run) -> str:
    """The common start of the codes of what feeds the grid."""
    feeds = [t for g in lcoe.supply_codes(c.busbar_electricity) for t in run["makers"].get(g, {})]
    start = os.path.commonprefix(feeds)
    return (setting(c, power_prefix=start) if len(start) > 2 else
            "set power_prefix to the start of the codes of the power plants and lines")


def _power_sector(c, run, side, parts):
    """The power sector and the electricity it feeds into the grid."""
    makers, grid = run["makers"], lcoe.supply_codes(c.busbar_electricity)
    if not c.power_prefix:
        parts.missing.append(fix("no power_prefix is set: how the codes of the power plants and lines start",
                                 _name_the_power_sector(c, run)))
    if not grid:
        parts.missing.append(fix("no busbar_electricity is set: the electricity the power plants feed",
                                 _name_the_grid(c, run)))
    if not c.power_prefix or not grid:
        return
    power = {t for t in run["suppliers"] if c.is_power(t)}
    absent = [g for g in grid if g not in makers]
    if absent:
        parts.missing.append(fix(f"busbar_electricity names {', '.join(absent)}, which nothing makes in the {side} "
                                 "run", _name_the_grid(c, run)))
    if not power:
        feeds = {t for g in grid for t in makers.get(g, {})}
        parts.missing.append(fix(f"no supplier in the {side} run has a code that starts with '{c.power_prefix}' "
                                 "(power_prefix), so there is no power sector"
                                 + (f". The grid is fed by: {_some(feeds)}" if feeds else ""),
                                 _name_the_power_sector(c, run)))
    if absent or not power:
        return
    others = {t: q for g in grid for t, q in makers[g].items() if t not in power}
    total = sum(sum(makers[g].values()) for g in grid)
    part = sum(others.values()) / total
    if part > 1 - SMALL:
        parts.missing.append(fix(f"the power sector ('{c.power_prefix}') feeds nothing into the grid in the {side} "
                                 f"run; these do: {_some(others)}", _name_the_power_sector(c, run)))
    elif part > SMALL:
        parts.checks.append(fix(f"{100 * part:.0f}% of the grid's electricity in the {side} run comes from suppliers "
                                f"without a power code: {_some(others)}. The link does not count their spending as "
                                "the electricity industry's", f"right for bought electricity; if they are power "
                                f"plants, start their codes with '{c.power_prefix}' in CLEWS"))


def _homes(c, run, side, parts):
    """Homes' electricity comes from the grid the country names, or from plants of their own."""
    grid, homes = lcoe.supply_codes(c.busbar_electricity), _home_uses(c, run)
    if not homes or not grid or any(g not in run["makers"] for g in grid):
        return
    outside = {u: lcoe.unlisted_supply(run["dir"], grid, u) for u in homes}
    part = {u: sum(v for v, _ in x.values()) for u, x in outside.items()}
    if min(part.values()) > 1 - SMALL:
        parts.missing.append(fix(f"none of the electricity in homes ({_some(homes)}) comes from {', '.join(grid)} "
                                 f"(busbar_electricity) in the {side} run", _name_the_grid(c, run)))
        return
    for u in homes:
        if SMALL < part[u] <= 1 - SMALL:
            parts.missing.append(fix(f"{100 * part[u]:.0f}% of {u} in the {side} run does not come from "
                                     f"{', '.join(grid)}. It comes from {_some(outside[u])}",
                                     _add_to_the_grid(c, run, outside[u])))


def look(country) -> Parts:
    """Compare the two runs with what the connections need."""
    parts = _look(country)
    for name in ("missing", "checks"):                       # the same thing in both runs is said once
        said = {}
        for text in getattr(parts, name):
            problem, solution = split(text)
            alike = re.sub(r"\d+", "#", problem.replace("the policy run", "the base run"))
            if "the policy run" in problem and alike in said:
                first, how = said[alike]
                said[alike] = (re.sub("^the base run has", "the base and the policy run have", first).replace("the base run", "the base and the policy run"),
                               how if how == solution else f"{how}. Do the same for the policy run")
            else:
                said[alike] = (problem, solution)
        setattr(parts, name, [fix(p, s) if s else p for p, s in said.values()])
    return parts


def _look(country) -> Parts:
    c, parts = country, Parts()
    dirs = [("base", c.scenario.base_dir), ("policy", c.scenario.reform_dir)]
    if dirs[0][1] == dirs[1][1]:
        dirs = dirs[:1]
    runs = {side: _read(d, side, parts) for side, d in dirs}
    for side, run in runs.items():
        if run:
            _power_sector(c, run, side, parts)
            _homes(c, run, side, parts)
    runs = [r for r in runs.values() if r]
    if len(runs) < len(dirs):
        return parts
    demand, suppliers = (set().union(*(r[k] for r in runs)) for k in ("demand", "suppliers"))
    if c.use_map and demand and not any(u.startswith(k) for u in demand for k in c.use_map):
        parts.missing.append(fix(f"use_map names none of this case's final uses. They are: {_some(demand, 40)}",
                                 "name each one's industry. " + setting(c, use_map=dict.fromkeys(
                                     sorted(demand)[:2], "an industry of the OG model"))))
    for name, starts, codes, effect in (
            ("use_map", c.use_map, demand, ""),
            ("supplier_map", c.supplier_map, suppliers, ", so their work counts as bought abroad"),
            ("home_fuels", c.home_fuels, demand, ", so their carbon is charged like that of firms"),
            ("not_money", c.not_money, suppliers, "")):
        unused = [k for k in starts if not any(x.startswith(k) for x in codes)]
        for k in unused:
            meant = nearest(k, codes)
            parts.checks.append(fix(f"{name} names {k}, which this case does not have{effect}",
                                    f"write {meant} in its place" if meant else
                                    f"take it out of {name} if this case has no such thing"))
    # what a case may lack
    if not any(r["priced"] for r in runs):
        parts.leaves_out["carbon price"] = fix("neither run has one", "to use one, enter Emissions Penalty in the CLEWS "
                                               "policy scenario and solve it again")
    for r, (side, _) in zip(runs, dirs):
        silent = r["priced"] - (r["emitted"] or set())
        if silent:
            parts.missing.append(fix(f"the {side} run has a carbon price on {_some(silent)}, but its results report "
                                     f"no such emissions ({clews_costs.EMISSION_STEM}.csv)", "enter the Emission Activity "
                                     "Ratio of what emits it, or take the price out, and " + solve_again(r["dir"])))
    if not all(c.health_emission in (r["emitted"] or ()) for r in runs):
        gases = set().union(*(r["emitted"] or set() for r in runs))
        parts.leaves_out["cleaner air"] = fix(f"the runs do not report air pollution ({c.health_emission})", "enter its Emission "
                                              "Activity Ratio in CLEWS, or set health_emission to the code this case "
                                              f"uses (it reports: {_some(gases) or 'nothing'})")
    if not runs[0]["rate"]["DiscountRate"]:
        parts.leaves_out["interest rate"] = fix("the base run has no discount rate", "enter Discount Rate in CLEWS and "
                                                + solve_again(runs[0]["dir"]))
    if any(r["old"] and not any(r["rate"].values()) for r in runs):
        parts.checks.append(fix("the runs have equipment from before the first year but no discount rate; the link "
                                "spreads its cost over its life without interest", "enter Discount Rate in CLEWS and "
                                "solve both runs again"))
    several = {t for r in runs for t in r["suppliers"] if sum(t in m for m in r["makers"].values()) > 1}
    if several and not all(r["values"] for r in runs):
        bare = next(r["dir"] for r in runs if not r["values"])
        parts.checks.append(fix(f"the runs have no {lcoe.PRICE_STEM}.csv; suppliers that make several goods split "
                                f"their cost by quantity instead of value: {_some(several)}", solve_again(bare)))
    return parts


def report(parts: Parts) -> None:
    """Which connections these runs allow, and what a person should look at."""
    for name in ("costs of each use", "power plants and fuel", "capital or workers", "cleaner air", "carbon price",
                 "demand", "interest rate"):
        why = parts.leaves_out.get(name)
        print(f"  {name:24}" + (f"left out: {why}" if why else "yes"))
    for text in parts.checks:
        note(text)
