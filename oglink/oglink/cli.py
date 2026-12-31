"""Command-line runner: the management surface for the channel framework.

  python -m oglink list                 # named experiments
  python -m oglink channels             # the nine connections, and the older experiments
  python -m oglink run clean_incidence  # build baseline, apply channels, solve, report
  python -m oglink run coupled --out ./runs
  python -m oglink run coupled --each-channel   # and what each channel adds
  python -m oglink match --country phl --case <case> --base-caserun <run> --policy-caserun <run>   # before a coupled run
  python -m oglink loop --country phl --case <case> --base-caserun <run> --policy-caserun <run>    # until demand settles
  python -m oglink writeback --run ./runs/coupled --country phl --case <case> --base-caserun <reform run>
"""
from __future__ import annotations

import argparse
import os
import sys

from . import clews_io, clews_parts, experiments
from .report import print_report


def _check_clews(args):
    """What a CLEWS case has and lacks, for whoever builds it. With two runs, also where the money goes."""
    import os

    from . import connections, registry
    from .country import resolve_country
    try:
        c = resolve_country(args.country or os.environ.get("OGLINK_COUNTRY") or "phl", config_file=args.countries)
    except (OSError, ValueError) as e:
        raise SystemExit(f"NOT READY: {e}") from e
    c.scenario.base_dir = args.clews_base or c.scenario.base_dir
    c.scenario.reform_dir = args.clews_reform or (c.scenario.base_dir if args.clews_base else c.scenario.reform_dir)
    c = clews_parts.with_its_grid(c, c.scenario.base_dir)
    print(f"{c.name}: {c.scenario.base_dir}" + (f"\n  and {c.scenario.reform_dir}"
                                               if c.scenario.reform_dir != c.scenario.base_dir else ""))
    industries = electricity = None
    try:
        entry = registry.lookup(c, require_env=False)
        registry.refuse_one_industry(entry)
        industries, electricity = registry.industries(entry)
    except registry.OneIndustryError as e:
        raise SystemExit(f"NOT READY: {e}") from e
    except registry.ModelNotInstalledError:
        print(f"  (no OG model installed for this country, so the industry names in use_map are not checked)\n"
              f"      fix: install {c.og_repo} on MUIOGO's OG page, or point to a copy you have: "
              f"python -m oglink models register --path <its folder> --key {c.og_repo}")
    try:
        if c.scenario.base_dir == c.scenario.reform_dir:
            clews_parts.report(clews_parts.look(c).require())
        else:
            connections.check_before_run(c, industries, electricity)
    except (ValueError, FileNotFoundError) as e:
        raise SystemExit(f"NOT READY: {e}") from e
    print("READY")


OG_REFORM = ("a reform you made and solved in the OG model against --og-baseline (its OUTPUT_REFORM folder): both models then answer to "
             "it, and what CLEWS sends goes on top")


def run_pass(args, *, export_baseline=None, solve_reform=None, listen=None):
    """One coupled run: read the two CLEWS runs, solve the policy in the OG model, write what goes back. The demand loop
    (loop.py) calls it once a round. ``export_baseline`` and ``solve_reform`` replace the link's own (runtime.py);
    ``listen`` is called with what each connection records, as it happens."""
    import os
    import time
    from functools import partial

    from . import framework, registry, runtime
    from .country import CLEWS_SCENARIO_HELP, resolve_country, with_choices
    from .manifest import write_run_manifest
    from .muiogo_run import preflight

    exp = experiments.get(args.experiment)
    if getattr(args, "each_channel", False) and exp is not experiments.coupled:
        raise SystemExit("--each-channel works with 'coupled', the run that has all channels")
    # Country: CLI flag > $OGLINK_COUNTRY > the packaged PHL example. Countries beyond the packaged
    # ones are defined declaratively in a countries JSON (--countries / $OGLINK_COUNTRIES /
    # ./oglink_countries.json) -- onboarding never edits link source.
    country = resolve_country(args.country or os.environ.get("OGLINK_COUNTRY") or "phl",
                              config_file=args.countries)
    if getattr(args, "choices", None) is not None:      # a scenario file says who pays
        country = with_choices(country, args.choices)
    print(f"Country: {country.name} (un {country.un_code}, OG model {country.og_repo})")
    cfg = runtime.config(args)
    if args.og_baseline:            # fail fast, before any subprocess: is it a solved baseline run?
        missing = [f for f in ("model_params.pkl", os.path.join("SS", "SS_vars.pkl"))
                   if not os.path.exists(os.path.join(args.og_baseline, f))]
        if missing:
            raise SystemExit(f"--og-baseline {args.og_baseline} is not a solved OG baseline run: missing "
                             f"{', '.join(missing)}. Point it at a folder OG-Core's runner wrote.")
        print(f"OG baseline: the solved run {os.path.abspath(args.og_baseline)} (used as is)")
    else:
        print("OG baseline: built from the country's files (fallback; pass --og-baseline to use a "
              "solved run as is)")
    # CLEWS scenario source: CLI flag > env / MUIOGO-install resolution (country.clews_scenario_dir)
    if args.clews_base:
        country.scenario.base_dir = args.clews_base
    if args.clews_reform:
        country.scenario.reform_dir = args.clews_reform
    country = clews_parts.with_its_grid(country, country.scenario.base_dir)
    pre = {}
    for side, d in (("base", country.scenario.base_dir), ("reform", country.scenario.reform_dir)):
        status = "ok" if d and os.path.isdir(d) else "NOT FOUND -- CLEWS-reading channels will fail"
        print(f"CLEWS {side:6} scenario: {d or '(unset)'}  [{status}]")
        if not (d and os.path.isdir(d)):
            print(f"  {CLEWS_SCENARIO_HELP}")
        else:
            pre[side] = preflight(d, label=side)   # loud export checklist BEFORE the expensive solve
    # Report missing COUNTRY-specific burden data before the expensive solve.
    # Bundled exports cover several countries; discovery never substitutes another country's data.
    if getattr(country, "gbd_burden_csv", None) is None:
        print("health data: no GBD export on disk -> the health channel will SKIP this run "
              "(everything else proceeds). To enable it, download the extract per DATA.md.")
    # The linker's settings: defaults < the country's entry < this run's parameters file. Checked now,
    # before any solve, and attached to the country so every channel reads the same values.
    from . import parameters as _parameters
    params_file = _parameters.run_file_for(args.params, args.clews_run)
    try:
        link_params = _parameters.resolve(country, run_file=params_file)
    except (OSError, TypeError, ValueError) as e:
        raise SystemExit(f"linker settings: {e}") from e
    country.link_parameters = link_params
    changed = link_params.changed()
    print("Linker settings: defaults" + "".join(
        f"; {'countries entry' if layer == 'country' else params_file} changes {', '.join(names)}"
        for layer, names in changed.items()))
    shares = link_params.shares
    if shares is None:
        print(f"PM2.5 source shares: none for {country.name} (no row in the bundled table); set "
              "pm25_shares_area or pm25_source_shares")
    else:
        for step in shares.steps:
            scaled = step.get("others_scaled_by")
            print(f"PM2.5 source shares: {step['layer']} -- {step['how']}"
                  + (f" ({step['source']})" if "source" in step else "")
                  + (f", other sectors scaled by {scaled:.3f}" if isinstance(scaled, float) else ""))
        print(f"PM2.5 source shares: {shares.not_attributed(country.scenario.og_start_year):.1f}% "
              "not attributed to any listed source")
    # The health channel's outdoor-air change, computed now so a technology no rule assigns, or a
    # missing elasticity, stops the run before the solve rather than after it.
    import inspect as _inspect
    try:
        source = _inspect.getsource(exp)
        uses_health = "channels.health(" in source or "clews_to_og(" in source
        uses_money = "connections." in source or "clews_to_og(" in source
    except (OSError, TypeError):
        uses_health = uses_money = False
    if uses_health and len(pre) == 2 and country.gbd_burden_csv and shares is not None:
        from . import air_quality
        try:
            air = air_quality.for_country(country)
            elasticity = air_quality.crf_elasticity(country)
        except ValueError as e:
            raise SystemExit(f"health inputs: {e}") from e
        if elasticity is None:
            raise SystemExit(f"health inputs: no PM2.5 deaths elasticity for {country.name}; set "
                             "pm25_crf_elasticity (see oglink/data/oglink_default_parameters.json)")
        y0, y1 = air["years"]
        print(f"Outdoor PM2.5, reform vs base, {y0}-{y1}: {100 * air['air_change']:+.2f}% "
              f"(deaths elasticity {elasticity:g})")
        for s, v in sorted(air["by_sector"].items(), key=lambda kv: kv[1]["contribution"]):
            if v["modelled_by_clews"] and abs(v["contribution"]) >= 5e-5:
                print(f"  {s:20} {v['share_pct']:5.1f}% of the air x {100 * v['emissions_change']:+6.1f}% "
                      f"emissions = {100 * v['contribution']:+.2f} points")
        by = air["by_year"]
        marks = [y for y in sorted(by) if y % 10 == 0 and y > y0] + [max(by)]
        print("  year by year (used by the health effect): "
              + ", ".join(f"{y} {100 * by[y]:+.2f}%" for y in dict.fromkeys(marks)))
        if air["shares_follow_clews"]:
            print(f"  shares moved with CLEWS's baseline emissions from {air['shares_anchor_year']}")
            for s, g in air["large_moves"].items():
                print(f"  check: CLEWS's baseline moves {s} x{g['growth_first_year']:.2f} by {y0} and "
                      f"x{g['growth_last_year']:.2f} by {y1} -- a calibration artifact? "
                      "(pm25_shares_follow_clews: false keeps the shares fixed)")
        if air["too_thin_in_clews"]:
            print("  counted as unchanged (too little of CLEWS's PM2.5 to judge): "
                  + ", ".join(f"{s} ({v:.2f}%)" for s, v in air["too_thin_in_clews"].items()))
    entry = registry.lookup(country)    # OG-model provenance for the manifest (and fail-fast)
    print(f"OG model: {entry.package}, run with {entry.env_python}\n  from {entry.source}")
    if args.og_baseline:                # the solved run says which model it is: check it matches
        meta = registry.baseline_run_meta(args.og_baseline)
        if meta:
            if meta["run_type"] == "reform":
                raise SystemExit(f"--og-baseline {args.og_baseline} is a REFORM run; point it at the "
                                 "baseline run it was solved against")
            if meta["package"] and meta["package"] != entry.package:
                raise SystemExit(f"--og-baseline {args.og_baseline} was solved with {meta['package']}, "
                                 f"but {country.name} uses {entry.package}")
            from .provenance import git_state
            live = git_state(registry.package_source_dir(entry))
            if meta["commit"] and live and live["commit"] != meta["commit"]:
                print(f"  note: the baseline was solved with {entry.package} at {meta['commit'][:8]}; "
                      f"the installed model is now at {live['commit'][:8]}")
    if not args.og_baseline:
        try:
            registry.refuse_one_industry(entry)
        except registry.OneIndustryError as e:
            raise SystemExit(str(e)) from e
    if uses_money and len(pre) == 2:    # follow the money now: a wrong setting stops here, not after a solve
        from . import connections
        try:
            connections.check_before_run(country, *registry.industries(entry))
        except (ValueError, FileNotFoundError) as e:
            raise SystemExit(f"experiment {args.experiment!r} cannot follow the money: {e}") from e
    # FAIL-FAST, not warn-then-burn: an experiment that unconditionally sources the energy price
    # (its source calls _auto_price_ratio) needs a LEVELIZED 'auto' source in BOTH scenario dirs --
    # the cost-of-electricity workbook, OR the LCOE inputs (a busbar code + the production/use/cost
    # CSVs). The EBb4 marginal does NOT satisfy 'auto' (it is opt-in only). If no levelized source
    # exists -- and the registered calibration is couplable, so the energy legs won't just skip --
    # the run is GUARANTEED to die after the multi-minute baseline solve; refuse now with the fix
    # instead. (calibration None -> single-industry -> energy legs skip -> no gate.)
    import inspect

    from . import lcoe as _lcoe
    from . import signals as _signals
    try:
        needs_price = "_auto_price_ratio" in inspect.getsource(exp)
    except (OSError, TypeError):        # no source (frozen/builtin) -> can't tell -> don't gate
        needs_price = False
    if needs_price and entry.calibration and len(pre) == 2:
        dirs = (country.scenario.base_dir, country.scenario.reform_dir)
        workbook = all(_signals._has_cost_xlsx(d) for d in dirs)
        busbar = getattr(country, "busbar_electricity", None)
        # LCOE needs the input CSVs AND a busbar code that names a real produced commodity -- a
        # present-but-wrong busbar would otherwise fail only AFTER the multi-minute baseline solve.
        has_csvs = bool(busbar) and all(_signals._has_lcoe_inputs(d) for d in dirs)
        if has_csvs and not workbook:
            for d in dirs:
                problem = _lcoe.supply_problem(d, busbar, country.electricity_fuel)
                if problem:
                    raise SystemExit(f"experiment {args.experiment!r} cannot price electricity: {problem}")
        lcoe_ok = has_csvs
        if not (workbook or lcoe_ok):
            raise SystemExit(
                f"experiment {args.experiment!r} needs an energy-price source, but 'auto' has neither "
                "a cost-of-electricity workbook nor the LCOE inputs (CountryConfig.busbar_electricity "
                "+ the ProductionByTechnologyByMode / UseByTechnologyByMode / annual cost CSVs) in "
                "both scenario dirs (see the export checklist above). A MUIOGO CBC solve produces the "
                "LCOE CSVs; set busbar_electricity for the country. (The EBb4 marginal is NOT an 'auto' "
                "source -- it is a degenerate short-run price, opt-in via kind='marginal' only.)")
    og_model = {"repo": entry.key, "package": entry.package, "version": entry.version,
                "env_python": entry.env_python,
                "baseline_run": os.path.abspath(args.og_baseline) if args.og_baseline else None,
                "reform_run": os.path.abspath(cfg.og_reform_run) if cfg.og_reform_run else None}
    try:
        prebuilt = (export_baseline or partial(runtime.export_baseline, cfg=cfg))(country, args.out)
    except registry.OneIndustryError as e:
        raise SystemExit(str(e)) from e
    solve_reform = solve_reform or partial(runtime.solve_reform, cfg=cfg)
    began = time.time()
    ctx = framework.run(exp, country, prebuilt=prebuilt, solve_reform=solve_reform, out_root=args.out, listen=listen)
    seconds = time.time() - began
    print_report(ctx)
    if ctx.base_tpi is not None and ctx.reform_tpi is not None:
        import os

        from .report import macro_table
        mt_path = os.path.join(args.out, args.experiment, "macro_table.csv")
        try:
            os.makedirs(os.path.dirname(mt_path), exist_ok=True)
            macro_table(ctx.base_tpi, ctx.reform_tpi, country.scenario.og_start_year).to_csv(mt_path)
            print("Wrote macro table:", mt_path)
        except Exception as e:  # noqa: BLE001 -- the CSV is a convenience; never fail the run for it
            print(f"(macro table CSV skipped: {type(e).__name__})")
    if ctx.clews_inputs:
        written = clews_io.write_all(ctx, os.path.join(args.out, args.experiment, "clews_inputs"))
        print("Wrote CLEWS inputs:", written)
    baseline_dir = ctx.baseline_dir
    from .provenance import run_versions
    versions = run_versions(entry, baseline_dir)   # read live: linker, OG env, checkout, baseline
    og_model["version"] = (versions.get("og_model_checkout") or {}).get("commit")
    og_model["register_version"] = entry.version
    for w in versions["warnings"]:
        print("version note:", w)
    manifest = write_run_manifest(os.path.join(args.out, args.experiment), exp, country, ctx,
                                  clews_run=args.clews_run, og_model=og_model,
                                  baseline_dir=baseline_dir, gbd_csv=country.gbd_burden_csv,
                                  versions=versions,
                                  link_parameters=link_params.record())
    print("Wrote run manifest:", manifest)
    if ctx.extras.get("not_valid"):
        raise SystemExit("The run finished, but its results are NOT VALID and must not be used:\n  - "
                         + "\n  - ".join(ctx.extras["not_valid"]))
    if getattr(args, "each_channel", False):
        from . import each_channel
        folder = os.path.join(args.out, args.experiment, "each_channel")
        each_channel.show(each_channel.run(ctx, prebuilt, solve_reform, folder, seconds=seconds), folder)
    return ctx


def main(argv=None, *, solve_reform=None):
    """``solve_reform`` replaces the link's own OG solve (runtime.solve_reform) in ``run`` and ``loop``."""
    for stream in (sys.stdout, sys.stderr):                     # a Windows console may lack a letter that a name or a unit has
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog=os.environ.get("OGLINK_COMMAND", "oglink"))
    sub = ap.add_subparsers(dest="cmd")

    rp = sub.add_parser("run", help="run a named experiment")
    rp.add_argument("experiment")
    rp.add_argument("--country", default=None,
                    help="country to run (name / UN code / og-repo key, e.g. 'phl' or 'og-zaf'); "
                         "default: $OGLINK_COUNTRY, else the packaged PHL example")
    rp.add_argument("--countries", default=None,
                    help="countries JSON defining your own CountryConfig entries (default: "
                         "$OGLINK_COUNTRIES, else ./oglink_countries.json if present; see "
                         "oglink_countries.example.json)")
    rp.add_argument("--workers", type=int, default=7, help="OG-Core J-loop worker processes (use multiprocess; avoid 1)")
    rp.add_argument("--out", default="./oglink_runs")
    rp.add_argument("--each-channel", action="store_true",
                    help="after 'coupled', also show what each channel adds. It solves the economy again up to five times")
    rp.add_argument("--no-progress", action="store_true")
    rp.add_argument("--rebuild-baseline", action="store_true",
                    help="force a fresh baseline solve, ignoring any cached one (e.g. to pick up newer "
                         "UN demographics or a re-baked calibration)")
    rp.add_argument("--no-warm-start", action="store_true",
                    help="do not switch on the country's own warm start for the reform solve (on by default)")
    rp.add_argument("--og-baseline", default=None,
                    help="a SOLVED OG baseline run folder (model_params.pkl, SS/, TPI/), e.g. a country "
                         "example's OUTPUT_BASELINE or a MUIOGO OG run: the coupled run uses that model as "
                         "is. Without it, a baseline is built from the country's files (fallback).")
    rp.add_argument("--og-reform", default=None, help=OG_REFORM)
    rp.add_argument("--params", default=None,
                    help="this run's linker settings file: a JSON object holding only the settings it "
                         "changes (see oglink/data/oglink_default_parameters.json). Default: "
                         "oglinkParams.json in the --clews-run folder, if present")
    rp.add_argument("--clews-base", default=None,
                    help="CLEWS baseline scenario dir (overrides $OGLINK_CLEWS_BASE / the MUIOGO-install "
                         "resolution); e.g. <MUIOGO>/WebAPP/DataStorage/<case>/res/<run>/csv")
    rp.add_argument("--clews-reform", default=None, help="CLEWS reform scenario dir (the reform side)")
    rp.add_argument("--clews-run", default=None,
                    help="CLEWS/MUIOGO run dir: recorded in the manifest, and where the run's linker "
                         "settings file (oglinkParams.json) is looked for")

    import os as _os
    wb = sub.add_parser("writeback", help="apply identified OG demand feedback through MUIOGO")
    wb.add_argument("--run", required=True, help="coupled run holding clews_inputs and oglink_manifest.json")
    wb.add_argument("--country", required=True)
    wb.add_argument("--countries", default=None, help="countries JSON, as for the run command")
    wb.add_argument("--case", default=_os.environ.get("OGLINK_CLEWS_CASE"))
    wb.add_argument("--base-caserun", default=_os.environ.get("OGLINK_CLEWS_REFORM_RUN"),
                    help="caserun to clone; must match the manifest's CLEWS reform caserun")
    wb.add_argument("--scenario", default=None,
                    help="write layer; must be the last active scenario (default: select it automatically)")
    wb.add_argument("--datastorage", default=None, help="DataStorage holding the source case")
    wb.add_argument("--muiogo-url", default=_os.environ.get("OGLINK_MUIOGO_URL", "http://127.0.0.1:5000"))
    wb.add_argument("--solver", default="CBC")
    wb.add_argument("--demand", choices=("replace", "scale"), default=None,
                    help="needed only when the policy caserun's demand or rates differ from the base run's: 'replace' "
                         "an earlier round of this feedback, or 'scale' a demand that is part of the policy")
    wb.add_argument("--with-emissions-penalty", action="store_true")
    wb.add_argument("--dry-run", action="store_true", help="write the patch without posting or solving")

    mt = sub.add_parser("match", help="solve the CLEWS runs again, in a copy, with the economy's price of equipment and one "
                                      "past; do this before the coupled run")
    mt.add_argument("--country", required=True)
    mt.add_argument("--countries", default=None, help="countries JSON, as for the run command")
    mt.add_argument("--case", required=True, help="the case in MUIOGO; it is not changed")
    mt.add_argument("--base-caserun", required=True)
    mt.add_argument("--policy-caserun", required=True, nargs="+", help="one policy run or more")
    mt.add_argument("--og-baseline", default=None, help="a solved OG baseline run folder, as for the run command")
    mt.add_argument("--workers", type=int, default=7)
    mt.add_argument("--copy-name", default=None, help="name of the copy (default: <case>_matched)")
    mt.add_argument("--replace-copy", action="store_true", help="make the copy again when it exists; only a copy that the "
                                                                "link made can be replaced")
    mt.add_argument("--datastorage", default=None, help="DataStorage holding the case")
    mt.add_argument("--muiogo-url", default=_os.environ.get("OGLINK_MUIOGO_URL", "http://127.0.0.1:5000"))
    mt.add_argument("--solver", default="CBC")
    mt.add_argument("--out", default="./oglink_runs/match")
    mt.add_argument("--dry-run", action="store_true", help="write the rates without posting or solving")

    lp = sub.add_parser("loop", help="repeat a coupled run until CLEWS plans for the demand the economy has")
    lp.add_argument("experiment", nargs="?", default="coupled")
    lp.add_argument("--country", required=True)
    lp.add_argument("--countries", default=None, help="countries JSON, as for the run command")
    lp.add_argument("--case", required=True, help="the case in MUIOGO; it is not changed. Best after 'match'")
    lp.add_argument("--base-caserun", required=True)
    lp.add_argument("--policy-caserun", required=True)
    lp.add_argument("--og-baseline", default=None, help="a solved OG baseline run folder, as for the run command")
    lp.add_argument("--og-reform", default=None, help=OG_REFORM)
    lp.add_argument("--rounds", type=int, default=6, help="the most rounds (default 6)")
    lp.add_argument("--close-enough", type=float, default=1.0, metavar="PERCENT",
                    help="settled when no final use's demand moves by more than this in any year (default 1)")
    lp.add_argument("--demand", choices=("replace", "scale"), default=None,
                    help="needed only when the policy run's demand or rates differ from the base run's: 'scale' when that is part "
                         "of the policy")
    lp.add_argument("--each-channel", action="store_true", help="when the models agree, also show what each channel adds")
    lp.add_argument("--start-plan", default=None, metavar="CSV_FOLDER",
                    help="begin with this CLEWS result of the policy, such as the last round of a loop that stopped")
    lp.add_argument("--copy-name", default=None, help="name of the copy (default: <case>_loop)")
    lp.add_argument("--replace-copy", action="store_true", help="make the copy again when it exists")
    lp.add_argument("--datastorage", default=None, help="DataStorage holding the case")
    lp.add_argument("--muiogo-url", default=_os.environ.get("OGLINK_MUIOGO_URL", "http://127.0.0.1:5000"))
    lp.add_argument("--solver", default="CBC")
    lp.add_argument("--params", default=None, help="linker settings file, as for the run command")
    lp.add_argument("--workers", type=int, default=7)
    lp.add_argument("--no-progress", action="store_true")
    lp.add_argument("--no-warm-start", action="store_true")
    lp.add_argument("--rebuild-baseline", action="store_true")
    lp.add_argument("--out", default="./oglink_runs/loop")

    sc = sub.add_parser("scenario", help="one file for both models: check it, or run it until they agree")
    sc.add_argument("what", choices=("check", "run"), help="'check' solves nothing: it says what happens in each model and what is missing")
    sc.add_argument("file", help="the scenario file (docs/connections.md has an example)")
    sc.add_argument("--countries", default=None, help="countries JSON, as for the run command")
    sc.add_argument("--og-baseline", default=None, help="a solved OG baseline run folder, as for the run command")
    sc.add_argument("--each-channel", action="store_true", help="at the end, also show what each channel adds")
    sc.add_argument("--replace", action="store_true", help="replace the results of an earlier version of this scenario")
    sc.add_argument("--rounds", type=int, default=6, help="the most rounds (default 6)")
    sc.add_argument("--close-enough", type=float, default=1.0, metavar="PERCENT", help="as for the loop command (default 1)")
    sc.add_argument("--datastorage", default=None, help="DataStorage holding the case")
    sc.add_argument("--muiogo-url", default=_os.environ.get("OGLINK_MUIOGO_URL", "http://127.0.0.1:5000"))
    sc.add_argument("--solver", default="CBC")
    sc.add_argument("--params", default=None, help="linker settings file, as for the run command")
    sc.add_argument("--workers", type=int, default=7)
    sc.add_argument("--no-progress", action="store_true")
    sc.add_argument("--no-warm-start", action="store_true")
    sc.add_argument("--rebuild-baseline", action="store_true")
    sc.add_argument("--out", default="./oglink_runs/scenarios")

    from . import (  # the linked baseline: connect once, then simulate
        linked,
        results,
        scenarios,
        simulate,
    )
    linked.add_command(sub)
    simulate.add_command(sub)
    scenarios.add_command(sub)
    results.add_command(sub)
    from . import preflight as report
    report.add_command(sub)

    ck = sub.add_parser("check", help="see what a CLEWS case has and lacks for the link (nothing is solved)")
    ck.add_argument("--country", default=None, help="as for the run command")
    ck.add_argument("--countries", default=None, help="countries JSON, as for the run command")
    ck.add_argument("--clews-base", default=None, help="csv folder of the CLEWS base run")
    ck.add_argument("--clews-reform", default=None, help="csv folder of the policy run (default: the base run)")

    sub.add_parser("list", help="list named experiments")
    sub.add_parser("channels", help="the nine connections between the two models, and the older experiments")

    mp = sub.add_parser("models", help="manage the installed OG-model register")
    msub = mp.add_subparsers(dest="models_cmd")
    mr = msub.add_parser("register", help="record an installed OG model by its checkout dir")
    mr.add_argument("--path", required=True, help="the OG model's checkout dir (must contain .venv/)")
    mr.add_argument("--python", default=None,
                    help="explicit interpreter for a non-uv env (conda/system); bypasses the "
                         ".venv/{bin,Scripts} probe. Pair with --source-dir if it lives outside <path>/.venv")
    mr.add_argument("--source-dir", default=None,
                    help="the package source dir, if not <path>/<package> (needed when --python points "
                         "outside <path>/.venv, since the source can't be derived from the interpreter)")
    mr.add_argument("--key", default=None, help="repo key (default: the dir name, e.g. OG-PHL -> og-phl)")
    mr.add_argument("--calibration", default=None,
                    help="multisector param file to use (default: auto-pick the lone couplable one, "
                         "else single-industry)")
    mr.add_argument("--no-discovery", action="store_true",
                    help="skip calibration discovery (record single-industry unless --calibration given)")
    mr.add_argument("--registry", default=None, help="register file to write (default: $OGLINK_MODEL_REGISTRY or ./og_model_registry.json)")
    mc = msub.add_parser("calibrations", help="show a registered model's calibration choices (no solve)")
    mc.add_argument("model", help="repo key / package / country (e.g. og-phl)")
    mc.add_argument("--refresh", action="store_true",
                    help="re-read the package source (cheap) and update the saved status")
    mc.add_argument("--registry", default=None)
    ml = msub.add_parser("list", help="list registered OG models")
    ml.add_argument("--registry", default=None)

    args = ap.parse_args(argv)

    if args.cmd == "writeback":
        from .writeback import run_writeback
        try:
            return run_writeback(args)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            raise SystemExit(str(exc)) from exc
    if args.cmd == "match":
        from .match import run_match
        try:
            return run_match(args)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            raise SystemExit(str(exc)) from exc
    if args.cmd == "loop":
        from .loop import run_loop
        try:
            return run_loop(args, solve_reform=solve_reform)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            raise SystemExit(str(exc)) from exc
    if args.cmd == "scenario":
        from .registry import ModelNotInstalledError
        from .scenario import run_scenario
        try:
            return run_scenario(args, solve_reform=solve_reform)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ModelNotInstalledError) as exc:
            raise SystemExit(str(exc)) from exc
    if args.cmd in ("connect", "simulate"):
        from .registry import ModelNotInstalledError
        try:
            return linked.connect(args) if args.cmd == "connect" else simulate.simulate(args, solve_reform=solve_reform)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ModelNotInstalledError) as exc:
            raise SystemExit(str(exc)) from exc
    if args.cmd in ("scenarios", "results"):
        try:
            return (scenarios if args.cmd == "scenarios" else results).show(args)
        except (OSError, ValueError, KeyError) as exc:
            raise SystemExit(str(exc)) from exc
    if args.cmd == "check":
        return _check_clews(args)
    if args.cmd == "preflight":
        try:
            return report.preflight(args)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            raise SystemExit(str(exc)) from exc
    if args.cmd == "list":
        import inspect
        for n in experiments.names():
            doc = (inspect.getdoc(experiments.get(n)) or "").splitlines()
            print(f"{n:16} {doc[0] if doc else ''}")
        return
    if args.cmd == "channels":
        import inspect

        from . import channels, results
        print("The nine connections. `simulate` uses each one the scenario needs:\n")
        for i, ((title, way, what), ident) in enumerate(zip(results.NINE, results.IDS), 1):
            print(f"  {i} {title:21} {way:16}  {what}  [{ident}]")
        print("\nOlder experiments, one at a time with `run` (`list` names them):\n")
        for name in (n for n in dir(channels) if not n.startswith("_")):
            fn = getattr(channels, name)
            if not (callable(fn) and getattr(fn, "__module__", "") == channels.__name__):
                continue
            direction = "og->clews" if name.startswith("emit_") else "clews->og / policy"
            doc = (inspect.getdoc(fn) or "").splitlines()
            print(f"  {name:20} {direction:18} {doc[0] if doc else ''}")
        return
    if args.cmd == "models":
        from . import discovery, models
        if args.models_cmd == "register":
            rec = models.register(args.path, key=args.key, registry_file=args.registry,
                                  calibration=args.calibration, run_discovery=not args.no_discovery,
                                  python=args.python, source_dir=args.source_dir)
            print(f"registered {rec['key']} ({rec['package']} {rec['version'] or '?'}) -> {rec['env_python']}")
            cal = rec.get("calibration")
            print(f"  calibration: {cal if cal else '(single-industry -- energy channels skip)'}")
            if rec.get("findings"):
                discovery.print_calibrations(rec["findings"], print)
            print(f"  written to {rec['registry']}")
        elif args.models_cmd == "calibrations":
            findings = models.calibrations(args.model, args.registry, refresh=args.refresh)
            if findings is None:
                print(f"no calibration status for {args.model} (not discovered and no source on disk)")
            else:
                if findings.get("discovered_at") and not args.refresh:
                    print(f"  (saved status from {findings['discovered_at']}; --refresh to re-read)")
                discovery.print_calibrations(findings, print)
        elif args.models_cmd == "list":
            rows = models.list_models(args.registry)
            if not rows:
                print("no OG models registered (run: python -m oglink models register --path <dir>)")
            for key, pkg, ver, cal, cc, ok in rows:
                coup = "" if cc is None else f" couplable={cc}"
                print(f"  [{'x' if ok else ' '}] {key:10} {pkg:12} {ver or '?':8} "
                      f"calib={cal or 'single-industry'}{coup}" + ("" if ok else "  (interpreter missing)"))
        else:
            mp.print_help()
        return
    if args.cmd == "run":
        from .loop import after_one_pass
        if note := after_one_pass(run_pass(args, solve_reform=solve_reform)):
            print("[check]", note)
        return

    ap.print_help()


if __name__ == "__main__":
    main()
