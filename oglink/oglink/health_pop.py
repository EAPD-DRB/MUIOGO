"""Bidirectional ``disease_pop``: the CostOfDisease age-profile mortality method, generalized so the
excess-deaths target may be NEGATIVE (lives saved -- the cleaner-air / pollution direction) as well
as positive (the HIV / disease-burden direction the published code handles).

    rho(s,t) = rho0(s,t) + shock_scale * h(s) * t/phase_years          (clipped to [0, 1])

for the ``phase_years`` MODEL years, where ``t`` runs 1..phase_years. The rate arrays carry a leading
PRE-PERIOD row (year start_year-1, the ogcore data window's first row) that is NEVER shocked -- you
cannot shock history -- so the ramp lands on rows 1..phase_years and row 0 stays at the baseline rate.

``shock_scale`` is solved so the realized year-``phase_years`` excess deaths equal the (signed)
target; then the population path is recomputed with the built-in ``ogcore.demographics.get_pop_objs``.
The demographic helpers (``total_deaths`` / ``extrapolate_demographics``) are vendored in
:mod:`oglink._demog` (identical to the CostOfDisease construction) so this module no longer
loads CostOfDisease by absolute path.

Two generalizations over the published ``disease_pop``: a 0.0 floor (so a reduction can't drive a
rate negative) and a signed root search that does not assume monotonicity. The realized
year-``phase_years`` excess-deaths curve need NOT be monotone in ``shock_scale`` (survivorship
feedback: people whose deaths are averted in early years age into other mortality bands; the 0.0 clip
saturates), so the search scans a geometric grid outward from 0 and brackets the FIRST sign change --
the smallest-magnitude shock that hits the target -- then reports the true achievable extremum if the
target is infeasible. This is correct whenever the curve is monotone up to the first root (the
realistic mortality case) and tolerates a turn-around after it; it does not chase a second root that
rises and falls entirely within one grid interval (not a regime real age profiles produce).
"""
from __future__ import annotations

import numpy as np

from ._demog import extrapolate_demographics, total_deaths

# Geometric |scale| grid scanned outward from 0: fine near 0 (catches ~1e-4 roots) up to a cap.
_MIN_MAG = 1e-6
_MAX_MAG = 1e6


def calibrate_shock_scale(target, pop_dist, fert, mort, infmort, imm, profile, phase_years,
                          total_deaths_fn=total_deaths, *, shape=None, reference=None):
    """Solve the additive age-profile shock scale that hits a SIGNED year-``phase_years``
    excess-deaths target. ``target > 0`` adds deaths (positive scale); ``target < 0`` saves lives
    (negative scale); ``target == 0`` is a no-op. Returns ``(shock_scale, shocked_mortality_path)``.
    Pure -- no ogcore. Robust to a non-monotone gap (see module docstring).

    The mortality arrays carry a LEADING PRE-PERIOD row (year start_year-1): row 0 is the pre-period
    and is NEVER shocked, and the ramp covers the ``phase_years`` MODEL years on rows 1..phase_years
    (so ``mort`` has ``phase_years + 1`` rows). The target is the realized excess at the LAST model
    year (row ``phase_years``); deaths are iterated over ``phase_years + 1`` years so the unshocked
    pre-period contributes identically to the baseline and shocked paths and cancels out of the
    marginal.

    ``shape`` (length ``phase_years``) replaces the linear ramp with any time path: model year ``k``
    (row ``k + 1``) is shocked by ``scale * profile * shape[k]``. ``reference`` is the model year whose
    realized excess deaths must equal ``target`` (default: the last). The health channel's year-by-year
    path uses both: the shape is its lagged burden path, matched where the effect is largest."""
    from scipy.optimize import brentq

    ny = phase_years
    if shape is None:
        shape = [(k + 1) / ny for k in range(ny)]           # the linear ramp: 1/ny ... 1
    shape = np.asarray(shape, dtype=float)
    if shape.shape != (ny,) or not np.all(np.isfinite(shape)):
        raise ValueError(f"disease_pop: shape must hold {ny} finite values, one per model year")
    ref_row = (ny - 1 if reference is None else int(reference)) + 1
    if not 1 <= ref_row <= ny:
        raise ValueError(f"disease_pop: reference year {reference} is outside the {ny} model years")
    profile = np.asarray(profile, dtype=float)
    if profile.ndim != 1 or np.any(profile < 0) or not np.all(np.isfinite(profile)):
        raise ValueError("disease_pop: profile must be a finite, nonnegative 1-D age shape "
                         "(a negative h(s) would let the shock add deaths where it should remove them).")
    nyears = ny + 1                                   # 1 pre-period row + ny model-year rows
    base_d = total_deaths_fn(pop_dist, fert, mort, infmort, imm, num_years=nyears)[ref_row].sum()

    def shock_path(scale):
        alt = mort.copy()
        # row 0 = pre-period (start_year-1): left UNSHOCKED -- you can't shock history. The ramp lands
        # on the ny model-year rows 1..ny, reaching full strength at the last model year.
        for t in range(1, nyears):
            alt[t, :] = np.clip(mort[t, :] + scale * profile * shape[t - 1], 0.0, 1.0)
        # At the model's last age everyone dies. A lower rate there would let some people live on into an age
        # the model does not have, and their savings would leave the economy.
        alt[mort >= 1.0] = 1.0
        return alt

    def gap(scale):  # realized excess deaths in the reference year minus the target (root at gap == 0)
        d = total_deaths_fn(pop_dist, fert, shock_path(scale), infmort, imm, num_years=nyears)
        return d[ref_row].sum() - base_d - target

    if target == 0:
        return 0.0, shock_path(0.0)

    direction = 1.0 if target > 0 else -1.0
    # Scan outward from 0 on the correct half-line; brentq the FIRST sign-change sub-interval so the
    # smallest-magnitude root is returned even if the gap curve later turns around.
    mags = []
    mag = _MIN_MAG
    while mag < _MAX_MAG:
        mags.append(mag)
        mag *= 2.0
    mags.append(_MAX_MAG)                  # ensure the scan actually reaches the cap
    prev_s, prev_g = 0.0, gap(0.0)        # gap(0) == -target (opposite sign to the search direction)
    best_excess = 0.0                     # most extreme realized excess seen, in the search direction
    for mag in mags:
        s = direction * mag
        gs = gap(s)
        realized = gs + target            # realized excess deaths at this scale
        best_excess = max(best_excess, realized) if direction > 0 else min(best_excess, realized)
        if gs == 0.0:
            return s, shock_path(s)
        if np.sign(gs) != np.sign(prev_g):
            scale = brentq(gap, prev_s, s)
            return scale, shock_path(scale)
        prev_s, prev_g = s, gs

    kind = "added" if direction > 0 else "avertable"
    raise RuntimeError(
        f"disease_pop: target {target:+,.0f} exceeds the achievable {kind} deaths for this profile "
        f"(max ~= {best_excess:+,.0f}); the age shape cannot reach it even fully saturated.")


def disease_pop(p, aux, excess_deaths, profile, phase_years=5, *, un_country_code, shape=None,
                reference=None):
    """Recompute the population under a (signed) excess-deaths age-profile mortality shock.

    ``aux`` is the stashed baseline demographic dict (pop_dist, fert_rates, mort_rates, infmort_rates,
    imm_rates) produced by :func:`oglink._demog.baseline_pop`. Because that wrapper now uses
    ogcore's window convention, the FIRST row of every rate array is the PRE-PERIOD year
    (start_year-1) and ``aux["pop_dist"][0]`` is that pre-period population row. Returns
    ``(pop_dict, shock_scale)``: the pop_dict goes straight into ``p.update_specifications(...)`` before
    solving, exactly as CostOfDisease/main.py does.

    The get_pop_objs call passes the SHOCKED mortality (so it stays a pass-rates inference), aligned to
    ogcore's convention: ``initial_data_year = start_year - 1`` (the pre-period), ``final_data_year =
    start_year + ny - 1``, giving ``T0 = ny + 1`` data rows -- the leading pre-period row plus the ``ny``
    model years. The rate arrays are extrapolated to that T0; ``calibrate_shock_scale`` leaves the
    pre-period row unshocked and ramps the ny model years.

    IMPORTANT -- this omega is NOT comparable to :func:`oglink._demog.baseline_pop`'s omega. This
    call uses ``infer_pop=True`` seeded from a SINGLE population row with ``final_data_year =
    start_year + ny - 1`` (T0 = ny+1); ``baseline_pop`` uses ``infer_pop=False`` with ``final_data_year =
    start_year + 1`` (T0 = 3), letting ogcore fetch the OBSERVED multi-year UN population. Differencing
    the two omegas is dominated by that construction mismatch (single-age age-heaping + a window kink),
    ~1000x larger than and orthogonal to the mortality signal. The CLEAN mortality marginal is THIS
    shocked omega minus a ZERO-shock ``disease_pop`` omega (same window, same seed, same inference -- only
    ``mort_rates`` differs); that difference is smooth and tracks the age profile. Never diff the shocked
    omega against ``baseline_pop``'s omega."""
    from ogcore import demographics

    ny = int(phase_years)
    nyears = ny + 1                                   # T0 = ny model years + 1 leading pre-period row
    fert = extrapolate_demographics(np.asarray(aux["fert_rates"], dtype=float), nyears)
    mort = extrapolate_demographics(np.asarray(aux["mort_rates"], dtype=float), nyears)
    imm = extrapolate_demographics(np.asarray(aux["imm_rates"], dtype=float), nyears)
    infmort = extrapolate_demographics(np.asarray(aux["infmort_rates"], dtype=float), nyears)
    pop_dist = np.asarray(aux["pop_dist"], dtype=float)

    h = np.asarray(profile, dtype=float)
    nage = mort.shape[1]
    if h.shape[0] != nage:                 # match the profile to the model's age dimension
        h = np.interp(np.linspace(0, 1, nage), np.linspace(0, 1, h.shape[0]), h)

    scale, alt_mort = calibrate_shock_scale(
        float(excess_deaths), pop_dist, fert, mort, infmort, imm, h, ny, total_deaths,
        shape=shape, reference=reference)

    # ogcore convention: initial_data_year = start_year - 1 (the pre-period row), final_data_year =
    # start_year + ny - 1 -> T0 = ny + 1 = the leading pre-period row plus the ny model years. Seed the
    # infer_pop recursion with pop_dist's leading (start_year-1) row and feed the SHOCKED mort path. The
    # clean mortality marginal is THIS omega minus a ZERO-shock disease_pop omega (SAME window/seed/
    # inference, only mort_rates differs on the ny model rows -- the pre-period row 0 is unshocked). NB:
    # this is NOT baseline_pop's window/inference (see the docstring); do not diff against that omega.
    # income_percentiles must be the model's own lambdas (the second of the two call sites that needs
    # this -- see _demog.baseline_pop for the full story). Without it, ogcore >=0.18.1 defaults to a
    # SINGLE income group and returns (T, S, 1) arrays; update_specifications then fails reshaping them
    # to the model's J=7 ("cannot reshape array of size 80 into shape (1,80,7)"). With no gradients
    # supplied the J columns are the aggregate spread by lambdas -- identical rates per group -- which is
    # exactly OG-PHL's own baked convention. This site was unreachable until the baseline_pop fix landed
    # (the shock always skipped), so the first bug hid this one.
    pop_dict = demographics.get_pop_objs(
        p.E, p.S, p.T, 0, 99, country_id=un_country_code,
        fert_rates=fert, mort_rates=alt_mort, infmort_rates=infmort, imm_rates=imm,
        infer_pop=True, pop_dist=pop_dist[:1, :],
        income_percentiles=np.asarray(p.lambdas, dtype=float).flatten(),
        initial_data_year=p.start_year - 1, final_data_year=p.start_year + ny - 1, GraphDiag=False)
    return pop_dict, scale


def shocked_population(p, shocked: dict, zero: dict) -> dict:
    """The baseline's own population with only its death rates changed.

    ``shocked`` and ``zero`` are two :func:`disease_pop` results that differ in the death rates alone. Two
    things are taken from them: how much death rates move, and how many more (or fewer) people reach the
    model's first age, which covers children who survive and the children of those who survive. Everything
    else is the baseline's: its people in the first year and its arrival rates. The population is then
    moved forward one year at a time,

        people next year, one year older = people - deaths + arrivals,

    so it adds up in every year for a shock of any size. From the year the baseline's age structure stops
    changing, the new one is held too, with the arrivals that keep it constant, as OG-Core does. (Adding
    the differences to every baseline array instead leaves an error that grows with the shock, and OG-Core
    then rejects the steady state.)
    """
    get = lambda k: np.array(getattr(p, k), dtype=float)
    omega, rho, imm, g_n = get("omega"), get("rho"), get("imm_rates"), get("g_n")
    g_ss = float(np.ravel(p.g_n_ss)[0])
    n = omega.shape[0]
    ages = tuple(range(1, omega.ndim))                      # age, or age and income group
    flat = (slice(None),) + (None,) * (omega.ndim - 1)
    # OG-Core's g_n[t] is growth from year t to year t + 1
    level = lambda g: np.concatenate([[1.0], np.cumprod(1.0 + np.asarray(g, dtype=float)[:n - 1])])

    move = np.asarray(shocked["rho"], dtype=float)[:n] - np.asarray(zero["rho"], dtype=float)[:n]
    new_rho = np.where(rho >= 1.0, 1.0, np.clip(rho + move, 0.0, 1.0))      # the last age stays the last
    first = lambda d: (np.asarray(d["omega"], dtype=float)[:n, 0].reshape(n, -1).sum(axis=1) * level(d["g_n"]))
    entrants = first(shocked) / first(zero)

    people = omega * level(g_n)[flat]
    steady = np.abs(omega - np.asarray(p.omega_SS, dtype=float)).max(axis=ages) < 1e-12
    hold = int(np.argmax(steady)) if steady.any() else n - 1
    new = people.copy()
    for t in range(min(hold, n - 1)):
        arrivals = people[t + 1, 1:] - people[t, :-1] * (1.0 - rho[t, :-1])
        rate = np.divide(arrivals, people[t, 1:], out=np.zeros_like(arrivals), where=people[t, 1:] > 0)
        new[t + 1, 1:] = np.maximum(new[t, :-1] * (1.0 - new_rho[t, :-1]) + new[t, 1:] * rate, 0.0)
        new[t + 1, 0] = people[t + 1, 0] * entrants[t + 1]
    total = new.sum(axis=ages)
    new_omega = new / total[flat]
    new_omega[0] = omega[0]                                 # the first year is given, to the last digit
    new_g = g_n.copy()
    new_g[:n - 1] = total[1:] / total[:-1] - 1.0

    new_ss = new_omega[hold]
    new_g_ss = g_ss + float(np.ravel(shocked["g_n_ss"])[0]) - float(np.ravel(zero["g_n_ss"])[0])
    new_omega[hold:] = new_ss
    new_g[hold:] = g_n[hold:] + new_g_ss - g_ss
    new_imm = imm.copy()
    stay = (1.0 + new_g_ss) * new_ss[1:] - new_ss[:-1] * (1.0 - new_rho[hold:, :-1])
    new_imm[hold:, 1:] = np.divide(stay, new_ss[1:], out=np.zeros_like(stay), where=new_ss[1:] > 0)
    return {"omega": new_omega, "omega_SS": new_ss, "rho": new_rho, "imm_rates": new_imm,
            "g_n": new_g, "g_n_ss": new_g_ss}
