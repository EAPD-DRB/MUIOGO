"""Translate OG feedback into absolute, source-parameter changes for applyPatch.

The caller supplies effective caserun demand and a destination scenario which
cannot be overridden by later active layers. No case files are written here.
"""
from __future__ import annotations

import math


def _nonnegative(value, description):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{description} must be finite and nonnegative")
    return value


def build_demand_changes(rows, *, scenario, case_years, start_year, current, tol=1e-9):
    """Changes that set each final use's demand to the value the economy asks for. ``rows`` come from
    demand_by_use.csv; ``current`` is {(commodity, parameter): {year: demand}} in the caserun, and a value
    already there is left alone. Zero is refused: it can change the structure of the solver's file."""
    changes = []
    for r in rows:
        year = r["year"]
        if year < start_year or year not in case_years:
            continue
        value = _nonnegative(r["demand"], f"{r['commodity']} {year} demand")
        now = current[(r["commodity"], r["parameter"])][year]
        if value == 0:
            raise ValueError(f"{r['commodity']} {year}: refusing to set live demand to 0; this may change "
                             "datafile structure")
        if abs(value - now) > tol * max(abs(now), 1.0):
            changes.append({"group": r["parameter"], "code": r["commodity"], "year": year, "value": value,
                            "scenario": scenario})
    return changes


RATE_DIGITS = 4             # an interest rate to 0.01 of a point


def build_rate_changes(rows, *, scenario, current):
    """Changes that set the two interest rates. ``rows``: {technology code, or None for the rate that weighs the years:
    the new rate}; ``current``: the rates of the caserun now, in the same form."""
    changes = []
    for code, value in sorted(rows.items(), key=lambda kv: kv[0] or ""):
        if code not in current:
            raise ValueError(f"the interest rate of {code} cannot be set: the case has no such technology")
        if not math.isfinite(value) or not 0 < value < 1:
            raise ValueError(f"the interest rate for {code or 'the region'} is {value}; it must lie between 0 and 1")
        value = round(value, RATE_DIGITS)
        if value != round(current[code], RATE_DIGITS):
            changes.append({"group": "DiscountRateIdv", "code": code, "value": value, "scenario": scenario} if code else
                           {"group": "DiscountRate", "value": value, "scenario": scenario})
    return changes


def build_clews_patch(*, case, scenario, demand_commodity, demand_ratio_by_year,
                      base_sad_by_year, case_years, start_year, source="",
                      emissions=None, deferred=None, no_op_tol=1e-9):
    for name, value in (("case", case), ("scenario", scenario), ("demand_commodity", demand_commodity)):
        if not isinstance(value, str) or not value:
            raise ValueError(f"{name} must be a non-empty string")
    if not base_sad_by_year or all(v == 0 for v in base_sad_by_year.values()):
        raise ValueError(f"base SAD for {demand_commodity!r} is empty or all zero; check the demand commodity")

    changes = []
    for year, rho in sorted(demand_ratio_by_year.items()):
        if year < start_year or year not in case_years:
            continue
        if year not in base_sad_by_year:
            raise ValueError(f"year {year} has no base SAD value")
        rho = _nonnegative(rho, f"year {year} demand ratio")
        base = _nonnegative(base_sad_by_year[year], f"year {year} base SAD")
        value = base * rho
        if not math.isfinite(value):
            raise ValueError(f"year {year}: scaled demand is not finite")
        if abs(rho - 1.0) < no_op_tol or value == base:
            continue
        if value == 0:
            raise ValueError(f"year {year}: refusing to set live demand to 0; this may change datafile structure")
        changes.append({"group": "Demand", "code": demand_commodity, "year": year,
                        "value": value, "scenario": scenario})

    if emissions is not None:
        for year, value in sorted(emissions["value_by_year"].items()):
            if year < start_year or year not in case_years:
                continue
            value = _nonnegative(value, f"year {year} emissions penalty")
            base_values = emissions.get("base_by_year")
            if base_values is not None:
                if year not in base_values:
                    raise ValueError(f"year {year} has no base emissions penalty")
                if value == base_values[year]:
                    continue
            changes.append({"group": "EmissionsPenalty", "code": emissions["species"], "year": year,
                            "value": value, "scenario": scenario})

    return {"source": source, "case": case, "changes": changes, "deferred": deferred or []}
