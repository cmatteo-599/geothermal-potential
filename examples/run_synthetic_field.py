"""Run the whole chain on the synthetic field and write summaries, plots and
animations to ./output (or the folder given)."""

import sys
from pathlib import Path

import numpy as np

# Use the package next to this script, even if another copy is installed with pip.
_SRC = Path(__file__).resolve().parents[1] / "src"
if _SRC.is_dir():
    sys.path.insert(0, str(_SRC))

from geothermal_potential.field import synthetic_field  # noqa: E402
from geothermal_potential.field3d import animate_depth_sweep, field_3d  # noqa: E402
from geothermal_potential.inputs import defaults
from geothermal_potential.plants import simulate
from geothermal_potential.plotting import (animate_field, animate_tq, cell_timeseries, energy_flows, field_maps,
                                           filter_dp_chart, tq_diagram, ts_diagram)
from geothermal_potential.potential import assess
from geothermal_potential.wellbore import WellboreInputs, ramey

out = Path(sys.argv[1] if len(sys.argv) > 1 else "output")
out.mkdir(parents=True, exist_ok=True)
field = synthetic_field()

CASES = [(2000, 1e-14), (2000, 1e-15), (3000, 1e-14), (3000, 1e-15)]
PLANTS = ["dry_steam", "single_flash", "binary"]

lines = []
runs = {}
for depth, K in CASES:
    p, T, rho = field.slice(depth)
    for plant in PLANTS:
        fr = assess(p, T, rho, depth, plant, K=K)
        runs[(depth, K, plant)] = fr
        lines.append(fr.summary())
        lines.append("")
(out / "summary.txt").write_text("\n".join(lines))
print("\n".join(lines))

# field maps: the three plant types side by side, one figure per depth and permeability
for depth, K in CASES:
    field_maps([runs[(depth, K, plant)] for plant in PLANTS], field,
               out / f"maps_{depth // 1000}km_K{K:.0e}.png")

# one cell in detail: the hottest cell at 3 km, dry steam, both permeabilities
depth = 3000
p, T, rho = field.slice(depth)
i, j = np.unravel_index(np.argmax(T), T.shape)
cell = (slice(i, i + 1), slice(j, j + 1))
series, dry = {}, {}
for K in (1e-14, 1e-15):
    ws = ramey(p[cell], T[cell], rho[cell], depth, WellboreInputs(K=K))
    cfg = defaults("dry_steam", L_prod=depth)
    r = simulate("dry_steam", ws.p_prod[0, 0], ws.T_prod[0, 0], np.full(30, cfg.n_prod * ws.m_well[0, 0]), cfg)
    series[f"K = {K:.0e} m²"] = (r, ws.T_prod[0, 0])
    dry[K] = r
cell_timeseries(series, out / "cell_dry_steam_timeseries.png",
                f"Hottest cell at 3 km (x = {field.x[i]:.1f} km, y = {field.y[j]:.1f} km), dry steam plant")
ts_diagram({"dry steam": dry[1e-14]}, out / "ts_dry_steam.png", "Dry steam plant, hottest cell at 3 km, year 1")

# a liquid-dominated cell (hottest cell with a wellhead below 200 degC) for single flash and binary
K = 1e-14
wh = ramey(p, T, rho, depth, WellboreInputs(K=K))
Tcell = np.where(np.isfinite(wh.T_prod[..., 0]) & (wh.T_prod[..., 0] < 200), T, -1)
i2, j2 = np.unravel_index(np.argmax(Tcell), T.shape)
cells = {}
for plant in ("single_flash", "binary"):
    cfg = defaults(plant, L_prod=depth)
    cells[plant] = simulate(plant, wh.p_prod[i2, j2], wh.T_prod[i2, j2], np.full(30, cfg.n_prod * wh.m_well[i2, j2]),
                            cfg)
ts_diagram({"single flash": cells["single_flash"]}, out / "ts_single_flash.png",
           "Single flash plant, liquid-dominated cell at 3 km, year 1")
if cells["binary"].feasible:
    tq_diagram(cells["binary"], out / "tq_binary.png", "Binary plant: heat exchanger profiles, year 1")
    animate_tq(cells["binary"], out / "tq_binary.gif", "Binary plant heat exchangers over the plant life")

# where the wellhead heat goes, year 1
energy_flows({"Dry steam (hottest cell)": dry[1e-14], "Single flash": cells["single_flash"],
              "Binary": cells["binary"]}, out / "energy_flows.png",
             "Where the wellhead heat goes, year 1 (3 km, K = 1e-14 m²)")

# cyclone filter pressure drop against wellhead pressure, for three design inlet velocities
filter_dp_chart(out / "filter_pressure_drop.png", defaults("dry_steam"))

# the field in 3D, cut at 3 km through its hottest part, and the cut sweeping down
field_3d(field, out / "field_3d.png", depth=3000.0, x_cut=8.5, y_cut=6.5)
animate_depth_sweep(field, out / "field_depth_sweep.gif", x_cut=8.5, y_cut=6.5)

# animations of the field over the plant life
animate_field(runs[(3000, 1e-14, "dry_steam")], field, out / "field_dry_steam_3km.gif")
animate_field(runs[(3000, 1e-14, "binary")], field, out / "field_binary_3km.gif")
print("outputs in", out.resolve())
