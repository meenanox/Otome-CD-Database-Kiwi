"""Main Collection directory: scan a folder of downloaded works (DLsite etc.) into the library.

Nothing is matched online. Each work folder becomes one CD entry, marked owned, with its
audio folder linked, a cover picked from the folder's images, and the DLsite code
(RJ/BJ/VJ + digits) kept as the catalogue number so it can be matched later.

Re-scans are cheap: the walk only lists directories, and a folder that is already in the
library (same audio folder) is skipped without looking inside it.
"""
import json
import os
import re
import shutil
import threading
import time
import uuid

import db
import library
import transcribe

CODE_RE = re.compile(r"(?<![A-Za-z0-9])([RBV]J)(\d{6,8})(?!\d)", re.I)
# Sub-folders that are parts of one work (discs, bonuses, mixes), not separate works.
PART_RE = re.compile(r"本編|本篇|本体|特典|おまけ|オマケ|ボーナス|bonus|extra|disc|cd\s*\d|mp3|wav|flac|"
                     r"se\s*(あり|なし|有|無)|voice|track|台本|script|illust|イラスト|^\d+[\s_.\-]", re.I)
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
COVER_HINT = re.compile(r"cover|jacket|main|thumb|package|ジャケ|表紙", re.I)
DLSITE_SITE = {"RJ": "maniax", "BJ": "bl", "VJ": "pro"}

_state = {"job": None}


def settings_path():
    return os.path.join(db.DATA_DIR, "collection.json")


def get_settings():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            return {"directory": None, "last_scan": None, **json.load(f)}
    except (OSError, ValueError):
        return {"directory": None, "last_scan": None}


def save_settings(**kw):
    s = {**get_settings(), **kw}
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(settings_path(), "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)
    return s


def set_directory(path):
    path = (path or "").strip().strip('"')
    if path and not os.path.isdir(path):
        raise ValueError(f"Folder not found: {path}")
    return save_settings(directory=os.path.abspath(path) if path else None)


# ---------------------------------------------------------------- walking

def find_code(name):
    m = CODE_RE.search(name)
    return (m.group(1).upper() + m.group(2)) if m else None


def _entries(path):
    try:
        with os.scandir(path) as it:
            return list(it)
    except OSError:
        return []


def _is_work(path, entries):
    """Is this folder one work (stop here), or a container to look inside?"""
    name = os.path.basename(path)
    if find_code(name):
        return True
    dirs = [e for e in entries if e.is_dir(follow_symlinks=False)]
    if any(os.path.splitext(e.name)[1].lower() in transcribe.AUDIO_EXTS for e in entries if e.is_file()):
        return True
    if not dirs:
        return bool(entries)            # a bare folder of files (booklet, images) still counts
    return all(PART_RE.search(d.name) for d in dirs)


def walk_works(root, known, stop=lambda: False):
    """Yield (path, entries) for each work folder under root that isn't in `known`."""
    stack = [root]
    while stack and not stop():
        path = stack.pop()
        if os.path.normcase(path) in known:
            continue                    # already imported: don't look inside
        entries = _entries(path)
        if path != root and _is_work(path, entries):
            yield path, entries
            continue
        stack.extend(sorted((e.path for e in entries if e.is_dir(follow_symlinks=False)), reverse=True))


def _audio_files(path):
    out = []
    for dp, dns, fns in os.walk(path):
        dns.sort()
        for fn in sorted(fns, key=lambda s: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]):
            if os.path.splitext(fn)[1].lower() in transcribe.AUDIO_EXTS:
                out.append(os.path.join(dp, fn))
    return out


def _pick_cover(path, entries):
    imgs = [e for e in entries if e.is_file() and os.path.splitext(e.name)[1].lower() in IMAGE_EXTS]
    if not imgs:     # one level down (e.g. a "cover" or "illust" folder)
        for d in (e for e in entries if e.is_dir(follow_symlinks=False)):
            imgs += [e for e in _entries(d.path) if e.is_file()
                     and os.path.splitext(e.name)[1].lower() in IMAGE_EXTS and COVER_HINT.search(e.name)]
    hinted = [e for e in imgs if COVER_HINT.search(e.name)]
    pool = hinted or imgs
    pool = [e for e in pool if e.stat().st_size >= 8 * 1024]
    return max(pool, key=lambda e: e.stat().st_size).path if pool else None


def _save_cover(src, stem):
    ext = os.path.splitext(src)[1].lower()
    name = library._safe(stem) + ext
    try:
        shutil.copyfile(src, os.path.join(db.COVERS_DIR, name))
        return name
    except OSError:
        return None


def clean_title(name, code):
    t = re.sub(r"[\[【(]?\s*" + CODE_RE.pattern + r"\s*[\]】)]?", " ", name, flags=re.I)
    t = t.strip(" \t_-")
    return t or code or name


def build_record(path, entries, root):
    name = os.path.basename(path)
    code = find_code(name)
    if not code:    # code in a parent folder name, below the root
        rel_parts = os.path.relpath(path, root).split(os.sep)[:-1]
        code = next((c for c in map(find_code, reversed(rel_parts)) if c), None)
    audio = _audio_files(path)
    rel = os.path.relpath(path, root)
    stem = f"folder-{code or uuid.uuid5(uuid.NAMESPACE_URL, rel.lower()).hex[:10]}"
    title = clean_title(name, code)
    rec = {"title": title, "title_jp": title if re.search(r"[぀-ヿ㐀-鿿]", title) else None,
           "catalog_no": code, "source": "folder", "source_id": rel.replace(os.sep, "/"),
           "audio_dir": os.path.abspath(path), "owned": True, "formats": ["WEB RIP"],
           "tags": ["Folder import"],
           "tracks": [{"no": i + 1, "title": os.path.splitext(os.path.basename(p))[0], "duration": None}
                      for i, p in enumerate(audio[:150])],
           "source_checked": db.now()}
    if code:
        site = DLSITE_SITE.get(code[:2], "maniax")
        rec["links"] = [{"label": "DLsite page", "note": code,
                         "url": f"https://www.dlsite.com/{site}/work/=/product_id/{code}.html"}]
    cover = _pick_cover(path, entries)
    rec["cover_path"] = _save_cover(cover, stem) if cover else None
    return {k: v for k, v in rec.items() if v not in (None, "", [])}, len(audio)


# ---------------------------------------------------------------- job

def known_dirs():
    return {os.path.normcase(r[0]) for r in db.db().execute(
        "SELECT audio_dir FROM cds WHERE audio_dir IS NOT NULL")}


def active_job():
    j = _state["job"]
    return j if j and j["state"] == "running" else None


def start_scan():
    root = get_settings()["directory"]
    if not root:
        raise ValueError("Choose the Main Collection folder first.")
    if not os.path.isdir(root):
        raise ValueError(f"Can't find {root} — is the drive connected?")
    if active_job():
        return active_job()
    job = {"id": uuid.uuid4().hex[:12], "kind": "collection", "state": "running", "root": root,
           "found": 0, "added": 0, "skipped_known": 0, "no_audio": 0, "errors": [], "current": None,
           "titles": [], "started": time.time(), "cancel": False}
    _state["job"] = job
    library._jobs[job["id"]] = job

    def run():
        try:
            known = known_dirs()
            for path, entries in walk_works(root, known, lambda: job["cancel"]):
                job["found"] += 1
                job["current"] = os.path.basename(path)
                try:
                    rec, n_audio = build_record(path, entries, root)
                    if not n_audio:
                        job["no_audio"] += 1        # still imported: images/PDFs only works exist too
                    db.insert_cd(rec)
                    job["added"] += 1
                    job["titles"] = (job["titles"] + [rec["title"]])[-8:]
                except Exception as e:
                    job["errors"] = (job["errors"] + [f"{os.path.basename(path)}: {e}"])[-20:]
            job["skipped_known"] = len(known)
            job["state"] = "cancelled" if job["cancel"] else "done"
            save_settings(last_scan=db.now(), last_result={"added": job["added"], "errors": len(job["errors"])})
        except Exception as e:
            job.update(state="error", error=str(e))
        finally:
            job["current"] = None

    threading.Thread(target=run, daemon=True).start()
    return job


def fetch_metadata_status():
    """How many folder imports carry a DLsite code, i.e. can be matched to their store page."""
    con = db.db()
    with_code = con.execute("SELECT COUNT(*) FROM cds WHERE source = 'folder' AND catalog_no IS NOT NULL").fetchone()[0]
    total = con.execute("SELECT COUNT(*) FROM cds WHERE source = 'folder'").fetchone()[0]
    return {"folder_imports": total, "with_code": with_code, "without_code": total - with_code}
