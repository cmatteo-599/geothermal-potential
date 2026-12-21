"""Economic model: CAPEX, risk-adjusted LCOE and NPV (appendix IX to XII, section 4.7).

The four MATLAB scripts share most lines; the plant-specific parts are the
turbine material factor, the condenser (direct contact or shell-and-tube/plate),
the NCG compressor and abatement (AMIS) costs, and the direct-use revenue of the
top-spillation plant. Constants are the values in the code, not in the text
(section 4.7.3 prints O&M 0.5 % and freight 0.04, the code uses 5 % and 0.4).

Differences from the MATLAB scripts, all documented in docs/porting_notes.md:

* production well length for the cost is the production depth ``L_prod``; the
  scripts hard-code 3000 m (binary) or 2000 m (steam plants). Slim holes use the
  same length unless ``slim_hole_length`` is given.
* pump powers below zero are clipped to zero before the cost power law (MATLAB
  would return a complex number).
* top spillation, direct-use revenue: m (h_prod - h0) eta CF hours times the heat
  price, in both field types (the script uses m h_prod, counts kWh as dollars and
  only for brownfields).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .state import PlantResult

# Producer price indices to 2023 and CEPCI ratio (identical in the four scripts)
PPI = {"pipe": 2.971, "tg": 1.612, "hx": 2.416, "pump": 2.064, "pe": 2.560, "oeg": 2.624, "ds": 2.612,
       "permit": 2.227, "oegs": 1.564}
CEPCI_INDEX = 2.017
XICp, XPCp = 1.12, 1.15  # indirect and contingency, plant
Xse, Xcl, Xcm, Xst, Xf = 1.15, 0.58, 0.11, 0.00, 0.4  # secondary equipment, labour, material, taxes, freight
XICwell, XPCwell = 1.05, 1.15
XICpipe, XPCpipe = 1.12, 1.15
XICwf, XPCwf = 1.05, 1.15
XICexpl, XPCexpl = 1.05, 1.15
L_PIPE = 5000.0  # m of surface piping
EUR_PER_USD = 1.12  # "conversion_euro_dollar" in the scripts
L_GRID = 1000.0  # m
FOEM = 0.05  # O&M as a fraction of CAPEX per year
WACC = 0.05
HOURS_PER_YEAR = 8766


@dataclass
class EconomicResult:
    capex: float  # $
    opex: float  # $/year
    breakdown: dict  # $
    LCOE: float  # $/MWh
    NPV: np.ndarray  # $, cumulative, year 0..lifetime
    PBT: int | None  # first year with positive NPV
    netenergy: np.ndarray  # MWh/year, year 0..lifetime
    revenue: np.ndarray = field(default_factory=lambda: np.zeros(0))

    @property
    def NPV_end(self):
        return float(self.NPV[-1])


def _pos(x):
    return max(float(np.max(x)), 0.0)


def well_cost(L, d):
    """Drilling cost of one well [$] before indices, GETEM-type correlation."""
    return 0.105 * L ** 2 + 1776 * L * d + 275300


def economics(res: PlantResult, cfg, well_length: float | None = None,
              slim_hole_length: float | None = None) -> EconomicResult:
    plant = res.plant
    P = res.power
    ex = res.extra
    n = cfg.lifetime

    # turbine and generator
    Stg = 1.2 if plant == "binary" else 1.0
    Wt = _pos(P["W_turb"]) * 1e3  # kW
    Ctg = 0.67 * PPI["tg"] * (Stg * 2830 * Wt ** 0.745 + 3680 * Wt ** 0.617)

    # pumps (power in kW)
    Spump = 1.0
    Ccirc_pump = PPI["pump"] * Spump * 1185 * (1.34 * (_pos(P["W_circpump"]) * 1e3) ** 0.767)
    Cinj_pump = PPI["pump"] * Spump * 1750 * (1.34 * (_pos(P["W_bdpump"]) * 1e3) ** 0.7)
    Ccond_pump = PPI["pump"] * Spump * 1185 * (1.34 * (_pos(P["W_condpump"]) * 1e3) ** 0.767)

    # cooling tower
    Qref_BAC, TDC = 1.0, 0.252
    dT_appr = ex["T_tower_out"][0] - cfg.T0
    dT_range = ex["T_tower_in"][0] - ex["T_tower_out"][0]
    c_cool = 7.31e3 / dT_appr + 1.23e3 / (dT_appr + dT_range)  # $/kWth
    Cref_BAC = PPI["pe"] * TDC * Qref_BAC * 1e3 * c_cool
    Qtow = res.heat["Qcool_tow"]
    Qtow_ref = np.max(Qtow) if plant in ("dry_steam", "top_spillation") else Qtow[0]
    Ccooling_tower = Cref_BAC * (Qtow_ref / Qref_BAC) ** 0.8

    bd = {"turbine-generator": Ctg, "circulation pump": Ccirc_pump, "injection pump": Cinj_pump,
          "condensation pump": Ccond_pump, "cooling tower": Ccooling_tower}

    if plant == "binary":
        a_st, b_st, a_pl, b_pl = 239, 13400, 69, 4670
        A_hx, A_cond = np.max(ex["A_hx"]), np.max(ex["A_cond"])
        bd["evaporator"] = (a_pl * A_hx + b_pl if cfg.typeHX == 2 else a_st * A_hx + b_st) * PPI["hx"]
        bd["condenser"] = (a_pl * A_cond + b_pl if cfg.typeCOND == 2 else a_st * A_cond + b_st) * PPI["hx"]
    else:
        # direct-contact condenser, 33 L/s reference
        if plant == "single_flash":
            V_spray = ex["mspray"][0] / ex["rho_spray"][0] * 1000
        else:
            V_spray = np.max(ex["mspray"]) / ex["rho_spray"][0] * 1000
        bd["condenser"] = 22000 * (V_spray / 33) ** 0.6
        # centrifugal NCG compressor
        bd["compressor"] = CEPCI_INDEX * 875000 * 0.8 * (_pos(P["W_compr"]) * 1000 / 1000) ** 0.53
        # abatement of mercury and hydrogen sulphide (AMIS)
        m_ncg = np.max(ex["m_ncg"])
        V_Hg = m_ncg * cfg.xHg / ex["rho_Hg"][0] * 1000  # dm3/s
        C_Hg = 23500 * (V_Hg / 70) ** 0.32
        V_H2S = m_ncg * cfg.xH2S / ex["rho_H2S"][0] * 1000
        C_H2S = 23500 * 8 * (V_H2S / 70) ** 0.67
        V_SO2 = V_H2S / 1000
        C_ws = 35000 * (V_SO2 / 1.65) ** 0.39
        bd["AMIS"] = CEPCI_INDEX * (C_Hg + C_H2S + C_ws)

    Cplant_PEC = sum(bd.values())
    Cplant = Cplant_PEC * Xse * (1 + Xcl + Xcm + Xst + Xf) * XPCp * XICp

    # wells
    Lwell_prod = cfg.L_prod if well_length is None else well_length
    Lwell_inj = Lwell_prod / 2
    Cwell_inj = XICwell * XPCwell * PPI["oeg"] * cfg.n_inj * well_cost(Lwell_inj, cfg.d_inj)
    Cwell_prod = XICwell * XPCwell * PPI["oeg"] * cfg.n_prod * well_cost(Lwell_prod, cfg.d_prod)
    Cwell = (Cwell_inj + Cwell_prod) / cfg.Succrate

    Csurfacepiping = XPCpipe * XICpipe * PPI["pipe"] * ((2205 * cfg.d_prod ** 2 + 134) * L_PIPE)
    Cwellfield = XICwf * XPCwf * PPI["permit"] * 665700
    Cmodeling = XICexpl * XPCexpl * PPI["oegs"] * 508000
    L_slim = Lwell_prod if slim_hole_length is None else slim_hole_length
    Cslim_hole = XICexpl * XPCexpl * PPI["oegs"] * 2 * well_cost(L_slim, 0.05)
    Cexploration = Cmodeling + Cslim_hole
    Cstimulation = 0.0
    Cgrid = L_GRID * 100 / EUR_PER_USD + 80 / EUR_PER_USD * res.power["W_gen"][0] * 1000

    if cfg.fieldtype == 1:
        capex0 = Cplant + Csurfacepiping + Cwell_prod + Cgrid
    else:
        capex0 = Cplant + Csurfacepiping + Cwell + Cwellfield + Cexploration + Cstimulation + Cgrid
    Coem = capex0 * FOEM
    breakdown = {"plant": Cplant, "plant equipment": bd, "wells": Cwell_prod if cfg.fieldtype == 1 else Cwell,
                 "surface piping": Csurfacepiping, "grid": Cgrid}
    if cfg.fieldtype != 1:
        breakdown.update({"permitting": Cwellfield, "exploration": Cexploration})

    # LCOE, risk adjusted (year 0 = construction)
    W_net = np.concatenate([[0.0], res.W_net])
    capex = np.zeros(n + 1)
    capex[0] = capex0
    opex = np.full(n + 1, Coem)
    opex[0] = 0.0
    varcost = np.zeros(n + 1)
    i = np.arange(1, n + 2)  # MATLAB discounts year 0 with (1+WACC)^1
    netenergy = W_net * cfg.CF * HOURS_PER_YEAR  # MWh
    LCOE = np.sum((capex + opex + varcost) / (1 + WACC) ** i) / np.sum(netenergy / (1 + WACC) ** i)

    # NPV
    revenue = netenergy * 1000 * cfg.eleprice
    if plant == "top_spillation":
        m_end = ex["m_enduse"]
        heat_kwh = m_end * (ex["h_prod"] - ex["h0"]) * cfg.eta_enduse * cfg.CF * HOURS_PER_YEAR
        revenue = revenue + np.concatenate([[0.0], heat_kwh * cfg.heatprice])
    year = np.arange(0, n + 1)
    NPV = np.zeros(n + 1)
    NPV[0] = -capex[0] * (1 - cfg.CAPEXincentives)
    PBT = None
    for k in range(1, n + 1):
        netrev = (revenue[k] * (1 + cfg.REVENUEincentives) - opex[k] * (1 - cfg.OPEXincentives) - varcost[k]) \
            / (1 + WACC) ** year[k]
        NPV[k] = NPV[k - 1] + netrev
        if np.sign(NPV[k - 1]) + np.sign(NPV[k]) == 0:
            PBT = k
    return EconomicResult(capex=capex0, opex=Coem, breakdown=breakdown, LCOE=float(LCOE), NPV=NPV, PBT=PBT,
                          netenergy=netenergy, revenue=revenue)
