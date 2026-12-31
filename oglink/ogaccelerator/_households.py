"""Map one remaining lifetime from OG-Core into the compiled system."""

import numpy as np
from ogcore import household, pensions, tax
from scipy.optimize import OptimizeResult

from ._household_kernel import newton


def unsupported(p):
    """Explain a whole-run fallback. Cohort-specific checks follow in pack."""
    try:
        if p.FOC_root_method != "hybr":
            return "non-hybrid household method"
        if p.tax_func_type not in (
            "linear",
            "GS",
            "HSV",
            "DEP",
            "DEP_totalinc",
        ):
            return "tax schedule"
        if p.pension_system not in (
            "Defined Benefits",
            "US-Style Social Security",
            "Points System",
        ):
            return "pension system"
        if p.pension_earn_cap or household.fdc_active(p):
            return "earnings cap or funded contributions"
        if p.S < 2 or p.J < 1 or p.ltilde <= 2e-6:
            return "household dimensions"
        if np.ndim(p.retire) != 2 or np.any(p.retire != p.retire[0, 0]):
            return "changing retirement schedule"
        if not (np.isfinite(p.mindist_TPI) and p.mindist_TPI > 0):
            return "invalid transition tolerance"
    except (AttributeError, IndexError, TypeError, ValueError):
        return "unrecognized household parameters"
    return None


def pack(scalar, args, L):
    """Build age-ordered coefficients without changing the solver inputs."""
    if scalar:
        r, w, pt, prices, bq, rm, tr, theta, factor, ubi, j, b0, p, _ = args
        initial = b0[-2, j]
        t = 0
        etr, mtrx, mtry = (
            x[0][-1] for x in (p.etr_params, p.mtrx_params, p.mtry_params)
        )
    else:
        (
            r,
            w,
            pt,
            prices,
            bq,
            rm,
            tr,
            theta,
            factor,
            ubi,
            j,
            s,
            t,
            etr,
            mtrx,
            mtry,
            b0,
            p,
            _,
        ) = args
        initial = 0.0 if L == p.S else b0[-(s + 3), j]
    off = p.S - L
    period = slice(t, t + L)
    method = "TPI_scalar" if scalar else "TPI"
    if not scalar:
        r, w, pt, prices = r[period], w[period], pt[period], prices[period]
    us = p.pension_system == "US-Style Social Security"
    e = np.diag(household._get_e_long(p)[period, :, j], off)
    rho = np.diag(p.rho[period, :, j], off)
    chi = np.diag(p.chi_n[period], off)
    R, ny, cy, alpha, es = pensions._db_cohort_inputs(p, t, L, j)
    if not off:
        es = e
    retire = int(R[0])
    years = int(ny[0])
    if not us and not (
        0 < years <= retire < p.S
        and np.all(R == retire)
        and np.all(ny == years)
    ):
        raise ValueError("unsupported pension window")
    minimum = np.sum((1 + p.tau_c[period]) * prices * p.c_min, axis=-1)
    # Older hosts store rates only by year and income group. Newer hosts
    # can also index them by age and expose the appropriate cohort selector.
    select = getattr(tax, "payroll_tax_rate", None)
    if select is not None:
        rates = select(p, t, j, method, L, 1)
    elif np.ndim(p.tau_payroll) == 2:
        rates = p.tau_payroll[period, j]
    else:
        raise ValueError("unknown payroll schedule")
    d = np.zeros((L, 59))
    for i, a in enumerate(
        (
            r,
            w,
            pt,
            minimum,
            bq,
            rm,
            tr,
            ubi,
            e,
            rho,
            chi,
            p.labor_income_tax_noncompliance_rate[period, j],
            p.capital_income_tax_noncompliance_rate[period, j],
            p.income_tax_filer[period, j],
            rates,
            p.wealth_tax_filer[period, j],
            p.h_wealth[period],
            p.m_wealth[period],
            p.p_wealth[period],
            p.tau_bq[period],
        )
    ):
        d[:, i] = a
    # Same window as DB_1dim_loop. Pre-transition labour and the first
    # wage anchor are fixed. Other earnings vary with the labour choice.
    ages = np.arange(off, p.S)
    d[:, 20] = (
        np.where(
            ages >= retire,
            cy[off:] * alpha[off:] * np.exp(-p.g_y * (ages - retire)) / years,
            0.0,
        )
        * p.replacement_rate_adjust[period, j]
    )
    if p.pension_system == "Points System":
        # Points count the whole working life. Scale the shared earnings
        # amount once at payment. Partial lives use the same historical
        # efficiency profile as the one-dimensional PS_amount.
        years = retire
        if off:
            es = p.e[-1, :, j] if p.e.ndim == 3 else p.e[:, j]
        d[:, 20] = (
            np.where(
                ages >= retire,
                (
                    pensions.MONTHS_IN_A_YEAR
                    * p.vpoint
                    / (factor * pensions.THOUSAND)
                )
                * np.exp(-p.g_y * (ages - retire)),
                0.0,
            )
            * p.replacement_rate_adjust[period, j]
        )
    pre = 0.0
    d[:, 21] = 0.0
    for a in [] if us else range(retire - years, retire):
        coeff = es[a] * np.exp(p.g_y * (a - retire))
        if a < off:
            pre += d[0, 1] * p.n_preTP[a, j] * coeff
        else:
            d[a - off, 21] = d[a - off, 1] * coeff
    if us:
        pre = 1.0
        d[:, 21] = 0.0
        scale = theta[j] if scalar else theta
        d[:, 20] = pensions.SS_amount(
            w, np.zeros(L), scale, t, j, False, method, e, p
        )
    form = ("GS", "linear", "HSV", "DEP", "DEP_totalinc").index(
        p.tax_func_type
    )
    if p.analytical_mtrs:
        mtrx = mtry = etr
        if form in (3, 4):
            form += 2
    d[:, 58] = form
    for i, q in enumerate((etr, mtrx, mtry)):
        arr = np.asarray(q).reshape(L, -1)
        if (
            arr.shape[1]
            != {"linear": 1, "GS": 3, "HSV": 2, "DEP": 12, "DEP_totalinc": 6}[
                p.tax_func_type
            ]
        ):
            raise ValueError("Unknown coefficient layout")
        start = 22 + 12 * i
        d[:, start : start + arr.shape[1]] = arr
    scalars = np.array(
        [
            initial,
            factor,
            p.chi_b[j],
            p.beta[j],
            p.sigma,
            p.g_y,
            p.ltilde,
            p.b_ellipse,
            p.upsilon,
            scalar,
            pre,
        ],
        dtype=float,
    )
    return d, scalars


def propose(ref, x0, args, p, tol, *, scalar):
    """Return a verified candidate or defer to the original SciPy call."""
    x = np.asarray(x0, dtype=float)
    if x.ndim != 1 or x.size % 2 or not 2 <= x.size <= 2 * p.S:
        return None
    length = x.size // 2
    if scalar != (length == 1) or not np.isfinite(x).all():
        return None
    try:
        data, params = pack(scalar, args, length)
    except (
        AttributeError,
        IndexError,
        TypeError,
        ValueError,
        ArithmeticError,
    ):
        return None
    if not (np.isfinite(data).all() and np.isfinite(params).all()):
        return None
    try:
        y, f, ok, _ = newton(x, data, params, tol)
    except ArithmeticError:
        return None
    if not ok or y.shape != x.shape or f.shape != x.shape:
        return None
    if not np.isfinite(y).all() or not np.isfinite(f).all():
        return None
    if (
        np.any(y[:length] <= 0)
        or np.any(y[length:] < 0)
        or np.any(y[length:] > p.ltilde)
    ):
        return None
    # Run the host's own equations, including its penalties and pension rules.
    check = np.asarray(ref(y, *args))
    if check.shape != x.shape or not np.isfinite(check).all():
        return None
    if np.max(np.abs(check)) > min(1e-8, p.mindist_TPI):
        return None
    if np.max(np.abs(check - f)) > 1e-9:
        return None
    return OptimizeResult(x=y, fun=check, success=True)
