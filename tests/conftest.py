"""Keep each test module's database to itself.

The test modules point core.db (and core.catalogs) at a temp folder when they are
imported, and some run assertions right there. pytest imports every module before
running any test, so without this each module would see whichever module was
imported last, and the cached connections (db._con, catalogs._conn) would carry
rows from one module into the next.

So: before a module is imported, db/catalogs are reset to a fresh temp folder with
no open connection; after the import, whatever the module set up is remembered and
put back before that module's tests run.
"""
import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
from core import catalogs, db  # noqa: E402

DB_ATTRS = ("ROOT", "LIBRARY_DIR", "DATA_DIR", "COVERS_DIR", "JSON_DIR", "SCRAPE_COVERS_DIR", "DB_PATH", "_con")
_REAL_ROOT, _REAL_JSON_DIR = db.ROOT, db.JSON_DIR

# Modules whose folder settings the test modules change at import time (e.g. TRANSCRIPTS_DIR, ARCHIVES_DIR).
# pytest imports every module before running any test, so without this the last import would win and an earlier
# module's tests would write into a later module's folder (or be judged against the wrong one).
MODULE_GLOBALS = {
    "audio.transcribe": ("TRANSCRIPTS_DIR", "SETTINGS_PATH"),
    "scanning.archives": ("ARCHIVES_DIR",),
    "core.activity": ("PATH",),
    "importers.rejet": ("SCRAPE_FILE", "WORKS_FILE"),
}
_ORIGINALS = None
_state = {}


def _module_globals():
    import importlib
    out = {}
    for name, attrs in MODULE_GLOBALS.items():
        mod = importlib.import_module(name)
        out[name] = (mod, {a: getattr(mod, a) for a in attrs if hasattr(mod, a)})
    return out


def _set_module_globals(snap):
    for mod, values in snap.values():
        for a, v in values.items():
            setattr(mod, a, v)


def _fresh():
    global _ORIGINALS
    d = tempfile.mkdtemp()
    db.ROOT, db.JSON_DIR = _REAL_ROOT, _REAL_JSON_DIR
    db.LIBRARY_DIR = _REAL_ROOT
    db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, os.path.join(d, "covers"), os.path.join(d, "collection.db")
    db.SCRAPE_COVERS_DIR = os.path.join(d, "scrape_covers")
    db._con = None
    catalogs.CATALOG_DIR = os.path.join(d, "catalogs")
    catalogs._conn.update(path=None, db=None)
    catalogs._cache.clear()
    if _ORIGINALS is None:
        _ORIGINALS = _module_globals()          # a throwaway set of folders every module starts from
    else:
        _set_module_globals(_ORIGINALS)


def _snapshot():
    return ({a: getattr(db, a) for a in DB_ATTRS},
            catalogs.CATALOG_DIR, dict(catalogs._conn), dict(catalogs._cache), _module_globals())


def _restore(snap):
    attrs, cat_dir, conn, cache, globals_snap = snap
    for a, v in attrs.items():
        setattr(db, a, v)
    catalogs.CATALOG_DIR = cat_dir
    catalogs._conn.update(conn)
    catalogs._cache.clear()
    catalogs._cache.update(cache)
    _set_module_globals(globals_snap)


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    if not isinstance(collector, pytest.Module):
        yield
        return
    _fresh()
    yield                                   # the module is imported here
    _state[str(collector.path)] = _snapshot()


@pytest.fixture(autouse=True, scope="module")
def _module_db(request):
    snap = _state.get(str(request.path))
    if snap:
        _restore(snap)
    yield
    if snap:
        _state[str(request.path)] = _snapshot()   # keep the connection a module's tests opened


@pytest.fixture(autouse=True)
def _no_real_backups(monkeypatch, tmp_path_factory):
    """Bulk actions make safety backups (core/backup.py); in tests they go to a temp folder, never Documents."""
    from core import backup
    folder = str(tmp_path_factory.mktemp("backups"))
    monkeypatch.setattr(backup, "default_folder", lambda: folder)
