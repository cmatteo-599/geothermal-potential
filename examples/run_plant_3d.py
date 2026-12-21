"""Write the 3D plant page of each plant type on the synthetic field and open one in
the web browser.

    python examples/run_plant_3d.py                 # all four plants, opens the first
    python examples/run_plant_3d.py binary          # one plant
    python examples/run_plant_3d.py --no-open       # write only

The pages go to ./output/plant_3d_<plant>.html. Each one is self-contained (three.js
is bundled), so it also opens offline and can be sent to someone else.
"""

import sys
import webbrowser
from pathlib import Path

# Use the package next to this script, even if another copy is installed with pip.
_SRC = Path(__file__).resolve().parents[1] / "src"
if _SRC.is_dir():
    sys.path.insert(0, str(_SRC))

from geothermal_potential.field import synthetic_field  # noqa: E402
from geothermal_potential.inputs import defaults  # noqa: E402
from geothermal_potential.plant3d import check_continuity, scene_data, write_plant_3d  # noqa: E402
from geothermal_potential.potential import assess  # noqa: E402

PLANTS = ["dry_steam", "top_spillation", "single_flash", "binary"]
args = [a for a in sys.argv[1:] if not a.startswith("--")]
plants = [a for a in args if a in PLANTS] or PLANTS
out = Path("output")
out.mkdir(exist_ok=True)

depth, K = 3000.0, 1e-14
field = synthetic_field()
p, T, rho = field.slice(depth)
pages = []
for plant in plants:
    cfg = defaults(plant, L_prod=depth)
    fr = assess(p, T, rho, depth, plant, K=K, cfg=cfg, keep_results=True, surface=field.surface())
    if not fr.results:
        print(f"{plant}: no productive cell at {depth:.0f} m, no page")
        continue
    data = scene_data(fr, field, cfg)
    path = write_plant_3d(out / f"plant_3d_{plant}.html", data)
    pages.append(path)
    print(f"{plant}: {len(fr.results)} productive cells, page {path} "
          f"(largest mass imbalance in the drawing {check_continuity(data):.1e})")

if pages and "--no-open" not in sys.argv:
    webbrowser.open(pages[0].resolve().as_uri())
