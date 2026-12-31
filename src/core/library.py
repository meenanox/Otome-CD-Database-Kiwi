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

from core import db, facts, jobs
from importers.base import USER_AGENT

COMPARE_FIELDS = ("title", "title_jp", "title_romaji", "release_date", "catalog_no", "label", "series",
                  "cd_type", "audience", "scenario", "illustrator", "tracks", "runtime", "genres",
                  "original_work", "original_author", "dummy_head", "credits")
PROSE_FIELDS = ("synopsis", "characters")     # compared too, unless the caller asks for the short check
FIELD_LABELS = {"title": "Title", "title_jp": "Japanese title", "title_romaji": "Romaji title", "release_date": "Release",
                "catalog_no": "Catalogue no.", "label": "Label", "series": "Series",
                "cd_type": "Type", "audience": "Audience", "scenario": "Scenario", "illustrator": "Illustrator",
                "tracks": "Tracklist", "voice_actors": "Voice actors", "tags": "Tags",
                "runtime": "Runtime", "genres": "Genre", "original_work": "Based on",
                "original_author": "Original author", "dummy_head": "Dummy-head mic",
                "credits": "Other credits", "title_en": "English title",
                "synopsis": "Story", "characters": "Characters"}

JUNK_COVER = re.compile(r"no-?image|noimage|now_?printing|/images/P/\.|transparent-pixel|blank\.gif", re.I)
SOURCE_NAMES = {"rukoji": "rukoji.com", "team-e": "TEAM Entertainment", "otomex": "otomex.net (archive)",
                "dlsite-girls": "DLsite Girls", "dlsite-garumani": "DLsite がるまに",
                "stellaplayer": "ステラプレイヤー", "skitdolce": "SKiT Dolce",
                "otome18x": "女性向けシチュエーションCD Wiki"}


def source_label(key):
    """A source key as people read it: SOURCE_NAMES first, else the registered source's own name."""
    if key in SOURCE_NAMES:
        return SOURCE_NAMES[key]
    from importers import SOURCES     # here, not at the top: importers load late
    src = SOURCES.get(key)
    return src.name if src and src.name else key


_previews = {}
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
    if field == "runtime":         # 64:12 and 1:04:12 are the same length
        return facts.seconds(v) or facts.tidy({"runtime": v})["runtime"]
    if field in PROSE_FIELDS:      # a site's <br> vs newlines isn't a change, and long text is abbreviated
        return re.sub(r"\s+", " ", str(v or "")).strip() or None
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
    if field in PROSE_FIELDS:
        text = re.sub(r"\s+", " ", str(v or "")).strip()
        return (text[:120] + "…") if len(text) > 120 else (text or "—")
    return v if v not in (None, "") else "—"


def compare(record, prose=True):
    """How does an online record relate to the library?

    `prose` adds the story and the characters block to the comparison (an import can fill those in);
    the phone's review asks only whether a CD is already here, so it leaves them out."""
    record = facts.tidy(record)
    existing_id = db.find_existing(record)
    if not existing_id:
        # deleted with "don't bring back": shown, but left unticked
        return {"status": "ignored" if db.is_ignored(record) else "new", "existing_id": None, "diff": []}
    cd = db.get_cd(existing_id)
    cross = is_cross_source(cd, record)
    mine = set(cd.get("edited") or [])
    diff = []
    for f in COMPARE_FIELDS + (PROSE_FIELDS if prose else ()) + ("voice_actors", "tags"):
        theirs = record.get(f)
        if theirs in (None, "", []):
            continue
        ours = cd.get(f)
        if f == "audience":
            if not _new_audience(cd, record):
                continue
        elif (cross or f in mine) and f != "tags" and ours not in (None, "", []):
            continue        # another source owns this field, or you set it yourself; only fill gaps
        if f == "tags":   # only report tags we don't have yet
            if not {(t or "").lower() for t in theirs} - {(t or "").lower() for t in ours or []}:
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


def _new_audience(cd, record):
    """The audience an import may give this CD, or None. Shops call a CD all-ages when it simply isn't marked, so Adult
    from any source beats an All-Ages you didn't choose yourself, and an import never makes an Adult CD All-Ages."""
    ours, theirs = cd.get("audience"), record.get("audience")
    if not ours:
        return theirs
    return theirs if theirs == "Adult" != ours and "audience" not in (cd.get("edited") or []) else None


def make_preview(series, records, kind="series"):
    pid = uuid.uuid4().hex[:12]
    items, seen = [], set()
    for n, r in enumerate(facts.tidy(r) for r in records):
        c = compare(r)
        key = f"{r['source']}:{r['source_id']}"
        if key in seen:     # no source id, or listed twice: each row is still ticked on its own
            key = f"{key}#{n}"
        seen.add(key)
        items.append({"key": key, "record": r, **c})
    with _lock:
        _previews[pid] = {"series": series, "items": items, "created": time.time()}
        for k in [k for k, v in _previews.items() if time.time() - v["created"] > 3600]:
            _previews.pop(k, None)
    counts = {s: sum(1 for i in items if i["status"] == s) for s in ("new", "changed", "in_library", "ignored")}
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
                        with db.transaction():
                            db.db().execute("UPDATE cds SET cover_path = NULL WHERE cover_path = ?",
                                            (_safe(old) + ext,))
            _hashes["seen"].pop(h, None)
        if len(_hashes["seen"]) > 20000:     # only recent hashes matter
            _hashes["seen"] = dict(list(_hashes["seen"].items())[-10000:])
        os.makedirs(os.path.dirname(_hash_file()), exist_ok=True)
        with open(_hash_file(), "w", encoding="utf-8") as f:
            f.write(json.dumps(_hashes))        # json.dump(…, f) is several times slower
        return junk


def copy_local_cover(rel_path, stem):
    """Copy a cover that already sits under the app folder (e.g. covers/…) into data/covers."""
    if not rel_path:
        return None
    import shutil
    roots = (os.path.normpath(db.LIBRARY_DIR), os.path.normpath(db.ROOT))
    src = None
    for base in (*roots, os.path.normpath(db.SCRAPE_COVERS_DIR)):   # scraped covers live under data/scrape_covers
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
    record = facts.tidy(record)
    existing_id = db.find_existing(record)
    stem = f"{record.get('source') or 'manual'}-{record.get('source_id') or uuid.uuid4().hex[:8]}"
    if existing_id is None:
        data = {k: record.get(k) for k in db.SOURCE_FIELDS if record.get(k) not in (None, "")}
        if record.get("title_en"):
            data["title_en"] = record["title_en"]
        data.update(source=record.get("source"), source_id=record.get("source_id"),
                    voice_actors=record.get("voice_actors") or [], tags=record.get("tags") or [],
                    source_checked=db.now())
        if record.get("genre_tags"):
            data["genre_tags"] = record["genre_tags"]
        data["cover_path"] = copy_local_cover(record.get("cover_file"), stem) or \
            download_cover(record.get("cover_url"), stem, record.get("cover_alt_urls") or ())
        if record.get("owned_hint"):
            data["owned"] = True
        return "added", db.insert_cd(data)
    if not update_existing:
        return "skipped", existing_id
    cd = db.get_cd(existing_id)
    cross = is_cross_source(cd, record)
    mine = set(cd.get("edited") or [])     # fields you set yourself stay as they are
    data = {k: record[k] for k in db.SOURCE_FIELDS if record.get(k) not in (None, "", [])
            and k not in ("source_url", "links", "audience") and not (cross and cd.get(k) not in (None, "", []))
            and not (k in mine and cd.get(k) not in (None, "", []))}
    if _new_audience(cd, record):
        data["audience"] = record["audience"]
    if record.get("title_en") and not cd.get("title_en"):
        data["title_en"] = record["title_en"]
    if not cross:
        data["source_url"] = record.get("source_url")
        data["source_checked"] = db.now()
    if not cd.get("source"):
        data.update(source=record.get("source"), source_id=record.get("source_id"))
    if record.get("voice_actors") and (not (cross or "voice_actors" in mine) or not cd["voice_actors"]):
        data["voice_actors"] = record["voice_actors"]
    if record.get("genre_tags") and (not cross or not any(t["kind"] == "genre" for t in cd["tag_items"])):
        data["genre_tags"] = record["genre_tags"]
    # links are only ever added: the "… entry" links from matches and your own stay
    links = list(cd.get("links") or [])
    known = {l.get("url") for l in links}
    for l in record.get("links") or []:
        if l.get("url") and l["url"] not in known:
            links.append(l)
            known.add(l["url"])
    if cross:   # remember the other source's page as an extra link
        if record.get("source_url") and record["source_url"] not in known:
            links.append({"label": f"{source_label(record.get('source'))} entry",
                          "url": record["source_url"], "note": None})
    if len(links) > len(cd.get("links") or []):
        data["links"] = links
    if record.get("tags"):
        merged = list(cd["tags"])
        merged += [t for t in record["tags"] if t and t.lower() not in {x.lower() for x in merged}]
        data["tags"] = merged
    cover_missing = not cd.get("cover_path") or not os.path.exists(
        os.path.join(db.COVERS_DIR, cd["cover_path"]))
    if record.get("cover_url") and (cover_missing or (not cross and "cover" not in mine
                                                      and record["cover_url"] != cd.get("cover_url"))):
        data["cover_path"] = download_cover(record["cover_url"], stem, record.get("cover_alt_urls") or ()) \
            or cd.get("cover_path")
    db.update_cd(existing_id, data)
    return "updated", existing_id


def on_import(preview_id, fn):
    """Run fn() once an import from this preview finishes."""
    with _lock:
        if preview_id in _previews:
            _previews[preview_id]["after_import"] = fn


def refresh_record(record):
    """Read a thin search hit's own page before it is saved: an all-source search asks the shops for
    titles only, so the record it brings back can be no more than a title, a price and a picture."""
    from importers import SOURCES        # late import: importing the sources pulls in core.db
    src = SOURCES.get(record.get("source"))
    if not src:
        return record
    try:
        return src.refresh(record)
    except Exception:
        return record                    # a site that doesn't answer mustn't lose the CD


def start_import(preview_id, keys=None, update_existing=True, owned=False):
    with _lock:
        prev = _previews.get(preview_id)
    if not prev:
        raise KeyError("That preview expired — search again.")
    items = [i for i in prev["items"] if keys is None or i["key"] in keys]
    job = jobs.new("import", total=len(items), done=0, current=None, results=[])

    def run():
        console(f"[import  ] {len(items)} CDs")
        for item in items:
            rec = refresh_record(item["record"])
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
        after = prev.pop("after_import", None)
        if after:
            try:
                after()
            except Exception as e:
                console(f"[import  ] couldn't save the rukoji checkpoint: {e}")
        job["state"] = "done"
        console(f"[import  ] finished: " + ", ".join(
            f"{sum(1 for r in job['results'] if r['action'] == a)} {a}" for a in ("added", "updated", "skipped", "error")
            if any(r["action"] == a for r in job["results"])))

    jobs.launch(job, run)
    return job


def get_job(job_id):
    return jobs.get(job_id)


def active_catalog_job():
    return jobs.active("catalog")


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
    from core import catalogs
    if not isinstance(srcs, (list, tuple)):
        srcs = [srcs]
    with jobs.lock:
        if active_catalog_job():
            raise RuntimeError("A catalog is already being built — wait for it or stop it first.")
        job = jobs.new("catalog", source=srcs[0].key, queue=[s.key for s in srcs], phase="starting", done=0, total=0,
                       current="Starting…", cancel=False, details=details, records=0, results={})

    def log(phase, done, total, msg):
        job.update(phase=phase, done=done, total=total, current=msg)
        count = f"{done}/{total}  " if total else ""
        console(f"[{job['source']:8}] [{phase:8}] {count}{msg}")

    def run():
        from core import va_names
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

    jobs.launch(job, run)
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
