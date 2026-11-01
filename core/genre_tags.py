"""DLsite genre ids with their Japanese and English names.

A genre tag is keyed by DLsite's own id ("dlsite:070"), which is the same in both
languages, so a tag can show either name. JSONS/dlsite_genres.json is the shipped list
(tools/build_dlsite_genres.py); names the importer learns later are kept in
data/dlsite_genres_learned.json.
"""
import json, os, re, threading

from core import db

SEED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "JSONS", "dlsite_genres.json")
_lock = threading.Lock()
_names = None           # {id: {"jp", "en"}}


def _learned_file():
    return os.path.join(db.DATA_DIR, "dlsite_genres_learned.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def names():
    global _names
    with _lock:
        if _names is None:
            _names = {}
            for src in (_read(SEED), _read(_learned_file())):
                for gid, v in src.items():
                    _names.setdefault(gid, {}).update({k: x for k, x in v.items() if x})
        return _names


def learn(gid, jp=None, en=None):
    """Remember names the shipped list didn't have."""
    known = names().setdefault(gid, {})
    new = {k: v for k, v in (("jp", jp), ("en", en)) if v and known.get(k) != v}
    if not new:
        return
    with _lock:
        known.update(new)
        learned = _read(_learned_file())
        learned.setdefault(gid, {}).update(new)
        os.makedirs(db.DATA_DIR, exist_ok=True)
        with open(_learned_file(), "w", encoding="utf-8") as f:
            json.dump(learned, f, ensure_ascii=False, indent=0)


def dlsite(gid, jp=None):
    """A tag item for a DLsite genre id; the English name comes from the list when known."""
    n = names().get(gid, {})
    return {"key": f"dlsite:{gid}", "name_jp": jp or n.get("jp"), "name_en": n.get("en")}


def from_name(name):
    """A tag item for a genre written as plain text (Japanese or English), by DLsite's list when it matches."""
    name = (name or "").strip()
    low = name.lower()
    for gid, n in names().items():
        if name == n.get("jp") or low == (n.get("en") or "").lower():
            return dlsite(gid, n.get("jp"))
    jp = bool(db.JAPANESE.search(name))
    return {"key": "genre:" + db.norm(name), "name_jp": name if jp else None, "name_en": None if jp else name}
