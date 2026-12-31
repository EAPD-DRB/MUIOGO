"""What to do about a problem the link finds: the setting to paste or the command to run.

Every message that stops a run, and every ``[check]`` line, ends with a ``fix:`` line made here. A command is
printed only when it exists on this computer and works on the case in question.
"""
from __future__ import annotations

import contextlib
import difflib
import json
import os
import shutil
import subprocess

SETTINGS_FILE = "oglink_countries.json"
REPORT = "this is a fault in the link, not in your inputs. Report it with the text above"
SOLVE_BASELINE_AGAIN = "run the same command again with --rebuild-baseline (and without --og-baseline)"


def command(name: str) -> str:
    """One of the link's own commands, as it is typed here. A program that starts the link, such as MUIOGO-AI, names itself in $OGLINK_COMMAND."""
    starts = os.environ.get("OGLINK_COMMAND")
    return f"{starts if starts and name in ('preflight', 'connect', 'simulate', 'scenarios', 'results') else 'python -m oglink'} {name}"


def fix(problem: str, solution: str) -> str:
    return f"{problem}\n      fix: {solution}"


def split(text: str) -> tuple:
    """(the problem, the solution) of a text made by ``fix``."""
    problem, _, solution = text.partition("\n      fix: ")
    return problem, solution


_LISTENERS: list = []


def note(text: str) -> None:
    """A ``[check]`` line: something a person should look at. The run goes on."""
    for notes in _LISTENERS:
        notes.append(text)
    print("  [check] " + text)


@contextlib.contextmanager
def noted():
    """The list that every ``note`` made inside the block goes into (preflight.py)."""
    _LISTENERS.append([])
    try:
        yield _LISTENERS[-1]
    finally:
        _LISTENERS.pop()


def setting(country, **changes) -> str:
    """The settings file that makes these changes to a country, ready to paste."""
    text = json.dumps({"countries": [{"like": country.og_repo, **changes}]})
    return f"put this in {SETTINGS_FILE}, or change your entry there: {text}"


def nearest(name: str, codes) -> str | None:
    """The code this name was probably meant to be."""
    found = difflib.get_close_matches(name, sorted(codes), n=1, cutoff=0.6)
    return found[0] if found else None


def match_runs(country, base_csv: str, policy_csv: str) -> str:
    """The command that solves the two runs again with the economy's price of equipment and one past (match.py)."""
    return _on_two_runs("match", country, base_csv, policy_csv)


def repeat_runs(country, base_csv: str, policy_csv: str) -> str:
    """The command that repeats a coupled run until demand settles (loop.py)."""
    return _on_two_runs("loop", country, base_csv, policy_csv)


def _on_two_runs(command, country, base_csv, policy_csv) -> str:
    base, policy = (os.path.dirname(os.path.abspath(d)) for d in (base_csv, policy_csv))
    res = os.path.dirname(base)
    if os.path.basename(res) != "res" or os.path.dirname(policy) != res:
        return f"put both runs in one case in MUIOGO, then see: python -m oglink {command} --help"
    return (f"python -m oglink {command} --country {country.og_repo} --case {os.path.basename(os.path.dirname(res))} "
            f"--base-caserun {os.path.basename(base)} --policy-caserun {os.path.basename(policy)} (add --og-baseline if the "
            "coupled run uses it)")


def solve_again(csv_dir: str) -> str:
    """How to solve this CLEWS run again: in MUIOGO, and with MUIOGO-AI's command when the case is in its storage."""
    run_dir = os.path.dirname(os.path.abspath(csv_dir))
    case_dir = os.path.dirname(os.path.dirname(run_dir))
    case, run = os.path.basename(case_dir), os.path.basename(run_dir)
    if os.path.basename(os.path.dirname(run_dir)) != "res":
        return "solve the run again in MUIOGO and use the csv folder it writes"
    text = f"solve run {run} of case {case} again in MUIOGO"
    tool = shutil.which("muiogo-ai")
    if tool:
        try:
            says = subprocess.run([tool, "case-path", "--case", case], capture_output=True, text=True, timeout=10,
                                  check=False).stdout.strip().splitlines()
        except (OSError, subprocess.SubprocessError):
            says = []
        if says and os.path.realpath(says[-1]) == os.path.realpath(case_dir):
            text += f": muiogo-ai run --case {case} --run {run}"
    return text
