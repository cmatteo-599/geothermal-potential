import math

import numpy as np
import pytest

from geothermal_potential.economics import HOURS_PER_YEAR, WACC, economics
from geothermal_potential.field import synthetic_field
from geothermal_potential.inputs import defaults
from geothermal_potential.plants import simulate
from geothermal_potential.plotting import energy_split
from geothermal_potential.potential import assess
from geothermal_potential.properties import isobutane as R
from geothermal_potential.properties import water as W
from geothermal_potential.wellbore import WellboreInputs, hydrostatic_pressure, ramey, wellhead_energy_check

N = 30
CASES = {
    "dry_steam": (30.0, 260.0, 100.0),
    "top_spillation": (30.0, 260.0, 100.0),
    "single_flash": (20.0, 205.0, 100.0),
    "binary": (20.0, 160.0, 100.0),
}


def series(p, T, m):
    return np.full(N, p), np.full(N, T), np.full(N, m)


# --- properties: XSteam semantics --------------------------------------------
def test_water_matches_iapws_if97_reference_values():
    assert W.h_pT(1.0, 20.0) == pytest.approx(84.01, abs=0.02)
    assert W.Tsat_p(1.0) == pytest.approx(99.606, abs=0.002)
    assert W.hL_p(35.0) == pytest.approx(1049.8, abs=0.2)
    assert W.hV_p(6.2) == pytest.approx(2757.6, abs=0.3)


def test_x_ph_is_clamped_like_xsteam():
    assert W.x_ph(10.0, 500.0) == 0.0
    assert W.x_ph(10.0, 3000.0) == 1.0
    assert 0 < W.x_ph(10.0, 1500.0) < 1
    assert math.isnan(W.x_ph(250.0, 1500.0))  # above the critical pressure
    assert math.isnan(W.cp_ph(6.2, 1500.0))  # cp undefined in the dome


def test_isobutane_quality_in_percent():
    assert R.x_hp(R.h_px(1.0, 4.0) + 20, 4.0) == 100.0
    assert R.x_hp(R.h_tp(15.0, 25.0), 25.0) == 0.0
    assert R.t_px(25.0, 0.0) == pytest.approx(112.7, abs=0.1)


# --- wellbore ----------------------------------------------------------------
def test_ramey_reproduces_baseline_numbers():
    """Values in the baseline document (3 km, 250 degC, 274.7 bar), closed form."""
    p, T = np.array([274.7]), np.array([250.0])
    rho = W.rho_pT(p, T)
    cf = ramey(p, T, rho, 3000.0, WellboreInputs(K=1e-14))
    assert cf.m_well[0] == pytest.approx(54.6, abs=0.2)
    assert cf.T_prod[0, 0] == pytest.approx(244.9, abs=0.2)
    assert cf.T_prod[0, -1] == pytest.approx(246.2, abs=0.2)


def test_closed_form_solves_the_wellbore_energy_balance():
    """RK4 integration of dT/dy = -(T - Te(y))/B matches the closed form."""
    Ts, Tb, Z, B = 18.0, 300.0, 3000.0, 6500.0
    g = (Tb - Ts) / Z
    T, ny = Tb, 6000
    dy = Z / ny
    f = lambda y, T: -(T - (Tb - g * y)) / B  # noqa: E731
    for i in range(ny):
        y = i * dy
        k1 = f(y, T); k2 = f(y + dy / 2, T + dy * k1 / 2); k3 = f(y + dy / 2, T + dy * k2 / 2); k4 = f(y + dy, T + dy * k3)
        T += dy * (k1 + 2 * k2 + 2 * k3 + k4) / 6
    assert T == pytest.approx(Ts + g * B * (1 - math.exp(-Z / B)), abs=1e-6)


def test_wellhead_between_surface_and_reservoir():
    f = synthetic_field()
    p, T, rho = f.slice(3000)
    for K in (1e-14, 1e-15):
        ws = ramey(p, T, rho, 3000, WellboreInputs(K=K))
        ok = wellhead_energy_check(ws, 18.0)
        assert np.all(ok[np.isfinite(ws.T_prod)])
        # heat lost to the rock is the enthalpy drop of the produced water
        v = np.isfinite(ws.Q_loss)
        assert np.all(ws.Q_loss[v] >= -1e-12)


def test_hydrostatic_pressure_of_a_cold_column():
    T = np.full((1, 1, 11), 20.0)
    p, rho = hydrostatic_pressure(T, dz=100.0, p_top=1.0)
    assert p[0, 0, -1] == pytest.approx(1.0 + 10 * 100 * rho[0, 0, 0] * 9.81 / 1e5, rel=1e-9)


# --- conservation ------------------------------------------------------------
@pytest.mark.parametrize("plant", list(CASES))
def test_every_balance_closes(plant):
    r = simulate(plant, *series(*CASES[plant]), defaults(plant))
    assert r.feasible, r.reason
    dm, de = r.extra["ledger"].max_abs()
    assert dm < 1e-9
    assert de < 1e-9


@pytest.mark.parametrize("plant", list(CASES))
def test_wellhead_heat_is_fully_accounted_for(plant):
    """Net power + auxiliaries + generator loss + tower + outlets = wellhead heat."""
    r = simulate(plant, *series(*CASES[plant]), defaults(plant))
    q_in, parts, closure = energy_split(r)
    assert q_in > 0 and parts["Net electricity"] > 0
    assert abs(closure) < 1e-9 * q_in


def test_balances_close_in_every_year_of_a_declining_well():
    T = np.linspace(260.0, 240.0, N)
    p = np.linspace(30.0, 25.0, N)
    r = simulate("dry_steam", p, T, np.full(N, 100.0), defaults("dry_steam"))
    t = r.extra["ledger"].table()
    for v in t.values():
        assert np.all(np.abs(v["mass"]) < 1e-9) and np.all(np.abs(v["energy"]) < 1e-9)


def test_single_flash_reinjects_the_separated_brine():
    r = simulate("single_flash", *series(*CASES["single_flash"]), defaults("single_flash"))
    whole = r.extra["ledger"].table()["whole plant"]
    assert np.all(np.abs(whole["mass"]) < 1e-9)
    assert np.all(r.extra["m_brine"] > 0)


def test_flash_mixture_density_adds_specific_volumes():
    r = simulate("single_flash", *series(*CASES["single_flash"]), defaults("single_flash"))
    st2 = next(st for name, st in r.states.items() if name.startswith("2 "))
    assert np.all((st2.x > 0) & (st2.x < 1))
    assert np.allclose(st2.rho, W.rho_ph(st2.p, st2.h), rtol=1e-6)
    assert np.allclose(1 / st2.rho, st2.x / W.rhoV_p(st2.p) + (1 - st2.x) / W.rhoL_p(st2.p), rtol=1e-9)


def test_valve_and_filter_are_isenthalpic():
    for plant in ("dry_steam", "single_flash", "binary"):
        r = simulate(plant, *series(*CASES[plant]), defaults(plant))
        first = next(iter(r.states.values()))
        assert np.allclose(first.h, r.extra["h_prod"])


# --- cyclone filter ------------------------------------------------------------
def test_filter_velocity_head_pressure_drop():
    """dp = dH * 1/2 rho v^2, inlet sized for the design steam velocity; 0.1 to 0.5 bar."""
    cfg = defaults("dry_steam")
    for p, T, m in ((10.0, 200.0, 50.0), (30.0, 260.0, 100.0), (35.0, 300.0, 140.0)):
        r = simulate("dry_steam", *series(p, T, m), cfg)
        f = r.extra["filter"]
        rho = W.rho_pT(p, T)
        assert f["v_steam"][0] == pytest.approx(cfg.v_filter_steam, rel=1e-9)
        assert f["A_inlet"] == pytest.approx(m / rho / cfg.v_filter_steam, rel=1e-4)  # rho(p, h) vs rho(p, T)
        assert f["dp"][0] == pytest.approx(cfg.filter_velocity_heads * 0.5 * rho * cfg.v_filter_steam ** 2 / 1e5,
                                           rel=1e-4)
        assert 0.1 < f["dp"][0] < 0.5
        assert r.states["1 turbine inlet"].p[0] == pytest.approx(p - f["dp"][0])


def test_filter_two_phase_continuity_and_sizing_year():
    """Each phase flows through the same inlet: rho_V v_V A + rho_L v_L A = m, and the
    inlet is sized on the year with the largest volume flow (velocity never above design)."""
    from geothermal_potential.plants.common import cyclone_dp
    cfg = defaults("single_flash")
    p = np.full(N, 8.0)
    h = np.linspace(1200.0, 1000.0, N)  # two-phase at 8 bar, drying out over the years
    m = np.linspace(80.0, 100.0, N)
    dp, f = cyclone_dp(W, p, h, m, cfg)
    x = W.x_ph(p, h)
    assert np.all((x > 0) & (x < 1))
    mass = f["A_inlet"] * (W.rhoV_p(p) * f["v_steam"] + W.rhoL_p(p) * f["v_liquid"])
    assert np.allclose(mass, m, rtol=1e-9)
    assert np.all(f["v_steam"] <= cfg.v_filter_steam + 1e-9) and np.all(f["v_liquid"] <= cfg.v_filter_liquid + 1e-9)
    assert np.isclose(f["v_steam"].max(), cfg.v_filter_steam) or np.isclose(f["v_liquid"].max(), cfg.v_filter_liquid)
    assert np.all(dp > 0)


def test_single_flash_needs_pressure_above_the_separator():
    r = simulate("single_flash", *series(6.3, 150.0, 100.0), defaults("single_flash"))
    assert not r.feasible and "separator" in r.reason


def test_binary_cooling_water_and_pinch():
    cfg = defaults("binary")
    r = simulate("binary", *series(*CASES["binary"]), cfg)
    st8 = r.states["8 condenser inlet (water)"]
    assert st8.T[0] == pytest.approx(cfg.T0 + cfg.approach_cooling_tower)
    assert np.all(r.extra["dT_min_evap"] >= 0) and np.all(r.extra["dT_min_cond"] >= 0)
    T_cond = R.t_px(r.extra["p_out_turbine"], 0.0)
    assert T_cond == pytest.approx(cfg.T0 + cfg.approach_cooling_tower + cfg.dT_cooling_water + cfg.dT_pinch_cond,
                                   abs=1e-6)


def test_binary_screening_temperature_is_optional():
    """main/binary.m skips the plant above 200 degC every year; here it is an option, off by default."""
    hot = series(30.0, 210.0, 100.0)
    assert simulate("binary", *hot, defaults("binary")).feasible
    skipped = simulate("binary", *hot, defaults("binary", T_wellhead_max=200.0))
    assert not skipped.feasible and np.all(skipped.W_net == 0)
    T = np.r_[np.full(N - 1, 210.0), 199.0]  # one year below the limit: the plant is not skipped
    assert "200" not in simulate("binary", np.full(N, 30.0), T, np.full(N, 100.0),
                                 defaults("binary", T_wellhead_max=200.0)).reason


def test_injection_depth_of_the_steam_plants():
    cfg = defaults("dry_steam", L_prod=2000.0)
    assert cfg.injection_depth == 1000.0  # dry_steam_pure_electricity.m: L_prod / 2
    assert defaults("single_flash").injection_depth == 1500.0
    a = simulate("dry_steam", *series(*CASES["dry_steam"]), cfg)
    b = simulate("dry_steam", *series(*CASES["dry_steam"]), defaults("dry_steam", L_prod=2000.0, L_inj=1500.0))
    assert b.power["W_bdpump"][0] > 1.4 * a.power["W_bdpump"][0]


# --- economics ---------------------------------------------------------------
def test_lcoe_matches_the_discounting_of_the_matlab_script():
    cfg = defaults("dry_steam")
    r = simulate("dry_steam", *series(*CASES["dry_steam"]), cfg)
    e = economics(r, cfg)
    i = np.arange(1, N + 2)
    num = e.capex / (1 + WACC) + np.sum(e.opex / (1 + WACC) ** i[1:])
    den = np.sum(np.r_[0.0, r.W_net] * cfg.CF * HOURS_PER_YEAR / (1 + WACC) ** i)
    assert e.LCOE == pytest.approx(num / den, rel=1e-12)
    assert e.NPV[0] == pytest.approx(-e.capex)


def test_top_spillation_sells_heat_above_ambient():
    cfg = defaults("top_spillation")
    r = simulate("top_spillation", *series(*CASES["top_spillation"]), cfg)
    e = economics(r, cfg)
    ele = e.netenergy * 1000 * cfg.eleprice
    heat = r.extra["m_enduse"] * (r.extra["h_prod"] - r.extra["h0"]) * cfg.eta_enduse * cfg.CF * HOURS_PER_YEAR
    assert np.allclose(e.revenue[1:] - ele[1:], heat * cfg.heatprice)


def test_field_runs_end_to_end():
    f = synthetic_field(nx=4, ny=4)
    p, T, rho = f.slice(3000)
    fr = assess(p, T, rho, 3000, "binary", K=1e-14)
    assert fr.W_net.shape == (4, 4, N)
    assert np.all(np.nan_to_num(fr.residual_energy) < 1e-9)
    assert np.all(np.nan_to_num(fr.residual_mass) < 1e-9)
