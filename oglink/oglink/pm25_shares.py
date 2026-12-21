"""Where each country's PM2.5 comes from: the source-share input of the health channel.

The health channel turns a change in CLEWS emissions by source into a change in the air people breathe.
For that it needs each source's share (%) of the country's population-weighted ambient PM2.5. The shares
are the linker parameter ``pm25_source_shares`` (see ``oglink/parameters.py``), built in layers:

1. default  -- the bundled McDuffie et al. (2021) table, the row ``pm25_shares_area`` names (the
               country's own name unless set).
2. country  -- the country's entry in the countries file.
3. run      -- the run's parameters file.

Each layer CHANGES the one below it. The sectors it names are set exactly; the sectors it does not name
keep their proportions to each other and are scaled so the total stays what it was. (The shares add up to
about 100%, so raising one share means the others must shrink, and lowering one means they grow.) The run
records the scale factor. A layer can instead replace everything below it, with
``pm25_source_shares_replace: true`` in the same layer, for a complete study of its own.

A layer gives the shares as:

* a single number, e.g. ``31.6`` -- the share of PM2.5 from all the sources CLEWS models, as one sector
  called ``clews_sources``. Within it, CLEWS's own emissions mix does the splitting. Its categories differ
  from any sector list, so a single number always replaces what is below.
* sector numbers, e.g. ``{"energy_coal": 7.0, "road_transport": 6.5}``. A value can also be a path
  through time, ``{"2020": 10, "2040": 20}``: linear between the years given, flat outside them.
* a CSV file with columns ``sector,share_pct`` and optionally ``year``.

When changing the McDuffie default, a group name sets several of its sectors at once, split in their
existing ratio: ``energy`` (coal + non-coal), ``industry``, ``residential`` (coal, biofuel, other),
``transport`` (road + non-road) and ``dust``. A name that is neither a sector nor a group of the layer
below is refused, which catches typos.

Shares are percentages. Small negative values are allowed, because attributing PM2.5 to a source by
switching it off can give slightly negative contributions (McDuffie's table has some). Shares must add up
to at most 100; what no sector accounts for is "not attributed", treated as unchanged by the policy.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from dataclasses import dataclass

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DEFAULT_TABLE = os.path.join(DATA, "mcduffie2021_pm25_source_shares.csv")
DEFAULT_PROVENANCE = os.path.join(DATA, "mcduffie2021_provenance.json")
SINGLE_SECTOR = "clews_sources"   # the one sector a single-number layer defines
SUM_TOLERANCE = 0.5               # percentage points above 100 allowed for rounding (McDuffie: max 100.4)
GROUPS = {                        # McDuffie sectors a group name sets together, in their existing ratio
    "energy": ("energy_coal", "energy_noncoal"),
    "industry": ("industry_coal", "industry_noncoal"),
    "residential": ("residential_coal", "residential_biofuel", "residential_other"),
    "transport": ("road_transport", "nonroad_transport"),
    "dust": ("afcid_dust", "windblown_dust"),
}

SHARES_HELP = (
    "Give pm25_source_shares as a single number (the % of PM2.5 from the sources CLEWS models), as "
    "sector numbers ({\"energy_coal\": 7.0, ...}; a value may be a path {\"2020\": 10, \"2040\": 20}), "
    "or as a CSV with columns sector,share_pct[,year]. See DATA.md.")


@dataclass(frozen=True)
class SourceShares:
    """Shares (%) of population-weighted ambient PM2.5 by source sector, and how they were built.

    ``by_year`` maps a year to ``{sector: share}``; a single entry keyed ``None`` holds for every year.
    ``steps`` records each layer that built them, in order.
    """
    by_year: dict
    steps: tuple = ()

    def __post_init__(self):
        if not self.by_year:
            raise ValueError(f"no shares given. {SHARES_HELP}")
        if len({tuple(sorted(s)) for s in self.by_year.values()}) != 1:
            raise ValueError("every year must list the same sectors")
        for year, shares in self.by_year.items():
            _check(shares, "" if year is None else f"year {year}")

    @property
    def sectors(self) -> tuple:
        return tuple(sorted(next(iter(self.by_year.values()))))

    @property
    def years(self) -> list:
        return [] if None in self.by_year else sorted(self.by_year)

    def at(self, year: int | None = None) -> dict:
        """The shares for ``year``: interpolated between given years, flat outside them."""
        if None in self.by_year:
            return dict(self.by_year[None])
        if year is None:
            raise ValueError("these shares vary by year; ask for a year")
        return {s: _interp({y: v[s] for y, v in self.by_year.items()}, year) for s in self.sectors}

    def not_attributed(self, year: int | None = None) -> float:
        """The share (%) of PM2.5 no listed sector accounts for: treated as unchanged by the policy."""
        if year is None and self.years:
            year = self.years[0]
        return max(0.0, 100.0 - sum(self.at(year).values()))

    def record(self) -> dict:
        """A JSON-ready description for the run manifest."""
        return {"steps": [dict(s) for s in self.steps],
                "years": self.years or None,
                "shares_pct": {("all_years" if y is None else str(y)): dict(v)
                               for y, v in sorted(self.by_year.items(), key=lambda kv: kv[0] or 0)}}


def _interp(path: dict, year: int) -> float:
    if None in path:
        return path[None]
    years = sorted(path)
    if year <= years[0]:
        return path[years[0]]
    if year >= years[-1]:
        return path[years[-1]]
    lo = max(y for y in years if y <= year)
    hi = min(y for y in years if y >= year)
    if lo == hi:
        return path[lo]
    return path[lo] + (path[hi] - path[lo]) * (year - lo) / (hi - lo)


def _is_number(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def _check(shares: dict, where: str) -> None:
    at = f" ({where})" if where else ""
    if not shares:
        raise ValueError(f"no sectors{at}. {SHARES_HELP}")
    for sector, value in shares.items():
        if not isinstance(sector, str) or not sector.strip():
            raise ValueError(f"sector names must be non-empty text{at}: got {sector!r}")
        if not _is_number(value):
            raise ValueError(f"share for {sector!r} must be a number{at}: got {value!r}")
        if not -100.0 <= value <= 100.0:
            raise ValueError(f"share for {sector!r} is {value}%, outside -100..100{at}")
    total = sum(shares.values())
    if total > 100.0 + SUM_TOLERANCE:
        raise ValueError(f"shares add up to {total:.1f}%, more than 100%{at}")
    if total <= 0.0:
        raise ValueError(f"shares add up to {total:.1f}%; at least one source must contribute{at}")


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def default_shares(area: str | None) -> SourceShares | None:
    """McDuffie et al. (2021) shares for ``area`` (a country, region or sub-national area in the table;
    spaces may be written as spaces), or None if the table has no row or no estimate for it."""
    if not area:
        return None
    with open(DEFAULT_TABLE, encoding="utf-8", newline="") as f:
        row = next((r for r in csv.DictReader(f) if r["name"] == area.replace(" ", "_")), None)
    if row is None:
        return None
    shares = {k[:-4]: float(v) for k, v in row.items()
              if k.endswith("_pct") and k != "energy_total_pct" and v != "-"}
    if not shares:
        return None
    with open(DEFAULT_PROVENANCE, encoding="utf-8") as f:
        prov = json.load(f)
    step = {"layer": "default", "how": "bundled table",
            "source": f"McDuffie et al. 2021 (doi:{prov['doi']}), row {row['name']!r}",
            "data_year": prov["year_of_estimates"], "path": DEFAULT_TABLE, "sha256": _sha256(DEFAULT_TABLE)}
    return SourceShares(by_year={None: shares}, steps=(step,))


def _read_csv(path: str, where: str) -> dict:
    """``{sector: {year or None: share}}`` from a shares CSV."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    cols = set(rows[0]) if rows else set()
    if not {"sector", "share_pct"} <= cols:
        raise ValueError(f"shares file {path!r} ({where}) needs columns sector,share_pct (and optionally "
                         f"year); found {sorted(cols)}")
    with_year = "year" in cols
    paths: dict = {}
    for i, r in enumerate(rows, start=2):
        try:
            year = int(r["year"]) if with_year else None
            value = float(r["share_pct"])
        except (TypeError, ValueError) as e:
            raise ValueError(f"shares file {path!r}, line {i}: {e}") from e
        sector = (r["sector"] or "").strip()
        path_s = paths.setdefault(sector, {})
        if year in path_s:
            raise ValueError(f"shares file {path!r}, line {i}: sector {sector!r} listed twice"
                             + (f" for {year}" if with_year else ""))
        path_s[year] = value
    if with_year and len({tuple(sorted(p)) for p in paths.values()}) > 1:
        raise ValueError(f"shares file {path!r}: every year must list the same sectors")
    return paths


def _paths_from_dict(spec: dict, where: str) -> dict:
    """``{sector: {year or None: share}}`` from ``{sector: number | {year: number}}``."""
    paths = {}
    for sector, value in spec.items():
        if isinstance(value, dict):
            if not value:
                raise ValueError(f"share path for {sector!r} is empty ({where})")
            path = {}
            for y, v in value.items():
                try:
                    year = int(y)
                except (TypeError, ValueError):
                    raise ValueError(f"share path for {sector!r} has a non-year key {y!r} ({where})") from None
                if not _is_number(v):
                    raise ValueError(f"share for {sector!r} in {y} must be a number ({where}): got {v!r}")
                path[year] = float(v)
            paths[sector] = path
        else:
            paths[sector] = {None: value}     # checked as a number when the shares are built
    return paths


def _years(paths: dict) -> set:
    return {y for p in paths.values() for y in p if y is not None}


def apply_layer(base: SourceShares | None, spec, layer: str, where: str, replace: bool = False,
                folder: str | None = None) -> SourceShares:
    """The shares after one layer's ``pm25_source_shares`` value ``spec`` changes (or replaces) ``base``.

    ``folder`` is where a relative CSV path is read from (the folder of the file that named it)."""
    step = {"layer": layer, "where": where}
    if isinstance(spec, str):
        text = spec.strip()
        try:
            spec = float(text)
        except ValueError:
            path = os.path.expanduser(text)
            if folder and not os.path.isabs(path):
                path = os.path.join(folder, path)
            if not os.path.isfile(path):
                raise FileNotFoundError(f"PM2.5 shares file {path!r} ({where}) not found. {SHARES_HELP}") from None
            step.update(path=os.path.abspath(path), sha256=_sha256(path))
            paths = _read_csv(path, where)
            spec = None
    else:
        paths = None
    if spec is not None and not isinstance(spec, dict):
        if not _is_number(spec):
            raise TypeError(f"pm25_source_shares ({where}): cannot use {spec!r}. {SHARES_HELP}")
        if not 0.0 < float(spec) <= 100.0:
            raise ValueError(f"pm25_source_shares ({where}) must be above 0 and at most 100, got {spec}")
        step.update(how="replaced: single number", set={SINGLE_SECTOR: float(spec)})
        return SourceShares(by_year={None: {SINGLE_SECTOR: float(spec)}},
                            steps=(*(base.steps if base else ()), step))
    if isinstance(spec, dict):
        if not spec:
            raise ValueError(f"pm25_source_shares ({where}) names no sectors. {SHARES_HELP}")
        paths = _paths_from_dict(spec, where)
        step["set"] = spec
    years = sorted(_years(paths) | set(base.years if base and not replace else [])) or [None]

    if replace or base is None:
        step["how"] = "replaced" if base is not None else "set"
        by_year = {y: {s: _interp(p, y) if y is not None else p.get(None, _first(p)) for s, p in paths.items()}
                   for y in years}
        try:
            return SourceShares(by_year=by_year, steps=(*(base.steps if base else ()), step))
        except ValueError as e:
            raise ValueError(f"pm25_source_shares ({where}): {e}") from None

    sectors = set(base.sectors)
    for name in paths:
        if name not in sectors and not (name in GROUPS and set(GROUPS[name]) <= sectors):
            groups = [g for g, members in GROUPS.items() if set(members) <= sectors]
            raise ValueError(f"pm25_source_shares ({where}): {name!r} is not a sector of the shares it "
                             f"changes. Sectors: {sorted(sectors)}" + (f"; groups: {groups}" if groups else "")
                             + ". To use your own sector list, set pm25_source_shares_replace: true.")
        if name in GROUPS and name not in sectors and set(GROUPS[name]) & set(paths):
            raise ValueError(f"pm25_source_shares ({where}): {name!r} and its own sectors "
                             f"{sorted(set(GROUPS[name]) & set(paths))} are both set; set one or the other")
    step["how"] = "changed"
    by_year, scaled = {}, {}
    for y in years:
        b = base.at(y)
        named = {}
        for name, p in paths.items():
            v = _interp(p, y) if y is not None else p[None]
            if not _is_number(v):
                raise ValueError(f"share for {name!r} must be a number ({where}): got {v!r}")
            if name in sectors:
                named[name] = float(v)
            else:                          # a group: split across its sectors in their existing ratio
                members = GROUPS[name]
                total = sum(b[m] for m in members)
                if total <= 0:
                    raise ValueError(f"pm25_source_shares ({where}): cannot split {name!r} -- its sectors "
                                     f"add up to {total}% in the shares it changes")
                named.update({m: float(v) * b[m] / total for m in members})
        before = sum(b.values())
        others = {s: v for s, v in b.items() if s not in named}
        room = before - sum(named.values())
        rest = sum(others.values())
        if others and rest > 0:
            if room < 0:
                raise ValueError(f"pm25_source_shares ({where}): the sectors you set add up to "
                                 f"{sum(named.values()):.1f}%, more than the {before:.1f}% total"
                                 + (f" in {y}" if y is not None else ""))
            k = room / rest
            others = {s: v * k for s, v in others.items()}
        else:
            k = None
        scaled[y] = k
        by_year[y] = {**others, **named}
    step["others_scaled_by"] = (scaled[None] if years == [None]
                                else {str(y): k for y, k in scaled.items()})
    try:
        return SourceShares(by_year=by_year, steps=(*base.steps, step))
    except ValueError as e:
        raise ValueError(f"pm25_source_shares ({where}): {e}") from None


def _first(path: dict):
    return path[min(path)]
