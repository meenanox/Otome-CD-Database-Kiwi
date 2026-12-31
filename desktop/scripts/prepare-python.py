"""Stage a portable CPython (with Tcl/Tk and pip) and the app's Python packages.

    python desktop/scripts/prepare-python.py [--python-home PATH]

The build machine supplies a normal Python 3.10+ installation with Tkinter. Its standard library,
DLLs, interpreter and Tcl/Tk files are copied to desktop/runtime; pip installs src/requirements.txt
into that runtime's site-packages. Nothing from the build machine's user packages is copied.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
RUNTIME = DESKTOP / "runtime"

SKIP_LIB = {"site-packages", "__pycache__", "test", "idlelib", "lib2to3", "turtledemo", "ensurepip", "venv"}


def copy_runtime(source: Path):
    if not (source / "python.exe").is_file():
        raise SystemExit(f"Not a Windows Python installation: {source}")
    if not (source / "Lib" / "tkinter").is_dir():
        raise SystemExit(f"{source} has no Tkinter; the folder picker in the app needs it.")
    if not (source / "tcl").is_dir():
        raise SystemExit(f"{source} has no Tcl/Tk files.")
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    RUNTIME.mkdir(parents=True)

    version_tag = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
    top = ("python.exe", "pythonw.exe", "python3.dll", version_tag,
           "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt")
    for name in top:
        p = source / name
        if p.is_file():
            shutil.copy2(p, RUNTIME / name)
        elif name != "pythonw.exe":
            raise SystemExit(f"Missing {p} in the Python installation.")
    shutil.copytree(source / "DLLs", RUNTIME / "DLLs")
    shutil.copytree(source / "tcl", RUNTIME / "tcl")
    shutil.copytree(source / "Lib", RUNTIME / "Lib", ignore=shutil.ignore_patterns(*SKIP_LIB))

    site = RUNTIME / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(
        "import os, sys\n"
        "p = os.environ.get('OTOME_PYDEPS')\n"
        "if p and os.path.isdir(p) and p not in sys.path:\n"
        "    sys.path.insert(0, p)\n",
        encoding="utf-8",
    )
    (site / "__init__.py").write_text("", encoding="utf-8")
    return site


def install_packages(site: Path):
    env = os.environ.copy()
    env["PIP_CACHE_DIR"] = str(ROOT / "tools" / "cache" / "pip")
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    cmd = [sys.executable, "-m", "pip", "install", "--target", str(site), "--upgrade",
           "-r", str(ROOT / "src" / "requirements.txt"), "pip"]
    print("Installing base Python packages into", site)
    subprocess.run(cmd, env=env, check=True)
    # pip leaves build noise / scripts for some wheels; the app only imports modules.
    for junk in ("bin",):
        p = site / junk
        if p.is_dir():
            shutil.rmtree(p)


def verify():
    code = (
        "import requests, bs4, PIL, mutagen, cryptography, playwright, pip\n"
        "import tkinter\n"
        "t = tkinter.Tcl()\n"
        "print('python packages and Tcl/Tk ok', t.eval('info patchlevel'))\n"
    )
    print("Checking the portable runtime...")
    subprocess.run([str(RUNTIME / "python.exe"), "-c", code], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-home", default=sys.base_prefix)
    args = parser.parse_args()
    source = Path(args.python_home).resolve()
    print("Source Python:", sys.version.split()[0], source)
    site = copy_runtime(source)
    install_packages(site)
    verify()
    size = sum(p.stat().st_size for p in RUNTIME.rglob("*") if p.is_file())
    print(f"Portable runtime ready at {RUNTIME} ({size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
