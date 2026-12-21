"""Geothermal potential assessment.

Python port of the MATLAB code of M. Cornetto, "A new code for geothermal potential
assessment: power production in medium-high geothermal systems", MSc thesis,
October 2024. Chain: subsurface temperature field -> hydrostatic pressure -> Dake
inflow -> Ramey wellbore -> dry steam, single flash or binary plant -> CAPEX,
risk-adjusted LCOE and NPV.

Every plant model enforces continuity and mass and energy conservation in each
component; the corrections to the thesis code are listed in docs/porting_notes.md.
"""

from .economics import economics
from .field import Field, load_mat_field, load_mat_slice, synthetic_field
from .inputs import defaults
from .plants import simulate
from .potential import assess
from .wellbore import WellboreInputs, ramey

__version__ = "0.7.0"
__all__ = ["economics", "Field", "synthetic_field", "load_mat_field", "load_mat_slice", "defaults", "simulate", "assess", "WellboreInputs", "ramey"]
