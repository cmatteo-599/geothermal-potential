"""Plant state points and results.

The thesis stores each state point as a 9 x lifetime matrix with rows
(p, T, m, cp, rho, h, s, x, e). :class:`State` keeps the same nine properties as
named arrays over the years, and :meth:`State.matrix` returns the thesis layout.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

ROWS = ("p", "T", "m", "cp", "rho", "h", "s", "x", "e")
UNITS = ("bar", "degC", "kg/s", "kJ/kgK", "kg/m3", "kJ/kg", "kJ/kgK", "-", "kJ/kg")


def _arr(v, n):
    a = np.asarray(v, dtype=float)
    return np.full(n, float(a)) if a.ndim == 0 else a.astype(float).copy()


@dataclass
class State:
    """One state point over the plant life. Vapour fraction x is 0..1 for water and
    0..100 (percent) for isobutane, as in the thesis."""

    name: str
    fluid: str
    p: np.ndarray
    T: np.ndarray
    m: np.ndarray
    cp: np.ndarray
    rho: np.ndarray
    h: np.ndarray
    s: np.ndarray
    x: np.ndarray
    e: np.ndarray

    def matrix(self) -> np.ndarray:
        """9 x lifetime matrix in the thesis row order."""
        return np.vstack([getattr(self, r) for r in ROWS])

    @property
    def H(self) -> np.ndarray:
        """Enthalpy flow m*h in kW."""
        return self.m * self.h


def make_state(name, fluid, n, **props) -> State:
    return State(name=name, fluid=fluid, **{r: _arr(props.get(r, np.nan), n) for r in ROWS})


def water_state(W, name, p, h, m, n, h0, s0, T0, T=None, cp=None, rho=None):
    """Water state from (p, h), the way the thesis scripts fill a state matrix."""
    p = _arr(p, n)
    h = _arr(h, n)
    T = W.T_ph(p, h) if T is None else _arr(T, n)
    s = W.s_ph(p, h)
    return make_state(
        name, "water", n, p=p, T=T, m=m,
        cp=W.cp_ph(p, h) if cp is None else cp,
        rho=W.rho_ph(p, h) if rho is None else rho,
        h=h, s=s, x=W.x_ph(p, h), e=(h - h0) - (T0 + 273.15) * (s - s0),
    )


def orc_state(R, name, p, h, m, n, h0, s0, T0, T=None):
    """Isobutane state from (p, h), as the Realprop calls in the binary script."""
    p = _arr(p, n)
    h = _arr(h, n)
    T = R.t_hp(h, p) if T is None else _arr(T, n)
    s = R.s_hp(h, p)
    return make_state(
        name, "isobutane", n, p=p, T=T, m=m, cp=R.cp_hp(h, p), rho=1.0 / R.v_hp(h, p),
        h=h, s=s, x=R.x_hp(h, p), e=(h - h0) - (T0 + 273.15) * (s - s0),
    )


@dataclass
class PlantResult:
    """Output of one plant simulation over its lifetime (one cell of the field)."""

    plant: str
    years: np.ndarray
    W_net: np.ndarray  # MW
    states: dict = field(default_factory=dict)  # name -> State
    power: dict = field(default_factory=dict)  # MW, positive = produced or consumed as named
    heat: dict = field(default_factory=dict)  # MWth
    extra: dict = field(default_factory=dict)  # values the economic model needs
    metrics: dict = field(default_factory=dict)  # SSC/SFC, efficiencies
    feasible: bool = True
    reason: str = ""

    @property
    def productive(self) -> bool:
        return bool(np.any(self.W_net > 0))


def zero_result(plant, n, reason, **kw) -> PlantResult:
    """No plant in this cell: zero net power every year, with the reason."""
    return PlantResult(plant=plant, years=np.arange(1, n + 1), W_net=np.zeros(n),
                       feasible=False, reason=reason, **kw)
