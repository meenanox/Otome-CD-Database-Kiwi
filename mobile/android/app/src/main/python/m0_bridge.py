"""Proof-screen bridge (M0/M1): the calls the test page makes into the shared Python."""
import json
import os
import sys
import time

KEEP = ("title", "title_jp", "series", "catalog_no", "release_date", "cover_url", "source_url")


def init(files_dir):
    """Point the shared code at the phone's own storage. Must run before anything imports core."""
    os.environ["OTOME_DATA_DIR"] = os.path.join(files_dir, "data")
    os.environ["OTOME_JSON_DIR"] = os.path.join(files_dir, "json")


def check():
    """Import everything the phone ships and list the sources it offers."""
    started = time.time()
    try:
        import importers
        import core.pricewatch, core.shopping, core.secondhand, core.genre_tags  # noqa: E401,F401
        from core import db
        out = {"ok": True,
               "sources": [{"key": s.key, "name": s.name, "search": "search" in s.supports}
                           for s in importers.SOURCES.values()],
               "pc_only": list(importers.PC_ONLY),
               "data_dir": db.DATA_DIR,
               "genres": len(core.genre_tags.names()),
               "pc_modules_loaded": sorted(m for m in sys.modules
                                           if m.startswith(("scanning", "audio", "meta", "tools",
                                                            "importers.otomex", "importers.hibiki",
                                                            "importers.myimport", "importers.otome18x")))}
    except Exception as e:
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    out["ms"] = round((time.time() - started) * 1000)
    return json.dumps(out, ensure_ascii=False)


def search(key, query):
    started = time.time()
    try:
        from importers import get_source
        res = get_source(key).search(query, releases=True)
        out = {
            "ok": True,
            "series": res.get("series") or [],
            "releases": [{k: r.get(k) for k in KEEP if r.get(k)} |
                         {"cv": [v.get("name") for v in r.get("voice_actors") or []][:4]}
                         for r in res.get("releases") or []],
        }
    except Exception as e:  # shown on screen; the proof screen is about seeing what breaks
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    out["ms"] = round((time.time() - started) * 1000)
    return json.dumps(out, ensure_ascii=False, default=str)
