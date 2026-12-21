"""Which versions produced a run, read live at the end of the run.

The linker, OG-Core, the country model and CLEWS all move independently, so a coupled result is only
traceable if its run record says exactly which code made it. This module reads that live:

* the linker's own git commit (the repository holding this package);
* what the country model's interpreter actually imports -- OG-Core and the country package, with their
  versions, the files they load from, and the commit they were installed from -- probed by starting
  that interpreter exactly the way a solve starts it (same environment, same working folder);
* the git commit of the country model's checkout;
* the OG-Core version the (possibly cached, older) baseline was solved with.

It records the stale value from the installed-model list too, and turns mismatches into plain
warnings. Nothing here may stop a run: any failure is recorded as ``None`` or an ``error`` string.
"""
from __future__ import annotations

import json
import os
import subprocess

from . import runtime

# Runs inside the country model's interpreter. Prints one JSON object: for each module, its version,
# the file it loaded from, and where its distribution was installed from (PEP 610 direct_url.json).
_PROBE = r"""
import importlib, json, sys
import importlib.metadata as md
dists = md.packages_distributions()
out = {}
for name in sys.argv[1:]:
    rec = {}
    try:
        mod = importlib.import_module(name)
        rec["version"] = getattr(mod, "__version__", None)
        rec["file"] = getattr(mod, "__file__", None)
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
    for dist in dists.get(name, []):
        try:
            d = md.distribution(dist)
            rec.setdefault("version", d.version)
            rec["dist_version"] = d.version
            raw = d.read_text("direct_url.json")
            if raw:
                du = json.loads(raw)
                rec["installed_from"] = du.get("url")
                rec["installed_commit"] = (du.get("vcs_info") or {}).get("commit_id")
                rec["editable"] = bool((du.get("dir_info") or {}).get("editable"))
        except Exception as e:
            rec["dist_error"] = f"{type(e).__name__}: {e}"
        break
    out[name] = rec
print(json.dumps(out))
"""


def git_state(path):
    """Commit, branch and whether tracked files have uncommitted changes, for the git repository that
    contains ``path``; ``None`` when ``path`` is not inside a git repository or git is unavailable."""
    if not path:
        return None
    d = path if os.path.isdir(path) else os.path.dirname(path)

    def git(*args):
        r = subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, timeout=15, check=False)
        return r.stdout.strip() if r.returncode == 0 else None

    try:
        commit = git("rev-parse", "HEAD")
        if not commit:
            return None
        status = git("status", "--porcelain", "--untracked-files=no")
        return {"repo": git("rev-parse", "--show-toplevel"), "commit": commit,
                "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
                "uncommitted_changes": bool(status) if status is not None else None}
    except (OSError, subprocess.SubprocessError):
        return None


def probe_og_env(entry, timeout=180):
    """What the country model's interpreter imports for ``ogcore`` and its country package, started the
    way a solve starts it (``runtime.og_env()``, inherited working folder)."""
    try:
        r = subprocess.run([entry.env_python, "-c", _PROBE, "ogcore", entry.package],
                           env=runtime.og_env(), capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace", check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": f"{type(e).__name__}: {e}"}
    if r.returncode != 0:
        return {"error": (r.stderr or r.stdout).strip()[-500:]}
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": f"unreadable probe output: {r.stdout[-300:]!r}"}


def _baseline_ogcore(baseline_dir):
    """The OG-Core version recorded when the baseline in ``baseline_dir`` was solved (it may be a cached
    baseline from an earlier run), or ``None``."""
    meta = os.path.join(baseline_dir or "", "baseline_meta.json")
    try:
        with open(meta, encoding="utf-8") as f:
            return json.load(f).get("ogcore_version")
    except (OSError, ValueError):
        return None


def run_versions(entry, baseline_dir=None):
    """The ``versions`` block of a run record, plus plain-language ``warnings`` for any mismatch."""
    env = probe_og_env(entry)
    pkg = env.get(entry.package) or {}
    core = env.get("ogcore") or {}
    from .registry import package_source_dir
    checkout = git_state(pkg.get("file")) or git_state(package_source_dir(entry))
    # an editable or local OG-Core has no installed commit: read the commit of the folder it loads from
    core_checkout = (git_state(core.get("file"))
                     if core.get("editable") or (core.get("file") and not core.get("installed_commit"))
                     else None)
    versions = {
        "linker": git_state(os.path.dirname(os.path.abspath(__file__))),
        "og_env": env,
        "ogcore_checkout": core_checkout,
        "og_model_checkout": checkout,
        "og_model_register_commit": entry.version,
        "baseline_ogcore_version": _baseline_ogcore(baseline_dir),
    }
    warnings = []
    if "error" in env:
        warnings.append(f"could not read the country model's versions: {env['error'][:200]}")
    if checkout and entry.version and checkout["commit"] != entry.version:
        warnings.append(f"the installed-model list records {entry.package} at {entry.version[:8]}, but the "
                        f"checkout that ran is at {checkout['commit'][:8]}; the run used the checkout")
    if checkout and checkout.get("uncommitted_changes"):
        warnings.append(f"{entry.package}'s checkout had uncommitted changes when this run ended")
    base_v, run_v = versions["baseline_ogcore_version"], core.get("version")
    if base_v and run_v and base_v != run_v:
        warnings.append(f"the baseline was solved with ogcore {base_v} but this run's reform used ogcore "
                        f"{run_v}; rerun with --rebuild-baseline before comparing the two")
    versions["warnings"] = warnings
    return versions
