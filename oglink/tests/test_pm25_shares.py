"""PM2.5 source shares: the bundled default, and how a layer changes or replaces it."""

from __future__ import annotations

import json

import pytest

from oglink.pm25_shares import SINGLE_SECTOR, SourceShares, apply_layer, default_shares

PHL = default_shares("Philippines")


def _total(d):
    return sum(d.values())


def _csv(tmp_path, text, name="shares.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- the default -------------------------------------------------------------------------------


def test_default_is_the_mcduffie_row():
    shares = PHL.at()
    assert shares["energy_coal"] == 5.8 and shares["energy_noncoal"] == 4.0
    assert shares["road_transport"] == 5.0 and shares["windblown_dust"] == 1.4
    assert len(shares) == 20 and "energy_total" not in shares    # the summed column is not a sector
    step = PHL.steps[0]
    assert step["layer"] == "default" and step["data_year"] == 2017 and step["sha256"]
    assert PHL.not_attributed() == pytest.approx(0.1, abs=0.05)


def test_default_rows_by_name_and_area():
    assert default_shares("South Africa").at()["energy_coal"] == 20.5
    assert "'Manila'" in default_shares("Manila").steps[0]["source"]
    assert default_shares("Atlantis") is None
    assert default_shares("Suva") is None            # in the table, but no estimate there
    assert default_shares(None) is None


# --- changing the default ----------------------------------------------------------------------


def test_change_sets_named_sectors_and_rescales_the_rest_to_keep_the_total():
    out = apply_layer(PHL, {"energy_coal": 10.0}, "country", "test")
    new, old = out.at(), PHL.at()
    assert new["energy_coal"] == 10.0
    assert _total(new) == pytest.approx(_total(old))
    k = out.steps[-1]["others_scaled_by"]
    assert k == pytest.approx((_total(old) - 10.0) / (_total(old) - 5.8))
    assert new["residential_biofuel"] == pytest.approx(old["residential_biofuel"] * k)
    # the other sectors keep their proportions to each other
    assert new["road_transport"] / new["industry_coal"] == pytest.approx(old["road_transport"] / old["industry_coal"])


def test_lowering_a_share_grows_the_others():
    out = apply_layer(PHL, {"energy_coal": 1.0}, "country", "test")
    assert out.steps[-1]["others_scaled_by"] > 1
    assert _total(out.at()) == pytest.approx(_total(PHL.at()))


def test_group_name_splits_in_the_existing_ratio():
    out = apply_layer(PHL, {"energy": 15.0}, "run", "test").at()
    assert out["energy_coal"] + out["energy_noncoal"] == pytest.approx(15.0)
    assert out["energy_coal"] / out["energy_noncoal"] == pytest.approx(5.8 / 4.0)


def test_a_path_through_time_over_a_fixed_default():
    out = apply_layer(PHL, {"energy_coal": {"2020": 6.0, "2040": 2.0}}, "run", "test")
    assert out.years == [2020, 2040]
    assert out.at(2030)["energy_coal"] == pytest.approx(4.0)
    assert out.at(2050)["energy_coal"] == pytest.approx(2.0)
    assert _total(out.at(2040)) == pytest.approx(_total(PHL.at()))


def test_layers_stack_country_then_run():
    country = apply_layer(PHL, {"energy": 12.0}, "country", "c")
    run = apply_layer(country, {"road_transport": 8.0}, "run", "r")
    final = run.at()
    assert final["road_transport"] == 8.0
    assert [s["layer"] for s in run.steps] == ["default", "country", "run"]
    assert final["energy_coal"] + final["energy_noncoal"] < 12.0   # rescaled by the run's change


def test_unknown_name_is_refused_with_the_valid_names():
    with pytest.raises(ValueError, match="'enrgy' is not a sector.*groups"):
        apply_layer(PHL, {"enrgy": 12.0}, "country", "test")


def test_group_and_its_own_sector_cannot_both_be_set():
    with pytest.raises(ValueError, match="both set"):
        apply_layer(PHL, {"energy": 12.0, "energy_coal": 5.0}, "country", "test")


def test_named_sectors_cannot_exceed_the_total():
    with pytest.raises(ValueError, match="more than the"):
        apply_layer(PHL, {"energy": 60.0, "residential": 50.0}, "country", "test")


# --- replacing ---------------------------------------------------------------------------------


def test_single_number_always_replaces():
    out = apply_layer(PHL, 31.6, "country", "test")
    assert out.at() == {SINGLE_SECTOR: 31.6} and out.not_attributed() == pytest.approx(68.4)
    assert out.steps[-1]["how"] == "replaced: single number"
    assert apply_layer(PHL, "25", "run", "test").at() == {SINGLE_SECTOR: 25.0}   # number as text


def test_replace_uses_your_own_sector_list():
    out = apply_layer(PHL, {"power": 12.0, "cooking": 20.0}, "country", "test", replace=True)
    assert out.at() == {"power": 12.0, "cooking": 20.0}
    assert out.not_attributed() == pytest.approx(68.0)


def test_no_default_means_the_layer_sets_the_shares():
    out = apply_layer(None, {"power": 12.0}, "country", "test")
    assert out.at() == {"power": 12.0} and out.steps[-1]["how"] == "set"


def test_csv_changes_or_replaces(tmp_path):
    path = _csv(tmp_path, "sector,share_pct\nenergy_coal,8\n")
    out = apply_layer(PHL, str(path), "run", "test")
    assert out.at()["energy_coal"] == 8.0 and out.steps[-1]["sha256"]
    path = _csv(tmp_path, "sector,year,share_pct\npower,2020,10\ncooking,2020,30\n"
                          "power,2040,20\ncooking,2040,10\n", name="by_year.csv")
    out = apply_layer(PHL, str(path), "run", "test", replace=True)
    assert out.at(2030) == pytest.approx({"power": 15.0, "cooking": 20.0})
    assert out.at(2010) == {"power": 10.0, "cooking": 30.0}


def test_relative_csv_is_read_from_the_given_folder(tmp_path):
    _csv(tmp_path, "sector,share_pct\nenergy_coal,7\n", name="local.csv")
    assert apply_layer(PHL, "local.csv", "run", "t", folder=str(tmp_path)).at()["energy_coal"] == 7.0


def test_record_is_json_ready():
    out = apply_layer(PHL, {"energy_coal": {"2020": 6.0, "2040": 2.0}}, "run", "test")
    rec = json.loads(json.dumps(out.record()))
    assert rec["years"] == [2020, 2040] and len(rec["steps"]) == 2


# --- checks ------------------------------------------------------------------------------------


@pytest.mark.parametrize("spec, match", [
    (0, "above 0"), (150, "above 0"),
    ({"energy": 80, "residential": 30}, "more than 100"),
    ({"energy": "ten"}, "must be a number"),
    ({"energy": float("nan")}, "must be a number"),
    ({"energy": -150}, "outside"),
    ({"energy": -5}, "at least one source"),
    ({}, "names no sectors"),
    ({"": 5}, "non-empty"),
    ({"power": {"twenty": 5}}, "non-year key"),
])
def test_bad_shares_are_refused(spec, match):
    with pytest.raises(ValueError, match=match):
        apply_layer(None, spec, "country", "test", replace=True)


def test_wrong_kind_of_input_is_refused():
    with pytest.raises(TypeError, match="cannot use"):
        apply_layer(PHL, [10], "country", "test")


def test_small_negative_shares_are_allowed():
    out = apply_layer(None, {"energy": 10.0, "residential_other": -0.4}, "country", "test")
    assert out.at()["residential_other"] == -0.4


@pytest.mark.parametrize("text, match", [
    ("sector,share\nenergy,10\n", "needs columns"),
    ("sector,share_pct\nenergy,10\nenergy,5\n", "listed twice"),
    ("sector,share_pct\nenergy,lots\n", "line 2"),
    ("sector,year,share_pct\nenergy,2020,10\nenergy,2030,10\nresidential,2030,5\n", "same sectors"),
])
def test_bad_shares_files_are_refused(tmp_path, text, match):
    with pytest.raises(ValueError, match=match):
        apply_layer(None, str(_csv(tmp_path, text)), "run", "test")


def test_missing_file_is_refused():
    with pytest.raises(FileNotFoundError, match="not found"):
        apply_layer(PHL, "no/such/shares.csv", "run", "test")


def test_years_must_list_the_same_sectors():
    with pytest.raises(ValueError, match="same sectors"):
        SourceShares(by_year={2020: {"a": 1.0}, 2030: {"b": 1.0}})
