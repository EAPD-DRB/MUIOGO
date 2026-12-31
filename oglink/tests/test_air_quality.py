"""The source-by-source change in outdoor PM2.5 from CLEWS emissions (oglink/air_quality.py)."""

from __future__ import annotations

import pandas as pd
import pytest

from oglink import air_quality as aq
from oglink import parameters
from oglink.pm25_shares import GROUPS, apply_layer, default_shares

PHL = default_shares("Philippines")
RULES = parameters.load_defaults()["pm25_tech_sectors"]["value"]
YEARS = list(range(2025, 2035))


def _share(group):
    """A whole sector's share of the air: all its fuels together."""
    return sum(PHL.at()[s] for s in GROUPS[group])


def _case(path, emissions: dict):
    """A CLEWS csv dir whose AnnualTechnologyEmission has ``{tech: value}`` (or ``{tech: {year: v}}``)."""
    path.mkdir(parents=True)
    rows = []
    for tech, v in emissions.items():
        for y in YEARS:
            rows.append(["RE1", tech, "PM2_5", y, v[y] if isinstance(v, dict) else v])
    pd.DataFrame(rows, columns=["r", "t", "e", "y", "AnnualTechnologyEmission"]).to_csv(
        path / "AnnualTechnologyEmission.csv", index=False)
    return str(path)


def _run(tmp_path, base, reform, shares=PHL, rules=RULES, **kw):
    return aq.air_quality_change(_case(tmp_path / "b", base), _case(tmp_path / "r", reform), shares, rules,
                                 years=YEARS, **kw)


def test_switching_all_power_off_removes_exactly_its_share(tmp_path):
    # the "switch a source off" check: no dust from power in the reform -> the air loses power's share
    res = _run(tmp_path, {"PHL_POW_PP_COAL": 10.0, "PHL_TRA_CAR_LIQ": 5.0},
               {"PHL_POW_PP_COAL": 0.0, "PHL_TRA_CAR_LIQ": 5.0})
    assert res["air_change"] == pytest.approx(-_share("energy") / 100)


def test_another_fuel_in_the_same_sector_counts_by_the_ton(tmp_path):
    # Philippines v36, coal phase-out: coal plants close and biomass plants run more, so power makes less dust. The table of
    # sources and CLEWS split power into coal and the rest very differently (59% and 97% coal). With one source per fuel, a
    # ton from biomass counted more than 20 times a ton from coal, and the air got worse while the dust fell.
    base = {"PHL_POW_PP_COAL": lambda y: 31.0 if y == 2020 else 45.0, "PHL_POW_CHP_BIOM": lambda y: 1.0}
    reform = {"PHL_POW_PP_COAL": lambda y: 31.0 if y == 2020 else 15.0, "PHL_POW_CHP_BIOM": lambda y: 1.0 if y == 2020 else 4.0}
    res = _run_all(tmp_path, base, reform, shares_year=2020)
    assert res["by_sector"]["energy_noncoal"]["emissions_change"] == pytest.approx(19 / 46 - 1)
    assert res["air_change"] < 0


def test_each_sector_moves_by_its_own_change_weighted_by_its_share(tmp_path):
    res = _run(tmp_path, {"PHL_POW_PP_COAL": 10.0, "PHL_TRA_CAR_LIQ": 10.0, "PHL_HOU_COOK_BIOM": 10.0},
               {"PHL_POW_PP_COAL": 5.0, "PHL_TRA_CAR_LIQ": 9.0, "PHL_HOU_COOK_BIOM": 10.0})
    w = PHL.at()
    assert res["air_change"] == pytest.approx(-0.5 * _share("energy") / 100 - 0.1 * w["road_transport"] / 100)
    assert res["by_sector"]["residential_biofuel"]["emissions_change"] == 0.0
    assert res["by_sector"]["windblown_dust"]["modelled_by_clews"] is False      # not in CLEWS: unchanged


def test_emission_factor_scale_cancels(tmp_path):
    a = _run(tmp_path / "x", {"PHL_POW_PP_COAL": 10.0}, {"PHL_POW_PP_COAL": 6.0})
    b = _run(tmp_path / "y", {"PHL_POW_PP_COAL": 1000.0}, {"PHL_POW_PP_COAL": 600.0})   # 100x the factor
    assert a["air_change"] == pytest.approx(b["air_change"])


def test_rules_anchor_on_the_sector_code(tmp_path):
    # a fishing technology whose code contains _PRO_ is fishing, not fuel production
    res = _run(tmp_path, {"PHL_FSH_PRO_LIQ": 10.0, "PHL_PRO_EXTR_COAL": 10.0},
               {"PHL_FSH_PRO_LIQ": 10.0, "PHL_PRO_EXTR_COAL": 10.0})
    assert res["assignment"] == {"PHL_FSH_PRO_LIQ": "other_combustion", "PHL_PRO_EXTR_COAL": "energy"}
    assert aq.unprefixed("PHL_POW_PP_COAL") == "POW_PP_COAL" and aq.unprefixed("LNDFOR") == "LNDFOR"


def test_unassigned_emitters_stop_the_run_with_their_names(tmp_path):
    with pytest.raises(ValueError, match="match no rule.*PHL_XYZ_THING"):
        _run(tmp_path, {"PHL_XYZ_THING": 10.0, "PHL_POW_PP_COAL": 1.0}, {"PHL_XYZ_THING": 5.0, "PHL_POW_PP_COAL": 1.0})


def test_non_emitting_technologies_need_no_rule(tmp_path):
    res = _run(tmp_path, {"PHL_POW_PP_COAL": 10.0, "LNDFOR": 0.0}, {"PHL_POW_PP_COAL": 8.0, "LNDFOR": 0.0})
    assert "LNDFOR" not in res["assignment"]


def test_none_leaves_a_technology_out_on_purpose(tmp_path):
    rules = [["XYZ_*", "none"], *RULES]
    res = _run(tmp_path, {"PHL_XYZ_THING": 10.0, "PHL_POW_PP_COAL": 10.0},
               {"PHL_XYZ_THING": 0.0, "PHL_POW_PP_COAL": 10.0}, rules=rules)
    assert res["left_out"] == ["PHL_XYZ_THING"] and res["air_change"] == 0.0


def test_a_group_target_moves_all_its_sectors(tmp_path):
    rules = [["TRA_*", "transport"], *RULES]
    res = _run(tmp_path, {"PHL_TRA_SHIP_LIQ": 10.0}, {"PHL_TRA_SHIP_LIQ": 5.0}, rules=rules)
    w = PHL.at()
    assert res["air_change"] == pytest.approx(-0.5 * (w["road_transport"] + w["nonroad_transport"]) / 100)


def test_thinly_represented_sectors_count_as_unchanged(tmp_path):
    # one tiny boiler must not stand in for all shops and offices
    base = {"PHL_POW_PP_COAL": 100.0, "PHL_SER_HEAT_LIQ": 0.1}
    reform = {"PHL_POW_PP_COAL": 100.0, "PHL_SER_HEAT_LIQ": 0.0}
    res = _run(tmp_path, base, reform)
    assert res["air_change"] == 0.0 and "commercial" in res["too_thin_in_clews"]
    res = _run(tmp_path / "t0", base, reform, min_clews_share_pct=0.0)            # threshold off
    assert res["air_change"] == pytest.approx(-PHL.at()["commercial"] / 100)


def test_single_number_uses_clews_total(tmp_path):
    shares = apply_layer(PHL, 30.0, "run", "test")
    res = _run(tmp_path, {"PHL_POW_PP_COAL": 10.0, "PHL_HOU_COOK_COAL": 30.0},
               {"PHL_POW_PP_COAL": 0.0, "PHL_HOU_COOK_COAL": 30.0}, shares=shares)
    assert res["air_change"] == pytest.approx(0.30 * -10 / 40)


def test_rule_targets_must_exist_in_the_shares(tmp_path):
    shares = apply_layer(PHL, {"power": 10.0}, "run", "test", replace=True)   # own sector names
    with pytest.raises(ValueError, match="not sectors"):
        _run(tmp_path, {"PHL_POW_PP_COAL": 10.0}, {"PHL_POW_PP_COAL": 5.0}, shares=shares)
    res = _run(tmp_path / "ok", {"PHL_POW_PP_COAL": 10.0}, {"PHL_POW_PP_COAL": 5.0}, shares=shares,
               rules=[["POW_*", "power"]])
    assert res["air_change"] == pytest.approx(-0.05)


def test_a_new_source_with_no_base_emissions_is_reported_not_scaled(tmp_path):
    base = {"PHL_POW_PP_COAL": 10.0, "PHL_TRA_CAR_LIQ": 10.0, "PHL_TRA_SHIP_LIQ": 0.0}
    reform = {"PHL_POW_PP_COAL": 10.0, "PHL_TRA_CAR_LIQ": 10.0, "PHL_TRA_SHIP_LIQ": 3.0}
    res = _run(tmp_path, base, reform, min_clews_share_pct=0.0)
    assert res["new_sources_ignored"] == ["nonroad_transport"]


def test_years_outside_the_window_do_not_count(tmp_path):
    path_b = {"PHL_POW_PP_COAL": dict.fromkeys(YEARS, 10.0)}
    path_r = {"PHL_POW_PP_COAL": {y: (5.0 if y >= 2030 else 10.0) for y in YEARS}}
    res = _run(tmp_path, path_b, path_r)
    assert res["air_change"] == pytest.approx(0.5 * -0.5 * _share("energy") / 100)


# --- shares moved over time by CLEWS's baseline ---------------------------------------------------

ALL = list(range(2020, 2035))


def _case_all(path, emissions: dict):
    path.mkdir(parents=True)
    rows = [["RE1", t, "PM2_5", y, f(y)] for t, f in emissions.items() for y in ALL]
    pd.DataFrame(rows, columns=["r", "t", "e", "y", "AnnualTechnologyEmission"]).to_csv(
        path / "AnnualTechnologyEmission.csv", index=False)
    return str(path)


def _run_all(tmp_path, base, reform, **kw):
    return aq.air_quality_change(_case_all(tmp_path / "b", base), _case_all(tmp_path / "r", reform), PHL, RULES,
                                 years=YEARS, **kw)


def test_a_sector_growing_in_the_baseline_takes_a_bigger_share(tmp_path):
    # power's baseline emissions double from 2020: switching it off removes its GROWN share
    grow = {"PHL_POW_PP_COAL": lambda y: 10.0 if y < 2025 else 20.0, "PHL_TRA_CAR_LIQ": lambda y: 5.0}
    off = {"PHL_POW_PP_COAL": lambda y: 0.0, "PHL_TRA_CAR_LIQ": lambda y: 5.0}
    res = _run_all(tmp_path, grow, off, shares_year=2020)
    w = _share("energy")
    grown = 2 * w / (100 + w)                        # its contribution doubles; the total grows with it
    assert res["air_change"] == pytest.approx(-grown)
    assert sum(res["by_sector"][s]["share_pct"] for s in GROUPS["energy"]) == pytest.approx(100 * grown)
    assert res["shares_anchor_year"] == 2020 and res["shares_follow_clews"] is True


def test_fixed_shares_when_switched_off(tmp_path):
    grow = {"PHL_POW_PP_COAL": lambda y: 10.0 if y < 2025 else 20.0}
    off = {"PHL_POW_PP_COAL": lambda y: 0.0}
    res = _run_all(tmp_path, grow, off, shares_year=2020, follow_clews=False)
    assert res["air_change"] == pytest.approx(-_share("energy") / 100)


def test_nearest_clews_year_is_the_anchor(tmp_path):
    flat = {"PHL_POW_PP_COAL": lambda y: 10.0}
    assert _run_all(tmp_path, flat, flat, shares_year=2017)["shares_anchor_year"] == 2020


def test_a_sector_with_no_emissions_in_the_anchor_year_is_held(tmp_path):
    late = {"PHL_POW_PP_COAL": lambda y: 0.0 if y < 2025 else 10.0, "PHL_TRA_CAR_LIQ": lambda y: 10.0}
    res = _run_all(tmp_path, late, late, shares_year=2020)
    assert res["held_constant_no_anchor_emissions"] == ["energy_coal", "energy_noncoal"]
    assert res["by_sector"]["energy_coal"]["share_pct"] == pytest.approx(PHL.at()["energy_coal"], rel=0.05)


def test_large_baseline_moves_are_flagged(tmp_path):
    collapse = {"PHL_HOU_COOK_BIOM": lambda y: 10.0 if y == 2020 else 1.0, "PHL_POW_PP_COAL": lambda y: 10.0}
    res = _run_all(tmp_path, collapse, collapse, shares_year=2020)
    assert "residential_biofuel" in res["large_moves"] and "energy_coal" not in res["large_moves"]


def test_a_user_path_through_time_is_used_as_given(tmp_path):
    path = apply_layer(PHL, {"energy": {"2025": 5.0, "2034": 5.0}}, "run", "test")
    grow = {"PHL_POW_PP_COAL": lambda y: 10.0 if y < 2025 else 20.0}
    off = {"PHL_POW_PP_COAL": lambda y: 0.0}
    res = aq.air_quality_change(_case_all(tmp_path / "b", grow), _case_all(tmp_path / "r", off), path, RULES,
                                years=YEARS, shares_year=2020)
    assert res["shares_follow_clews"] is False
    assert res["air_change"] == pytest.approx(-0.05)


# --- the year-by-year health path ---------------------------------------------------------------


def test_a_step_builds_up_exactly_as_the_old_ramp():
    path = aq.lagged_path({y: -0.1 for y in range(2025, 2035)}, 2025, 12, 5)
    assert path[:5] == pytest.approx([0.0, -0.025, -0.05, -0.075, -0.1])
    assert path[5:] == pytest.approx([-0.1] * 7)                 # held after CLEWS's last year


def test_a_changing_path_is_followed_with_the_build_up():
    burden = {2025: 0.0, 2026: -0.1, 2027: -0.2, 2028: -0.2}
    assert aq.lagged_path(burden, 2025, 6, 1) == pytest.approx([0.0, -0.1, -0.2, -0.2, -0.2, -0.2])
    lagged = aq.lagged_path(burden, 2025, 8, 3)                   # each year's level builds up over 3 years
    assert lagged == pytest.approx([0.0, 0.0, -0.05, -0.15, -0.2, -0.2, -0.2, -0.2])


def test_years_before_the_start_are_ignored():
    assert aq.lagged_path({2020: -1.0, 2025: -0.1}, 2025, 3, 1) == pytest.approx([-0.1, -0.1, -0.1])


def test_mortality_shock_follows_a_shape_and_hits_the_reference_year():
    import numpy as np

    from oglink import _demog, health_pop, health_profile
    nage, ny = 100, 8
    nrows = ny + 1
    s = np.arange(nage)
    mort = np.tile(0.001 + 0.004 * (s / 99.0) ** 3, (nrows, 1))
    fert = np.zeros((nrows, nage)); fert[:, 15:45] = 0.05
    imm = np.zeros((nrows, nage))
    infmort = np.full(nrows, 0.02)
    pop = (1e6 * np.exp(-s / 50.0))[None, :]
    h = health_profile.placeholder_profile(nage)
    shape = [0.0, 0.5, 1.0, 1.0, 0.6, 0.3, 0.3, 0.3]             # rises, peaks in model year 2, eases
    scale, alt = health_pop.calibrate_shock_scale(-3000.0, pop, fert, mort, infmort, imm, h, ny,
                                                  _demog.total_deaths, shape=shape, reference=2)
    base = _demog.total_deaths(pop, fert, mort, infmort, imm, num_years=nrows)
    shocked = _demog.total_deaths(pop, fert, alt, infmort, imm, num_years=nrows)
    assert shocked[3].sum() - base[3].sum() == pytest.approx(-3000.0, abs=1.0)   # model year 2 = row 3
    assert np.array_equal(alt[1], mort[1])                       # shape 0 in model year 0: unshocked
    assert scale < 0
    with pytest.raises(ValueError, match="one per model year"):
        health_pop.calibrate_shock_scale(-1.0, pop, fert, mort, infmort, imm, h, ny, shape=[1.0])
