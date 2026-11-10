"""The phone's side of the Diary (the PC's is core/diary.py).

Sessions are kept here with the phone's own cds.id on their items. One written or edited on the phone is
marked dirty and goes to the PC with the next sync (store.pending), its items carrying the PC's ids. The PC
answers with every session changed there since the last sync; the newer edit wins on both sides, and a
deleted session travels as a tombstone. The PC also sends what was played and learned each day for the last
DAYS days (diary_days), so the phone's calendar shows PC listens too; plays made on the phone and not yet in
that list come from listens_out. "Count as listened" only sets a flag here: the PC writes the listen.
"""
import json
import secrets
from datetime import datetime, timezone

from core import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_sessions (
    uid        TEXT PRIMARY KEY,
    day        TEXT NOT NULL,
    time       TEXT,
    notes      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted    INTEGER NOT NULL DEFAULT 0,
    device     TEXT NOT NULL DEFAULT 'phone',
    dirty      INTEGER NOT NULL DEFAULT 0   -- edited here, the PC hasn't had it yet
);
CREATE TABLE IF NOT EXISTS diary_items (
    uid         TEXT PRIMARY KEY,
    session_uid TEXT NOT NULL,
    pos         INTEGER NOT NULL DEFAULT 0,
    kind        TEXT NOT NULL,
    cd_id       INTEGER,                    -- the phone's cds.id
    track       TEXT,
    title       TEXT,
    stars       INTEGER,
    notes       TEXT NOT NULL DEFAULT '',
    data        TEXT NOT NULL DEFAULT '{}',
    listened    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS diary_cd_notes (  -- learning notes per CD (the phone's cds.id)
    cd_id      INTEGER PRIMARY KEY,
    notes      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    dirty      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS diary_days (     -- the PC's calendar: what was played and learned each day
    day  TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
"""
KINDS = ("cd", "track", "words", "prestudy")


def _con():
    from phone import store
    con = store._con()
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(diary_sessions)")}
    if "dirty" not in cols:
        con.execute("ALTER TABLE diary_sessions ADD COLUMN dirty INTEGER NOT NULL DEFAULT 0")
    if "end_day" not in cols:                   # an entry covers From (day) to To (end_day)
        con.execute("ALTER TABLE diary_sessions ADD COLUMN end_day TEXT")
    if "dirty" not in {r[1] for r in con.execute("PRAGMA table_info(diary_cd_notes)")}:
        con.execute("ALTER TABLE diary_cd_notes ADD COLUMN dirty INTEGER NOT NULL DEFAULT 0")
    return con


def local_day(ts):
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(ts)
    except ValueError:
        return ts[:10]
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone().date().isoformat()


def _maps(con):
    to_pc = dict(con.execute("SELECT cd_id, pc_id FROM pc_ids").fetchall())
    return to_pc, {v: k for k, v in to_pc.items()}


def _sessions(con, where, args):
    rows = con.execute(f"SELECT * FROM diary_sessions WHERE {where} ORDER BY day, COALESCE(time, ''), created_at",
                       args).fetchall()
    out = []
    for r in rows:
        items = []
        for i in con.execute("SELECT * FROM diary_items WHERE session_uid = ? ORDER BY pos", (r["uid"],)):
            it = dict(i)
            it.pop("session_uid")
            it["data"] = json.loads(it["data"] or "{}")
            it["listened"] = bool(it["listened"])
            items.append(it)
        out.append(dict(r, deleted=bool(r["deleted"]), dirty=bool(r["dirty"]), items=items))
    return out


def _write(con, s, dirty):
    end = s.get("end_day") if s.get("end_day") and s["end_day"] > s["day"] else None
    con.execute("""INSERT INTO diary_sessions(uid, day, time, notes, created_at, updated_at, deleted, device, dirty, end_day)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(uid) DO UPDATE SET day = excluded.day, time = excluded.time, notes = excluded.notes,
                     updated_at = excluded.updated_at, deleted = excluded.deleted, dirty = excluded.dirty,
                     end_day = excluded.end_day""",
                (s["uid"], s["day"], s.get("time") or None, s.get("notes") or "", s.get("created_at") or s["updated_at"],
                 s["updated_at"], 1 if s.get("deleted") else 0, s.get("device") or "phone", 1 if dirty else 0, end))
    con.execute("DELETE FROM diary_items WHERE session_uid = ?", (s["uid"],))
    for pos, it in enumerate(s.get("items") or []):
        if not isinstance(it, dict) or it.get("kind") not in KINDS:
            continue
        stars = it.get("stars")
        con.execute("""INSERT INTO diary_items(uid, session_uid, pos, kind, cd_id, track, title, stars, notes, data, listened)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (str(it.get("uid") or secrets.token_hex(8)), s["uid"], pos, it["kind"], it.get("cd_id"),
                     it.get("track") or None, it.get("title") or None,
                     int(stars) if stars and 1 <= int(stars) <= 5 else None, it.get("notes") or "",
                     json.dumps(it.get("data") or {}, ensure_ascii=False), 1 if it.get("listened") else 0))


# ---------------------------------------------------------------- the screens
def save(session):
    """A session written or edited on the phone (items carry the phone's cds.id)."""
    if not isinstance(session, dict) or not session.get("day"):
        raise ValueError("A session needs a date")
    s = dict(session, uid=str(session.get("uid") or secrets.token_hex(8)), updated_at=db.now())
    s["items"] = [dict(it, uid=str(it.get("uid") or secrets.token_hex(8))) for it in s.get("items") or []
                  if isinstance(it, dict)]
    with db._lock:
        con = _con()
        old = con.execute("SELECT created_at FROM diary_sessions WHERE uid = ?", (s["uid"],)).fetchone()
        s["created_at"] = old[0] if old else s["updated_at"]
        _write(con, s, dirty=True)
        con.commit()
    # the CD's rating follows its newest-dated rated entry straight away; the PC does the same when it gets it
    for it in s.get("items") or []:
        if it.get("kind") == "cd" and it.get("stars") and it.get("cd_id") and newest_rated(it["cd_id"]) == it.get("uid"):
            cd = db.get_cd(int(it["cd_id"]))
            if cd and cd.get("rating") != it["stars"]:
                db.update_cd(cd["id"], {"rating": int(it["stars"])})
    return get(s["uid"])


def delete(uid):
    s = get(uid)
    if not s:
        raise ValueError("No such session")
    return save(dict(s, deleted=True))


def get(uid):
    with db._lock:
        s = _sessions(_con(), "uid = ?", (uid,))
    return s[0] if s else None


def newest_rated(cd_id):
    with db._lock:
        r = _con().execute("""SELECT i.uid FROM diary_items i JOIN diary_sessions s ON s.uid = i.session_uid
                              WHERE i.cd_id = ? AND i.kind = 'cd' AND i.stars IS NOT NULL AND s.deleted = 0
                              ORDER BY s.day DESC, COALESCE(s.time, '') DESC, s.updated_at DESC LIMIT 1""",
                           (int(cd_id),)).fetchone()
    return r[0] if r else None


def for_cd(cd_id):
    with db._lock:
        rows = _con().execute("""SELECT s.uid AS session, s.day, i.kind, i.track, i.stars, i.notes
                                 FROM diary_items i JOIN diary_sessions s ON s.uid = i.session_uid
                                 WHERE i.cd_id = ? AND s.deleted = 0
                                 ORDER BY s.day DESC, COALESCE(s.time, '') DESC""", (int(cd_id),)).fetchall()
    return [dict(r) for r in rows]


def month(start, end):
    """Per day from start to end: CDs played (PC and phone), finished, learning, sessions; phone cds.id."""
    days = {}
    day = lambda d: days.setdefault(d, {"cds": [], "finished": [], "learning": [], "sessions": []})  # noqa: E731
    with db._lock:
        con = _con()
        _, to_local = _maps(con)
        for d, data in con.execute("SELECT day, data FROM diary_days WHERE day >= ? AND day <= ?", (start, end)):
            data = json.loads(data)
            x = day(d)
            for c in data.get("cds") or []:
                local = to_local.get(c["cd_id"])
                if local:
                    x["cds"].append(dict(c, cd_id=local))
            x["finished"] = [to_local[i] for i in data.get("finished") or [] if i in to_local]
            x["learning"] = [dict(l, cd_id=to_local.get(l.get("cd_id"))) for l in data.get("learning") or []]
        # the phone's own plays the PC hasn't sent back yet
        for r in con.execute("SELECT cd_id, track, heard_s, reached_end, started_at FROM listens_out "
                             "WHERE started_at >= ?", (start[:8] + "01",)):
            d = local_day(r["started_at"])
            if not d or not (start <= d <= end):
                continue
            x = day(d)
            c = next((c for c in x["cds"] if c["cd_id"] == r["cd_id"]), None)
            if not c:
                c = {"cd_id": r["cd_id"], "tracks": [], "heard_s": 0, "logged": False, "whole": False}
                x["cds"].append(c)
            t = next((t for t in c["tracks"] if t["track"] == r["track"]), None)
            if not t:
                c["tracks"].append({"track": r["track"], "played": bool(r["reached_end"]), "heard_s": r["heard_s"]})
            else:
                t["heard_s"] = max(t["heard_s"], r["heard_s"])
                t["played"] = t["played"] or bool(r["reached_end"])
        from datetime import date, timedelta
        for s in _sessions(con, "day <= ? AND COALESCE(end_day, day) >= ? AND deleted = 0", (end, start)):
            d, last = max(s["day"], start), min(s.get("end_day") or s["day"], end)
            while d <= last:                    # an entry shows on every day from From to To
                day(d)["sessions"].append(s)
                d = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    return days


def cd_page(cd_id):
    """A CD's diary entries, the words mined from it (from the PC's recent calendar) and its learning notes."""
    cd_id = int(cd_id)
    with db._lock:
        con = _con()
        to_pc, _ = _maps(con)
        pc = to_pc.get(cd_id)
        words, seen = [], set()
        if pc is not None:
            for d, data in con.execute("SELECT day, data FROM diary_days ORDER BY day DESC"):
                for l in json.loads(data).get("learning") or []:
                    if l.get("kind") == "words" and l.get("cd_id") == pc:
                        for w in l.get("words") or []:
                            if w not in seen:
                                seen.add(w)
                                words.append({"word": w, "day": d})
        n = con.execute("SELECT notes FROM diary_cd_notes WHERE cd_id = ?", (cd_id,)).fetchone()
    return {"entries": for_cd(cd_id), "words": words, "learning_notes": n[0] if n else ""}


def set_notes(cd_id, notes):
    with db._lock:
        con = _con()
        con.execute("INSERT INTO diary_cd_notes(cd_id, notes, updated_at, dirty) VALUES (?,?,?,1) ON CONFLICT(cd_id) "
                    "DO UPDATE SET notes = excluded.notes, updated_at = excluded.updated_at, dirty = 1",
                    (int(cd_id), str(notes or ""), db.now()))
        con.commit()


def get_session(uid):
    return get(uid)


# ---------------------------------------------------------------- sync
def pending(con):
    """Sessions edited here since the PC last had them, with the PC's ids on their items."""
    to_pc, _ = _maps(con)
    out = []
    for s in _sessions(con, "dirty = 1", ()):
        items = []
        for it in s["items"]:
            pc = to_pc.get(it.pop("cd_id")) if it.get("cd_id") else None
            items.append(dict(it, pc_id=pc))
        s.pop("dirty")
        out.append(dict(s, items=items))
    return out


def pending_notes(con):
    to_pc, _ = _maps(con)
    return [{"pc_id": to_pc[r[0]], "notes": r[1], "updated_at": r[2]} for r in
            con.execute("SELECT cd_id, notes, updated_at FROM diary_cd_notes WHERE dirty = 1") if r[0] in to_pc]


def notes_sent(notes):
    with db._lock:
        con = _con()
        _, to_local = _maps(con)
        for n in notes or []:
            local = to_local.get(n["pc_id"])
            if local:
                con.execute("UPDATE diary_cd_notes SET dirty = 0 WHERE cd_id = ? AND updated_at = ?", (local, n["updated_at"]))
        con.commit()


def load_notes(notes):
    """The PC's learning notes (PC ids); a newer edit here that hasn't gone yet stays."""
    with db._lock:
        con = _con()
        _, to_local = _maps(con)
        for n in notes or []:
            local = to_local.get(n.get("cd_id"))
            if not local:
                continue
            mine = con.execute("SELECT updated_at FROM diary_cd_notes WHERE cd_id = ?", (local,)).fetchone()
            if mine and mine[0] >= n["updated_at"]:
                continue
            con.execute("INSERT INTO diary_cd_notes(cd_id, notes, updated_at, dirty) VALUES (?,?,?,0) ON CONFLICT(cd_id) "
                        "DO UPDATE SET notes = excluded.notes, updated_at = excluded.updated_at, dirty = 0",
                        (local, n.get("notes") or "", n["updated_at"]))
        con.commit()


def sent(con, sessions):
    """The PC has these: they're clean unless edited again while the sync ran."""
    for s in sessions or []:
        con.execute("UPDATE diary_sessions SET dirty = 0 WHERE uid = ? AND updated_at = ?", (s["uid"], s["updated_at"]))


def load(sessions, days=None):
    """The PC's sessions changed since the last sync (PC ids on items) and its calendar of recent days."""
    n = 0
    with db._lock:
        con = _con()
        _, to_local = _maps(con)
        for s in sessions or []:
            mine = con.execute("SELECT updated_at, dirty FROM diary_sessions WHERE uid = ?", (s["uid"],)).fetchone()
            if mine and mine[0] >= s["updated_at"]:
                continue                        # ours is as new or newer (it goes to the PC next time if dirty)
            items = [dict(it, cd_id=to_local.get(it.get("cd_id"))) for it in s.get("items") or []]
            _write(con, dict(s, items=items), dirty=False)
            n += 1
        if days is not None:
            con.execute("DELETE FROM diary_days")
            con.executemany("INSERT INTO diary_days(day, data) VALUES (?, ?)",
                            [(d, json.dumps(v, ensure_ascii=False)) for d, v in days.items()])
        con.commit()
    return n
