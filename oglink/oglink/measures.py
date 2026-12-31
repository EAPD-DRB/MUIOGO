"""GDP, and the price people pay: one definition for every page and table of the link."""
from __future__ import annotations

import numpy as np


def _by_year(run, key, years):
    return np.asarray(run[key], dtype=float)[:years].reshape(years, -1)


def gdp(run, base, base_tax, years) -> np.ndarray:
    """What the country produces, by model year, at the prices and the purchase taxes of ``base``: GDP at constant prices.

    At each run's own prices, a subsidy or a carbon payment would count as less or more GDP, also when it only moves money."""
    made = (_by_year(base, "p_m", years) * _by_year(run, "Y_m", years)).sum(axis=1)
    tax = np.asarray(base_tax, dtype=float)[:years].reshape(years, -1)
    return made + (tax * _by_year(base, "p_i", years) * _by_year(run, "C_i", years)).sum(axis=1)


def price_paid(run, tax, good, years) -> np.ndarray:
    """What a buyer pays for a good, by model year: with the purchase tax, and with what the budget pays taken off."""
    return _by_year(run, "p_i", years)[:, good] * (1.0 + np.asarray(tax, dtype=float)[:years].reshape(years, -1)[:, good])
