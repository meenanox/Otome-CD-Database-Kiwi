"""Listening history: a log of track plays (PC Player and phone) and each CD's status worked out from it.

Each row of ``listens`` is one stretch of playing one track on one device: how many seconds were actually
heard (seeking over a part doesn't count), whether the track was heard far enough to count as played, and
when. Rows are only ever added (or grown while the stretch is still going), so the PC's and the phone's rows
merge without conflicts; ``(device, ext_id)`` makes a resent phone row a no-op.

A CD is **Finished** once every *story* track in its audio folder has been played: cast talks, cast
comments, free talks and similar extras are logged but don't count. Copies of a track (the same track in
another format, or with and without sound effects) count as one track. Status, progress, last listened and
the number of full passes are kept in ``listen_state`` and recomputed whenever a track is played to the end
of its rule or the user overrides the status (Mark finished / Mark unheard / Auto).

Design: docs/specs/2026-11-07-listening-history-design.md.
"""
import os
import re

from core import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS listens (
    id         INTEGER PRIMARY KEY,
    cd_id      INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    track      TEXT NOT NULL,              -- path under the CD's audio_dir; '' = Mark finished (the whole CD)
    heard_s    REAL NOT NULL DEFAULT 0,    -- seconds actually played in this stretch
    length_s   REAL,
    played     INTEGER NOT NULL DEFAULT 0, -- 1 = this stretch finished the track (see counts_as_played)
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    device     TEXT NOT NULL,              -- 'pc' or a paired phone's device id
    ext_id     TEXT NOT NULL,              -- the recorder's own id for the stretch
    UNIQUE (device, ext_id)
);
CREATE INDEX IF NOT EXISTS ix_listens_cd ON listens(cd_id, started_at);
CREATE TABLE IF NOT EXISTS listen_state (
    cd_id        INTEGER PRIMARY KEY REFERENCES cds(id) ON DELETE CASCADE,
    override     TEXT,                     -- NULL = worked out from the log; 'finished' | 'unheard'
    override_at  TEXT,                     -- 'unheard' ignores listens from before this
    status       TEXT NOT NULL DEFAULT 'unheard',   -- unheard | progress | finished
    heard        INTEGER NOT NULL DEFAULT 0,        -- story tracks played
    total        INTEGER NOT NULL DEFAULT 0,        -- story tracks in the folder (0 = not known)
    passes       INTEGER NOT NULL DEFAULT 0,        -- times listened all the way through
    first_done   TEXT,                     -- when it was first finished
    last_at      TEXT,                     -- the newest listen
    resume_track TEXT,
    resume_t     REAL,
    resume_at    TEXT,
    cont_hidden  TEXT                      -- when it was taken off Continue listening; a newer listen clears it
);
"""

STATUSES = ("unheard", "progress", "finished")
PLAYED_SHARE = 0.9          # a track heard this much counts as played…
END_SHARE = 0.6             # …or one played into its last END_S seconds with this much of it heard
END_S = 30

# cast talks and the like: logged, but a CD is finished without them (the same words scanning/folderparts.py uses)
EXTRA = re.compile(r"キャスト\s*(?:トーク|コメント)|フリー\s*トーク|アフター\s*トーク|おまけ\s*トーク|コメント"
                   r"|cast[\s_\-]*(?:talk|comment)|free[\s_\-]*talk|after[\s_\-]*talk|(?<![a-z])comments?(?![a-z])", re.I)
# with / without sound effects, in a file or folder name: dropped so both mixes are one track
_SE_WORDS = re.compile(r"(?<![a-z])(?:no|non|with|without|w/?o)?[\s_\-]*(?:sfx|se)(?:\s*(?:なし|無し|あり|有り|ver\.?))?(?![a-z])"
                       r"|効果音\s*(?:なし|無し|あり|有り)?", re.I)


def _con():
    return db.ensure_schema(SCHEMA)


def is_extra(track_path):
    """Whether a track (path under the audio folder) is a cast talk / comment rather than story."""
    return bool(EXTRA.search(track_path.replace("\\", "/")))


def unit(path):
    """Which track a path (under the CD's audio folder) is: one key for every copy of it, so the same name in another
    format or folder of formats, with or without sound effects. This, never the path itself, says whether two listens
    are of the same track: a WAV that became a FLAC keeps its history, also on a phone that still has the WAV."""
    from audio import transcribe
    folder, _, name = path.replace("\\", "/").rpartition("/")
    folder = _SE_WORDS.sub("", transcribe._format_free_folder(folder))
    name = _SE_WORDS.sub("", transcribe._base(name))
    return (re.sub(r"[\W_]+", "", folder.lower()), re.sub(r"[\W_]+", "", name.lower()))


def counts_as_played(heard_s, length_s, reached_end=False):
    if not length_s:
        return bool(reached_end)
    if heard_s >= PLAYED_SHARE * length_s:
        return True
    return bool(reached_end) and heard_s >= END_SHARE * length_s


def _folder_tracks(cd):
    """The CD's tracks as the Player lists them, or None when its folder can't be read."""
    if not cd or not cd.get("audio_dir"):
        return None
    from audio import transcribe
    try:
        return transcribe.add_lengths(cd["audio_dir"], transcribe.scan(cd["audio_dir"]))
    except (FileNotFoundError, OSError):
        return None


# ------------------------------------------------------------------ recording
def record(cd_id, track, ext_id, heard_s, length_s=None, reached_end=False, started_at=None, ended_at=None,
           device="pc", resume_t=None):
    """Save (or grow) one stretch of listening. The same (device, ext_id) sent again replaces the stretch's
    numbers with the larger ones, so the Player can send it every half minute while it plays and a phone can
    resend a row it isn't sure arrived. Returns the CD's listening summary."""
    cd_id, heard_s = int(cd_id), max(0.0, float(heard_s or 0))
    length_s = float(length_s) if length_s else None
    ts = db.now()
    with db.transaction():
        con = _con()
        if not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
            return None
        old = con.execute("SELECT heard_s, played FROM listens WHERE device = ? AND ext_id = ?",
                          (device, str(ext_id))).fetchone()
        if old:
            heard_s = max(heard_s, old["heard_s"])
        # a track resumed later finishes across stretches: count what was heard since it was last played
        before = _heard_since_played(con, cd_id, track, exclude=(device, str(ext_id)))
        played = 1 if (old and old["played"]) or counts_as_played(before + heard_s, length_s, reached_end) else 0
        con.execute("""INSERT INTO listens(cd_id, track, heard_s, length_s, played, started_at, ended_at, device, ext_id)
                       VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(device, ext_id) DO UPDATE SET heard_s = excluded.heard_s,
                         length_s = COALESCE(excluded.length_s, length_s), played = excluded.played,
                         ended_at = excluded.ended_at""",
                    (cd_id, track, heard_s, length_s, played, started_at or ts, ended_at or ts, device, str(ext_id)))
        con.execute("INSERT OR IGNORE INTO listen_state(cd_id) VALUES (?)", (cd_id,))
        con.execute("UPDATE listen_state SET last_at = MAX(COALESCE(last_at, ''), ?) WHERE cd_id = ?",
                    (ended_at or ts, cd_id))
        # playing it again (after it was taken off) puts it back on Continue listening
        con.execute("UPDATE listen_state SET cont_hidden = NULL WHERE cd_id = ? AND cont_hidden <= ?",
                    (cd_id, ended_at or ts))
        if resume_t is not None:
            _set_resume(con, cd_id, track, resume_t, ended_at or ts)
        newly = played and not (old and old["played"])
    # the folder is scanned only when a track is newly played (or the CD has never been summed up)
    out = refresh(cd_id) if newly or not old else summary(cd_id)
    return out and dict(out, played=bool(newly))


def _heard_since_played(con, cd_id, track, exclude):
    rows = con.execute("SELECT track, heard_s, played, device, ext_id FROM listens WHERE cd_id = ? "
                       "ORDER BY started_at, id", (cd_id,)).fetchall()
    total, this = 0.0, unit(track)
    for r in rows:
        if (r["device"], r["ext_id"]) == exclude or unit(r["track"]) != this:
            continue
        total = 0.0 if r["played"] else total + r["heard_s"]
    return total


def _set_resume(con, cd_id, track, t, at):
    """The newest spot wins, from whichever device it came."""
    con.execute("INSERT OR IGNORE INTO listen_state(cd_id) VALUES (?)", (cd_id,))
    con.execute("UPDATE listen_state SET resume_track = ?, resume_t = ?, resume_at = ? "
                "WHERE cd_id = ? AND COALESCE(resume_at, '') <= ?", (track, float(t), at, cd_id, at))


def set_resume(cd_id, track, t, at=None):
    with db.transaction():
        con = _con()
        if con.execute("SELECT 1 FROM cds WHERE id = ?", (int(cd_id),)).fetchone():
            _set_resume(con, int(cd_id), track, t, at or db.now())


# every place that names a track by its path under the CD's audio folder: (table, column)
TRACK_PATHS = (("listens", "track"), ("listen_state", "resume_track"), ("diary_items", "track"), ("learning_log", "track"))


def move_tracks(cd_id, moved):
    """Files in a CD's audio folder got new names: everything kept about its tracks follows. ``moved(path)`` gives a
    stored path's new one (or the same)."""
    with db.transaction():
        con = _con()
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table, col in TRACK_PATHS:
            if table not in have:       # the phone and new libraries have no diary
                continue
            for (path,) in con.execute(f"SELECT DISTINCT {col} FROM {table} WHERE cd_id = ? AND {col} != ''",
                                       (int(cd_id),)).fetchall():
                new = moved(path)
                if new != path:
                    con.execute(f"UPDATE {table} SET {col} = ? WHERE cd_id = ? AND {col} = ?", (new, int(cd_id), path))


def renamed_track(cd_id, old, new):
    """One file got a new name (WAV -> FLAC)."""
    old, new = old.replace("\\", "/"), new.replace("\\", "/")

    def moved(path):
        if path.replace("\\", "/") != old:
            return path
        return new.replace("/", "\\") if "\\" in path else new       # keep whichever separators it used
    move_tracks(cd_id, moved)


def hide_continue(cd_id, at=None):
    """Take a CD off Continue listening (PC ✕ or a phone's long-press). Its status and saved spot stay.
    Ignored when the CD was listened to at or after ``at``: that listen keeps it on the row (a tie goes to the listen,
    as it does on the phone)."""
    at = at or db.now()
    with db.transaction():
        con = _con()
        if not con.execute("SELECT 1 FROM cds WHERE id = ?", (int(cd_id),)).fetchone():
            return None
        con.execute("INSERT OR IGNORE INTO listen_state(cd_id) VALUES (?)", (int(cd_id),))
        con.execute("UPDATE listen_state SET cont_hidden = ? WHERE cd_id = ? AND COALESCE(last_at, '') < ? "
                    "AND COALESCE(cont_hidden, '') < ?", (at, int(cd_id), at, at))
    return summary(cd_id)


def set_override(cd_ids, value):
    """Mark finished / Mark unheard / back to Auto for one or more CDs. Mark finished also logs a listen
    dated now, so it counts as a pass and as "last listened"."""
    if value not in ("finished", "unheard", None, "auto"):
        raise ValueError("Status must be finished, unheard or auto")
    value = None if value == "auto" else value
    ts = db.now()
    ids = [int(i) for i in cd_ids]
    with db.transaction():
        con = _con()
        ids = [i for i in ids if con.execute("SELECT 1 FROM cds WHERE id = ?", (i,)).fetchone()]
        for i in ids:
            con.execute("INSERT OR IGNORE INTO listen_state(cd_id) VALUES (?)", (i,))
            was = con.execute("SELECT override FROM listen_state WHERE cd_id = ?", (i,)).fetchone()[0]
            if value == was:
                continue        # marking it the same way again changes nothing (and isn't another listen)
            con.execute("UPDATE listen_state SET override = ?, override_at = ? WHERE cd_id = ?",
                        (value, ts if value else None, i))
            if value == "finished":
                con.execute("INSERT OR IGNORE INTO listens(cd_id, track, heard_s, played, started_at, ended_at, device, ext_id)"
                            " VALUES (?, '', 0, 1, ?, ?, 'pc', ?)", (i, ts, ts, f"mark-{i}-{ts}"))
                con.execute("UPDATE listen_state SET last_at = ? WHERE cd_id = ?", (ts, i))
            else:
                # Auto / Mark unheard take back an earlier Mark finished; real listens stay
                con.execute("DELETE FROM listens WHERE cd_id = ? AND track = ''", (i,))
    out = {}
    for i in ids:
        # a pile of backlog CDs marked at once shouldn't scan every folder: finished needs no track count
        out[i] = refresh(i, scan=value != "finished")
    return out


# ------------------------------------------------------------------ working out the status
def compute(rows, tracks, override=None, override_at=None):
    """The status from a CD's listens (sqlite rows or dicts) and its folder tracks (None = unknown).
    Pure, so it's tested without a database."""
    rows = [dict(r) for r in rows]
    if override == "unheard" and override_at:
        rows = [r for r in rows if (r.get("started_at") or "") > override_at]
    marks = sum(1 for r in rows if r["track"] == "" and r["played"])
    story = {}
    if tracks:
        story = {unit(t["path"]): 0 for t in tracks if not is_extra(t["path"])}
        for r in rows:
            u = unit(r["track"])
            if r["played"] and u in story:
                story[u] += 1
    total = len(story)
    heard = sum(1 for n in story.values() if n)
    passes = (min(story.values()) if story else 0) + marks
    any_listen = any(r["heard_s"] > 0 or r["played"] for r in rows)
    if override == "finished":
        status = "finished"
    elif total and heard == total:
        status = "finished"
    elif marks:
        status = "finished"
    elif heard or any_listen:
        status = "progress"
    else:
        status = "unheard"
    return {"status": status, "heard": heard, "total": total, "passes": passes}


def _first_done(rows, tracks):
    """When every story track had first been played (or the first Mark finished)."""
    rows = sorted((dict(r) for r in rows if r["played"]), key=lambda r: r.get("ended_at") or r["started_at"])
    marks = [r for r in rows if r["track"] == ""]
    first_mark = (marks[0].get("ended_at") or marks[0]["started_at"]) if marks else None
    done = None
    if tracks:
        left = {unit(t["path"]) for t in tracks if not is_extra(t["path"])}
        for r in rows:
            left.discard(unit(r["track"]))
            if not left:
                done = r.get("ended_at") or r["started_at"]
                break
    return min(x for x in (done, first_mark) if x) if (done or first_mark) else None


def refresh(cd_id, scan=True):
    """Recompute one CD's cached status from its log (scanning its folder for the track list)."""
    cd = db.get_cd(int(cd_id))
    if not cd:
        return None
    tracks = _folder_tracks(cd) if scan else None
    with db.transaction():
        con = _con()
        st = con.execute("SELECT * FROM listen_state WHERE cd_id = ?", (cd["id"],)).fetchone()
        rows = con.execute("SELECT * FROM listens WHERE cd_id = ?", (cd["id"],)).fetchall()
        if tracks is None and st and st["total"]:
            # folder not read this time (or not reachable): keep the last known track count
            res = compute(rows, None, st["override"], st["override_at"])
            res["total"], res["heard"] = st["total"], st["heard"]
            if res["status"] == "progress" and st["status"] == "finished":
                res["status"] = "finished"
        else:
            res = compute(rows, tracks, st and st["override"], st and st["override_at"])
        con.execute("INSERT OR IGNORE INTO listen_state(cd_id) VALUES (?)", (cd["id"],))
        con.execute("UPDATE listen_state SET status = ?, heard = ?, total = ?, passes = ?, "
                    "first_done = COALESCE(first_done, ?) WHERE cd_id = ?",
                    (res["status"], res["heard"], res["total"], res["passes"],
                     _first_done(rows, tracks) if res["status"] == "finished" else None, cd["id"]))
    return summary(cd["id"])


def recheck():
    """Work out again the CDs whose saved status counts fewer tracks than their log has: until December 2026 a CD lost
    its progress when its WAVs were converted to FLAC. Reads only those CDs' folders. Returns their ids."""
    with db._lock:
        rows = _con().execute("""SELECT l.cd_id, l.track, s.heard FROM listens l JOIN listen_state s ON s.cd_id = l.cd_id
                                 WHERE l.played = 1 AND l.track != '' AND s.status = 'progress'
                                   AND s.override IS NULL""").fetchall()
    units, heard = {}, {}
    for r in rows:
        if not is_extra(r["track"]):
            units.setdefault(r["cd_id"], set()).add(unit(r["track"]))
            heard[r["cd_id"]] = r["heard"]
    ids = [i for i, u in units.items() if len(u) > heard[i]]
    for i in ids:
        refresh(i)
    return ids


# ------------------------------------------------------------------ reading
def _summary_row(r):
    return {"status": r["status"], "heard": r["heard"], "total": r["total"], "passes": r["passes"],
            "override": r["override"], "first_done": r["first_done"], "last_at": r["last_at"],
            "resume": {"track": r["resume_track"], "t": r["resume_t"], "at": r["resume_at"]}
            if r["resume_track"] else None, "cont_hidden": r["cont_hidden"]}


def summary(cd_id):
    with db._lock:
        r = _con().execute("SELECT * FROM listen_state WHERE cd_id = ?", (int(cd_id),)).fetchone()
    return _summary_row(r) if r else {"status": "unheard", "heard": 0, "total": 0, "passes": 0, "override": None,
                                      "first_done": None, "last_at": None, "resume": None,
                                      "cont_hidden": None}


def all_states():
    """cd id -> summary for every CD with any listening state (the rest are Unheard)."""
    with db._lock:
        return {r["cd_id"]: _summary_row(r) for r in _con().execute("SELECT * FROM listen_state")}


def attach(cds):
    """Put each CD's listening summary on it as cd["listen"] (None for Unheard with nothing logged)."""
    states = all_states()
    for cd in cds:
        cd["listen"] = states.get(cd["id"])
    return cds


def track_marks(cd_id, tracks):
    """Per track path: played (✓), share heard since it was last played (partial bar) and extra."""
    with db._lock:
        con = _con()
        st = con.execute("SELECT override, override_at FROM listen_state WHERE cd_id = ?", (int(cd_id),)).fetchone()
        rows = [dict(r) for r in con.execute("SELECT * FROM listens WHERE cd_id = ? ORDER BY started_at, id",
                                             (int(cd_id),))]
    if st and st["override"] == "unheard" and st["override_at"]:
        rows = [r for r in rows if r["started_at"] > st["override_at"]]
    units = {t["path"]: unit(t["path"]) for t in tracks}
    played, part = {}, {}
    for r in rows:
        u = unit(r["track"])
        if r["played"]:
            played[u] = played.get(u, 0) + 1
            part[u] = 0.0
        elif r["length_s"]:
            part[u] = part.get(u, 0.0) + r["heard_s"] / r["length_s"]
    out = {}
    for t in tracks:
        u = units[t["path"]]
        out[t["path"]] = {"played": played.get(u, 0), "part": round(min(part.get(u, 0.0), 0.99), 2),
                          "extra": is_extra(t["path"])}
    return out


def continue_listening(limit=-1):
    """CDs in progress and not taken off the row, the most recently listened first (all of them by default:
    a CD stays until it's finished or removed)."""
    with db._lock:
        rows = _con().execute("SELECT cd_id FROM listen_state WHERE status = 'progress' AND cont_hidden IS NULL "
                              "ORDER BY COALESCE(last_at, resume_at, '') DESC LIMIT ?", (limit,)).fetchall()
    return [r[0] for r in rows]


def last_played():
    """The CD and spot the Player should open on: the newest resume spot from any device."""
    with db._lock:
        r = _con().execute("SELECT cd_id, resume_track, resume_t, resume_at FROM listen_state "
                           "WHERE resume_track IS NOT NULL ORDER BY resume_at DESC LIMIT 1").fetchone()
    return {"cd": r[0], "path": r[1], "t": r[2], "at": r[3]} if r else None


def merge_into(con, keep_id, remove_ids):
    """Duplicates merged into one CD keep their listening history (called inside db.merge_cds's transaction).
    The kept CD's status is recomputed from the combined log the next time it's listened to or marked."""
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "listens" not in have:
        return
    for i in remove_ids:
        con.execute("UPDATE listens SET cd_id = ? WHERE cd_id = ?", (keep_id, i))
        moved = con.execute("SELECT * FROM listen_state WHERE cd_id = ?", (i,)).fetchone()
        if moved:
            con.execute("INSERT OR IGNORE INTO listen_state(cd_id) VALUES (?)", (keep_id,))
            con.execute("""UPDATE listen_state SET
                             last_at = MAX(COALESCE(last_at, ''), COALESCE(?, '')),
                             status = CASE WHEN status = 'unheard' THEN ? ELSE status END
                           WHERE cd_id = ?""", (moved["last_at"], moved["status"], keep_id))
            if moved["resume_track"]:
                _set_resume(con, keep_id, moved["resume_track"], moved["resume_t"] or 0, moved["resume_at"] or "")
            con.execute("DELETE FROM listen_state WHERE cd_id = ?", (i,))


_STATE_COLS = ("override", "override_at", "status", "heard", "total", "passes", "first_done", "last_at",
               "resume_track", "resume_t", "resume_at")
_LISTEN_COLS = ("track", "heard_s", "length_s", "played", "started_at", "ended_at", "device", "ext_id")


def export_by_cd():
    """cd id -> {"listens": [...], "state": {...}} for Maintenance → Backup (each CD carries its own)."""
    out = {}
    with db._lock:
        con = _con()
        for r in con.execute("SELECT * FROM listens"):
            out.setdefault(r["cd_id"], {"listens": [], "state": None})["listens"].append({c: r[c] for c in _LISTEN_COLS})
        for r in con.execute("SELECT * FROM listen_state"):
            out.setdefault(r["cd_id"], {"listens": [], "state": None})["state"] = {c: r[c] for c in _STATE_COLS}
    return out


def import_for_cd(cd_id, data):
    with db.transaction():
        con = _con()
        for r in data.get("listens") or []:
            if isinstance(r, dict) and r.get("device") and r.get("ext_id") and r.get("started_at"):
                con.execute(f"INSERT OR IGNORE INTO listens(cd_id, {', '.join(_LISTEN_COLS)}) "
                            f"VALUES (?, {','.join('?' * len(_LISTEN_COLS))})",
                            [cd_id] + [r.get(c) if r.get(c) is not None else (0 if c in ("heard_s", "played") else None)
                                       for c in _LISTEN_COLS])
        st = data.get("state")
        if isinstance(st, dict) and not con.execute("SELECT 1 FROM listen_state WHERE cd_id = ?", (cd_id,)).fetchone():
            con.execute(f"INSERT INTO listen_state(cd_id, {', '.join(_STATE_COLS)}) VALUES (?, {','.join('?' * len(_STATE_COLS))})",
                        [cd_id] + [st.get(c) if st.get(c) is not None else
                                   ({"status": "unheard", "heard": 0, "total": 0, "passes": 0}.get(c)) for c in _STATE_COLS])
