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

from core import db
from scanning import folderparts
from core import library
from audio import transcribe
from meta import series_fill

CODE_RE = re.compile(r"(?<![A-Za-z0-9])([RBV]J)(\d{6,8})(?!\d)", re.I)
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
COVER_HINT = re.compile(r"cover|jacket|main|thumb|package|ジャケ|表紙", re.I)
DLSITE_SITE = {"RJ": "maniax", "BJ": "bl", "VJ": "pro"}

_state = {"job": None}


def settings_path():
    return os.path.join(db.DATA_DIR, "collection.json")


def get_settings():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            s = {"directory": None, "last_scan": None, **json.load(f)}
    except (OSError, ValueError):
        s = {"directory": None, "last_scan": None}
    dirs = s.get("directories")
    if not isinstance(dirs, list):
        dirs = [s["directory"]] if s.get("directory") else []     # saved before there could be several
    s["directories"] = dirs
    s["directory"] = dirs[0] if dirs else None
    return s


def save_settings(**kw):
    s = {**get_settings(), **kw}
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(settings_path(), "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)
    return s


def set_directories(paths):
    """Save the Main Collection folders: a list, or text with one folder per line."""
    if isinstance(paths, str):
        paths = paths.splitlines()
    out, seen = [], set()
    for p in paths or []:
        p = (p or "").strip().strip('"')
        if not p:
            continue
        if not os.path.isdir(p):
            raise ValueError(f"Folder not found: {p}")
        p = os.path.abspath(p)
        if os.path.normcase(p) not in seen:
            seen.add(os.path.normcase(p))
            out.append(p)
    return save_settings(directories=out, directory=out[0] if out else None)


set_directory = set_directories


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
    # one work when every sub-folder with audio is a part of it (SE / no-SE versions, main story, bonus,
    # formats, discs); folders holding only images or text never split a work
    audio_dirs = [d for d in dirs if folderparts.has_audio(d.path)]
    if not audio_dirs:          # e.g. an archive plus an illustrations folder: still one work
        return any(e.is_file() for e in entries) or all(folderparts.is_part(d.name) for d in dirs)
    return all(folderparts.is_part(d.name) for d in audio_dirs)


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


def build_record(path, entries, root, primary=True):
    name = os.path.basename(path)
    code = find_code(name)
    if not code:    # code in a parent folder name, below the root
        rel_parts = os.path.relpath(path, root).split(os.sep)[:-1]
        code = next((c for c in map(find_code, reversed(rel_parts)) if c), None)
    audio = _audio_files(path)
    rel = os.path.relpath(path, root)
    sid = rel.replace(os.sep, "/") if primary else os.path.abspath(path).replace(os.sep, "/")
    stem = f"folder-{code or uuid.uuid5(uuid.NAMESPACE_URL, sid.lower()).hex[:10]}"
    title = clean_title(name, code)
    rec = {"title": title, "title_jp": title if re.search(r"[぀-ヿ㐀-鿿]", title) else None,
           "catalog_no": code, "source": "folder", "source_id": sid,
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
    roots = get_settings()["directories"]
    if not roots:
        raise ValueError("Choose a Main Collection folder first.")
    missing = [r for r in roots if not os.path.isdir(r)]
    if len(missing) == len(roots):
        raise ValueError(f"Can't find {missing[0]} — is the drive connected?")
    if active_job():
        return active_job()
    job = {"id": uuid.uuid4().hex[:12], "kind": "collection", "state": "running", "roots": roots,
           "found": 0, "added": 0, "skipped_known": 0, "no_audio": 0, "errors": [], "current": None,
           "titles": [], "started": time.time(), "cancel": False}
    _state["job"] = job
    library._jobs[job["id"]] = job

    def run():
        try:
            known = known_dirs()
            for i, root in enumerate(roots):
                if job["cancel"]:
                    break
                if root in missing:
                    job["errors"] = (job["errors"] + [f"{root}: folder not found (drive disconnected?)"])[-20:]
                    continue
                for path, entries in walk_works(root, known, lambda: job["cancel"]):
                    job["found"] += 1
                    job["current"] = os.path.basename(path)
                    try:
                        rec, n_audio = build_record(path, entries, root, primary=(i == 0))
                        if db.is_ignored(rec):          # you deleted this folder's CD before
                            job["ignored"] = job.get("ignored", 0) + 1
                            continue
                        if not n_audio:
                            job["no_audio"] += 1        # still imported: images/PDFs only works exist too
                        cd_id = db.insert_cd(rec)
                        series_fill.fill(cd_id, roots)      # same CD in a catalog, or a series folder above it
                        known.add(os.path.normcase(rec["audio_dir"]))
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
