"""Compiled household equations for supported OG-Core specifications.

Keep the outer equilibrium and initial guesses in OG-Core. For a fixed
retirement/earnings window, lifetime earnings enter the pension through one
scalar. At fixed earnings the Euler system has half-bandwidth three in
age order. Restore the scalar's effect with a rank-one linear solve.
"""

import numpy as np
from numba import njit


@njit(cache=True, error_model="numpy")
def mtr(y, a, b, c):
    return a * (1.0 - y ** (-b - 1.0) * (y ** (-b) + c) ** ((-1.0 - b) / b))


@njit(cache=True, error_model="numpy")
def dmtr(y, a, b, c):
    base = y ** (-b)
    return (a - mtr(y, a, b, c)) * (1.0 + b) * c / (y * (base + c))


@njit(cache=True, error_model="numpy")
def rate(X, Y, form, coefs, marginal, capital=False):
    y = X + Y
    a, b, c = coefs[:3]
    if form == 1:
        return a, 0.0, 0.0
    if form == 2:
        t = 1.0 - a * (1.0 - b if marginal else 1.0) * y ** (-b)
        slope = b * (1.0 - t) / y
        return t, slope, slope
    if form == 4 or form == 6:
        # Total-income DEP. Analytical marginal rates require the
        # second derivative of the effective rate in the Newton matrix.
        A, B, high, low, offset, shift = coefs[:6]
        h = A * y * y + B * y
        g = 2 * A * y + B
        den = 1 + h
        value = low + (high - low) * h / den + offset + shift
        slope = (high - low) * g / den**2
        if form == 6 and marginal:
            curvature = (high - low) * (2 * A / den**2 - 2 * g * g / den**3)
            return (
                value + y * slope,
                2 * slope + y * curvature,
                2 * slope + y * curvature,
            )
        return value, slope, slope
    if form == 3 or form == 5:
        A, B, C, D, mx, my, h, lx, ly, sx, sy, shift = coefs
        u = A * X**2 + B * X
        v = C * Y**2 + D * Y
        tx = (mx - lx) * u / (u + 1.0) + lx + sx
        ty = (my - ly) * v / (v + 1.0) + ly + sy
        product = tx**h * ty ** (1.0 - h)
        dx = (
            h * product / tx * (mx - lx) * (2.0 * A * X + B) / (u + 1.0) ** 2
            if h != 0.0
            else 0.0
        )
        dy = (
            (1.0 - h)
            * product
            / ty
            * (my - ly)
            * (2.0 * C * Y + D)
            / (v + 1.0) ** 2
            if h != 1.0
            else 0.0
        )
        if form == 5 and marginal:
            # M_i = E + (X+Y) E_i. Keep the cross derivative E_xy.
            gx, gy = 2 * A * X + B, 2 * C * Y + D
            tx1 = (mx - lx) * gx / (u + 1) ** 2
            ty1 = (my - ly) * gy / (v + 1) ** 2
            tx2 = (mx - lx) * (
                2 * A / (u + 1) ** 2 - 2 * gx * gx / (u + 1) ** 3
            )
            ty2 = (my - ly) * (
                2 * C / (v + 1) ** 2 - 2 * gy * gy / (v + 1) ** 3
            )
            dxx = (
                h * product * (tx2 / tx + (h - 1) * (tx1 / tx) ** 2)
                if h != 0
                else 0.0
            )
            dyy = (
                (1 - h) * product * (ty2 / ty - h * (ty1 / ty) ** 2)
                if h != 1
                else 0.0
            )
            dxy = (
                h * (1 - h) * product * (tx1 / tx) * (ty1 / ty)
                if h != 0 and h != 1
                else 0.0
            )
            if capital:
                return (
                    product + shift + y * dy,
                    dx + dy + y * dxy,
                    2 * dy + y * dyy,
                )
            return (
                product + shift + y * dx,
                2 * dx + y * dxx,
                dy + dx + y * dxy,
            )
        return product + shift, dx, dy
    if marginal:
        slope = dmtr(y, a, b, c)
        return mtr(y, a, b, c), slope, slope
    etr = (a * (y - (y ** (-b) + c) ** (-1.0 / b))) / y
    slope = (mtr(y, a, b, c) - etr) / y
    return etr, slope, slope


@njit(cache=True, error_model="numpy")
def equations(x, data, params, A, B=None, v=None):
    b0, factor, chi, beta, sigma, gy, cap, ell, u, scalar, _pre = params
    L = len(x) // 2
    out = np.empty(2 * L)
    growth = np.exp(gy)
    disc = np.exp(-sigma * gy)
    next_mu = next_der = 0.0
    for i in range(L - 1, -1, -1):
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
            chi_n,
            labnc,
            capnc,
            fil,
            pay,
            wfil,
            h,
            m,
            pw,
            tbq,
            benefit,
            _weight,
        ) = data[i, :22]
        form = data[i, 58]
        assets = b0 if i == 0 else x[i - 1]
        n = x[i + L]
        earned = w * e * n
        capital = r * assets
        X = earned * factor
        Y = capital * factor
        y = X + Y
        nc = (X * labnc + Y * capnc) / y
        etr, ex, ey = rate(X, Y, form, data[i, 22:34], False)
        ml, mlx, mly = rate(X, Y, form, data[i, 34:46], True)
        mk, mkx, mky = rate(X, Y, form, data[i, 46:58], True, True)
        ti = etr * (1.0 - nc) * fil * (capital + earned)
        denom = h * assets + m
        ew = (pw * h * assets) / denom * wfil
        mw = (ew * 2.0 - h**2 * pw * assets**2 / denom**2) * wfil
        taxes = (
            ti + pay * earned - benefit * A + tbq * bq + ew * assets - tr - ubi
        )
        cons = (
            (1.0 + r) * assets
            + earned
            + bq
            + rm
            - taxes
            - x[i] * growth
            - minimum
        ) / pt
        if cons < 0.003:
            slope = -sigma * 0.003 ** (-sigma - 1.0)
            mu = slope * cons + (0.003 ** (-sigma) - slope * 0.003)
        else:
            mu = cons ** (-sigma)
        err = mu * (1.0 / pt)
        if i + 1 < L:
            err -= (
                beta
                * (1.0 - rho)
                * next_der
                * next_mu
                * (1.0 / data[i + 1, 2])
                * disc
            )
        err -= rho * disc * chi * x[i] ** (-sigma)
        next_mu = mu
        next_der = 1.0 + r - r * (mk * (1.0 - capnc) * fil) - mw
        z = min(max(n, 1e-6), cap - 1e-6)
        gap = 1.0 - (z / cap) ** u
        md = ell / cap * (z / cap) ** (u - 1.0) * gap ** ((1.0 - u) / u)
        mdprime = md * (u - 1.0) / (z * gap)
        if z != n:
            md += md * (u - 1.0) / (z * gap) * (n - z)
        lab = (
            mu * (1.0 / pt) * w * (1.0 - pay - ml * (1.0 - labnc) * fil) * e
            - md * chi_n
        )
        if B is not None:
            # Differentiate actual tax liability. The fitted marginal
            # schedules used for optimality need not equal this derivative.
            q = 2 * i
            slope_mu = -sigma * max(cons, 0.003) ** (-sigma - 1.0) / pt**2
            dcap = (ey * y * (1.0 - nc) + etr * (1.0 - capnc)) * fil
            dlab = (ex * y * (1.0 - nc) + etr * (1.0 - labnc)) * fil
            we = w * e
            ewprime = pw * h * m / denom**2 * wfil
            mwprime = (
                2.0 * ewprime - 2.0 * h * h * pw * assets * m / denom**3
            ) * wfil
            wage = we * (1.0 - pay - ml * (1.0 - labnc) * fil)
            dl = -we * 1.0 * (1.0 - labnc) * fil * factor
            dk = -r * 1.0 * (1.0 - capnc) * fil * factor
            beq = sigma * rho * disc * chi * x[i] ** (-sigma - 1.0)
            B[q, 3] += beq
            B[q + 1, 3] -= chi_n * mdprime
            v[q] += slope_mu * benefit
            v[q + 1] += wage * slope_mu * benefit
            back = beta * (1.0 - data[i - 1, 9]) * disc if i else 0.0
            if i:
                v[q - 2] -= back * next_der * slope_mu * benefit
            for idx in range(3):
                if idx == 0:
                    if i == 0:
                        continue
                    col = q - 2
                    dc = 1.0 + r - r * dcap - ew - assets * ewprime
                    dy = r
                elif idx == 1:
                    col = q
                    dc = -growth
                    dy = 0.0
                else:
                    col = q + 1
                    dc = we * (1.0 - pay - dlab)
                    dy = we
                common = slope_mu * dc
                B[q, 3 + col - q] += common
                B[q + 1, 2 + col - q] += common * wage + mu / pt * dl * dy * (
                    mlx if idx == 2 else mly
                )
                if i:
                    dret = dk * dy * (mkx if idx == 2 else mky) - (
                        mwprime if idx == 0 else 0.0
                    )
                    B[q - 2, 5 + col - q] -= back * (
                        next_der * common + mu / pt * dret
                    )
        if scalar:
            if n <= 0 or n >= 1:
                lab += 1e12
            if x[i] <= 0:
                err += 1e12
        else:
            if n < 0 or n > cap:
                lab += 1e12
            if x[i] <= 0:
                lab += 1e12
            if x[i] < 0:
                lab += 1e12
        out[i] = err
        out[L + i] = lab
    return out


@njit(cache=True)
def earnings(x, data, p):
    L = len(x) // 2
    a = p[-1]
    for i in range(L):
        a += x[L + i] * data[i, 21]
    return a


@njit(cache=True)
def residual(x, data, p):
    return equations(x, data, p, earnings(x, data, p))


@njit(cache=True, error_model="numpy")
def valid_step(dx, fx, band, u, data):
    """Check every row of (B + u q.T) dx = -F before line search."""
    m = len(dx)
    L = m // 2
    dot = 0.0
    mag = 0.0
    for i in range(L):
        term = data[i, 21] * dx[L + i]
        dot += term
        mag += abs(term)
    # Guard against cancellation. This is a backward-error screen.
    threshold = 64.0 * (m + 1) * np.finfo(np.float64).eps
    for row in range(m):
        f = fx[(row % 2) * L + row // 2]
        error = f + u[row] * dot
        size = abs(f) + abs(u[row]) * mag
        for col in range(max(0, row - 3), min(m, row + 4)):
            term = band[row, 3 + col - row] * dx[(col % 2) * L + col // 2]
            error += term
            size += abs(term)
        if not np.isfinite(error) or not np.isfinite(size):
            return False
        if abs(error) > threshold * size:
            return False
    return True


@njit(cache=True, error_model="numpy")
def direction(x, fx, data, p):
    """Analytic banded Jacobian and rank-one retirement correction."""
    m = len(x)
    L = m // 2
    B = np.zeros((m, 10))
    v = np.zeros(m)
    equations(x, data, p, earnings(x, data, p), B, v)
    band = B.copy()
    u = v.copy()
    xp = x.copy()
    rhs = np.empty(m)
    for i in range(m):
        rhs[i] = -fx[(i % 2) * L + i // 2]
    for k in range(m):
        pivot = k
        for i in range(k + 1, min(k + 4, m)):
            if abs(B[i, 3 + k - i]) > abs(B[pivot, 3 + k - pivot]):
                pivot = i
        if pivot != k:
            for c in range(k, min(m, k + 7)):
                B[k, c - k + 3], B[pivot, c - pivot + 3] = (
                    B[pivot, c - pivot + 3],
                    B[k, c - k + 3],
                )
            rhs[k], rhs[pivot] = rhs[pivot], rhs[k]
            v[k], v[pivot] = v[pivot], v[k]
        if B[k, 3] == 0 or not np.isfinite(B[k, 3]):
            return rhs, False
        for i in range(k + 1, min(k + 4, m)):
            f = B[i, 3 + k - i] / B[k, 3]
            if f != 0:
                for c in range(k + 1, min(m, k + 7)):
                    B[i, c - i + 3] -= f * B[k, c - k + 3]
                rhs[i] -= f * rhs[k]
                v[i] -= f * v[k]
    top = 0.0
    bot = 1.0
    for k in range(m - 1, -1, -1):
        for c in range(k + 1, min(m, k + 7)):
            rhs[k] -= B[k, c - k + 3] * rhs[c]
            v[k] -= B[k, c - k + 3] * v[c]
        rhs[k] /= B[k, 3]
        v[k] /= B[k, 3]
        if k % 2:
            top += data[k // 2, 21] * rhs[k]
            bot += data[k // 2, 21] * v[k]
    if abs(bot) < 1e-12 or not np.isfinite(bot):
        return rhs, False
    for k in range(m):
        xp[(k % 2) * L + k // 2] = rhs[k] - v[k] * (top / bot)
    return xp, valid_step(xp, fx, band, u, data)


@njit(cache=True, error_model="numpy")
def newton(x, data, p, tol):
    f = residual(x, data, p)
    for iteration in range(50):
        norm = np.sum(f * f)
        if not np.isfinite(norm):
            break
        dx, ok = direction(x, f, data, p)
        if not ok:
            break
        t = 1.0
        for _ in range(30):
            trial = x + t * dx
            ft = residual(trial, data, p)
            if np.sum(ft * ft) <= (1.0 - 1e-4 * t) * norm:
                break
            t *= 0.5
        else:
            return x, f, norm < 1e-20, iteration + 1
        step = np.max(np.abs(trial - x))
        x, f = trial, ft
        if step <= tol * max(1.0, np.max(np.abs(x))):
            return x, f, np.max(np.abs(f)) < 1e-9, iteration + 1
    return x, f, False, iteration + 1
