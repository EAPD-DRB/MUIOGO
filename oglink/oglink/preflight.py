"""The preflight report (docs/preflight.md): what a CLEWS case and an OG model can do together, before anything is solved.

It answers four questions for any pair of models:

  * can they run together, and if not, what stops them
  * which of the eight connections work, work in part or are left out, and how much money each one moves
  * whether the two describe the same country today and in its growth
  * what to do next: run, connect the two first (``oglink connect``), or give one of them a better number

With a solved OG baseline it goes through the run itself (``experiments.coupled``) with an economy that does not react, so the
report and a run cannot disagree. Without one it reads the OG model's files, and says what it could not check.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
from dataclasses import replace
from pathlib import Path

import numpy as np

from . import (
    clews_parts,
    connections,
    experiments,
    framework,
    linked,
    registry,
    runtime,
)
from .fixes import SETTINGS_FILE, command, fix, noted, setting, split
from .loop_page import HOLD, _plain

WORKS, PARTLY, OUT, UNUSED, UNKNOWN = "works", "in part", "left out", "not used", "not checked"
TO_OG, TO_CLEWS = "What the plan does to the economy", "What the economy does to the plan"
CONNECTIONS = {                                             # the channel's name in a run: (direction, name for a person, what it does)
    "service_costs": (TO_OG, "Cost of supply", "When the plan makes a service dearer, the industry behind it needs more work and equipment. Its prices go up."),
    "power_build": (TO_OG, "Power plant spending", "New plants and lines take steel, machines and builders that the rest of the economy could use."),
    "power_capital": (TO_OG, "Capital intensity", "Wind and solar need more equipment and fewer workers and less fuel. The electricity industry changes the same way."),
    "health": (TO_OG, "Air pollution", "Less smoke means fewer deaths and fewer days lost to illness."),
    "carbon_payments": (TO_OG, "Carbon price", "A carbon price in CLEWS raises what customers pay. The government gets the money."),
    "who_pays": (TO_OG, "Subsidies", "The cost can go to customers' bills, to the government's budget, or to both."),
    "emit_interest_rate": (TO_CLEWS, "Interest rate", "When borrowing gets dearer or cheaper in the economy, so does every plant that CLEWS can build."),
    "emit_demand": (TO_CLEWS, "Production and consumption", "When industries and homes grow more or less than before, CLEWS has to supply more or less.")}
SETTINGS, CLEWS, OG, BOTH = "settings", "CLEWS", "OG", "both"
SMALL = 0.01                # a part of all costs in CLEWS that needs no word
COST_OF_GDP = (0.01, 0.40)  # what CLEWS covers costs a country between these parts of its GDP. Outside them, look at the units
FEW_YEARS = 20              # CLEWS runs that end sooner after the economy's first year say little about building plants
TEMPLATE = Path(__file__).with_name("data") / "preflight_page.html"


class Report:
    """What was found. ``stops``: a run is not possible; ``looks``: it is, and a person should look first."""

    def __init__(self, country):
        self.country, self.stops, self.looks = country, [], []
        self.cells = {k: {"state": UNKNOWN, "why": "", "fix": "", "flow": None} for k in CONNECTIONS}
        self.about, self.same, self.linked, self.prices_differ = {}, [], None, False

    def stop(self, text, side=None):
        self._add(self.stops, text, side)

    def look(self, text, side=None):
        self._add(self.looks, text, side)

    @staticmethod
    def _add(to, text, side):
        problem, solution = split(text)
        if all(problem != x["problem"] for x in to):
            to.append({"side": side or (SETTINGS if SETTINGS_FILE in solution else CLEWS), "problem": problem, "fix": solution})

    def cell(self, name, state, text=""):
        problem, solution = split(text)
        self.cells[name].update(state=state, why=problem, fix=solution)


# --- looking ------------------------------------------------------------------------------------------------------

def look(country, *, og_baseline=None, out="./oglink_runs/preflight") -> Report:
    from . import parameters
    c, r = country, Report(country)
    c.link_parameters = parameters.resolve(c)
    parts = clews_parts.look(c)
    for text in parts.missing:
        r.stop(text)
    for text in parts.checks:
        r.look(text)
    model, names, electricity = _og_model(r, og_baseline, out)
    ctx = framework.context(c, model) if model else None
    if ctx:
        names = ctx.industry_names or names
        electricity = names[ctx.concordance.energy_industry_index] if names and connections._electricity(ctx)[0] is not None else None
    r.about.update(industries=names, electricity=electricity)
    change = None if parts.missing else _names_and_costs(r, names, electricity)
    if change is not None:
        _plausible(r, change)
    if ctx and ctx.base_tpi is not None and change is not None and not r.stops:
        _try_the_run(r, ctx)
        r.linked = _linked(c, model[2])
        r.same = linked.side_by_side(ctx)
        _same_country(r, ctx)
    _cells(r, ctx, parts, change)
    return r


def _og_model(r, og_baseline, out):
    """(the OG model as ``runtime`` gives it, its industries, the name of its electricity industry); None for what is not known."""
    c = r.country
    try:
        entry = registry.lookup(c, require_env=False)
    except registry.ModelNotInstalledError:
        r.stop(fix(f"the OG model {c.og_repo} is not installed", f"install it on MUIOGO's OG page, or point to a copy you have: python -m oglink "
                   f"models register --path <its folder> --key {c.og_repo}"), OG)
        return None, None, None
    names, electricity = registry.industries(entry)
    try:
        model = (runtime.export_baseline(c, out, runtime.RunnerConfig(og_baseline_run=og_baseline)) if og_baseline
                 else runtime.describe(c, out))
    except registry.OneIndustryError as e:
        r.stop(str(e), OG)
        r.about.update(og_model=entry.key, og_industries=1, og_baseline=og_baseline and os.path.abspath(og_baseline))
        return None, None, None
    except (RuntimeError, ValueError, OSError) as e:
        r.stop(fix(f"the OG model {c.og_repo} could not be read: {e}", "update it on MUIOGO's OG page. The link needs a recent OG-Core"), OG)
        return None, names, electricity
    with open(os.path.join(model[2], "baseline_meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    first, asked = int(meta["start_year"]), int(c.scenario.og_start_year)
    r.about.update(og_model=entry.key, og_start_year=first, og_industries=int(meta["M"]), og_baseline=og_baseline and os.path.abspath(og_baseline))
    if first != asked:
        r.stop(fix(f"the OG model starts in {first}, and the settings say {asked}. All years would be {abs(first - asked)} off",
                   setting(c, og_start_year=first)))
    return model, names, electricity


def _names_and_costs(r, names, electricity):
    """The costs of the CLEWS runs, and every fault in the names that tie them to the OG model."""
    c, said = r.country, io.StringIO()
    n = r.about.get("og_industries") or len(names or [1])
    change = connections._compare(c)
    uses = change.change.columns
    for test in (lambda: connections.electricity_uses(c.use_map, uses, electricity),
                 lambda: connections.industries_behind(c.use_map, uses, names, n),
                 lambda: connections.industries_behind(c.supplier_map, list(c.supplier_map), names, n, "supplier_map")):
        try:
            test()
        except ValueError as e:
            r.stop(str(e))
    try:
        with noted() as notes, contextlib.redirect_stdout(said):
            connections.check_before_run(c, names, electricity)
    except ValueError as e:
        r.stop(str(e))
    for text in notes:
        if not text.startswith("not named in use_map"):       # _plausible says it, with what these uses cost
            r.look(text)
    return change


def _plausible(r, change):
    """What the base run says that cannot be true, or that makes its answer weak."""
    c, start = r.country, int(r.country.scenario.og_start_year)
    years, unit = change.total.index, c.units.clews_money_unit
    r.about.update(clews_years=[int(years.min()), int(years.max())])
    if start not in years:
        return
    cost, gdp = change.base.loc[start], c.gdp_musd / float(c.units.deflator)
    total, own = float(cost.clip(lower=0).sum()), change.supplier_costs.loc[start]
    r.about.update(clews_cost_musd=round(total), clews_cost_pct_gdp=round(100 * total / gdp, 1))
    if not COST_OF_GDP[0] < total / gdp < COST_OF_GDP[1]:
        r.look(fix(f"everything in CLEWS costs {100 * total / gdp:.1f}% of GDP in {start} ({total:,.0f} of {gdp:,.0f} {unit})",
                   "compare the money unit of the CLEWS case with gdp_musd and units.deflator in the settings"), BOTH)
    paid = own[own < -SMALL * total].sort_values()
    if len(paid) and not any(x["problem"].startswith("CLEWS pays these suppliers") for x in r.looks):
        below = [u for u in cost.index if cost[u] < -0.1 * SMALL * total]
        r.look(fix(f"CLEWS pays these suppliers for running: {_amounts(-paid)} in {start}"
                   + (f". So {', '.join(below[:4])} cost{'s' if len(below) == 1 else ''} less than nothing" if below else ""),
                   "if that number only steers CLEWS and nobody is paid, " + setting(c, not_money=[*c.not_money, *paid.index])))
    unnamed = {u: v for u, v in cost.items() if v > SMALL * total and not any(u.startswith(k) for k in c.use_map)}
    if unnamed and c.use_map and r.about.get("og_industries") != 1:           # one industry: there is one place to go
        r.look(fix(f"{100 * sum(unnamed.values()) / total:.0f}% of all costs are spread over the whole economy, because use_map does not name "
                   f"these uses: {', '.join(unnamed)}",
                   "name the industry behind each: " + setting(c, use_map={**c.use_map, **dict.fromkeys(unnamed, "an industry of the OG model")})))
    if years.max() - start < FEW_YEARS:
        r.look(fix(f"CLEWS ends in {years.max()}, {years.max() - start} years after the economy starts. The link holds the average of its last "
                   f"{connections.LAST_YEARS} years after that", f"add years to the CLEWS case, to {start + 25} or later"), CLEWS)


def _amounts(series, n=4) -> str:
    return ", ".join(f"{k} ({v:,.0f} million)" for k, v in series.iloc[:n].items()) + (f" and {len(series) - n} more" if len(series) > n else "")


def _try_the_run(r, ctx):
    """The run itself, up to its files, with an economy that does not react. Its own records say what each connection did."""
    def no_reaction(ctx):
        ctx.reform_tpi = {**ctx.base_tpi, "g_n": np.asarray(ctx.og_reform.g_n)}
    try:
        with noted() as notes, contextlib.redirect_stdout(io.StringIO()):
            experiments.coupled(ctx, no_reaction)
    except (ValueError, LookupError, OSError) as e:
        r.stop(str(e))
    for text in notes:
        if text.startswith("CLEWS chose its plants"):               # ``connect`` does this for the whole case (_next)
            r.prices_differ = True
        else:
            r.look(text, BOTH if "two power sectors" in text or "homes pay less" in text else None)


def _linked(c, base_dir) -> str | None:
    """Whether the CLEWS base run is in a case that was linked to this OG baseline: 'yes', 'another baseline', or None."""
    try:
        record = linked.read(_case_dir(c))
    except (ValueError, OSError, TypeError):
        return None
    return "yes" if linked.same_economy(record.get("og_baseline_mark"), linked.mark_of_baseline(base_dir)) else "another baseline"


def _case_dir(c):
    """The MUIOGO case that holds the CLEWS base run, or None."""
    run = Path(c.scenario.base_dir).resolve().parent
    return run.parent.parent if run.parent.name == "res" else None


def _same_country(r, ctx):
    e, apart = connections.Economy(ctx), []
    for row in r.same:
        a, b, today = row["clews"][-1][1], row["og"][-1][1], row["today"]
        row["far"] = bool(max(a / b, b / a) > linked.FAR)
        if row["what"] == "electricity, all of it":
            row["far"] = False                      # vehicles and kitchens that change to electricity: the dollars above it count
            row["inside"] = True                    # part of the row above it, so the page leaves it out
        if row["far"]:
            apart.append(f"{row['what']} ({a:.1f} times in CLEWS, {b:.1f} in the OG model)")
        if today and row["what"] != connections.HOME_ELECTRICITY and today[0] > today[1] > 0:
            r.look(fix(f"serving {row['what']} costs {today[0]:,.0f} million in CLEWS in {e.start}, more than all that this industry sells in the "
                       f"OG model ({today[1]:,.0f})", "check in use_map who buys this; what homes pay themselves, such as fuel for their own cars, "
                       "belongs to the industry that makes it"), SETTINGS)
    if apart:
        r.look(fix(f"growth from {e.start} to {r.same[0]['clews'][-1][0]} is far apart for " + "; ".join(apart),
                   "find out which one is right for this country, and correct the other model. If both are right, the one that lacks the "
                   "reason has to learn it"), BOTH)


# --- the eight connections ------------------------------------------------------------------------------------------

def _cells(r, ctx, parts, change):
    c = r.country
    industry = connections._electricity(ctx)[0] if ctx else None
    ran = {x["channel"]: x for x in ctx.provenance} if ctx else {}
    if ctx:
        for name, rule in (("power_build", connections.power_build_out), ("power_capital", connections.power_capital_out)):
            why = rule(ctx.og_reform, industry)
            r.cell(name, *((OUT, _with_fix(why)) if why else (WORKS,)))
        if r.cells["power_build"]["state"] == OUT and r.cells["power_capital"]["state"] == WORKS:
            r.cell("power_capital", OUT, "it needs the connection for building power plants")
    if change is not None and not any("use_map" in x["problem"] for x in r.stops):
        part = "" if ctx is None or industry is not None else fix(connections.NO_ELECTRICITY + ", so homes' electricity falls on the whole economy",
                                                                 connections.SPLIT_ELECTRICITY)
        if ctx:
            r.cell("service_costs", PARTLY if part else WORKS, part)
            r.cell("emit_demand", PARTLY if part else WORKS, part.replace("homes' electricity falls on", "homes' electricity moves with"))
            r.cell("who_pays", WORKS, "" if c.scenario.budget_pays or c.scenario.incentives else "customers pay everything, unless the scenario says otherwise")
        r.cell("carbon_payments", UNUSED if "carbon price" in parts.leaves_out else WORKS, parts.leaves_out.get("carbon price", ""))
        if ctx or "interest rate" in parts.leaves_out:
            r.cell("emit_interest_rate", OUT if "interest rate" in parts.leaves_out else WORKS, parts.leaves_out.get("interest rate", ""))
        why = parts.leaves_out.get("cleaner air") or _air_out(c)
        if ctx or why:
            r.cell("health", OUT if why else WORKS, why or "")
    for name, record in ran.items():                          # what the run said counts
        if name in CONNECTIONS and record.get("skipped") and r.cells[name]["state"] == WORKS and name != "who_pays":
            r.cell(name, OUT, record["reason"])
    if change is not None:
        _moves(r, ctx, change, ran)


def _with_fix(why):
    return fix(why, connections.SPLIT_ELECTRICITY if why == connections.NO_ELECTRICITY else
               "add fixed_exports to the OG calibration, with an OG-Core that keeps trade by industry" if "fixed_exports" in why else
               "use an OG-Core that holds capital shares by year")


def _air_out(c):
    """Why the health connection cannot be used although CLEWS reports the emissions, or None."""
    from . import air_quality, parameters
    if parameters.get(c, "pm25_source_shares") is None:
        return fix(f"the link has no list of what pollutes the air in {c.name}", "set pm25_shares_area or pm25_source_shares (DATA.md)")
    if air_quality.crf_elasticity(c) is None:
        return fix(f"the link has no number for how deaths follow the air in {c.name}", "set pm25_crf_elasticity (DATA.md)")
    return None if c.gbd_burden_csv else fix(f"no data on deaths from air pollution for {c.name}", "download the GBD table (DATA.md)")


def _moves(r, ctx, change, ran):
    """What each connection carries: with a policy run the change by year, without one what stands behind it today, in million dollars."""
    c, start = r.country, int(r.country.scenario.og_start_year)
    gdp = connections.Economy(ctx).gdp if ctx and ctx.base_tpi is not None else None
    if ctx and "clews_change" in ctx.extras:
        change = ctx.extras["clews_change"]                   # with equipment at the economy's price
    if start not in change.total.index:
        return
    policy = c.scenario.base_dir != c.scenario.reform_dir
    carries = {"service_costs": change.change.sum(axis=1), "power_build": change.power_total, "power_capital": change.power_new,
               "carbon_payments": change.carbon_total, "who_pays": change.paid.sum(axis=1)} if policy else {
               "service_costs": change.base.sum(axis=1).loc[[start]], "power_build": change.power_plants.loc[[start]],
               "power_capital": change.power_plants.loc[[start]]}
    for name, series in carries.items():
        s = series.loc[start:] * float(c.units.deflator)
        y = int(s.abs().idxmax())
        if abs(s[y]) >= 0.5:
            r.cells[name]["flow"] = {"policy": policy, "path": [[int(k), round(float(v), 1)] for k, v in s.items()], "musd": round(abs(float(s[y])), 1),
                                     "year": y, "pct_gdp": None if gdp is None else round(100 * abs(float(s[y])) / float(gdp[y - start]), 2)}
    r.cells["health"]["air_pct"] = round(100 * ran["health"]["air_change"], 1) if "air_change" in ran.get("health", {}) else None
    for record in ran.values():
        if "power_plants_today_musd" in record:
            r.about["power_sector_today_musd"] = record["power_plants_today_musd"]


# --- what to do ------------------------------------------------------------------------------------------------------

def result(r) -> dict:
    """The report as plain data: for the page, for MUIOGO and for an assistant."""
    states = [x["state"] for x in r.cells.values()]
    limits = [f"{states.count(s)} {s}" for s in (PARTLY, OUT, UNUSED, UNKNOWN) if s in states]
    verdict = "not ready" if r.stops else "ready"
    text = (f"Not ready: {len(r.stops)} thing{'s' if len(r.stops) > 1 else ''} to fix first" if r.stops else
            f"Ready: {states.count(WORKS)} of {len(states)} connections work" + (f", {', '.join(limits)}" if limits else "")
            + (f". {len(r.looks)} thing{'s' if len(r.looks) > 1 else ''} to look at" if r.looks else ""))
    return {"country": r.country.name, "clews_base": str(r.country.scenario.base_dir), "verdict": verdict, "text": text, **r.about, "linked": r.linked,
            "base_run": Path(r.country.scenario.base_dir).resolve().parent.name, "policy_run": None if r.country.scenario.reform_dir
            == r.country.scenario.base_dir else Path(r.country.scenario.reform_dir).resolve().parent.name,
            "budget_pays": bool(r.country.scenario.budget_pays), "policy": None if r.country.scenario.reform_dir == r.country.scenario.base_dir else str(r.country.scenario.reform_dir),
            "connections": [{"id": k, "to": "economy" if CONNECTIONS[k][0] == TO_OG else "plan", "direction": CONNECTIONS[k][0], "name": CONNECTIONS[k][1], "does": CONNECTIONS[k][2], **v} for k, v in r.cells.items()],
            "same_country": r.same, "steps": _steps(r)}


DONE, NEXT, CAN, WAITS = "done", "next", "can wait", "not yet"


def _steps(r) -> list:
    """The way to a good run, always the same five steps: [{"id", "name", "state", "do", "why", "items": [{"side", "problem", "fix"}], "command"}].
    One is the ``next``; improving a calibration ``can wait``: it makes the answer better, and a run works without it."""
    c, case, baseline = r.country, _case_dir(r.country), r.about.get("og_baseline")
    has_policy = c.scenario.reform_dir != c.scenario.base_dir
    base, policy = (Path(x).resolve().parent.name for x in (c.scenario.base_dir, c.scenario.reform_dir))
    steps = []

    def add(key, name, done, do, why="", items=(), command=None):
        steps.append({"id": key, "name": name, "state": DONE if done else WAITS, "do": do, "why": why, "items": list(items), "command": command})
    add("fix", "Fix errors", not r.stops, "Fix what stops a run", "", r.stops)
    add("economy", "Solve economy", bool(baseline), "Solve the economy's baseline", "On MUIOGO's OG page, or with the model's own example. Then make this check again with --og-baseline.")
    items = [x for x in r.looks if "oglink match" not in x["fix"]]                       # connecting the two does that too
    items += [{"side": OG, "problem": x["why"], "fix": x["fix"]} for x in {
        x["fix"]: x for x in r.cells.values() if x["state"] in (OUT, PARTLY) and "calibration" in x["fix"]}.values()]
    add("improve", "Improve data", not items, "Improve the two models", "A run works without this, and the answer is better with it. Change the CLEWS case before you "
        "connect the two." if items else "", items)
    add("connect", "Connect", r.linked == "yes", "Connect the two models",
        ("This case was connected to another baseline. " if r.linked else "Equipment has another price in CLEWS than in this economy. " if r.prices_differ else "")
        + "This makes a copy of the case in which both models use one price of equipment and one past. Your case does not change.",
        command=None if case is None or not baseline or r.stops else f"{command('connect')} --country {c.og_repo} --case '{case.name}' --base '{base}'"
        + (f" --policies '{policy}'" if has_policy else "") + f" --og-baseline '{baseline}'")
    ready = r.linked == "yes"
    name, then = case and case.name + ("" if ready else "_linked"), policy + ("" if ready else linked.ENDING) if has_policy else "<policy run>"
    add("run", "Run", False, "Run", "" if ready or not case else "In the connected case, once it is there.", command=None if not baseline or r.stops else (
        f"{command('simulate')} --case '{name}' --clews '{then}'" if case else
        f"python -m oglink run coupled --country {c.og_repo} --clews-base '{c.scenario.base_dir}' --clews-reform "
        + (f"'{c.scenario.reform_dir}'" if has_policy else "<csv folder of a policy run>") + f" --og-baseline '{baseline}'"))
    if items:
        steps[2]["state"] = CAN
    next(x for x in steps if x["state"] == WAITS)["state"] = NEXT
    return steps


# --- saying it --------------------------------------------------------------------------------------------------------

def _amount(x) -> str:
    """What a connection carries, in words."""
    f = x["flow"]
    if f:
        return (f"{'up to ' if f['policy'] else 'behind it: '}{f['musd']:,.0f} million dollars in {f['year']}"
                + (f" ({f['pct_gdp']:.1f}% of GDP)" if f["pct_gdp"] is not None else ""))
    return f"particles in the air {x['air_pct']:+.1f}% in the first ten years" if x.get("air_pct") is not None else ""


MARK = {WORKS: "yes", PARTLY: "part", OUT: "no", UNUSED: "-", UNKNOWN: "?"}


def _sentence(text) -> str:
    return text[:1].upper() + text[1:]


def tell(d) -> None:
    print(f"\n{d['country']}: {d['text']}")
    if "clews_cost_musd" in d:
        print(f"  CLEWS covers {d['clews_years'][0]} to {d['clews_years'][1]} and costs {d['clews_cost_pct_gdp']}% of GDP. The OG model "
              f"{d.get('og_model', '')} has " + ("one industry" if d.get("og_industries") == 1 else f"{d.get('og_industries', '?')} industries, "
              + (f"with {d['electricity']} on its own" if d["electricity"] else "none of them electricity alone")))
    for direction in (TO_OG, TO_CLEWS):
        print(f"\n{direction}")
        for x in d["connections"]:
            if x["direction"] == direction:
                print(f"  {MARK[x['state']]:5}{x['name']:33}" + ". ".join(_sentence(t) for t in (_amount(x), x["why"]) if t))
    if d["same_country"]:
        a, b = (d["same_country"][0]["clews"][i][0] for i in (0, -1))
        print(f"\nThe same country? Growth from {a} to {b} in each model's own baseline (2 = twice as much)\n  {'':48}{'CLEWS':>7}{'OG':>7}")
        for x in d["same_country"]:
            print(f"  {x['what'][:47]:48}{x['clews'][-1][1]:7.1f}{x['og'][-1][1]:7.1f}" + ("   <- far apart" if x["far"] else ""))
    print("\nWhat to do")
    for i, s in enumerate(d["steps"], 1):
        if s["state"] == DONE:
            print(f"  {i}. {s['name']} (done)")
            continue
        print(f"  {i}. {s['do']} ({s['state']})" + (f". {s['why']}" if s["why"] and s["state"] != WAITS else ""))
        for x in s["items"]:
            problem = re.sub(r"\n\s*", "\n       ", x["problem"])
            print(f"     - {_sentence(problem)}" + (f"\n       fix: {x['fix']}" if x["fix"] else ""))
        if s["command"]:
            print(f"     {s['command']}")


def save(d, folder) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_plain(d), indent=1, allow_nan=False)
    (folder / "preflight.json").write_text(text, encoding="utf-8")
    page = TEMPLATE.read_text(encoding="utf-8")
    assert page.count(HOLD) == 1
    (folder / "preflight.html").write_text(page.replace(HOLD, text.replace("<", "\\u003c")), encoding="utf-8")
    return folder / "preflight.html"


def preflight(args):
    """``oglink preflight``."""
    from .country import resolve_country
    from .writeback import find_case
    c = resolve_country(args.country, config_file=args.countries)
    base, policy = args.clews_base, args.clews_reform
    if args.case:
        res = find_case(args.case, args.datastorage) / "res"
        base, policy = (str(res / x / "csv") if x else None for x in (args.base, args.policy))
    if not base:
        raise ValueError("name the CLEWS base run: --case and --base, or --clews-base with its csv folder")
    if gone := [d for d in (base, policy) if d and not os.path.isdir(d)]:
        raise ValueError(fix(f"no results in {', '.join(gone)}", "solve the run in MUIOGO first"))
    c = clews_parts.with_its_grid(replace(c, scenario=replace(c.scenario, base_dir=base, reform_dir=policy or base)), base)
    out = Path(args.out).resolve() / c.og_repo
    baseline = args.og_baseline
    if baseline is None:
        with contextlib.suppress(ValueError, OSError):                  # the economy that a linked case was linked to
            baseline = next((d for d in [linked.read(Path(base).resolve().parents[2])["og_baseline"]] if os.path.isdir(d)), None)
    d = result(look(c, og_baseline=baseline, out=str(out)))
    tell(d)
    print(f"\nThe same as a page: {save(d, out)}")
    if d["verdict"] != "ready":
        raise SystemExit(1)
    return d


def add_command(sub):
    p = sub.add_parser("preflight", help="before any run: can this CLEWS case and this OG model work together, how well, and what to do first",
                       description=__doc__.split("\n\n")[0])
    p.add_argument("--country", required=True)
    p.add_argument("--countries", default=None, help="countries JSON, as for the run command")
    p.add_argument("--case", default=None, help="the CLEWS case in MUIOGO")
    p.add_argument("--base", default=None, help="its solved base run")
    p.add_argument("--policy", default=None, help="a solved policy run in the same case; without one the report is about the base run")
    p.add_argument("--clews-base", default=None, help="instead of --case and --base: the csv folder of the base run")
    p.add_argument("--clews-reform", default=None, help="the csv folder of the policy run")
    p.add_argument("--og-baseline", default=None, help="the solved OG baseline run folder; with it the report compares the two models")
    p.add_argument("--datastorage", default=None, help="DataStorage holding the case")
    p.add_argument("--out", default="./oglink_runs/preflight")
