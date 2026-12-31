"""Run the test functions that need a temporary library, which the file sandbox otherwise blocks.

`tempfile.mkdtemp()` makes its directory 0700, and this machine's sandbox denies every write inside such a
directory, so a test that builds a throwaway library fails with PermissionError instead of testing anything.
This runner swaps in a plain directory under the workspace and then calls the named tests exactly as pytest
would (they are plain functions; nothing else about them changes).

Tests that ask for a pytest fixture (monkeypatch, tmp_path, setup) are skipped here — they need pytest itself.

    python tests/_run_tests.py test_vocab test_translate [test_subtrans …]

With no arguments it runs every test function in tests/test_*.py.
"""
from __future__ import annotations

import importlib
import inspect
import os
import pathlib
import sys
import tempfile
import traceback
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
TMP = ROOT / "data" / "pytmp"
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from core import catalogs as _catalogs  # noqa: E402
from core import db as _db  # noqa: E402


def _mkdtemp(*a, **k):
    """A fresh directory the sandbox will let us write in: created without mkdtemp's 0700 mode."""
    d = TMP / uuid.uuid4().hex[:10]
    os.makedirs(d, exist_ok=True)
    return str(d)


tempfile.mkdtemp = _mkdtemp


def fresh_library():
    """A throwaway library for the next module. pytest keeps each module's database to itself (conftest.py);
    this runner has to do the same, or a module that expects that isolation writes test CDs into the real
    data/collection.db."""
    d = _mkdtemp()
    _db.DATA_DIR, _db.COVERS_DIR = d, os.path.join(d, "covers")
    _db.DB_PATH = os.path.join(d, "collection.db")
    _db._con = None
    _catalogs.CATALOG_DIR = os.path.join(d, "catalogs")
    _catalogs._conn.update(path=None, db=None)
    _catalogs._cache.clear()


def tests_in(name):
    """The module's test functions in the order they are written: a few of them depend on the one before."""
    mod = importlib.import_module(name)
    return [(f, obj) for f, obj in list(vars(mod).items())
            if f.startswith("test_") and callable(obj) and getattr(obj, "__module__", "") == name]


def needs_fixture(fn):
    params = inspect.signature(fn).parameters.values()
    return any(p.default is inspect.Parameter.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
               for p in params)


def main():
    names = sys.argv[1:] or ["test_" + p.stem[5:] for p in sorted((ROOT / "tests").glob("test_*.py"))]
    TMP.mkdir(parents=True, exist_ok=True)
    worst, ran, skipped = 0, 0, 0
    for name in names:
        fresh_library()             # before the module is imported, so its own paths (if any) win afterwards
        for fn_name, fn in tests_in(name):
            if needs_fixture(fn):
                skipped += 1
                continue
            ran += 1
            try:
                fn()
                print(f"ok    {name}.{fn_name}")
            except BaseException as e:                  # noqa: BLE001 - a runner reports every failure
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
                if e.__class__.__name__ in ("Skipped", "XFailed"):
                    skipped += 1
                    print(f"skip  {name}.{fn_name}")
                    continue
                worst = 1
                print(f"FAIL  {name}.{fn_name}")
                traceback.print_exc()
    print(f"\n{ran} run, {skipped} need pytest, {worst and 'FAILURES' or 'all passed'}")
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
