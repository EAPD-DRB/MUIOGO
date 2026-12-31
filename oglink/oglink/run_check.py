"""After the policy run: did the economy receive what CLEWS sent?

Four questions decide whether a run is valid. A "no" means its numbers must not be used:
  0. Does every dollar CLEWS sent reach an industry, and there capital or workers?
  1. Did the model use the link's settings? Every industry's output must follow from the machines, workers and
     public works it uses, with the technology the link gave it, in every year.
  2. Do workers and capital get what that technology says? The wage bill must match the labour share.
  3. Do the model's own accounts close?

Then it shows the price of electricity: what CLEWS asked for, what the model gave, and why they differ. Some
difference is right. Wages and interest rates move, and people buy less of what is dearer; that is what the
economy model is for. ``[check]`` marks a difference that a person should look at.
"""
from __future__ import annotations

import numpy as np

from .fixes import REPORT, SOLVE_BASELINE_AGAIN, fix

UNSETTLED = ("the OG solve did not settle; see solve.log in the run's reform folder. A policy this large may need the "
             "country's solver settings changed")
SAME = 1e-6                     # two ways to compute one number: rounding
SOLVED = 10                     # the OG model stops when it is near enough (mindist_TPI); wages, prices and sales add up to a few times that
ACCOUNTS = 1e-3                 # the largest hole in the model's accounts, as a part of output
NEEDS = ("Y", "Y_m", "K_m", "L_m", "p_m", "w", "K_g")


def _by_year(x, T):
    x = np.asarray(x, dtype=float)
    return np.tile(x, (T, 1)) if x.ndim == 1 else x[:T]


def _flat(x, T):
    return np.asarray(x, dtype=float).reshape(len(x), -1)[:T, 0]


def _state(tpi, p_shares, T):
    """Prices, quantities and what each unit of labour and capital costs, by year (and industry)."""
    g = p_shares[0]
    s = {k: np.asarray(tpi[k], dtype=float)[:T].reshape(T, -1) for k in ("Y_m", "K_m", "L_m", "p_m")}
    s["w"], s["K_g"] = _flat(tpi["w"], T)[:, None], _flat(tpi["K_g"], T)[:, None]
    s["rent"] = g * s["p_m"] * s["Y_m"] / s["K_m"]
    return s


def _price(Z, shares, Y, K_g, rent, w):
    """The price an industry needs to pay its bills, from its technology and what it pays for its inputs."""
    g, gg, lab = shares
    with np.errstate(divide="ignore", invalid="ignore"):
        public = np.where(gg > 0, (Y / K_g) ** gg, 1.0)
    return (public * (rent / g) ** g * (w / lab) ** lab / Z) ** (1.0 / (1.0 - gg))


def check(ctx) -> dict:
    """Judge the solved policy run. Prints what it finds and logs it; ``ctx.extras["not_valid"]`` lists what is
    wrong."""
    p, b, r, money = ctx.og_reform, ctx.base_tpi, ctx.reform_tpi, ctx.extras["money"]
    T, start = int(p.T), int(ctx.country.scenario.og_start_year)
    wrong, record, bills = [], {}, money["bills"]
    if bills.by_year:
        gap = float(np.nanmax(np.abs((bills.capital + bills.workers - bills.extra - bills.sold).sum(axis=1))))
        record["largest_gap_musd"] = gap
        if gap > SAME * max(1.0, float(np.nanmax(np.abs(bills.extra)) + np.nanmax(np.abs(bills.sold)))):
            wrong.append(fix(f"up to {gap:,.1f} million dollars a year reached neither capital nor workers", REPORT))
    lack = [k for k in NEEDS if k not in b or k not in r]
    if lack or not np.allclose(p.epsilon, 1.0):
        why = f"the solved runs lack {lack}" if lack else "an industry's technology is not Cobb-Douglas"
        print("[check] " + fix(f"the run could not be checked: {why}", SOLVE_BASELINE_AGAIN if lack else
                               "this check needs industries with epsilon = 1; compare the prices by hand"))
        ctx.extras["not_valid"] = wrong
        return ctx.log("run_check", skipped=True, reason=why)
    names = ctx.industry_names or [f"industry {m}" for m in range(int(p.M))]

    def shares(g, gg):
        g, gg = _by_year(g, T), _by_year(gg, T)
        return g, gg, 1.0 - g - gg
    new = shares(p.gamma, p.gamma_g)
    old = shares(bills.g, bills.gg) if bills.by_year else new
    now, base = _state(r, new, T), _state(b, old, T)
    bad = [k for k, x in now.items() if not np.all(np.isfinite(x)) or np.min(x) <= 0]
    if bad:
        wrong.append(fix(f"the policy run has values that are not above zero: {bad}", UNSETTLED))
    else:
        g, gg, lab = new
        Z = _by_year(p.Z, T)
        made = Z * now["K_m"] ** g * now["K_g"] ** gg * now["L_m"] ** lab
        near = max(SAME, SOLVED * float(getattr(ctx.country, "mindist_tpi", 1e-5)))
        for text, limit, gap in (("output does not follow from the technology the link sent", SAME, made / now["Y_m"] - 1.0),
                                 ("the wage bill does not match the labour share", near,
                                  lab * now["p_m"] * now["Y_m"] / (now["w"] * now["L_m"]) - 1.0)):
            worst = np.unravel_index(int(np.argmax(np.abs(gap))), gap.shape)
            record["largest_gap_" + ("technology" if "output" in text else "wages")] = float(abs(gap[worst]))
            if abs(gap[worst]) > limit:
                wrong.append(fix(f"{text}: {names[worst[1]]} in {start + worst[0]} is off by {100 * gap[worst]:.2g}%",
                                 "the policy run and the base run may come from different versions of the OG model: "
                                 + SOLVE_BASELINE_AGAIN))
    if "resource_constraint_error" in r:
        hole = float(np.max(np.abs(np.asarray(r["resource_constraint_error"])[:T].reshape(T, -1)[:, 0]
                                   / _flat(r["Y"], T))))
        record["largest_hole_in_accounts"] = hole
        if not hole <= ACCOUNTS:
            wrong.append(fix(f"the OG model's accounts do not close: off by {100 * hole:.2g}% of output", UNSETTLED))
    ctx.extras["not_valid"] = wrong
    print("Is the run valid? " + ("NO:\n  - " + "\n  - ".join(wrong) if wrong else
                                  "Yes: the model used what CLEWS sent, and its accounts close"))
    if not bad:
        record.update(_electricity_price(ctx, new, now, base, names, start, T))
        record.update(_size(ctx, money, r, b, start, T))
        record.update(_plants(ctx, r, b, start, T))
        record.update(_money(ctx, r, start, T))
    return ctx.log("run_check", valid=not wrong, wrong=wrong, **record)


def _marks(ctx, start, T):
    last = min(start + T - 1, int(ctx.extras["clews_change"].total.index.max()))
    return [y for y in range(start, last + 1) if y == start or y % 10 == 0]


def _electricity_price(ctx, new, now, base, names, start, T):
    """Asked, given and why, for the electricity industry (or the one CLEWS moves most)."""
    p, bills = ctx.og_reform, ctx.extras["money"]["bills"]
    con = ctx.concordance
    m = con.energy_industry_index if con is not None and con.energy_industry_index is not None else int(
        np.argmax(np.abs(bills.dearer - 1.0).max(axis=0)))
    pick = lambda s: {k: x[:, m if x.shape[1] > 1 else 0] for k, x in s.items()}
    now, base = pick(now), pick(base)
    shares, Z = tuple(x[:, m] for x in new), _by_year(p.Z, T)[:, m]
    asked, given = bills.dearer[:, m], now["p_m"] / base["p_m"]
    planned = base["Y_m"] * (1.0 + bills.units_sold()[:, m])
    # from the plan to the outcome, one step at a time: each step moves one thing to its value in the policy run
    state = dict(Y=planned, K_g=base["K_g"], rent=base["rent"], w=base["w"])
    steps, before = {}, _price(Z, shares, **state)
    # what the user's own reform of the OG model does to the technology itself (one everywhere without such a reform)
    was = [x[:, m] for x in (bills.Z[:T], *((bills.g[:T], bills.gg[:T]) if bills.by_year else (new[0], new[1])))]
    own = [_by_year(bills.start[k], T)[:, m] if bills.by_year or k == "Z" else x for k, x in zip(("Z", "gamma", "gamma_g"), was)]
    price = lambda Z, g, gg: _price(Z, (g, gg, 1.0 - g - gg), **{**state, "Y": base["Y_m"]})
    own = np.ones(T) if all(np.array_equal(a, b) for a, b in zip(was, own)) else price(*own) / price(*was)
    steps["your own change of the OG model"] = own
    steps["public works do not grow with it"] = before / base["p_m"] / asked / own
    for name, change in (("wages", dict(w=now["w"])), ("cost of capital", dict(rent=now["rent"])),
                         ("it sells less or more than planned", dict(Y=now["Y_m"], K_g=now["K_g"]))):
        state.update(change)
        after = _price(Z, shares, **state)
        steps[name], before = after / before, after
    marks = _marks(ctx, start, T)
    row = lambda x: {y: round(100 * (float(x[y - start]) - 1.0), 2) for y in marks}
    table = {"CLEWS asks for": row(asked), "the model gives": row(given)}
    table.update({f"  because of: {k}": row(x) for k, x in steps.items() if np.abs(x - 1).max() > 5e-5})
    print(f"The price of {names[m]}, change in %" + " " * max(1, 28 - len(names[m]))
          + "".join(f"{y:>9}" for y in marks))
    for k, x in table.items():
        print(f"  {k:46}" + "".join(f"{v:9.2f}" for v in x.values()))
    far = [y for y in marks if abs(given[y - start] - asked[y - start]) > max(0.01, 0.5 * abs(asked[y - start] - 1))]
    if far:
        print(f"  [check] in {far} the model's price is far from what CLEWS asks for. The lines above say why")
    return {"price": table, "price_far_from_clews": far}


def _plants(ctx, r, b, start, T):
    """The capital the plan needs beside the extra capital the electricity industry ends up with. It ends with less when
    dearer electricity sells less than CLEWS plans for."""
    asked = next((s.get("plants_the_economy_is_asked_to_hold_musd") for s in ctx.provenance
                  if s["channel"] == "price_of_money"), None)
    con = ctx.concordance
    if not asked or con is None or con.energy_industry_index is None or not any(
            s["channel"] == "power_capital" and not s.get("skipped") for s in ctx.provenance):
        return {}
    from .connections import Economy
    m, unit = con.energy_industry_index, np.asarray(Economy(ctx).per_model_unit)
    extra = (np.asarray(r["K_m"])[:T, m] - np.asarray(b["K_m"])[:T, m]) * unit[:T]
    got = {y: round(float(extra[y - start])) for y in _marks(ctx, start, T)}
    asked = {int(y): round(float(v)) for y, v in asked.items() if int(y) in got}
    if set(asked) == set(got):
        print("  " + f"{'extra plants and lines CLEWS needs, million':46}" + "".join(f"{asked[y]:9,.0f}" for y in got))
        print("  " + f"{'extra capital the industry ends up with':46}" + "".join(f"{v:9,.0f}" for v in got.values()))
    return {"power_capital_asked_musd": asked, "power_capital_solved_musd": got}


def _size(ctx, money, r, b, start, T):
    """The effect on GDP beside the cost CLEWS sent. They need not be equal, but they should be of one size."""
    from . import connections, measures
    marks = _marks(ctx, start, T)
    sent = 100 * money["extra_by_industry"].sum(axis=1) / money["gdp"]
    tax, adults = connections._before(ctx).tau_c, connections.adults_ratio(ctx)[:T]
    change = lambda x: 100 * (measures.gdp(x, b, tax, T) / measures.gdp(b, b, tax, T) - 1.0)
    gdp = 100 * ((1 + change(r) / 100) * adults - 1)
    pick = lambda x: {y: round(float(x[y - start]), 3) for y in marks}
    print("  " + f"{'cost CLEWS sent, % of GDP':46}" + "".join(f"{v:9.3f}" for v in pick(sent).values()))
    print("  " + f"{'change in GDP at constant prices, %':46}" + "".join(f"{v:9.3f}" for v in pick(gdp).values()))
    out = {"cost_sent_pct_gdp": pick(sent), "gdp_change_pct": pick(gdp)}
    if ctx.start_tpi is not None:                       # the user's own reform of the OG model, solved without the link
        alone = pick(change(ctx.start_tpi))
        print("  " + f"{'  the OG reform alone, without CLEWS':46}" + "".join(f"{v:9.3f}" for v in alone.values()))
        out["og_reform_alone_gdp_change_pct"] = alone
    return out


def _money(ctx, r, start, T):
    """Money that changed hands in the solved run, next to what CLEWS sent: on people's bills, and through the budget."""
    out = {}
    for m in ctx.extras.get("money_moved", []):
        if any(k not in r for k in ("p_i", "C_i", "Y")):
            break
        unit = m["e"].per_model_unit
        bought = np.asarray(r["p_i"])[:T] * np.asarray(r["C_i"])[:T]
        bills = (m["rise"][:T] * bought).sum(axis=1) * unit
        budget, borrowed = np.zeros(T), False
        for part in m["parts"].values():
            borrowed = borrowed or not part
            if "of_output" in part:
                budget = budget + part["of_output"][:T] * _flat(r["Y"], T) * unit
            elif "rate" in part:
                budget = budget - part["rate"][:T] * bought.sum(axis=1) * unit
        years = _marks(ctx, start, T)
        print(f"Money moved, million dollars a year: {m['name']}. As CLEWS counts it / added to people's bills / given to "
              f"people through '{m['how']}' (below zero: taken)"
              + (". Bills move by more than the cost, because sales tax is charged on it" if m.get("with_sales_tax") else ""))
        for y in years:
            print(f"  {y}  {m['sent'][y - start]:9,.0f} {bills[y - start]:9,.0f} {budget[y - start]:9,.0f}")
        size, n = np.nanmax(np.abs(m["sent"])), years[-1] - start + 1
        if not borrowed:                                        # what is borrowed is not taken from anybody that year
            worst = int(np.argmax(np.abs(budget - m["sent"])[:n]))
            if abs(budget[worst] - m["sent"][worst]) > 0.05 * size:
                print("  [check] " + fix(f"in {start + worst} the budget moves {budget[worst]:,.0f} and CLEWS asked for "
                                         f"{m['sent'][worst]:,.0f}", "the policy changes the size of the economy or of what people "
                                         "buy by more than 5%; read the results with that in mind"))
        out[m["name"]] = {y: [round(float(x[y - start]), 1) for x in (m["sent"], bills, budget)] for y in years}
    return {"money_moved_musd": out} if out else {}
