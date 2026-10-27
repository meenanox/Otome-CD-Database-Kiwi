"""Local catalog files: a whole source's CD metadata saved on disk.

A catalog is built once by a scraper (see build_catalog.py) and then used in
place of live web lookups, so searching and importing from that source is
instant. Files live in data/catalogs/<source>.json:

    {
      "source": "otomex",
      "built": "2026-10-27T08:00:00+00:00",     # last time the builder saved
      "complete": false,                         # true once every phase finished
      "progress": {...},                         # builder bookkeeping (resume)
      "series": {"176": {"id": "176", "name": "男遊郭", ...}, ...},
      "records": {"1050": {<normalised record, see importers/base.py>}, ...}
    }
"""
import json
import os
import re
import threading
import unicodedata

import db

CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")
_cache = {}
_lock = threading.RLock()


def path_for(source):
    return os.path.join(CATALOG_DIR, f"{source}.json")


class Catalog:
    def __init__(self, source, data=None):
        self.source = source
        self.data = data or {"source": source, "built": None, "complete": False,
                             "progress": {}, "series": {}, "records": {}}
        self._index = None

    # --- persistence ----------------------------------------------------------
    @classmethod
    def load(cls, source):
        p = path_for(source)
        try:
            mtime = os.path.getmtime(p)
        except OSError:
            return None
        with _lock:
            hit = _cache.get(source)
            if hit and hit[0] == mtime:
                return hit[1]
            with open(p, encoding="utf-8") as f:
                cat = cls(source, json.load(f))
            _cache[source] = (mtime, cat)
            return cat

    @classmethod
    def open_for_build(cls, source):
        return cls.load(source) or cls(source)

    def save(self):
        os.makedirs(CATALOG_DIR, exist_ok=True)
        self.data["built"] = db.now()
        p = path_for(self.source)
        tmp = p + ".tmp"
        with _lock:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, p)
            _cache.pop(self.source, None)
        self._index = None

    # --- access ---------------------------------------------------------------
    @property
    def records(self):
        return self.data["records"]

    @property
    def series(self):
        return self.data["series"]

    @property
    def progress(self):
        return self.data.setdefault("progress", {})

    def get(self, rid):
        return self.records.get(str(rid))

    def put(self, rid, record, merge=True):
        rid = str(rid)
        old = self.records.get(rid)
        if old and merge:
            for k, v in record.items():
                if v in (None, "", []):
                    continue
                if k in ("cover_url", "cover_alt_urls") and old.get("cover_url"):
                    continue        # keep the first real cover found
                if k == "tags":
                    old["tags"] = old.get("tags", []) + [t for t in v if t not in old.get("tags", [])]
                elif k == "voice_actors" and old.get("voice_actors"):
                    # keep the list, but add characters we now know
                    chars = {x["name"]: x.get("character") for x in v}
                    for va in old["voice_actors"]:
                        va["character"] = va.get("character") or chars.get(va["name"])
                    have = {x["name"] for x in old["voice_actors"]}
                    old["voice_actors"] += [x for x in v if x["name"] not in have]
                else:
                    old[k] = v
        else:
            self.records[rid] = record
        self._index = None

    def summary(self):
        recs = self.records.values()
        tags = {}
        for r in recs:
            for t in r.get("tags", []):
                tags[t] = tags.get(t, 0) + 1
        return {"source": self.source, "built": self.data.get("built"), "complete": self.data.get("complete"),
                "records": len(self.records), "series": len(self.series),
                "with_cover": sum(1 for r in recs if r.get("cover_url")),
                "with_details": sum(1 for r in recs if r.get("_detailed")), "tags": tags,
                "progress": {k: v for k, v in self.progress.items() if not isinstance(v, (list, dict))}}

    # --- search ---------------------------------------------------------------
    def _build_index(self):
        idx = []
        for rid, r in self.records.items():
            hay = " ".join(filter(None, [r.get("title"), r.get("title_jp"), r.get("series"), r.get("label"),
                                         r.get("catalog_no"), *[v.get("name") or "" for v in r.get("voice_actors", [])],
                                         *[v.get("name_jp") or "" for v in r.get("voice_actors", [])]]))
            idx.append((rid, squash(hay)))
        self._index = idx

    def search_records(self, query, limit=60):
        if self._index is None:
            self._build_index()
        words = [squash(w) for w in query.split() if w.strip()]
        if not words:
            return []
        out = [rid for rid, hay in self._index if all(w in hay for w in words)]
        out.sort(key=lambda rid: (self.records[rid].get("release_date") or "9999"), reverse=True)
        return [self.records[rid] for rid in out[:limit]]

    def search_series(self, query, limit=40):
        q = squash(query)
        hits = [s for s in self.series.values()
                if q in squash(s.get("name")) or q in squash(s.get("description"))]
        return hits[:limit]

    def series_records(self, series_id):
        recs = [r for r in self.records.values() if str(r.get("series_id")) == str(series_id)]
        recs.sort(key=lambda r: (r.get("series_order") is None, r.get("series_order") or 0,
                                 r.get("release_date") or "", r.get("title") or ""))
        return recs


def squash(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[\s・·☆★♪!！?？~〜～\-–—_.,、。:：;；'\"()（）\[\]【】「」『』/]+", "", s)


def public(record):
    """Copy of a catalog record without builder-only keys (leading underscore)."""
    return {k: v for k, v in record.items() if not k.startswith("_")}
