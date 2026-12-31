"""Levelized Cost of Electricity (LCOE) price signal from a MUIOGO/OSeMOSYS CLEWS export.

A smooth, dense electricity-price index for when no curated 'Cost of electricity' workbook ships.
Only the reform/base RATIO enters OG-Core; the level is an index in the model's money units.

Per year:
    LCOE = (generation techs' own annualized cost (Inv + FixedO&M + VarO&M)
            + every input they use, valued at the model's own price for that commodity)
           / busbar electricity generation (pre-T&D).

The input prices are MUIOGO's yearly commodity prices (CommodityMarginalPrice.csv, the marginal
cost of each commodity from the solve's balance-row shadow prices). Valuing inputs at the model's
prices instead of tracing supplier costs back through the system keeps the method general:
  * any input counts at its real cost, whatever unit a country uses for it -- coal or gas in PJ,
    biomass in tonnes, cooling water that is costly to supply;
  * a cost-free input (surplus water, an accounting flow, a by-product) is priced at zero, so how
    equally cheap solutions happen to split it cannot move the price. The earlier tracing method
    split supplier costs by quantity shares and leaked land and water accounting into electricity:
    on the Philippines GOLD case two solves with the same total cost gave 14.7 and 10.9.

  * CHP / co-generation: a gen tech's own and input cost is split by electricity's share of its
    USEFUL output; a dumped byproduct (no consumers) does not dilute (elec_frac == 1).
  * Per-run discovery: generation techs are discovered independently for each scenario dir, so a
    reform's new technologies (e.g. PEP's nuclear plant) are captured, never inherited.
  * Regions: each region's plant inputs are valued at that region's prices.
  * Spikes: a shadow price can jump in a year where a constraint binds. input_price_spikes() reports
    years where that moves the electricity price; it is a flag for review, not a correction.

Reads (raw long CSVs): ProductionByTechnologyByMode, UseByTechnologyByMode (t, f, y, value),
AnnualizedInvestmentCost, AnnualFixedOperatingCost, AnnualVariableOperatingCost (t, y, value),
CommodityMarginalPrice (r, f, y, value).
"""
from __future__ import annotations

import glob
import os
import re

import pandas as pd

# Stem == value-column name for each CLEWS CSV the reconstruction reads.
COST_STEMS = ("AnnualizedInvestmentCost", "AnnualFixedOperatingCost", "AnnualVariableOperatingCost")
PROD_STEM = "ProductionByTechnologyByMode"
USE_STEM = "UseByTechnologyByMode"
PRICE_STEM = "CommodityMarginalPrice"
INPUT_STEMS = (PROD_STEM, USE_STEM, PRICE_STEM) + COST_STEMS

PRICE_MISSING_HELP = (
    "The levelized electricity price values the power plants' inputs at the model's own commodity "
    "prices, which MUIOGO writes as CommodityMarginalPrice.csv. Solve the case with a MUIOGO version "
    "that writes it, or regenerate the run's result files (no new solve needed).")


def _find(csv_dir: str, stem: str) -> str | None:
    """Path to the CLEWS CSV for ``stem``, tolerating region/year decoration (``RE1_<stem>_2050.csv``)
    the way the rest of the link's readers glob -- but WITHOUT matching a longer sibling that merely
    contains the stem (e.g. ``RateOfProductionByTechnologyByMode`` for ``ProductionByTechnologyByMode``,
    or ``RateOfUseByTechnologyByMode`` for ``UseByTechnologyByMode`` -- which would silently read the
    rate variable instead of the level). Returns None if absent. The anchored pattern allows only a
    leading ``<REGION>_`` and a trailing ``_<year>`` around the exact stem."""
    pat = re.compile(rf"^(?:[A-Za-z0-9]+_)?{re.escape(stem)}(?:_\d{{4}})?\.csv$")
    hits = sorted(h for h in glob.glob(os.path.join(csv_dir, f"*{stem}*.csv"))
                  if pat.match(os.path.basename(h)))
    return hits[0] if hits else None


def _require(csv_dir: str, stem: str) -> str:
    path = _find(csv_dir, stem)
    if path is None:
        raise FileNotFoundError(f"lcoe: no '{stem}(.csv)' in {csv_dir}")
    return path


def _load_costs(csv_dir: str) -> pd.DataFrame:
    """region x tech x year cost = Inv + FixedO&M + VarO&M (all annual $-flows on the same basis)."""
    frames = []
    for stem in COST_STEMS:
        df = pd.read_csv(_require(csv_dir, stem))
        keys = (["r"] if "r" in df.columns else []) + ["t", "y"]
        frames.append(df[keys + [stem]].rename(columns={stem: "cost"}))
    costs = pd.concat(frames, ignore_index=True)
    keys = (["r"] if "r" in costs.columns else []) + ["t", "y"]
    return costs.groupby(keys, as_index=False, dropna=False)["cost"].sum()


def _read_long(csv_dir: str, stem: str) -> pd.DataFrame:
    return pd.read_csv(_require(csv_dir, stem)).rename(columns={stem: "v"})


def has_inputs(csv_dir: str) -> bool:
    """Whether this scenario dir ships all CSVs the LCOE reconstruction reads (glob-resolved, so it
    agrees with the sibling readers and the preflight checklist rather than demanding exact names)."""
    return all(_find(csv_dir, s) is not None for s in INPUT_STEMS)


def supply_codes(busbar) -> list:
    """The electricity-supply commodities as a list: one code, or several (e.g. one per island grid)."""
    return [busbar] if isinstance(busbar, str) else list(busbar or ())


def has_busbar_producers(csv_dir: str, busbar) -> bool:
    """Whether every ``busbar`` code actually appears as a produced commodity in this scenario's
    production export -- a cheap pre-solve check that the configured codes identify a real generation
    fleet (a present-but-wrong code otherwise fails only after the multi-minute baseline solve)."""
    path, codes = _find(csv_dir, PROD_STEM), supply_codes(busbar)
    if path is None or not codes:
        return False
    try:
        return set(codes) <= set(pd.read_csv(path, usecols=["f"])["f"].unique())
    except (ValueError, KeyError):
        return False


# The part of household electricity that may come from outside the listed supply before the link stops.
UNLISTED_LIMIT = 0.01


def _flows(csv_dir: str):
    """Whole-run totals: {commodity: {supplier: made}} and {supplier: {commodity: used}}."""
    made = _read_long(csv_dir, PROD_STEM).groupby(["f", "t"])["v"].sum()
    used = _read_long(csv_dir, USE_STEM).groupby(["t", "f"])["v"].sum()
    makers, uses = {}, {}
    for (f, t), v in made[made > 0].items():
        makers.setdefault(f, {})[t] = float(v)
    for (t, f), v in used[used > 0].items():
        uses.setdefault(t, {})[f] = float(v)
    return makers, uses


def _where_suppliers_meet(makers: dict, uses: dict, start: str) -> list:
    """Up the chain from ``start``, the first commodities that several suppliers feed (a power grid does)."""
    seen, todo, meet = set(), [start], []
    while todo:
        c = todo.pop()
        if c in seen or c not in makers:
            continue
        seen.add(c)
        if len(makers[c]) > 1:
            meet.append(c)
        else:
            todo += uses.get(next(iter(makers[c])), {})
    return sorted(meet)


def unlisted_supply(csv_dir: str, busbar, household: str) -> dict:
    """The part of ``household`` electricity that does not come from the listed supply, as
    {supplier: (part, its inputs that are not listed electricity)}; {} when the list covers it all. Follows the run's own flows upstream from the household code. A
    supplier counts as passing electricity on only for as much as it took in, so a plant whose fuel
    or cooling water needed a little electricity is still a plant."""
    makers, uses = _flows(csv_dir)
    listed, memo = set(supply_codes(busbar)), {}

    def through(t, c, path):
        """(part of supplier t's output of c that is listed electricity, its electricity inputs)."""
        inputs = {i: v for i, v in uses.get(t, {}).items() if covered(i, path) >= 0.5}
        taken = sum(inputs.values())
        carried = sum(v * covered(i, path) for i, v in inputs.items())
        return carried / max(makers[c][t], taken), inputs

    def covered(c, path=()):
        """Part of commodity c that is listed electricity passed on."""
        if c in listed:
            return 1.0
        if c in memo:
            return memo[c]
        if c in path or c not in makers:
            return 0.0
        total = sum(makers[c].values())
        value = sum(q * through(t, c, path + (c,))[0] for t, q in makers[c].items()) / total
        if not path:
            memo[c] = value
        return value

    out = {}

    def walk(c, weight, path=()):
        total = sum(makers[c].values())
        for t, q in makers[c].items():
            _, inputs = through(t, c, path + (c,))
            w, taken = weight * q / total, sum(inputs.values())
            passed = taken / max(q, taken)
            if passed < 1:
                other = [i for i in uses.get(t, {}) if i not in inputs]
                out[t] = (out.get(t, (0.0,))[0] + w * (1 - passed), other)
            for i, v in inputs.items():
                if i not in listed and i not in path:
                    walk(i, w * passed * v / taken, path + (c,))

    if household in listed:
        return {}
    walk(household, 1.0)
    return {t: v for t, v in sorted(out.items(), key=lambda x: -x[1][0]) if v[0] > 1e-6}


def supply_problem(csv_dir: str, busbar, household: str | None = None) -> str | None:
    """What is wrong with the listed electricity supply for this run, in words a user can act on, or
    None. Without ``household`` only the names are checked."""
    codes = supply_codes(busbar)
    if not codes:
        return "no electricity supply is set: give busbar_electricity the commodity code(s) the power plants feed."
    makers, uses = _flows(csv_dir)
    missing = [c for c in codes if c not in makers]
    if household and household not in makers:
        return f"the household electricity code {household!r} (electricity_fuel) is not supplied in {csv_dir}."
    if missing:
        text = f"busbar_electricity names {missing}, which nothing supplies in {csv_dir}."
        if household:
            meet = _where_suppliers_meet(makers, uses, household)
            if meet:
                text += f" On the way to {household}, several suppliers meet at {meet}: check whether these are the ones."
        return text
    if household:
        outside = unlisted_supply(csv_dir, codes, household)
        part = sum(v for v, _ in outside.values())
        if part > UNLISTED_LIMIT:
            def says(t, v, other):
                source = sorted({m for i in other for m in _where_suppliers_meet(makers, uses, i) or [i]})
                return f"{t} ({v:.1%}" + (f", from {' and '.join(source[:4])})" if source else ")")
            names = "; ".join(says(t, *v) for t, v in list(outside.items())[:8])
            return (f"{part:.1%} of {household} does not come from busbar_electricity {codes} in {csv_dir}. "
                    f"It comes in through: {names}. If that source is electricity, add it to the list; if the "
                    "supplier makes electricity itself, add the commodity it feeds. Otherwise the price would "
                    "leave them out.")
    return None


def _lcoe_parts(csv_dir: str, busbar) -> pd.DataFrame:
    """Per-year pieces of the LCOE: plant ``own`` cost, ``inputs`` (their use at model prices),
    busbar ``gen``eration, ``lcoe``, and the ``top_input`` commodity by value. Indexed by int year,
    years with generation only.

    Several busbar codes are one supply: electricity that suppliers take from it to pass on (a link
    between grids, a store) is netted out of ``gen`` and carries no input cost; their own cost counts."""
    codes = supply_codes(busbar)
    if _find(csv_dir, PRICE_STEM) is None:
        raise FileNotFoundError(f"lcoe: no {PRICE_STEM}.csv in {csv_dir}. {PRICE_MISSING_HELP}")
    prod = _read_long(csv_dir, PROD_STEM)
    use = _read_long(csv_dir, USE_STEM)
    costs = _load_costs(csv_dir)
    price = _read_long(csv_dir, PRICE_STEM)

    # generation = producers of the busbar commodity (discovered per run)
    gen = set(prod.loc[prod.f.isin(codes), "t"].unique())
    if not gen:
        raise ValueError(f"lcoe_by_year: no producers of busbar {busbar!r} in {csv_dir}")

    # Keep allocation and prices regional. A regionless export is unambiguous
    # only when all files describe at most one region.
    frames = (prod, use, costs, price)
    regions = {str(r) for df in frames if "r" in df.columns
               for r in df["r"].dropna().unique()}
    for df in frames:
        if "r" not in df.columns or df["r"].isna().any():
            if len(regions) > 1:
                raise ValueError(
                    "lcoe: regionless rows cannot be matched to multiple regions")
            df["r"] = df.get("r", pd.Series(index=df.index, dtype=object)).fillna(
                next(iter(regions), ""))
        df["r"] = df["r"].astype(str)

    # CHP / co-gen: allocate using useful outputs in this region AND year.
    plant_keys = ["r", "t", "y"]
    consumed = use.groupby(["r", "f", "y"], as_index=False)["v"].sum()
    consumed = consumed.loc[consumed["v"] > 0, ["r", "f", "y"]].assign(consumed=True)
    gen_prod = prod[prod.t.isin(gen)].groupby(plant_keys + ["f"], as_index=False)["v"].sum()
    gen_prod = gen_prod.merge(consumed, on=["r", "f", "y"], how="left", validate="many_to_one")
    useful = gen_prod[gen_prod["f"].isin(codes) | gen_prod["consumed"].eq(True)]
    total = useful.groupby(plant_keys)["v"].sum()
    elec = useful[useful["f"].isin(codes)].groupby(plant_keys)["v"].sum()
    fraction = (elec.reindex(total.index, fill_value=0.0)
                .div(total.where(total > 0)).fillna(1.0)
                .rename("elec_frac").reset_index())

    own = costs[costs.t.isin(gen)].merge(
        fraction, on=plant_keys, how="left", validate="many_to_one")
    own["w"] = own["cost"] * own["elec_frac"].fillna(1.0)
    own_y = own.groupby("y")["w"].sum()

    passed_on = use[use.t.isin(gen) & use.f.isin(codes)].groupby("y")["v"].sum()
    inputs = use[use.t.isin(gen) & ~use.f.isin(codes)].merge(
        fraction, on=plant_keys, how="left", validate="many_to_one")
    keys = ["r", "f", "y"]
    p = price.groupby(keys, as_index=False)["v"].mean().rename(columns={"v": "p"})
    inputs = inputs.merge(p, on=keys, how="left")
    inputs["p"] = inputs["p"].fillna(0.0)                 # an unpriced input is free
    inputs["w"] = inputs["v"] * inputs["p"] * inputs["elec_frac"].fillna(1.0)
    input_y = inputs.groupby("y")["w"].sum()
    top = inputs.groupby(["y", "f"])["w"].sum().reset_index().sort_values("w").groupby("y").tail(1)
    top_y = dict(zip(top["y"], top["f"]))

    gen_out = prod[prod.f.isin(codes)].groupby("y")["v"].sum().sub(passed_on, fill_value=0.0)
    rows = {}
    for y, g in gen_out.items():
        if g > 0:
            o, i = float(own_y.get(y, 0.0)), float(input_y.get(y, 0.0))
            rows[int(y)] = {"own": o, "inputs": i, "gen": float(g), "lcoe": (o + i) / float(g),
                            "top_input": top_y.get(y)}
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()


def lcoe_by_year(csv_dir: str, busbar) -> dict:
    """LCOE index by int year for one scenario dir. ``busbar`` = the busbar electricity commodity, or
    a list of them (generation output, pre-T&D; e.g. one per island grid)."""
    parts = _lcoe_parts(csv_dir, busbar)
    return {int(y): float(v) for y, v in parts["lcoe"].items()}


def input_price_spikes(csv_dir: str, busbar, *, factor: float = 5.0,
                       min_share: float = 0.1) -> list:
    """Years where the plants' input cost per unit of electricity is more than ``factor`` times its
    median over the years AND is more than ``min_share`` of that year's price -- typically a
    shadow-price spike where a constraint binds in one year. Informational: it can be real scarcity,
    so the price is not changed; the caller reports it."""
    parts = _lcoe_parts(csv_dir, busbar)
    if parts.empty:
        return []
    per_unit = parts["inputs"] / parts["gen"]
    share = parts["inputs"] / (parts["own"] + parts["inputs"]).where(lambda x: x != 0)
    med = float(per_unit.median())
    flagged = []
    for y in parts.index:
        if not share.get(y, 0.0) > min_share:          # also skips NaN (no cost at all)
            continue
        if med > 0 and per_unit[y] > factor * med:
            flagged.append({"year": int(y), "times_usual": round(float(per_unit[y] / med), 1),
                            "share_of_price": round(float(share[y]), 3), "top_input": parts.at[y, "top_input"]})
        elif med == 0 and per_unit[y] > 0:
            flagged.append({"year": int(y), "times_usual": None,
                            "share_of_price": round(float(share[y]), 3), "top_input": parts.at[y, "top_input"]})
    return flagged


def lcoe_ratio(base_dir: str, reform_dir: str, busbar, **kw) -> pd.Series:
    """Reform/base LCOE ratio by int year over the years both scenarios share (0 base -> dropped).
    This is the object that enters OG (via signals.energy_price_ratio, kind='lcoe'); the absolute
    level is NOT exposed as a price. base_dir and reform_dir are discovered independently -> the
    reform's new nuclear/uranium chain is captured, never inherited from the baseline."""
    b = pd.Series(lcoe_by_year(base_dir, busbar, **kw))
    r = pd.Series(lcoe_by_year(reform_dir, busbar, **kw))
    years = sorted(set(b.index) & set(r.index))
    denom = b.loc[years].replace(0.0, pd.NA)
    return (r.loc[years] / denom).dropna().sort_index()


if __name__ == "__main__":
    import sys
    # usage: python -m oglink.lcoe <base_csv_dir> <reform_csv_dir> <busbar_commodity>[,<another>...]
    base_dir, reform_dir, busbar = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
    ratio = lcoe_ratio(base_dir, reform_dir, busbar)
    print(f"mean={ratio.mean():.4f} min={ratio.min():.4f}({int(ratio.idxmin())}) "
          f"max={ratio.max():.4f}({int(ratio.idxmax())})")
    print(" ".join(f"{y}:{ratio[y]:.3f}" for y in ratio.index))
