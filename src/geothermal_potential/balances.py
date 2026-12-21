"""Mass and energy ledger for every component of a plant, at every time step.

Project rule: every code that computes energy on fluids must respect continuity,
mass and energy conservation. Each plant model fills a :class:`Ledger` as it
computes its states; :meth:`Ledger.table` then gives, per component and per year,

    mass residual    = sum(m_in) - sum(m_out)                       [kg/s]
    energy residual  = sum(m h)_in + W_in - sum(m h)_out - W_out - Q_out   [MW]

Every residual must be zero to round-off; the tests check it for every plant.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Entry:
    component: str
    ins: list  # list of (label, m [kg/s], h [kJ/kg])
    outs: list
    work_in: np.ndarray  # MW
    work_out: np.ndarray  # MW
    heat_out: np.ndarray  # MW (heat rejected to the surroundings)
    note: str = ""

    def _sum(self, streams, energy):
        total = np.zeros_like(self.work_in)
        for _, m, h in streams:
            total = total + (np.asarray(m, float) * np.asarray(h, float) / 1e3 if energy else np.asarray(m, float))
        return total

    def mass_residual(self):
        return self._sum(self.ins, False) - self._sum(self.outs, False)

    def energy_residual(self):
        return self._sum(self.ins, True) + self.work_in - self._sum(self.outs, True) - self.work_out - self.heat_out

    def throughput(self):
        """Energy flow into the component (MW), used to make residuals relative."""
        thr = np.zeros_like(self.work_in)
        for _, m, h in self.ins:
            thr = thr + np.abs(np.asarray(m, float) * np.asarray(h, float)) / 1e3
        return np.where(thr > 0, thr, np.abs(self.work_in) + np.abs(self.work_out))


@dataclass
class Ledger:
    n: int
    entries: list = field(default_factory=list)

    def add(self, component, ins, outs, work_in=0.0, work_out=0.0, heat_out=0.0, note=""):
        z = np.zeros(self.n)
        self.entries.append(Entry(component, ins, outs, z + work_in, z + work_out, z + heat_out, note))

    def table(self):
        """{component: {"mass": array, "energy": array, "energy_rel": array, "note": str}}"""
        out = {}
        for e in self.entries:
            de = e.energy_residual()
            thr = e.throughput()
            out[e.component] = {
                "mass": e.mass_residual(),
                "energy": de,
                "energy_rel": np.divide(de, thr, out=np.zeros_like(de), where=thr > 0),
                "note": e.note,
            }
        return out

    def max_abs(self):
        """Largest absolute mass [kg/s] and energy [MW] residual over components and years."""
        t = self.table()
        if not t:
            return 0.0, 0.0
        m = max(float(np.nanmax(np.abs(v["mass"]))) for v in t.values())
        en = max(float(np.nanmax(np.abs(v["energy"]))) for v in t.values())
        return m, en

    def summary(self, year=0):
        lines = [f"{'component':<28}{'mass [kg/s]':>14}{'energy [MW]':>14}{'energy [%]':>12}"]
        for name, v in self.table().items():
            lines.append(f"{name:<28}{v['mass'][year]:>14.3e}{v['energy'][year]:>14.3e}"
                         f"{100 * v['energy_rel'][year]:>12.3f}")
        return "\n".join(lines)
