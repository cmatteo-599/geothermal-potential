"""Subsurface fields: a synthetic example field and a loader for MATLAB .mat slices.

The thesis case study used a COMSOL temperature field of a real area. That data
stays private and is never part of this package. The public example is a
synthetic field with a neutral name: a conductive background geotherm and a
buried thermal anomaly, enough to exercise every plant type.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .properties import water as _water
from .wellbore import hydrostatic_pressure


@dataclass
class Field:
    """3D temperature field on a regular grid; pressure and density by hydrostatic
    integration (section 4.1.3). x, y in km (cell centres), z in m (depth of the level
    below the reference level, increasing downwards; the first level is the top).

    Cells without temperature (NaN, e.g. air above the ground) add no weight to the
    column and get no pressure. mask (optional, same shape as T): True where the
    rock is reservoir; other cells are not produced, as the thesis reservoir mask."""

    name: str
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    T: np.ndarray  # degC, shape (nx, ny, nz)
    p: np.ndarray | None = None  # bar
    rho: np.ndarray | None = None  # kg/m3
    mask: np.ndarray | None = None  # bool, shape (nx, ny, nz)

    def __post_init__(self):
        if self.p is None:
            dz = float(self.z[1] - self.z[0])
            self.p, self.rho = hydrostatic_pressure(self.T, dz, p_top=1.0)
            air = ~np.isfinite(self.T)
            self.p = np.where(air, np.nan, self.p)
            self.rho = np.where(air, np.nan, self.rho)
        if self.mask is not None:
            self.mask = np.asarray(self.mask, bool)

    @property
    def shape(self):
        return self.T.shape

    def surface(self):
        """Depth [m] of the ground surface of each column (negative above the
        reference level): the top of the first level with a temperature, where the
        hydrostatic column starts. The first level of the grid counts as the ground
        when it has a temperature."""
        has_T = np.isfinite(self.T)
        k0 = np.argmax(has_T, axis=2)
        dz = float(self.z[1] - self.z[0])
        top = np.where(k0 > 0, self.z[k0] - dz, self.z[0])
        return np.where(has_T.any(axis=2), top, np.nan)

    def level(self, depth) -> int:
        """Index of the level nearest to a depth [m]."""
        return int(np.argmin(np.abs(self.z - depth)))

    def slice(self, depth):
        """Reservoir pressure, temperature and density at a depth [m] (nearest level).
        Outside the reservoir mask the pressure is 0, so the cell is not produced."""
        k = self.level(depth)
        p = self.p[..., k]
        if self.mask is not None:
            p = np.where(self.mask[..., k], p, 0.0)
        return p, self.T[..., k], self.rho[..., k]


def synthetic_field(nx=15, ny=15, dz=100.0, z_max=4000.0, Ts=18.0, gradient=0.03,
                    anomaly=330.0, depth_exponent=1.6, name="Synthetic anomaly field") -> Field:
    """Example field: background gradient [degC/m] plus an elongated buried anomaly
    whose amplitude grows with depth, capped at 360 degC (single-phase liquid)."""
    x = np.arange(nx) + 0.5
    y = np.arange(ny) + 0.5
    z = np.arange(0.0, z_max + dz / 2, dz)
    X, Y = np.meshgrid(x, y, indexing="ij")
    xc, yc, theta = 0.55 * nx, 0.45 * ny, np.deg2rad(35)
    u = (X - xc) * np.cos(theta) + (Y - yc) * np.sin(theta)
    v = -(X - xc) * np.sin(theta) + (Y - yc) * np.cos(theta)
    shape = np.exp(-(u / (0.28 * nx)) ** 2 - (v / (0.16 * ny)) ** 2)
    shape += 0.45 * np.exp(-((X - 0.2 * nx) / (0.1 * nx)) ** 2 - ((Y - 0.78 * ny) / (0.1 * ny)) ** 2)
    depth_factor = (z / z_max) ** depth_exponent
    T = Ts + gradient * z[None, None, :] + anomaly * shape[..., None] * depth_factor[None, None, :]
    return Field(name=name, x=x, y=y, z=z, T=np.minimum(T, 360.0))


def load_mat_slice(p_file, T_file, rho_file=None, W=_water):
    """Load 2D reservoir slices saved by the thesis MATLAB code (e.g. p3km.mat,
    T3km.mat, rho3km.mat). Requires scipy. Returns (p_res, T_res, rho_res)."""
    from scipy.io import loadmat

    def first_array(path):
        d = loadmat(path)
        keys = [k for k in d if not k.startswith("__")]
        return np.asarray(d[keys[0]], float)

    p = first_array(p_file)
    T = first_array(T_file)
    rho = first_array(rho_file) if rho_file else W.rhoL_T(np.minimum(T, W.T_crit - 0.05))
    return p, T, rho


def _read_mat_array(path):
    """The first matrix stored in a .mat file (MATLAB -v7 or older)."""
    from scipy.io import loadmat

    try:
        d = loadmat(path)
    except NotImplementedError as exc:  # -v7.3 files are HDF5
        raise ValueError(f"{path}: save the matrix with save(..., '-v7') so it can be read") from exc
    keys = [k for k in d if not k.startswith("__")]
    if not keys:
        raise ValueError(f"{path}: no matrix found")
    return np.asarray(d[keys[0]], float)


def load_mat_field(T_file, mask_file=None, dx=1.0, dy=1.0, dz=100.0, top_elevation=0.0, bottom_first=False,
                   name=None) -> Field:
    """3D field from a MATLAB temperature matrix T(x, y, z) [degC], as the thesis
    T3D_ascending.mat (cells of 1 km x 1 km x 100 m, first level at +1500 m).
    Requires scipy.

    dx, dy: cell size [km]; dz: level spacing [m]; top_elevation: elevation of the
    first level above the reference level [m], so depths are measured from the
    reference level (z = k dz - top_elevation); bottom_first: the file stores the
    deepest level first. mask_file: optional reservoir mask of the same shape
    (nonzero = reservoir). Pressure and density follow from the hydrostatic liquid
    column from 1 bar at the first level, as P_T_matrix_gen_at_given_z.m.
    """
    T = _read_mat_array(T_file)
    if T.ndim != 3:
        raise ValueError(f"{T_file}: a 3D matrix T(x, y, z) is needed, found shape {T.shape}")
    mask = None
    if mask_file:
        mask = _read_mat_array(mask_file)
        if mask.shape != T.shape:
            raise ValueError(f"the mask has shape {mask.shape}, the temperature {T.shape}")
        mask = np.nan_to_num(mask) != 0
    if bottom_first:
        T = T[..., ::-1]
        mask = None if mask is None else mask[..., ::-1]
    nx, ny, nz = T.shape
    x = (np.arange(nx) + 0.5) * dx
    y = (np.arange(ny) + 0.5) * dy
    z = np.arange(nz) * float(dz) - float(top_elevation)
    return Field(name=name or Path(T_file).stem, x=x, y=y, z=z, T=T, mask=mask)
