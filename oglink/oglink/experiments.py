"""Named experiments: each is a plain function ``exp(ctx, solve)`` that calls channels in order and
calls ``solve(ctx)`` at the point the reform is solved. Pre-solve channels (clews->og, policy) run
before solve(ctx); og->clews ``emit_`` channels run after. Run one with:
    python -m oglink run <name>     (see `python -m oglink list`).
The data SOURCE for each channel (a controlled number, the CLEWS cost index / levelized cost, GBD) is visible
right here in the call -- not encoded in the name.
"""
from __future__ import annotations

import numpy as np

from . import channels, connections, signals


def _energy_share(ctx):
    """Electricity's share of the OG energy good: its io_matrix cell over the sum of that good's row.
    The row sum matters because OG-PHL and OG-ETH scale every row by one constant to choose the goods'
    units, so the cell alone is not a share. None if the country can't isolate electricity (a required port is unresolved) -- the dependent
    energy_price channel will then skip, so the None is never consumed."""
    p = ctx.og_reform
    con = ctx.concordance
    if con is None or con.energy_good_index is None or con.energy_industry_index is None:
        return None
    row = np.asarray(p.io_matrix, dtype=float)[con.energy_good_index]
    return float(row[con.energy_industry_index] / row.sum())


def _electricity_intensity(ctx):
    """The M-vector phi_j (electricity's input-cost share per industry) for the Option-A' cost-push,
    read LINK-SIDE from the country package's SAM + PROD_DICT (no package import). None if the registry,
    SAM, or PROD_DICT is unavailable, or the vector does not align to the model's M -> the cost_push
    channel then skips. Degrades to None rather than breaking the run -- but an UNEXPECTED failure (as
    opposed to a plain absence) is recorded to provenance first: the intermediate cost-push carries ~73%
    of the electricity-price transmission, so a silent loss of it (e.g. a registry/SAM path that broke on
    the port) must show up in the manifest, not quietly understate the result."""
    from . import aggregation, discovery, registry
    try:
        src = registry.package_source_dir(registry.lookup(ctx.country, require_env=False))
        sam = discovery._read_sam(src)
        prod, _cons = discovery.read_package_dicts(src)
    except Exception as e:  # noqa: BLE001 -- resolution broke; keep the run alive, but SAY the leg was lost
        ctx.log("electricity_intensity_unavailable", provenance_only=True,
                reason=f"{type(e).__name__}: {e}",
                note="cost-push phi source failed to resolve -- intermediate leg SKIPPED (result understated)")
        return None
    if sam is None or not prod:                  # genuine absence (no SAM / no PROD_DICT): expected clean skip
        return None
    try:
        phi = aggregation.input_intensity(sam, prod)
    except Exception as e:  # noqa: BLE001 -- an odd SAM must not break the run, but must not vanish silently
        ctx.log("electricity_intensity_unavailable", provenance_only=True,
                reason=f"{type(e).__name__}: {e}",
                note="cost-push phi could not be computed from the SAM -- intermediate leg SKIPPED")
        return None
    return phi if phi.shape == (int(ctx.og_reform.M),) else None


def _activity(ctx, driver="Y_m"):
    con = ctx.concordance
    idx = None if con is None else (
        con.energy_industry_index if driver == "Y_m" else con.energy_good_index)
    if idx is None:                      # electricity not isolable -> emit_energy_demand will skip
        return None
    return signals.activity_ratio(ctx.base_tpi, ctx.reform_tpi, driver=driver, og_index=idx)


def _public_capex(ctx, *, scale=1.0, smooth_years=1):
    c, p = ctx.country, ctx.og_reform
    return signals.public_capex_pct_gdp(c.scenario.base_dir, c.scenario.reform_dir, c,
                                        og_start_year=c.scenario.og_start_year, T=p.T,
                                        scale=scale, smooth_years=smooth_years)


def _apply_energy_composite(ctx, elec_price_ratio):
    """Apply BOTH halves of an electricity-price change -- the ``energy_full`` transmission shared by the
    controlled comparison and the live ``coupled`` run:
      - INTERMEDIATE cost-push: ``energy_cost_push`` weighted by SAM input-share phi_j, with electricity's
        OWN self-use ZEROED so it doesn't double-count the wedge below;
      - FINAL consumption: a RECYCLED ``energy_price`` wedge on the energy good, diluted to electricity's
        value-share of it (1 + share*(ratio-1)).
    ``elec_price_ratio`` is the UN-diluted electricity reform/base price ratio -- a scalar (controlled +20%)
    or a per-period path (the CLEWS 'auto' source). COUPLABILITY-GATED: when the country can't isolate
    electricity as its own industry AND good, both legs are ill-defined, so the composite skips cleanly."""
    con = ctx.concordance
    if con is None or con.energy_industry_index is None or con.energy_good_index is None:
        return ctx.log("energy_price_composite", skipped=True, reason="electricity not isolable -- skipped")
    phi = _electricity_intensity(ctx)                 # None (no SAM) -> cost-push leg skips; wedge still fires
    if phi is not None:
        phi = np.array(phi, dtype=float)
        phi[con.energy_industry_index] = 0.0          # self-use carried by the final wedge, not here
    channels.energy_cost_push(ctx, price_ratio=elec_price_ratio, electricity_intensity=phi)
    wedge = 1.0 + _energy_share(ctx) * (np.asarray(elec_price_ratio, dtype=float) - 1.0)
    channels.energy_price(ctx, price_ratio=wedge, recycle_revenue_to_transfers=True)
    return None


def _auto_price_ratio(ctx):
    """The country's ACTUAL electricity reform/base price-ratio path from CLEWS ('auto': the
    cost-of-electricity workbook if present, else the LEVELIZED cost reconstructed from the raw MUIOGO
    cost/production CSVs). UN-diluted (share=1.0). This is the real price change, NOT an illustrative
    stimulus -- the single source of the electricity price used by ``coupled`` and every real energy
    result here. The marginal (shadow-price) source is NEVER auto-selected (it is degenerate); it is an
    explicit opt-in. The RESOLVED source (workbook vs lcoe, and which files) is logged into the run's
    provenance/manifest -- 'auto' must never leave the choice invisible."""
    con = ctx.concordance
    if con is None or con.energy_good_index is None:
        # Electricity not isolable for this country -> every consumer of this ratio skips anyway, so do
        # NOT read the CLEWS price source at all: it is evaluated EAGERLY at the call sites (before the
        # channels' own gates), and a messy-but-irrelevant EBb4 (e.g. several ELC* commodities with
        # electricity_fuel unset) must not crash a run whose energy legs are skipping.
        return None
    c, p = ctx.country, ctx.og_reform
    resolved = {}
    ratio = signals.energy_price_ratio("auto", base_dir=c.scenario.base_dir, reform_dir=c.scenario.reform_dir,
                                       share=1.0, og_start_year=c.scenario.og_start_year,
                                       n=np.asarray(p.tau_c).shape[0], fuel=c.electricity_fuel,
                                       busbar=getattr(c, "busbar_electricity", None), resolved=resolved)
    if resolved:
        ctx.log("energy_price_source", provenance_only=True,
                note="price-source resolution (provenance, not a channel)", **resolved)
    return ratio


# --- single-channel experiments -------------------------------------------------

def energy_price(ctx, solve):
    """The energy-price demand-response channel at PHL's REAL electricity price (CLEWS 'auto' levelized), via
    the consumption-tax wedge (no recycling, c_min=0). PHL's real price is near-flat, so a small effect."""
    channels.energy_price(ctx, price_ratio=_auto_price_ratio(ctx))
    solve(ctx)


# --- the three energy-price TRANSMISSIONS, same controlled +20% stimulus (for the comparison) -----
# tau_c wedge = ``energy_price`` above (consumption-tax wedge); the two below route the SAME +20%
# electricity-price change through PRODUCTION instead. See experiments/run_energy_price_comparison.py.

def energy_price_tfp(ctx, solve):
    """Option A: a controlled +20% electricity price via the electricity industry's TFP (Z), so OG-Core
    produces the price endogenously and propagates it through its own Leontief io_matrix + GE feedback."""
    channels.energy_price_tfp(ctx, price_ratio=1.20)
    solve(ctx)


def energy_cost_push(ctx, solve):
    """Option A': a controlled +20% electricity price as an inter-industry cost-push -- a per-industry
    TFP haircut weighted by electricity's input-cost share phi_j (from the SAM). Reduced-form proxy."""
    channels.energy_cost_push(ctx, price_ratio=1.20, electricity_intensity=_electricity_intensity(ctx))
    solve(ctx)


def energy_cost_push_real(ctx, solve):
    """The inter-industry cost-push half at the country's REAL CLEWS electricity price.

    `energy_cost_push` applies a controlled +20% so the transmission can be studied in
    isolation; it deliberately ignores what CLEWS actually produced. That makes it
    unusable as a decomposition component of `coupled`, which drives BOTH halves of the
    energy_full composite from `_auto_price_ratio`. This is the missing piece: the same
    cost-push channel, at the real ratio, so `coupled` can be attributed as
    cost-push + recycled household wedge + investment + carbon + health.
    """
    channels.energy_cost_push(ctx, price_ratio=_auto_price_ratio(ctx),
                              electricity_intensity=_electricity_intensity(ctx))
    solve(ctx)


def energy_price_tfp_real(ctx, solve):
    """Option A at the REAL CLEWS price: the electricity industry's TFP (Z) route.

    The stock `energy_price_tfp` uses a controlled +20% as a comparison stimulus. This
    runs the same transmission on what CLEWS actually produced.
    """
    channels.energy_price_tfp(ctx, price_ratio=_auto_price_ratio(ctx))
    solve(ctx)


def energy_full_real(ctx, solve):
    """The energy_full composite (cost-push + recycled wedge) at the REAL CLEWS price.

    This is the energy half of `coupled` in isolation -- same transmission, same ratio,
    without investment, carbon or health. The stock `energy_full` uses a controlled +20%.
    """
    _apply_energy_composite(ctx, _auto_price_ratio(ctx))
    solve(ctx)


def energy_full(ctx, solve):
    """Composite (A' cost-push + recycled final-good wedge): BOTH halves of the same +20% electricity
    price that the single mechanisms each miss. The PHL SAM splits electricity ~73% intermediate / 25%
    final, so the true response needs both:
      - INTERMEDIATE (cost-push): energy_cost_push with phi_j, but electricity's OWN self-use is ZEROED
        so it does not double-count the household wedge below. This is the contractionary, wage-bearing
        macro channel (the correct GDP sign).
      - FINAL (consumption): the recycled energy_price wedge raises the energy consumption good by
        electricity's value-share of it (the regressive cost-of-living incidence).
    Reduced-form -- two stacked proxies for the inter-industry channel OG-Core lacks; the exact version
    is a real use matrix (built from the SAM's observable inter-industry electricity column). The shared
    composite logic (gate, self-use zeroing, recycled wedge) lives in ``_apply_energy_composite``; the
    live ``coupled`` run applies the SAME transmission at the real CLEWS price."""
    _apply_energy_composite(ctx, 1.20)                # controlled +20% (the comparison stimulus)
    solve(ctx)


def clean_incidence(ctx, solve):
    """The regressive incidence of PHL's REAL electricity price (CLEWS 'auto' levelized): revenue recycled +
    energy a necessity (c_min>0). NB energy_cmin must be below every group's baseline energy consumption."""
    channels.energy_price(ctx, price_ratio=_auto_price_ratio(ctx), recycle_revenue_to_transfers=True,
                          energy_subsistence_floor=0.005)
    solve(ctx)


def investment(ctx, solve):
    """PUBLIC-infrastructure (grid/T&D) capex -> alpha_I -> K_g. PHL/PEP has ~0 grid-capex delta, so
    this contributes ~nothing here (the transition is generation-side)."""
    channels.investment(ctx, _public_capex(ctx))
    solve(ctx)


def capital_intensity(ctx, solve):
    """A factor-SHARE / energy-PRICE lever: a permanent rise in the energy industry's capital exponent
    gamma, calibrated from the CLEWS reform/base power-fleet capital-cost-share ratio (first decade)."""
    c = ctx.country
    win = (c.scenario.og_start_year, c.scenario.og_start_year + 9)
    cal = signals.capital_intensity_ratio(c.scenario.base_dir, c.scenario.reform_dir, c, window=win)
    channels.capital_intensity(ctx, energy_capital_share_multiplier=cal["ratio"])
    solve(ctx)


def energy_capex(ctx, solve):
    """The capex-heavy generation buildout financed by an investment tax credit: lowers the energy
    industry's cost of capital, drawing private capital INTO energy (the capital-DEMAND lever)."""
    channels.energy_capex(ctx, investment_tax_credit_rate=0.20)
    solve(ctx)


def carbon(ctx, solve):
    """Carbon price as a shared lever: OG consumption-side tax (recycled) + CLEWS EmissionsPenalty."""
    channels.carbon_tax(ctx, carbon_price_usd_per_tco2=50.0, recycle_revenue_to_transfers=True)
    channels.emit_carbon_penalty(ctx, carbon_price_usd_per_tco2=50.0)
    solve(ctx)


def health(ctx, solve):
    """Cleaner or dirtier air from CLEWS PM2.5 emissions, source by source, -> deaths and illness by
    year -> OG population and effective labour."""
    channels.health(ctx)
    solve(ctx)


# --- forward (og->clews) plumbing, in isolation ---------------------------------

def discount_rate(ctx, solve):
    """Forward (OG->CLEWS) in isolation: OG interest rate -> CLEWS DiscountRate. Tests the emit
    plumbing on the (unmodified-reform) solve; the reform delta is exercised in 'forward'/'coupled'."""
    solve(ctx)
    channels.emit_discount_rate(ctx)


def demand(ctx, solve):
    """Forward (OG->CLEWS) in isolation: OG industry output Y_m -> CLEWS demand scaling. Tests the emit
    plumbing/format; the reform delta is exercised in 'forward'/'coupled'."""
    solve(ctx)
    channels.emit_energy_demand(ctx, _activity(ctx, "Y_m"), og_activity="sector_output")


# --- composed -------------------------------------------------------------------

def forward(ctx, solve):
    """An energy-price reform that also emits CLEWS inputs: OG rate -> DiscountRate, OG activity ->
    demand scaling (the producer side of loop closure)."""
    channels.energy_price(ctx, price_ratio=1.20)
    solve(ctx)
    channels.emit_discount_rate(ctx)
    channels.emit_energy_demand(ctx, _activity(ctx, "Y_m"), og_activity="sector_output")


def forward_real(ctx, solve):
    """`forward` at the REAL CLEWS price: OG rate -> DiscountRate, OG activity -> demand
    scaling. The stock `forward` uses a controlled +20% to exercise the emit plumbing."""
    channels.energy_price(ctx, price_ratio=_auto_price_ratio(ctx))
    solve(ctx)
    channels.emit_discount_rate(ctx)
    channels.emit_energy_demand(ctx, _activity(ctx, "Y_m"), og_activity="sector_output")


def service_costs(ctx, solve):
    """What serving each use costs in CLEWS, on its own: homes, transport, industry, farming."""
    connections.service_costs(ctx)
    solve(ctx)


def power_build(ctx, solve):
    """What serving each use costs, plus the shift from fuel to power plants."""
    connections.service_costs(ctx)
    connections.power_build(ctx)
    solve(ctx)


def power_capital(ctx, solve):
    """The two above, plus who the money goes to: the owners of the plants or the people who run them."""
    connections.service_costs(ctx)
    connections.power_build(ctx)
    connections.power_capital(ctx)
    solve(ctx)


def clews_to_og(ctx, *, costs=True, build=True, capital=True, pays=True, carbon=True, health=True):
    if costs:
        connections.service_costs(ctx)
    if build:
        connections.power_build(ctx)
    if build and capital:
        connections.power_capital(ctx)
    if costs and pays:
        connections.who_pays(ctx)
    if carbon:
        connections.carbon_payments(ctx)
    if health:
        channels.health(ctx)


def coupled(ctx, solve):
    """All connections: what serving each use costs, power plants in place of fuel, plants or running them, the part
    the public budget pays when the scenario names one, carbon payments when CLEWS has a carbon price, and cleaner air; then demand and the interest rate go back
    to CLEWS."""
    clews_to_og(ctx)
    solve(ctx)
    connections.emit_demand(ctx)
    connections.emit_interest_rate(ctx)


# --- one channel at a time (each_channel.py): each step adds one, and the last step is ``coupled`` ---

CHANNELS_IN_ORDER = [("cost of each use", "costs"), ("building plants, not buying fuel", "build"),
                     ("capital, not running costs", "capital"), ("who pays", "pays"), ("carbon price", "carbon"),
                     ("cleaner air", "health")]


def steps() -> list:
    """[(the channel this step adds, what ``clews_to_og`` leaves out)]"""
    return [(name, {part: False for _, part in CHANNELS_IN_ORDER[i + 1:]}) for i, (name, _) in enumerate(CHANNELS_IN_ORDER)]


# --- registry of runnable experiments (names for the CLI / battery dispatch) -----

_EXPERIMENTS = [service_costs, power_build, power_capital, energy_price, energy_price_tfp, energy_price_tfp_real,
                energy_cost_push, energy_cost_push_real,
                energy_full, energy_full_real, forward_real, clean_incidence,
                investment, capital_intensity, energy_capex, carbon, health, discount_rate, demand,
                forward, coupled]


def names() -> list[str]:
    return [fn.__name__ for fn in _EXPERIMENTS]


def get(name):
    for fn in _EXPERIMENTS:
        if fn.__name__ == name:
            return fn
    raise KeyError(f"no experiment {name!r}; available: {names()}")
