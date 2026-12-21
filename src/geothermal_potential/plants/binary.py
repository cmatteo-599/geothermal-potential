"""Binary ORC plant with isobutane, appendix V.

States: 1 evaporator inlet, brine side (after the filter); 2 evaporator outlet,
brine side; 3 injection after the blowdown pump; 4 ORC pump outlet; 5 turbine
inlet; 6 turbine outlet; 7 condenser outlet (ORC); 8 condenser inlet, water side;
9 condenser outlet, water side; 10 cooling tower outlet.

Mass and energy are conserved in every component. What differs from the thesis
script (see docs/porting_notes.md):

* cooling water is supplied at ambient + approach (decision of 16 Dec 2026),
  instead of 5 K below the ORC liquid temperature (10 degC with the defaults);
* the turbine outlet pressure is the saturation pressure at the water outlet
  temperature plus the condenser pinch (the thesis fixes 4 bar, which condenses
  isobutane at 29.6 degC, below the 30 degC water outlet);
* the condenser delivers saturated liquid and the ORC pump outlet is the
  condenser outlet plus the pump work, so the cycle closes;
* both heat exchangers are adiabatic: the heat the hot side gives equals the heat
  the cold side takes (the thesis divides the hot-side duty by an effectiveness);
* wellhead valve and filter are isenthalpic, and pump work equals the enthalpy rise.
"""

from __future__ import annotations

import numpy as np

from ..balances import Ledger
from ..inputs import BinaryInputs
from ..properties import isobutane as _iso
from ..properties import water as _water
from ..state import PlantResult, make_state, orc_state, water_state, zero_result
from .common import cyclone_dp, pump_enthalpy, wellhead

INCREMENT = 20  # heat exchanger discretisation


def lmtd(Th_in, Th_out, Tc_in, Tc_out):
    """Counter-current log-mean temperature difference."""
    d1 = Th_in - Tc_out
    d2 = Th_out - Tc_in
    with np.errstate(divide="ignore", invalid="ignore"):
        return (d1 - d2) / np.log(d1 / d2)


def binary(p_time, T_time, m_time, cfg: BinaryInputs | None = None, W=_water, R=_iso) -> PlantResult:
    cfg = cfg or BinaryInputs()
    plant = "binary"
    n = cfg.lifetime
    years = np.arange(1, n + 1)
    T0, p0 = cfg.T0, cfg.p0

    # optional screening (main/binary.m uses 200 degC): no binary plant if every year is hotter
    if cfg.T_wellhead_max is not None and np.all(np.asarray(T_time, float) > cfg.T_wellhead_max):
        return zero_result(plant, n, f"wellhead above {cfg.T_wellhead_max:g} degC every year")
    p_prod, T_prod, m_prod, h_prod = wellhead(W, p_time, T_time, m_time)
    if np.any(p_prod <= 0) or np.any(~np.isfinite(h_prod)):
        return zero_result(plant, n, "no reservoir: wellhead pressure not positive")
    x_prod = W.x_ph(p_prod, h_prod)
    if np.any(x_prod > 0):
        return zero_result(plant, n, "brine not liquid at the wellhead")

    # cyclone filter (desander): isenthalpic pressure drop, inlet sized on the design liquid velocity
    dP_cs, filt = cyclone_dp(W, p_prod, h_prod, m_prod, cfg)
    if np.any(dP_cs >= p_prod):
        return zero_result(plant, n, "wellhead pressure too low for the filter")
    m1 = m_prod.copy()
    p1 = p_prod - dP_cs

    h0 = W.h_pT(p0, T0)
    s0 = W.s_pT(p0, T0)
    h0r = R.h_tp(T0, p0)
    s0r = R.s_tp(T0, p0)
    ws = dict(W=W, n=n, h0=h0, s0=s0, T0=T0)
    rs = dict(R=R, n=n, h0=h0r, s0=s0r, T0=T0)

    # state 1: evaporator inlet, brine side
    h1 = h_prod.copy()  # isenthalpic valve (35 bar cap) and filter
    st1 = water_state(name="1 evaporator inlet (brine)", p=p1, h=h1, m=m1, **ws)
    T1 = st1.T
    if np.any(st1.x > 0):
        return zero_result(plant, n, "brine not liquid after the filter")

    # cooling water and condensing pressure
    T8 = T0 + cfg.approach_cooling_tower
    T_cond = T8 + cfg.dT_cooling_water + cfg.dT_pinch_cond
    p_out_turb = R.p_tx(T_cond, 0.0)
    p6 = np.full(n, p_out_turb)

    # state 4: ORC pump outlet
    p4 = np.full(n, cfg.pressure_orc_fluid)
    h7 = np.full(n, R.h_px(0.0, p_out_turb))  # saturated liquid leaving the condenser
    v7 = R.v_hp(h7, p6)
    h4 = h7 + v7 * (p4 - p6) * 1e2 / cfg.eta_condpump  # kJ/kg
    T4 = R.t_hp(h4, p4)
    Tevap = R.t_px(p4[0], 0.0)
    hVout = R.h_px(1.0, p4[0])
    hVin = R.h_px(0.0, p4[0])
    flow_orc = m1[-1] * st1.cp[-1] * (T1[-1] - (Tevap + cfg.dT_pp)) / (hVout - hVin)
    if flow_orc > m1[-1]:
        flow_orc = m1[-1]
    elif not flow_orc > 0:
        return zero_result(plant, n, "brine too cold for the evaporation pressure")
    m4 = np.full(n, flow_orc)
    if np.any(T1 < Tevap):
        return zero_result(plant, n, "brine colder than the isobutane evaporation temperature")
    st4 = orc_state(name="4 ORC pump outlet", p=p4, h=h4, m=m4, T=T4, **rs)

    # evaporator (adiabatic: the brine gives what the isobutane takes)
    hV = R.h_px(1.0, p4[0])
    Q_evap = m4 * ((hV + 0.01) - h4)  # kW
    dQ = Q_evap / INCREMENT

    T2 = np.zeros(n); T5 = np.zeros(n); h2 = np.zeros(n); h5 = np.zeros(n)
    dT_lmtd = np.zeros(n); A_hx = np.zeros(n); dT_min_evap = np.zeros(n)
    profiles_evap = []
    for tt in range(n):
        k = np.arange(INCREMENT + 1)
        h1_in = h1[tt] - k * dQ[tt] / m1[tt]
        h4_in = h4[tt] + k * dQ[tt] / m4[tt]
        T1_in = W.T_ph(np.full(k.size, p1[tt]), h1_in)
        T4_in = R.t_hp(h4_in, np.full(k.size, p4[tt]))
        T1_in[0] = T1[tt]
        T4_in[0] = T4[tt]
        dT_HX = T1_in[::-1] - T4_in
        profiles_evap.append({"Q": k * dQ[tt] / 1e3, "T_hot": T1_in[::-1], "T_cold": T4_in})
        if np.any(dT_HX < 0):
            return zero_result(plant, n, "temperature crossover in the evaporator")
        dT_min_evap[tt] = dT_HX.min()
        T2[tt], T5[tt] = T1_in[-1], T4_in[-1]
        h2[tt], h5[tt] = h1_in[-1], h4_in[-1]
        dT_lmtd[tt] = lmtd(T1[tt], T2[tt], T4[tt], T5[tt])
        A_hx[tt] = Q_evap[tt] * 1000 / cfg.U_hx / dT_lmtd[tt]
    if np.all(dT_lmtd < 0):
        return zero_result(plant, n, "negative LMTD in the evaporator")

    # state 2: evaporator outlet, brine side
    p2 = p1.copy()
    m2 = m1.copy()
    st2 = water_state(name="2 evaporator outlet (brine)", p=p2, h=h2, m=m2, **ws)
    if np.any(st2.x > 0):
        return zero_result(plant, n, "brine boils in the evaporator")

    # state 3: injection after the blowdown pump
    pressure_injection = st2.rho[0] * 9.81 * cfg.L_inj / 1e5
    p3 = np.full(n, pressure_injection)
    m3 = m2.copy()
    h3 = pump_enthalpy(W, p2, h2, st2.s, p3, cfg.eta_bdpump)
    st3 = water_state(name="3 injection", p=p3, h=h3, m=m3, **ws)
    W_bdpump = m3 * (h3 - h2) / 1000

    # state 5: turbine inlet
    p5 = p4.copy()
    m5 = m4.copy()
    st5 = orc_state(name="5 turbine inlet", p=p5, h=h5, m=m5, **rs)

    # state 6: turbine outlet
    m6 = m5.copy()
    h6s = R.h_sp(st5.s, p6)
    h6 = h5 - cfg.eta_turb * (h5 - h6s)
    st6 = orc_state(name="6 turbine outlet", p=p6, h=h6, m=m6, **rs)
    if np.any(st6.x / 100 < cfg.xvap_lim):
        return zero_result(plant, n, "turbine exit vapour fraction below the limit")
    W_turb = m6 * (h5 - h6) / 1000
    W_gen = cfg.eta_gen * W_turb

    # condenser, isobutane / water
    p8 = np.full(n, cfg.pressure_water_inlet_cond)
    T8a = np.full(n, T8)
    h8 = np.full(n, W.h_pT(p8[0], T8))
    cp8 = np.full(n, W.cp_ph(p8[0], h8[0]))
    Q_cond = m6 * (h6 - h7)  # condensing to saturated liquid
    dQ_cond = Q_cond / INCREMENT
    m8 = Q_cond / (cp8 * cfg.dT_cooling_water)

    T7 = np.zeros(n); T9 = np.zeros(n); h7 = np.zeros(n); h9 = np.zeros(n)
    dT_lmtd_cond = np.zeros(n); A_cond = np.zeros(n); dT_min_cond = np.zeros(n)
    profiles_cond = []
    for tt in range(n):
        k = np.arange(INCREMENT + 1)
        h6_in = h6[tt] - k * dQ_cond[tt] / m6[tt]
        h8_in = h8[tt] + k * dQ_cond[tt] / m8[tt]
        T6_in = R.t_hp(h6_in, np.full(k.size, p6[0]))
        T8_in = W.T_ph(np.full(k.size, p8[tt]), h8_in)
        T6_in[0] = st6.T[tt]
        T8_in[0] = T8a[tt]
        dT_cond = T6_in[::-1] - T8_in
        profiles_cond.append({"Q": k * dQ_cond[tt] / 1e3, "T_hot": T6_in[::-1], "T_cold": T8_in})
        if np.any(dT_cond < 0):
            return zero_result(plant, n, "temperature crossover in the condenser")
        dT_min_cond[tt] = dT_cond.min()
        T7[tt], T9[tt] = T6_in[-1], T8_in[-1]
        h7[tt], h9[tt] = h6_in[-1], h8_in[-1]
        dT_lmtd_cond[tt] = lmtd(st6.T[tt], T7[tt], T8a[tt], T9[tt])
        A_cond[tt] = Q_cond[tt] * 1000 / cfg.U_cond / dT_lmtd_cond[tt]

    # state 7: condenser outlet, ORC pump inlet
    p7 = p6.copy()
    m7 = m6.copy()
    st7 = orc_state(name="7 condenser outlet", p=p7, h=h7, m=m7, T=T7, **rs)
    W_condpump = m4 * (h4 - h7) / 1000

    # state 8: condenser inlet, water side
    st8 = water_state(name="8 condenser inlet (water)", p=p8, h=h8, m=m8, T=T8a, cp=cp8, **ws)

    # state 9: condenser outlet, water side
    p9 = p8.copy()
    m9 = m8.copy()
    st9 = water_state(name="9 condenser outlet (water)", p=p9, h=h9, m=m9, T=T9, **ws)

    # state 10: cooling tower outlet, circulation pump inlet
    p10 = p9 - 0.5
    m10 = m9.copy()
    # tower outlet chosen so that the circulation pump delivers state 8 exactly
    rho_w = W.rho_ph(p8, h8)
    w_circ = (p8 - p10) * 1e5 / rho_w / cfg.eta_circpump / 1e3
    h10 = h8 - w_circ
    st10 = water_state(name="10 tower outlet", p=p10, h=h10, m=m10, **ws)
    W_circpump = m10 * (h8 - h10) / 1000
    Qcool_tow = (h9 - h10) * m10 / 1000
    W_tower_fan = Qcool_tow * 1000 / cfg.kWt_to_kWe

    W_net = W_gen - W_circpump - W_bdpump - W_condpump - W_tower_fan / 1000
    with np.errstate(divide="ignore", invalid="ignore"):
        SFC = m5 * 3600 / (W_net * 1000)
        eta_th = W_net * 1000 / Q_evap
    if np.any(W_net < 0):
        return zero_result(plant, n, "negative net power")

    L = Ledger(n)
    L.add("wellhead valve + filter", [("production", m_prod, h_prod)], [("1", m1, h1)])
    L.add("evaporator", [("1 brine", m1, h1), ("4 ORC", m4, h4)], [("2 brine", m2, h2), ("5 ORC", m5, h5)])
    L.add("blowdown pump", [("2", m2, h2)], [("3", m3, h3)], work_in=W_bdpump)
    L.add("turbine", [("5", m5, h5)], [("6", m6, h6)], work_out=W_turb)
    L.add("condenser", [("6 ORC", m6, h6), ("8 water", m8, h8)], [("7 ORC", m7, h7), ("9 water", m9, h9)])
    L.add("ORC pump", [("7", m7, h7)], [("4", m4, h4)], work_in=W_condpump)
    L.add("cooling tower", [("9", m9, h9)], [("10", m10, h10)], heat_out=Qcool_tow)
    L.add("circulation pump", [("10", m10, h10)], [("8", m8, h8)], work_in=W_circpump)
    L.add("ORC cycle closure", [], [], work_in=W_condpump + Q_evap / 1000,
          work_out=W_turb + Q_cond / 1000, note="Q_evap + W_pump - W_turb - Q_cond")
    L.add("whole plant", [("production", m_prod, h_prod)], [("injection", m3, h3)],
          work_in=W_bdpump + W_condpump + W_circpump, work_out=W_turb, heat_out=Qcool_tow)

    states = {s.name: s for s in (st1, st2, st3, st4, st5, st6, st7, st8, st9, st10)}
    return PlantResult(
        plant=plant, years=years, W_net=W_net, states=states,
        power={"W_turb": W_turb, "W_gen": W_gen, "W_circpump": W_circpump, "W_bdpump": W_bdpump,
               "W_condpump": W_condpump, "W_tower_fan": W_tower_fan / 1000},
        heat={"Q_evap": Q_evap / 1000, "Q_cond": Q_cond / 1000, "Qcool_tow": Qcool_tow},
        extra={"A_hx": A_hx, "A_cond": A_cond, "T_tower_in": st9.T, "T_tower_out": st10.T,
               "dT_min_evap": dT_min_evap, "dT_min_cond": dT_min_cond,
               "p_out_turbine": p_out_turb, "profiles_evap": profiles_evap, "profiles_cond": profiles_cond,
               "h_prod": h_prod, "h0": h0, "ledger": L, "filter": filt,
               "wellhead": make_state("0 wellhead", "water", n, p=p_prod, T=T_prod, m=m_prod, h=h_prod)},
        metrics={"SFC": SFC, "eta_th": eta_th},
    )
