"""Read a CD whose audio is a .zip / .7z / .rar archive.

There are two storage modes, chosen in Main Collection:

* "keep" (the default) leaves the archive in place. A small view folder holds its
  covers, subtitles and text, plus placeholder files for audio, so listings work
  without unpacking the CD. Only the track actually being played or transcribed
  is unpacked, into data/archive-temp/, and old temporary tracks are dropped.
* "unzip" is the older behaviour: the whole archive is unpacked once into
  data/archives/<key>/ and that folder is used everywhere. Main Collection's
  unzip mode additionally unpacks next to the archive and deletes the original.

The original archive is never modified. .zip needs nothing extra; the other
formats need 7-Zip (or WinRAR for .rar) — install one under Maintenance → Tools &
catalogs (or run src/bats/install/install-archive-tools.bat).
"""
import atexit
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import zipfile

from audio import optional_tools
from core import db

ARCHIVES_DIR = os.path.join(db.DATA_DIR, "archives")
ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".cbz", ".cb7", ".cbr", ".tar", ".gz", ".tgz"}
DONE = ".extracted"
VIEW_MARK = ".keep-view"            # the archive a view folder was made from, and its member list
VIEW_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".ico",
             ".srt", ".vtt", ".lrc", ".ass", ".ssa", ".txt", ".json", ".cue", ".nfo", ".md", ".csv", ".log"}
VIEW_FILE_LIMIT = 32 * 1024 * 1024   # don't copy a huge booklet just to show it in a listing
KEEP_SLOTS = 2                       # temporary tracks kept at once: the one playing, plus one being read

_materialized = collections.OrderedDict()   # (archive, relative path) -> temporary file
_temp_lock = threading.RLock()


def mode():
    """The library's archive storage mode: "keep" or "unzip". Old settings without archive_mode map
    unzip+delete to "unzip" and everything else to the safe no-deletion "keep" mode."""
    try:
        with open(os.path.join(db.DATA_DIR, "collection.json"), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    if s.get("archive_mode") in ("keep", "unzip"):
        return s["archive_mode"]
    return "unzip" if s.get("unpack_archives") and s.get("delete_archives") else "keep"


def is_kept(path):
    return (is_archive(path) and mode() == "keep") or is_keep_view(path)


def _views_dir():
    return os.path.join(db.DATA_DIR, "archive-views")


def _temp_dir():
    return os.path.join(db.DATA_DIR, "archive-temp")


def _unpack_dir(path):
    return os.path.join(ARCHIVES_DIR, _key(path))


def _view_dir(path):
    return os.path.join(_views_dir(), _key(path))


def is_keep_view(path):
    """Is this the app's lightweight view of a kept archive (not the archive's real folder)?"""
    p = os.path.normcase(os.path.abspath(path or ""))
    root = os.path.normcase(os.path.abspath(_views_dir()))
    return p.startswith(root.rstrip("\\/") + os.sep)


class ArchiveError(FileNotFoundError):     # callers already show FileNotFoundError messages
    pass


def is_archive(path):
    return bool(path) and os.path.isfile(path) and os.path.splitext(path)[1].lower() in ARCHIVE_EXTS


def _key(path):
    p = os.path.normcase(os.path.abspath(path))
    st = os.stat(path)
    h = hashlib.sha1(f"{p}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()[:12]
    return f"{os.path.splitext(os.path.basename(path))[0][:40].strip()}-{h}"


def find_tool():
    """(kind, exe) for 7-Zip or WinRAR, or None."""
    for name in ("7z", "7zz", "7za"):
        exe = shutil.which(name)
        if exe:
            return "7z", exe
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            for sub in ("7-Zip", os.path.join("Programs", "7-Zip")):
                exe = os.path.join(base, sub, "7z.exe")
                if os.path.isfile(exe):
                    return "7z", exe
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            for exe_name in ("UnRAR.exe", "WinRAR.exe"):
                exe = os.path.join(base, "WinRAR", exe_name)
                if os.path.isfile(exe):
                    return "rar", exe
    # also where Maintenance → Tools & catalogs installs them (winget package folders, tools\bin)
    for key, kind in (("7zip", "7z"), ("winrar", "rar")):
        exe = optional_tools.find(key)
        if exe:
            return kind, exe
    return None


def tool_status():
    t = find_tool()
    return {"zip": True, "tool": t[1] if t else None}


def _member_name(name):
    """A member path in archive form, or ArchiveError for a path that could escape the view."""
    name = str(name or "").replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or "\0" in name:
        raise ArchiveError(f"Unsafe path in archive: {name}")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        raise ArchiveError(f"Unsafe path in archive: {name}")
    return "/".join(parts)


def _members_zip(z):
    out = []
    for info in z.infolist():
        name = _zip_name(info)
        if info.is_dir() or name.replace("\\", "/").endswith("/"):
            continue
        out.append({"name": _member_name(name), "size": info.file_size, "_info": info,
                    "encrypted": bool(info.flag_bits & 0x1)})
    return out


def _members_tool(path):
    tool = find_tool()
    if not tool:
        raise ArchiveError("Reading .7z / .rar files needs 7-Zip (or WinRAR) on this PC. "
                           "Install one under Maintenance → Tools & catalogs, then try again.")
    kind, exe = tool
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if kind == "7z":
        cmd = [exe, "l", "-slt", "-sccUTF-8", "-p-", path]
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=flags)
        if r.returncode not in (0, 1):
            msg = (r.stderr or r.stdout).decode("utf-8", "replace").strip()
            raise ArchiveError("Couldn't read the archive: " + (msg.splitlines()[-1] if msg else f"exit code {r.returncode}"))
        out, cur, started = [], None, False
        for raw in r.stdout.decode("utf-8", "replace").splitlines():
            line = raw.rstrip("\r")
            if set(line.strip()) == {"-"} and line.strip():
                started, cur = True, {}
                continue
            if not started:
                continue
            if not line.strip():
                if cur is not None:
                    _add_tool_member(out, cur)
                cur, started = None, False
                continue
            if cur is None:
                cur = {}
            if " = " in line:
                key, val = line.split(" = ", 1)
                cur[key.strip()] = val.strip()
        if cur:
            _add_tool_member(out, cur)
        return out
    # WinRAR's UnRAR "lb" gives bare names, including Japanese names, without unpacking.
    r = subprocess.run([exe, "lb", "-p-", path], capture_output=True, stdin=subprocess.DEVNULL,
                       creationflags=flags)
    if r.returncode:
        msg = (r.stderr or r.stdout).decode("utf-8", "replace").strip()
        raise ArchiveError("Couldn't read the archive: " + (msg.splitlines()[-1] if msg else f"exit code {r.returncode}"))
    out = []
    for raw in r.stdout.decode("utf-8", "replace").splitlines():
        name = raw.strip()
        if name and not name.replace("\\", "/").endswith("/"):
            out.append({"name": _member_name(name), "size": None, "encrypted": False})
    return out


def _add_tool_member(out, cur):
    name = cur.get("Path") or ""
    if not name or name.replace("\\", "/").endswith("/"):
        return
    attrs = cur.get("Attributes") or ""
    if cur.get("Folder") == "+" or attrs.startswith("D"):
        return
    try:
        size = int(cur.get("Size") or 0)
    except ValueError:
        size = 0
    out.append({"name": _member_name(name), "size": size,
                "encrypted": cur.get("Encrypted") == "+" or "E" in attrs.split("_")[0]})


def members(path):
    """Every file in an archive, as {name, size, encrypted}; names always use '/'."""
    if os.path.splitext(path)[1].lower() in (".zip", ".cbz"):
        try:
            with zipfile.ZipFile(path) as z:
                return _members_zip(z)
        except zipfile.BadZipFile:
            raise ArchiveError("That isn't a valid zip file (or it's damaged).")
    return _members_tool(path)


def _member_bytes(path, name, target, exe_kind=None):
    """Extract one file from an archive to target. Raises ArchiveError."""
    ext = os.path.splitext(path)[1].lower()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if ext in (".zip", ".cbz") and zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as z:
                info = next((i for i in z.infolist() if _member_name(_zip_name(i)) == name), None)
                if info is None:
                    raise ArchiveError(f"That file isn't in the archive any more: {name}")
                part = target + ".part"
                with z.open(info, pwd=None) as src, open(part, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                os.replace(part, target)
            return
        except zipfile.BadZipFile:
            raise ArchiveError("That isn't a valid zip file (or it's damaged).")
        except RuntimeError as e:
            if "password" in str(e).lower():
                raise ArchiveError("This zip is password-protected — the password was missing or wrong.")
            raise ArchiveError(str(e))
    tool = find_tool()
    if not tool:
        raise ArchiveError("Reading .7z / .rar files needs 7-Zip (or WinRAR) on this PC. "
                           "Install one under Maintenance → Tools & catalogs, then try again.")
    kind, exe = tool
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if kind == "7z":
        cmd = [exe, "x", "-so", "-y", "-sccUTF-8", "-p-", path, name]
    else:
        cmd = [exe, "p", "-inul", "-p-", path, name]
    part = target + ".part"
    with open(part, "wb") as out:
        r = subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=flags)
    if r.returncode not in (0, 1):
        try:
            os.remove(part)
        except OSError:
            pass
        msg = (r.stderr or b"").decode("utf-8", "replace").strip()
        raise ArchiveError("Couldn't unpack that file from the archive: " + (msg.splitlines()[-1] if msg else f"exit code {r.returncode}"))
    os.replace(part, target)


def _view_token(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _at_view(p):
    """(source archive, relative path, view token) when p is inside a kept-archive view, else None."""
    p = os.path.abspath(p or "")
    root = os.path.abspath(_views_dir())
    try:
        inside = os.path.commonpath([os.path.normcase(p), os.path.normcase(root)]) == os.path.normcase(root)
    except ValueError:
        inside = False
    if not inside:
        return None
    rel = os.path.relpath(p, root)
    key = rel.split(os.sep)[0]
    base = os.path.join(root, key)
    token = _view_token(os.path.join(base, VIEW_MARK))
    if not token.get("source"):
        return None
    inner = os.path.relpath(p, base).replace(os.sep, "/")
    return token["source"], inner, token


def real(path):
    """A real file to read. Archive-view metadata is already real; an audio (or other omitted)
    member is unpacked on demand to data/archive-temp, never into the archive's folder."""
    hit = _at_view(path)
    if not hit:
        return path
    source, inner, token = hit
    if inner in set(token.get("extracted") or []):
        return path
    return materialize(source, inner)


def materialize(path, rel):
    """The file for one member of an archive, unpacking just that member when the archive is kept zipped.
    Used for the track being played/decoded; old temporary tracks are dropped (KEEP_SLOTS)."""
    if not is_archive(path):
        return os.path.join(path, rel)
    if mode() != "keep":
        return os.path.join(_unpack_dir(path), rel)
    inner = _member_name(str(rel or "").replace("\\", "/"))
    key = _key(path)
    target = _safe_join(os.path.join(_temp_dir(), key), inner)
    ck = (os.path.normcase(os.path.abspath(path)), inner)
    with _temp_lock:
        if ck in _materialized and os.path.isfile(_materialized[ck]):
            _materialized.move_to_end(ck)
            return _materialized[ck]
        while len(_materialized) >= KEEP_SLOTS:
            _, old = _materialized.popitem(last=False)
            try:
                os.remove(old)
            except OSError:
                pass
        os.makedirs(os.path.dirname(target), exist_ok=True)
        _member_bytes(path, inner, target)
        _materialized[ck] = target
    return target


def cleanup():
    """Drop temporary tracks and rebuildable views (called once at start-up and again at exit)."""
    with _temp_lock:
        _materialized.clear()
        for d in (_temp_dir(), _views_dir()):
            shutil.rmtree(d, ignore_errors=True)


def view(path):
    """A lightweight folder for a kept archive: covers/subtitles/text are extracted, audio is only
    placeholder files of the right size. Kept separate from data/archives, so Maintenance can
    still report old full unpacked copies."""
    dest = _view_dir(path)
    token_path = os.path.join(dest, VIEW_MARK)
    token = _view_token(token_path)
    state = 0
    if token.get("source") and os.path.isdir(dest):
        try:
            state = os.stat(path)
        except OSError:
            state = 0
        if token.get("state") == [state.st_size, int(state.st_mtime)]:
            return dest
    if needs_password(path):
        raise ArchiveError("This archive is password-protected — the password was missing or wrong.")
    items = members(path)
    if any(m.get("encrypted") for m in items):
        raise ArchiveError("This archive is password-protected — the password was missing or wrong.")
    state = os.stat(path)
    tmp = dest + f".tmp-{os.getpid()}-{threading.get_ident()}"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    extracted, names = [], []
    try:
        for m in items:
            name = _member_name(m["name"])
            target = _safe_join(tmp, name)
            names.append(name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            ext = os.path.splitext(name)[1].lower()
            size = int(m.get("size") or 0)
            if ext in VIEW_EXTS and size <= VIEW_FILE_LIMIT:
                _member_bytes(path, name, target)
                extracted.append(name)
            else:
                with open(target, "wb") as f:
                    f.truncate(size)
        with open(os.path.join(tmp, DONE), "w", encoding="utf-8") as f:
            f.write(os.path.abspath(path))
        with open(os.path.join(tmp, VIEW_MARK), "w", encoding="utf-8") as f:
            json.dump({"source": os.path.abspath(path), "state": [state.st_size, int(state.st_mtime)],
                       "names": names, "extracted": extracted}, f, ensure_ascii=False)
        if os.path.isdir(dest):
            shutil.rmtree(dest, ignore_errors=True)
        os.replace(tmp, dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest


def effective(path):
    """The folder to list/read a CD from: path itself, its lightweight kept-archive view,
    or its fully extracted copy in unzip mode."""
    if path and os.path.isfile(path) and is_archive(path):
        return view(path) if mode() == "keep" else _unpack_dir(path)
    return path


def folder(path, unpack=False):
    """The folder to scan/read for this CD. A kept archive gets its lightweight view; in unzip mode
    an archive that isn't unpacked yet raises ArchiveError unless unpack=True."""
    if not is_archive(path):
        return path
    if mode() == "keep":
        return view(path)
    dest = _unpack_dir(path)
    if os.path.isfile(os.path.join(dest, DONE)):
        return dest
    if unpack:
        return extract(path)
    raise ArchiveError("This CD's audio is in an archive that hasn't been unpacked yet — open the CD to unpack it.")


def _safe_join(root, name):
    full = os.path.abspath(os.path.join(root, name))
    if os.path.commonpath([full, root]) != root:
        raise ArchiveError(f"Unsafe path in archive: {name}")
    return full


def _zip_name(info):
    # zips from Japanese Windows store cp932 names without the UTF-8 flag
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp932")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def _extract_zip(path, dest, password):
    try:
        with zipfile.ZipFile(path) as z:
            pwd = password.encode("utf-8") if password else None
            for info in z.infolist():
                name = _zip_name(info).replace("\\", "/")
                target = _safe_join(dest, name)
                if info.is_dir() or name.endswith("/"):
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info, pwd=pwd) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
    except RuntimeError as e:
        raise ArchiveError("This zip is password-protected — the password was missing or wrong." if "password" in str(e).lower() else str(e))
    except zipfile.BadZipFile:
        raise ArchiveError("That isn't a valid zip file (or it's damaged).")


def _extract_tool(kind, exe, path, dest, password):
    if kind == "7z":
        cmd = [exe, "x", "-y", "-bso0", "-bsp0", f"-o{dest}", f"-p{password or ''}", path]
    else:
        cmd = [exe, "x", "-y", f"-p{password}" if password else "-p-", path, dest + os.sep]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=flags)
    if r.returncode not in (0, 1):   # 1 = warnings only
        msg = (r.stderr or r.stdout).decode("utf-8", "replace").strip()
        if "password" in msg.lower() or "wrong" in msg.lower():
            raise ArchiveError("This archive is password-protected — the password was missing or wrong.")
        raise ArchiveError("Couldn't unpack the archive: " + (msg.splitlines()[-1] if msg else f"exit code {r.returncode}"))


def needs_password(path):
    """Does this archive need a password? True / False, or None when it can't tell (no 7-Zip / WinRAR)."""
    if os.path.splitext(path)[1].lower() in (".zip", ".cbz") and zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as z:
                return any(i.flag_bits & 0x1 for i in z.infolist())
        except zipfile.BadZipFile:
            return False                    # extracting it reports the damage
    tool = find_tool()
    if not tool:
        return None
    kind, exe = tool
    # a made-up password: an archive with encrypted names fails to list, one with encrypted files says so
    cmd = [exe, "l", "-slt", "-pnot-the-password", path] if kind == "7z" else [exe, "lt", "-pnot-the-password", path]
    r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = (r.stdout + r.stderr).decode("utf-8", "replace").lower()
    if "wrong password" in out or "encrypted = +" in out or "can not open encrypted" in out or "incorrect password" in out:
        return True
    return kind == "rar" and bool(re.search(r"flags:.*encrypted", out))


def unpack_to(path, dest, password=None):
    """Unpack into dest (made if missing), not the data/archives cache. Raises ArchiveError."""
    os.makedirs(dest, exist_ok=True)
    if os.path.splitext(path)[1].lower() in (".zip", ".cbz") and zipfile.is_zipfile(path):
        _extract_zip(path, os.path.abspath(dest), password)
        return
    tool = find_tool()
    if not tool:
        raise ArchiveError("Opening .7z / .rar files needs 7-Zip (or WinRAR) on this PC. "
                           "Install one under Maintenance → Tools & catalogs, then try again.")
    _extract_tool(*tool, path, os.path.abspath(dest), password)


def extract(path, password=None):
    """Unpack the whole archive once (the unzip mode / explicit zip export) and return that folder."""
    dest = _unpack_dir(path)
    if os.path.isfile(os.path.join(dest, DONE)):
        return dest
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest, exist_ok=True)
    try:
        if os.path.splitext(path)[1].lower() in (".zip", ".cbz") and zipfile.is_zipfile(path):
            _extract_zip(path, os.path.abspath(dest), password)
        else:
            tool = find_tool()
            if not tool:
                raise ArchiveError("Opening .7z / .rar files needs 7-Zip (or WinRAR) on this PC. "
                                   "Install one under Maintenance → Tools & catalogs, then try again.")
            _extract_tool(*tool, path, os.path.abspath(dest), password)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    with open(os.path.join(dest, DONE), "w", encoding="utf-8") as f:
        f.write(os.path.abspath(path))
    return dest


atexit.register(cleanup)
