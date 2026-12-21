"""Input form (the askinput questions) and the run behind the input window."""

import numpy as np
import pytest

from geothermal_potential.field import synthetic_field
from geothermal_potential.form import PLANT_LABELS, form_spec, parse_inputs, preset_texts
from geothermal_potential.inputs import defaults
from geothermal_potential.runner import run_case


@pytest.mark.parametrize("plant", list(PLANT_LABELS))
def test_presets_parse_back_to_the_defaults(plant):
    cfg, errors = parse_inputs(plant, preset_texts(plant))
    assert errors == {}
    assert cfg == defaults(plant)


def test_each_plant_shows_only_its_inputs():
    names = {p: {s.name for s in form_spec(p)} for p in PLANT_LABELS}
    assert "U_hx" in names["binary"] and "U_hx" not in names["dry_steam"]
    assert "x_ncg" in names["dry_steam"] and "x_ncg" not in names["binary"]
    assert "pressure_separator" in names["single_flash"] and "pressure_separator" not in names["dry_steam"]
    assert {"x_enduse", "heatprice"} <= names["top_spillation"] and "heatprice" not in names["dry_steam"]
    assert all("time_step_per_year" not in n for n in names.values())


def test_typed_values_ranges_and_choices():
    texts = preset_texts("dry_steam")
    texts.update(eta_turb="0,8", n_prod="3", Succrate="Fractured (success rate 0.75)", fieldtype="Brownfield",
                 pressure_compr_outlet="", L_prod="2500")
    cfg, errors = parse_inputs("dry_steam", texts)
    assert errors == {}
    assert cfg.eta_turb == 0.8 and cfg.n_prod == 3 and cfg.Succrate == 0.75 and cfg.fieldtype == 1
    assert cfg.pressure_compr_outlet is None and cfg.p_compr_out == cfg.p0
    assert cfg.injection_depth == 1250.0

    bad = preset_texts("dry_steam")
    bad.update(eta_turb="1.2", n_prod="2.5", d_prod="abc", T0="", xCO2="0.9")
    _, errors = parse_inputs("dry_steam", bad)
    assert set(errors) >= {"eta_turb", "n_prod", "d_prod", "T0", "xCO2", "xH2S", "xHg"}


def test_run_case_writes_the_outputs(tmp_path):
    cfg = defaults("dry_steam", L_prod=3000.0)
    calls = []
    res = run_case("dry_steam", cfg, 1e-14, tmp_path, field=synthetic_field(nx=6, ny=6), animate=False,
                   progress=lambda d, t: calls.append((d, t)))
    assert calls[-1] == (6, 6)
    assert res.maps.exists() and (tmp_path / "dry_steam_3km_K1e-14_cells.csv").exists()
    text = (tmp_path / "dry_steam_3km_K1e-14_summary.txt").read_text(encoding="utf-8")
    assert "Inputs (Dry steam, pure electricity)" in text and "Permeability K" in text
    fr = res.field_result
    assert np.all(np.nan_to_num(fr.residual_energy) < 1e-9)


def test_run_case_reads_mat_slices(tmp_path):
    sio = pytest.importorskip("scipy.io")
    p, T, rho = synthetic_field(nx=5, ny=5).slice(3000.0)
    files = []
    for name, arr in (("p3km", p), ("T3km", T), ("rho3km", rho)):
        files.append(tmp_path / f"{name}.mat")
        sio.savemat(files[-1], {name: arr})
    res = run_case("binary", defaults("binary"), 1e-14, tmp_path / "out", source="mat",
                   mat_files=[str(f) for f in files], animate=False)
    fr = res.field_result
    assert fr.W_net.shape[:2] == (5, 5)
    assert np.all(np.nan_to_num(fr.residual_mass) < 1e-9) and np.all(np.nan_to_num(fr.residual_energy) < 1e-9)
    assert "Field: T3km" in res.summary
