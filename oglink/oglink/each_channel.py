"""What each channel adds to a coupled run (``oglink run coupled --each-channel``).

The run is solved again with one channel, then with two, and so on up to all of them. A step minus the step before
is what its channel adds, so the parts add up to the full run. A part depends on the order: a channel is measured on
top of the ones before it. The full run is solved already, and two steps that send the economy the same inputs are
solved once. The channels that go back to CLEWS are not here: they act on the next CLEWS run.
"""
from __future__ import annotations

import contextlib
import csv
import json
import os

import numpy as np

from . import connections, experiments, framework, measures, report, run_check, serde

OWN_REFORM = "the OG reform alone"


def _inputs(ctx, baseline_arrays):
    """Everything the economy model receives: the settings that differ from the baseline, and the deaths avoided."""
    health = ctx.extras.get("health_shock")
    return (serde.diff_against_baseline(ctx.og_reform, baseline_arrays),
            health and {k: np.asarray(v).tolist() for k, v in health.items()})


def run(full, prebuilt, solve_reform, out_dir, *, seconds=None, tell=None) -> list:
    """Solve the steps. ``full`` is the solved run with all channels, ``prebuilt`` the baseline it used. Returns
    [(channel, ctx)], the full run last. ``tell`` hears "2 of 5" before each solve. A step that does not solve is said and does not stop the others."""
    _, _, base_dir, arrays = prebuilt
    steps, sent = [], [(_inputs(full, arrays), full)]
    if full.og_base is not None and full.og_base is not prebuilt[0]:    # the user's own OG reform comes first, without the link
        alone = framework.context(full.country, prebuilt)
        steps.append((OWN_REFORM, alone))
        if alone.start_tpi is not None:
            alone.reform_tpi, alone.extras["same_as"] = alone.start_tpi, alone
        else:                                                           # it came as a list of settings: not solved yet
            alone.extras["same_as"] = None
            os.makedirs(os.path.join(out_dir, OWN_REFORM), exist_ok=True)
        sent.append((_inputs(alone, arrays), alone))
    for name, left_out in experiments.steps()[:-1]:
        ctx, folder = framework.context(full.country, prebuilt), os.path.join(out_dir, name)
        os.makedirs(folder, exist_ok=True)
        steps.append((name, ctx))
        try:
            with open(os.path.join(folder, "step.log"), "w", encoding="utf-8") as log, contextlib.redirect_stdout(log):
                experiments.clews_to_og(ctx, **left_out)
        except Exception as e:  # noqa: BLE001 -- one step must not lose the others
            ctx.extras["error"] = f"{type(e).__name__}: {e}"
            continue
        inputs = _inputs(ctx, arrays)
        ctx.extras["same_as"] = next((other for known, other in sent if known == inputs), None)
        if ctx.extras["same_as"] is None:
            sent.append((inputs, ctx))
    new = [(n, c) for n, c in steps if "error" not in c.extras and c.extras["same_as"] is None]
    print(f"What each channel adds: {len(new)} more solves of the economy"
          + (f", about {seconds:,.0f} seconds each" if seconds and new else ""), flush=True)
    for i, (name, ctx) in enumerate(new, 1):
        print(f"  {i} of {len(new)}: + {name}", flush=True)
        if tell:
            tell(f"{i} of {len(new)}")
        folder = os.path.join(out_dir, name)
        try:
            with open(os.path.join(folder, "step.log"), "a", encoding="utf-8") as log, contextlib.redirect_stdout(log):
                framework._solve_step(solve_reform, arrays, base_dir, folder, full.country)(ctx)
        except Exception as e:  # noqa: BLE001 -- one step must not lose the others
            ctx.extras["error"] = f"{type(e).__name__}: {e}"
    for name, ctx in steps:
        same = ctx.extras.get("same_as")
        if same is not None:
            ctx.reform_tpi = same.reform_tpi
            ctx.extras.update({k: same.extras[k] for k in ("error", "not_valid") if k in same.extras})
        for wrong in [ctx.extras["error"]] if "error" in ctx.extras else ctx.extras.get("not_valid", []):
            print(f"  [check] '{name}' cannot be used: {wrong}\n          see {os.path.join(out_dir, name)}")
    return [*steps, (experiments.steps()[-1][0], full)]


def changes(ctx) -> dict:
    """{what: change against the baseline, in %, by model year}. Amounts are of the whole country: cleaner air also means more people."""
    T, b, r = int(ctx.og_reform.T), ctx.base_tpi, ctx.reform_tpi
    ports = ctx.concordance
    industry, good = (getattr(ports, k, None) for k in ("energy_industry_index", "energy_good_index"))
    wanted = [("GDP", "Y", 0), ("what people spend", "C", 0), ("price homes pay for electricity", "p_i", good),
              ("price the electricity industry charges", "p_m", industry), ("electricity in homes", "C_i", good)]
    column = lambda tpi, k, i: np.asarray(tpi[k], dtype=float)[:T].reshape(T, -1)[:, i]
    out = {what: 100.0 * (column(r, k, i) / column(b, k, i) - 1.0)
           for what, k, i in wanted if i is not None and k in b and k in r}
    if all(k in t for k in ("Y_m", "p_m", "p_i", "C_i") for t in (b, r)):  # measured as everywhere else
        tax = connections._before(ctx).tau_c
        out["GDP"] = 100.0 * (measures.gdp(r, b, tax, T) / measures.gdp(b, b, tax, T) - 1.0)
        if good is not None:
            out["price homes pay for electricity"] = 100.0 * (
                measures.price_paid(r, ctx.og_reform.tau_c, good, T) / measures.price_paid(b, tax, good, T) - 1.0)
    adults = connections.adults_ratio(ctx)
    return {k: v if "price" in k else 100.0 * ((1.0 + v / 100.0) * adults - 1.0) for k, v in out.items()}


def parts(results) -> list:
    """[(channels, {what: % added by year}, same inputs as the step before)]. When a step has no usable answer, the
    next row holds its channel too."""
    rows, before, waiting = [], None, []
    for name, ctx in results:
        waiting.append(name)
        if ctx.reform_tpi is None or "error" in ctx.extras or ctx.extras.get("not_valid"):
            continue
        now = changes(ctx)
        rows.append((" and ".join(waiting), {k: v - (before[k] if before else 0.0) for k, v in now.items()}))
        before, waiting = now, []
    return rows


def show(results, out_dir) -> str:
    """Print the table for two years, and write every year to ``each_channel.csv``."""
    full = results[-1][1]
    start, rows, total = int(full.country.scenario.og_start_year), parts(results), changes(full)
    marks = run_check._marks(full, start, int(full.og_reform.T))
    wide = max(len(name) for name, _ in rows) + 2
    say = lambda x: f"{round(float(x), 2) + 0.0:+.2f}"
    for year in dict.fromkeys(marks[1:2] + marks[-1:]):
        print(f"\nWhat each channel adds in {year}, in % of the base run")
        print("  " + " " * wide + "".join(f"{what:>{len(what) + 3}}" for what in total))
        for name, added in [*rows, ("all together", total)]:
            print(f"  {name:{wide}}" + "".join(f"{say(added[what][year - start]):>{len(what) + 3}}" for what in total))
    none = [name for name, added in rows if all(np.all(x == 0) for x in added.values())]
    if none:
        print(f"Adds nothing in this scenario: {', '.join(none)}")
    more = 100 * (connections.adults_ratio(full)[marks[-1] - start] - 1) if full.extras.get("health_shock") else 0.0
    print("Each channel is measured on top of the ones above it. Amounts are of the whole country"
          + (f"; cleaner air changes the number of adults by {more:+.3f}% by {marks[-1]}" if more else ""))
    path = os.path.join(out_dir, "each_channel.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["channel", "year", *(f"{what}, % added" for what in total)])
        for name, added in [*rows, ("all together", total)]:
            w.writerows([name, start + t, *(round(float(added[what][t]), 6) for what in total)]
                        for t in range(marks[-1] - start + 1))
    good = getattr(full.concordance, "energy_good_index", None)
    with open(os.path.join(out_dir, "layered_results.json"), "w", encoding="utf-8") as f:   # what oglink.viz draws
        json.dump([report.layered_entry(name, ctx.base_tpi, ctx.reform_tpi, energy_good_index=good,
                                        channels=[r["channel"] for r in ctx.provenance])
                   for name, ctx in results if ctx.reform_tpi is not None], f, indent=2)
    print("Every year is in", path)
    return path
