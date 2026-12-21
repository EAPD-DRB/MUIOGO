"""The linker's settings: defaults, the country layer, the run's parameters file, and their checks."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from oglink import country as country_mod
from oglink import parameters

ENTRY = dict(name="Philippines", un_code="608", og_repo="og-phl", gdp_musd=461_600.0,
             og_start_year=2025, power_prefix="PHL_POW")


def _country(**extra):
    return country_mod.config_from_dict({**ENTRY, **extra})


def _params_file(tmp_path, data, name="oglinkParams.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_defaults_file_is_well_formed():
    specs = parameters.load_defaults()
    assert {"pm25_source_shares", "pm25_source_shares_replace", "pm25_shares_area",
            "health_phase_in_periods"} <= set(specs)
    for name, spec in specs.items():
        assert spec["title"] and spec["description"], name
        parameters._check_value(name, spec["value"], spec, "defaults")   # each default passes its own check


def test_defaults_only():
    p = parameters.resolve(_country())
    assert p["health_phase_in_periods"] == 5
    assert p["pm25_source_shares"].at()["energy_coal"] == 5.8
    assert p.changed() == {} and set(p.set_by.values()) == {"default"}


def test_country_then_run_each_change_only_what_they_name(tmp_path):
    c = _country(parameters={"health_phase_in_periods": 8, "pm25_source_shares": {"energy": 12.0}})
    run = _params_file(tmp_path, {"_note": "comments are ignored", "pm25_source_shares": {"road_transport": 7.0}})
    p = parameters.resolve(c, run_file=run)
    assert p["health_phase_in_periods"] == 8 and p.set_by["health_phase_in_periods"] == "country"
    assert p.set_by["pm25_source_shares"] == "run"
    assert [s["layer"] for s in p.shares.steps] == ["default", "country", "run"]
    assert p.changed() == {"country": ["health_phase_in_periods", "pm25_source_shares"],
                           "run": ["pm25_source_shares"]}
    rec = json.loads(json.dumps(p.record()))
    assert rec["run_file"].endswith("oglinkParams.json") and rec["layers"]["country"]


def test_run_layer_can_replace_the_shares(tmp_path):
    run = _params_file(tmp_path, {"pm25_source_shares": {"power": 10.0, "cooking": 25.0},
                                  "pm25_source_shares_replace": True})
    p = parameters.resolve(_country(), run_file=run)
    assert p.shares.at() == {"power": 10.0, "cooking": 25.0}


def test_shares_area_picks_another_row():
    p = parameters.resolve(_country(parameters={"pm25_shares_area": "Manila"}))
    assert "'Manila'" in p.shares.steps[0]["source"]


def test_relative_csv_in_a_run_file_is_read_from_its_folder(tmp_path, monkeypatch):
    (tmp_path / "local.csv").write_text("sector,share_pct\nenergy_coal,7\n", encoding="utf-8")
    run = _params_file(tmp_path, {"pm25_source_shares": "local.csv"})
    monkeypatch.chdir("/")
    assert parameters.resolve(_country(), run_file=run).shares.at()["energy_coal"] == 7.0


def test_relative_csv_in_a_countries_file_is_read_from_its_folder(tmp_path, monkeypatch):
    sub = tmp_path / "cfg"
    sub.mkdir()
    (sub / "local.csv").write_text("sector,share_pct\nenergy_coal,11\n", encoding="utf-8")
    cfile = sub / "countries.json"
    cfile.write_text(json.dumps({"countries": [{**ENTRY, "name": "Philippines",
                                                "parameters": {"pm25_source_shares": "local.csv"}}]}))
    monkeypatch.chdir(tmp_path)
    c = country_mod.resolve_country("Philippines", config_file=str(cfile))
    assert parameters.resolve(c).shares.at()["energy_coal"] == 11.0


def test_run_file_is_found_in_the_clews_run_folder(tmp_path):
    assert parameters.run_file_for(None, str(tmp_path)) is None
    path = _params_file(tmp_path, {})
    assert parameters.run_file_for(None, str(tmp_path)) == path
    assert parameters.run_file_for("/explicit.json", str(tmp_path)) == "/explicit.json"


# --- checks ------------------------------------------------------------------------------------


@pytest.mark.parametrize("values, error, match", [
    ({"health_phase_in_period": 5}, ValueError, "did you mean 'health_phase_in_periods'"),
    ({"health_phase_in_periods": 0}, ValueError, "outside the allowed"),
    ({"health_phase_in_periods": 5.5}, TypeError, "whole number"),
    ({"health_phase_in_periods": True}, TypeError, "whole number"),
    ({"health_phase_in_periods": None}, ValueError, "cannot be null"),
    ({"pm25_source_shares_replace": "yes", "pm25_source_shares": 10}, TypeError, "true or false"),
    ({"pm25_source_shares_replace": True}, ValueError, "same place"),
    ({"pm25_shares_area": 5}, TypeError, "must be text"),
    ({"pm25_source_shares": [1, 2]}, TypeError, "cannot use"),
])
def test_bad_settings_are_refused(values, error, match):
    with pytest.raises(error, match=match):
        parameters.check_layer(values, "test")


def test_bad_country_parameters_fail_when_the_countries_file_is_read():
    with pytest.raises(ValueError, match="unknown setting"):
        _country(parameters={"no_such_setting": 1})


def test_linker_internal_fields_are_not_countries_file_keys():
    with pytest.raises(ValueError, match="set by the linker"):
        _country(link_parameters={})


@pytest.mark.parametrize("content, error, match", [
    ("[1, 2]", TypeError, "JSON object"),
    ("{not json", ValueError, "not valid JSON"),
])
def test_bad_run_files_are_refused(tmp_path, content, error, match):
    path = tmp_path / "oglinkParams.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(error, match=match):
        parameters.resolve(_country(), run_file=str(path))


def test_missing_run_file_is_refused():
    with pytest.raises(FileNotFoundError):
        parameters.resolve(_country(), run_file="/no/such/oglinkParams.json")


def test_a_bad_shares_change_is_refused_at_resolve(tmp_path):
    run = _params_file(tmp_path, {"pm25_source_shares": {"enrgy": 12}})
    with pytest.raises(ValueError, match="not a sector"):
        parameters.resolve(_country(), run_file=run)


# --- channels read the settings ----------------------------------------------------------------


def test_get_uses_the_attached_run_settings_else_resolves():
    c = _country(parameters={"health_phase_in_periods": 9})
    assert parameters.get(c, "health_phase_in_periods") == 9
    c.link_parameters = parameters.resolve(_country(parameters={"health_phase_in_periods": 3}))
    assert parameters.get(c, "health_phase_in_periods") == 3
    assert parameters.get(SimpleNamespace(), "health_phase_in_periods") == 5   # a bare test country
