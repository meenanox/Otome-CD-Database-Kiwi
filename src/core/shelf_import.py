"""Read an Otome CD Shelf (the single-file HTML app) backup as a library backup.

The two apps keep different JSON. Shelf backups are ``{app:"otome-cd-shelf", cds:[...]}`` with
``altTitle``, ``cast:[{en,ja}]``, ``tracks:[{t,d}]`` and string bonuses; a library export is
``{app:"otome-cd", cds:[...]}`` with ``title_jp``, ``voice_actors``, ``tracks:[{no,title,duration}]``
and grouped bonuses. ``is_shelf`` / ``to_backup`` translate one into the other so the existing
``import_library`` can do the rest (matching, skipping, overwriting, listening history).

Covers are the one part that needs a file: an embedded ``coverData`` data URL becomes a file in
``data/covers``; a cover URL is downloaded when the record is added or overwritten. The helpers
here are also used by Maintenance's export-with-covers button in the other direction.
"""
import base64
import hashlib
import mimetypes
import os
import re
from datetime import datetime, timezone

from core import db, facts, library

APP = "otome-cd-shelf"
SOURCE = "otome-shelf"
SOURCE_NAME = "Otome CD Shelf"

_DATA_URL = re.compile(r"^data:(image/[\w.+-]+);base64,(.+)$", re.S)
_BONUS = re.compile(r"^([^:：]{1,60}?)\s*[:：]\s*(.+)$")
_CJK = db.JAPANESE


def is_shelf(data):
    """Is this a Shelf backup? The app name is enough; older copies also had no app name."""
    if not isinstance(data, dict):
        return False
    if data.get("app") == APP:
        return True
    if data.get("app"):
        return False
    cds = data.get("cds")
    return isinstance(cds, list) and any(
        isinstance(c, dict) and any(k in c for k in ("altTitle", "coverData", "seriesRomaji", "fav"))
        for c in cds)


def _text(v):
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _is_jp(s):
    return bool(s and _CJK.search(s))


def _strings(v):
    if not isinstance(v, (list, tuple)):
        return []
    return [s for s in (_text(x) for x in v) if s]


def _person(v):
    """A Shelf cast entry: {en, ja}, or an older "Romaji / 日本語" string."""
    if isinstance(v, dict):
        en, ja = _text(v.get("en")), _text(v.get("ja"))
    else:
        text = _text(v)
        if not text:
            return None
        parts = [p.strip() for p in re.split(r"\s*[/／|]\s*|\s*[（(）)]\s*", text) if p.strip()]
        ja = next((p for p in parts if _is_jp(p)), None)
        en = next((p for p in parts if not _is_jp(p)), None)
    if ja:
        ja = re.sub(r"[\s\u3000]+", "", ja)
    if not (en or ja):
        return None
    return {"name": en or ja, "name_jp": ja or None}


def _tracks(v):
    out = []
    for item in v if isinstance(v, (list, tuple)) else []:
        if isinstance(item, dict):
            title = _text(item.get("t") if "t" in item else item.get("title"))
            duration = _text(item.get("d") if "d" in item else item.get("duration"))
        elif isinstance(item, (list, tuple)):
            title = _text(item[0]) if item else None
            duration = _text(item[1]) if len(item) > 1 else None
        else:
            title, duration = _text(item), None
        if title or duration:
            out.append({"no": len(out) + 1, "title": title or "", "duration": duration})
    return out


def _bonuses(v):
    """Shelf bonuses are plain lines; the full app groups them by store."""
    groups = []
    for line in _strings(v):
        m = _BONUS.match(line)
        store, item = (m.group(1).strip(), m.group(2).strip()) if m else ("", line)
        if groups and groups[-1]["store"] == store:
            groups[-1]["items"].append(item)
        else:
            groups.append({"store": store, "items": [item]})
    return groups


def _iso(ms):
    try:
        return datetime.fromtimestamp(float(ms) / 1000, timezone.utc).replace(microsecond=0).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _listening(cd):
    """Shelf listening status -> the full app's listen_state / listens shape.

    The shelf has four states for one person; the full app has unheard / progress / finished.
    """
    state = _text(cd.get("listen"))
    if state not in ("listening", "paused", "relistening", "listened"):
        return None
    entries = [e for e in (cd.get("listenLog") or []) if isinstance(e, dict) and e.get("t")]
    last = max(entries, key=lambda e: e.get("t")) if entries else None
    ts = (_iso(last.get("t")) if last else None) or db.now()
    ext = f"shelf-{cd.get('id') or 'cd'}-{state}"
    if state == "listened":
        row = {"track": "", "heard_s": 0, "length_s": None, "played": 1,
               "started_at": ts, "ended_at": ts, "device": "pc", "ext_id": ext}
        st = {"override": "finished", "override_at": ts, "status": "finished", "heard": 0,
              "total": 0, "passes": 1, "first_done": ts, "last_at": ts}
    else:
        row = {"track": "", "heard_s": 1, "length_s": None, "played": 0,
               "started_at": ts, "ended_at": None, "device": "pc", "ext_id": ext}
        st = {"override": None, "override_at": None, "status": "progress", "heard": 1,
              "total": 0, "passes": 0, "first_done": None, "last_at": ts}
    return {"listens": [row], "state": st}


def _record(cd):
    title = _text(cd.get("title"))
    alt = _text(cd.get("altTitle"))
    rec = {}
    if not title:
        return None
    if _is_jp(title):
        if alt and not _is_jp(alt):
            rec["title"], rec["title_romaji"], rec["title_jp"] = alt, alt, title
        else:
            rec["title"], rec["title_jp"] = title, alt or title
    else:
        rec["title"] = title
        if alt:
            rec["title_jp"] = alt

    series, series_romaji = _text(cd.get("series")), _text(cd.get("seriesRomaji"))
    if _is_jp(series):
        rec["series_jp"] = series
        if series_romaji:
            rec["series"] = series_romaji
    elif series_romaji:
        rec["series"] = series_romaji
    elif series:
        rec["series"] = series

    kind, audience, cat_tags = facts.kind_of(cd.get("category") or "")
    if kind:
        rec["cd_type"] = kind
    if audience:
        rec["audience"] = audience

    tags = list(dict.fromkeys([*cat_tags, *_strings(cd.get("tags"))]))
    if tags:
        rec["tags"] = tags
    cast = [p for p in (_person(x) for x in (cd.get("cast") or [])) if p]
    if cast:
        rec["voice_actors"] = cast

    scenario = cd.get("scenario")
    if isinstance(scenario, (list, tuple)):
        scenario = ", ".join(_strings(scenario))
    if _text(scenario):
        rec["scenario"] = _text(scenario)
    for key, src in (("release_date", "release"), ("label", "label"), ("illustrator", "illustrator"),
                     ("catalog_no", "pn"), ("jan", "jan"), ("synopsis", "synopsis"),
                     ("notes", "notes"), ("source_url", "url"), ("cover_url", "cover")):
        val = _text(cd.get(src))
        if val:
            rec[key] = val
    if rec.get("cover_url", "").startswith("data:image/"):
        if not _text(cd.get("coverData")):
            rec["_cover_data"] = rec.pop("cover_url")
        else:
            rec.pop("cover_url")
    embedded = _text(cd.get("coverData"))
    if embedded:
        rec["_cover_data"] = embedded
    tracks = _tracks(cd.get("tracks"))
    if tracks:
        rec["tracks"] = tracks
    bonuses = _bonuses(cd.get("bonuses"))
    if bonuses:
        rec["bonuses"] = bonuses
    rec["owned"] = bool(cd.get("owned"))
    rec["favorite"] = bool(cd.get("fav"))
    try:
        rec["rating"] = int(cd.get("rating") or 0)
    except (TypeError, ValueError):
        rec["rating"] = 0
    source_type = (_text(cd.get("sourceType")) or "").upper()
    formats = []
    if "CD" in source_type:
        formats.append("CD")
    if "WEB" in source_type:
        formats.append("WEB RIP")
    if formats:
        rec["formats"] = formats
    listening = _listening(cd)
    if listening:
        rec["listening"] = listening
    if cd.get("id") not in (None, ""):
        rec["source"], rec["source_id"] = SOURCE, str(cd["id"])
    else:
        rec["source"] = SOURCE
    return rec


def to_backup(data):
    """A Shelf backup as an ``otome-cd`` shaped backup (relations still go through import_library)."""
    cds = []
    for cd in data.get("cds") or []:
        if isinstance(cd, dict):
            rec = _record(cd)
            if rec:
                cds.append(rec)
    return {"app": "otome-cd", "version": 1, "cds": cds}


def save_cover_data(data_url):
    """Write an embedded cover to data/covers. Returns its file name, or None."""
    m = _DATA_URL.match(data_url or "")
    if not m:
        return None
    try:
        raw = base64.b64decode(m.group(2))
    except (ValueError, TypeError):
        return None
    if not raw:
        return None
    ext = mimetypes.guess_extension(m.group(1)) or ".jpg"
    name = f"shelf-{hashlib.sha1(raw).hexdigest()[:16]}{ext}"
    path = os.path.join(db.COVERS_DIR, name)
    if not os.path.exists(path):
        try:
            os.makedirs(db.COVERS_DIR, exist_ok=True)
            with open(path, "wb") as f:
                f.write(raw)
        except OSError:
            return None
    return name


def cover_for_import(cd):
    """A file name for a Shelf record's cover, from its data URL or URL. Never raises."""
    try:
        name = save_cover_data(cd.get("_cover_data"))
        if name:
            return name
        url = cd.get("cover_url")
        if url:
            stem = f"{cd.get('source') or SOURCE}-{cd.get('source_id') or 'cover'}"
            return library.download_cover(url, stem)
    except Exception:       # a broken image must not stop the rest of the library from importing
        return None
    return None


def cover_data_url(cover_path):
    """A data URL for data/covers/<cover_path>, for Export for Otome CD Shelf."""
    if not cover_path:
        return None
    path = os.path.join(db.COVERS_DIR, os.path.basename(cover_path))
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    if not raw:
        return None
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
