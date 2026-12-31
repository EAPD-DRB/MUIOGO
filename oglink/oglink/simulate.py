"""One scenario in both models, on a linked baseline (docs/linked-baseline.md).

A scenario is a policy made in CLEWS, a reform made in the OG model, or both. Each is made where it belongs: the policy in MUIOGO, in the
linked case; the reform with the country's own script. ``simulate`` says what happens in each model, repeats the two models until they
agree (loop.py), and keeps ``scenario.json`` with the results: every value that was put in, what it started from, and the answer.
``--from`` with that file runs it again, without the reform's script, and says if the answer is the same.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import (
    clews_case,
    clews_costs,
    clews_parts,
    connections,
    linked,
    loop,
    registry,
    results,
    runtime,
    scenarios,
)
from .fixes import command, fix, nearest
from .muiogo_client import is_running, keep_run, solve_run
from .scenario import _money, _parts, _said_by, cheaper_equipment, tell

FILE = "scenario.json"
MONEY = ("budget_pays", "budget_money", "incentives", "carbon_money")
NONE = "none"
SAME_ANSWER = 0.005         # points: two answers that print the same with two decimals


@dataclass
class Scenario:
    name: str
    case: str                       # the linked case
    policy_run: str | None          # None: no policy in CLEWS
    og_reform: str | None           # the folder of the user's own solved reform
    og_changes: dict                # or its settings, from a file
    choices: dict                   # who pays, as contract.ScenarioPair holds it
    before: dict | None = None      # the scenario file this one repeats
    changed: bool = False           # a part of it was changed on purpose

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")


@dataclass
class Checked:
    """What ``check`` found. The scenario can run when ``problems`` is empty."""
    scenario: Scenario
    record: dict                                    # of the linked case
    case_dir: Path
    country: object = None
    says: dict = field(default_factory=dict)        # {heading: [sentences]}
    problems: list = field(default_factory=list)    # each with its ``fix:`` line
    policy: dict = field(default_factory=dict)      # what the CLEWS policy changes: {parameter: {"RE1,CODE": {year: value}}}
    scaled: bool = False                            # the policy has its own demand or interest rates


# --- what the user asked for ----------------------------------------------------------------------------------

def asked(args) -> Scenario:
    """The scenario of a command line. With ``--from``, the file answers what the command line leaves out."""
    if args.repeat and not os.path.isfile(args.repeat):
        args.repeat = scenarios.named(args.repeat, args.datastorage, args.out)
    before = read(args.repeat) if args.repeat else None
    old = before or {"clews": {}, "og": {}, "who_pays": {}}

    def given(name, was=None):
        v = getattr(args, name)
        return was if v in (None, []) else None if v in (NONE, [NONE]) else v
    s = Scenario(name=args.name or old.get("name"), case=given("case", old["clews"].get("case")), policy_run=given("clews", old["clews"].get("policy_run")),
                 og_reform=given("og"), og_changes={} if args.og else old["og"].get("changes", {}), before=before,
                 changed=any(getattr(args, k) not in (None, []) for k in ("clews", "og", *MONEY)),
                 choices={k: v for k in MONEY if (v := _choice(k, given(k, old["who_pays"].get(k))))})
    if not s.case:
        raise ValueError(fix("the scenario needs a linked case", "name it with --case; make one with: " + command("connect") + " --help"))
    if not (s.policy_run or s.og_reform or s.og_changes):
        raise ValueError(fix("the scenario changes nothing", "name a policy of the linked case with --clews, a solved reform of the OG model with --og, or both"))
    if s.og_reform:
        s.og_reform = os.path.abspath(s.og_reform)
    s.name = s.name or " and ".join(x for x in ((s.policy_run or "").removesuffix(linked.ENDING), _folder_name(s.og_reform)) if x)
    if not s.slug:
        raise ValueError(fix(f"the name {s.name!r} cannot name a folder", "use at least one letter from a to z, or a digit"))
    return s


def _folder_name(path) -> str | None:
    """A reform is known by its own folder: ``tax_cut/OUTPUT_REFORM`` is the tax cut."""
    if not path:
        return None
    parts = [p for p in Path(path).parts if not p.upper().startswith("OUTPUT")]
    return parts[-1] if parts else "OG reform"


def _choice(name, given):
    """``['electricity in homes=50']`` as ``{'electricity in homes': 50}``, ``['transfers']`` as ``'transfers'``."""
    if not given or isinstance(given, (dict, str)):
        return given or None
    if name == "incentives":
        return tuple(given)
    parts = [x.rpartition("=") for x in given]
    if len(parts) == 1 and not parts[0][1] and name != "budget_pays":
        return given[0]
    try:
        if all(k.strip() for k, _, _ in parts):
            return {k.strip(): float(v) for k, _, v in parts}
    except ValueError:
        pass
    example = f'"{connections.HOME_ELECTRICITY}=50"' if name == "budget_pays" else f'"{connections.TRANSFERS}=60" "{connections.WORKS}=40"'
    raise ValueError(fix(f"{_option(name)} {' '.join(map(repr, given))} is not clear", f"give percentages, such as {example}"))


def _option(name) -> str:
    return "--" + name.replace("_", "-")


def run_named(case_dir, name) -> str:
    """A run of the case by its own name, or by the name of its policy's scenario when one run has it."""
    names = {x["ScenarioId"]: x["Scenario"] for x in clews_case.read_json(case_dir / "genData.json").get("osy-scenarios", [])}
    kept = case_dir / "oglink/kept.json"                                # the final plans of scenarios are answers, not policies
    answers = clews_case.read_json(kept) if kept.is_file() else {}
    runs = {r["Case"]: [names.get(x["ScenarioId"]) for x in r["Scenarios"] if x.get("Active")][-1:]
            for r in clews_case.read_json(case_dir / "view/resData.json").get("osy-cases", []) if r["Case"] not in answers}
    if name in runs:
        return name
    same = [r for r in (name + linked.ENDING,) if r in runs] or [r for r, last in runs.items() if last == [name]]
    if len(same) == 1:
        return same[0]
    if same:
        raise ValueError(fix(f"{len(same)} runs of {case_dir.name} have the scenario {name}", f"name one run: {', '.join(same)}"))
    close = nearest(name, runs)
    raise ValueError(fix(f"{case_dir.name} has no run {name!r}", (f"did you mean {close}? " if close else "") + f"Its runs: {', '.join(runs)}. "
                         "Make a run for your policy in MUIOGO, in this case"))


# --- the file -------------------------------------------------------------------------------------------------

def read(path) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as f:
            d = json.load(f)
    except json.JSONDecodeError as e:
        raise ValueError(fix(f"{path} is not valid JSON: {e}", "use the file as the link wrote it")) from e
    if not isinstance(d, dict) or any(not isinstance(d.get(k), dict) for k in ("clews", "og", "who_pays", "settings", "started_from")):
        raise ValueError(fix(f"{path} is not a scenario that simulate kept", f"give the {FILE} from the folder of a result"))
    return d


def policy_changes(base_csv, policy_csv) -> dict:
    """What a CLEWS policy changes, read from what the solver got in the two runs: {parameter: {"RE1,CODE": {year: value}}}."""
    base, policy = (clews_costs.read_inputs(clews_costs.run_inputs_file(d), None) for d in (base_csv, policy_csv))
    out = {}
    for name in sorted({*base, *policy}):
        (a0, a), (b0, b) = base.get(name, (0.0, {})), policy.get(name, (0.0, {}))
        for key in sorted({*a, *b}, key=str):
            if a.get(key, a0) != b.get(key, b0):
                out.setdefault(name, {}).setdefault(",".join(map(str, key[:-1])), {})[str(key[-1])] = b.get(key, b0)
    return out


def _short(found, reform) -> dict:
    """The policy on each side in a few words: what the modeller wrote about it in the CLEWS case, and what the reform changes."""
    out, run = {}, found.scenario.policy_run
    if run:
        order, shared = (clews_case.read_active_scenario_order(found.case_dir, r) for r in (run, found.record["base_run"]))
        own = [x for x in clews_case.read_json(found.case_dir / "genData.json").get("osy-scenarios", []) if x["ScenarioId"] in order and x["ScenarioId"] not in shared]
        words = [(x.get("Desc") or x["Scenario"]).strip().rstrip(".") for x in own]
        if words:
            out["clews"] = ", and ".join(words)
    if reform.is_file():
        out["economy"] = ", ".join(clews_case.read_json(reform))
    return out


def _record(found, args, baseline_dir) -> dict:
    """Everything that repeats this scenario, without its answer."""
    from .country import as_entry
    from .provenance import run_versions
    s, own = found.scenario, Path(baseline_dir) / "og_changes.json"
    policy = _short(found, own.with_name("og_changes_in_words.json"))
    found.says["In the economy"] = _economy_in_words(s, policy.get("economy", ""))
    return {
        "name": s.name, "made": datetime.datetime.now().astimezone().isoformat(timespec="minutes"), "country": found.record["country"],
        "clews": {"case": s.case, "base_run": found.record["base_run"], "policy_run": s.policy_run, "changes": found.policy},
        "og": {"baseline": _baseline(found, args), "reform": s.og_reform or (s.before or {}).get("og", {}).get("reform"),
               "changes": clews_case.read_json(own) if own.is_file() else {}},
        "policy": policy, "who_pays": s.choices, "in_words": found.says,
        "settings": {"country": as_entry(found.country), "linker": _linker(args, s), "close_enough": args.close_enough, "rounds": args.rounds,
                     "solver": args.solver},
        "started_from": {"clews_base_run": linked.mark_of_inputs(found.country.scenario.base_dir), "og_baseline": linked.mark_of_baseline(baseline_dir),
                         "linked_baseline": {k: found.record[k] for k in ("made", "copied_from", "versions")},
                         "versions": linked.versions_in_short(run_versions(registry.lookup(found.country), baseline_dir))}}


def _baseline(found, args) -> str:
    return os.path.abspath(args.og_baseline or found.record["og_baseline"])


def _linker(args, s) -> dict:
    """The linker settings of this run: the file named now, or those of the scenario it repeats."""
    from .parameters import read_params_file
    if args.params:
        return read_params_file(args.params)
    return s.before["settings"].get("linker", {}) if s.before else {}


def differences(old: dict, new: dict) -> list:
    """What is not as it was when the file was made, in sentences."""
    a, b, out = old["started_from"], new["started_from"], []
    if a["clews_base_run"] != b["clews_base_run"]:
        out.append(f"The base run {new['clews']['base_run']} has other values in CLEWS.")
    if not linked.same_economy(a["og_baseline"], b["og_baseline"]):
        out.append("The OG baseline is another one.")
    out += [f"{what} is another version: {b['versions'].get(what)}, and it was {was}." for what, was in a["versions"].items() if b["versions"].get(what) != was]
    x, y = (json.loads(json.dumps(d)) for d in (old, new))
    out += [f"{said} not as in the file." for part, key, said in (
        ("clews", "case", "The linked case is"), ("clews", "changes", "The policy in CLEWS is"), ("og", "changes", "The reform of the OG model is"),
        ("settings", "country", "The country's entry is"), ("settings", "linker", "The linker's settings are"),
        ("settings", "close_enough", "How close the models must come is"), ("settings", "solver", "The solver of CLEWS is"))
        if x[part].get(key) != y[part].get(key)]
    return out + (["Who pays is not as in the file."] if x["who_pays"] != y["who_pays"] else [])


def compare(old: dict, new: dict, other=None) -> str:
    """Is this the answer in the file? Both are {row: {year: value}}. ``other``: the file's scenario, when a part of it was changed on purpose."""
    far = {(row, y): abs(new[row][y] - v) for row, years in old.items() for y, v in years.items() if y in new.get(row, {})}
    if not far:
        return "The file holds no answer to compare with."
    row, year = max(far, key=far.get)
    size, name = far[row, year], next((r[2] for r in loop.ROWS if r[1] == row), row)
    if other:
        return f"The change from {other!r}: at most {size:.2f} points, in {name}, {year}. To see both: {command('scenarios')}"
    return (f"The answer is the one in the file (largest difference {size:.4f} points)." if size <= SAME_ANSWER else
            f"The answer is NOT the one in the file. Largest difference: {name}, {size:.2f} points in {year}.")


# --- the check ------------------------------------------------------------------------------------------------

def check(s: Scenario, *, datastorage=None) -> Checked:
    """Read both sides and compare them. Solves nothing and changes nothing."""
    from .country import config_from_dict, with_choices
    from .writeback import find_case

    case_dir = find_case(s.case, datastorage)
    out = Checked(s, linked.read(case_dir), case_dir)
    base = out.record["base_run"]
    if s.policy_run:
        s.policy_run = run_named(case_dir, s.policy_run)
        if s.policy_run == base:
            raise ValueError(fix(f"{base} is the base run, not a policy", "name the run of your policy, or leave out --clews"))
    dirs = [str(case_dir / "res" / run / "csv") for run in (base, s.policy_run or base)]
    if missing := [os.path.basename(os.path.dirname(d)) for d in dirs if not (os.path.isdir(d) and os.listdir(d))]:
        raise ValueError(fix(f"{', '.join(missing)} is not solved yet", f"solve it in MUIOGO, in the case {s.case}"))
    known = config_from_dict(s.before["settings"]["country"] if s.before else out.record["country_entry"])
    c = out.country = with_choices(replace(known, scenario=replace(known.scenario, name=s.name, base_dir=dirs[0], reform_dir=dirs[1])), s.choices)
    if linked.mark_of_inputs(dirs[0]) != out.record["base_run_mark"]:
        out.problems.append(fix(f"the base run {base} was changed after the models were connected", "undo the change and solve it again, or connect the "
                                f"changed case to the OG baseline with: {command('connect')} --help"))
    elif s.policy_run and (problem := linked.misfit(case_dir, out.record, s.policy_run)):
        out.problems.append(problem)
    clews_parts.look(c).require()
    industries, _ = registry.industries(registry.lookup(c))
    change = connections._compare(c)
    out.problems += _money_problems(s, change, connections.industries_behind(c.use_map, change.change.columns, industries, len(industries or [1])), c)
    clews = ["No policy of its own: CLEWS answers to what changes in the economy."]
    if s.policy_run:
        out.policy = policy_changes(*dirs)
        clews = _policy_in_words(out, change, dirs)
        if not out.policy:
            out.problems.append(fix(f"{s.policy_run} has the same values as the base run", "in MUIOGO, make the policy in a scenario of its own, switch it on in "
                                    "this run and solve it"))
        if s.before and s.before["clews"]["policy_run"] == s.policy_run and (other := _not_the_same(s.before["clews"]["changes"], out.policy)):
            out.problems.append(fix(f"{s.policy_run} is not the policy in the file any more: {other}",
                                    "in MUIOGO set these values as the file has them and solve the run. To run it as it is now, leave out --from"))
    out.says = {"In CLEWS": clews, "In the economy": _economy_in_words(s)}
    return out


def _not_the_same(old, new) -> str:
    a, b = ({(p, k, y): v for p, rows in d.items() for k, years in rows.items() for y, v in years.items()} for d in (old, new))
    other = sorted(k for k in {*a, *b} if a.get(k) != b.get(k))
    if not other:
        return ""
    p, key, year = other[0]
    return (f"{len(other)} value{'s' * (len(other) > 1)}, the first {p} of {key.partition(',')[2] or key} in {year}: "
            f"{a.get(other[0], 'not changed')} in the file, {b.get(other[0], 'not changed')} now")


def _money_problems(s, change, where, country) -> list:
    """Money that changes hands needs somebody on both sides."""
    out, has = [], s.choices
    carbon = bool((change.carbon_total.abs() > 1e-6).any())
    pays = bool(has.get("budget_pays") or has.get("incentives"))
    for needed, name, needs, needless, other in (
            (carbon, "carbon_money", "CLEWS has a carbon price, and the scenario does not say who gets the money",
             "--carbon-money says who gets the money, and CLEWS has no carbon price", "set Emissions Penalty in the policy's scenario in MUIOGO and solve it"),
            (pays, "budget_money", "the budget pays part of the plan, and the scenario does not say where it finds the money",
             "--budget-money says where the budget finds money, and the budget pays nothing", "say what it pays with --budget-pays or --incentives")):
        if needed and name not in has:
            out.append(fix(needs, f"choose for {_option(name)} one of: " + ", ".join(f'"{k}"' for k in connections.THROUGH_THE_BUDGET)
                           + f'; or a mix in percent, such as "{connections.TRANSFERS}=60" "{connections.WORKS}=40"'))
        elif name in has and not needed:
            out.append(fix(needless, f"leave {_option(name)} out, or {other}"))
        if name in has:
            out += _said_by(connections._mix, has[name], name)
    if has.get("incentives"):
        cheaper = cheaper_equipment(country.scenario.base_dir, country.scenario.reform_dir, int(country.scenario.og_start_year))
        if idle := [k for k in has["incentives"] if not any(t.startswith(k) for t in cheaper)]:
            out.append(fix(f"--incentives names {', '.join(idle)}, and CLEWS builds none of them cheaper in the policy run, so there is nothing to pay",
                           "in MUIOGO lower their Capital Cost in the policy's scenario by what the builder is paid, and solve it"))
    return out + _said_by(connections._paid_part, country, where)


# --- in words -------------------------------------------------------------------------------------------------

def _some(names) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _policy_in_words(found, change, dirs) -> list:
    """What the policy run changes in CLEWS, and what it costs there."""
    s, case_dir, base, start = found.scenario, found.case_dir, found.record["base_run"], int(found.country.scenario.og_start_year)
    order, shared = (clews_case.read_active_scenario_order(case_dir, r) for r in (s.policy_run, base))
    names = {x["ScenarioId"]: x["Scenario"] for x in clews_case.read_json(case_dir / "genData.json").get("osy-scenarios", [])}
    size = sum(len(years) for rows in found.policy.values() for years in rows.values())
    says = [f"The policy is the scenario {' + '.join(names.get(x, x) for x in order if x not in shared)}. It changes {size:,} values: {_some(sorted(found.policy))}."]
    years = [y for y in change.total.index if y > start and y % 10 == 0] or [int(change.total.index.max())]
    says.append("Before the economy answers, it costs a year: " + ", ".join(f"{_money(change.total[y])} in {y}" for y in years) + ".")
    if mix := results.mix_in_words(*dirs, found.country, start, int(change.total.index.max())):
        says.append(f"What electricity is made from, without the policy -> with it: {mix}.")
    a, b = (loop.demand_in(d) for d in dirs)
    demand = sorted({k[0] for k in {*a, *b} if abs(a.get(k, 0.0) - b.get(k, 0.0)) > 1e-6 * max(a.get(k, 0.0), b.get(k, 0.0))})
    a, b = (clews_case.read_rates(case_dir, run) for run in (base, s.policy_run))
    rates = [t or "the region" for t in b if abs(a[t] - b[t]) > 1e-6]
    found.scaled = bool(demand or rates)
    if demand:
        says.append(f"The policy asks for another demand than the base run: {_some(demand)}. The economy's answer goes on top of it.")
    if rates:
        says.append(f"The policy has its own interest rates in CLEWS: {_some(rates)}. The economy charges these plants the market's rate, so people pay "
                    "the difference unless --budget-pays says otherwise.")
    paid = tuple(s.choices.get("incentives", ()))
    if cheaper := [t for t in cheaper_equipment(*dirs, start) if not t.startswith(paid)]:
        says.append(f"The policy makes equipment cheaper to build: {_some(cheaper)}. The link takes it as really cheaper. If somebody pays the builder the "
                    "difference, name it in --incentives.")
    return says


def _economy_in_words(s, reform="") -> list:
    """``reform``: what the user's reform changes, once it is read."""
    out, pays, incentives = [], s.choices.get("budget_pays"), s.choices.get("incentives")
    if reform:
        out.append(f"Your reform of the OG model comes first: {reform}. What CLEWS sends goes on top of it.")
    elif s.og_reform:
        out.append(f"Your reform of the OG model comes first ({s.og_reform}). What CLEWS sends goes on top of it.")
    elif s.og_changes:
        out.append(f"The reform in the file comes first. It changes {', '.join(s.og_changes)}. What CLEWS sends goes on top of it.")
    if pays:
        out.append("The budget pays " + ", ".join(f"{v:g}% of the extra cost of {k}" for k, v in pays.items()) + ". Customers pay the rest, in prices.")
    elif s.policy_run:
        out.append("Customers pay all of the extra cost, or keep all of the saving, in prices.")
    if incentives:
        out.append(f"The budget pays builders what makes {', '.join(incentives)} cheaper in the policy run.")
    if pays or incentives:
        out.append(f"The budget finds that money through: {_parts(s.choices['budget_money']) if 'budget_money' in s.choices else '(not said)'}.")
    if s.choices.get("carbon_money"):
        out.append(f"The carbon price is paid in prices, and the money goes to: {_parts(s.choices['carbon_money'])}.")
    return out


# --- the run --------------------------------------------------------------------------------------------------

def _how_long(out) -> str:
    """What the last scenario took on this computer: a computer and a country have times of their own."""
    known = []
    for path in Path(out).glob(f"*/{FILE}"):            # not the cards in the cases: those can come from another computer
        with contextlib.suppress(OSError, ValueError, KeyError):
            d = clews_case.read_json(path)
            known.append((d["made"], d["took"]))
    if not known:
        return "each round solves both models once, and most scenarios need two to four. The first one here shows how long that takes."
    t = max(known, key=lambda x: x[0])[1]
    return (f"the last one here took {t['minutes']} minute{'s' * (t['minutes'] > 1)}, for {t['rounds']} round{'s' * (t['rounds'] > 1)}"
            + (" and what each connection adds" if t["each_channel"] else "") + ". Most need two to four rounds.")


def _put_back(found, args, out) -> dict:
    """The parts of a scenario that the solves read from files of their own."""
    from .country import as_entry
    s, files = found.scenario, {}
    parts = {"countries": {"countries": [as_entry(found.country)]}, "params": None if args.params else _linker(args, s),
             "og_changes": None if s.og_reform else s.og_changes}
    for name, content in parts.items():
        if content:
            path = out / f"used_{name}.json"
            _write(path, content)
            files[name] = str(path)
    return files


def _write(path, d) -> None:
    path.write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")


def simulate(args, *, solve_reform=None):
    """``oglink simulate``."""
    from .writeback import find_case
    s = asked(args)
    _solve_if_needed(s, args, find_case(s.case, args.datastorage))
    found = check(s, datastorage=args.datastorage)
    if not os.path.isdir(_baseline(found, args)):
        found.problems.append(fix(f"the solved economy that {s.case} was connected to is not on this computer: {_baseline(found, args)}",
                                  "solve the same baseline here, or copy it, and name its folder with --og-baseline"))
    tell(found)
    if found.problems:
        raise SystemExit("The scenario was not run.")
    print(f"\nHow long: {_how_long(args.out)}")
    if args.dry_run:
        return found
    out = Path(args.out).resolve() / s.slug
    kept = out / FILE
    if kept.is_file() and not args.replace:
        raise ValueError(fix(f"{out} holds the results of a scenario with this name", "give this one another --name, or add --replace"))
    card = scenarios.cards(found.case_dir) / f"{s.slug}.json"           # a case from somebody else brings its scenarios, without their results
    repeated = s.before and s.before.get("name") == s.name and not s.changed
    if card.is_file() and not (args.replace or repeated):
        raise ValueError(fix(f"{s.case} holds the scenario {clews_case.read_json(card)['name']!r}, which has the same folder name", "give this one another --name, or add --replace"))
    out.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    args = argparse.Namespace(**{**vars(args), "og_baseline": _baseline(found, args), "og_reform": s.og_reform, "country": found.record["country"],
                                 **_put_back(found, args, out)})
    # the user's reform is read first: a wrong folder stops here, before anything is solved
    baseline_dir = runtime.export_baseline(found.country, str(out), runtime.config(args))[2]
    record = _record(found, args, baseline_dir)
    if not linked.same_economy(record["started_from"]["og_baseline"], found.record["og_baseline_mark"]):
        raise ValueError(fix(f"{args.og_baseline} is not the OG baseline that {s.case} was connected to",
                             f"give that one with --og-baseline, or connect the case to this one with: {command('connect')} --help"))
    if s.before:
        print("\nAgainst the file\n" + "\n".join(f"  - {x}" for x in differences(s.before, record) or ["Everything is as it was when the file was made."]))
    _write(kept, record)
    base = found.record["base_run"]
    end = loop.run_loop(argparse.Namespace(**{
        **vars(args), "experiment": "coupled", "title": s.name, "case": s.case, "base_caserun": base, "policy_caserun": s.policy_run or base, "copy_name": f"{s.case}_loop",
        "replace_copy": True, "start_plan": None, "out": str(out), "choices": s.choices, "demand": "scale" if found.scaled else None}), solve_reform=solve_reform)
    record["answer"] = {row: {str(y): v for y, v in path} for row, path in end["answer"].items()}
    record["agreed"] = {k: end["use_these"][k] for k in ("round", "gap_pct", "interest_rates_points")}
    record["took"] = {"minutes": max(1, round((time.monotonic() - began) / 60)), "rounds": end["use_these"]["round"], "each_channel": bool(args.each_channel)}
    _write(kept, record)
    try:
        record["figures"] = results.write(out)["compare"]
        _write(kept, record)
        print(f"  the results:  {(out / 'results.html').as_uri()}")
    except Exception as exc:  # noqa: BLE001 -- the scenario is solved and kept; its page can be made again
        print(f"  The page with the results was not made ({type(exc).__name__}: {exc}). To try again: {command('results')} {out}")
    record["clews"]["final_plan"] = _keep_plan(s, args, found, end)
    _write(kept, record)
    scenarios.keep_card(found.case_dir, record, out)
    _make_smaller(out, last=end["use_these"]["round"])
    print(f"  the scenario: {kept}\n  to repeat it: {command('simulate')} --from {kept}\n  all of them:  {command('scenarios')}")
    if s.before and s.before.get("answer"):
        print(compare(s.before["answer"], record["answer"], s.before.get("name") if s.changed else None))
    return record


def _make_smaller(out, last) -> None:
    """OG-Core's own files of the steps on the way: 120 MB each, and their numbers are in reform_solution.npz. The last round keeps them."""
    for folder in [*(out / f"round{k}/coupled/reform" for k in range(1, last)), *(p for p in (out / "each_channel").glob("*") if p.is_dir())]:
        for name in ("model_params.pkl", "TPI/TPI_vars.pkl", "SS/SS_vars.pkl"):
            try:
                (folder / name).unlink(missing_ok=True)
            except OSError as exc:              # the scenario is finished and kept: a large file more does not matter
                print(f"  {folder / name} stays: {exc.strerror}")


def _keep_plan(s, args, found, end) -> str:
    """The run in MUIOGO that holds the plan on which the two models agree. The loop makes its next plan over the last one."""
    policy = s.policy_run or found.record["base_run"]
    if Path(end["use_these"]["clews_plan"]).parent.name != "clews":     # they agreed on the plan of the policy run itself
        return policy
    try:
        keep_run(args.muiogo_url, s.case, f"{s.case}_loop", f"{policy}_LOOP", policy, s.slug, f"Final plan of the coupled scenario {s.name}")
    except RuntimeError as exc:                                         # the results are in the scenario's folder all the same
        print(f"  The final plan was not added to the case in MUIOGO: {exc}")
        return ""
    print(f"  in MUIOGO:    the run {s.slug} of the case {s.case} is the final plan")
    return s.slug


def _solve_if_needed(s, args, case_dir) -> None:
    """The base run and the policy have the results of their inputs as they are in MUIOGO now. --dry-run only says what would be solved."""
    record = linked.read(case_dir)
    if not args.dry_run:
        linked.need_muiogo(args.muiogo_url)
    elif not is_running(args.muiogo_url):
        return
    base = record["base_run"]
    for run in dict.fromkeys((base, run_named(case_dir, s.policy_run) if s.policy_run else base)):
        if linked.solved_as_it_is(args.muiogo_url, case_dir, run):
            continue
        if run == base and linked.mark_of_inputs(case_dir / "res" / run / "csv") != record["base_run_mark"]:
            continue                                                            # check() says what to do about it
        if args.dry_run:
            print(f"{run} was not solved yet, or changed since. Without --dry-run, CLEWS solves it first.")
        else:
            print(f"CLEWS solves {run}: it was not solved yet, or changed since ...", flush=True)
            solve_run(args.muiogo_url, s.case, run, args.solver)


def add_command(sub):
    p = sub.add_parser("simulate", help="one scenario in both models: a CLEWS policy, a reform of the OG model, or both",
                       formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    p.add_argument("--case", default=None, help=f"the linked case (see: {command('connect')} --help)")
    p.add_argument("--clews", default=None, metavar="POLICY", help="the policy in CLEWS: a run of the case, or the name of its scenario")
    p.add_argument("--og", default=None, metavar="FOLDER", help="a reform you made and solved in the OG model (its OUTPUT_REFORM folder)")
    p.add_argument("--budget-pays", nargs="+", default=None, metavar="USE=PERCENT",
                   help=f'what the budget pays of the extra cost, such as "{connections.HOME_ELECTRICITY}=50" (default: customers pay all)')
    p.add_argument("--incentives", nargs="+", default=None, metavar="CODE", help="equipment that is cheaper in the policy because the budget pays its builder")
    choices = ", ".join(connections.THROUGH_THE_BUDGET)
    p.add_argument("--budget-money", nargs="+", default=None, metavar="CHOICE", help=f"where the budget finds that money: {choices}; or a mix, such as "
                   f'"{connections.TRANSFERS}=60" "{connections.WORKS}=40"')
    p.add_argument("--carbon-money", nargs="+", default=None, metavar="CHOICE", help="who gets the money of a carbon price in CLEWS: the same choices")
    p.add_argument("--from", dest="repeat", default=None, metavar="NAME", help=f"repeat a scenario: its name, or its {FILE}. Another option beside it changes that one "
                   f"part; '{NONE}' takes a part out")
    p.add_argument("--name", default=None, help="a name for the scenario and its folder")
    p.add_argument("--dry-run", action="store_true", help="only say what happens in each model and what is missing")
    p.add_argument("--replace", action="store_true", help="replace the results of a scenario with this name")
    p.add_argument("--each-channel", action="store_true", help="at the end, also show what each channel adds")
    p.add_argument("--rounds", type=int, default=6, help="the most rounds (default 6)")
    p.add_argument("--close-enough", type=float, default=1.0, metavar="PERCENT", help="as for the loop command (default 1)")
    p.add_argument("--og-baseline", default=None, help="where the OG baseline is, if it is not where it was when the models were connected")
    p.add_argument("--datastorage", default=None, help="DataStorage holding the case")
    p.add_argument("--muiogo-url", default=os.environ.get("OGLINK_MUIOGO_URL", "http://127.0.0.1:5000"))
    p.add_argument("--solver", default="CBC")
    p.add_argument("--params", default=None, help="linker settings file, as for the run command")
    p.add_argument("--workers", type=int, default=7)
    p.add_argument("--no-progress", action="store_true")
    p.add_argument("--no-warm-start", action="store_true")
    p.add_argument("--out", default="./oglink_runs/scenarios")
