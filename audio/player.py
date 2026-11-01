"""Built-in player: the audio/video files in a CD's linked folder, their subtitles, and where you paused.

Only CDs with a folder (cds.local_path, set by Scan folder to add) can play. Files are
addressed by their position in the listing, never by a path from the browser, so only
files inside a linked folder can ever be served.

Subtitles beside a track are matched by name, with an optional language part:
    01 Stopa 1.wav  ←  01 Stopa 1.srt, 01 Stopa 1.ja.srt, 01 Stopa 1.wav.vtt, 01 Stopa 1 (English_ASR).srt
SRT and WebVTT are read; the text is decoded from UTF-8, UTF-16 or Shift-JIS. A speaker
label at the start of a line ("[SPEAKER_00]:", "ネス:", <v Ness>) is split off so the
player can hide it.
"""
from scanning import archives
import mimetypes
import os
import re
import threading
import time

from core import db

AUDIO = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".m4b": "audio/mp4", ".aac": "audio/aac",
         ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg; codecs=opus", ".wav": "audio/wav",
         ".flac": "audio/flac", ".webm": "audio/webm", ".wma": "audio/x-ms-wma", ".ape": "audio/x-ape",
         ".aiff": "audio/aiff", ".aif": "audio/aiff", ".wv": "audio/x-wavpack", ".tta": "audio/x-tta",
         ".dsf": "audio/x-dsf", ".alac": "audio/mp4"}
VIDEO = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
         ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".wmv": "video/x-ms-wmv"}
SUBS = (".srt", ".vtt")
LANGS = {"ja": "JA", "jp": "JA", "jpn": "JA", "japanese": "JA", "日本語": "JA",
         "en": "EN", "eng": "EN", "english": "EN"}
MAX_DEPTH = 3
_cache = {}
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS playback (
    cd_id      INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    track      TEXT NOT NULL,           -- the file's path inside the CD's folder
    position   REAL NOT NULL DEFAULT 0, -- seconds
    duration   REAL,
    updated_at TEXT,
    PRIMARY KEY (cd_id, track)
);
"""


# ---------------------------------------------------------------- files

def _natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def _duration(path):
    try:
        import mutagen
        f = mutagen.File(path)
        return round(f.info.length, 2) if f and getattr(f, "info", None) and f.info.length else None
    except Exception:
        return None


def _sub_label(audio_name, sub_name):
    """The language part of a subtitle that belongs to audio_name, or None when it isn't its subtitle.
    "" means a plain match (01.srt for 01.wav)."""
    base = os.path.splitext(sub_name)[0]
    stem = os.path.splitext(audio_name)[0]
    for head in (audio_name, stem):
        if base.lower() == head.lower():
            return ""
        if base.lower().startswith(head.lower()) and base[len(head)] in ". (_[-":
            rest = base[len(head):].strip(" ._-()[]")
            if rest and len(rest) <= 24 and not os.path.splitext(rest)[1]:
                return rest
    return None


def _core(name, sub=False):
    """A name without its extension(s) and leading list number, plus a dummy extension for _sub_label."""
    base = os.path.splitext(name)[0] if sub else name
    while os.path.splitext(base)[1].lower() in AUDIO or os.path.splitext(base)[1].lower() in VIDEO:
        base = os.path.splitext(base)[0]
    base = re.sub(r"^\d{1,3}[.\s_\-]+(?=\S)", "", base).strip()
    return base + ".x"


def lang_name(label):
    key = re.split(r"[\s_]", label.lower())[0] if label else ""
    return LANGS.get(key, label or "")


def scan_folder(root):
    """Playable-looking files under a CD's folder (or the single file it points at)."""
    root = archives.folder(root, unpack=True)       # a .zip / .7z / .rar is read from its unpacked copy
    if os.path.isfile(root):
        base, names = os.path.dirname(root), [os.path.basename(root)]
        walk = [(base, [], sorted(os.listdir(base)) if os.path.isdir(base) else names)]
        only = names[0]
    elif os.path.isdir(root):
        base, only = root, None
        walk = []
        for d, dirs, files in os.walk(root):
            dirs[:] = sorted((x for x in dirs if not x.startswith(".")), key=_natural)
            if os.path.relpath(d, root).count(os.sep) >= MAX_DEPTH:
                dirs[:] = []
            walk.append((d, dirs, files))
    else:
        return []
    out = []
    for d, _, files in walk:
        subs = [f for f in files if f.lower().endswith(SUBS)]
        for f in sorted(files, key=_natural):
            ext = os.path.splitext(f)[1].lower()
            if (ext not in AUDIO and ext not in VIDEO) or (only and f != only):
                continue
            path = os.path.join(d, f)
            rel = os.path.relpath(path, base)
            found = []
            for s in subs:
                label = _sub_label(f, s)
                if label is not None:
                    found.append({"name": s, "path": os.path.join(d, s), "label": label, "lang": lang_name(label)})
            if not found:   # 00.Track 1 Hello.flac ← Track 1 Hello.wav.vtt (made from another rip)
                for s in subs:
                    label = _sub_label(_core(f), _core(s, sub=True))
                    if label is not None and _core(f):
                        found.append({"name": s, "path": os.path.join(d, s), "label": label, "lang": lang_name(label)})
            found.sort(key=lambda s: (s["lang"] not in ("JA", ""), s["lang"], s["name"]))
            folder = os.path.relpath(d, base)
            out.append({"name": f, "rel": rel, "path": path, "folder": "" if folder == "." else folder,
                        "ext": ext, "video": ext in VIDEO,
                        "mime": VIDEO.get(ext) or AUDIO.get(ext) or "application/octet-stream",
                        "size": _size(path), "subs": found})
    out.sort(key=lambda t: _natural(t["rel"]))
    return out


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def files(cd_id):
    """The CD's tracks, cached for a minute (lengths are read once)."""
    cd = db.get_cd(cd_id)
    if not cd or not cd.get("local_path"):
        return None, []
    key = (cd_id, cd["local_path"])
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < 60:
            return cd, hit[1]
    tracks = scan_folder(cd["local_path"])
    for t in tracks:
        t["duration"] = _duration(t["path"])
    with _lock:
        _cache[key] = (time.time(), tracks)
    return cd, tracks


def public(tracks):
    from audio import optional_tools as tools
    ffmpeg = bool(tools.find("ffmpeg"))
    # convertible: when this browser can't play the file, FFmpeg can make a copy it can
    return [{"i": n, **{k: v for k, v in t.items() if k != "path"}, "convertible": ffmpeg and not t["video"],
             "subs": [{"j": j, "name": s["name"], "label": s["label"], "lang": s["lang"]} for j, s in enumerate(t["subs"])]}
            for n, t in enumerate(tracks)]


def track_path(cd_id, i):
    _, tracks = files(cd_id)
    i = int(i)
    return tracks[i] if 0 <= i < len(tracks) else None


# ---------------------------------------------------------------- subtitles

TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})")
ARROW = re.compile(r"^\s*(\S+)\s*-->\s*(\S+)")
SPEAKER = re.compile(r"^\s*(?:\[([^\]\n]{1,40})\]\s*:?|([A-Z_]+_\d+|[^\s:：「」()（）]{1,10})\s*[:：])\s*")
VOICE = re.compile(r"<v(?:\.[^ >]*)?\s+([^>]+)>")


def decode(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def _secs(t):
    m = TIME.fullmatch(t.strip())
    if not m:
        return None
    h, mi, s, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_subs(text):
    """SRT or WebVTT text → [{start, end, text, speaker}] sorted by start."""
    cues = []
    for block in re.split(r"\r?\n\s*\r?\n", text.replace("\r\n", "\n").strip()):
        lines = [l for l in block.split("\n")]
        at = next((n for n, l in enumerate(lines) if "-->" in l), None)
        if at is None:
            continue
        m = ARROW.match(lines[at])
        start, end = (_secs(m.group(1)), _secs(m.group(2))) if m else (None, None)
        if start is None or end is None:
            continue
        body = "\n".join(lines[at + 1:]).strip()
        speaker = None
        v = VOICE.search(body)
        if v:
            speaker = v.group(1).strip()
        body = re.sub(r"</?[a-zA-Z][^>]*>|\{\\[^}]*\}", "", body).strip()
        sm = SPEAKER.match(body)
        if sm and not speaker:
            label = (sm.group(1) or sm.group(2) or "").strip()
            # "[SPEAKER_00]:" / "[ネス]" / "ネス：" — but not a line that is only a bracketed sound cue
            if label and body[sm.end():].strip():
                speaker, body = label, body[sm.end():].strip()
        if body:
            cues.append({"start": round(start, 3), "end": round(max(end, start), 3), "text": body, "speaker": speaker})
    cues.sort(key=lambda c: c["start"])
    return cues


def subtitles(cd_id, i, j):
    t = track_path(cd_id, i)
    if not t or not 0 <= int(j) < len(t["subs"]):
        return None
    s = t["subs"][int(j)]
    with open(s["path"], "rb") as f:
        return {"name": s["name"], "lang": s["lang"], "cues": parse_subs(decode(f.read()))}


# ---------------------------------------------------------------- where you paused

def _con():
    con = db.db()
    con.executescript(SCHEMA)
    return con


def positions(cd_id):
    with db._lock:
        rows = _con().execute("SELECT track, position, duration, updated_at FROM playback WHERE cd_id = ?",
                              (cd_id,)).fetchall()
    return {r[0]: {"position": r[1], "duration": r[2], "updated_at": r[3]} for r in rows}


def save_position(cd_id, track, position, duration=None):
    with db._lock:
        con = _con()
        if not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
            return False
        con.execute("""INSERT INTO playback (cd_id, track, position, duration, updated_at) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT (cd_id, track) DO UPDATE SET position = excluded.position,
                       duration = COALESCE(excluded.duration, playback.duration), updated_at = excluded.updated_at""",
                    (cd_id, track, max(0.0, float(position)), duration, db.now()))
        con.commit()
        return True


def recent(limit=12):
    """CDs you were last listening to, newest first, with the track and position to resume."""
    with db._lock:
        rows = _con().execute("""SELECT cd_id, track, position, duration, MAX(updated_at) FROM playback
                                 GROUP BY cd_id ORDER BY MAX(updated_at) DESC LIMIT ?""", (limit,)).fetchall()
    return [{"cd_id": r[0], "track": r[1], "position": r[2], "duration": r[3], "updated_at": r[4]} for r in rows]


def mime(path):
    ext = os.path.splitext(path)[1].lower()
    return VIDEO.get(ext) or AUDIO.get(ext, "").split(";")[0] or mimetypes.guess_type(path)[0] or "application/octet-stream"
