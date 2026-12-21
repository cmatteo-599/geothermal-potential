"""3D sketch of the chosen plant with the fluid state at every point.

:func:`write_plant_3d` writes one self-contained HTML page (three.js is bundled in
``web/plant3d.bundle.js``, so it works offline and can be shared): the wells, the
wellhead filter, the separator or the evaporator, turbine, generator, condenser,
cooling tower, pumps and pipes of one plant type, laid out as a simple plant. Drag
to rotate, right-drag to pan, scroll to zoom; hover or click a pipe to read the
fluid state there (p, T, h, s, x, density, mass flow, phase) and a component to
read its mass and energy balance. A year slider moves through the plant life, the
fluid flows along the pipes and the cooling tower fans turn.

Everything shown comes from the plant model: the numbered states, the streams
recorded in the mass and energy ledger, and the power and heat of every
component. A few streams the model does not store as a state are completed from
the ledger with the water property functions, and each one says so: the spray
water after the circulation pump, the gas after the NCG compressor (temperature
from the compressor energy balance) and, in the single flash plant, the
blowdown water and the brine mixed in the injection line (adiabatic mixing).

The drawing is a schematic, not to scale; the well length is written on the well.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from .form import PLANT_LABELS
from .properties import isobutane as _iso
from .properties import water as _water

BUNDLE = Path(__file__).with_name("web") / "plant3d.bundle.js"
TERMINALS = {"prod_well", "inj_well", "stack", "building"}  # where fluid enters or leaves the drawing


# --- values -------------------------------------------------------------------------
def _num(v, digits=7):
    """JSON-safe number: None for NaN, rounded to a few significant digits."""
    v = float(v)
    if not math.isfinite(v):
        return None
    return float(f"{v:.{digits}g}")


def _series(a, n):
    a = np.asarray(a, float)
    if a.ndim == 0:
        a = np.full(n, float(a))
    return [_num(v) for v in a]


def _water_props(p, h, n, W=_water):
    p = np.broadcast_to(np.asarray(p, float), (n,)).copy()
    h = np.broadcast_to(np.asarray(h, float), (n,)).copy()
    return {"p": p, "h": h, "T": W.T_ph(p, h), "s": W.s_ph(p, h), "x": W.x_ph(p, h), "rho": W.rho_ph(p, h),
            "Tsat": W.Tsat_p(np.minimum(p, W.p_crit - 1e-3))}


def _stream(name, fluid, n, m, props, note="", number=None, extra=None):
    out = {"name": name, "fluid": fluid, "number": number, "note": note, "m": _series(m, n)}
    for k in ("p", "T", "h", "s", "x", "rho", "Tsat", "e"):
        if k in props:
            out[k] = _series(props[k], n)
    out.update(extra or {})
    return out


def _from_state(st, n, W=_water, R=_iso, share=1.0, name=None, note="", model_T=True):
    """Stream data of a model state (water or isobutane); missing properties are
    computed from (p, h). model_T=False takes T from (p, h) too (the wellhead state
    keeps the temperature before the 35 bar cap)."""
    p, h = np.asarray(st.p, float), np.asarray(st.h, float)
    if st.fluid == "isobutane":
        props = {"p": p, "h": h, "T": st.T, "s": st.s, "x": np.asarray(st.x, float) / 100.0, "rho": st.rho,
                 "Tsat": R.t_px(p, 0.0), "e": st.e}
    else:
        props = _water_props(p, h, n, W)
        for k in (("T",) if model_T else ()) + ("s", "x", "rho", "e"):
            v = np.asarray(getattr(st, k), float)
            if np.all(np.isfinite(v)):
                props[k] = v
    number = st.name.split(" ", 1)[0] if st.name[:1].isdigit() else None
    label = name or (st.name.split(" ", 1)[1] if number else st.name)
    return _stream(label, "isobutane" if st.fluid == "isobutane" else "water", n, np.asarray(st.m, float) * share,
                   props, note=note, number=number)


def _ledger_stream(ledger, component, side, label):
    for e in ledger.entries:
        if e.component == component:
            for lab, m, h in (e.ins if side == "in" else e.outs):
                if lab == label:
                    return np.asarray(m, float), np.asarray(h, float)
    raise KeyError(f"no stream {label!r} {side} {component!r} in the ledger")


def _state(r, number):
    for name, st in r.states.items():
        if name.split(" ", 1)[0] == str(number):
            return st
    raise KeyError(f"no state {number} in the {r.plant} result")


# --- layout ---------------------------------------------------------------------------
class _Layout:
    def __init__(self):
        self.components, self.pipes = [], []

    def comp(self, cid, kind, label, pos, ledger=None, **kw):
        self.components.append({"id": cid, "kind": kind, "label": label, "pos": list(map(float, pos)),
                                "ledger": ledger, **kw})

    def pipe(self, stream, a, b, path, share=1.0):
        self.pipes.append({"id": f"p{len(self.pipes)}", "stream": stream, "from": a, "to": b,
                           "path": [list(map(float, q)) for q in path], "share": float(share)})


def _spread(n, step, limit=6):
    k = min(n, limit)
    return [(i - (k - 1) / 2) * step for i in range(k)]


def _wells(L, n_prod, n_inj, prod_stream, inj_stream, inj_from=None, inj_path=None,
           header_label="Injection header"):
    """Production wells, header and filter on the west; injection header and wells on
    the east (the pipe into the injection header is added when inj_from is given)."""
    zs = _spread(n_prod, 9.0)
    for i, z in enumerate(zs):
        L.comp(f"pw{i}", "prod_well", f"Production well {i + 1}", (-80, 0, z), drawn=len(zs), total=n_prod)
        L.pipe(prod_stream, f"pw{i}", "ph", [(-80, 2.6, z), (-66, 2.6, z), (-66, 2.6, 0)], share=1 / len(zs))
    L.comp("ph", "junction", "Production header", (-66, 2.6, 0))
    L.comp("filter", "cyclone", "Cyclone filter", (-54, 0, 0), ledger="wellhead valve + filter")
    L.pipe(prod_stream, "ph", "filter", [(-66, 2.6, 0), (-60, 2.6, 0), (-60, 4.6, 0), (-55.6, 4.6, 0)])
    L.comp("ih", "junction", header_label, (68, 1.4, 0))
    if inj_from is not None:
        L.pipe(inj_stream, inj_from, "ih", inj_path)
    zs = _spread(n_inj, 9.0)
    for i, z in enumerate(zs):
        L.comp(f"iw{i}", "inj_well", f"Injection well {i + 1}", (82, 0, z), drawn=len(zs), total=n_inj)
        L.pipe(inj_stream, "ih", f"iw{i}", [(68, 1.4, 0), (72, 1.4, z), (82, 1.4, z)] if z else
               [(68, 1.4, 0), (82, 1.4, 0)], share=1 / len(zs))


def _power_block(L, turbine_label, ledger="turbine"):
    L.comp("deck", "deck", "Turbine deck", (1, 0, 0), selectable=False)
    L.comp("turbine", "turbine", turbine_label, (-4, 8, 0), ledger=ledger)
    L.comp("generator", "generator", "Generator", (8.5, 8, 0))
    L.comp("grid", "grid", "Transformer and grid", (22, 0, -12))


def _tower(L, ledger="cooling tower"):
    L.comp("tower", "tower", "Cooling tower (mechanical draft)", (34, 0, 30), ledger=ledger)


def _steam_cycle(L, n, s_exhaust, s_cond_out, s_tower_in, s_tower_out, s_spray, s_tower_to_spray,
                 s_tower_to_bd, bd_label, bd_ledger):
    """Direct-contact condenser, NCG removal, condensate pump, tower, circulation and
    blowdown pumps of the dry steam and single flash plants."""
    L.comp("condenser", "condenser_dc", "Direct-contact condenser", (0, 0, 15), ledger="condenser")
    L.pipe(s_exhaust, "turbine", "condenser", [(0.5, 8, 2.0), (0.5, 8, 12.4)])
    L.comp("compressor", "compressor", "NCG compressor", (-18, 0, 24))
    L.pipe("ncg", "condenser", "compressor", [(0, 10.2, 15), (0, 12.5, 15), (-18, 12.5, 15), (-18, 12.5, 24),
                                              (-18, 3.2, 24)])
    L.comp("stack", "stack", "NCG vent stack", (-27, 0, 24))
    L.pipe("ncg vent", "compressor", "stack", [(-20.2, 1.6, 24), (-26.3, 1.6, 24)])
    L.comp("condpump", "pump", "Condensate pump", (8, 0, 20), ledger="condensation pump")
    L.pipe(s_cond_out, "condenser", "condpump", [(0, 0.7, 17.6), (0, 0.7, 20), (7, 0.7, 20)])
    _tower(L)
    L.pipe(s_tower_in, "condpump", "tower", [(9.2, 0.7, 20), (13, 0.7, 20), (13, 9.2, 20), (13, 9.2, 30),
                                             (19, 9.2, 30)])
    L.comp("tee", "junction", "Tower outlet tee", (30, 0.7, 41))
    L.pipe(s_tower_out, "tower", "tee", [(30, 0.7, 36), (30, 0.7, 41)])
    L.comp("circpump", "pump", "Circulation pump (spray)", (15, 0, 41), ledger="circulation pump")
    L.pipe(s_tower_to_spray, "tee", "circpump", [(30, 0.7, 41), (16.2, 0.7, 41)])
    L.pipe(s_spray, "circpump", "condenser", [(13.8, 0.7, 41), (-6, 0.7, 41), (-6, 6, 41), (-6, 6, 15),
                                              (-2.6, 6, 15)])
    L.comp("bdpump", "pump", bd_label, (52, 0, 41), ledger=bd_ledger)
    L.pipe(s_tower_to_bd, "tee", "bdpump", [(30, 0.7, 41), (50.8, 0.7, 41)])


def build_layout(plant, n_prod=2, n_inj=1, plate_evaporator=False, plate_condenser=False):
    """Components (id, kind, label, position, ledger entry) and pipes (stream id,
    from, to, path, share of the stream's mass flow) of one plant type."""
    L = _Layout()
    if plant in ("dry_steam", "top_spillation"):
        _wells(L, n_prod, n_inj, "wellhead", "6", "bdpump",
               [(53.2, 0.7, 41), (62, 0.7, 41), (62, 1.4, 0), (68, 1.4, 0)])
        _power_block(L, "Steam turbine")
        if plant == "top_spillation":
            L.comp("split", "junction", "Steam split", (-54, 12, 0))
            L.pipe("filtered", "filter", "split", [(-54, 8.2, 0), (-54, 12, 0)])
            L.pipe("1", "split", "turbine", [(-54, 12, 0), (-12, 12, 0), (-12, 8, 0), (-9.2, 8, 0)])
            L.comp("users", "building", "Direct use (heat users)", (-42, 0, -32))
            L.pipe("direct use", "split", "users", [(-54, 12, 0), (-54, 12, -32), (-54, 3, -32), (-48.2, 3, -32)])
        else:
            L.pipe("1", "filter", "turbine", [(-54, 8.2, 0), (-54, 12, 0), (-12, 12, 0), (-12, 8, 0), (-9.2, 8, 0)])
        _steam_cycle(L, n_prod, "2", "3", "4", "5", "spray", "5 to spray", "5 to blowdown", "Blowdown pump",
                     "blowdown pump")
    elif plant == "single_flash":
        _wells(L, n_prod, n_inj, "wellhead", "injection",
               header_label="Injection header (blowdown water and brine mix)")
        L.comp("valve", "valve", "Flash valve", (-41, 9.5, 0))
        L.pipe("1", "filter", "valve", [(-54, 8.2, 0), (-54, 9.5, 0), (-42.2, 9.5, 0)])
        L.comp("separator", "separator", "Separator", (-30, 0, 0), ledger="separator")
        L.pipe("2", "valve", "separator", [(-39.8, 9.5, 0), (-32.4, 9.5, 0)])
        _power_block(L, "Steam turbine")
        L.pipe("3", "separator", "turbine", [(-30, 13.4, 0), (-30, 14.5, 0), (-12, 14.5, 0), (-12, 8, 0),
                                              (-9.2, 8, 0)])
        L.comp("brinepump", "pump", "Brine reinjection pump", (54, 0, -14), ledger="blowdown pumps")
        L.pipe("4", "separator", "brinepump", [(-30, 3.2, -1.8), (-30, 3.2, -3.6), (-30, 0.7, -3.6), (-30, 0.7, -14),
                                                  (52.8, 0.7, -14)])
        L.pipe("brine injection", "brinepump", "ih", [(55.2, 0.7, -14), (64, 0.7, -14), (64, 1.4, -3), (68, 1.4, 0)])
        _steam_cycle(L, n_prod, "5", "6", "7", "8", "10", "8 to spray", "8 to blowdown", "Blowdown pump",
                     "blowdown pumps")
        L.pipe("9", "bdpump", "ih", [(53.2, 0.7, 41), (62, 0.7, 41), (62, 1.4, 3), (68, 1.4, 0)])
    elif plant == "binary":
        _wells(L, n_prod, n_inj, "wellhead", "3", "brinepump",
               [(41.2, 0.7, -14), (64, 0.7, -14), (64, 1.4, -3), (68, 1.4, 0)])
        L.comp("evaporator", "hx_plate" if plate_evaporator else "hx_shell", "Evaporator (brine to isobutane)",
               (-28, 3, 0), ledger="evaporator", length=14.0, radius=1.5)
        L.pipe("1", "filter", "evaporator", [(-54, 8.2, 0), (-54, 9.5, 0), (-37.4, 9.5, 0), (-37.4, 3, 0),
                                              (-36, 3, 0)])
        L.comp("brinepump", "pump", "Brine reinjection pump", (40, 0, -14), ledger="blowdown pump")
        L.pipe("2", "evaporator", "brinepump", [(-20, 3, 0), (-18, 3, 0), (-18, 0.7, 0), (-18, 0.7, -14),
                                                 (38.8, 0.7, -14)])
        _power_block(L, "Isobutane turbine")
        L.pipe("5", "evaporator", "turbine", [(-25, 4.5, 0), (-25, 10.5, 0), (-12, 10.5, 0), (-12, 8, 0),
                                               (-9.2, 8, 0)])
        L.comp("condenser", "hx_plate" if plate_condenser else "hx_shell", "Condenser (isobutane to water)",
               (0, 2.6, 15), ledger="condenser", length=12.0, radius=1.6)
        L.pipe("6", "turbine", "condenser", [(0.5, 8, 2.0), (0.5, 8, 15), (0.5, 4.2, 15)])
        L.comp("orcpump", "pump", "ORC feed pump", (-14, 0, 10), ledger="ORC pump")
        L.pipe("7", "condenser", "orcpump", [(-3, 1.0, 15), (-3, 0.7, 10), (-12.8, 0.7, 10)])
        L.pipe("4", "orcpump", "evaporator", [(-15.2, 0.7, 10), (-23, 0.7, 10), (-23, 0.7, 0), (-23, 1.5, 0)])
        _tower(L)
        L.pipe("9", "condenser", "tower", [(6.2, 2.6, 15), (13, 2.6, 15), (13, 9.2, 15), (13, 9.2, 30),
                                            (19, 9.2, 30)])
        L.comp("circpump", "pump", "Circulation pump (cooling water)", (15, 0, 41), ledger="circulation pump")
        L.pipe("10", "tower", "circpump", [(30, 0.7, 36), (30, 0.7, 41), (16.2, 0.7, 41)])
        L.pipe("8", "circpump", "condenser", [(13.8, 0.7, 41), (-9, 0.7, 41), (-9, 2.6, 41), (-9, 2.6, 15),
                                               (-6.2, 2.6, 15)])
    else:
        raise ValueError(f"unknown plant {plant!r}")
    return {"components": L.components, "pipes": L.pipes}


# --- streams and components of one result --------------------------------------------
def _streams(r, cfg, W=_water, R=_iso):
    n = len(r.years)
    L = r.extra["ledger"]
    wh = r.extra["wellhead"]
    S = {"wellhead": _from_state(wh, n, W, name="wellhead (production)", model_T=False,
                                 note="Wellhead fluid after the wellbore and the 35 bar cap (an isenthalpic "
                                      "valve).")}
    if r.plant in ("dry_steam", "top_spillation"):
        for k in range(1, 7):
            S[str(k)] = _from_state(_state(r, k), n, W, R)
        st1, st2, st3, st5 = (_state(r, k) for k in (1, 2, 3, 5))
        if r.plant == "top_spillation":
            m_end = np.asarray(r.extra["m_enduse"], float)
            S["filtered"] = _stream("after the filter", "water", n, np.asarray(st1.m) + m_end,
                                    _water_props(st1.p, st1.h, n, W),
                                    note="Filter outlet, before the split to the turbine and to direct use.")
            S["direct use"] = _stream("to direct use", "water", n, m_end, _water_props(st1.p, r.extra["h_prod"], n, W),
                                      note=f"{100 * cfg.x_enduse:.0f} % of the produced steam goes to the heat users.")
        m_sp, _ = _ledger_stream(L, "circulation pump", "in", "5")
        m_bd, _ = _ledger_stream(L, "blowdown pump", "in", "5")
        S["5 to spray"] = _from_state(st5, n, W, R, share=1.0, name="tower outlet to the spray loop")
        S["5 to spray"]["m"] = _series(m_sp, n)
        S["5 to blowdown"] = _from_state(st5, n, W, R, name="tower outlet to the blowdown pump")
        S["5 to blowdown"]["m"] = _series(m_bd, n)
        m, h = _ledger_stream(L, "circulation pump", "out", "spray")
        S["spray"] = _stream("spray water into the condenser", "water", n, m, _water_props(st3.p, h, n, W),
                             note="From the ledger (mass flow, enthalpy after the circulation pump) at the "
                                  "condenser pressure.")
        exhaust = st2
    elif r.plant == "single_flash":
        for k in range(1, 11):
            S[str(k)] = _from_state(_state(r, k), n, W, R)
        st8, st9, st5 = _state(r, 8), _state(r, 9), _state(r, 5)
        m_sp, _ = _ledger_stream(L, "circulation pump", "in", "8")
        m_bd, _ = _ledger_stream(L, "blowdown pumps", "in", "8")
        S["8 to spray"] = _from_state(st8, n, W, R, name="tower outlet to the spray loop")
        S["8 to spray"]["m"] = _series(m_sp, n)
        S["8 to blowdown"] = _from_state(st8, n, W, R, name="tower outlet to the blowdown pump")
        S["8 to blowdown"]["m"] = _series(m_bd, n)
        mb, hb = _ledger_stream(L, "blowdown pumps", "out", "brine injection")
        S["brine injection"] = _stream("brine to the injection header", "water", n, mb,
                                       _water_props(st9.p, hb, n, W),
                                       note="From the ledger (brine pump outlet) at the injection pressure.")
        m9, h9 = np.asarray(st9.m, float), np.asarray(st9.h, float)
        h_mix = (m9 * h9 + mb * hb) / (m9 + mb)
        S["injection"] = _stream("injection (blowdown water and brine)", "water", n, m9 + mb,
                                 _water_props(st9.p, h_mix, n, W),
                                 note="Adiabatic mixing of the blowdown water (9) and the brine at the "
                                      "injection pressure.")
        exhaust = st5
    else:  # binary
        for k in range(1, 11):
            S[str(k)] = _from_state(_state(r, k), n, W, R)
        exhaust = None
    if exhaust is not None:  # NCG removed from the condenser
        m_ncg, h_ncg = _ledger_stream(L, "condenser", "out", "NCG")
        props = {"p": exhaust.p, "T": exhaust.T, "h": h_ncg}
        gas = {"composition": f"CO2 {cfg.xCO2:g}, H2S {cfg.xH2S:g}, Hg {cfg.xHg:g} (mass fractions)"}
        S["ncg"] = _stream("non-condensable gas to the compressor", "ncg", n, m_ncg, props, extra=gas,
                           note="Leaves the condenser with the exhaust state (inert gas in the model).")
        n_ = float(r.extra.get("n_ncg", np.nan))
        cp = float(r.extra.get("R_ncg", np.nan)) * n_ / (n_ - 1)  # J/kgK, the cp the compressor power uses
        W_c = np.asarray(r.power.get("W_compr", 0.0), float)
        with np.errstate(divide="ignore", invalid="ignore"):
            T_out = np.asarray(exhaust.T, float) + W_c * 1e6 / (m_ncg * cp)
        S["ncg vent"] = _stream("compressed gas to the stack", "ncg", n, m_ncg,
                                {"p": np.full(n, cfg.p_compr_out), "T": T_out}, extra=gas,
                                note="Compressor outlet; temperature from the compressor energy balance "
                                     "(T_in + W / (m cp)).")
    return S


COOLING = {  # streams of the cooling loop (the condensate joins it in the steam plants)
    "dry_steam": {"3", "4", "5", "5 to spray", "5 to blowdown", "spray", "6"},
    "top_spillation": {"3", "4", "5", "5 to spray", "5 to blowdown", "spray", "6"},
    "single_flash": {"6", "7", "8", "8 to spray", "8 to blowdown", "10", "9"},
    "binary": {"8", "9", "10"},
}


def _roles(plant, streams):
    """Which fluid each stream is, for colouring the pipes by fluid."""
    for key, st in streams.items():
        if st["fluid"] in ("isobutane", "ncg"):
            st["role"] = "orc" if st["fluid"] == "isobutane" else "ncg"
        else:
            st["role"] = "cooling" if key in COOLING.get(plant, ()) else "geo"
    return streams


def _ledger_info(r, name):
    if name is None:
        return None
    for e in r.extra["ledger"].entries:
        if e.component == name:
            n = len(r.years)
            return {"component": name, "note": e.note,
                    "ins": [[lab, _series(m, n), _series(h, n)] for lab, m, h in e.ins],
                    "outs": [[lab, _series(m, n), _series(h, n)] for lab, m, h in e.outs],
                    "work_in": _series(e.work_in, n), "work_out": _series(e.work_out, n),
                    "heat_out": _series(e.heat_out, n), "mass_residual": _series(e.mass_residual(), n, ),
                    "energy_residual": _series(e.energy_residual(), n)}
    return None


def _figures(r, cfg, comp, n):
    """Key numbers of a component: [label, values per year, unit, short label]; the
    first one is written on the component's label in the drawing."""
    P, Q, X = r.power, r.heat, r.extra
    f = []

    def add(label, v, unit, short=""):
        f.append([label, _series(v, n), unit, short])

    kind, cid = comp["kind"], comp["id"]
    if cid == "filter":
        flt = X.get("filter", {})
        add("Pressure drop", flt.get("dp", np.nan), "bar", "Δp")
        add("Inlet area", flt.get("A_inlet", np.nan), "m²")
        add("Steam inlet velocity", flt.get("v_steam", np.nan), "m/s")
        add("Liquid inlet velocity", flt.get("v_liquid", np.nan), "m/s")
    elif cid == "turbine":
        add("Shaft power", P["W_turb"], "MW", "shaft")
        add("Isentropic efficiency", cfg.eta_turb, "-")
    elif cid == "generator":
        add("Electric power (gross)", P["W_gen"], "MW", "gross")
        add("Generator loss", np.asarray(P["W_turb"]) - np.asarray(P["W_gen"]), "MW")
        add("Efficiency", cfg.eta_gen, "-")
    elif cid == "grid":
        aux = sum(np.asarray(v, float) for k, v in P.items() if k not in ("W_turb", "W_gen"))
        add("Net power to the grid", r.W_net, "MW", "net")
        add("Auxiliaries (pumps, fans, compressor)", aux, "MW")
        add("Gross power", P["W_gen"], "MW")
    elif cid == "tower":
        add("Heat rejected", Q["Qcool_tow"], "MW", "heat out")
        add("Fan power", P["W_tower_fan"], "MW")
        add("Water in", X["T_tower_in"], "°C")
        add("Water out", X["T_tower_out"], "°C")
        add("Heat to fan power ratio", cfg.kWt_to_kWe, "kWth/kWe")
    elif cid == "condenser":
        add("Heat duty", Q.get("Qcond", Q.get("Q_cond", np.nan)), "MW", "duty")
        if "A_cond" in X:
            add("Heat transfer area", X["A_cond"], "m²")
            add("Smallest temperature difference", X["dT_min_cond"], "K")
    elif cid == "evaporator":
        add("Heat duty", Q["Q_evap"], "MW", "duty")
        add("Heat transfer area", X["A_hx"], "m²")
        add("Smallest temperature difference", X["dT_min_evap"], "K")
    elif cid == "compressor":
        add("Compressor power", P["W_compr"], "MW")
        add("Outlet pressure", cfg.p_compr_out, "bar")
        add("Efficiency", cfg.eta_compr, "-")
    elif cid == "condpump":
        add("Pump power", P["W_condpump"], "MW")
    elif cid == "circpump":
        add("Pump power", P["W_circpump"], "MW")
    elif cid == "orcpump":
        add("Pump power", P["W_condpump"], "MW")
    elif cid in ("bdpump", "brinepump"):
        add("Pump power" if r.plant != "single_flash" else "Power of both reinjection pumps", P["W_bdpump"], "MW")
    elif cid == "users":
        add("Heat above ambient delivered", np.asarray(X["m_enduse"]) * (np.asarray(X["h_prod"]) - X["h0"])
            * cfg.eta_enduse / 1e3, "MW", "heat")
        add("Direct-use efficiency", cfg.eta_enduse, "-")
    elif kind == "prod_well":
        wh = X["wellhead"]
        add("Flow per well", np.asarray(wh.m, float) / cfg.n_prod, "kg/s")
        add("Wellhead pressure (after the 35 bar cap)", wh.p, "bar")
        add("Wellhead temperature (before the cap)", wh.T, "°C")
    elif kind == "inj_well":
        add("Injection depth (pump head)", getattr(cfg, "injection_depth", None) or cfg.L_inj, "m")
    elif cid == "separator":
        st3 = _state(r, 3)
        add("Separation pressure", cfg.pressure_separator, "bar", "p")
        add("Steam to the turbine", st3.m, "kg/s")
    elif cid == "valve":
        add("Pressure after the valve", cfg.pressure_separator, "bar", "p out")
    elif cid == "stack" and "m_ncg" in X:
        add("Gas vented to the air", X["m_ncg"], "kg/s", "vent")
        add("Gas mass fraction in the steam", cfg.x_ncg, "-")
    return f


def cell_data(r, cfg, layout, label="", well_length=None):
    """Everything the page shows for one plant result (one cell of the field)."""
    n = len(r.years)
    streams = _roles(r.plant, _streams(r, cfg))
    comps = {}
    for c in layout["components"]:
        comps[c["id"]] = {"balance": _ledger_info(r, c.get("ledger")), "figures": _figures(r, cfg, c, n)}
    P = r.power
    aux = sum(np.asarray(v, float) for k, v in P.items() if k not in ("W_turb", "W_gen"))
    whole = _ledger_info(r, "whole plant")
    return {
        "label": label,
        "wellLength": _num(well_length) if well_length is not None else None,
        "summary": {"W_net": _series(r.W_net, n), "W_gen": _series(P["W_gen"], n), "W_turb": _series(P["W_turb"], n),
                    "W_aux": _series(aux, n), "Q_tower": _series(r.heat["Qcool_tow"], n),
                    "electric_residual": _series(np.asarray(P["W_gen"]) - aux - np.asarray(r.W_net), n),
                    "plant": whole},
        "streams": streams,
        "components": comps,
    }


def _radius(stream, share):
    """Pipe radius for the drawing: sized for a design velocity on the first year's
    volumetric flow (liquid 2.5 m/s, two-phase 15 m/s, vapour and gas 30 m/s), clipped."""
    m = (stream["m"][0] or 0.0) * share
    rho = (stream.get("rho") or [None])[0]
    x = (stream.get("x") or [None])[0]
    if stream["fluid"] != "ncg" and (rho is None or rho <= 0):
        return 0.3
    if stream["fluid"] == "ncg":
        rho, v = 1.0, 30.0
    else:
        v = 2.5 if (x is None or x <= 0.0) else (30.0 if x >= 1.0 else 15.0)
    d = math.sqrt(4 * (m / rho) / (math.pi * v)) if m > 0 else 0.2
    return float(min(max(0.55 * d, 0.16), 1.05))


def scene_data(fr, field, cfg, max_cells=6):
    """Page data for a field run: the plant layout and the results of the most
    productive cells (best first)."""
    if not fr.results:
        raise ValueError("no productive cell: nothing to draw")
    ranked = sorted(fr.results, key=lambda ij: -float(fr.W_net[ij][-1]))[:max_cells]
    layout = build_layout(fr.plant, cfg.n_prod, cfg.n_inj, getattr(cfg, "typeHX", 1) == 2,
                          getattr(cfg, "typeCOND", 1) == 2)
    cells = []
    for i, j in ranked:
        r, _ = fr.results[(i, j)]
        L = None if fr.well_length is None else float(fr.well_length[i, j])
        label = (f"x = {field.x[i]:.1f} km, y = {field.y[j]:.1f} km: "
                 f"{fr.W_net[i, j][-1]:.2f} MW in year {len(r.years)}")
        cells.append(cell_data(r, cfg, layout, label, L if L is not None and math.isfinite(L) else fr.depth))
    first = cells[0]["streams"]
    for p in layout["pipes"]:
        p["radius"] = _radius(first[p["stream"]], p["share"])
    return {
        "plant": fr.plant, "plantLabel": PLANT_LABELS.get(fr.plant, fr.plant),
        "title": f"{PLANT_LABELS.get(fr.plant, fr.plant)}: {field.name}, {fr.depth:.0f} m, K = {fr.K:.0e} m²",
        "subtitle": (f"{field.name} · production depth {fr.depth:.0f} m · K = {fr.K:.0e} m² · "
                     f"{len(fr.results)} productive cells, the best {len(cells)} shown"),
        "years": [int(y) for y in range(1, cfg.lifetime + 1)],
        "nProd": int(cfg.n_prod), "nInj": int(cfg.n_inj),
        "layout": layout, "cells": cells,
    }


def check_continuity(data):
    """Largest relative mass imbalance at the components of the drawing, |inflow -
    outflow| / inflow of the pipes, over cells and years; wells, the stack and the
    heat users are where fluid enters or leaves. Every drawn pipe carries a model
    stream, so this checks that the drawing conserves mass as the model does (the
    page data keep 7 significant digits)."""
    kinds = {c["id"]: c["kind"] for c in data["layout"]["components"]}
    worst = 0.0
    for cell in data["cells"]:
        n = len(data["years"])
        net = {cid: np.zeros(n) for cid in kinds}
        inflow = {cid: np.zeros(n) for cid in kinds}
        for p in data["layout"]["pipes"]:
            m = np.array([v if v is not None else np.nan for v in cell["streams"][p["stream"]]["m"]]) * p["share"]
            net[p["to"]] += m
            inflow[p["to"]] += m
            net[p["from"]] -= m
        for cid, v in net.items():
            if kinds[cid] in TERMINALS or not np.any(inflow[cid] > 0):
                continue
            worst = max(worst, float(np.nanmax(np.abs(v) / inflow[cid])))
    return worst


def write_plant_3d(path, data):
    """Write the self-contained page."""
    bundle = BUNDLE.read_text(encoding="utf-8")
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    title = data["title"].replace("&", "&amp;").replace("<", "&lt;")
    html = _TEMPLATE.replace("%%TITLE%%", title).replace("%%DATA%%", payload).replace("%%BUNDLE%%",
                                                                                      bundle.replace("</script", "<\\/script"))
    Path(path).write_text(html, encoding="utf-8")
    return Path(path)


def plant_3d(fr, field, cfg, path, max_cells=6):
    """Scene data of a field run, written as the 3D page; returns the path."""
    return write_plant_3d(path, scene_data(fr, field, cfg, max_cells))


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%%</title>
<style>
:root { --ink: #191919; --ink2: #666666; --line: #e6e6e6; --panel: #ffffff; --accent: #257de0; }
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; font: 13px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  color: var(--ink); background: #f4f5f2; overflow: hidden; }
#app { position: absolute; inset: 0; display: flex; }
#view { position: relative; flex: 1; min-width: 0; }
#view canvas { display: block; }
#labels { position: absolute; inset: 0; pointer-events: none; }
#panel { width: 380px; background: var(--panel); border-left: 1px solid var(--line); overflow-y: auto;
  padding: 12px 14px 24px; }
h1 { font-size: 15px; margin: 0 0 2px; font-weight: 600; }
h2 { font-size: 13px; margin: 14px 0 6px; font-weight: 600; }
.sub { color: var(--ink2); font-size: 12px; }
.row { display: flex; align-items: center; gap: 8px; margin: 6px 0; flex-wrap: wrap; }
.row label { color: var(--ink2); }
select, button { font: inherit; color: var(--ink); background: #fff; border: 1px solid #cfcfcf; border-radius: 4px;
  padding: 3px 8px; cursor: pointer; }
button:hover, select:hover { border-color: #999; }
button.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
input[type=range] { flex: 1; min-width: 120px; accent-color: var(--accent); }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
td, th { padding: 3px 4px; border-bottom: 1px solid var(--line); text-align: right; vertical-align: top; }
td:first-child, th:first-child { text-align: left; }
th { color: var(--ink2); font-weight: 500; }
tr.pick { cursor: pointer; }
tr.pick:hover { background: #f1f6fd; }
tr.sel { background: #e3eefc; }
.kpi { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 12px; margin: 8px 0; }
.kpi div { border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; }
.kpi b { display: block; font-size: 16px; font-weight: 600; }
.kpi span { color: var(--ink2); font-size: 11px; }
.note { color: var(--ink2); font-size: 12px; margin: 6px 0; }
.ok { color: #1f7a4d; }
.link { color: var(--accent); cursor: pointer; text-decoration: underline; }
#help { position: absolute; left: 12px; top: 10px; background: rgba(255,255,255,0.88); border: 1px solid var(--line);
  border-radius: 6px; padding: 6px 10px; color: var(--ink2); font-size: 12px; pointer-events: none; }
#legend { position: absolute; left: 12px; bottom: 12px; background: rgba(255,255,255,0.92); border: 1px solid var(--line);
  border-radius: 6px; padding: 8px 10px; font-size: 12px; min-width: 220px; }
#legend .bar { height: 10px; border-radius: 3px; margin: 4px 0 2px; }
#legend .ticks { display: flex; justify-content: space-between; color: var(--ink2); }
#legend .sw { display: inline-block; width: 12px; height: 12px; border-radius: 2px; margin-right: 5px; vertical-align: -2px; }
#legend .flowkey { color: var(--ink2); font-size: 11px; margin-top: 6px; max-width: 250px; }
#tip { position: absolute; pointer-events: none; background: rgba(25,25,25,0.92); color: #fff; padding: 6px 9px;
  border-radius: 5px; font-size: 12px; display: none; white-space: nowrap; z-index: 5; }
.lbl { background: rgba(255,255,255,0.9); border: 1px solid #d5d5d5; border-radius: 4px; padding: 1px 6px;
  font-size: 11px; color: var(--ink); white-space: nowrap; pointer-events: auto; cursor: pointer; }
.lbl small { color: var(--ink2); }
.badge { width: 20px; height: 20px; border-radius: 10px; background: #fff; border: 1.5px solid var(--ink);
  font-size: 11px; font-weight: 600; text-align: center; line-height: 17px; pointer-events: auto; cursor: pointer; }
.lbl, .badge { transition: opacity 0.15s; }
.hid { opacity: 0; pointer-events: none !important; }
.badge.sel, .lbl.sel { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(37,125,224,0.35); }
.spark { width: 100%; height: 86px; }
</style>
</head>
<body>
<div id="app">
  <div id="view">
    <div id="labels"></div>
    <div id="help">Drag to rotate · right-drag to pan · scroll to zoom · click a pipe or a machine · double-click to focus</div>
    <div id="legend"></div>
    <div id="tip"></div>
  </div>
  <div id="panel"></div>
</div>
<script>window.PLANT_DATA = %%DATA%%;</script>
<script>%%BUNDLE%%</script>
</body>
</html>
"""
