"""The linker's only case-write path: POST through MUIOGO's copy-and-solve seam."""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .fixes import fix

NO_SOLUTION = "This case has no solution"           # MUIOGO's words (DataFile.NO_SOLUTION)


class NoSolution(RuntimeError):
    """CLEWS cannot meet the demand within its limits."""


def apply_via_muiogo(patch, base_caserun, *, base_url, solver="CBC", timeout_s=21600, **options):
    """``options``: copy_name, caserun_name, add_to_copy (a run beside those already in that copy), overwrite_copy."""
    url = f"{base_url.rstrip('/')}/oglink/applyPatch"
    body = json.dumps({"patch": patch, "base_caserun": base_caserun,
                       "solver": solver, **{k: v for k, v in options.items() if v}}, allow_nan=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        said = _format_http_error(exc)
        raise (NoSolution if NO_SOLUTION in said else RuntimeError)(said) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"MUIOGO not reachable at {url}: {exc}") from exc
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError(f"invalid JSON response from {url}") from exc
    if (not isinstance(result, dict) or result.get("status_code") != "success"
            or any(not result.get(key) for key in ("case_copy", "caserun", "csv_dir"))):
        raise RuntimeError(f"applyPatch did not return a successful solved-case record: {result!r}")
    return result


def _ask(base_url, action, body, timeout_s):
    """One of MUIOGO's own actions, as its screens use it."""
    req = urllib.request.Request(f"{base_url.rstrip('/')}/{action}", data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as response:
            said = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"MUIOGO could not do {action} for {body}: {exc.read().decode('utf-8', errors='replace')[:500]}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"MUIOGO not reachable at {base_url}: {exc}") from exc
    if not isinstance(said, dict) or said.get("status_code") != "success":
        what = str(said)
        raise (NoSolution if NO_SOLUTION in what else RuntimeError)(f"MUIOGO could not do {action} for {body}: {what[:500]}")
    return said


def write_inputs(base_url, case, run, timeout_s=600):
    """MUIOGO writes the inputs of a run, as the case is now, in the run's data.txt."""
    return _ask(base_url, "generateDataFile", {"casename": case, "caserunname": run}, timeout_s)


def solve_run(base_url, case, run, solver="CBC", timeout_s=21600):
    """What the Run button in MUIOGO does."""
    write_inputs(base_url, case, run, timeout_s)
    return _ask(base_url, "run", {"casename": case, "caserunname": run, "solver": solver}, timeout_s)


def delete_run(base_url, case, run, timeout_s=600):
    return _ask(base_url, "deleteCaseRun", {"casename": case, "caserunname": run, "resultsOnly": False}, timeout_s)


def keep_run(base_url, case, copy_name, run, base_run, name, description="", timeout_s=1800):
    """A run of the loop's copy becomes a run of the case itself."""
    return _ask(base_url, "oglink/keepRun", {"case": case, "copy_name": copy_name, "caserun": run, "base_caserun": base_run, "name": name,
                                             "description": description}, timeout_s)


def is_running(base_url) -> bool:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/oglink/status", timeout=20) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def _format_http_error(exc):
    raw = exc.read().decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return f"applyPatch failed (HTTP {exc.code}): {raw[:1000]}"
    parts = [str(payload.get("message") or "request failed")]
    if payload.get("blocked"):
        parts.append("blocked: " + "; ".join(
            f"change {b.get('change_index', '?')}: {b.get('reason', b)}"
            if isinstance(b, dict) else str(b) for b in payload["blocked"]))
    if payload.get("finding"):
        parts.append(f"finding: {payload['finding']}")
    if "only single-entity year tables" in raw:
        return fix(f"applyPatch failed (HTTP {exc.code}): this MUIOGO cannot set interest rates from the link",
                   "update MUIOGO to a version whose applyPatch accepts Discount Rate and Discount Rate Idv")
    if "pass overwrite_copy to replace it" in raw:
        parts.append("to make the copy again, add --replace-copy; to keep it, choose another --copy-name")
    return f"applyPatch failed (HTTP {exc.code}): " + " | ".join(parts)
