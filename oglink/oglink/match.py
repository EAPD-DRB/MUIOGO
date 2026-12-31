"""Make the CLEWS runs of a pair fit the economy they are sent to, before any policy is solved in the OG model.

Two things have to be the same on both sides, and neither is part of a policy:

  * what equipment costs its user. CLEWS chooses plants with its own interest rate (``Discount Rate Idv``); every run
    gets the rate at which it charges what the OG baseline pays, by the life of each technology.
  * the years before the OG model starts. The policy run builds then what the base run built.

The runs are solved again side by side in one copy of the case, through MUIOGO. The case itself is not changed.
"""
from __future__ import annotations

import copy
import csv
import dataclasses
import json
import os
from pathlib import Path

from . import clews_case, clews_costs, clews_parts, connections, framework, runtime
from .fixes import fix
from .muiogo_client import apply_via_muiogo
from .patch import RATE_DIGITS

LIMITS = (("TotalAnnualMinCapacityInvestment", "TAMinCI", -1), ("TotalAnnualMaxCapacityInvestment", "TAMaxCI", 1))


def rates_of_the_economy(country, csv_dirs, *, out, cfg) -> dict:
    """{technology: its Discount Rate Idv}, for all equipment that costs money in the base run or a policy run."""
    return rates_for(country, csv_dirs, runtime.export_baseline(country, out, cfg))


def rates_for(country, csv_dirs, baseline) -> dict:
    """The same, with the OG baseline that ``runtime.export_baseline`` gave."""
    template, tpi, base_dir, _ = baseline
    names, rates = framework._load_names(base_dir), {}
    base, *policies = csv_dirs
    for policy in policies:
        c = dataclasses.replace(country, scenario=dataclasses.replace(country.scenario, base_dir=base, reform_dir=policy))
        ctx = framework.ExperimentContext(country=c, base_tpi=tpi, concordance=framework._load_concordance(base_dir),
                                          og_reform=copy.deepcopy(template), industry_names=names[0], good_names=names[1])
        rates.update(connections.plant_rates(ctx, connections._compare(c)))
    return {t: round(v, RATE_DIGITS) for t, v in rates.items()}


def layers(case_dir, base, policies) -> tuple:
    """(the scenario that all runs share, {policy run: the scenario that is its own}): where to write what holds for all
    runs, and what holds for one policy."""
    if base in policies:
        raise ValueError(fix(f"{base} is named as the base run and as a policy run, and a policy needs a scenario of its own",
                             "name the policy runs only after --policy-caserun"))
    order = {run: clews_case.read_active_scenario_order(case_dir, run) for run in (base, *policies)}
    shared = [s for s in order[base] if all(s in order[p] for p in policies)]
    if not shared:
        raise ValueError(fix(f"the runs {list(order)} have no scenario in common",
                             "in MUIOGO switch on the base scenario in every run"))
    own = {}
    for p in policies:
        mine = order[p][-1]
        others = [r for r in order if r != p and mine in order[r]]
        if others:
            raise ValueError(fix(f"the last scenario of {p} is also used by {others}, so its past cannot be set alone",
                                 "in MUIOGO give each policy run a scenario of its own, after the shared ones"))
        own[p] = mine
    return shared[-1], own


def rate_changes(case_dir, base, policies, rates, shared) -> tuple:
    """(changes for the shared scenario, {run: technologies for which it keeps a rate of its own})."""
    now, kept = clews_case.read_rates(case_dir, base), {}
    for run in (base, *policies):
        order = clews_case.read_active_scenario_order(case_dir, run)
        later = clews_case.set_by_scenarios(case_dir, order[order.index(shared) + 1:], "RT", "DRI")
        if hit := sorted(set(later) & set(rates)):
            kept[run] = hit
    return [{"group": "DiscountRateIdv", "code": t, "value": v, "scenario": shared}
            for t, v in sorted(rates.items()) if round(now[t], RATE_DIGITS) != v], kept


def new_capacity(csv_dir) -> dict:
    with open(os.path.join(csv_dir, "NewCapacity.csv"), encoding="utf-8-sig", newline="") as f:
        return {(r["t"], int(r["y"])): float(r["NewCapacity"]) for r in csv.DictReader(f)}


def past_changes(built, technologies, years, scenario) -> list:
    """Limits that let a run build in ``years`` only what ``built`` says, with a hair of room for the solver."""
    out = []
    for t in sorted(technologies):
        for y in sorted(years):
            v = built.get((t, y), 0.0)
            out += [{"group": name, "code": t, "year": y, "scenario": scenario,
                     "value": max(0.0, round(v * (1 + side * 1e-5) + side * 1e-6, 8))} for name, _, side in LIMITS]
    return out


def past_gap(base_csv, policy_csv, technologies, years) -> float:
    """The largest difference in what was built, as a share of the most that any technology built in a year."""
    a, b = new_capacity(base_csv), new_capacity(policy_csv)
    cells = [(t, y) for t in technologies for y in years]
    return max((abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in cells), default=0.0) / max(
        1e-9, max((a.get(k, 0.0) for k in cells), default=0.0))


def run_match(args, policy_changes=()):
    """``policy_changes``: more changes for the scenario of each policy run, such as a carbon price."""
    from .country import resolve_country
    from .writeback import find_case

    country = resolve_country(args.country, config_file=args.countries)
    case_dir = find_case(args.case, args.datastorage)
    base, policies = args.base_caserun, list(args.policy_caserun)
    csv_dirs = [str(case_dir / "res" / run / "csv") for run in (base, *policies)]
    missing = [d for d in csv_dirs if not os.path.isdir(d)]
    if missing:
        raise ValueError(fix(f"no results in {missing}", "solve these runs in MUIOGO first; the link reads from them which "
                             "equipment costs money"))
    country = clews_parts.with_its_grid(country, csv_dirs[0])
    shared, own = layers(case_dir, base, policies)
    start = int(country.scenario.og_start_year)
    past = sorted(y for y in clews_case.read_case_years(case_dir) if y < start)
    cfg = runtime.RunnerConfig(num_workers=args.workers, og_baseline_run=args.og_baseline)
    rates = rates_of_the_economy(country, csv_dirs, out=args.out, cfg=cfg)
    changes, kept = rate_changes(case_dir, base, policies, rates, shared)
    new = [c["value"] for c in changes]
    print(f"{args.case}: {len(rates)} technologies have equipment that costs money; the interest rate of {len(new)} changes"
          + (f", to between {100 * min(new):.1f}% and {100 * max(new):.1f}%" if new else ""))
    if base in kept:
        raise ValueError(fix(f"the base run sets Discount Rate Idv in a scenario after '{shared}' for {kept[base][:5]}",
                             "in MUIOGO clear those values, so that all runs use the same rates"))
    for run, techs in kept.items():
        print("  [check] " + fix(f"{run} has its own Discount Rate Idv for {techs[:5]}; it is kept", "right when the policy is "
                                 "cheaper money: say who pays for it. If not, clear it in MUIOGO"))
    name = args.copy_name or f"{args.case}_matched"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    source = f"oglink match, prices of the OG baseline {args.og_baseline or 'built by the link'}"

    def solve(run, changes, **options):
        patch = {"source": source, "case": args.case, "changes": changes}
        with open(out / f"match_{run}.json", "w", encoding="utf-8") as f:
            json.dump(patch, f, indent=1)
        if args.dry_run:
            return None
        print(f"Solving {run} in the copy {name} ({len(changes)} changes) ...", flush=True)
        return apply_via_muiogo(patch, run, base_url=args.muiogo_url, solver=args.solver, copy_name=name,
                                caserun_name=f"{run}_MATCHED", **options)["csv_dir"]
    if args.dry_run:
        solve(base, changes)
        print(f"Dry run: wrote {out / f'match_{base}.json'}. The past of the policy runs follows from the base run once it is "
              "solved, so it is not written.")
        return {"status": "dry_run", "rates": rates}
    if not changes:             # the copy starts from a change; the same rate again is one
        t = min(rates)
        changes = [{"group": "DiscountRateIdv", "code": t, "value": rates[t], "scenario": shared}]
    solved = {base: solve(base, changes, overwrite_copy=args.replace_copy)}
    built = new_capacity(solved[base])
    for p in policies:
        solved[p] = solve(p, past_changes(built, rates, past, own[p]) + [{**c, "scenario": own[p]} for c in policy_changes], add_to_copy=True)
        gap = past_gap(solved[base], solved[p], rates, past)
        if gap > 1e-3:
            raise ValueError(fix(f"{p} still builds something else than the base run before {start}: {100 * gap:.2f}% of the "
                                 "largest yearly building", "look for other limits on these years in the policy's scenario"))
        got = clews_costs.read_inputs(clews_costs.run_inputs_file(solved[p]), set(), {"DiscountRateIdv", *(c["group"] for c in policy_changes)})
        sent = got["DiscountRateIdv"]
        wrong = [t for t, v in rates.items() if t not in kept.get(p, ()) and abs(sent[1].get(("RE1", t), sent[0]) - v) > 1e-9]
        if wrong:
            raise ValueError(f"the solver did not get the economy's rate for {wrong[:5]} in {p}")
        if lost := [c for c in policy_changes if abs(got[c["group"]][1].get(("RE1", c["code"], c["year"]), 0.0) - c["value"]) > 1e-9]:
            raise ValueError(f"the solver did not get these changes in {p}: {lost[:3]}")
    record = {"status": "solved", "case": args.case, "copy": name, "runs": solved, "rates": rates, "past_years": past,
              "keeps_its_own_rate": kept}
    with open(out / "match.json", "w", encoding="utf-8") as f:
        json.dump(record, f, indent=1)
    print(f"Done: same prices of equipment in all runs, and one past up to {past[-1] if past else start}. For the coupled run use")
    print(f"  --clews-base {solved[base]}")
    for p in policies:
        print(f"  --clews-reform {solved[p]}")
    return record
