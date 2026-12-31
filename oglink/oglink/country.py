"""Country configuration -- the one place country-specific assumptions live, so the
channels and framework stay country-agnostic. PHL is the worked instance.
"""
from __future__ import annotations

import csv
import glob
import json
import os
from dataclasses import dataclass, field, replace

from .contract import ScenarioPair, UnitMap


@dataclass
class CountryConfig:
    name: str
    un_code: str
    og_repo: str                            # OG-model registry/repo key (e.g. "og-phl"); how the link
                                            # finds this country's installed OG model. The UN code is the
                                            # OG package's own (ogphl.UN_COUNTRY_CODE), not used for lookup.
    gdp_musd: float                         # GDP in the OG start year, million USD: it says what one unit of
                                            # OG money is worth, so CLEWS dollars can be sent across
    # NB: the energy-port concordance is NOT a country-config literal -- it is discovered per run in the
    # OG env from the country package's real PROD_DICT/CONS_DICT and exported via baseline_meta.json
    # (see og_runner._discover_concordance / framework._load_concordance), so it tracks the calibration
    # the baseline actually solved at rather than a hand-set assumption.
    units: UnitMap
    scenario: ScenarioPair
    # Prefix identifying ALL power-sector technology codes in the CLEWS export (e.g. "PHL_POW").
    # REQUIRED for the investment / capital-intensity channels: None (unset) fails loudly at first use
    # rather than silently matching zero technologies and reporting a zero capex delta as an economics fact.
    power_prefix: str | None = None
    public_power_markers: tuple = ("_TD",)  # techs treated as public infrastructure (T&D)
    # the CLEWS commodity code whose OSeMOSYS commodity-balance marginal (shadow price) is the household
    # electricity price (drives the energy_price channel's 'marginal' source). None -> the marginal's
    # generic 'ELC*' default, which is wrong for country-prefixed fuels (PHL uses PHL_*_ELE), so set it.
    electricity_fuel: str | None = None
    # Final-demand carrier receiving the OG activity ratio through writeback.
    # This can differ from electricity_fuel, which identifies the price-facing fuel.
    demand_commodity: str | None = None
    # Which OG industry stands behind each CLEWS final use: {start of the commodity code: an industry name,
    # a list of them, 'electricity in homes', 'whole economy', or 'not moved by the economy'}. The longest matching start wins; a use
    # with no match falls on the whole economy, with a note. Industry names are the OG model's own
    # (`python -m oglink models calibrations` lists them). See oglink/connections.py.
    use_map: dict = field(default_factory=dict)
    # Which OG industry does the work of CLEWS suppliers other than power plants: {start of the supplier code: an
    # industry name or a list}. Name the suppliers at home (a coal mine); the others count as bought abroad.
    supplier_map: dict = field(default_factory=dict)
    # Fuel that homes burn themselves (cooking, their own cars): {start of the final use's code: the OG good that people
    # buy it as, or a list}. A carbon price then falls on that good. Uses not named here follow ``use_map``.
    home_fuels: dict = field(default_factory=dict)
    # Suppliers (starts of their codes) whose cost in CLEWS is a number that steers the solution and not
    # money anyone pays, such as a reward for keeping forest. The link counts them as free.
    not_money: tuple = ()
    # the BUSBAR electricity commodity code -- generation output, pre-T&D (e.g. PHL uses "PHL_POW_ELE").
    # Distinct from electricity_fuel (the household/retail code): this is the LCOE denominator and the
    # commodity whose producers ARE the generation fleet. Drives the energy_price channel's 'lcoe' source
    # (the workbook-less levelized price). None -> the 'lcoe' source is unavailable for the country.
    # A model with several grids lists them all, e.g. one code per island; the link checks that the list
    # covers what homes use (lcoe.supply_problem) and stops when it does not.
    busbar_electricity: str | tuple | None = None
    # the OSeMOSYS region code of the CLEWS case -- addressed by every OG->CLEWS write-back artifact
    # (EmissionsPenalty / DiscountRate / demand scaling), which MUIOGO merges back into the case's
    # inputs. "RE1" is MUIOGO's single-region convention; a differently-named or multi-region case must
    # set it or the merged artifacts would target a nonexistent region.
    clews_region: str = "RE1"
    co2_emission: str = "CO2e"        # carbon-policy / climate species (carbon channel + emissions chart)
    health_emission: str = "PM2_5"    # the ambient pollutant the GBD health burden is attributed to; the
                                      # health channel scales its PM2.5 dose-response by THIS species'
                                      # reform/base emission ratio -- NOT CO2e (climate != air-pollution health)
    mindist_tpi: float = 1e-5
    # GBD ambient-PM2.5 burden export (Deaths + YLDs by age/cause). Feeds the health channel's real
    # mortality h(s) + excess_deaths and morbidity g(s) + YLD-rate magnitude. None -> placeholders.
    gbd_burden_csv: str | None = None
    gbd_year: int = 2023
    # The linker settings this country changes from oglink/data/oglink_default_parameters.json, e.g.
    # {"pm25_source_shares": {"energy": 12.0}}: only what differs (see oglink/parameters.py). A countries
    # file gives them as the entry's "parameters" block; a relative file path in it is read from that
    # file's folder (parameters_folder, set when the file is loaded).
    parameters: dict = field(default_factory=dict)
    parameters_folder: str | None = None
    # The run's resolved settings (defaults + this country + the run's parameters file), attached by the
    # CLI before any solve so every channel reads the same values. Not a countries-file key.
    link_parameters: object = field(default=None, repr=False, compare=False)

    def is_power(self, tech: str) -> bool:
        if not self.power_prefix:
            raise ValueError(
                f"CountryConfig({self.name!r}).power_prefix is unset -- the link cannot identify this "
                "country's power-sector technologies in the CLEWS export. Set power_prefix to the "
                "technology-code prefix your CLEWS model uses (e.g. 'PHL_POW').")
        return tech.startswith(self.power_prefix)

    def is_public(self, tech: str) -> bool:
        return self.is_power(tech) and any(m in tech for m in self.public_power_markers)


# --- CLEWS scenario location: from the user's MUIOGO installation, NOT a hardcoded machine path ------
# Each scenario side ('base'/'reform') resolves by first match:
#   1. an explicit dir -- $OGLINK_CLEWS_BASE / $OGLINK_CLEWS_REFORM (or CLI --clews-base/--clews-reform)
#   2. the MUIOGO install -- <MUIOGO>/WebAPP/DataStorage/<case>/res/<run>/csv, where
#        MUIOGO = $OGLINK_MUIOGO_HOME, else the MUIOGO checkout that contains this package,
#        case   = $OGLINK_CLEWS_CASE,  run = $OGLINK_CLEWS_BASE_RUN / $OGLINK_CLEWS_REFORM_RUN
#   3. "" -- unresolved; the CLEWS-reading channels then fail with CLEWS_SCENARIO_HELP. No machine default.
CLEWS_SCENARIO_HELP = (
    "CLEWS scenario directory is unset. Point the link at your MUIOGO installation: set "
    "$OGLINK_MUIOGO_HOME (if this package is not inside it), $OGLINK_CLEWS_CASE, and "
    "$OGLINK_CLEWS_BASE_RUN/$OGLINK_CLEWS_REFORM_RUN; or give explicit dirs via "
    "$OGLINK_CLEWS_BASE/$OGLINK_CLEWS_REFORM, or `python -m oglink run ... --clews-base <dir> --clews-reform <dir>`.")


def _muiogo_home():
    """The MUIOGO checkout: $OGLINK_MUIOGO_HOME, else the checkout that contains this package."""
    from .registry import _muiogo_home as _home
    return _home()


def clews_scenario_dir(which):
    """The CLEWS scenario dir for ``which`` in {'base','reform'}, resolved from config / the MUIOGO
    install (see the note above); '' if unresolved. Reads MUIOGO's WebAPP/DataStorage/<case>/res/<run>/csv
    layout, so the link uses whatever is installed there rather than a baked-in path."""
    w = which.upper()
    direct = os.environ.get(f"OGLINK_CLEWS_{w}")
    if direct:
        return direct
    home, case = _muiogo_home(), os.environ.get("OGLINK_CLEWS_CASE")
    run = os.environ.get(f"OGLINK_CLEWS_{w}_RUN")
    if home and case and run:
        return os.path.join(home, "WebAPP", "DataStorage", case, "res", run, "csv")
    return ""


def _resolve_gbd_csv(location_name: str, year: int):
    """Find a packaged GBD export containing the requested country and year."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    hits = sorted(glob.glob(os.path.join(root, "IHME-GBD_2023_DATA", "*.csv")))
    for path in hits:
        if "citation" in os.path.basename(path).lower():
            continue
        with open(path, encoding="utf-8-sig", newline="") as f:
            # A matching deaths-rate record identifies the country's mortality
            # input. Other risks, sexes or population groups must not select a file.
            if any(row.get("location_name") == location_name
                   and row.get("year") == str(year)
                   and row.get("sex_name") == "Both"
                   and row.get("population_group_name") == "All Population"
                   and row.get("rei_name") == "Ambient particulate matter pollution"
                   and row.get("measure_name") == "Deaths"
                   and row.get("metric_name") == "Rate"
                   and row.get("cause_name") == "All causes"
                   for row in csv.DictReader(f)):
                return path
    return None


PHL = CountryConfig(
    name="Philippines",
    un_code="608",
    og_repo="og-phl",
    power_prefix="PHL_POW",           # all PHL power-sector technology codes in the CLEWS export
    electricity_fuel="PHL_HOU_ELE",   # household electricity commodity (its marginal = the price route A faces)
    demand_commodity="PHL_HOU_ELEF",
    # what the power plants feed (pre-T&D), one per island grid since CLEWs-PHL vIS1; older versions
    # have the single code PHL_POW_ELE
    busbar_electricity=("PHL_POW_ELE_LUZ", "PHL_POW_ELE_VIS", "PHL_POW_ELE_MIN"),
    # nominal GDP of the OG start year: PSA 2025, 28,009.9 billion pesos at 57.505 pesos per dollar (the
    # figures OG-PHL's calibration uses)
    gdp_musd=487_087.0,
    use_map={
        "PHL_HOU_ELEF": "electricity in homes",
        "PHL_POW_ELE_OFFGRID_FINAL": "electricity in homes",
        # cooking fuel and stoves, private cars and motorcycles: fuel and equipment that homes buy
        "PHL_HOU_COOK": "Other manufacturing and mining",
        "PHL_TRA_PKMC": "Other manufacturing and mining",
        "PHL_TRA_PKM23": "Other manufacturing and mining",
        "PHL_TRA": "Trade, transport and hotels",
        "PHL_INDU": ["Electronics and machinery", "Other manufacturing and mining", "Construction"],
        "PHL_SER": ["Trade, transport and hotels", "Business services", "Other services"],
        "PHL_PUB_WAT": "Other services",
        "PHL_AGR": "Agriculture",
        "PHL_FSH": "Agriculture",
        "CRP": "Agriculture",
        # land for homes and towns follows the population. A rule in CLEWS (PHL_DYNAMIC_BUILT_LAND) repeats the number, so another
        # demand would contradict it
        "PHL_BUILT_SITE": "not moved by the economy",
    },
    supplier_map={"PHL_PRO_EXTR": "Other manufacturing and mining"},     # the country's own coal, gas and oil
    home_fuels={"PHL_HOU_COOK": "Fuels", "PHL_TRA_PKMC": "Fuels", "PHL_TRA_PKM23": "Fuels"},
    units=UnitMap(clews_money_unit="MUSD", clews_energy_unit="PJ", base_year=2020,
                  notes="CLEWS monetary outputs are model MUSD; convert vs baseline ratios where possible"),
    scenario=ScenarioPair(
        name="PEP_vs_Base",
        base_dir=clews_scenario_dir("base"),       # from the MUIOGO install / config, not hardcoded
        reform_dir=clews_scenario_dir("reform"),
        years=tuple(range(2020, 2054)),
        # OG-PHL's calibration start year. Moved 2026 -> 2025 by the remittances/fiscal
        # recalibration (OG-PHL PR #85): the start year is the most recent year the
        # calibration observes, and its anchors (initial debt, remittance share, sovereign
        # rate) are 2025 observations. Every CLEWS signal is aligned to this year, and
        # og_runner warns on mismatch with the loaded model's own start_year.
        og_start_year=2025,
    ),
    gbd_burden_csv=_resolve_gbd_csv("Philippines", 2023),  # IHME-GBD_2023_DATA/*.csv if present, else None (health skips)
)


# --- declarative country onboarding: define YOUR country as data, not a source edit -------------------
# A countries JSON file holds one entry per country/case (see oglink_countries.example.json at the repo
# root). Resolution order mirrors the OG-model registry: explicit file arg > $OGLINK_COUNTRIES >
# ./oglink_countries.json (cwd). Code-defined instances in this module (PHL, the worked example) are
# always available; JSON entries ADD to them (and may shadow by key).

COUNTRY_CONFIG_HELP = (
    "Define your country in a countries JSON file (see oglink_countries.example.json): pass "
    "--countries <file>, set $OGLINK_COUNTRIES, or place oglink_countries.json in the working "
    "directory. Select it with --country <name|un-code|og-repo> or $OGLINK_COUNTRY.")

_REQUIRED_COUNTRY_KEYS = ("name", "un_code", "og_repo", "gdp_musd", "og_start_year", "power_prefix")


def config_from_dict(d: dict) -> CountryConfig:
    """Build a CountryConfig from one countries-JSON entry. Required keys: name, un_code, og_repo,
    gdp_musd, og_start_year, power_prefix (the silent-zero trap fields are deliberately NOT defaultable
    from JSON). Scenario dirs default to the MUIOGO-install resolution (env vars / --clews-* flags),
    exactly like the packaged PHL; explicit base_dir/reform_dir entries override. gbd_burden_csv defaults
    to the repo's shared data resolved by country name."""
    d = dict(d)
    missing = [k for k in _REQUIRED_COUNTRY_KEYS if d.get(k) in (None, "")]
    if missing:
        raise ValueError(f"country entry {d.get('name') or d.get('og_repo') or '?'!r} is missing "
                         f"required key(s) {missing}; required: {list(_REQUIRED_COUNTRY_KEYS)}. "
                         f"{COUNTRY_CONFIG_HELP}")
    units_d = d.pop("units", {}) or {}
    _unit_keys = {"clews_money_unit", "clews_energy_unit", "base_year", "deflator", "notes"}
    if set(units_d) - _unit_keys:   # a typo'd nested key must not be silently dropped
        raise ValueError(f"country entry {d.get('name')!r}: unknown units key(s) "
                         f"{sorted(set(units_d) - _unit_keys)}; valid: {sorted(_unit_keys)}")
    units = UnitMap(clews_money_unit=units_d.get("clews_money_unit", "MUSD"),
                    clews_energy_unit=units_d.get("clews_energy_unit", "PJ"),
                    base_year=int(units_d.get("base_year", 2020)),
                    deflator=float(units_d.get("deflator", 1.0)),
                    notes=units_d.get("notes", ""))
    scen_d = d.pop("scenario", {}) or {}
    _choices = {"budget_pays", "incentives", "budget_money", "carbon_money"}
    _scen_keys = {"name", "base_dir", "reform_dir", "years", *_choices}
    if set(scen_d) - _scen_keys:
        raise ValueError(f"country entry {d.get('name')!r}: unknown scenario key(s) "
                         f"{sorted(set(scen_d) - _scen_keys)}; valid: {sorted(_scen_keys)} "
                         "(og_start_year is a TOP-LEVEL key)")
    y = scen_d.get("years")     # optional [first, last] (informational; not consumed by the channels)
    scenario = ScenarioPair(
        name=scen_d.get("name", f"{d['name']} reform_vs_base"),
        base_dir=scen_d.get("base_dir") or clews_scenario_dir("base"),
        reform_dir=scen_d.get("reform_dir") or clews_scenario_dir("reform"),
        years=tuple(range(int(y[0]), int(y[1]) + 1)) if y else (),
        og_start_year=int(d.pop("og_start_year")),
        **{k: tuple(v) if k == "incentives" else v for k, v in scen_d.items() if k in _choices and v})
    name = d["name"]
    known = {f for f in CountryConfig.__dataclass_fields__}
    unknown = [k for k in d if k not in known]
    if unknown:
        raise ValueError(f"country entry {name!r} has unknown key(s) {unknown}; "
                         f"valid fields: {sorted(known - {'units', 'scenario'})}")
    for internal in ("link_parameters", "parameters_folder"):   # set by the linker, not by a user
        if internal in d:
            raise ValueError(f"country entry {name!r}: {internal!r} is set by the linker, not in a "
                             "countries file")
    if "parameters" in d:
        from .parameters import check_layer
        try:
            check_layer(d["parameters"] or {}, f"countries entry for {name}")
        except (TypeError, ValueError) as e:
            raise ValueError(str(e)) from e
        d["parameters"] = dict(d["parameters"] or {})
    if "public_power_markers" in d:
        d["public_power_markers"] = tuple(d["public_power_markers"])
    if "not_money" in d:
        if isinstance(d["not_money"], str) or not all(isinstance(x, str) and x for x in d["not_money"]):
            raise ValueError(f"country entry {name!r}: not_money must be a list of the starts of supplier codes")
        d["not_money"] = tuple(d["not_money"])
    if isinstance(d.get("busbar_electricity"), list):
        d["busbar_electricity"] = tuple(d["busbar_electricity"])
    for k, what in (("use_map", "industry"), ("supplier_map", "industry"), ("home_fuels", "good")):
        if not isinstance(d.get(k, {}), dict):
            raise ValueError(f"country entry {name!r}: {k} must be an object: "  # noqa: TRY004 -- a wrong file, not a wrong call
                             f"{{start of a CLEWS code: OG {what} name, or a list of names}}")
    if "gbd_burden_csv" not in d:
        d["gbd_burden_csv"] = _resolve_gbd_csv(name, int(d.get("gbd_year", 2023)))
    d["gdp_musd"] = float(d["gdp_musd"])
    return CountryConfig(units=units, scenario=scenario, **d)


def _countries_file(config_file=None):
    """The countries JSON to load: explicit arg > $OGLINK_COUNTRIES > ./oglink_countries.json; None
    when nothing resolves (code-defined countries are still available). Returns ``(path, explicit)``.
    A file the user NAMED (arg or env var) that does not exist raises -- a typo'd path must not silently
    fall through to a different file; only the implicit cwd default may be absent."""
    for cand, src in ((config_file, "--countries"), (os.environ.get("OGLINK_COUNTRIES"), "$OGLINK_COUNTRIES")):
        if cand:
            cand = os.path.expanduser(cand)
            if not os.path.isfile(cand):
                raise FileNotFoundError(f"countries file {cand!r} (from {src}) not found")
            return cand, True
    cwd_default = os.path.join(os.getcwd(), "oglink_countries.json")
    return (cwd_default, False) if os.path.isfile(cwd_default) else (None, False)


def _like(entry: dict, reg: dict) -> dict:
    """An entry that starts from a country the link knows: ``{"like": "og-phl", ...only what differs...}``. Lists
    and values replace the known country's; ``use_map`` and the other tables add to them, code by code."""
    known = reg.get(str(entry["like"]).lower())
    if known is None:
        raise ValueError(f"entry is like {entry['like']!r}, which the link does not know")
    skip = {"units", "scenario", "link_parameters", "parameters_folder"}
    full = {k: getattr(known, k) for k in CountryConfig.__dataclass_fields__ if k not in skip}
    full["units"] = {k: getattr(known.units, k) for k in ("clews_money_unit", "clews_energy_unit", "base_year",
                                                          "deflator", "notes")}
    full["scenario"] = {"name": known.scenario.name, "base_dir": known.scenario.base_dir,
                        "reform_dir": known.scenario.reform_dir}
    if known.scenario.years:
        full["scenario"]["years"] = [known.scenario.years[0], known.scenario.years[-1]]
    full["og_start_year"] = known.scenario.og_start_year
    for k, v in entry.items():
        if k != "like":
            full[k] = {**full[k], **v} if isinstance(v, dict) and isinstance(full.get(k), dict) else v
    return full


def country_registry(config_file=None) -> dict:
    """Every available CountryConfig, keyed (lowercased) by module attribute, .name, .un_code and
    .og_repo -- so 'phl'/'Philippines'/'608'/'og-phl' all resolve to the same instance. Code-defined
    instances in this module first, then countries-JSON entries (which may shadow).

    Error posture: a file the user NAMED (--countries / $OGLINK_COUNTRIES) fails HARD on any bad
    entry; the implicit ./oglink_countries.json cwd fallback fails SOFT (loud [guardrail] print, bad
    entry skipped) -- a half-drafted or foreign file in the working directory must not take down the
    code-defined countries (e.g. the packaged PHL default)."""
    reg = {}
    def _add(keys, obj):
        for k in keys:
            if k:
                reg[str(k).lower()] = obj
    for attr, obj in list(globals().items()):
        if isinstance(obj, CountryConfig):
            _add((attr, obj.name, obj.un_code, obj.og_repo), obj)
    path, explicit = _countries_file(config_file)
    if path:
        def _bad(msg, cause=None):
            if explicit:
                raise ValueError(msg) from cause
            print(f"[guardrail] {msg} -- skipped")
        try:
            with open(path, encoding="utf-8-sig") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            _bad(f"countries file {path!r} is not valid JSON: {e}", e)
            return reg
        if isinstance(data, dict):
            entries = data.get("countries")
            if entries is None:
                _bad(f"countries file {path!r} has no 'countries' list (expected "
                     "{'countries': [...]} or a bare list of entries)")
                entries = []
        else:
            entries = data
        for entry in entries if isinstance(entries, list) else []:
            try:
                if not isinstance(entry, dict):
                    raise ValueError(f"entry {entry!r} is not an object")  # noqa: TRY004 -- funneled into the ValueError handler below
                obj = config_from_dict(_like(entry, reg) if "like" in entry else entry)
                obj.parameters_folder = os.path.dirname(os.path.abspath(path))  # relative files in it
            except ValueError as e:
                _bad(f"countries file {path!r}: {e}", e)
                continue
            # Shadowing: re-point EVERY key that resolves to a config this entry identifies with, so a
            # user's own 'Philippines' entry also captures the module-attribute key 'phl' (the CLI's
            # default selector) -- shadowing by name/code/og-repo must be total, not partial.
            ident = {str(k).lower() for k in (obj.name, obj.un_code, obj.og_repo)}
            for k, v in list(reg.items()):
                if {str(v.name).lower(), str(v.un_code).lower(), str(v.og_repo).lower()} & ident:
                    reg[k] = obj
            _add((obj.name, obj.un_code, obj.og_repo), obj)
        if not isinstance(entries, list):
            _bad(f"countries file {path!r}: 'countries' must be a LIST of entries, got "
                 f"{type(entries).__name__}")
    return reg


def as_entry(country) -> dict:
    """The country as an entry of a countries file that gives the same country again. Who pays is part of a scenario, and the
    CLEWS folders are part of a run, so neither is in it."""
    skip = {"units", "scenario", "link_parameters", "parameters_folder"}
    d = {k: getattr(country, k) for k in CountryConfig.__dataclass_fields__ if k not in skip}
    d["units"] = {k: getattr(country.units, k) for k in ("clews_money_unit", "clews_energy_unit", "base_year", "deflator", "notes")}
    d["og_start_year"] = int(country.scenario.og_start_year)
    if d["gbd_burden_csv"] == _resolve_gbd_csv(country.name, country.gbd_year):
        del d["gbd_burden_csv"]                         # the link finds its own data file again, on any computer
    shares = d["parameters"].get("pm25_source_shares")
    if isinstance(shares, str) and country.parameters_folder:
        d["parameters"] = {**d["parameters"], "pm25_source_shares": os.path.abspath(os.path.join(country.parameters_folder, shares))}
    return json.loads(json.dumps({k: v for k, v in d.items() if v is not None}))


def with_choices(country, choices) -> CountryConfig:
    """The country with a scenario file's money choices (scenario.py) in place of those of its countries entry."""
    none = {"budget_pays": {}, "incentives": (), "budget_money": None, "carbon_money": None}
    return replace(country, scenario=replace(country.scenario, **{**none, **choices}))


def resolve_country(selector, config_file=None) -> CountryConfig:
    """The CountryConfig for ``selector`` (name / UN code / og-repo key, case-insensitive)."""
    reg = country_registry(config_file)
    obj = reg.get(str(selector).lower())
    if obj is None:
        avail = sorted({c.name for c in reg.values()})
        raise SystemExit(f"unknown country {selector!r}; available: {avail}. {COUNTRY_CONFIG_HELP}")
    return obj
