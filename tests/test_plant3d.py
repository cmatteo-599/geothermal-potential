"""3D plant page: every model state is drawn, the drawing conserves mass, the
balances shown close, the streams completed for the drawing follow mass and energy
balances, and the page is written self-contained."""

import json
import re

import numpy as np
import pytest

from geothermal_potential import assess, defaults
from geothermal_potential.field import synthetic_field
from geothermal_potential.plant3d import BUNDLE, build_layout, check_continuity, scene_data, write_plant_3d
from geothermal_potential.runner import run_case

PLANTS = ["dry_steam", "top_spillation", "single_flash", "binary"]
DEPTH = 3000.0


@pytest.fixture(scope="module")
def field():
    return synthetic_field(nx=8, ny=8)


@pytest.fixture(scope="module")
def scenes(field):
    out = {}
    p, T, rho = field.slice(DEPTH)
    for plant in PLANTS:
        cfg = defaults(plant, L_prod=DEPTH)
        fr = assess(p, T, rho, DEPTH, plant, K=1e-14, cfg=cfg, keep_results=True, surface=field.surface())
        best = max(fr.results, key=lambda ij: fr.W_net[ij][-1])
        out[plant] = (fr.results[best][0], scene_data(fr, field, cfg, max_cells=2))
    return out


def arr(values):
    return np.array([np.nan if v is None else v for v in values], float)


@pytest.mark.parametrize("plant", PLANTS)
def test_every_state_is_drawn_and_mass_is_conserved(scenes, plant):
    r, data = scenes[plant]
    comps = {c["id"] for c in data["layout"]["components"]}
    pipes = data["layout"]["pipes"]
    assert all(p["from"] in comps and p["to"] in comps for p in pipes)
    cell = data["cells"][0]
    assert {p["stream"] for p in pipes} == set(cell["streams"])  # every stream drawn, every pipe a stream
    numbers = {name.split(" ", 1)[0] for name in r.states}
    assert numbers <= {st["number"] for st in cell["streams"].values()}
    for name, st in r.states.items():  # the drawn state is the model state
        drawn = cell["streams"][name.split(" ", 1)[0]]
        assert np.allclose(arr(drawn["m"]), st.m, rtol=1e-6)
        assert np.allclose(arr(drawn["p"]), st.p, rtol=1e-6)
        assert np.allclose(arr(drawn["h"]), st.h, rtol=1e-6)
    assert check_continuity(data) < 1e-6  # inflow = outflow at every drawn junction and machine
    assert all(st["role"] in ("geo", "cooling", "orc", "ncg") for st in cell["streams"].values())


@pytest.mark.parametrize("plant", PLANTS)
def test_balances_shown_close(scenes, plant):
    _, data = scenes[plant]
    kinds = {c["id"]: c for c in data["layout"]["components"]}
    for cell in data["cells"]:
        for cid, info in cell["components"].items():
            if kinds[cid].get("ledger"):
                b = info["balance"]
                assert b is not None, f"{plant}: no ledger entry {kinds[cid]['ledger']!r}"
                assert np.nanmax(np.abs(arr(b["mass_residual"]))) < 1e-6
                assert np.nanmax(np.abs(arr(b["energy_residual"]))) < 1e-6
        S = cell["summary"]
        assert np.nanmax(np.abs(arr(S["plant"]["mass_residual"]))) < 1e-6
        assert np.nanmax(np.abs(arr(S["plant"]["energy_residual"]))) < 1e-6
        assert np.nanmax(np.abs(arr(S["electric_residual"]))) < 1e-6  # gross - auxiliaries = net


def test_completed_streams_follow_the_balances(scenes):
    r, data = scenes["dry_steam"]
    S = data["cells"][0]["streams"]
    n = float(r.extra["n_ncg"])
    cp = float(r.extra["R_ncg"]) * n / (n - 1)  # J/(kg K), as in the compressor power
    W = arr(S["ncg vent"]["m"]) * cp * (arr(S["ncg vent"]["T"]) - arr(S["ncg"]["T"])) / 1e6
    assert np.allclose(W, r.power["W_compr"], rtol=1e-5)  # gas outlet temperature from the compressor balance

    _, data = scenes["single_flash"]
    S = data["cells"][0]["streams"]
    m9, h9 = arr(S["9"]["m"]), arr(S["9"]["h"])
    mb, hb = arr(S["brine injection"]["m"]), arr(S["brine injection"]["h"])
    mm, hm = arr(S["injection"]["m"]), arr(S["injection"]["h"])
    assert np.allclose(m9 + mb, mm, rtol=1e-6)  # adiabatic mixing in the injection line
    assert np.allclose(m9 * h9 + mb * hb, mm * hm, rtol=1e-6)


def test_many_wells_are_drawn_as_six_sharing_the_flow():
    lay = build_layout("binary", n_prod=8, n_inj=3)
    wells = [c for c in lay["components"] if c["kind"] == "prod_well"]
    assert len(wells) == 6 and wells[0]["total"] == 8
    assert sum(p["share"] for p in lay["pipes"] if p["from"].startswith("pw")) == pytest.approx(1.0)
    assert sum(p["share"] for p in lay["pipes"] if p["to"].startswith("iw")) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        build_layout("triple_flash")


def test_page_is_self_contained(scenes, tmp_path):
    _, data = scenes["binary"]
    assert BUNDLE.is_file()
    html = write_plant_3d(tmp_path / "plant.html", data).read_text(encoding="utf-8")
    m = re.search(r"window\.PLANT_DATA = (.*?);</script>", html, re.S)
    back = json.loads(m.group(1))
    assert back["plant"] == "binary" and len(back["cells"]) == len(data["cells"])
    assert "NaN" not in m.group(1) and "Infinity" not in m.group(1)
    assert "<script src" not in html and "<link" not in html  # works offline
    assert "Three.js Authors" in html  # the bundled library keeps its licence notice


def test_run_case_writes_the_plant_page(tmp_path):
    res = run_case("binary", defaults("binary", L_prod=DEPTH), 1e-14, tmp_path, field=synthetic_field(nx=5, ny=5),
                   animate=False)
    pages = [p for p in res.files if str(p).endswith("_plant_3d.html")]
    assert len(pages) == 1 and pages[0].stat().st_size > 100_000
