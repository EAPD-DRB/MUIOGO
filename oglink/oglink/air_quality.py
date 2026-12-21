"""How much cleaner (or dirtier) the air gets, source by source, from a CLEWS base and reform.

The change in population-weighted ambient PM2.5 is

    air change = sum over sectors ( sector's share of the air  x  % change in that sector's emissions )

* The shares come from the linker setting ``pm25_source_shares`` (McDuffie et al. 2021 by default).
* Each sector's emissions change comes from CLEWS: every technology that emits PM2.5 is assigned to a
  sector by the setting ``pm25_tech_sectors``, an ordered list of ``[pattern, sector]`` rules matched
  against the technology code without its country prefix (``POW_*`` matches ``PHL_POW_PP_COAL``; ``*``
  matches anything; the first matching rule wins). A rule's sector
  may be a McDuffie group (``energy``, ``residential``, ``transport``, ...), which moves all its sectors
  together. The target ``none`` leaves a technology out on purpose.
* The shares move over time with CLEWS's baseline (setting ``pm25_shares_follow_clews``): a sector whose
  baseline emissions double between the shares' year and 2040 has twice the contribution to the air in
  2040. Shares a user gives as a path through time are used as given.
* Sectors CLEWS does not model (dust, agriculture, ...) count as unchanged, and so do sectors CLEWS
  represents too thinly: under ``pm25_min_clews_share_pct`` of its PM2.5 (default 1%), where one small
  plant would otherwise stand in for a whole sector.

Working with percentage changes within each sector means an emission factor that is too high or too low
in CLEWS cancels out: it is the same in the base and the reform. What does not cancel is the assumption
that a sector's share of the air moves in proportion to its PM2.5 emissions (the gases that form
particles in the air, SO2 and NOx, are assumed to move with it).

Every technology that emits PM2.5 must match a rule; otherwise the run stops and lists them, so nothing
is counted (or dropped) silently.
"""
from __future__ import annotations

import fnmatch

import pandas as pd

from . import pm25_shares, signals

NONE = "none"   # the rule target that leaves a technology out on purpose


def tech_emissions(scenario_dir, species: str) -> pd.DataFrame:
    """Emissions of ``species`` by technology (rows) and year (columns), summed over modes."""
    try:
        path = signals._find(scenario_dir, "AnnualTechnologyEmissionByMode")
    except FileNotFoundError:
        path = signals._find(scenario_dir, "AnnualTechnologyEmission")
    df = signals.read_clews_long(path)
    cols = {c.lower(): c for c in df.columns}
    tcol, ycol = cols.get("t"), cols.get("y")
    ecol = next((cols[k] for k in ("e", "emission") if k in cols), None)
    if tcol is None or ycol is None or ecol is None:
        raise signals.EmissionsSpeciesAbsent(
            f"{path} needs technology (t), year (y) and species (e) columns; has {list(df.columns)}")
    sel = df[df[ecol].astype(str).str.upper() == str(species).upper()]
    if sel.empty:
        raise signals.EmissionsSpeciesAbsent(
            f"species {species!r} not in {path}; species present: "
            f"{sorted(df[ecol].dropna().astype(str).unique())}")
    vcol = df.columns[-1]
    out = sel.groupby([tcol, ycol])[vcol].sum().unstack(fill_value=0.0)
    out.columns = [int(c) for c in out.columns]
    return out


def unprefixed(tech: str) -> str:
    """The technology code without its country prefix (``PHL_POW_PP_COAL`` -> ``POW_PP_COAL``), which is
    what the rules match, so a rule anchors on the sector code (``POW_*``) and cannot catch a code that
    merely contains it further along (``PHL_FSH_PRO_LIQ`` is not ``PRO_*``)."""
    _head, sep, rest = tech.partition("_")
    return rest if sep else tech


def assign(techs, rules) -> dict:
    """``{tech: target or None}``: the first rule whose pattern matches each technology code (without its
    country prefix)."""
    out = {}
    for t in techs:
        code = unprefixed(t)
        out[t] = next((target for pattern, target in rules if fnmatch.fnmatchcase(code, pattern)), None)
    return out


def _members(target: str, sectors: set) -> tuple:
    if target in sectors:
        return (target,)
    if target in pm25_shares.GROUPS and set(pm25_shares.GROUPS[target]) <= sectors:
        return pm25_shares.GROUPS[target]
    return ()


def air_quality_change(base_dir, reform_dir, shares: pm25_shares.SourceShares, rules, *,
                       species: str = "PM2_5", years, min_clews_share_pct: float = 1.0,
                       follow_clews: bool = True, shares_year: int | None = None) -> dict:
    """The fractional change in population-weighted PM2.5 between the CLEWS base and reform: year by year
    over ``years`` (``by_year``), with its first-decade average (``air_change``) and the sector-by-sector
    detail behind that average.

    With ``follow_clews`` (and shares that do not already vary by year), the shares move over time with
    CLEWS's BASELINE emissions: each modelled sector's contribution to the air grows or shrinks with its
    own baseline emissions from ``shares_year`` (the year the shares describe; the nearest CLEWS year is
    used), while sectors CLEWS does not model, or represents too thinly, keep their contribution. The
    reform is compared with that moving baseline."""
    base = tech_emissions(base_dir, species)
    reform = tech_emissions(reform_dir, species)
    techs = base.index.union(reform.index)
    base = base.reindex(index=techs, fill_value=0.0)
    reform = reform.reindex(index=techs, fill_value=0.0)
    wanted = list(years)
    years = [y for y in wanted if y in base.columns and y in reform.columns]
    if not years:
        raise ValueError(f"no CLEWS {species} emissions in both scenarios in {wanted[0]}-{wanted[-1]} "
                         f"(from the OG start year {wanted[0]})" if wanted else "no years requested")
    decade = years[:10]                       # the headline average and the "too thin" judgment
    b = base[decade]
    emitting = [t for t in techs
                if (base.loc[t, years].abs().sum() + reform.loc[t, years].abs().sum()) > 0]
    total_base = float(b.loc[emitting].sum().sum()) or 1.0

    sectors = set(shares.sectors)
    single = sectors == {pm25_shares.SINGLE_SECTOR}
    mapping = {t: pm25_shares.SINGLE_SECTOR for t in emitting} if single else assign(emitting, rules)
    unmapped = sorted((t for t, s in mapping.items() if s is None),
                      key=lambda t: -float(b.loc[t].sum()))
    if unmapped:
        listing = ", ".join(f"{t} ({100 * float(b.loc[t].sum()) / total_base:.1f}%)" for t in unmapped[:12])
        raise ValueError(
            f"these CLEWS technologies emit {species} but match no rule in pm25_tech_sectors "
            f"({len(unmapped)}; share of base {species} in brackets): {listing}"
            f"{' ...' if len(unmapped) > 12 else ''}. Add a rule "
            "[\"<pattern>\", \"<sector>\"] for them, or [\"<pattern>\", \"none\"] to leave them out on purpose.")
    targets = {s for s in mapping.values() if s != NONE}
    bad = sorted(t for t in targets if not _members(t, sectors))
    if bad:
        raise ValueError(
            f"pm25_tech_sectors assigns technologies to {bad}, which are not sectors (or groups) of the "
            f"PM2.5 source shares in use: {sorted(sectors)}")

    # each share sector's emissions change: from the technologies assigned to it directly, else from
    # those assigned to a group it belongs to; sectors nothing is assigned to are unchanged. A target
    # CLEWS represents too thinly (below min_clews_share_pct of its base PM2.5) is unchanged too.
    clews_share = {s: 100.0 * float(b.loc[[t for t, v in mapping.items() if v == s]].sum().sum()) / total_base
                   for s in targets}
    too_thin = sorted(s for s in targets if clews_share[s] < min_clews_share_pct)
    modelled = sorted(set(targets) - set(too_thin), key=lambda t: t in sectors)   # groups first
    sec_b, sec_r = {}, {}          # each share sector's CLEWS base and reform emissions, all years
    for target in modelled:
        tts = [t for t, v in mapping.items() if v == target]
        for m in _members(target, sectors):
            sec_b[m], sec_r[m] = base.loc[tts].sum(), reform.loc[tts].sum()

    evolve = bool(follow_clews) and None in shares.by_year
    anchor = None
    if evolve:
        ref = int(shares_year) if shares_year is not None else years[0]
        anchor = min((int(y) for y in base.columns), key=lambda y: (abs(y - ref), y))
    held = sorted(s for s in sec_b if evolve and sec_b[s][anchor] <= 0)   # nothing to grow from

    by_year, share_y, contrib_y, change_y, zero_base = {}, {}, {}, {}, set()
    for y in years:
        w0 = shares.at(y)
        rest = 100.0 - sum(w0.values())               # not attributed to any listed sector: constant
        c_b, c_r = {}, {}
        for s in w0:
            growth = 1.0
            if evolve and s in sec_b and s not in held:
                growth = float(sec_b[s][y] / sec_b[s][anchor])
            ratio = 1.0
            if s in sec_b:
                if sec_b[s][y] > 0:
                    ratio = float(sec_r[s][y] / sec_b[s][y])
                elif sec_r[s][y] > 0:
                    zero_base.add(s)
            c_b[s] = w0[s] * growth
            c_r[s] = c_b[s] * ratio
        p_b = sum(c_b.values()) + rest
        p_r = sum(c_r.values()) + rest
        by_year[y] = p_r / p_b - 1.0
        share_y[y] = {s: 100.0 * v / p_b for s, v in c_b.items()}
        contrib_y[y] = {s: (c_r[s] - c_b[s]) / p_b for s in c_b}
        change_y[y] = {s: (c_r[s] / c_b[s] - 1.0) if c_b[s] else 0.0 for s in c_b}

    # sectors whose baseline contribution CLEWS moves more than threefold from the shares' year: shown
    # to the user, because a baseline trend that large may be a CLEWS calibration artifact
    large_moves = {}
    if evolve:
        for s in sorted(set(sec_b) - set(held)):
            g = [float(sec_b[s][y] / sec_b[s][anchor]) for y in decade]
            if max(g) > 3.0 or min(g) < 1.0 / 3.0:
                large_moves[s] = {"growth_first_year": g[0], "growth_last_year": g[-1]}

    n = len(decade)
    by_sector = {}
    for s in sorted(sectors):
        by_sector[s] = {
            "share_pct": sum(share_y[y][s] for y in decade) / n,
            "share_pct_first_year": share_y[decade[0]][s],
            "share_pct_last_year": share_y[decade[-1]][s],
            "emissions_change": sum(change_y[y][s] for y in decade) / n,
            "contribution": sum(contrib_y[y][s] for y in decade) / n,
            "modelled_by_clews": s in sec_b,
        }
    return {
        "air_change": sum(by_year[y] for y in decade) / n,     # first-decade average (the headline)
        "by_year": by_year,                                     # the full path, every year given
        "by_sector": by_sector,
        "years": [decade[0], decade[-1]],
        "path_years": [years[0], years[-1]],
        "shares_follow_clews": evolve,
        "shares_anchor_year": anchor,
        "shares_year": shares_year,
        "held_constant_no_anchor_emissions": held,
        "large_moves": large_moves,
        "assignment": {t: s for t, s in mapping.items()},
        "left_out": sorted(t for t, s in mapping.items() if s == NONE),
        "new_sources_ignored": sorted(zero_base),
        "too_thin_in_clews": {s: clews_share[s] for s in too_thin},
        "min_clews_share_pct": min_clews_share_pct,
        "clews_base_share_by_target": {
            s: float(b.loc[[t for t, v in mapping.items() if v == s]].sum().sum()) / total_base
            for s in sorted(set(mapping.values()))},
    }


def crf_elasticity(country) -> float | None:
    """The deaths-to-PM2.5 elasticity for ``country``: the linker setting ``pm25_crf_elasticity`` if set,
    else the country's value in ``oglink/data/pm25_health.json``, else None."""
    import json
    import os

    from .parameters import get
    value = get(country, "pm25_crf_elasticity")
    if value is not None:
        return float(value)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pm25_health.json")
    with open(path, encoding="utf-8-sig") as f:
        row = json.load(f).get("countries", {}).get(getattr(country, "name", None)) or {}
    return float(row["crf_elasticity"]) if row.get("crf_elasticity") is not None else None


def for_country(country, years=None) -> dict:
    """``air_quality_change`` for a country's CLEWS base and reform, with the run's settings, from the OG
    start year to the last year CLEWS covers, unless ``years`` is given."""
    from .parameters import get
    shares = get(country, "pm25_source_shares")
    species = getattr(country, "health_emission", None) or "PM2_5"
    if shares is None:
        for d in (country.scenario.base_dir, country.scenario.reform_dir):
            tech_emissions(d, species)        # a missing or corrupt file says so first, before this skip
        raise LookupError(f"no PM2.5 source shares for {getattr(country, 'name', '?')}: set "
                          "pm25_shares_area or pm25_source_shares")
    start = country.scenario.og_start_year
    return air_quality_change(
        country.scenario.base_dir, country.scenario.reform_dir, shares, get(country, "pm25_tech_sectors"),
        species=species, years=list(years) if years is not None else list(range(start, start + 101)),
        min_clews_share_pct=float(get(country, "pm25_min_clews_share_pct")),
        follow_clews=bool(get(country, "pm25_shares_follow_clews")),
        shares_year=_shares_year(country, shares))


def _shares_year(country, shares):
    """The year the shares describe: the setting, else the bundled table's year if the shares came from
    it (McDuffie: 2017), else None (the first year of the window is used)."""
    from .parameters import get
    value = get(country, "pm25_shares_year")
    if value is not None:
        return int(value)
    return next((s.get("data_year") for s in shares.steps if s.get("layer") == "default"), None)


def lagged_path(burden_by_year: dict, start_year: int, n_periods: int, phase_in: int) -> list:
    """The health effect in each OG model year (0 = ``start_year``), from the yearly burden change.

    A change in exposure takes effect gradually: each year's change builds up linearly over ``phase_in``
    years (none in its first year, all of it from its ``phase_in``-th year on), the build-up the channel
    has always used. For a one-time step this is exactly the old ramp. After the last CLEWS year the
    last value is held."""
    years = sorted(y for y in burden_by_year if y >= start_year)
    if not years:
        return [0.0] * n_periods
    x = []
    for t in range(n_periods):
        y = start_year + t
        x.append(float(burden_by_year[y]) if y in burden_by_year else
                 float(burden_by_year[years[-1]]) if y > years[-1] else 0.0)
    n = max(int(phase_in), 1)
    g = [k / (n - 1) if n > 1 else 1.0 for k in range(n)]          # the build-up after a step
    w = [g[0]] + [g[k] - g[k - 1] for k in range(1, n)]            # its yearly increments
    out = []
    for t in range(n_periods):
        out.append(sum(w[k] * x[t - k] for k in range(n) if t - k >= 0))
    return out
