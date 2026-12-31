"""SQLite storage for the Otome CD Collection.

Everything lives in data/collection.db; cover images in data/covers/.
"""
import json
import os
import re
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from core import facts, romaji, va_names

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC_DIR = os.path.join(ROOT, "src")
# Program files live under ROOT. Everything the user owns lives under LIBRARY_DIR, which the desktop
# app points at a folder beside the installed program; in browser mode it is the repo itself.
LIBRARY_DIR = os.environ.get("OTOME_LIBRARY_DIR") or ROOT
# The phone app (mobile/) points these at its own storage; on the PC they're never set.
DATA_DIR = os.environ.get("OTOME_DATA_DIR") or os.path.join(LIBRARY_DIR, "data")
COVERS_DIR = os.path.join(DATA_DIR, "covers")
JSON_DIR = os.environ.get("OTOME_JSON_DIR") or os.path.join(DATA_DIR, "JSONS")  # scraped/raw JSON files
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
    cd_type         TEXT,                   -- one of facts.KINDS: Situation CD, Drama CD...
    audience        TEXT,                   -- All-Ages | Adult; blank = not known
    scenario        TEXT,
    illustrator     TEXT,
    synopsis        TEXT,
    characters      TEXT,
    runtime         TEXT,                   -- as it was written: "64:12", "63:52 / ~62:00"
    runtime_s       INTEGER,                -- the same in seconds, made from runtime when it is saved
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
CREATE TABLE IF NOT EXISTS deleted_cds (         -- deleted CDs that can still be put back (delete_cds, restore_cds)
    cd_id      INTEGER PRIMARY KEY,
    title      TEXT,
    deleted_at TEXT NOT NULL,
    cover_path TEXT,                             -- the picture file stays as long as this row does
    data       TEXT NOT NULL                     -- everything restore_cds() needs (see _pack)
);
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
                 ("cds", "audience", "TEXT"), ("cds", "runtime_s", "INTEGER"),
                 ("listen_state", "cont_hidden", "TEXT"))
# tags that mark what a CD is rather than describe it. Adult and All-Ages are no tags: they become the audience (core/facts.py)
SYSTEM_TAGS = ("Music", "BL", "Otome", "Folder import")

JSON_FIELDS = ("tracks", "bonuses", "links", "formats", "translations", "genres", "credits", "edited")
# Fields that come from an online source. User fields (owned, rating, notes,
# formats, translations) are never overwritten by an import.
SOURCE_FIELDS = (
    "title", "title_jp", "title_romaji", "release_date", "catalog_no", "jan", "label",
    "series", "series_jp", "series_order", "cd_type", "audience", "scenario", "illustrator",
    "synopsis", "characters", "tracks", "bonuses", "links", "cover_url",
    "source_url", "runtime", "genres", "original_work", "original_author", "dummy_head", "credits",
)
USER_FIELDS = ("owned", "favorite", "formats", "rating", "notes", "title_en", "translations", "audio_dir",
               "glossary", "tone_notes", "whisper_prompt", "subseries")      # glossary: 日本語=English lines; tone_notes: voice notes, how each speaker talks
EDITABLE_FIELDS = SOURCE_FIELDS + USER_FIELDS

KEEP_DELETED_H = 24         # how long a deleted CD can be put back; the page offers Undo for a few seconds

_lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Connection(sqlite3.Connection):
    """The library's connection. It saves in one of two ways, so a failed save never leaves something behind for the
    next one to store: a single statement outside transaction() is saved at once, and everything done inside one is
    saved together when it ends. Nothing may end a transaction early, so commit() and the like refuse to."""

    def _refuse(self, what):
        if self.in_transaction:
            raise RuntimeError(f"{what} inside db.transaction(): it saves by itself when it ends")

    def commit(self):
        self._refuse("commit()")

    def rollback(self):
        self._refuse("rollback()")

    def __enter__(self):                    # sqlite3's `with con:` commits when it ends
        raise RuntimeError("use db.transaction()")

    def executescript(self, script):        # sqlite3's own version commits first
        self._refuse("executescript()")
        return super().executescript(script)


def connect():
    os.makedirs(COVERS_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None, factory=Connection)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


_con = None
_tx = {"depth": 0, "after": []}         # the transaction under way; only touched with _lock held
_ready = {"con": None, "scripts": set()}        # the tables other modules asked for, already made on this connection


def db():
    global _con
    with _lock:
        if _con is None:
            con = connect()
            try:
                _prepare(con)
            except BaseException:
                con.close()
                raise
            _con = con
        return _con


@contextmanager
def _atomic(con, savepoint=None):
    """Everything done on con inside this is saved together, or not at all when it raises."""
    con.execute(f"SAVEPOINT {savepoint}" if savepoint else "BEGIN IMMEDIATE")
    try:
        yield con
        con.execute(f"RELEASE {savepoint}" if savepoint else "COMMIT")
    except BaseException:
        if con.in_transaction:          # SQLite ends it by itself after some errors (a full disk)
            if savepoint:
                con.execute(f"ROLLBACK TO {savepoint}")
                con.execute(f"RELEASE {savepoint}")
            else:
                con.execute("ROLLBACK")
        raise


@contextmanager
def transaction():
    """The one way to change the library: `with db.transaction() as con:`. Holds the lock, saves when the block ends and
    undoes all of it when the block raises. One inside another belongs to the outer one: an inner failure that is caught
    undoes only the inner part, and nothing is stored before the outermost ends."""
    done = []
    with _lock:
        con, depth, waiting = db(), _tx["depth"], len(_tx["after"])
        _tx["depth"] += 1
        try:
            with _atomic(con, f"level{depth}" if depth else None):
                yield con
        except BaseException:
            del _tx["after"][waiting:]
            _forget()
            raise
        finally:
            _tx["depth"] -= 1
        if not depth:
            done, _tx["after"] = _tx["after"], []
    for fn in done:
        fn()


def after_commit(fn):
    """Run fn() once the transaction under way is really saved (right away without one): for what can't be undone, such
    as deleting a file or telling other modules."""
    with _lock:
        if _tx["depth"]:
            _tx["after"].append(fn)
            return
    fn()


def _forget():
    """What was remembered about the database may no longer be true (a rollback, a restored backup)."""
    _ready["con"] = _existing["con"] = None


def _statements(script):
    part = ""
    for line in script.splitlines(keepends=True):
        part += line
        if sqlite3.complete_statement(part):
            yield part
            part = ""
    if part.strip():
        yield part


def ensure_schema(script, upgrade=None):
    """The connection, with a module's own tables on it. upgrade(con) may add what older libraries lack. Both run once
    per connection, and safely inside a transaction."""
    with _lock:
        con = db()
        if _ready["con"] is not con:
            _ready.update(con=con, scripts=set())
        if script not in _ready["scripts"]:
            with transaction():
                for statement in _statements(script):
                    con.execute(statement)
                if upgrade:
                    upgrade(con)
            _ready["scripts"].add(script)
        return con


def replaced():
    """The database's contents were swapped for another's (a restored backup): bring those up to date too."""
    with _lock:
        _forget()
        _prepare(db())


def _prepare(con):
    """Make or update the library's tables."""
    with _atomic(con):
        for table, col, typ in ADDED_COLUMNS:
            have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
            if have and col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        for statement in _statements(SCHEMA):
            con.execute(statement)
        _repair_va_names(con)
        con.executemany("UPDATE tags SET kind = 'system' WHERE name = ? AND kind IS NOT 'genre'",
                        [(t,) for t in SYSTEM_TAGS])
        _backfill_genre_tags(con)
        _fill_tag_counterparts(con)
        cols = {r[1] for r in con.execute("PRAGMA table_info(cds)")}
        if "audio_dir" not in cols:      # libraries made before transcription
            con.execute("ALTER TABLE cds ADD COLUMN audio_dir TEXT")
        # folders linked by Scan folder to add also feed the Player / Transcription tabs
        con.execute("UPDATE cds SET audio_dir = local_path WHERE audio_dir IS NULL AND local_path IS NOT NULL")
        _settle_facts(con)


def _settle_facts(con, ids=None):
    """Audience, kind and length as real values (core/facts.py) for CDs saved before they were: a library or a backup
    from an older version, or a CD deleted back then and put back now. CDs that have them are left alone."""
    marks = "" if ids is None else f"IN ({','.join('?' * len(ids))})"
    tags = {}
    for cd_id, name in con.execute(f"""SELECT ct.cd_id, t.name FROM cd_tags ct JOIN tags t ON t.id = ct.tag_id
                                       WHERE t.kind IS NOT 'genre' {marks and f"AND ct.cd_id {marks}"} ORDER BY t.name""", ids or []):
        tags.setdefault(cd_id, []).append(name)
    retagged = False
    for cd_id, *old in con.execute(f"SELECT id, cd_type, audience, runtime, runtime_s FROM cds {marks and f'WHERE id {marks}'}",
                                   ids or []).fetchall():
        new = facts.tidy({"cd_type": old[0], "audience": facts.audience_of(old[1]), "runtime": old[2], "tags": tags.get(cd_id, [])})
        values = [new["cd_type"], new["audience"], new["runtime"], new["runtime_s"]]
        if values != old:
            con.execute("UPDATE cds SET cd_type = ?, audience = ?, runtime = ?, runtime_s = ? WHERE id = ?", [*values, cd_id])
        if new["tags"] != tags.get(cd_id, []):
            _set_tags(con, cd_id, new["tags"])
            retagged = True
    if retagged:
        _fill_tag_counterparts(con)


_MARKS = re.compile(r"[\s\-‐‑–—―_・·.,:;!?~〜～∼⁓〰\"'()\[\]【】「」『』/]+")


def norm(s):
    """Loose key for matching titles across sources."""
    if not s:
        return ""
    return _MARKS.sub("", unicodedata.normalize("NFKC", s).lower())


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
    d["length_s"] = facts.length(d)         # runtime_s, else the tracklist added up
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
            return min((catalog_no, cd_id) for cd_id, catalog_no in by_catalog[cat].items())[1]
        def _hits(index, keys):
            return [cd_id for k in keys for cd_id, theirs in index.get(k, {}).items()
                    # KDSD-881 vs KDSD-882; KDSD-881~2 vs KDSD-881 is still one set
                    if not (cat and theirs and not (theirs.startswith(cat) or cat.startswith(theirs)))]
        hits = _hits(by_title, {k for k in (norm(record.get("title_jp")), norm(record.get("title"))) if k})
        if not hits:
            hits = _hits(by_loose, {k for k in (shop_title_key(record.get("title_jp")),
                                                shop_title_key(record.get("title"))) if k})
        return min(hits) if hits else None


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


# find_existing's view of the library. index = ({catalogue no. key: {cd id: catalogue no.}},
# {title key: {cd id: catalogue no. key}}, the same by shop_title_key); keys = what each CD has in there
_existing = {"con": None, "version": None, "index": None, "keys": None}

# SQLite notes the CDs whose title or number changed, whoever changes them. All of it lives in the connection's own
# temporary space, never in the library file.
_WATCH = """
CREATE TEMP TABLE IF NOT EXISTS changed_cds (id INTEGER PRIMARY KEY);
CREATE TEMP TRIGGER IF NOT EXISTS changed_cds_new AFTER INSERT ON main.cds
    BEGIN INSERT OR IGNORE INTO changed_cds VALUES (new.id); END;
CREATE TEMP TRIGGER IF NOT EXISTS changed_cds_edit AFTER UPDATE OF id, title, title_jp, catalog_no ON main.cds
    BEGIN INSERT OR IGNORE INTO changed_cds VALUES (old.id), (new.id); END;
CREATE TEMP TRIGGER IF NOT EXISTS changed_cds_gone AFTER DELETE ON main.cds
    BEGIN INSERT OR IGNORE INTO changed_cds VALUES (old.id); END;
"""


def _existing_index(con):
    """The index of _existing, up to date. The whole library is read only the first time, after an undone save and
    after another program changed the file; otherwise only the CDs that changed since the last call are read again,
    so an import costs about the same per CD however large the library is. Call with _lock held."""
    version = con.execute("PRAGMA data_version").fetchone()[0]
    if _existing["con"] is con and _existing["version"] == version:
        changed = [r[0] for r in con.execute("SELECT id FROM temp.changed_cds")]
        if not changed:
            return _existing["index"]
        index, keys, where = _existing["index"], _existing["keys"], "WHERE id IN (SELECT id FROM temp.changed_cds)"
    else:
        for statement in _statements(_WATCH):
            con.execute(statement)
        changed, index, keys, where = [], ({}, {}, {}), {}, ""
    _existing["con"] = None             # not to be trusted if anything below fails
    for cd_id in changed:
        for part, k in keys.pop(cd_id, ()):
            del index[part][k][cd_id]
            if not index[part][k]:
                del index[part][k]
    for cd_id, title, title_jp, catalog_no in con.execute(f"SELECT id, title, title_jp, catalog_no FROM cds {where}"):
        theirs = norm_catalog(catalog_no)
        mine = {(0, theirs), (1, norm(title)), (1, norm(title_jp))}
        # "ドラマCD" alone is too short to say two CDs are one
        mine |= {(2, k) for k in (shop_title_key(title), shop_title_key(title_jp)) if len(k) >= 6}
        keys[cd_id] = mine = [(part, k) for part, k in mine if k]
        for part, k in mine:
            index[part].setdefault(k, {})[cd_id] = theirs if part else catalog_no
    con.execute("DELETE FROM temp.changed_cds")
    _existing.update(con=con, version=version, index=index, keys=keys)
    return index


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
        _set_tags(con, cd_id, tags)
    if genre_tags is not None:
        _set_genre_tags(con, cd_id, genre_tags)
    if tags is not None or genre_tags is not None:
        _fill_tag_counterparts(con)


def _set_tags(con, cd_id, tags):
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


def _tidied(con, data, cd_id=None):
    """What is about to be saved, with audience, kind and length as real values. Every save goes through here."""
    data = facts.tidy(data if cd_id is not None else {"cd_type": None, **data})
    add = data.pop("add_tags", None)
    if add:                             # words of the type that aren't a kind, on an edit without tags of its own
        have = [r[0] for r in con.execute("""SELECT t.name FROM cd_tags ct JOIN tags t ON t.id = ct.tag_id
                                             WHERE ct.cd_id = ? AND t.kind IS NOT 'genre'""", (cd_id,))]
        data["tags"] = have + [t for t in add if t.casefold() not in {h.casefold() for h in have}]
    return data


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


_tag_pairs = None
_unpaired = set()           # (name, name_jp, name_en) of tags the list doesn't know, so each is looked up only once


def _tag_pair_lookup():
    """{loose key: (english, japanese)} from data/JSONS/tag_translations.json, both spellings pointing at the pair."""
    global _tag_pairs
    if _tag_pairs is None:
        _tag_pairs = {}
        _unpaired.clear()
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
    for tid, name, jp, en in con.execute("SELECT id, name, name_jp, name_en FROM tags WHERE name_jp IS NULL OR name_en IS NULL").fetchall():
        if (name, jp, en) in _unpaired:
            continue
        pair = next((lookup[k] for k in (norm(en), norm(jp), norm(name)) if k and k in lookup), None)
        if not pair:
            _unpaired.add((name, jp, en))
            continue
        con.execute("UPDATE tags SET name_en = COALESCE(name_en, ?), name_jp = COALESCE(name_jp, ?) WHERE id = ?", (pair[0], pair[1], tid))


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


def _new_id(con):
    """The next CD's id: never that of a deleted CD that can still come back."""
    return 1 + max(con.execute("SELECT COALESCE(MAX(id), 0) FROM cds").fetchone()[0],
                   con.execute("SELECT COALESCE(MAX(cd_id), 0) FROM deleted_cds").fetchone()[0])


def insert_cd(data):
    with transaction() as con:
        data = _tidied(con, data)
        fields = [f for f in EDITABLE_FIELDS + ("runtime_s",) if f in data]
        extra = ["source", "source_id", "cover_path", "source_checked", "local_path"]
        fields += [f for f in extra if f in data]
        ts = now()
        cols = ["id"] + fields + ["added_at", "updated_at"]
        vals = [_new_id(con)] + [_encode(f, data[f]) for f in fields] + [ts, ts]
        cd_id = con.execute(
            f"INSERT INTO cds({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals).lastrowid
        _set_relations(con, cd_id, data.get("voice_actors") or [], data.get("tags") or [], _genre_items(data))
        return cd_id


def mark_edited(cd_id, fields):
    """Source fields you set yourself (in the edit form, or picked while merging or matching): a re-import from
    the CD's own source leaves them alone. "cover" and "voice_actors" count too."""
    fields = {f for f in fields if f}
    if not fields:
        return
    with transaction() as con:
        row = con.execute("SELECT edited FROM cds WHERE id = ?", (cd_id,)).fetchone()
        if not row:
            return
        try:
            have = set(json.loads(row[0] or "[]"))
        except ValueError:
            have = set()
        if fields - have:
            con.execute("UPDATE cds SET edited = ? WHERE id = ?", (json.dumps(sorted(have | fields)), cd_id))


def set_hidden(cd_id, flag):
    with transaction() as con:
        con.execute("UPDATE cds SET hidden = ? WHERE id = ?", (1 if flag else 0, cd_id))


def update_cd(cd_id, data):
    with transaction() as con:
        data = _tidied(con, data, cd_id)
        fields = [f for f in EDITABLE_FIELDS + ("runtime_s", "source", "source_id", "cover_path", "source_checked", "local_path")
                  if f in data]
        if fields:
            sets = ", ".join(f"{f} = ?" for f in fields)
            con.execute(f"UPDATE cds SET {sets}, updated_at = ? WHERE id = ?",
                        [_encode(f, data[f]) for f in fields] + [now(), cd_id])
        _set_relations(con, cd_id, data.get("voice_actors"), data.get("tags"), _genre_items(data))


def _remove_unused_covers(names):
    for name in names:
        if not name or db().execute("SELECT 1 FROM cds WHERE cover_path = ? UNION ALL "
                                    "SELECT 1 FROM deleted_cds WHERE cover_path = ?", (name, name)).fetchone():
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
    with transaction() as con:
        con.executemany("DELETE FROM ignored_codes WHERE code = ? AND reason = 'merged'", [(k,) for k in keys])


def list_ignored():
    with _lock:
        return [dict(r) for r in db().execute("SELECT * FROM ignored_codes ORDER BY created_at DESC")]


def unignore(code):
    with transaction() as con:
        n = con.execute("DELETE FROM ignored_codes WHERE code = ?", (code,)).rowcount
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


def cd_links(con):
    """Every (table, column) that points at a CD, asked from the database itself, so a new table is never forgotten."""
    out = []
    for (table,) in con.execute("SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                                "AND name NOT IN ('cds', 'deleted_cds')").fetchall():
        cols = {r["from"] for r in map(dict, _rows(con, f"PRAGMA main.foreign_key_list({table})")) if r["table"] == "cds"}
        cols |= {r["name"] for r in map(dict, _rows(con, f"PRAGMA main.table_info({table})")) if r["name"] == "cd_id"}
        out += [(table, c) for c in sorted(cols)]
    return out


def _rows(con, sql, args=()):
    cur = con.execute(sql, args)
    names = [c[0] for c in cur.description or ()]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _find(con, table, row):
    """This row in the table by its primary key, or None."""
    keys = [r["name"] for r in _rows(con, f"PRAGMA table_info({table})") if r["pk"]]
    where, args = " AND ".join(f"{k} = ?" for k in keys), [row[k] for k in keys]
    found = _rows(con, f"SELECT * FROM {table} WHERE {where}", args)
    return (found[0], where, args) if found else None


def _pack(con, cd_id, delete):
    """Run delete() and return everything it took away or unlinked, for restore_cds()."""
    links = [{"table": t, "column": c, "row": r} for t, c in cd_links(con)
             for r in _rows(con, f"SELECT * FROM {t} WHERE {c} = ?", (cd_id,))]
    out = {"cd": _rows(con, "SELECT * FROM cds WHERE id = ?", (cd_id,))[0], "links": links,
           "voice_actors": _rows(con, "SELECT * FROM voice_actors WHERE id IN (SELECT va_id FROM cd_voice_actors WHERE cd_id = ?)", (cd_id,)),
           "tags": _rows(con, "SELECT * FROM tags WHERE id IN (SELECT tag_id FROM cd_tags WHERE cd_id = ?)", (cd_id,)),
           "ignored": delete()}
    for link in links:      # a diary entry outlives its CD and is only unlinked; a listen goes with it
        link["stays"] = _find(con, link["table"], link["row"]) is not None
    return out


def _delete(con, cd_id, ignore):
    """Take a CD and what belongs to it out of the tables. Returns the codes newly put on the ignore list."""
    codes = []
    if ignore:
        cd = dict(con.execute("SELECT * FROM cds WHERE id = ?", (cd_id,)).fetchone())
        ts = now()
        codes = [k for k in sorted(ignore_keys(cd)) if con.execute(
            "INSERT OR IGNORE INTO ignored_codes(code, title, reason, created_at) VALUES (?,?,?,?)",
            (k, cd["title"], "deleted", ts)).rowcount]
    try:                        # what was written about it stays in the Diary (PC only: not on the phone)
        from core import diary
        diary.cd_deleted(con, cd_id)
    except ImportError:
        pass
    con.execute("DELETE FROM cds WHERE id = ?", (cd_id,))
    con.execute("DELETE FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)")
    con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM cd_tags)")
    return codes


def delete_cds(cd_ids, ignore=False):
    """Delete CDs, all or none; restore_cds() can put them back for a day. With ignore=True imports and folder rescans
    won't bring them back. Returns [{"id", "title"}] of those that were there."""
    out = []
    with transaction() as con:
        purge_deleted()
        for cd_id in dict.fromkeys(int(i) for i in cd_ids):
            row = con.execute("SELECT title, cover_path FROM cds WHERE id = ?", (cd_id,)).fetchone()
            if not row:
                continue
            data = _pack(con, cd_id, lambda: _delete(con, cd_id, ignore))
            con.execute("INSERT INTO deleted_cds(cd_id, title, deleted_at, cover_path, data) VALUES (?,?,?,?,?)",
                        (cd_id, row["title"], now(), row["cover_path"], json.dumps(data, ensure_ascii=False)))
            out.append({"id": cd_id, "title": row["title"]})
    return out


def restore_cds(cd_ids):
    """Put deleted CDs back as they were, with their listening history, diary links, prices and the rest.
    Returns [{"id", "title", "again"}]; "again" = the same online entry was imported anew in the meantime, so the CD
    comes back without that entry and both stay."""
    with transaction() as con:
        packs = []
        for cd_id in dict.fromkeys(int(i) for i in cd_ids):
            row = con.execute("SELECT data FROM deleted_cds WHERE cd_id = ?", (cd_id,)).fetchone()
            if row:
                packs.append(json.loads(row[0]))
        packs.reverse()                 # the last one deleted first, so links between them fit again
        out = []
        for p in packs:
            cd = p["cd"]
            again = bool(cd.get("source") and cd.get("source_id") and con.execute(
                "SELECT 1 FROM cds WHERE source = ? AND source_id = ?", (cd["source"], cd["source_id"])).fetchone())
            _put_back(con, "cds", {**cd, "source": None, "source_id": None} if again else cd)
            out.append({"id": cd["id"], "title": cd["title"], "again": again})
        for p in packs:
            _relink(con, p)
            try:                    # (PC only: not on the phone)
                from core import diary
                diary.cd_restored(con, p["cd"]["id"])
            except ImportError:
                pass
            con.executemany("DELETE FROM ignored_codes WHERE code = ?", [(c,) for c in p["ignored"]])
            con.execute("DELETE FROM deleted_cds WHERE cd_id = ?", (p["cd"]["id"],))
        _settle_facts(con, [p["cd"]["id"] for p in packs])
    return out[::-1]


def _put_back(con, table, row):
    have = {r["name"] for r in _rows(con, f"PRAGMA table_info({table})")}
    row = {k: v for k, v in row.items() if k in have}
    con.execute(f"INSERT OR IGNORE INTO {table}({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))


def _relink(con, pack):
    """The part of restore_cds() for the rows that belong to a CD, or only name it."""
    cd_id = pack["cd"]["id"]
    ids = {"va_id": {}, "tag_id": {}}       # a voice actor or tag may have come back under another id since
    for col, table in (("va_id", "voice_actors"), ("tag_id", "tags")):
        for r in pack[table]:
            same = lambda: con.execute(f"SELECT id FROM {table} WHERE name = ?", (r["name"],)).fetchone()  # noqa: B023,E731
            if not same():
                _put_back(con, table, r)
            if not same():              # its old number is someone else's now
                _put_back(con, table, {k: v for k, v in r.items() if k != "id"})
            found = same()
            if found:
                ids[col][r["id"]] = found[0]
    links = cd_links(con)
    for link in pack["links"]:
        table, col, row = link["table"], link["column"], dict(link["row"])
        if (table, col) not in links:
            continue
        found = _find(con, table, row)
        if link["stays"]:
            if found and found[0][col] is None:
                con.execute(f"UPDATE {table} SET {col} = ? WHERE {found[1]}", [cd_id, *found[2]])
            continue
        if found and "id" in row:
            del row["id"]               # its number was given to a new row in the meantime
        for other in (c for t, c in links if t == table and c != col):
            if row.get(other) and not con.execute("SELECT 1 FROM cds WHERE id = ?", (row[other],)).fetchone():
                row[other] = None       # that CD is gone too
        for key, new in ids.items():
            if key in row:
                row[key] = new.get(row[key], row[key])
        _put_back(con, table, row)


def purge_deleted(older_than_h=KEEP_DELETED_H):
    """Deleted CDs nobody put back in time go for good, with their picture and what other modules remember of them."""
    limit = (datetime.now(timezone.utc) - timedelta(hours=older_than_h)).replace(microsecond=0).isoformat()
    with transaction() as con:
        rows = con.execute("SELECT cd_id, cover_path FROM deleted_cds WHERE deleted_at <= ?", (limit,)).fetchall()
        if rows:
            con.executemany("DELETE FROM deleted_cds WHERE cd_id = ?", [(r["cd_id"],) for r in rows])
            after_commit(lambda: _remove_unused_covers([r["cover_path"] for r in rows]))
            after_commit(lambda: _removed([r["cd_id"] for r in rows]))


def delete_cd(cd_id, ignore=False):
    """Delete one CD for good, with no way back; for a CD the user deletes there is delete_cds()."""
    with transaction() as con:
        row = con.execute("SELECT cover_path FROM cds WHERE id = ?", (cd_id,)).fetchone()
        if not row:
            return
        _delete(con, cd_id, ignore)
        after_commit(lambda: _remove_unused_covers([row[0]]))
        after_commit(lambda: _removed([cd_id]))


def merge_cds(keep_id, remove_ids, data):
    """Save the merged CD and remove the other copies, in one transaction."""
    with transaction() as con:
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
        data = _tidied(con, data, keep_id)
        fields = [f for f in EDITABLE_FIELDS + ("runtime_s", "source", "source_id", "source_url", "cover_path", "local_path") if f in data]
        fields = list(dict.fromkeys(fields))
        con.execute(f"UPDATE cds SET {', '.join(f'{f} = ?' for f in fields)}, updated_at = ? WHERE id = ?",
                    [_encode(f, data[f]) for f in fields] + [now(), keep_id])
        _set_relations(con, keep_id, data.get("voice_actors"), data.get("tags"), _genre_items(data))
        con.execute("DELETE FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)")
        con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM cd_tags)")
        after_commit(lambda: _remove_unused_covers(covers))
        after_commit(lambda: _removed(remove_ids))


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
    with transaction() as con:
        for item in items:
            if item.get("key"):
                if not (item.get("name_jp") or item.get("name_en")):
                    continue
                tag_id = _genre_tag_id(con, item)
            else:
                name = (item.get("name") or item.get("name_en") or item.get("name_jp") or "").strip()[:60]
                if not name:
                    continue
                if facts.audience_of(name):         # "R18" says who the CD is for; you accepted it, so it's yours
                    con.execute("UPDATE cds SET audience = ? WHERE id = ?", (facts.audience_of(name), cd_id))
                    mark_edited(cd_id, ["audience"])
                    continue
                row = con.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
                tag_id = row[0] if row else con.execute(
                    "INSERT INTO tags(name, name_jp, name_en, kind) VALUES (?, ?, ?, 'custom')",
                    (name, item.get("name_jp") or None, item.get("name_en") or None)).lastrowid
            con.execute("INSERT OR IGNORE INTO cd_tags(cd_id, tag_id, origin) VALUES (?, ?, 'suggested')", (cd_id, tag_id))
        con.execute("UPDATE cds SET updated_at = ? WHERE id = ?", (now(), cd_id))
        _fill_tag_counterparts(con)


def remove_suggested_tag(cd_id, tag_id):
    """Undo an accepted suggestion; tags from a source or typed by you aren't touched here."""
    with transaction() as con:
        con.execute("DELETE FROM cd_tags WHERE cd_id = ? AND tag_id = ? AND origin = 'suggested'", (cd_id, tag_id))


def reject_tags(cd_id, keys):
    with transaction() as con:
        con.executemany("INSERT OR IGNORE INTO tag_rejections(cd_id, tag) VALUES (?, ?)",
                        [(cd_id, k.casefold()) for k in keys if k])


def tag_rejections(cd_id):
    with _lock:
        return {r[0] for r in db().execute("SELECT tag FROM tag_rejections WHERE cd_id = ?", (cd_id,))}
