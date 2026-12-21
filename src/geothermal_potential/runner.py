"""Run one plant type on a whole field and write every output: the work that Main
and the potential_*.m scripts do after the inputs are set. Used by the input
window (gui.py) and usable from scripts."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field as dc_field, fields
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from .field import load_mat_slice, synthetic_field
from .form import PLANT_LABELS, form_spec, format_value
from .potential import assess


@dataclass
class RunOutput:
    summary: str
    out_dir: Path
    files: list = dc_field(default_factory=list)
    maps: Path | None = None
    field_result: object = None


def _inputs_text(plant, cfg):
    specs = {s.name: s for s in form_spec(plant)}
    lines = [f"Inputs ({PLANT_LABELS[plant]})"]
    for f in fields(cfg):
        if f.name not in specs:
            continue
        s = specs[f.name]
        v = getattr(cfg, f.name)
        if v is None:  # blank field: say what it stands for
            text = s.hint.split(";")[0].replace("blank = ", "") + " (default)"
        else:
            unit = "" if s.kind == "choice" or s.unit == "-" else " " + s.unit
            text = format_value(s, v) + unit
        lines.append(f"  {s.label}: {text}")
    return "\n".join(lines)


def run_case(plant, cfg, K, out_dir, source="synthetic", mat_files=None, progress=None, animate=True,
             field=None, wells_from_ground=True) -> RunOutput:
    """Run ``plant`` with inputs ``cfg`` on every cell of a reservoir slice at the
    production depth cfg.L_prod, and write the outputs to ``out_dir``.

    source: "field" or "synthetic" (the 3D ``field`` if given, else the synthetic
    example field; the level nearest to the production depth is used, and a 3D view
    of the field cut at that depth is saved) or "mat" (mat_files = (p_file, T_file[,
    rho_file]), 2D slices at the production depth, cells assumed 1 km wide).
    progress(done, total) is called during the run.
    wells_from_ground: with a 3D field, each production well starts at the local
    ground surface, so its length is the production depth minus the depth of the
    ground (longer under mountains); otherwise every well is as long as the
    production depth, measured from the reference level, as in the thesis.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    depth = float(cfg.L_prod)
    if source == "mat":
        files = [f for f in (mat_files or []) if f]
        if len(files) < 2:
            raise ValueError("choose at least the pressure and the temperature .mat files")
        p, T, rho = load_mat_slice(*files[:3])
        surface = None
        nx, ny = p.shape
        fld = SimpleNamespace(name=Path(files[1]).stem, x=np.arange(nx) + 0.5, y=np.arange(ny) + 0.5)
    else:
        fld = field or synthetic_field()
        if not float(fld.z[0]) <= depth <= float(fld.z[-1]):
            raise ValueError(f"{fld.name} covers depths from {fld.z[0]:.0f} to {fld.z[-1]:.0f} m; set the "
                             f"production depth inside this range")
        p, T, rho = fld.slice(depth)
        surface = fld.surface() if wells_from_ground and hasattr(fld, "surface") else None

    fr = assess(p, T, rho, depth, plant, K=K, cfg=cfg, keep_results=True, progress=progress, surface=surface)
    tag = f"{plant}_{depth / 1000:g}km_K{K:.0e}"
    written = []

    level = ""
    if hasattr(fld, "level"):
        z = float(fld.z[fld.level(depth)])
        level = f" (reservoir level at {z:.0f} m)" if abs(z - depth) > 0.5 else ""
    L = fr.well_length[p > 0] if np.any(p > 0) else np.array([depth])
    L = L[np.isfinite(L)] if np.isfinite(L).any() else np.array([depth])
    if surface is None:
        wells = f"Production wells: {depth:.0f} m long, from the reference level (as in the thesis)"
    else:
        wells = (f"Production wells: from the local ground to {depth:.0f} m below the reference level, "
                 f"{L.min():.0f} to {L.max():.0f} m long")
    summary = "\n".join([fr.summary(), "", f"Field: {fld.name}{level}", wells, "", _inputs_text(plant, cfg),
                         f"  Permeability K: {K:.3g} m²"])
    path = out / f"{tag}_summary.txt"
    path.write_text(summary, encoding="utf-8")
    written.append(path)

    path = out / f"{tag}_cells.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        n = fr.W_net.shape[-1]
        w.writerow(["i", "j", "x_km", "y_km", "well_length_m", "T_res_C", "m_plant_kg_s", "T_wellhead_year1_C",
                    "W_net_year1_MW", f"W_net_year{n}_MW", "LCOE_USD_MWh", "NPV_end_MUSD", "note"])
        for i in range(fr.W_net.shape[0]):
            for j in range(fr.W_net.shape[1]):
                Lij = fr.well_length[i, j]
                w.writerow([i, j, f"{fld.x[i]:.2f}", f"{fld.y[j]:.2f}", "" if not np.isfinite(Lij) else f"{Lij:.0f}",
                            f"{T[i, j]:.2f}", f"{fr.m_total[i, j]:.3f}",
                            f"{fr.T_prod[i, j, 0]:.2f}", f"{fr.W_net[i, j, 0]:.4f}", f"{fr.W_net[i, j, -1]:.4f}",
                            "" if not np.isfinite(fr.LCOE[i, j]) else f"{fr.LCOE[i, j]:.2f}",
                            "" if not np.isfinite(fr.NPV_end[i, j]) else f"{fr.NPV_end[i, j] / 1e6:.3f}",
                            fr.reason[i, j]])
    written.append(path)

    from .plotting import animate_field, energy_flows, field_maps, tq_diagram, ts_diagram

    if hasattr(fld, "level"):  # a 3D field: show it cut at the production depth
        from .field3d import field_3d
        if fr.results:
            i, j = max(fr.results, key=lambda ij: fr.W_net[ij][-1])
        else:
            i, j = np.unravel_index(np.nanargmax(np.where(np.isfinite(T), T, -np.inf)), T.shape)
        path = out / f"{tag}_field_3d.png"
        field_3d(fld, path, depth=depth, x_cut=fld.x[i], y_cut=fld.y[j])
        written.append(path)

    maps = out / f"{tag}_maps.png"
    field_maps([fr], fld, maps)
    written.append(maps)

    if fr.results:
        best = max(fr.results, key=lambda ij: fr.W_net[ij][-1])
        r, _ = fr.results[best]
        where = f"best cell (x = {fld.x[best[0]]:.1f} km, y = {fld.y[best[1]]:.1f} km)"
        path = out / f"{tag}_energy_best_cell.png"
        energy_flows({PLANT_LABELS[plant]: r}, path, f"Where the wellhead heat goes, year 1, {where}")
        written.append(path)
        if plant == "binary":
            path = out / f"{tag}_TQ_best_cell.png"
            tq_diagram(r, path, f"Binary plant, {where}: heat exchanger profiles, year 1")
        else:
            path = out / f"{tag}_Ts_best_cell.png"
            ts_diagram({PLANT_LABELS[plant]: r}, path, f"{PLANT_LABELS[plant]}, {where}, year 1")
        written.append(path)
        from .plant3d import plant_3d
        path = out / f"{tag}_plant_3d.html"
        plant_3d(fr, fld, cfg, path)
        written.append(path)
        if animate:
            path = out / f"{tag}_field.gif"
            animate_field(fr, fld, path)
            written.append(path)

    return RunOutput(summary=summary, out_dir=out, files=written, maps=maps, field_result=fr)
