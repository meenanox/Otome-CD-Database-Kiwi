"""M0 bridge: the one call the proof screen makes into the shared Python readers."""
import json
import time

from importers.rukoji import RukojiSource

_source = None
KEEP = ("title", "title_jp", "series", "catalog_no", "release_date", "cover_url", "source_url")


def search(query):
    global _source
    started = time.time()
    try:
        _source = _source or RukojiSource()
        res = _source.search(query, releases=True)
        out = {
            "ok": True,
            "series": res["series"],
            "releases": [{k: r.get(k) for k in KEEP if r.get(k)} |
                         {"cv": [v.get("name") for v in r.get("voice_actors") or []][:4]}
                         for r in res["releases"]],
        }
    except Exception as e:  # shown on screen; M0 is about seeing what breaks
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    out["ms"] = round((time.time() - started) * 1000)
    return json.dumps(out, ensure_ascii=False, default=str)
