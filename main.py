"""Start the geothermal potential code (the counterpart of Main.m of the thesis).

    python main.py            the input window: choose the field and the depth, one
                              plant type and its inputs, press Run, and see the
                              results (maps, energy balance, diagrams, 3D plant)
    python main.py --plant binary --depth 3000 --K 1e-14
                              one run from the command line, without the window
    python main.py --interactive
                              the Askinput questions in the terminal
    python main.py --help     every option

On Windows you can also double-click this file. Install the packages once, from
this folder:

    python -m pip install -r requirements.txt

main.py always runs the code in the src folder next to it, even if another copy
of the package is installed.
"""

import importlib.util
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))

REQUIRED = {"numpy": "numpy", "CoolProp": "CoolProp", "matplotlib": "matplotlib", "PIL": "pillow"}
OPTIONAL = {"scipy": "scipy"}  # reads the .mat files of a field


def missing(modules):
    return [pkg for mod, pkg in modules.items() if importlib.util.find_spec(mod) is None]


def stop(message):
    """Show why the code cannot start: in the terminal, and in a window when the file
    was started with a double-click (the terminal then closes at once)."""
    print(message, file=sys.stderr)
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Geothermal potential", message)
        root.destroy()
    except Exception:  # no window available: keep the terminal open instead
        if sys.stdin is not None and sys.stdin.isatty():
            input("Press Enter to close.")
    return 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    lacking = missing(REQUIRED)
    if lacking:
        return stop("These Python packages are missing: " + ", ".join(lacking) + ".\n\n"
                    "Install them once, from the folder of main.py:\n\n"
                    "    python -m pip install -r requirements.txt")
    if missing(OPTIONAL):
        print("Note: scipy is not installed, so .mat field files cannot be read "
              "(python -m pip install scipy).", file=sys.stderr)
    window = not argv or "--gui" in argv
    if window and importlib.util.find_spec("tkinter") is None:
        return stop("This Python has no tkinter, which draws the input window.\n"
                    "Windows and macOS: install Python from python.org (tcl/tk is included).\n"
                    "Linux: sudo apt install python3-tk python3-pil.imagetk\n\n"
                    "Without the window: python main.py --interactive")
    try:
        from geothermal_potential.__main__ import main as run
        return run(argv)
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception:
        return stop("The code stopped with an error:\n\n" + traceback.format_exc()[-2500:])


if __name__ == "__main__":
    sys.exit(main())
