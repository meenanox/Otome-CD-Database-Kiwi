"""Link a CD to an archive (.zip / .7z / .rar ...) instead of a folder.

The archive is unpacked once into data/archives/<key>/ and that folder is used
everywhere an audio folder is (play, subtitles, transcribe). The original file
is never touched. .zip needs nothing extra; the other formats need 7-Zip (or
WinRAR for .rar) — install one under Maintenance → Tools & catalogs (or run
    src/bats/install/install-archive-tools.bat).

Unpacking only happens on an explicit action (linking the archive, opening the
CD, playing or transcribing it); lists such as the Transcription overview just
report an archive that hasn't been unpacked yet.
"""
import hashlib
import os
import re
import shutil
import subprocess
import zipfile

from audio import optional_tools
from core import db

ARCHIVES_DIR = os.path.join(db.DATA_DIR, "archives")
ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".cbz", ".cb7", ".cbr", ".tar", ".gz", ".tgz"}
DONE = ".extracted"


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


def effective(path):
    """The folder to read audio from: path itself, or its extracted copy (which
    exists once link() has run)."""
    if path and os.path.isfile(path) and is_archive(path):
        return os.path.join(ARCHIVES_DIR, _key(path))
    return path


def folder(path, unpack=False):
    """The folder holding this CD's audio: path itself, or the unpacked copy of an archive.
    With unpack=False an archive that isn't unpacked yet raises ArchiveError."""
    if not is_archive(path):
        return path
    dest = effective(path)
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
    """Unpack once (cached) and return the folder. Raises ArchiveError."""
    dest = effective(path)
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
    with open(os.path.join(dest, DONE), "w") as f:
        f.write(os.path.abspath(path))
    return dest
