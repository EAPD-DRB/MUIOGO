"""Materialize an OG-link patch into a runnable caserun of a case COPY.

The OG side of the OG-CLEWS coupling emits a ``clews_patch.json``:

    {"source": "<og run manifest path>", "case": "<case name>",
     "changes": [{"group": "Demand", "code": "PHL_HOU_ELEF", "year": 2030,
                  "value": 123.4, "scenario": "SC_0"}, ...]}

``group`` names a parameter (a friendly alias like "Demand", a Parameters.json
display name like "Specified Annual Demand", or the raw id "SAD"); ``code`` is
the human commodity/technology/emission code; ``value`` is the absolute value to
set for that year. A parameter with one value for all years takes no ``year``
("Discount Rate Idv", by technology); one for the whole region takes no ``code``
either ("Discount Rate"). This module turns such a patch into a solved caserun:

    copy the case -> translate codes to the copy's own per-case ids via its
    genData.json -> set the values through the same read-merge the /updateData
    route uses -> create a caserun cloned from a named base caserun -> generate
    the datafile -> solve with MUIOGO's own pipeline -> return the csv dir.

``OGLinkPatch.keep`` brings a run that was solved in such a copy home: the
values it changed become a scenario of their own in the case, and the run stands
beside the others with its results. Solving it again there gives the same plan.

Rules (docs: .claude/OGLINK-HANDOFF.md):
  * NEVER mutate a live case; every patch lands in a copy this module made,
    and ``keep`` writes only into a case this module made.
  * ``add_to_copy`` solves another caserun in such a copy, so a policy run can
    start from what the base run beside it built. It may not change a scenario
    that another run solved here uses: every run in a copy can be generated
    again from the case files. Naming a run made here solves that run again.
  * Codes translate through the copy's own genData.json and fail loudly,
    listing what exists, on a miss.
  * All changes are validated before any file is written (all-or-nothing).
  * A change the read-merge cannot express (an unsupported parameter shape, a
    row the case does not carry) is a reported blocker, never a bypass write.
  * The generated datafile is the structure guard: it is generated before and
    after the patch, and a row that appears or disappears is a reported finding,
    not something to patch around. One kind of new row is expected: the
    generator leaves out a technology or an emission whose yearly values are all
    the default, so the first limit or the first emissions penalty set for it
    adds its row.
"""
import random
import shutil
import tempfile
import threading
from collections import Counter
from datetime import datetime, UTC
from pathlib import Path

from Classes.Base import Config
from Classes.Base.FileClass import File
from Classes.Case.DataFileClass import DataFile
from Classes.Case.UpdateCaseClass import UpdateCase


class OGLinkPatchError(Exception):
    """A structured failure: message for humans, details for the caller."""

    def __init__(self, message, http=400, details=None):
        super().__init__(message)
        self.message = message
        self.http = http
        self.details = details or {}


# Parameter groups the read-merge can express for a patch: rows keyed by ONE
# entity id plus year columns, or one row for all years (ONE_ROW_GROUPS).
# Anything else (RYTCM's tech+comm+mode rows, timeslice-keyed groups, ...) is
# a reported blocker.
SUPPORTED_GROUPS = {
    "RYC": ("CommId", "comm"),
    "RYE": ("EmisId", "emis"),
    "RYT": ("TechId", "tech"),
}

# One row per scenario and no years: RT has a column for each technology, R a
# single "value" for the region.
ONE_ROW_GROUPS = {"RT": "tech", "R": None}
# Where a first value may add a row to the datafile (see the structure guard above).
ROWS_LEFT_OUT = ("RYT", "RYE")
REGION = "RE1"  # the one region the datafile generator writes

# Friendly names the link may use, on top of raw ids ("SAD") and the
# Parameters.json display names ("Specified Annual Demand").
GROUP_ALIASES = {
    "demand": "SAD",
    "specifiedannualdemand": "SAD",
    "accumulatedannualdemand": "AAD",
    "emissionspenalty": "EP",
    "annualemissionlimit": "AEL",
}


class OGLinkPatch:

    # ── registries ────────────────────────────────────────────────────────────
    @staticmethod
    def param_index():
        """Parameters.json as lookup tables: param id -> dimension group, and
        normalized display name -> param id."""
        params = File.readParamFile(Path(Config.DATA_STORAGE, "Parameters.json"))
        by_id, by_name = {}, {}
        for group, entries in params.items():
            for entry in entries:
                by_id[entry["id"]] = group
                name = str(entry.get("value", "")).replace(" ", "").lower()
                if name:
                    by_name[name] = entry["id"]
        return by_id, by_name

    @staticmethod
    def case_registry(gen_data):
        """The case's code -> per-case-id tables from its own genData.json."""
        return {
            "comm": {c["Comm"]: c["CommId"] for c in gen_data.get("osy-comm", [])},
            "tech": {t["Tech"]: t["TechId"] for t in gen_data.get("osy-tech", [])},
            "emis": {e["Emis"]: e["EmisId"] for e in gen_data.get("osy-emis", [])},
            "scenarios": [s["ScenarioId"] for s in gen_data.get("osy-scenarios", [])],
            "years": [str(y) for y in gen_data.get("osy-years", [])],
        }

    @classmethod
    def resolve_param(cls, group, by_id, by_name):
        """A change's ``group`` -> (param_id, dimension_group). Blocker on an
        unknown name or an unsupported dimension shape."""
        key = str(group).replace(" ", "").lower()
        param = GROUP_ALIASES.get(key) or by_name.get(key) or (
            group if group in by_id else None)
        if param is None:
            raise OGLinkPatchError(
                f"Unknown parameter group {group!r}. Use a parameter id, its "
                "display name, or an alias.",
                details={"known_aliases": sorted(GROUP_ALIASES),
                         "known_ids": sorted(by_id)})
        dim = by_id[param]
        if dim not in SUPPORTED_GROUPS and dim not in ONE_ROW_GROUPS:
            raise OGLinkPatchError(
                f"Parameter {param!r} lives in group {dim!r}, whose rows the "
                "patch read-merge cannot express (only single-entity tables "
                "are supported). This is a reported blocker by design.",
                http=422,
                details={"param": param, "dimension": dim,
                         "supported": sorted([*SUPPORTED_GROUPS, *ONE_ROW_GROUPS])})
        return param, dim

    # ── change resolution (no writes) ─────────────────────────────────────────
    @classmethod
    def resolve_changes(cls, case_dir, changes, active_scenarios):
        """Validate every change against the copied case; return a work plan
        grouped by file. Raises with ALL blockers listed, never a partial plan."""
        gen_data = File.readFile(Path(case_dir, "genData.json"))
        registry = cls.case_registry(gen_data)
        by_id, by_name = cls.param_index()
        plan, blockers = {}, []
        for i, change in enumerate(changes):
            try:
                def need(*fields):
                    for field in fields:
                        if change.get(field) in (None, ""):
                            raise OGLinkPatchError(f"change is missing {field!r}")
                need("group", "value")
                param, dim = cls.resolve_param(change["group"], by_id, by_name)
                id_key, kind = SUPPORTED_GROUPS.get(dim) or (None, ONE_ROW_GROUPS[dim])
                code, year, entity_id = change.get("code"), change.get("year"), None
                if kind is None:
                    if code not in (None, "", REGION):
                        raise OGLinkPatchError(
                            f"{param} has one value for the region {REGION}; "
                            f"it cannot be set for {code!r}")
                    code, column = REGION, "value"
                else:
                    need("code")
                    table = registry[kind]
                    if code not in table:
                        known = sorted(table)
                        raise OGLinkPatchError(
                            f"{kind} code {code!r} is not in this case; present: "
                            f"{known[:20]}{' ...' if len(known) > 20 else ''}")
                    entity_id = column = table[code]
                if id_key is None:
                    if year not in (None, ""):
                        raise OGLinkPatchError(
                            f"{param} has one value for all years; leave out 'year'")
                    year = None
                else:
                    need("year")
                    year = column = str(year)
                    if year not in registry["years"]:
                        raise OGLinkPatchError(
                            f"year {year} is outside the case's years "
                            f"({registry['years'][0]}..{registry['years'][-1]}); "
                            "a value there would silently never reach the model")
                scenario = change.get("scenario") or "SC_0"
                if scenario not in registry["scenarios"]:
                    raise OGLinkPatchError(
                        f"scenario {scenario!r} is not in this case; present: "
                        f"{registry['scenarios']}")
                if scenario not in active_scenarios:
                    raise OGLinkPatchError(
                        f"scenario {scenario!r} is not active in the target "
                        f"caserun (active: {sorted(active_scenarios)}); the "
                        "change would silently not reach the solve")
                try:
                    value = float(change["value"])
                except (TypeError, ValueError):
                    raise OGLinkPatchError(
                        f"value {change['value']!r} is not numeric")
                plan.setdefault(dim, []).append({
                    "param": param, "scenario": scenario, "id_key": id_key,
                    "entity_id": entity_id, "code": code, "year": year,
                    "column": column, "value": value})
            except OGLinkPatchError as exc:
                blockers.append({"change_index": i, "change": change,
                                 "reason": exc.message, **exc.details})
        if blockers:
            raise OGLinkPatchError(
                f"{len(blockers)} of {len(changes)} changes cannot be applied; "
                "nothing was written.",
                http=422, details={"blocked": blockers})
        return plan

    # ── application (the /updateData read-merge idiom) ────────────────────────
    @staticmethod
    def apply_plan(case_dir, plan):
        """Write the resolved changes: one read-merge-write per group file,
        nothing at all when a row is missing. Returns per-change provenance
        (before/after)."""
        provenance = []
        files = {dim: File.readFile(Path(case_dir, f"{dim}.json")) for dim in plan}
        for dim, items in plan.items():
            data = files[dim]
            for item in items:
                rows = data.get(item["param"], {}).get(item["scenario"])
                if rows is None:
                    raise OGLinkPatchError(
                        f"{dim}.json has no {item['param']}[{item['scenario']}] "
                        "table in this case",
                        http=422, details={"change": item})
                if item["id_key"] is None:
                    row = next((r for r in rows if item["column"] in r), None)
                else:
                    row = next((r for r in rows
                                if r.get(item["id_key"]) == item["entity_id"]), None)
                if row is None:
                    raise OGLinkPatchError(
                        f"{item['param']}[{item['scenario']}] has no row for "
                        f"{item['code']} ({item['entity_id']}); creating rows "
                        "is a blocker by design (it changes model structure)",
                        http=422, details={"change": item})
                before = row.get(item["column"])
                row[item["column"]] = item["value"]
                provenance.append({
                    "file": f"{dim}.json", "param": item["param"],
                    "scenario": item["scenario"], "code": item["code"],
                    "id": item["entity_id"], "year": item["year"],
                    "before": before, "after": item["value"]})
        for dim, data in files.items():
            File.writeFile(data, Path(case_dir, f"{dim}.json"))
        return provenance

    # ── helpers ───────────────────────────────────────────────────────────────
    @staticmethod
    def validate_name(name, what):
        """A case-copy or caserun name must be a single path segment inside
        DataStorage: no separators, no traversal, no null bytes."""
        Config.validate_path(Config.DATA_STORAGE, name)
        if Path(name).name != name or name in (".", ".."):
            raise OGLinkPatchError(
                f"{what} {name!r} must be a plain name (no path separators)")

    @staticmethod
    def copy_case(src_case, dst_case, overwrite=False):
        Config.validate_path(Config.DATA_STORAGE, src_case)
        src = Path(Config.DATA_STORAGE, src_case)
        dst = Path(Config.DATA_STORAGE, dst_case)
        if not (src / "genData.json").is_file():
            raise OGLinkPatchError(
                f"{src_case!r} is not a case (no genData.json)", http=404)
        if dst.resolve() == src.resolve():
            raise OGLinkPatchError(
                f"copy name {dst_case!r} is the source case itself; a patch "
                "never lands in a live case", http=409)
        if dst.exists():
            # Overwrite may only ever delete a dir THIS module created: the
            # birth marker is written the moment a copy is made. Anything
            # else (a live case, a hand-made dir) is refused, overwrite or not.
            if not overwrite:
                raise OGLinkPatchError(
                    f"case copy {dst_case!r} already exists; pass "
                    "overwrite_copy to replace it", http=409)
            if not (dst / "oglink" / "created.json").is_file():
                raise OGLinkPatchError(
                    f"{dst_case!r} exists but is not an OG-link copy (no "
                    "oglink/created.json marker); refusing to overwrite it",
                    http=409)
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        gd_path = dst / "genData.json"
        gen_data = File.readFile(gd_path)
        gen_data["osy-casename"] = dst_case
        File.writeFile(gen_data, gd_path)
        (dst / "oglink").mkdir(exist_ok=True)
        if (dst / "oglink" / "applied").is_dir():  # those runs were made in the source
            shutil.rmtree(dst / "oglink" / "applied")
        File.writeFile(
            {"copied_from": src_case,
             "created_at": datetime.now(UTC).isoformat()},
            dst / "oglink" / "created.json")
        return dst

    @staticmethod
    def runs_made_here(copy_dir):
        """The caseruns this module solved in a copy."""
        return {p.stem for p in Path(copy_dir, "oglink", "applied").glob("*.json")}

    @classmethod
    def open_copy(cls, case, copy_name):
        """An existing copy that this module made from ``case``."""
        Config.validate_path(Config.DATA_STORAGE, copy_name)
        copy_dir = Path(Config.DATA_STORAGE, copy_name)
        marker = copy_dir / "oglink" / "created.json"
        if not marker.is_file():
            raise OGLinkPatchError(
                f"{copy_name!r} is not an OG-link copy (no oglink/created.json "
                "marker); a run can only be added to a copy made here", http=409)
        source = File.readFile(marker).get("copied_from")
        if source != case:
            raise OGLinkPatchError(
                f"{copy_name!r} is a copy of {source!r}, not of {case!r}", http=409)
        return copy_dir

    @classmethod
    def refuse_shared_scenarios(cls, copy_name, caserun_name, plan):
        """Another run solved in this copy must stay what its inputs say."""
        changed = {item["scenario"] for items in plan.values() for item in items}
        for other in sorted(cls.runs_made_here(Path(Config.DATA_STORAGE, copy_name))
                            - {caserun_name}):
            record = cls.base_caserun_record(copy_name, other)
            used = {s["ScenarioId"] for s in record["Scenarios"] if s["Active"]}
            if changed & used:
                raise OGLinkPatchError(
                    f"scenario {sorted(changed & used)} is also used by the run "
                    f"{other!r} solved in this copy; changing it would leave that "
                    "run with results its inputs no longer give. Use a new copy, "
                    "or a scenario of this run alone.", http=409)

    @staticmethod
    def base_caserun_record(case, base_caserun):
        res_data = File.readFile(
            Path(Config.DATA_STORAGE, case, "view", "resData.json"))
        record = next((c for c in res_data.get("osy-cases", [])
                       if c["Case"] == base_caserun), None)
        if record is None:
            present = [c["Case"] for c in res_data.get("osy-cases", [])]
            raise OGLinkPatchError(
                f"caserun {base_caserun!r} does not exist in case {case!r}; "
                f"present: {present}", http=404)
        return record

    @staticmethod
    def datafile_rows(case, caserun):
        """How often each (parameter, first word of a row) is in the datafile."""
        path = Path(Config.DATA_STORAGE, case, "res", caserun, "data.txt")
        rows, name = Counter(), None
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                words = line.split(maxsplit=2)
                if words and words[0] in ("param", "set"):
                    name = words[1]
                rows[name, words[0] if words else ""] += 1
        return rows

    @staticmethod
    def unexpected_rows(before, after, plan):
        """Rows that appeared or disappeared although the patch did not ask for
        it: see the structure guard above."""
        params = File.readParamFile(Path(Config.DATA_STORAGE, "Parameters.json"))
        names = {e["id"]: e["name"] for dim in ROWS_LEFT_OUT for e in params[dim]}
        asked = {(names[i["param"]], i["code"])
                 for dim in ROWS_LEFT_OUT for i in plan.get(dim, [])}
        # the first row of a parameter brings its two heading lines
        empty = {name for name, _ in asked if not before[name, "[RE1,*,*]:"]}
        return sorted({f"{name} {word}" for (name, word), n in (after - before).items()
                       if not (n == 1 and ((name, word) in asked or name in empty))}
                      | {f"{name} {word}" for name, word in before - after})

    # ── the orchestrator ──────────────────────────────────────────────────────
    # Copies in which CLEWS solves now. A linker that is stopped does not stop
    # the solve it asked for, and a new one must not remake the copy under it.
    _solving = set()
    _solving_lock = threading.Lock()

    @classmethod
    def solving(cls):
        with cls._solving_lock:
            return sorted(cls._solving)

    @classmethod
    def apply(cls, patch, base_caserun, copy_name=None, **options):
        """One solve at a time in a copy. See _apply for the rest."""
        if not copy_name:                       # it gets a new name of its own
            return cls._apply(patch, base_caserun, **options)
        with cls._solving_lock:
            if copy_name in cls._solving:
                raise OGLinkPatchError(
                    f"CLEWS still solves in {copy_name!r}. Wait for it, then "
                    "try again", http=409)
            cls._solving.add(copy_name)
        try:
            return cls._apply(patch, base_caserun, copy_name=copy_name, **options)
        finally:
            with cls._solving_lock:
                cls._solving.discard(copy_name)

    @classmethod
    def _apply(cls, patch, base_caserun, caserun_name=None, copy_name=None,
               solver="CBC", overwrite_copy=False, add_to_copy=False):
        """The W1 entry point. Returns the result dict; raises OGLinkPatchError
        with structured details on any blocker, finding, or solve failure."""
        case = patch.get("case")
        changes = patch.get("changes")
        if not case or not isinstance(changes, list) or not changes:
            raise OGLinkPatchError(
                "patch must carry 'case' and a non-empty 'changes' list")
        if add_to_copy and (overwrite_copy or not copy_name):
            raise OGLinkPatchError(
                "add_to_copy needs the 'copy_name' of an existing copy, and "
                "cannot be combined with overwrite_copy")

        Config.validate_path(Config.DATA_STORAGE, case)
        if not Path(Config.DATA_STORAGE, case, "genData.json").is_file():
            raise OGLinkPatchError(
                f"{case!r} is not a case (no genData.json)", http=404)

        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        copy_name = copy_name or f"{case}_oglink_{stamp}"
        caserun_name = caserun_name or f"OGLink_{base_caserun}"
        cls.validate_name(copy_name, "copy name")
        cls.validate_name(caserun_name, "caserun name")

        if add_to_copy:
            copy_dir = cls.open_copy(case, copy_name)
        # In an existing copy the run to clone may be one that was made there.
        base_record = cls.base_caserun_record(copy_name if add_to_copy else case,
                                              base_caserun)
        active = {s["ScenarioId"] for s in base_record["Scenarios"] if s["Active"]}
        again = add_to_copy and caserun_name in cls.runs_made_here(copy_dir)
        if again and base_record["Scenarios"] != cls.base_caserun_record(
                copy_name, caserun_name)["Scenarios"]:
            raise OGLinkPatchError(
                f"{caserun_name!r} was made with other scenarios than "
                f"{base_caserun!r} has; give the new run another name", http=409)
        if not add_to_copy:
            copy_dir = cls.copy_case(case, copy_name, overwrite=overwrite_copy)
        res_data = copy_dir / "view" / "resData.json"
        before = {res_data: res_data.read_bytes()}

        def undo():
            """Leave no trace: a new copy goes, an existing one is as it was."""
            if not add_to_copy:
                shutil.rmtree(copy_dir)
                return
            for path, content in before.items():
                path.write_bytes(content)
            made = copy_dir / "res" / caserun_name
            if not again and created_here and made.is_dir():
                shutil.rmtree(made)

        created_here = False
        try:
            plan = cls.resolve_changes(copy_dir, changes, active)
            if add_to_copy:
                cls.refuse_shared_scenarios(copy_name, caserun_name, plan)
        except OGLinkPatchError:
            undo()  # nothing applied, nothing to inspect
            raise
        for dim in plan:
            path = copy_dir / f"{dim}.json"
            before[path] = path.read_bytes()

        # Caserun first, then the UNPATCHED datafile: its line count is the
        # structure baseline the patched regeneration must reproduce.
        record = {
            "Case": caserun_name,
            "CaseId": "CS_" + "".join(random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=5)),
            "Desc": (f"OG link patch of {base_caserun!r}: {len(changes)} "
                     f"changes from {patch.get('source', 'unknown source')}"),
            "Runtime": datetime.now(UTC).strftime(
                "%a %b %d %Y %H:%M:%S GMT+0000 (UTC)"),
            "Scenarios": [dict(s) for s in base_record["Scenarios"]],
        }
        if again:
            record = cls.base_caserun_record(copy_name, caserun_name)
        else:
            created = DataFile(copy_name).createCaseRun(caserun_name, record)
            if created.get("status_code") != "success":
                undo()
                raise OGLinkPatchError(
                    f"could not create caserun {caserun_name!r} in the copy: "
                    f"{created.get('message')}", details={"response": created})
            created_here = True

        DataFile(copy_name).generateDatafile(caserun_name)
        rows_before = cls.datafile_rows(copy_name, caserun_name)

        try:
            provenance = cls.apply_plan(copy_dir, plan)
        except OGLinkPatchError:
            undo()
            raise

        # Fresh DataFile: the generator must see the patched group files.
        DataFile(copy_name).generateDatafile(caserun_name)
        rows_after = cls.datafile_rows(copy_name, caserun_name)
        lines_before, lines_after = rows_before.total(), rows_after.total()
        strange = cls.unexpected_rows(rows_before, rows_after, plan)
        if strange:
            # The finding the handoff brief warns about: the patch changed the
            # datafile's structure. A new copy is kept as evidence; do not solve.
            if add_to_copy:
                undo()
            raise OGLinkPatchError(
                f"patched datafile has {lines_after} lines vs {lines_before} "
                f"unpatched, with rows the patch did not ask for ({strange[:5]}) "
                f"-- the patch changed model structure. The copy "
                f"{copy_name!r} is {'as it was before' if add_to_copy else 'kept for inspection'}.",
                http=422,
                details={"finding": "datafile_structure_changed",
                         "case_copy": copy_name, "caserun": caserun_name,
                         "lines_before": lines_before,
                         "lines_after": lines_after, "rows": strange[:50]})

        # Audit trail inside the copy: the patch and what it touched.
        # One file for each run made here, and the latest under a fixed name.
        oglink_dir = copy_dir / "oglink"
        (oglink_dir / "applied").mkdir(parents=True, exist_ok=True)
        audit = {"patch": patch, "base_caserun": base_caserun,
                 "caserun": caserun_name, "applied": provenance,
                 "applied_at": datetime.now(UTC).isoformat()}
        File.writeFile(audit, oglink_dir / "applied" / f"{caserun_name}.json")
        File.writeFile(audit, oglink_dir / "patch_applied.json")

        solve = DataFile(copy_name).run(solver, caserun_name)
        if solve.get("status_code") != "success":
            if solve.get("no_solution"):
                raise OGLinkPatchError(
                    f"{solve['timer']} The copy {copy_name!r} is kept.",
                    http=422,
                    details={"case_copy": copy_name, "caserun": caserun_name,
                             "no_solution": True})
            # Solver logs live in the copy's res dir; keep it for diagnosis.
            raise OGLinkPatchError(
                f"solve did not succeed (status {solve.get('status_code')!r}); "
                f"the copy {copy_name!r} is kept, logs in res/{caserun_name}/.",
                http=500,
                details={"case_copy": copy_name, "caserun": caserun_name,
                         "timer": solve.get("timer"),
                         "cbc_tail": (solve.get("cbc_message") or "")[-2000:],
                         "glpk_tail": (solve.get("glpk_message") or "")[-2000:]})

        csv_dir = Path(Config.DATA_STORAGE, copy_name, "res", caserun_name, "csv")
        if not csv_dir.is_dir():
            raise OGLinkPatchError(
                f"solve reported success but {csv_dir} does not exist -- "
                "result layout changed?", http=500,
                details={"case_copy": copy_name, "caserun": caserun_name})

        no_ops = [p for p in provenance if p["before"] == p["after"]]
        return {
            "case": case,
            "case_copy": copy_name,
            "caserun": caserun_name,
            "caserun_id": record["CaseId"],
            "csv_dir": str(csv_dir),
            "solver": solver,
            "timer": solve.get("timer"),
            "changes_applied": provenance,
            "datafile_lines": lines_after,
            "warnings": ([f"{len(no_ops)} changes set a value equal to the "
                          "existing one (no-op)"] if no_ops else []),
        }

    # ── keeping a run ─────────────────────────────────────────────────────────
    KEPT = "kept.json"          # in <case>/oglink: {run: id of its own scenario}
    LEFT_BEHIND = ("lp.lp", "lp.lp.fingerprint", "results.txt",
                   "data_processed.txt")  # large, and made again by a solve

    @classmethod
    def keep(cls, case, copy_name, caserun, base_caserun, name, desc=""):
        """Keep the run ``caserun`` of the copy ``copy_name`` in ``case`` as the
        run ``name``. What it changed becomes a scenario of that name, on top of
        the scenarios of ``base_caserun``. A run kept before under the same name
        is replaced. Nothing changes unless the case then gives the solver
        exactly what the run was solved with."""
        cls.validate_name(name, "run name")
        cls.validate_name(case, "case name")
        cls.validate_name(caserun, "caserun name")
        copy_dir = cls.open_copy(case, copy_name)
        case_dir = Path(Config.DATA_STORAGE, case)
        # created.json marks a copy, linked.json a case that connect made
        if not any((case_dir / "oglink" / f).is_file() for f in ("created.json", "linked.json")):
            raise OGLinkPatchError(
                f"{case!r} was not made by the link; a run is only kept in a "
                "case the link made", http=409)
        solved = copy_dir / "res" / caserun
        applied = copy_dir / "oglink" / "applied" / f"{caserun}.json"
        if not applied.is_file() or not (solved / "csv").is_dir():
            raise OGLinkPatchError(
                f"{caserun!r} was not solved in {copy_name!r}", http=404)
        base = cls.base_caserun_record(case, base_caserun)
        kept_path = case_dir / "oglink" / cls.KEPT
        kept = File.readFile(kept_path) if kept_path.is_file() else {}
        target = case_dir / "res" / name
        res_path = case_dir / "view" / "resData.json"
        runs = {c["Case"]: [s["ScenarioId"] for s in c["Scenarios"] if s["Active"]]
                for c in File.readFile(res_path)["osy-cases"]}
        ours = name in kept and runs.get(name, [kept[name]])[-1:] == [kept[name]]
        if not ours and (target.exists() or name in runs):
            raise OGLinkPatchError(
                f"{case!r} has a run {name!r} that was not kept by the link; "
                "choose another name", http=409)

        with tempfile.TemporaryDirectory() as safe:
            saved = [*case_dir.glob("*.json"), *(case_dir / "view").glob("*.json"),
                     *([kept_path] if kept else [])]
            for path in saved:
                to = Path(safe, path.relative_to(case_dir))
                to.parent.mkdir(exist_ok=True)
                shutil.copy2(path, to)
            old = Path(safe, "old run")
            if target.exists():
                shutil.move(target, old)
            try:
                scenario = kept[name] if ours else "SC_" + "".join(
                    random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=5))
                cls._write_layer(case, case_dir, scenario, name, desc,
                                 File.readFile(applied)["applied"], fresh=not ours)
                cls._write_run(case, case_dir, base, scenario, name, desc)
                for path in solved.iterdir():
                    if path.is_dir():
                        shutil.copytree(path, target / path.name, dirs_exist_ok=True)
                    elif path.name not in (*cls.LEFT_BEHIND, "data.txt"):
                        shutil.copy2(path, target)
                DataFile(case).generateDatafile(name)
                if cls.datafile_rows(case, name) != cls.datafile_rows(copy_name, caserun) or (
                        (target / "data.txt").read_bytes() != (solved / "data.txt").read_bytes()):
                    raise OGLinkPatchError(
                        f"{case!r} would give {name!r} other inputs than it was "
                        "solved with: the case changed since the copy was made. "
                        "Run the scenario again.", http=409)
                DataFile(case).generateResultsViewer(name)
                File.writeFile({**kept, name: scenario}, kept_path)
            except BaseException:
                shutil.rmtree(target, ignore_errors=True)
                if old.exists():
                    shutil.move(old, target)
                if not kept:
                    kept_path.unlink(missing_ok=True)
                for path in saved:
                    shutil.copy2(Path(safe, path.relative_to(case_dir)), path)
                raise
        return {"case": case, "caserun": name, "scenario": scenario,
                "csv_dir": str(target / "csv")}

    @staticmethod
    def _write_layer(case, case_dir, scenario, name, desc, applied, fresh):
        """The scenario with the changed values, and nothing else in it."""
        gen_path = case_dir / "genData.json"
        gen_data = File.readFile(gen_path)
        others = [s for s in gen_data["osy-scenarios"] if s["ScenarioId"] != scenario]
        entry = {"ScenarioId": scenario, "Scenario": name, "Desc": desc, "Active": True}
        if not fresh:                       # empty the old one: leave it out once
            UpdateCase(case, {**gen_data, "osy-scenarios": others}).updateCase()
        gen_data["osy-scenarios"] = [*others, entry]
        UpdateCase(case, gen_data).updateCase()
        File.writeFile(gen_data, gen_path)
        by_file = {}
        for change in applied:
            by_file.setdefault(change["file"], []).append(change)
        for file, changes in by_file.items():
            data = File.readFile(case_dir / file)
            id_key = SUPPORTED_GROUPS.get(file.removesuffix(".json"), (None,))[0]
            for change in changes:
                rows = data[change["param"]][scenario]
                column = change["year"] or change["id"] or "value"
                row = next(r for r in rows if id_key is None or r[id_key] == change["id"])
                row[column] = change["after"]
            File.writeFile(data, case_dir / file)

    @staticmethod
    def _write_run(case, case_dir, base, scenario, name, desc):
        """The run ``name``: the scenarios of ``base``, then its own."""
        path = case_dir / "view" / "resData.json"
        res_data = File.readFile(path)
        own = {"ScenarioId": scenario, "Scenario": name, "Desc": desc}
        res_data["osy-cases"] = [c for c in res_data["osy-cases"] if c["Case"] != name]
        for record in res_data["osy-cases"]:
            record["Scenarios"] = [s for s in record["Scenarios"] if s["ScenarioId"] != scenario]
            record["Scenarios"].append({**own, "Active": False})
        File.writeFile(res_data, path)
        DataFile(case).createCaseRun(name, {
            "Case": name,
            "CaseId": "CS_" + "".join(random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=5)),
            "Desc": desc,
            "Runtime": datetime.now(UTC).strftime("%a %b %d %Y %H:%M:%S GMT+0000 (UTC)"),
            "Scenarios": [*(dict(s) for s in base["Scenarios"] if s["ScenarioId"] != scenario),
                          {**own, "Active": True}]})
