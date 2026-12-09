"""SQLite storage for the Otome CD Collection.

Everything lives in data/collection.db; cover images in data/covers/.
"""
import json
import os
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime, timezone

from core import romaji, va_names

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The phone app (mobile/) points these at its own storage; on the PC they're never set.
DATA_DIR = os.environ.get("OTOME_DATA_DIR") or os.path.join(ROOT, "data")
COVERS_DIR = os.path.join(DATA_DIR, "covers")
JSON_DIR = os.environ.get("OTOME_JSON_DIR") or os.path.join(ROOT, "JSONS")  # scraped/raw JSON files
SCRAPE_COVERS_DIR = os.path.join(DATA_DIR, "scrape_covers")    # otomex_covers/, pokedora_covers/
DB_PATH = os.path.join(DATA_DIR, "collection.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cds (
    id              INTEGER PRIMARY KEY,
    title           TEXT NOT NULL,          -- romaji / display title
    title_jp        TEXT,
    title_romaji    TEXT,                   -- when the main title is Japanese (rukoji's page name)
    title_en        TEXT,
    release_date    TEXT,                   -- YYYY-MM-DD
    catalog_no      TEXT,
    jan             TEXT,
    label           TEXT,
    series          TEXT,
    series_jp       TEXT,
    series_order    REAL,
    subseries       TEXT,                   -- season / arc name typed by the user; blank = read from the title
    cd_type         TEXT,                   -- Situation CD, Drama CD, BLCD...
    scenario        TEXT,
    illustrator     TEXT,
    synopsis        TEXT,
    characters      TEXT,
    runtime         TEXT,                   -- "64:12"
    genres          TEXT DEFAULT '[]',      -- ["Comedy","Romance"]
    original_work   TEXT,                   -- what it's based on: Manga, Novel, Game…
    original_author TEXT,
    dummy_head      INTEGER,                -- 1 = recorded with a dummy-head mic
    credits         TEXT DEFAULT '[]',      -- other staff: [{role,name}]
    tracks         TEXT DEFAULT '[]',      -- [{no,title,duration}]
    bonuses         TEXT DEFAULT '[]',      -- [{store,items:[..]}]
    links           TEXT DEFAULT '[]',      -- [{label,url,note}]
    cover_url       TEXT,
    cover_path      TEXT,                   -- file name inside data/covers
    owned           INTEGER DEFAULT 0,
    favorite        INTEGER DEFAULT 0,      -- 1 = hearted
    hidden          INTEGER DEFAULT 0,      -- 1 = kept out of the library (backs a game tokuten folder)
    edited          TEXT DEFAULT '[]',      -- source fields you set yourself; a same-source re-import keeps them
    formats        TEXT DEFAULT '[]',      -- ["CD","WEB RIP"]
    rating          INTEGER DEFAULT 0,
    notes           TEXT DEFAULT '',
    translations    TEXT DEFAULT '{}',
    local_path      TEXT,                   -- folder (or file) on this PC, from Scan folder to add
    audio_dir       TEXT,                   -- folder with this CD's audio files
    glossary        TEXT,                   -- translator vocabulary, one 日本語=English per line
    tone_notes      TEXT,                   -- voice notes: how each speaker talks (one line per speaker)
    whisper_prompt  TEXT,                   -- names / pronouns line Whisper is shown before each window
    source         TEXT,                   -- importer key, e.g. rukoji
    source_id       TEXT,
    source_url      TEXT,
    source_checked  TEXT,
    added_at        TEXT,
    updated_at      TEXT,
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS ix_cds_series ON cds(series);
CREATE INDEX IF NOT EXISTS ix_cds_catalog ON cds(catalog_no);

CREATE TABLE IF NOT EXISTS voice_actors (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name_jp TEXT
);
CREATE TABLE IF NOT EXISTS cd_voice_actors (
    cd_id     INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    va_id     INTEGER NOT NULL REFERENCES voice_actors(id) ON DELETE CASCADE,
    character TEXT,
    credited_as TEXT,                       -- other name used on this CD (often R18), e.g. Hiiragi Santa
    position  INTEGER DEFAULT 0,
    PRIMARY KEY (cd_id, va_id)
);
CREATE TABLE IF NOT EXISTS va_aliases (      -- merges and pins from Maintenance > CV names
    alias        TEXT PRIMARY KEY COLLATE NOCASE,
    canonical_en TEXT NOT NULL,
    canonical_jp TEXT
);
CREATE TABLE IF NOT EXISTS ignored_codes (   -- deleted CDs that imports and scans must not bring back
    code       TEXT PRIMARY KEY,
    title      TEXT,
    reason     TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS tags (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- what is shown when there is no name in the chosen language
    key     TEXT,                                  -- language-free id: dlsite:070, genre:<text>; none for your own tags
    name_jp TEXT,
    name_en TEXT,
    kind    TEXT DEFAULT 'custom'                  -- system (Adult, BL…) | genre (from a source) | custom (yours)
);
CREATE TABLE IF NOT EXISTS cd_tags (
    cd_id  INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    origin TEXT DEFAULT 'user',                    -- user | source (replaced when a source is re-imported) | suggested
    PRIMARY KEY (cd_id, tag_id)
);
CREATE TABLE IF NOT EXISTS tag_rejections (      -- tag suggestions you turned down, never offered again for that CD
    cd_id INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    tag   TEXT NOT NULL,                           -- a genre key (dlsite:070) or "name:" + the tag's name, casefolded
    PRIMARY KEY (cd_id, tag)
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_tags_key ON tags(key);
"""

# Columns added after the first release; older databases get them on start-up.
ADDED_COLUMNS = (("cds", "title_romaji", "TEXT"), ("cds", "runtime", "TEXT"), ("cds", "genres", "TEXT DEFAULT '[]'"), ("cds", "original_work", "TEXT"),
                 ("cds", "original_author", "TEXT"), ("cds", "dummy_head", "INTEGER"),
                 ("cds", "credits", "TEXT DEFAULT '[]'"), ("cd_voice_actors", "credited_as", "TEXT"),
                 ("cds", "local_path", "TEXT"), ("cds", "glossary", "TEXT"), ("cds", "tone_notes", "TEXT"),
                 ("tags", "key", "TEXT"), ("tags", "name_jp", "TEXT"), ("tags", "name_en", "TEXT"),
                 ("tags", "kind", "TEXT DEFAULT 'custom'"), ("cd_tags", "origin", "TEXT DEFAULT 'user'"),
                 ("cds", "favorite", "INTEGER DEFAULT 0"), ("cds", "hidden", "INTEGER DEFAULT 0"),
                 ("cds", "edited", "TEXT DEFAULT '[]'"), ("cds", "whisper_prompt", "TEXT"), ("cds", "subseries", "TEXT"),
                 ("listen_state", "cont_hidden", "TEXT"))
# tags that mark what a CD is rather than describe it; the Type filter and importers use them
SYSTEM_TAGS = ("Adult", "All-Ages", "Music", "BL", "Otome", "Folder import")

JSON_FIELDS = ("tracks", "bonuses", "links", "formats", "translations", "genres", "credits", "edited")
# Fields that come from an online source. User fields (owned, rating, notes,
# formats, translations) are never overwritten by an import.
SOURCE_FIELDS = (
    "title", "title_jp", "title_romaji", "release_date", "catalog_no", "jan", "label",
    "series", "series_jp", "series_order", "cd_type", "scenario", "illustrator",
    "synopsis", "characters", "tracks", "bonuses", "links", "cover_url",
    "source_url", "runtime", "genres", "original_work", "original_author", "dummy_head", "credits",
)
USER_FIELDS = ("owned", "favorite", "formats", "rating", "notes", "title_en", "translations", "audio_dir",
               "glossary", "tone_notes", "whisper_prompt", "subseries")      # glossary: 日本語=English lines; tone_notes: voice notes, how each speaker talks
EDITABLE_FIELDS = SOURCE_FIELDS + USER_FIELDS

_lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect():
    os.makedirs(COVERS_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


_con = None


def db():
    global _con
    with _lock:
        if _con is None:
            _con = connect()
            for table, col, typ in ADDED_COLUMNS:
                have = {r[1] for r in _con.execute(f"PRAGMA table_info({table})")}
                if have and col not in have:
                    _con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            _con.executescript(SCHEMA)
            _repair_va_names(_con)
            _con.executemany("UPDATE tags SET kind = 'system' WHERE name = ? AND kind IS NOT 'genre'",
                             [(t,) for t in SYSTEM_TAGS])
            _backfill_genre_tags(_con)
            _fill_tag_counterparts(_con)
            cols = {r[1] for r in _con.execute("PRAGMA table_info(cds)")}
            if "audio_dir" not in cols:      # libraries made before transcription
                _con.execute("ALTER TABLE cds ADD COLUMN audio_dir TEXT")
            # folders linked by Scan folder to add also feed the Player / Transcription tabs
            _con.execute("UPDATE cds SET audio_dir = local_path WHERE audio_dir IS NULL AND local_path IS NOT NULL")
            _con.commit()
        return _con


def norm(s):
    """Loose key for matching titles across sources."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[\s\-‐‑–—―_・·.,:;!?~〜～∼⁓〰\"'()\[\]【】「」『』/]+", "", s)


JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")


def romaji_key(name):
    """Spelling-proof key for a romaji name: Kimura Ryohei = Kimura Ryouhei = Ryouhei Kimura."""
    words = []
    for w in unicodedata.normalize("NFKC", name or "").lower().split():
        w = re.sub(r"[^a-z]", "", w)
        w = re.sub(r"ou|oh(?![aeiou])|oo", "o", w)
        w = re.sub(r"uu", "u", w).replace("aa", "a").replace("ii", "i").replace("ee", "e")
        w = re.sub(r"m(?=[bp])", "n", w)
        if w:
            words.append(w)
    return " ".join(sorted(words))


def same_person(a, b):
    """Could two VA names be one person? A Japanese-only name can't be checked, so it's trusted."""
    if not a or not b or JAPANESE.search(a) or JAPANESE.search(b):
        return True
    return romaji_key(a) == romaji_key(b)


def norm_catalog(s):
    return re.sub(r"[\s\-]", "", (s or "").upper())


# ---------------------------------------------------------------- reading

def _row_to_cd(row):
    d = dict(row)
    for f in JSON_FIELDS:
        try:
            d[f] = json.loads(d.get(f) or ("{}" if f == "translations" else "[]"))
        except ValueError:
            d[f] = {} if f == "translations" else []
    d["owned"] = bool(d.get("owned"))
    d["favorite"] = bool(d.get("favorite"))
    d["hidden"] = bool(d.get("hidden"))
    return d


def _attach(cds):
    if not cds:
        return cds
    con = db()
    ids = [c["id"] for c in cds]
    marks = ",".join("?" * len(ids))
    vas, tags, items, en = {}, {}, {}, {}
    for r in con.execute(
        f"""SELECT cva.cd_id, va.id, va.name, va.name_jp, cva.character, cva.credited_as
            FROM cd_voice_actors cva JOIN voice_actors va ON va.id = cva.va_id
            WHERE cva.cd_id IN ({marks}) ORDER BY cva.position""", ids):
        va = {"id": r[1], "name": r[2], "name_jp": r[3], "character": r[4], "credited_as": r[5]}
        if r[1] not in en:      # romaji for EN mode and who a pen name belongs to (va_names.english)
            en[r[1]] = va_names.english(va)
        vas.setdefault(r[0], []).append({**va, **en[r[1]]})
    for r in con.execute(
        f"""SELECT ct.cd_id, t.id, t.name, t.key, t.name_jp, t.name_en, t.kind, ct.origin
            FROM cd_tags ct JOIN tags t ON t.id = ct.tag_id
            WHERE ct.cd_id IN ({marks}) ORDER BY t.name""", ids):
        items.setdefault(r[0], []).append({"id": r[1], "name": r[2], "key": r[3], "name_jp": r[4],
                                           "name_en": r[5], "kind": r[6] or "custom", "origin": r[7] or "user"})
        if r[6] != "genre":         # "tags" stays the plain list the Type filter and the edit form use
            tags.setdefault(r[0], []).append(r[2])
    for c in cds:
        c["voice_actors"] = vas.get(c["id"], [])
        # romaji readings for the JP / EN switch, when a title, series or label is only in Japanese;
        # the CD's cast are spelled as the cast list has them (core/romaji.py)
        cast = tuple((jp, v["name_en"]) for v in c["voice_actors"] if v.get("name_en")
                     for jp in {v.get("name_jp"), v["name"]} if jp and JAPANESE.search(jp))
        for field, text in (("title_reading", c.get("title_jp") or c.get("title")),
                            ("series_reading", c.get("series_jp") or c.get("series")), ("label_reading", c.get("label"))):
            reading = romaji.title(text, cast if field == "title_reading" else ())
            if reading:
                c[field] = reading
        c["tags"] = tags.get(c["id"], [])
        c["tag_items"] = items.get(c["id"], [])
    return cds


def list_cds(hidden=False):
    """The library's CDs; hidden=True lists instead the CDs kept out of it (backing a game tokuten's folder)."""
    with _lock:
        rows = db().execute("SELECT * FROM cds WHERE COALESCE(hidden, 0) = ? ORDER BY title COLLATE NOCASE",
                            (1 if hidden else 0,)).fetchall()
        return _attach([_row_to_cd(r) for r in rows])


def get_cd(cd_id):
    with _lock:
        row = db().execute("SELECT * FROM cds WHERE id = ?", (cd_id,)).fetchone()
        return _attach([_row_to_cd(row)])[0] if row else None


def stats():
    with _lock:
        r = db().execute("SELECT COUNT(*), COALESCE(SUM(owned),0) FROM cds WHERE COALESCE(hidden, 0) = 0").fetchone()
        return {"total": r[0], "owned": r[1]}


def find_existing(record):
    """Find the library CD matching an imported record.

    Order: same source+id, then catalogue number, then Japanese/romaji title. A title that
    matches once the shop's decorations are stripped ("(CV：…)", "★特典付") counts too, so the
    label's own page fills in a CD a shop added instead of adding a second copy.
    A title match with another catalogue number is another edition or volume, not this CD.
    """
    with _lock:
        con = db()
        if record.get("source") and record.get("source_id"):
            row = con.execute("SELECT id FROM cds WHERE source = ? AND source_id = ?",
                              (record["source"], str(record["source_id"]))).fetchone()
            if row:
                return row[0]
        by_catalog, by_title, by_loose = _existing_index(con)
        cat = norm_catalog(record.get("catalog_no"))
        if cat and cat in by_catalog:
            return by_catalog[cat]
        def _hits(index, keys):
            return [(pos, cd_id) for k in keys for pos, cd_id, theirs in index.get(k, ())
                    # KDSD-881 vs KDSD-882; KDSD-881~2 vs KDSD-881 is still one set
                    if not (cat and theirs and not (theirs.startswith(cat) or cat.startswith(theirs)))]
        hits = _hits(by_title, {k for k in (norm(record.get("title_jp")), norm(record.get("title"))) if k})
        if not hits:
            hits = _hits(by_loose, {k for k in (shop_title_key(record.get("title_jp")),
                                                shop_title_key(record.get("title"))) if k})
        return min(hits)[1] if hits else None


_DECOR = re.compile(r"[★☆♪♫♡♥♦◆◇●○■□▲△▽▼※]")
_CV_TAG = re.compile(r"[(（]?\bCV\s*[.:．：]\s*[^\s,、/)）]+[)）]?", re.I)


def shop_title_key(title):
    """A title as a shop writes it, without what shops add: "おとどけカレシ Cherish Vol.3
    真田一虎(CV：寺島拓篤)★特典付" and the label's "…真田一虎" are the same CD."""
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(r"【[^】]*】", " ", t)
    t = re.sub(r"[★☆]\s*特典付?", " ", t)
    t = _CV_TAG.sub(" ", t)
    return norm(_DECOR.sub(" ", t))


_existing = {"con": None, "stamp": None, "index": None}


def _existing_index(con):
    """find_existing's view of the library: ({catalogue no. key: cd id}, {title key: [(row order, cd id,
    catalogue no. key)]}). Rebuilt only after the library database changed (by this app or anything else),
    so matching many records against the library reads it once, not once per record. Call with _lock held."""
    stamp = (con.total_changes, con.execute("PRAGMA data_version").fetchone()[0])
    if _existing["con"] is con and _existing["stamp"] == stamp:
        return _existing["index"]
    by_catalog, by_title, by_loose = {}, {}, {}
    for cd_id, catalog_no in con.execute("SELECT id, catalog_no FROM cds WHERE catalog_no IS NOT NULL").fetchall():
        by_catalog.setdefault(norm_catalog(catalog_no), cd_id)
    for pos, (cd_id, title, title_jp, catalog_no) in enumerate(
            con.execute("SELECT id, title, title_jp, catalog_no FROM cds").fetchall()):
        theirs = norm_catalog(catalog_no)
        for k in {norm(title), norm(title_jp)} - {""}:
            by_title.setdefault(k, []).append((pos, cd_id, theirs))
        for k in {shop_title_key(title), shop_title_key(title_jp)} - {""}:
            if len(k) >= 6:         # "ドラマCD" alone is too short to say two CDs are one
                by_loose.setdefault(k, []).append((pos, cd_id, theirs))
    _existing.update(con=con, stamp=stamp, index=(by_catalog, by_title, by_loose))
    return _existing["index"]


# ---------------------------------------------------------------- writing

def canonical_va_name(con, name, name_jp=None):
    """Spelling the user settled on for this voice actor (Maintenance > CV names merges and pins)."""
    row = con.execute("SELECT canonical_en FROM va_aliases WHERE alias = ?", (name,)).fetchone()
    if row:
        name = row[0]
    jp = (name_jp or "").replace(" ", "")
    if jp:      # a pin (alias == canonical) wins over whatever romanization the source used
        row = con.execute("SELECT canonical_en FROM va_aliases WHERE canonical_jp = ? AND alias = canonical_en",
                          (jp,)).fetchone()
        if row:
            name = row[0]
    return name


def _set_relations(con, cd_id, voice_actors=None, tags=None, genre_tags=None):
    if voice_actors is not None:
        con.execute("DELETE FROM cd_voice_actors WHERE cd_id = ?", (cd_id,))
        for pos, va in enumerate(voice_actors):
            resolved = va_names.resolve(va)         # aliases and known Japanese names
            known = resolved is not va
            va = resolved
            name = (va.get("name") or "").strip()
            if not name:
                continue
            name = canonical_va_name(con, name, va.get("name_jp"))
            name_jp = (va.get("name_jp") or "").replace(" ", "") or None
            # someone else already has this Japanese name: only the same person (Ono Yuki / Ono Yuuki)
            # may join them; a mismatched pair from a source (Satou Takuya / 堀内賢雄) must not
            owner = con.execute("SELECT id, name FROM voice_actors WHERE name_jp = ?",
                                (name_jp,)).fetchone() if name_jp else None
            if owner and not same_person(name, owner[1]):
                name_jp, owner = None, None
            row = con.execute("SELECT id, name_jp FROM voice_actors WHERE name = ?", (name,)).fetchone()
            if not row and owner:
                row = (owner[0], name_jp)
            if row:
                va_id = row[0]
                if name_jp and (not row[1] or (known and row[1] != name_jp)):
                    con.execute("UPDATE voice_actors SET name_jp = ? WHERE id = ?", (name_jp, va_id))
            else:
                va_id = con.execute("INSERT INTO voice_actors(name, name_jp) VALUES (?, ?)",
                                    (name, name_jp)).lastrowid
            con.execute("INSERT OR IGNORE INTO cd_voice_actors(cd_id, va_id, character, credited_as, position)"
                        " VALUES (?,?,?,?,?)", (cd_id, va_id, va.get("character"), va.get("credited_as"), pos))
    if tags is not None:                # your tags and the type marks; genre tags are managed below
        # tags that stay keep where they came from (an accepted suggestion stays marked as one)
        kept = {r[0].casefold(): r[1] for r in con.execute(
            "SELECT t.name, ct.origin FROM cd_tags ct JOIN tags t ON t.id = ct.tag_id WHERE ct.cd_id = ? AND t.kind IS NOT 'genre'",
            (cd_id,))}
        con.execute("DELETE FROM cd_tags WHERE cd_id = ? AND tag_id IN (SELECT id FROM tags WHERE kind IS NOT 'genre')",
                    (cd_id,))
        for t in tags:
            t = (t or "").strip()
            if not t:
                continue
            row = con.execute("SELECT id FROM tags WHERE name = ?", (t,)).fetchone()
            tag_id = row[0] if row else con.execute(
                "INSERT INTO tags(name, kind) VALUES (?, ?)", (t, "system" if t in SYSTEM_TAGS else "custom")).lastrowid
            con.execute("INSERT OR IGNORE INTO cd_tags(cd_id, tag_id, origin) VALUES (?, ?, ?)",
                        (cd_id, tag_id, kept.get(t.casefold(), "user")))
    if genre_tags is not None:
        _set_genre_tags(con, cd_id, genre_tags)
    if tags is not None or genre_tags is not None:
        _fill_tag_counterparts(con)


def _genre_items(data):
    """Genre tag items to save with a CD: the source's own, else made from its genre text; None = leave as is."""
    if data.get("genre_tags") is not None:
        return data["genre_tags"]
    if data.get("genres") is not None:
        from core import genre_tags
        return [genre_tags.from_name(g) for g in data["genres"] if isinstance(g, str) and g.strip()]
    return None


def _genre_tag_id(con, item):
    """The tags row for a genre item {key, name_jp, name_en}, made or completed as needed."""
    jp, en = item.get("name_jp") or None, item.get("name_en") or None
    name = jp or en
    row = con.execute("SELECT id FROM tags WHERE key = ?", (item["key"],)).fetchone() or         con.execute("SELECT id FROM tags WHERE name = ? AND key IS NULL", (name,)).fetchone()   # adopt a tag typed by hand
    if row:
        con.execute("""UPDATE tags SET key = ?, kind = 'genre', name_jp = COALESCE(?, name_jp),
                       name_en = COALESCE(?, name_en) WHERE id = ?""", (item["key"], jp, en, row[0]))
        return row[0]
    clash = con.execute("SELECT 1 FROM tags WHERE name = ?", (name,)).fetchone()
    return con.execute("INSERT INTO tags(name, key, name_jp, name_en, kind) VALUES (?,?,?,?, 'genre')",
                       (f"{name} ({item['key']})" if clash else name, item["key"], jp, en)).lastrowid


def _set_genre_tags(con, cd_id, items):
    """Make a CD's source genre tags exactly `items`; ones you added yourself are left alone."""
    con.execute("DELETE FROM cd_tags WHERE cd_id = ? AND origin = 'source'", (cd_id,))
    for item in items:
        if item.get("key") and (item.get("name_jp") or item.get("name_en")):
            con.execute("INSERT OR IGNORE INTO cd_tags(cd_id, tag_id, origin) VALUES (?, ?, 'source')",
                        (cd_id, _genre_tag_id(con, item)))


def _backfill_genre_tags(con):
    """Libraries made before genre tags: turn each CD's saved genre text into tags."""
    from core import genre_tags
    todo = con.execute("""SELECT id, genres FROM cds WHERE genres IS NOT NULL AND genres != '[]'
                          AND id NOT IN (SELECT cd_id FROM cd_tags WHERE origin = 'source')""").fetchall()
    for cd_id, raw in todo:
        try:
            names = [g for g in json.loads(raw) if isinstance(g, str) and g.strip()]
        except ValueError:
            continue
        _set_genre_tags(con, cd_id, [genre_tags.from_name(g) for g in names])
    if todo:
        con.commit()


_tag_pairs = None


def _tag_pair_lookup():
    """{loose key: (english, japanese)} from JSONS/tag_translations.json, both spellings pointing at the pair."""
    global _tag_pairs
    if _tag_pairs is None:
        _tag_pairs = {}
        try:
            with open(os.path.join(JSON_DIR, "tag_translations.json"), encoding="utf-8") as f:
                for en, jp in json.load(f).get("pairs", []):
                    _tag_pairs.setdefault(norm(en), (en, jp))
                    _tag_pairs.setdefault(norm(jp), (en, jp))
        except (OSError, ValueError):
            pass
    return _tag_pairs


def _fill_tag_counterparts(con):
    """Give each tag the other language's name when the shipped list knows it (Adult <-> 大人), so the EN/JP
    switch swaps it. Only empty names are filled; names a source or you set are never changed."""
    lookup = _tag_pair_lookup()
    changed = False
    for tid, name, jp, en in con.execute("SELECT id, name, name_jp, name_en FROM tags WHERE name_jp IS NULL OR name_en IS NULL").fetchall():
        pair = next((lookup[k] for k in (norm(en), norm(jp), norm(name)) if k and k in lookup), None)
        if not pair:
            continue
        con.execute("UPDATE tags SET name_en = COALESCE(name_en, ?), name_jp = COALESCE(name_jp, ?) WHERE id = ?", (pair[0], pair[1], tid))
        changed = True
    if changed:
        con.commit()


def _repair_va_names(con):
    """Give voice actors the directory's Japanese name (fixes junk like '小野友樹|Aliases:…')."""
    if not va_names.directory():
        return
    for va_id, name, name_jp in con.execute("SELECT id, name, name_jp FROM voice_actors").fetchall():
        fixed = va_names.resolve({"name": name, "name_jp": name_jp})
        if fixed.get("name") == name and fixed.get("name_jp") != name_jp:
            con.execute("UPDATE voice_actors SET name_jp = ? WHERE id = ?", (fixed["name_jp"], va_id))


def _encode(field, value):
    if field in JSON_FIELDS:
        return json.dumps(value if value is not None else ([] if field != "translations" else {}),
                          ensure_ascii=False)
    if field in ("owned", "favorite"):
        return 1 if value else 0
    if field == "dummy_head":
        return 1 if value else None
    return value


def insert_cd(data):
    with _lock:
        con = db()
        fields = [f for f in EDITABLE_FIELDS if f in data]
        extra = ["source", "source_id", "cover_path", "source_checked", "local_path"]
        fields += [f for f in extra if f in data]
        ts = now()
        cols = fields + ["added_at", "updated_at"]
        vals = [_encode(f, data[f]) for f in fields] + [ts, ts]
        cd_id = con.execute(
            f"INSERT INTO cds({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals).lastrowid
        _set_relations(con, cd_id, data.get("voice_actors") or [], data.get("tags") or [], _genre_items(data))
        con.commit()
        return cd_id


def mark_edited(cd_id, fields):
    """Source fields you set yourself (in the edit form, or picked while merging or matching): a re-import from
    the CD's own source leaves them alone. "cover" and "voice_actors" count too."""
    fields = {f for f in fields if f}
    if not fields:
        return
    with _lock:
        con = db()
        row = con.execute("SELECT edited FROM cds WHERE id = ?", (cd_id,)).fetchone()
        if not row:
            return
        try:
            have = set(json.loads(row[0] or "[]"))
        except ValueError:
            have = set()
        if fields - have:
            con.execute("UPDATE cds SET edited = ? WHERE id = ?", (json.dumps(sorted(have | fields)), cd_id))
            con.commit()


def set_hidden(cd_id, flag):
    with _lock:
        con = db()
        con.execute("UPDATE cds SET hidden = ? WHERE id = ?", (1 if flag else 0, cd_id))
        con.commit()


def update_cd(cd_id, data):
    with _lock:
        con = db()
        fields = [f for f in EDITABLE_FIELDS + ("source", "source_id", "cover_path", "source_checked", "local_path")
                  if f in data]
        if fields:
            sets = ", ".join(f"{f} = ?" for f in fields)
            con.execute(f"UPDATE cds SET {sets}, updated_at = ? WHERE id = ?",
                        [_encode(f, data[f]) for f in fields] + [now(), cd_id])
        _set_relations(con, cd_id, data.get("voice_actors"), data.get("tags"), _genre_items(data))
        con.commit()


def _remove_unused_covers(con, names):
    for name in names:
        if not name or con.execute("SELECT 1 FROM cds WHERE cover_path = ?", (name,)).fetchone():
            continue
        p = os.path.join(COVERS_DIR, name)
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


# ---------------------------------------------------------------- ignored codes

def ignore_keys(record):
    """Ways an imported record or scanned folder can be recognised again after you delete it."""
    keys = set()
    if record.get("source") and record.get("source_id"):
        keys.add(f"src:{record['source']}:{record['source_id']}")
    if norm_catalog(record.get("catalog_no")):
        keys.add("cat:" + norm_catalog(record.get("catalog_no")))
    for f in ("local_path", "audio_dir"):
        if record.get(f):
            keys.add("path:" + os.path.normcase(os.path.abspath(record[f])))
    return keys


def is_ignored(record):
    keys = ignore_keys(record)
    if not keys:
        return False
    with _lock:
        marks = ",".join("?" * len(keys))
        return bool(db().execute(f"SELECT 1 FROM ignored_codes WHERE code IN ({marks})", list(keys)).fetchone())


def ignored_reasons(record):
    """Why this record is kept out: {"deleted"}, {"merged"}, both, or an empty set."""
    keys = ignore_keys(record)
    if not keys:
        return set()
    with _lock:
        marks = ",".join("?" * len(keys))
        return {r[0] for r in db().execute(f"SELECT reason FROM ignored_codes WHERE code IN ({marks})", list(keys))}


def unignore_merged(record):
    """A merged-away copy's folder turned out to be where the kept CD now lives: allow it again."""
    keys = ignore_keys(record)
    with _lock:
        con = db()
        con.executemany("DELETE FROM ignored_codes WHERE code = ? AND reason = 'merged'", [(k,) for k in keys])
        con.commit()


def list_ignored():
    with _lock:
        return [dict(r) for r in db().execute("SELECT * FROM ignored_codes ORDER BY created_at DESC")]


def unignore(code):
    with _lock:
        con = db()
        n = con.execute("DELETE FROM ignored_codes WHERE code = ?", (code,)).rowcount
        con.commit()
        return n > 0


_on_removed = []


def on_removed(fn):
    """Register fn(ids) to run when CDs leave the library (deleted or merged away), so memories kept by CD id
    elsewhere drop them instead of passing them on to a later CD."""
    _on_removed.append(fn)
    return fn


def _removed(ids):
    for fn in _on_removed:
        try:
            fn({int(i) for i in ids})
        except Exception:
            pass


def delete_cd(cd_id, ignore=False):
    """Delete a CD; with ignore=True imports and folder rescans won't bring it back."""
    with _lock:
        con = db()
        if ignore:
            cd = con.execute("SELECT * FROM cds WHERE id = ?", (cd_id,)).fetchone()
            if cd:
                ts = now()
                con.executemany("INSERT OR IGNORE INTO ignored_codes(code, title, reason, created_at) VALUES (?,?,?,?)",
                                [(k, cd["title"], "deleted", ts) for k in ignore_keys(dict(cd))])
        row = con.execute("SELECT cover_path FROM cds WHERE id = ?", (cd_id,)).fetchone()
        try:                        # what was written about it stays in the Diary (PC only: not on the phone)
            from core import diary
            diary.cd_deleted(con, cd_id)
        except ImportError:
            pass
        con.execute("DELETE FROM cds WHERE id = ?", (cd_id,))
        con.execute("DELETE FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)")
        con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM cd_tags)")
        con.commit()
        _remove_unused_covers(con, [row and row[0]])
    _removed([cd_id])


def merge_cds(keep_id, remove_ids, data):
    """Save the merged CD and remove the other copies, in one transaction."""
    with _lock:
        con = db()
        covers = [r[0] for r in con.execute(
            f"SELECT cover_path FROM cds WHERE id IN ({','.join('?' * (len(remove_ids) + 1))})",
            [keep_id, *remove_ids])]
        # the removed copies' folders and source entries, so a re-import doesn't bring them back as new CDs
        # (not their catalogue no., and nothing the kept CD itself still has)
        kept = ignore_keys({**dict(con.execute("SELECT * FROM cds WHERE id = ?", (keep_id,)).fetchone() or {}), **data})
        ts = now()
        gone = [(k, r["title"], "merged", ts)
                for r in con.execute(f"SELECT * FROM cds WHERE id IN ({','.join('?' * len(remove_ids))})", list(remove_ids))
                for k in ignore_keys(dict(r)) - kept if not k.startswith("cat:")]
        try:
            con.executemany("INSERT OR IGNORE INTO ignored_codes(code, title, reason, created_at) VALUES (?,?,?,?)", gone)
            # the removed copies' listening history moves to the kept CD before they go
            from core import listening
            listening.merge_into(con, keep_id, remove_ids)
            try:
                from core import diary
                diary.merge_into(con, keep_id, remove_ids)
            except ImportError:     # the phone has no core/diary.py
                pass
            # first, so the kept CD can take over a removed copy's (source, source_id)
            con.executemany("DELETE FROM cds WHERE id = ?", [(i,) for i in remove_ids])
            fields = [f for f in EDITABLE_FIELDS + ("source", "source_id", "source_url", "cover_path", "local_path") if f in data]
            fields = list(dict.fromkeys(fields))
            con.execute(f"UPDATE cds SET {', '.join(f'{f} = ?' for f in fields)}, updated_at = ? WHERE id = ?",
                        [_encode(f, data[f]) for f in fields] + [now(), keep_id])
            _set_relations(con, keep_id, data.get("voice_actors"), data.get("tags"), _genre_items(data))
            con.execute("DELETE FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)")
            con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM cd_tags)")
            con.commit()
        except Exception:
            con.rollback()
            raise
        _remove_unused_covers(con, covers)
    _removed(remove_ids)


def list_tags():
    """Every tag with how many CDs use it, for the tag picker and filters."""
    with _lock:
        rows = db().execute("""SELECT t.id, t.name, t.key, t.name_jp, t.name_en, t.kind, COUNT(ct.cd_id)
                               FROM tags t JOIN cd_tags ct ON ct.tag_id = t.id GROUP BY t.id ORDER BY t.name""").fetchall()
        return [{"id": r[0], "name": r[1], "key": r[2], "name_jp": r[3], "name_en": r[4],
                 "kind": r[5] or "custom", "count": r[6]} for r in rows]


def add_suggested_tags(cd_id, items):
    """Accepted tag suggestions: {"key", "name_jp", "name_en"} for a genre, {"name", "name_jp", "name_en"} for your own
    kind of tag (made when it's new). They're kept with origin 'suggested', which a re-import leaves alone."""
    with _lock:
        con = db()
        for item in items:
            if item.get("key"):
                if not (item.get("name_jp") or item.get("name_en")):
                    continue
                tag_id = _genre_tag_id(con, item)
            else:
                name = (item.get("name") or item.get("name_en") or item.get("name_jp") or "").strip()[:60]
                if not name:
                    continue
                row = con.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
                tag_id = row[0] if row else con.execute(
                    "INSERT INTO tags(name, name_jp, name_en, kind) VALUES (?, ?, ?, 'custom')",
                    (name, item.get("name_jp") or None, item.get("name_en") or None)).lastrowid
            con.execute("INSERT OR IGNORE INTO cd_tags(cd_id, tag_id, origin) VALUES (?, ?, 'suggested')", (cd_id, tag_id))
        con.execute("UPDATE cds SET updated_at = ? WHERE id = ?", (now(), cd_id))
        _fill_tag_counterparts(con)
        con.commit()


def remove_suggested_tag(cd_id, tag_id):
    """Undo an accepted suggestion; tags from a source or typed by you aren't touched here."""
    with _lock:
        con = db()
        con.execute("DELETE FROM cd_tags WHERE cd_id = ? AND tag_id = ? AND origin = 'suggested'", (cd_id, tag_id))
        con.commit()


def reject_tags(cd_id, keys):
    with _lock:
        con = db()
        con.executemany("INSERT OR IGNORE INTO tag_rejections(cd_id, tag) VALUES (?, ?)",
                        [(cd_id, k.casefold()) for k in keys if k])
        con.commit()


def tag_rejections(cd_id):
    with _lock:
        return {r[0] for r in db().execute("SELECT tag FROM tag_rejections WHERE cd_id = ?", (cd_id,))}
