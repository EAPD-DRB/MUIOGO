"""A linked baseline: one CLEWS case and one OG baseline that fit each other (docs/linked-baseline.md).

``connect`` makes it once for a country. It copies the case and, in the copy, makes two things the same in both models:

  * what equipment costs its user. All runs get the interest rate at which CLEWS charges what the OG baseline pays.
  * the years before the OG model starts. All runs build then what the base run built.

Both are written in the scenario that all runs share, so a policy made in this case later has them without doing anything.
The case is an ordinary case in MUIOGO. What it was made from is kept in it, in ``oglink/linked.json``. The first case does not
change, and a linked case is never made again over an old one: it holds the policies people made in it.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import io
import itertools
import json
import os
from dataclasses import replace
from pathlib import Path

import numpy as np

from . import (
    clews_case,
    clews_costs,
    clews_parts,
    connections,
    framework,
    match,
    registry,
    runtime,
)
from .fixes import command, fix, noted
from .muiogo_client import (
    apply_via_muiogo,
    delete_run,
    is_running,
    solve_run,
    write_inputs,
)

FILE = "linked.json"
ENDING = "_LINKED"
SAME_PAST = 1e-3            # as a share of the most that any equipment got built in a year
SAME_ECONOMY = 1e-4         # two solves of one economy differ a little, and more between two computers


# --- the record -----------------------------------------------------------------------------------------------

def read(case_dir) -> dict:
    path = Path(case_dir) / "oglink" / FILE
    d = clews_case.read_json(path) if path.is_file() else {}
    if d.get("case") != Path(case_dir).name:            # a copy of a linked case has the record of the case it came from
        raise ValueError(fix(f"{Path(case_dir).name} is not a linked baseline", f"make one with: {command('connect')} --help"))
    return d


def mark_of_inputs(csv_dir) -> str:
    """The same text for the same values that the solver got, whatever their order in the file."""
    return _mark(clews_costs.run_inputs_file(str(csv_dir)))


WORKED_OUT = {"CapitalRecoveryFactor", "PvAnnuity"}     # MUIOGO adds these two to the inputs when it solves


def _mark(path) -> str:
    rows = sorted(f"{name} {key} {v!r}" for name, (default, values) in clews_costs.read_inputs(str(path), None).items() if name not in WORKED_OUT
                  for key, v in values.items() if v != default)
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()[:16]


def solved_as_it_is(url, case_dir, run) -> bool:
    """Whether the results of a run belong to its inputs as they are in MUIOGO now. MUIOGO deletes the results when it starts to solve, and
    keeps what it solves in data_processed.txt; a run that came without that file was solved with the data.txt it came with."""
    folder = Path(case_dir) / "res" / run
    now, kept = folder / clews_costs.RUN_INPUTS, folder / "data_processed.txt"
    solved = next((f.read_bytes() for f in (kept, now) if f.is_file()), None)
    was = solved and _mark(kept if kept.is_file() else now)
    write_inputs(url, Path(case_dir).name, run)
    if was == _mark(now):
        return (folder / "csv").is_dir() and any((folder / "csv").iterdir())
    if solved and not kept.is_file():
        kept.write_bytes(solved)            # until it is solved again, the results still belong to these
    return False


def solve_if_needed(args, case_dir, run) -> None:
    """Solves a run that has no results, or results of other inputs than it has now."""
    if not solved_as_it_is(args.muiogo_url, case_dir, run):
        print(f"CLEWS solves {run}: it was not solved yet, or changed since ...", flush=True)
        solve_run(args.muiogo_url, Path(case_dir).name, run, args.solver)


def need_muiogo(url) -> None:
    if not is_running(url):
        raise ValueError(fix(f"MUIOGO does not answer at {url}, and it solves CLEWS", "start MUIOGO, or give its address with --muiogo-url"))


ADDED_LATER = {"tG1", "budget_balance", "debt_rule"}     # tables a newer link reads too: with them in the mark, older records would fit no baseline


def mark_of_baseline(folder) -> dict:
    """What an OG baseline is known by: its settings and its solution, as the link reads them. ``exact`` is the same text for the same digits.
    ``sizes`` has two sums for every table, so that the same economy, solved again, is known too (same_economy)."""
    h, sizes = hashlib.sha256(), {}
    for name in ("baseline_params.npz", "baseline_solution.npz"):
        with np.load(os.path.join(folder, name), allow_pickle=False) as z:
            for k in sorted(set(z.files) - ADDED_LATER):
                h.update(k.encode() + str(z[k].dtype).encode() + str(z[k].shape).encode() + z[k].tobytes())
                if k == "resource_constraint_error":            # what the solver leaves over, close to zero: noise
                    continue
                if z[k].dtype.kind in "biuf":
                    v = np.nan_to_num(z[k].astype(float).ravel())
                    # the second sum gives each place its own weight: the same numbers in another order are another economy
                    sizes[k] = [list(z[k].shape), float(np.abs(v).sum()), float(v @ (1.0 + np.arange(v.size) % 97))]
                else:
                    sizes[k] = [list(z[k].shape), hashlib.sha256(z[k].tobytes()).hexdigest()[:16]]
    return {"exact": h.hexdigest()[:16], "sizes": sizes}


def same_economy(a, b) -> bool:
    """Whether two marks are of one OG baseline. A mark from before the sizes is text, and only the same digits fit it."""
    a, b = ({"exact": x} if isinstance(x, str) else x or {} for x in (a, b))
    if a.get("exact") and a.get("exact") == b.get("exact"):
        return True
    a, b = a.get("sizes") or {}, b.get("sizes") or {}
    both = a.keys() & b.keys()              # a newer link can read more tables than the one that made the record
    if not both:
        return False
    for k in both:
        (shape, size, *place), (shape2, size2, *place2) = a[k], b[k]
        if shape != shape2 or len(place) != len(place2):
            return False
        if not place:
            if size != size2:
                return False
        elif max(abs(size - size2), abs(place[0] - place2[0]) / 97) > SAME_ECONOMY * max(size, size2):
            return False
    return True


# --- does a run belong to it? -----------------------------------------------------------------------------------

def misfit(case_dir, record, run) -> str | None:
    """Why the results of ``run`` cannot be used with this baseline, or None. A policy may set interest rates of its own; it
    may not build something else before the economy starts, because the economy is the same in both runs until then."""
    case_dir, base = Path(case_dir), record["base_run"]
    a, b = (str(case_dir / "res" / r / "csv") for r in (base, run))
    order = clews_case.read_active_scenario_order(case_dir, run)
    shared = clews_case.read_active_scenario_order(case_dir, base)
    own = clews_case.set_by_scenarios(case_dir, [s for s in order if s not in shared], "RT", "DRI")
    default, sent = clews_costs.read_inputs(clews_costs.run_inputs_file(b), set(), {"DiscountRateIdv"})["DiscountRateIdv"]
    old = [t for t, v in record["rates"].items() if t not in own and abs(sent.get(("RE1", t), default) - v) > 1e-9]
    if old:
        return fix(f"{run} was solved with another price of equipment than this baseline has ({', '.join(old[:3])})",
                   f"solve {run} again in MUIOGO, in the case {case_dir.name}")
    gap = match.past_gap(a, b, record["rates"], record["past_years"])
    if gap > SAME_PAST:
        mine = sorted({(group, code) for group, code, _ in _own_past(case_dir, [s for s in order if s not in shared], record["past_years"])})
        years = f"{record['past_years'][0]} to {record['past_years'][-1]}"
        return fix(f"{run} builds something else than the base run in {years}: {100 * gap:.2f}% of the largest yearly building",
                   f"in MUIOGO, clear in this policy's scenario for {years}: "
                   + ("; ".join(f"{group} of {code}" for group, code in mine[:4]) + (f" and {len(mine) - 4} more" if len(mine) > 4 else "")
                      if mine else "the limits that make it build something else") + ". Then solve it again")
    return None


def _own_past(case_dir, scenarios, years) -> set:
    """{(parameter, technology, year)} of the building limits that these scenarios set themselves in ``years``."""
    codes = {r["TechId"]: r["Tech"] for r in clews_case.read_json(Path(case_dir) / "genData.json").get("osy-tech", [])}
    tables = clews_case.read_json(Path(case_dir) / "RYT.json")
    return {(group, codes[row["TechId"]], y) for group, name, _ in match.LIMITS for s in scenarios
            for row in tables.get(name, {}).get(s, []) for y in years if row.get(str(y)) is not None}


# --- do the two describe the same country? ----------------------------------------------------------------------

FAR = 1.25                  # growth in one model against the other: above this the table points at the row


def growth_in_both(country, csv_dir, baseline, years=25) -> dict:
    """``growth`` of a CLEWS base run and a solved OG baseline."""
    c = replace(country, scenario=replace(country.scenario, base_dir=csv_dir, reform_dir=csv_dir))
    return growth(framework.context(c, baseline), years)


def growth(ctx, years=25) -> dict:
    """How much each thing that both models hold grows from the first year of the OG model, as each has it in its own baseline:
    {"from": year, "to": year, "rows": [[what, CLEWS, OG], ...]}, where 2 is twice as much."""
    rows = side_by_side(ctx, years)
    marks = [y for y, _ in rows[0]["clews"]] if rows else [connections.Economy(ctx).start]
    return {"from": marks[0], "to": marks[-1], "rows": [[r["what"], round(r["clews"][-1][1], 3), round(r["og"][-1][1], 3)] for r in rows]}


def side_by_side(ctx, years=25) -> list:
    """What both models hold, each in its own baseline: [{"what", "clews": [[year, size], ..], "og": the same, "today": what it costs in
    CLEWS and what the OG model has for it, in million dollars a year, or None}], where size 1 is the first year of the OG model.
    Several uses of CLEWS that stand for the same industries count by what they cost in the first year."""
    c, names = ctx.country, (ctx.industry_names, ctx.good_names)
    e, run = connections.Economy(ctx), connections.clews_change(ctx)
    start, end = e.start, min(e.start + years, int(run.total.index.max()))
    span = [y for y in run.total.index if start <= y <= end]
    at = [y - start for y in span]

    def row(what, clews, og, today=None):
        clews, og = np.asarray(clews, dtype=float), np.asarray(og, dtype=float)[at]
        rows.append({"what": what, "clews": [[int(y), float(v / clews[0])] for y, v in zip(span, clews)],
                     "og": [[int(y), float(v / og[0])] for y, v in zip(span, og)], "today": today})

    industry, good = connections._electricity(ctx)
    rows, together = [], {}
    cost = run.base.loc[start]
    if industry is not None:
        row("the power sector, in dollars", run.power_plants[span], e.sales[:, industry])
        row("electricity, all of it", run.electricity.sum(axis=1)[span], e.Y_m[:, industry] * e.per_model_unit)
    for use, where in connections._where(ctx, run.demand.columns).items():
        if connections._named(c.use_map, use) != connections.NOT_MOVED and run.demand[use][start] > 0:
            together.setdefault(where if isinstance(where, str) else tuple(where), []).append(use)
    for where, uses in together.items():
        weight = cost[uses].clip(lower=0) + 1e-9
        clews = (run.demand.loc[span, uses] / run.demand.loc[start, uses] * weight).sum(axis=1) / weight.sum()
        paid = float(cost[uses].sum()) * e.deflator
        if where == connections.HOME_ELECTRICITY:
            if good is not None:
                row(where, clews, e.C_i[:, good] * e.per_model_unit, [paid, float(e.spending[0, good])])
        else:
            whole = len(where) == e.Y_m.shape[1]
            what = "the whole economy" if whole else ", ".join(names[0][m] for m in where) if names[0] else "all industries"
            row(what, clews, e.Y_m[:, list(where)].sum(axis=1) * e.per_model_unit, [paid, float(e.sales[0, list(where)].sum())])
    return rows


def tell_growth(d) -> None:
    print(f"\nGrowth from {d['from']} to {d['to']} in each model's own baseline (2 = twice as much)")
    print(f"  {'':60s}{'CLEWS':>8s}{'OG':>8s}")
    for what, a, b in d["rows"]:
        print(f"  {what[:59]:60s}{a:8.2f}{b:8.2f}" + ("   <- far apart" if max(a / b, b / a) > FAR else ""))
    print("  They need not be equal: machines get better, and vehicles and kitchens can change to electricity. A policy's cost in CLEWS is compared\n"
          "  with the economy's size in the same year, both in dollars. For any row far apart, find out if the gap is real. If it is, the other model\n"
          "  has to know about it; if not, one of the two needs a better number. The link changes neither.")


# --- making it --------------------------------------------------------------------------------------------------

def connect(args):
    """``oglink connect``."""
    from .country import as_entry, resolve_country
    from .provenance import run_versions
    from .writeback import find_case

    country = resolve_country(args.country, config_file=args.countries)
    case_dir = find_case(args.case, args.datastorage)
    base, policies = args.base, list(args.policies or ())
    name = args.name or f"{args.case}_linked"
    csv_dirs = [str(case_dir / "res" / r / "csv") for r in (base, *policies)]
    if missing := [d for d in csv_dirs if not os.path.isdir(d)]:
        raise ValueError(fix(f"no results in {missing}", "solve these runs in MUIOGO first; the link reads from them which equipment costs money"))
    if (case_dir.parent / name).exists():
        raise ValueError(fix(f"there is a case {name} already, and it can hold policies that somebody made", "choose another --name"))
    need_muiogo(args.muiogo_url)
    for r in (base, *policies):
        solve_if_needed(args, case_dir, r)
    country = clews_parts.with_its_grid(country, csv_dirs[0])
    c = replace(country, scenario=replace(country.scenario, base_dir=csv_dirs[0], reform_dir=csv_dirs[0]))
    clews_parts.look(c).require()
    entry = registry.lookup(c)
    industries, electricity = registry.industries(entry)
    uses = connections._compare(c).change.columns
    connections.electricity_uses(c.use_map, uses, electricity)
    connections.industries_behind(c.use_map, uses, industries, len(industries or [1]))
    shared, own = match.layers(case_dir, base, policies)
    out = Path(args.out).resolve() / name
    out.mkdir(parents=True, exist_ok=True)

    baseline = runtime.export_baseline(country, str(out), runtime.RunnerConfig(num_workers=args.workers, og_baseline_run=args.og_baseline))
    said = io.StringIO()
    with noted() as notes, contextlib.redirect_stdout(said):
        growth = growth_in_both(country, csv_dirs[0], baseline)
    text = said.getvalue()
    for advice in (n for n in notes if n.startswith("CLEWS chose its plants")):          # that is what this command does
        text = text.replace(f"  [check] {advice}\n", "")
    print(text, end="")
    tell_growth(growth)
    rates = match.rates_for(country, [csv_dirs[0], *(csv_dirs[1:] or csv_dirs[:1])], baseline)
    changes, kept = match.rate_changes(case_dir, base, policies, rates, shared)
    if base in kept:
        raise ValueError(fix(f"the base run sets Discount Rate Idv in a scenario after '{shared}' for {kept[base][:5]}",
                             "in MUIOGO clear those values, so that all runs use the same rates"))
    if not changes:                                     # the copy starts from a change; the same rate again is one
        t = min(rates)
        changes = [{"group": "DiscountRateIdv", "code": t, "value": rates[t], "scenario": shared}]
    start = int(country.scenario.og_start_year)
    past = sorted(y for y in clews_case.read_case_years(case_dir) if y < start)
    made, step, steps = {}, itertools.count(1), 1 + bool(past) + len(policies)

    def solve(run, wanted, **options):
        patch = {"source": f"oglink connect, prices of the OG baseline {os.path.abspath(args.og_baseline)}", "case": args.case, "changes": wanted}
        with open(out / f"connect_{run}.json", "w", encoding="utf-8") as f:
            json.dump(patch, f, indent=1)
        print(f"CLEWS solves {run}, {next(step)} of {steps} ...", flush=True)
        made[run] = apply_via_muiogo(patch, run, base_url=args.muiogo_url, solver=args.solver, copy_name=name, caserun_name=run + ENDING,
                                     **options)["csv_dir"]
        return made[run]

    print(f"{len(rates)} technologies get the price this economy pays for equipment, in the scenario that all runs share")
    built = match.new_capacity(solve(base, changes))
    if past:
        print(f"The years {past[0]} to {past[-1]} get the building of this run, in the same scenario")
        solve(base, match.past_changes(built, rates, past, shared), add_to_copy=True)
    for p in policies:
        limits = match.past_changes(built, rates, past or [start], own[p])
        layers = clews_case.read_active_scenario_order(case_dir, p)
        mine = _own_past(case_dir, layers[layers.index(shared) + 1:], past)
        # only what the policy set itself in those years; without any, one value that is in the shared scenario already
        solve(p, [x for x in limits if (x["group"], x["code"], x["year"]) in mine] or limits[:1], add_to_copy=True)

    new_dir = case_dir.parent / name
    record = {
        "case": name, "made": datetime.datetime.now().astimezone().isoformat(timespec="minutes"), "country": country.og_repo, "country_entry": as_entry(country),
        "copied_from": {"case": args.case, "base_run": base, "policy_runs": policies}, "base_run": base + ENDING, "shared_scenario": shared,
        "og_baseline": os.path.abspath(args.og_baseline), "og_baseline_mark": mark_of_baseline(baseline[2]), "rates": rates, "past_years": past, "growth": growth,
        "base_run_mark": mark_of_inputs(made[base]), "versions": versions_in_short(run_versions(entry, baseline[2]))}
    for r in (base, *policies):
        if problem := misfit(new_dir, record, r + ENDING):
            raise ValueError(f"the copy {name} is kept, but it is not a linked baseline: {problem}")
    old = [r["Case"] for r in clews_case.read_json(new_dir / "view/resData.json").get("osy-cases", []) if r["Case"] not in {r + ENDING for r in made}]
    for r in old:                                       # results from before: solved with another price of equipment
        (new_dir / "res" / r).mkdir(parents=True, exist_ok=True)         # MUIOGO wants the folder of a run it deletes
        delete_run(args.muiogo_url, name, r)
    with open(new_dir / "oglink" / FILE, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=1)
    marker = new_dir / "oglink" / "created.json"        # with it MUIOGO may replace the case; people work in this one
    if marker.is_file():
        marker.unlink()
    print(f"\n{name} is ready in MUIOGO. It has {', '.join(r + ENDING for r in made)}"
          + (f"; {len(old)} older runs were left out of it" if old else "") + ".\nMake policies there, and simulate them with\n"
          f"  {command('simulate')} --case {name} --clews <run or scenario> --og <solved OG reform>")
    return record


def versions_in_short(versions) -> dict:
    """{program: the version that ran}. A program with changes that are not saved in git says so."""
    def said(state):
        return state and state["commit"] + (" with changes that are not saved in git" if state.get("uncommitted_changes") else "")
    core = versions["og_env"].get("ogcore") or {}
    return {"link": said(versions["linker"]), "OG model": said(versions["og_model_checkout"]),
            "ogcore": " ".join(str(core[k]) for k in ("version", "installed_commit") if core.get(k)) or None}


def add_command(sub):
    p = sub.add_parser("connect", help="once for a country: make a CLEWS case that fits an OG baseline, to build policies in",
                       formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__.split("\n\n")[0])
    p.add_argument("--country", required=True)
    p.add_argument("--countries", default=None, help="countries JSON, as for the run command")
    p.add_argument("--case", required=True, help="the case in MUIOGO; it does not change")
    p.add_argument("--base", required=True, help="its solved base run")
    p.add_argument("--policies", nargs="*", default=[], help="solved policy runs to bring along; new ones can be made in the linked case")
    p.add_argument("--og-baseline", required=True, help="the solved OG baseline run folder")
    p.add_argument("--name", default=None, help="the name of the linked case (default: <case>_linked)")
    p.add_argument("--datastorage", default=None, help="DataStorage holding the case")
    p.add_argument("--muiogo-url", default=os.environ.get("OGLINK_MUIOGO_URL", "http://127.0.0.1:5000"))
    p.add_argument("--solver", default="CBC")
    p.add_argument("--workers", type=int, default=7)
    p.add_argument("--out", default="./oglink_runs/connect")
