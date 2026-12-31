"""The OG-model registry: where each onboarded country model's environment lives, so the link can
locate and launch it as a subprocess without importing it. Stdlib-only (imports in the link env).

Keyed by the OG REPO KEY (e.g. ``og-phl``), mirroring ``OG-Core/scripts/repos.json`` and the universal
installer. An entry is a pure INSTALL RECORD -- ``{package, env_python, version}`` -- nothing about
coupling or calibration, and NOT the UN country code (the OG package owns that: ``ogphl.UN_COUNTRY_CODE``).

The link only READS registries; it never installs. Resolution: an explicit registry (the ``path`` arg or
``$OGLINK_MODEL_REGISTRY``) is used ALONE; otherwise MUIOGO's installed-OG register fills what the link's
own register (``./og_model_registry.json`` > the packaged EMPTY default) lacks. MUIOGO's register lives at
``$MUIOGO_OG_DATA_DIR``/``~/.muiogo/og-state``/``og_calibrations_installed.json`` (MUIOGO PR #502 moved OG
state out of the DataStorage tree; the pre-#502 in-tree path is still read as a legacy fallback, since #502
shipped no migration). On a key collision the link's OWN registration wins: an explicit ``models register``
is a deliberate pin (e.g. a dev worktree) that a later MUIOGO install of the same model must not silently
shadow -- stale-code contamination is exactly the failure the pin exists to prevent. The link maps MUIOGO's
record (``python_path`` / ``local_path`` / ``package_name``) to an entry and picks the couplable calibration
with its OWN discovery (MUIOGO needn't know anything about energy-coupling). A missing/unbuilt model raises
an actionable ModelNotInstalledError.
"""
from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass, replace

from .fixes import fix

ENV_VAR = "OGLINK_MODEL_REGISTRY"

# Platform constant, computed once (MUIOGO convention: `SYSTEM = platform.system()`, e.g.
# scripts/setup_dev.py:50). Used only to ORDER the interpreter-layout probe below.
_IS_WINDOWS = platform.system() == "Windows"


def venv_python(install_dir: str, *, override: str | None = None) -> str:
    """Resolve an OG model checkout's venv interpreter, cross-platform.

    Mirrors MUIOGO's bin-vs-Scripts idiom (``scripts/setup_dev.py`` ``_venv_python``): a uv/venv puts the
    interpreter at ``.venv/Scripts/python.exe`` on Windows and ``.venv/bin/python`` on POSIX. But the link
    RESOLVES an already-built env (it does not create it), so rather than branch on the OS alone it PROBES
    BOTH layouts (the platform-preferred one first) -- so an env copied between machines, or a
    non-standard build, still resolves. ``override`` (``--python``) short-circuits the probe for a
    conda/system interpreter. Returns the existing interpreter path; raises FileNotFoundError listing what
    was tried (fail loud with an actionable message, as MUIOGO's solver resolver does)."""
    if override:
        p = os.path.abspath(os.path.expanduser(override))
        if os.path.exists(p):
            return p
        raise FileNotFoundError(f"--python interpreter {override!r} does not exist (resolved to {p}).")
    venv = os.path.join(install_dir, ".venv")
    win = os.path.join(venv, "Scripts", "python.exe")
    posix = os.path.join(venv, "bin", "python")
    for cand in ((win, posix) if _IS_WINDOWS else (posix, win)):
        if os.path.exists(cand):
            return cand
    raise FileNotFoundError(
        f"no model interpreter under {venv} (looked for {os.path.join('Scripts', 'python.exe')} and "
        f"{os.path.join('bin', 'python')}). Build the model's env first (the OG installer runs "
        f"`uv sync` in {install_dir}), or pass --python <interpreter> for a conda/system env.")


class ModelNotInstalledError(RuntimeError):
    """The requested OG model is not registered, or its environment is not on disk."""


class OneIndustryError(ValueError):
    """The OG model has one industry. CLEWS is about electricity, transport and food, and one industry has none of them apart."""


@dataclass(frozen=True)
class ModelEntry:
    key: str                   # the repo key, e.g. "og-phl" (matches repos.json + the installer)
    package: str               # importable package in the model's env, e.g. "ogphl"
    env_python: str            # absolute path to that env's python interpreter
    version: str | None = None
    calibration: str | None = None   # the CHOSEN multisector param resource (from `models register`'s
                                     # discovery); None -> the package's single-industry default, so the
                                     # energy channels skip. Recorded once at onboarding, used every run.
    source_dir: str | None = None    # the package's SOURCE dir (holds its *.py + param JSONs), so the link
                                     # can read PROD_DICT/CONS_DICT + the calibrations WITHOUT importing it.
                                     # None -> derived from env_python (see package_source_dir).
    discovered: dict | None = None   # the SAVED discovery findings (calibration menu + couplability +
                                     # an 'at' timestamp), recorded at register time so the status is
                                     # durable + user-inspectable without re-running. The authoritative
                                     # CHOICE is `calibration` (edit that to override); `discovered` is the
                                     # record. Re-read with `models calibrations --refresh` (it's cheap).
    source: str | None = None        # where this record came from (MUIOGO's installed models, or a
                                     # development registry file), printed by every run

    @property
    def params_resource_name(self) -> str:
        return f"{self.package}_default_parameters.json"


def _packaged_default() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "og_model_registry.json")


def registry_path(path: str | None = None) -> str:
    """The registry file to use: explicit arg > $OGLINK_MODEL_REGISTRY > ./og_model_registry.json >
    the packaged default."""
    if path:
        return path
    env = os.environ.get(ENV_VAR)
    if env:
        return env
    local = os.path.join(os.getcwd(), "og_model_registry.json")
    return local if os.path.exists(local) else _packaged_default()


def load_registry(path: str | None = None) -> dict[str, ModelEntry]:
    """Parse the installed register into {repo_key: ModelEntry}."""
    rp = registry_path(path)
    with open(rp, encoding="utf-8-sig") as f:   # utf-8-sig: tolerate a BOM if the registry was hand-edited on Windows
        data = json.load(f)
    out: dict[str, ModelEntry] = {}
    for key, e in data.get("models", {}).items():
        out[key] = ModelEntry(key=key, package=e["package"], env_python=e["env_python"],
                              version=e.get("version"), calibration=e.get("calibration"),
                              source_dir=e.get("source_dir"), discovered=e.get("discovered"),
                              source=f"registry file {os.path.abspath(rp)}")
    return out


def package_source_dir(entry: ModelEntry) -> str:
    """The package's source dir (for link-side reading of PROD_DICT/CONS_DICT + calibrations). The stored
    ``source_dir`` if present, else derived from the env interpreter by walking up 3 levels to the install
    dir, then joining the package name. That walk is depth-correct on BOTH platforms -- ``.venv/bin/python``
    (POSIX) and ``.venv/Scripts/python.exe`` (Windows) each sit exactly 3 levels below the install dir --
    so no OS branch is needed here once ``register`` stored the right interpreter. NB: an arbitrary
    ``--python`` interpreter (conda/system) will NOT sit under ``<install>/.venv``, so ``register`` records
    an explicit ``source_dir`` in that case rather than relying on this derivation."""
    if entry.source_dir:
        return entry.source_dir
    install = os.path.dirname(os.path.dirname(os.path.dirname(entry.env_python)))   # .venv/{bin|Scripts}/py -> install
    return os.path.join(install, entry.package)


def industries(entry: ModelEntry) -> tuple:
    """(industry names, the name of the electricity industry) of the chosen calibration; None where unknown."""
    chosen = next((c for c in (entry.discovered or {}).get("candidates", []) if c["file"] == entry.calibration), {})
    names, i = chosen.get("industries"), chosen.get("energy_industry_index")
    return names, (names[i] if names and i is not None else None)


def refuse_one_industry(entry: ModelEntry, M: int | None = None) -> None:
    """The link works with several industries only. ``M``: the number in a solved baseline; without it, the number in the model's chosen file,
    so that nobody waits for a solve that cannot be used."""
    known = (entry.discovered or {}).get("candidates", [])
    in_file = next((c["M"] for c in known if c["file"] == (entry.calibration or entry.params_resource_name)), None)
    if (in_file if M is None else M) != 1:
        return
    several = [c["file"] for c in known if c["M"] > 1]
    if entry.calibration in several:
        how = f"solve the baseline with {entry.calibration} (the model's example with several industries) and give that run"
    elif several:
        folder = os.path.dirname(package_source_dir(entry) or "") or "<its folder>"
        how = (f"this model has {' and '.join(several)}. Choose it: python -m oglink models register --path '{folder}' --key {entry.key} "
               f"--calibration {several[0]}" + (", and solve the baseline with it" if M else ""))
    else:
        how = f"make a calibration of {entry.key} with several industries, and electricity as one of them. There is none yet. Then register the model again"
    raise OneIndustryError(fix(f"the economy model {entry.key} has one industry, and the link needs several. With one, a power plan cannot reach "
                               "the electricity industry or the homes that use it", how))


MUIOGO_HOME_ENV = "OGLINK_MUIOGO_HOME"


def _muiogo_home() -> str | None:
    """The MUIOGO checkout this package belongs to: $OGLINK_MUIOGO_HOME, else the MUIOGO checkout that
    contains this package (the first parent holding both API/ and WebAPP/DataStorage/). None when the
    package is used outside a MUIOGO checkout and the variable is unset. country._muiogo_home uses this
    too, so model-registry and CLEWS-case resolution always agree on where MUIOGO is."""
    env = os.environ.get(MUIOGO_HOME_ENV)
    if env:
        return env
    cur = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    while True:
        if os.path.isdir(os.path.join(cur, "API")) and os.path.isdir(os.path.join(cur, "WebAPP", "DataStorage")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


MUIOGO_OG_STATE_ENV = "MUIOGO_OG_DATA_DIR"


def _own_installation_state_dir() -> str | None:
    """The OG registry of the MUIOGO-AI installation this linker checkout belongs to, or None.

    MUIOGO-AI installs the link at ``<workspace>/ogclews-link``, beside ``<workspace>/manifest.json``,
    and keeps that installation's OG registry inside it (the manifest's ``muiogo.og_state_dir``). A link
    inside such a workspace reads that registry and no other, so on a machine that also has a personal
    MUIOGO it cannot pick up the other installation's models, whatever directory it is run from."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # the link checkout
    manifest = os.path.join(os.path.dirname(root), "manifest.json")
    try:
        with open(manifest, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    link = (data.get("ogclews_link") or {}).get("path")
    if not link or not os.path.isdir(link) or not os.path.samefile(link, root):
        return None                      # a manifest that is not about this checkout
    state = (data.get("muiogo") or {}).get("og_state_dir")
    return state or os.path.join(os.path.dirname(root), "og-state")


def _muiogo_og_state_file() -> str | None:
    """MUIOGO's installed-OG register file, or None. In order:

    1. ``$MUIOGO_OG_DATA_DIR`` (MUIOGO's own variable, so both tools read the same file);
    2. the MUIOGO-AI installation this checkout belongs to (``_own_installation_state_dir``);
    3. ``~/.muiogo/og-state``, MUIOGO's default since MUIOGO PR #502;
    4. a pre-#502 install's in-tree ``WebAPP/DataStorage/OGCore/`` register (no migration shipped).

    When 1 or 2 names a directory, only that one is read: an installation with nothing registered yet
    must not borrow another installation's models."""
    name = "og_calibrations_installed.json"
    pinned = os.environ.get(MUIOGO_OG_STATE_ENV, "").strip() or _own_installation_state_dir()
    if pinned:
        path = os.path.join(pinned, name)
        return path if os.path.isfile(path) else None
    candidates = [os.path.join(os.path.expanduser("~"), ".muiogo", "og-state", name)]
    home = _muiogo_home()
    if home:
        candidates.append(os.path.join(home, "WebAPP", "DataStorage", "OGCore", name))
    return next((c for c in candidates if os.path.isfile(c)), None)


def load_muiogo_registry() -> dict[str, ModelEntry]:
    """MUIOGO's installed-OG register as ``{repo_key: ModelEntry}``, or ``{}`` when there is no MUIOGO
    install / file / usable record. Read-only and FULLY TOLERANT: a missing or corrupt MUIOGO registry
    must never break the link -- it just falls back to the link's own. MUIOGO records where a model is
    installed (``python_path`` / ``local_path`` / ``package_name``); the link's own discovery picks the
    couplable calibration, so the link never depends on MUIOGO understanding coupling."""
    f = _muiogo_og_state_file()
    if not f:
        return {}
    try:
        with open(f, encoding="utf-8-sig") as fh:        # utf-8-sig: tolerate a BOM (MUIOGO writes utf-8)
            records = json.load(fh)["calibrations"].values()
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}
    from . import (
        discovery,  # lazy: keep the module import graph flat (registry loads early)
    )
    out: dict[str, ModelEntry] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        env_python, local_path, package = rec.get("python_path"), rec.get("local_path"), rec.get("package_name")
        if not (env_python and local_path and package):
            continue                                     # not a usable/complete install record
        key = os.path.basename(os.path.normpath(local_path)).lower()    # OG-PHL -> og-phl (repos.json key)
        source_dir = os.path.join(local_path, package)                  # the checkout convention
        calibration = disc = None
        if os.path.isdir(source_dir):
            try:                                         # best-effort: a bad source dir -> single-industry
                disc = discovery.discover_calibrations(source_dir, package)
                calibration = disc.get("recommended")
            except Exception:                            # noqa: BLE001 -- discovery must never break lookup
                disc = None
        out[key] = ModelEntry(key=key, package=package, env_python=env_python,
                              version=rec.get("commit_sha"), calibration=calibration,
                              source_dir=source_dir, discovered=disc,
                              source=f"MUIOGO's installed models ({f})")
    return out


def merged_registry(path: str | None = None) -> dict[str, ModelEntry]:
    """The models a run can use, keyed by repo key.

    * An explicit registry -- the ``path`` argument or ``$OGLINK_MODEL_REGISTRY`` -- is a development
      override: only its entries are used.
    * Otherwise MUIOGO's installed models come first, read live, so nothing the link stores can go stale
      behind them. A registry file in the working directory (``oglink models register``) only fills in
      models MUIOGO has not installed.
    """
    explicit = path or os.environ.get(ENV_VAR)
    if explicit:
        return {k: replace(e, source=f"development override: {e.source}")
                for k, e in load_registry(explicit).items()}
    own = {k: replace(e, source=f"development {e.source} (MUIOGO has not installed this model)")
           for k, e in load_registry().items()}
    return {**own, **load_muiogo_registry()}


def lookup(model, path: str | None = None, *, require_env: bool = True) -> ModelEntry:
    """Resolve a repo key ('og-phl'), a package name ('ogphl'), or a CountryConfig (its ``og_repo``/
    ``og_package``) to its ModelEntry, from ``merged_registry`` (MUIOGO's installed models unless an
    explicit registry overrides them). Raises ModelNotInstalledError -- with an actionable message --
    if not found or (when ``require_env``) its interpreter is not on disk. ``require_env=False`` for
    link-side-only uses (e.g. reading the calibration menu, which needs the source dir, not the env).
    NEVER installs a model."""
    ident = str(getattr(model, "og_repo", None) or getattr(model, "og_package", None) or model)
    rp = registry_path(path)
    reg = merged_registry(path)
    saw_muiogo = not (path or os.environ.get(ENV_VAR)) and bool(_muiogo_og_state_file())
    entry = reg.get(ident) or next((e for e in reg.values() if e.package == ident), None)
    if entry is None:
        raise ModelNotInstalledError(
            f"No OG model installed for '{ident}'. Looked in: "
            f"{'MUIOGO installed models, then ' if saw_muiogo else ''}{rp}. Install it from MUIOGO's OG "
            f"page (the normal way). For development, register a checkout under this EXACT key: "
            f"`python -m oglink models register --path <dir> --key {ident}` (the key must equal the "
            f"country's og_repo '{ident}'), and set ${ENV_VAR} to that file to use it in place of MUIOGO's.")
    if require_env and not os.path.exists(entry.env_python):
        raise ModelNotInstalledError(
            f"OG model env for '{entry.key}' ({entry.package}) not found at {entry.env_python}. "
            f"Re-install/register that model (its interpreter moved or was never built).")
    return entry


def baseline_run_meta(run_dir: str) -> dict | None:
    """What a MUIOGO OG run folder says about itself (its ``run_meta.json``): the country package it was
    solved with, that package's commit, and whether it is a baseline or a reform. None when the folder has
    no MUIOGO record (e.g. a country example's own OUTPUT_BASELINE)."""
    try:
        with open(os.path.join(run_dir, "run_meta.json"), encoding="utf-8-sig") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    country = meta.get("country") if isinstance(meta.get("country"), dict) else {}
    return {"package": country.get("package_name"), "commit": country.get("commit_sha"),
            "run_type": meta.get("run_type"), "status": meta.get("status")}
