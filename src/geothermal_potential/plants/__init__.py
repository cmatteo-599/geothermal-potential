"""Plant cycle models (appendix V to VIII of the thesis, with mass and energy conserved)."""

from .binary import binary
from .dry_steam import dry_steam, top_spillation
from .single_flash import single_flash

PLANTS = {
    "dry_steam": dry_steam,
    "top_spillation": top_spillation,
    "single_flash": single_flash,
    "binary": binary,
}


def simulate(plant, p_time, T_time, m_time, cfg=None):
    """Run one plant type on wellhead time series (bar, degC, kg/s)."""
    return PLANTS[plant](p_time, T_time, m_time, cfg)


__all__ = ["binary", "dry_steam", "top_spillation", "single_flash", "PLANTS", "simulate"]
