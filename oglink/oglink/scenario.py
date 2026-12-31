"""One file for a scenario of both models (docs/connections.md, "One scenario file").

The file names a policy made in MUIOGO and says who pays for it. ``check`` solves nothing: it says what happens in each
model and names every place where the two parts disagree. ``run`` checks, gives the two CLEWS runs the economy's price of
equipment and one past (match.py), and repeats the coupled run until both models agree (loop.py).

A screen can use the same two functions: ``check`` returns what it prints.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import (
    clews_case,
    clews_costs,
    clews_parts,
    connections,
    loop,
    match,
    registry,
    runtime,
)
from .fixes import fix
from .muiogo_client import is_running

NONE = "none"
MONEY = ("budget_pays", "budget_money", "incentives", "carbon_money")
KEYS = {"": ("name", "country", "clews", "economy"), "clews": ("case", "base_run", "policy_run", "carbon_price"), "economy": MONEY}
PART = "part_of_the_policy"
DEMAND, RATES, CHEAPER = "demand", "interest rates", "cheaper equipment"
TONS = {"mton": 1.0, "mt": 1.0, "kton": 1e-3, "kt": 1e-3, "gg": 1e-3}       # million dollars for one unit, at 1 dollar a ton


@dataclass
class Scenario:
    name: str
    country: str
    case: str
    base_run: str
    policy_run: str
    carbon_price: dict          # {year: dollars a ton} at the years the file names; empty for none
    choices: dict               # the money choices, as contract.ScenarioPair holds them
    part_of_the_policy: tuple   # what the policy run changes on purpose, besides what it builds

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")


@dataclass
class Checked:
    """What ``check`` found. The scenario can run when ``problems`` is empty."""
    scenario: Scenario
    says: dict = field(default_factory=dict)        # {heading: [sentences]}
    problems: list = field(default_factory=list)    # each with its ``fix:`` line
    case_dir: Path | None = None
    country: object = None
    prices: list = field(default_factory=list)      # the carbon price as changes for MUIOGO


# --- the file -------------------------------------------------------------------------------------------------

def read(path) -> Scenario:
    """The scenario in a file. Every line must be there, also when the answer is "none"."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            d = json.load(f)
    except json.JSONDecodeError as e:
        raise ValueError(fix(f"{path} is not valid JSON: {e}", "look at the line before that place: a comma or a quote is often missing")) from e
    wrong = []
    for part, keys in KEYS.items():
        have = d.get(part) if part else d
        if not isinstance(have, dict):
            wrong.append(f"'{part}' must hold: {', '.join(keys)}")
            continue
        at = f" in '{part}'" if part else ""
        wrong += [f"'{k}' is missing{at}" + ("" if k in ("name", "country", "case", "base_run", "policy_run", *KEYS) else f'; write "{NONE}" if there is none')
                  for k in keys if have.get(k) in (None, "")]
        wrong += [f"'{k}'{at} is not something a scenario has" for k in have if k not in (*keys, PART if part == "clews" else "")]
    if wrong:
        raise ValueError(fix(f"{path}: " + "; ".join(wrong), "see 'One scenario file' in docs/connections.md for a full example"))
    c, e = d["clews"], d["economy"]
    choices = {k: None if e[k] == NONE else e[k] for k in MONEY}
    if choices["budget_pays"] is not None and not isinstance(choices["budget_pays"], dict):
        raise ValueError(fix("budget_pays must say for what, and how much", f'such as {{"{connections.HOME_ELECTRICITY}": 50}}, or "{NONE}"'))
    if isinstance(choices["incentives"], str):
        choices["incentives"] = [choices["incentives"]]
    choices = {k: tuple(v) if k == "incentives" else v for k, v in choices.items() if v}
    own = c.get(PART) or []
    own = [own] if isinstance(own, str) else own
    if unknown := [x for x in own if x not in (DEMAND, RATES, CHEAPER)]:
        raise ValueError(fix(f"{PART} names {unknown}", f"it can name: '{DEMAND}', '{RATES}', '{CHEAPER}'"))
    if not re.search(r"[A-Za-z0-9]", str(d["name"])):
        raise ValueError(fix(f"the name {d['name']!r} cannot name a folder", "use at least one letter from a to z, or a digit"))
    return Scenario(str(d["name"]), str(d["country"]), c["case"], c["base_run"], c["policy_run"], _price(c["carbon_price"]), choices, tuple(own))


def _price(given) -> dict:
    if given == NONE:
        return {}
    how = f'give dollars a ton by year, such as {{"2026": 10, "2040": 60}}, or "{NONE}"'
    try:
        price = {int(y): float(v) for y, v in given.items()}
    except (AttributeError, TypeError, ValueError) as e:
        raise ValueError(fix(f"carbon_price is {given!r}", how)) from e
    if not all(0 <= v < float("inf") for v in price.values()) or not any(price.values()):
        raise ValueError(fix(f"carbon_price is {given!r}", how))
    return dict(sorted(price.items()))


def price_by_year(price, years) -> dict:
    """Between two years of the file the price follows a straight line. It is zero before the first and stays after the last."""
    at, out = sorted(price), {}
    for y in sorted(years):
        a, b = max((k for k in at if k <= y), default=None), min((k for k in at if k >= y), default=None)
        if a is None:
            continue
        out[y] = price[a] if b in (None, a) else price[a] + (price[b] - price[a]) * (y - a) / (b - a)
    return out


# --- the check ------------------------------------------------------------------------------------------------

def check(scenario: Scenario, *, countries=None, datastorage=None) -> Checked:
    """Read both sides and compare them. Solves nothing and changes nothing."""
    from .country import resolve_country, with_choices
    from .writeback import find_case

    s, out = scenario, Checked(scenario)
    out.case_dir = find_case(s.case, datastorage)
    known = resolve_country(s.country, config_file=countries)
    dirs = [str(out.case_dir / "res" / run / "csv") for run in (s.base_run, s.policy_run)]
    shared, _ = match.layers(out.case_dir, s.base_run, [s.policy_run])
    if missing := [d for d in dirs if not os.path.isdir(d)]:
        raise ValueError(fix(f"no results in {missing}", "solve these runs in MUIOGO first; the link reads from them which equipment costs money"))
    known = clews_parts.with_its_grid(known, dirs[0])
    c = out.country = with_choices(replace(known, scenario=replace(known.scenario, name=s.name, base_dir=dirs[0], reform_dir=dirs[1])), s.choices)
    clews_parts.look(c).require()
    industries, electricity = registry.industries(registry.lookup(c))
    change = connections._compare(c)
    connections.electricity_uses(c.use_map, change.change.columns, electricity)
    where = connections.industries_behind(c.use_map, change.change.columns, industries, len(industries or [1]))
    try:
        out.prices = carbon_changes(s, c, out.case_dir)
    except ValueError as e:
        out.problems.append(str(e))
    out.problems += _money_problems(s, change, where, c) + _policy_problems(s, c, out.case_dir, dirs)
    order = clews_case.read_active_scenario_order(out.case_dir, s.policy_run)
    names = {x["ScenarioId"]: x["Scenario"] for x in clews_case.read_json(out.case_dir / "genData.json").get("osy-scenarios", [])}
    out.says = _in_words(s, c, change, [names.get(x, x) for x in order[order.index(shared) + 1:]])
    if any(getattr(known.scenario, k) for k in MONEY):
        out.says["In the economy"].append("The money choices in the countries file are not used; those of this file are.")
    return out


def carbon_changes(s, country, case_dir) -> list:
    """The carbon price as changes for the policy's scenario in MUIOGO."""
    if not s.carbon_price:
        return []
    start, years, species = int(country.scenario.og_start_year), clews_case.read_case_years(case_dir), country.co2_emission
    if outside := [y for y in s.carbon_price if y not in years or y < start]:
        raise ValueError(fix(f"carbon_price names {outside}", f"use years from {start}, where the economy starts, to {max(years)}, where the CLEWS case ends"))
    for run in (s.base_run, s.policy_run):
        if any(clews_case.read_effective_penalty(case_dir, run, species).values()):
            raise ValueError(fix(f"{run} has a carbon price in CLEWS already, and the file gives another",
                                 f'write "{NONE}" for carbon_price to keep the one in CLEWS, or clear that one in MUIOGO'))
    unit = next((e.get("UnitId") for e in clews_case.read_json(Path(case_dir) / "genData.json")["osy-emis"] if e["Emis"] == species), None)
    if str(unit).lower() not in TONS or country.units.clews_money_unit != "MUSD":
        raise ValueError(fix(f"the link cannot turn dollars a ton into {country.units.clews_money_unit} for each {unit} of {species}",
                             f"in MUIOGO give {species} one of the units Mton or kton, and use a case in million dollars"))
    return [{"group": "EmissionsPenalty", "code": species, "year": y, "value": round(v * TONS[str(unit).lower()], 9)}
            for y, v in price_by_year(s.carbon_price, years).items() if v]


def _money_problems(s, change, where, country) -> list:
    """Money that changes hands needs somebody on both sides."""
    out, has = [], s.choices
    carbon = bool(s.carbon_price) or bool((change.carbon_total.abs() > 1e-6).any())
    pays = bool(has.get("budget_pays") or has.get("incentives"))
    for needed, name, needs, needless in (
            (carbon, "carbon_money", "there is a carbon price, and nobody gets the money", "carbon_money says who gets the money, and there is no carbon price"),
            (pays, "budget_money", "the budget pays part of the plan, and the file does not say where it finds the money",
             "budget_money says where the budget finds money, and the budget pays nothing")):
        if needed and name not in has:
            out.append(fix(needs, f"choose for {name} one of: " + ", ".join(f"'{k}'" for k in connections.THROUGH_THE_BUDGET)
                           + f', or a mix in percent such as {{"{connections.TRANSFERS}": 60, "{connections.WORKS}": 40}}'))
        elif name in has and not needed:
            out.append(fix(needless, f'write "{NONE}" for {name}, or ' + (
                "give a carbon_price" if name == "carbon_money" else "name what the budget pays in budget_pays or incentives")))
        if name in has:
            out += _said_by(connections._mix, has[name], name)
    return out + _said_by(connections._paid_part, country, where)


def _said_by(look, *args) -> list:
    try:
        look(*args)
    except ValueError as e:
        return [str(e)]
    return []


def cheaper_equipment(base_csv, policy_csv, start) -> list:
    """Suppliers whose equipment costs less in the policy run's inputs than in the base run's, from ``start`` on."""
    a, b = (clews_costs.read_inputs(clews_costs.run_inputs_file(d), {"CapitalCost"})["CapitalCost"] for d in (base_csv, policy_csv))
    keys = {k for k in {*a[1], *b[1]} if k[-1] >= start}
    return sorted({k[1] for k in keys if b[1].get(k, b[0]) < a[1].get(k, a[0]) * (1 - 1e-6)})


def _policy_problems(s, c, case_dir, dirs) -> list:
    """What the policy run changes besides what it builds: on purpose, or left from something else?"""
    out, start = [], int(c.scenario.og_start_year)
    paid = tuple(s.choices.get("incentives", ()))
    cheaper = cheaper_equipment(*dirs, start)
    if paid and (idle := [k for k in paid if not any(t.startswith(k) for t in cheaper)]):
        out.append(fix(f"incentives names {idle}, and CLEWS builds none of them cheaper in the policy run, so there is nothing to pay",
                       "in MUIOGO lower their Capital Cost in the policy's scenario by what the builder is paid, and solve it"))
    a, b = (loop.demand_in(d) for d in dirs)
    demand = sorted({k[0] for k in {*a, *b} if abs(a.get(k, 0.0) - b.get(k, 0.0)) > 1e-6 * max(a.get(k, 0.0), b.get(k, 0.0))})
    a, b = (clews_case.read_rates(case_dir, run) for run in (s.base_run, s.policy_run))
    rates = [t or "the region" for t in b if abs(a[t] - b[t]) > 1e-6]
    for name, found, what, other in (
            (DEMAND, demand, "asks for another demand than the base run", "in MUIOGO give both runs the same demand"),
            (RATES, rates, "has its own interest rates in CLEWS", ("in MUIOGO clear Discount Rate Idv in the policy's scenario. The economy "
             "charges these plants the market's rate, so people pay the difference unless budget_pays says otherwise")),
            (CHEAPER, [t for t in cheaper if not t.startswith(paid)], "makes equipment cheaper to build",
             "name it in incentives if somebody pays the builder the difference")):
        yes = f'if that is the policy, add "{PART}": ["{name}"] to \'clews\''
        if found and name not in s.part_of_the_policy:
            out.append(fix(f"the policy run {what}: {', '.join(found[:5])}{f' and {len(found) - 5} more' if len(found) > 5 else ''}", f"{yes}. If not, {other}"))
        elif name in s.part_of_the_policy and not found:
            out.append(fix(f"{PART} names '{name}', and the policy run changes nothing there", f"take '{name}' out, or make the change in MUIOGO and solve the run"))
    return out


# --- in words -------------------------------------------------------------------------------------------------

def _money(x) -> str:
    return f"{abs(x):,.0f} million dollars {'more' if x > 0 else 'less'}"


def _parts(choice) -> str:
    return " and ".join(f"{v:g}% {k}" for k, v in choice.items()) if isinstance(choice, dict) else str(choice)


def _in_words(s, c, change, layers) -> dict:
    """What this scenario does, in sentences: {heading: [sentences]}."""
    start, last = int(c.scenario.og_start_year), int(change.total.index.max())
    clews = [f"The policy is the scenario {' + '.join(layers)} of {s.case}, on top of {s.base_run}."]
    if s.carbon_price:
        years = sorted(s.carbon_price)
        steps = ", ".join(f"{s.carbon_price[y]:g} dollars a ton in {y}" for y in years)
        clews.append(f"Carbon price: {steps}" + (", a straight line between these years" if len(years) > 1 else "")
                     + (f", and the same after {years[-1]}" if years[-1] < last else "") + ".")
    marks = [y for y in change.total.index if y > start and y % 10 == 0] or [last]
    clews.append(f"As CLEWS has it now{', without the carbon price' if s.carbon_price else ''}, the policy costs a year: "
                 + ", ".join(f"{_money(change.total[y])} in {y}" for y in marks) + ".")
    clews.append(f"Both runs are solved again in a copy, with the economy's price of equipment and one past before {start}. The case itself does not change.")
    economy = []
    pays, money = s.choices.get("budget_pays"), _parts(s.choices.get("budget_money"))
    if pays:
        economy.append("The budget pays " + ", ".join(f"{v:g}% of the extra cost of {k}" for k, v in pays.items())
                       + ". Customers pay the rest, in prices.")
    else:
        economy.append("Customers pay all of the extra cost, or keep all of the saving, in prices.")
    if s.choices.get("incentives"):
        economy.append(f"The budget pays builders what makes {', '.join(s.choices['incentives'])} cheaper in the policy run.")
    if pays or s.choices.get("incentives"):
        economy.append(f"The budget finds that money through: {money if s.choices.get('budget_money') else '(not said)'}. When the plan saves money, the same share goes back.")
    if s.choices.get("carbon_money"):
        economy.append(f"The carbon price is paid in prices, and the money goes to: {_parts(s.choices['carbon_money'])}.")
    economy.append("New plants are paid at the economy's own interest rate. A loan from abroad for one industry alone cannot be chosen.")
    return {"In CLEWS": clews, "In the economy": economy}


def tell(found: Checked) -> None:
    print(f"\n{found.scenario.name} ({found.country.name})")
    for heading, sentences in found.says.items():
        print(f"\n{heading}")
        for x in sentences:
            print(f"  - {x}")
    if found.problems:
        print(f"\nNOT READY: {len(found.problems)} thing{'s' * (len(found.problems) > 1)} to settle")
        for i, x in enumerate(found.problems, 1):
            print(f"  {i}. {x}")
    else:
        print("\nREADY")


# --- the run --------------------------------------------------------------------------------------------------

def _copy_name(s, found, rates) -> str:
    """The matched copy's name: the same for every scenario with the same CLEWS part and an economy that asks the same price of
    equipment, so they share it."""
    h = hashlib.sha256(json.dumps([s.base_run, s.policy_run, found.prices, found.country.scenario.og_start_year, sorted(rates.items()),
                                   *(clews_case.read_active_scenario_order(found.case_dir, r) for r in (s.base_run, s.policy_run))]).encode())
    for p in sorted(found.case_dir.glob("*.json")):
        h.update(p.name.encode() + hashlib.sha256(p.read_bytes()).digest())
    return f"{s.case}_matched_{h.hexdigest()[:8]}"


def _matched(s, found, args, out) -> dict:
    """The two CLEWS runs with the economy's price of equipment and one past, made once for all scenarios that share them."""
    cfg = runtime.RunnerConfig(num_workers=args.workers, rebuild=args.rebuild_baseline, og_baseline_run=args.og_baseline)
    rates = match.rates_of_the_economy(found.country, [found.country.scenario.base_dir, found.country.scenario.reform_dir], out=str(out), cfg=cfg)
    name = _copy_name(s, found, rates)
    record = found.case_dir.parent / name / "oglink" / "match.json"
    if record.is_file():
        done = clews_case.read_json(record)
        if all(os.path.isdir(d) for d in done["runs"].values()):
            print(f"CLEWS: the matched runs are there already, in the copy {name}")
            return done
    done = match.run_match(argparse.Namespace(**{
        **vars(args), "country": s.country, "case": s.case, "base_caserun": s.base_run, "policy_caserun": [s.policy_run], "copy_name": name,
        "replace_copy": True, "dry_run": False, "out": str(out)}), policy_changes=found.prices)
    with open(record, "w", encoding="utf-8") as f:
        json.dump(done, f, indent=1)
    return done


def run_scenario(args, *, solve_reform=None):
    """``oglink scenario check`` and ``oglink scenario run``."""
    s = read(args.file)
    found = check(s, countries=args.countries, datastorage=args.datastorage)
    tell(found)
    if found.problems:
        raise SystemExit("Nothing was solved.")
    if args.what == "check":
        return found
    text, out = Path(args.file).read_text(encoding="utf-8-sig"), Path(args.out).resolve() / s.slug
    kept = out / "scenario.json"
    if kept.is_file() and json.loads(kept.read_text(encoding="utf-8")) != json.loads(text) and not args.replace:
        raise ValueError(fix(f"{out} holds the results of another scenario with this name", "give this one another name, or add --replace"))
    if not is_running(args.muiogo_url):
        raise ValueError(fix(f"MUIOGO does not answer at {args.muiogo_url}, and it solves CLEWS", "start MUIOGO, or give its address with --muiogo-url"))
    out.mkdir(parents=True, exist_ok=True)
    kept.write_text(text, encoding="utf-8")
    done = _matched(s, found, args, out)
    base, policy = (os.path.basename(os.path.dirname(done["runs"][r])) for r in (s.base_run, s.policy_run))
    record = loop.run_loop(argparse.Namespace(**{
        **vars(args), "experiment": "coupled", "country": s.country, "case": done["copy"], "base_caserun": base, "policy_caserun": policy,
        "copy_name": f"{done['copy']}_loop", "replace_copy": True, "start_plan": None, "out": str(out), "choices": s.choices,
        "rebuild_baseline": False,                  # done above, once
        "demand": "scale" if {DEMAND, RATES} & {*s.part_of_the_policy} else None}), solve_reform=solve_reform)
    print(f"  the scenario: {kept}")
    return record
