"""Pieces shared by the plant scripts of appendix V to VIII."""

from __future__ import annotations

import numpy as np

P_LIMIT = 35.0  # bar, wellhead pressure cap used by every plant script
G = 9.81
R_UNIVERSAL = 8.314  # J/molK
MM = {"Hg": 200.59, "CO2": 44.01, "H2S": 34.0818}  # g/mol
CV = {"CO2": 0.658, "H2S": 0.76, "Hg": 1.0145}  # kJ/kgK
CP_ = {"CO2": 0.849, "H2S": 1.01, "Hg": 0.140}  # kJ/kgK


def wellhead(W, p_time, T_time, m_time):
    """Wellhead state as every plant script builds it: enthalpy from (p, T) at the
    uncapped pressure, then the pressure capped at 35 bar."""
    p_prod = np.asarray(p_time, float).copy()
    T_prod = np.asarray(T_time, float).copy()
    m_prod = np.asarray(m_time, float).copy()
    h_prod = W.h_pT(p_prod, T_prod)
    p_prod = np.minimum(p_prod, P_LIMIT)
    return p_prod, T_prod, m_prod, h_prod


def cyclone_dp(W, p, h, m, cfg):
    """Cyclone filter at the wellhead: inlet sizing and pressure drop [bar].

    Velocity-head method (Shepherd and Lapple 1939; Leith and Mehta 1973):
    dp = dH * 1/2 rho v_in^2, with dH the number of inlet velocity heads. For a
    two-phase inflow each phase contributes its own velocity head,

        dp = dH * 1/2 (rho_V v_V^2 + rho_L v_L^2),  v_V = m x / (rho_V A),  v_L = m (1-x) / (rho_L A),

    which reduces to the gas form for dry steam and to the liquid form for brine.
    The inlet area A is sized once, for the largest flow over the plant life, so that
    the steam does not exceed ``v_filter_steam`` (geothermal separators use about
    20 to 45 m/s; default 25) and the liquid does not exceed ``v_filter_liquid`` (3 m/s).

    The thesis scripts compute dH rho_V v^2 / (2 rho_L g), the height of a liquid
    column, and multiply it by 98.0665 (dry steam) or 1 (other plants) as if it were
    in cm of water; both are unit errors. The filter is adiabatic and does no work, so
    it is isenthalpic: only the pressure drops.

    Returns (dp [bar] per year, dict with the inlet area and velocities).
    """
    p = np.asarray(p, float)
    h = np.asarray(h, float)
    m = np.asarray(m, float)
    x = W.x_ph(p, h)
    rho = W.rho_ph(p, h)
    rhoV = np.where(x >= 1, rho, W.rhoV_p(p))
    rhoL = np.where(x <= 0, rho, W.rhoL_p(p))
    xv = np.clip(np.nan_to_num(x), 0.0, 1.0)
    QV = m * xv / rhoV  # m3/s of steam
    QL = m * (1 - xv) / rhoL  # m3/s of liquid
    A = float(np.max(np.maximum(QV / cfg.v_filter_steam, QL / cfg.v_filter_liquid)))
    if not A > 0:
        return np.zeros_like(p), {"A_inlet": 0.0, "v_steam": np.zeros_like(p), "v_liquid": np.zeros_like(p)}
    vV, vL = QV / A, QL / A
    dp = cfg.filter_velocity_heads * 0.5 * (rhoV * vV ** 2 + rhoL * vL ** 2) / 1e5
    return dp, {"A_inlet": A, "v_steam": vV, "v_liquid": vL, "dp": dp}


def ncg_compressor(m_ncg, T_in, p_in, p_out, cfg):
    """Polytropic NCG compressor power [MW], ideal gas mixture of CO2, H2S and Hg.

    The dry steam scripts (appendix VI, VII) print ``R_Hg = Runiversal/xHg*1000``,
    which makes the gas constant of mercury 831 kJ/kgK and the compressor power about
    45 times too high (a print error: the original .m files use the molar mass).
    """
    x = {"CO2": cfg.xCO2, "H2S": cfg.xH2S, "Hg": cfg.xHg}
    R = {k: R_UNIVERSAL / MM[k] * 1000 for k in MM}  # J/kgK
    R_ncg = sum(R[k] * x[k] for k in x)
    cv = sum(CV[k] * x[k] for k in x)
    cp = sum(CP_[k] * x[k] for k in x)
    n = cp / cv
    T3 = np.asarray(T_in, float)
    rho = {k: p_in * 1e5 / R[k] / (T3 + 273.15) for k in R}
    if not np.isfinite(n):
        W = np.zeros_like(np.asarray(m_ncg, float))
    else:
        W = m_ncg * R_ncg * (T_in + 273.15) * n / (n - 1) / cfg.eta_compr * ((p_out / p_in) ** ((n - 1) / n) - 1) / 1e6
    return W, {"R_ncg": R_ncg, "n_ncg": n, "cp_ncg": cp, "rho_Hg": rho["Hg"], "rho_H2S": rho["H2S"],
               "rho_CO2": rho["CO2"]}


def pump_vdp(m, rho, dp_bar, eta):
    """Pump power [MW], m/rho * dp / eta (section 4.3.5). Used only where the same
    work is added to the stream as dp/(rho eta) (the spray circulation pumps)."""
    return m / rho * 3600 * dp_bar * 1e5 / 3.6e6 / eta / 1000


def pump_enthalpy(W, p_in, h_in, s_in, p_out, eta):
    """Pump outlet enthalpy [kJ/kg] from the isentropic rise and the efficiency, so
    that the pump work equals the enthalpy rise of the pumped stream."""
    h_s = W.h_ps(p_out, s_in)
    return h_in + (h_s - h_in) / eta


def mix_cp_if_nan(W, cp, T, x):
    """Two-phase cp fallback used after the turbines in the steam scripts."""
    cp = np.asarray(cp, float).copy()
    bad = ~np.isfinite(cp)
    if np.any(bad):
        cp[bad] = W.CpL_T(T[bad]) * (1 - x[bad]) + W.CpV_T(T[bad]) * x[bad]
    return cp
