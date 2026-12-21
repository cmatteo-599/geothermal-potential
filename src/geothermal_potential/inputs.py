"""User inputs and their thesis defaults (appendix I to IV, the Askinput_* scripts).

Each MATLAB Askinput script asked "Want to set X? 1=yes, 0=no" for every
parameter and fell back to a default. Here the defaults are dataclass fields, and
:func:`ask_inputs` reproduces the interactive questions for anyone who prefers them.

Constants that the MATLAB economic scripts hard-code (WACC, O&M fraction, cost
indices) are kept in :mod:`geothermal_potential.economics`.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, replace

INCH = 0.0254

# Drilling success rate by geological formation (Askinput, "sourcetype")
SUCCESS_RATE = {"sedimentary": 0.95, "fractured": 0.75, "basement": 0.9}


def _f(default, prompt, unit="-", lo=None, hi=None):
    return field(default=default, metadata={"prompt": prompt, "unit": unit, "lo": lo, "hi": hi})


@dataclass
class CommonInputs:
    """Inputs shared by every plant type."""

    T0: float = _f(20.0, "ambient temperature", "degC")
    p0: float = _f(1.0, "ambient pressure", "bar")
    lifetime: int = _f(30, "lifetime of the plant", "years", 1)
    time_step_per_year: int = _f(1, "time steps per year (only 1 is supported, as in the thesis)", "-", 1, 1)
    d_prod: float = _f(8 * INCH, "production well diameter", "m", 0.0254, 0.7620)
    n_prod: int = _f(2, "number of production wells", "-", 1)
    L_prod: float = _f(3000.0, "depth of the production well", "m", 1)
    n_inj: int = _f(1, "number of injection wells", "-", 1)
    d_inj: float = _f(8 * INCH, "injection well diameter", "m", 0.0254, 0.7620)
    filter_velocity_heads: float = _f(10.0, "cyclone filter pressure drop in inlet velocity heads (thesis: 10)", "-", 0)
    v_filter_steam: float = _f(25.0, "design steam velocity at the filter inlet (separators: 20 to 45)", "m/s", 1)
    v_filter_liquid: float = _f(3.0, "design liquid velocity at the filter inlet (confirmed 18 Dec 2026)", "m/s", 0.1)
    eta_turb: float = _f(0.85, "turbine isentropic efficiency", "-", 0, 1)
    eta_condpump: float = _f(0.85, "condensation pump efficiency", "-", 0, 1)
    eta_bdpump: float = _f(0.85, "blowdown (injection) pump efficiency", "-", 0, 1)
    eta_circpump: float = _f(0.85, "circulation pump efficiency", "-", 0, 1)
    eta_gen: float = _f(0.95, "generator efficiency", "-", 0, 1)
    kWt_to_kWe: float = _f(40.0, "cooling tower heat to fan electricity ratio (40 or 80)", "kWth/kWe")
    Succrate: float = _f(SUCCESS_RATE["basement"], "drilling success rate", "-", 0, 1)
    fieldtype: int = _f(2, "field type, 1 = brownfield, 2 = greenfield", "-", 1, 2)
    CF: float = _f(0.82, "capacity factor", "-", 0, 1)
    eleprice: float = _f(0.09, "electricity selling price", "$/kWh", 0)
    CAPEXincentives: float = _f(0.0, "CAPEX incentives as a fraction of CAPEX", "-", 0, 1)
    OPEXincentives: float = _f(0.0, "OPEX incentives as a fraction of OPEX", "-", 0, 1)
    REVENUEincentives: float = _f(0.0, "revenue incentives as a fraction of revenue", "-", 0, 1)


@dataclass
class SteamInputs(CommonInputs):
    """Dry steam plant (appendix II)."""

    Tinj: float = _f(25.0, "injection temperature (below the turbine outlet temperature)", "degC")
    pressure_turb_outlet: float = _f(0.12, "turbine outlet pressure", "bar", 0)
    pressure_compr_outlet: float | None = _f(None, "NCG compressor outlet pressure (default: ambient)", "bar", 0)
    xvap_lim: float = _f(0.8, "minimum vapour fraction at turbine exit", "-", 0.8, 1)
    eta_compr: float = _f(0.85, "compressor efficiency", "-", 0, 1)
    x_ncg: float = _f(0.05, "non-condensable gas mass fraction in the steam", "-", 0, 1)
    xCO2: float = _f(0.95, "CO2 fraction of the NCG", "-", 0, 1)
    xH2S: float = _f(0.04, "H2S fraction of the NCG", "-", 0, 1)
    xHg: float = _f(0.01, "Hg fraction of the NCG", "-", 0, 1)
    # dry_steam_pure_electricity.m sets L_inj = L_prod/2
    L_inj: float | None = _f(None, "injection depth for the blowdown pump (default: L_prod / 2)", "m", 0)

    @property
    def p_compr_out(self) -> float:
        return self.p0 if self.pressure_compr_outlet is None else self.pressure_compr_outlet

    @property
    def injection_depth(self) -> float:
        return self.L_prod / 2 if self.L_inj is None else self.L_inj


@dataclass
class TopSpillationInputs(SteamInputs):
    """Dry steam plant with a share of the steam sent to direct use (appendix III)."""

    x_enduse: float = _f(0.3, "fraction of the produced flow sent to direct use", "-", 0, 1)
    eta_enduse: float = _f(0.9, "direct-use efficiency", "-", 0, 1)
    heatprice: float = _f(0.02, "heat selling price", "$/kWh", 0)


@dataclass
class SingleFlashInputs(SteamInputs):
    """Single flash plant (appendix IV). Askinput_single_flash defines neither the separator
    pressure nor the injection depth: the thesis runs used 6.2 bar and 1500 m, and
    single_flash.m sets the tower fan ratio to 60 inside the cooling tower loop."""

    kWt_to_kWe: float = _f(60.0, "cooling tower heat to fan electricity ratio (60 hard-coded in single_flash.m)",
                           "kWth/kWe")
    pressure_separator: float = _f(6.2, "separator pressure", "bar", 0)
    L_inj: float | None = _f(1500.0, "injection depth for the blowdown pump (1500 m in the result runs)", "m", 0)


@dataclass
class BinaryInputs(CommonInputs):
    """Binary ORC plant with isobutane (appendix I)."""

    xvap_lim: float = _f(0.95, "minimum vapour fraction at turbine exit", "-", 0.8, 1)
    U_hx: float = _f(500.0, "evaporator overall heat transfer coefficient (500 to 1000)", "W/m2K")
    U_cond: float = _f(500.0, "condenser overall heat transfer coefficient (375 to 750)", "W/m2K")
    pressure_orc_fluid: float = _f(25.0, "isobutane pressure after the ORC pump (evaporation pressure)", "bar", 0)
    pressure_water_inlet_cond: float = _f(2.0, "pressure in the cooling tower loop", "bar", 0)
    dT_cooling_water: float = _f(5.0, "cooling water temperature rise in the condenser", "K", 0)
    dT_pp: float = _f(5.0, "evaporator pinch used to size the isobutane flow", "K", 0)
    typeHX: int = _f(1, "evaporator type, 1 = shell and tube, 2 = plate", "-", 1, 2)
    typeCOND: int = _f(1, "condenser type, 1 = shell and tube, 2 = plate", "-", 1, 2)
    L_inj: float = _f(1500.0, "injection depth for the blowdown pump (1500 m in binary.m)", "m", 0)
    # Cooling water tied to ambient (decision of 16 Dec 2026): supply at T0 + approach;
    # the turbine outlet pressure is the isobutane saturation pressure at the water
    # outlet temperature plus the condenser pinch
    approach_cooling_tower: float = _f(5.0, "cooling tower approach to ambient", "K", 0)
    dT_pinch_cond: float = _f(5.0, "condenser pinch that sets the turbine outlet pressure", "K", 0)
    # Optional screening: main/binary.m skips the binary plant when the wellhead is above
    # 200 degC in every year (flash is preferred there). Not a physical limit: off by default.
    T_wellhead_max: float | None = _f(None, "skip the plant if the wellhead is above this every year (None: off)",
                                      "degC")


PLANT_INPUTS = {
    "dry_steam": SteamInputs,
    "top_spillation": TopSpillationInputs,
    "single_flash": SingleFlashInputs,
    "binary": BinaryInputs,
}


def defaults(plant: str, **overrides):
    """Thesis defaults for a plant type, with optional overrides."""
    return replace(PLANT_INPUTS[plant](), **overrides)


def ask_inputs(plant: str, ask=input, say=print):
    """Interactive questions in the style of the MATLAB Askinput scripts."""
    cfg = PLANT_INPUTS[plant]()
    values = {}
    for f in fields(cfg):
        meta = f.metadata
        default = getattr(cfg, f.name)
        ans = ask(f"Want to set the {meta['prompt']}? 1=yes, 0=no: ").strip()
        if ans != "1":
            values[f.name] = default
            say(f"The {meta['prompt']} is {default} [{meta['unit']}]")
            continue
        while True:
            raw = ask(f"Set the {meta['prompt']} [{meta['unit']}]: ").strip()
            try:
                val = type(default)(float(raw)) if default is not None else float(raw)
            except ValueError:
                say("Invalid input. Please enter a number.")
                continue
            lo, hi = meta["lo"], meta["hi"]
            if (lo is not None and val < lo) or (hi is not None and val > hi):
                say(f"The value must be between {lo} and {hi}.")
                continue
            values[f.name] = val
            break
    return PLANT_INPUTS[plant](**values)
