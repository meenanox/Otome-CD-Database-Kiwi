"""Diary: log sessions on a calendar, the learning log, and the numbers behind Summary review.

A **session** belongs to one day and holds **items**: a CD, one of its tracks, or a learning chip (words mined,
a pre-study deck), each with optional stars and notes. Sessions are written whole (items and all) and carry a
text uid and ``updated_at``, so the PC and the phone can both make them and the newer edit wins. A deleted
session stays as a tombstone so the delete reaches the other device.

The calendar itself is worked out from ``listens`` (listening history) and ``learning_log``; nothing about it
is stored. Stars given to a CD set the CD's rating when that entry is the CD's newest-dated rated one; the
entry keeps the stars it was given. "Count as listened" writes ``listens`` rows with device 'diary', dated on
the session's day, so CDs heard before the app tracked plays can be logged.

What was written is never dropped quietly: a save says which copy it started from (``base``), so an edit made
elsewhere in between comes back as a Conflict instead of being overwritten, and learning notes outlive their CD.

Design: docs/specs/2026-11-09-diary-design.md.
"""
import json
import secrets
from datetime import date, datetime, time, timedelta, timezone

from core import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_sessions (
    uid        TEXT PRIMARY KEY,
    day        TEXT NOT NULL,              -- local date 'YYYY-MM-DD'
    time       TEXT,                       -- optional 'HH:MM'
    notes      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,              -- the newer edit wins between devices
    deleted    INTEGER NOT NULL DEFAULT 0, -- tombstone, so a delete syncs
    device     TEXT NOT NULL DEFAULT 'pc'
);
CREATE INDEX IF NOT EXISTS ix_diary_sessions_day ON diary_sessions(day);
CREATE TABLE IF NOT EXISTS diary_items (
    uid         TEXT PRIMARY KEY,
    session_uid TEXT NOT NULL,
    pos         INTEGER NOT NULL DEFAULT 0,
    kind        TEXT NOT NULL,             -- cd | track | words | prestudy
    cd_id       INTEGER,                   -- no foreign key: a deleted CD's entries stay (cd_id becomes NULL)
    track       TEXT,
    title       TEXT,                      -- the CD / track title when added, shown if the CD goes away
    stars       INTEGER,                   -- 1..5, the stars given at the time
    notes       TEXT NOT NULL DEFAULT '',
    data        TEXT NOT NULL DEFAULT '{}',
    listened    INTEGER NOT NULL DEFAULT 0 -- "Count as listened" ticked
);
CREATE INDEX IF NOT EXISTS ix_diary_items_session ON diary_items(session_uid);
CREATE INDEX IF NOT EXISTS ix_diary_items_cd ON diary_items(cd_id);
CREATE TABLE IF NOT EXISTS learning_log (
    id      INTEGER PRIMARY KEY,
    at      TEXT NOT NULL,
    kind    TEXT NOT NULL,                 -- mined | prestudy
    cd_id   INTEGER,
    track   TEXT,
    word    TEXT,
    data    TEXT NOT NULL DEFAULT '{}',
    device  TEXT NOT NULL DEFAULT 'pc',
    ext_id  TEXT,
    UNIQUE (device, ext_id)
);
CREATE INDEX IF NOT EXISTS ix_learning_log_at ON learning_log(at);
CREATE TABLE IF NOT EXISTS diary_cd_notes (     -- your learning notes on a CD, kept across its entries
    cd_id      INTEGER PRIMARY KEY,             -- below 0 once the CD is deleted: the notes stay readable
    notes      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    title      TEXT                             -- the CD's title, kept when it is deleted
);
"""
SCALES = ("spice", "fluff", "angst", "comedy")     # how much you enjoyed each, 1..5, in a CD item's data

KINDS = ("cd", "track", "words", "prestudy")
DIARY_DEVICE = "diary"
FIRST_DAY = "1980-01-01"        # a date typed here is no older (Windows can't work out local times before 1970)


class Conflict(Exception):
    """What is being saved was changed somewhere else since it was read; ``current`` is the copy stored now."""

    def __init__(self, current):
        super().__init__("Changed somewhere else in the meantime")
        self.current = current


def _upgrade(con):
    # an entry can cover several days: From = day, To = end_day (added after the first release)
    if "end_day" not in {r[1] for r in con.execute("PRAGMA table_info(diary_sessions)")}:
        con.execute("ALTER TABLE diary_sessions ADD COLUMN end_day TEXT")
    if "title" not in {r[1] for r in con.execute("PRAGMA table_info(diary_cd_notes)")}:
        con.execute("ALTER TABLE diary_cd_notes ADD COLUMN title TEXT")


def _con():
    from core import listening
    listening._con()
    return db.ensure_schema(SCHEMA, _upgrade)


def new_uid():
    return secrets.token_hex(8)


# ------------------------------------------------------------------ dates
def local_day(ts):
    """The local calendar day of a stored UTC timestamp ('2026-11-09T15:30:00+00:00')."""
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(ts)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone().date().isoformat()
    except (ValueError, OSError, OverflowError):        # not a date, or one Windows has no local time for
        return ts[:10]


def _local_hhmm(ts):
    """'HH:MM' local time of a stored UTC timestamp, or None."""
    try:
        d = datetime.fromisoformat(ts)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone().strftime("%H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _utc_for(day, hhmm=None):
    """A stored timestamp for a local day (and time, noon when none): what diary-made listens are dated."""
    h, m = 12, 0
    if hhmm:
        try:
            h, m = (int(x) for x in hhmm.split(":")[:2])
        except ValueError:
            pass
    at = datetime.combine(date.fromisoformat(day), time(h, m))
    try:
        at = at.astimezone().astimezone(timezone.utc)
    except (OSError, OverflowError):
        at = at.replace(tzinfo=timezone.utc)
    return at.replace(microsecond=0).isoformat()


def _check_day(day):
    try:
        return date.fromisoformat(str(day)).isoformat()
    except ValueError:
        raise ValueError("A session needs a date like 2026-11-09")


def _typed_day(day):
    """A date given in the page. A half-typed year (0002, 0202) is refused; copies from a phone or a backup are
    never refused for their date, or they would be lost."""
    day = _check_day(day)
    if not FIRST_DAY <= day <= (date.today() + timedelta(days=366)).isoformat():
        raise ValueError(f"The year {int(day[:4])} can't be right. Use a date from {FIRST_DAY[:4]} on.")
    return day


def _stamp(old=None):
    """The time of an edit made here, always later than the copy it replaces (whose device's clock may be ahead),
    so the newer edit wins everywhere and two edits in one second can be told apart."""
    ts = db.now()
    if old and old >= ts:
        try:
            ts = (datetime.fromisoformat(old) + timedelta(seconds=1)).isoformat()
        except (ValueError, OverflowError):
            pass
    return ts


def _utc_bounds(start, end):
    """UTC strings a day either side of a local date range, to narrow a query before local_day() decides."""
    lo = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    hi = (date.fromisoformat(end) + timedelta(days=2)).isoformat()
    return lo, hi


# ------------------------------------------------------------------ sessions
def _item_row(r, listened_ids):
    it = dict(r)
    try:
        it["data"] = json.loads(it.get("data") or "{}")
    except ValueError:
        it["data"] = {}
    # the tick shows what's really in the log (Mark unheard / Auto can take a diary listen back)
    it["listened"] = bool(it["listened"]) and it["uid"] in listened_ids
    it.pop("session_uid", None)
    return it


def _listened_ids(con, item_uids):
    if not item_uids:
        return set()
    out = set()
    for r in con.execute("SELECT ext_id FROM listens WHERE device = ?", (DIARY_DEVICE,)):
        out.add(r[0].split("|", 1)[0])
    return out & set(item_uids)


def _sessions(con, where, args, with_deleted=False):
    rows = con.execute(f"SELECT * FROM diary_sessions WHERE {where}{'' if with_deleted else ' AND deleted = 0'} "
                       "ORDER BY day, COALESCE(time, ''), created_at", args).fetchall()
    if not rows:
        return []
    uids = [r["uid"] for r in rows]
    items = con.execute(f"SELECT * FROM diary_items WHERE session_uid IN ({','.join('?' * len(uids))}) "
                        "ORDER BY pos", uids).fetchall()
    heard = _listened_ids(con, [i["uid"] for i in items])
    by = {}
    for i in items:
        by.setdefault(i["session_uid"], []).append(_item_row(i, heard))
    return [dict(r, deleted=bool(r["deleted"]), items=by.get(r["uid"], [])) for r in rows]


def get_session(uid):
    with db._lock:
        s = _sessions(_con(), "uid = ?", (uid,), with_deleted=True)
    return s[0] if s else None


def save_session(data, device="pc", updated_at=None, base=None):
    """Create or replace a whole session (its items included). With ``updated_at`` (a synced copy) it only
    lands if it's newer than what's here. ``base`` is the updated_at of the copy an edit started from: when the
    stored one is another by now, nothing is saved and Conflict carries it. Returns the stored session, or None
    when an older copy lost."""
    if not isinstance(data, dict):
        raise ValueError("Bad session")
    day = _check_day(data.get("day"))
    uid = str(data.get("uid") or new_uid())[:40]
    end_given = "end_day" in data
    hhmm = (data.get("time") or "").strip()[:5] or None
    items = data.get("items") or []
    if not isinstance(items, list):
        raise ValueError("Bad session items")
    touched, rated = set(), set()
    with db.transaction():
        con = _con()
        old = con.execute("SELECT * FROM diary_sessions WHERE uid = ?", (uid,)).fetchone()
        if old and updated_at and old["updated_at"] >= updated_at:
            return None
        if old and base and old["updated_at"] != base:
            raise Conflict(get_session(uid))
        ts = updated_at or _stamp(old and old["updated_at"])
        if not updated_at and day != (old and old["day"]):
            _typed_day(day)
        old_items = {r["uid"]: dict(r) for r in con.execute("SELECT * FROM diary_items WHERE session_uid = ?", (uid,))}
        # a copy that doesn't know To (an older phone) keeps the one here
        if end_given:
            end = _check_day(data["end_day"]) if data.get("end_day") else None
            if end and not updated_at and end != (old and old["end_day"]):
                _typed_day(end)
        else:
            end = old["end_day"] if old else None
        end = end if end and end > day else None
        touched |= {r["cd_id"] for r in old_items.values() if r["cd_id"]}
        con.execute("""INSERT INTO diary_sessions(uid, day, time, notes, created_at, updated_at, deleted, device, end_day)
                       VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(uid) DO UPDATE SET day = excluded.day, time = excluded.time, notes = excluded.notes,
                         updated_at = excluded.updated_at, deleted = excluded.deleted, end_day = excluded.end_day""",
                    (uid, day, hhmm, str(data.get("notes") or ""), (old and old["created_at"]) or data.get("created_at") or ts,
                     ts, 1 if data.get("deleted") else 0, (old and old["device"]) or device, end))
        con.execute("DELETE FROM diary_items WHERE session_uid = ?", (uid,))
        keep = []
        for pos, it in enumerate(items):
            if not isinstance(it, dict) or it.get("kind") not in KINDS:
                continue
            iuid = str(it.get("uid") or new_uid())[:40]
            cd_id = int(it["cd_id"]) if it.get("cd_id") else None
            if cd_id and not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
                cd_id = None
            stars = it.get("stars")
            stars = int(stars) if stars and 1 <= int(stars) <= 5 else None
            listened = 1 if it.get("listened") and cd_id and it["kind"] in ("cd", "track") else 0
            con.execute("""INSERT INTO diary_items(uid, session_uid, pos, kind, cd_id, track, title, stars, notes, data, listened)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (iuid, uid, pos, it["kind"], cd_id, it.get("track") or None, it.get("title") or None, stars,
                         str(it.get("notes") or ""), json.dumps(it.get("data") or {}, ensure_ascii=False), listened))
            keep.append((iuid, it["kind"], cd_id, it.get("track") or "", listened))
            if stars and it["kind"] == "cd" and cd_id:
                old_it = old_items.get(iuid)
                if not old_it or old_it["stars"] != stars or (old and old["day"] != day):
                    rated.add(iuid)
            if cd_id:
                touched.add(cd_id)
        deleted = bool(data.get("deleted"))
        _sync_listens(con, uid, end or day, hhmm, [] if deleted else keep, list(old_items))
    _after_change(touched, rated)
    return get_session(uid)


def delete_session(uid):
    s = get_session(uid)
    if not s:
        raise ValueError("No such session")
    return save_session(dict(s, deleted=True))


def _sync_listens(con, session_uid, day, hhmm, items, old_item_uids):
    """Make the diary-made listens match the ticked items: added, moved to the session's day, or taken back."""
    at = _utc_for(day, hhmm)
    want = {}
    for iuid, kind, cd_id, track, listened in items:
        if listened:
            want[f"{iuid}|{track if kind == 'track' else ''}"] = (cd_id, track if kind == "track" else "")
    gone = set(old_item_uids) | {k.split("|", 1)[0] for k in want}
    for iuid in gone:
        for r in con.execute("SELECT ext_id FROM listens WHERE device = ? AND (ext_id = ? OR ext_id LIKE ?)",
                             (DIARY_DEVICE, iuid, iuid + "|%")).fetchall():
            if r[0] not in want:
                con.execute("DELETE FROM listens WHERE device = ? AND ext_id = ?", (DIARY_DEVICE, r[0]))
    for ext, (cd_id, track) in want.items():
        con.execute("""INSERT INTO listens(cd_id, track, heard_s, played, started_at, ended_at, device, ext_id)
                       VALUES (?, ?, 0, 1, ?, ?, ?, ?)
                       ON CONFLICT(device, ext_id) DO UPDATE SET cd_id = excluded.cd_id, track = excluded.track,
                         started_at = excluded.started_at, ended_at = excluded.ended_at""",
                    (cd_id, track, at, at, DIARY_DEVICE, ext))
        con.execute("INSERT OR IGNORE INTO listen_state(cd_id) VALUES (?)", (cd_id,))


def _after_change(cd_ids, rated=None):
    """Listening status and the linked rating follow a saved session."""
    from core import listening
    for cd_id in cd_ids:
        if not db.get_cd(cd_id):
            continue
        with db.transaction():
            con = _con()
            last = con.execute("SELECT MAX(started_at) FROM listens WHERE cd_id = ?", (cd_id,)).fetchone()[0]
            con.execute("UPDATE listen_state SET last_at = ? WHERE cd_id = ?", (last, cd_id))
        listening.refresh(cd_id)
        newest = newest_rated(cd_id)
        # only stars given in this save move the CD's rating, and only from its newest-dated entry: a rating
        # changed in the CD panel since then stays until a newer entry rates it again
        if newest and newest[0] in (rated or ()) and (db.get_cd(cd_id) or {}).get("rating") != newest[1]:
            db.update_cd(cd_id, {"rating": newest[1]})


def newest_rated(cd_id):
    """(item uid, stars) of the CD's newest-dated diary entry with stars, or None."""
    with db._lock:
        r = _con().execute("""SELECT i.uid, i.stars FROM diary_items i JOIN diary_sessions s ON s.uid = i.session_uid
                              WHERE i.cd_id = ? AND i.kind = 'cd' AND i.stars IS NOT NULL AND s.deleted = 0
                              ORDER BY s.day DESC, COALESCE(s.time, '') DESC, s.updated_at DESC LIMIT 1""",
                           (int(cd_id),)).fetchone()
    return (r[0], r[1]) if r else None


def for_cd(cd_id):
    """A CD's diary entries, newest first: what the CD detail panel lists (and its rating history)."""
    with db._lock:
        con = _con()
        rows = con.execute("""SELECT s.uid AS session, s.day, s.end_day, s.time, i.uid, i.kind, i.track, i.stars, i.notes, i.data
                              FROM diary_items i JOIN diary_sessions s ON s.uid = i.session_uid
                              WHERE i.cd_id = ? AND s.deleted = 0
                              ORDER BY s.day DESC, COALESCE(s.time, '') DESC""", (int(cd_id),)).fetchall()
    return [dict(r, data=json.loads(r["data"] or "{}")) for r in rows]


def cd_page(cd_id):
    """What a CD's diary page shows beside its entries: words mined from it and your learning notes."""
    cd_id = int(cd_id)
    with db._lock:
        con = _con()
        words = [dict(r) for r in con.execute(
            "SELECT at, word, track FROM learning_log WHERE cd_id = ? AND kind = 'mined' AND word IS NOT NULL "
            "ORDER BY at DESC", (cd_id,))]
        decks = [dict(r, data=json.loads(r["data"] or "{}")) for r in con.execute(
            "SELECT at, data FROM learning_log WHERE cd_id = ? AND kind = 'prestudy' ORDER BY at DESC", (cd_id,))]
        n = con.execute("SELECT notes, updated_at FROM diary_cd_notes WHERE cd_id = ?", (cd_id,)).fetchone()
    seen, uniq = set(), []
    for w in words:
        if w["word"] not in seen:
            seen.add(w["word"])
            uniq.append(dict(w, day=local_day(w["at"])))
    return {"entries": for_cd(cd_id), "words": uniq, "decks": decks,
            "learning_notes": n["notes"] if n else "", "notes_at": n["updated_at"] if n else None}


def entries():
    """Everything written in the Diary, newest first, for the Entries tab (which searches and filters it itself):
    a row per CD of each session, and the learning notes. The notes of a deleted CD are marked gone."""
    with db._lock:
        con = _con()
        rows = [dict(r) for r in con.execute(
            """SELECT s.uid AS session, s.day, s.end_day, s.notes AS session_notes, i.uid, i.kind, i.cd_id, i.track,
                      i.title, i.stars, i.notes, i.data
               FROM diary_sessions s LEFT JOIN diary_items i ON i.session_uid = s.uid AND i.kind IN ('cd', 'track')
               WHERE s.deleted = 0
               ORDER BY s.day DESC, COALESCE(s.time, '') DESC, s.created_at DESC, i.pos""")]
        learn = [dict(r) for r in con.execute("SELECT cd_id, notes, updated_at, title FROM diary_cd_notes "
                                              "WHERE TRIM(notes) != '' ORDER BY updated_at DESC")]
    for r in rows:
        try:
            r["scales"] = json.loads(r.pop("data") or "{}").get("scales") or {}
        except ValueError:
            r["scales"] = {}
    return {"entries": [r for r in rows if r["uid"] or r["session_notes"].strip()],
            "learning": [dict(r, day=local_day(r["updated_at"]), gone=r["cd_id"] < 0) for r in learn]}


def set_learning_notes(cd_id, notes, base=None):
    """Your learning notes on a CD. ``base`` is the notes' updated_at they were edited from ("" when there were
    none): anything else stored by now raises Conflict. A deleted CD's notes go by a number below 0 (see entries())."""
    cd_id = int(cd_id)
    with db.transaction():
        con = _con()
        old = con.execute("SELECT notes, updated_at FROM diary_cd_notes WHERE cd_id = ?", (cd_id,)).fetchone()
        if not (old if cd_id < 0 else con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone()):
            raise ValueError("No such CD")
        if base is not None and old and old["updated_at"] != base:
            raise Conflict(dict(old))
        ts = _stamp(old and old["updated_at"])
        con.execute("INSERT INTO diary_cd_notes(cd_id, notes, updated_at) VALUES (?,?,?) ON CONFLICT(cd_id) "
                    "DO UPDATE SET notes = excluded.notes, updated_at = excluded.updated_at",
                    (cd_id, str(notes or ""), ts))
    return ts


def _add_notes(con, cd_id, notes, title=None, at=None):
    """Learning notes joining what a CD may have already: both texts stay, the same one isn't repeated."""
    if not (notes or "").strip():
        return
    old = con.execute("SELECT notes, updated_at FROM diary_cd_notes WHERE cd_id = ?", (cd_id,)).fetchone()
    have = old["notes"] if old else ""
    if notes.strip() in have:
        return
    text = notes if not have.strip() or have.strip() in notes else f"{have.rstrip()}\n\n{notes.strip()}"
    con.execute("INSERT INTO diary_cd_notes(cd_id, notes, updated_at, title) VALUES (?,?,?,?) ON CONFLICT(cd_id) DO UPDATE "
                "SET notes = excluded.notes, updated_at = excluded.updated_at, title = COALESCE(excluded.title, title)",
                (cd_id, text, (not old and at) or _stamp(old and old["updated_at"]), title))


def learning_notes_synced(cd_id, notes, updated_at):
    """A phone's copy of a CD's learning notes: kept if it's newer than the one here."""
    with db.transaction():
        con = _con()
        if not con.execute("SELECT 1 FROM cds WHERE id = ?", (int(cd_id),)).fetchone():
            return False
        n = con.execute("""INSERT INTO diary_cd_notes(cd_id, notes, updated_at) VALUES (?,?,?) ON CONFLICT(cd_id)
                           DO UPDATE SET notes = excluded.notes, updated_at = excluded.updated_at
                           WHERE excluded.updated_at > diary_cd_notes.updated_at""",
                        (int(cd_id), str(notes or ""), updated_at)).rowcount
        return n > 0


def all_learning_notes():
    with db._lock:
        return [dict(r) for r in _con().execute("SELECT cd_id, notes, updated_at FROM diary_cd_notes WHERE cd_id > 0")]


def changed_since(since=""):
    """Every session (tombstones included) edited since ``since``: what a phone sync takes back. That very second
    counts too, since an edit can land in it after the last answer went out; the phone skips what it has."""
    with db._lock:
        return _sessions(_con(), "updated_at >= ?", (since or "",), with_deleted=True)


# ------------------------------------------------------------------ calendar
def calendar(start, end):
    """Per local day from ``start`` to ``end`` (inclusive): what was played (CDs with their tracks), CDs
    finished, learning, and sessions."""
    start, end = _check_day(start), _check_day(end)
    lo, hi = _utc_bounds(start, end)
    days = {}

    def day(d):
        return days.setdefault(d, {"cds": {}, "finished": [], "learning": [], "sessions": []})

    with db._lock:
        con = _con()
        for r in con.execute("""SELECT cd_id, track, heard_s, length_s, played, started_at, ended_at, device FROM listens
                                WHERE started_at >= ? AND started_at < ? ORDER BY started_at""", (lo, hi)):
            d = local_day(r["started_at"])
            if not (start <= d <= end):
                continue
            c = day(d)["cds"].setdefault(r["cd_id"], {"cd_id": r["cd_id"], "tracks": {}, "heard_s": 0.0,
                                                      "logged": False, "whole": False, "from": None, "to": None})
            c["heard_s"] += r["heard_s"] or 0
            if r["device"] == DIARY_DEVICE:
                c["logged"] = True
            elif r["heard_s"]:
                # the local clock times of the day's first and last real play, for "14:05 – 15:20"
                c["from"] = c["from"] or _local_hhmm(r["started_at"])
                c["to"] = _local_hhmm(r["ended_at"] or r["started_at"])
            if r["track"]:
                t = c["tracks"].setdefault(r["track"], {"track": r["track"], "played": False, "heard_s": 0.0,
                                                        "length_s": None, "phone": False})
                t["played"] = t["played"] or bool(r["played"])
                t["heard_s"] += r["heard_s"] or 0
                if r["length_s"]:
                    t["length_s"] = max(t["length_s"] or 0, r["length_s"])
                if r["device"] not in ("pc", DIARY_DEVICE):
                    t["phone"] = True
            elif r["played"]:
                c["whole"] = True
                day(d)["finished"].append(r["cd_id"])
        for r in con.execute("SELECT cd_id, first_done FROM listen_state WHERE first_done >= ? AND first_done < ?", (lo, hi)):
            d = local_day(r["first_done"])
            if start <= d <= end and r["cd_id"] not in day(d)["finished"]:
                day(d)["finished"].append(r["cd_id"])
        for r in con.execute("SELECT * FROM learning_log WHERE at >= ? AND at < ? ORDER BY at", (lo, hi)):
            d = local_day(r["at"])
            if start <= d <= end:
                _add_learning(day(d)["learning"], r)
        for s in _sessions(con, "day <= ? AND COALESCE(end_day, day) >= ?", (end, start)):
            d = max(s["day"], start)
            last = min(s.get("end_day") or s["day"], end)
            while d <= last:                    # an entry shows on every day from From to To
                day(d)["sessions"].append(s)
                d = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    for d in days.values():
        d["cds"] = [dict(c, tracks=list(c["tracks"].values())) for c in d["cds"].values()]
    return days


def _add_learning(chips, r):
    """Learning log rows grouped into chips: one per CD for words mined, one per pre-study deck."""
    data = json.loads(r["data"] or "{}")
    if r["kind"] == "mined":
        for c in chips:
            if c["kind"] == "words" and c["cd_id"] == r["cd_id"]:
                if r["word"] and r["word"] not in c["words"]:
                    c["words"].append(r["word"])
                return
        chips.append({"kind": "words", "cd_id": r["cd_id"], "words": [r["word"]] if r["word"] else []})
    else:
        chips.append({"kind": "prestudy", "cd_id": r["cd_id"], "deck": data.get("deck"), "cards": data.get("cards") or 0})


PHONE_DAYS = 400


def phone_days(days=PHONE_DAYS):
    """The calendar of the last ``days`` days without its sessions (they sync on their own): what the phone's
    Diary shows for plays and learning."""
    end = date.today()
    cal = calendar((end - timedelta(days=days)).isoformat(), end.isoformat())
    out = {}
    for d, x in cal.items():
        if x["cds"] or x["learning"] or x["finished"]:
            out[d] = {"cds": [{"cd_id": c["cd_id"], "logged": c["logged"],
                               "tracks": [{"track": t["track"], "played": t["played"], "heard_s": round(t["heard_s"]),
                                           "length_s": round(t["length_s"]) if t["length_s"] else None}
                                          for t in c["tracks"]]} for c in x["cds"]],
                      "finished": x["finished"], "learning": x["learning"]}
    return out


# ------------------------------------------------------------------ learning log
def log_learning(kind, cd_id=None, track=None, word=None, data=None, device="pc", ext_id=None, at=None):
    """Note a word mined or a pre-study deck made. Never raises: a log entry must never break mining."""
    try:
        with db.transaction():
            con = _con()
            con.execute("""INSERT OR IGNORE INTO learning_log(at, kind, cd_id, track, word, data, device, ext_id)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (at or db.now(), kind, int(cd_id) if cd_id else None, track, word,
                         json.dumps(data or {}, ensure_ascii=False), device, ext_id))
    except Exception:  # pragma: no cover
        pass


# ------------------------------------------------------------------ summary review
def period_bounds(kind, year, month=None):
    year = int(year)
    if kind == "year":
        return date(year, 1, 1).isoformat(), date(year, 12, 31).isoformat()
    month = int(month or 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return date(year, month, 1).isoformat(), (nxt - timedelta(days=1)).isoformat()


def summary(kind, year, month=None):
    """The numbers for Summary review. CDs come back as ids (the page has their titles, covers, series and
    cast), so series / franchise / voice tallies are made by the page."""
    if kind not in ("year", "month"):
        raise ValueError("Period must be year or month")
    start, end = period_bounds(kind, year, month)
    lo, hi = _utc_bounds(start, end)
    buckets = 12 if kind == "year" else date.fromisoformat(end).day
    bucket = (lambda d: int(d[5:7]) - 1) if kind == "year" else (lambda d: int(d[8:10]) - 1)
    finished_n, hours = [0] * buckets, [0.0] * buckets
    finished, relistens, listened, started = [], [], set(), []
    stars, scales, reviews, words, decks, words_by_cd = {}, {}, 0, 0, 0, {}
    heard, heard_days = {}, set()
    inside = lambda d: d and start <= d <= end
    with db._lock:
        con = _con()
        first_any = {r[0]: r[1] for r in con.execute(
            "SELECT cd_id, MIN(started_at) FROM listens WHERE heard_s > 0 OR played = 1 GROUP BY cd_id")}
        first_done = {r[0]: r[1] for r in con.execute("SELECT cd_id, first_done FROM listen_state WHERE first_done IS NOT NULL")}
        done_days = {}
        for r in con.execute("SELECT cd_id, track, heard_s, played, started_at, device FROM listens "
                             "WHERE started_at >= ? AND started_at < ?", (lo, hi)):
            d = local_day(r["started_at"])
            if not inside(d):
                continue
            listened.add(r["cd_id"])
            if r["device"] != DIARY_DEVICE:
                hours[bucket(d)] += (r["heard_s"] or 0) / 3600
                if r["heard_s"]:
                    heard[r["cd_id"]] = heard.get(r["cd_id"], 0) + r["heard_s"]
                    heard_days.add(d)
            if r["track"] == "" and r["played"]:
                done_days.setdefault(r["cd_id"], d)
        for cd_id, ts in first_done.items():
            d = local_day(ts)
            if inside(d):
                done_days[cd_id] = min(done_days.get(cd_id, d), d)
        for cd_id, d in sorted(done_days.items(), key=lambda x: x[1]):
            finished.append(cd_id)
            finished_n[bucket(d)] += 1
            if first_done.get(cd_id) and local_day(first_done[cd_id]) < start:
                relistens.append(cd_id)
        for cd_id, ts in first_any.items():
            if inside(local_day(ts)):
                started.append(cd_id)
        for r in con.execute("""SELECT i.cd_id, i.kind, i.stars, i.notes, i.data, s.day FROM diary_items i
                                JOIN diary_sessions s ON s.uid = i.session_uid
                                WHERE s.deleted = 0 AND s.day >= ? AND s.day <= ?
                                ORDER BY s.day, COALESCE(s.time, '')""", (start, end)):
            if r["stars"] or (r["notes"] or "").strip():
                reviews += 1
            if r["stars"] and r["cd_id"] and r["kind"] == "cd":
                stars[r["cd_id"]] = r["stars"]          # the period's newest stars per CD
            given = {k: v for k, v in (json.loads(r["data"] or "{}").get("scales") or {}).items() if k in SCALES and v}
            if given and r["cd_id"]:
                scales[r["cd_id"]] = given
        for r in con.execute("SELECT * FROM learning_log WHERE at >= ? AND at < ?", (lo, hi)):
            if not inside(local_day(r["at"])):
                continue
            if r["kind"] == "mined":
                words += 1
                if r["cd_id"]:
                    words_by_cd[r["cd_id"]] = words_by_cd.get(r["cd_id"], 0) + 1
            else:
                decks += 1
    return {"kind": kind, "start": start, "end": end,
            "finished": finished, "relistens": relistens, "started": started, "listened": sorted(listened),
            "hours": round(sum(hours), 2), "by_bucket": {"finished": finished_n, "hours": [round(h, 2) for h in hours]},
            "hours_by_cd": {str(k): round(v / 3600, 2) for k, v in heard.items()}, "days_heard": len(heard_days),
            "stars": {str(k): v for k, v in stars.items()}, "scales": {str(k): v for k, v in scales.items()}, "reviews": reviews,
            "words": words, "decks": decks, "words_by_cd": {str(k): v for k, v in words_by_cd.items()}}


def months():
    """The months ('2026-11') with any listening, diary or learning data, newest first."""
    out = set()
    with db._lock:
        con = _con()
        for sql in ("SELECT DISTINCT substr(started_at, 1, 13) FROM listens", "SELECT DISTINCT substr(at, 1, 13) FROM learning_log"):
            out |= {local_day(h + ":00:00+00:00")[:7] for (h,) in con.execute(sql) if h}
        for r in con.execute("SELECT DISTINCT day, end_day FROM diary_sessions WHERE deleted = 0"):
            out |= {d[:7] for d in r if d}
    return sorted((m for m in out if m >= FIRST_DAY[:7]), reverse=True)


def periods():
    """The years with any listening, diary or learning data (newest first), for the pickers."""
    return sorted({int(m[:4]) for m in months()} | {date.today().year}, reverse=True)


# ------------------------------------------------------------------ CDs going away, backup
def cd_deleted(con, cd_id):
    """A deleted CD's diary entries stay, keeping their title snapshot, and so do your learning notes on it
    (called inside db.delete_cd)."""
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "diary_items" in have:
        for r in con.execute("SELECT uid FROM diary_items WHERE cd_id = ? AND title IS NULL", (cd_id,)).fetchall():
            t = con.execute("SELECT title FROM cds WHERE id = ?", (cd_id,)).fetchone()
            con.execute("UPDATE diary_items SET title = ? WHERE uid = ?", (t and t[0], r[0]))
        con.execute("UPDATE diary_items SET cd_id = NULL WHERE cd_id = ?", (cd_id,))
    if "learning_log" in have:
        con.execute("UPDATE learning_log SET cd_id = NULL WHERE cd_id = ?", (cd_id,))
    if "diary_cd_notes" in have:
        _con()          # an older library's table may lack the title
        n = con.execute("SELECT n.notes, n.updated_at, c.title FROM diary_cd_notes n LEFT JOIN cds c ON c.id = n.cd_id "
                        "WHERE n.cd_id = ?", (cd_id,)).fetchone()
        if n:
            kept = con.execute("SELECT title FROM diary_cd_notes WHERE cd_id = ?", (-cd_id,)).fetchone()
            key = -cd_id
            if kept and kept["title"] != n["title"]:            # an earlier CD's, which had this id before it
                key = con.execute("SELECT MIN(cd_id) FROM diary_cd_notes").fetchone()[0] - 1
            _add_notes(con, key, n["notes"], n["title"], n["updated_at"])
            con.execute("DELETE FROM diary_cd_notes WHERE cd_id = ?", (cd_id,))


def cd_restored(con, cd_id):
    """The CD is back with its learning notes: the copy kept in case it stayed away can go."""
    if con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'diary_cd_notes'").fetchone():
        con.execute("DELETE FROM diary_cd_notes WHERE cd_id < 0 AND title = (SELECT title FROM cds WHERE id = ?) AND notes IN "
                    "(SELECT notes FROM diary_cd_notes WHERE cd_id = ?)", (cd_id, cd_id))


def merge_into(con, keep_id, remove_ids):
    """Duplicates merged into one CD: their diary entries and learning move to the kept CD."""
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for i in remove_ids:
        if "diary_items" in have:
            con.execute("UPDATE diary_items SET cd_id = ? WHERE cd_id = ?", (keep_id, i))
        if "learning_log" in have:
            con.execute("UPDATE learning_log SET cd_id = ? WHERE cd_id = ?", (keep_id, i))
        if "diary_cd_notes" in have:
            n = con.execute("SELECT notes, updated_at FROM diary_cd_notes WHERE cd_id = ?", (i,)).fetchone()
            if n:                               # both CDs' learning notes stay
                _con()
                _add_notes(con, keep_id, n["notes"], at=n["updated_at"])
                con.execute("DELETE FROM diary_cd_notes WHERE cd_id = ?", (i,))


def export_all():
    """Every session (with items) and the learning log, for Maintenance → Backup's JSON file.
    CDs are named by their backup position-independent keys: id plus title, remapped on import."""
    with db._lock:
        con = _con()
        sessions = _sessions(con, "1 = 1", (), with_deleted=True)
        log = [dict(r) for r in con.execute("SELECT * FROM learning_log ORDER BY id")]
        notes = [dict(r) for r in con.execute("SELECT * FROM diary_cd_notes")]
    for s in sessions:
        for it in s["items"]:
            it["listened"] = bool(it["listened"])
    return {"sessions": sessions, "learning": log, "cd_notes": notes}


def import_all(data, id_map):
    """Put a backup's diary back. ``id_map`` maps the backup's CD ids to this library's; sessions already here
    keep whichever copy was edited last, learning rows already here are skipped."""
    if not isinstance(data, dict):
        return {"sessions": 0}
    n = 0
    for s in data.get("sessions") or []:
        if not isinstance(s, dict) or not s.get("uid") or not s.get("day"):
            continue
        s = dict(s, items=[dict(it, cd_id=id_map.get(it.get("cd_id"))) for it in s.get("items") or [] if isinstance(it, dict)])
        try:
            if save_session(s, s.get("device") or "pc", s.get("updated_at") or db.now()):
                n += 1
        except ValueError:
            continue
    for r in data.get("learning") or []:
        if isinstance(r, dict) and r.get("at") and r.get("kind"):
            data_ = r.get("data")
            log_learning(r["kind"], id_map.get(r.get("cd_id")), r.get("track"), r.get("word"),
                         json.loads(data_) if isinstance(data_, str) else data_, r.get("device") or "pc",
                         r.get("ext_id") or f"backup-{r.get('id')}-{r['at']}", r["at"])
    for r in data.get("cd_notes") or []:
        if not isinstance(r, dict) or not r.get("notes") or not r.get("cd_id"):
            continue
        cd = r["cd_id"] if r["cd_id"] < 0 else id_map.get(r["cd_id"])       # below 0: a deleted CD's
        if cd:
            with db.transaction():
                con = _con()
                con.execute("INSERT OR IGNORE INTO diary_cd_notes(cd_id, notes, updated_at, title) VALUES (?,?,?,?)",
                            (cd, r["notes"], r.get("updated_at") or db.now(), r.get("title")))
    return {"sessions": n}
