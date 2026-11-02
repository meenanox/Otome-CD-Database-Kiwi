r"""Fill in a CD's series when the source it was matched to doesn't give one.

Only CDs with no series are touched. Tried in order:
1. Another catalog's entry for the same CD that names a series: HIBIKIFORUM lists 花の嫁入り without one,
   Stella Player has 花の嫁入りシリーズ. Titles are compared without what shops add to them (「／河村眞人」,
   【ステラワース限定版】, (CV：…)), so editions and sites line up. A series a site gives beats one grouped
   from HIBIKIFORUM titles (hibiki.title_series: Pandemonium volume 1–3 share a name and a label).
2. The CD's folder: the nearest folder above it whose name the title starts with
   (…\パンデモニウム\パンデモニウム volume1 …\). Folders naming one volume, generic folders and the
   Main Collection folders themselves are skipped.

Runs when metadata is applied, when folder imports (Main Collection, Scan folder) add CDs, and from
Maintenance → Fill in missing series for CDs already in the library.
"""
import os
import re
import threading
import time
import unicodedata

from core import db

_index = {"at": 0, "keys": None}
_lock = threading.Lock()
INDEX_TTL = 600     # seconds; catalogs only change when one is rebuilt


def work_key(title):
    """A title without the shop's additions, for telling two sites' entries for one CD apart from other CDs."""
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(r"【[^】]*】", " ", t)
    t = re.sub(r"[(][^)]*(?:CV|出演)[^)]*[)]", " ", t, flags=re.I)
    t = re.sub(r"(?<=\S)/[^/\s]{1,20}\s*$", "", t.strip())     # "…－／河村眞人": the shop's VA credit
    t = re.sub(r"(?i)(?:\bvol(?:ume)?\.?|第)\s*0*(\d+)", r"vol\1", t)
    return re.sub(r"[\W_]+", "", t.lower())


def _catalogs():
    from importers import SOURCES
    out = []
    for src in SOURCES.values():
        if src.status != "ready" or not hasattr(src, "catalog"):
            continue
        try:
            cat = src.catalog()
        except Exception:
            cat = None
        if cat:
            out.append((src, cat))
    return out


def _build_index():
    """work key → [(rank, series, series_jp, series_order, source)] over every catalog entry that has a series."""
    from importers import hibiki
    try:
        hibiki.ensure_title_series()
    except Exception as e:      # still usable without the grouped HIBIKIFORUM series
        print(f"[series  ] couldn't group HIBIKIFORUM titles: {e}")
    keys = {}
    for src, cat in _catalogs():
        for r in cat.records.values():
            if not r.get("series"):
                continue
            from_titles = (cat.series.get(str(r.get("series_id"))) or {}).get("from") == "titles"
            hit = (1 if from_titles else 0, r["series"], r.get("series_jp"), r.get("series_order"), src.key)
            for t in {r.get("title"), r.get("title_jp")}:
                k = work_key(t)
                if len(k) >= 4:
                    keys.setdefault(k, []).append(hit)
    return keys


def _keys():
    with _lock:
        if _index["keys"] is None or time.time() - _index["at"] > INDEX_TTL:
            _index["keys"], _index["at"] = _build_index(), time.time()
        return _index["keys"]


def reset():
    with _lock:
        _index["keys"] = None


def from_catalogs(cd):
    hits = [h for t in {cd.get("title"), cd.get("title_jp"), cd.get("title_en")} for h in _keys().get(work_key(t), [])]
    if not hits:
        return None
    best = min(hits, key=lambda h: (h[0], -sum(1 for x in hits if x[1] == h[1])))
    order = next((h[3] for h in hits if h[1] == best[1] and isinstance(h[3], (int, float))), None)
    from importers import SOURCES
    name = SOURCES[best[4]].name if best[4] in SOURCES else best[4]
    return {"series": best[1], "series_jp": best[2], "series_order": order, "how": f"same CD on {name}"}


def collection_roots():
    from core import collection
    return collection.get_settings()["directories"]


def from_folder(cd, roots=None, levels=4):
    """The nearest folder above the CD whose name its title starts with (not one volume's folder)."""
    from scanning import scanner
    path = cd.get("local_path") or cd.get("audio_dir")
    keys = [k for k in (scanner.skey(cd.get("title")), scanner.skey(cd.get("title_jp"))) if k]
    if not path or not keys:
        return None
    stop = {os.path.normcase(os.path.abspath(r)) for r in (collection_roots() if roots is None else roots)}
    d = os.path.dirname(os.path.abspath(path))
    for _ in range(levels):
        if not d or os.path.dirname(d) == d or os.path.normcase(d) in stop:
            return None
        name = scanner.folder_label(os.path.basename(d)).strip()
        k = scanner.skey(name)
        if k and not scanner.is_generic(name) and scanner.volume(name, leading=False) is None \
                and len(k) >= (2 if scanner.JAPANESE.search(k) else 4) \
                and any(t.startswith(k) and len(t) > len(k) + 1 for t in keys):
            return {"series": name, "how": "its folder"}
        d = os.path.dirname(d)
    return None


def _library_spelling(name):
    """The library's own spelling of a series with the same name, so one series isn't split in two."""
    from scanning import scanner
    k = scanner.skey(name)
    for s, sjp in db.db().execute("SELECT DISTINCT series, series_jp FROM cds WHERE series IS NOT NULL AND series != ''"):
        if k in (scanner.skey(s), scanner.skey(sjp)):
            return s
    return name


def suggest(cd, roots=None):
    """What fill() would set: {series, series_jp?, series_order?, how}, or None."""
    if not cd or (cd.get("series") or "").strip():
        return None
    s = from_catalogs(cd) or from_folder(cd, roots)
    if not s:
        return None
    if s.get("series_jp") and db.JAPANESE.search(cd.get("title") or "") and not db.JAPANESE.search(s["series"]):
        s["series"] = s["series_jp"]
    s["series"] = _library_spelling(s["series"])
    return s


def fill(cd_id, roots=None):
    """Give the CD a series if it has none and one can be found. Returns the changes made (for job results)."""
    cd = db.get_cd(cd_id)
    s = suggest(cd, roots)
    if not s:
        return []
    data = {"series": s["series"]}
    if s.get("series_jp") and not cd.get("series_jp"):
        data["series_jp"] = s["series_jp"]
    if s.get("series_order") is not None and cd.get("series_order") is None:
        data["series_order"] = s["series_order"]
    db.update_cd(cd_id, data)
    return [f"Series: {s['series'][:50]} (from {s['how']})"]


def fill_missing(dry_run=True):
    """Every CD without a series that one can be found for. Applies them unless dry_run."""
    rows = db.db().execute("SELECT id FROM cds WHERE (series IS NULL OR series = '') AND COALESCE(hidden, 0) = 0").fetchall()
    roots = collection_roots()
    out = []
    for (cid,) in rows:
        cd = db.get_cd(cid)
        s = suggest(cd, roots)
        if not s:
            continue
        out.append({"id": cid, "title": cd.get("title_jp") or cd.get("title"), "series": s["series"], "how": s["how"]})
        if not dry_run:
            fill(cid, roots)
    return {"dry_run": dry_run, "count": len(out), "checked": len(rows), "items": out}
