"""3D view of a subsurface field, to look at the reservoir before choosing the depth.

One figure: the field block in 3D with a horizontal cut at the chosen depth and two
vertical cuts (left), the map at that depth (top right) and a vertical section with
the isotherms (bottom right). The same drawing is used by the input window (where
the cuts move with sliders and the block rotates with the mouse), by
:func:`field_3d` (PNG) and by :func:`animate_depth_sweep` (GIF of the horizontal cut
going down through the field).

Only matplotlib's object API is used (no pyplot), so a window can draw it with its
own canvas.
"""

from __future__ import annotations

import math

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.cm import ScalarMappable
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

from .plotting import AXIS, BLUES, GRID, INK, INK2, ORANGES

AQUAS = LinearSegmentedColormap.from_list("aquas", ["#d5f5ee", "#8fe3cf", "#3fcca9", "#00a383", "#00745d"])
VARIABLES = {  # one sequential hue per quantity, light = low
    "T": ("Temperature", "°C", ORANGES),
    "p": ("Pressure", "bar", BLUES),
    "rho": ("Density", "kg/m³", AQUAS),
}
ISOTHERMS = (100, 150, 200, 250, 300, 350)
NO_DATA = "#f5f5f5"


def _data(field, var):
    return {"T": field.T, "p": field.p, "rho": field.rho}[var]


def _edges(c):
    c = np.asarray(c, float)
    if c.size == 1:
        return np.array([c[0] - 0.5, c[0] + 0.5])
    mid = (c[:-1] + c[1:]) / 2
    return np.r_[2 * c[0] - mid[0], mid, 2 * c[-1] - mid[-1]]


def _nearest(c, v):
    return int(np.argmin(np.abs(np.asarray(c) - v)))


def value_range(field, var):
    d = _data(field, var)
    return float(np.nanmin(d)), float(np.nanmax(d))


def cuts(field, depth=None, x_cut=None, y_cut=None):
    """Indices (i, j, k) of the vertical cuts x = x_cut, y = y_cut and of the level
    nearest to depth; the middle of the field where not given."""
    nx, ny, nz = field.shape
    i = nx // 2 if x_cut is None else _nearest(field.x, x_cut)
    j = ny // 2 if y_cut is None else _nearest(field.y, y_cut)
    k = nz // 2 if depth is None else field.level(depth)
    return i, j, k


def depth_summary(field, depth, var="T"):
    """One line on the chosen level, to help pick the production depth."""
    k = field.level(depth)
    d = _data(field, var)[..., k]
    inside = np.isfinite(d) if field.mask is None else np.isfinite(d) & field.mask[..., k]
    name, unit, _ = VARIABLES[var]
    where = "reservoir cells" if field.mask is not None else "cells"
    if not inside.any():
        return f"At {field.z[k]:.0f} m: no {where}"
    vals = np.where(inside, d, np.nan)
    i, j = np.unravel_index(np.nanargmax(vals), vals.shape)
    text = (f"At {field.z[k]:.0f} m: {name.lower()} {np.nanmin(vals):.0f} to {np.nanmax(vals):.0f} {unit} "
            f"in {inside.sum()} {where}, highest at x = {field.x[i]:.1f} km, y = {field.y[j]:.1f} km")
    if var == "T":
        T = np.where(inside, field.T[..., k], np.nan)
        text += f"; above 150 °C: {int(np.sum(T > 150))} cells, above 250 °C: {int(np.sum(T > 250))}"
    return text


def _thin(edges, step, cut):
    """Face edges along one side of a cut plane: every step-th cell edge, plus the
    position where another cut crosses it, so no face straddles another plane."""
    e = np.r_[edges[:-1:step], edges[-1]]
    return np.unique(np.r_[e, cut])


def _plane(ue, ve, cells_u, cells_v, values, to_xyz, cmap, norm):
    """Faces of one cut plane: corners (N, 4, 3) and RGBA colours (N, 4); each face
    takes the value of the cell that holds its centre."""
    U0, V0 = np.meshgrid(ue[:-1], ve[:-1], indexing="ij")
    U1, V1 = np.meshgrid(ue[1:], ve[1:], indexing="ij")
    iu = np.clip(np.searchsorted(cells_u, (U0 + U1) / 2) - 1, 0, values.shape[0] - 1)
    iv = np.clip(np.searchsorted(cells_v, (V0 + V1) / 2) - 1, 0, values.shape[1] - 1)
    vals = values[iu, iv].ravel()
    corners = np.stack([to_xyz(U0, V0), to_xyz(U1, V0), to_xyz(U1, V1), to_xyz(U0, V1)], axis=-2)
    colors = cmap(norm(np.ma.masked_invalid(vals)))
    colors[~np.isfinite(vals), 3] = 0.0  # no temperature (air): transparent
    return corners.reshape(-1, 4, 3), colors


def draw_field_3d(fig, field, var="T", depth=None, x_cut=None, y_cut=None, section="x", view=None,
                  max_cells=60):
    """Draw the 3D block with its three cuts, the map at the depth and the vertical
    section on ``fig`` (cleared first). section: "x" for the section along x at
    y = y_cut, "y" for the one along y at x = x_cut. view: (elev, azim) of the 3D
    axes. max_cells: the 3D cuts are thinned to about this many faces per side (the
    map and the section keep every cell). Returns the 3D axes."""
    fig.clear()
    name, unit, cmap = VARIABLES[var]
    cmap = cmap.with_extremes(bad=NO_DATA)
    data = _data(field, var)
    lo, hi = value_range(field, var)
    norm = Normalize(lo, hi if hi > lo else lo + 1.0)
    i, j, k = cuts(field, depth, x_cut, y_cut)
    nx, ny, nz = field.shape
    xe, ye, ze = _edges(field.x), _edges(field.y), _edges(field.z) / 1000.0
    zk = field.z[k] / 1000.0

    left = fig.add_gridspec(1, 1, left=0.0, right=0.52, top=0.93, bottom=0.12)
    right = fig.add_gridspec(2, 1, left=0.6, right=0.97, top=0.9, bottom=0.1, hspace=0.42)

    # --- 3D block -----------------------------------------------------------------
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    ax = fig.add_subplot(left[0, 0], projection="3d")
    sx, sy, sz = (max(1, math.ceil(n / max_cells)) for n in (nx, ny, nz))
    xc, yc = field.x[i], field.y[j]
    # one collection for the three planes, so the faces are drawn back to front
    planes = [
        _plane(_thin(xe, sx, xc), _thin(ye, sy, yc), xe, ye, data[..., k],
               lambda u, v: np.stack([u, v, np.full_like(u, -zk)], -1), cmap, norm),
        _plane(_thin(xe, sx, xc), _thin(ze, sz, zk), xe, ze, data[:, j, :],
               lambda u, v: np.stack([u, np.full_like(u, yc), -v], -1), cmap, norm),
        _plane(_thin(ye, sy, yc), _thin(ze, sz, zk), ye, ze, data[i, :, :],
               lambda u, v: np.stack([np.full_like(u, xc), u, -v], -1), cmap, norm),
    ]
    faces = np.concatenate([pl[0] for pl in planes])
    colors = np.concatenate([pl[1] for pl in planes])
    ax.add_collection3d(Poly3DCollection(faces, facecolors=colors, edgecolors=colors, linewidths=0.3))
    x0, x1, y0, y1, z0, z1 = xe[0], xe[-1], ye[0], ye[-1], -ze[0], -ze[-1]
    for a, b in (((x0, x1), (y0, y0)), ((x0, x1), (y1, y1)), ((x0, x0), (y0, y1)), ((x1, x1), (y0, y1))):
        for zz in (z0, z1):
            ax.plot(a, b, (zz, zz), color=AXIS, lw=0.6)
    for xx in (x0, x1):
        for yy in (y0, y1):
            ax.plot((xx, xx), (yy, yy), (z0, z1), color=AXIS, lw=0.6)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_zlim(z1, z0)
    span = max(x1 - x0, y1 - y0)
    ax.set_box_aspect((x1 - x0, y1 - y0, 0.55 * span), zoom=1.12)
    ax.zaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{-v + 0.0:g}"))
    for lab, axis in (("x (km)", ax.xaxis), ("y (km)", ax.yaxis), ("depth (km)", ax.zaxis)):
        axis.set_pane_color((1, 1, 1, 0))
        axis._axinfo["grid"].update(color=GRID, linewidth=0.5)
        axis.label.set_color(INK2)
        axis.label.set_fontsize(8)
    ax.set_xlabel("x (km)")
    ax.set_ylabel("y (km)")
    ax.set_zlabel("depth (km)")
    ax.tick_params(labelsize=7, colors=INK2)
    elev, azim = view or (24, -58)
    ax.view_init(elev=elev, azim=azim)
    cax = fig.add_axes([0.08, 0.07, 0.36, 0.022])
    cb = fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), cax=cax, orientation="horizontal")
    cb.set_label(f"{name} ({unit})", fontsize=8, color=INK2)
    cb.ax.tick_params(labelsize=7, colors=INK2)
    cb.outline.set_edgecolor(AXIS)

    # --- map at the depth ---------------------------------------------------------
    am = fig.add_subplot(right[0, 0])
    am.pcolormesh(xe, ye, np.ma.masked_invalid(data[..., k]).T, cmap=cmap, norm=norm, shading="flat")
    on, off = (am.axhline, am.axvline) if section == "x" else (am.axvline, am.axhline)
    on(field.y[j] if section == "x" else field.x[i], color=INK, lw=1.1)
    off(field.x[i] if section == "x" else field.y[j], color=INK2, lw=0.8, ls="--")
    if field.mask is not None and field.mask[..., k].any() and not field.mask[..., k].all():
        am.contour(field.x, field.y, field.mask[..., k].T.astype(float), levels=[0.5], colors=INK, linewidths=0.8)
    am.set_title(f"{name} at {field.z[k]:.0f} m depth", fontsize=9, color=INK, loc="left")
    am.set_xlabel("x (km)", fontsize=8, color=INK2)
    am.set_ylabel("y (km)", fontsize=8, color=INK2)
    am.set_aspect("equal", adjustable="box")

    # --- vertical section -----------------------------------------------------------
    av = fig.add_subplot(right[1, 0])
    if section == "x":
        h, he, d, label = field.x, xe, data[:, j, :], f"along x at y = {field.y[j]:.1f} km"
        Ts, other = field.T[:, j, :], field.x[i]
        msk = None if field.mask is None else field.mask[:, j, :]
    else:
        h, he, d, label = field.y, ye, data[i, :, :], f"along y at x = {field.x[i]:.1f} km"
        Ts, other = field.T[i, :, :], field.y[j]
        msk = None if field.mask is None else field.mask[i, :, :]
    av.pcolormesh(he, ze, np.ma.masked_invalid(d).T, cmap=cmap, norm=norm, shading="flat")
    levels = [t for t in ISOTHERMS if np.nanmin(Ts) < t < np.nanmax(Ts)]
    if levels:
        if var == "T":  # light ink where the isotherm crosses dark cells
            ink = ["white" if norm(t) > 0.55 else INK for t in levels]
        else:
            ink = [INK] * len(levels)
        cs = av.contour(h, field.z / 1000.0, np.ma.masked_invalid(Ts).T, levels=levels, colors=ink,
                        linewidths=0.6)
        av.clabel(cs, fmt="%d °C", fontsize=6, inline=True)
    if msk is not None and msk.any() and not msk.all():
        av.contour(h, field.z / 1000.0, msk.T.astype(float), levels=[0.5], colors=INK, linewidths=0.8)
    av.axhline(zk, color=INK, lw=1.1)
    av.text(he[-1] - 0.01 * (he[-1] - he[0]), zk - 0.01 * (ze[-1] - ze[0]), f"cut at {field.z[k]:.0f} m",
            va="bottom", ha="right", fontsize=7, color=INK,
            bbox=dict(facecolor="white", edgecolor="none", alpha=0.75, pad=1.2))
    av.axvline(other, color=INK2, lw=0.8, ls="--")
    av.set_ylim(ze[-1], ze[0])
    av.set_title(f"Vertical section {label}", fontsize=9, color=INK, loc="left")
    av.set_xlabel(("x" if section == "x" else "y") + " (km)", fontsize=8, color=INK2)
    av.set_ylabel("depth (km)", fontsize=8, color=INK2)
    for a in (am, av):
        a.tick_params(labelsize=7, colors=INK2)
        for s in a.spines.values():
            s.set_color(AXIS)

    fig.suptitle(f"{field.name}: {name.lower()}", x=0.01, y=0.985, ha="left", va="top", fontsize=11, color=INK)
    return ax


def field_3d(field, path, depth=None, var="T", x_cut=None, y_cut=None, section="x", view=None):
    """Save the 3D view with the cuts as an image."""
    fig = Figure(figsize=(12.5, 6.4), dpi=150)
    FigureCanvasAgg(fig)
    draw_field_3d(fig, field, var, depth, x_cut, y_cut, section, view)
    fig.savefig(path, facecolor="white")


def sweep_levels(field, max_frames=45):
    """Levels shown by the depth sweep, top to bottom, at most max_frames."""
    nz = field.shape[2]
    step = max(1, math.ceil(nz / max_frames))
    return list(range(0, nz, step))


def render_frame(field, k, var="T", x_cut=None, y_cut=None, section="x", view=None, size=(11.0, 5.6), dpi=90):
    """One frame of the depth sweep, cut at level k, as a PIL image."""
    from PIL import Image

    fig = Figure(figsize=size, dpi=dpi)
    canvas = FigureCanvasAgg(fig)
    draw_field_3d(fig, field, var, field.z[k], x_cut, y_cut, section, view)
    canvas.draw()
    w, h = canvas.get_width_height()
    img = Image.frombuffer("RGBA", (w, h), bytes(canvas.buffer_rgba()), "raw", "RGBA", 0, 1)
    background = Image.new("RGB", img.size, "white")
    background.paste(img, mask=img.split()[3])
    return background


def save_gif(frames, path, ms=220):
    """Write PIL frames as a looping GIF; the last frame is held longer."""
    durations = [ms] * (len(frames) - 1) + [ms * 6]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=durations, loop=0)


def animate_depth_sweep(field, path, var="T", x_cut=None, y_cut=None, section="x", view=None, max_frames=45,
                        ms=220):
    """GIF of the horizontal cut going down through the field, top to bottom."""
    frames = [render_frame(field, k, var, x_cut, y_cut, section, view) for k in sweep_levels(field, max_frames)]
    save_gif(frames, path, ms)
