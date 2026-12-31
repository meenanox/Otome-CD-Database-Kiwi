"""Local catalogs: every source's CD metadata, kept permanently on this PC.

A catalog is built once by a scraper (see tools/build_catalog.py) and then used in
place of the website, so searching and importing from that source needs no
connection (only covers are downloaded, when you import a CD).

All catalogs live in one SQLite database, data/catalogs/catalogs.db:

    catalog_records (source, id, data JSON, first_saved, last_saved)
    catalog_series  (source, id, data JSON)
    catalog_meta    (source, built, saved_at, complete, progress JSON)

Saving only ever inserts or updates rows — nothing is deleted, so a stopped,
failed or "start over" build never loses CDs already saved. Older
data/catalogs/<source>.json files are imported on first use and renamed to
<source>.json.imported.
"""
import glob
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata

from core import db

CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")
NOT_CATALOGS = {"va_names"}         # other JSON files kept in the same folder
_cache = {}
_lock = threading.RLock()
_conn = {"path": None, "db": None}

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_records (
    source TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL,
    first_saved TEXT, last_saved TEXT, PRIMARY KEY (source, id));
CREATE TABLE IF NOT EXISTS catalog_series (
    source TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (source, id));
CREATE TABLE IF NOT EXISTS catalog_meta (
    source TEXT PRIMARY KEY, built TEXT, saved_at REAL, complete INTEGER DEFAULT 0, progress TEXT DEFAULT '{}');
"""


def db_path():
    return os.path.join(CATALOG_DIR, "catalogs.db")


def location(source):
    """Where a catalog is stored, for messages."""
    return f"{db_path()} ({source})"


def conn():
    """The catalog database (created, and old JSON catalogs imported, on first use)."""
    with _lock:
        if _conn["path"] != db_path():
            os.makedirs(CATALOG_DIR, exist_ok=True)
            c = sqlite3.connect(db_path(), check_same_thread=False)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.executescript(SCHEMA)
            _conn.update(path=db_path(), db=c)
            _cache.clear()
            _import_json_files(c)
        return _conn["db"]


def _import_json_files(c):
    for p in sorted(glob.glob(os.path.join(CATALOG_DIR, "*.json"))):
        source = os.path.splitext(os.path.basename(p))[0]
        if source in NOT_CATALOGS:
            continue
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or "records" not in data:
            continue
        Catalog(source, data)._write(c, keep_built=True)
        os.replace(p, p + ".imported")


def saved_at(source):
    """Unix time of the last save of a catalog, or None if it has never been saved."""
    row = conn().execute("SELECT saved_at FROM catalog_meta WHERE source = ?", (source,)).fetchone()
    return row[0] if row else None


class Catalog:
    def __init__(self, source, data=None):
        self.source = source
        self.data = data or {"source": source, "built": None, "complete": False,
                             "progress": {}, "series": {}, "records": {}}
        self.data.setdefault("progress", {})
        self.data.setdefault("series", {})
        self.data.setdefault("records", {})
        self._index = None
        self._saved = {}        # id -> JSON last written, so a save only touches changed rows

    # --- persistence ----------------------------------------------------------
    @classmethod
    def load(cls, source):
        c = conn()
        with _lock:
            meta = c.execute("SELECT built, saved_at, complete, progress FROM catalog_meta WHERE source = ?",
                             (source,)).fetchone()
            if not meta:
                return None
            hit = _cache.get(source)
            if hit and hit[0] == meta[1]:
                return hit[1]
            cat = cls(source, {"source": source, "built": meta[0], "complete": bool(meta[2]),
                               "progress": json.loads(meta[3] or "{}"), "series": {}, "records": {}})
            for rid, data in c.execute("SELECT id, data FROM catalog_records WHERE source = ?", (source,)):
                cat.records[rid] = json.loads(data)
                cat._saved[rid] = data
            for sid, data in c.execute("SELECT id, data FROM catalog_series WHERE source = ?", (source,)):
                cat.series[sid] = json.loads(data)
            _cache[source] = (meta[1], cat)
            return cat

    @classmethod
    def open_for_build(cls, source, fresh=False):
        """The saved catalog to add to. fresh=True re-reads the site from the start
        (resets the builder's bookkeeping) but keeps every CD already saved."""
        cat = cls.load(source) or cls(source)
        if fresh:
            cat.data["progress"] = {}
            cat.data["complete"] = False
        return cat

    def save(self, keep_built=False):
        """keep_built: a fix to saved entries, not a new build (the catalog keeps its "saved <date>")."""
        with _lock:
            self._write(conn(), keep_built)
            _cache.pop(self.source, None)
        self._index = None

    def _write(self, c, keep_built=False):
        now = db.now()
        if not (keep_built and self.data.get("built")):
            self.data["built"] = now
        with c:
            for rid, rec in self.records.items():
                s = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
                if self._saved.get(rid) == s:
                    continue
                c.execute("""INSERT INTO catalog_records (source, id, data, first_saved, last_saved)
                             VALUES (?, ?, ?, ?, ?)
                             ON CONFLICT (source, id) DO UPDATE SET data = excluded.data,
                                                                    last_saved = excluded.last_saved""",
                          (self.source, str(rid), s, now, now))
                self._saved[rid] = s
            for sid, info in self.series.items():
                c.execute("""INSERT INTO catalog_series (source, id, data) VALUES (?, ?, ?)
                             ON CONFLICT (source, id) DO UPDATE SET data = excluded.data""",
                          (self.source, str(sid), json.dumps(info, ensure_ascii=False)))
            c.execute("""INSERT INTO catalog_meta (source, built, saved_at, complete, progress) VALUES (?, ?, ?, ?, ?)
                         ON CONFLICT (source) DO UPDATE SET built = excluded.built, saved_at = excluded.saved_at,
                                                           complete = excluded.complete, progress = excluded.progress""",
                      (self.source, self.data["built"], time.time(), int(bool(self.data.get("complete"))),
                       json.dumps(self.progress, ensure_ascii=False)))

    def forget_series(self, ids):
        """Remove series rows (a regrouping replaces them); their CDs stay, pointing wherever they now do."""
        ids = [str(i) for i in ids]
        with _lock:
            c = conn()
            with c:
                c.executemany("DELETE FROM catalog_series WHERE source = ? AND id = ?", [(self.source, i) for i in ids])
            _cache.pop(self.source, None)
        for i in ids:
            self.series.pop(i, None)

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
                # what is stored offline, field by field
                "fields": {"cast": sum(1 for r in recs if r.get("voice_actors")),
                           "synopsis": sum(1 for r in recs if r.get("synopsis") and len(r["synopsis"]) > 40),
                           "tracks": sum(1 for r in recs if r.get("tracks")),
                           "series": sum(1 for r in recs if r.get("series")),
                           "label": sum(1 for r in recs if r.get("label")),
                           "cover link": sum(1 for r in recs if r.get("cover_url"))},
                "progress": {k: v for k, v in self.progress.items() if not isinstance(v, (list, dict))}}

    # --- search ---------------------------------------------------------------
    def _build_index(self):
        idx = []
        for rid, r in self.records.items():
            hay = " ".join(filter(None, [r.get("title"), r.get("title_jp"), r.get("series"), r.get("label"),
                                         r.get("catalog_no"), *(r.get("ids") or []),     # "RJ223122" finds it
                                         *[v.get("name") or "" for v in r.get("voice_actors", [])],
                                         *[v.get("name_jp") or "" for v in r.get("voice_actors", [])]]))
            idx.append((rid, squash(hay)))
        self._index = idx

    def search_records(self, query, limit=60):
        if self._index is None:
            self._build_index()
        words = [w for w in (squash(w) for w in query.split()) if w]     # "☆" alone squashes to nothing
        if not words:
            return []
        out = [rid for rid, hay in self._index if all(w in hay for w in words)]
        out.sort(key=lambda rid: (self.records[rid].get("release_date") or "9999"), reverse=True)
        return [self.records[rid] for rid in out[:limit]]

    def search_series(self, query, limit=40):
        q = squash(query)
        if not q:       # an empty key is "in" every name
            return []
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
    return re.sub(r"[\s・·☆★♪!！?？~〜～∼⁓〰\-‐‑–—―_.,、。:：;；'\"()（）\[\]【】「」『』/]+", "", s)


def public(record):
    """Copy of a catalog record without builder-only keys (leading underscore)."""
    return {k: v for k, v in record.items() if not k.startswith("_")}
