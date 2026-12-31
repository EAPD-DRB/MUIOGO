"""The scenarios that were run, in one list (docs/scenarios.md).

``simulate`` keeps a scenario twice. Its results are a folder. A small card of it, with everything that was put in and the answer, stays
in the linked case it belongs to, so whoever has the case has its scenarios. ``oglink scenarios`` reads both and writes:

  * ``scenarios.html``: the list, and up to four scenarios beside each other. It holds its data and needs no network.
  * ``scenarios.csv``: the same numbers, one row for each scenario and result, one column for each year.

Nothing else is stored, so the list cannot be behind: it is read again each time.
"""
from __future__ import annotations

import csv
import datetime
import json
import os
from pathlib import Path
from urllib.parse import quote

from . import clews_case, linked
from .fixes import command, fix, nearest

FILE = "scenario.json"
TEMPLATE = Path(__file__).with_name("data") / "scenarios_page.html"
HOLD = "/*DATA*/null"
SHOWN = ("GDP", "Price homes pay for electricity")                  # what the list says of each scenario


def figures(d) -> list:
    """The results of a scenario that can be set beside those of another (results.py makes them)."""
    if d.get("figures"):
        return d["figures"]
    from . import results  # an older scenario kept fewer results
    old = {"gdp": ("GDP", results.CHANGE, 2, "%"), "price": ("Price homes pay for electricity", results.CHANGE, 1, "%"),
           "emit_demand": ("Electricity homes use", results.CHANGE, 1, "%"), "emit_interest_rate": ("Interest rate savers earn", "percentage points, change from no policy", 2, "")}
    return [{"title": t, "unit": u, "digits": n, "suffix": x, "sign": True, "series": [["", [[int(y), v] for y, v in d["answer"][k].items()]]]}
            for k, (t, u, n, x) in old.items() if d.get("answer", {}).get(k)]


def cards(case_dir) -> Path:
    return Path(case_dir) / "oglink" / "scenarios"


def keep_card(case_dir, record, results) -> Path:
    """A small copy of a finished scenario, in its linked case."""
    from .simulate import _write
    path = cards(case_dir) / f"{Path(results).name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, {**record, "results": str(results)})
    return path


def _storage(datastorage) -> Path | None:
    from .country import _muiogo_home
    home = None if datastorage else _muiogo_home()
    return Path(datastorage) if datastorage else Path(home) / "WebAPP/DataStorage" if home else None


def gather(datastorage=None, out=None, case=None) -> list:
    """Every scenario found, the newest first. The same scenario in its case and in its folder is one."""
    storage, found = _storage(datastorage), {}
    files = sorted(storage.glob("*/oglink/scenarios/*.json")) if storage and storage.is_dir() else []
    files += sorted(Path(out).glob(f"*/{FILE}")) if out and Path(out).is_dir() else []
    for path in files:
        try:
            d = clews_case.read_json(path)
            home = d["clews"]["case"]
        except (OSError, ValueError, KeyError, TypeError):
            continue                                                    # half written, or not one of ours
        is_card = path.name != FILE
        if is_card and path.parents[2].name != home:                    # the copy of a case has the cards of the case it came from
            continue
        if case and home != case:
            continue
        results = Path(d["results"]) if is_card else path.parent
        old = found.get((home, d.get("name"), d.get("made")), {})
        found[home, d.get("name"), d.get("made")] = {
            **d, **old, "file": old.get("file") or str(path), "results": old.get("results") or (str(results) if results.is_dir() else None)}
    return sorted(found.values(), key=lambda d: d.get("made") or "", reverse=True)


def named(name, datastorage=None, out=None) -> str:
    """The file of a scenario known by its name; the newest, if it was run more than once."""
    known = gather(datastorage, out)
    for d in known:
        if d.get("name") == name:
            return d["file"]
    names = [d["name"] for d in known if d.get("name")]
    close = nearest(name, names)
    raise ValueError(fix(f"there is no scenario {name!r}, and no file with that name", (f"did you mean {close}? " if close else "")
                         + f"See them all with: {command('scenarios')}"))


# --- in words and numbers ---------------------------------------------------------------------------------------

def about(d) -> list:
    """What the scenario is: one plain sentence for each side that has a policy, and who pays."""
    from .scenario import _parts
    og, pays, own = d.get("og") or {}, d.get("who_pays") or {}, d.get("policy") or {}
    out = []
    if run := d["clews"].get("policy_run"):
        out.append(f"Plan for energy, land and water: {own.get('clews') or run.removesuffix(linked.ENDING)}.")
    if og.get("changes") or og.get("reform"):
        out.append(f"Economy: {own.get('economy') or 'the reform changes ' + ', '.join(og.get('changes') or {})}.")
    if pays.get("budget_pays"):
        out.append("The public budget pays " + ", ".join(f"{v:g}% of the extra cost of {k}" for k, v in pays["budget_pays"].items()) + ".")
    if pays.get("carbon_money"):
        out.append(f"The money of the carbon price goes to: {_parts(pays['carbon_money'])}.")
    return out


def state(d) -> str:
    gap = (d.get("agreed") or {}).get("gap_pct")
    return "The run did not finish." if gap is None else f"The two models agree: what the economy wants and what the plan supplies differ by at most {abs(gap):.1f}%."


def _when(d) -> str:
    try:
        t = datetime.datetime.fromisoformat(d["made"])
    except (KeyError, TypeError, ValueError):
        return ""
    return f"{t.day} {t:%b %Y, %H:%M}"


def _late(known) -> int | None:
    """The last year that ends in 0 which every finished scenario has."""
    years = [{y for y, _ in f["series"][0][1]} for d in known for f in figures(d)]
    return max((y for y in set.intersection(*years) if y % 10 == 0), default=None) if years else None


def _value(d, title, year) -> str:
    from .figure import number
    f = next((f for f in figures(d) if f["title"] == title), None)
    v = dict(map(tuple, f["series"][0][1])).get(year) if f else None
    return "" if v is None else number(v, f["digits"], f["suffix"])


def _linked_to(file, home) -> str:
    """What the case was linked to. Its folder is known from the scenario's card in it."""
    try:
        record = linked.read(Path(file).parents[2])
    except (ValueError, OSError, IndexError):
        return ""
    return f" (made from {record['copied_from']['case']}, for the economy in {record['og_baseline']})"


def _tell(known) -> None:
    year, home = _late(known), None
    for d in sorted(known, key=lambda d: d["clews"]["case"]):
        if d["clews"]["case"] != home:
            home = d["clews"]["case"]
            print(f"\n{home}" + _linked_to(d["file"], home))
        says = [f"{title} {v}" for title in SHOWN if (v := _value(d, title, year))]
        print(f"  {d['name']}  ({_when(d)})")
        for x in [*about(d), *([f"In {year}: " + ", ".join(says) + "."] if says else []), *([] if d.get("answer") else [state(d)]),
                  *([] if d["results"] else ["Its results are not on this computer."])]:
            print(f"      {x}")


# --- the files ----------------------------------------------------------------------------------------------------

def table(known) -> list:
    """The shape that scenario databases use: a row for each scenario and result, a column for each year."""
    rows = [(d, f, dict(map(tuple, f["series"][0][1]))) for d in known for f in figures(d)]
    years = sorted({y for _, _, by in rows for y in by})
    return [["Model", "Scenario", "Region", "Variable", "Unit", *years],
            *([d["clews"]["case"], d["name"], (d.get("settings") or {}).get("country", {}).get("name", d.get("country")), f["title"], f["unit"], *(by.get(y, "") for y in years)]
              for d, f, by in rows)]


def _link(path, out) -> str:
    """A link from the page in ``out``: relative where it can be, so the folder can be moved, sent or served as it is."""
    path, out = Path(path).resolve(), Path(out).resolve()
    return quote(path.relative_to(out).as_posix()) if path.is_relative_to(out) else path.as_uri()


def _page(known, out) -> str:
    year = _late(known)
    keep = [{"name": d["name"], "when": _when(d), "case": d["clews"]["case"], "about": " ".join(about(d)), "words": d.get("in_words") or {}, "state": state(d),
             "figures": figures(d), "values": [_value(d, t, year) for t in SHOWN], "results": d["results"],
             "pages": {n: _link(Path(d["results"], f), out) for n, f in (("Results", "results.html"), ("How the two models came to agree", "loop.html"))
                       if d["results"] and Path(d["results"], f).is_file()},
             "again": f'{command("simulate")} --from "{d["name"]}" --name "{d["name"]}, again"',
             "versions": (d.get("started_from") or {}).get("versions") or {}} for d in known]
    data = json.dumps({"year": year, "scenarios": keep, "update": command("scenarios"), "written": f"{datetime.datetime.now().astimezone():%d %b %Y, %H:%M}"}, allow_nan=False)
    text = TEMPLATE.read_text(encoding="utf-8")
    assert text.count(HOLD) == 1
    return text.replace(HOLD, data.replace("<", "\\u003c"))


def show(args) -> list:
    """``oglink scenarios``."""
    known = gather(args.datastorage, args.out, args.case)
    if not known:
        print(f"No scenario was run yet. Run one with: {command('simulate')} --help")
        return known
    _tell(known)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "scenarios.html").write_text(_page(known, out), encoding="utf-8")
    with open(out / "scenarios.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(table(known))
    print(f"\n  compare them:     {(out / 'scenarios.html').as_uri()}\n  all the numbers:  {out / 'scenarios.csv'}")
    return known


def add_command(sub):
    p = sub.add_parser("scenarios", help="the scenarios that were run: a list, and a page to compare them", description=__doc__.split("\n")[0])
    p.add_argument("--case", default=None, help="only those of this linked case")
    p.add_argument("--datastorage", default=None, help="DataStorage holding the linked cases")
    p.add_argument("--out", default=os.path.join(".", "oglink_runs", "scenarios"), help="where simulate keeps its results; the page goes there")
