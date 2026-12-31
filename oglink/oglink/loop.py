"""Repeat a coupled run until the electricity (and everything else) CLEWS plans for is what the economy wants.

One round is one coupled run (``cli.run_pass``): read the CLEWS plan, solve the policy in the OG model, compare. When the
economy wants another demand than the plan serves, CLEWS makes a new plan for that demand and the next round starts. The base
run of each model is solved once and never changes, and both models look at all years at once.

Every new plan starts from the policy run as the user made it, in a copy of the case that is made again each time. So a
round replaces the one before it and nothing adds up. ``loop.html`` in the output folder shows the rounds as they happen.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import time
from dataclasses import replace
from functools import partial
from pathlib import Path

import numpy as np

from . import clews_case, clews_costs, clews_parts, connections, lcoe, match, measures
from .fixes import fix, repeat_runs
from .loop_page import Page
from .muiogo_client import NoSolution, apply_via_muiogo, is_running

DEMANDS = {"SpecifiedAnnualDemand", "AccumulatedAnnualDemand"}
SAME_RATE = 0.1         # points: interest rates closer than this do not call for a new plan
NO_BETTER = 0.9         # a round helps when it leaves less than this part of the best distance so far
_STEP = re.compile(r"\bit\s*(\d+) \| dist ([-+.\deE]+|nan|inf) -> thr ([-+.\deE]+)|Iteration:\s*(\d+)|Distance:\s*([-+.\deE]+|nan|inf)")


# --- how far apart the two models are -----------------------------------------------------------------------

def demand_in(csv_dir) -> dict:
    """{(final use, parameter, year): demand} that a CLEWS run was solved for."""
    tables = clews_costs.read_inputs(clews_costs.run_inputs_file(csv_dir), DEMANDS)
    return {(use, name, year): v for name in DEMANDS for (_, use, year), v in tables[name][1].items() if v}


def demand_gap(rows, planned) -> dict:
    """{final use: {year: % by which the economy wants more (or less) than the plan serves}}."""
    out = {}
    for r in rows:
        have = planned.get((r["commodity"], r["parameter"], r["year"]))
        if have:
            out.setdefault(r["commodity"], {})[r["year"]] = 100.0 * (r["demand"] / have - 1.0)
    return out


def keep_what_agrees(rows, planned, limit) -> list:
    """The rows with the demand to send. A final use that is within the goal in every year keeps the demand of the plan: it needs no
    change, and CLEWS often has no room for one (limits set to the growth of the original demand)."""
    far = {use for use, by in demand_gap(rows, planned).items() if max(map(abs, by.values())) > limit}
    return [r if r["commodity"] in far else {**r, "demand": planned.get((r["commodity"], r["parameter"], r["year"]), r["demand"])} for r in rows]


def raised(rows, first) -> str:
    """The final uses for which more is asked than in the policy run itself, the largest increase first."""
    up = sorted(((max(by.values()), use, max(by, key=by.get)) for use, by in demand_gap(rows, first).items()), reverse=True)
    return ", ".join(f"{use} +{v:.1f}% ({year})" for v, use, year in up if v > 0.05) or "none"


def largest(gap) -> tuple:
    """(% by which the economy wants more, or less if negative; final use; year) where the two models differ most."""
    return max(((v, use, year) for use, by in gap.items() for year, v in by.items()), key=lambda x: round(abs(x[0]), 6), default=(0.0, None, None))


def in_words(size, use, year) -> str:
    return f"demand is up to {abs(size):.2f}% {'above' if size > 0 else 'below'} the CLEWS plan" + (f" ({use}, {year})" if use else "")


def rate_gap(wanted, csv_dir) -> float:
    """The largest difference, in points, between the interest rates the economy asks for and those of a CLEWS run."""
    names = {"DiscountRate", "DiscountRateIdv"}
    t = clews_costs.read_inputs(clews_costs.run_inputs_file(csv_dir), set(), names)
    if not wanted or not names <= set(t):
        return 0.0
    plant, years = t["DiscountRateIdv"], t["DiscountRate"]
    has = {c: plant[1].get(("RE1", c), plant[0]) for c in wanted if c} | {None: next(iter(years[1].values()), years[0])}
    return 100.0 * max(abs(v - has[c]) for c, v in wanted.items())


def stuck(distances) -> bool:
    """Two rounds in a row that brought the models no closer: more rounds will not help."""
    d = distances
    return len(d) >= 3 and all(d[i] >= NO_BETTER * min(d[:i]) for i in (-1, -2))


def after_one_pass(ctx) -> str | None:
    """What a single coupled run should say: how far the CLEWS plan is from what the economy wants."""
    rows = (ctx.clews_inputs.get("DemandByUse") or {}).get("rows")
    sc = ctx.country.scenario
    if not rows:
        return None
    base, planned = demand_in(sc.base_dir), demand_in(sc.reform_dir)
    rows = [{**r, "commodity": r["use"]} for r in rows]
    own = {k[0] for k, v in planned.items() if abs(v - base.get(k, 0.0)) > 1e-6 * v}     # the policy moves these itself
    size, use, year = largest(demand_gap([r for r in rows if r["use"] not in own], planned))
    if abs(size) <= 1.0:
        return None
    return fix(f"The two models do not agree yet: {in_words(size, use, year)}",
               "to let the two models agree, " + repeat_runs(ctx.country, sc.base_dir, sc.reform_dir))


# --- what the page shows ------------------------------------------------------------------------------------

def power_plants(country, case_dir, csv_dir) -> tuple:
    """({year: capacity of the plants that feed the grid and run}, its unit in the case)."""
    codes = set(lcoe.supply_codes(getattr(country, "busbar_electricity", None)))
    try:
        made, used, size = (lcoe._read_long(csv_dir, s) for s in (lcoe.PROD_STEM, lcoe.USE_STEM, "TotalCapacityAnnual"))
    except (FileNotFoundError, ValueError, KeyError):
        return {}, ""
    feed, take = (set(x[x["f"].isin(codes) & (x["v"] > 1e-9)]["t"]) for x in (made, used))
    units = {t["Tech"]: t.get("CapUnitId") for t in clews_case.read_json(Path(case_dir) / "genData.json").get("osy-tech", [])}
    here = {units.get(t) or "" for t in feed - take}
    return size[size["t"].isin(feed - take)].groupby("y")["v"].sum().to_dict(), here.pop() if len(here) == 1 else ""


TO_THE_ECONOMY, THE_ECONOMY, TO_CLEWS = "CLEWS \u2192 economy", "What the economy does", "Economy \u2192 CLEWS"
ROWS = [                                                    # group, row, name, unit, digits, only shown when it is on
    (TO_THE_ECONOMY, "plants", "Power plants in the plan", "GW", 1, False),
    (TO_THE_ECONOMY, "service_costs", "Cost of the plan, a year", "bn $", 1, False),
    (TO_THE_ECONOMY, "power_build", "Spent on plants and lines", "bn $", 1, False),
    (TO_THE_ECONOMY, "power_capital", "of that, to build them", "bn $", 1, False),
    (TO_THE_ECONOMY, "who_pays", "Paid by the public budget", "bn $", 1, True),
    (TO_THE_ECONOMY, "carbon_payments", "Carbon payments", "bn $", 1, True),
    (TO_THE_ECONOMY, "health", "Lives saved, cleaner air", "a year", 0, True),
    (THE_ECONOMY, "price", "Electricity price, homes", "%", 1, False),
    (THE_ECONOMY, "gdp", "GDP", "%", 2, False),
    (TO_CLEWS, "emit_demand", "Electricity homes use", "%", 1, False),
    (TO_CLEWS, "emit_interest_rate", "Interest rate", "points", 2, False)]


def carried(record, last_year) -> dict:
    """What one connection sent this round, for the page: {"path": [[year, value], ..]}, or why it is off."""
    if record.get("skipped"):
        return {"off": record["reason"].split(":")[0].split(" (")[0]}
    name = record["channel"]
    if name == "run_check":
        return {"ok": bool(record["valid"])}
    key, times = {"service_costs": ("sent_musd", 0.001), "power_build": ("plants_and_lines_musd", 0.001),
                  "power_capital": ("plants_and_lines_musd", 0.001), "who_pays": ("moved_musd", -0.001),
                  "carbon_payments": ("moved_musd", 0.001), "health": ("mortality_deaths_by_year", -1)}.get(name, (None, 0))
    return {"path": [[int(y), round(times * v, 4)] for y, v in record[key].items() if int(y) <= last_year]} if key in record else {}


def answers(ctx, last_year) -> dict:
    """What the economy did, by year, against the OG baseline: {row: {"path": ..}}."""
    b, p, start = ctx.base_tpi, ctx.reform_tpi, int(ctx.country.scenario.og_start_year)
    n = last_year - start + 1
    adults = connections.adults_ratio(ctx)[:n]

    def path(values):
        return {"path": [[start + i, round(float(v), 4)] for i, v in enumerate(values)]}

    def change(x, y, times=1.0):
        return path(100.0 * (np.asarray(x)[:n] / np.asarray(y)[:n] * times - 1.0))
    tax = connections._before(ctx).tau_c
    out = {"gdp": change(measures.gdp(p, b, tax, n), measures.gdp(b, b, tax, n), adults), "emit_interest_rate": path(100.0 * (np.ravel(p["r"])[:n] - np.ravel(b["r"])[:n]))}
    _, good = connections._electricity(ctx)
    if good is not None:
        out["price"] = change(measures.price_paid(p, ctx.og_reform.tau_c, good, n), measures.price_paid(b, tax, good, n))
        out["emit_demand"] = change(np.asarray(p["C_i"])[:, good], np.asarray(b["C_i"])[:, good], adults)
    return out


class _OGLog:
    """Reads a solve's log while it grows: the error after each step, of the last thing it solves."""

    def __init__(self, path):
        self.path, self.at, self.errors, self.limit, self.since = path, 0, [], None, time.time() - 2

    def __call__(self):
        try:
            if os.path.getmtime(self.path) < self.since:    # left by an earlier run in the same folder
                return {}
            with open(self.path, encoding="utf-8", errors="replace") as f:
                f.seek(self.at)
                text = f.read()
        except OSError:
            return {}
        cut = text.rfind("\n") + 1                          # leave a half-written line for the next time
        self.at += len(text[:cut].encode("utf-8"))
        for m in _STEP.finditer(text[:cut]):
            step, error = m[1] or m[4], m[2] or m[5]
            if step == "1":
                self.errors = []
            if m[3]:
                self.limit = float(m[3])
            if error and np.isfinite(float(error)):
                self.errors.append(float(error))
        return self.how_far()

    def how_far(self) -> dict:
        """The part of the way from the first error to the limit, counted in powers of ten."""
        if not self.errors:
            return {}
        first, now, limit = self.errors[0], self.errors[-1], self.limit
        if not limit or first <= limit:
            return {"stage": f"step {len(self.errors)}", "part": 0.02}
        part = np.log(first / max(now, limit)) / np.log(first / limit)
        return {"stage": f"step {len(self.errors)}", "part": round(float(min(1.0, max(0.02, part))), 3)}


def _clews_stage(folder, since):
    """How far MUIOGO is with a CLEWS run, from the files it has written. It keeps the solver's own messages to the end."""
    last = {"size": -1}

    def look():
        def fresh(name):
            p = folder / name
            try:
                s = p.stat()
            except OSError:
                return None
            return s.st_size if s.st_mtime >= since else None
        problem = fresh("lp.lp")
        same, last["size"] = problem == last["size"], problem
        stage, part = (("reading the answer", 0.9) if fresh("results.txt") else ("solving", 0.6) if problem and same
                       else ("writing the problem", 0.3) if problem or fresh("data.txt") else ("copying the case", 0.1))
        return {"stage": stage, "part": part}
    return look


# --- the loop -----------------------------------------------------------------------------------------------

MEASURES = "Now measuring what each connection adds"


def run_loop(args, *, solve_reform=None):
    """``solve_reform`` replaces the link's own OG solve (runtime.solve_reform)."""
    from . import cli, runtime
    from .country import resolve_country
    from .writeback import feedback, find_case

    country = resolve_country(args.country, config_file=args.countries)
    case_dir = find_case(args.case, args.datastorage)
    base, policy = args.base_caserun, args.policy_caserun
    if policy == base and not (getattr(args, "og_reform", None) or getattr(args, "og_changes", None)):
        raise ValueError(fix("there is no policy: the policy run is the base run, and no reform of the OG model is given",
                             "name another policy run, or give a reform with --og-reform"))
    base_csv, first = (str(case_dir / "res" / r / "csv") for r in (base, policy))
    plan = os.path.abspath(args.start_plan) if args.start_plan else first
    missing = [d for d in (base_csv, first, plan) if not os.path.isdir(d)]
    if missing:
        raise ValueError(fix(f"no results in {missing}", "solve these runs in MUIOGO first"))
    country = clews_parts.with_its_grid(country, base_csv)
    copy = args.copy_name or f"{args.case}_loop"
    if (case_dir.parent / copy).exists() and not args.replace_copy:
        raise ValueError(fix(f"the copy {copy} exists already", "add --replace-copy to make it again, or choose another --copy-name"))
    if not is_running(args.muiogo_url):
        raise ValueError(fix(f"MUIOGO does not answer at {args.muiogo_url}, and it solves CLEWS for the next rounds",
                             "start MUIOGO, or give its address with --muiogo-url"))
    scenario = clews_case.select_write_scenario(clews_case.read_active_scenario_order(case_dir, policy), None)
    past = _own_past(country, case_dir, base_csv, scenario) if policy == base else []
    out = Path(args.out).resolve()
    start, end = int(country.scenario.og_start_year), max(clews_case.read_case_years(case_dir))
    names = {c["Comm"]: re.split(r"[;\[(.]", c.get("Desc") or c["Comm"])[0].strip()[:60]
             for c in clews_case.read_json(case_dir / "genData.json").get("osy-comm", [])}
    base_plants, unit = power_plants(country, case_dir, base_csv)
    page = Page(out, title=getattr(args, "title", None) or policy, country=country.name, limit=args.close_enough, most=args.rounds,
                rows=[(*row[:3], unit or row[3], *row[4:]) if row[1] == "plants" else row for row in ROWS])
    print(f"Watch it: {page.path.as_uri()}", flush=True)
    kept = {}

    def baseline(c, _):                                     # solved or read once, for all rounds
        if not kept:
            kept["it"] = runtime.export_baseline(c, str(out), runtime.config(args))
        return kept["it"]

    distances, record = [], {"case": args.case, "base": base, "policy": policy, "close_enough_pct": args.close_enough, "rounds": []}
    try:
        for k in range(1, args.rounds + 1):
            folder = out / f"round{k}"
            print(f"\n=== Round {k} of at most {args.rounds}: the economy with this CLEWS plan ===", flush=True)
            asked = demand_in(plan)
            page.start_round(k)
            now, _ = power_plants(country, case_dir, plan)
            if now:
                page.cells({"plants": {"path": [[int(y), round(now[y] - base_plants.get(y, 0.0), 2)] for y in sorted(now) if y >= start]}})
            one = argparse.Namespace(**{**vars(args), "out": str(folder), "clews_base": base_csv, "clews_reform": plan, "clews_run": None,
                                          "each_channel": False})
            with page.watch(_OGLog(folder / args.experiment / "reform" / "solve.log")):
                ctx = cli.run_pass(one, export_baseline=baseline, solve_reform=solve_reform,
                                   listen=lambda rec: page.cells({rec["channel"]: carried(rec, end)}))
            found = answers(ctx, end)
            page.cells(found)
            record["answer"] = {row: cell["path"] for row, cell in found.items()}
            page.step("compare")
            if not ctx.clews_inputs.get("DemandByUse"):
                raise ValueError(f"the experiment {args.experiment} sends no demand back to CLEWS, so there is nothing to repeat")
            changes, rows, rates = feedback(folder / args.experiment, country, case_dir, policy, scenario, args.demand,
                                            send=lambda wanted, asked=asked: keep_what_agrees(wanted, asked, args.close_enough))
            gap = demand_gap(rows, asked)
            size, use, year = largest(gap)
            points = rate_gap(rates, plan)
            distances.append(abs(size))
            settled = abs(size) <= args.close_enough and points <= SAME_RATE
            page.end_round(gap=round(size, 3), use=names.get(use, use), year=year)
            record["rounds"].append({"round": k, "clews_plan": plan, "folder": str(folder / args.experiment), "gap_pct": size,
                                     "use": use, "year": year, "interest_rates_points": points})
            _save(out, record)
            print(f"Round {k}: {in_words(size, use, year)}. Goal: under {args.close_enough:g}%", flush=True)
            if settled or k == args.rounds or stuck(distances):
                break
            if not changes:                                 # back at the demand of the policy run itself
                plan = first
                continue
            patch = {"source": f"oglink loop, round {k}", "case": args.case, "changes": changes + past}
            with open(folder / "clews_patch.json", "w", encoding="utf-8") as f:
                json.dump(patch, f, indent=1)
            print(f"=== CLEWS makes a new plan for that demand ({len(changes)} changes) ===", flush=True)
            run = f"{policy}_LOOP"
            page.step("clews")
            with page.watch(_clews_stage(case_dir.parent / copy / "res" / run, time.time())):
                try:
                    answer = apply_via_muiogo(patch, policy, base_url=args.muiogo_url, solver=args.solver, copy_name=copy,
                                              caserun_name=run, overwrite_copy=args.replace_copy or k > 1)
                except NoSolution as exc:
                    more = raised(keep_what_agrees(rows, asked, args.close_enough), demand_in(first))
                    raise ValueError(fix(f"CLEWS has no plan that meets this demand within its limits. Demand above the policy run: {more}",
                                         "in the CLEWS case, look at the limits (Max Capacity, Max Capacity Investment, Activity Upper "
                                         "Limit) of what supplies these uses and leave room above the demand. If a rule in CLEWS repeats the "
                                         f"demand itself, give the use the value '{connections.NOT_MOVED}' in use_map. The changes are in "
                                         f"{folder / 'clews_patch.json'}")) from exc
            plan = _keep_plan(answer["csv_dir"], case_dir.parent, out / f"round{k + 1}")
        record["settled"] = settled
        if not settled:
            more = f", and the interest rates differ by {points:.2f} points" if points > SAME_RATE else ""
            why = "came no closer in the last two rounds" if stuck(distances) else f"did not settle in {len(distances)} rounds"
            raise ValueError(fix(f"The two models {why}: {in_words(size, use, year)}{more}. By round: "
                                 + ", ".join(f"{d:.2f}%" for d in distances), f"look at {page.path}. If a gap of this size "
                                 "is fine for your question, use --close-enough; more rounds: --rounds"))
    except BaseException as exc:                            # also a stop by the user: the page must not wait for ever
        page.finish("stopped", "Somebody stopped the run." if isinstance(exc, KeyboardInterrupt) else str(exc) or type(exc).__name__)
        _save(out, record)
        raise
    more = getattr(args, "each_channel", False)
    page.finish("settled", None, more and MEASURES)
    record["use_these"] = record["rounds"][-1]
    _save(out, record)
    print(f"\nThe two models agree after round {k}: {in_words(size, use, year)}. Use together\n"
          f"  the economy:  {folder / args.experiment}\n  the CLEWS plan: {plan}\n  the page:     {page.path}")
    if more:
        from . import each_channel
        solve = solve_reform or partial(runtime.solve_reform, cfg=runtime.config(args))
        try:
            each_channel.show(each_channel.run(ctx, kept["it"], solve, str(out / "each_channel"), tell=lambda at: page.then(f"{MEASURES} ({at})")),
                              str(out / "each_channel"))
        finally:
            page.then(None)
    return record


def _own_past(country, case_dir, base_csv, scenario) -> list:
    """Changes that keep the years before the economy starts as the base run built them. A policy run has them from ``match``;
    without a policy in CLEWS every new plan is the base run with another demand, and needs them too."""
    c = replace(country, scenario=replace(country.scenario, base_dir=base_csv, reform_dir=base_csv))
    years = [y for y in clews_case.read_case_years(case_dir) if y < int(country.scenario.og_start_year)]
    return match.past_changes(match.new_capacity(base_csv), connections._compare(c).terms.index, years, scenario)


def _save(out, record):
    with open(out / "loop.json", "w", encoding="utf-8") as f:
        json.dump(record, f, indent=1)


def _keep_plan(csv_dir, storage, folder) -> str:
    """Keep a round's CLEWS plan with the round: the next round makes the copy in MUIOGO again."""
    csv_dir = Path(csv_dir).resolve()
    if storage.resolve() not in csv_dir.parents:
        raise ValueError(fix(f"MUIOGO solved the case in another place ({csv_dir}) than the one the link reads ({storage})",
                             "give the storage of the MUIOGO at --muiogo-url with --datastorage"))
    to = folder / "clews"
    shutil.copytree(csv_dir, to / "csv", dirs_exist_ok=True)
    shutil.copy2(clews_costs.run_inputs_file(str(csv_dir)), to)
    return str(to / "csv")
