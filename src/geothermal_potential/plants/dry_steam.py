"""Dry steam plants: appendix VI (pure electricity) and VII (top spillation).

State numbering follows the thesis:
1 turbine inlet (after the cyclone filter), 2 turbine outlet and condenser inlet,
3 condenser outlet, 4 condensation pump outlet and cooling tower inlet,
5 cooling tower outlet, 6 injection after the blowdown pump.

Mass and energy are conserved in every component (see docs/porting_notes.md for
what differs from the thesis script): isenthalpic wellhead valve and filter,
condenser duty without the NCG share, spray enthalpy from the tower outlet plus
the circulation pump, and pump work equal to the enthalpy rise of the pumped stream.
"""

from __future__ import annotations

import numpy as np

from ..balances import Ledger
from ..inputs import SteamInputs, TopSpillationInputs
from ..properties import water as _water
from ..state import PlantResult, make_state, water_state, zero_result
from .common import cyclone_dp, mix_cp_if_nan, ncg_compressor, pump_enthalpy, pump_vdp, wellhead


def dry_steam(p_time, T_time, m_time, cfg: SteamInputs | None = None, W=_water, top_spillation=False) -> PlantResult:
    """Simulate a dry steam plant over its lifetime.

    p_time, T_time, m_time: wellhead pressure [bar], temperature [degC] and total
    mass flow [kg/s] for each year.
    """
    if cfg is None:
        cfg = TopSpillationInputs() if top_spillation else SteamInputs()
    plant = "top_spillation" if top_spillation else "dry_steam"
    n = cfg.lifetime
    years = np.arange(1, n + 1)
    T0, p0 = cfg.T0, cfg.p0
    T0K = T0 + 273.15

    p_prod, T_prod, m_prod, h_prod = wellhead(W, p_time, T_time, m_time)
    if np.any(p_prod <= 0) or np.any(~np.isfinite(h_prod)):
        return zero_result(plant, n, "no reservoir: wellhead pressure not positive")

    # cyclone filter: isenthalpic pressure drop, inlet sized on the design steam velocity
    dP_cs, filt = cyclone_dp(W, p_prod, h_prod, m_prod, cfg)
    if np.any(dP_cs >= p_prod - cfg.pressure_turb_outlet):
        return zero_result(plant, n, "wellhead pressure too low for the filter and the turbine")

    if top_spillation:
        m_enduse = cfg.x_enduse * m_prod
        m1 = m_prod - m_enduse
    else:
        m_enduse = np.zeros(n)
        m1 = m_prod.copy()
    p1 = p_prod - dP_cs

    h0 = W.h_pT(p0, T0)
    s0 = W.s_ph(p0, h0)
    ws = dict(W=W, n=n, h0=h0, s0=s0, T0=T0)

    # state 1: turbine inlet
    h1 = h_prod.copy()  # isenthalpic valve (35 bar cap) and filter
    T1 = W.T_ph(p1, h1)
    st1 = water_state(name="1 turbine inlet", p=p1, h=h1, m=m1, T=T1, **ws)
    if np.all(st1.x < 0.95):
        return zero_result(plant, n, "not dry steam at the wellhead (vapour fraction < 0.95)")

    # state 2: turbine outlet
    m2 = m1.copy()
    p2 = np.full(n, cfg.pressure_turb_outlet)
    h2s = W.h_ps(p2, st1.s)
    h2 = h1 - cfg.eta_turb * (h1 - h2s)
    st2 = water_state(name="2 turbine outlet", p=p2, h=h2, m=m2, **ws)
    if np.any(st2.x < cfg.xvap_lim):
        return zero_result(plant, n, "turbine exit vapour fraction below the limit")
    st2.cp = mix_cp_if_nan(W, st2.cp, st2.T, st2.x)
    W_turb = (h1 - h2) * m1 / 1000
    W_gen = cfg.eta_gen * W_turb

    # state 3: condenser outlet (direct contact, spray from the tower)
    p3 = p2.copy()
    T2 = st2.T
    h3 = W.hL_T(T2)
    if np.any(cfg.Tinj > T2):
        return zero_result(plant, n, "injection temperature above the turbine outlet temperature")
    p5 = p3 + 1.5  # tower inlet and outlet pressure (after the condensation pump)
    h5 = W.h_pT(p5, np.full(n, cfg.Tinj))
    rho5 = W.rho_ph(p5, h5)
    qcond = (1 - cfg.x_ncg) * (h2 - h3)  # NCG passes through, only water condenses
    w_circ = (p5 - p3) * 1e5 / rho5 / cfg.eta_circpump / 1e3  # kJ/kg added by the circulation pump
    h_spray = h5 + w_circ
    Qcond = m2 * qcond / 1000
    mspray = m2 * qcond / (h3 - h_spray)
    m3 = (1 - cfg.x_ncg) * m2 + mspray
    st3 = water_state(name="3 condenser outlet", p=p3, h=h3, m=m3, T=W.Tsat_p(p3), **ws)

    # NCG compressor
    m_ncg = m2 * cfg.x_ncg
    W_compr, ncg = ncg_compressor(m_ncg, T2, p2, cfg.p_compr_out, cfg)
    ncg["rho_Hg"] = cfg_rho(ncg["rho_Hg"], p3, st3.T, "Hg")
    ncg["rho_H2S"] = cfg_rho(ncg["rho_H2S"], p3, st3.T, "H2S")

    # state 4: condensation pump outlet, cooling tower inlet
    p4 = p5.copy()
    m4 = m3.copy()
    h4s = W.h_ps(p4, st3.s)
    h4 = h3 - (h3 - h4s) / cfg.eta_condpump
    st4 = water_state(name="4 tower inlet", p=p4, h=h4, m=m4, **ws)
    W_condpump = m4 * (h4 - h3) / 1000

    # state 5: cooling tower outlet at the injection temperature
    m5 = m4.copy()
    if np.any(st4.T < cfg.Tinj):
        return zero_result(plant, n, "cooling tower inlet colder than the injection temperature")
    st5 = water_state(name="5 tower outlet", p=p5, h=h5, m=m5, T=np.full(n, cfg.Tinj), **ws)
    Qcool_tow = (h4 - h5) * m5 / 1000  # MWth
    W_tower_fan = Qcool_tow * 1000 / cfg.kWt_to_kWe  # kW

    # state 6: injection after the blowdown pump
    if top_spillation:
        pressure_injection = 5.0  # hard-coded in appendix VII
    else:
        pressure_injection = st5.rho[0] * 9.81 * cfg.injection_depth / 1e5
    p6 = np.full(n, pressure_injection)
    m6 = m5 - mspray
    h6 = pump_enthalpy(W, p5, h5, st5.s, p6, cfg.eta_bdpump)
    st6 = water_state(name="6 injection", p=p6, h=h6, m=m6, **ws)
    W_bdpump = m6 * (h6 - h5) / 1000

    # circulation pump (spray loop)
    W_circpump = pump_vdp(mspray, rho5, p5 - p3, cfg.eta_circpump)

    W_net = W_gen - W_circpump - W_bdpump - W_condpump - W_tower_fan / 1000 - W_compr
    with np.errstate(divide="ignore", invalid="ignore"):
        SSC = m1 * 3600 / (W_net * 1000)
        eta_util = W_net * 1000 / (m1 * st1.e)

    # mass and energy ledger
    L = Ledger(n)
    outs = [("turbine inlet", m1, h1)] + ([("direct use", m_enduse, h_prod)] if top_spillation else [])
    L.add("wellhead valve + filter", [("production", m_prod, h_prod)], outs,
          note="isenthalpic")
    L.add("turbine", [("1", m1, h1)], [("2", m2, h2)], work_out=W_turb)
    L.add("condenser", [("2", m2, h2), ("spray", mspray, h_spray)], [("3", m3, h3), ("NCG", m_ncg, h2)],
          note="NCG leaves with the exhaust enthalpy (inert)")
    L.add("condensation pump", [("3", m3, h3)], [("4", m4, h4)], work_in=W_condpump)
    L.add("cooling tower", [("4", m4, h4)], [("5", m5, h5)], heat_out=Qcool_tow)
    L.add("circulation pump", [("5", mspray, h5)], [("spray", mspray, h_spray)], work_in=W_circpump)
    L.add("blowdown pump", [("5", m6, h5)], [("6", m6, h6)], work_in=W_bdpump)
    plant_outs = [("injection", m6, h6), ("NCG", m_ncg, h2)] + (
        [("direct use", m_enduse, h_prod)] if top_spillation else [])
    L.add("whole plant", [("production", m_prod, h_prod)], plant_outs,
          work_in=W_condpump + W_circpump + W_bdpump, work_out=W_turb, heat_out=Qcool_tow)

    states = {s.name: s for s in (st1, st2, st3, st4, st5, st6)}
    return PlantResult(
        plant=plant, years=years, W_net=W_net, states=states,
        power={"W_turb": W_turb, "W_gen": W_gen, "W_circpump": W_circpump, "W_bdpump": W_bdpump,
               "W_condpump": W_condpump, "W_compr": W_compr, "W_tower_fan": W_tower_fan / 1000},
        heat={"Qcond": Qcond, "Qcool_tow": Qcool_tow},
        extra={"T_tower_in": st4.T, "T_tower_out": st5.T, "mspray": mspray, "rho_spray": st5.rho,
               "m_ncg": m_ncg, "m_enduse": m_enduse, "h_prod": h_prod, "h0": h0, "ledger": L, "filter": filt,
               "wellhead": make_state("0 wellhead", "water", n, p=p_prod, T=T_prod, m=m_prod, h=h_prod), **ncg},
        metrics={"SSC": SSC, "eta_util": eta_util},
    )


def cfg_rho(rho_default, p, T, gas):
    """Ideal-gas density of an NCG component at the condenser, as in the MATLAB code."""
    from .common import MM, R_UNIVERSAL
    R = R_UNIVERSAL / MM[gas] * 1000
    return p * 1e5 / R / (T + 273.15)


def top_spillation(p_time, T_time, m_time, cfg: TopSpillationInputs | None = None, W=_water) -> PlantResult:
    """Dry steam plant with part of the produced steam sent to direct use (appendix VII)."""
    return dry_steam(p_time, T_time, m_time, cfg or TopSpillationInputs(), W=W, top_spillation=True)
