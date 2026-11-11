"""Fetch metadata for folder imports in batches (the Main Collection "Fetch MetaData" button).

1. Folders with a DLsite code (RJ / BJ / VJ) are matched to their store page by that code.
2. Everything else (no code, or a code DLsite doesn't list) is searched by title like
   "Search for metadata" does, and a match is only applied when it is better than AUTO_PERCENT.
Each run takes at most `limit` folders (5-10 by default) and then stops so the results can be checked;
starting again resumes with the next folders. Filling only touches empty fields, so a folder's own track list,
title and notes are kept; matches below the bar stay as "needs review" for the Search for metadata button.
"""
import difflib
import json
import re
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor

from core import collection
from core import db
from core import library
from meta import metadata
from meta import series_fill
from scanning import scanner
from importers import SOURCES

BATCH = 10
DEFAULT_LIMIT = 10  # folders per run; the user picks 5 or 10
MAX_LIMIT = 10
WORKERS = 4         # folders searched at once inside a batch
AUTO_PERCENT = 85   # a title match must beat this to be applied without asking
CODE = re.compile(r"[RBV]J\d{6,8}")
FINAL = ("dlsite", "title")         # statuses that are never searched again

_state = {"job": None}
_lock = threading.Lock()


def job_view():
    return _state["job"]


def active_job():
    j = _state["job"]
    return j if j and j["state"] == "running" else None


def linked(links_json):
    """A folder import counts as matched once a match has added a "… entry" link (as the library's filter does)."""
    try:
        links = json.loads(links_json or "[]")
    except ValueError:
        return False
    return any((l.get("label") or "").endswith(" entry") for l in links)


def status():
    """Counts for the Collection panel: how the folder imports stand. A folder left for review or not found
    that was matched later by hand (Search for metadata) counts as "manual", so "unmatched" agrees with the
    library's Data unmatched filter."""
    done = collection.get_settings().get("meta_done") or {}
    rows = db.db().execute("SELECT id, links FROM cds WHERE source = 'folder'").fetchall()
    by = {}
    unmatched = 0
    for cid, links in rows:
        k = (done.get(str(cid)) or {}).get("how") or "pending"
        is_linked = linked(links)
        if k in ("review", "none", "pending") and is_linked:
            k = "manual"
        unmatched += not is_linked
        by[k] = by.get(k, 0) + 1
    return {"folders": len(rows), "dlsite": by.get("dlsite", 0), "title": by.get("title", 0),
            "manual": by.get("manual", 0), "review": by.get("review", 0), "none": by.get("none", 0),
            "pending": by.get("pending", 0), "unmatched": unmatched}


@db.on_removed
def _forget_removed(ids):
    """A deleted or merged-away CD's matching history goes with it, so a later CD never inherits it."""
    with _lock:
        done = collection.get_settings().get("meta_done") or {}
        left = {k: v for k, v in done.items() if int(k) not in ids}
        if len(left) != len(done):
            collection.save_settings(meta_done=left)


# ---------------------------------------------------------------- matching

def light(title):
    """A title with the shop's decoration removed but its subtitle kept, so "BODY ESCAPE～紺碧のDIVA～" and
    "BODY ESCAPE～ゴーストバタフライ～" stay different works: "[circle][date] Title Vol. 03 (CV.x)【特典付き】" -> "titlevol3"."""
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(r"^(\s*\[[^\]]*\])+", " ", t)
    t = re.sub(r"【[^】]*】|〈[^〉]*〉|《[^》]*》", " ", t)
    t = re.sub(r"[(（][^)）]*(?:CV|出演)[^)）]*[)）]", " ", t, flags=re.I)
    t = re.sub(r"\b(?:vol|volume|第)\.?\s*0*(\d+)", r"vol\1", t, flags=re.I)
    return db.norm(metadata._DECOR.sub(" ", t.replace("○", "").replace("●", "")))


def same_work(a, b):
    """Two candidates that are one work (editions and sites for the same release), not rivals."""
    return scanner._same_cd(a, b, None) or any(
        light(x) and light(x) == light(y) for x in (a.get("title"), a.get("title_jp")) for y in (b.get("title"), b.get("title_jp")))


def percent(info, c, cd=None):
    """How well a candidate fits what the folder says about itself, 0-100."""
    if info["catalog_nos"] and c.get("catalog_no") and \
            db.norm_catalog(c["catalog_no"]) in {db.norm_catalog(x) for x in info["catalog_nos"]}:
        return 100
    mine = {light(x) for x in (info["title"], info["tags"].get("album"), *((cd or {}).get(k) for k in ("title", "title_jp"))) if x} - {""}
    theirs = {light(t) for t in (c.get("title"), c.get("title_jp")) if t} - {""}
    pairs = [(a, b) for a in mine for b in theirs if len(a) >= 4 and len(b) >= 4]
    pct = max((difflib.SequenceMatcher(None, a, b).ratio() for a, b in pairs), default=0) * 100
    if info.get("date") and c.get("release_date") == info["date"] and any(a in b or b in a for a, b in pairs):
        pct = max(pct, 92)      # same day and one title holds the other
    v, cv = info["volume"], scanner.cand_volume(c)
    if v is not None and cv is not None and v != cv:
        pct = min(pct, 50)      # another volume of the series
    cand_cvs = {db.norm(x) for va in c.get("voice_actors") or [] for x in (va.get("name"), va.get("name_jp")) if x}
    cand_cvs |= {db.norm(x) for t in (c.get("title"), c.get("title_jp")) for x in scanner.CV_IN_TITLE.findall(t or "")}
    ours = {db.norm(x) for x in info.get("cvs") or ()}
    if ours and cand_cvs and not any(a in b or b in a for a in ours for b in cand_cvs if a and b):
        pct = min(pct, 60)      # another cast
    return round(pct)


def dlsite_record(code):
    """(record, error) for a DLsite product id, from whichever DLsite site lists it."""
    order = ["dlsite-garumani", "dlsite-girls"] if code.startswith("BJ") else ["dlsite-girls", "dlsite-garumani"]
    err = None
    for key in order:
        src = SOURCES.get(key)
        if not src or src.status != "ready":
            continue
        try:
            for r in src.search(code, True).get("releases") or []:
                if db.norm_catalog(r.get("catalog_no")) == code:
                    return r, None
        except Exception as e:
            err = err or f"{src.name}: {e}"     # the code's own floor is asked first: its answer is the telling one
    return None, err


def _fill(cd_id, rec, others=()):
    """Fill the CD's empty fields from rec (and other sites' entries for the same CD)."""
    changes = metadata.apply_record(cd_id, rec)
    for o in others:
        changes += [c for c in metadata.apply_record(cd_id, o) if c not in changes]
    return changes + series_fill.fill(cd_id)


def title_match(cd, pool, notes):
    """(status, percent, applied changes) for a folder searched by its title."""
    info = metadata.info_for(cd)
    ranked, _ = metadata.candidates_for(cd, pool, True, notes)
    scored = sorted(((percent(info, c, cd), pts, c) for pts, _, c in ranked), key=lambda t: (-t[0], -t[1]))
    if not scored:
        return "none", 0, []
    best_pct, _, best = scored[0]
    rival = any(p >= best_pct - 5 and not same_work(c["record"], best["record"]) for p, _, c in scored[1:])
    if best_pct <= AUTO_PERCENT or rival:
        return "review", best_pct, []
    same = [c["record"] for p, _, c in scored[1:] if c["record"].get("source") != best["record"].get("source")
            and same_work(c["record"], best["record"]) and p > AUTO_PERCENT]
    return "title", best_pct, _fill(cd["id"], best["record"], same)


# ---------------------------------------------------------------- job

def start(retry=False, limit=DEFAULT_LIMIT):
    if active_job():
        return active_job()
    done = collection.get_settings().get("meta_done") or {}
    skip = FINAL if retry else FINAL + ("review", "none")
    rows = db.db().execute("SELECT id, catalog_no, links FROM cds WHERE source = 'folder' ORDER BY id").fetchall()
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    # a folder matched by hand since (Search for metadata) is done, whatever its last automatic try found
    todo = [(cid, cat) for cid, cat, links in rows
            if (done.get(str(cid)) or {}).get("how") not in skip and not linked(links)]
    waiting = len(todo)
    # never-tried folders first, then the longest-ago tried, so retries move on instead of repeating the same few
    todo.sort(key=lambda r: (done.get(str(r[0])) or {}).get("at") or "")
    todo = todo[:limit]
    coded = [cid for cid, cat in todo if CODE.fullmatch(db.norm_catalog(cat))]
    uncoded = [cid for cid, cat in todo if not CODE.fullmatch(db.norm_catalog(cat))]
    job = {"id": uuid.uuid4().hex[:12], "kind": "folder-metadata", "state": "running", "total": len(todo), "done": 0,
           "phase": "DLsite codes" if coded else "Title search", "batch": 0, "batch_size": BATCH,
           "dlsite": 0, "title": 0, "review": 0, "none": 0, "errors": [], "notes": {}, "current": None,
           "cancel": False, "started": time.time(), "applied": [], "items": [], "limit": limit,
           "remaining": max(0, waiting - len(todo))}
    _state["job"] = job
    results = {}
    titles = {cid: t for cid, t in db.db().execute("SELECT id, title FROM cds WHERE source = 'folder'")}

    def record(cid, how, pct=None, changes=()):
        cd = db.get_cd(cid) or {}
        with _lock:
            job["items"].append({"id": cid, "how": how, "pct": pct, "title": cd.get("title"),
                                 "title_jp": cd.get("title_jp"), "catalog_no": cd.get("catalog_no"),
                                 "was": titles.get(cid), "changes": list(changes)[:6]})
            results[str(cid)] = {"how": how, "pct": pct, "at": db.now()}
            if how in job:
                job[how] += 1
            job["done"] += 1
            if changes:
                job["applied"] = (job["applied"] + [cid])[-50:]

    def flush():
        with _lock:
            collection.save_settings(meta_done={**(collection.get_settings().get("meta_done") or {}), **results})

    def by_code(cid):
        cd = db.get_cd(cid)
        if not cd:
            return record(cid, "none")
        job["current"] = cd["title"]
        code = db.norm_catalog(cd.get("catalog_no"))
        library.console(f"Checking {cd['title'][:50]} ({code}) on DLsite ...")
        rec, err = dlsite_record(code)
        library.console("  - complete: " + (f"found {rec.get('title') or code}"[:70] if rec else err or "not on DLsite"))
        if rec:
            try:
                return record(cid, "dlsite", 100, _fill(cid, rec))
            except Exception as e:
                err = str(e)
        if err:
            job["errors"] = (job["errors"] + [f"{cd['title']}: {err}"])[-20:]
        uncoded_later.append(cid)       # not on DLsite (or it was down): try the title search

    pool_box = []

    def by_title(cid):
        cd = db.get_cd(cid)
        if not cd:
            return record(cid, "none")
        job["current"] = cd["title"]
        try:
            with _lock:
                if not pool_box:
                    pool_box.append(scanner.Pool())
            how, pct, changes = title_match(cd, pool_box[0], job["notes"])
            library.console(f"  - complete: {cd['title'][:50]}: " + {
                "title": f"matched ({pct}%), filled in", "review": f"best guess {pct}%, left for review",
                "none": "nothing found"}.get(how, how))
            record(cid, how, pct, changes)
        except Exception as e:
            job["errors"] = (job["errors"] + [f"{cd['title']}: {e}"])[-20:]
            record(cid, "none")

    uncoded_later = []

    def run_batches(ids, fn):
        for i in range(0, len(ids), BATCH):
            if job["cancel"]:
                return False
            job["batch"] += 1
            with ThreadPoolExecutor(WORKERS) as ex:
                list(ex.map(fn, ids[i:i + BATCH]))
            flush()
        return True

    def run():
        try:
            if run_batches(coded, by_code):
                job["phase"] = "Title search"
                if run_batches(uncoded + uncoded_later, by_title):
                    job["state"] = "done"
            if job["state"] == "running":
                job["state"] = "cancelled"
        except Exception as e:
            job.update(state="error", error=str(e))
        finally:
            job["current"] = None
            flush()
            library.console(f"[folder metadata] {job['dlsite']} by DLsite code, {job['title']} by title, "
                            f"{job['review']} to review, {job['none']} not found")

    threading.Thread(target=run, daemon=True).start()
    return job
