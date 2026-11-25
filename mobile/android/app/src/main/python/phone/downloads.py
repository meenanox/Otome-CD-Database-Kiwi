"""Offline albums: tracks copied from the PC into Download/OtomePlayer on the phone.
(docs/specs/2026-11-06-mobile-offline-albums-design.md)

The phone keeps its own record of every file it copied, so the Player knows what plays without
the PC. The files themselves are written by the app (MainActivity.saveFile) through Android's
Downloads store; this module decides what to fetch, in what order, and remembers the result.

Each track brings its subtitle files (saved beside it, for any player) and, for read-along in
this app, the transcript's lines as the PC reads them (stored here, so nothing is parsed offline).
"""
import json
import os
import re

from core import db
from phone import pc, store

SCHEMA = """
CREATE TABLE IF NOT EXISTS dl_cds (
    cd_id   INTEGER PRIMARY KEY REFERENCES cds(id) ON DELETE CASCADE,
    pc_id   INTEGER NOT NULL,
    folder  TEXT NOT NULL UNIQUE,            -- Download/OtomePlayer/<folder>
    title   TEXT,
    added_at TEXT
);
CREATE TABLE IF NOT EXISTS dl_files (
    id         INTEGER PRIMARY KEY,
    cd_id      INTEGER NOT NULL REFERENCES dl_cds(cd_id) ON DELETE CASCADE,
    track      TEXT NOT NULL,                -- the track's path on the PC (also for its subtitles)
    kind       TEXT NOT NULL,                -- audio | sub
    source     TEXT NOT NULL,                -- the file's path on the PC
    mode       TEXT NOT NULL,                -- phone | original
    filename   TEXT NOT NULL,
    mime       TEXT,
    name       TEXT,                         -- the track's name as the Player shows it
    length     REAL,
    size       INTEGER,
    uri        TEXT,                         -- where it's saved on the phone
    status     TEXT NOT NULL DEFAULT 'queued',   -- queued | done | failed
    error      TEXT,
    segments   TEXT,                         -- read-along lines (audio rows), JSON
    UNIQUE (cd_id, track, kind, source)
);
"""
# added after the first release: phones that already have the table get the columns here
LATER_COLUMNS = (
    ("translation", "TEXT"),                 # the English subtitle file the PC's Player pairs with it
    ("segments_en", "TEXT"),                 # its lines, JSON (audio rows)
    ("summary", "TEXT"),                     # the track summary (summarize.py), JSON
    ("stamp", "TEXT"),                       # sub rows: the PC file's change stamp when copied;
                                             # audio rows: which subtitles (and versions) its lines came from
)
AUDIO_MIME = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".m4b": "audio/mp4", ".aac": "audio/aac",
              ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav",
              ".flac": "audio/flac", ".webm": "audio/webm", ".mp4": "video/mp4", ".m4v": "video/mp4"}
SUB_MIME = {".srt": "application/x-subrip", ".vtt": "text/vtt"}


def _con():
    con = store._con()
    con.executescript(SCHEMA)
    have = {r[1] for r in con.execute("PRAGMA table_info(dl_files)")}
    for name, kind in LATER_COLUMNS:
        if name not in have:
            con.execute(f"ALTER TABLE dl_files ADD COLUMN {name} {kind}")
    return con


def clean_name(text):
    """A file or folder name every phone and PC accepts."""
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", text or "").strip(" .")
    return re.sub(r"\s+", " ", text)[:120] or "CD"


# ---------------------------------------------------------------- planning (at home)

def plan(cd_id):
    """The PC's list of what this CD would copy, with what's already on the phone ticked off."""
    pc_id = pc.pc_id(cd_id)
    if pc_id is None:
        raise ValueError("Add this CD on the PC first; only library CDs can be copied")
    out = pc.call(f"/mobile/download-plan/{pc_id}", timeout=pc.SLOW)
    with db._lock:
        have = {r[0]: r[1] for r in _con().execute(
            "SELECT track, status FROM dl_files WHERE cd_id = ? AND kind = 'audio'", (cd_id,))}
    for t in out["tracks"]:
        t["on_phone"] = have.get(t["path"])
    out["mode"] = store.meta("dl_mode") or ("phone" if out.get("ffmpeg") else "original")
    return out


def queue(cd_id, paths, mode):
    """Queue the chosen tracks (and their subtitle files) of one CD for copying."""
    if mode not in ("phone", "original"):
        raise ValueError("Pick Phone copy or Original")
    p = plan(cd_id)
    if mode == "phone" and not p.get("ffmpeg"):
        raise ValueError("Phone copies need FFmpeg on the PC; choose Original, or add FFmpeg there")
    chosen = [t for t in p["tracks"] if t["path"] in set(paths)]
    if not chosen:
        raise ValueError("Tick at least one track")
    with db._lock:
        con = _con()
        store._set_meta(con, "dl_mode", mode)
        row = con.execute("SELECT folder FROM dl_cds WHERE cd_id = ?", (cd_id,)).fetchone()
        if not row:
            folder, n = clean_name(p.get("title")), 1
            while con.execute("SELECT 1 FROM dl_cds WHERE folder = ?", (folder,)).fetchone():
                n += 1
                folder = f"{clean_name(p.get('title'))} ({n})"
            con.execute("INSERT INTO dl_cds(cd_id, pc_id, folder, title, added_at) VALUES (?,?,?,?,?)",
                        (cd_id, pc.pc_id(cd_id), folder, p.get("title"), db.now()))
        added = 0
        for t in chosen:
            # formats the phone can't play always come down as phone copies
            track_mode = "phone" if (mode == "phone" or not t["playable"]) else "original"
            stem, ext = os.path.splitext(t["name"])
            ext = ".opus" if track_mode == "phone" else ext.lower()
            files = [("audio", t["path"], clean_name(stem) + ext, AUDIO_MIME.get(ext, "application/octet-stream"),
                      t["size_phone"] if track_mode == "phone" else t["size_original"])]
            # a subtitle type Android won't rename: "text/plain" would save "01.srt" as "01.srt.txt"
            files += [("sub", s, clean_name(os.path.basename(s)), SUB_MIME.get(os.path.splitext(s)[1].lower(),
                                                                                "application/octet-stream"), None)
                      for s in t["subtitles"]]
            summary = json.dumps(t["summary"], ensure_ascii=False) if t.get("summary") else None
            stamps = t.get("stamps") or {}
            for kind, source, filename, mime, size in files:
                audio = kind == "audio"
                cur = con.execute(
                    """INSERT INTO dl_files(cd_id, track, kind, source, mode, filename, mime, name, length, size,
                                            translation, summary, stamp)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(cd_id, track, kind, source) DO UPDATE SET
                         status = CASE WHEN dl_files.status = 'done' AND dl_files.mode = excluded.mode
                                       THEN 'done' ELSE 'queued' END,
                         stamp = CASE WHEN dl_files.status = 'done' AND dl_files.mode = excluded.mode
                                      THEN dl_files.stamp ELSE excluded.stamp END,
                         mode = excluded.mode, filename = excluded.filename, mime = excluded.mime,
                         translation = excluded.translation, summary = excluded.summary,
                         error = NULL""",
                    (cd_id, t["path"], kind, source, track_mode, filename, mime, t["name"], t.get("length"), size,
                     t.get("translation") if audio else None, summary if audio else None,
                     _lines_key(t) if audio else stamps.get(source)))
                added += cur.rowcount
        con.commit()
    return status()


# ---------------------------------------------------------------- the copying itself

def next_file():
    """The next file to copy, with where it comes from and where it goes; None when all are done."""
    with db._lock:
        row = _con().execute(
            """SELECT f.id, f.cd_id, f.kind, f.source, f.mode, f.filename, f.mime, f.name, c.pc_id, c.folder
               FROM dl_files f JOIN dl_cds c ON c.cd_id = f.cd_id
               WHERE f.status = 'queued' ORDER BY f.cd_id, f.track, f.kind, f.id LIMIT 1""").fetchone()
    if not row:
        return None
    from urllib.parse import quote
    url = f"{pc.media_base()}/file/{row['pc_id']}?path={quote(row['source'])}&as={row['mode']}"
    return {"id": row["id"], "url": url, "folder": "OtomePlayer/" + row["folder"], "filename": row["filename"],
            "mime": row["mime"], "name": row["name"], "kind": row["kind"]}


def done(id, uri, size):
    """A file is saved on the phone; an audio file also gets its read-along lines from the PC."""
    with db._lock:
        con = _con()
        row = con.execute("SELECT * FROM dl_files WHERE id = ?", (int(id),)).fetchone()
    if not row:
        return status()
    segments = segments_en = None
    if row["kind"] == "audio":
        segments = _lines(row, _transcript_for(row))
        segments_en = _lines(row, _translation_for(row))
    with db._lock:
        con = _con()
        con.execute("UPDATE dl_files SET status = 'done', uri = ?, size = ?, error = NULL, "
                    "segments = COALESCE(?, segments), segments_en = COALESCE(?, segments_en) WHERE id = ?",
                    (uri, int(size or 0), segments, segments_en, int(id)))
        con.commit()
    return status()


def _lines(row, path):
    """A subtitle file's lines as the PC reads them, JSON; None when there's none or the PC can't say."""
    if not path:
        return None
    try:
        from urllib.parse import quote
        pc_id = pc.pc_id(row["cd_id"])
        return json.dumps(pc.call(f"/mobile/transcript/{pc_id}?path={quote(path)}",
                                  timeout=pc.SLOW)["segments"], ensure_ascii=False)
    except Exception:
        return None           # the track still plays; read-along comes with the next copy


def _translation_for(row):
    """The English subtitles the PC's Player pairs with this track (only when they were copied too)."""
    en = row["translation"] if "translation" in row.keys() else None
    if not en:
        return None
    with db._lock:
        copied = _con().execute("SELECT 1 FROM dl_files WHERE cd_id = ? AND track = ? AND kind = 'sub' AND source = ?",
                                (row["cd_id"], row["track"], en)).fetchone()
    return en if copied else None


def _transcript_for(row):
    """The transcript the PC's Player uses for this track: the first subtitle file that isn't a translation."""
    with db._lock:
        subs = [r[0] for r in _con().execute(
            "SELECT source FROM dl_files WHERE cd_id = ? AND track = ? AND kind = 'sub' ORDER BY id",
            (row["cd_id"], row["track"]))]
    plain = [s for s in subs if not re.search(r"\.(en|eng)\.\w+$", s, re.I)]
    return (plain or subs or [None])[0]


# ---------------------------------------------------------------- keeping subtitles current (at home)

def _lines_key(t):
    """Which subtitle files (and which versions of them) a track's read-along lines are read from."""
    st = t.get("stamps") or {}
    return json.dumps([t.get("transcript"), st.get(t.get("transcript")),
                       t.get("translation"), st.get(t.get("translation"))])


def refresh(cd_id):
    """At home: bring a downloaded CD's subtitles in line with the PC. Subtitle files made or edited
    on the PC since the copy are queued to copy again (the app saves over the old file), and the
    read-along lines are read again when the files they came from changed. Tracks keep playing
    from the phone either way. Returns how many things changed and how many files were queued."""
    cd_id = int(cd_id)
    with db._lock:
        audio = {r["track"]: r for r in _con().execute(
            "SELECT * FROM dl_files WHERE cd_id = ? AND kind = 'audio' AND status = 'done'", (cd_id,))}
    pc_id = pc.pc_id(cd_id) if audio else None
    if pc_id is None:
        return {"changed": 0, "queued": 0}
    listing = pc.call(f"/mobile/download-plan/{pc_id}", timeout=pc.SLOW)
    if listing.get("error"):
        return {"changed": 0, "queued": 0}
    changed = queued = 0
    for t in listing["tracks"]:
        a = audio.get(t["path"])
        if not a:
            continue
        stamps = t.get("stamps") or {}
        summary = json.dumps(t["summary"], ensure_ascii=False) if t.get("summary") else None
        with db._lock:
            con = _con()
            have = {r["source"]: r for r in con.execute(
                "SELECT id, source, status, stamp FROM dl_files WHERE cd_id = ? AND track = ? AND kind = 'sub'",
                (cd_id, t["path"]))}
            for src in t["subtitles"]:
                new, old = stamps.get(src), have.get(src)
                if not old:
                    con.execute(
                        """INSERT INTO dl_files(cd_id, track, kind, source, mode, filename, mime, name, stamp)
                           VALUES (?,?,'sub',?,?,?,?,?,?)""",
                        (cd_id, t["path"], src, a["mode"], clean_name(os.path.basename(src)),
                         SUB_MIME.get(os.path.splitext(src)[1].lower(), "application/octet-stream"), a["name"], new))
                    queued += 1
                elif new and old["stamp"] != new and old["status"] == "done":
                    con.execute("UPDATE dl_files SET status = 'queued', stamp = ?, error = NULL WHERE id = ?",
                                (new, old["id"]))
                    queued += 1
            if summary != a["summary"]:
                con.execute("UPDATE dl_files SET summary = ? WHERE id = ?", (summary, a["id"]))
                changed += 1
            con.commit()
        key = _lines_key(t)
        if key == a["stamp"] and (a["segments"] or not t.get("transcript")):
            continue
        ja = _lines(a, t.get("transcript")) if t.get("transcript") else "[]"
        en = _lines(a, t.get("translation")) if t.get("translation") else "[]"
        if ja is None or en is None:
            continue                      # the PC couldn't read one: tried again next time
        ja, en = (ja if ja != "[]" else None), (en if en != "[]" else None)
        with db._lock:
            con = _con()
            con.execute("UPDATE dl_files SET segments = ?, segments_en = ?, translation = ?, stamp = ? WHERE id = ?",
                        (ja, en, t.get("translation"), key, a["id"]))
            con.commit()
        if ja != a["segments"] or en != a["segments_en"]:
            changed += 1
    return {"changed": changed, "queued": queued}


def refresh_all():
    """refresh() for every CD with tracks on the phone (after a sync at home)."""
    out = {"changed": 0, "queued": 0}
    for cd_id in cds():
        try:
            r = refresh(cd_id)
        except Exception:
            continue                      # that CD's folder is offline on the PC: the rest still go
        out["changed"] += r["changed"]
        out["queued"] += r["queued"]
    return out


def failed(id, error):
    with db._lock:
        con = _con()
        con.execute("UPDATE dl_files SET status = 'failed', error = ? WHERE id = ?", (str(error)[:300], int(id)))
        con.commit()
    return status()


def retry():
    with db._lock:
        con = _con()
        con.execute("UPDATE dl_files SET status = 'queued', error = NULL WHERE status = 'failed'")
        con.commit()
    return status()


def status():
    with db._lock:
        r = _con().execute("""SELECT
            SUM(status = 'queued'), SUM(status = 'done'), SUM(status = 'failed'),
            SUM(CASE WHEN status = 'done' THEN size ELSE 0 END) FROM dl_files""").fetchone()
    return {"queued": r[0] or 0, "done": r[1] or 0, "failed": r[2] or 0, "bytes": r[3] or 0}


# ---------------------------------------------------------------- playing and removing

def cds():
    """CDs with at least one track on the phone: {cd_id: {tracks, bytes, folder}}."""
    with db._lock:
        rows = _con().execute("""SELECT c.cd_id, c.folder, COUNT(f.id), SUM(f.size) FROM dl_cds c
                                 JOIN dl_files f ON f.cd_id = c.cd_id AND f.kind = 'audio' AND f.status = 'done'
                                 GROUP BY c.cd_id""").fetchall()
    return {r[0]: {"folder": r[1], "tracks": r[2], "bytes": r[3] or 0} for r in rows}


def local_tracks(cd_id):
    """The CD's tracks that play from the phone, each with its saved file and read-along lines."""
    with db._lock:
        rows = _con().execute("""SELECT track, name, length, uri, segments, mode, size, segments_en, summary
                                 FROM dl_files WHERE cd_id = ? AND kind = 'audio' AND status = 'done' ORDER BY track""",
                              (int(cd_id),)).fetchall()
    return [{"path": r[0], "name": r[1], "length": r[2], "local": r[3], "mode": r[5], "size": r[6],
             "segments": json.loads(r[4]) if r[4] else [], "segments_en": json.loads(r[7]) if r[7] else [],
             "summary": json.loads(r[8]) if r[8] else None} for r in rows]


def remove(cd_id, track=None):
    """Forget a CD's (or one track's) files; returns the saved files for the app to delete."""
    with db._lock:
        con = _con()
        args = (int(cd_id),) + ((track,) if track else ())
        where = "cd_id = ?" + (" AND track = ?" if track else "")
        uris = [r[0] for r in con.execute(f"SELECT uri FROM dl_files WHERE {where} AND uri IS NOT NULL", args)]
        con.execute(f"DELETE FROM dl_files WHERE {where}", args)
        if not con.execute("SELECT 1 FROM dl_files WHERE cd_id = ?", (int(cd_id),)).fetchone():
            con.execute("DELETE FROM dl_cds WHERE cd_id = ?", (int(cd_id),))
        con.commit()
    return {"uris": uris, **status()}


def forget_missing(uris):
    """Files deleted outside the app (in Files, or unreadable after a reinstall) count as not
    downloaded any more; nothing is fetched again until you ask."""
    if not uris:
        return status()
    with db._lock:
        con = _con()
        con.executemany("DELETE FROM dl_files WHERE uri = ?", [(u,) for u in uris])
        con.execute("DELETE FROM dl_cds WHERE cd_id NOT IN (SELECT cd_id FROM dl_files)")
        con.commit()
    return status()


def saved_uris():
    with db._lock:
        return [r[0] for r in _con().execute("SELECT uri FROM dl_files WHERE uri IS NOT NULL")]
