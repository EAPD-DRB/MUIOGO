"""Runs the linker's own commands for the link page: check, connect, run a scenario, list the scenarios.

The linker is a separate process (``python -m oglink ...``), as in the post-run hook, and it does all the work: this
class only starts it with what this MUIOGO knows (its cases, its economy models, its address), follows its output, and
finds the pages it writes. Nothing of the linker is imported here.

One job runs at a time, because each one keeps the whole computer busy. What the last job did is kept in
``<link runs>/job/``, so it can be read after a restart.
"""
import itertools
import json
import logging
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from Classes.Base import Config
from Classes.OGCore.CalibrationRegistry import CalibrationRegistry
from Classes.OGCore.OGCoreCase import OGCoreCase
from Classes.OGCore.OGRunner import process_cmdline
from Classes.OGLink.PatchApply import OGLinkPatch
from Classes.OGLink.PostRunHook import PostRunHook

logger = logging.getLogger(__name__)

SOLVED = ("SS/SS_vars.pkl", "TPI/TPI_vars.pkl", "model_params.pkl")
# What a user can choose, and how the linker spells it.
MONEY = ("transfers", "equal amount per adult", "tax on purchases", "public services", "public works", "borrowing")
PAYS_FOR = ("electricity in homes", "everything")
NAME = re.compile(r"^[^\x00-\x1f/\\]{1,80}$")

# Counts the industries of solved runs in the linker's Python: one line per file, 0 where it cannot be read.
_COUNT = """
import pickle, sys
import numpy as np
for path in sys.argv[1:]:
    try:
        with open(path, "rb") as f:
            print(int(np.asarray(pickle.load(f)["p_m"]).size))
    except Exception:
        print(0)
"""


class LinkJobError(Exception):
    def __init__(self, message, http=400):
        super().__init__(message)
        self.message, self.http = message, http


def _solved(folder) -> bool:
    return all((Path(folder) / part).is_file() for part in SOLVED)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _name(value, what):
    if not isinstance(value, str) or not NAME.match(value) or value.startswith("-") or value in (".", ".."):
        raise LinkJobError(f"{what} is missing or is not a valid name.")
    return value


class LinkJob:
    _lock = threading.RLock()
    _process = None
    _state = None
    _industries = {}         # {(file, when it was written): industries}

    # ── what there is to choose from ─────────────────────────────────────────
    @classmethod
    def choices(cls) -> dict:
        """The cases, the economy models with their solved runs, and the scenarios of this MUIOGO."""
        kept = Path(Config.OGLINK_RUNS_DIR, "scenarios").glob("*/scenario.json")
        return {"linker": PostRunHook.status(), "cases": cls._cases(), "economies": cls._economies(),
                "money": list(MONEY), "pays_for": list(PAYS_FOR),
                "taken": sorted(p.parent.name for p in kept)}     # also those that were stopped, or are of another case

    @classmethod
    def _cases(cls) -> list:
        cases = []
        for folder in sorted(Path(Config.DATA_STORAGE).iterdir()):
            if not (folder / "genData.json").is_file() or (folder / "oglink" / "created.json").is_file():
                continue                                    # copies the linker works in are not for the user
            linked = _read(folder / "oglink" / "linked.json")
            if linked and linked.get("case") != folder.name:
                cases.append({"name": folder.name, "runs": [], "linked": False, "copy_of": linked.get("case")})
                continue                                    # the linker knows a connected case by its name; a copy is not one
            kept = _read(folder / "oglink" / "kept.json")
            defined = {r.get("Case"): r for r in _read(folder / "view" / "resData.json").get("osy-cases", [])}
            layers = {s.get("ScenarioId"): s for s in _read(folder / "genData.json").get("osy-scenarios", [])}
            runs = []
            for run in sorted(p.name for p in (folder / "res").glob("*") if (p / "csv").is_dir()):
                own = [layers.get(s.get("ScenarioId"), {}) for s in defined.get(run, {}).get("Scenarios", [])
                       if s.get("Active", True) and s.get("ScenarioId") != "SC_0"]
                about = next((s.get("Desc") for s in reversed(own) if s.get("Desc")), "")
                runs.append({"name": run, "about": about, "answer": run in kept})
            case = {"name": folder.name, "runs": runs, "linked": bool(linked)}
            if linked:
                case.update(base=linked.get("base_run"), country=(linked.get("country_entry") or {}).get("name"),
                            og_baseline=linked.get("og_baseline"), copied_from=(linked.get("copied_from") or {}).get("case"))
                cards = [c for c in map(_read, cls._cards(folder.name)) if c.get("name")]
                case["scenarios"] = [c["name"] for c in cards]
                case["who_pays"] = {c["name"]: c.get("who_pays") or {} for c in cards}
            else:
                names = (f"{folder.name}_linked" + (f"_{i}" if i > 1 else "") for i in itertools.count(1))
                case["copy_name"] = next(n for n in names if not Path(Config.DATA_STORAGE, n).exists())
            cases.append(case)
        return cases

    @staticmethod
    def _cards(case) -> list:
        """The files of the scenarios that a connected case holds."""
        return sorted(Path(Config.DATA_STORAGE, case, "oglink", "scenarios").glob("*.json"))

    @classmethod
    def _economies(cls) -> list:
        found = []
        for rec in CalibrationRegistry.list_all():
            if rec.get("package_name") in (None, "", "ogcore") or not rec.get("local_path"):
                continue
            runs = [*cls._example_runs(rec), *cls._own_runs(rec)]
            cls._count_industries(runs)
            found.append({"country": Path(rec["local_path"]).name.lower(), "country_id": rec.get("country_id"),
                          "name": rec.get("country_name") or rec.get("country_id"),
                          "runs": [r for r in runs if r["industries"] != 1]})
        return found

    @staticmethod
    def _example_runs(rec) -> list:
        """The country's own examples, once somebody solved them."""
        runs = []
        for example in sorted(Path(rec["local_path"]).glob("examples/*")):
            for kind in ("baseline", "reform"):
                folder = example / f"OUTPUT_{kind.upper()}"
                if _solved(folder):
                    runs.append({"kind": kind, "name": f"The country's example: {kind}", "folder": str(folder),
                                 "baseline": str(example / "OUTPUT_BASELINE")})
        return runs

    @staticmethod
    def _own_runs(rec) -> list:
        """The runs made on MUIOGO's economy pages, with their full path over the years. A run whose settings
        or baseline changed after it was solved is left out, as on the Results page: its reform would hold the change too."""
        runs = []
        for meta_path in sorted(Path(Config.OGC_CASES_DIR, str(rec.get("country_id"))).glob("*/res/*/run_meta.json")):
            meta, folder = _read(meta_path), meta_path.parent
            case, kind = folder.parent.parent.name, meta.get("run_type")
            if not meta.get("time_path") or not _solved(folder) or not OGCoreCase(str(rec["country_id"]), case).is_run_reusable(folder.name):
                continue
            baseline = folder if kind == "baseline" else folder.parent / str(meta.get("baseline_run_name"))
            runs.append({"kind": kind, "name": case if kind == "baseline" else f"{folder.name} ({case})",
                         "folder": str(folder), "baseline": str(baseline)})
        return runs

    @classmethod
    def _count_industries(cls, runs) -> None:
        """Adds ``industries`` to each run; None where it could not be read."""
        def key(run):
            path = Path(run["folder"], "SS", "SS_vars.pkl")
            return str(path), path.stat().st_mtime
        new = [k for k in map(key, runs) if k not in cls._industries]
        if new:
            try:
                out = subprocess.run([PostRunHook.link_python(), "-I", "-c", _COUNT, *(path for path, _ in new)],
                                     capture_output=True, text=True, timeout=60).stdout.split()
            except (OSError, subprocess.TimeoutExpired):
                out = []
            if len(out) == len(new):
                cls._industries.update(zip(new, map(int, out), strict=True))
        for run in runs:
            run["industries"] = cls._industries.get(key(run)) or None

    # ── one job ──────────────────────────────────────────────────────────────
    @classmethod
    def start(cls, command, options, muiogo_url) -> dict:
        info = PostRunHook.status()
        if not info["installed"]:
            raise LinkJobError(f"The link cannot run here: {info['reason']}.", 409)
        make = {"preflight": cls._preflight, "connect": cls._connect, "simulate": cls._simulate}.get(command)
        if make is None:
            raise LinkJobError("command must be preflight, connect or simulate.")
        args, title = make(options if isinstance(options, dict) else {})
        out = Path(Config.OGLINK_RUNS_DIR) / {"simulate": "scenarios"}.get(command, command)
        full = [info["python"], "-m", "oglink", command, *args, "--datastorage", str(Config.DATA_STORAGE), "--out", str(out)]
        if command != "preflight":
            full += ["--muiogo-url", muiogo_url]
        with cls._lock:
            if cls._process is not None and cls._process.poll() is None:
                raise LinkJobError(f"The link is busy with: {cls._state['title']}. Wait for it, or stop it.", 409)
            if "--muiogo-url" in full and "--dry-run" not in args and OGLinkPatch.solving():
                raise LinkJobError("CLEWS still finishes the solve of the run that was stopped. Try again in a few minutes.", 409)
            folder = Path(Config.OGLINK_RUNS_DIR) / "job"
            folder.mkdir(parents=True, exist_ok=True)
            env = {**cls._env(), "MUIOGO_OG_DATA_DIR": str(Config.OGC_DATA_STORAGE), "PYTHONUNBUFFERED": "1"}
            with open(folder / "output.log", "w", encoding="utf-8") as log:
                cls._process = subprocess.Popen(full, cwd=info["home"], env=env, stdin=subprocess.DEVNULL, stdout=log,
                                                stderr=subprocess.STDOUT, start_new_session=True)
            cls._state = {"command": command, "title": title, "case": options.get("case"), "dry": "--dry-run" in args, "started": time.time(),
                          "ended": None, "code": None, "stopped": False, "pid": cls._process.pid}
            cls._keep()
            threading.Thread(target=cls._wait, args=(cls._process,), daemon=True).start()
        logger.info("oglink job: %s", " ".join(full))
        return cls.state()

    @staticmethod
    def _env() -> dict:
        """The linker writes every name as it is, also on a Windows computer whose own code page lacks the letters."""
        return {**os.environ, "PYTHONUTF8": "1"}

    @classmethod
    def _wait(cls, process) -> None:
        code = process.wait()
        with cls._lock:
            if cls._process is process:
                cls._state.update(code=code, ended=time.time())
                cls._keep()

    @classmethod
    def _keep(cls) -> None:
        path = Path(Config.OGLINK_RUNS_DIR) / "job" / "job.json"
        path.write_text(json.dumps(cls._state), encoding="utf-8")

    @classmethod
    def state(cls) -> dict:
        """The job that runs now, or the last one: {"state": running | done | failed | stopped | none, "page", "text", ..}."""
        folder = Path(Config.OGLINK_RUNS_DIR) / "job"
        with cls._lock:
            running = cls._process is not None and cls._process.poll() is None
            job = dict(cls._state or _read(folder / "job.json"))
            if cls._process is not None and not running and job.get("ended") is None:
                job.update(code=cls._process.returncode, ended=time.time())      # it ended a moment ago
        if not job:
            return {"state": "none"}
        try:
            text = (folder / "output.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        page = cls._page(text)
        if running:
            state = "running"
        elif job.get("stopped") or job.get("ended") is None:                     # None: MUIOGO itself stopped while the job ran
            state = "stopped"
        elif job.get("command") == "preflight" and page:
            state = "done"                                                       # a check that found something to fix exits with 1
        else:
            state = "done" if job.get("code") == 0 else "failed"
        return {**job, "state": state, "seconds": round((job.get("ended") or time.time()) - job["started"]),
                "page": page, "text": text[-6000:]}

    @classmethod
    def _page(cls, text):
        """The last page the linker named in its output, as a path below the folder with the link's runs."""
        home = Path(Config.OGLINK_RUNS_DIR).resolve()
        for line in reversed(text.splitlines()):
            match = re.search(r"(?:file://)?((?:/|[A-Za-z]:[\\/]).*\.html)\s*$", line)
            if match:
                from urllib.parse import unquote
                from urllib.request import url2pathname
                raw = match.group(1)
                path = Path(url2pathname(raw) if "file://" in line else unquote(raw)).resolve()
                if path.is_relative_to(home) and path.is_file():
                    return path.relative_to(home).as_posix()
        return None

    @classmethod
    def stop(cls) -> dict:
        with cls._lock:
            process = cls._process
            if process is None or process.poll() is not None:
                raise LinkJobError("Nothing is running.", 409)
            cls._state["stopped"] = True
        PostRunHook._kill_tree(process)
        process.wait(timeout=15)
        return cls.state()

    @classmethod
    def stop_active(cls) -> bool:
        """When MUIOGO closes: do not leave a solve behind. True when there was one."""
        try:
            cls.stop()
            return True
        except (LinkJobError, OSError, subprocess.TimeoutExpired):
            return False

    @classmethod
    def reconcile_interrupted_job(cls) -> None:
        """At start: end a linker that outlived the MUIOGO that started it, as is done for economy runs."""
        job = _read(Path(Config.OGLINK_RUNS_DIR) / "job" / "job.json")
        if not job or job.get("ended") is not None or not job.get("pid"):
            return
        line = process_cmdline(job["pid"]) or ""             # the number may belong to another program by now
        if "-m oglink" in line and str(Config.OGLINK_RUNS_DIR) in line:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(job["pid"])], capture_output=True)
            else:
                os.killpg(os.getpgid(job["pid"]), signal.SIGKILL)
            logger.info("Ended a linker run that an earlier MUIOGO left behind: %s", job.get("title"))

    # ── the scenarios ────────────────────────────────────────────────────────
    @classmethod
    def compare(cls) -> str | None:
        """Makes the list of scenarios again; its page, or None when there is no scenario yet."""
        info = PostRunHook.status()
        if not info["installed"]:
            raise LinkJobError(f"The link cannot run here: {info['reason']}.", 409)
        out = Path(Config.OGLINK_RUNS_DIR) / "scenarios"
        done = subprocess.run([info["python"], "-m", "oglink", "scenarios", "--datastorage", str(Config.DATA_STORAGE), "--out", str(out)],
                              cwd=info["home"], env=cls._env(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if done.returncode:
            raise LinkJobError("The list could not be made: " + (done.stderr.strip().splitlines() or ["no reason was given"])[-1], 500)
        return cls._page(done.stdout)

    # ── the choices, in the linker's words ───────────────────────────────────
    @classmethod
    def _case(cls, name, linked):
        name = _name(name, "The CLEWS case")
        case = next((c for c in cls._cases() if c["name"] == name), None)
        if case is None:
            raise LinkJobError(f"There is no CLEWS case {name}.", 404)
        if case.get("copy_of"):
            raise LinkJobError(f"{name} is a copy of the connected case {case['copy_of']}. Use that one.")
        if case["linked"] != linked:
            raise LinkJobError(f"{name} is {'not connected yet' if linked else 'already connected'}.")
        return case

    @classmethod
    def _run(cls, case, run, what):
        if run not in [r["name"] for r in case["runs"]]:
            raise LinkJobError(f"{what} is not a solved run of {case['name']}.")
        return run

    @classmethod
    def _economy_run(cls, folder, kind, country=None):
        for economy in cls._economies():
            for run in economy["runs"]:
                if run["folder"] == folder and run["kind"] == kind and country in (None, economy["country"]):
                    return run
        raise LinkJobError(f"The {kind} of the economy is not a solved run with several industries.")

    @classmethod
    def _pair(cls, options):
        case = cls._case(options.get("case"), linked=False)
        country = _name(options.get("country"), "The country")
        args = ["--country", country, "--case", case["name"], "--base", cls._run(case, options.get("base"), "The base run")]
        if options.get("og_baseline"):
            args += ["--og-baseline", cls._economy_run(options["og_baseline"], "baseline", country)["folder"]]
        return case, args

    @classmethod
    def _preflight(cls, options):
        case, args = cls._pair(options)
        return args, f"checking {case['name']}"

    @classmethod
    def _connect(cls, options):
        case, args = cls._pair(options)
        if "--og-baseline" not in args:
            raise LinkJobError("Choose the solved baseline of the economy.")
        policies = [cls._run(case, r, "A policy") for r in options.get("policies") or []]
        if policies:
            args += ["--policies", *policies]
        copy = _name(options.get("name") or case["copy_name"], "The name of the connected copy")
        if Path(Config.DATA_STORAGE, copy).exists():
            raise LinkJobError(f"There is already a case {copy}. Choose another name for the connected copy.")
        return [*args, "--name", copy], f"connecting {case['name']}"

    @classmethod
    def _simulate(cls, options):
        name = _name(options.get("name"), "The name of the scenario")
        args = ["--name", name]
        case = cls._case(options.get("case"), linked=True)["name"]
        if options.get("from"):
            card = next((p for p in cls._cards(case) if _read(p).get("name") == options["from"]), None)
            if card is None:
                raise LinkJobError(f"{case} has no scenario {options['from']}.", 404)
            args += ["--from", str(card)]                    # its file: another case can have a scenario of the same name
        else:
            args += ["--case", case]
        for key, flag in (("clews", "--clews"), ("og", "--og")):
            value = options.get(key)
            if value == "none" and options.get("from"):
                args += [flag, "none"]
            elif value and value != "none":
                args += [flag, _name(value, "The policy") if key == "clews" else cls._economy_run(value, "reform")["folder"]]
        percent = options.get("budget_percent")
        again = bool(options.get("from")) and options.get("pays") == "new"       # who pays is chosen again, not as it was
        if percent:
            if options.get("budget_pays_for") not in PAYS_FOR or isinstance(percent, bool) or not isinstance(percent, int | float) or not 0 < percent <= 100:
                raise LinkJobError("Say what the budget pays for, and how much of it from 1 to 100%.")
            args += ["--budget-pays", f"{options['budget_pays_for']}={percent:g}"]
        elif again:
            args += ["--budget-pays", "none"]
        for key, flag in (("budget_money", "--budget-money"), ("carbon_money", "--carbon-money")):
            if options.get(key):
                if options[key] not in MONEY:
                    raise LinkJobError(f"{options[key]} is not one of: {', '.join(MONEY)}.")
                args += [flag, options[key]]
            elif again:
                args += [flag, "none"]
        if again:
            args += ["--incentives", "none"]
        for key, flag in (("each_channel", "--each-channel"), ("replace", "--replace"), ("dry_run", "--dry-run")):
            if options.get(key) is True:
                args.append(flag)
        return args, ("looking at " if "--dry-run" in args else "running ") + name
