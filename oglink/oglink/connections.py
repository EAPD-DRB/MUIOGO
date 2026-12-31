"""The connections between the two models, all in money or in quantities both models agree on.

CLEWS to OG-Core, before the policy run is solved:
  service_costs     serving each final use costs more or less -> the industry behind it needs more or fewer
                    workers and machines for the same output (productivity Z)
  power_build       more power plants and lines, less fuel -> the electricity industry grows; a country that
                    buys the fuel abroad needs fewer exports to pay for it, one that digs its own needs less
                    mining (fixed_exports)
  power_capital     building plants or running them -> how much of the electricity industry's bill goes to
                    capital and how much to workers (gamma, gamma_g)
  who_pays          the part of the extra cost that the public budget pays -> lower tax on the goods that hold it, and
                    the same dollars taken where the scenario says
  carbon_payments   a carbon price set in CLEWS -> a tax on the goods that contain the carbon, and the same dollars
                    given where the scenario says
  (health           cleaner air -> channels.health)
OG-Core to CLEWS, after it:
  emit_demand          how much each industry and homes grow or shrink -> the demand for each final use
  emit_interest_rate   the change in the interest rate -> the CLEWS discount rate

The rule for the first three: a dollar that leaves CLEWS arrives in OG-Core. Amounts are divided by the size
of the industry or the spending they fall on, in dollars of the same year, so the result does not depend on
the units of either model. ``ctx.extras['money']`` records what was sent and where it went.

A country needs GDP in dollars (``gdp_musd``) and ``use_map``: which OG industry stands behind each CLEWS
final use. ``supplier_map`` names the OG industry that does the work of CLEWS suppliers other than power plants
(a coal mine, for example); the others count as bought abroad. After the last CLEWS year, the average of its
last five years holds.
"""
from __future__ import annotations

import numpy as np

from . import clews_costs, clews_parts
from .fixes import (
    REPORT,
    SOLVE_BASELINE_AGAIN,
    fix,
    match_runs,
    nearest,
    note,
    setting,
)

HOME_ELECTRICITY = "electricity in homes"     # use_map value: homes buy it as OG's electricity good
WHOLE_ECONOMY = "whole economy"               # use_map value: spread over all industries by size
NOT_MOVED = "not moved by the economy"         # use_map value: its demand stays as CLEWS has it; its cost falls on the whole economy
LAST_YEARS = 5
SAME_MONEY = 20                               # homes never pay 20 times what electricity costs, or a 20th of it
SAME_RATE = 0.005            # interest rates closer than this need no word
SAME_SECTOR = 2.0            # today's power sector may differ by this many times between the two models
MIN_WORKERS = 0.05                            # the least of an industry's income that goes to its workers

USE_MAP_HELP = (
    "Set 'use_map' for the country: for each CLEWS final use (or the start of its code), the OG industry "
    f"that provides it, a list of industries, '{HOME_ELECTRICITY}', '{WHOLE_ECONOMY}', or '{NOT_MOVED}' for a "
    "use that follows something else, such as land for a growing population.")


# --- which industry stands behind a use ---------------------------------------------------------------------

def _named(use_map, use):
    """What ``use_map`` says of a use: the longest matching start of its code wins; no match is the whole economy."""
    hits = [k for k in (use_map or {}) if use.startswith(k)]
    return use_map[max(hits, key=len)] if hits else WHOLE_ECONOMY


def industries_behind(use_map: dict, uses, industry_names, n_industries: int, name="use_map", kind="industries") -> dict:
    """{use: HOME_ELECTRICITY or a list of industry columns}. The longest matching start of a code wins. A
    use the map does not name falls on the whole economy. A one-industry model has one place to go."""
    everyone = list(range(n_industries))
    names = list(industry_names or [])
    out = {}
    for use in uses:
        where = _named(use_map, use)
        if where == HOME_ELECTRICITY:
            out[use] = HOME_ELECTRICITY
            continue
        if where in (WHOLE_ECONOMY, NOT_MOVED) or n_industries == 1:
            out[use] = everyone
            continue
        wanted = [where] if isinstance(where, str) else list(where)
        unknown = [w for w in wanted if w not in names]
        if unknown:
            meant = {w: nearest(w, names) for w in unknown}
            raise ValueError(fix(f"{name} sends {use} to {unknown}, which this OG model does not have. "
                                 f"Its {kind}: {names or '(not named)'}",
                                 "; ".join(f"write '{m}' for '{w}' in {name}" if m else
                                           f"choose one of these {kind} for '{w}' in {name}"
                                           for w, m in meant.items())))
        out[use] = [names.index(w) for w in wanted]
    return out


def not_named(use_map, change) -> list:
    """Final uses whose cost moves but which ``use_map`` does not name."""
    moved = change.change.abs().max()
    return [u for u in change.change.columns if moved[u] > 0.05 and not any(u.startswith(k) for k in (use_map or {}))]


def electricity_uses(use_map, uses, electricity) -> None:
    """Stop when no final use stands for electricity although the OG model has an electricity industry."""
    named = [use_map[max((k for k in use_map if u.startswith(k)), key=len)] for u in uses
             if any(u.startswith(k) for k in use_map)]
    if electricity and not any(w == HOME_ELECTRICITY or w == electricity or list(w) == [electricity] for w in named):
        raise ValueError(fix(f"use_map names no CLEWS final use '{HOME_ELECTRICITY}' (or '{electricity}'), so nothing "
                             f"would reach the OG model's electricity. The final uses are: {list(uses)}",
                             f"in use_map, give the use that stands for homes' electricity the value "
                             f"'{HOME_ELECTRICITY}'; if one demand holds all electricity, give it '{electricity}'"))


def _no_start_year(start, years) -> str:
    return fix(f"the CLEWS runs do not cover the OG start year {start}. They run from {min(years)} to {max(years)}",
               "solve CLEWS over years that include it, or set og_start_year to the first year of the OG model you use")


def check_before_run(country, industry_names, electricity=None) -> clews_costs.CostChange:
    """Check the parts of the two CLEWS runs, follow their costs and check ``use_map``, before anything is
    solved. Prints what the runs allow and who the policy costs or saves for; raises when the inputs cannot be
    used. ``electricity``: the name of the OG model's electricity industry, when it has one."""
    c = country
    parts = clews_parts.look(c).require()
    if industry_names and not electricity:
        for name in ("power plants and fuel", "capital or workers"):
            parts.leaves_out[name] = fix(NO_ELECTRICITY, SPLIT_ELECTRICITY)
    print("What these runs allow the link to send")
    clews_parts.report(parts)
    change = _compare(c)
    if not c.use_map:
        uses = list(change.change.columns)
        raise ValueError(fix(f"use_map is empty for {c.name}. {USE_MAP_HELP} This CLEWS case has: {uses}",
                             setting(c, use_map=dict.fromkeys(uses[:2], "an industry of the OG model"))))
    electricity_uses(c.use_map, change.change.columns, electricity)
    where = industries_behind(c.use_map, change.change.columns, industry_names, len(industry_names or [1]))
    industries_behind(c.supplier_map, list(c.supplier_map), industry_names, len(industry_names or [1]),
                      "supplier_map")
    start = int(c.scenario.og_start_year)
    if start not in change.total.index:
        raise ValueError(_no_start_year(start, change.total.index))
    groups = {}
    for u, w in where.items():
        name = w if w == HOME_ELECTRICITY else (
            "whole economy" if not industry_names or len(w) == len(industry_names) else
            " + ".join(industry_names[i] for i in w))
        groups[name] = groups.get(name, 0.0) + change.change[u]
    marks = [y for y in change.total.index if y == start or (y > start and y % 10 == 0)]
    print("What the policy costs (+) or saves (-) in CLEWS, " + str(c.units.clews_money_unit) + " a year, with plants at "
          f"CLEWS's own interest rate ({100 * change.clews_rate():.1f}%). A run charges the economy's")
    print(f"  {'':62}" + "".join(f"{y:>9}" for y in marks))
    for name, s in sorted(groups.items(), key=lambda kv: -kv[1].abs().sum()):
        print(f"  {name[:60]:62}" + "".join(f"{s[y]:9.0f}" for y in marks))
    print(f"  {'total, as CLEWS reports it':62}" + "".join(f"{change.total[y]:9.0f}" for y in marks))
    print("The suppliers whose cost changes most, and who does their work")
    for t in change.suppliers.loc[start:].abs().sum().nlargest(8).index:
        hits = [k for k in c.supplier_map if t.startswith(k)]
        who = ("electricity industry" if c.is_power(t) else
               c.supplier_map[max(hits, key=len)] if hits else "bought abroad")
        who = " + ".join(who) if isinstance(who, (list, tuple)) else who
        print(f"  {f'{t[:34]} ({who})'[:60]:62}" + "".join(f"{change.suppliers.loc[y, t]:9.0f}" for y in marks))
    print("  (wrong? name the home industry that does the work of a supplier in 'supplier_map')")
    size = change.total.abs().sum()
    odd = [t for t in change.rewards if change.suppliers[t].abs().sum() > 0.01 * size]
    if odd:
        note(fix("CLEWS pays these suppliers for running, and by how much differs between the runs: "
                                 + ", ".join(odd), "if that number only steers CLEWS and nobody is paid, "
                                 + setting(c, not_money=[*c.not_money, *odd])))
    _check_power(c, change, start)
    _nobody_pays(c, change)
    _same_past(c, change, start)
    check_choices(c, change, where)
    if change.assumed:
        note(fix(f"the two runs assume different costs per unit for {', '.join(change.assumed[:8])}"
                                 f"{' and others' if len(change.assumed) > 8 else ''}; the policy's cost includes that "
                                 "difference", "right when the policy is a change in cost; if not, give them the same "
                                 "cost in both CLEWS scenarios and solve again. If somebody pays the builder the "
                                 "difference, name them in the scenario's incentives"))
    missing = not_named(c.use_map, change)
    if missing:
        note(fix(f"not named in use_map, so spread over the whole economy: {', '.join(missing)}",
                                 "name the industry behind each, or keep it on purpose: "
                                 + setting(c, use_map=dict.fromkeys(missing, WHOLE_ECONOMY))))
    if change.gap() > 1e-3 * max(1.0, float(change.total.abs().max())):
        raise ValueError(fix(f"the costs by use miss the CLEWS total by {change.gap():,.1f} in some year", REPORT))
    return change


def _nobody_pays(c, change):
    """Say it when part of the change in CLEWS pays for equipment that serves nobody: it cannot be sent."""
    left = change.left_over.abs()
    if left.max() <= 0.01 * change.total.abs().max():
        return
    who = change.left_with.loc[left.idxmax()].abs().sort_values(ascending=False)
    names = list(who.index[who > 0.05 * who.sum()][:5])
    note(fix(
        f"up to {left.max():,.0f} {c.units.clews_money_unit} a year of the change in CLEWS is spent on suppliers that "
        f"make nothing anybody uses ({', '.join(names)}). It is not sent to the economy",
        "in CLEWS give these suppliers an output that somebody uses, or take them out. If nobody really pays this money, "
        + setting(c, not_money=[*c.not_money, *names])))


def _same_past(c, change, start):
    """Say it when the two runs built different things in the years before the economy's first year."""
    before = change.bought.loc[change.bought.index < start].sum()
    if before.abs().sum() <= 0.01 * change.bought.abs().to_numpy().sum():
        return
    most = before[before.abs().sort_values(ascending=False).index][:4]
    said = ", ".join(f"{'more' if v > 0 else 'less'} {t} ({abs(v):,.0f})" for t, v in most.items() if abs(v) > 0.05 * before.abs().sum())
    note(fix(
        f"the two CLEWS runs already differ before {start}. By then the policy run has bought {said}, in "
        f"{c.units.clews_money_unit}. A policy cannot change the past, and people would pay for it from {start} on",
        f"solve the runs again in a copy where the policy run builds before {start} what the base run built: "
        + match_runs(c, c.scenario.base_dir, c.scenario.reform_dir)))


def _check_power(c, change, start):
    """Who gets the power sector's money, and the suppliers a person should look at: the link pays running costs
    to the electricity industry's workers, so a fuel hidden in a running cost would be counted as wages."""
    codes = [t for t in change.suppliers.columns if c.is_power(t)]
    own, plants = (x.loc[start:, codes].sum() for x in (change.suppliers, change.equipment))
    running, size = own - plants, max(own.abs().sum(), 1e-9)
    print(f"Of the change in spending on power plants and lines, {start} to {change.total.index.max()}, "
          f"{plants.sum():,.0f} pays for building them and {running.sum():,.0f} for running them")
    mostly = [t for t in codes if abs(running[t]) > max(abs(plants[t]), 0.05 * size)]
    if mostly:
        note(fix(f"these cost more to run than to build: {', '.join(mostly)}. The link pays running costs to "
                                 "workers", "if fuel is part of that cost, take it out of Variable Cost in CLEWS and "
                                 "give the supplier the fuel as an input"))
    spare = [t for t in change.reserve if abs(own[t]) > 0.01 * size]
    if spare:
        note(fix(f"these plants are built and never run in either CLEWS run: {', '.join(spare)}. Their cost is part of "
                                 "the price of electricity", "right when they are a reserve the grid needs. If not, check "
                                 "the reserve margin and which plants count towards it in CLEWS"))
    other = [t for t in change.not_electricity if abs(own[t]) > 0.01 * size]
    if other:
        note(fix(f"{', '.join(other)}: a power sector code, but they make no electricity for the grid. The link "
                                 "counts their work as the electricity industry's", "right if power companies do it; "
                                 "if another industry does, give them a code in CLEWS that does not start with "
                                 f"'{c.power_prefix}' and name that industry in supplier_map"))


# --- the size of the economy, in dollars --------------------------------------------------------------------

def _before(ctx):
    """The baseline's settings. All sizes and prices here are the solved baseline's, so its settings go with them. When the
    user has a reform of the OG model too, ``ctx.og_reform`` holds that reform's settings, and the changes go on top."""
    return ctx.og_reform if ctx.og_base is None else ctx.og_base


class Economy:
    """Yearly dollar sizes from the OG baseline: GDP, each industry's sales, homes' electricity. Rows are
    model years from the start year."""

    def __init__(self, ctx):
        p, b, c = _before(ctx), ctx.base_tpi, ctx.country
        need = [k for k in ("Y", "Y_m", "p_m", "C_i", "p_i", "cons_tax_revenue") if k not in (b or {})]
        if need or np.ndim((b or {}).get("Y", 0.0)) == 0:
            raise ValueError("the connections need a baseline solved over time (not the steady state only)"
                             + (fix(f"; it lacks {need}", SOLVE_BASELINE_AGAIN) if need else ""))
        for k in ("g_y", "g_n"):
            if getattr(p, k, None) is None:
                raise ValueError(fix(f"the exported baseline lacks {k}", SOLVE_BASELINE_AGAIN))
        self.T, self.start = int(p.T), int(c.scenario.og_start_year)
        T = self.T
        Y, tax = np.asarray(b["Y"])[:T], np.asarray(b["cons_tax_revenue"])[:T]
        self.p_m, Y_m = np.asarray(b["p_m"])[:T], np.asarray(b["Y_m"])[:T]
        self.gdp_model = Y + tax                                # OG's Y leaves out taxes on what people buy
        self.Y = Y
        growth = np.exp(float(np.ravel(p.g_y)[0])) * (1.0 + np.asarray(p.g_n, dtype=float)[:T])
        level = np.concatenate([[1.0], np.cumprod(growth[:-1])])    # g_n[t] is growth from year t to year t + 1
        self.gdp = float(c.gdp_musd) * level * self.gdp_model / self.gdp_model[0]
        self.per_model_unit = self.gdp / self.gdp_model         # dollars per unit of model value
        self.sales = self.p_m * Y_m * self.per_model_unit[:, None]
        self.spending = np.asarray(b["p_i"])[:T] * np.asarray(b["C_i"])[:T] * self.per_model_unit[:, None]
        self.C_i, self.Y_m = np.asarray(b["C_i"])[:T], Y_m
        self.deflator = float(getattr(c.units, "deflator", 1.0))

    def dollars(self, series) -> np.ndarray:
        """A CLEWS yearly amount as dollars by model year; NaN after its last year."""
        out = np.full(self.T, np.nan)
        for y, v in series.items():
            if 0 <= int(y) - self.start < self.T:
                out[int(y) - self.start] = float(v) * self.deflator
        if np.isnan(out[0]):
            raise ValueError(_no_start_year(self.start, list(series.index)))
        return out


def _hold(x, n: int) -> np.ndarray:
    """Fill gaps inside the CLEWS years, then hold the average of the last years, to length n."""
    x = np.asarray(x, dtype=float)
    known = np.flatnonzero(~np.isnan(x))
    last = known[-1]
    out = np.empty(n)
    out[:last + 1] = np.interp(np.arange(last + 1), known, x[known])
    out[last + 1:] = np.mean(out[max(0, last + 1 - LAST_YEARS):last + 1])
    return out


def _compare(c, finance=None) -> clews_costs.CostChange:
    return clews_costs.compare(c.scenario.base_dir, c.scenario.reform_dir, is_power=c.is_power,
                               grid=c.busbar_electricity or (), not_money=c.not_money, supplier_map=c.supplier_map,
                               finance=finance, incentives=c.scenario.incentives)


def price_of_money(ctx, tpi=None):
    r"""What a dollar of equipment costs its user each year in this economy, by year and by its life.

    In OG a dollar of capital costs :math:`\rho = (r + \delta - \tau^b\delta^\tau - \tau^{inv}\delta)/(1-\tau^b)` a year:
    the return its owners ask, its wear, and the tax on profits. A machine that wears out by :math:`\delta` a year
    is not a plant that works for :math:`n` years and stops, so the plant is charged the equal yearly payment
    with the same value today,

    .. math:: a_n = \frac{\rho}{r+\delta}\,\frac{r}{1-(1+r)^{-n}}

    The economy then holds :math:`a_n/\rho` dollars of capital for each dollar of plant: what the plant is worth on
    average over its life. Returns a function ``(years, life, power) -> payment in each year``; power plants pay the
    electricity industry's taxes, other equipment the average of all industries. ``tpi``: the policy run instead of the
    baseline, with its interest rate and its taxes (a reform of the OG model may change them).
    """
    p, b = (_before(ctx), ctx.base_tpi) if tpi is None else (ctx.og_reform, tpi)
    if getattr(p, "delta", None) is None or "r" not in b:
        raise ValueError(fix("the exported baseline lacks the wear of capital (delta) or the interest rate (r)",
                             SOLVE_BASELINE_AGAIN))
    T, M, start = int(p.T), int(p.M), int(ctx.country.scenario.og_start_year)
    r, wear = np.asarray(b["r"], dtype=float).ravel()[:T], float(np.ravel(p.delta)[0])

    def rows(name):
        x = np.asarray(getattr(p, name, 0.0), dtype=float)
        return np.broadcast_to(x[:T] if x.ndim == 2 else x, (T, M))
    tax, written_off, credit = rows("tau_b"), rows("delta_tau"), rows("inv_tax_credit")
    cost = (r[:, None] + wear - tax * written_off - credit * wear) / (1.0 - tax)
    K = np.asarray(b["K_m"])[:T] if "K_m" in b else np.ones((T, M))
    average = (cost * K).sum(axis=1) / K.sum(axis=1)
    industry, _ = _electricity(ctx)
    mine = average if industry is None else cost[:, industry]

    def yearly(years, life, power):
        t = np.clip(np.asarray(years, dtype=int) - start, 0, T - 1)
        some = np.abs(r[t]) > 1e-9
        rate = np.where(some, r[t], 1.0)
        level = np.where(some, rate / (1.0 - (1.0 + rate) ** -float(life)), 1.0 / life)
        return (mine if power else average)[t] / (r[t] + wear) * level
    return yearly, mine


def plant_rates(ctx, change, tpi=None) -> dict:
    """{supplier: the Discount Rate Idv at which CLEWS charges it what this economy pays}, on average from the
    economy's first year to CLEWS's last. The solver counts a year's fuel half a year after the year's payment for
    equipment; the economy pays both in the same year, so the payment is taken back by that half year."""
    yearly, _ = price_of_money(ctx, tpi)
    d = clews_costs.read_inputs(clews_costs.run_inputs_file(ctx.country.scenario.base_dir), set(), {"DiscountRate"})
    default, by_region = d["DiscountRate"]
    early = (1.0 + next(iter(by_region.values()), default)) ** 0.5
    years = [y for y in change.total.index if y >= int(ctx.country.scenario.og_start_year)]
    known = {}
    for t in change.terms.itertuples():
        if (t.life, t.power) not in known:
            known[t.life, t.power] = None if t.life <= 1 else clews_costs.rate_for(
                float(np.mean(yearly(years, t.life, bool(t.power)))) / early, t.life)
    return {t.Index: t.rate if known[t.life, t.power] is None else known[t.life, t.power]
            for t in change.terms.itertuples()}


def clews_change(ctx) -> clews_costs.CostChange:
    """The policy run against the base run, followed once and kept for all connections."""
    if "clews_change" not in ctx.extras:
        parts = clews_parts.look(ctx.country).require()
        ctx.log("clews_parts", provenance_only=True, left_out=parts.leaves_out, checks=parts.checks)
        yearly, power_cost = price_of_money(ctx)
        ctx.extras["clews_change"] = _compare(ctx.country, finance=yearly)
        _finance_record(ctx, ctx.extras["clews_change"], yearly, power_cost)
    return ctx.extras["clews_change"]


def _finance_record(ctx, change, yearly, power_cost):
    """What the match of the two prices of money did, and whether the two models see the same power sector today."""
    e = Economy(ctx)
    clews, asked = change.clews_rate(), plant_rates(ctx, change)
    thirty = 100 * float(yearly([e.start], 30.0, True)[0])
    print(f"A plant that lasts 30 years costs {100 * clews_costs.yearly_payment(clews, 30.0):.1f}% of its price a year in "
          f"CLEWS and {thirty:.1f}% in this economy. The link charges the economy's price in both CLEWS runs")
    far = {(t.life, t.power): asked[t.Index] for t in change.terms.itertuples()
           if abs(asked[t.Index] - t.rate) > SAME_RATE}
    if far:
        power = {n: v for (n, mine), v in far.items() if mine}
        other = {n: v for (n, mine), v in far.items() if not mine}
        listed = "; ".join(f"{name}: " + ", ".join(f"{n:g} years {v:.3f}" for n, v in sorted(rates.items()))
                           for name, rates in (("power plants and lines that last", power), ("other equipment", other))
                           if rates)
        note(fix(f"CLEWS chose its plants with an interest rate of {100 * clews:.1f}% a year. This economy pays "
                                 f"what these rates give: {listed}", "solve both runs again in a copy where CLEWS chooses with "
                                 "the price the economy pays: "
                                 + match_runs(ctx.country, ctx.country.scenario.base_dir, ctx.country.scenario.reform_dir)
                                 + ". Keep yours if the policy is cheaper money, and say who pays for it"))
    ctx.clews_inputs["PlantRatesForBothRuns"] = {
        "region": ctx.country.clews_region, "rate": clews, "by_supplier": asked,
        "base": {t.Index: t.rate for t in change.terms.itertuples()},
        "convention": "what equipment costs in the OG baseline; for the base run and the policy run alike"}
    rent, held = power_cost[:e.T], change.power_built.copy()
    wear = float(np.ravel(_before(ctx).delta)[0])
    for before, now in zip(held.index, held.index[1:]):         # new plants, worn as the OG model wears capital
        held[now] += held[before] * (1 - wear) ** (now - before)
    record = dict(clews_rate_pct=round(100 * clews, 2), economy_rate_pct={n: round(100 * v, 2) for n, v in sorted(
                      {t.life: asked[t.Index] for t in change.terms.itertuples() if t.power and t.life > 1}.items())},
                  plant_of_30_years_pct_of_price=round(thirty, 2),
                  policy_cost_at_clews_rate_musd=_years(ctx, e, e.dollars(change.clews_total), digits=1),
                  policy_cost_musd=_years(ctx, e, e.dollars(change.total), digits=1),
                  plants_built_in_clews_musd=_years(ctx, e, e.dollars(held), digits=0),
                  plants_the_economy_is_asked_to_hold_musd=_years(ctx, e, e.dollars(change.power_new) / rent, digits=0))
    industry, _ = _electricity(ctx)
    if industry is not None and "K_m" in ctx.base_tpi:
        K = float(np.asarray(ctx.base_tpi["K_m"])[0, industry] * e.per_model_unit[0])
        public = float(np.asarray(_before(ctx).gamma_g, dtype=float).reshape(-1, int(ctx.og_reform.M))[0, industry])
        mine, theirs = float(e.dollars(change.power_plants)[0]), K * float(rent[0]) + public * float(e.sales[0, industry])
        record.update(power_plants_today_musd={"CLEWS": round(mine), "OG": round(theirs)})
        if theirs > 0:
            print(f"All power plants and lines in {e.start} cost {mine:,.0f} million a year in CLEWS at this price; the OG "
                  f"model's electricity industry has {theirs:,.0f} million for capital, private and public")
            if not 1 / SAME_SECTOR < mine / theirs < SAME_SECTOR:
                note(fix(f"the two power sectors differ {max(mine / theirs, theirs / max(mine, 1e-9)):.1f} times "
                                         "in size, so the policy will look too large or too small for the industry",
                                         "compare Residual Capacity and Capital Cost in CLEWS with the electricity industry "
                                         "of the OG calibration, and check gdp_musd and the money unit"))
    ctx.log("price_of_money", provenance_only=True, **record)


def _where(ctx, uses):
    return industries_behind(getattr(ctx.country, "use_map", None), uses, ctx.industry_names, int(ctx.og_reform.M))


def _electricity(ctx):
    """(industry, good) of electricity in the OG model; None where the model does not single it out."""
    con = ctx.concordance
    return (None, None) if con is None else (con.energy_industry_index, con.energy_good_index)


def _years(ctx, e, path, scale=1.0, digits=4):
    """A few years of a path for the run's record: the start year and every fifth, while CLEWS runs."""
    marks = [y for y in range(e.start, min(e.start + e.T, int(clews_change(ctx).total.index.max()) + 1))
             if y == e.start or y % 5 == 0]
    return {y: round(float(path[y - e.start]) * scale, digits) for y in marks}


# --- what an industry pays, and to whom ---------------------------------------------------------------------

def shares_by_year(p) -> bool:
    """Whether this OG model can change an industry's capital share over the years. It takes an OG-Core that
    holds ``gamma`` by year and industry, and industries whose shares are shares of income (epsilon = 1)."""
    return np.ndim(getattr(p, "gamma", None)) == 2 and np.allclose(getattr(p, "epsilon", 0.0), 1.0)


NO_ELECTRICITY = "this OG model has no electricity industry of its own"
SPLIT_ELECTRICITY = "in the OG calibration, give electricity an industry of its own (PROD_DICT)"


def power_build_out(p, industry) -> str | None:
    """Why ``power_build`` cannot be used with this OG model, or None."""
    if industry is None:
        return NO_ELECTRICITY
    if getattr(p, "fixed_exports", None) is None or not float(np.ravel(getattr(p, "trade_by_industry", 0))[0]):
        return "this OG model does not keep trade by industry (fixed_exports)"
    return None


def power_capital_out(p, industry) -> str | None:
    """Why ``power_capital`` cannot be used with this OG model, or None."""
    if industry is None:
        return NO_ELECTRICITY
    return None if shares_by_year(p) else "this OG model holds an industry's capital share the same in every year"


class Bills:
    """What the connections add to each industry, year by year: dollars to the owners of its machines and
    plants (``capital``), dollars to its workers (``workers``), and dollars of extra sales (``sold``).

    ``dearer`` is the rise in the price of its product. The two sides of the account agree: what it pays
    extra is what its old customers pay extra plus the extra sales.
    """

    def __init__(self, ctx, e, extra):
        p = _before(ctx)
        self.e, self.by_year = e, shares_by_year(p)
        self.Z = np.array(p.Z, dtype=float)                       # the baseline's
        self.start = {k: np.array(getattr(ctx.og_reform, k), dtype=float) for k in ("Z", "gamma", "gamma_g")}
        self.dearer = 1.0 + self.of_sales(extra)
        self.extra, self.sold = extra, np.zeros_like(extra)
        if self.by_year:
            self.g, self.gg = (np.array(x, dtype=float) for x in (p.gamma, p.gamma_g))
            self.K, self.L = (np.asarray(ctx.base_tpi[k])[:e.T] for k in ("K_m", "L_m"))
            self.to_capital = (self.g / (1.0 - self.gg))[:e.T]    # of what it pays capital and workers
            self.capital, self.workers = extra * self.to_capital, extra * (1.0 - self.to_capital)

    def of_sales(self, dollars):
        """Dollars as a part of the industry's baseline sales, held after the last CLEWS year."""
        return np.column_stack([_hold(x, self.e.T) for x in (dollars / self.e.sales).T])

    def sell(self, dollars):
        """Extra sales, made the way the industry makes everything else."""
        self.sold = self.sold + dollars
        if self.by_year:
            self.capital = self.capital + dollars * self.to_capital
            self.workers = self.workers + dollars * (1.0 - self.to_capital)

    def units_sold(self):
        """The extra sales as a part of the industry's baseline output."""
        return self.of_sales(self.sold) / self.dearer

    def apply(self, ctx):
        r"""Give every industry the technology that fits its bills.

        A baseline industry with sales V pays :math:`\gamma V` to capital, :math:`\lambda V` to workers and
        :math:`\gamma_g V` for the use of public works. The connections add dollars to the first two and none
        to the third, because CLEWS builds no roads or ports. With :math:`V'` the sum,

        .. math:: \gamma' = (\gamma V + dK)/V', \quad \gamma_g' = \gamma_g V/V', \quad
                  Z' = Y' / (K'^{\gamma'} K_g^{\gamma_g'} L'^{\lambda'})

        where :math:`K', L'` are baseline capital and labour scaled by their bills. At the baseline's wage and
        interest rate the industry then pays exactly these bills, makes exactly :math:`Y'`, and its price
        rises by exactly ``dearer``. The result does not depend on the units of capital or labour.

        An OG model with one set of shares for all years gets the change in Z alone: the bills are right,
        but its price rises more than ``dearer``, because an industry that grows gets no more public works.

        A reform of the OG model that changes technology itself keeps its change: Z moves in the same proportion and the shares
        by the same amount as they would from the baseline.
        """
        p, T, start = ctx.og_reform, self.e.T, self.start
        if not self.by_year:
            p.Z = start["Z"] / _longer(self.dearer, len(self.Z))
            return
        g, gg = self.g[:T], self.gg[:T]
        w = 1.0 - g - gg
        capital, workers = g + self.of_sales(self.capital), w + self.of_sales(self.workers)
        sales = capital + workers + gg
        g1, gg1, w1 = capital / sales, gg / sales, workers / sales
        self._check(ctx, g1, w1, moved=np.abs(sales - 1.0) + np.abs(g1 - g) > 1e-12)
        K, L, Y = self.K, self.L, self.e.Y_m
        public = Y / (self.Z[:T] * K ** g * L ** w)                # public capital's part, K_g ** gamma_g
        power = np.divide(gg1, gg, out=np.ones_like(gg), where=gg > 0)
        K1 = K * np.divide(capital, g, out=np.ones_like(g), where=g > 0)
        Z = Y * (1.0 + self.units_sold()) / (K1 ** g1 * (L * workers / w) ** w1 * public ** power)
        for name, old, new in (("Z", self.Z, Z), ("gamma", self.g, g1), ("gamma_g", self.gg, gg1)):
            change = _longer(new - old[:T], len(old))
            change = np.where(np.abs(change) < 1e-12, 0.0, change)                     # drop rounding
            setattr(p, name, start[name] + (change * (start[name] / old) if name == "Z" else change))

    def _check(self, ctx, capital, workers, moved):
        for what, x, least in (("capital", capital, 0.0), ("workers", workers, MIN_WORKERS)):
            x = np.where(moved, x, 1.0)
            if np.min(x) <= least:
                t, m = np.unravel_index(int(np.argmin(x)), x.shape)
                name = (ctx.industry_names or {m: f"industry {m}"})[m]
                raise ValueError(
                    f"{name} in {self.e.start + t}: the CLEWS runs leave {100 * x[t, m]:.1f}% of its income for "
                    f"{what}; it must stay above {100 * least:.0f}%. The change in CLEWS is too large for this "
                    f"industry's size in the OG model ({self.e.sales[t, m]:,.0f} million dollars that year). Check "
                    "gdp_musd, power_prefix and the money unit of the CLEWS case.")


def _longer(x, n: int) -> np.ndarray:
    """A yearly table with its last year repeated up to n years."""
    return np.concatenate([x, np.repeat(x[-1:], n - len(x), axis=0)])


# --- 1. what serving each use costs -------------------------------------------------------------------------

def service_costs(ctx):
    r"""The extra cost of each final use, as extra resources used by the industry behind it (clews->og).

    With :math:`X_{m,t}` the extra dollars and :math:`V_{m,t}` the industry's sales in dollars,

    the same output takes X more dollars of capital and labour, and its price rises by :math:`X/V`
    (``Bills.apply``). Nothing is collected or paid back: a real cost has no revenue.

    Electricity in homes sets the rise in the electricity industry, so that what homes pay extra equals
    the CLEWS amount. That industry also sells through other goods; the dollars it carries there are taken
    off the other uses, in proportion to the electricity inside them, so nothing is counted twice.
    """
    e, change = Economy(ctx), clews_change(ctx)
    p = ctx.og_reform
    M = int(p.M)
    where = _where(ctx, change.change.columns)
    industry, good = _electricity(ctx)
    if industry is not None:
        electricity_uses(ctx.country.use_map, where, (ctx.industry_names or {industry: industry})[industry])
    home = [u for u, w in where.items() if w == HOME_ELECTRICITY]
    if home and (industry is None or good is None):
        print("[note] this OG model has no electricity industry of its own: the cost of electricity in homes "
              "falls on the whole economy")
        where.update({u: list(range(M)) for u in home})
        home = []
    extra = np.zeros((e.T, M))
    x_home = carried = np.zeros(e.T)
    rest = {u: e.dollars(change.change[u]) for u in where if u not in home}
    if home:
        x_home = e.dollars(change.change[home].sum(axis=1))
        # what homes spend on this industry through the electricity good
        bought = np.asarray(_before(ctx).io_matrix)[good, industry] * e.p_m[:, industry] * e.C_i[:, good] * e.per_model_unit
        inside = change.electricity[list(rest)]
        total = e.dollars(inside.sum(axis=1)) if rest else np.zeros(e.T)
        # where CLEWS shows no electricity inside other uses, this one demand is all electricity there is
        rise = x_home / np.where(total > 0, bought, e.sales[:, industry])
        extra[:, industry] = rise * e.sales[:, industry]
        carried = extra[:, industry] - x_home                    # reaches others through this industry
        at_home = e.dollars(change.electricity[home].sum(axis=1))
        outside = {"clews": round(100 * float(total[0] / (total[0] + at_home[0])), 1) if at_home[0] > 0 else 0.0,
                   "og": round(100 * float(1 - bought[0] / e.sales[0, industry]), 1)}
        if outside["clews"] < outside["og"] / 2:
            note(fix(f"{outside['clews']:.0f}% of electricity is outside homes in CLEWS, against "
                     f"{outside['og']:.0f}% of the electricity industry's sales in the OG model",
                     f"if {', '.join(home)} is demand for all electricity and not only homes', name the electricity "
                     "industry for it in 'use_map'. If not, check 'busbar_electricity'"))
        for u, x in rest.items():
            part = np.divide(e.dollars(inside[u]), total, out=np.zeros(e.T), where=total > 0)
            rest[u] = x - carried * part
    for u, x in rest.items():
        size = e.sales[:, where[u]]
        extra[:, where[u]] += (x / size.sum(axis=1))[:, None] * size
    bills = Bills(ctx, e, extra)
    push = bills.dearer
    if not np.all(push > 0.5):
        m = int(np.argmin(push.min(axis=0)))
        raise ValueError(f"service_costs: a saving is more than half of the sales of "
                         f"{(ctx.industry_names or {m: 'the economy'})[m]} ({e.sales[0, m]:,.0f} million dollars in "
                         f"{e.start}). Check gdp_musd, use_map and the money unit of the CLEWS case.")
    bills.apply(ctx)
    unmapped = not_named(ctx.country.use_map, change)
    if unmapped:
        amount = float(change.change[unmapped].abs().sum(axis=1).mean())
        print(f"[note] no industry named for {unmapped}; {amount:,.0f} million a year on average falls on the "
              f"whole economy. {USE_MAP_HELP}")
    sent = e.dollars(change.change.sum(axis=1))
    arrived = extra.sum(axis=1)
    gap = float(np.nanmax(np.abs(sent - arrived)))
    if gap > 1e-6 * max(1.0, float(np.nanmax(np.abs(sent)))):
        raise ValueError(fix(f"service_costs: up to {gap:,.1f} million dollars a year did not arrive", REPORT))
    ctx.extras["money"] = {"electricity_industry_extra": np.zeros(e.T) if industry is None else extra[:, industry],
                           "extra_by_industry": extra, "gdp": e.gdp, "sales": e.sales, "bills": bills}
    names = ctx.industry_names or [f"industry {m}" for m in range(M)]
    _nobody_pays(ctx.country, change)
    record = dict(
        clews_total_musd=_years(ctx, e, e.dollars(change.clews_total), digits=1),
        at_the_economys_price_of_money_musd=_years(ctx, e, e.dollars(change.total), digits=1),
        sent_musd=_years(ctx, e, sent, digits=1), arrived_musd=_years(ctx, e, arrived, digits=1),
        left_over_musd=_years(ctx, e, e.dollars(change.left_over), digits=1),
        serves_other_demand_musd=_years(ctx, e, e.dollars(change.more_served), digits=1),
        largest_gap_musd=gap,
        pct_of_gdp=_years(ctx, e, arrived / e.gdp, 100),
        cost_rise_pct={names[m]: _years(ctx, e, push[:, m] - 1, 100) for m in range(M)},
        whole_economy_uses=unmapped)
    if home:
        record.update(electricity_outside_homes_pct=outside)
        quantity = e.dollars(change.demand[home].sum(axis=1)) / e.deflator
        paid = e.spending[:, good]
        record.update(home_electricity_price_rise_pct=_years(ctx, e, x_home / paid, 100),
                      price_homes_pay_in_og=round(float(paid[0] / quantity[0]), 2),
                      cost_to_serve_homes_in_clews=round(
                          float(e.dollars(change.base[home].sum(axis=1))[0] / quantity[0]), 2))
        times = record["price_homes_pay_in_og"] / max(record["cost_to_serve_homes_in_clews"], 1e-9)
        if not 1 / SAME_MONEY < times < SAME_MONEY:
            raise ValueError(f"homes pay {times:.2g} times what their electricity costs in CLEWS, so the two models do "
                             "not count money or homes' electricity the same way\n      fix: compare gdp_musd (now "
                             f"{ctx.country.gdp_musd:,.0f} million dollars), units.deflator (now {e.deflator:g}), the "
                             f"money unit of the CLEWS case, and the uses named 'electricity in homes' ({', '.join(home)})")
        if times < 1:
            note(fix("homes pay less for electricity in the OG model "
                     f"({record['price_homes_pay_in_og']} per unit) than it costs in CLEWS "
                     f"({record['cost_to_serve_homes_in_clews']}). Someone else pays the difference",
                     "check that the two models describe the same homes, or that prices are held down on purpose"))
    return ctx.log("service_costs", **record)


# --- 2. more plants, less fuel ------------------------------------------------------------------------------

def power_build(ctx):
    r"""More (or less) spending on power plants and lines, in place of fuel (clews->og).

    ``service_costs`` sends the net change in cost. A policy that builds plants to save fuel moves much more
    money than that. This connection makes the electricity industry's use of capital and labour grow by all
    the extra spending on plants and lines:

    .. math:: X^{fix}_{e,t} \mathrel{+}= (\text{plants and lines}_t - \text{already added}_t) / p'_{e,t}

    with :math:`p'` the industry's price after ``service_costs``.

    OG-Core sets total exports so that the country can pay for its imports, so fixed sales of one industry
    replace other exports dollar for dollar. That is the trade a fuel-importing country makes: it builds
    plants, buys less fuel, and needs to export less to pay for it. No income is added.

    A country that digs its own fuel names the mining industry in ``supplier_map``. That industry then loses
    what is no longer spent on it, and other exports move only by the difference. Run after ``service_costs``.
    """
    p = ctx.og_reform
    industry, _ = _electricity(ctx)
    why = power_build_out(p, industry)
    if not why and "money" not in ctx.extras:
        raise ValueError("power_build runs after service_costs")
    if why:
        print(f"[skip] power_build: {why}")
        return ctx.log("power_build", skipped=True, reason=why)
    e, change = Economy(ctx), clews_change(ctx)
    spending = e.dollars(change.power_total)
    more = np.zeros((e.T, int(p.M)))                            # dollars of extra sales, by industry
    more[:, industry] = spending - ctx.extras["money"]["electricity_industry_extra"]
    home_work = np.zeros(e.T)
    who = industries_behind(ctx.country.supplier_map, change.work.columns, ctx.industry_names, int(p.M), "supplier_map")
    for k, cols in who.items():
        x, size = e.dollars(change.work[k]), e.sales[:, cols]
        more[:, cols] += (x / size.sum(axis=1))[:, None] * size
        home_work += x
    X, bills = np.array(p.fixed_exports, dtype=float), ctx.extras["money"]["bills"]
    bills.sell(more)
    bills.apply(ctx)
    sold = bills.units_sold() * e.Y_m
    p.fixed_exports = X + _longer(sold, len(X))
    ctx.extras["money"].update(power_spending=spending, units_sold=sold)
    abroad = e.dollars(change.total - change.power_total) - home_work
    return ctx.log("power_build", plants_and_lines_musd=_years(ctx, e, spending, digits=1),
                   home_suppliers_musd=_years(ctx, e, home_work, digits=1),
                   bought_abroad_musd=_years(ctx, e, abroad, digits=1),
                   added_to_electricity_industry_pct_gdp=_years(ctx, e, more[:, industry] / e.gdp, 100),
                   industry_growth_pct=_years(ctx, e, spending / e.sales[:, industry], 100, 2))


# --- 3. building plants, or running them --------------------------------------------------------------------

def power_capital(ctx):
    r"""Who the electricity industry's extra money goes to: capital or workers (clews->og).

    CLEWS says how much of the spending on power plants and lines pays for the plants and how much runs them.
    Wind and solar are nearly all plant; a coal plant needs more running. The dollars for plants go to capital
    and the dollars for running go to workers, instead of being split the way the industry splits its bills
    today. The industry's size and its price stay as ``service_costs`` and ``power_build`` left them. Run after
    both. It needs an OG model with capital shares by year.
    """
    industry, _ = _electricity(ctx)
    money = ctx.extras.get("money", {})
    why = power_capital_out(ctx.og_reform, industry)
    if not why and "power_spending" not in money:
        if not any(r["channel"] == "power_build" for r in ctx.provenance):
            raise ValueError("power_capital runs after power_build")
        why = "power_build was skipped, so the electricity industry did not get the spending on plants"
    if why:
        print(f"[skip] power_capital: {why}")
        return ctx.log("power_capital", skipped=True, reason=why)
    e, change, bills = Economy(ctx), clews_change(ctx), money["bills"]
    plants, spending = e.dollars(change.power_new), money["power_spending"]
    before = np.array(ctx.og_reform.gamma)[:, industry]
    other = bills.capital[:, industry] + bills.workers[:, industry] - spending     # sales to CLEWS as a supplier
    bills.capital[:, industry] = plants + other * bills.to_capital[:, industry]
    bills.workers[:, industry] = spending - plants + other * (1.0 - bills.to_capital[:, industry])
    bills.apply(ctx)
    p = ctx.og_reform
    share, public = p.gamma[:, industry], p.gamma_g[:, industry]
    return ctx.log("power_capital", plants_and_lines_musd=_years(ctx, e, plants, digits=1),
                   running_them_musd=_years(ctx, e, spending - plants, digits=1),
                   capital_share_before_pct=_years(ctx, e, before, 100, 2),
                   capital_share_pct=_years(ctx, e, share, 100, 2),
                   workers_share_pct=_years(ctx, e, 1.0 - share - public, 100, 2))


# --- 4. money that changes hands: who pays, and a carbon price ----------------------------------------------

TRANSFERS, EQUALLY, PURCHASES = "transfers", "equal amount per adult", "tax on purchases"
SERVICES, WORKS, BORROWING = "public services", "public works", "borrowing"
THROUGH_THE_BUDGET = {
    TRANSFERS: "the country's own transfers; who receives them follows the OG model",
    EQUALLY: "the same amount for every adult",
    PURCHASES: "one tax rate on everything people buy",
    SERVICES: "what the government spends on services",
    WORKS: "public investment",
    BORROWING: "debt, until the OG model's debt rule changes public services to bring it back"}
EVERYTHING = "everything"


CHOICES = ("choose one of: " + "; ".join(f"'{k}' ({v})" for k, v in THROUGH_THE_BUDGET.items())
           + ", or a mix in percent that adds up to 100. ")


def _mix(choice, name) -> dict:
    """{choice: its part, 0 to 1}, from one choice or from a mix such as {"transfers": 60, "public works": 40}."""
    mix = choice if isinstance(choice, dict) else {choice: 100}
    unknown = [k for k in mix if k not in THROUGH_THE_BUDGET]
    if unknown:
        raise ValueError(fix(f"{name} names {unknown}, which the link does not know", CHOICES))
    if any(not isinstance(v, (int, float)) or v < 0 for v in mix.values()):
        raise ValueError(fix(f"the parts of {name} are {mix}", "give each part as a percentage from 0 to 100"))
    total = sum(mix.values())
    if abs(total - 100) > 1.01:                     # rounding is fine; a real gap is not filled: who pays is the scenario's choice
        raise ValueError(fix(f"the parts of {name} add up to {total:g}% and must add up to 100%: " + (
            f"nobody is named for the other {100 - total:g}%" if total < 100 else f"{total - 100:g}% too much"),
            "say where all of the money goes; the link does not share out the rest"))
    return {k: mix[k] / total for k in THROUGH_THE_BUDGET if mix.get(k)}


def check_choices(country, change, where) -> None:
    """Stop when money changes hands and the scenario does not say between whom."""
    sc = country.scenario
    carbon, pays = bool((change.carbon_total.abs() > 1e-6).any()), bool(sc.budget_pays or sc.incentives)
    for needed, name, what in ((carbon, "carbon_money", ("a CLEWS run has a carbon price, and the scenario does not say who "
                                "gets the money")),
                               (pays, "budget_money", ("the budget pays part of the plan, and the scenario does not say where "
                                "it finds the money"))):
        choice = getattr(sc, name)
        if needed and not choice:
            raise ValueError(fix(what, CHOICES + setting(country, scenario={name: TRANSFERS})))
        if choice:
            _mix(choice, name)
    _paid_part(country, where)
    cheaper = change.paid.abs().to_numpy().max() > 0
    if sc.incentives and not cheaper:
        raise ValueError(fix(f"incentives names {list(sc.incentives)}, but the policy run builds none of them at another price "
                             "than the base run, so there is nothing to pay",
                             "in CLEWS lower their Capital Cost in the policy scenario by what the builder is paid, and solve it"))


def _paid_part(country, where) -> dict:
    """{final use: (the name in ``budget_pays`` it follows, the part the budget pays, 0 to 1)}. The longest matching
    name wins."""
    out, wants = {}, country.scenario.budget_pays or {}
    for k, v in wants.items():
        if not isinstance(v, (int, float)) or not 0 <= v <= 100:
            raise ValueError(fix(f"budget_pays gives {v!r} for {k}", "give a percentage from 0 to 100"))
        if k not in (EVERYTHING, HOME_ELECTRICITY) and not any(u.startswith(k) for u in where):
            raise ValueError(fix(f"budget_pays names {k}, which is no final use of this CLEWS case",
                                 f"use '{HOME_ELECTRICITY}', '{EVERYTHING}', or the start of one of: {list(where)}"))
    for u, w in where.items():
        hits = [k for k in wants if u.startswith(k)]
        k = max(hits, key=len) if hits else HOME_ELECTRICITY if w == HOME_ELECTRICITY and HOME_ELECTRICITY in wants else EVERYTHING
        out[u] = k, wants.get(k, 0.0) / 100.0
    return out


def _inside_what_people_buy(ctx, e):
    """The part of each industry's sales that sits, home-made, in each good people buy: year x good x industry. The
    rest is bought by the government, by firms that build, and abroad."""
    p = _before(ctx)
    io = np.asarray(p.io_matrix, dtype=float)
    imported = getattr(p, "import_shares_c", None)
    home_made = 1.0 - (np.zeros(len(io)) if imported is None else np.broadcast_to(np.ravel(imported), len(io)))
    sold = (e.C_i * home_made)[:, :, None] * io * (e.p_m * e.per_model_unit[:, None])[:, None, :]
    part = np.divide(sold, e.sales[:, None, :], out=np.zeros_like(sold), where=e.sales[:, None, :] > 0)
    return part / np.maximum(part.sum(axis=1, keepdims=True), 1.0)       # a model may not keep trade by industry


def _spent(ctx, e):
    """What people spend on each good before tax: the baseline's amounts, at the prices the plan's costs lead to."""
    money = ctx.extras.get("money")
    if money is None:
        return e.spending
    value = np.asarray(_before(ctx).io_matrix, dtype=float)[None, :, :] * e.p_m[:, None, :]
    dearer = np.where(np.isnan(money["bills"].dearer), 1.0, money["bills"].dearer)
    return e.spending * (value * dearer[:, None, :]).sum(axis=2) / value.sum(axis=2)


def _by_good(ctx, e, by_use) -> tuple:
    r"""Dollars inside each CLEWS final use, as dollars on the goods people buy: (year x good, how it splits).

    - electricity in homes: the electricity good;
    - fuel that homes burn themselves (``home_fuels``: cooking, their own cars): the good they buy it as;
    - firms: the goods with the industry's output inside. With :math:`c_m` the industry's dollars over its sales, good
      :math:`i` holds :math:`\sum_m (1-s_i)\,\pi_{i,m}\,p_m c_m` a unit, where :math:`s_i` is the part that is imported.

    Part of what firms make is bought by the government, by firms that build, and abroad. OG-Core has no tax on an
    industry's sales (PSLmodels/OG-Core#968), so that part is spread evenly over what people buy."""
    uses = by_use.columns
    where, own = _where(ctx, uses), home_fuel_goods(ctx.country, uses, ctx.good_names, e.spending.shape[1])
    _, good = _electricity(ctx)
    electricity, fuels = np.zeros(e.T), np.zeros(e.T)
    direct, firms = np.zeros_like(e.spending), np.zeros_like(e.sales)
    for u in uses:
        x, w = e.dollars(by_use[u]), where[u]
        if u in own:
            fuels = fuels + x
            _split(direct, x, own[u], e.spending)
        elif w == HOME_ELECTRICITY and good is not None:
            electricity = electricity + x
            direct[:, good] += x
        else:
            _split(firms, x, list(range(firms.shape[1])) if w == HOME_ELECTRICITY else w, e.sales)
    bought = np.einsum("tim,tm->ti", _inside_what_people_buy(ctx, e), firms)
    others = firms.sum(axis=1) - bought.sum(axis=1)
    out = direct + bought + others[:, None] * e.spending / e.spending.sum(axis=1, keepdims=True)
    gap = float(np.nanmax(np.abs(out.sum(axis=1) - e.dollars(by_use.sum(axis=1)))))
    if gap > 1e-6 * max(1.0, float(np.nanmax(np.abs(out)))):
        raise ValueError(fix(f"up to {gap:,.1f} million dollars a year did not reach the goods people buy", REPORT))
    moves = by_use.columns[by_use.abs().max() > 0]
    if not own and out.shape[1] > 1 and any(w != HOME_ELECTRICITY for u, w in where.items() if u in moves):
        note(fix("home_fuels is empty, so fuel that homes burn themselves is treated like what firms burn",
                                 "name the good people buy it as, for example "
                                 + setting(ctx.country, home_fuels={"the use for cooking": (ctx.good_names or ["a good"])[-1]})))
    total = out.sum(axis=1)
    part = _years(ctx, e, others / np.where(np.abs(total) > 0, total, 1.0), 100, 1)
    most = max(part.values(), key=abs)                          # the money may start after the first year
    if abs(most) > 1:
        print(f"[note] up to {most:.0f}% of this money sits in what the government, firms that build and other countries "
              "buy. This OG-Core cannot reach them, so it is spread evenly over what people buy")
    return out, dict(home_electricity_musd=_years(ctx, e, electricity, digits=1), home_fuels_musd=_years(ctx, e, fuels, digits=1),
                     firms_musd=_years(ctx, e, firms.sum(axis=1), digits=1), not_bought_by_homes_pct=part, largest_gap_musd=gap)


def _through_the_budget(ctx, e, dollars, how) -> dict:
    """Give people ``dollars`` a year (below zero: take them) the way the scenario says. Returns the changes made to the
    OG settings, for the check after the run."""
    p = ctx.og_reform
    if how == BORROWING:
        return {}
    if how == PURCHASES:
        rate = -_hold(dollars / _spent(ctx, e).sum(axis=1), len(p.tau_c))
        p.tau_c = np.array(p.tau_c, dtype=float) + rate[:, None]
        return {"rate": rate}
    name = {TRANSFERS: "alpha_T", EQUALLY: "alpha_T", SERVICES: "alpha_G", WORKS: "alpha_I"}[how]
    if getattr(p, name, None) is None:
        raise ValueError(fix(f"the exported baseline lacks {name}", SOLVE_BASELINE_AGAIN))
    if float(np.ravel(getattr(p, "baseline_spending", 0.0))[0]):
        raise ValueError(fix(f"the OG model keeps the baseline's spending (baseline_spending), so '{how}' would not move",
                             f"set baseline_spending to false in the OG model, or choose '{PURCHASES}' or '{BORROWING}'"))
    before = np.array(getattr(p, name), dtype=float)
    more = _hold(dollars / (e.Y * e.per_model_unit), len(before))
    if np.min(before + more) < 0:
        t = int(np.argmin(before + more))
        raise ValueError(fix(f"the scenario takes {-100 * more[t]:.2f}% of output a year from '{how}' in {e.start + t}, and only "
                             f"{100 * before[t]:.2f}% is spent there", f"choose another source, such as '{PURCHASES}'"))
    eta = getattr(p, "eta", None)
    own_split = ctx.extras.setdefault("own_split_of_transfers", eta)     # the country's, before any equal amount
    if how == EQUALLY or (how == TRANSFERS and eta is not own_split):
        adults = getattr(p, "omega", None) if how == EQUALLY else own_split
        if np.ndim(eta) != 3 or adults is None:
            raise ValueError(fix("this OG model holds one split of transfers for all years (eta), so an equal amount cannot be "
                                 "added to it", f"choose '{TRANSFERS}' or '{PURCHASES}', or use an OG-Core with eta by year"))
        n = min(len(eta), len(before))
        adults = np.asarray(adults, dtype=float)
        adults = adults[np.minimum(np.arange(n), len(adults) - 1)]
        mix = before[:n, None, None] * np.asarray(eta, dtype=float)[:n] + more[:n, None, None] * adults
        if mix.min() < 0:
            raise ValueError(fix("some people receive less than the scenario takes from every adult",
                                 f"choose another source, such as '{PURCHASES}'"))
        p.eta = np.concatenate([mix / (before + more)[:n, None, None], np.asarray(eta, dtype=float)[n:]])
    setattr(p, name, before + more)
    return {"of_output": more}


def _change_hands(ctx, name, by_use, how, *, with_sales_tax=False) -> dict:
    """Put these dollars on the bills of whoever buys the use (below zero: take them off), and give the same dollars
    back (or find them) through the budget. ``with_sales_tax``: a cost taken off a bill takes its sales tax with it."""
    e, p = Economy(ctx), ctx.og_reform
    on_bills, split = _by_good(ctx, e, by_use)
    total, spent = on_bills.sum(axis=1), _spent(ctx, e)
    tau = np.array(p.tau_c, dtype=float)
    share = np.column_stack([_hold(x, len(tau)) for x in (on_bills / spent).T])
    rise = share * (1.0 + tau) if with_sales_tax else share
    if np.min(1.0 + tau + rise) <= 0:
        raise ValueError(fix(f"{name}: people would be paid to buy a good", "lower the percentage in budget_pays"))
    p.tau_c = tau + rise
    parts = {k: _through_the_budget(ctx, e, total * v, k) for k, v in _mix(how, "the choice").items()}
    how = " + ".join(f"{100 * v:.3g}% {k}" for k, v in _mix(how, "the choice").items()) if len(parts) > 1 else next(iter(parts))
    ctx.extras.setdefault("money_moved", []).append({"name": name, "how": how, "sent": total, "rise": rise, "parts": parts, "e": e,
                                                   "with_sales_tax": with_sales_tax})
    goods = ctx.good_names or [f"good {i}" for i in range(rise.shape[1])]
    return dict(moved_musd=_years(ctx, e, total, digits=1), through=how, **split,
                tax_change_pct={goods[i]: _years(ctx, e, rise[:, i], 100, 3) for i in range(rise.shape[1])},
                pct_of_gdp=_years(ctx, e, total / e.gdp, 100))


def who_pays(ctx):
    """The part of the plan's extra cost that the public budget pays instead of the customer (clews->og).

    The cost itself does not change: the plan uses the same machines, fuel and workers whoever pays, and connections 1
    to 3 carry that. Here only money changes hands. Two things make the budget pay:

    - ``budget_pays``: a percentage of the extra cost of the final uses a name stands for, taken together and read from
      CLEWS each year. In a year in which they cost less, the saving stays with the customers.
    - ``incentives``: suppliers that are cheaper to build in the policy run because somebody pays the builder. CLEWS then
      builds more of them, as it should. The machine still costs the country its full price, so connection 1 counts it at
      the base run's price, and the budget pays the difference.

    The money comes off the bills of whoever buys the use, with the sales tax on it, and the budget finds the same dollars
    in ``budget_money``. OG-Core's ``inv_tax_credit`` is not used: it would make the electricity industry hold more plants
    than the CLEWS plan builds."""
    change, sc = clews_change(ctx), ctx.country.scenario
    if not sc.budget_pays and not sc.incentives:
        return ctx.log("who_pays", skipped=True, reason="customers pay all of it: the scenario names no part for the budget")
    if "money" not in ctx.extras:
        raise ValueError("who_pays needs service_costs before it: it takes a part of that cost off people's bills")
    where = _where(ctx, change.change.columns)
    check_choices(ctx.country, change, where)
    left, part = change.change - change.paid, _paid_part(ctx.country, where)
    support = change.paid.copy()
    for name in {k for k, _ in part.values()}:
        uses = [u for u in left.columns if part[u][0] == name]
        dearer = left[uses].sum(axis=1) > 0                     # together: one use's saving counts against another's cost
        support[uses] += left[uses].mul(dearer, axis=0) * part[uses[0]][1]
    record = _change_hands(ctx, "the budget pays", -support, sc.budget_money, with_sales_tax=True)
    e = Economy(ctx)
    return ctx.log("who_pays", incentives_musd=_years(ctx, e, e.dollars(change.paid.sum(axis=1)), digits=1),
                   customers_still_pay_musd=_years(ctx, e, e.dollars((change.change - support).sum(axis=1)), digits=1), **record)


def carbon_payments(ctx):
    """The change in carbon payments, on the bills of whoever buys what contains the carbon (clews->og).

    CLEWS holds the price (EmissionsPenalty in the run) and says how much each final use pays; ``_by_good`` puts it on
    the goods. The payment is not a cost to the country: the same dollars go where ``carbon_money`` says. Every dollar CLEWS
    counts is collected at the baseline's amounts. Nothing happens when neither run has a carbon price."""
    change = clews_change(ctx)
    if not (change.carbon_total.abs() > 1e-6).any():
        return ctx.log("carbon_payments", skipped=True, reason="no carbon price in either CLEWS run")
    check_choices(ctx.country, change, _where(ctx, change.carbon.columns))
    record = _change_hands(ctx, "carbon payments", change.carbon, ctx.country.scenario.carbon_money)
    left = float((change.carbon_left.abs()).max())
    if left > 0.01 * float(change.carbon_total.abs().max()):
        note(fix(f"up to {left:,.0f} million a year of the carbon payments comes from suppliers that make "
                                 "nothing anybody uses. It is not sent to the economy", "in CLEWS give these suppliers an "
                                 "output that somebody uses, or take their emissions out of the carbon price"))
    return ctx.log("carbon_payments", **record)


def home_fuel_goods(country, uses, good_names, n_goods) -> dict:
    """{final use: columns of the goods people buy its fuel as} for the uses ``home_fuels`` names."""
    names = getattr(country, "home_fuels", None) or {}
    named = [u for u in uses if any(u.startswith(k) for k in names)]
    return industries_behind(names, named, good_names, n_goods, "home_fuels", "goods")


def _split(table, dollars, cols, size):
    """Add dollars to these columns of a yearly table, in proportion to their size."""
    s = size[:, cols]
    table[:, cols] += (dollars / s.sum(axis=1))[:, None] * s


# --- 5. back to CLEWS: demand -------------------------------------------------------------------------------

def adults_ratio(ctx) -> np.ndarray:
    """Adults in the policy run / in the base run, by model year. OG's amounts are per adult, and the health
    connection changes how many there are, so totals need this. One everywhere when the population is the same."""
    T, base = int(ctx.og_reform.T), np.asarray(_before(ctx).g_n, dtype=float)
    policy = ctx.reform_tpi.get("g_n")
    if policy is None:
        if ctx.extras.get("health_shock") is not None:
            raise ValueError("the policy run does not say how many adults it has (g_n); solve it again")
        return np.ones(T)
    more = (1.0 + np.asarray(policy, dtype=float)[:T - 1]) / (1.0 + base[:T - 1])
    return np.concatenate([[1.0], np.cumprod(more)])


def demand_ratios(ctx) -> dict:
    """{final use: policy / base, by model year}: the output of the industries behind each use, valued at
    base prices, or the electricity homes buy. Totals, not amounts per adult. What an industry sells because
    CLEWS itself ordered it (``power_build``: plants, less coal) is not a demand on CLEWS, so it is left out.
    A use that ``use_map`` marks as not moved by the economy keeps its demand: 1 in every year."""
    if ctx.reform_tpi is None:
        raise ValueError("demand goes back to CLEWS after the policy run is solved")
    b, r = ctx.base_tpi, ctx.reform_tpi
    T = int(ctx.og_reform.T)
    where = _where(ctx, clews_change(ctx).demand.columns)
    _, good = _electricity(ctx)
    p_m = np.asarray(b["p_m"])[:T]
    base, policy = (p_m * np.asarray(x["Y_m"])[:T] for x in (b, r))
    policy = policy - p_m * ctx.extras.get("money", {}).get("units_sold", 0.0)
    out = {}
    for use, w in where.items():
        if w == HOME_ELECTRICITY and good is not None:
            out[use] = np.asarray(r["C_i"])[:T, good] / np.asarray(b["C_i"])[:T, good]
        else:
            cols = list(range(base.shape[1])) if w == HOME_ELECTRICITY else w
            out[use] = policy[:, cols].sum(axis=1) / base[:, cols].sum(axis=1)
    adults = adults_ratio(ctx)
    still = {use for use in out if _named(ctx.country.use_map, use) == NOT_MOVED}
    return {use: np.ones(T) if use in still else x * adults for use, x in out.items()}


def emit_demand(ctx):
    """How demand for each final use moves with the economy (og->clews). The ratios are against the CLEWS
    BASE run's demand, so a second round replaces the first instead of adding to it."""
    ratios = demand_ratios(ctx)
    start, T = int(ctx.country.scenario.og_start_year), int(ctx.og_reform.T)
    names = ("SpecifiedAnnualDemand", "AccumulatedAnnualDemand")
    inputs = clews_costs.read_inputs(clews_costs.run_inputs_file(ctx.country.scenario.base_dir), set(names))
    rows = [{"use": use, "parameter": name, "year": year, "base_demand": v, "ratio": float(ratios[use][year - start]),
             "demand": v * float(ratios[use][year - start])}
            for name in names for (_, use, year), v in sorted(inputs[name][1].items())
            if v and use in ratios and 0 <= year - start < T]
    ctx.clews_inputs["DemandByUse"] = {"region": ctx.country.clews_region, "rows": rows}
    mean = {u: round(100 * (float(np.mean(ratios[u][:10])) - 1), 3) for u in ratios}
    return ctx.log("emit_demand", first_ten_years_pct=mean)


# --- 6. back to CLEWS: the interest rate --------------------------------------------------------------------

def emit_interest_rate(ctx, years: int = 10):
    """The change in OG's interest rates, added to the rates of the CLEWS base run (og->clews).

    CLEWS has two. ``DiscountRateIdv`` sets what a plant costs each year, so it decides between plants and fuel: it
    gets the change in what firms pay for equipment (``r``), worked out for each supplier's life (``plant_rates``).
    ``DiscountRate`` only weighs one year against another: it gets the change in what savers earn (``r_p``).

    Only the change is sent. The level of the two rates answers different questions, and CLEWS's base run
    keeps its own: replacing the level in the policy run alone would make the two CLEWS runs differ for a
    reason that has nothing to do with the policy. It starts from the base run's rate, so a second round
    replaces the first instead of adding to it."""
    if ctx.reform_tpi is None:
        raise ValueError("the interest rate goes back to CLEWS after the policy run is solved")
    d = clews_costs.read_inputs(clews_costs.run_inputs_file(ctx.country.scenario.base_dir), set(),
                                {"DiscountRate", "DiscountRateIdv"})
    default, by_region = d["DiscountRate"]
    now = next(iter(by_region.values()), default)
    if not now:
        return ctx.log("emit_interest_rate", skipped=True, reason="the CLEWS base run has no DiscountRate")
    r, b = (np.asarray(x["r_p"])[:years] for x in (ctx.reform_tpi, ctx.base_tpi))
    move = float(np.mean(r) - np.mean(b))
    ctx.clews_inputs["DiscountRate"] = {
        "region": ctx.country.clews_region, "rate": now + move, "base": now, "key": "r_p",
        "convention": f"rate of the CLEWS base run ({now:g}) plus OG's change in the market return "
                      f"({move:+.6f}, first {years} years)"}
    change = clews_change(ctx)
    before, after = plant_rates(ctx, change), plant_rates(ctx, change, ctx.reform_tpi)
    plants = {t.Index: t.rate + after[t.Index] - before[t.Index] for t in change.terms.itertuples()}
    ctx.clews_inputs["DiscountRateIdv"] = {
        "region": ctx.country.clews_region, "rate": change.clews_rate(), "by_supplier": plants,
        "base": {t.Index: t.rate for t in change.terms.itertuples()},
        "convention": "the supplier's rate in the CLEWS base run plus the change in what OG's firms pay for equipment"}
    moves = [plants[t.Index] - t.rate for t in change.terms.itertuples()]
    return ctx.log("emit_interest_rate", clews_base_rate=now, change=move, clews_discount_rate=now + move,
                   clews_plant_rate=change.clews_rate(), largest_change_for_plants=max(moves, key=abs, default=0.0),
                   og_level_for_comparison=float(np.mean(b)))
