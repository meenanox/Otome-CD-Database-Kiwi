"""Game tokuten tracker behind the Tokuten tab, plus "Obtained" ticks for a CD's own bonuses.

Game tokuten (特典ドラマ) are the drama CDs that come with a game's pre-order or
limited edition. Each entry is one tokuten drama: the game it belongs to
(optionally linked to VNDB, which also supplies the cover and official page),
the edition or store it came with, whether you have it or want it, and the
library CD that holds its audio so it can be played from the Player. Entries
live in their own table, separate from CDs, so a tokuten can be tracked before
you own a copy; deleting a linked CD just unlinks it.

Only game tokuten belong on that tab. The store bonuses listed on a CD (DLsite,
shop and situation-CD tokuten) stay on the CD's page, where each can be ticked
"Obtained" (see obtained / set_obtained).
"""
import re

from core import db

STATUSES = ("have", "want", "")
TOKUTEN_RE = re.compile(r"特典|tokuten", re.I)
VNDB_ID = re.compile(r"^v\d+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS game_tokuten (
    id              INTEGER PRIMARY KEY,
    vndb_id         TEXT NOT NULL DEFAULT '',      -- v1234; '' = a game not on VNDB
    game_title      TEXT NOT NULL,
    game_title_jp   TEXT NOT NULL DEFAULT '',
    game_released   TEXT NOT NULL DEFAULT '',
    game_image      TEXT NOT NULL DEFAULT '',      -- VNDB cover thumbnail
    game_nsfw       INTEGER NOT NULL DEFAULT 0,
    brand           TEXT NOT NULL DEFAULT '',
    official_url    TEXT NOT NULL DEFAULT '',
    edition         TEXT NOT NULL DEFAULT '',      -- 初回限定版, a platform release…
    store           TEXT NOT NULL DEFAULT '',      -- store-exclusive bonus, if any
    title           TEXT NOT NULL,                 -- the tokuten drama itself
    status          TEXT NOT NULL DEFAULT 'want',  -- have | want | '' (not marked)
    cd_id           INTEGER REFERENCES cds(id) ON DELETE SET NULL,
    note            TEXT NOT NULL DEFAULT '',
    added_at        TEXT
);
CREATE INDEX IF NOT EXISTS ix_game_tokuten_game ON game_tokuten(vndb_id, game_title);

-- the "Obtained" ticks on a CD's own store bonuses (DLsite, shop and situation-CD tokuten); kept apart from
-- the CD record so re-importing it never wipes them
CREATE TABLE IF NOT EXISTS bonus_status (
    cd_id         INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    store         TEXT NOT NULL DEFAULT '',
    item          TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT '',
    tokuten_cd_id INTEGER REFERENCES cds(id) ON DELETE SET NULL,
    note          TEXT DEFAULT '',
    PRIMARY KEY (cd_id, store, item)
);
"""
TEXT_FIELDS = ("vndb_id", "game_title", "game_title_jp", "game_released", "game_image", "brand",
               "official_url", "edition", "store", "title", "note")


def _con():
    con = db.db()
    con.executescript(SCHEMA)
    return con


def is_tokuten_cd(cd):
    return any(TOKUTEN_RE.search(s or "") for s in
               [cd.get("cd_type"), cd.get("title"), cd.get("title_jp"), cd.get("title_en"), *(cd.get("tags") or [])])


def _clean(data, partial=False):
    """Validated column values from a request body; with partial, only the keys that were sent."""
    out = {}
    for k in TEXT_FIELDS:
        if k in data or not partial:
            out[k] = str(data.get(k) or "").strip()
    if out.get("vndb_id") and not VNDB_ID.match(out["vndb_id"]):
        raise ValueError("That isn't a VNDB game id (like v1234).")
    if out.get("official_url") and not re.match(r"^https?://", out["official_url"]):
        raise ValueError("The official page must be a web link (https://…).")
    if "status" in data:
        if (data["status"] or "") not in STATUSES:
            raise ValueError("Status must be have, want or empty.")
        out["status"] = data["status"] or ""
    elif not partial:
        out["status"] = "want"
    if "game_nsfw" in data or not partial:
        out["game_nsfw"] = 1 if data.get("game_nsfw") else 0
    for k, label in (("game_title", "game"), ("title", "tokuten")):
        if k in out and not out[k]:
            raise ValueError(f"Which {label}?")
    return out


def _check_cd(con, cd_id):
    if cd_id is not None and not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
        raise ValueError("The linked CD isn't in the library.")


def _cd_id(data):
    v = data.get("cd_id")
    return int(v) if v not in (None, "", False) else None


def listing():
    """Every game tokuten with its linked CD, plus the library CDs that look like tokuten CDs."""
    cds = db.list_cds()
    by_id = {c["id"]: c for c in cds}
    with db._lock:
        rows = [dict(r) for r in _con().execute("SELECT * FROM game_tokuten ORDER BY game_title COLLATE NOCASE, edition, title")]
    linked = set()
    for r in rows:
        cd = by_id.get(r["cd_id"])
        r["game_nsfw"] = bool(r["game_nsfw"])
        r["cd_title"] = cd["title"] if cd else None
        r["cd_cover_path"] = cd.get("cover_path") if cd else None
        r["cd_audio"] = bool(cd and (cd.get("audio_dir") or cd.get("local_path")))
        if cd:
            linked.add(cd["id"])
    library = [{"id": c["id"], "title": c["title"], "owned": c.get("owned"),
                "audio": bool(c.get("audio_dir") or c.get("local_path")), "linked": c["id"] in linked}
               for c in cds if is_tokuten_cd(c)]
    games = {(r["vndb_id"] or r["game_title"].lower()) for r in rows}
    return {"entries": rows, "library_cds": library,
            "counts": {"total": len(rows), "games": len(games), "have": sum(r["status"] == "have" for r in rows),
                       "want": sum(r["status"] == "want" for r in rows)}}


def add(data):
    """Create one game tokuten entry; returns the stored row."""
    vals = _clean(data)
    cd_id = _cd_id(data)
    with db._lock:
        con = _con()
        _check_cd(con, cd_id)
        cur = con.execute(
            f"INSERT INTO game_tokuten({', '.join(vals)}, cd_id, added_at) VALUES ({', '.join('?' * len(vals))}, ?, ?)",
            [*vals.values(), cd_id, db.now()])
        con.commit()
        return dict(con.execute("SELECT * FROM game_tokuten WHERE id = ?", (cur.lastrowid,)).fetchone())


def update(entry_id, data):
    """Change the fields that were sent (cd_id: null unlinks); returns the stored row."""
    vals = _clean(data, partial=True)
    if "cd_id" in data:
        vals["cd_id"] = _cd_id(data)
    with db._lock:
        con = _con()
        if not con.execute("SELECT 1 FROM game_tokuten WHERE id = ?", (entry_id,)).fetchone():
            raise ValueError("No such tokuten entry.")
        _check_cd(con, vals.get("cd_id"))
        if vals:
            con.execute(f"UPDATE game_tokuten SET {', '.join(k + ' = ?' for k in vals)} WHERE id = ?",
                        [*vals.values(), entry_id])
            con.commit()
        return dict(con.execute("SELECT * FROM game_tokuten WHERE id = ?", (entry_id,)).fetchone())


def delete(entry_id):
    with db._lock:
        con = _con()
        con.execute("DELETE FROM game_tokuten WHERE id = ?", (entry_id,))
        con.commit()


def obtained(cd_id):
    """[[store, item], …] of this CD's bonuses ticked as obtained."""
    with db._lock:
        return [[r["store"], r["item"]] for r in
                _con().execute("SELECT store, item FROM bonus_status WHERE cd_id = ? AND status = 'have'", (cd_id,))]


def set_obtained(cd_id, store, item, flag):
    store, item = (store or "").strip(), (item or "").strip()
    if not item:
        raise ValueError("Which bonus?")
    with db._lock:
        con = _con()
        if not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
            raise ValueError("No such CD")
        con.execute("INSERT OR IGNORE INTO bonus_status(cd_id, store, item) VALUES (?, ?, ?)", (cd_id, store, item))
        con.execute("UPDATE bonus_status SET status = ? WHERE cd_id = ? AND store = ? AND item = ?",
                    ("have" if flag else "", cd_id, store, item))
        con.commit()
    return {"ok": True}
