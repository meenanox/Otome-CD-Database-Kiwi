"""Import pipeline: preview → compare with the library → import/update in a background job."""
import json
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
import uuid

import requests

import db
from importers.base import USER_AGENT

COMPARE_FIELDS = ("title", "title_jp", "release_date", "catalog_no", "label", "series",
                  "cd_type", "scenario", "illustrator", "tracks", "runtime", "genres",
                  "original_work", "original_author", "dummy_head", "credits")
FIELD_LABELS = {"title": "Title", "title_jp": "Japanese title", "release_date": "Release",
                "catalog_no": "Catalogue no.", "label": "Label", "series": "Series",
                "cd_type": "Type", "scenario": "Scenario", "illustrator": "Illustrator",
                "tracks": "Tracklist", "voice_actors": "Voice actors", "tags": "Tags",
                "runtime": "Runtime", "genres": "Genre", "original_work": "Based on",
                "original_author": "Original author", "dummy_head": "Dummy-head mic",
                "credits": "Other credits", "title_en": "English title"}

JUNK_COVER = re.compile(r"no-?image|noimage|now_?printing|/images/P/\.|transparent-pixel|blank\.gif", re.I)
SOURCE_NAMES = {"rukoji": "rukoji.com", "team-e": "TEAM Entertainment", "otomex": "otomex.net (archive)",
                "dlsite-girls": "DLsite Girls", "dlsite-garumani": "DLsite がるまに",
                "stellaplayer": "ステラプレイヤー", "skitdolce": "SKiT Dolce"}
_previews = {}
_jobs = {}
_lock = threading.Lock()


# ---------------------------------------------------------------- compare

def _cmp_value(field, v):
    if field == "tracks":
        return [(t.get("title") or "").strip() for t in v or []]
    if field == "voice_actors":
        return sorted((x.get("name") or "").lower() for x in v or [])
    if field in ("tags", "genres"):
        return sorted((x or "").lower() for x in v or [])
    if field == "credits":
        return sorted(((x.get("role") or "").lower(), (x.get("name") or "").strip()) for x in v or [])
    if field == "dummy_head":
        return bool(v)
    return (str(v).strip() if v not in (None, "") else None)


def _show(field, v):
    if field == "tracks":
        return f"{len(v or [])} tracks"
    if field == "voice_actors":
        return ", ".join(x.get("name") for x in v or []) or "—"
    if field in ("tags", "genres"):
        return ", ".join(v or []) or "—"
    if field == "credits":
        return "; ".join(f"{x.get('role')}: {x.get('name')}" for x in v or []) or "—"
    if field == "dummy_head":
        return "Yes" if v else "—"
    return v if v not in (None, "") else "—"


def compare(record):
    """How does an online record relate to the library?"""
    existing_id = db.find_existing(record)
    if not existing_id:
        return {"status": "new", "existing_id": None, "diff": []}
    cd = db.get_cd(existing_id)
    cross = is_cross_source(cd, record)
    diff = []
    for f in COMPARE_FIELDS + ("voice_actors", "tags"):
        theirs = record.get(f)
        if theirs in (None, "", []):
            continue
        ours = cd.get(f)
        if cross and f != "tags" and ours not in (None, "", []):
            continue        # another source owns this field; only fill gaps
        if f == "tags":   # only report tags we don't have yet
            if not set(map(str.lower, theirs)) - set(map(str.lower, ours or [])):
                continue
        if _cmp_value(f, ours) != _cmp_value(f, theirs):
            diff.append({"field": f, "label": FIELD_LABELS.get(f, f),
                         "ours": _show(f, ours), "theirs": _show(f, theirs)})
    if record.get("title_en") and not cd.get("title_en"):   # yours once set, so only fill a gap
        diff.append({"field": "title_en", "label": FIELD_LABELS["title_en"],
                     "ours": "—", "theirs": record["title_en"]})
    return {"status": "changed" if diff else "in_library", "existing_id": existing_id,
            "existing_title": cd["title"], "owned": cd["owned"], "diff": diff,
            "cross_source": cross, "existing_source": cd.get("source")}


def is_cross_source(cd, record):
    return bool(cd.get("source")) and cd.get("source") != record.get("source")


def make_preview(series, records, kind="series"):
    pid = uuid.uuid4().hex[:12]
    items = []
    for r in records:
        c = compare(r)
        items.append({"key": f"{r['source']}:{r['source_id']}", "record": r, **c})
    with _lock:
        _previews[pid] = {"series": series, "items": items, "created": time.time()}
        for k in [k for k, v in _previews.items() if time.time() - v["created"] > 3600]:
            _previews.pop(k, None)
    counts = {s: sum(1 for i in items if i["status"] == s) for s in ("new", "changed", "in_library")}
    return {"preview_id": pid, "kind": kind, "series": series, "items": items, "counts": counts}


# ---------------------------------------------------------------- covers

def _safe(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-")[:80] or "cover"


_hash_lock = threading.Lock()
_hashes = None


def _hash_file():
    return os.path.join(db.DATA_DIR, "cache", "cover_hashes.json")


def is_placeholder(content, stem):
    """A store's "no image" picture is a real image, so spot it by repetition:
    the same bytes arriving for 3+ different CDs is a placeholder. Earlier copies
    are removed and those CDs go back to a blank cover."""
    import hashlib
    global _hashes
    h = hashlib.md5(content).hexdigest()
    with _hash_lock:
        if _hashes is None:
            try:
                with open(_hash_file(), encoding="utf-8") as f:
                    _hashes = json.load(f)
            except (OSError, ValueError):
                _hashes = {"junk": [], "seen": {}}
        if h in _hashes["junk"]:
            return True
        stems = _hashes["seen"].setdefault(h, [])
        if stem not in stems:
            stems.append(stem)
        junk = len(stems) >= 3
        if junk:
            _hashes["junk"].append(h)
            for old in stems:
                for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"):
                    p = os.path.join(db.COVERS_DIR, _safe(old) + ext)
                    if os.path.exists(p):
                        try:
                            os.remove(p)
                        except OSError:
                            pass
                        with db._lock:
                            db.db().execute("UPDATE cds SET cover_path = NULL WHERE cover_path = ?",
                                            (_safe(old) + ext,))
                            db.db().commit()
            _hashes["seen"].pop(h, None)
        if len(_hashes["seen"]) > 20000:     # only recent hashes matter
            _hashes["seen"] = dict(list(_hashes["seen"].items())[-10000:])
        os.makedirs(os.path.dirname(_hash_file()), exist_ok=True)
        with open(_hash_file(), "w", encoding="utf-8") as f:
            json.dump(_hashes, f)
        return junk


def copy_local_cover(rel_path, stem):
    """Copy a cover that already sits under the app folder (e.g. covers/…) into data/covers."""
    if not rel_path:
        return None
    import shutil
    root = os.path.normpath(db.ROOT)
    src = None
    for base in (root, os.path.normpath(db.SCRAPE_COVERS_DIR)):     # scraped covers live under data/scrape_covers
        cand = os.path.normpath(os.path.join(base, rel_path))
        if cand.startswith(base + os.sep) and os.path.isfile(cand):
            src = cand
            break
    if not src:
        return None         # never read outside the app folder
    ext = os.path.splitext(src)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif") or os.path.getsize(src) < 1024:
        return None
    name = _safe(stem) + ext
    shutil.copyfile(src, os.path.join(db.COVERS_DIR, name))
    return name


def download_cover(url, stem, alternatives=(), picked=False):
    """Save the first of url/alternatives that is a real image (>1 KB).
    picked: the user chose this image, so skip the repeated-placeholder check."""
    for candidate in [url, *alternatives]:
        name = _download_one(candidate, stem, picked)
        if name:
            return name
    return None


def _download_one(url, stem, picked=False):
    if not url or not re.match(r"^https?://", str(url), re.I):
        return None         # only fetch real web addresses
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
    except requests.RequestException:
        return None
    ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip()
    if not ctype.startswith("image/") or len(r.content) < 1024 or JUNK_COVER.search(r.url or ""):
        return None         # placeholders ("no image", 1×1 pixels) are left blank
    if not picked and is_placeholder(r.content, stem):
        return None
    ext = os.path.splitext(url.split("?")[0])[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"):
        ext = mimetypes.guess_extension(ctype) or ".jpg"
    name = _safe(stem) + ext
    with open(os.path.join(db.COVERS_DIR, name), "wb") as f:
        f.write(r.content)
    return name


# ---------------------------------------------------------------- import

def save_record(record, update_existing=True):
    """Insert a new CD or refresh an existing one. Returns (action, cd_id)."""
    existing_id = db.find_existing(record)
    stem = f"{record.get('source', 'manual')}-{record.get('source_id') or uuid.uuid4().hex[:8]}"
    if existing_id is None:
        data = {k: record.get(k) for k in db.SOURCE_FIELDS if record.get(k) not in (None, "")}
        if record.get("title_en"):
            data["title_en"] = record["title_en"]
        data.update(source=record.get("source"), source_id=record.get("source_id"),
                    voice_actors=record.get("voice_actors") or [], tags=record.get("tags") or [],
                    source_checked=db.now())
        data["cover_path"] = copy_local_cover(record.get("cover_file"), stem) or \
            download_cover(record.get("cover_url"), stem, record.get("cover_alt_urls") or ())
        if record.get("owned_hint"):
            data["owned"] = True
        return "added", db.insert_cd(data)
    if not update_existing:
        return "skipped", existing_id
    cd = db.get_cd(existing_id)
    cross = is_cross_source(cd, record)
    data = {k: record[k] for k in db.SOURCE_FIELDS if record.get(k) not in (None, "", [])
            and k != "source_url" and not (cross and cd.get(k) not in (None, "", []))}
    if record.get("title_en") and not cd.get("title_en"):
        data["title_en"] = record["title_en"]
    if not cross:
        data["source_url"] = record.get("source_url")
        data["source_checked"] = db.now()
    if not cd.get("source"):
        data.update(source=record.get("source"), source_id=record.get("source_id"))
    if record.get("voice_actors") and (not cross or not cd["voice_actors"]):
        data["voice_actors"] = record["voice_actors"]
    if cross:   # remember the other source's page as an extra link
        known = {l.get("url") for l in cd.get("links") or []}
        if record.get("source_url") and record["source_url"] not in known:
            data["links"] = (data.get("links") or cd.get("links") or []) + [
                {"label": f"{SOURCE_NAMES.get(record.get('source'), record.get('source'))} entry",
                 "url": record["source_url"], "note": None}]
    if record.get("tags"):
        merged = list(cd["tags"])
        merged += [t for t in record["tags"] if t.lower() not in {x.lower() for x in merged}]
        data["tags"] = merged
    cover_missing = not cd.get("cover_path") or not os.path.exists(
        os.path.join(db.COVERS_DIR, cd["cover_path"]))
    if record.get("cover_url") and (cover_missing or (not cross and record["cover_url"] != cd.get("cover_url"))):
        data["cover_path"] = download_cover(record["cover_url"], stem, record.get("cover_alt_urls") or ()) \
            or cd.get("cover_path")
    db.update_cd(existing_id, data)
    return "updated", existing_id


def start_import(preview_id, keys=None, update_existing=True, owned=False):
    with _lock:
        prev = _previews.get(preview_id)
    if not prev:
        raise KeyError("That preview expired — search again.")
    items = [i for i in prev["items"] if keys is None or i["key"] in keys]
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "state": "running", "total": len(items), "done": 0,
           "current": None, "results": [], "error": None}
    _jobs[job_id] = job

    def run():
        console(f"[import  ] {len(items)} CDs")
        for item in items:
            rec = item["record"]
            job["current"] = rec["title"]
            name = f"「{rec['title']}」 ({rec.get('source')} #{rec.get('source_id')})"
            try:
                action, cd_id = save_record(rec, update_existing=update_existing)
                if owned and action == "added":
                    db.update_cd(cd_id, {"owned": True})
                job["results"].append({"title": rec["title"], "action": action, "id": cd_id})
                console(f"[import  ] {job['done'] + 1}/{len(items)}  {action}: {name}")
            except Exception as e:  # keep going; report per item
                job["results"].append({"title": rec["title"], "action": "error", "error": str(e)})
                console(f"[import  ] {job['done'] + 1}/{len(items)}  ERROR {name}: {e}")
            job["done"] += 1
        job["current"] = None
        job["state"] = "done"
        console(f"[import  ] finished: " + ", ".join(
            f"{sum(1 for r in job['results'] if r['action'] == a)} {a}" for a in ("added", "updated", "skipped", "error")
            if any(r["action"] == a for r in job["results"])))

    threading.Thread(target=run, daemon=True).start()
    return job


def get_job(job_id):
    return _jobs.get(job_id)


def active_catalog_job():
    return next((j for j in _jobs.values() if j.get("kind") == "catalog" and j["state"] == "running"), None)


def console(msg):
    """One timestamped line in the app's console window (never fails on a non-UTF-8 console)."""
    line = f"  {time.strftime('%H:%M:%S')} {msg}\n"
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        sys.stdout.write(line.encode(enc, "replace").decode(enc))
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


def start_catalog_build(srcs, details=False, fresh=False):
    """Scrape one or more sources into data/catalogs/<source>.json in the background (resumable)."""
    import catalogs
    if not isinstance(srcs, (list, tuple)):
        srcs = [srcs]
    if active_catalog_job():
        raise RuntimeError("A catalog is already being built — wait for it or stop it first.")
    job = {"id": uuid.uuid4().hex[:12], "kind": "catalog", "source": srcs[0].key,
           "queue": [s.key for s in srcs], "state": "running", "phase": "starting", "done": 0, "total": 0,
           "current": "Starting…", "cancel": False, "started": time.time(), "details": details,
           "records": 0, "results": {}}
    _jobs[job["id"]] = job

    def log(phase, done, total, msg):
        job.update(phase=phase, done=done, total=total, current=msg)
        count = f"{done}/{total}  " if total else ""
        console(f"[{job['source']:8}] [{phase:8}] {count}{msg}")

    def run():
        import va_names
        console(f"Catalog build started: {', '.join(job['queue'])}" + (" (fresh)" if fresh else ""))
        job.update(phase="names", current="Voice actor names (rukoji.com/va/)…")
        try:
            va_names.build(log=lambda msg: job.update(current=msg))
        except Exception as e:      # only helps matching names; the catalogs don't need it
            console(f"Voice actor name list skipped: {e}")
        if job["cancel"]:
            console("Stop pressed: no catalog was started.")
        for src in srcs:
            if job["cancel"]:
                break
            job.update(source=src.key, phase="starting", done=0, total=0, current=f"Starting {src.name}…")
            cat = catalogs.Catalog.open_for_build(src.key, fresh=fresh)   # never wipes saved CDs
            console(f"[{src.key:8}] building -> {catalogs.location(src.key)}"
                    + (f" (resuming, {len(cat.records)} CDs saved)" if cat.records else ""))
            src.stop_check = lambda: job["cancel"]      # also ends rate-limit waits early
            try:
                src.build_catalog(cat, details=details, log=log, should_stop=lambda: job["cancel"])
                job["results"][src.key] = "done"
            except KeyboardInterrupt:
                cat.save()
                job["results"][src.key] = "stopped"
            except Exception as e:
                cat.save()
                job["results"][src.key] = f"failed: {e}"
                console(f"[{src.key:8}] FAILED: {e}\n" + traceback.format_exc())
            finally:
                job["records"] = len(cat.records)
                del src.stop_check
            console(f"[{src.key:8}] {job['results'][src.key]}: {len(cat.records)} CDs, {len(cat.series)} series saved")
        failed = {k: v for k, v in job["results"].items() if v.startswith("failed")}
        job["state"] = "cancelled" if job["cancel"] else ("error" if failed and len(failed) == len(srcs) else "done")
        if failed:
            job["error"] = "; ".join(f"{k} {v}" for k, v in failed.items())
        console(f"Catalog build {job['state']} after {int((time.time() - job['started']) / 60)} min")

    threading.Thread(target=run, daemon=True).start()
    return job


def active_crawl():
    return next((j for j in _jobs.values() if j.get("kind") == "crawl" and j["state"] == "running"), None)


def start_crawl(src):
    """Import every archived CD of a source in the background (resumable: skips ones already imported)."""
    if active_crawl():
        return active_crawl()
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "kind": "crawl", "source": src.key, "state": "running", "phase": "Reading the archive index…",
           "total": 0, "done": 0, "current": None, "counts": {"added": 0, "updated": 0, "skipped": 0, "error": 0},
           "errors": [], "results": [], "cancel": False, "started": time.time()}
    _jobs[job_id] = job

    def run():
        try:
            ids = src.archived_ids()
            have = {r[0] for r in db.db().execute("SELECT source_id FROM cds WHERE source = ?", (src.key,))}
            # CDs merged into an entry from another source keep the otomex page as a link
            for (links,) in db.db().execute("SELECT links FROM cds WHERE links LIKE '%otomex.net/cd/%'"):
                have.update(re.findall(r"otomex\.net/cd/(\d+)", links))
            todo = [i for i in ids if str(i) not in have]
            src.stop_check = lambda: job["cancel"]
            job.update(total=len(todo), phase=f"{len(ids)} CDs archived, {len(ids) - len(todo)} already imported")
            for cd_id in todo:
                if job["cancel"]:
                    job["state"] = "cancelled"
                    return
                job["current"] = f"otomex #{cd_id}"
                try:
                    rec = src.fetch_cd(cd_id, delay=src.crawl_delay, patient=True)
                    job["current"] = rec["title"]
                    action, _ = save_record(rec, update_existing=True)
                    job["counts"][action] += 1
                    console(f"[crawl   ] {job['done'] + 1}/{job['total']}  {action}: 「{rec['title']}」 (otomex #{cd_id})")
                except KeyboardInterrupt:
                    job["state"] = "cancelled"
                    return
                except Exception as e:  # keep crawling
                    job["counts"]["error"] += 1
                    console(f"[crawl   ] {job['done'] + 1}/{job['total']}  ERROR otomex #{cd_id}: {e}")
                    job["errors"] = (job["errors"] + [f"#{cd_id}: {e}"])[-20:]
                job["done"] += 1
            job["state"] = "done"
        except Exception as e:
            job.update(state="error", error=str(e))
        finally:
            job["current"] = None
            src.__dict__.pop("stop_check", None)    # searches and previews must not see this job's Stop

    threading.Thread(target=run, daemon=True).start()
    return job


def manual_record(payload):
    """Normalise the manual-entry form into a record."""
    rec = {k: payload.get(k) for k in db.EDITABLE_FIELDS if k in payload}
    rec["voice_actors"] = payload.get("voice_actors") or []
    rec["tags"] = payload.get("tags") or []
    rec["source"] = None
    return rec


def dumps(o):
    return json.dumps(o, ensure_ascii=False, default=str)
