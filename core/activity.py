"""The Activity panel: what the app has done, newest first.

Background jobs live in each module's in-memory ``_jobs`` registry and vanish on restart. A watcher thread
copies every job that finishes into data/activity.json (one line each, described below), so the panel keeps
the history; jobs still running are read live. Quick actions (adding, deleting, merging CDs) call record().
"""
import json
import os
import threading
import time

from meta import bulkmeta
from core import db
from core import library
from audio import subtrans
from audio import transcribe
from audio import vocab
from audio import jiten
from audio import convert

PATH = os.path.join(db.DATA_DIR, "activity.json")
KEEP = 300                  # entries kept on disk
LIVE = ("queued", "running")

_lock = threading.Lock()
_log = []                   # newest last
_seen = {}                  # job id -> first time the watcher saw it (some jobs carry no "started")
_watcher = None


def _load():
    try:
        with open(PATH, encoding="utf-8") as f:
            _log.extend(json.load(f))
    except (OSError, ValueError):
        pass


def _save():
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_log[-KEEP:], f, ensure_ascii=False)
    os.replace(tmp, PATH)


def record(kind, title, detail="", state="done", cd_id=None, started=None, finished=None, job_id=None):
    entry = {"id": job_id or f"a{time.time_ns():x}", "kind": kind, "title": title, "detail": detail,
             "state": state, "cd_id": cd_id, "started": started, "finished": finished or time.time()}
    with _lock:
        _log.append(entry)
        del _log[:-KEEP]
        try:
            _save()
        except OSError as e:
            library.console(f"[activity] couldn't save the log: {e}")
    return entry


def _jobs():
    seen = set()
    for reg in (library._jobs, transcribe._jobs, subtrans._jobs, vocab._jobs, convert._jobs):
        for j in list(reg.values()):
            if j["id"] not in seen:
                seen.add(j["id"])
                yield j
    for j in jiten.activity_jobs():     # difficulty ratings and pre-study decks: one job each
        if j["id"] not in seen:
            seen.add(j["id"])
            yield j
    j = bulkmeta.job_view()         # the folder-metadata job isn't in any registry
    if j and j["id"] not in seen:
        yield j


def _count(results, action):
    return sum(1 for r in results if r.get("action") == action)


def _counts(results, actions=("added", "updated", "skipped", "error")):
    return " · ".join(f"{_count(results, a)} {a}" for a in actions if _count(results, a))


def describe(job):
    """(kind, title, detail) for a job dict from any module."""
    kind = job.get("kind") or "import"
    res = job.get("results") or []
    n = job.get("total") or 0
    plural = lambda k, word: f"{k} {word}{'' if k == 1 else 's'}"
    if kind == "convert":
        what = plural(len(job["cds"]), "CD") if job.get("cds") else (job.get("root") or "a folder")
        fmt = "FLAC" if job.get("mode", "flac") == "flac" else (job.get("preset") or "Opus/MP3")
        saved = (job.get("bytes_in") or 0) - (job.get("bytes_out") or 0)
        mb = lambda b: f"{b / 1048576:,.0f} MB" if b < 1 << 30 else f"{b / (1 << 30):,.1f} GB"
        bits = [f"{job.get('converted', 0)}/{plural(n, 'file')} converted"]
        if job.get("converted"):
            bits.append(f"{mb(saved)} saved")
        if job.get("failed"):
            bits.append(f"{job['failed']} failed")
        return kind, f"Converting audio to {fmt}: {what}" if job.get("state") in LIVE else f"Converted audio to {fmt}: {what}", " · ".join(bits)
    if kind == "catalog":
        srcs = ", ".join(job.get("queue") or [job.get("source", "")])
        parts = [f"{k} {v}" for k, v in (job.get("results") or {}).items() if v != "done"]
        return kind, f"Built catalog: {srcs}", " · ".join([f"{job.get('records', 0)} CDs saved"] + parts)
    if kind == "import":
        return kind, f"Imported {plural(n, 'CD')}", _counts(res)
    if kind == "scan":
        return kind, "Scanned a folder for CDs", (job.get("current") or "")
    if kind == "scan-add":
        return kind, f"Added {plural(n, 'CD')} from a folder scan", _counts(res)
    if kind == "collection":
        bits = [f"{job.get('found', 0)} new folders found", f"{job.get('added', 0)} added"]
        if job.get("errors"):
            bits.append(plural(len(job["errors"]), "error"))
        return kind, "Scanned the Main Collection", " · ".join(bits)
    if kind == "folder-metadata":
        bits = [f"{job.get(k, 0)} {label}" for k, label in
                (("dlsite", "by DLsite code"), ("title", "by title"), ("review", "to review"), ("none", "no match"))
                if job.get(k)]
        return kind, f"Fetched metadata for {plural(n, 'folder import')}", " · ".join(bits)
    if kind == "metadata":
        found = sum(1 for r in res if r.get("candidates"))
        return kind, f"Searched metadata for {plural(n, 'CD')}", f"{found} with matches"
    if kind == "metadata-apply":
        return kind, f"Filled in metadata for {plural(n, 'CD')}", _counts(res, ("updated", "skipped", "error"))
    live = job.get("state") in LIVE
    if kind == "transcribe":
        ok = sum(1 for r in res if r.get("ok"))
        return kind, f"{'Transcribing' if live else 'Transcribed'} {job.get('title', '')}", f"{ok}/{plural(n, 'track')} · {job.get('model', '')}"
    if kind == "subtrans":
        ok = sum(1 for r in res if r.get("ok"))
        return kind, f"{'Translating' if live else 'Translated'} subtitles: {job.get('title', '')}", f"{ok}/{plural(n, 'track')} · {job.get('engine', '')}"
    if kind == "vocab":
        return kind, f"{'Building' if live else 'Built'} vocabulary: {job.get('title', '')}", \
            f"{plural(job.get('glossary_added', 0), 'name')} · {plural(job.get('tone_added', 0), 'voice note')}"
    if kind == "jiten-rate":
        done = job.get("done", 0)
        if n == 1 and job.get("title"):
            return kind, f"Rated difficulty: {job['title']}", "known words checked on Jiten"
        return kind, f"Rated difficulty for {plural(done, 'CD')}", \
            (f"{plural(job['rated'], 'CD')} rated in all" if job.get("rated") else "known words checked on Jiten")
    if kind == "jiten-refresh":
        return kind, "Refreshed known words from Jiten", \
            (f"{job.get('words', 0):,} words checked · ratings updated" if job.get("words") else "ratings updated")
    if kind == "prestudy":
        sk = len(job.get("skipped") or [])
        return kind, f"Made a pre-study deck: {job.get('title', '')}", \
            plural(len(job.get("made") or []), "card") + (f" · {sk} skipped" if sk else "") + \
            (f" · {job['deck']}" if job.get("deck") else "")
    return kind, kind.replace("-", " ").capitalize(), ""


def _sweep():
    now = time.time()
    for job in _jobs():
        first = _seen.setdefault(job["id"], job.get("started") or now)
        if first is True or job.get("state") in LIVE:
            continue
        _seen[job["id"]] = True         # written once
        kind, title, detail = describe(job)
        if job.get("error"):
            detail = (detail + " · " if detail else "") + str(job["error"])
        record(kind, title, detail, state=job.get("state", "done"), cd_id=job.get("cd_id"),
               started=job.get("started") or first, finished=job.get("finished") or now, job_id=job["id"])


_said = {}                  # job id -> (what was last printed, when), so a line only appears when something moved
HEARTBEAT = 60              # seconds between repeats of an unchanged long step


def _line(job):
    """One console line for a running job: what it is, which item of how many, and what it's on right now."""
    kind, title, _ = describe(job)
    done, total = job.get("done", 0), job.get("total", 0)
    now = job.get("phase") or job.get("current") or job.get("track") or job.get("step") or ""
    unit = {"transcribe": "track", "subtrans": "track", "convert": "file"}.get(kind)
    item = f"{min(done + 1, total)}/{total}" if total and unit else (f"{done}/{total}" if total else "")
    bits = [title]
    if item:
        bits.append(f"{unit} {item}" if unit else item)
    if kind == "transcribe" and job.get("model"):
        bits.append(job["model"])
    out = " · ".join(bits)
    return out + (f" — {now}" if now else "")


def _announce():
    """Print progress of background work to the console window (the page's polling stays out of it)."""
    t = time.time()
    live = [j for j in _jobs() if j.get("state") in LIVE]
    for job in live:
        line = _line(job)
        prev = _said.get(job["id"])
        if prev is None or (prev[0] != line and t - prev[1] >= 2) or t - prev[1] >= HEARTBEAT:
            others = len(live) - 1
            library.console("▶ " + line + (f"  (+{others} more running)" if others else ""))
            _said[job["id"]] = (line, t)
    ids = {j["id"] for j in live}
    for jid in [k for k in _said if k not in ids]:      # finished: the sweep records it; just say so here
        del _said[jid]
        e = next((x for x in reversed(_log) if x["id"] == jid), None)
        if e:
            library.console(f"{'✔' if e['state'] == 'done' else '✖'} {e['title']}" + (f" · {e['detail']}" if e.get("detail") else ""))


def start():
    global _watcher
    if _watcher:
        return
    _load()
    _seen.update({e["id"]: True for e in _log})

    def loop():
        while True:
            try:
                _sweep()
                _announce()
            except Exception as e:      # never let one odd job stop the log
                library.console(f"[activity] {type(e).__name__}: {e}")
            time.sleep(2)

    _watcher = threading.Thread(target=loop, daemon=True)
    _watcher.start()


def feed(limit=150):
    """Running jobs (with progress) and the finished log, newest first."""
    live = []
    for job in _jobs():
        if job.get("state") not in LIVE:
            continue
        kind, title, detail = describe(job)
        live.append({"id": job["id"], "kind": kind, "title": title, "state": job["state"], "cd_id": job.get("cd_id"),
                     "started": job.get("started") or (_seen.get(job["id"]) if _seen.get(job["id"]) is not True else None),
                     "done": job.get("done", 0), "total": job.get("total", 0),
                     # jobs whose worker checks a cancel flag can be stopped from the panel; "stopping" once asked
                     "can_cancel": "cancel" in job, "stopping": bool(job.get("cancel")),
                     "detail": job.get("phase") or job.get("current") or job.get("track") or ""})
    with _lock:
        done = list(reversed(_log[-limit:]))
    return {"running": live, "log": done}


def cancel(job_id):
    """Ask a running job to stop (the ✕ in the panel). Its worker winds down and the sweep logs it as Stopped."""
    for job in _jobs():
        if job["id"] == job_id and job.get("state") in LIVE and "cancel" in job:
            job["cancel"] = True
            return True
    return False


def clear():
    with _lock:
        _log.clear()
        _save()
