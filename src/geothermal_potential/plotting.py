"""Plots and animations: field maps (Main, appendix XIV), time series, T-s and
T-Q diagrams, where the wellhead energy goes, and GIF animations over the plant life."""

from __future__ import annotations

import numpy as np

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import animation  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, LogNorm, TwoSlopeNorm  # noqa: E402

from .properties import water as _water  # noqa: E402

INK, INK2, GRID, AXIS = "#191919", "#666666", "#e6e6e6", "#bdbdbd"
SERIES = ["#257de0", "#f47230", "#00b894"]  # validated categorical slots 1-3
BLUES = LinearSegmentedColormap.from_list(
    "blues", ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"])
ORANGES = LinearSegmentedColormap.from_list("oranges", ["#fde6d8", "#f9b48a", "#f47230", "#c4521a", "#8a3310"])
DIVERGING = LinearSegmentedColormap.from_list("div", ["#c62f30", "#ec4647", "#efefef", "#338ced", "#1757ac"])
PLANT_NAME = {"dry_steam": "Dry steam", "top_spillation": "Dry steam with top spillation",
              "single_flash": "Single flash", "binary": "Binary"}


def _style(ax, grid_axis="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=8)
    if grid_axis:
        ax.grid(axis=grid_axis, color=GRID, lw=0.8)
        ax.set_axisbelow(True)


def _map(ax, data, field, cmap, title, unit, norm=None, vmin=None, vmax=None):
    extent = (field.x[0] - 0.5, field.x[-1] + 0.5, field.y[0] - 0.5, field.y[-1] + 0.5)
    im = ax.imshow(np.ma.masked_invalid(data).T, origin="lower", extent=extent, cmap=cmap.with_extremes(bad="#f5f5f5"),
                   norm=norm, vmin=None if norm else vmin, vmax=None if norm else vmax, interpolation="nearest")
    ax.set_title(title, fontsize=9, color=INK, loc="left")
    ax.set_xlabel("x (km)", fontsize=8, color=INK2)
    ax.set_ylabel("y (km)", fontsize=8, color=INK2)
    ax.tick_params(colors=INK2, labelsize=7)
    for s in ax.spines.values():
        s.set_color(AXIS)
    cb = plt.colorbar(im, ax=ax, fraction=0.046, pad=0.03)
    cb.set_label(unit, fontsize=8, color=INK2)
    cb.ax.tick_params(labelsize=7, colors=INK2)
    cb.outline.set_edgecolor(AXIS)
    return im


def field_maps(results, field, path, lcoe_range=(30.0, 5000.0), title=None, labels=None):
    """Net power at the last year (own scale per row), LCOE (shared log scale, clipped to
    lcoe_range) and NPV (shared diverging scale), one row per FieldResult (e.g. one row
    per plant type). Row labels default to the plant."""
    rows = len(results)
    fig, axes = plt.subplots(rows, 3, figsize=(12.5, 3.7 * rows), dpi=150, squeeze=False)
    lo, hi = lcoe_range
    npv_all = np.concatenate([r.NPV_end[np.isfinite(r.NPV_end)] / 1e6 for r in results] + [np.array([0.0])])
    lim = max(abs(npv_all.min()), abs(npv_all.max()), 1.0)
    labels = labels or [PLANT_NAME.get(r.plant, r.plant) for r in results]
    for row, r, label in zip(axes, results, labels):
        P = np.where(r.MW_pot_year_end > 0, r.MW_pot_year_end, np.nan)
        pmax = float(np.nanmax(P)) if np.isfinite(P).any() else 1.0
        _map(row[0], P, field, BLUES, f"{label}: net power, year {r.W_net.shape[-1]}", "MW", vmin=0, vmax=pmax)
        _map(row[1], np.clip(r.LCOE, lo, hi), field, ORANGES, f"{label}: LCOE (log scale)", "$/MWh",
             norm=LogNorm(vmin=lo, vmax=hi))
        _map(row[2], r.NPV_end / 1e6, field, DIVERGING, f"{label}: NPV after {r.W_net.shape[-1]} years", "M$",
             norm=TwoSlopeNorm(vcenter=0.0, vmin=-lim, vmax=lim))
    r0 = results[0]
    head = f"{PLANT_NAME.get(r0.plant, r0.plant)} plant, " if len({r.plant for r in results}) == 1 else ""
    fig.suptitle(title or f"{head}{r0.depth/1000:.0f} km, K = {r0.K:.0e} m²  ·  {field.name}",
                 x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def cell_timeseries(series, path, title):
    """Net power and wellhead temperature of one cell over the plant life
    (two panels, one axis each). series: {label: (PlantResult, wellhead T array)}"""
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4), dpi=150)
    for k, (label, (r, T_wh)) in enumerate(series.items()):
        c = SERIES[k]
        a1.plot(r.years, r.W_net, color=c, lw=2)
        a1.text(r.years[-1] + 0.4, r.W_net[-1], label, color=INK, fontsize=8, va="center")
        a2.plot(r.years, T_wh, color=c, lw=2)
        a2.text(r.years[-1] + 0.4, T_wh[-1], label, color=INK, fontsize=8, va="center")
    a1.set_title("Net power (MW)", fontsize=9, color=INK, loc="left")
    a2.set_title("Wellhead temperature (°C)", fontsize=9, color=INK, loc="left")
    for a in (a1, a2):
        _style(a)
        a.set_xlabel("Year of operation", fontsize=8, color=INK2)
        a.set_xlim(1, r.years[-1] + 7)
        a.set_xticks([1] + list(range(5, r.years[-1] + 1, 5)))
    fig.suptitle(title, x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def _dome(W=_water):
    T = np.linspace(0.01, W.T_crit - 0.2, 200)
    sL = np.array([W.s_ph(W.psat_T(t), W.hL_T(t)) for t in T])
    sV = np.array([W.s_ph(W.psat_T(t), W.hV_T(t)) for t in T])
    return np.concatenate([sL, sV[::-1]]), np.concatenate([T, T[::-1]])


def ts_diagram(results, path, title, year=0, W=_water):
    """T-s diagram of water/steam plants with their numbered states.
    results: {label: PlantResult}; a legend is drawn when there is more than one."""
    fig, ax = plt.subplots(figsize=(7.5, 5), dpi=150)
    s_d, T_d = _dome(W)
    ax.plot(s_d, T_d, color=AXIS, lw=1.2)
    ax.text(s_d[len(s_d) // 2], T_d[len(T_d) // 2] + 6, "saturation dome", color=INK2, fontsize=7, ha="center")
    for k, (label, r) in enumerate(results.items()):
        c = SERIES[k]
        pts = [(name, st) for name, st in r.states.items() if st.fluid == "water"]
        s = [st.s[year] for _, st in pts]
        T = [st.T[year] for _, st in pts]
        ax.scatter(s, T, s=36, color=c, edgecolor="white", linewidth=1.5, zorder=3, label=label)
        if k == 0:  # number the states, merging labels of points that sit on top of each other
            groups = []
            for (name, _), si, Ti in zip(pts, s, T):
                for g in groups:
                    if abs(g[1] - si) < 0.12 and abs(g[2] - Ti) < 6:
                        g[0].append(name.split(" ")[0])
                        break
                else:
                    groups.append([[name.split(" ")[0]], si, Ti])
            for labels, si, Ti in groups:
                ax.annotate(", ".join(labels), (si, Ti), xytext=(5, 4), textcoords="offset points",
                            fontsize=7, color=INK)
    _style(ax, grid_axis="both")
    ax.set_xlabel("Entropy (kJ/kg K)", fontsize=8, color=INK2)
    ax.set_ylabel("Temperature (°C)", fontsize=8, color=INK2)
    if len(results) > 1:
        ax.legend(frameon=False, fontsize=8)
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def tq_diagram(r, path, title, year=0):
    """T-Q profiles of the binary evaporator and condenser (20-segment march)."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150)
    for ax, key, name, hot, cold in ((axes[0], "profiles_evap", "Evaporator", "brine", "isobutane"),
                                     (axes[1], "profiles_cond", "Condenser", "isobutane", "cooling water")):
        pr = r.extra[key][year]
        ax.plot(pr["Q"], pr["T_hot"], color=SERIES[1], lw=2)
        ax.plot(pr["Q"], pr["T_cold"], color=SERIES[0], lw=2)
        ax.text(pr["Q"][-1], pr["T_hot"][-1] + 2, hot, color=INK, fontsize=8, ha="right", va="bottom")
        ax.text(pr["Q"][-1], pr["T_cold"][-1] - 2, cold, color=INK, fontsize=8, ha="right", va="top")
        _style(ax)
        ax.set_title(name, fontsize=9, color=INK, loc="left")
        ax.set_xlabel("Heat transferred (MW)", fontsize=8, color=INK2)
        ax.set_ylabel("Temperature (°C)", fontsize=8, color=INK2)
    fig.suptitle(title, x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def energy_split(r, year=0):
    """Where the wellhead heat goes, from the whole-plant balance (MW, relative to the
    ambient state h0). Pump work enters and leaves the fluid, so it cancels:

        m_prod (h_prod - h0) = W_net + W_fan + W_compr + (W_turb - W_gen)
                               + Q_tower + sum over outlets m (h - h0)

    Returns (heat in, {destination: MW}, closure MW)."""
    whole = next(e for e in r.extra["ledger"].entries if e.component == "whole plant")
    h0 = r.extra["h0"]
    q_in = sum(np.asarray(m)[year] * (np.asarray(h)[year] - h0) for _, m, h in whole.ins) / 1e3
    P = r.power
    if "W_compr" in P:
        aux_name, aux = "Tower fan and NCG compressor", P["W_tower_fan"][year] + P["W_compr"][year]
    else:
        aux_name, aux = "Tower fan", P["W_tower_fan"][year]
    parts = {"Net electricity": r.W_net[year], aux_name: aux,
             "Generator loss": P["W_turb"][year] - P["W_gen"][year],
             "Cooling tower": whole.heat_out[year]}
    out = {}
    for label, m, h in whole.outs:
        key = {"injection": "Reinjected water", "brine injection": "Reinjected water",
               "NCG": "Non-condensable gas", "direct use": "Direct use"}.get(label, label)
        out[key] = out.get(key, 0.0) + float(np.asarray(m)[year] * (np.asarray(h)[year] - h0) / 1e3)
    parts.update(out)
    closure = q_in - sum(parts.values())
    return float(q_in), {k: float(v) for k, v in parts.items()}, float(closure)


def energy_flows(results, path, title, year=0):
    """Small multiples, one panel per plant: share of the wellhead heat that ends up
    as net electricity, auxiliaries, cooling tower heat, reinjected fluid... The bars
    of a panel add up to 100 % because every balance closes. results: {label: PlantResult}"""
    n = len(results)
    fig, axes = plt.subplots(1, n, figsize=(max(4.3 * n, 7.4), 3.9), dpi=150, squeeze=False)
    worst = 0.0
    for ax, (label, r) in zip(axes[0], results.items()):
        q_in, parts, closure = energy_split(r, year)
        worst = max(worst, abs(closure))
        names = list(parts)
        vals = np.array([100 * parts[k] / q_in for k in names])
        y = np.arange(len(names))
        colors = [SERIES[0] if k == "Net electricity" else "#b8b8b8" for k in names]
        ax.barh(y, vals, height=0.62, color=colors)
        for yi, v in zip(y, vals):
            ax.text(max(v, 0) + 1.5, yi, f"{v:.1f} %", va="center", fontsize=7, color=INK)
        ax.set_yticks(y)
        ax.set_yticklabels(names, fontsize=7, color=INK)
        ax.invert_yaxis()
        ax.set_xlim(0, 100)
        _style(ax, grid_axis="x")
        ax.set_title(f"{label}\nwellhead heat {q_in:.1f} MW", fontsize=9, color=INK, loc="left")
        ax.set_xlabel("Share of the wellhead heat (%)", fontsize=8, color=INK2)
    fig.suptitle(title, x=0.01, ha="left", fontsize=11, color=INK)
    fig.text(0.01, 0.885, f"Each panel adds up to 100 %: the plant energy balance closes to round-off "
             f"(largest error {worst:.1e} MW).",
             fontsize=8, color=INK2)
    fig.tight_layout(rect=(0, 0, 1, 0.87))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def filter_dp_chart(path, cfg, velocities=(25.0, 35.0, 45.0), p_range=(5.0, 35.0), superheat=10.0, W=_water):
    """Cyclone filter pressure drop of a dry steam wellhead against the wellhead pressure,
    for several design inlet velocities, with the 0.1 to 0.5 bar target range shaded."""
    from dataclasses import replace

    from .plants.common import cyclone_dp

    p = np.linspace(*p_range, 61)
    T = W.Tsat_p(p) + superheat
    h = W.h_pT(p, T)
    fig, ax = plt.subplots(figsize=(7.5, 4.4), dpi=150)
    ax.axhspan(0.1, 0.5, color="#f2f2f2", lw=0)
    ax.text(p[-1], 0.11, "target range, 0.1 to 0.5 bar", fontsize=7, color=INK2, va="bottom", ha="right")
    for k, v in enumerate(velocities):
        c = replace(cfg, v_filter_steam=v)
        dp = np.array([cyclone_dp(W, np.array([pi]), np.array([hi]), np.array([100.0]), c)[0][0]
                       for pi, hi in zip(p, h)])
        ax.plot(p, dp, color=SERIES[k], lw=2)
        tag = " (default)" if v == cfg.v_filter_steam else ""
        ax.text(p[-1] + 0.4, dp[-1], f"{v:.0f} m/s{tag}", color=INK, fontsize=8, va="center")
    _style(ax)
    ax.set_xlim(p[0], p[-1] + 6)
    ax.set_ylim(0, None)
    ax.set_xlabel("Wellhead pressure (bar), steam 10 K superheated", fontsize=8, color=INK2)
    ax.set_title(f"Cyclone filter pressure drop (bar), {cfg.filter_velocity_heads:g} inlet velocity heads,\n"
                 "inlet sized for the design steam velocity", fontsize=10, color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def animate_field(fr, field, path, fps=4):
    """GIF: net power map year by year, with the field total building up beside it."""
    n = fr.W_net.shape[-1]
    years = np.arange(1, n + 1)
    total = fr.W_net.sum(axis=(0, 1))
    vmax = float(np.nanmax(fr.W_net)) or 1.0
    fig, (am, al) = plt.subplots(1, 2, figsize=(10, 4.2), dpi=110, gridspec_kw={"width_ratios": [1.1, 1]})
    P0 = np.where(fr.W_net[..., 0] > 0, fr.W_net[..., 0], np.nan)
    im = _map(am, P0, field, BLUES, "Net power, year 1", "MW", vmin=0, vmax=vmax)
    line, = al.plot([], [], color=SERIES[0], lw=2)
    dot = al.scatter([], [], s=40, color=SERIES[0], edgecolor="white", linewidth=1.5, zorder=3)
    al.set_xlim(1, n)
    lo, hi = total.min(), total.max()
    pad = max(0.05 * (hi - lo), 0.01 * hi, 0.1)
    al.set_ylim(lo - pad, hi + pad)
    _style(al)
    al.set_title("Field net power (MW)", fontsize=9, color=INK, loc="left")
    al.set_xlabel("Year of operation", fontsize=8, color=INK2)
    fig.suptitle(f"{PLANT_NAME.get(fr.plant, fr.plant)} plant, {fr.depth/1000:.0f} km, K = {fr.K:.0e} m²  ·  "
                 f"{field.name}", x=0.01, ha="left", fontsize=10, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.92))

    def update(k):
        Pk = np.where(fr.W_net[..., k] > 0, fr.W_net[..., k], np.nan)
        im.set_data(np.ma.masked_invalid(Pk).T)
        am.set_title(f"Net power, year {k + 1}", fontsize=9, color=INK, loc="left")
        line.set_data(years[:k + 1], total[:k + 1])
        dot.set_offsets([[years[k], total[k]]])
        return im, line, dot

    anim = animation.FuncAnimation(fig, update, frames=n, blit=False)
    anim.save(path, writer=animation.PillowWriter(fps=fps))
    plt.close(fig)


def animate_tq(r, path, title, fps=4):
    """GIF: evaporator and condenser T-Q profiles over the plant life."""
    n = len(r.extra["profiles_evap"])
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), dpi=110)
    artists = []
    for ax, key, name in ((axes[0], "profiles_evap", "Evaporator"), (axes[1], "profiles_cond", "Condenser")):
        prs = r.extra[key]
        Qmax = max(p["Q"][-1] for p in prs)
        Tall = np.concatenate([np.r_[p["T_hot"], p["T_cold"]] for p in prs])
        ax.set_xlim(0, Qmax * 1.02)
        ax.set_ylim(Tall.min() - 5, Tall.max() + 5)
        hot, = ax.plot([], [], color=SERIES[1], lw=2, label="hot side")
        cold, = ax.plot([], [], color=SERIES[0], lw=2, label="cold side")
        _style(ax)
        ax.set_xlabel("Heat transferred (MW)", fontsize=8, color=INK2)
        ax.set_ylabel("Temperature (°C)", fontsize=8, color=INK2)
        ax.legend(frameon=False, fontsize=8, loc="upper left")
        artists.append((ax, key, name, hot, cold))
    fig.suptitle(title, x=0.01, ha="left", fontsize=10, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.92))

    def update(k):
        for ax, key, name, hot, cold in artists:
            pr = r.extra[key][k]
            hot.set_data(pr["Q"], pr["T_hot"])
            cold.set_data(pr["Q"], pr["T_cold"])
            ax.set_title(f"{name}, year {k + 1}", fontsize=9, color=INK, loc="left")

    anim = animation.FuncAnimation(fig, update, frames=n, blit=False)
    anim.save(path, writer=animation.PillowWriter(fps=fps))
    plt.close(fig)
