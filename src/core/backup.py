"""Automatic backups to another drive (Maintenance → Backups).

Each backup is a folder in the backup folder (by default Documents\\KikuLog backups on C:, while the app
lives on D:), holding a consistent copy of the library database made with SQLite's online backup API, the
small JSON state files from data/, and a manifest. Covers, tokuten covers and transcripts go to shared
mirror folders beside the snapshots: only files not there yet are copied, and nothing is ever deleted from
them, so a daily backup is a few MB after the first.

Backups are made once a day (the first run of the day, or past midnight while the app stays open) and right
before bulk actions that rewrite many CDs (``before(...)``). Kept: 7 daily, the newest of each of the last 4
weeks, 10 before-actions. Pruning only removes folders this module made (its name pattern plus a manifest).

If the folder can't be written (the drive isn't there), the backup is skipped and the reason kept for
Maintenance to show; it never falls back to the app's own drive. A folder on that drive is used only when it
was chosen there on purpose (``same_drive_ok``), for a PC with a single drive.

Design: docs/specs/2026-11-07-auto-backup-design.md.
"""
import json
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from core import db

MIRRORS = ("covers", "tokuten_covers", "transcripts")
KEEP_DAILY, KEEP_WEEKS, KEEP_BEFORE = 7, 4, 10
KEEP_DELETE = 5             # single deletes are counted apart, so they never push out the others
BEFORE_GAP_S = 600          # a backup this recent is enough for the next action too, if it holds what that changes
CACHES = ("secondhand_cache", "jiten_words", "jiten_parse")     # read again when needed: not a reason for a new backup
STALE_DAYS = 3              # the page warns when the last good backup is older than this
NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{4})(?:-\d+)? (daily|manual|before-[a-z0-9-]+)$")

_lock = threading.Lock()
_timer = {"t": None}


def default_folder():
    home = os.path.expanduser("~")
    docs = os.path.join(home, "Documents")
    return os.path.join(docs if os.path.isdir(docs) else home, "KikuLog backups")


def _settings_path():
    return os.path.join(db.DATA_DIR, "backup.json")


def settings():
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault("folder", default_folder())
    s.setdefault("enabled", True)
    return s


def _save_settings(s):
    tmp = _settings_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _settings_path())


def configure(folder=None, enabled=None, same_drive_ok=False):
    s = settings()
    if folder is not None:
        folder = os.path.abspath(os.path.expandvars(os.path.expanduser(folder.strip().strip('"'))))
        inside = os.path.normcase(os.path.join(os.path.abspath(db.DATA_DIR), ""))
        if os.path.normcase(os.path.join(folder, "")).startswith(inside):
            raise ValueError("That folder is inside the library's own data folder. Pick one outside it.")
        same = _same_drive(folder, db.DATA_DIR)
        if same and not same_drive_ok and not (s.get("same_drive_ok") and folder == s["folder"]):
            raise ValueError("That folder is on the same drive as the app. Pick one on another drive, so a failing "
                             "disk doesn't take the backups with it.")
        s["folder"] = folder
        s["same_drive_ok"] = same              # chosen knowingly on the page; a folder on another drive clears it
    if enabled is not None:
        s["enabled"] = bool(enabled)
    _save_settings(s)
    return status()


def _same_drive(a, b):
    da, db_ = os.path.splitdrive(os.path.abspath(a))[0].lower(), os.path.splitdrive(os.path.abspath(b))[0].lower()
    return bool(da) and da == db_


# ------------------------------------------------------------------ making one
def _version():
    try:
        with open(os.path.join(db.ROOT, "version.json"), encoding="utf-8") as f:
            v = json.load(f)
        return v.get("version") or v.get("sha") or v.get("commit")
    except (OSError, ValueError, AttributeError):
        return None


def _copy_db(dest):
    """A consistent copy while the app keeps using the database."""
    src = db.db()
    out = sqlite3.connect(dest)
    try:
        with db._lock:
            src.backup(out)
    finally:
        out.close()


def _mirror(src, dst):
    """Copy files from src that dst doesn't have yet (same relative path and size). Returns files copied."""
    n = 0
    if not os.path.isdir(src):
        return 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target = os.path.join(dst, rel) if rel != "." else dst
        for fn in files:
            s, t = os.path.join(root, fn), os.path.join(target, fn)
            try:
                if os.path.isfile(t) and os.path.getsize(t) == os.path.getsize(s):
                    continue
                os.makedirs(target, exist_ok=True)
                shutil.copy2(s, t + ".part")
                os.replace(t + ".part", t)
                n += 1
            except OSError:
                continue        # a file in use or vanished: the next backup tries again
    return n


def make(reason="daily", note=""):
    """Make one backup now. reason: "daily", "manual" or "before-<action>". Returns its manifest,
    or raises OSError / ValueError with a message for the page."""
    s = settings()
    folder = s["folder"]
    with _lock:
        if _same_drive(folder, db.DATA_DIR) and not s.get("same_drive_ok"):
            raise ValueError(f"The backup folder {folder} is on the same drive as the app; pick another drive.")
        drive = os.path.splitdrive(folder)[0]
        if drive and not os.path.isdir(drive + os.sep):
            raise OSError(f"Drive {drive} isn't connected")
        os.makedirs(folder, exist_ok=True)
        now = datetime.now()
        kind = reason if reason in ("daily", "manual") or reason.startswith("before-") else "manual"
        base = f"{now:%Y-%m-%d_%H%M} {kind}"
        name, k = base, 1
        while os.path.exists(os.path.join(folder, name)):
            k += 1
            name = f"{now:%Y-%m-%d_%H%M}-{k} {kind}"
        # The manifest is written last: without one, listing(), restore() and _holds() don't take the folder for a backup.
        # (Not a ".part" folder renamed at the end: with a virus scanner reading the new files, that took a minute.)
        work = os.path.join(folder, name)
        os.makedirs(work)
        try:
            _copy_db(os.path.join(work, "collection.db"))
            for fn in os.listdir(db.DATA_DIR):
                full = os.path.join(db.DATA_DIR, fn)
                if fn.endswith(".json") and os.path.isfile(full):
                    shutil.copy2(full, os.path.join(work, fn))
            copied = {m: _mirror(os.path.join(db.DATA_DIR, m), os.path.join(folder, m)) for m in MIRRORS}
            con = sqlite3.connect(os.path.join(work, "collection.db"))
            try:
                total, owned = con.execute("SELECT COUNT(*), COALESCE(SUM(owned), 0) FROM cds "
                                           "WHERE COALESCE(hidden, 0) = 0").fetchone()
            finally:
                con.close()
            manifest = {"app": "kikulog-backup", "name": name, "reason": kind, "note": note,
                        "made_at": now.isoformat(timespec="seconds"), "cds": total, "owned": owned,
                        "version": _version(), "mirrored": copied,
                        "size": sum(os.path.getsize(os.path.join(work, f)) for f in os.listdir(work))}
            with open(os.path.join(work, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=1)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        _prune(folder)
    s = settings()
    s["last_ok"] = manifest["made_at"]
    if kind == "daily":
        s["last_daily"] = date.today().isoformat()
    s.pop("last_error", None)
    _save_settings(s)
    return manifest


def _record(title, detail, state="done"):
    try:
        from core import activity
        activity.record("backup", title, detail, state=state)
    except Exception:
        pass


def safe_make(reason="daily", note=""):
    """make(), but a failure is kept for the page and the Activity panel instead of raised."""
    try:
        m = make(reason, note)
        _record("Backup made", f"{m['name']} · {m['cds']} CDs")
        return m
    except (OSError, ValueError, sqlite3.Error) as e:
        s = settings()
        s["last_error"] = {"at": datetime.now().isoformat(timespec="seconds"), "reason": reason, "message": str(e)}
        try:
            _save_settings(s)
        except OSError:
            pass
        _record("Backup skipped", str(e), state="error")
        return None


def _holds(snapshot, cd_ids=None):
    """Does this backup hold these CDs (None: the whole library) exactly as they are now? Asks the two databases, so
    nothing has to remember to say that the library changed."""
    try:
        with closing(sqlite3.connect(Path(db.DB_PATH).absolute().as_uri() + "?mode=ro", uri=True)) as con:
            con.execute("ATTACH ? AS snap", (Path(snapshot).absolute().as_uri() + "?mode=ro&immutable=1",))
            there = {r[0] for r in con.execute("SELECT name FROM snap.sqlite_master WHERE type = 'table'")}
            links = {"cds": ["id"]}
            for t, c in db.cd_links(con):
                links.setdefault(t, []).append(c)
            ids = None if cd_ids is None else ",".join(str(int(i)) for i in cd_ids) or "NULL"
            for (table,) in con.execute("SELECT name FROM main.sqlite_master WHERE type = 'table' "
                                        "AND name NOT LIKE 'sqlite_%'").fetchall():
                which = ""
                if ids is None:
                    if table in CACHES:
                        continue
                elif table not in links:
                    continue
                else:
                    which = " WHERE " + " OR ".join(f"{c} IN ({ids})" for c in links[table])
                if table not in there:          # made since: only its rows would be missing
                    if con.execute(f"SELECT 1 FROM main.{table}{which} LIMIT 1").fetchone():
                        return False
                    continue
                if con.execute(f"SELECT 1 FROM (SELECT * FROM main.{table}{which} EXCEPT SELECT * FROM snap.{table}) "
                               "LIMIT 1").fetchone():
                    return False
        return True
    except sqlite3.Error:           # gone, unreadable, or from before a table existed
        return False


def _covered(s, cd_ids):
    """Whether the last before-action backup is recent and still holds what is about to change."""
    return bool(s.get("last_before")) and time.time() - (s.get("last_before_at") or 0) < BEFORE_GAP_S \
        and _holds(os.path.join(s["folder"], s["last_before"], "collection.db"), cd_ids)


def before(action, cd_ids=None):
    """A safety backup right before an action that changes these CDs (None: any of them): "fix-series", "merge"…
    Skipped when backups are off or the one from the last few minutes still holds them as they are. Never raises."""
    s = settings()
    if not s.get("enabled", True) or _covered(s, cd_ids):
        return None
    m = safe_make("before-" + re.sub(r"[^a-z0-9]+", "-", action.lower()).strip("-"))
    if m:
        s = settings()
        s["last_before_at"], s["last_before"] = time.time(), m["name"]
        _save_settings(s)
    return m


def before_status(action, cd_ids=None):
    """before(), saying what happened, so the page can stop when there is no safety copy:
    "made", "recent" (one from the last few minutes holds these CDs as they are), "off" or "failed" (with the reason)."""
    s = settings()
    if not s.get("enabled", True):
        return {"made": False, "state": "off"}
    if _covered(s, cd_ids):
        return {"made": False, "state": "recent"}
    if before(action, cd_ids):
        return {"made": True, "state": "made"}
    return {"made": False, "state": "failed",
            "message": (settings().get("last_error") or {}).get("message") or "The backup couldn't be written."}


def health():
    """Is the newest backup attempt a failure? Read with every Activity poll, so it only looks at the settings."""
    s = settings()
    err = s.get("last_error")
    failing = bool(s.get("enabled", True) and err)      # a good backup clears last_error
    return {"failing": failing, "message": err.get("message") if failing else None}


def daily_due():
    s = settings()
    return s.get("enabled", True) and s.get("last_daily") != date.today().isoformat()


def start():
    """Called once the server is up: the day's backup in the background, then a check every hour (so an app
    left open past midnight makes the next day's too)."""
    def tick():
        if daily_due():
            safe_make("daily")
        t = threading.Timer(3600, tick)
        t.daemon = True
        _timer["t"] = t
        t.start()
    t = threading.Timer(5, tick)
    t.daemon = True
    _timer["t"] = t
    t.start()


# ------------------------------------------------------------------ listing, pruning, restoring
def _read_manifest(path):
    try:
        with open(os.path.join(path, "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        return m if m.get("app") in ("kikulog-backup", "otome-cd-backup") else None
    except (OSError, ValueError):
        return None


def listing(folder=None):
    """Backups in the folder, newest first (only folders this module made)."""
    folder = folder or settings()["folder"]
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        if not NAME.match(name):
            continue
        m = _read_manifest(os.path.join(folder, name))
        if m:
            out.append(m | {"name": name})
    return sorted(out, key=lambda m: (m.get("made_at") or "", m["name"]), reverse=True)


def _prune(folder):
    items = listing(folder)
    keep = set()
    daily = [m for m in items if m["reason"] in ("daily", "manual")]
    keep.update(m["name"] for m in daily[:KEEP_DAILY])
    weeks = {}
    for m in daily:                                           # newest first: the first seen per week wins
        y, w, _ = datetime.fromisoformat(m["made_at"]).isocalendar()
        weeks.setdefault((y, w), m["name"])
    keep.update(list(weeks.values())[:KEEP_WEEKS])
    before_ = [m for m in items if m["reason"].startswith("before-") and m["reason"] != "before-delete"]
    keep.update(m["name"] for m in before_[:KEEP_BEFORE])
    keep.update(m["name"] for m in [m for m in items if m["reason"] == "before-delete"][:KEEP_DELETE])
    for m in items:
        if m["name"] not in keep:
            shutil.rmtree(os.path.join(folder, m["name"]), ignore_errors=True)


def restore(name):
    """Put a backup back: first a "before restore" backup of how things are now, then the snapshot's
    database copied into the live one (no restart), its JSON state files, and covers/transcripts the library
    is missing copied back from the mirrors."""
    folder = settings()["folder"]
    if not NAME.match(name or ""):
        raise ValueError("No such backup")
    snap = os.path.join(folder, name)
    m = _read_manifest(snap)
    if not m or not os.path.isfile(os.path.join(snap, "collection.db")):
        raise ValueError("That backup is incomplete or missing")
    s = settings()
    s.pop("last_before_at", None)          # the safety copy is always made, however recent the last one
    _save_settings(s)
    if not before("restore"):
        raise OSError("Couldn't make a backup of the current library first, so nothing was restored. "
                      + ((settings().get("last_error") or {}).get("message") or ""))
    src = sqlite3.connect(os.path.join(snap, "collection.db"))
    try:
        with db._lock:
            last_id = db.last_cd_id()
            src.backup(db.db())
            db.replaced(last_id)    # it may be from an older version of the app
    finally:
        src.close()
    keep_local = {"backup.json", "activity.json"}   # where backups go is this PC's setting; the Activity log goes on
    for fn in os.listdir(snap):
        if fn.endswith(".json") and fn != "manifest.json" and fn not in keep_local:
            shutil.copy2(os.path.join(snap, fn), os.path.join(db.DATA_DIR, fn))
    restored = {}
    for mir in MIRRORS:
        restored[mir] = _mirror(os.path.join(folder, mir), os.path.join(db.DATA_DIR, mir))
    _record("Backup restored", f"{name} · {m.get('cds')} CDs")
    return {"restored": name, "cds": m.get("cds"), "files": restored}


def status():
    s = settings()
    items = listing(s["folder"])
    last_ok = s.get("last_ok")
    stale = None
    if last_ok:
        stale = (datetime.now() - datetime.fromisoformat(last_ok)) > timedelta(days=STALE_DAYS)
    drive = os.path.splitdrive(s["folder"])[0]
    return {"folder": s["folder"], "enabled": s.get("enabled", True), "last_ok": last_ok, "stale": stale,
            "last_error": s.get("last_error"), "due": daily_due(), "backups": items,
            "drive_ok": (not drive) or os.path.isdir(drive + os.sep),
            "same_drive": _same_drive(s["folder"], db.DATA_DIR),
            "keep": {"daily": KEEP_DAILY, "weeks": KEEP_WEEKS, "before": KEEP_BEFORE}}
