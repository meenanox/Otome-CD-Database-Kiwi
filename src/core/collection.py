"""Main Collection directory: scan a folder of downloaded works (DLsite etc.) into the library.

Nothing is matched online. Each work folder becomes one CD entry, marked owned, with its
audio folder linked, a cover picked from the folder's images, and the DLsite code
(RJ/BJ/VJ + digits) kept as the catalogue number so it can be matched later.

Re-scans are cheap: the walk only lists directories, and a folder that is already in the
library (same audio folder) is skipped without looking inside it.

Archives have two modes. "Keep zipped" leaves each .zip / .7z / .rar in place and imports it as its
own CD, read straight from the archive. "Unzip and delete zip" unpacks each one next to itself,
imports the folder, then sends the original archive to the Recycle Bin once unpacking succeeds.
Password-protected archives are left alone in both modes.
"""
import json
import os
import re
import shutil
import uuid

from core import db, jobs
from scanning import archives
from scanning import folderparts
from core import library
from audio import transcribe
from meta import series_fill

CODE_RE = re.compile(r"(?<![A-Za-z0-9])([RBV]J)(\d{6,8})(?!\d)", re.I)
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
COVER_HINT = re.compile(r"cover|jacket|main|thumb|package|ジャケ|表紙", re.I)
DLSITE_SITE = {"RJ": "maniax", "BJ": "bl", "VJ": "pro"}
UNPACK_EXTS = {".zip", ".7z", ".rar"}
SPLIT_RAR = re.compile(r"(?i)\.part0*(\d+)\.rar$")
UNPACKED_MARK = ".unpacked-from"        # left in an unpacked folder: which archive it came from
SKIP_DIRS = {"$recycle.bin", "system volume information", "@eadir", ".git"}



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
    if s.get("archive_mode") not in ("keep", "unzip"):
        # Older settings only had two independent ticks. Only an explicit unpack+delete pair is
        # migrated to unzip; anything else keeps archives, so an update never starts deleting them.
        s["archive_mode"] = "unzip" if s.get("unpack_archives") and s.get("delete_archives") else "keep"
    return s


def save_settings(**kw):
    s = {**get_settings(), **kw}
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(settings_path(), "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)
    return s


def set_options(archive_mode=None, unpack_archives=None, delete_archives=None):
    """Save the archive storage mode. The old two flags are accepted by older callers/tests:
    unpack+delete meant the unzip mode; any other combination maps to keeping archives."""
    if archive_mode is None and (unpack_archives is not None or delete_archives is not None):
        archive_mode = "unzip" if unpack_archives and delete_archives else "keep"
    if archive_mode is not None and archive_mode not in ("keep", "unzip"):
        raise ValueError("Choose either to keep archives zipped or to unzip and delete the zip.")
    kw = {}
    if archive_mode is not None:
        kw.update(archive_mode=archive_mode, unpack_archives=True, delete_archives=(archive_mode == "unzip"))
    elif unpack_archives is not None:
        kw["unpack_archives"] = bool(unpack_archives)
    if delete_archives is not None:
        kw["delete_archives"] = bool(delete_archives)
    return save_settings(**kw)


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
    if folderparts.tracks_in(path, [e.name for e in entries if e.is_file()]):
        return True
    if not dirs:
        return bool(entries)            # a bare folder of files (booklet, images) still counts
    # one work when every sub-folder with audio is a part of it (SE / no-SE versions, main story, bonus,
    # formats, discs); folders holding only images or text never split a work
    audio_dirs = [d for d in dirs if folderparts.has_audio(d.path)]
    if not audio_dirs:          # e.g. an archive plus an illustrations folder: still one work
        return any(e.is_file() for e in entries) or all(folderparts.is_part(d.name) for d in dirs)
    return folderparts.one_work([d.name for d in audio_dirs])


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
        tracks = set(folderparts.tracks_in(dp, fns))
        for fn in sorted(fns, key=lambda s: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]):
            if fn in tracks:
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


def build_archive_record(path, root, primary=True):
    """One archive = one CD, read straight from the archive. The archive stays in place."""
    view = archives.folder(path)                 # lightweight view: covers/subtitles are real, audio is not unpacked
    entries = _entries(view)
    base = view
    content_name = ""
    user_kids = [e for e in entries if e.name not in (archives.DONE, archives.VIEW_MARK)
                 and not e.name.startswith(".")]
    if len(user_kids) == 1 and user_kids[0].is_dir(follow_symlinks=False):
        base, content_name = user_kids[0].path, user_kids[0].name
    archive_name = os.path.basename(path)
    m = SPLIT_RAR.search(archive_name)
    stem_name = (archive_name[:m.start()] if m else os.path.splitext(archive_name)[0]).strip() or archive_name
    # Like unpacking, keep a DLsite code that only the archive's inner folder has.
    shown = content_name if find_code(content_name) and not find_code(stem_name) else stem_name
    code = find_code(shown) or find_code(stem_name)
    rel_parts = os.path.relpath(path, root).split(os.sep)[:-1]
    if not code:
        code = next((c for c in map(find_code, reversed(rel_parts)) if c), None)
    audio = _audio_files(base)
    rel = os.path.relpath(path, root)
    sid = rel.replace(os.sep, "/") if primary else os.path.abspath(path).replace(os.sep, "/")
    stem = f"archive-{code or uuid.uuid5(uuid.NAMESPACE_URL, sid.lower()).hex[:10]}"
    title = clean_title(shown, code)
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
    cover = _pick_cover(base, _entries(base))
    rec["cover_path"] = _save_cover(cover, stem) if cover else None
    return {k: v for k, v in rec.items() if v not in (None, "", [])}, len(audio)


# ---------------------------------------------------------------- archives

def find_archives(root, known):
    """Every .zip / .7z / .rar under root (the first volume of a split .partN.rar set), leaving out
    folders already in the library unless they have no audio (a work that's only an archive)."""
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d.lower() not in SKIP_DIRS and not d.startswith(".")
                        and not d.endswith(".unpacking")
                        and not (os.path.normcase(os.path.join(dp, d)) in known
                                 and folderparts.has_audio(os.path.join(dp, d))))
        for fn in sorted(fns, key=str.lower):
            m = SPLIT_RAR.search(fn)
            if os.path.splitext(fn)[1].lower() in UNPACK_EXTS and not (m and int(m.group(1)) > 1):
                out.append(os.path.join(dp, fn))
    return out


def _volumes(path):
    """The files that make up this archive: all parts of a split .partN.rar set, or just path."""
    folder, name = os.path.split(path)
    m = SPLIT_RAR.search(name)
    if not m:
        return [path]
    stem = name[:m.start()].lower()
    return [os.path.join(folder, f) for f in os.listdir(folder)
            if f.lower().startswith(stem) and SPLIT_RAR.fullmatch(f[len(stem):])]


def _to_recycle_bin(paths):
    """Send files to the Recycle Bin (Windows); elsewhere they are left in place. True when gone."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(wFunc=FO_DELETE, pFrom="\0".join(os.path.abspath(p) for p in paths) + "\0\0",
                         fFlags=FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not any(os.path.exists(p) for p in paths)


def _relink(old, new):
    """CDs linked to the archive file itself now point at the unpacked folder."""
    for cid, a, lp in db.db().execute("SELECT id, audio_dir, local_path FROM cds WHERE audio_dir = ? OR local_path = ?",
                                       (old, old)).fetchall():
        db.update_cd(cid, {k: new for k, v in (("audio_dir", a), ("local_path", lp)) if v == old})


def _fill_tracks(folder):
    """A CD already imported for the folder the archive sat in, with no tracks yet, gets the unpacked ones
    (unless it now holds several works, e.g. Vol.1.zip and Vol.2.zip unpacked side by side)."""
    entries = _entries(folder)
    audio_dirs = [e for e in entries if e.is_dir(follow_symlinks=False) and folderparts.has_audio(e.path)]
    if len(audio_dirs) > 1 and not _is_work(folder, entries):
        return
    for cid, tracks in db.db().execute("SELECT id, tracks FROM cds WHERE audio_dir = ?", (folder,)).fetchall():
        if tracks in (None, "", "[]"):
            audio = _audio_files(folder)
            if audio:
                db.update_cd(cid, {"tracks": [{"no": i + 1, "title": os.path.splitext(os.path.basename(p))[0], "duration": None}
                                              for i, p in enumerate(audio[:150])]})


def unpack_archive(path, delete=False):
    """Unpack an archive next to itself, into a folder named after it. Returns (status, folder):
    "unpacked", "done before" (that folder came from this archive already), "exists" (a folder of
    that name was already there, so it's left alone) or "password" (skipped). Raises ArchiveError."""
    name = os.path.basename(path)
    m = SPLIT_RAR.search(name)
    stem = (name[:m.start()] if m else os.path.splitext(name)[0]).strip() or name
    dest = os.path.join(os.path.dirname(path), stem)
    if os.path.exists(dest):
        try:
            with open(os.path.join(dest, UNPACKED_MARK), encoding="utf-8") as f:
                ours = f.read().strip() == name
        except OSError:
            ours = False
        if ours and delete:
            _relink(path, dest)
            _to_recycle_bin(_volumes(path))
        return ("done before" if ours else "exists"), dest
    if archives.needs_password(path):
        return "password", None
    tmp = dest + ".unpacking"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        archives.unpack_to(path, tmp)
    except BaseException as e:
        shutil.rmtree(tmp, ignore_errors=True)
        if isinstance(e, archives.ArchiveError) and "password" in str(e).lower():
            return "password", None
        raise
    inner = os.listdir(tmp)
    if len(inner) == 1 and os.path.isdir(os.path.join(tmp, inner[0])):
        # "Work.zip" holding just "Work\…": no Work\Work. Keep the inner name when only it has the DLsite code.
        if find_code(inner[0]) and not find_code(stem) and not os.path.exists(os.path.join(os.path.dirname(path), inner[0])):
            dest = os.path.join(os.path.dirname(path), inner[0])
        os.rename(os.path.join(tmp, inner[0]), dest)
        os.rmdir(tmp)
    else:
        os.rename(tmp, dest)
    with open(os.path.join(dest, UNPACKED_MARK), "w", encoding="utf-8") as f:
        f.write(name)
    _relink(path, dest)
    _fill_tracks(os.path.dirname(path))
    if delete:
        _to_recycle_bin(_volumes(path))
    return "unpacked", dest


def _unpack_all(root, known, job, delete):
    for path in find_archives(root, known):
        if job["cancel"]:
            return
        job["current"] = "Unpacking " + os.path.basename(path)
        try:
            status, _ = unpack_archive(path, delete)
        except Exception as e:
            job["errors"] = (job["errors"] + [f"{os.path.basename(path)}: {e}"])[-20:]
            continue
        if status == "unpacked":
            job["unpacked"] += 1
        elif status == "password":
            job["password"] += 1
            job["password_files"] = (job["password_files"] + [os.path.relpath(path, root)])[-50:]
        if delete and status in ("unpacked", "done before") and not os.path.exists(path):
            job["deleted"] += 1


def _import_kept_archives(root, known, job, primary):
    """Import every archive that isn't in the library yet, leaving each where it is."""
    for path in find_archives(root, known):
        if job["cancel"]:
            return
        if os.path.normcase(os.path.abspath(path)) in known:
            continue
        job["phase"] = "scanning archives"
        job["current"] = os.path.basename(path)
        rel = os.path.relpath(path, root)
        try:
            if archives.needs_password(path):
                job["password"] += 1
                job["password_files"] = (job["password_files"] + [rel])[-50:]
                continue
            rec, n_audio = build_archive_record(path, root, primary)
            why = db.ignored_reasons(rec)
            if why:
                job["ignored"] = job.get("ignored", 0) + 1
                continue
            cd_id = db.insert_cd(rec)
            series_fill.fill(cd_id, [root])
            known.add(os.path.normcase(os.path.abspath(path)))
            job["found"] += 1
            job["kept"] += 1
            job["added"] += 1
            job["titles"] = (job["titles"] + [rec["title"]])[-8:]
        except Exception as e:
            job["errors"] = (job["errors"] + [f"{os.path.basename(path)}: {e}"])[-20:]


# ---------------------------------------------------------------- renamed / moved folders

def missing_folder_cds():
    """Folder imports whose folder isn't on disk any more (renamed or moved): a rescan moves them to it."""
    rows = db.db().execute("SELECT id, title, audio_dir, local_path, source_id, tracks FROM cds "
                           "WHERE source = 'folder' AND audio_dir IS NOT NULL").fetchall()
    return [dict(r) for r in rows if not os.path.exists(r["audio_dir"])]


def _track_keys(titles):
    return [db.norm(t) for t in titles]


def _same_work(cd, path, rec):
    """Is the folder at `path` the CD's folder under a new name or in a new place?"""
    old, new = os.path.basename(os.path.normpath(cd["audio_dir"])), os.path.basename(os.path.normpath(path))
    code_old, code_new = find_code(old), find_code(new)
    if code_old and code_new:
        return code_old == code_new
    try:
        tracks = [t.get("title") or "" for t in json.loads(cd.get("tracks") or "[]")]
    except ValueError:
        tracks = []
    if len(tracks) >= 2 and _track_keys(tracks) == _track_keys(t["title"] for t in rec.get("tracks") or []):
        return True
    # renamed in place: the old name is the start of the new one, or the other way round ("～Divine Lie～" →
    # "～Divine Lie～シオン＋O＋S"), but "Vol.1" never becomes "Vol.10"
    if os.path.normcase(os.path.dirname(os.path.normpath(cd["audio_dir"]))) != os.path.normcase(os.path.dirname(path)):
        return False
    a, b = sorted((db.norm(clean_title(old, code_old)), db.norm(clean_title(new, code_new))), key=len)
    return len(a) >= 6 and b.startswith(a) and not (a[-1:].isdigit() and b[len(a):len(a) + 1].isdigit())


def _move_transcripts(old_dir, new_dir):
    """Transcripts in data/transcripts are kept under a key of the audio folder: they follow it."""
    src = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(old_dir))
    dst = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(new_dir))
    if not os.path.isdir(src) or os.path.normcase(src) == os.path.normcase(dst):
        return
    for dp, _, fns in os.walk(src):
        for fn in fns:
            target = os.path.join(dst, os.path.relpath(os.path.join(dp, fn), src))
            if not os.path.exists(target):
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.move(os.path.join(dp, fn), target)
    shutil.rmtree(src, ignore_errors=True)


def relink_moved(path, rec, missing):
    """If a CD in `missing` is this folder's work, point it at the folder (keeping everything else) and return
    its id; it leaves `missing`."""
    found = [cd for cd in missing if _same_work(cd, path, rec)]
    if len(found) != 1:
        return None         # none, or not sure which
    cd = found[0]
    old = cd["audio_dir"]
    data = {"audio_dir": rec["audio_dir"], "source_id": rec["source_id"]}
    if cd.get("local_path") and os.path.normcase(cd["local_path"]) == os.path.normcase(old):
        data["local_path"] = rec["audio_dir"]
    if db.db().execute("SELECT 1 FROM cds WHERE source = 'folder' AND source_id = ? AND id != ?",
                       (rec["source_id"], cd["id"])).fetchone():
        del data["source_id"]
    db.update_cd(cd["id"], data)
    db.unignore_merged(rec)
    _move_transcripts(old, rec["audio_dir"])
    missing.remove(cd)
    return cd["id"]


# ---------------------------------------------------------------- job

def known_dirs():
    return {os.path.normcase(r[0]) for r in db.db().execute(
        "SELECT audio_dir FROM cds WHERE audio_dir IS NOT NULL")}


def active_job():
    return jobs.active("collection")


def start_scan():
    roots = get_settings()["directories"]
    if not roots:
        raise ValueError("Choose a Main Collection folder first.")
    missing = [r for r in roots if not os.path.isdir(r)]
    if len(missing) == len(roots):
        raise ValueError(f"Can't find {missing[0]} — is the drive connected?")
    opts = get_settings()
    archive_mode = opts.get("archive_mode", "keep")
    unpack, delete = archive_mode == "unzip", archive_mode == "unzip"
    with jobs.lock:
        if active_job():
            return active_job()
        job = jobs.new("collection", roots=roots, found=0, added=0, skipped_known=0, no_audio=0, errors=[],
                       current=None, unpack=unpack, unpacked=0, password=0, password_files=[], deleted=0,
                       kept=0, archive_mode=archive_mode, phase="scanning", titles=[], cancel=False)

    def run():
        try:
            known = known_dirs()
            missing = missing_folder_cds()
            for i, root in enumerate(roots):
                if job["cancel"]:
                    break
                if root in missing:
                    job["errors"] = (job["errors"] + [f"{root}: folder not found (drive disconnected?)"])[-20:]
                    continue
                if unpack:
                    job["phase"] = "unpacking"
                    _unpack_all(root, known, job, delete)
                else:
                    _import_kept_archives(root, known, job, primary=(i == 0))
                job["phase"] = "scanning"
                for path, entries in walk_works(root, known, lambda: job["cancel"]):
                    # A folder that only holds archives (and maybe artwork) is already represented by
                    # those archives themselves in keep mode; don't add an empty folder-only CD too.
                    if not unpack and not folderparts.has_audio(path) and any(
                            e.is_file(follow_symlinks=False) and os.path.splitext(e.name)[1].lower() in UNPACK_EXTS
                            for e in entries):
                        continue
                    job["found"] += 1
                    job["current"] = os.path.basename(path)
                    try:
                        rec, n_audio = build_record(path, entries, root, primary=(i == 0))
                        why = db.ignored_reasons(rec)
                        if "deleted" not in why and relink_moved(path, rec, missing):
                            known.add(os.path.normcase(rec["audio_dir"]))       # a renamed or moved folder
                            job["moved"] = job.get("moved", 0) + 1
                            continue
                        if why:                         # you deleted this folder's CD before, or merged it away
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

    jobs.launch(job, run)
    return job


def fetch_metadata_status():
    """How many folder imports carry a DLsite code, i.e. can be matched to their store page."""
    rows = db.db().execute("SELECT catalog_no FROM cds WHERE source = 'folder'").fetchall()
    # a DLsite code, not just any catalogue no. (title matches fill in other shops' numbers too)
    with_code = sum(1 for (cat,) in rows if CODE_RE.fullmatch(db.norm_catalog(cat)))
    total = len(rows)
    return {"folder_imports": total, "with_code": with_code, "without_code": total - with_code}
