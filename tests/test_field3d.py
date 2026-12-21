"""3D field: loading a 3D temperature .mat, air above the ground, reservoir mask,
the 3D view and the depth sweep animation."""

import numpy as np
import pytest

from geothermal_potential import assess, defaults
from geothermal_potential.field import Field, load_mat_field, synthetic_field
from geothermal_potential.field3d import animate_depth_sweep, cuts, depth_summary, field_3d, sweep_levels
from geothermal_potential.runner import run_case


def test_mat_field_matches_the_synthetic_field(tmp_path):
    sio = pytest.importorskip("scipy.io")
    f = synthetic_field(nx=6, ny=5, dz=200.0, z_max=4000.0)
    sio.savemat(tmp_path / "T3D.mat", {"T3D": f.T})
    sio.savemat(tmp_path / "T3D_bottom.mat", {"T3D": f.T[..., ::-1]})
    g = load_mat_field(tmp_path / "T3D.mat", dz=200.0)
    assert g.shape == f.shape and np.allclose(g.z, f.z) and np.allclose(g.x, f.x)
    assert np.allclose(g.p, f.p) and np.allclose(g.rho, f.rho)
    h = load_mat_field(tmp_path / "T3D_bottom.mat", dz=200.0, top_elevation=1000.0, bottom_first=True)
    assert np.allclose(h.T, f.T) and h.z[0] == -1000.0 and h.z[5] == 0.0
    with pytest.raises(ValueError):
        sio.savemat(tmp_path / "flat.mat", {"T": f.T[..., 0]})
        load_mat_field(tmp_path / "flat.mat")


def test_air_above_the_ground_adds_no_weight():
    f = synthetic_field(nx=3, ny=3, dz=100.0, z_max=2000.0)
    T = f.T.copy()
    T[0, 0, :5] = np.nan  # ground 500 m lower in one column
    g = Field(name="with topography", x=f.x, y=f.y, z=f.z, T=T)
    assert np.all(np.isnan(g.p[0, 0, :5]))
    # below the ground the column starts again from 1 bar: the pressure at depth is
    # the weight of the liquid below the ground only
    expected = 1.0 + np.sum(g.rho[0, 0, 5:11]) * 9.81 * 100.0 / 1e5
    assert g.p[0, 0, 10] == pytest.approx(expected, rel=1e-12)
    assert g.p[1, 1, 10] > g.p[0, 0, 10]


def test_mask_keeps_cells_out_of_production():
    f = synthetic_field(nx=5, ny=5)
    mask = np.ones(f.shape, bool)
    mask[:2] = False
    g = Field(name="masked", x=f.x, y=f.y, z=f.z, T=f.T, mask=mask)
    p, T, rho = g.slice(3000.0)
    assert np.all(p[:2] == 0) and np.all(p[2:] > 0)
    fr = assess(p, T, rho, 3000.0, "binary", K=1e-14, cfg=defaults("binary"))
    assert np.all(fr.reason[:2] == "no reservoir")
    assert "reservoir cells" in depth_summary(g, 3000.0)


def test_3d_view_and_depth_sweep(tmp_path):
    f = synthetic_field(nx=6, ny=6, dz=400.0, z_max=4000.0)
    assert cuts(f, 3000.0, 2.5, 4.5) == (2, 4, 7)
    text = depth_summary(f, 3000.0)
    assert text.startswith("At 2800 m") or text.startswith("At 3200 m")
    field_3d(f, tmp_path / "view.png", depth=3000.0, var="p", section="y")
    assert (tmp_path / "view.png").stat().st_size > 10_000
    animate_depth_sweep(f, tmp_path / "sweep.gif", max_frames=6)
    from PIL import Image
    assert Image.open(tmp_path / "sweep.gif").n_frames == len(sweep_levels(f, 6)) == 6


def test_run_case_on_a_3d_field_saves_the_3d_view(tmp_path):
    f = synthetic_field(nx=5, ny=5)
    res = run_case("dry_steam", defaults("dry_steam"), 1e-14, tmp_path, source="field", field=f, animate=False)
    assert (tmp_path / "dry_steam_3km_K1e-14_field_3d.png").exists()
    with pytest.raises(ValueError):
        run_case("dry_steam", defaults("dry_steam", L_prod=5000.0), 1e-14, tmp_path, source="field", field=f)
    assert res.field_result.W_net.shape[:2] == (5, 5)


def test_wells_start_at_the_local_ground():
    f = synthetic_field(nx=4, ny=4, dz=100.0, z_max=4000.0)
    T = f.T.copy()
    T[0, 0, :4] = np.nan  # this column's ground is 400 m below the first level
    g = Field(name="topography", x=f.x, y=f.y, z=f.z, T=T)
    surf = g.surface()
    assert surf[0, 0] == 300.0 and surf[1, 1] == 0.0  # top of the first level with a temperature
    # the pressure at depth is the liquid column below the ground
    assert g.p[0, 0, 30] == pytest.approx(1.0 + np.sum(g.rho[0, 0, 4:31]) * 9.81 * 100 / 1e5)
    p, T3, rho = g.slice(3000.0)
    a = assess(p, T3, rho, 3000.0, "binary", K=1e-14, cfg=defaults("binary"))
    b = assess(p, T3, rho, 3000.0, "binary", K=1e-14, cfg=defaults("binary"), surface=surf)
    assert np.all(a.well_length == 3000.0)
    assert b.well_length[0, 0] == 2700.0 and b.well_length[1, 1] == 3000.0
    # same cell, shorter well: less liquid column to lift, so a higher wellhead pressure
    assert b.p_prod[0, 0, 0] > a.p_prod[0, 0, 0]
    assert np.allclose(b.p_prod[1:, 1:], a.p_prod[1:, 1:])
    assert np.all(np.nan_to_num(b.residual_energy) < 1e-9) and np.all(np.nan_to_num(b.residual_mass) < 1e-9)
