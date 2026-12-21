"""The inputs of one plant type as a form: the questions of the askinput_*.m scripts
with their preset values, units, allowed ranges and choices, and the parser that
turns the text typed in the input window back into an input dataclass.

No window code here, so the form can be tested and reused (``gui.py`` draws it).
"""

from __future__ import annotations

from dataclasses import dataclass, fields

from .inputs import PLANT_INPUTS, SUCCESS_RATE

PLANT_LABELS = {
    "dry_steam": "Dry steam, pure electricity",
    "top_spillation": "Dry steam with top spillation (direct use)",
    "single_flash": "Single flash",
    "binary": "Binary (ORC with isobutane)",
}

SITE, PLANT, ECON = "Site and wells", "Plant", "Economics"
TABS = (SITE, PLANT, ECON)

_SITE_FIELDS = ("T0", "p0", "lifetime", "L_prod", "n_prod", "d_prod", "n_inj", "d_inj", "L_inj", "Tinj",
                "Succrate", "fieldtype")
_ECON_FIELDS = ("CF", "eleprice", "heatprice", "CAPEXincentives", "OPEXincentives", "REVENUEincentives")
GROUP = {**{k: SITE for k in _SITE_FIELDS}, **{k: ECON for k in _ECON_FIELDS}}  # the rest: PLANT

HIDDEN = {"time_step_per_year"}  # only one time step per year is supported

CHOICES = {
    "Succrate": [(f"Sedimentary (success rate {SUCCESS_RATE['sedimentary']:.2f})", SUCCESS_RATE["sedimentary"]),
                 (f"Fractured (success rate {SUCCESS_RATE['fractured']:.2f})", SUCCESS_RATE["fractured"]),
                 (f"Basement (success rate {SUCCESS_RATE['basement']:.2f})", SUCCESS_RATE["basement"])],
    "fieldtype": [("Brownfield", 1), ("Greenfield", 2)],
    "typeHX": [("Shell and tube", 1), ("Plate", 2)],
    "typeCOND": [("Shell and tube", 1), ("Plate", 2)],
}

LABELS = {"Succrate": "geological formation", "fieldtype": "field type",
          "typeHX": "evaporator type", "typeCOND": "condenser type"}

BLANK_MEANS = {"pressure_compr_outlet": "blank = ambient pressure", "L_inj": "blank = half the production depth",
               "T_wellhead_max": "blank = no limit"}

# Hints shown right of the unit. A key (plant, name) is for one plant only. A hint
# replaces the note in brackets at the end of the askinput question, if any.
HINTS = {
    "kWt_to_kWe": "40 centrifugal fan, 80 axial fan",
    ("single_flash", "kWt_to_kWe"): "60 in single_flash.m; 40 centrifugal fan, 80 axial fan",
    "filter_velocity_heads": "thesis: 10",
    "v_filter_liquid": "about 3 m/s for liquid",
    "d_prod": "8 in = 0.2032 m",
    "d_inj": "8 in = 0.2032 m",
    "Tinj": "below the turbine outlet temperature",
    "xCO2": "CO2 + H2S + Hg = 1",
    "xH2S": "CO2 + H2S + Hg = 1",
    "xHg": "CO2 + H2S + Hg = 1",
    "CF": "usually 0.7 to 0.9",
    "CAPEXincentives": "e.g. 0.2 if any",
    "OPEXincentives": "e.g. 0.1 if any",
    "REVENUEincentives": "e.g. 0.3 if any",
    "v_filter_steam": "separators: 20 to 45 m/s",
    "U_hx": "500 to 1000",
    "U_cond": "375 to 750",
    "T_wellhead_max": "",
    "pressure_compr_outlet": "",
    ("dry_steam", "L_inj"): "",
    ("top_spillation", "L_inj"): "",
}

# units as shown in the window
UNIT_TEXT = {"degC": "°C", "W/m2K": "W/(m²·K)", "m2": "m²"}


def _split_note(prompt: str):
    """'question (note)' -> ('question', 'note'); notes in the middle stay."""
    prompt = prompt.strip()
    if prompt.endswith(")") and " (" in prompt:
        k = prompt.rindex(" (")
        return prompt[:k], prompt[k + 2:-1]
    return prompt, ""


def _hint(plant, name):
    if (plant, name) in HINTS:
        return HINTS[(plant, name)]
    return HINTS.get(name)


@dataclass
class FieldSpec:
    name: str
    label: str
    unit: str
    group: str
    default: object
    kind: str  # "int", "float" or "choice"
    lo: float | None = None
    hi: float | None = None
    choices: list | None = None  # [(label, value)]
    allow_blank: bool = False
    hint: str = ""

    @property
    def default_text(self) -> str:
        return format_value(self, self.default)


def format_value(spec: FieldSpec, value) -> str:
    if value is None:
        return ""
    if spec.kind == "choice":
        for label, v in spec.choices:
            if v == value:
                return label
        return str(value)
    if spec.kind == "int":
        return str(int(value))
    return f"{value:.6g}"


def form_spec(plant: str) -> list[FieldSpec]:
    """The fields the input window shows for one plant type, in askinput order."""
    cfg = PLANT_INPUTS[plant]()
    specs = []
    for f in fields(cfg):
        if f.name in HIDDEN:
            continue
        meta = f.metadata
        default = getattr(cfg, f.name)
        if f.name in CHOICES:
            kind = "choice"
        elif isinstance(default, int) and not isinstance(default, bool):
            kind = "int"
        else:
            kind = "float"
        allow_blank = "None" in str(f.type)
        label, note = _split_note(LABELS.get(f.name, meta.get("prompt", f.name)))
        hint = _hint(plant, f.name)
        hint_parts = []
        if allow_blank and f.name in BLANK_MEANS:
            hint_parts.append(BLANK_MEANS[f.name])
        if hint is None and note:
            hint_parts.append(note)
        elif hint:
            hint_parts.append(hint)
        lo, hi = meta.get("lo"), meta.get("hi")
        if kind != "choice" and lo is not None and hi is not None:
            hint_parts.append(f"range {lo:g} to {hi:g}")
        unit = meta.get("unit", "-")
        specs.append(FieldSpec(name=f.name, label=label[0].upper() + label[1:], unit=UNIT_TEXT.get(unit, unit),
                               group=GROUP.get(f.name, PLANT), default=default, kind=kind, lo=lo, hi=hi,
                               choices=CHOICES.get(f.name), allow_blank=allow_blank, hint="; ".join(hint_parts)))
    return specs


def preset_texts(plant: str) -> dict:
    """{field name: preset text} for the input window."""
    return {s.name: s.default_text for s in form_spec(plant)}


def parse_inputs(plant: str, texts: dict):
    """Turn the typed texts into the plant's input dataclass.

    Returns (cfg, errors). cfg is None when errors (a dict {field name: message}) is
    not empty. Commas are accepted as decimal separators.
    """
    values, errors = {}, {}
    for s in form_spec(plant):
        raw = str(texts.get(s.name, s.default_text)).strip()
        if s.kind == "choice":
            match = [v for label, v in s.choices if label == raw]
            if match:
                values[s.name] = match[0]
                continue
        if raw == "":
            if s.allow_blank:
                values[s.name] = None
            else:
                errors[s.name] = "a value is needed"
            continue
        try:
            num = float(raw.replace(",", "."))
        except ValueError:
            errors[s.name] = "not a number"
            continue
        if s.kind == "choice":
            allowed = [v for _, v in s.choices]
            if num not in allowed:
                errors[s.name] = "choose one of the listed options"
                continue
            values[s.name] = type(allowed[0])(num)
            continue
        if s.kind == "int":
            if num != int(num):
                errors[s.name] = "must be a whole number"
                continue
            num = int(num)
        if s.lo is not None and num < s.lo:
            errors[s.name] = f"must be at least {s.lo:g}"
            continue
        if s.hi is not None and num > s.hi:
            errors[s.name] = f"must be at most {s.hi:g}"
            continue
        values[s.name] = num

    if all(k in values for k in ("xCO2", "xH2S", "xHg")):
        total = values["xCO2"] + values["xH2S"] + values["xHg"]
        if abs(total - 1.0) > 1e-6:
            for k in ("xCO2", "xH2S", "xHg"):
                errors[k] = f"CO2 + H2S + Hg must be 1 (now {total:.4g})"
    if errors:
        return None, errors
    return PLANT_INPUTS[plant](**values), {}
