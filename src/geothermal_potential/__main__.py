"""Command line, the Python counterpart of Main (appendix XIV).

    python -m geothermal_potential                  (no arguments: the input window)
    python -m geothermal_potential --gui
    python -m geothermal_potential --plant binary --depth 3000 --K 1e-14
    python -m geothermal_potential --plant single_flash --interactive
    python -m geothermal_potential --plant dry_steam --mat p3km.mat T3km.mat rho3km.mat
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .field import load_mat_slice, synthetic_field
from .inputs import PLANT_INPUTS, ask_inputs, defaults
from .potential import assess


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv == ["--gui"]:
        from .gui import main as gui_main
        return gui_main()
    ap = argparse.ArgumentParser(prog="geothermal-potential", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plant", choices=list(PLANT_INPUTS), help="plant type (asked if omitted)")
    ap.add_argument("--depth", type=float, default=3000.0, help="production depth [m]")
    ap.add_argument("--K", type=float, default=1e-14, help="permeability [m2]")
    ap.add_argument("--gui", action="store_true", help="open the input window (default with no arguments)")
    ap.add_argument("--interactive", action="store_true", help="ask every input in the terminal, like the Askinput scripts")
    ap.add_argument("--mat", nargs="+", metavar="FILE", help="p, T [, rho] .mat slices instead of the synthetic field")
    ap.add_argument("--out", default="output", help="folder for the figures")
    a = ap.parse_args(argv)
    if a.gui:
        from .gui import main as gui_main
        return gui_main(out_dir=a.out)

    plant = a.plant
    while plant not in PLANT_INPUTS:
        choice = input("Select the type of plant to simulate:\n1=Dry steam pure electricity\n"
                       "2=Dry steam top spillation\n3=Single flash\n4=Binary\nChoice: ").strip()
        plant = {"1": "dry_steam", "2": "top_spillation", "3": "single_flash", "4": "binary"}.get(choice)
    cfg = ask_inputs(plant) if a.interactive else defaults(plant, L_prod=a.depth)
    depth = cfg.L_prod

    if a.mat:
        p, T, rho = load_mat_slice(*a.mat[:3])
        field = None
    else:
        field = synthetic_field()
        p, T, rho = field.slice(depth)

    fr = assess(p, T, rho, depth, plant, K=a.K, cfg=cfg)
    print(fr.summary())
    if field is not None:
        from .plotting import field_maps
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"maps_{plant}_{depth/1000:.0f}km_K{a.K:.0e}.png"
        field_maps([fr], field, path)
        print("figure:", path)


if __name__ == "__main__":
    main()
