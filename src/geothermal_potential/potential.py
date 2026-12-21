"""Field-scale potential assessment: the role of Main (appendix XIV) and of the
potential_* scripts (called by the appendix, not printed; checked against the
original .m files).

For each cell of a reservoir slice: Dake inflow and Ramey wellbore give the
wellhead pressure, temperature and flow per well; the plant receives
``n_prod`` times the per-well flow (section 5: "two production wells, so the mass
flow rate doubles"); the economic model runs on productive cells. Cells with zero
reservoir pressure or non-positive wellhead pressure are not reservoir.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .economics import economics
from .inputs import defaults
from .plants import simulate
from .wellbore import WellboreInputs, ramey

PLANT_LABEL = {"dry_steam": "dry steam", "top_spillation": "dry steam with top spillation",
               "single_flash": "single flash", "binary": "binary"}


@dataclass
class FieldResult:
    plant: str
    depth: float
    K: float
    W_net: np.ndarray  # MW, (nx, ny, lifetime)
    LCOE: np.ndarray  # $/MWh, NaN where not productive
    NPV_end: np.ndarray  # $
    perf_min: np.ndarray  # SSC or SFC [kg/kWh]
    perf_max: np.ndarray
    eta_min: np.ndarray
    eta_max: np.ndarray
    T_prod: np.ndarray  # wellhead temperature, (nx, ny, lifetime)
    p_prod: np.ndarray
    m_total: np.ndarray  # kg/s to the plant
    reason: np.ndarray  # why a cell produces nothing
    residual_mass: np.ndarray  # max |mass residual| over components and years [kg/s]
    residual_energy: np.ndarray  # max |energy residual| [MW]
    well_length: np.ndarray | None = None  # production well length per cell [m]
    results: dict = field(default_factory=dict)  # (i, j) -> (PlantResult, EconomicResult)

    @property
    def MW_pot_year_end(self):
        return self.W_net[..., -1]

    def summary(self):
        """The performance printout at the end of Main."""
        ok = np.isfinite(self.LCOE)
        head = f"{PLANT_LABEL[self.plant]}, {self.depth/1000:.0f} km, K = {self.K:.0e} m²"
        if not ok.any():
            return f"{head}\nno productive cell"
        name = "SFC" if self.plant == "binary" else "SSC"
        return "\n".join([
            head,
            f"productive cells = {int(ok.sum())} of {ok.size}",
            f"net power year {self.W_net.shape[-1]}: {np.nanmin(self.MW_pot_year_end[ok]):.2f} to "
            f"{np.nanmax(self.MW_pot_year_end[ok]):.2f} MW, field total {np.nansum(self.MW_pot_year_end[ok]):.1f} MW",
            f"LCOEmin = {np.nanmin(self.LCOE):.2f}  LCOEmax = {np.nanmax(self.LCOE):.2f} $/MWh",
            f"{name}min = {np.nanmin(self.perf_min):.3f}  {name}max = {np.nanmax(self.perf_max):.3f} kg/kWh",
            f"eta_min = {np.nanmin(self.eta_min):.4f}  eta_max = {np.nanmax(self.eta_max):.4f}",
        ])


def assess(p_res, T_res, rho_res, depth, plant, K=1e-14, cfg=None, well=None, keep_results=False,
           wells_to_plant=None, well_length=None, slim_hole_length=None, progress=None,
           surface=None) -> FieldResult:
    """Run the whole chain on a 2D reservoir slice.

    wells_to_plant: how many wells feed the plant (default ``cfg.n_prod``, as in the
    potential_*.m scripts).
    surface: optional depth [m] of the ground surface of each cell (negative above
    the reference level). The wells then start at the local ground: their length is
    depth - surface, used by the wellbore (heat loss and wellhead pressure) and by
    the drilling cost. Without it every well is ``depth`` long, as in the thesis.
    well_length, slim_hole_length: passed to :func:`economics` (default: the well
    length).
    progress: optional callable progress(done, total), called after each row of cells.
    """
    cfg = cfg or defaults(plant, L_prod=depth)
    well = well or WellboreInputs(K=K, lifetime=cfg.lifetime)
    nx, ny = np.shape(p_res)
    if surface is None:
        Z = np.full((nx, ny), float(depth))
    else:
        Z = float(depth) - np.asarray(surface, float)
        p_res = np.where(Z > 0, p_res, 0.0)  # the reservoir level is above the ground there
        Z = np.where(Z > 0, Z, np.nan)
    ws = ramey(p_res, T_res, rho_res, np.where(np.isfinite(Z), Z, float(depth)), well)

    n = cfg.lifetime
    W_net = np.zeros((nx, ny, n))
    nanmap = np.full((nx, ny), np.nan)
    LCOE, NPV_end = nanmap.copy(), nanmap.copy()
    pmin, pmax, emin, emax = nanmap.copy(), nanmap.copy(), nanmap.copy(), nanmap.copy()
    rmass, renergy = nanmap.copy(), nanmap.copy()
    reason = np.full((nx, ny), "", dtype=object)
    m_total = ws.m_well * (cfg.n_prod if wells_to_plant is None else wells_to_plant)
    results = {}
    perf_key = "SFC" if plant == "binary" else "SSC"
    eta_key = "eta_th" if plant == "binary" else "eta_util"

    for i in range(nx):
        for j in range(ny):
            if p_res[i, j] == 0 or not np.isfinite(p_res[i, j]):
                reason[i, j] = "no reservoir"
                continue
            p_t, T_t = ws.p_prod[i, j], ws.T_prod[i, j]
            if np.any(p_t <= 0):
                reason[i, j] = "non-positive wellhead pressure"
                continue
            m_t = np.full(n, m_total[i, j])
            r = simulate(plant, p_t, T_t, m_t, cfg)
            led = r.extra.get("ledger")
            if led is not None:
                rmass[i, j], renergy[i, j] = led.max_abs()
            if not r.feasible or not np.all(r.W_net > 0):
                reason[i, j] = r.reason or "net power not positive"
                continue
            W_net[i, j] = r.W_net
            econ = economics(r, cfg, well_length=Z[i, j] if well_length is None else well_length,
                             slim_hole_length=Z[i, j] if slim_hole_length is None else slim_hole_length)
            LCOE[i, j] = econ.LCOE
            NPV_end[i, j] = econ.NPV_end
            perf, eta = r.metrics[perf_key], r.metrics[eta_key]
            pmin[i, j], pmax[i, j] = np.min(perf), np.max(perf)
            emin[i, j], emax[i, j] = np.min(eta), np.max(eta)
            if keep_results:
                results[(i, j)] = (r, econ)
        if progress is not None:
            progress(i + 1, nx)

    return FieldResult(plant=plant, depth=depth, K=K, W_net=W_net, LCOE=LCOE, NPV_end=NPV_end,
                       perf_min=pmin, perf_max=pmax, eta_min=emin, eta_max=emax, T_prod=ws.T_prod,
                       p_prod=ws.p_prod, m_total=m_total, reason=reason, residual_mass=rmass,
                       residual_energy=renergy, well_length=Z, results=results)
