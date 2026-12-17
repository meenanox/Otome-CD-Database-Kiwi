"""Zip and Export: pack a CD's folder into a .zip (optionally password-protected) beside it or anywhere else.

The source folder (or archive) is only read, never changed, moved or deleted. When the CD is linked to an
archive (.rar / .7z ...), its unpacked copy in data/archives is what gets zipped; the archive stays as it is.

The zip holds the folder's contents (no extra top folder). It's written as "<name>.zip.tmp", checked, and
only then renamed to "<name>.zip"; a name that's taken gets " (2)", " (3)" ... so nothing is overwritten.

With a password the zip is made with 7-Zip: AES-256 (strong; opens in 7-Zip, WinRAR, Bandizip, macOS
Archive Utility doesn't) or ZipCrypto (weak, but opens in Windows Explorer). Without a password Python's
zipfile is enough. The password (plain ASCII; 7-Zip refuses others for .zip) is passed to 7-Zip and never stored or logged.

With "split" on, a zip bigger than 1.5 GB is written as raw byte parts named "<name>.zip.001", ".002" ...,
each at most 1.5 GB, for uploading to hosts with a size limit. The full zip is not kept: all parts are needed
to extract it (7-Zip opens ".001" and reads the rest, or join them first). A zip at or under 1.5 GB stays one file.

Names: catalogue number, title + date, "[tag] title", or a custom name; characters Windows doesn't allow
in file names become their full-width forms (／ ： ？ ...).
"""
import os
import re
import subprocess
import threading
import time
import uuid
import zipfile

from core import db
from scanning import archives

SCHEMES = ("catalog", "title_date", "tag", "custom")
ENCRYPTIONS = {"aes256": "AES256", "zipcrypto": "ZipCrypto"}
SPLIT_BYTES = 1_500_000_000          # 1.5 GB: bigger zips can be split into parts this size for upload
_BAD = str.maketrans({'<': '＜', '>': '＞', ':': '：', '"': '＂', '/': '／', '\\': '＼', '|': '｜', '?': '？', '*': '＊'})
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}
MAX_NAME = 150
SKIP = {archives.DONE}          # the "unpacked" marker in data/archives copies

_jobs = {}


class ZipExportError(Exception):
    pass


# ---------------------------------------------------------------- naming

def clean_name(name):
    """A file name Windows accepts, made from name (without .zip)."""
    s = re.sub(r"[\x00-\x1f]", "", (name or "").translate(_BAD))
    s = re.sub(r"\s+", " ", s).strip()
    if s.lower().endswith(".zip"):
        s = s[:-4]
    s = s[:MAX_NAME].rstrip(" .")
    if s.split(".")[0].upper() in _RESERVED:
        s = "_" + s
    return s


def base_name(cd, scheme, tag=None, custom=None):
    title = (cd.get("title") or cd.get("title_jp") or "").strip()
    if scheme == "catalog":
        raw = (cd.get("catalog_no") or "").strip()
        if not raw:
            raise ZipExportError("This CD has no catalogue number — pick another name.")
    elif scheme == "title_date":
        if not title:
            raise ZipExportError("This CD has no title — pick another name.")
        date = (cd.get("release_date") or "").strip()
        raw = f"{title} ({date})" if date else title
    elif scheme == "tag":
        tag = (tag or "").strip()
        if not tag:
            raise ZipExportError("Type the tag to put in the name.")
        raw = f"[{tag}] {title}".strip()
    elif scheme == "custom":
        raw = (custom or "").strip()
        if not raw:
            raise ZipExportError("Type a name for the zip.")
    else:
        raise ZipExportError("Choose how to name the zip.")
    name = clean_name(raw)
    if not name:
        raise ZipExportError("That name has no usable characters.")
    return name


def free_path(out_dir, name):
    """out_dir/name.zip, or name (2).zip ... when that's taken (a split part .001 also counts as taken)."""
    path, n = os.path.join(out_dir, name + ".zip"), 2
    while os.path.exists(path) or os.path.exists(path + ".tmp") or _part_files(path):
        path, n = os.path.join(out_dir, f"{name} ({n}).zip"), n + 1
    return path


def _part_files(path):
    """Existing split parts "<path>.001", "<path>.002" ... beside it."""
    d, base = os.path.split(path)
    pat = re.compile(re.escape(base) + r"\.\d{3,}$")
    try:
        return [e.name for e in os.scandir(d or ".") if pat.match(e.name)]
    except OSError:
        return []


def split_zip(src, zip_path, limit=None):
    """Raw byte-split src into zip_path.001, .002 ... each at most limit bytes. Written as .tmp and only
    renamed when every part is written and the sizes add up to src; returns [{"path","name","size"}]."""
    limit = limit or SPLIT_BYTES
    total = os.path.getsize(src)
    parts, temps, renamed = [], [], []
    n, left = 0, total
    try:
        with open(src, "rb") as f:
            while left > 0 or not parts:
                n += 1
                p = f"{zip_path}.{n:03d}"
                tmp = p + ".tmp"
                temps.append(tmp)
                take, got = min(limit, left), 0
                with open(tmp, "wb") as g:
                    while got < take:
                        chunk = f.read(min(4 * 1024 * 1024, take - got))
                        if not chunk:
                            raise ZipExportError("The zip changed while it was being split.")
                        g.write(chunk)
                        got += len(chunk)
                parts.append({"path": p, "name": os.path.basename(p), "size": got})
                left -= got
        if left or sum(p["size"] for p in parts) != total or any(p["size"] > limit for p in parts):
            raise ZipExportError("The split parts don't add up to the zip.")
        for p, tmp in zip(parts, temps):
            os.replace(tmp, p["path"])
            renamed.append(p["path"])
        return parts
    except OSError as e:
        for p in renamed:
            try:
                os.remove(p)
            except OSError:
                pass
        raise ZipExportError(f"Couldn't split the zip: {e}")
    finally:
        for tmp in temps:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass


# ---------------------------------------------------------------- source

def source_folder(source, unpack=False):
    """The folder whose contents go into the zip: source itself, or the unpacked copy of an archive."""
    if not source:
        raise ZipExportError("Choose the folder to zip.")
    source = os.path.normpath(source)
    if archives.is_archive(source):
        try:
            return archives.folder(source, unpack=unpack)
        except archives.ArchiveError as e:
            raise ZipExportError(str(e))
    if not os.path.isdir(source):
        raise ZipExportError("That folder isn't there (is the drive connected?).")
    return source


def default_out_dir(source):
    """Beside the folder (or the archive) being zipped."""
    return os.path.dirname(os.path.normpath(source)) if source else ""


def list_files(folder, subs=None):
    """[(full path, path inside the zip, size)] for every file under folder, sorted.
    subs: None = everything; "jp", "en" or "jp_en" = just those subtitle files (.srt .vtt .lrc .ass .ssa), the
    ones beside the audio plus the transcripts the app keeps in data/transcripts when a folder wasn't writable."""
    if subs:
        return _subtitle_files(folder, subs)
    out = []
    for dirpath, dirs, files in os.walk(folder):
        dirs.sort()
        for f in sorted(files):
            if f in SKIP and dirpath == folder:
                continue
            full = os.path.join(dirpath, f)
            out.append((full, os.path.relpath(full, folder).replace("\\", "/"), os.path.getsize(full)))
    return out


SUBS_CHOICES = {"jp": {"JP"}, "en": {"EN"}, "jp_en": {"JP", "EN"}}


def _sub_code(name):
    """JP for 01.srt / 01.wav.srt, EN for 01.en.srt, ZH ... for other languages."""
    from audio import transcribe
    base = os.path.splitext(name)[0].lower()
    while os.path.splitext(base)[1] in transcribe.AUDIO_EXTS:
        base = os.path.splitext(base)[0]
    label = os.path.splitext(base)[1][1:]
    key = label.split("-")[0].split("_")[0]
    return transcribe.LANG_CODES.get(key, "JP")


def _subtitle_files(folder, subs):
    from audio import transcribe
    want = SUBS_CHOICES[subs]
    out, seen = [], set()
    roots = [folder, os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(folder))]
    for root in roots:
        for dirpath, dirs, files in os.walk(root):
            dirs.sort()
            for f in sorted(files):
                if os.path.splitext(f)[1].lower() not in transcribe.SUB_EXTS or _sub_code(f) not in want:
                    continue
                full = os.path.join(dirpath, f)
                arc = os.path.relpath(full, root).replace("\\", "/")
                if arc not in seen:         # a transcript beside the audio wins over a stored one
                    seen.add(arc)
                    out.append((full, arc, os.path.getsize(full)))
    return sorted(out, key=lambda x: x[1])


def _stage(files):
    """Copy the (small) subtitle files into a temp folder laid out as they'll be in the zip, so the same
    zipping code (and 7-Zip with a password) works on one folder."""
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="otome-subs-")
    for full, arc, _ in files:
        dest = os.path.join(tmp, *arc.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(full, dest)
    return tmp


def _check_subs(subs):
    if subs and subs not in SUBS_CHOICES:
        raise ZipExportError("Choose which subtitles to include.")


def _inside(path, folder):
    p, f = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder))
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def seven_zip():
    t = archives.find_tool()
    return t[1] if t and t[0] == "7z" else None


def plan(cd_id, source, scheme, tag=None, custom=None, out_dir=None, password=None, subs=None, split=False):
    check_password(password)
    subs = subs or None
    _check_subs(subs)
    cd = db.get_cd(int(cd_id or 0))
    if not cd:
        raise ZipExportError("No such CD.")
    name = base_name(cd, scheme, tag, custom)
    if subs:
        name += " (subtitles " + subs.replace("_", "+").upper() + ")"
    out_dir = os.path.normpath(out_dir) if out_dir else default_out_dir(source)
    if not out_dir or not os.path.isdir(out_dir):
        raise ZipExportError("The folder to save the zip in isn't there.")
    unpacked = archives.is_archive(source) and os.path.isfile(os.path.join(archives.effective(source), archives.DONE))
    try:
        folder = source_folder(source)
    except ZipExportError:
        if archives.is_archive(source) and not unpacked:     # unpacked when the export starts
            folder = None
        else:
            raise
    if folder and _inside(out_dir, folder):
        raise ZipExportError("Save the zip outside the folder being zipped.")
    files = list_files(folder, subs) if folder else []
    if folder and not files:
        raise ZipExportError("No subtitles of that kind found for this CD yet." if subs else "That folder is empty.")
    path = free_path(out_dir, name)
    return {"cd_id": cd["id"], "source": os.path.normpath(source), "folder": folder, "is_archive": archives.is_archive(source),
            "name": os.path.basename(path), "path": path, "out_dir": out_dir, "renamed": os.path.basename(path) != name + ".zip",
            "files": len(files), "bytes": sum(f[2] for f in files), "sample": [f[1] for f in files[:12]],
            "subs": subs, "split": bool(split), "split_bytes": SPLIT_BYTES,
            "seven_zip": bool(seven_zip()), "needs_7zip": bool(password) and not seven_zip()}


# ---------------------------------------------------------------- writing

def _zip_stdlib(job, folder, files, tmp):
    done = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=6) as z:
        for full, arc, size in files:
            if job["cancel"]:
                return
            job["current"] = arc
            z.write(full, arc)
            done += size
            job["pct"] = int(done * 100 / max(1, job["bytes"]))


def _zip_7z(job, exe, folder, tmp, password, encryption):
    cmd = [exe, "a", "-tzip", "-mcu=on", "-mx=5", "-y", "-bsp1", "-bso0", "-bse2", "-x!" + archives.DONE]
    if password:
        cmd += ["-p" + password, "-mem=" + ENCRYPTIONS[encryption]]
    cmd += [tmp, "*"]
    _run_7z(job, cmd, folder)


def _run_7z(job, cmd, cwd):
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    job["_proc"] = proc
    err = []
    t = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
    t.start()
    buf = b""
    while True:
        chunk = proc.stdout.read(256)
        if not chunk:
            break
        buf = (buf + chunk)[-512:]
        hits = re.findall(rb"(\d{1,3})%", buf)
        if hits:
            job["pct"] = min(99, int(hits[-1]))
        if job["cancel"] and proc.poll() is None:
            proc.kill()
    proc.wait()
    t.join(5)
    job.pop("_proc", None)
    if job["cancel"]:
        return
    if proc.returncode:
        msg = (err[0] if err else b"").decode("utf-8", "replace").strip()
        raise ZipExportError(f"7-Zip couldn't make the zip: {msg[-300:] or 'exit code ' + str(proc.returncode)}")


def verify(path, files, password=None, exe=None):
    """The zip lists every file with its size, and (with 7-Zip) every file decrypts and passes its CRC."""
    with zipfile.ZipFile(path) as z:
        got = {i.filename: i.file_size for i in z.infolist() if not i.is_dir()}
        if not password:
            bad = z.testzip()
            if bad:
                raise ZipExportError(f"The zip didn't check out ({bad} is damaged).")
    want = {arc: size for _, arc, size in files}
    if got != want:
        missing = sorted(set(want) - set(got))
        raise ZipExportError(f"The zip doesn't match the folder ({len(got)} of {len(want)} files"
                             + (f"; missing {missing[0]}" if missing else "") + ").")
    if password and exe:
        r = subprocess.run([exe, "t", "-y", "-bso0", "-bsp0", "-p" + password, path], capture_output=True,
                           stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode:
            raise ZipExportError("The zip didn't pass 7-Zip's test with that password.")


def check_password(password):
    """Zip passwords have no agreed text encoding, so 7-Zip only takes plain ASCII ones (letters, digits,
    spaces and symbols on a US keyboard); anything else would also fail to open in other programs."""
    if password and not all(32 <= ord(c) < 127 for c in password):
        raise ZipExportError("Zip passwords can only use English letters, digits, spaces and keyboard symbols "
                             "(no Japanese or accented characters).")


def active_job():
    return next((j for j in _jobs.values() if j["state"] == "running"), None)


def get_job(job_id):
    j = _jobs.get(job_id)
    return {k: v for k, v in j.items() if not k.startswith("_")} if j else None


def cancel():
    j = active_job()
    if j:
        j["cancel"] = True
        p = j.get("_proc")
        if p and p.poll() is None:
            p.kill()
    return {"ok": True}


def start(cd_id, source, scheme, tag=None, custom=None, out_dir=None, password=None, encryption="aes256",
          subs=None, split=False):
    if active_job():
        raise ZipExportError("A zip is already being made — wait for it or stop it first.")
    password = password or None
    if encryption not in ENCRYPTIONS:
        raise ZipExportError("Choose the encryption.")
    check_password(password)
    exe = seven_zip()
    if password and not exe:
        raise ZipExportError("A password needs 7-Zip on this PC (Maintenance → Tools & catalogs).")
    subs = subs or None
    pl = plan(cd_id, source, scheme, tag, custom, out_dir, password, subs, split)
    job = {"id": uuid.uuid4().hex[:12], "kind": "zip_export", "state": "running", "cd_id": pl["cd_id"],
           "source": pl["source"], "path": pl["path"], "name": pl["name"], "files": pl["files"], "bytes": pl["bytes"],
           "password": bool(password), "encryption": encryption if password else None, "pct": 0, "current": "",
           "phase": "unpacking" if pl["is_archive"] and not pl["folder"] else "zipping", "cancel": False,
           "split": bool(split), "parts": [],
           "started": time.time()}
    _jobs[job["id"]] = job

    def run():
        tmp = job["path"] + ".tmp"
        staged = None
        try:
            folder = source_folder(pl["source"], unpack=True)
            if _inside(pl["out_dir"], folder):
                raise ZipExportError("Save the zip outside the folder being zipped.")
            files = list_files(folder, subs)
            if not files:
                raise ZipExportError("No subtitles of that kind found for this CD yet." if subs else "That folder is empty.")
            if subs:
                staged = folder = _stage(files)
                files = list_files(staged)
            job.update(files=len(files), bytes=sum(f[2] for f in files), phase="zipping")
            if exe:
                _zip_7z(job, exe, folder, tmp, password, encryption)
            else:
                _zip_stdlib(job, folder, files, tmp)
            if not job["cancel"]:
                job["phase"], job["current"] = "checking", ""
                verify(tmp, files, password, exe)
                total = os.path.getsize(tmp)
                if job["split"] and total > SPLIT_BYTES:
                    job["phase"] = "splitting"
                    parts = split_zip(tmp, job["path"], SPLIT_BYTES)
                    try:
                        os.remove(tmp)
                    except OSError:
                        for p in parts:
                            try:
                                os.remove(p["path"])
                            except OSError:
                                pass
                        raise
                    job["parts"] = parts
                    job["path"] = parts[0]["path"]
                    job["zip_path"] = job["path"][:-4]
                else:
                    os.replace(tmp, job["path"])
                    job["parts"] = [{"path": job["path"], "name": job["name"], "size": total}]
                job["size"] = total
                job["pct"] = 100
            job["state"] = "cancelled" if job["cancel"] else "done"
        except Exception as e:      # shown in the dialog
            job["state"], job["error"] = "error", str(e)
        finally:
            if staged:
                import shutil
                shutil.rmtree(staged, ignore_errors=True)
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)      # only ever our own half-written zip
                except OSError:
                    pass
            job["current"] = ""
            job["finished"] = time.time()

    threading.Thread(target=run, daemon=True).start()
    return get_job(job["id"])


# ---------------------------------------------------------------- several CDs → one zip
# Library > select CDs > 🗜 Zip selected: every CD's folder goes into one zip, each in its own top folder
# (named after the folder itself, title + date, or catalogue number + title). Sources are only read, as above.
# CDs with no folder linked (or the same folder as another selected CD) are left out and listed.

INNER = ("folder", "title_date", "catalog")


def cd_source(cd):
    """The CD's folder or archive (audio folder first, then the local path), or None."""
    for p in (cd.get("audio_dir"), cd.get("local_path")):
        if p and (os.path.isdir(p) or archives.is_archive(p)):
            return os.path.normpath(p)
    return None


def inner_name(cd, source, inner):
    title = (cd.get("title") or cd.get("title_jp") or "").strip()
    cat = (cd.get("catalog_no") or "").strip()
    raw = ""
    if inner == "catalog" and cat:
        raw = f"{cat} {title}".strip()
    elif inner in ("title_date", "catalog") and title:
        date = (cd.get("release_date") or "").strip()
        raw = f"{title} ({date})" if date else title
    if not clean_name(raw):
        base = os.path.basename(source)
        raw = os.path.splitext(base)[0] if archives.is_archive(source) else base
    return clean_name(raw) or f"CD {cd['id']}"


def _label(cd):
    return (cd.get("title") or cd.get("title_jp") or cd.get("catalog_no") or f"CD {cd['id']}").strip()


NAME_SCHEMES = ("custom", "series", "catalogs")


def _series_of(cd):
    return (cd.get("series") or cd.get("series_jp") or "").strip()


def common_series(cds):
    """The series every CD belongs to, or "" when they differ (or one has none)."""
    names = {_series_of(c) for c in cds}
    return names.pop() if len(names) == 1 else ""


def catalog_list(cds):
    """Every CD's catalogue number, once each, in the order given."""
    return list(dict.fromkeys((c.get("catalog_no") or "").strip() for c in cds if (c.get("catalog_no") or "").strip()))


def many_name(cds, scheme, name, tag):
    if scheme == "series":
        raw = common_series(cds)
        if not raw:
            raise ZipExportError("These CDs aren't all in the same series — pick another name.")
    elif scheme == "catalogs":
        raw = ", ".join(catalog_list(cds))
        if not raw:
            raise ZipExportError("None of these CDs has a catalogue number — pick another name.")
    elif scheme == "custom":
        raw = (name or "").strip()
        if not raw:
            raise ZipExportError("Type a name for the zip.")
    else:
        raise ZipExportError("Choose how to name the zip.")
    tag = (tag or "").strip()
    out = clean_name(f"[{tag}] {raw}" if tag else raw)
    if not out:
        raise ZipExportError("That name has no usable characters.")
    return out


def plan_many(cd_ids, name, inner="folder", out_dir=None, password=None, subs=None, name_scheme="custom", tag=None,
              split=False):
    check_password(password)
    subs = subs or None
    _check_subs(subs)
    if inner not in INNER:
        raise ZipExportError("Choose how to name the folders inside the zip.")
    items, skipped, seen_src, used, cds = [], [], {}, set(), []
    for cid in dict.fromkeys(int(i) for i in (cd_ids or []) if str(i).strip().isdigit()):
        cd = db.get_cd(cid)
        if not cd:
            continue
        src = cd_source(cd)
        if not src:
            skipped.append({"cd_id": cid, "title": _label(cd), "why": "no folder linked (or its drive isn't connected)"})
            continue
        key = os.path.normcase(src)
        if key in seen_src:
            skipped.append({"cd_id": cid, "title": _label(cd), "why": f"same folder as {seen_src[key]}"})
            continue
        try:
            folder = source_folder(src)
        except ZipExportError as e:
            if not archives.is_archive(src):
                skipped.append({"cd_id": cid, "title": _label(cd), "why": str(e)})
                continue
            folder = None                 # unpacked when the zip is made
        files = list_files(folder, subs) if folder else []
        if folder and not files:
            skipped.append({"cd_id": cid, "title": _label(cd),
                            "why": "no subtitles of that kind yet" if subs else "its folder is empty"})
            continue
        seen_src[key] = _label(cd)
        cds.append(cd)
        sub, n = inner_name(cd, src, inner), 2
        base = sub
        while sub.casefold() in used:
            sub, n = f"{base} ({n})", n + 1
        used.add(sub.casefold())
        items.append({"cd_id": cid, "title": _label(cd), "inner": sub, "source": src, "folder": folder,
                      "is_archive": archives.is_archive(src), "files": len(files), "bytes": sum(f[2] for f in files)})
    if not items:
        raise ZipExportError("None of the selected CDs has a folder to zip (link one on the CD first).")
    zname = many_name(cds, name_scheme, name, tag)
    if subs:
        zname += " (subtitles " + subs.replace("_", "+").upper() + ")"
    if not out_dir:             # the folder all the CDs' folders share, else beside the first one
        try:
            out_dir = os.path.commonpath([default_out_dir(i["source"]) for i in items])
        except ValueError:      # different drives
            out_dir = default_out_dir(items[0]["source"])
    out_dir = os.path.normpath(out_dir)
    if not out_dir or not os.path.isdir(out_dir):
        raise ZipExportError("The folder to save the zip in isn't there.")
    for it in items:
        if it["folder"] and _inside(out_dir, it["folder"]):
            raise ZipExportError(f"Save the zip outside the folders being zipped (it's inside {it['title']}).")
    path = free_path(out_dir, zname)
    return {"name": os.path.basename(path), "path": path, "out_dir": out_dir, "renamed": os.path.basename(path) != zname + ".zip",
            "items": items, "skipped": skipped, "files": sum(i["files"] for i in items),
            "bytes": sum(i["bytes"] for i in items), "pending": sum(1 for i in items if not i["folder"]),
            "subs": subs, "split": bool(split), "split_bytes": SPLIT_BYTES,
            "seven_zip": bool(seven_zip()), "needs_7zip": bool(password) and not seven_zip()}


def _link_dir(link, target):
    """A directory junction (no admin rights needed) so 7-Zip sees target under another name."""
    try:
        import _winapi
        _winapi.CreateJunction(target, link)
    except ImportError:
        os.symlink(target, link, target_is_directory=True)
    except OSError as e:
        raise ZipExportError(f"Couldn't prepare {os.path.basename(link)} for 7-Zip ({e.strerror or e}). "
                             "Zips with a password need every folder on a local drive.")


def _zip_7z_many(job, exe, items, tmp, password, encryption):
    """7-Zip names entries by their path on disk, so each CD's folder is linked into a scratch folder under its
    name in the zip and 7-Zip is run there. Only the links are removed afterwards (os.rmdir never follows one)."""
    import tempfile
    stage = tempfile.mkdtemp(prefix="otome-zip-")
    links = []
    try:
        for it in items:
            link = os.path.join(stage, it["inner"])
            _link_dir(link, it["folder"])
            links.append(link)
        cmd = [exe, "a", "-tzip", "-mcu=on", "-mx=5", "-y", "-bsp1", "-bso0", "-bse2"]
        cmd += ["-x!" + it["inner"] + os.sep + archives.DONE for it in items]
        if password:
            cmd += ["-p" + password, "-mem=" + ENCRYPTIONS[encryption]]
        cmd += [tmp] + [it["inner"] for it in items]
        _run_7z(job, cmd, stage)
    finally:
        for link in links:
            try:
                os.rmdir(link)        # removes the junction itself, never what it points at
            except OSError:
                pass
        try:
            os.rmdir(stage)
        except OSError:
            pass


def start_many(cd_ids, name, inner="folder", out_dir=None, password=None, encryption="aes256", subs=None,
               name_scheme="custom", tag=None, split=False):
    if active_job():
        raise ZipExportError("A zip is already being made — wait for it or stop it first.")
    password = password or None
    if encryption not in ENCRYPTIONS:
        raise ZipExportError("Choose the encryption.")
    check_password(password)
    exe = seven_zip()
    if password and not exe:
        raise ZipExportError("A password needs 7-Zip on this PC (Maintenance → Tools & catalogs).")
    subs = subs or None
    pl = plan_many(cd_ids, name, inner, out_dir, password, subs, name_scheme, tag, split)
    items = pl["items"]
    job = {"id": uuid.uuid4().hex[:12], "kind": "zip_export", "state": "running", "cds": len(items),
           "skipped": pl["skipped"], "path": pl["path"], "name": pl["name"], "files": pl["files"], "bytes": pl["bytes"],
           "password": bool(password), "encryption": encryption if password else None, "pct": 0, "current": "",
           "phase": "unpacking" if pl["pending"] else "zipping", "cancel": False, "split": bool(split),
           "parts": [], "started": time.time()}
    _jobs[job["id"]] = job

    def run():
        tmp = job["path"] + ".tmp"
        staged, packed = [], []
        try:
            files = []
            for it in items:
                if job["cancel"]:
                    break
                if not it["folder"]:
                    job.update(phase="unpacking", current=it["title"])
                it["folder"] = source_folder(it["source"], unpack=True)
                if _inside(pl["out_dir"], it["folder"]):
                    raise ZipExportError(f"Save the zip outside the folders being zipped (it's inside {it['title']}).")
                found = list_files(it["folder"], subs)
                if subs:
                    if not found:      # an archive that turned out to have none of that subtitle kind: nothing to add
                        job["skipped"].append({"cd_id": it["cd_id"], "title": it["title"],
                                               "why": "no subtitles of that kind yet"})
                        continue
                    # each CD's subtitles, copied to a scratch folder laid out as in the zip
                    it["folder"] = _stage(found)
                    staged.append(it["folder"])
                    found = list_files(it["folder"])
                files += [(full, it["inner"] + "/" + arc, size) for full, arc, size in found]
                packed.append(it)
            job["cds"] = len(packed)
            if not job["cancel"]:
                if not files:
                    raise ZipExportError("The folders are empty.")
                job.update(files=len(files), bytes=sum(f[2] for f in files), phase="zipping", current="")
                if exe:
                    _zip_7z_many(job, exe, packed, tmp, password, encryption)
                else:
                    _zip_stdlib(job, None, files, tmp)
            if not job["cancel"]:
                job["phase"], job["current"] = "checking", ""
                verify(tmp, files, password, exe)
                total = os.path.getsize(tmp)
                if job["split"] and total > SPLIT_BYTES:
                    job["phase"] = "splitting"
                    parts = split_zip(tmp, job["path"], SPLIT_BYTES)
                    try:
                        os.remove(tmp)
                    except OSError:
                        for p in parts:
                            try:
                                os.remove(p["path"])
                            except OSError:
                                pass
                        raise
                    job["parts"] = parts
                    job["path"] = parts[0]["path"]
                    job["zip_path"] = job["path"][:-4]
                else:
                    os.replace(tmp, job["path"])
                    job["parts"] = [{"path": job["path"], "name": job["name"], "size": total}]
                job["size"] = total
                job["pct"] = 100
            job["state"] = "cancelled" if job["cancel"] else "done"
        except Exception as e:      # shown in the dialog
            job["state"], job["error"] = "error", str(e)
        finally:
            import shutil
            for d in staged:
                shutil.rmtree(d, ignore_errors=True)
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)      # only ever our own half-written zip
                except OSError:
                    pass
            job["current"] = ""
            job["finished"] = time.time()

    threading.Thread(target=run, daemon=True).start()
    return get_job(job["id"])
