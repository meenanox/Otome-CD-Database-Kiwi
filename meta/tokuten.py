"""Game tokuten tracker behind the Tokuten tab, plus "Obtained" ticks for a CD's own bonuses.

Game tokuten (特典ドラマ) are the drama CDs that come with a game's pre-order or
limited edition. Each entry is one tokuten drama: the game it belongs to
(optionally linked to VNDB, which also supplies the cover and official page),
the edition or store it came with, whether you have it or want it, and the
library CD that holds its audio so it can be played from the Player. Entries
live in their own table, separate from CDs, so a tokuten can be tracked before
you own a copy; deleting a linked CD just unlinks it.

Only game tokuten belong on that tab. The store bonuses listed on a CD (DLsite,
shop and situation-CD tokuten) stay on the CD's page, where each can be ticked
"Obtained" (see obtained / set_obtained).
"""
import hashlib
import io
import os
import re
import threading
import unicodedata

from core import db

STATUSES = ("have", "want", "")
TOKUTEN_RE = re.compile(r"特典|tokuten", re.I)
BUNDLED_RE = re.compile(r"(購入|限定|DL|達成|共通|\+[^)）]*)特典|特典[^】」』)）]{0,12}(付|つき|追加)", re.I)
VNDB_ID = re.compile(r"^v\d+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS game_tokuten (
    id              INTEGER PRIMARY KEY,
    vndb_id         TEXT NOT NULL DEFAULT '',      -- v1234; '' = a game not on VNDB
    game_title      TEXT NOT NULL,
    game_title_jp   TEXT NOT NULL DEFAULT '',
    game_released   TEXT NOT NULL DEFAULT '',
    game_image      TEXT NOT NULL DEFAULT '',      -- VNDB cover thumbnail
    game_nsfw       INTEGER NOT NULL DEFAULT 0,
    brand           TEXT NOT NULL DEFAULT '',
    official_url    TEXT NOT NULL DEFAULT '',
    edition         TEXT NOT NULL DEFAULT '',      -- 初回限定版, a platform release…
    store           TEXT NOT NULL DEFAULT '',      -- store-exclusive bonus, if any
    title           TEXT NOT NULL,                 -- the tokuten drama itself
    status          TEXT NOT NULL DEFAULT 'want',  -- have | want | '' (not marked)
    cd_id           INTEGER REFERENCES cds(id) ON DELETE SET NULL,
    note            TEXT NOT NULL DEFAULT '',
    added_at        TEXT,
    folder          TEXT NOT NULL DEFAULT ''       -- folder on this PC the tokuten was imported from
);
CREATE INDEX IF NOT EXISTS ix_game_tokuten_game ON game_tokuten(vndb_id, game_title);

-- the "Obtained" ticks on a CD's own store bonuses (DLsite, shop and situation-CD tokuten); kept apart from
-- the CD record so re-importing it never wipes them
CREATE TABLE IF NOT EXISTS bonus_status (
    cd_id         INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    store         TEXT NOT NULL DEFAULT '',
    item          TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT '',
    tokuten_cd_id INTEGER REFERENCES cds(id) ON DELETE SET NULL,
    note          TEXT DEFAULT '',
    PRIMARY KEY (cd_id, store, item)
);
"""
TEXT_FIELDS = ("vndb_id", "game_title", "game_title_jp", "game_released", "game_image", "brand",
               "official_url", "edition", "store", "title", "note", "folder")


COVER_DIR = os.path.join(db.DATA_DIR, "tokuten_covers")     # kept apart from data/covers so Clean up covers leaves it be
COVER_URL = "/tokuten-cover/"
COVER_BOX = (360, 500)       # shown ~220px wide on the Tokuten cards; extra for sharp screens
MAX_DOWNLOAD = 3_000_000


def localize_image(url):
    """Download a remote game cover (VNDB) once and keep a tiny WebP of it (~3-6 KB) on this PC.
    Returns the local /tokuten-cover/… path, or the url unchanged when it can't be fetched right now."""
    if not url or not re.match(r"^https?://", url):
        return url
    name = hashlib.sha1((url + "|360").encode()).hexdigest()[:16] + ".webp"
    path = os.path.join(COVER_DIR, name)
    if os.path.exists(path):
        return COVER_URL + name
    try:
        import requests
        from PIL import Image
        r = requests.get(url, timeout=15, headers={"User-Agent": "OtomeCDBrowser/1.0"}, stream=True)
        r.raise_for_status()
        raw = r.raw.read(MAX_DOWNLOAD + 1, decode_content=True)
        if len(raw) > MAX_DOWNLOAD:
            return url
        img = Image.open(io.BytesIO(raw))
        img = img.convert("RGB")
        img.thumbnail(COVER_BOX)
        os.makedirs(COVER_DIR, exist_ok=True)
        img.save(path, "WEBP", quality=82, method=6)
    except Exception:       # offline, not an image, Pillow missing: keep the remote link and retry later
        return url
    return COVER_URL + name


def _localize_pending():
    """Fetch the cover of every entry still pointing at a remote image (runs in the background)."""
    with db._lock:
        rows = [(r["id"], r["game_image"]) for r in _con().execute("SELECT id, game_image FROM game_tokuten WHERE game_image LIKE 'http%'")]
    for i, url in dict.fromkeys(rows):
        local = localize_image(url)
        if local != url:
            with db._lock:
                con = _con()
                con.execute("UPDATE game_tokuten SET game_image = ? WHERE game_image = ?", (local, url))
                con.commit()


_pending = threading.Lock()


def _localize_in_background():
    if _pending.acquire(blocking=False):
        def run():
            try:
                _localize_pending()
            finally:
                _pending.release()
        threading.Thread(target=run, daemon=True).start()


def _con():
    con = db.db()
    con.executescript(SCHEMA)
    if "folder" not in {r[1] for r in con.execute("PRAGMA table_info(game_tokuten)")}:
        con.execute("ALTER TABLE game_tokuten ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
    return con


def is_tokuten_cd(cd):
    """A standalone tokuten CD: typed or tagged as one, or named like one. A bonus bundled into a normal
    release ("…特典付き", "(+ステラワース特典)", 購入特典) is not a CD of its own."""
    if any(TOKUTEN_RE.search(s or "") for s in [cd.get("cd_type"), *(cd.get("tags") or [])]):
        return True
    return any(TOKUTEN_RE.search(s or "") and not BUNDLED_RE.search(s)
               for s in [cd.get("title"), cd.get("title_jp"), cd.get("title_en")])


def _clean(data, partial=False):
    """Validated column values from a request body; with partial, only the keys that were sent."""
    out = {}
    for k in TEXT_FIELDS:
        if k in data or not partial:
            out[k] = str(data.get(k) or "").strip()
    if out.get("game_image"):
        out["game_image"] = localize_image(out["game_image"])
    if out.get("vndb_id") and not VNDB_ID.match(out["vndb_id"]):
        raise ValueError("That isn't a VNDB game id (like v1234).")
    if out.get("official_url") and not re.match(r"^https?://", out["official_url"]):
        raise ValueError("The official page must be a web link (https://…).")
    out["folder"] = out["folder"].strip('"') if "folder" in out else None
    if out["folder"] is None:
        del out["folder"]
    elif out["folder"] and not os.path.exists(out["folder"]):
        raise ValueError("That file or folder isn't there.")
    if "status" in data:
        if (data["status"] or "") not in STATUSES:
            raise ValueError("Status must be have, want or empty.")
        out["status"] = data["status"] or ""
    elif not partial:
        out["status"] = "want"
    if "game_nsfw" in data or not partial:
        out["game_nsfw"] = 1 if data.get("game_nsfw") else 0
    for k, label in (("game_title", "game"), ("title", "tokuten")):
        if k in out and not out[k]:
            raise ValueError(f"Which {label}?")
    return out


def _check_cd(con, cd_id):
    if cd_id is not None and not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
        raise ValueError("The linked CD isn't in the library.")


def _cd_id(data):
    v = data.get("cd_id")
    return int(v) if v not in (None, "", False) else None


def listing():
    """Every game tokuten with its linked CD, plus the library CDs that look like tokuten CDs."""
    cds = db.list_cds()
    # a tokuten's own CD is usually hidden (made by transcription_cd), so look those up too
    by_id = {c["id"]: c for c in cds + db.list_cds(hidden=True)}
    with db._lock:
        rows = [dict(r) for r in _con().execute("SELECT * FROM game_tokuten ORDER BY game_title COLLATE NOCASE, edition, title")]
    linked = set()
    for r in rows:
        cd = by_id.get(r["cd_id"])
        r["game_nsfw"] = bool(r["game_nsfw"])
        r["folder_ok"] = bool(r["folder"] and os.path.exists(r["folder"]))
        r["cd_title"] = cd["title"] if cd else None
        r["cd_cover_path"] = cd.get("cover_path") if cd else None
        r["cd_audio"] = bool(cd and (cd.get("audio_dir") or cd.get("local_path")))
        if cd:
            linked.add(cd["id"])
    library = [{"id": c["id"], "title": c["title"], "owned": c.get("owned"),
                "audio": bool(c.get("audio_dir") or c.get("local_path")), "linked": c["id"] in linked}
               for c in cds if is_tokuten_cd(c)]
    games = {(r["vndb_id"] or r["game_title"].lower()) for r in rows}
    if any(r["game_image"].startswith("http") for r in rows):
        _localize_in_background()
    return {"entries": rows, "library_cds": library,
            "counts": {"total": len(rows), "games": len(games), "have": sum(r["status"] == "have" for r in rows),
                       "want": sum(r["status"] == "want" for r in rows)}}


def _twin(con, vals):
    """The entry already on the list for this very tokuten: same game, name, store, edition and folder.

    Adding the same bonus twice is usually a slip rather than a wish — most often because the new row is hidden by a
    status filter ("Have" showing while the addition is a "Want"), so the button seems to do nothing and gets pressed
    again. The existing row comes back marked duplicate instead of a second copy being stored."""
    if vals.get("vndb_id"):
        sql, args = "SELECT * FROM game_tokuten WHERE vndb_id = ?", (vals["vndb_id"],)
    else:
        sql, args = ("SELECT * FROM game_tokuten WHERE vndb_id = '' AND lower(game_title) = lower(?)",
                     (vals["game_title"],))
    key = _key(vals["title"])
    for r in con.execute(sql, args):
        if _key(r["title"]) == key and all((r[f] or "").strip() == (vals.get(f) or "").strip()
                                           for f in ("store", "edition", "folder")):
            return dict(r)
    return None


def add(data):
    """Create one game tokuten entry; returns the stored row. An identical one already on the list comes back with
    duplicate=True instead of being stored twice (see _twin)."""
    vals = _clean(data)
    cd_id = _cd_id(data)
    with db._lock:
        con = _con()
        _check_cd(con, cd_id)
        twin = _twin(con, vals)
        if twin:
            twin["duplicate"] = True
            return twin
        cur = con.execute(
            f"INSERT INTO game_tokuten({', '.join(vals)}, cd_id, added_at) VALUES ({', '.join('?' * len(vals))}, ?, ?)",
            [*vals.values(), cd_id, db.now()])
        con.commit()
        return dict(con.execute("SELECT * FROM game_tokuten WHERE id = ?", (cur.lastrowid,)).fetchone())


def _has_audio(path):
    return any(os.path.splitext(f)[1].lower() in AUDIO_EXT for _, _, fns in os.walk(path) for f in fns)


def _audio_files(path):
    return [os.path.join(dp, f) for dp, dns, fns in os.walk(path) for f in sorted(fns)
            if os.path.splitext(f)[1].lower() in AUDIO_EXT]


STORE_BEFORE = re.compile(r"[」』]\s*([^「」『』]+?)\s*特典")      # 「Game」ebten•WonderGOO 特典ドラマCD…


def _store_of(text):
    m = STORE_BEFORE.search(text) or STORE_RE.search(text)
    return (m.group(1) if m and m.re is STORE_BEFORE else m.group(0)).strip() if m else ""


def _title_of(text, game):
    """The tokuten's own name: its last 「quoted」 / 『quoted』 title, else the name minus the game's name."""
    quoted = QUOTED.findall(text)
    if quoted:
        return quoted[-1].strip()
    return (text[len(game):] if game and text.startswith(game) else text).strip(" 　-_:：.") or text


def _game_guess(names, path):
    """The game the names speak of: the 「quoted」 name most of them start with, else the words they all share when
    that reads like the picked folder's name, else the folder's name."""
    lead = re.findall(r"^[「『]([^」』]+)[」』]", "\n".join(names), re.M)
    if lead:
        return max(set(lead), key=lead.count)
    game = os.path.basename(path)
    words = [n.split() for n in names]
    n = 0
    while len(names) > 1 and all(len(w) > n for w in words) and len({w[n] for w in words}) == 1:
        n += 1
    norm = lambda t: re.sub(r"\W+", "", t).lower()
    for k in range(n, 0, -1):
        if norm(" ".join(words[0][:k])) == norm(game):
            return " ".join(words[0][:k])
    return game


def _key(title):
    """A title as comparable text: composed (ク + ゙ = グ), without spaces or punctuation."""
    return re.sub(r"\W+", "", unicodedata.normalize("NFKC", title)).lower()


def _has_subs(p):
    """A subtitle file beside this audio file (same name), or anywhere inside this folder."""
    if os.path.isfile(p):
        stem = os.path.splitext(p)[0]
        return any(os.path.exists(stem + e) for e in (".srt", ".ja.srt", ".vtt", ".lrc"))
    return any(f.lower().endswith((".srt", ".vtt", ".lrc")) for _, _, fns in os.walk(p) for f in fns)


def scan_folder(path):
    """Tokuten found by reading every audio file under a folder. A loose audio file is one tokuten (named after its
    store or bonus); a sub-folder is one tokuten, however many tracks it has, unless it's a store's bundle of
    separately named files (特典 in the folder name, no 「title」) where each file is its own.
    Returns {path, game_guess, items: [{path, title, store, tracks, imported}]}; path is a folder or a single file."""
    path = os.path.abspath((path or "").strip().strip('"'))
    if not os.path.isdir(path):
        raise ValueError("That folder isn't there.")
    units = []                                  # (path, name used for the title, store hint, track count)
    for entry in sorted(os.listdir(path), key=str.lower):
        full = os.path.join(path, entry)
        stem = os.path.splitext(entry)[0].strip()
        if os.path.isfile(full):
            if os.path.splitext(entry)[1].lower() in AUDIO_EXT:
                units.append((full, stem, "", 1))
        elif os.path.isdir(full):
            files = _audio_files(full)
            if not files:
                continue
            if len(files) > 1 and "特典" in entry and not QUOTED.search(entry):
                units += [(f, os.path.splitext(os.path.basename(f))[0].strip(), _store_of(entry), 1) for f in files]
            else:
                units.append((full, entry, "", len(files)))
    if not units:
        raise ValueError("No audio files in that folder.")
    with db._lock:
        done = {r["folder"] for r in _con().execute("SELECT folder FROM game_tokuten WHERE folder != ''")}
    game = _game_guess([u[1] for u in units], path)
    items = [{"path": p, "title": _title_of(name, game), "store": _store_of(name) or hint, "tracks": n,
              "imported": p in done, "subs": _has_subs(p)} for p, name, hint, n in units]
    best = {}                       # the same tokuten in two copies (an mp3 and a wav): keep the one with subtitles
    for it in items:
        k = _key(it["title"])
        if k not in best or (it["subs"] and not best[k]["subs"]):
            best[k] = it
    for it in items:
        it["dup"] = best[_key(it["title"])] is not it
    return {"path": path, "game_guess": game, "items": items}


def add_folders(data):
    """Add one tokuten per picked folder for the game in data (have, unless data says otherwise); returns the number
    added and their ids (so the caller can show them). A folder already on the list is not added twice."""
    picks = data.get("items") or []
    if not picks:
        raise ValueError("Pick at least one folder.")
    base = dict(data, status=data.get("status") or "have")
    ids = []
    for it in picks:
        folder = os.path.abspath(str(it.get("path") or ""))
        if not os.path.exists(folder):
            raise ValueError(f"Not found: {folder}")
        row = add(dict(base, title=it.get("title") or os.path.basename(folder), store=it.get("store") or "",
                       edition=it.get("edition") or "", folder=folder))
        if not row.get("duplicate"):
            ids.append(row["id"])
    return {"added": len(ids), "ids": ids}


def vndb_ids_for_cd(cd_id):
    """The VNDB games of the tokuten entries whose audio this CD holds."""
    rows = _con().execute("SELECT DISTINCT vndb_id FROM game_tokuten WHERE cd_id = ? AND vndb_id != ''", (cd_id,))
    return [r["vndb_id"] for r in rows]


def transcription_cd(entry_id):
    """The CD record that lets Player and Transcription work on a game tokuten's audio. It's made on first use,
    kept out of the library (hidden) and linked to the entry. A tokuten that is one file of a shared folder uses a
    CD for that folder, shared by its neighbours. Returns {cd, path}; path is the file to select, if it's one file."""
    with db._lock:
        row = _con().execute("SELECT * FROM game_tokuten WHERE id = ?", (entry_id,)).fetchone()
        if not row:
            raise ValueError("No such tokuten entry.")
        if not row["folder"]:
            raise ValueError("Add this tokuten's file path first.")
        if not os.path.exists(row["folder"]):
            raise ValueError("That file or folder isn't there any more.")
        one = os.path.isfile(row["folder"])
        audio_dir = os.path.dirname(row["folder"]) if one else row["folder"]
        cd = row["cd_id"] and db.get_cd(row["cd_id"])
        if not cd:
            cd = next((c for c in db.list_cds(hidden=True) if c.get("audio_dir") == audio_dir), None)
        if not cd:
            title = os.path.basename(audio_dir) if one else row["title"]
            cd_id = db.insert_cd({"title": title, "title_jp": title, "series": row["game_title"],
                                  "cd_type": "Tokuten (特典)", "owned": True, "audio_dir": audio_dir})
            db.set_hidden(cd_id, True)
            cd = db.get_cd(cd_id)
        if row["cd_id"] != cd["id"]:
            _con().execute("UPDATE game_tokuten SET cd_id = ? WHERE id = ?", (cd["id"], entry_id))
            _con().commit()
    return {"cd": cd, "path": os.path.basename(row["folder"]) if one else None}


def update(entry_id, data):
    """Change the fields that were sent (cd_id: null unlinks); returns the stored row."""
    vals = _clean(data, partial=True)
    if "cd_id" in data:
        vals["cd_id"] = _cd_id(data)
    with db._lock:
        con = _con()
        if not con.execute("SELECT 1 FROM game_tokuten WHERE id = ?", (entry_id,)).fetchone():
            raise ValueError("No such tokuten entry.")
        _check_cd(con, vals.get("cd_id"))
        if vals:
            con.execute(f"UPDATE game_tokuten SET {', '.join(k + ' = ?' for k in vals)} WHERE id = ?",
                        [*vals.values(), entry_id])
            con.commit()
        return dict(con.execute("SELECT * FROM game_tokuten WHERE id = ?", (entry_id,)).fetchone())


def delete(entry_id):
    """Remove the entry, and the hidden CD made for its folder; the audio files are left alone."""
    with db._lock:
        con = _con()
        row = con.execute("SELECT cd_id FROM game_tokuten WHERE id = ?", (entry_id,)).fetchone()
        con.execute("DELETE FROM game_tokuten WHERE id = ?", (entry_id,))
        con.commit()
        cd = row and row["cd_id"] and db.get_cd(row["cd_id"])
        if cd and cd["hidden"] and not con.execute("SELECT 1 FROM game_tokuten WHERE cd_id = ?", (cd["id"],)).fetchone():
            db.delete_cd(cd["id"])


def obtained(cd_id):
    """[[store, item], …] of this CD's bonuses ticked as obtained."""
    with db._lock:
        return [[r["store"], r["item"]] for r in
                _con().execute("SELECT store, item FROM bonus_status WHERE cd_id = ? AND status = 'have'", (cd_id,))]


def set_obtained(cd_id, store, item, flag):
    store, item = (store or "").strip(), (item or "").strip()
    if not item:
        raise ValueError("Which bonus?")
    with db._lock:
        con = _con()
        if not con.execute("SELECT 1 FROM cds WHERE id = ?", (cd_id,)).fetchone():
            raise ValueError("No such CD")
        con.execute("INSERT OR IGNORE INTO bonus_status(cd_id, store, item) VALUES (?, ?, ?)", (cd_id, store, item))
        con.execute("UPDATE bonus_status SET status = ? WHERE cd_id = ? AND store = ? AND item = ?",
                    ("have" if flag else "", cd_id, store, item))
        con.commit()
    return {"ok": True}


FOLDER_RE = re.compile(r"特典|tokuten|おまけ|オマケ|omake|bonus", re.I)
AUDIO_EXT = {".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".m4b", ".aac"}
QUOTED = re.compile(r"[「『“\"]([^」』”\"]+)[」』”\"]")


def _bonus_key(text):
    """The part of a bonus name that identifies it: its quoted title (特典CD「人形師」), else the whole text."""
    m = QUOTED.findall(text or "")
    return re.sub(r"\W+", "", (m[-1] if m else text or "")).lower()


def _folder_bonuses(audio_dir):
    """File stems of the audio inside 特典 / tokuten sub-folders of a CD's audio folder."""
    out = []
    for dp, dns, fns in os.walk(audio_dir):
        rel = os.path.relpath(dp, audio_dir)
        if rel == "." or not any(FOLDER_RE.search(part) for part in rel.split(os.sep)):
            continue
        out += [os.path.splitext(f)[0] for f in sorted(fns) if os.path.splitext(f)[1].lower() in AUDIO_EXT]
    return out


STORE_RE = re.compile(r"アニメイト|ステラワース|ステラプレイヤー|ポケットドラマ|ポケドラ|公式通販|ゲーマーズ|とらのあな|らぶカル|"
                      r"WonderGOO\s*\.?\s*ebten|WonderGOO|ebten|メロンブックス|HMV|タワー|ソフマップ|Amazon|楽天|DLsite|がるまに|Animate|Stellaworth|Gamers", re.I)


def _store_bonus(stem):
    """(store, item) when a file name reads like a shop's tokuten (アニメイト特典「籠の中」,
    ステラワース：特典CD「人形師」); None for plain bonus tracks and DL-count rewards."""
    if "特典" not in stem or not QUOTED.search(stem) or re.search(r"\d+\s*DL|SE\s*(無|なし)|_SE", stem, re.I):
        return None
    store = re.sub(r"限定$", "", re.split(r"[:：]|特典", stem, 1)[0].strip())
    return (store, stem) if STORE_RE.search(store) else None


def check_folders(apply=False):
    """Look in every library CD's audio folder for 特典 sub-folders and tick the CD's matching listed bonuses
    "Obtained" (matched by the 「quoted title」, else the whole name). Files that match no listed bonus are only
    reported, except store tokuten named like アニメイト特典「…」, which are added to the CD's bonuses and ticked.
    Such folders also hold plain bonus tracks of DLsite works, so those aren't added."""
    res = {"cds": 0, "ticked": 0, "added": 0, "already": 0, "unlisted": 0, "details": []}
    for cd in db.list_cds():
        ad = cd.get("audio_dir")
        if not ad or not os.path.isdir(ad):
            continue
        files = _folder_bonuses(ad)
        if not files:
            continue
        bonuses = [dict(b, items=list(b.get("items") or [])) for b in db.get_cd(cd["id"]).get("bonuses") or []]
        pairs = [(b.get("store") or "", i) for b in bonuses for i in b["items"]]
        have = {tuple(r) for r in obtained(cd["id"])}
        det = {"id": cd["id"], "title": cd["title"], "ticked": [], "added": [], "unlisted": []}
        for stem in files:
            key = _bonus_key(stem)
            hit = next((p for p in pairs if key and _bonus_key(p[1]) == key), None)
            new = None if hit or stem in det["added"] else _store_bonus(stem)
            if new:
                det["added"].append(stem)
                if apply:
                    grp = next((b for b in bonuses if b.get("store") == new[0]), None)
                    if not grp:
                        bonuses.append(grp := {"store": new[0], "items": []})
                    grp["items"].append(new[1])
                    db.update_cd(cd["id"], {"bonuses": bonuses})
                    set_obtained(cd["id"], *new, True)
            elif not hit:
                det["unlisted"].append(stem)
            elif hit in have:
                res["already"] += 1
            else:
                det["ticked"].append(hit[1])
                if apply:
                    set_obtained(cd["id"], hit[0], hit[1], True)
        res["ticked"] += len(det["ticked"])
        res["added"] += len(det["added"])
        res["unlisted"] += len(det["unlisted"])
        if det["ticked"] or det["added"]:
            res["cds"] += 1
            res["details"].append(det)
    return res
