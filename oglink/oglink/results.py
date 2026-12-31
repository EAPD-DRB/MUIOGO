"""The results of one coupled scenario: ``results.html``, every figure as a file, and every number in one table.

It reads what a run saved and solves nothing, so it also works for a scenario that was run before. ``simulate`` writes it at the end;
``oglink results NAME`` writes it again. The page has three parts: the main results in both models, the nine connections (what one model
sends, what the other does with it), and what each connection adds when the run was asked for that (``--each-channel``).
"""
from __future__ import annotations

import csv
import html
import re
from pathlib import Path

import numpy as np

from . import clews_case, clews_parts, connections, figure, lcoe, measures
from .fixes import command, fix

TEMPLATE = Path(__file__).with_name("data") / "results_page.html"
TO_ECONOMY, TO_CLEWS = "CLEWS \u2192 economy", "Economy \u2192 CLEWS"
NINE = (                                                                # in the order of the guide and the slides
    ("Cost of supply", TO_ECONOMY, "The plan changes what it costs to supply energy, food and water. Prices follow."),
    ("Power plant spending", TO_ECONOMY, "Power plants are built or not built. The electricity industry changes size with them."),
    ("Capital intensity", TO_ECONOMY, "Some plants cost more to build and less to run. The industry's income moves between the owners of capital and the workers."),
    ("Interest rate", TO_CLEWS, "What savers earn and what new equipment must earn change which plants are worth building."),
    ("Production", TO_CLEWS, "Industries grow or shrink, and need more or less energy, water and transport."),
    ("Consumption", TO_CLEWS, "At new prices and incomes homes buy other amounts. The plan must supply those."),
    ("Air pollution", TO_ECONOMY, "Burning less fuel makes the air cleaner. People live longer and lose fewer days of work."),
    ("Carbon price", TO_ECONOMY, "Whoever burns fuel pays for its carbon. The money goes where the scenario says."),
    ("Subsidies", TO_ECONOMY, "The public budget pays part of the cost, so customers pay less."))
IDS = ("service_costs", "power_build", "power_capital", "emit_interest_rate", "emit_demand", "emit_demand", "health", "carbon_payments", "who_pays")
CHANGE, BN = "% change from no policy", "billion US$ a year, change from no policy"
SOURCES = (("Coal", r"coal"), ("Gas", r"gas|ngcc"), ("Oil", r"oil|diesel"), ("Nuclear", r"nuclear"), ("Hydro", r"hydro|hydropower"), ("Geothermal", r"geothermal"),
           ("Biomass", r"biomass|bagasse"), ("Solar", r"solar|photovoltaic|pv"), ("Wind", r"wind"))


def _figure(title, unit, series, digits=1, suffix="", sign=True, since=None) -> dict:
    """``since``: the first year of the economy's debt rule, in a figure of the economy."""
    return {"title": title, "unit": unit, "digits": digits, "suffix": suffix, "sign": sign, "series": [[n, p] for n, p in series if p],
            **({"since": since} if since else {})}


class Saved:
    """The folder of a finished scenario."""

    def __init__(self, folder):
        self.folder = Path(folder)
        try:
            self.scenario = clews_case.read_json(self.folder / "scenario.json")
            k = self.scenario["agreed"]["round"]
        except (OSError, ValueError, KeyError) as exc:
            raise ValueError(fix(f"{self.folder} holds no finished scenario", f"run it with: {command('simulate')} --help")) from exc
        self.round = self.folder / f"round{k}" / "coupled"
        m = self.manifest = clews_case.read_json(self.round / "oglink_manifest.json")
        self.said = {c["channel"]: c for c in m["provenance"]}
        cache = next(iter(sorted(self.folder.glob("_og_baseline_cache/*/baseline_solution.npz"))), None)
        if cache is None:
            raise ValueError(fix(f"{self.folder} has lost its OG baseline (_og_baseline_cache)", "run the scenario again"))
        self.b, self.r = (dict(np.load(f, allow_pickle=False)) for f in (cache, self.round / "reform" / "reform_solution.npz"))
        self.names = clews_case.read_json(cache.parent / "baseline_meta.json")
        self.start = int(m["scenario"]["og_start_year"])
        self.last = max(int(y) for y in self.scenario["answer"]["gdp"])
        self.years = range(self.start, self.last + 1)
        self.base_csv, self.plan_csv = (Path(m["scenario"][k]) for k in ("base_dir", "reform_dir"))
        self.has_clews = self.base_csv.is_dir() and self.plan_csv.is_dir()
        self.elec = m["concordance"].get("energy_industry_index")
        self.good = m["concordance"].get("energy_good_index")
        n = len(self.years)
        params = np.load(cache.parent / "baseline_params.npz", allow_pickle=False)
        reform = cache.parent / "start_params.npz"                      # the economy with the user's own reform in it, when there is one
        self.rule = [_first_year_of_rule(x, self.start, self.last) for x in (params, np.load(reform, allow_pickle=False) if reform.is_file() else params)]
        self.since = min((y for y in self.rule if y), default=None)     # the debt rule of the economy works from this year on
        own = clews_case.read_json(self.round / "reform" / "reform_overrides.json").get("tau_c")
        self.tax = params["tau_c"], np.array(own) if own is not None else np.load(reform)["tau_c"] if reform.is_file() else params["tau_c"]
        before = np.ravel(params["g_n"])
        grow = (1.0 + np.ravel(self.r["g_n"])[:n - 1]) / (1.0 + before[:n - 1]) if "g_n" in self.r else np.ones(n - 1)
        self.adults = np.concatenate([[1.0], np.cumprod(grow)])

    def country(self):
        from .country import config_from_dict
        return clews_parts.with_its_grid(config_from_dict(self.scenario["settings"]["country"]), str(self.base_csv))

    def path(self, values) -> list:
        return [[y, round(float(v), 5)] for y, v in zip(self.years, values)]

    def change(self, key, column=None, people=False) -> list:
        """% change of an amount of the economy; ``people``: of the whole country, not per adult."""
        r, b = (np.asarray(t[key], dtype=float)[:len(self.years)] for t in (self.r, self.b))
        r, b = (x if column is None else x[:, column] for x in (r, b))
        return self.path(100.0 * (r / b * (self.adults if people else 1.0) - 1.0))

    def gdp(self) -> list:
        r, b = (measures.gdp(x, self.b, self.tax[0], len(self.years)) for x in (self.r, self.b))
        return self.path(100.0 * (r / b * self.adults - 1.0))

    def price(self) -> list:
        """% change of what homes pay for electricity."""
        b, r = (measures.price_paid(x, t, self.good, len(self.years)) for x, t in zip((self.b, self.r), self.tax))
        return self.path(100.0 * (r / b - 1.0))

    def sent(self, channel, key, times=0.001) -> list:
        by = self.said.get(channel, {}).get(key) or {}
        return [[int(y), round(times * v, 5)] for y, v in sorted(by.items()) if int(y) <= self.last]


def _first_year_of_rule(params, start, last):
    """The year from which public services follow the debt, or None: not before the last year, or a budget in balance every year."""
    if "tG1" not in params.files or params["budget_balance"]:
        return None
    year = start + max(int(params["tG1"]), 1)               # OG-Core takes the first year as it is
    return year if year <= last else None


def _biggest(series, most=3) -> list:
    """The few lines that move most in the last year, in one order."""
    return sorted((s for s in series if s[1]), key=lambda s: -abs(s[1][-1][1]))[:most]


def _uses(s) -> tuple:
    """({who: path}, {what: path}): % change of the demand sent to CLEWS, by the industry that causes it and by what homes buy."""
    path = s.round / "clews_inputs" / "demand_by_use.csv"
    if not path.is_file():
        return {}, {}
    entry = s.scenario["settings"]["country"]
    fuels = entry.get("home_fuels") or {}
    business, homes = {}, {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            use, year = r["COMMODITY"], int(r["YEAR"])
            where = connections._named(entry.get("use_map") or {}, use)
            if year > s.last or where == connections.NOT_MOVED:
                continue
            fuel = next((v for k, v in fuels.items() if use.startswith(k)), None)
            if where == connections.HOME_ELECTRICITY or fuel:
                into, name = homes, "electricity" if not fuel else (fuel if isinstance(fuel, str) else fuel[0]).lower()
            else:
                where = [where] if isinstance(where, str) else list(where)
                into, name = business, where[0] + (f" and {len(where) - 1} more {'industry' if len(where) == 2 else 'industries'}" if len(where) > 1 else "")
            into.setdefault(name, {})[year] = 100.0 * (float(r["RATIO"]) - 1.0)
    return tuple({n: [[y, round(v, 4)] for y, v in sorted(by.items())] for n, by in side.items()} for side in (business, homes))


def _source(words) -> str:
    hits = [name for name, pattern in SOURCES if re.search(rf"\b({pattern})\b", words.lower())]
    return hits[0] if len(hits) == 1 else "Other"


def electricity(base_csv, plan_csv, country, start, last) -> dict:
    """{"base" | "plan": {year: {source: TWh or the case's unit}}} of what feeds the grid."""
    gen = Path(base_csv).resolve().parents[2] / "genData.json"
    names = {t["Tech"]: f"{t.get('Desc') or ''} {t['Tech'].replace('_', ' ')}" for t in clews_case.read_json(gen).get("osy-tech", [])} if gen.is_file() else {}
    codes, out = set(lcoe.supply_codes(getattr(country, "busbar_electricity", None))), {}
    for which, d in (("base", base_csv), ("plan", plan_csv)):
        made, used = (lcoe._read_long(str(d), stem) for stem in (lcoe.PROD_STEM, lcoe.USE_STEM))
        stores = set(used[used["f"].isin(codes) & (used["v"] > 1e-9)]["t"])
        made = made[made["f"].isin(codes) & ~made["t"].isin(stores)]
        kind = made["t"].map(lambda t: _source(names.get(t, t.replace("_", " "))))
        by = made.assign(kind=kind).groupby(["y", "kind"])["v"].sum()
        out[which] = {int(y): {k: float(v) for k, v in by[y].items() if v > 1e-9} for y in by.index.levels[0] if start <= y <= last}
    return out


def mix_in_words(base_csv, plan_csv, country, start, last) -> str:
    """The sources of electricity that a plan moves most, in % of all electricity: "in 2040 coal 67% -> 38%, gas 12% -> 35%"."""
    made, says = electricity(base_csv, plan_csv, country, start, last), []
    for year in sorted(y for y in made["base"] if y % 10 == 0 and y > start and y in made["plan"]):
        a, b = ({k: 100 * v / sum(by.values()) for k, v in by.items()} for by in (made["base"][year], made["plan"][year]))
        moved = sorted((k for k in {*a, *b} if abs(b.get(k, 0.0) - a.get(k, 0.0)) >= 1), key=lambda k: (-abs(b.get(k, 0.0) - a.get(k, 0.0)), k))[:3]
        if moved:
            says.append(f"in {year} " + ", ".join(f"{k.lower()} {a.get(k, 0.0):.0f}% -> {b.get(k, 0.0):.0f}%" for k in moved))
    return "; ".join(says)


def _mix(s) -> dict | None:
    made = electricity(s.base_csv, s.plan_csv, s.country(), s.start, s.last)
    years = [y for y in made["base"] if y % 10 == 0 and y in made["plan"]][-3:]
    if not years:
        return None
    pct = {w: {y: {k: 100 * v / sum(by.values()) for k, v in by.items()} for y, by in made[w].items() if by} for w in made}
    size = {}
    for by in pct.values():
        for y in years:
            for k, v in by.get(y, {}).items():
                size[k] = max(size.get(k, 0.0), v)
    keep = sorted((k for k in size if k != "Other" and size[k] >= 3), key=lambda k: -size[k])[:6]
    dirty = [k for k, _ in SOURCES]
    keep.sort(key=dirty.index)
    order = [*keep, *(["Other"] if len(size) > len(keep) else [])]

    def few(by):
        return {k: v for k, v in {**{k: by.get(k, 0.0) for k in keep}, "Other": sum(v for k, v in by.items() if k not in keep)}.items() if v > 0}
    return {"title": "What electricity is made from", "unit": "% of all electricity", "order": order,
            "groups": [[y, [["without", few(pct["base"][y])], ["with", few(pct["plan"][y])]]] for y in years]}


def _emissions(s) -> list:
    kind = s.country().co2_emission
    by = [t[t["e"] == kind].groupby("y")["v"].sum() for t in (lcoe._read_long(str(d), "AnnualTechnologyEmission") for d in (s.base_csv, s.plan_csv))]
    return [[y, round(100.0 * float(by[1][y] / by[0][y] - 1.0), 4)] for y in s.years if y in by[0].index and y in by[1].index and by[0][y]]


def _rates(s) -> list:
    """[(what, before %, after %)] of the interest rates CLEWS uses."""
    d, out = s.round / "clews_inputs", []
    grid = s.said.get("emit_interest_rate", {})
    if "clews_discount_rate" in grid:
        out.append(["Weight of later years (discount rate)", 100 * grid["clews_base_rate"], 100 * grid["clews_discount_rate"]])
    if (d / "DiscountRateIdv.csv").is_file():
        with open(d / "DiscountRateIdv.csv", encoding="utf-8") as f:
            rows = {r["TECHNOLOGY"]: r for r in csv.DictReader(f)}
        codes = set(lcoe.supply_codes(getattr(s.country(), "busbar_electricity", None)))
        feeds = lcoe._read_long(str(s.plan_csv), lcoe.PROD_STEM)
        plants = [rows[t] for t in sorted(set(feeds[feeds["f"].isin(codes)]["t"])) if t in rows]
        if plants:
            before, after = (100 * float(np.median([float(r[k]) for r in plants])) for k in ("BASE", "VALUE"))
            out.append(["What a new power plant must earn", before, after])
    return out


def _nine(s) -> list:
    """[(what the sender does, what the receiver does)] for each connection: a figure, or numbers before and after."""
    industries, said = s.names["industry_names"], s.said
    price = _figure("Price homes pay for electricity", CHANGE, [("", s.price())], suffix="%", since=s.since) if s.good is not None else None
    business, homes = _uses(s)
    ill = said.get("health", {}).get("morbidity_benefit_by_year") or {}
    who = lambda name, times: [("homes, electricity", s.sent(name, "home_electricity_musd", times)), ("homes, fuels", s.sent(name, "home_fuels_musd", times)),
                               ("businesses", s.sent(name, "firms_musd", times))]
    seen = lambda rows: [(n, p) for n, p in rows if any(abs(v) > 1e-6 for _, v in p)]
    paid, helped = seen(who("carbon_payments", 0.001)), seen(who("who_pays", -0.001))
    only = lambda rows: f"{rows[0][0]}, " if len(rows) == 1 else ""             # one line alone has no name in the figure
    return [
        (_figure("Extra cost of the plan", BN, [("", s.sent("service_costs", "sent_musd"))]), price),
        (_figure("Extra spending on plants and power lines", BN, [("", s.sent("power_build", "plants_and_lines_musd"))]),
         _figure("Size of the electricity industry", CHANGE, [("capital", s.change("K_m", s.elec, True)), ("labour", s.change("L_m", s.elec, True))], suffix="%", since=s.since)
         if s.elec is not None else None),
        (_figure("What the extra money pays for", BN, [("building", s.sent("power_capital", "plants_and_lines_musd")), ("running", s.sent("power_capital", "running_them_musd"))]),
         _figure("Income of the electricity industry that goes to capital", "% of its income", [("without", s.sent("power_capital", "capital_share_before_pct", 1)),
                 ("with", s.sent("power_capital", "capital_share_pct", 1))], suffix="%", sign=False)),
        (_figure("Interest rate savers earn", "percentage points, change from no policy", [("", s.path(100 * (np.ravel(s.r["r_p"]) - np.ravel(s.b["r_p"]))[:len(s.years)]))], 2, since=s.since),
         {"title": "Interest rates in CLEWS", "unit": "without the policy, and with it", "numbers": _rates(s)} if s.has_clews else None),
        (_figure("What industries produce", f"{CHANGE}; the three that move most", _biggest([(n, s.change("Y_m", i, True)) for i, n in enumerate(industries) if i != s.elec]), 2, "%", since=s.since),
         _figure("What businesses need from the plan", f"{CHANGE}; the three that move most", _biggest(business.items()), 2, "%")),
        (_figure("What homes buy", CHANGE, [("electricity", s.change("C_i", s.good, True)), ("everything together", s.change("C", None, True))], suffix="%", since=s.since)
         if s.good is not None else None,
         _figure("What homes need from the plan", CHANGE, _biggest(homes.items()), 1, "%")),
        (_figure("Deaths from air pollution", "people a year, change from no policy", [("", s.sent("health", "mortality_deaths_by_year", 1))], 0),
         _figure("People and their work", CHANGE, [("adults", s.path(100 * (s.adults - 1))),
                 ("work per adult", [[int(y), round(100 * v, 5)] for y, v in sorted(ill.items()) if int(y) <= s.last])], 2, "%")),
        (_figure("Carbon payments", BN, [("", s.sent("carbon_payments", "moved_musd"))]), _figure("Who pays them", only(paid) + BN, paid)),
        (_figure("Who pays the extra cost", "billion US$ a year", [("customers", s.sent("who_pays", "customers_still_pay_musd")), ("the public budget", s.sent("who_pays", "moved_musd", -0.001))]),
         _figure("What the budget takes off bills", only(helped) + "billion US$ a year", helped))]


def collect(folder) -> dict:
    """Everything the page shows, as plain data."""
    s = Saved(folder)
    main = [_figure("GDP", f"{CHANGE}, at constant prices", [("", s.gdp())], 2, "%", since=s.since)]
    if s.good is not None:
        main.append(_figure("Price homes pay for electricity", CHANGE, [("", s.price())], suffix="%", since=s.since))
    if s.has_clews:
        main += [_figure("Greenhouse gas emissions", CHANGE, [("", _emissions(s))], suffix="%"), _mix(s)]
    nine = []
    for i, ((name, way, says), (left, right), key) in enumerate(zip(NINE, _nine(s), IDS), 1):
        off = s.said.get(key, {"skipped": True, "reason": "this version of the link did not have it"})
        nine.append({"number": i, "name": name, "way": way, "says": says,
                     "off": off.get("reason", "").split(":")[0].split(" (")[0] if off.get("skipped") else None,
                     "figures": [] if off.get("skipped") else [f for f in (left, right) if f and (f.get("series") or f.get("numbers"))]})
    main = [f for f in main if f and (f.get("groups") or f.get("series"))]
    compare = [*(f for f in main if "series" in f), *(f for i in (0, 3, 6) for f in nine[i]["figures"][:1])]
    if s.good is not None:
        compare.insert(2, _figure("Electricity homes use", CHANGE, [("", s.change("C_i", s.good, True))], suffix="%", since=s.since))
    return {"name": s.scenario["name"], "main": main, "nine": nine, "adds": _adds(s), "compare": compare, "debt_rule": debt_rule(s)}


def debt_rule(s) -> str:
    """How far the later years rest on the rule that brings public debt back to its target, in words."""
    if not s.since:
        return ""
    without, scenario = s.rule
    who = ("with the scenario and without it" if without == scenario else "only with the scenario" if not without else "only without the scenario" if not scenario
           else f"from {scenario} with the scenario and from {without} without it")
    says = f"From {s.since} (shaded) the economy model changes public services every year to bring public debt back to its target, {who}."
    if "debt_rule" not in s.r or "debt_rule" not in s.b:
        return says
    year = max((y for y in s.years if y % 10 == 0 and y >= s.since), default=s.last)
    more = 100 * float(np.ravel(s.r["debt_rule"])[year - s.start] - np.ravel(s.b["debt_rule"])[year - s.start])
    if round(abs(more), 2) == 0:
        return f"{says} The scenario adds nothing to that in {year}."
    return f"{says} In {year} the scenario adds {'a cut' if more < 0 else 'a rise'} of {abs(more):.2f}% of GDP to that."


def _adds(s) -> dict | None:
    """What each connection adds to GDP and to the price of electricity, from ``each_channel.csv``."""
    path = s.folder / "each_channel" / "each_channel.csv"
    if not path.is_file():
        return None
    ours = {"cost of each use": NINE[0][0], "building plants, not buying fuel": NINE[1][0], "capital, not running costs": NINE[2][0], "who pays": NINE[8][0],
            "carbon price": NINE[7][0], "all together": "All together", "the OG reform alone": "The reform of the economy"}
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    years = [y for y in sorted({int(r["year"]) for r in rows}) if y % 10 == 0 and y > s.start] or [s.last]
    price = next((k for k in ("price homes pay for electricity, % added", "price of electricity, % added") if k in rows[0]), None)
    out = []
    for r in rows:
        if int(r["year"]) == years[-1]:
            words = [w.strip() for w in r["channel"].split(" and ")]
            out.append([" and ".join(ours.get(w, NINE[6][0] if "air" in w or "health" in w else w) for w in words),
                        float(r["GDP, % added"]), float(r.get(price) or 0.0)])
    return {"year": years[-1], "rows": out, "price": "Price homes pay for electricity" if price and "homes" in price else "Price the electricity industry charges"}


# --- the files ----------------------------------------------------------------------------------------------------

def _svg(f) -> str:
    if "groups" in f:
        return figure.shares(f["title"], f["unit"], f["groups"], f["order"])
    return figure.lines(f["title"], f["unit"], f["series"], digits=f["digits"], suffix=f["suffix"], sign=f["sign"], since=f.get("since"))


def _slug(text) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _numbers(f) -> str:
    rows = "".join(f"<tr><td>{html.escape(what)}</td><td>{a:.2f}%</td><td>\u2192</td><td>{b:.2f}%</td></tr>" for what, a, b in f["numbers"])
    return f'<div class="numbers"><b>{html.escape(f["title"])}</b><span>{html.escape(f["unit"])}</span><table>{rows}</table></div>'


def table(data) -> list:
    """Every number of the page: one row for each line of a figure, one column for each year."""
    parts = [("Main results", f) for f in data["main"]] + [(f"{c['number']} {c['name']}", f) for c in data["nine"] for f in c["figures"]]
    rows = []
    for part, f in parts:
        if "groups" in f:
            for i, which in enumerate(("without", "with")):
                rows += [(part, f["title"], f"{p}, {which}", f["unit"], {y: pair[i][1].get(p, 0.0) for y, pair in f["groups"]}) for p in f["order"]]
        elif "numbers" in f:
            rows += [(part, f["title"], f"{what}, {which}", "% a year", {"all years": v}) for what, a, b in f["numbers"] for which, v in (("without", a), ("with", b))]
        else:
            rows += [(part, f["title"], name, f["unit"], dict(map(tuple, path))) for name, path in f["series"]]
    years = sorted({y for r in rows for y in r[4]}, key=str)
    return [["Part", "Figure", "Line", "Unit", *years], *([*r[:4], *(round(r[4][y], 5) if y in r[4] else "" for y in years)] for r in rows)]


def write(folder) -> dict:
    """``results.html``, ``results.csv`` and ``figures/`` in the scenario's folder. Returns what they show."""
    folder = Path(folder)
    data, scenario = collect(folder), clews_case.read_json(folder / "scenario.json")
    from .scenarios import about, state
    (folder / "figures").mkdir(exist_ok=True)

    def draw(f, name):
        svg = _svg(f)
        (folder / "figures" / f"{name}.svg").write_text(figure.alone(svg), encoding="utf-8")
        return f'<figure>{svg}<a href="figures/{name}.svg" download title="Save this figure" aria-label="Save the figure {html.escape(f["title"])}">\u2913</a></figure>'
    main = "".join(draw(f, f"main-{_slug(f['title'])}") for f in data["main"])
    rows = "".join(
        f'<section><div><h3><i>{c["number"]}</i>{html.escape(c["name"])}</h3><p class="way">{c["way"]}</p><p>{html.escape(c["says"])}</p></div>'
        + "".join(_numbers(f) if "numbers" in f else draw(f, f"{c['number']}-{_slug(c['name'])}-{k}") for k, f in zip(("sent", "answer"), c["figures"])) + "</section>"
        for c in data["nine"] if not c["off"])
    off = "; ".join(f"{c['number']} {c['name']} ({c['off']})" for c in data["nine"] if c["off"])
    say = {"NAME": html.escape(scenario["name"]), "ABOUT": html.escape(" ".join(about(scenario))), "STATE": html.escape(state(scenario)), "MAIN": main, "NINE": rows,
           "RULE": f"<p class='soft'>{html.escape(data['debt_rule'])}</p>" if data["debt_rule"] else "",
           "OFF": f"<p class='soft'>Not used in this scenario: {html.escape(off)}.</p>" if off else "", "ADDS": _adds_html(data["adds"])}
    text = TEMPLATE.read_text(encoding="utf-8")
    for k, v in say.items():
        assert text.count(f"<!--{k}-->") >= 1, k
        text = text.replace(f"<!--{k}-->", v)
    (folder / "results.html").write_text(text, encoding="utf-8")
    with open(folder / "results.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(table(data))
    return data


def _adds_html(adds) -> str:
    if not adds:
        return ""
    def bars(k, digits):
        most = max(abs(r[k]) for r in adds["rows"]) or 1.0
        return [f'<td><span class="bar"><b style="{"right" if r[k] < 0 else "left"}:50%;width:{48 * abs(r[k]) / most:.1f}%"></b></span>{figure.number(r[k], digits, "%")}</td>' for r in adds["rows"]]
    rows = "".join(f"<tr><th>{html.escape(r[0])}</th>{a}{b}</tr>" for r, a, b in zip(adds["rows"], bars(1, 2), bars(2, 1)))
    return (f'<h2>What each connection adds, in {adds["year"]}</h2><table id="adds"><tr><th></th><td>GDP</td><td>{adds["price"]}</td></tr>{rows}</table>'
            '<p class="soft">Each line is measured on top of the ones above it. The three connections that go back to CLEWS act through the plan itself, so they have no line of their own.</p>')


def show(args) -> Path:
    """``oglink results``."""
    from . import scenarios
    folder = Path(args.scenario)
    if not (folder / scenarios.FILE).is_file():
        found = next((d for d in scenarios.gather(args.datastorage, args.out) if d.get("name") == args.scenario), None)
        folder = Path(found["results"] if found and found["results"] else Path(scenarios.named(args.scenario, args.datastorage, args.out)).parent)
    write(folder)
    page = folder.resolve() / "results.html"
    print(f"  the results: {page.as_uri()}\n  the numbers: {folder / 'results.csv'}\n  the figures: {folder / 'figures'}")
    return page


def add_command(sub):
    p = sub.add_parser("results", help="the figures and tables of one scenario", description=__doc__.split("\n")[0])
    p.add_argument("scenario", metavar="NAME", help="the scenario: its name, or its folder")
    p.add_argument("--datastorage", default=None, help="DataStorage holding the linked cases")
    p.add_argument("--out", default="./oglink_runs/scenarios", help="where simulate keeps its results")
