"""Misc tokuten files for a CD's page: booklets, PDFs, images, video and voice tokuten.

A purchase often brings more than audio: a booklet PDF, a short-story PDF, bromide and
wallpaper images, the odd .docx, sometimes a video. They sit in the same folder as the CD's
audio, at the root or inside 特典 / おまけ sub-folders. This module finds them and says how
each one can be shown; it only reads the disk (no database writes) and is used by app.py's
`/api/cds/<id>/misc-tokuten`, `/misc`, `/misc-thumb` and `misc-open` routes.

The rule (from the collector): every file in the CD's own folder that is not audio and not
.txt is a tokuten, except subtitles, OS junk, the archive marker and the cover the app
already shows. Audio counts only when its name or a folder below the CD root says it is a
voice tokuten (500DL, ボーナス, お負け, 特典 …).
"""
import hashlib
import mimetypes
import os
import re
import subprocess
import sys
import threading
import unicodedata

from audio import player
from core import db
from scanning import archives

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif"}
IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
              ".gif": "image/gif", ".bmp": "image/bmp", ".avif": "image/avif"}
DOC_EXT = {".doc", ".docx", ".rtf", ".odt", ".epub", ".pages"}
ARCHIVE_EXT = {".zip", ".rar", ".7z", ".cbz", ".cbr", ".cb7"}
AUDIO_EXT = set(player.AUDIO)
VIDEO_EXT = set(player.VIDEO)
SUB_EXT = {".srt", ".vtt", ".lrc", ".ass", ".ssa"}
SKIP_EXT = {".txt", ".ini", ".db", ".json", ".log", ".bak", ".tmp", ".part", ".crdownload", ".torrent"} | SUB_EXT
JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store", ".unpacked-from"}
SKIP_DIRS = {"__macosx", "$recycle.bin", "system volume information", ".git", "node_modules"}
# the cover the CD page already shows (at any depth)
COVER_RE = re.compile(r"^(?:cover|folder|front|jacket|package|obi|表紙|ジャケット|パッケージ)(?:[\s_\-]?\d+)?\.(?:jpe?g|png|webp|gif|bmp)$", re.I)
# a file or folder that says "this audio is a tokuten"
VOICE_RE = re.compile(r"(?:\d+\s*DL|DL達成|ダウンロード特典|ボーナス|bonus|おまけ|お負け|オマケ|omake|特典|購入|全巻|店舗|ア特典|Atokuten)", re.I)
VOICE_PREF = (".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav", ".wma", ".m4b", ".aiff", ".aif", ".wv", ".tta", ".dsf")
# things a CD folder should never make the app launch with a double-click
OPEN_BLOCKED = {".exe", ".com", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
                ".msi", ".lnk", ".scr", ".reg", ".hta", ".cpl", ".jar"}
MAX_ITEMS = 300
MAX_DEPTH = 12

GROUP = {"pdf": 0, "doc": 1, "image": 2, "video": 3, "archive": 4, "other": 4, "voice": 5}
COUNT_KEY = {"pdf": "booklets", "doc": "documents", "image": "images", "video": "videos"}

_thumb_lock = threading.Lock()
_hash_cache = {}


# ---------------------------------------------------------------- where the files are

def root(cd):
    """(folder to read, state) for a CD. state: ok | no-folder | missing | single-file | archive-locked."""
    p = str((cd or {}).get("audio_dir") or "").strip()
    if not p:
        return "", "no-folder"
    packed = archives.is_archive(p)
    if packed:
        dest = archives.effective(p)
        if not os.path.isfile(os.path.join(dest, archives.DONE)):
            return "", "archive-locked"
        p = dest
    elif os.path.isfile(p):
        return p, "single-file"
    if not os.path.isdir(p):
        return p, "missing"
    folder = os.path.abspath(p)
    if packed:      # 7-Zip often wraps everything in one folder: show its contents as the CD's
        try:
            kids = [k for k in os.scandir(folder) if k.name != archives.DONE]
        except OSError:
            return folder, "missing"
        if len(kids) == 1 and kids[0].is_dir(follow_symlinks=False):
            folder = os.path.abspath(kids[0].path)
    return folder, "ok"


def _natural(text):
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in re.split(r"(\d+)", text))


def _key(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).lower()


def _marked(rel):
    """Does the relative path (folders below the CD root + file name) say tokuten?"""
    return any(VOICE_RE.search(part) for part in rel.replace("\\", "/").split("/") if part)


def _kind(rel, name):
    """image | pdf | doc | video | archive | voice | other, or None when it isn't listed."""
    ext = os.path.splitext(name)[1].lower()
    if name.lower() in JUNK_NAMES:
        return None
    if ext in AUDIO_EXT:
        return "voice" if _marked(rel) else None
    if ext in SKIP_EXT:
        return None
    if ext == ".pdf":
        return "pdf"
    if ext in DOC_EXT:
        return "doc"
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in ARCHIVE_EXT:
        return "archive"
    return "other"


def _sha1(path):
    st = os.stat(path)
    cache_key = (os.path.normcase(path), st.st_mtime_ns, st.st_size)
    hit = _hash_cache.get(cache_key)
    if hit:
        return hit
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    _hash_cache[cache_key] = h.hexdigest()
    return _hash_cache[cache_key]


def _cover(cd):
    """(sha1, size) of the cover the CD page already shows, or None."""
    cp = str((cd or {}).get("cover_path") or "")
    if not cp or "://" in cp:
        return None
    full = cp if os.path.isabs(cp) else os.path.join(db.COVERS_DIR, os.path.basename(cp))
    try:
        return (_sha1(full), os.path.getsize(full)) if os.path.isfile(full) else None
    except OSError:
        return None


def _is_cover(full, rel_dir, name, cover):
    """The cover the CD page already shows: by name, or (at the root) by being the same bytes."""
    if COVER_RE.match(name):
        return True
    if cover and not rel_dir:
        try:
            return os.path.getsize(full) == cover[1] and _sha1(full) == cover[0]
        except OSError:
            return False
    return False


# ---------------------------------------------------------------- the listing

def listing(cd):
    """Every misc tokuten in the CD's folder, in display order, with counts."""
    folder, state = root(cd)
    out = {"root": folder, "state": state, "items": [], "truncated": False,
           "counts": {k: 0 for k in ("files", "booklets", "documents", "images", "videos", "other", "voice")}}
    if state != "ok":
        return out
    cover = _cover(cd)
    items, seen_voice = [], {}
    truncated = False
    for dp, dns, fns in os.walk(folder, followlinks=False):
        dns[:] = sorted((d for d in dns if not d.startswith(".") and d.lower() not in SKIP_DIRS), key=str.lower)
        rel_dir = os.path.relpath(dp, folder)
        rel_dir = "" if rel_dir == "." else rel_dir
        if rel_dir and rel_dir.count(os.sep) >= MAX_DEPTH:
            dns[:] = []
            continue
        for name in sorted(fns, key=str.lower):
            if name.startswith("."):
                continue
            rel = os.path.join(rel_dir, name) if rel_dir else name
            kind = _kind(rel, name)
            if kind is None:
                continue
            full = os.path.join(dp, name)
            if kind == "image" and _is_cover(full, rel_dir, name, cover):
                continue
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            item = {"path": rel.replace(os.sep, "/"), "name": name, "dir": rel_dir.replace(os.sep, "/"),
                    "kind": kind, "size": size, "view": kind in ("image", "pdf", "video")}
            if kind == "voice":
                vkey = (rel_dir.lower(), _key(os.path.splitext(name)[0]))
                first = seen_voice.get(vkey)
                if first is not None:
                    old = items[first]
                    if _voice_rank(name) < _voice_rank(old["name"]):
                        items[first] = item
                    continue
                seen_voice[vkey] = len(items)
            items.append(item)
            if len(items) >= MAX_ITEMS:
                truncated = True
                break
        if truncated:
            break
    items.sort(key=lambda it: (GROUP.get(it["kind"], 4), _natural(it["path"].lower())))
    counts = out["counts"]
    for it in items:
        if it["kind"] == "voice":
            counts["voice"] += 1
        else:
            counts["files"] += 1
            counts[COUNT_KEY.get(it["kind"], "other")] += 1
    out["items"] = items
    out["truncated"] = truncated
    return out


def _voice_rank(name):
    ext = os.path.splitext(name)[1].lower()
    return VOICE_PREF.index(ext) if ext in VOICE_PREF else len(VOICE_PREF)


# ---------------------------------------------------------------- serving one file

def resolve(cd, rel):
    """A real path inside the CD's folder, or None (never outside, never through a symlink)."""
    folder, state = root(cd)
    rel = str(rel or "")
    if state != "ok" or not rel or os.path.isabs(rel):
        return None
    base = os.path.realpath(folder)
    full = os.path.realpath(os.path.join(folder, rel.replace("/", os.sep)))
    try:
        inside = os.path.commonpath([full, base]) == base
    except ValueError:          # another drive
        return None
    return full if inside and os.path.isfile(full) else None


def inline_ok(path):
    """Types a browser may render on the app's own origin. No .html, .svg or anything active."""
    ext = os.path.splitext(path)[1].lower()
    return ext in IMAGE_EXT or ext == ".pdf" or ext in AUDIO_EXT or ext in VIDEO_EXT


def mime(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in AUDIO_EXT or ext in VIDEO_EXT:
        return player.mime(path)
    if ext == ".pdf":
        return "application/pdf"
    if ext in IMAGE_MIME:
        return IMAGE_MIME[ext]
    return mimetypes.guess_type(path)[0] or "application/octet-stream"


def thumb(full, width=480):
    """A cached WebP thumbnail of an image (never upscaled), or None."""
    try:
        width = max(80, min(int(width or 480), 960))
        st = os.stat(full)
    except (OSError, ValueError):
        return None
    key = hashlib.sha1(f"{os.path.abspath(full)}|{st.st_mtime_ns}|{width}".encode("utf-8")).hexdigest()[:20] + ".webp"
    out = os.path.join(db.DATA_DIR, "misc_thumbs", key)
    if os.path.isfile(out):
        return out
    try:
        from PIL import Image, ImageOps
        with _thumb_lock:
            if os.path.isfile(out):
                return out
            with Image.open(full) as im:
                im = ImageOps.exif_transpose(im)
                im.draft("RGB", (width * 2, width * 2))
                im.thumbnail((width, width), Image.LANCZOS)
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGBA") if "A" in im.getbands() or im.mode == "P" else im.convert("RGB")
                os.makedirs(os.path.dirname(out), exist_ok=True)
                tmp = out + ".tmp"
                im.save(tmp, "WEBP", quality=82, method=6)
                os.replace(tmp, out)
        return out
    except Exception:       # not an image, Pillow missing, unreadable
        return None


def open_file(full):
    """Open one file with the OS default program (never an executable or a script)."""
    if os.path.splitext(full)[1].lower() in OPEN_BLOCKED:
        raise ValueError("That file type isn't opened from here.")
    if os.name == "nt":
        os.startfile(full)                      # noqa: S606  (Windows only; the app's own file)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", full])
