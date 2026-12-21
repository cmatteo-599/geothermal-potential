"""Single flash plant, appendix VIII.

States: 1 separator inlet (after the filter), 2 after the isenthalpic expansion to
the separator pressure, 3 saturated vapour to the turbine, 4 separated brine,
5 turbine outlet, 6 condenser outlet, 7 condensation pump outlet and tower inlet,
8 tower outlet, 9 injection after the blowdown pump, 10 spray (cold water to the
condenser).

Mass and energy are conserved in every component: the separator inlet enthalpy is
the wellhead enthalpy (the thesis recomputes it from the vapour fraction), the
separated brine is reinjected through the blowdown pump, and the condenser and
pumps follow the dry steam model.
"""

from __future__ import annotations

import numpy as np

from ..balances import Ledger
from ..inputs import SingleFlashInputs
from ..properties import water as _water
from ..state import PlantResult, make_state, water_state, zero_result
from .common import cyclone_dp, mix_cp_if_nan, ncg_compressor, pump_enthalpy, pump_vdp, wellhead
from .dry_steam import cfg_rho


def single_flash(p_time, T_time, m_time, cfg: SingleFlashInputs | None = None, W=_water) -> PlantResult:
    cfg = cfg or SingleFlashInputs()
    plant = "single_flash"
    n = cfg.lifetime
    years = np.arange(1, n + 1)
    T0, p0 = cfg.T0, cfg.p0

    p_prod, T_prod, m_prod, h_prod = wellhead(W, p_time, T_time, m_time)
    if np.any(p_prod <= 0) or np.any(~np.isfinite(h_prod)):
        return zero_result(plant, n, "no reservoir: wellhead pressure not positive")
    # cyclone filter: isenthalpic pressure drop, inlet sized on the design velocities
    dP_cs, filt = cyclone_dp(W, p_prod, h_prod, m_prod, cfg)
    if np.any(p_prod - dP_cs <= cfg.pressure_separator):
        return zero_result(plant, n, "pressure after the filter not above the separator pressure")

    m1 = m_prod.copy()
    p1 = p_prod - dP_cs

    h0 = W.h_pT(p0, T0)
    s0 = W.s_pT(p0, T0)
    ws = dict(W=W, n=n, h0=h0, s0=s0, T0=T0)

    # state 1: separator inlet
    h1 = h_prod.copy()  # isenthalpic valve (35 bar cap) and filter
    st1 = water_state(name="1 separator inlet", p=p1, h=h1, m=m1, **ws)
    if np.all(st1.x > 0.5):
        return zero_result(plant, n, "inlet vapour fraction above 0.5")

    # state 2: isenthalpic flash to the separator pressure
    p2 = np.full(n, cfg.pressure_separator)
    m2 = m1.copy()
    h2 = h1.copy()
    x2 = W.x_ph(p2, h2)
    cp2 = x2 * W.cpV_p(p2) + (1 - x2) * W.cpL_p(p2)
    # homogeneous two-phase density: the specific volumes add, not the densities (C17)
    rho2 = 1.0 / (x2 / W.rhoV_p(p2) + (1 - x2) / W.rhoL_p(p2))
    st2 = water_state(name="2 flash", p=p2, h=h2, m=m2, cp=cp2, rho=rho2, **ws)

    # separator mass split
    h3 = W.hV_p(p2)
    h4 = W.hL_p(p2)
    m4 = m2 * (h3 - h2) / (h3 - h4)
    m3 = m2 * (h2 - h4) / (h3 - h4)
    if np.any(m3 <= 0):
        return zero_result(plant, n, "no steam at the separator pressure")
    st3 = water_state(name="3 separated steam", p=p2, h=h3, m=m3, T=st2.T, cp=W.cpV_p(p2), rho=W.rhoV_p(p2), **ws)
    st4 = water_state(name="4 separated brine", p=p2, h=h4, m=m4, T=st2.T, cp=W.cpL_p(p2), rho=W.rhoL_p(p2), **ws)

    # state 5: turbine outlet
    m5 = m3.copy()
    p5 = np.full(n, cfg.pressure_turb_outlet)
    h5s = W.h_ps(p5, st3.s)
    h5 = h3 - cfg.eta_turb * (h3 - h5s)
    st5 = water_state(name="5 turbine outlet", p=p5, h=h5, m=m5, **ws)
    if np.any(st5.x < cfg.xvap_lim):
        return zero_result(plant, n, "turbine exit vapour fraction below the limit")
    st5.cp = mix_cp_if_nan(W, st5.cp, st5.T, st5.x)
    W_turb = (h3 - h5) * m3 / 1000
    W_gen = cfg.eta_gen * W_turb

    # state 6: condenser outlet
    T5 = st5.T
    p6 = p5.copy()
    h6 = W.hL_T(T5)
    if np.any(cfg.Tinj > T5):
        return zero_result(plant, n, "injection temperature above the turbine outlet temperature")
    p8 = p6 + 1.5
    h8 = W.h_pT(p8, np.full(n, cfg.Tinj))
    rho8 = W.rho_ph(p8, h8)
    qcond = (1 - cfg.x_ncg) * (h5 - h6)  # NCG passes through, only water condenses
    h10 = h8 + (p8 - p5) * 1e5 / rho8 / cfg.eta_circpump / 1e3  # spray after the circulation pump
    Qcond = m5 * qcond / 1000
    mspray = m5 * qcond / (h6 - h10)
    m6 = (1 - cfg.x_ncg) * m5 + mspray
    st6 = water_state(name="6 condenser outlet", p=p6, h=h6, m=m6, T=W.Tsat_p(p5), **ws)

    m_ncg = m5 * cfg.x_ncg
    W_compr, ncg = ncg_compressor(m_ncg, T5, p5, cfg.p_compr_out, cfg)
    ncg["rho_Hg"] = cfg_rho(None, p6, st6.T, "Hg")
    ncg["rho_H2S"] = cfg_rho(None, p6, st6.T, "H2S")

    # state 7: condensation pump outlet
    p7 = p6 + 1.5
    m7 = m6.copy()
    h7s = W.h_ps(p7, st6.s)
    h7 = h6 - (h6 - h7s) / cfg.eta_condpump
    st7 = water_state(name="7 tower inlet", p=p7, h=h7, m=m7, **ws)
    W_condpump = m7 * (h7 - h6) / 1000

    # state 8: cooling tower outlet
    m8 = m7.copy()
    if np.any(st7.T < cfg.Tinj):
        return zero_result(plant, n, "cooling tower inlet colder than the injection temperature")
    st8 = water_state(name="8 tower outlet", p=p8, h=h8, m=m8, T=np.full(n, cfg.Tinj), **ws)
    Qcool_tow = (h7 - h8) * m8 / 1000
    W_tower_fan = Qcool_tow * 1000 / cfg.kWt_to_kWe

    # state 9: injection after the blowdown pump
    pressure_injection = st8.rho[0] * 9.81 * cfg.injection_depth / 1e5
    p9 = np.full(n, pressure_injection)
    m9 = m8 - mspray
    h9 = pump_enthalpy(W, p8, h8, st8.s, p9, cfg.eta_bdpump)
    st9 = water_state(name="9 injection", p=p9, h=h9, m=m9, **ws)
    W_bdpump = m9 * (h9 - h8) / 1000
    # separated brine is reinjected too (missing in the thesis)
    h4i = pump_enthalpy(W, p2, h4, st4.s, p9, cfg.eta_bdpump)
    W_brinepump = m4 * (h4i - h4) / 1000
    st10 = water_state(name="10 spray", p=p5, h=h10, m=mspray, **ws)

    W_circpump = pump_vdp(mspray, rho8, p8 - p5, cfg.eta_circpump)

    W_net = W_gen - W_circpump - W_bdpump - W_brinepump - W_condpump - W_tower_fan / 1000 - W_compr
    with np.errstate(divide="ignore", invalid="ignore"):
        SSC = m3 * 3600 / (W_net * 1000)
        eta_util = W_net * 1000 / (m1 * st1.e)

    L = Ledger(n)
    L.add("wellhead valve + filter", [("production", m_prod, h_prod)], [("1", m1, h1)],
          note="isenthalpic")
    L.add("separator", [("1", m2, h2)], [("3 steam", m3, h3), ("4 brine", m4, h4)])
    L.add("turbine", [("3", m3, h3)], [("5", m5, h5)], work_out=W_turb)
    L.add("condenser", [("5", m5, h5), ("10 spray", mspray, h10)], [("6", m6, h6), ("NCG", m_ncg, h5)],
          note="NCG leaves with the exhaust enthalpy (inert)")
    L.add("condensation pump", [("6", m6, h6)], [("7", m7, h7)], work_in=W_condpump)
    L.add("cooling tower", [("7", m7, h7)], [("8", m8, h8)], heat_out=Qcool_tow)
    L.add("circulation pump", [("8", mspray, h8)], [("10", mspray, h10)], work_in=W_circpump)
    L.add("blowdown pumps", [("8", m9, h8), ("4 brine", m4, h4)], [("9", m9, h9), ("brine injection", m4, h4i)],
          work_in=W_bdpump + W_brinepump)
    L.add("whole plant", [("production", m_prod, h_prod)],
          [("injection", m9, h9), ("NCG", m_ncg, h5), ("brine injection", m4, h4i)],
          work_in=W_condpump + W_circpump + W_bdpump + W_brinepump, work_out=W_turb, heat_out=Qcool_tow)

    states = {s.name: s for s in (st1, st2, st3, st4, st5, st6, st7, st8, st9, st10)}
    return PlantResult(
        plant=plant, years=years, W_net=W_net, states=states,
        power={"W_turb": W_turb, "W_gen": W_gen, "W_circpump": W_circpump, "W_bdpump": W_bdpump + W_brinepump,
               "W_condpump": W_condpump, "W_compr": W_compr, "W_tower_fan": W_tower_fan / 1000},
        heat={"Qcond": Qcond, "Qcool_tow": Qcool_tow},
        extra={"T_tower_in": st7.T, "T_tower_out": st8.T, "mspray": mspray, "rho_spray": st8.rho,
               "m_ncg": m_ncg, "m_brine": m4, "h_prod": h_prod, "h0": h0, "ledger": L, "filter": filt,
               "wellhead": make_state("0 wellhead", "water", n, p=p_prod, T=T_prod, m=m_prod, h=h_prod), **ncg},
        metrics={"SSC": SSC, "eta_util": eta_util},
    )
