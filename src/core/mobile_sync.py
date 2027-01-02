"""The PC side of Mobile Lite: pairing, sync and the review queue for the phone app.

Nothing here answers the network until Maintenance > Pair mobile (or `python app.py --mobile`)
turns it on; that choice is remembered in mobile.json until the Phone page turns it off.

- Pairing: the PC shows a 6-digit code (on the Phone page, /mobile/pc, and in the console).
  The phone sends it once and gets its own long-lived key; the PC keeps only a hash of it.
- Sync: the phone posts what changed since it last synced (mobile/.../phone/store.py
  pending()); the PC applies it and answers with its library list (the phone's index) and
  what happened to CDs added on the phone.
- Review: CDs added on the phone wait in `mobile_review` until accepted (imported with
  library.save_record, like + Add CD) or rejected, on the Phone page or from the phone.
"""
import hashlib
import json
import os
import secrets
import socket
import threading
import time

from core import db, library, pricewatch, shopping

# What the phone keeps of each library CD; the phone's store.py has the same list (tests check).
INDEX_FIELDS = ("title", "title_jp", "title_romaji", "title_en", "series", "series_jp", "series_order",
                "label", "catalog_no", "jan", "release_date", "added_at", "source", "source_id",
                "source_url", "links", "cover_url", "owned", "favorite", "rating", "notes", "formats")
PHONE_EDITABLE = ("owned", "favorite", "rating", "notes", "formats")
CODE_MINUTES = 15
MAX_TRIES = 5
DISCOVERY_PORT = 8766
DISCOVERY_ASK = b"OTOME-LITE?"

SCHEMA = """
CREATE TABLE IF NOT EXISTS mobile_review (
    id          INTEGER PRIMARY KEY,
    device      TEXT NOT NULL,              -- which paired phone sent it
    ref         INTEGER NOT NULL,           -- the phone's own id for the CD
    record      TEXT NOT NULL,              -- the importer record, as the phone got it
    user        TEXT NOT NULL DEFAULT '{}', -- owned / rating / notes / ... set on the phone
    extras      TEXT NOT NULL DEFAULT '{}', -- wishlist entry and prices seen on the phone
    received_at TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',   -- pending | accepted | rejected
    cd_id       INTEGER,                    -- the library CD it became
    decided_at  TEXT,
    UNIQUE (device, ref)
);
"""

_lock = threading.RLock()
_code = {"code": None, "until": 0.0, "tries": 0}


def _con():
    return db.ensure_schema(SCHEMA)


# ---------------------------------------------------------------- devices and pairing

def _state_file():
    return os.path.join(db.DATA_DIR, "mobile.json")


def _load():
    try:
        with open(_state_file(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"devices": {}}


def _save(state):
    os.makedirs(db.DATA_DIR, exist_ok=True)
    tmp = _state_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _state_file())


def _hash(token):
    return hashlib.sha256((token or "").encode()).hexdigest()


def network_remembered():
    """Whether Pair mobile was left on, so the app opens the phone's calls again at start."""
    return bool(_load().get("network"))


def remember_network(on):
    with _lock:
        state = _load()
        if bool(state.get("network")) != bool(on):
            state["network"] = bool(on)
            _save(state)


def pairing_code(new=False):
    """The code a phone types to pair: 6 digits, good for CODE_MINUTES or until used."""
    with _lock:
        if new or not _code["code"] or time.time() > _code["until"]:
            _code.update(code=f"{secrets.randbelow(10**6):06d}", until=time.time() + CODE_MINUTES * 60, tries=0)
        return {"code": _code["code"], "expires_in": int(_code["until"] - time.time())}


def pair(code, device_name):
    """Swap a correct pairing code for this phone's own key. Wrong codes count against the code."""
    with _lock:
        if not _code["code"] or time.time() > _code["until"]:
            raise PermissionError("No pairing code is open. Open the Phone page on your PC for a new one.")
        if str(code or "").strip() != _code["code"]:
            _code["tries"] += 1
            if _code["tries"] >= MAX_TRIES:
                _code.update(code=None, until=0.0)
                raise PermissionError("Too many wrong codes. Open the Phone page on your PC for a new one.")
            raise PermissionError("That code doesn't match the one on your PC.")
        _code.update(code=None, until=0.0)          # one phone per code
        token = secrets.token_urlsafe(32)
        state = _load()
        state["devices"][_hash(token)] = {"name": (device_name or "Phone")[:60], "paired_at": db.now(),
                                          "last_sync": None}
        _save(state)
    return {"token": token, "pc_name": socket.gethostname()}


def device_for(token):
    """The paired device's id for a key the phone sent, or None."""
    if not token:
        return None
    h = _hash(token)
    return h if h in _load()["devices"] else None


def devices():
    return [{"id": k, **v} for k, v in _load()["devices"].items()]


def forget(device_id):
    with _lock:
        state = _load()
        state["devices"].pop(device_id, None)
        _save(state)


def _touch(device_id, synced_at):
    with _lock:
        state = _load()
        if device_id in state["devices"]:
            state["devices"][device_id]["last_sync"] = synced_at
            _save(state)


# ---------------------------------------------------------------- what the phone gets

def index():
    """The phone's copy of the library: INDEX_FIELDS of every CD that isn't hidden."""
    from core import listening
    from audio import jiten
    states = listening.all_states()
    rated = jiten.ratings() if jiten.has_key() else {}
    return [{"pc_id": cd["id"], **{f: cd.get(f) for f in INDEX_FIELDS}, "listen": states.get(cd["id"]),
             "jiten": _badge(rated.get(cd["id"])), "adult": cd.get("audience") == "Adult"}
            for cd in db.list_cds()]


def _badge(r):
    """A CD's difficulty for the phone: only the numbers its badge shows."""
    if not r or not r.get("label"):
        return None
    return {k: r.get(k) for k in ("label", "word_cov", "line_comp", "new", "new_common")}


def hello():
    return {"pc_name": socket.gethostname(), "cds": len(db.list_cds())}


# ---------------------------------------------------------------- at home: details, covers and audio

PLAYABLE = (".mp3", ".m4a", ".m4b", ".aac", ".ogg", ".oga", ".opus", ".wav", ".flac", ".webm", ".mp4", ".m4v")
MEDIA_HOURS = 12


def _secret():
    """A random secret kept in data/mobile.json that signs media keys, so they survive a PC restart."""
    with _lock:
        state = _load()
        if not state.get("secret"):
            state["secret"] = secrets.token_hex(32)
            _save(state)
        return state["secret"]


def _sign(text):
    import hmac
    return hmac.new(_secret().encode(), text.encode(), hashlib.sha256).hexdigest()[:32]


def media_key(device_id):
    """A key for the phone's <img> and <audio> tags, which can't send the pairing key header.
    It opens covers, audio and app updates only, lapses after MEDIA_HOURS, and stops working
    as soon as the phone is unpaired."""
    body = f"{int(time.time() + MEDIA_HOURS * 3600)}-{device_id[:24]}"
    return f"{body}-{_sign(body)}"


def media_key_ok(key):
    import hmac
    try:
        until, dev, sig = (key or "").split("-")
        fresh = int(until) > time.time()
    except ValueError:
        return False
    if not fresh or not hmac.compare_digest(sig, _sign(f"{until}-{dev}")):
        return False
    return any(d.startswith(dev) for d in _load()["devices"])


def cd_details(cd_id):
    """One CD as the phone's CD view shows it at home: the library record, minus this PC's folder paths."""
    cd = db.get_cd(int(cd_id))
    if not cd or cd.get("hidden"):
        raise ValueError("That CD isn't in the library on the PC")
    out = {k: v for k, v in cd.items() if k not in ("local_path", "audio_dir", "glossary", "tone_notes")}
    out["has_audio"] = bool(cd.get("audio_dir"))
    out["has_cover"] = bool(cd.get("cover_path") and os.path.isfile(os.path.join(db.COVERS_DIR, cd["cover_path"])))
    return out


def cover_file(cd_id):
    cd = db.get_cd(int(cd_id))
    path = cd and cd.get("cover_path") and os.path.join(db.COVERS_DIR, os.path.basename(cd["cover_path"]))
    return path if path and os.path.isfile(path) else None


def playable_ids():
    """CDs whose audio folder this PC knows (the Player's list)."""
    with db._lock:
        return [r[0] for r in db.db().execute(
            "SELECT id FROM cds WHERE audio_dir IS NOT NULL AND audio_dir != '' AND COALESCE(hidden, 0) = 0")]


def tracks(cd_id):
    """The CD's tracks as the PC's Player sees them. Copies of a track in another format are left out,
    and formats a phone can't play are marked."""
    from audio import transcribe
    from scanning import archives
    cd = db.get_cd(int(cd_id))
    if not cd or not cd.get("audio_dir"):
        return {"tracks": [], "error": "No audio folder for this CD on the PC"}
    try:
        archives.folder(cd["audio_dir"], unpack=True)
        found = transcribe.add_lengths(cd["audio_dir"], transcribe.scan(cd["audio_dir"]))
    except FileNotFoundError as e:
        return {"tracks": [], "error": str(e)}
    from audio import summarize
    from core import listening
    marks = listening.track_marks(cd["id"], found)       # ✓ heard / partly heard / extra, per track
    from audio import jiten
    rating = jiten.cd_rating(cd["id"]) if jiten.has_key() else None
    rated = (rating or {}).get("tracks") or {}
    keep = ("path", "name", "folder", "transcript", "translation", "langs", "nosfx", "alt_mix", "length")
    # the track summary (summarize.py) rides along: the phone shows it above the lines
    return {"error": None,
            "tracks": [{k: t.get(k) for k in keep} | {"playable": os.path.splitext(t["name"])[1].lower() in PLAYABLE,
                                                      "summary": _summary(summarize, cd["audio_dir"], t),
                                                      "listen": marks.get(t["path"]),
                                                      "jiten": _badge(rated.get(t["path"]))}
                       for t in found if not t.get("format_of")]}


def _summary(summarize, audio_dir, track):
    if not track.get("transcript"):
        return None
    try:
        return summarize.read(audio_dir, track["path"])
    except Exception:
        return None


def media_file(cd_id, rel):
    from audio import transcribe
    from scanning import archives
    cd = db.get_cd(int(cd_id))
    full = cd and cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], rel or "")
    if full:
        full = archives.real(full)
    if not full or os.path.splitext(full)[1].lower() not in PLAYABLE:
        return None
    return full


# ---------------------------------------------------------------- offline albums: copying tracks to the phone

PHONE_COPY_BYTES_PER_SEC = 96000 // 8 + 400        # Opus 96 kbps, plus a little container overhead
SUB_EXTS = (".srt", ".vtt", ".lrc", ".ass", ".ssa")
_copy_locks = {}


def _subtitle_files(audio_dir, track):
    """Every subtitle file the PC has for a track: its transcript, its translation, and any
    <track>.<lang>.srt-style files beside it (relative paths the media key can serve)."""
    from audio import transcribe
    found = [p for p in (track.get("transcript"), track.get("translation")) if p]
    folder = os.path.dirname(transcribe.resolve(audio_dir, track["path"]) or "")
    stem = os.path.splitext(os.path.basename(track["path"]))[0]
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            if name.startswith(stem + ".") and name.lower().endswith(SUB_EXTS):
                rel = os.path.join(track.get("folder") or "", name).replace("\\", "/")
                if rel not in found:
                    found.append(rel)
    return found


def _stamp(audio_dir, rel):
    """When a subtitle file last changed (and its size): the phone re-copies it when this differs."""
    from audio import transcribe
    full = transcribe.resolve(audio_dir, rel)
    try:
        st = os.stat(full)
        return f"{int(st.st_mtime)}-{st.st_size}"
    except (OSError, TypeError):
        return None


def download_plan(cd_id):
    """What "Download to phone" would copy for one CD: each track with its subtitle files and
    the size of both choices (Original, Phone copy). Whether phone copies can be made at all
    depends on FFmpeg being installed on this PC."""
    from audio import optional_tools, transcribe
    from scanning import archives
    cd = db.get_cd(int(cd_id))
    listing = tracks(cd_id)
    if listing["error"]:
        return {"tracks": [], "error": listing["error"], "ffmpeg": False}
    out = []
    for t in listing["tracks"]:
        full = transcribe.resolve(cd["audio_dir"], t["path"])
        if not full:
            continue
        full = archives.real(full)
        size = os.path.getsize(full)
        subs = _subtitle_files(cd["audio_dir"], t)
        out.append({"path": t["path"], "name": t["name"], "length": t.get("length"), "playable": t["playable"],
                     "size_original": size,
                     "size_phone": int((t.get("length") or size / 32000) * PHONE_COPY_BYTES_PER_SEC),
                     "subtitles": subs, "stamps": {p: _stamp(cd["audio_dir"], p) for p in subs},
                     "transcript": t.get("transcript"),
                     "translation": t.get("translation"), "summary": t.get("summary")})
    return {"title": cd["title"], "tracks": out, "error": None, "ffmpeg": bool(optional_tools.find("ffmpeg"))}


def subtitle_or_audio(cd_id, rel):
    """A track or subtitle file of this CD (inside its folder only), for copying to the phone."""
    from audio import transcribe
    from scanning import archives
    cd = db.get_cd(int(cd_id))
    full = cd and cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], rel or "")
    if not full:
        return None
    full = archives.real(full)
    ext = os.path.splitext(full)[1].lower()
    return full if ext in SUB_EXTS or ext in transcribe.AUDIO_EXTS or ext in transcribe.VIDEO_EXTS else None


AAC_ARGS = ["-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart"]


def phone_copy(full, fmt="opus"):
    """An Opus 96 kbps copy of one track for the phone (the desktop's "speech, drama CDs" preset),
    made once into data/cache/phone_copies and reused. The original is only read.
    fmt="aac": an AAC .m4a instead, for iPhones older than iOS 18.4 (they can't play Ogg/Opus)."""
    from audio import containers, convert, optional_tools
    ffmpeg = optional_tools.find("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg isn't installed on the PC (Maintenance › Tools & catalogs)")
    st = os.stat(full)
    aac = fmt == "aac"
    key = hashlib.sha1(f"{full}|{st.st_size}|{st.st_mtime}|{'aac96' if aac else 'opus96'}".encode("utf-8")).hexdigest()[:24]
    folder = os.path.join(db.DATA_DIR, "cache", "phone_copies")
    out = os.path.join(folder, key + (".m4a" if aac else ".opus"))
    with _lock:
        lock = _copy_locks.setdefault(key, threading.Lock())
    with lock:
        if os.path.isfile(out):
            return out
        os.makedirs(folder, exist_ok=True)
        part = out + (".part.m4a" if aac else ".part.opus")
        codec = AAC_ARGS if aac else convert.PRESETS["opus96"]["args"]
        r = _encode(ffmpeg, full, codec, part)
        if r.returncode or not os.path.isfile(part) or os.path.getsize(part) < 1000:
            with containers.unwrap(full) as src:        # an .mp3 whose ID3 tag hides another container
                if src != full:
                    r = _encode(ffmpeg, src, codec, part)
        if r.returncode or not os.path.isfile(part) or os.path.getsize(part) < 1000:
            try:
                os.remove(part)
            except OSError:
                pass
            raise RuntimeError(f"Couldn't make a phone copy: {(r.stderr or '').strip()[-200:]}")
        os.replace(part, out)
        return out


def _encode(ffmpeg, src, codec, out):
    import subprocess
    return subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-vn", "-map_metadata", "0",
                           *codec, out], capture_output=True, text=True, timeout=1800,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def app_release():
    """The newest phone app this PC can hand out: tools/dist/mobile/latest.json from build_release.py."""
    folder = os.path.join(db.ROOT, "tools", "dist", "mobile")
    try:
        with open(os.path.join(folder, "latest.json"), encoding="utf-8-sig") as f:     # tolerate a hand-edited BOM
            info = json.load(f)
    except (OSError, ValueError):
        return None
    path = os.path.join(folder, os.path.basename(info.get("file") or ""))
    if not os.path.isfile(path):
        return None
    return {"version": info.get("version"), "code": int(info.get("code") or 0), "size": os.path.getsize(path),
            "path": path}


def transcript(cd_id, rel):
    from audio import transcribe
    cd = db.get_cd(int(cd_id))
    full = cd and cd.get("audio_dir") and transcribe.resolve(cd["audio_dir"], rel or "")
    if not full:
        raise ValueError("Transcript not found")
    return {"path": rel, "segments": transcribe.read_subtitles(full)}


# ---------------------------------------------------------------- Anki mining from the phone's Player

def dict_line(text):
    """The phone's word picker: a line's words and their entries, from this PC's dictionaries."""
    from audio import dictionary
    return dictionary.line((text or "")[:400])


def dict_lines(texts):
    """The phone's Learning mode: several lines split into words at once, as they scroll into view."""
    from audio import dictionary
    return {"lines": [dictionary.line(str(t or "")[:400]) for t in (texts or [])[:40]]}


def anki_card(data):
    """The card for a word picked on the phone, built with this PC's Anki settings (deck, note type, fields,
    padding, dictionaries) exactly as the PC's own Player builds it, but handed back instead of sent to
    AnkiConnect: the phone adds it to AnkiDroid. Media come as base64."""
    import base64
    from audio import anki, transcribe
    from scanning import archives
    cd = db.get_cd(int(data.get("cd_id") or 0))
    folder = cd and cd.get("audio_dir")
    full = folder and transcribe.resolve(folder, data.get("path") or "")
    ja = folder and data.get("transcript") and transcribe.resolve(folder, data["transcript"])
    if not full or not ja:
        raise ValueError("That track or its subtitles aren't in this CD's folder on the PC any more.")
    full = archives.real(full)
    en = data.get("translation") and transcribe.resolve(folder, data["translation"])
    segments = transcribe.read_subtitles(ja)
    want = (data.get("text") or "").strip()
    i = data.get("line")
    if want and not (isinstance(i, int) and 0 <= i < len(segments) and segments[i].get("text", "").strip() == want):
        # the subtitles changed on the PC since the phone loaded them: find the line by its text
        i = next((k for k, seg in enumerate(segments) if (seg.get("text") or "").strip() == want), None)
        if i is None:
            raise ValueError("That line isn't in the track's subtitles on the PC any more.")
    media = {}
    try:
        card = anki.build_pick(cd, full, data.get("path"), segments, i, data.get("start"), data.get("end"),
                               transcribe.read_subtitles(en) if en else None, data.get("index"), "app",
                               media=media)
    except anki.AnkiError as e:
        raise ValueError(str(e))
    card["media"] = [{"name": n, "data": base64.b64encode(b).decode("ascii")} for n, b in media.items()]
    from core import diary      # the phone adds it to AnkiDroid itself; the Diary notes the word now
    diary.log_learning("mined", cd["id"], data.get("path"), card.get("expression"), {"source": "phone"}, device="phone")
    return card


# ---------------------------------------------------------------- what the phone sends

def _newer(ts, since):
    return bool(ts) and (not since or ts > since)


def apply(device_id, payload):
    """Apply one store.pending() payload from a phone. Returns what the phone needs to finish the sync:
    ack (outbox ids done), synced_at, the library index and decisions on CDs it added."""
    since = payload.get("since") or ""
    counts = {"queued": 0, "edits": 0, "skipped_edits": 0, "wish_added": 0, "wish_removed": 0,
              "prices": 0, "shop_added": 0, "shop_removed": 0}
    with db.transaction():
        con = _con()
        pricewatch._con()
        shopping._con()
        known = {r[0] for r in con.execute("SELECT id FROM cds")}

        # CDs added on the phone wait for review; their wishlist entry and prices wait with them
        held = {}
        for add in payload.get("adds") or []:
            held[add["ref"]] = add
            con.execute("""INSERT INTO mobile_review(device, ref, record, user, received_at) VALUES (?,?,?,?,?)
                           ON CONFLICT(device, ref) DO UPDATE SET record = excluded.record, user = excluded.user
                           WHERE status = 'pending'""",
                        (device_id, int(add["ref"]), json.dumps(add["record"], ensure_ascii=False),
                         json.dumps(add.get("user") or {}, ensure_ascii=False), db.now()))
            counts["queued"] += 1

        # quick edits: the phone's value wins unless the CD changed on the PC after it was made
        for e in payload.get("edits") or []:
            cd = db.get_cd(int(e["pc_id"])) if int(e["pc_id"]) in known else None
            if not cd:
                continue
            fields = {f: v for f, (v, ts) in (e.get("fields") or {}).items()
                      if f in PHONE_EDITABLE and ts >= (cd.get("updated_at") or "")}
            counts["skipped_edits"] += len(e.get("fields") or {}) - len(fields)
            if fields:
                db.update_cd(cd["id"], fields)
                counts["edits"] += 1

        for pc_id in payload.get("wish_removes") or []:
            pricewatch.remove(int(pc_id))
            counts["wish_removed"] += 1

        extras = {}
        for w in payload.get("wishlist") or []:
            if "ref" in w:
                extras.setdefault(w["ref"], {})["wish"] = w
                continue
            cd_id = int(w["pc_id"])
            if cd_id in known and _newer(w.get("added_at"), since) and \
                    not con.execute("SELECT 1 FROM wishlist WHERE cd_id = ?", (cd_id,)).fetchone():
                _wish(con, cd_id, w)
                counts["wish_added"] += 1

        for p in payload.get("price_log") or []:
            if "ref" in p:
                extras.setdefault(p["ref"], {}).setdefault("prices", []).append(p)
            elif int(p["pc_id"]) in known:
                counts["prices"] += _price(con, int(p["pc_id"]), p)
        for ref, extra in extras.items():
            con.execute("UPDATE mobile_review SET extras = ? WHERE device = ? AND ref = ? AND status = 'pending'",
                        (json.dumps(extra, ensure_ascii=False), device_id, int(ref)))

        for url in payload.get("shop_removes") or []:
            row = con.execute("SELECT id FROM shop_items WHERE url = ?", (url,)).fetchone()
            if row:
                con.execute("DELETE FROM shop_log WHERE item_id = ?", (row[0],))
                con.execute("DELETE FROM shop_items WHERE id = ?", (row[0],))
                counts["shop_removed"] += 1
        for item in payload.get("shop_items") or []:
            if _newer(item.get("added_at"), since) and \
                    not con.execute("SELECT 1 FROM shop_items WHERE url = ?", (item["url"],)).fetchone():
                con.execute("INSERT INTO shop_items(store, url, title, cover_url, maker, note, max_price, added_at) "
                            "VALUES (?,?,?,?,?,?,?,?)",
                            (item["store"], item["url"], item.get("title"), item.get("cover_url"), item.get("maker"),
                             item.get("note") or "", item.get("max_price") or 0, item.get("added_at")))
                counts["shop_added"] += 1
        for log in payload.get("shop_log") or []:
            row = con.execute("SELECT id FROM shop_items WHERE url = ?", (log["url"],)).fetchone()
            if row and not con.execute("SELECT 1 FROM shop_log WHERE item_id = ? AND seen_at = ?",
                                       (row[0], log.get("seen_at"))).fetchone():
                con.execute("INSERT INTO shop_log(item_id, price, list_price, pct, seen_at) VALUES (?,?,?,?,?)",
                            (row[0], log["price"], log.get("list_price"), log.get("pct") or 0, log.get("seen_at")))
                counts["prices"] += 1
    # listening on the phone: after the lock above, since a newly played track rescans the CD's folder
    from core import listening
    counts["listens"] = 0
    for r in payload.get("listens") or []:
        try:
            if int(r["pc_id"]) in known and listening.record(
                    int(r["pc_id"]), r.get("track") or "", r["ext_id"], r.get("heard_s") or 0, r.get("length_s"),
                    bool(r.get("reached_end")), r.get("started_at"), r.get("ended_at"), device_id,
                    r.get("resume_t")):
                counts["listens"] += 1
        except (KeyError, TypeError, ValueError):
            continue
    # CDs taken off Continue listening on the phone (after its listens, which a newer one would undo)
    for h in payload.get("cont_hides") or []:
        try:
            if int(h["pc_id"]) in known:
                listening.hide_continue(int(h["pc_id"]), h.get("at"))
        except (KeyError, TypeError, ValueError):
            continue
    # diary sessions written on the phone (items carry PC ids); the newer edit wins
    from core import diary
    counts["diary"] = 0
    for sess in payload.get("diary") or []:
        try:
            items = [dict(it, cd_id=int(it["pc_id"]) if it.get("pc_id") and int(it["pc_id"]) in known else None)
                     for it in sess.get("items") or [] if isinstance(it, dict)]
            if diary.save_session(dict(sess, items=items), device_id, sess.get("updated_at") or db.now()):
                counts["diary"] += 1
        except (KeyError, TypeError, ValueError):
            continue
    for n in payload.get("cd_notes") or []:
        try:
            if int(n["pc_id"]) in known and diary.learning_notes_synced(int(n["pc_id"]), n.get("notes"), n["updated_at"]):
                counts["diary"] += 1
        except (KeyError, TypeError, ValueError):
            continue
    synced_at = db.now()
    _touch(device_id, synced_at)
    return {"ack": payload.get("outbox_ids") or [], "synced_at": synced_at, "counts": counts, "listens_ok": True,
            "index": index(), "reviewed": decisions(device_id), "lists": lists(),
            "diary_ok": True, "diary": diary.changed_since(since), "diary_days": diary.phone_days(),
            "cd_notes": diary.all_learning_notes()}


def lists():
    """The PC's Wishlist and Shopping list, as the phone mirrors them after a sync (phone/store.load_lists).
    Sent after the phone's own changes are applied, so these already include them."""
    with db._lock:
        con = _con()
        pricewatch._con()
        shopping._con()
        shown = {cd["id"] for cd in db.list_cds()}          # the phone only has these
        rows = lambda sql: [dict(r) for r in con.execute(sql).fetchall()]  # noqa: E731
        wish = [w for w in rows("SELECT cd_id, max_price, added_at, checked_at FROM wishlist") if w["cd_id"] in shown]
        on = {w["cd_id"] for w in wish}
        pick = lambda sql: [r for r in rows(sql) if r["cd_id"] in on]  # noqa: E731
        return {
            "wishlist": [{"pc_id": w.pop("cd_id"), **w} for w in wish],
            "wish_links": [{"pc_id": r.pop("cd_id"), **r} for r in pick("SELECT cd_id, store, url FROM wish_links")],
            "wish_offers": [{"pc_id": r.pop("cd_id"), **r} for r in pick(
                "SELECT cd_id, store, price, list_price, pct, ends, in_stock, error, checked_at FROM wish_offers")],
            "price_log": [{"pc_id": r.pop("cd_id"), **r} for r in pick(
                "SELECT cd_id, store, price, list_price, pct, seen_at FROM price_log ORDER BY id")],
            "shop_items": rows("SELECT store, url, title, cover_url, maker, note, max_price, price, list_price, pct, "
                               "ends, in_stock, error, added_at, checked_at FROM shop_items"),
            "shop_log": rows("SELECT i.url, l.price, l.list_price, l.pct, l.seen_at FROM shop_log l "
                             "JOIN shop_items i ON i.id = l.item_id ORDER BY l.id"),
        }


def _wish(con, cd_id, w):
    con.execute("INSERT OR IGNORE INTO wishlist(cd_id, max_price, added_at) VALUES (?, ?, ?)",
                (cd_id, w.get("max_price") or 0, w.get("added_at") or db.now()))
    for link in w.get("links") or []:
        con.execute("INSERT OR IGNORE INTO wish_links(cd_id, store, url) VALUES (?, ?, ?)",
                    (cd_id, link["store"], link["url"]))


def _price(con, cd_id, p):
    """Add one price the phone saw, once (prices from both sides make one history)."""
    if con.execute("SELECT 1 FROM price_log WHERE cd_id = ? AND store = ? AND seen_at = ?",
                   (cd_id, p["store"], p.get("seen_at"))).fetchone():
        return 0
    con.execute("INSERT INTO price_log(cd_id, store, price, list_price, pct, seen_at) VALUES (?,?,?,?,?,?)",
                (cd_id, p["store"], p["price"], p.get("list_price"), p.get("pct") or 0, p.get("seen_at")))
    return 1


# ---------------------------------------------------------------- review

def reviews(status="pending", device_id=None):
    """CDs added on phones (or on one phone), with how each compares to the library (the same check
    as + Add CD's preview)."""
    with db._lock:
        rows = _con().execute("SELECT * FROM mobile_review WHERE status = ? AND (? IS NULL OR device = ?) ORDER BY id",
                              (status, device_id, device_id)).fetchall()
    names = {d["id"]: d["name"] for d in devices()}
    out = []
    for r in rows:
        record = json.loads(r["record"])
        out.append({"id": r["id"], "device": names.get(r["device"], "A phone"), "ref": r["ref"],
                    "record": record, "user": json.loads(r["user"]), "received_at": r["received_at"],
                    "status": r["status"], "cd_id": r["cd_id"],
                    "compare": library.compare(record, prose=False) if status == "pending" else None})
    return out


def decide(review_id, accept):
    """Accept (import it, then lay the phone's own fields, wishlist entry and prices on top) or reject."""
    with db._lock:
        row = _con().execute("SELECT * FROM mobile_review WHERE id = ?", (int(review_id),)).fetchone()
    if not row:
        raise ValueError("No such review")
    if row["status"] != "pending":
        return {"status": row["status"], "cd_id": row["cd_id"]}
    cd_id = None
    if accept:
        _, cd_id = library.save_record(json.loads(row["record"]))
        user = {f: v for f, v in json.loads(row["user"]).items() if f in PHONE_EDITABLE and v not in (None, "", [])}
        if user:
            db.update_cd(cd_id, user)
        extras = json.loads(row["extras"] or "{}")
        with db.transaction():
            con = _con()
            pricewatch._con()
            if extras.get("wish"):
                _wish(con, cd_id, extras["wish"])
            for p in extras.get("prices") or []:
                _price(con, cd_id, p)
    status = "accepted" if accept else "rejected"
    with db.transaction():
        con = _con()
        con.execute("UPDATE mobile_review SET status = ?, cd_id = ?, decided_at = ? WHERE id = ?",
                    (status, cd_id, db.now(), row["id"]))
    return {"status": status, "cd_id": cd_id}


def decisions(device_id):
    """What became of the CDs this phone added: accepted ones come back in the index, rejected ones go."""
    with db._lock:
        rows = _con().execute("SELECT ref, status, cd_id FROM mobile_review WHERE device = ? AND status != 'pending'",
                              (device_id,)).fetchall()
    return [{"ref": r[0], "status": r[1], "pc_id": r[2]} for r in rows]


# ---------------------------------------------------------------- finding the PC on home Wi-Fi

def lan_addresses():
    """This PC's address(es) on the local network, for the Phone page."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))         # picks the outgoing interface; nothing is sent
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith("127."):
                found.append(ip)
    except OSError:
        pass
    return found


_discovery = {"started": False}


def start_discovery(port):
    """Answer the phone's 'are you there?' broadcast on home Wi-Fi with this PC's name and port.

    port is a number, or a function giving the current port (None: stay quiet for now)."""
    current = port if callable(port) else (lambda: port)
    with _lock:
        _discovery["current"] = current
        if _discovery["started"]:
            return
        _discovery["started"] = True

    def serve():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("", DISCOVERY_PORT))
            except OSError:
                return                                  # another copy is answering already
            while True:
                try:
                    data, addr = s.recvfrom(256)
                except OSError:
                    return
                now = _discovery["current"]()
                if data.strip() == DISCOVERY_ASK and now:
                    s.sendto(json.dumps({"app": "otome", "name": socket.gethostname(), "port": now}).encode(), addr)
    threading.Thread(target=serve, daemon=True, name="mobile-discovery").start()


# ---------------------------------------------------------------- the iPhone version's shopping calls

def _web_wish_item(item):
    """A Wishlist row as the phone screens show it (phone/api.py _wish_item), with the PC's ids."""
    import importers
    found = db.get_cd(item["cd_id"])
    item["cover_url"] = found and found.get("cover_url")
    item["pc_id"] = item["cd_id"]

    def name(store):
        src = importers.SOURCES.get(store)
        return src.name if src else store
    for row in [*item["links"], *item["history"], item.get("best") or {}]:
        if row.get("store"):
            row["store_name"] = name(row["store"])
    return item


def web_shop(action, data, method):
    """What the iPhone version asks this PC to do at home, since Safari can't read shop sites itself:
    the Wishlist and Shopping list with their price checks, and the second-hand search."""
    from core import secondhand
    post = method == "POST"
    if action == "wishlist":
        out = pricewatch.listing()
        out["items"] = [_web_wish_item(i) for i in out["items"]]
        return out
    if action == "refresh-wish" and post:
        return _web_wish_item(pricewatch.refresh(int(data["id"])))
    if action == "shopping":
        return shopping.listing()
    if action == "refresh-shop" and post:
        return shopping.refresh(int(data["id"]))
    if action == "shop-add" and post:
        return shopping.add(str(data.get("text") or ""))
    if action == "shop-remove" and post:
        shopping.remove(int(data["id"]))
        return shopping.listing()
    if action == "secondhand" and post:
        query, vas = str(data.get("query") or ""), []
        if data.get("cd_id"):
            found = db.get_cd(int(data["cd_id"]))
            if not found:
                raise ValueError("That CD isn't in the library any more")
            query, vas = found["title"], [v["name"] for v in found.get("voice_actors") or [] if v.get("name")]
        return secondhand.search(query, vas, force=bool(data.get("force")))
    raise ValueError("Unknown shopping call")
