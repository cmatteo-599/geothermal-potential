"""Fluid properties with the same calling conventions as the thesis MATLAB code.

The thesis used two external MATLAB libraries:

* XSteam (IAPWS-IF97) for water and steam.
* Realprop (Volino) for isobutane, R600a.

Both are replaced here by CoolProp. Water uses CoolProp's IAPWS-IF97 backend, the
same formulation as XSteam, so results match XSteam to round-off. Isobutane uses
CoolProp's reference equation of state (Buecker and Wagner 2006); Realprop may use
a different equation, so isobutane properties can differ slightly from the thesis.

Units follow XSteam and the thesis code: pressure in bar, temperature in degC,
enthalpy in kJ/kg, entropy and cp in kJ/(kg K), density in kg/m3, viscosity in Pa s,
thermal conductivity in W/(m K). Every function returns NaN where XSteam would.
"""

from __future__ import annotations

import math

import CoolProp.CoolProp as CP
import numpy as np

NAN = float("nan")
_K = 273.15


def _vectorize(fn):
    """Let a scalar property function accept numpy arrays, like MATLAB element-wise calls."""
    def wrapper(self, *args):
        if all(np.ndim(a) == 0 for a in args):
            return fn(self, *(float(a) for a in args))
        return np.vectorize(lambda *a: fn(self, *a), otypes=[float])(*args)

    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


class Water:
    """XSteam-compatible water and steam properties (IAPWS-IF97 via CoolProp)."""

    def __init__(self, backend: str = "IF97"):
        self._as = CP.AbstractState(backend, "Water")
        self.p_crit = self._as.p_critical() / 1e5  # bar
        self.T_crit = self._as.T_critical() - _K  # degC
        self.p_triple = 0.00611657  # bar, XSteam lower limit

    # -- internal updates ------------------------------------------------------
    def _pt(self, p, T):
        self._as.update(CP.PT_INPUTS, p * 1e5, T + _K)

    def _ph(self, p, h):
        self._as.update(CP.HmassP_INPUTS, h * 1e3, p * 1e5)

    def _pq(self, p, q):
        self._as.update(CP.PQ_INPUTS, p * 1e5, q)

    def _tq(self, T, q):
        self._as.update(CP.QT_INPUTS, q, T + _K)

    def _get(self, setter, args, getter):
        try:
            if any(not math.isfinite(a) for a in args):
                return NAN
            setter(*args)
            return getter()
        except (ValueError, IndexError, RuntimeError):
            return NAN

    # -- (p, T) ---------------------------------------------------------------
    @_vectorize
    def h_pT(self, p, T):
        return self._get(self._pt, (p, T), lambda: self._as.hmass() / 1e3)

    @_vectorize
    def s_pT(self, p, T):
        return self._get(self._pt, (p, T), lambda: self._as.smass() / 1e3)

    @_vectorize
    def cp_pT(self, p, T):
        return self._get(self._pt, (p, T), lambda: self._as.cpmass() / 1e3)

    @_vectorize
    def rho_pT(self, p, T):
        return self._get(self._pt, (p, T), lambda: self._as.rhomass())

    @_vectorize
    def my_pT(self, p, T):
        return self._get(self._pt, (p, T), lambda: self._as.viscosity())

    @_vectorize
    def tc_pT(self, p, T):
        return self._get(self._pt, (p, T), lambda: self._as.conductivity())

    # -- (p, h) ---------------------------------------------------------------
    @_vectorize
    def T_ph(self, p, h):
        return self._get(self._ph, (p, h), lambda: self._as.T() - _K)

    @_vectorize
    def s_ph(self, p, h):
        return self._get(self._ph, (p, h), lambda: self._as.smass() / 1e3)

    @_vectorize
    def rho_ph(self, p, h):
        return self._get(self._ph, (p, h), lambda: self._as.rhomass())

    @_vectorize
    def cp_ph(self, p, h):
        """NaN inside the two-phase dome, as XSteam."""
        return self._get(self._ph, (p, h), lambda: self._as.cpmass() / 1e3)

    @_vectorize
    def x_ph(self, p, h):
        """Vapour fraction with XSteam semantics: 0 below the dome, 1 above, NaN above p_crit."""
        if not (self.p_triple < p < self.p_crit):
            return NAN
        hL, hV = self.hL_p(p), self.hV_p(p)
        if h > hV:
            return 1.0
        if h < hL:
            return 0.0
        return (h - hL) / (hV - hL)

    # -- (p, s) ---------------------------------------------------------------
    @_vectorize
    def h_ps(self, p, s):
        return self._get(lambda a, b: self._as.update(CP.PSmass_INPUTS, a * 1e5, b * 1e3),
                         (p, s), lambda: self._as.hmass() / 1e3)

    # -- (p, x) ---------------------------------------------------------------
    @_vectorize
    def h_px(self, p, x):
        if not (0.0 <= x <= 1.0):
            return NAN
        hL, hV = self.hL_p(p), self.hV_p(p)
        return hL + x * (hV - hL)

    # -- saturation, function of p -------------------------------------------
    @_vectorize
    def Tsat_p(self, p):
        return self._get(self._pq, (p, 0.0), lambda: self._as.T() - _K)

    @_vectorize
    def hL_p(self, p):
        return self._get(self._pq, (p, 0.0), lambda: self._as.hmass() / 1e3)

    @_vectorize
    def hV_p(self, p):
        return self._get(self._pq, (p, 1.0), lambda: self._as.hmass() / 1e3)

    @_vectorize
    def rhoL_p(self, p):
        return self._get(self._pq, (p, 0.0), lambda: self._as.rhomass())

    @_vectorize
    def rhoV_p(self, p):
        return self._get(self._pq, (p, 1.0), lambda: self._as.rhomass())

    @_vectorize
    def cpL_p(self, p):
        return self._get(self._pq, (p, 0.0), lambda: self._as.cpmass() / 1e3)

    @_vectorize
    def cpV_p(self, p):
        return self._get(self._pq, (p, 1.0), lambda: self._as.cpmass() / 1e3)

    # -- saturation, function of T -------------------------------------------
    @_vectorize
    def psat_T(self, T):
        return self._get(self._tq, (T, 0.0), lambda: self._as.p() / 1e5)

    @_vectorize
    def hL_T(self, T):
        return self._get(self._tq, (T, 0.0), lambda: self._as.hmass() / 1e3)

    @_vectorize
    def hV_T(self, T):
        return self._get(self._tq, (T, 1.0), lambda: self._as.hmass() / 1e3)

    @_vectorize
    def rhoL_T(self, T):
        return self._get(self._tq, (T, 0.0), lambda: self._as.rhomass())

    @_vectorize
    def CpL_T(self, T):
        return self._get(self._tq, (T, 0.0), lambda: self._as.cpmass() / 1e3)

    @_vectorize
    def CpV_T(self, T):
        return self._get(self._tq, (T, 1.0), lambda: self._as.cpmass() / 1e3)


class Isobutane:
    """Realprop-like isobutane (R600a) properties. Vapour fraction ``x_hp`` is in percent,
    clamped to 0 (subcooled) and 100 (superheated), which is how the thesis uses it."""

    def __init__(self, backend: str = "HEOS"):
        self._as = CP.AbstractState(backend, "Isobutane")
        self.p_crit = self._as.p_critical() / 1e5
        self.T_crit = self._as.T_critical() - _K

    def _get(self, pair, a, b, getter):
        try:
            if not (math.isfinite(a) and math.isfinite(b)):
                return NAN
            self._as.update(pair, a, b)
            return getter()
        except (ValueError, IndexError, RuntimeError):
            return NAN

    @_vectorize
    def h_tp(self, T, p):
        return self._get(CP.PT_INPUTS, p * 1e5, T + _K, lambda: self._as.hmass() / 1e3)

    @_vectorize
    def s_tp(self, T, p):
        return self._get(CP.PT_INPUTS, p * 1e5, T + _K, lambda: self._as.smass() / 1e3)

    @_vectorize
    def t_hp(self, h, p):
        return self._get(CP.HmassP_INPUTS, h * 1e3, p * 1e5, lambda: self._as.T() - _K)

    @_vectorize
    def cp_hp(self, h, p):
        return self._get(CP.HmassP_INPUTS, h * 1e3, p * 1e5, lambda: self._as.cpmass() / 1e3)

    @_vectorize
    def v_hp(self, h, p):
        return self._get(CP.HmassP_INPUTS, h * 1e3, p * 1e5, lambda: 1.0 / self._as.rhomass())

    @_vectorize
    def s_hp(self, h, p):
        return self._get(CP.HmassP_INPUTS, h * 1e3, p * 1e5, lambda: self._as.smass() / 1e3)

    @_vectorize
    def x_hp(self, h, p):
        hL = self.h_px(0.0, p)
        hV = self.h_px(1.0, p)
        if h >= hV:
            return 100.0
        if h <= hL:
            return 0.0
        return 100.0 * (h - hL) / (hV - hL)

    @_vectorize
    def t_px(self, p, x):
        return self._get(CP.PQ_INPUTS, p * 1e5, x, lambda: self._as.T() - _K)

    @_vectorize
    def h_px(self, x, p):
        return self._get(CP.PQ_INPUTS, p * 1e5, x, lambda: self._as.hmass() / 1e3)

    @_vectorize
    def p_tx(self, T, x):
        return self._get(CP.QT_INPUTS, x, T + _K, lambda: self._as.p() / 1e5)

    @_vectorize
    def h_sp(self, s, p):
        return self._get(CP.PSmass_INPUTS, p * 1e5, s * 1e3, lambda: self._as.hmass() / 1e3)


# Shared default instances. The AbstractState objects are not thread-safe; create
# your own instances for parallel runs.
water = Water()
isobutane = Isobutane()
