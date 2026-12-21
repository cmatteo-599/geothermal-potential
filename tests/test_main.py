"""main.py, the start file at the top of the folder."""

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_main():
    spec = importlib.util.spec_from_file_location("start_main", ROOT / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_main_py_runs_the_command_line():
    r = subprocess.run([sys.executable, str(ROOT / "main.py"), "--help"], capture_output=True, text=True,
                       timeout=300, cwd=ROOT, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert "--plant" in r.stdout and "--interactive" in r.stdout


def test_main_py_says_which_package_is_missing(monkeypatch, capsys):
    mod = _load_main()
    monkeypatch.setitem(mod.REQUIRED, "a_package_that_is_not_installed", "not-installed")
    monkeypatch.setattr(mod, "stop", lambda message: print(message) or 1)
    assert mod.main([]) == 1
    out = capsys.readouterr().out
    assert "not-installed" in out and "requirements.txt" in out


def test_requirements_cover_the_package_dependencies():
    req = (ROOT / "requirements.txt").read_text()
    for name in ("numpy", "CoolProp", "matplotlib", "pillow", "scipy"):
        assert name in req
