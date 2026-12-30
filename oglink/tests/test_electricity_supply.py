"""Electricity supply given as a list of commodities, and the check that the list covers what homes use."""
import numpy as np
import pytest

from oglink import country, lcoe, signals


def _case(d, *, roof=0.0, link_cost=5.0, plant_a_cost=300.0):
    """Two linked grids. PLANT_A makes 100 on grid A with coal; PLANT_B makes 50 on grid B with nothing;
    LINK moves 10 from A to B and delivers 9; WIRE takes the rest (90 + 59) and delivers 140 to homes.
    COALMINE uses a little grid power, so coal itself can be followed back to the grid. ROOF feeds homes directly."""
    d.mkdir(exist_ok=True)
    made = [("PLANT_A", "A", 100), ("PLANT_B", "B", 50), ("LINK", "B", 9), ("WIRE", "HOME", 140),
            ("COALMINE", "COAL", 250)] + ([("ROOF", "HOME", roof)] if roof else [])
    used = [("PLANT_A", "COAL", 250), ("LINK", "A", 10), ("WIRE", "A", 88), ("WIRE", "B", 59), ("COALMINE", "A", 2)]
    cost = {"PLANT_A": plant_a_cost, "PLANT_B": 200.0, "LINK": link_cost, "WIRE": 999.0}
    for stem, rows in (("ProductionByTechnologyByMode", made), ("UseByTechnologyByMode", used)):
        (d / f"{stem}.csv").write_text(f"r,t,f,y,m,{stem}\n" + "".join(f"RE1,{t},{f},2025,1,{v}\n" for t, f, v in rows))
    (d / "AnnualizedInvestmentCost.csv").write_text("r,t,y,AnnualizedInvestmentCost\n" + "".join(
        f"RE1,{t},2025,{v}\n" for t, v in cost.items()))
    for stem in ("AnnualFixedOperatingCost", "AnnualVariableOperatingCost"):
        (d / f"{stem}.csv").write_text(f"r,t,y,{stem}\nRE1,PLANT_A,2025,0\n")
    (d / "CommodityMarginalPrice.csv").write_text(
        "r,f,y,CommodityMarginalPrice\nRE1,COAL,2025,2\nRE1,A,2025,7\nRE1,B,2025,9\n")
    return str(d)


def test_linked_grids_count_as_one_supply(tmp_path):
    """Plants and the link are paid for once; power moved between the grids is not counted twice."""
    d = _case(tmp_path / "run")
    cost = 300 + 200 + 5 + 250 * 2                       # plants, link, coal at its model price
    assert np.isclose(lcoe.lcoe_by_year(d, ["A", "B"])[2025], cost / (100 + 50 + 9 - 10))


def test_a_list_of_one_equals_the_single_name(tmp_path):
    d = _case(tmp_path / "run")
    assert lcoe.lcoe_by_year(d, ["A"]) == lcoe.lcoe_by_year(d, "A")


def test_full_list_has_no_problem_even_when_coal_mining_uses_power(tmp_path):
    assert lcoe.supply_problem(_case(tmp_path / "run"), ("A", "B"), "HOME") is None


def test_missing_grid_is_named(tmp_path):
    problem = lcoe.supply_problem(_case(tmp_path / "run"), "A", "HOME")
    assert "WIRE" in problem and "from B)" in problem and "PLANT_A" not in problem


def test_supply_that_bypasses_the_list_is_named(tmp_path):
    problem = lcoe.supply_problem(_case(tmp_path / "run", roof=20), ("A", "B"), "HOME")
    assert "ROOF" in problem


def test_wrong_name_suggests_the_right_ones(tmp_path):
    problem = lcoe.supply_problem(_case(tmp_path / "run"), "NOPE", "HOME")
    assert "NOPE" in problem and "'B'" in problem


def test_price_signal_stops_on_an_incomplete_list(tmp_path):
    base, reform = _case(tmp_path / "b"), _case(tmp_path / "r", plant_a_cost=400.0)
    kw = dict(base_dir=base, reform_dir=reform, share=1.0, og_start_year=2025, n=3, fuel="HOME")
    with pytest.raises(ValueError, match="from B"):
        signals.energy_price_ratio("lcoe", busbar="A", **kw)
    assert np.allclose(signals.energy_price_ratio("lcoe", busbar=["A", "B"], **kw), 1105 / 1005)


def test_countries_file_accepts_a_list():
    entry = dict(name="X", un_code="1", og_repo="og-x", gdp_musd=1, og_start_year=2025, power_prefix="X")
    assert country.config_from_dict({**entry, "busbar_electricity": ["A", "B"]}).busbar_electricity == ("A", "B")
