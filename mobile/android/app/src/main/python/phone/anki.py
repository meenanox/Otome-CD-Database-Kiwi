"""Anki mining from the phone's Player, into AnkiDroid.

Hold a subtitle line → the line opens as words (the PC's word splitter and dictionaries) → pick one →
⛏ Mine. The PC builds the card with its own Anki settings (deck, Lapis fields, padding, the line's clip,
the CD cover, tags CD::<title> TrackNN OtomeAudioApp), exactly as its own Player does, and this adds it to
AnkiDroid through AnkiDroid's API (MainActivity.AnkiDroid, set by set_droid). A word that's already in
AnkiDroid gets this line instead, like on the PC.

Away from home there's no PC to look words up, so a held line is saved for later (mine_later) and opens
in the picker once the PC is back.
"""
import base64
import json
import os
import re
import time

from core import db

_droid = None
_cache = None
SEP = "\x1f"                        # AnkiDroid's field separator
LATER_KEY = "mine_later"
MIME = {".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".m4a": "audio/mp4", ".wav": "audio/wav",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}


class AnkiError(Exception):
    pass


def set_droid(droid, cache_dir=None):
    global _droid, _cache
    _droid, _cache = droid, cache_dir


def _need():
    if _droid is None:
        raise AnkiError("AnkiDroid isn't reachable from this app.")
    st = json.loads(str(_droid.status()))
    if not st.get("installed"):
        raise AnkiError("AnkiDroid isn't installed on this phone.")
    if not st.get("permission"):
        raise AnkiError("Allow Otome Lite to add cards to AnkiDroid first (tap ⛏ again to be asked).")
    return _droid


def status():
    """{installed, permission} from AnkiDroid."""
    if _droid is None:
        return {"installed": False, "permission": False}
    return json.loads(str(_droid.status()))


def _j(value):
    return json.loads(str(value))


def _query_value(text):
    return re.sub(r"<[^>]+>", "", text or "").replace("\\", "\\\\").replace('"', '\\"')


def add_card(card, droid=None, cache_dir=None):
    """Put one card from the PC (core/mobile_sync.anki_card) into AnkiDroid. Returns what the toast says."""
    droid = droid or _need()
    cache_dir = cache_dir or _cache or os.path.join(db.DATA_DIR, "anki_media")
    model = card["model"]
    m = next((x for x in _j(droid.models()) if x["name"] == model), None)
    if not m:
        raise AnkiError(f"AnkiDroid has no note type “{model}”. Sync AnkiDroid with your Anki first, "
                        "so it has the same note types as the PC.")
    fields = dict(card["fields"])
    # media: AnkiDroid stores each file under a name of its own, so the fields point at that name
    os.makedirs(cache_dir, exist_ok=True)
    for item in card.get("media") or []:
        name = os.path.basename(item["name"])
        stem, ext = os.path.splitext(name)
        path = os.path.join(cache_dir, name)
        with open(path, "wb") as f:
            f.write(base64.b64decode(item["data"]))
        try:
            stored = str(droid.addMedia(path, stem, MIME.get(ext.lower(), "application/octet-stream")) or "")
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        if not stored:
            raise AnkiError(f"AnkiDroid didn't take {name}.")
        if stored != name:
            fields = {k: (v or "").replace(name, stored) for k, v in fields.items()}
    names = list(m["fields"])
    values = [fields.get(n, "") or "" for n in names]
    if names and not values[0]:
        values[0] = card.get("expression") or ""
    tags = list(card.get("tags") or [])
    deck = card.get("deck") or ""
    first = names[0] if names else None
    found = _j(droid.findNotes(f'"note:{model}" "{first}:{_query_value(values[0])}"')) if first and values[0] else []
    if found:
        # already in AnkiDroid (like Yomitan's "overwrite"): the existing card gets this line instead
        note = found[0]
        keep = set(card.get("line_keys") or [])
        old = list(note.get("fields") or [])
        old += [""] * (len(names) - len(old))
        new = [values[k] if n in keep else old[k] for k, n in enumerate(names)]
        have = list(note.get("tags") or [])
        droid.updateNote(int(note["id"]), json.dumps(new, ensure_ascii=False),
                         json.dumps(have + [t for t in tags if t not in have], ensure_ascii=False))
        nid, updated = int(note["id"]), True
        if deck:
            droid.moveCards(nid, droid.deckId(deck))
    else:
        did = droid.deckId(deck) if deck else 1
        nid = int(droid.addNote(int(m["id"]), int(did), json.dumps(values, ensure_ascii=False),
                                json.dumps(tags, ensure_ascii=False)))
        if nid <= 0:
            raise AnkiError("AnkiDroid didn't add the card.")
        updated = False
    return {"note_id": nid, "updated": updated, "expression": card.get("expression"), "deck": deck, "tags": tags,
            "line": (card.get("info") or {}).get("line")}


# ---------------------------------------------------------------- lines saved away from home

def _later_get():
    from phone import store
    try:
        return json.loads(store.meta(LATER_KEY, "[]") or "[]")
    except ValueError:
        return []


def _later_put(items):
    from phone import store
    with db._lock:
        con = store._con()
        store._set_meta(con, LATER_KEY, json.dumps(items, ensure_ascii=False))
        con.commit()


def later_add(item):
    keep = ("cd_id", "title", "path", "track", "line", "text", "start", "end", "en")
    items = _later_get()
    item = {k: item.get(k) for k in keep}
    if not (item.get("text") or "").strip():
        raise AnkiError("That line has no text.")
    if any(x.get("cd_id") == item["cd_id"] and x.get("path") == item["path"] and x.get("text") == item["text"]
           for x in items):
        return {"saved": False, "count": len(items)}
    taken = {x.get("key") for x in items}
    stamp = int(time.time() * 1000)
    while str(stamp) in taken:              # two lines saved in the same millisecond
        stamp += 1
    item["key"] = str(stamp)
    items.append(item)
    _later_put(items)
    return {"saved": True, "count": len(items)}


def later_list():
    return _later_get()


def later_remove(key):
    items = [x for x in _later_get() if x.get("key") != key]
    _later_put(items)
    return {"count": len(items)}
