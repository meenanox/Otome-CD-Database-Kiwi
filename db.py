"""SQLite storage for the Otome CD Collection.

Everything lives in data/collection.db; cover images in data/covers/.
"""
import json
import os
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
COVERS_DIR = os.path.join(DATA_DIR, "covers")
DB_PATH = os.path.join(DATA_DIR, "collection.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cds (
    id              INTEGER PRIMARY KEY,
    title           TEXT NOT NULL,          -- romaji / display title
    title_jp        TEXT,
    title_en        TEXT,
    release_date    TEXT,                   -- YYYY-MM-DD
    catalog_no      TEXT,
    jan             TEXT,
    label           TEXT,
    series          TEXT,
    series_jp       TEXT,
    series_order    REAL,
    cd_type         TEXT,                   -- Situation CD, Drama CD, BLCD...
    scenario        TEXT,
    illustrator     TEXT,
    synopsis        TEXT,
    characters      TEXT,
    tracks          TEXT DEFAULT '[]',      -- [{no,title,duration}]
    bonuses         TEXT DEFAULT '[]',      -- [{store,items:[..]}]
    links           TEXT DEFAULT '[]',      -- [{label,url,note}]
    cover_url       TEXT,
    cover_path      TEXT,                   -- file name inside data/covers
    owned           INTEGER DEFAULT 0,
    formats         TEXT DEFAULT '[]',      -- ["CD","WEB RIP"]
    rating          INTEGER DEFAULT 0,
    notes           TEXT DEFAULT '',
    translations    TEXT DEFAULT '{}',
    audio_dir       TEXT,                   -- folder with this CD's audio files
    source          TEXT,                   -- importer key, e.g. rukoji
    source_id       TEXT,
    source_url      TEXT,
    source_checked  TEXT,
    added_at        TEXT,
    updated_at      TEXT,
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS ix_cds_series ON cds(series);
CREATE INDEX IF NOT EXISTS ix_cds_catalog ON cds(catalog_no);

CREATE TABLE IF NOT EXISTS voice_actors (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name_jp TEXT
);
CREATE TABLE IF NOT EXISTS cd_voice_actors (
    cd_id     INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    va_id     INTEGER NOT NULL REFERENCES voice_actors(id) ON DELETE CASCADE,
    character TEXT,
    position  INTEGER DEFAULT 0,
    PRIMARY KEY (cd_id, va_id)
);
CREATE TABLE IF NOT EXISTS tags (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS cd_tags (
    cd_id  INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (cd_id, tag_id)
);
"""

JSON_FIELDS = ("tracks", "bonuses", "links", "formats", "translations")
# Fields that come from an online source. User fields (owned, rating, notes,
# formats, translations) are never overwritten by an import.
SOURCE_FIELDS = (
    "title", "title_jp", "release_date", "catalog_no", "jan", "label",
    "series", "series_jp", "series_order", "cd_type", "scenario", "illustrator",
    "synopsis", "characters", "tracks", "bonuses", "links", "cover_url",
    "source_url",
)
USER_FIELDS = ("owned", "formats", "rating", "notes", "title_en", "translations", "audio_dir")
EDITABLE_FIELDS = SOURCE_FIELDS + USER_FIELDS

_lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect():
    os.makedirs(COVERS_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


_con = None


def db():
    global _con
    with _lock:
        if _con is None:
            _con = connect()
            _con.executescript(SCHEMA)
            cols = {r[1] for r in _con.execute("PRAGMA table_info(cds)")}
            if "audio_dir" not in cols:      # libraries made before transcription
                _con.execute("ALTER TABLE cds ADD COLUMN audio_dir TEXT")
            _con.commit()
        return _con


def norm(s):
    """Loose key for matching titles across sources."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[\s\-_・·.,:;!?~〜～\"'()\[\]【】「」『』/]+", "", s)


def norm_catalog(s):
    return re.sub(r"[\s\-]", "", (s or "").upper())


# ---------------------------------------------------------------- reading

def _row_to_cd(row):
    d = dict(row)
    for f in JSON_FIELDS:
        try:
            d[f] = json.loads(d.get(f) or ("{}" if f == "translations" else "[]"))
        except ValueError:
            d[f] = {} if f == "translations" else []
    d["owned"] = bool(d.get("owned"))
    return d


def _attach(cds):
    if not cds:
        return cds
    con = db()
    ids = [c["id"] for c in cds]
    marks = ",".join("?" * len(ids))
    vas, tags = {}, {}
    for r in con.execute(
        f"""SELECT cva.cd_id, va.id, va.name, va.name_jp, cva.character
            FROM cd_voice_actors cva JOIN voice_actors va ON va.id = cva.va_id
            WHERE cva.cd_id IN ({marks}) ORDER BY cva.position""", ids):
        vas.setdefault(r[0], []).append(
            {"id": r[1], "name": r[2], "name_jp": r[3], "character": r[4]})
    for r in con.execute(
        f"""SELECT ct.cd_id, t.name FROM cd_tags ct JOIN tags t ON t.id = ct.tag_id
            WHERE ct.cd_id IN ({marks}) ORDER BY t.name""", ids):
        tags.setdefault(r[0], []).append(r[1])
    for c in cds:
        c["voice_actors"] = vas.get(c["id"], [])
        c["tags"] = tags.get(c["id"], [])
    return cds


def list_cds():
    with _lock:
        rows = db().execute("SELECT * FROM cds ORDER BY title COLLATE NOCASE").fetchall()
        return _attach([_row_to_cd(r) for r in rows])


def get_cd(cd_id):
    with _lock:
        row = db().execute("SELECT * FROM cds WHERE id = ?", (cd_id,)).fetchone()
        return _attach([_row_to_cd(row)])[0] if row else None


def stats():
    with _lock:
        r = db().execute("SELECT COUNT(*), COALESCE(SUM(owned),0) FROM cds").fetchone()
        return {"total": r[0], "owned": r[1]}


def _dlsite_codes(record):
    from importers.dlsite import find_codes
    parts = [record.get("catalog_no"), record.get("source_url"), *[l.get("url") for l in record.get("links") or []]]
    if record.get("source") == "dlsite":
        parts.append(record.get("source_id"))
    return find_codes(" ".join(p for p in parts if p))


def find_by_product_code(record, con=None):
    """A CD that has the same DLsite product code (RJ…) as the record, in its
    catalogue number, source id or any of its links. The code is the same on
    every DLsite storefront, so it identifies the work however it was imported."""
    codes = _dlsite_codes(record)
    if not codes:
        return None
    from importers.dlsite import find_codes
    con = con or db()
    for code in codes:
        for row in con.execute("SELECT id, catalog_no, source_id, source_url, links FROM cds "
                               "WHERE catalog_no LIKE ? OR source_id LIKE ? OR source_url LIKE ? OR links LIKE ?",
                               (f"%{code}%",) * 4):
            if code in find_codes(" ".join(str(x) for x in row[1:] if x)):    # RJ123456 ≠ RJ1234567
                return row[0]
    return None


def find_existing(record):
    """Find the library CD matching an imported record.

    Order: same source+id, then DLsite product code, then catalogue number,
    then Japanese/romaji title.
    """
    con = db()
    if record.get("source") and record.get("source_id"):
        row = con.execute("SELECT id FROM cds WHERE source = ? AND source_id = ?",
                          (record["source"], str(record["source_id"]))).fetchone()
        if row:
            return row[0]
    by_code = find_by_product_code(record, con)
    if by_code:
        return by_code
    cat = norm_catalog(record.get("catalog_no"))
    if cat:
        for row in con.execute("SELECT id, catalog_no FROM cds WHERE catalog_no IS NOT NULL"):
            if norm_catalog(row[1]) == cat:
                return row[0]
    keys = {k for k in (norm(record.get("title_jp")), norm(record.get("title"))) if k}
    if keys:
        for row in con.execute("SELECT id, title, title_jp FROM cds"):
            if norm(row[1]) in keys or (row[2] and norm(row[2]) in keys):
                return row[0]
    return None


# ---------------------------------------------------------------- writing

def _set_relations(con, cd_id, voice_actors=None, tags=None):
    if voice_actors is not None:
        con.execute("DELETE FROM cd_voice_actors WHERE cd_id = ?", (cd_id,))
        for pos, va in enumerate(voice_actors):
            name = (va.get("name") or "").strip()
            if not name:
                continue
            row = con.execute("SELECT id, name_jp FROM voice_actors WHERE name = ?", (name,)).fetchone()
            if not row and va.get("name_jp"):
                # same person spelled differently by another source (Ono Yuki / Ono Yuuki)
                row = con.execute("SELECT id, name_jp FROM voice_actors WHERE name_jp = ?",
                                  (va["name_jp"].replace(" ", ""),)).fetchone()
            if row:
                va_id = row[0]
                if va.get("name_jp") and not row[1]:
                    con.execute("UPDATE voice_actors SET name_jp = ? WHERE id = ?", (va["name_jp"], va_id))
            else:
                va_id = con.execute("INSERT INTO voice_actors(name, name_jp) VALUES (?, ?)",
                                    (name, (va.get("name_jp") or "").replace(" ", "") or None)).lastrowid
            con.execute("INSERT OR IGNORE INTO cd_voice_actors(cd_id, va_id, character, position) VALUES (?,?,?,?)",
                        (cd_id, va_id, va.get("character"), pos))
    if tags is not None:
        con.execute("DELETE FROM cd_tags WHERE cd_id = ?", (cd_id,))
        for t in tags:
            t = (t or "").strip()
            if not t:
                continue
            row = con.execute("SELECT id FROM tags WHERE name = ?", (t,)).fetchone()
            tag_id = row[0] if row else con.execute("INSERT INTO tags(name) VALUES (?)", (t,)).lastrowid
            con.execute("INSERT OR IGNORE INTO cd_tags(cd_id, tag_id) VALUES (?, ?)", (cd_id, tag_id))


def _encode(field, value):
    if field in JSON_FIELDS:
        return json.dumps(value if value is not None else ([] if field != "translations" else {}),
                          ensure_ascii=False)
    if field == "owned":
        return 1 if value else 0
    return value


def insert_cd(data):
    with _lock:
        con = db()
        fields = [f for f in EDITABLE_FIELDS if f in data]
        extra = ["source", "source_id", "cover_path", "source_checked"]
        fields += [f for f in extra if f in data]
        ts = now()
        cols = fields + ["added_at", "updated_at"]
        vals = [_encode(f, data[f]) for f in fields] + [ts, ts]
        cd_id = con.execute(
            f"INSERT INTO cds({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals).lastrowid
        _set_relations(con, cd_id, data.get("voice_actors") or [], data.get("tags") or [])
        con.commit()
        return cd_id


def update_cd(cd_id, data):
    with _lock:
        con = db()
        fields = [f for f in EDITABLE_FIELDS + ("source", "source_id", "cover_path", "source_checked")
                  if f in data]
        if fields:
            sets = ", ".join(f"{f} = ?" for f in fields)
            con.execute(f"UPDATE cds SET {sets}, updated_at = ? WHERE id = ?",
                        [_encode(f, data[f]) for f in fields] + [now(), cd_id])
        _set_relations(con, cd_id, data.get("voice_actors"), data.get("tags"))
        con.commit()


def delete_cd(cd_id):
    with _lock:
        con = db()
        row = con.execute("SELECT cover_path FROM cds WHERE id = ?", (cd_id,)).fetchone()
        con.execute("DELETE FROM cds WHERE id = ?", (cd_id,))
        con.execute("DELETE FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)")
        con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM cd_tags)")
        con.commit()
        if row and row[0]:
            p = os.path.join(COVERS_DIR, row[0])
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
