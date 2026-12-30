"""The population behind the health connection adds up: people next year = people - deaths + arrivals."""
from types import SimpleNamespace

import numpy as np
import pytest

from oglink._demog import total_deaths
from oglink.health_pop import calibrate_shock_scale, shocked_population

T, S, J, HOLD, G = 60, 8, 2, 6, 0.01


def country(groups=True):
    """Eight ages, two income groups, a moving start. Its age structure is held from year 6, before it has
    settled, as OG-Core holds a country's."""
    rho = np.linspace(0.01, 0.2, S)
    rho[-1] = 1.0
    people = np.zeros((T + 1, S))
    people[0] = np.linspace(1.0, 0.3, S)
    arrive = np.full(S, -0.005)
    for t in range(T):
        people[t + 1, 1:] = people[t, :-1] * (1 - rho[:-1]) + people[t, 1:] * arrive[1:]
        people[t + 1, 0] = (1 + G) ** (t + 1) * (1 + 0.1 * np.exp(-t / 5))
    omega = people / people.sum(axis=1, keepdims=True)
    omega[HOLD:] = omega[HOLD]
    g = people[1:].sum(1) / people[:-1].sum(1) - 1          # growth from year t to year t + 1, as in OG-Core
    g[HOLD:] = G
    imm = np.tile(arrive, (T, 1))
    imm[HOLD:, 1:] = ((1 + G) * omega[HOLD, 1:] - omega[HOLD, :-1] * (1 - rho[:-1])) / omega[HOLD, 1:]
    p = SimpleNamespace(omega=omega[:T], omega_SS=omega[HOLD], rho=np.tile(rho, (T, 1)), imm_rates=imm, g_n=g[:T],
                        g_n_ss=np.array(G))
    if groups:
        w = np.array([0.7, 0.3])
        p.omega, p.omega_SS = p.omega[..., None] * w, p.omega_SS[..., None] * w
        p.rho, p.imm_rates = (np.repeat(x[..., None], J, axis=2) for x in (p.rho, p.imm_rates))
    return p


def results(size, extra_first=0.0):
    """Two population results that differ in the death rates (and in the people who reach the first age)."""
    base = {"rho": np.full((T, S, 1), 0.1), "omega": np.full((T, S, 1), 1 / S), "g_n": np.full(T, G), "g_n_ss": G}
    move = dict(base, rho=base["rho"] - size * np.linspace(0, 0.01, S)[None, :, None] * np.ones((T, 1, 1)))
    move["omega"] = base["omega"] * (1 + extra_first * np.linspace(0, 1, T))[:, None, None]
    return move, base


def gap(p, new):
    n = SimpleNamespace(**{**vars(p), **new})
    om, rho, imm, g = n.omega, n.rho, n.imm_rates, n.g_n
    grow = (1 + g[:-1]).reshape((-1,) + (1,) * (om.ndim - 1))
    path = np.abs((om[:-1, :-1] * (1 - rho[:-1, :-1]) + om[:-1, 1:] * imm[:-1, 1:]) / grow - om[1:, 1:]).max()
    ss = n.omega_SS
    steady = np.abs((ss[:-1] * (1 - rho[-1, :-1]) + ss[1:] * imm[-1, 1:]) / (1 + n.g_n_ss) - ss[1:]).max()
    return path, steady


@pytest.mark.parametrize("groups", [True, False])
@pytest.mark.parametrize("size", [0.0, 0.1, 1.0, 5.0, -5.0])
def test_population_adds_up_for_a_shock_of_any_size(size, groups):
    p = country(groups)
    move, base = results(size)
    if not groups:
        move, base = ({k: (v[..., 0] if np.ndim(v) == 3 else v) for k, v in d.items()} for d in (move, base))
    new = shocked_population(p, move, base)
    path, steady = gap(p, new)
    assert path < 1e-14 and steady < 1e-15
    assert np.array_equal(new["omega"][0], p.omega[0])                           # the first year is history
    assert np.allclose(new["omega"].reshape(T, -1).sum(1), 1)


def test_no_change_in_deaths_gives_the_baseline_back():
    p = country()
    new = shocked_population(p, *results(0.0))
    for k, v in new.items():
        assert np.allclose(v, getattr(p, k), atol=1e-14), k


def test_fewer_deaths_mean_more_people():
    p = country()
    for size, sign in ((1.0, 1), (-1.0, -1)):
        new = shocked_population(p, *results(size))
        alive = lambda g: np.prod(1 + np.asarray(g)[:30])
        assert np.sign(alive(new["g_n"]) - alive(p.g_n)) == sign


def test_children_who_survive_reach_the_first_age():
    p = country()
    new = shocked_population(p, *results(0.0, extra_first=0.02))
    level = lambda q: q["omega"][5, 0].sum() * np.prod(1 + q["g_n"][:5])
    assert np.isclose(level(new) / level(vars(p)), 1 + 0.02 * 5 / (T - 1))


def test_nobody_outlives_the_last_age():
    """Someone who survives the last age would take their savings out of the economy."""
    p = country()
    for size in (5.0, -5.0):
        new = shocked_population(p, *results(size))
        assert (new["rho"][:, -1] == 1.0).all() and new["rho"][-1, -2].max() != p.rho[-1, -2].max()


def test_deaths_avoided_at_the_last_age_do_not_count():
    """The wanted number of deaths is met by the other ages; the last age keeps its death rate of one."""
    years, ages = 4, 5
    mort = np.tile([0.01, 0.02, 0.05, 0.2, 1.0], (years, 1))
    fert, imm, infant = np.zeros((years, ages)), np.zeros((years, ages)), np.zeros(years)
    people = np.tile([100.0, 90.0, 80.0, 60.0, 40.0], (years, 1))
    _, new = calibrate_shock_scale(-0.5, people, fert, mort, infant, imm, np.ones(ages), years - 1)
    assert (new[:, -1] == 1.0).all() and (new[-1, :-1] < mort[-1, :-1]).any()
    count = lambda m: total_deaths(people, fert, m, infant, imm, num_years=years)[-1].sum()
    assert np.isclose(count(new) - count(mort), -0.5)


def test_growth_is_read_in_the_right_year():
    """People counted from the growth rates are the people the ages add up to."""
    p = country()
    first = p.omega[:, 0].sum(axis=1) * np.concatenate([[1.0], np.cumprod(1 + p.g_n[:-1])])
    born = (1 + G) ** np.arange(T) * np.concatenate([[1.0], 1 + 0.1 * np.exp(-np.arange(T - 1) / 5)])
    assert np.allclose(first[:HOLD] / first[0], born[:HOLD])
    path, steady = gap(p, {})
    assert path < 1e-15 and steady < 1e-15
