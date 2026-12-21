"""Input window: the askinput_*.m questions as a form.

Pick one plant type. The *Field* tab builds the subsurface field (the synthetic
example or your own 3D temperature .mat) and opens a 3D view of it, cut
horizontally and vertically with sliders, where you choose the production depth.
The other tabs show only the inputs the plant needs, filled with the preset
values. Press Run: the field is computed in the background, and the summary,
maps and plots of the chosen plant are written to the output folder and shown in
a results window.

    python -m geothermal_potential          (opens this window)
    geothermal-potential-gui                (same, after pip install)
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import traceback
from pathlib import Path

from .form import PLANT_LABELS, TABS, form_spec, parse_inputs, preset_texts

PAD = 6
ERROR_FG = "#c62f30"
HINT_FG = "#666666"
FIELD_TAB = "Field"
VAR_KEYS = {"Temperature": "T", "Pressure": "p", "Density": "rho"}
ORDERS = ("first level at the top", "first level at the bottom")


def _open_path(path):
    path = str(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606 (Windows only)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def _open_page(path):
    """Open an HTML page in the default web browser."""
    import webbrowser
    webbrowser.open(Path(path).resolve().as_uri())


def _number(text):
    return float(str(text).strip().replace(",", "."))


def make_field(spec):
    """Build the field described by InputWindow.field_spec()."""
    from .field import load_mat_field, synthetic_field
    if spec[0] == "synthetic":
        return synthetic_field()
    _, T_file, mask_file, dx, dy, dz, top, bottom_first = spec
    return load_mat_field(T_file, mask_file or None, dx=dx, dy=dy, dz=dz, top_elevation=top,
                          bottom_first=bottom_first)


class InputWindow:
    def __init__(self, root, out_dir=None):
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        self.root = root
        root.title("Geothermal potential: inputs")
        root.minsize(760, 560)
        self.plant = tk.StringVar(value="dry_steam")
        self.vars, self.labels, self.tab_of = {}, {}, {}
        self.presets = preset_texts(self.plant.get())
        self.queue = queue.Queue()
        self.running = self.loading = self.polling = False
        self.field = self.field_key = self.viewer = None

        # plant type
        top = ttk.LabelFrame(root, text="Type of plant to simulate")
        top.pack(fill="x", padx=PAD, pady=(PAD, 0))
        for k, (key, label) in enumerate(PLANT_LABELS.items()):
            ttk.Radiobutton(top, text=label, value=key, variable=self.plant,
                            command=self._plant_changed).grid(row=k // 2, column=k % 2, sticky="w", padx=PAD, pady=2)

        # tabs: the field first, then the askinput groups
        self.book = ttk.Notebook(root)
        self.book.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        self.tab_outer, self.canvas_of, self.tab_frames = {}, {}, {}
        self._field_tab(self._scroll_tab(FIELD_TAB), out_dir)
        for name in TABS:
            self.tab_frames[name] = self._scroll_tab(name)
        self._build_fields()
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            root.bind_all(seq, self._wheel)

        # buttons and progress
        bottom = ttk.Frame(root)
        bottom.pack(fill="x", padx=PAD, pady=(0, PAD))
        ttk.Button(bottom, text="Reset to preset values", command=self._reset).pack(side="left")
        ttk.Button(bottom, text="Close", command=root.destroy).pack(side="right")
        ttk.Button(bottom, text="Open output folder", command=self._open_out).pack(side="right", padx=PAD)
        self.run_button = ttk.Button(bottom, text="Run", command=self._run)
        self.run_button.pack(side="right")
        status = ttk.Frame(root)
        status.pack(fill="x", padx=PAD, pady=(0, PAD))
        self.progress = ttk.Progressbar(status, mode="determinate", length=220)
        self.progress.pack(side="right")
        self.status = ttk.Label(status, text="Choose the plant, build the field and pick the depth, check the "
                                             "inputs, then press Run.")
        self.status.pack(side="left")
        self._fit_window()

    def _fit_window(self):
        """Open wide enough for the widest tab, within the screen."""
        root = self.root
        root.update_idletasks()
        need = max(f.winfo_reqwidth() for f in self.tab_frames.values()) + 40
        width = min(max(need, 860), root.winfo_screenwidth() - 80)
        height = min(int(root.winfo_screenheight() * 0.85), 820)
        root.geometry(f"{width}x{height}")

    # --- layout helpers ---------------------------------------------------------
    def _scroll_tab(self, name):
        tk, ttk = self.tk, self.ttk
        outer = ttk.Frame(self.book)
        self.book.add(outer, text=name)
        canvas = tk.Canvas(outer, highlightthickness=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.tab_outer[name] = outer
        self.canvas_of[str(outer)] = canvas
        return inner

    def _wheel(self, event):
        try:
            if event.widget.winfo_toplevel() is not self.root:
                return  # the 3D view and the results have their own scrolling
        except (AttributeError, KeyError):
            return
        canvas = self.canvas_of.get(self.book.select())
        if canvas is None:
            return
        if getattr(event, "num", None) in (4, 5):
            step = -1 if event.num == 4 else 1
        else:
            step = -1 if event.delta > 0 else 1
        canvas.yview_scroll(step, "units")

    def _build_fields(self):
        tk, ttk = self.tk, self.ttk
        for frame in self.tab_frames.values():
            for w in frame.winfo_children():
                w.destroy()
        old = {k: v.get() for k, v in self.vars.items()}
        old_presets = self.presets
        self.presets = preset_texts(self.plant.get())
        self.vars, self.labels, self.tab_of = {}, {}, {}
        rows = {name: 0 for name in TABS}
        for s in form_spec(self.plant.get()):
            frame = self.tab_frames[s.group]
            r = rows[s.group]
            rows[s.group] += 1
            # keep what the user typed in a field the new plant also has
            text = old[s.name] if s.name in old and old[s.name] != old_presets.get(s.name) else self.presets[s.name]
            var = tk.StringVar(value=text)
            lab = ttk.Label(frame, text=s.label)
            lab.grid(row=r, column=0, sticky="w", padx=PAD, pady=3)
            if s.kind == "choice":  # the list spans the entry, unit and hint columns
                w = ttk.Combobox(frame, textvariable=var, values=[c[0] for c in s.choices], state="readonly", width=32)
                w.grid(row=r, column=1, columnspan=3, sticky="w", padx=PAD)
            else:
                w = ttk.Entry(frame, textvariable=var, width=12)
                w.grid(row=r, column=1, sticky="w", padx=PAD)
                ttk.Label(frame, text="" if s.unit == "-" else s.unit).grid(row=r, column=2, sticky="w")
                if s.hint:
                    ttk.Label(frame, text=s.hint, foreground=HINT_FG, wraplength="7c",
                              justify="left").grid(row=r, column=3, sticky="w", padx=(2 * PAD, PAD))
            self.vars[s.name], self.labels[s.name], self.tab_of[s.name] = var, lab, s.group
        self.vars["L_prod"].trace_add("write", lambda *a: self._show_depth())
        self._show_depth()

    def _field_tab(self, f, out_dir):
        tk, ttk = self.tk, self.ttk
        bold = ("TkDefaultFont", 10, "bold")
        indent = (3 * PAD, PAD)

        def browse_row(row, label, var, kind="file"):
            ttk.Label(f, text=label).grid(row=row, column=0, sticky="w", padx=indent, pady=2)
            e = ttk.Entry(f, textvariable=var, width=56)
            e.grid(row=row, column=1, columnspan=2, sticky="w")
            command = (lambda: self._pick_file(var)) if kind == "file" else self._pick_dir
            b = ttk.Button(f, text="Browse...", command=command)
            b.grid(row=row, column=3, sticky="w", padx=PAD)
            return [e, b]

        def hint(row, text):
            ttk.Label(f, text=text, foreground=HINT_FG, wraplength="18c", justify="left").grid(
                row=row, column=0, columnspan=4, sticky="w", padx=indent, pady=(0, 2))

        ttk.Label(f, text="Reservoir data", font=bold).grid(row=0, column=0, columnspan=4, sticky="w",
                                                             padx=PAD, pady=(PAD, 2))
        self.source = tk.StringVar(value="synthetic")
        radio = dict(variable=self.source, command=self._source_changed)
        ttk.Radiobutton(f, text="Synthetic example field (public): 15 x 15 km, 0 to 4 km deep", value="synthetic",
                        **radio).grid(row=1, column=0, columnspan=4, sticky="w", padx=PAD)
        ttk.Radiobutton(f, text="My 3D temperature field (.mat, as T3D_ascending.mat of the thesis)", value="mat3d",
                        **radio).grid(row=2, column=0, columnspan=4, sticky="w", padx=PAD, pady=(PAD, 0))
        self.T3d, self.mask3d = tk.StringVar(), tk.StringVar()
        self.w3d = browse_row(3, "Temperature T(x, y, z) [°C]", self.T3d)
        self.w3d += browse_row(4, "Reservoir mask (optional)", self.mask3d)
        self.grid3d = {k: tk.StringVar(value=v) for k, v in (("dx", "1"), ("dy", "1"), ("dz", "100"),
                                                              ("top", "1500"))}
        g = ttk.Frame(f)
        g.grid(row=5, column=0, columnspan=4, sticky="w", padx=indent, pady=2)
        for c, (key, label, unit) in enumerate((("dx", "Cell size x", "km"), ("dy", "y", "km"),
                                                 ("dz", "level spacing", "m"), ("top", "first level at", "m"))):
            ttk.Label(g, text=label).grid(row=0, column=3 * c, sticky="w", padx=(0 if c == 0 else 2 * PAD, 3))
            e = ttk.Entry(g, textvariable=self.grid3d[key], width=7)
            e.grid(row=0, column=3 * c + 1)
            ttk.Label(g, text=unit).grid(row=0, column=3 * c + 2, sticky="w", padx=(3, 0))
            self.w3d.append(e)
        self.order3d = tk.StringVar(value=ORDERS[0])
        ttk.Label(f, text="Order of the levels in the file").grid(row=6, column=0, sticky="w", padx=indent, pady=2)
        cb = ttk.Combobox(f, textvariable=self.order3d, values=ORDERS, state="readonly", width=26)
        cb.grid(row=6, column=1, sticky="w")
        self.w3d.append(cb)
        hint(7, "Thesis grid: 1 km x 1 km x 100 m, first level at +1500 m above the reference level; depths are "
                "measured from the reference level. Pressure and density come from the hydrostatic liquid column "
                "from 1 bar at the first level (P_T_matrix_gen_at_given_z.m). Cells outside the mask are not "
                "produced.")
        ttk.Radiobutton(f, text="My reservoir slices at one depth (.mat: pressure, temperature, density)",
                        value="mat", **radio).grid(row=8, column=0, columnspan=4, sticky="w", padx=PAD,
                                                    pady=(PAD, 0))
        self.mat_vars, self.mat_widgets = [], []
        for k, label in enumerate(("Pressure [bar]", "Temperature [°C]", "Density [kg/m³] (optional)")):
            v = tk.StringVar()
            self.mat_widgets += browse_row(9 + k, label, v)
            self.mat_vars.append(v)
        hint(12, "Slices at the production depth, 1 km cells; without density the saturated-liquid density is "
                 "used. A slice has no 3D view.")

        ttk.Separator(f).grid(row=13, column=0, columnspan=4, sticky="we", pady=PAD)
        bar = ttk.Frame(f)
        bar.grid(row=14, column=0, columnspan=4, sticky="w", padx=PAD)
        self.field_button = ttk.Button(bar, text="Build the field and view it in 3D", command=self._view_field)
        self.field_button.pack(side="left")
        self.field_info = ttk.Label(bar, text="", foreground=HINT_FG)
        self.field_info.pack(side="left", padx=PAD)
        self.depth_info = ttk.Label(f, text="")
        self.depth_info.grid(row=15, column=0, columnspan=4, sticky="w", padx=PAD, pady=(PAD, 0))
        hint(16, "In the 3D view move the horizontal cut to the depth you want and press 'Use this depth'; or type "
                 "the depth of the production well in Site and wells.")

        ttk.Separator(f).grid(row=17, column=0, columnspan=4, sticky="we", pady=PAD)
        self.K = tk.StringVar(value="1e-14")
        ttk.Label(f, text="Reservoir permeability K").grid(row=18, column=0, sticky="w", padx=PAD, pady=2)
        ke = ttk.Frame(f)
        ke.grid(row=18, column=1, columnspan=3, sticky="w")
        ttk.Entry(ke, textvariable=self.K, width=14).pack(side="left")
        ttk.Label(ke, text="m²   (thesis cases: 1e-14 and 1e-15)", foreground=HINT_FG).pack(side="left", padx=PAD)
        self.out = tk.StringVar(value=str(Path(out_dir) if out_dir else Path.cwd() / "geothermal_output"))
        ttk.Label(f, text="Output folder").grid(row=19, column=0, sticky="w", padx=PAD, pady=2)
        e = ttk.Entry(f, textvariable=self.out, width=56)
        e.grid(row=19, column=1, columnspan=2, sticky="w")
        ttk.Button(f, text="Browse...", command=self._pick_dir).grid(row=19, column=3, sticky="w", padx=PAD)
        self.animate = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Save an animation of the field net power over the plant life (GIF)",
                        variable=self.animate).grid(row=20, column=0, columnspan=4, sticky="w", padx=PAD, pady=2)
        self.from_ground = tk.BooleanVar(value=True)
        self.ground_check = ttk.Checkbutton(
            f, text="Start each production well at the local ground surface (3D fields with topography)",
            variable=self.from_ground)
        self.ground_check.grid(row=21, column=0, columnspan=4, sticky="w", padx=PAD, pady=2)
        hint(22, "On: the well is the production depth plus the ground elevation long, and the wellhead pressure "
                 "and the drilling cost follow. Off: every well is as long as the production depth, measured from "
                 "the reference level, as in the thesis. No effect on a flat field such as the synthetic one.")
        self._source_changed()

    # --- events -----------------------------------------------------------------
    def _plant_changed(self):
        self._build_fields()
        self.status.configure(text=f"{PLANT_LABELS[self.plant.get()]}: presets loaded.", foreground="")

    def _source_changed(self):
        src = self.source.get()
        for w in self.w3d:
            w.configure(state=("readonly" if w.winfo_class() == "TCombobox" else "normal") if src == "mat3d"
                        else "disabled")
        for w in self.mat_widgets:
            w.configure(state="normal" if src == "mat" else "disabled")
        self.field_button.configure(state="disabled" if src == "mat" else "normal")
        self.field_info.configure(text="" if src != "mat" else "no 3D view for a slice at one depth")

    def _show_depth(self):
        text = self.vars["L_prod"].get().strip() if "L_prod" in self.vars else ""
        self.depth_info.configure(text=f"Production depth: {text or '?'} m below the reference level (the "
                                       f"reservoir level used)")

    def set_depth(self, depth):
        """Called by the 3D view: the chosen level becomes the production depth."""
        self.vars["L_prod"].set(f"{depth:.0f}")
        self.labels["L_prod"].configure(foreground="")
        self.status.configure(text=f"Production depth set to {depth:.0f} m from the 3D view.", foreground="")

    def _pick_file(self, var):
        from tkinter import filedialog
        path = filedialog.askopenfilename(filetypes=[("MATLAB data", "*.mat"), ("All files", "*.*")])
        if path:
            var.set(path)

    def _pick_dir(self):
        from tkinter import filedialog
        path = filedialog.askdirectory(initialdir=self.out.get() if Path(self.out.get()).exists() else None)
        if path:
            self.out.set(path)

    def _reset(self):
        for name, var in self.vars.items():
            var.set(self.presets[name])
        self._clear_errors()
        self.status.configure(text="Preset values restored.", foreground="")

    def _open_out(self):
        path = Path(self.out.get())
        path.mkdir(parents=True, exist_ok=True)
        _open_path(path)

    def _clear_errors(self):
        for lab in self.labels.values():
            lab.configure(foreground="")

    # --- field ------------------------------------------------------------------
    def field_spec(self):
        """(spec, errors): what describes the field in the Field tab."""
        if self.source.get() == "synthetic":
            return ("synthetic",), {}
        if self.source.get() == "mat":
            return None, {}
        errors = {}
        if not self.T3d.get().strip():
            errors["T3d"] = "choose the 3D temperature .mat file"
        nums = {}
        for key, label in (("dx", "cell size x"), ("dy", "cell size y"), ("dz", "level spacing"),
                           ("top", "elevation of the first level")):
            try:
                nums[key] = _number(self.grid3d[key].get())
                if key != "top" and not nums[key] > 0:
                    raise ValueError
            except ValueError:
                errors[key] = f"{label}: a positive number is needed" if key != "top" else f"{label}: a number"
        if errors:
            return None, errors
        return ("mat3d", self.T3d.get().strip(), self.mask3d.get().strip(), nums["dx"], nums["dy"], nums["dz"],
                nums["top"], self.order3d.get() == ORDERS[1]), {}

    def _view_field(self):
        from tkinter import messagebox
        spec, errors = self.field_spec()
        if errors:
            messagebox.showerror("Check the field data", "\n".join(errors.values()), parent=self.root)
            return
        if self.field is not None and self.field_key == spec:
            self._open_viewer()
            return
        if self.loading:
            return
        if self.running:  # the run builds and uses the field properties in its own thread
            self.field_info.configure(text="A run is in progress: view the field when it has finished.")
            return
        self.loading = True
        self.field_button.configure(state="disabled")
        self.field_info.configure(text="Building the field (pressure and density by hydrostatic integration)...")
        threading.Thread(target=self._field_worker, args=(spec,), daemon=True).start()
        self._start_polling()

    def _field_worker(self, spec):
        try:
            self.queue.put(("field", make_field(spec), spec, True))
        except Exception as exc:  # shown to the user in a dialog
            self.queue.put(("field_error", exc, traceback.format_exc()))

    def _field_built(self, field, spec, view):
        self.field, self.field_key = field, spec
        nx, ny, nz = field.shape
        self.field_info.configure(text=f"{field.name}: {nx} x {ny} cells, {nz} levels from {field.z[0]:.0f} to "
                                       f"{field.z[-1]:.0f} m")
        if view:
            self._open_viewer()

    def _open_viewer(self):
        if self.viewer is not None and self.viewer.win.winfo_exists() and self.viewer.field is self.field:
            self.viewer.win.lift()
            return
        if self.viewer is not None and self.viewer.win.winfo_exists():
            self.viewer.close()
        try:
            self.viewer = FieldViewer(self, self.field)
        except ImportError as exc:  # matplotlib's Tk canvas needs Pillow's ImageTk
            from tkinter import messagebox
            self.viewer = None
            messagebox.showerror("3D view", f"The 3D view needs matplotlib's Tk support ({exc}).\n"
                                 "Install it with: pip install --upgrade pillow matplotlib", parent=self.root)

    # --- run --------------------------------------------------------------------
    def collect(self):
        """Inputs from the window: (plant, cfg, K, errors)."""
        plant = self.plant.get()
        cfg, errors = parse_inputs(plant, {k: v.get() for k, v in self.vars.items()})
        try:
            K = _number(self.K.get())
            if not K > 0:
                raise ValueError
        except ValueError:
            errors["K"] = "permeability must be a positive number"
            K = None
        if self.source.get() == "mat" and not (self.mat_vars[0].get() and self.mat_vars[1].get()):
            errors["mat"] = "choose the pressure and the temperature .mat files"
        _, field_errors = self.field_spec()
        errors.update(field_errors)
        return plant, cfg, K, errors

    def _run(self):
        from tkinter import messagebox
        if self.running or self.loading:
            return
        self._clear_errors()
        plant, cfg, K, errors = self.collect()
        if errors:
            first = None
            lines = []
            for name, msg in errors.items():
                if name in self.labels:
                    self.labels[name].configure(foreground=ERROR_FG)
                    first = first or name
                    if name in ("xH2S", "xHg") and "xCO2" in errors:
                        continue  # one line for the NCG composition
                    lines.append(f"{self.labels[name].cget('text')}: {msg}")
                else:
                    lines.append(msg)
            self.status.configure(text="Check the inputs marked in red.", foreground=ERROR_FG)
            self.book.select(self.tab_outer[self.tab_of[first]] if first else self.tab_outer[FIELD_TAB])
            messagebox.showerror("Check the inputs", "\n".join(lines), parent=self.root)
            return
        self.running = True
        self.run_button.configure(state="disabled")
        self.progress.configure(value=0, maximum=1)
        self.status.configure(text=f"Running {PLANT_LABELS[plant].lower()}...", foreground="")
        spec, _ = self.field_spec()
        args = dict(plant=plant, cfg=cfg, K=K, out_dir=self.out.get(), mat_files=[v.get() for v in self.mat_vars],
                    animate=self.animate.get(), wells_from_ground=self.from_ground.get())
        threading.Thread(target=self._worker, args=(spec,), kwargs=args, daemon=True).start()
        self._start_polling()

    def _worker(self, spec, **args):
        from .runner import run_case
        try:
            if spec is None:  # slices at one depth
                field, source = None, "mat"
            else:
                field, source = self.field, "field"
                if field is None or self.field_key != spec:
                    self.queue.put(("status", "Building the field..."))
                    field = make_field(spec)
                    self.queue.put(("field", field, spec, False))
            res = run_case(progress=lambda done, total: self.queue.put(("progress", done, total)), source=source,
                           field=field, **args)
            self.queue.put(("done", res))
        except Exception as exc:  # shown to the user in a dialog
            self.queue.put(("error", exc, traceback.format_exc()))

    def _start_polling(self):
        if not self.polling:
            self.polling = True
            self.root.after(100, self._poll)

    def _poll(self):
        from tkinter import messagebox
        try:
            while True:
                item = self.queue.get_nowait()
                kind = item[0]
                if kind == "progress":
                    _, done, total = item
                    self.progress.configure(value=done, maximum=total)
                    self.status.configure(text=f"Computing the field: row {done} of {total}"
                                               + (" (then plots)" if done == total else ""))
                elif kind == "status":
                    self.status.configure(text=item[1], foreground="")
                elif kind == "field":
                    self.loading = False
                    self.field_button.configure(state="normal")
                    self._field_built(*item[1:])
                elif kind == "field_error":
                    self.loading = False
                    self.field_button.configure(state="normal")
                    self.field_info.configure(text="The field could not be built.")
                    messagebox.showerror("Field", f"{item[1]}\n\n{item[2][-1200:]}", parent=self.root)
                elif kind == "done":
                    self._finish()
                    res = item[1]
                    self.status.configure(text=f"Done. Outputs in {res.out_dir}")
                    ResultsWindow(self.root, res)
                else:
                    self._finish()
                    self.status.configure(text="The run stopped with an error.", foreground=ERROR_FG)
                    messagebox.showerror("Run failed", f"{item[1]}\n\n{item[2][-1500:]}", parent=self.root)
        except queue.Empty:
            pass
        if self.running or self.loading:
            self.root.after(100, self._poll)
        else:
            self.polling = False

    def _finish(self):
        self.running = False
        self.run_button.configure(state="normal")


class FieldViewer:
    """The field in 3D with a horizontal and two vertical cuts moved by sliders; the
    horizontal cut is the candidate production depth."""

    def __init__(self, parent, field):
        import tkinter as tk
        from tkinter import ttk

        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        from matplotlib.figure import Figure

        from . import field3d

        self.parent, self.field, self.f3d = parent, field, field3d
        self.win = win = tk.Toplevel(parent.root)
        win.title(f"Field in 3D: {field.name}")
        win.protocol("WM_DELETE_WINDOW", self.close)
        nx, ny, nz = field.shape
        try:
            depth = _number(parent.vars["L_prod"].get())
        except (KeyError, ValueError):
            depth = None
        i, j, k = field3d.cuts(field, depth)
        self.idx = {"k": k, "i": i, "j": j}
        self.var = tk.StringVar(value="Temperature")
        self.section = tk.StringVar(value="x")
        self.ax3 = self._pending = self._playing = self._gif = None

        ctl = ttk.Frame(win)
        ctl.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Label(ctl, text="Show").grid(row=0, column=0, sticky="w")
        cb = ttk.Combobox(ctl, textvariable=self.var, values=list(VAR_KEYS), state="readonly", width=14)
        cb.grid(row=0, column=1, sticky="w", padx=PAD)
        cb.bind("<<ComboboxSelected>>", lambda e: self._schedule())
        sec = ttk.Frame(ctl)
        sec.grid(row=0, column=2, columnspan=2, sticky="w", padx=(4 * PAD, 0))
        ttk.Label(sec, text="Vertical section").pack(side="left")
        for value, label in (("x", "along x"), ("y", "along y")):
            ttk.Radiobutton(sec, text=label, value=value, variable=self.section,
                            command=self._schedule).pack(side="left", padx=PAD)
        self.value_labels, self.scales = {}, {}
        for row, (key, label, n, fmt) in enumerate((
                ("k", "Horizontal cut: depth", nz, lambda v: f"{field.z[v]:.0f} m"),
                ("i", "Vertical cut: x", nx, lambda v: f"{field.x[v]:.1f} km"),
                ("j", "Vertical cut: y", ny, lambda v: f"{field.y[v]:.1f} km")), start=1):
            ttk.Label(ctl, text=label).grid(row=row, column=0, sticky="w", pady=1)
            sc = ttk.Scale(ctl, from_=0, to=max(n - 1, 1), orient="horizontal", length=460,
                           command=lambda v, key=key: self._moved(key, v))
            sc.set(self.idx[key])
            sc.grid(row=row, column=1, columnspan=2, sticky="w", padx=PAD)
            lab = ttk.Label(ctl, text=fmt(self.idx[key]), width=10)
            lab.grid(row=row, column=3, sticky="w")
            self.value_labels[key], self.scales[key] = (lab, fmt), sc
        ttk.Label(ctl, text="Drag the block to rotate it.", foreground=HINT_FG).grid(row=1, column=4, sticky="w",
                                                                                   padx=2 * PAD)

        buttons = ttk.Frame(win)
        buttons.pack(side="bottom", fill="x", padx=PAD, pady=PAD)
        self.play_button = ttk.Button(buttons, text="Play depth sweep", command=self._play)
        self.play_button.pack(side="left")
        self.gif_button = ttk.Button(buttons, text="Save the sweep as GIF", command=self._save_gif)
        self.gif_button.pack(side="left", padx=PAD)
        ttk.Button(buttons, text="Close", command=self.close).pack(side="right")
        self.use_button = ttk.Button(buttons, text="Use this depth for the production well", command=self._use)
        self.use_button.pack(side="right", padx=PAD)
        self.info = ttk.Label(win, text="", wraplength=1000, justify="left")
        self.info.pack(side="bottom", fill="x", padx=PAD)

        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        width_in = min(13.0, (sw - 80) / 96)
        height_in = min(6.4, (sh - 330) / 96)
        self.fig = Figure(figsize=(width_in, height_in), dpi=96)
        self.canvas = FigureCanvasTkAgg(self.fig, master=win)
        toolbar = NavigationToolbar2Tk(self.canvas, win, pack_toolbar=False)
        toolbar.update()
        toolbar.pack(side="bottom", fill="x")
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self._draw()

    # --- drawing ---------------------------------------------------------------
    def _moved(self, key, value):
        v = int(round(float(value)))
        if v == self.idx[key]:
            return
        self.idx[key] = v
        lab, fmt = self.value_labels[key]
        lab.configure(text=fmt(v))
        self._schedule()

    def _schedule(self):
        if self._pending is not None:
            self.win.after_cancel(self._pending)
        self._pending = self.win.after(120, self._draw)

    def params(self):
        f = self.field
        view = (self.ax3.elev, self.ax3.azim) if self.ax3 is not None else None
        return dict(var=VAR_KEYS[self.var.get()], x_cut=f.x[self.idx["i"]], y_cut=f.y[self.idx["j"]],
                    section=self.section.get(), view=view)

    def _draw(self):
        self._pending = None
        if not self.win.winfo_exists():
            return
        p = self.params()
        depth = self.field.z[self.idx["k"]]
        self.ax3 = self.f3d.draw_field_3d(self.fig, self.field, depth=depth, **p)
        self.canvas.draw_idle()
        if self._gif is None:
            self.info.configure(text=self.f3d.depth_summary(self.field, depth, p["var"]))

    # --- buttons ---------------------------------------------------------------
    def _use(self):
        depth = float(self.field.z[self.idx["k"]])
        if depth <= 0:
            self.info.configure(text="Choose a level below the reference level (depth above 0 m).")
            return
        self.parent.set_depth(depth)
        self.info.configure(text=f"Production depth set to {depth:.0f} m. Close this window and press Run, or "
                                 f"keep looking.")

    def _set_level(self, k):
        self.idx["k"] = k
        self.scales["k"].set(k)
        lab, fmt = self.value_labels["k"]
        lab.configure(text=fmt(k))

    def _play(self):
        if self._playing is not None:
            self._stop_play()
            return
        self._levels = self.f3d.sweep_levels(self.field)
        start = next((n for n, k in enumerate(self._levels) if k > self.idx["k"]), 0)
        self._playing = start
        self.play_button.configure(text="Stop")
        self.win.after(10, self._play_step)

    def _play_step(self):
        if self._playing is None or not self.win.winfo_exists():
            return
        self._set_level(self._levels[self._playing])
        self._draw()
        self._playing += 1
        if self._playing >= len(self._levels):
            self._stop_play()
            return
        self.win.after(300, self._play_step)

    def _stop_play(self):
        self._playing = None
        if self.win.winfo_exists():
            self.play_button.configure(text="Play depth sweep")

    def _save_gif(self):
        if self._gif is not None:
            return
        self._stop_play()
        out = Path(self.parent.out.get())
        out.mkdir(parents=True, exist_ok=True)
        p = self.params()
        safe = "".join(c if c.isalnum() else "_" for c in self.field.name).strip("_")
        path = out / f"{safe}_{p['var']}_depth_sweep.gif"
        self._gif = (path, self.f3d.sweep_levels(self.field), [], p)
        for b in (self.gif_button, self.play_button):
            b.configure(state="disabled")
        self.win.after(10, self._gif_step)

    def _gif_step(self):
        if not self.win.winfo_exists():
            return
        path, levels, frames, p = self._gif
        frames.append(self.f3d.render_frame(self.field, levels[len(frames)], **p))
        self.info.configure(text=f"Saving the animation: frame {len(frames)} of {len(levels)}...")
        if len(frames) < len(levels):
            self.win.after(1, self._gif_step)
            return
        self.f3d.save_gif(frames, path)
        self._gif = None
        for b in (self.gif_button, self.play_button):
            b.configure(state="normal")
        self.info.configure(text=f"Animation saved: {path}")
        self.saved = path

    def close(self):
        self._playing = None
        if self._pending is not None:
            self.win.after_cancel(self._pending)
        self.win.destroy()


def _photo(path, max_w, max_h, master, frame=None):
    """A Tk image of a PNG or of one GIF frame, shrunk to fit max_w x max_h.

    Pillow (installed with matplotlib) reads the file and composes the GIF frame;
    Tk gets it as PNG data, so Pillow's ImageTk module is not needed."""
    import base64
    import io
    import tkinter as tk
    try:
        from PIL import Image
    except ImportError:  # Tk alone reads PNG, and shrinks only by whole factors
        import math
        if frame is not None:
            raise
        ph = tk.PhotoImage(master=master, file=str(path), format="png")
        k = math.ceil(max(ph.width() / max_w, ph.height() / max_h, 1))
        return ph.subsample(k) if k > 1 else ph
    img = Image.open(path)
    if frame is not None:
        img.seek(frame)
    img = img.convert("RGB")
    scale = min(1.0, max_w / img.width, max_h / img.height)
    if scale < 1:
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return tk.PhotoImage(master=master, data=base64.b64encode(buf.getvalue()), format="png")


def _gif_frames(path):
    """(number of frames, ms per frame) of a GIF."""
    from PIL import Image
    img = Image.open(path)
    return getattr(img, "n_frames", 1), int(img.info.get("duration", 250))


class ResultsWindow:
    """The outputs of a finished run, one tab each: summary, maps, energy balance,
    T-s or T-Q diagram, and the field animation playing."""

    TAB_NAMES = (("_field_3d.png", "Field 3D"), ("_maps.png", "Field maps"), ("_energy_best_cell.png", "Energy balance"),
                 ("_Ts_best_cell.png", "T-s diagram"), ("_TQ_best_cell.png", "T-Q diagram"))

    def __init__(self, root, res):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.win = win = tk.Toplevel(root)
        self.MAX_W = min(1500, win.winfo_screenwidth() - 120)
        self.MAX_H = min(820, win.winfo_screenheight() - 220)
        fr = res.field_result
        win.title(f"Results: {PLANT_LABELS.get(fr.plant, fr.plant)}, {fr.depth / 1000:g} km")
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Button(bar, text="Open output folder", command=lambda: _open_path(res.out_dir)).pack(side="left")
        page = next((p for p in res.files if str(p).endswith("_plant_3d.html")), None)
        if page is not None:
            ttk.Button(bar, text="Open the 3D plant (web browser)", command=lambda: _open_page(page)).pack(
                side="left", padx=(PAD, 0))
            ttk.Label(bar, text="navigate the plant and read the fluid state at every point",
                      foreground=HINT_FG).pack(side="left", padx=(PAD, 0))
        ttk.Button(bar, text="Close", command=win.destroy).pack(side="right")
        book = ttk.Notebook(win)
        book.pack(fill="both", expand=True, padx=PAD, pady=(0, PAD))

        tab = ttk.Frame(book)
        book.add(tab, text="Summary")
        text = tk.Text(tab, height=30, width=100, wrap="none",
                       font=("Consolas", 9) if sys.platform.startswith("win") else ("DejaVu Sans Mono", 9))
        scroll = ttk.Scrollbar(tab, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.insert("1.0", res.summary + "\n\nFiles:\n" + "\n".join(f"  {p}" for p in res.files))
        text.configure(state="disabled")
        scroll.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)

        self.photos = []  # Tk drops images that Python does not keep
        for path in res.files:
            name = next((label for end, label in self.TAB_NAMES if str(path).endswith(end)), None)
            if name is None:
                continue
            try:
                ph = _photo(path, self.MAX_W, self.MAX_H, win)
            except Exception:  # the file stays in the output folder
                continue
            self.photos.append(ph)
            tab = ttk.Frame(book)
            book.add(tab, text=name)
            ttk.Label(tab, image=ph).pack(padx=PAD, pady=PAD)

        self.frames, self.k = [], 0
        gif = next((p for p in res.files if str(p).endswith(".gif")), None)
        if gif is not None:
            try:
                n, self.delay = _gif_frames(gif)
                self.frames = [_photo(gif, self.MAX_W, self.MAX_H, win, frame=i) for i in range(n)]
            except Exception:
                self.frames = []
        if self.frames:
            tab = ttk.Frame(book)
            book.add(tab, text="Animation")
            self.anim = ttk.Label(tab, image=self.frames[0])
            self.anim.pack(padx=PAD, pady=PAD)
            ttk.Label(tab, text="Net power of every cell, year by year over the plant life",
                      foreground=HINT_FG).pack()
            win.after(self.delay, self._next_frame)
        names = [book.tab(t, "text") for t in book.tabs()]
        book.select(names.index("Field maps") if "Field maps" in names else 0)
        win._results = self  # keep the images referenced

    def _next_frame(self):
        if not self.win.winfo_exists():
            return
        self.k = (self.k + 1) % len(self.frames)
        self.anim.configure(image=self.frames[self.k])
        self.win.after(self.delay * (4 if self.k == len(self.frames) - 1 else 1), self._next_frame)


def _dpi_aware():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def main(out_dir=None):
    try:
        import tkinter as tk
    except ImportError:
        print("tkinter is not available in this Python; use: python -m geothermal_potential --interactive")
        return 1
    _dpi_aware()
    root = tk.Tk()
    InputWindow(root, out_dir=out_dir)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
