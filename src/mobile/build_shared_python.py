"""Copy the repo's shared Python into the phone app.

    python mobile/build_shared_python.py OUT_DIR

Reads mobile/shared_python.txt and writes
    OUT_DIR/python/...        the listed modules, plus the phone's own importers/__init__.py
    OUT_DIR/assets/json/...   the "asset:" data files
The Android build runs this before packaging; tests/test_mobile.py runs it to check the
phone bundle imports on its own. Nothing here is ever edited by hand.
"""
import glob
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIST = os.path.join(HERE, "shared_python.txt")
STUB = os.path.join(HERE, "android", "app", "src", "stub")


def entries():
    with open(LIST, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line:
                yield ("asset", line[6:].strip()) if line.startswith("asset:") else ("python", line)


def build(out):
    py, assets = os.path.join(out, "python"), os.path.join(out, "assets", "json")
    shutil.rmtree(out, ignore_errors=True)
    for kind, pattern in entries():
        matches = sorted(glob.glob(os.path.join(ROOT, pattern)))
        if not matches:
            raise SystemExit(f"shared_python.txt: nothing matches {pattern}")
        for src in matches:
            rel = os.path.relpath(src, ROOT)
            dest = os.path.join(assets, os.path.basename(rel)) if kind == "asset" else os.path.join(py, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(src, dest)
    shutil.copytree(STUB, py, dirs_exist_ok=True)   # phone-only replacements (importers/__init__.py)
    for d, _, files in os.walk(py):                  # every copied folder is a regular package on the phone
        if d != py and "__init__.py" not in files:
            open(os.path.join(d, "__init__.py"), "w").close()
    return py, os.path.dirname(assets)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    build(sys.argv[1])
