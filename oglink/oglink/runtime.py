"""The link-side run orchestrator. numpy/stdlib only -- it imports NO ogcore and NO country package.
To solve, it looks up the country's OG model in the registry and drives that model's OWN interpreter as
a subprocess (oglink.og_runner), handing over data files (JSON overrides in, .npz solutions out).
The link and the OG model stay in separate, independently-installed environments.

  export_baseline(country) -> (og_reform template, base_tpi, baseline_dir, baseline_arrays)
  solve_reform(og_reform, baseline_arrays, health_shock, base_dir, reform_dir, country) -> reform_tpi

These are injected into framework.run (replacing the old in-process build/solve/apply_health). The
baseline export is content-addressed + cached, so a battery of reforms re-uses one solved baseline.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass

from . import registry, serde

# parent of the oglink/ package dir -- put on the subprocess PYTHONPATH so the OG env's python
# can import oglink.og_runner (+ the pure-python serde/_demog/health_pop/progress it
# uses) from the link source, while ogcore + the country package come from the OG env.
_LINK_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@dataclass
class RunnerConfig:
    num_workers: int = 1
    show_progress: bool = True
    ss: bool = False                 # steady-state-only solve (fast; for the SS smoke / ss_smoke battery)
    registry_path: str | None = None
    rebuild: bool = False            # force a fresh baseline solve, ignoring any cached one (e.g. to pick
                                     # up newer UN demographics or a re-baked calibration)
    warm_start: bool = True              # switch on the country's own warm start for reform solves
    og_baseline_run: str | None = None   # a SOLVED baseline run folder (model_params.pkl + SS/ + TPI/) to
                                         # couple to as is; None -> the fallback builds one from the
                                         # country's files
    og_reform_run: str | None = None     # the user's own SOLVED reform against that baseline: the link's changes go on top
    og_changes: str | None = None        # instead of og_reform_run: a file with the settings it changes (og_changes.py)


def config(args) -> RunnerConfig:
    """The options of a command line, as the runner needs them. A command that lacks an option uses its default."""
    has = lambda name, default=None: getattr(args, name, default)
    return RunnerConfig(num_workers=args.workers, show_progress=not has("no_progress", False), rebuild=has("rebuild_baseline", False),
                        og_baseline_run=args.og_baseline, og_reform_run=has("og_reform"), og_changes=has("og_changes"),
                        warm_start=not has("no_warm_start", False))


def og_env():
    """The environment every OG-side process gets: this folder's source on PYTHONPATH so the OG model's
    interpreter can import ``oglink.og_runner``, unbuffered UTF-8 output. Shared by the solves and the
    version probe (``oglink.provenance``) so the probe sees exactly what a solve imports."""
    env = dict(os.environ)
    env["PYTHONPATH"] = _LINK_ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"      # make the CHILD emit UTF-8 (else Windows encodes stdout as cp1252)
    return env


def _run(entry, args, label, log_path=None):
    """Subprocess the OG runner, streaming its combined output LIVE to the parent's stderr and -- when
    ``log_path`` is given -- to a persisted per-run ``solve.log``. So a solve that FAILS or is KILLED
    always leaves a durable trail to trace back what happened (the old capture-then-dump lost everything
    on a SIGKILL). ``PYTHONUNBUFFERED`` keeps the last lines from being swallowed by buffering on a kill.
    Raises (naming the log) on a non-zero exit; ``oglink.solve_log`` distills the log into a verdict."""
    env = og_env()
    if log_path:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logf = open(log_path, "w", encoding="utf-8") if log_path else None
    try:
        # Pin BOTH ends to UTF-8: PYTHONIOENCODING (above) makes the child ENCODE stdout as UTF-8, and
        # encoding= makes THIS parent DECODE it as UTF-8 -- otherwise on Windows the child would write
        # cp1252 and the parent mis-read it. errors="replace" guarantees an odd byte can never abort an
        # otherwise-successful solve mid-stream.
        proc = subprocess.Popen([entry.env_python, "-m", "oglink.og_runner", *args], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                encoding="utf-8", errors="replace")
        for line in proc.stdout:                           # surface runner diagnostics (progress, RC_SS) live
            sys.stderr.write(line)
            if logf:
                logf.write(line)
                logf.flush()
        rc = proc.wait()
    finally:
        if logf:
            logf.close()
    if rc != 0:
        where = f" Solve log: {log_path}" if log_path else " See stderr above."
        raise RuntimeError(f"og_runner {label} failed (exit {rc}) in the {entry.package} "
                           f"env [{entry.env_python}].{where}")
    return rc


def _cache_dir(out_root, entry, country, cfg):
    # the baseline is per-OG-model + scenario-independent; key the cache by the model + version + the
    # CHOSEN calibration, so switching calibrations (e.g. single-industry <-> multisector) never reuses
    # a baseline solved at a different aggregation.
    cal = os.path.splitext(entry.calibration)[0] if entry.calibration else "default"
    tag = f"{entry.key}-{entry.version or 'na'}-{cal}" + ("-ss" if cfg.ss else "")
    return os.path.join(out_root, "_og_baseline_cache", tag)


def _cache_current(cache, params_npz):
    """A cached baseline is reusable only if its params .npz exists AND its baseline_meta.json is at the
    CURRENT schema (carrying the discovered concordance). A meta written by an older link (no
    schema_version / no "concordance") is a MISS -- reusing it would silently make every energy channel
    skip on a baseline that may actually be energy-capable. The cache tag keys on the OG-package version,
    which does NOT change when the link's discovery logic changes, so this contract check is what
    invalidates a stale cache."""
    meta_path = os.path.join(cache, "baseline_meta.json")
    if not (os.path.exists(params_npz) and os.path.exists(meta_path)):
        return False
    try:
        with open(meta_path, encoding="utf-8-sig") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return False
    return int(meta.get("schema_version", 0)) >= serde.BASELINE_META_SCHEMA and "concordance" in meta


def _load_saved_baseline(entry, cfg, out_root):
    """Couple to a SOLVED baseline run as is: the OG side exports its saved parameters and results (no
    rebuild, no solve) into a cache folder keyed by the run's path. Re-exported every run -- it is cheap,
    and so a changed or re-solved baseline can never be served stale."""
    import hashlib
    run = os.path.abspath(cfg.og_baseline_run)
    own = {k: os.path.abspath(v) for k, v in (("--og-reform", cfg.og_reform_run), ("--og-changes", cfg.og_changes)) if v}
    if len(own) > 1:
        raise ValueError("give the OG reform as a solved run or as a file with its changes, not both")
    tag = f"{entry.key}-run-{hashlib.sha256(' '.join([run, *own.values()]).encode()).hexdigest()[:10]}" + ("-ss" if cfg.ss else "")
    cache = os.path.join(out_root, "_og_baseline_cache", tag)
    os.makedirs(cache, exist_ok=True)
    args = ["load-baseline", "--run-dir", run, "--og-package", entry.package, "--out-dir", cache]
    for option, value in own.items():
        args += [option, value]
    if cfg.ss:
        args.append("--ss")
    _run(entry, args, "load-baseline", log_path=os.path.join(cache, "load.log"))
    # a run of the link starts from the model with the user's own changes; without any, that is the baseline's
    og, base_tpi, baseline_arrays = serde.load_baseline_bundle(
        os.path.join(cache, "start_params.npz" if own else "baseline_params.npz"), os.path.join(cache, "baseline_solution.npz"))
    registry.refuse_one_industry(entry, int(og.M))
    return og, base_tpi, cache, baseline_arrays


def export_baseline(country, out_root="./oglink_runs", cfg: RunnerConfig | None = None):
    """Ensure a solved baseline exists for ``country`` (subprocess the OG runner if not cached), then load
    its exported params + solution. Returns (OGParams template, base_tpi, baseline_dir, baseline_arrays)."""
    cfg = cfg or RunnerConfig()
    entry = registry.lookup(country, path=cfg.registry_path)         # fail-fast before any subprocess
    if (cfg.og_reform_run or cfg.og_changes) and not cfg.og_baseline_run:
        raise ValueError("an OG reform needs the solved baseline it was made against (--og-baseline)")
    if cfg.og_baseline_run:
        return _load_saved_baseline(entry, cfg, out_root)
    registry.refuse_one_industry(entry)                              # before the solve, which takes minutes
    cache = _cache_dir(out_root, entry, country, cfg)
    params_npz = os.path.join(cache, "baseline_params.npz")
    solution_npz = os.path.join(cache, "baseline_solution.npz")
    if cfg.rebuild or not _cache_current(cache, params_npz):
        os.makedirs(cache, exist_ok=True)
        args = ["export-baseline", "--og-package", entry.package,
                "--params-resource", entry.params_resource_name,
                "--og-start-year", str(country.scenario.og_start_year),
                "--num-workers", str(cfg.num_workers), "--out-dir", cache]
        if entry.calibration:           # the chosen multisector calibration (else single-industry default)
            args += ["--calibration", entry.calibration]
        if cfg.ss:
            args.append("--ss")
        if not cfg.show_progress:
            args.append("--no-progress")
        _run(entry, args, "export-baseline", log_path=os.path.join(cache, "solve.log"))
    og, base_tpi, baseline_arrays = serde.load_baseline_bundle(params_npz, solution_npz)
    registry.refuse_one_industry(entry, int(og.M))
    return og, base_tpi, cache, baseline_arrays


def describe(country, out_root="./oglink_runs"):
    """The OG model from its files, without a solution: what ``export_baseline`` returns, with None for the solution."""
    entry = registry.lookup(country)
    folder = os.path.join(out_root, "_og_model", entry.key)
    registry.refuse_one_industry(entry)
    args = ["describe", "--og-package", entry.package, "--params-resource", entry.params_resource_name, "--out-dir", folder]
    if entry.calibration:
        args += ["--calibration", entry.calibration]
    _run(entry, args, "describe", log_path=os.path.join(folder, "describe.log"))
    og, arrays = serde.load_params_npz(os.path.join(folder, "baseline_params.npz"))
    registry.refuse_one_industry(entry, int(og.M))
    return og, None, folder, arrays


def _baseline_source_run(base_dir):
    """The solved run a loaded baseline came from (``baseline_meta.json``'s ``source_run``), or None."""
    try:
        with open(os.path.join(base_dir, "baseline_meta.json"), encoding="utf-8-sig") as f:
            return json.load(f).get("source_run")
    except (OSError, ValueError):
        return None


def solve_reform(og_reform, baseline_arrays, health_shock, base_dir, reform_dir, country,
                 cfg: RunnerConfig | None = None):
    """Serialize the channels' parameter overrides (+ a health shock if any), subprocess the OG runner to
    solve the reform in the OG env, and load the reform solution back. Returns reform_tpi (a dict)."""
    cfg = cfg or RunnerConfig()
    entry = registry.lookup(country, path=cfg.registry_path)
    os.makedirs(reform_dir, exist_ok=True)
    overrides = os.path.join(reform_dir, "reform_overrides.json")
    serde.write_overrides_json(serde.diff_against_baseline(og_reform, baseline_arrays), overrides)
    args = ["solve-reform", "--baseline-dir", base_dir, "--reform-dir", reform_dir,
            "--overrides", overrides, "--num-workers", str(cfg.num_workers),
            # the reform rebuilds the baseline fresh, so pass the same build inputs as export-baseline:
            "--og-package", entry.package, "--params-resource", entry.params_resource_name,
            "--og-start-year", str(country.scenario.og_start_year)]
    if entry.calibration:               # MUST match export-baseline's calibration (fresh rebuild)
        args += ["--calibration", entry.calibration]
    if not cfg.warm_start:
        args.append("--no-warm-start")
    source_run = _baseline_source_run(base_dir)
    if source_run:                      # the baseline was loaded from a solved run: start from its model
        args += ["--baseline-run", source_run]
        own = os.path.join(base_dir, "og_changes.json")
        if os.path.exists(own):         # the user's own reform of the OG model comes first
            args += ["--og-changes", own]
    if health_shock is not None:
        hpath = os.path.join(reform_dir, "health.json")
        serde.write_health_json(health_shock, hpath)
        args += ["--health-shock", hpath]
    if cfg.ss:
        args.append("--ss")
    if not cfg.show_progress:
        args.append("--no-progress")
    _run(entry, args, "solve-reform", log_path=os.path.join(reform_dir, "solve.log"))
    sol_npz = os.path.join(reform_dir, "reform_solution.npz")
    if not os.path.exists(sol_npz):
        raise RuntimeError(f"og_runner solve-reform produced no reform_solution.npz in {reform_dir}")
    return serde.load_solution(sol_npz)
