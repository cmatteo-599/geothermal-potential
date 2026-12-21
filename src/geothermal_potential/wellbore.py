"""Subsurface link: hydrostatic pressure, Dake well inflow and Ramey wellbore heat loss.

Port of appendix XIII (Ramey model) and of section 4.1.3 (pressure integration).

Wellhead temperature: the solution of the steady energy balance of an upflowing
well, m cp dT/dy = -(m cp / B) (T - T_e(y)) with the formation temperature
T_e(y) = T_res - g y, which is

    T_wh = Ts + g B (1 - exp(-Z/B)),

always between Ts and T_res. The MATLAB code uses Ramey's injection-well solution
with Ts left where the inlet formation temperature belongs,
G Z + Ts - G B + (T_res + G B - Ts) exp(-Z/B) with G = -g; that expression
overstates the heat loss and can fall below Ts (see docs/porting_notes.md).

Wellhead pressure: static liquid column from the reservoir pressure,
p_wh = p_res - rho_L(T_wh) g Z, recomputed every year (appendix XIII).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .properties import water as _water

G_ACC = 9.81
SECONDS_PER_YEAR = 3600 * 8766


@dataclass
class WellboreInputs:
    """Defaults of appendix XIII."""

    K: float = 1e-14  # permeability [m2]
    Beta: float = 1.0  # formation volume factor [-]
    delta_x: float = 1000.0  # cell size [m]
    delta_y: float = 1000.0
    h_intake: float = 100.0  # open interval of the well [m]
    D1: float = 0.1847  # casing inner diameter [m]
    D2: float = 0.1937  # casing outer diameter [m]
    D3: float = 0.2137  # borehole (grout) diameter [m]
    roughness: float = 1.5e-6  # [m]
    k_pipe: float = 45.0  # [W/mK]
    k_grout: float = 1.5
    p_dynamic_ratio: float = 0.7  # flowing bottomhole pressure / reservoir pressure
    S: float = 0.0  # skin
    Ts: float = 18.0  # surface temperature [degC]
    rhor: float = 2700.0  # rock density [kg/m3]
    cpr: float = 805.0  # rock specific heat [J/kgK]
    kr: float = 2.8  # rock conductivity [W/mK]
    lifetime: int = 30

    @property
    def re(self):
        return 0.2 * np.sqrt(self.delta_x * self.delta_y)

    @property
    def rw(self):
        return self.D1 / 2


def hydrostatic_pressure(T, dz, p_top=1.0, W=_water, axis=-1):
    """Pressure field from a temperature field, section 4.1.3:
    p(z_k) = p(z_k-1) + rho_L(T(z_k)) g dz, starting from p_top at the first level.

    T in degC with depth along ``axis`` (index 0 = top), dz in m, p in bar.
    Single-phase liquid is assumed, so rho_L is the saturated-liquid density at T,
    capped at the critical temperature as the Ramey script does.
    """
    T = np.moveaxis(np.asarray(T, float), axis, -1)
    rho = W.rhoL_T(np.clip(T, 0.01, W.T_crit - 0.05))
    p = np.empty_like(T)
    p[..., 0] = p_top
    for k in range(1, T.shape[-1]):
        # a level without temperature (air above the ground) adds no weight, as in
        # P_T_matrix_gen_at_given_z.m
        p[..., k] = p[..., k - 1] + np.nan_to_num(rho[..., k]) * G_ACC * dz / 1e5
    return np.moveaxis(p, -1, axis), np.moveaxis(rho, -1, axis)


def dake_flow(p_res, mu, cfg: WellboreInputs):
    """Volumetric production rate per well [m3/s], Dake (1983); p_res in bar."""
    p_dyn = cfg.p_dynamic_ratio * p_res
    skin_factor = cfg.S - 0.75
    return (2 * np.pi * cfg.K * cfg.h_intake / (mu * cfg.Beta * (np.log(cfg.re / cfg.rw) + skin_factor))
            * (p_res - p_dyn) * 1e5)


def time_function(t, cfg: WellboreInputs):
    """Ramey transient conduction function f(t). As in the MATLAB ``if t_D > 1.5``,
    the long-time branch is used only if it applies to every time step."""
    t_D = cfg.kr * t / (cfg.rhor * cfg.cpr * (cfg.D3 / 2) ** 2)
    if np.all(t_D > 1.5):
        return (0.4063 + 0.5 * np.log(t_D)) * (1 + 0.6 / t_D)
    return 1.1281 * np.sqrt(t_D) * (1 - 0.3 * np.sqrt(t_D))


@dataclass
class WellheadSeries:
    """Wellhead conditions of one or many cells over the plant life.
    Arrays have shape (..., lifetime); per-well flow is ``m_well``."""

    p_res: np.ndarray
    T_res: np.ndarray
    m_well: np.ndarray  # kg/s per well
    T_prod: np.ndarray  # degC
    p_prod: np.ndarray  # bar
    B: np.ndarray  # m
    U: np.ndarray  # W/m2K
    Q_loss: np.ndarray  # MWth lost to the rock per well, m cp (T_res - T_wh)


def ramey(p_res, T_res, rho_res, Z, cfg: WellboreInputs | None = None, W=_water):
    """Appendix XIII for arrays of cells, with the closed-form wellhead temperature.

    p_res, T_res, rho_res: reservoir pressure [bar], temperature [degC] and density
    [kg/m3] at the bottom of the well. Z: well length [m] from the wellhead to the
    reservoir, one value or one per cell. Cells with p_res == 0 are not reservoir.
    Returns a :class:`WellheadSeries` with a trailing time axis of length lifetime.
    """
    cfg = cfg or WellboreInputs()
    Z = np.asarray(Z, float)
    Z = Z[..., None] if Z.ndim else Z  # per cell: broadcast over the years
    p_res = np.asarray(p_res, float)
    T_res = np.asarray(T_res, float)
    rho_res = np.asarray(rho_res, float)
    valid = (p_res != 0) & np.isfinite(p_res) & np.isfinite(T_res)

    mu = np.where(valid, W.my_pT(np.where(valid, p_res, 1.0), np.where(valid, T_res, 20.0)), np.nan)
    cp = np.where(valid, W.cp_pT(np.where(valid, p_res, 1.0), np.where(valid, T_res, 20.0)) * 1000, np.nan)
    tc = np.where(valid, W.tc_pT(np.where(valid, p_res, 1.0), np.where(valid, T_res, 20.0)), np.nan)
    q = np.where(valid, dake_flow(p_res, mu, cfg), 0.0)
    m = q * rho_res  # kg/s per well

    years = np.arange(1, cfg.lifetime + 1)
    t = SECONDS_PER_YEAR * years
    ft = time_function(t, cfg)

    R1, R2, R3 = cfg.D1 / 2, cfg.D2 / 2, cfg.D3 / 2
    A = np.pi * R1 ** 2
    with np.errstate(divide="ignore", invalid="ignore"):
        Re = m * cfg.D1 / (mu * A)
        Pr = cp * mu / tc
        fD = (-1.8 * np.log10(6.9 / Re + ((cfg.roughness / cfg.D1) / 3.7) ** 1.11)) ** -2  # Haaland
        Nu = (fD / 8) * (Re - 1000) * Pr / (1 + 12.7 * np.sqrt(fD / 8) * (Pr ** (2 / 3) - 1))  # Gnielinski
        hconv = Nu * tc / cfg.D1
        U = 1 / (R2 / (R1 * hconv) + R2 * (np.log(R2 / R1) / cfg.k_pipe + np.log(R3 / R2) / cfg.k_grout))

        Ue = U[..., None]
        B = (m * cp)[..., None] * (cfg.kr + R1 * Ue * ft) / (2 * np.pi * R1 * Ue * cfg.kr)
        Tr = T_res[..., None]
        g = (Tr - cfg.Ts) / Z  # geothermal gradient, positive
        T_out = cfg.Ts + g * B * (1 - np.exp(-Z / B))

        T_rho = np.minimum(T_out, 373.9)  # Tcrit in the MATLAB code
        rho_sup = W.rhoL_T(np.where(np.isfinite(T_rho), T_rho, 20.0))
        p_prod = (p_res[..., None] * 1e5 - rho_sup * G_ACC * Z) / 1e5
        Q_loss = (m * cp)[..., None] * (Tr - T_out) / 1e6

    shape = p_res.shape + (cfg.lifetime,)
    mask = np.broadcast_to(valid[..., None], shape)
    nan = np.full(shape, np.nan)
    return WellheadSeries(
        p_res=p_res, T_res=T_res, m_well=np.where(valid, m, 0.0),
        T_prod=np.where(mask, T_out, nan), p_prod=np.where(mask, p_prod, 0.0),
        B=np.where(mask, B, nan), U=np.where(valid, U, np.nan), Q_loss=np.where(mask, Q_loss, nan),
    )


def wellhead_energy_check(ws: WellheadSeries, Ts: float):
    """Second-law sanity check of the wellbore: the wellhead temperature must lie
    between the surface and the reservoir temperature. Returns a boolean array."""
    T = ws.T_prod
    Tr = ws.T_res[..., None]
    return (T >= Ts - 1e-9) & (T <= Tr + 1e-9)
