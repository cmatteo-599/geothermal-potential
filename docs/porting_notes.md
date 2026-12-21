# Porting notes: from the thesis MATLAB code to this model

This package starts from the MATLAB code of the thesis (appendix I–XIV, pp. 86–151,
checked line by line against the original final `.m` files) and keeps one model:
the same chain and equations, with every component conserving mass and energy.
Section 2 lists each place where the thesis code does not, and what this model
does instead.

A line-by-line copy of the thesis code was built first (version 0.2.0, archived
separately, not in this repository). On the thesis's own
wellhead matrices it reproduced the thesis maps: dry steam and single flash in
every cell, binary within 0.2–1 %. That check is what supports the parts this
model shares with the thesis (properties, wellbore, cycles, economics). The copy
was then removed (decision of 16 Dec 2026): only the corrected model remains.

## 1. Inputs and steps the appendix does not print

| # | Gap | This model | Source |
|---|---|---|---|
| G1 | `potential_*.m` loops (called by Main, not printed) | `potential.assess()`: Ramey per cell, plant fed by `n_prod` × per-well flow, economics on cells with positive net power every year; a cell is skipped unless the wellhead pressure is positive every year | original `potential_*.m` |
| G2 | Pressure integration of the 3D field (4.1.3) | p(z_k) = p(z_k−1) + ρ_L(T(z_k)) g δz from the pressure at the top level (1 bar in the synthetic field, 101325 Pa in the thesis grid), ρ_L capped at the critical temperature | thesis text, original matrix generator |
| G3 | `rho3km`, the reservoir density | input `rho_res` (density of the reservoir model); the synthetic field uses ρ_L(T_res) | |
| G4 | Single flash: separator pressure, injection depth, injection temperature, tower fan ratio | 6.2 bar, 1500 m, 25 °C, fan ratio 60 kWth/kWe | thesis runs; `single_flash.m` sets the fan ratio to 60 inside the tower loop |
| G5 | Production well length in the economics: hard-coded 3000 m (binary), 2000 m (steam plants); slim holes 3000 m or the well length | the production depth `L_prod`; `economics(..., well_length=, slim_hole_length=)` override | |
| G6 | Top spillation revenue vector one element short | a zero for year 0 | |

Injection depth: half the production depth for dry steam (`L_inj = None`, as in
`dry_steam_pure_electricity.m`), 1500 m for binary and single flash, 5 bar
injection pressure for top spillation (hard-coded in its script).

## 2. Corrections to the thesis code

The ledger of every component closes to round-off (below 1e-9 MW and 1e-9 kg/s,
checked by the tests for every plant and every year), and the wellhead heat splits
exactly into net power, auxiliaries, generator loss, cooling tower heat and the
outlet streams (`plotting.energy_split`).

| # | Thesis code | This model | Why |
|---|---|---|---|
| C1 | Wellhead state: h at the uncapped pressure, then the pressure capped at 35 bar and h recomputed from (p₁, T) (dry steam, binary) or from (p₁, x) (single flash) | 35 bar cap and filter are an isenthalpic valve: h₁ = h_prod | The recomputation creates energy. For single flash every liquid wellhead becomes saturated liquid at the capped pressure: a 200 °C wellhead at 60 bar gets h₁ = 1050 instead of 854 kJ/kg, the steam flow doubles (17.95 vs 8.56 kg/s) and net power goes from 1.7 to 7.1 MW. This is also why the thesis finds the same SSC (8.688 kg/kWh) in every cell |
| C2 | Direct-contact condenser duty `h2 - h3*(1-x_ncg)` per kg of steam plus NCG | (1 − x_ncg)(h₂ − h₃): only water condenses, NCG passes through | The NCG share of the exhaust enthalpy was dumped into the condensate: 2.6 % of the condenser inflow |
| C3 | Spray water enters the condenser as saturated liquid at T_inj, while the tower outlet is h(p₅, T_inj) and the circulation pump work goes nowhere | spray enthalpy = tower outlet + circulation pump work | energy consistency |
| C4 | Pump power m v Δp / η, with the outlet enthalpy computed independently (isothermal for the blowdown pumps) | outlet enthalpy from the isentropic rise and η, power = m Δh | pump work must appear in the stream; for liquids the two forms agree within a few % |
| C5 | Single flash: separated brine is neither pumped nor counted downstream | brine reinjected through the blowdown pump at the injection pressure | the mass balance lost the brine (82 kg/s of 100 kg/s in the test case), and its pump power was missing |
| C6 | Binary cooling water at T_ORC,liquid − ΔT = 10 °C with 20 °C ambient | T_amb + approach (5 K), decision of 16 Dec 2026 | Cooling water below ambient breaks the second law, and the tower cost law turns negative (−12.3 M$ for the cheapest binary cell of the synthetic field) |
| C7 | Binary turbine outlet 4 bar | saturation pressure at the water outlet + 5 K pinch (35 °C → 4.65 bar) | 4 bar condenses isobutane at 29.6 °C, below the 30 °C water outlet |
| C8 | Binary condenser outlet fixed at 15 °C and pump outlet fixed at (15 °C, 25 bar) | saturated liquid out of the condenser, pump outlet = inlet + pump work | the ORC cycle did not close (0.3 % residual) |
| C9 | Evaporator: brine gives Q/ε (ε from chart bands, 0.80–0.97), isobutane takes Q; condenser water takes 0.99 Q | adiabatic exchangers: both sides exchange Q | 3–20 % of the evaporator duty disappeared |
| C10 | Ramey wellhead temperature `G Z + Ts − G B + (T + G B − Ts) e^(−Z/B)`, G = −g | closed form `Ts + g B (1 − e^(−Z/B))` | `Ramey_analytical.m` is the injection-well solution; the production-well code keeps `Ts` where the inlet formation temperature belongs. The printed expression doubles the heat loss for large B and can fall below the surface temperature (baseline document) |
| C11 | Top spillation revenue: m h_prod η CF hours, kWh counted as dollars, brownfield only | m (h_prod − h₀) η CF hours × heat price, both field types | unit error; delivered heat is an enthalpy difference |
| C12 | Dry steam and top spillation, printed `R_Hg = Runiversal/xHg*1000` | molar mass of mercury, as in the original `.m` files | print error: the compressor would take 43.4 MW instead of 0.97 MW at 100 kg/s, 30 bar, 260 °C |
| C13 | Pump powers below zero raised to a fractional power in the cost laws (MATLAB returns a complex number) | clipped at zero | none for the default cases |
| C14 | Binary plant skipped when the wellhead is above 200 °C every year (`main/binary.m`) | optional, `T_wellhead_max` (off by default) | a plant-selection rule, not a physical limit; the field maps show where each plant type pays off |
| C15 | Cyclone filter: ΔH ρ_V v² / (2 ρ_L g) through a fixed 0.4 m diameter, multiplied by 98.0665 (dry steam) or 1 (other plants) | Δp = ΔH × ½ (ρ_V v_V² + ρ_L v_L²), ΔH = 10 inlet velocity heads; inlet area sized once, on the year with the largest flow, for 25 m/s of steam or 3 m/s of liquid (decisions of 18 Dec 2026; 3 m/s for liquid confirmed by M. Cornetto) | The thesis expression is the height of a liquid column (Leith and Mehta write it for a manometer); in pascal it is ΔH ½ ρ_V v². Treating metres as cm (×98.0665) or dropping the conversion (×1) gave 0.03 bar or less; with a 0.4 m inlet the correct form gives 2.4 bar at 100 kg/s and 30 bar. Sized for 25 m/s (geothermal separators use about 20 to 45 m/s), dry steam drops about 0.15 to 0.5 bar between 10 and 35 bar, and brine about 0.4 bar. The filter stays isenthalpic. A single flash wellhead must stay above the separator pressure after the filter |
| C16 | Every production well is Z = 3000 m long, measured from the reference level (level 0), while the reservoir pressure is the hydrostatic column from the local ground, which on the thesis grid lies up to +1500 m above level 0 | Each well starts at the local ground surface (top of the first level with a temperature): its length is the production depth plus the ground elevation, and the wellhead pressure p_res − ρ_L(T_wh) g Z, the Ramey heat loss and the drilling cost use that length (decision of 18 Dec 2026; `Field.surface()`, `assess(surface=...)`, option in the input window) | A wellhead sits on the ground. With Z measured from level 0 the liquid column between level 0 and the ground stays in the wellhead pressure: about 90 bar under 1000 m of mountain. On a flat field (the synthetic one) nothing changes |
| C17 | Single flash, state 2 after the flash valve: mixture density x ρ_V + (1 − x) ρ_L (`single_flash.m`) | homogeneous density 1 / (x / ρ_V + (1 − x) / ρ_L), equal to the IF97 density at (p, h) | The specific volumes of the two phases add, not their densities: at 6.2 bar and x = 0.18 the thesis value is 747 kg/m³ against 18 kg/m³. The value is only reported (state 2 in the outputs and the 3D plant page); no balance, power or cost uses it |

## 3. Effect on the synthetic field (3 km, K = 1e-14 m²)

| Plant | Thesis code (v0.2.0 copy) | This model |
|---|---|---|
| Dry steam | 7 cells, 500 MW, LCOE ≥ 77 $/MWh | 7 cells, 488 MW, ≥ 77 |
| Single flash | 181 cells, 330 MW, ≥ 64 | 20 cells, 64 MW, ≥ 265 |
| Binary (no 200 °C test) | 41 cells, 83 MW, ≥ 111 | 58 cells, 90 MW, ≥ 691 |

Single flash loses most cells because of C1 (the thesis creates the steam it
sells). Binary LCOE rises because of C6: with a real tower approach the cooling
tower dominates the binary CAPEX. The filter (C15) costs dry steam about 1 MW
over the field (0.2 %); single flash does not change, because the flash to the
separator pressure is isenthalpic whatever the pressure after the filter.

## 4. Property libraries

* Water: CoolProp `IF97` backend, the formulation XSteam implements. `x_ph`
  returns 0 below and 1 above the dome, and cp is NaN inside it, as XSteam does.
* Isobutane: CoolProp reference equation (Bücker and Wagner 2006). Realprop may use
  a different equation; against the thesis binary maps the difference is 0.2 %.
  Vapour fraction is returned in percent, as the thesis code expects.

## 5. Open points and next steps

* Cyclone filter: ΔH from the actual geometry (Shepherd and Lapple give ΔH = K ab/De²,
  8 for the standard Lapple proportions) and separation efficiency.
* Wellhead pressure from the flowing bottomhole pressure (0.7 p_res, used for the
  inflow) and a flowing column with friction, instead of p_res minus a static column.
* Wet cooling tower evaporation and make-up water; analytic ε-NTU and UA per
  segment; 3 % brine pressure drop in the evaporator; ORC flow sized on year 30;
  text-versus-code constants (O&M, freight, turbine cost coefficients); cooling
  tower cost law with a realistic approach; time steps shorter than a year.
