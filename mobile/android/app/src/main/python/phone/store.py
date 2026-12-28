"""The phone's own storage (Mobile Lite M2).

The phone keeps one collection.db (core/db.py's schema, in OTOME_DATA_DIR) holding:

- The library index: a slim copy of each PC CD (titles, catalogue no., store codes,
  links, your owned/rating/notes/formats) in the ordinary `cds` table, so "already in
  library" (db.find_existing) and the Wishlist (core/pricewatch.py, keyed by cds.id) work
  unchanged. `pc_ids` maps each copy to its id on the PC. A cds row with no pc_ids entry
  is a CD added on the phone, waiting to be reviewed on the PC.
- Wishlist, Shopping list and their price history: core/pricewatch.py and core/shopping.py
  tables, used as they are.
- The outbox: what changed on the phone that the PC must hear about. Adds, edits to user
  fields (latest edit wins, per field), and removals from the Wishlist/Shopping list.
  New wishlist/shopping entries and price checks travel by timestamp, not via the outbox.

Sync itself (sending pending(), then load_index()) is M5/M7; this module is the data side.
"""
import json

from core import db, pricewatch, shopping

# What the PC sends for each library CD: enough to recognise it and to show it in a list.
INDEX_FIELDS = ("title", "title_jp", "title_romaji", "title_en", "series", "series_jp", "series_order",
                "label", "catalog_no", "jan", "release_date", "added_at", "source", "source_id",
                "source_url", "links", "cover_url", "owned", "favorite", "rating", "notes", "formats")
# What you can change on the phone (the design's quick edits).
PHONE_EDITABLE = ("owned", "favorite", "rating", "notes", "formats")

SCHEMA = """
CREATE TABLE IF NOT EXISTS pc_ids (
    cd_id INTEGER PRIMARY KEY REFERENCES cds(id) ON DELETE CASCADE,
    pc_id INTEGER NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS outbox (
    id      INTEGER PRIMARY KEY,
    kind    TEXT NOT NULL,          -- add | edit | wish_remove | shop_remove | cont_hide
    cd_id   INTEGER,                -- the phone's cds.id (add, edit)
    pc_id   INTEGER,                -- the PC's id (edit, wish_remove)
    data    TEXT NOT NULL DEFAULT '{}',
    made_at TEXT NOT NULL,
    sent_at TEXT                    -- adds stay after sending, until the PC's index brings the CD back
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_outbox_edit ON outbox(cd_id) WHERE kind = 'edit';
CREATE TABLE IF NOT EXISTS phone_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS cont_hides (       -- CDs taken off Continue listening here (the PC hears via the outbox)
    cd_id INTEGER PRIMARY KEY,              -- the phone's cds.id
    at    TEXT NOT NULL                     -- a listen after this puts the CD back on the row
);
CREATE TABLE IF NOT EXISTS listens_out (     -- stretches played on the phone, until the PC has them
    ext_id      TEXT PRIMARY KEY,
    cd_id       INTEGER NOT NULL,           -- the phone's cds.id
    track       TEXT NOT NULL,              -- the PC's path for the track (streamed and downloaded alike)
    heard_s     REAL NOT NULL DEFAULT 0,
    length_s    REAL,
    reached_end INTEGER NOT NULL DEFAULT 0,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    resume_t    REAL,
    sent_heard  REAL NOT NULL DEFAULT -1,   -- what the PC last got; the stretch is resent once it grows
    sent_end    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS listen_index (    -- each library CD's listening status, from the PC's index
    pc_id INTEGER PRIMARY KEY,
    data  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cd_flags (        -- per library CD: tagged Adult on the PC (the Diary's R18 blur)
    pc_id INTEGER PRIMARY KEY,
    adult INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS jiten_index (     -- each library CD's difficulty for the user (PC's audio/jiten.py)
    pc_id INTEGER PRIMARY KEY,
    data  TEXT NOT NULL
);
"""


def _con():
    con = db.db()
    con.executescript(SCHEMA)
    return con


def meta(key, default=None):
    with db._lock:
        row = _con().execute("SELECT value FROM phone_meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default


def _set_meta(con, key, value):
    con.execute("INSERT INTO phone_meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def _pc_id(con, cd_id):
    row = con.execute("SELECT pc_id FROM pc_ids WHERE cd_id = ?", (cd_id,)).fetchone()
    return row[0] if row else None


def _outbox(con, kind, cd_id=None, pc_id=None, data=None):
    con.execute("INSERT INTO outbox(kind, cd_id, pc_id, data, made_at) VALUES (?, ?, ?, ?, ?)",
                (kind, cd_id, pc_id, json.dumps(data or {}, ensure_ascii=False), db.now()))


# ---------------------------------------------------------------- the library index

def load_index(rows, synced_at=None):
    """Replace the library index with the PC's list ({pc_id, **INDEX_FIELDS} per CD).

    Edits still waiting in the outbox are laid back on top, so a refresh never undoes them.
    A CD you added on the phone that the PC now has is adopted (keeping its wishlist entry)
    and its add leaves the outbox. CDs the PC no longer has are removed.
    """
    counts = {"added": 0, "updated": 0, "adopted": 0, "removed": 0}
    with db._lock:
        con = _con()
        have = dict(con.execute("SELECT pc_id, cd_id FROM pc_ids").fetchall())
        mapped = set(have.values())
        # copies whose PC id isn't in this list: the CD was deleted on the PC, re-added there under a new
        # id, or the phone was paired to another PC (the demo one). A matching CD in the list takes them over.
        listed = {int(row["pc_id"]) for row in rows}
        stale = {cd_id for pc_id, cd_id in have.items() if pc_id not in listed}
        pending = {r[0]: json.loads(r[1]) for r in
                   con.execute("SELECT cd_id, data FROM outbox WHERE kind = 'edit'").fetchall()}
        seen = set()
        for row in rows:
            pc_id = int(row["pc_id"])
            seen.add(pc_id)
            data = {f: row[f] for f in INDEX_FIELDS if f in row}
            cd_id = have.get(pc_id)
            if cd_id is None:
                local = db.find_existing(data)
                if local and local not in mapped:           # added on the phone; the PC has it now
                    cd_id = local
                    con.execute("DELETE FROM outbox WHERE kind = 'add' AND cd_id = ?", (cd_id,))
                    counts["adopted"] += 1
                elif local in stale:                        # the same CD under its new PC id
                    cd_id = local
                    stale.discard(local)
                    con.execute("UPDATE outbox SET pc_id = ? WHERE cd_id = ?", (pc_id, cd_id))
                    counts["adopted"] += 1
            elif stale:
                local = db.find_existing(data)
                if local != cd_id and local in stale:       # this id was another CD before (another PC);
                    stale.discard(local)                    # this CD's own copy is here, and the old one goes
                    stale.add(cd_id)
                    cd_id = local
                    con.execute("UPDATE outbox SET pc_id = ? WHERE cd_id = ?", (pc_id, cd_id))
                    counts["adopted"] += 1
            for f, (value, _ts) in pending.get(cd_id, {}).items():
                data[f] = value
            if cd_id is None:
                cd_id = db.insert_cd(data)
                counts["added"] += 1
            else:
                db.update_cd(cd_id, data)
                counts["updated"] += 1
            if data.get("added_at"):          # keep the PC's added date for "Newest added" sorting
                con.execute("UPDATE cds SET added_at = ? WHERE id = ?", (data["added_at"], cd_id))
            con.execute("INSERT OR REPLACE INTO pc_ids(cd_id, pc_id) VALUES (?, ?)", (cd_id, pc_id))
            mapped.add(cd_id)
            if row.get("listen"):
                con.execute("INSERT OR REPLACE INTO listen_index(pc_id, data) VALUES (?, ?)",
                            (pc_id, json.dumps(row["listen"], ensure_ascii=False)))
            else:
                con.execute("DELETE FROM listen_index WHERE pc_id = ?", (pc_id,))
            con.execute("INSERT OR REPLACE INTO cd_flags(pc_id, adult) VALUES (?, ?)",
                        (pc_id, 1 if row.get("adult") else 0))
            if row.get("jiten"):
                con.execute("INSERT OR REPLACE INTO jiten_index(pc_id, data) VALUES (?, ?)",
                            (pc_id, json.dumps(row["jiten"], ensure_ascii=False)))
            else:
                con.execute("DELETE FROM jiten_index WHERE pc_id = ?", (pc_id,))
        gone = sorted(stale)
        for cd_id in gone:
            con.execute("DELETE FROM outbox WHERE cd_id = ?", (cd_id,))
        con.commit()
    for cd_id in gone:
        db.delete_cd(cd_id)
    counts["removed"] = len(gone)
    with db._lock:
        con = _con()
        _set_meta(con, "index_synced_at", synced_at or db.now())
        con.commit()
    return counts


def load_lists(lists, sent_at):
    """Mirror the PC's Wishlist and Shopping list (core/mobile_sync.lists), after load_index.

    The PC applied this phone's own changes first, so its lists are the whole truth: entries
    the PC doesn't have were removed there and leave here too. Kept anyway: CDs added on the
    phone that wait for review, and entries made after sent_at (during the sync itself).
    The PC's "≤ your ¥" targets win (the phone can't change them); a store's latest reading
    is whichever side checked it last; price history is merged."""
    counts = {"wish_added": 0, "wish_removed": 0, "shop_added": 0, "shop_removed": 0, "prices": 0}
    with db._lock:
        con = _con()
        pricewatch._con()
        shopping._con()
        local = dict(con.execute("SELECT pc_id, cd_id FROM pc_ids").fetchall())
        cd = lambda r: local.get(int(r["pc_id"]))  # noqa: E731

        wish = {cd(w): w for w in lists.get("wishlist") or [] if cd(w)}
        for cd_id, added in con.execute("SELECT cd_id, added_at FROM wishlist").fetchall():
            if cd_id not in wish and _pc_id(con, cd_id) is not None and (added or "") < sent_at:
                for table in ("wish_offers", "wish_links", "wishlist"):
                    con.execute(f"DELETE FROM {table} WHERE cd_id = ?", (cd_id,))
                counts["wish_removed"] += 1
        for cd_id, w in wish.items():
            if con.execute("INSERT OR IGNORE INTO wishlist(cd_id, max_price, added_at, checked_at) VALUES (?,?,?,?)",
                           (cd_id, w.get("max_price") or 0, w.get("added_at"), w.get("checked_at"))).rowcount:
                counts["wish_added"] += 1
            else:
                con.execute("UPDATE wishlist SET max_price = ?, checked_at = MAX(COALESCE(checked_at, ''), ?) "
                            "WHERE cd_id = ?", (w.get("max_price") or 0, w.get("checked_at") or "", cd_id))
        for r in lists.get("wish_links") or []:
            if cd(r) in wish:
                con.execute("INSERT OR REPLACE INTO wish_links(cd_id, store, url) VALUES (?,?,?)",
                            (cd(r), r["store"], r["url"]))
        for r in lists.get("wish_offers") or []:
            if cd(r) not in wish:
                continue
            mine = con.execute("SELECT checked_at FROM wish_offers WHERE cd_id = ? AND store = ?",
                               (cd(r), r["store"])).fetchone()
            if not mine or (r.get("checked_at") or "") > (mine[0] or ""):
                con.execute("INSERT OR REPLACE INTO wish_offers(cd_id, store, price, list_price, pct, ends, in_stock, "
                            "error, checked_at) VALUES (?,?,?,?,?,?,?,?,?)",
                            (cd(r), r["store"], r.get("price"), r.get("list_price"), r.get("pct") or 0, r.get("ends"),
                             r.get("in_stock"), r.get("error"), r.get("checked_at")))
        for r in lists.get("price_log") or []:
            if cd(r) in wish and not con.execute("SELECT 1 FROM price_log WHERE cd_id = ? AND store = ? AND seen_at = ?",
                                                 (cd(r), r["store"], r.get("seen_at"))).fetchone():
                con.execute("INSERT INTO price_log(cd_id, store, price, list_price, pct, seen_at) VALUES (?,?,?,?,?,?)",
                            (cd(r), r["store"], r["price"], r.get("list_price"), r.get("pct") or 0, r.get("seen_at")))
                counts["prices"] += 1

        shop = {i["url"]: i for i in lists.get("shop_items") or []}
        for item_id, url, added in con.execute("SELECT id, url, added_at FROM shop_items").fetchall():
            if url not in shop and (added or "") < sent_at:
                con.execute("DELETE FROM shop_log WHERE item_id = ?", (item_id,))
                con.execute("DELETE FROM shop_items WHERE id = ?", (item_id,))
                counts["shop_removed"] += 1
        live = ("price", "list_price", "pct", "ends", "in_stock", "error", "checked_at")
        for url, i in shop.items():
            mine = con.execute("SELECT id, checked_at FROM shop_items WHERE url = ?", (url,)).fetchone()
            if not mine:
                con.execute("INSERT INTO shop_items(store, url, title, cover_url, maker, note, max_price, price, "
                            "list_price, pct, ends, in_stock, error, added_at, checked_at) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (i["store"], url, i.get("title"), i.get("cover_url"), i.get("maker"), i.get("note") or "",
                             i.get("max_price") or 0, *[i.get(f) for f in live[:-1]], i.get("added_at"),
                             i.get("checked_at")))
                counts["shop_added"] += 1
                continue
            con.execute("UPDATE shop_items SET title = COALESCE(?, title), cover_url = COALESCE(?, cover_url), "
                        "maker = COALESCE(?, maker), note = ?, max_price = ? WHERE id = ?",
                        (i.get("title"), i.get("cover_url"), i.get("maker"), i.get("note") or "",
                         i.get("max_price") or 0, mine[0]))
            if (i.get("checked_at") or "") > (mine[1] or ""):
                con.execute(f"UPDATE shop_items SET {', '.join(f + ' = ?' for f in live)} WHERE id = ?",
                            (*[i.get(f) for f in live], mine[0]))
        ids = dict(con.execute("SELECT url, id FROM shop_items").fetchall())
        for r in lists.get("shop_log") or []:
            item_id = ids.get(r["url"])
            if item_id and not con.execute("SELECT 1 FROM shop_log WHERE item_id = ? AND seen_at = ?",
                                           (item_id, r.get("seen_at"))).fetchone():
                con.execute("INSERT INTO shop_log(item_id, price, list_price, pct, seen_at) VALUES (?,?,?,?,?)",
                            (item_id, r["price"], r.get("list_price"), r.get("pct") or 0, r.get("seen_at")))
                counts["prices"] += 1
        con.commit()
    return counts


def listen(cd_id, track, ext_id, heard_s, length_s=None, reached_end=False, started_at=None, resume_t=None):
    """Record (or grow) one stretch of the phone's Player playing a track; it goes to the PC on the next sync."""
    ts = db.now()
    with db._lock:
        con = _con()
        con.execute("""INSERT INTO listens_out(ext_id, cd_id, track, heard_s, length_s, reached_end, started_at,
                                               ended_at, resume_t) VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(ext_id) DO UPDATE SET heard_s = MAX(heard_s, excluded.heard_s),
                         length_s = COALESCE(excluded.length_s, length_s),
                         reached_end = MAX(reached_end, excluded.reached_end),
                         ended_at = excluded.ended_at, resume_t = COALESCE(excluded.resume_t, resume_t)""",
                    (str(ext_id), int(cd_id), track, float(heard_s or 0), length_s, int(bool(reached_end)),
                     started_at or ts, ts, resume_t))
        con.commit()


def listen_states():
    """The phone's cds.id -> listening summary from the last index (status, heard, total, resume…)."""
    with db._lock:
        con = _con()
        return {r[0]: json.loads(r[1]) for r in con.execute(
            "SELECT p.cd_id, l.data FROM listen_index l JOIN pc_ids p ON p.pc_id = l.pc_id")}


def local_listens():
    """The phone's cds.id -> its newest stretch played here (ended_at, track, resume_t). The PC's index only
    has these after a sync, so Continue listening lays them over it."""
    with db._lock:
        con = _con()
        out = {}
        for r in con.execute("SELECT cd_id, track, ended_at, resume_t FROM listens_out ORDER BY ended_at"):
            out[r["cd_id"]] = {"at": r["ended_at"], "track": r["track"], "t": r["resume_t"]}
        return out


def cont_hides():
    """The phone's cds.id -> when it was taken off Continue listening on this phone."""
    with db._lock:
        return dict(_con().execute("SELECT cd_id, at FROM cont_hides").fetchall())


def cont_hide(cd_id):
    """Take a CD off Continue listening; the PC does the same at the next sync (CDs added here stay phone-only)."""
    at = db.now()
    with db._lock:
        con = _con()
        con.execute("INSERT INTO cont_hides(cd_id, at) VALUES (?, ?) ON CONFLICT(cd_id) DO UPDATE SET at = excluded.at",
                    (int(cd_id), at))
        pc_id = _pc_id(con, int(cd_id))
        if pc_id is not None:
            _outbox(con, "cont_hide", cd_id=int(cd_id), pc_id=pc_id, data={"at": at})
        con.commit()
    return at


def jiten_states():
    """The phone's cds.id -> difficulty badge (label, word_cov, line_comp, new…) from the last index."""
    with db._lock:
        con = _con()
        return {r[0]: json.loads(r[1]) for r in con.execute(
            "SELECT p.cd_id, j.data FROM jiten_index j JOIN pc_ids p ON p.pc_id = j.pc_id")}


def adult_ids():
    """The phone's cds.id of every CD tagged Adult on the PC."""
    with db._lock:
        return {r[0] for r in _con().execute(
            "SELECT p.cd_id FROM cd_flags f JOIN pc_ids p ON p.pc_id = f.pc_id WHERE f.adult = 1")}


def check(record):
    """Where an imported record stands: in_library (on the PC), added_away (added here, not yet
    reviewed on the PC) or new."""
    cd_id = db.find_existing(record)
    if not cd_id:
        return {"status": "new", "cd_id": None}
    with db._lock:
        on_pc = _pc_id(_con(), cd_id) is not None
    return {"status": "in_library" if on_pc else "added_away", "cd_id": cd_id}


# ---------------------------------------------------------------- changes made on the phone

def add(record):
    """Add an imported record to the library here; it waits in the outbox for review on the PC."""
    state = check(record)
    if state["status"] != "new":
        return state
    cd_id = db.insert_cd(record)
    with db._lock:
        con = _con()
        # the importer's own record travels, so the PC imports it exactly as its own Add CD would
        _outbox(con, "add", cd_id=cd_id, data={"record": record})
        con.commit()
    return {"status": "added", "cd_id": cd_id}


def edit(cd_id, fields):
    """Change your own fields (owned, favorite, rating, notes, formats) on a CD."""
    fields = {f: v for f, v in fields.items() if f in PHONE_EDITABLE}
    if not fields:
        raise ValueError(f"Only {', '.join(PHONE_EDITABLE)} can be changed on the phone")
    if not db.get_cd(cd_id):
        raise ValueError("No such CD")
    db.update_cd(cd_id, fields)
    with db._lock:
        con = _con()
        pc_id = _pc_id(con, cd_id)
        if pc_id is not None:          # a CD added here travels whole with its add instead
            ts = db.now()
            row = con.execute("SELECT id, data FROM outbox WHERE kind = 'edit' AND cd_id = ?", (cd_id,)).fetchone()
            data = json.loads(row[1]) if row else {}
            data.update({f: [v, ts] for f, v in fields.items()})
            if row:
                con.execute("UPDATE outbox SET data = ?, made_at = ?, sent_at = NULL WHERE id = ?",
                            (json.dumps(data, ensure_ascii=False), ts, row[0]))
            else:
                _outbox(con, "edit", cd_id=cd_id, pc_id=pc_id, data=data)
        con.commit()
    return db.get_cd(cd_id)


def wish_remove(cd_id):
    pricewatch.remove(cd_id)
    with db._lock:
        con = _con()
        pc_id = _pc_id(con, cd_id)
        if pc_id is not None:
            _outbox(con, "wish_remove", cd_id=cd_id, pc_id=pc_id)
            con.commit()


def bought(cd_id):
    """"Bought it": owned, and off the wishlist."""
    edit(cd_id, {"owned": True})
    wish_remove(cd_id)


def shop_remove(item_id):
    with db._lock:
        row = shopping._con().execute("SELECT url FROM shop_items WHERE id = ?", (item_id,)).fetchone()
    shopping.remove(item_id)
    if row:
        with db._lock:
            con = _con()
            _outbox(con, "shop_remove", data={"url": row[0]})
            con.commit()


# ---------------------------------------------------------------- what the PC needs to hear

def _ref(con, cd_id):
    """How the PC finds a CD: its own id, or the phone's id for a CD added here."""
    pc_id = _pc_id(con, cd_id)
    return {"pc_id": pc_id} if pc_id is not None else {"ref": cd_id}


def pending():
    """Everything not yet sent to the PC, as one payload. ack() it once the PC has it."""
    with db._lock:
        con = _con()
        pricewatch._con()
        shopping._con()
        since = meta("synced_at") or ""
        rows = con.execute("SELECT id, kind, cd_id, pc_id, data FROM outbox WHERE sent_at IS NULL ORDER BY id").fetchall()
        out = {"since": since, "outbox_ids": [r[0] for r in rows],
               "adds": [], "edits": [], "wish_removes": [], "shop_removes": [], "cont_hides": []}
        for r in rows:
            data = json.loads(r[4])
            if r[1] == "add":
                cd = db.get_cd(r[2])
                if cd:
                    out["adds"].append({"ref": r[2], "record": data.get("record") or cd,
                                        "user": {f: cd.get(f) for f in PHONE_EDITABLE}})
            elif r[1] == "edit":
                out["edits"].append({"pc_id": r[3], "fields": data})
            elif r[1] == "wish_remove":
                out["wish_removes"].append(r[3])
            elif r[1] == "shop_remove":
                out["shop_removes"].append(data["url"])
            elif r[1] == "cont_hide":
                out["cont_hides"].append({"pc_id": r[3], "at": data.get("at")})
        links = {}
        for cd_id, store, url in con.execute("SELECT cd_id, store, url FROM wish_links").fetchall():
            links.setdefault(cd_id, []).append({"store": store, "url": url})
        out["wishlist"] = [_ref(con, r[0]) | {"max_price": r[1], "added_at": r[2], "links": links.get(r[0], [])}
                           for r in con.execute("SELECT cd_id, max_price, added_at FROM wishlist").fetchall()]
        out["price_log"] = [_ref(con, r[0]) | {"store": r[1], "price": r[2], "list_price": r[3], "pct": r[4],
                                               "seen_at": r[5]}
                            for r in con.execute("SELECT cd_id, store, price, list_price, pct, seen_at FROM price_log "
                                                 "WHERE seen_at > ? ORDER BY id", (since,)).fetchall()]
        # listening: stretches the PC hasn't had yet, or that grew since (CDs added here wait for their PC id)
        out["listens"] = []
        for r in con.execute("SELECT * FROM listens_out WHERE heard_s > sent_heard OR reached_end > sent_end"):
            pc_id = _pc_id(con, r["cd_id"])
            if pc_id is not None:
                out["listens"].append({"pc_id": pc_id, **{k: r[k] for k in (
                    "ext_id", "track", "heard_s", "length_s", "reached_end", "started_at", "ended_at", "resume_t")}})
        from phone import diary
        diary._con()
        out["diary"] = diary.pending(con)
        out["cd_notes"] = diary.pending_notes(con)
        out["shop_items"] = [dict(r) for r in con.execute(
            "SELECT store, url, title, cover_url, maker, note, max_price, added_at FROM shop_items").fetchall()]
        out["shop_log"] = [dict(r) for r in con.execute(
            "SELECT i.url, l.price, l.list_price, l.pct, l.seen_at FROM shop_log l "
            "JOIN shop_items i ON i.id = l.item_id WHERE l.seen_at > ? ORDER BY l.id", (since,)).fetchall()]
        return out


def ack(outbox_ids, synced_at=None, listens=None, diary_sessions=None):
    """The PC has a pending() payload: adds wait (sent) for their review, everything else is done.
    listens / diary_sessions: the payload's listens and diary sessions, now on the PC."""
    if not outbox_ids:
        outbox_ids = []
    with db._lock:
        con = _con()
        for r in listens or []:
            con.execute("UPDATE listens_out SET sent_heard = MAX(sent_heard, ?), sent_end = MAX(sent_end, ?) "
                        "WHERE ext_id = ?", (r["heard_s"], int(bool(r.get("reached_end"))), r["ext_id"]))
        # sent stretches are only kept a month (one still growing is resent from its own row until then)
        con.execute("DELETE FROM listens_out WHERE sent_heard >= heard_s AND sent_end >= reached_end "
                    "AND started_at < datetime('now', '-30 days')")
        if diary_sessions:
            from phone import diary
            diary._con()
            diary.sent(con, diary_sessions)
        ts = synced_at or db.now()
        marks = ",".join("?" * len(outbox_ids)) or "NULL"
        con.execute(f"UPDATE outbox SET sent_at = ? WHERE kind = 'add' AND id IN ({marks})", [ts, *outbox_ids])
        con.execute(f"DELETE FROM outbox WHERE kind != 'add' AND id IN ({marks})", outbox_ids)
        _set_meta(con, "synced_at", ts)
        con.commit()


def settle(reviewed):
    """CDs added here that the PC turned down leave the phone (accepted ones arrive with the index)."""
    dropped = []
    for r in reviewed:
        if r.get("status") != "rejected":
            continue
        with db._lock:
            con = _con()
            row = con.execute("SELECT cd_id FROM outbox WHERE kind = 'add' AND cd_id = ?", (int(r["ref"]),)).fetchone()
            if not row or _pc_id(con, row[0]) is not None:
                continue
            con.execute("DELETE FROM outbox WHERE cd_id = ?", (row[0],))
            con.commit()
        db.delete_cd(row[0])
        dropped.append(row[0])
    return dropped


def summary():
    with db._lock:
        con = _con()
        pricewatch._con()
        shopping._con()
        one = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
        return {
            "library_index": one("SELECT COUNT(*) FROM pc_ids"),
            "added_here": one("SELECT COUNT(*) FROM cds WHERE id NOT IN (SELECT cd_id FROM pc_ids)"),
            "outbox": one("SELECT COUNT(*) FROM outbox WHERE sent_at IS NULL"),
            "awaiting_review": one("SELECT COUNT(*) FROM outbox WHERE kind = 'add' AND sent_at IS NOT NULL"),
            "wishlist": one("SELECT COUNT(*) FROM wishlist"),
            "shopping": one("SELECT COUNT(*) FROM shop_items"),
            "index_synced_at": meta("index_synced_at"),
            "synced_at": meta("synced_at"),
        }
