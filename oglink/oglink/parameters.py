"""The linker's adjustable settings, layered the way OG-Core's parameters are.

Three layers, each changing only what it names:

1. defaults -- ``oglink/data/oglink_default_parameters.json``: every setting, with a plain description,
               its type, allowed range and default value.
2. country  -- the ``"parameters": {...}`` block of the country's entry in the countries file.
3. run      -- the run's parameters file: ``oglinkParams.json`` in the CLEWS run folder (found
               automatically, as MUIOGO keeps ``ogcParams.json`` for OG runs), or a file named with
               ``oglink run --params <file>``.

A file holds only the settings it changes; keys starting with ``_`` are comments. A list of rules
(``pm25_tech_sectors``) is not replaced: a layer's rules are tried before the ones below it. Before any model
solves, every layer is checked: unknown setting names, wrong types and out-of-range values stop the run
with a plain message. The run record lists each setting's final value and the layer that set it.

``pm25_source_shares`` is built layer by layer (see ``oglink/pm25_shares.py``): each layer changes the
sectors it names in the shares below it, unless the same layer sets ``pm25_source_shares_replace``.
"""
from __future__ import annotations

import difflib
import json
import os
from dataclasses import dataclass, field

from . import pm25_shares

DEFAULTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                             "oglink_default_parameters.json")
RUN_FILE_NAME = "oglinkParams.json"
_TYPES = {"float", "int", "bool", "str", "shares", "rules"}


def load_defaults() -> dict:
    """``{name: spec}`` from the defaults file (comment keys dropped)."""
    with open(DEFAULTS_FILE, encoding="utf-8") as f:
        raw = json.load(f)
    specs = {k: v for k, v in raw.items() if not k.startswith("_")}
    for name, spec in specs.items():
        if spec.get("type") not in _TYPES:
            raise ValueError(f"{DEFAULTS_FILE}: {name!r} has unknown type {spec.get('type')!r}")
    return specs


def read_params_file(path: str) -> dict:
    """The settings in a parameters file: a JSON object; keys starting with ``_`` are comments."""
    with open(path, encoding="utf-8-sig") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"parameters file {path!r} is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise TypeError(f"parameters file {path!r} must hold a JSON object of settings, "
                        f"got {type(data).__name__}")
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _check_value(name: str, value, spec: dict, where: str) -> None:
    kind = spec["type"]
    if value is None:
        if kind in ("str", "shares") or spec.get("nullable"):   # null = back to the default behaviour
            return
        raise ValueError(f"{name} ({where}) cannot be null")
    if kind == "rules":
        if not isinstance(value, list) or not all(
                isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) and x for x in r)
                for r in value):
            raise TypeError(f"{name} ({where}) must be a list of [pattern, sector] pairs of text, "
                            f"got {value!r}")
        return
    if kind == "bool" and not isinstance(value, bool):
        raise TypeError(f"{name} ({where}) must be true or false, got {value!r}")
    if kind == "int" and (isinstance(value, bool) or not isinstance(value, int)):
        raise TypeError(f"{name} ({where}) must be a whole number, got {value!r}")
    if kind == "float" and (isinstance(value, bool) or not isinstance(value, (int, float))):
        raise TypeError(f"{name} ({where}) must be a number, got {value!r}")
    if kind == "str" and not isinstance(value, str):
        raise TypeError(f"{name} ({where}) must be text, got {value!r}")
    if kind == "shares" and (isinstance(value, bool) or not isinstance(value, (int, float, str, dict))):
        raise TypeError(f"{name} ({where}): cannot use {value!r}. {pm25_shares.SHARES_HELP}")
    rng = spec.get("range")
    if rng and kind in ("int", "float"):
        lo, hi = rng.get("min"), rng.get("max")
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise ValueError(f"{name} ({where}) is {value}, outside the allowed {lo}..{hi}")


def check_layer(values: dict, where: str, defaults: dict | None = None) -> dict:
    """Check one layer's settings against the defaults file; return them unchanged."""
    defaults = defaults or load_defaults()
    if not isinstance(values, dict):
        raise TypeError(f"parameters ({where}) must be an object of settings, got {type(values).__name__}")
    for name, value in values.items():
        if name not in defaults:
            near = difflib.get_close_matches(name, list(defaults), n=1)
            raise ValueError(f"unknown setting {name!r} ({where})"
                             + (f"; did you mean {near[0]!r}?" if near else "")
                             + f" Settings: {sorted(defaults)}")
        _check_value(name, value, defaults[name], where)
    if "pm25_source_shares_replace" in values and values.get("pm25_source_shares") is None:
        raise ValueError(f"pm25_source_shares_replace ({where}) only applies to pm25_source_shares given "
                         "in the same place")
    return values


@dataclass
class LinkParameters:
    """The settings a run uses, each with the layer that set it."""
    values: dict
    set_by: dict
    shares: pm25_shares.SourceShares | None = None
    run_file: str | None = None
    layers: dict = field(default_factory=dict)   # what each non-default layer set, as given

    def __getitem__(self, name: str):
        if name == "pm25_source_shares":
            return self.shares
        return self.values[name]

    def changed(self) -> dict:
        """``{layer: [setting, ...]}``: what the country layer and the run layer each set."""
        return {layer: sorted(given) for layer, given in self.layers.items()}

    def record(self) -> dict:
        """A JSON-ready description for the run manifest."""
        return {
            "values": {k: v for k, v in self.values.items() if k != "pm25_source_shares"},
            "set_by": dict(self.set_by),
            "run_file": self.run_file,
            "layers": self.layers,
            "pm25_source_shares": self.shares.record() if self.shares is not None else None,
        }


def resolve(country, run_file: str | None = None) -> LinkParameters:
    """The settings for ``country``: defaults, then its countries-file ``parameters``, then
    ``run_file``. Raises on any bad setting, before anything runs."""
    defaults = load_defaults()
    name = getattr(country, "name", None)
    country_values = check_layer(dict(getattr(country, "parameters", None) or {}),
                                 f"countries entry for {name}", defaults)
    country_folder = getattr(country, "parameters_folder", None)
    run_values = {}
    if run_file:
        if not os.path.isfile(run_file):
            raise FileNotFoundError(f"parameters file {run_file!r} not found")
        run_values = check_layer(read_params_file(run_file), f"parameters file {run_file}", defaults)

    values = {k: spec.get("value") for k, spec in defaults.items()}
    set_by = dict.fromkeys(defaults, "default")
    for layer, given in (("country", country_values), ("run", run_values)):
        for k, v in given.items():
            if defaults[k]["type"] == "rules":   # a layer's rules are tried before those below it
                values[k] = [list(r) for r in v] + list(values[k] or [])
            else:
                values[k] = v
            set_by[k] = layer

    area = values["pm25_shares_area"] or name
    shares = pm25_shares.default_shares(area)
    for layer, given, where, folder in (
            ("country", country_values, f"countries entry for {name}", country_folder),
            ("run", run_values, f"parameters file {run_file}", os.path.dirname(os.path.abspath(run_file))
             if run_file else None)):
        spec = given.get("pm25_source_shares")
        if spec is not None:
            shares = pm25_shares.apply_layer(shares, spec, layer, where,
                                             replace=bool(given.get("pm25_source_shares_replace")),
                                             folder=folder)
    return LinkParameters(values=values, set_by=set_by, shares=shares,
                          run_file=os.path.abspath(run_file) if run_file else None,
                          layers={k: v for k, v in (("country", country_values), ("run", run_values)) if v})


def run_file_for(explicit: str | None, clews_run: str | None) -> str | None:
    """The run's parameters file: ``--params`` if given, else ``oglinkParams.json`` in the CLEWS run
    folder if present, else None (defaults and the country layer only)."""
    if explicit:
        return explicit
    if clews_run:
        cand = os.path.join(clews_run, RUN_FILE_NAME)
        if os.path.isfile(cand):
            return cand
    return None


def get(country, name: str):
    """One setting for ``country``: from the run's resolved settings if the run attached them (the CLI
    does), else from the defaults and the country layer."""
    params = getattr(country, "link_parameters", None)
    if params is None:
        params = resolve(country)
    return params[name]
