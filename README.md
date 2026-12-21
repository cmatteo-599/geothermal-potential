# geothermal-potential

Geothermal potential assessment in Python: from a subsurface temperature field to
net power, LCOE and NPV of dry steam, single flash and binary (ORC) plants.

This is a Python port of the MATLAB code written for the MSc thesis *A new code for
geothermal potential assessment: power production in medium-high geothermal
systems* (M. Cornetto, Energy and Nuclear Engineering, October 2024). It is the
first step of a set of open-source energy codes; the plan is to deepen each part
(heat exchanger sizing, off-design plant operation, reservoir decline) from here.

## The chain

```
temperature field ─► hydrostatic pressure ─► Dake inflow ─► Ramey wellbore ─► plant cycle ─► CAPEX, LCOE, NPV
   (field.py)           (wellbore.py)        (wellbore.py)   (wellbore.py)     (plants/)     (economics.py)
```

| Thesis (appendix) | Python |
|---|---|
| I–IV Askinput_* | `inputs.py` (dataclass defaults, `ask_inputs()` for the interactive questions) |
| V Binary | `plants/binary.py` |
| VI Dry_steam_pure_electricity | `plants/dry_steam.py` |
| VII Dry_steam_top_spillation | `plants/dry_steam.py` (`top_spillation`) |
| VIII Single_flash | `plants/single_flash.py` |
| IX–XII Economic_model_* | `economics.py` |
| XIII Ramey model | `wellbore.py` |
| XIV Main, potential_* | `main.py` (the start file), `potential.py`, `__main__.py` |
| XSteam, Realprop | `properties.py` (CoolProp: IAPWS-IF97 for water, reference EOS for isobutane) |

## Conservation

Every plant model enforces continuity, mass and energy conservation in each
component and each year. Each plant fills a mass and energy ledger
(`balances.py`) whose residuals are zero to round-off, and the tests check it.
Where the thesis code did not conserve mass or energy, this model differs; the
list, with the reasons and the effect on results, is in
[docs/porting_notes.md](docs/porting_notes.md). Binary cooling water comes from
the tower at ambient plus an approach.

## Install and run

`main.py`, at the top of the folder, starts everything, as Main.m did in the
thesis. Open a terminal in the folder (on Windows: type `cmd` in the address bar
of the folder and press Enter), install the packages once, then start it:

```bash
python -m pip install -r requirements.txt   # once: numpy, CoolProp, matplotlib, pillow, scipy

python main.py                                # the input window (or double-click main.py on Windows)
python main.py --plant binary --depth 3000 --K 1e-14   # one run without the window
python main.py --interactive                  # the Askinput questions in the terminal
python main.py --help                         # every option
```

`main.py` always runs the code in the `src` folder next to it, even if another
copy of the package is installed, and it says which package is missing if the
install step was skipped.

Other scripts and the tests:

```bash
python examples/run_synthetic_field.py output/   # every plot and animation of the synthetic field
python examples/run_plant_3d.py                  # the 3D plant page of each plant type
python -m pip install pytest
python -m pytest
```

To install the code as a package instead (`pip install -e ".[mat,test]"`),
`python -m geothermal_potential` and `geothermal-potential-gui` start the same
window. If an older copy is installed that way, run `pip uninstall -y
geothermal-potential` first.

## Input window

`python main.py` (or a double-click on `main.py`) opens a window built from the
`askinput_*.m` questions:

1. choose one plant type: dry steam, dry steam with top spillation, single flash
   or binary;
2. in the *Field* tab pick the reservoir data: the synthetic example field, your
   own 3D temperature `.mat` (as `T3D_ascending.mat` of the thesis, with an
   optional reservoir mask, the cell size and the elevation of the first level),
   or pressure, temperature and density `.mat` slices at one depth;
3. press *Build the field and view it in 3D*. The 3D view shows the field block
   with a horizontal cut and two vertical cuts, moved with sliders (the block
   rotates with the mouse), the map at the cut depth and a vertical section with
   the isotherms; temperature, pressure or density. *Play depth sweep* moves the
   horizontal cut down through the field, *Save the sweep as GIF* writes that
   animation to the output folder, and *Use this depth for the production well*
   sets the production depth;
4. the tabs *Site and wells*, *Plant* and *Economics* show only the inputs that
   plant needs, filled with the preset values, with units, typical values and the
   allowed range; change what you know (a comma works as decimal separator,
   *Reset to preset values* restores them);
5. press *Run*. Wrong inputs are marked in red before anything runs. The field is
   computed in the background (about half a minute for the 15 × 15 example), then
   a results window shows the summary, the field cut at the production depth in
   3D, the field maps, the energy balance of the best cell, its T–s or T–Q diagram
   and the field net power animation. *Open the 3D plant* opens the plant in the
   web browser (next section).

One plant, one depth and one permeability are run at a time.

Every file is saved in the output folder: `<plant>_<depth>km_K<K>_summary.txt`
(results and the inputs used), `_cells.csv` (one row per cell), `_field_3d.png`,
`_maps.png`, `_energy_best_cell.png`, `_Ts_best_cell.png` or `_TQ_best_cell.png`,
`_plant_3d.html`, `_field.gif`, and `<field>_T_depth_sweep.gif` when saved from the
3D view. The
window uses tkinter, which comes with the Python installer from python.org on
Windows and macOS (on Linux: `sudo apt install python3-tk python3-pil.imagetk`).

A 3D temperature field is read with `load_mat_field(T_file, mask_file, dx, dy, dz,
top_elevation)`. Depths are measured from the reference level (z = k dz −
top_elevation); pressure and density come from the hydrostatic liquid column from
1 bar at the first level, and levels without temperature (air above the ground)
add no weight, as in `P_T_matrix_gen_at_given_z.m`. Cells outside the mask are not
produced. Each production well starts at the local ground surface (the top of the
first level with a temperature), so under a mountain it is longer than the
production depth; its length sets the wellhead pressure, the Ramey heat loss and
the drilling cost (correction C16; the window option can switch it off to measure
every well from the reference level, as in the thesis). `field3d.field_3d()` and
`field3d.animate_depth_sweep()` draw the 3D view and the sweep from scripts.

## 3D plant

Each run also writes `<plant>_<depth>km_K<K>_plant_3d.html`: a simple 3D drawing
of the chosen plant (production wells, cyclone filter, flash valve and separator or
evaporator, turbine, generator, condenser, NCG compressor and stack, cooling tower,
pumps, injection wells and the pipes between them) that opens in any web browser.
The page is self-contained (the [three.js](https://threejs.org) library, MIT
licence, is bundled in it), so it works offline and can be sent to someone else.

- Drag to rotate, right-drag to pan, scroll to zoom, double-click to fly to a part.
- Hover over a pipe for its state; click it for the full state: pressure,
  temperature, saturation temperature, enthalpy, entropy, vapour fraction,
  density, exergy, mass flow and enthalpy flow, with the phase (subcooled,
  two-phase, superheated) and where the pipe comes from and goes.
- Click a machine for its key numbers (power, heat duty, area, pressure drop, …)
  and its mass and energy balance from the ledger, residuals included.
- The year slider and *Play* move through the plant life; every number, colour
  and the chart *Over the plant life* follow.
- Moving pulses show the flow, faster where the fluid moves faster (mass flow over
  density and pipe area): short pulses for liquid, bubbles for two-phase flow,
  long waves for vapour and gas. The tower fans and the turbine shaft turn with
  their power; the plumes over the tower and the vent stack grow with the heat
  rejected and the gas vented.
- Pipes are coloured by temperature, pressure (log scale) or fluid (geothermal
  fluid, cooling water and condensate, isobutane, non-condensable gas).
- *Tour* visits the machines in the order the fluid meets them, with each one's
  numbers and balance in the side panel; *Reset view* goes back to the whole
  plant; *wells underground* shows the well casings below the ground (schematic).
- The machines are drawn as in a real plant (vessels on skirts with platforms and
  ladders, turbine casing and generator on a concrete table, three-cell tower,
  wellheads with their valves), the pipes with bends, flanges and supports, on a
  fenced gravel yard with roads, the power line, trees and hills, under the sun.
- The best cells of the field (up to six) can be chosen from a list.

Everything shown comes from the model: the numbered states of each plant, the
streams of the mass and energy ledger, and the power and heat of each component.
A few streams the model does not store as states are completed from the ledger
with mass and energy balances, and the page says so: the spray water after the
circulation pump, the gas after the NCG compressor (outlet temperature from the
compressor power), and in the single flash plant the brine and blowdown water mixed
in the injection line (adiabatic mixing). Every drawn junction and machine keeps
inflow equal to outflow (tested). The drawing is a schematic, not to scale.

`examples/run_plant_3d.py` writes the page of each plant type on the synthetic
field and opens one; from Python, `plant3d.plant_3d(field_result, field, cfg,
path)` writes it for any run made with `assess(..., keep_results=True)`. The page
script is `web/plant3d.js`, bundled into
`src/geothermal_potential/web/plant3d.bundle.js` (see `web/README.md`).

From Python:

```python
import numpy as np
from geothermal_potential import synthetic_field, assess, simulate, defaults

field = synthetic_field()
p, T, rho = field.slice(3000)                       # reservoir slice at 3 km
fr = assess(p, T, rho, 3000, "dry_steam", K=1e-14)
print(fr.summary())

# one plant on given wellhead conditions (bar, degC, kg/s per year)
r = simulate("binary", np.full(30, 20.0), np.full(30, 160.0), np.full(30, 100.0), defaults("binary"))
print(r.W_net[0], r.extra["ledger"].summary())
```

## Data

The thesis case study used a private temperature field. It is not, and will not
be, part of this repository. The examples use `synthetic_field()`, a generic
field with a conductive background and a buried thermal anomaly. Private `.mat`
slices can be read with `field.load_mat_slice()`; keep them under `data/private/`,
which git ignores.

## Outputs

`examples/run_synthetic_field.py` writes field maps (net power, LCOE, NPV) of the
three plant types for each depth and permeability, the time series of one cell,
T–s diagrams, binary T–Q diagrams, a chart of where the wellhead heat goes in
each plant (net power, auxiliaries, cooling tower, reinjection), the cyclone
filter pressure drop against wellhead pressure for three design velocities, and GIF
animations over the 30-year life: the field net-power map and the binary heat
exchanger profiles.

## Status

Version 0.7.0: one model, the thesis chain with mass and energy conserved, an
input window to look at the field in 3D, choose the depth and run one plant type
with changed inputs, and a 3D plant page with the fluid state at every point,
realistic machines, moving flow, plumes and a guided tour. Version
0.2.0 (archived outside this repository) was the line-by-line copy of the thesis code, checked
against the original files and the thesis maps. Next steps are in
docs/porting_notes.md.

## Licence

MIT, see [LICENSE](LICENSE). The 3D plant page bundles
[three.js](https://threejs.org) (MIT); the fluid properties come from
[CoolProp](http://www.coolprop.org) (MIT). If you use this code in research,
please cite the thesis it comes from: M. Cornetto, *A new code for geothermal
potential assessment: power production in medium-high geothermal systems*, MSc
thesis, Energy and Nuclear Engineering, October 2024.
