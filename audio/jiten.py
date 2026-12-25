"""Jiten (jiten.moe): how hard each CD is for *you*, and pre-study decks of the words you don't know yet.

Jiten parses Japanese into dictionary words and knows which of them the user knows (their API key). The app
sends each transcript's lines to /api/reader/parse once and keeps the words of every line (jiten_parse);
the words themselves, with the user's known state, live in jiten_words. Later refreshes only send word IDs
to /api/reader/lookup-vocabulary, so transcripts aren't sent again. From those two tables every track and CD
gets a rating (jiten_rating): word coverage, line comprehension, new words and a label.

Pre-study: the common words of a CD (or one track) the user doesn't know, each on the line where it's the
only unknown word if possible, made into Anki cards in the usual mining format (anki.build_pick) with the
OtomeCD::PRESTUDY::<title> tag. Notes already in Anki are never changed: those words are skipped.

Settings (the API key among them) live in data/jiten.json; the key is never logged or sent to the phone.
Design: docs/specs/2026-11-09-jiten-learning-design.md.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core import db

API = "https://api.jiten.moe"
SETTINGS_PATH = os.path.join(db.DATA_DIR, "jiten.json")
DEFAULTS = {
    "api_key": "",
    "prestudy_deck": "MiningGroups::OTOME-PRESTUDY",
    "common_rank": 25000,       # a word ranked this or better (Jiten's frequency) is "common"
    "easy": 80,                 # line comprehension (%) at or above which a track is Easy…
    "comfortable": 60,          # …Comfortable…
    "stretch": 40,              # …Stretch; below it, Hard
    "sync_query": '"note:Lapis" -is:new -is:suspended',      # Send my Anki words to Jiten: which cards
    "sync_word_field": "Expression",
    "sync_reading_field": "ExpressionReading",
    "last_refresh": 0,          # when known states were last refreshed (seconds)
}
NUMBERS = ("common_rank", "easy", "comfortable", "stretch")
REFRESH_EVERY = 20 * 3600       # known states are refreshed about once a day, when ratings are looked at
PARSE_BATCH = 100               # lines per /api/reader/parse call
LOOKUP_BATCH = 500              # words per /api/reader/lookup-vocabulary call

# Jiten's KnownState: 0 New, 1 Young, 2 Mature, 3 Blacklisted, 4 Due, 5 Mastered, 6 Redundant, 7 Suspended
KNOWN = {1, 2, 4, 5, 6}
BLACKLISTED = 3
# words that aren't vocabulary to learn: left out of the counts (names) and out of pre-study (the rest)
NAME_POS = re.compile(r"\b(?:name|proper|surname|given|place|person|company|organization|unclassified name)\b", re.I)
NOISE_POS = re.compile(r"\b(?:interjection|particle|suffix|prefix|auxiliary|copula)\b", re.I)
MIN_LINE = 6                    # pre-study: a card's line needs at least this many characters of text
_PUNCT = re.compile(r"[\s　、。，．,.!?！？…‥・「」『』【】（）()\[\]〈〉《》\"'“”‘’♪☆★～〜:：;；/／-]+")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jiten_parse (
    path    TEXT PRIMARY KEY,           -- the transcript file
    mtime   REAL NOT NULL,
    parser  TEXT,                       -- Jiten's parser version when it was parsed
    lines   TEXT NOT NULL               -- JSON: per line, [[word_id, reading_index, start, end], ...]
);
CREATE TABLE IF NOT EXISTS jiten_words (
    word_id  INTEGER NOT NULL,
    rindex   INTEGER NOT NULL,
    spelling TEXT,
    reading  TEXT,                      -- Jiten's ruby form: 随[ずい]分[ぶん]
    freq     INTEGER,
    pos      TEXT,                      -- JSON list
    meanings TEXT,                      -- JSON list (the first sense)
    states   TEXT,                      -- JSON list of KnownState
    checked  REAL,                      -- when states were last read
    PRIMARY KEY (word_id, rindex)
);
CREATE TABLE IF NOT EXISTS jiten_rating (
    cd_id   INTEGER PRIMARY KEY REFERENCES cds(id) ON DELETE CASCADE,
    data    TEXT NOT NULL,              -- JSON: the CD's numbers and each track's
    updated REAL NOT NULL
);
"""


class JitenError(Exception):
    pass


# ---------------------------------------------------------------- settings

def get_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return s


def _write(s):
    os.makedirs(db.DATA_DIR, exist_ok=True)
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2, ensure_ascii=False)
    os.replace(tmp, SETTINGS_PATH)


def save_settings(data):
    s = get_settings()
    for k, v in (data or {}).items():
        if k not in DEFAULTS or k == "last_refresh":
            continue
        if k in NUMBERS:
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError("The thresholds must be whole numbers")
            if v < 0 or (k != "common_rank" and v > 100):
                raise ValueError("Percentages go from 0 to 100")
        else:
            v = str(v or "").strip()
            if k == "api_key" and v and not re.fullmatch(r"[\w\-=+/.]{10,200}", v):
                raise ValueError("That doesn't look like a Jiten API key (it starts with ak_)")
            if k != "api_key" and not v:
                raise ValueError(f"{k.replace('_', ' ').capitalize()} can't be empty")
        s[k] = v
    if not (s["easy"] >= s["comfortable"] >= s["stretch"]):
        raise ValueError("Easy must be at least Comfortable, and Comfortable at least Stretch")
    _write(s)
    return public(s)


def public(s=None):
    """Settings for the page: the key only as its last 4 characters."""
    s = dict(s or get_settings())
    key = s.pop("api_key", "")
    s["has_key"] = bool(key)
    s["key_hint"] = ("…" + key[-4:]) if key else ""
    return s


def has_key():
    return bool(get_settings()["api_key"])


# ---------------------------------------------------------------- the API

def call(path, body=None, key=None, method=None, timeout=60):
    key = key if key is not None else get_settings()["api_key"]
    if not key:
        raise JitenError("Add your Jiten API key first (📖 Learning → Setup).")
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(API + path, data, method=method or ("POST" if data is not None else "GET"),
                                 headers={"X-Api-Key": key, "Content-Type": "application/json",
                                          "Accept": "application/json", "User-Agent": "OtomeCDCollection"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode("utf-8")
                return json.loads(text) if text else None
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 5:          # too fast: wait and try again
                wait = e.headers.get("Retry-After")
                time.sleep(min(60, float(wait)) if wait and wait.replace(".", "").isdigit() else 4 * (attempt + 1))
                continue
            if e.code in (401, 403):
                raise JitenError("Jiten didn't accept the API key. Check it in 📖 Learning → Setup.")
            raise JitenError(f"Jiten answered {e.code} {e.reason}")
        except (urllib.error.URLError, OSError) as e:
            raise JitenError(f"Couldn't reach Jiten ({getattr(e, 'reason', e)}). Check your internet connection.")
        except ValueError:
            raise JitenError("Jiten sent something that isn't JSON")
    raise JitenError("Jiten is busy (too many requests). Try again in a minute.")


def test(key=None):
    """Check a key (the saved one when key is None): {ok, preview, expires} or {ok: False, error}."""
    try:
        info = (call("/api/api-key/info", key=key) or {}).get("apiKey") or {}
    except JitenError as e:
        return {"ok": False, "error": str(e)}
    if info.get("isRevoked"):
        return {"ok": False, "error": "This key has been revoked on Jiten. Make a new one in Jiten's settings."}
    return {"ok": True, "expires": (info.get("expiresAt") or "")[:10]}


def parser_version():
    try:
        return (call("/api/reader/version") or {}).get("parseVersion") or ""
    except JitenError:
        return ""


# ---------------------------------------------------------------- cache

def _con():
    return db.ensure_schema(SCHEMA)


def _store_words(con, vocabulary, now):
    rows = []
    for v in vocabulary or []:
        rows.append((v["wordId"], v.get("readingIndex", 0), v.get("spelling"), v.get("reading"), v.get("frequencyRank"),
                     json.dumps(v.get("partsOfSpeech") or [], ensure_ascii=False),
                     json.dumps(((v.get("meaningsChunks") or [[]])[0] or [])[:4], ensure_ascii=False),
                     json.dumps(v.get("knownState") or [0]), now))
    with db.transaction():
        con.executemany("INSERT OR REPLACE INTO jiten_words (word_id, rindex, spelling, reading, freq, pos, meanings, "
                        "states, checked) VALUES (?,?,?,?,?,?,?,?,?)", rows)


def parse_transcript(path, lines, parser=None, force=False):
    """The cached words of each line of this transcript, parsing it with Jiten when it changed.
    Returns (per line [[word_id, rindex, start, end], ...], parsed_now)."""
    con = _con()
    mtime = os.path.getmtime(path)
    row = con.execute("SELECT mtime, parser, lines FROM jiten_parse WHERE path=?", (path,)).fetchone()
    if row and not force and abs(row[0] - mtime) < 1 and (not parser or not row[1] or row[1] == parser):
        out = json.loads(row[2])
        if len(out) == len(lines):
            return out, False
    out = []
    now = time.time()
    for i in range(0, len(lines), PARSE_BATCH):
        chunk = [str(t or "")[:1000] for t in lines[i:i + PARSE_BATCH]]
        res = call("/api/reader/parse", {"text": chunk}) or {}
        toks = res.get("tokens") or []
        toks += [[]] * (len(chunk) - len(toks))
        out += [[[t["wordId"], t.get("readingIndex", 0), t.get("start", 0), t.get("end", 0)] for t in line]
                for line in toks[:len(chunk)]]
        _store_words(con, res.get("vocabulary"), now)
    with db.transaction():
        con.execute("INSERT OR REPLACE INTO jiten_parse (path, mtime, parser, lines) VALUES (?,?,?,?)",
                    (path, mtime, parser or "", json.dumps(out)))
    return out, True


def refresh_states(older_than=None, progress=None):
    """Read the user's known state of every cached word (or only those checked before older_than)."""
    con = _con()
    q = "SELECT word_id, rindex FROM jiten_words"
    keys = con.execute(q + (" WHERE checked IS NULL OR checked < ?" if older_than else ""),
                       ((older_than,) if older_than else ())).fetchall()
    now = time.time()
    for i in range(0, len(keys), LOOKUP_BATCH):
        chunk = [[k[0], k[1]] for k in keys[i:i + LOOKUP_BATCH]]
        res = (call("/api/reader/lookup-vocabulary", {"words": chunk}) or {}).get("result") or []
        with db.transaction():
            con.executemany("UPDATE jiten_words SET states=?, checked=? WHERE word_id=? AND rindex=?",
                            [(json.dumps(st or [0]), now, k[0], k[1]) for k, st in zip(chunk, res)])
        if progress:
            progress(min(len(keys), i + LOOKUP_BATCH), len(keys))
    return len(keys)


def _words(con, keys):
    """{(word_id, rindex): {...}} for these keys."""
    out = {}
    keys = list(keys)
    for i in range(0, len(keys), 400):
        part = keys[i:i + 400]
        where = " OR ".join("(word_id=? AND rindex=?)" for _ in part)
        args = [x for k in part for x in k]
        for r in con.execute(f"SELECT word_id, rindex, spelling, reading, freq, pos, meanings, states FROM jiten_words "
                             f"WHERE {where}", args):
            out[(r[0], r[1])] = {"spelling": r[2], "reading": r[3], "freq": r[4], "pos": json.loads(r[5] or "[]"),
                                 "meanings": json.loads(r[6] or "[]"), "states": set(json.loads(r[7] or "[0]"))}
    return out


def kind(w):
    """'name' / 'skip' (blacklisted) / 'known' / 'unknown' for a word from _words (None = not cached)."""
    if not w:
        return "unknown"
    if NAME_POS.search(" ".join(w["pos"])):
        return "name"
    if BLACKLISTED in w["states"]:
        return "skip"
    return "known" if w["states"] & KNOWN else "unknown"


# ---------------------------------------------------------------- rating

def label(line_comp, s=None):
    s = s or get_settings()
    if line_comp is None:
        return None
    if line_comp >= s["easy"]:
        return "easy"
    if line_comp >= s["comfortable"]:
        return "comfortable"
    if line_comp >= s["stretch"]:
        return "stretch"
    return "hard"


def score_lines(parsed, words, common_rank):
    """Raw counts for one transcript: word tokens (all / known), lines with words (all / fully known), and the
    unknown words (keys) with how often each appears. Names and blacklisted words don't count."""
    tokens = known = lines = ok = 0
    unknown = {}
    for line in parsed:
        seen = False
        bad = False
        for wid, ri, _, _ in line:
            k = kind(words.get((wid, ri)))
            if k in ("name", "skip"):
                continue
            tokens += 1
            seen = True
            if k == "known":
                known += 1
            else:
                bad = True
                unknown[(wid, ri)] = unknown.get((wid, ri), 0) + 1
        if seen:
            lines += 1
            ok += not bad
    return {"tokens": tokens, "known": known, "lines": lines, "ok": ok, "unknown": unknown}


def summarize(raw, words, s):
    """The numbers a badge shows, from score_lines' counts (or several of them added up)."""
    unknown = raw["unknown"]
    common = sum(1 for k in unknown if (words.get(k) or {}).get("freq") and words[k]["freq"] <= s["common_rank"])
    word_cov = round(100 * raw["known"] / raw["tokens"]) if raw["tokens"] else None
    line_comp = round(100 * raw["ok"] / raw["lines"]) if raw["lines"] else None
    return {"word_cov": word_cov, "line_comp": line_comp, "new": len(unknown), "new_common": common,
            "lines": raw["lines"], "label": label(line_comp, s)}


def add_raw(total, raw):
    total["tokens"] += raw["tokens"]; total["known"] += raw["known"]
    total["lines"] += raw["lines"]; total["ok"] += raw["ok"]
    for k, n in raw["unknown"].items():
        total["unknown"][k] = total["unknown"].get(k, 0) + n
    return total


def _story_tracks(cd):
    """(audio_dir, the CD's tracks with a transcript, one per copy, and which of them are story tracks)."""
    from audio import transcribe
    from core import listening
    tracks = transcribe.scan(cd["audio_dir"])
    seen, out = set(), []
    for t in tracks:
        if not t["transcript"] or t.get("alt_mix") or t.get("format_of"):
            continue
        u = listening.unit(t["path"])
        if u in seen:
            continue
        seen.add(u)
        out.append(dict(t, story=not listening.is_extra(t["path"])))
    return tracks, out


def rate_cd(cd, parser=None, progress=None):
    """Parse what changed, score every transcribed track and the CD (story tracks only), and keep it."""
    from audio import transcribe
    if not cd or not cd.get("audio_dir") or not os.path.isdir(cd["audio_dir"]):
        return None
    s = get_settings()
    con = _con()
    tracks, rated = _story_tracks(cd)
    parsed_tracks = []
    for t in rated:
        path = transcribe.resolve(cd["audio_dir"], t["transcript"])
        if not path:
            continue
        lines = [seg.get("text") or "" for seg in transcribe.read_subtitles(path)]
        parsed, _ = parse_transcript(path, lines, parser)
        parsed_tracks.append((t, parsed))
        if progress:
            progress(t["name"])
    keys = {(w[0], w[1]) for _, p in parsed_tracks for line in p for w in line}
    words = _words(con, keys)
    disc = {"tokens": 0, "known": 0, "lines": 0, "ok": 0, "unknown": {}}
    out_tracks = {}
    for t, parsed in parsed_tracks:
        raw = score_lines(parsed, words, s["common_rank"])
        out_tracks[t["path"]] = dict(summarize(raw, words, s), story=t["story"])
        if t["story"]:
            add_raw(disc, raw)
    total = len([t for t in tracks if not t.get("alt_mix") and not t.get("format_of")])
    data = dict(summarize(disc, words, s) if disc["lines"] else {"label": None}, tracks=out_tracks,
                rated=len(out_tracks), total=total)
    with db.transaction():
        con.execute("INSERT OR REPLACE INTO jiten_rating (cd_id, data, updated) VALUES (?,?,?)",
                    (cd["id"], json.dumps(data, ensure_ascii=False), time.time()))
    return data


def ratings():
    """{cd_id: the CD's numbers (without its tracks)} for every rated CD."""
    con = _con()
    out = {}
    for cd_id, data, updated in con.execute("SELECT cd_id, data, updated FROM jiten_rating"):
        d = json.loads(data)
        d.pop("tracks", None)
        d["updated"] = updated
        out[cd_id] = d
    return out


def cd_rating(cd_id):
    row = _con().execute("SELECT data, updated FROM jiten_rating WHERE cd_id=?", (cd_id,)).fetchone()
    if not row:
        return None
    d = json.loads(row[0])
    d["updated"] = row[1]
    return d


def rescore_all():
    """Work the numbers out again from the cache (after known states or thresholds changed): no Jiten calls."""
    ids = [r[0] for r in _con().execute("SELECT cd_id FROM jiten_rating")]
    done = 0
    for cd_id in ids:
        cd = db.get_cd(cd_id)
        try:
            rate_cd(cd, parser=None) if cd else None
            done += 1
        except Exception:      # a CD whose folder went away keeps its last numbers
            pass
    return done


# ---------------------------------------------------------------- the background job

_lock = threading.Lock()
_job = {"state": "idle"}


def job():
    return dict(_job)


def _running():
    return _job.get("state") == "running"


def start(kind="rate", cd_ids=None):
    """kind: 'rate' (parse new transcripts, refresh states, score) for cd_ids or every CD with audio;
    'refresh' (refresh known states and rescore)."""
    if not has_key():
        raise JitenError("Add your Jiten API key first (📖 Learning → Setup).")
    with _lock:
        if _running():
            if kind == "rate" and cd_ids:          # a transcription finished mid-run: rate it when this run ends
                _job.setdefault("queued", set()).update(cd_ids)
                return job()
            raise RuntimeError("Jiten is already busy with the library.")
        _job.clear()
        _job.update(id=f"jiten{time.time_ns():x}", state="running", kind=kind, done=0, total=0, step="Starting…",
                    error=None, started=time.time(), queued=set(), words=0, title="")
    threading.Thread(target=_run, args=(kind, cd_ids), daemon=True).start()
    return job()


def _run(kind, cd_ids):
    try:
        if kind == "rate":
            parser = parser_version()
            started = time.time()
            ids = cd_ids or [c["id"] for c in db.list_cds() if c.get("audio_dir")]
            while ids:
                _job.update(total=_job["total"] + len(ids))
                for cd_id in ids:
                    cd = db.get_cd(cd_id)
                    _job["step"] = (cd or {}).get("title") or ""
                    _job["title"] = _job["title"] or _job["step"]
                    try:
                        rate_cd(cd, parser)
                    except FileNotFoundError:
                        pass
                    _job["done"] += 1
                ids = sorted(_job.pop("queued", set()))
                _job["queued"] = set()
            _job["step"] = "Checking which words you know…"
            refresh_states(older_than=started - 60)
            _job["step"] = "Working out the ratings…"
            rescore_all()
        else:
            _job["step"] = "Checking which words you know…"
            refresh_states(progress=lambda d, t: _job.update(done=d, total=t, words=t))
            _job["step"] = "Working out the ratings…"
            rescore_all()
        s = get_settings()
        s["last_refresh"] = time.time()
        _write(s)
        _known["at"] = 0
        _job.update(state="done", step=None, finished=time.time(), rated=len(ratings()))
    except Exception as e:
        _job.update(state="error", error=str(e) if isinstance(e, JitenError) else f"{type(e).__name__}: {e}",
                    finished=time.time())
    finally:
        _job.pop("queued", None)


_known = {"at": 0, "data": None}
KNOWN_TTL = 600                 # the totals are read again after 10 minutes, or when asked to


def known_totals(force=False):
    """The user's Jiten totals, as their profile card shows them: words known (young + mature + mastered +
    mastered by word sets), with the split; kanji known, characters read and titles finished when the profile
    can be found by its display name. Cached for a few minutes."""
    if not force and _known["data"] and time.time() - _known["at"] < KNOWN_TTL:
        return _known["data"]
    a = call("/api/user/vocabulary/known-ids/amount") or {}
    split = {k: int(a.get(k) or 0) for k in ("young", "mature", "mastered", "wordSetMastered", "blacklisted")}
    out = {"words": split["young"] + split["mature"] + split["mastered"] + split["wordSetMastered"],
           "split": split, "kanji": None, "characters": None, "titles": None, "name": None,
           "coverage_at": None, "at": time.time()}
    try:
        name = (call("/api/user/profile") or {}).get("displayName") or ""
        out["name"] = name or None
        if name:
            snap = (call("/api/user/profile/" + urllib.parse.quote(name) + "/overview") or {}).get("snapshot") or {}
            if snap.get("wordsKnown") is not None:
                out["words"] = int(snap["wordsKnown"])
            out.update(kanji=snap.get("kanjiKnown"), characters=snap.get("characters"), titles=snap.get("titlesFinished"))
    except JitenError:
        pass                    # the word count above is enough
    try:
        out["coverage_at"] = (call("/api/user/metadata") or {}).get("coverageRefreshedAt")
    except JitenError:
        pass
    _known.update(at=time.time(), data=out)
    return out


def maybe_refresh():
    """Called when ratings are looked at: about once a day, refresh the known states in the background."""
    s = get_settings()
    if s["api_key"] and not _running() and time.time() - (s["last_refresh"] or 0) > REFRESH_EVERY \
            and _con().execute("SELECT 1 FROM jiten_rating LIMIT 1").fetchone():
        try:
            start("refresh")
        except (JitenError, RuntimeError):
            pass


def after_transcribe(cd_id):
    """A transcription finished: rate that CD (quietly; nothing happens without a key)."""
    if has_key():
        try:
            start("rate", [cd_id])
        except (JitenError, RuntimeError):
            pass


def view_job():
    j = job()
    j.pop("queued", None)
    return j


# ---------------------------------------------------------------- pre-study

def _text_len(text):
    return len(_PUNCT.sub("", text or ""))


def _ruby_reading(reading):
    """Jiten's ruby form 随[ずい]分[ぶん] → ずいぶん, お前[まえ] → おまえ (each kanji run becomes its reading)."""
    return re.sub(r"[㐀-鿿豈-﫿々〆ヶ]+\[([^\]]*)\]", r"\1", reading or "").replace("[", "").replace("]", "")


def preview(cd_id, track=None, limit=40, common_only=True, min_count=1):
    """The words a pre-study deck would get, in the order they're heard: each with the line it's learned from."""
    from audio import anki, transcribe
    cd = db.get_cd(int(cd_id))
    if not cd or not cd.get("audio_dir"):
        raise JitenError("This CD has no audio folder linked.")
    s = get_settings()
    parser = parser_version()
    con = _con()
    _, rated = _story_tracks(cd)
    if track:
        rated = [t for t in rated if t["path"] == track]
    if not rated:
        raise JitenError("No transcribed tracks to study. Transcribe the CD first.")
    uses = {}
    for t in rated:
        path = transcribe.resolve(cd["audio_dir"], t["transcript"])
        if not path:
            continue
        segs = transcribe.read_subtitles(path)
        parsed, _ = parse_transcript(path, [seg.get("text") or "" for seg in segs], parser)
        words = _words(con, {(w[0], w[1]) for line in parsed for w in line})
        no = anki.track_number(t["path"]) or 0
        for li, line in enumerate(parsed):
            if li >= len(segs) or segs[li].get("start") is None:
                continue
            unknown = [w for w in line if kind(words.get((w[0], w[1]))) == "unknown"]
            text = segs[li].get("text") or ""
            for wid, ri, a, b in unknown:
                uses.setdefault((wid, ri), []).append({
                    "track": t["path"], "transcript": t["transcript"], "track_no": no, "track_name": t["name"],
                    "line": li, "start": a, "end": b, "text": text, "t": segs[li].get("start"),
                    "others": len(unknown) - 1})
    words = _words(con, uses.keys())
    cands = []
    for key, us in uses.items():
        w = words.get(key)
        if not w or NOISE_POS.search(" ".join(w["pos"])):
            continue
        if common_only and not (w["freq"] and w["freq"] <= s["common_rank"]):
            continue
        if len(us) < min_count:
            continue
        good = [u for u in us if _text_len(u["text"]) >= MIN_LINE] or us
        best = min(good, key=lambda u: (u["others"], not 8 <= _text_len(u["text"]) <= 40,
                                        abs(_text_len(u["text"]) - 18), u["track_no"], u["line"]))
        first = min(us, key=lambda u: (u["track_no"], u["line"]))
        cands.append({"word_id": key[0], "rindex": key[1], "spelling": w["spelling"],
                      "reading": _ruby_reading(w["reading"]), "meanings": w["meanings"], "freq": w["freq"],
                      "count": len(us), "use": best, "first": [first["track_no"], first["line"]]})
    cands.sort(key=lambda c: (-c["count"], c["freq"] or 10 ** 9))
    have = in_anki([c["spelling"] for c in cands[:max(limit * 3, 60)]])
    picked, skipped = [], []
    for c in cands:
        if c["spelling"] in have:
            skipped.append(c["spelling"])
            continue
        picked.append(c)
        if len(picked) >= limit:
            break
    picked.sort(key=lambda c: tuple(c["first"]))
    return {"cd": {"id": cd["id"], "title": cd["title"]}, "words": picked, "in_anki": skipped,
            "total_unknown": len(cands), "deck": s["prestudy_deck"],
            "tag": "OtomeCD::PRESTUDY::" + anki.tag_safe(cd["title"])}


def in_anki(spellings):
    """Which of these words already have a note of the mining note type (by its first field)."""
    from audio import anki
    s = anki.get_settings()
    spellings = [w for w in dict.fromkeys(spellings) if w]
    if not spellings:
        return set()
    fields = anki.call("modelFieldNames", s, modelName=s["model"]) or ["Expression"]
    first = fields[0]
    have = set()
    for i in range(0, len(spellings), 40):
        part = spellings[i:i + 40]
        q = f'"note:{s["model"]}" (' + " OR ".join('"{}:{}"'.format(first, w.replace('"', '\\"')) for w in part) + ")"
        ids = anki.call("findNotes", s, query=q)
        if ids:
            for n in anki.call("notesInfo", s, notes=ids):
                have.add(anki.plain(((n.get("fields") or {}).get(first) or {}).get("value", "")).strip())
    return have


_deck = {"state": "idle"}


def deck_job():
    return dict(_deck)


def make_deck(cd_id, words):
    """Build the chosen words' cards in the background; returns the job."""
    from audio import anki
    if _deck.get("state") == "running":
        raise RuntimeError("A pre-study deck is already being made.")
    cd = db.get_cd(int(cd_id))
    if not cd:
        raise JitenError("That CD isn't in the library any more.")
    words = [w for w in (words or []) if isinstance(w, dict) and w.get("use")]
    if not words:
        raise JitenError("Pick at least one word.")
    anki.status_or_raise()
    anki.can_make_or_raise()         # one clear message now, not the same one for every word
    _deck.clear()
    _deck.update(id=f"prestudy{time.time_ns():x}", state="running", cd_id=cd["id"], title=cd["title"], total=len(words),
                 done=0, made=[], skipped=[], error=None, started=time.time())
    threading.Thread(target=_make, args=(cd, words), daemon=True).start()
    return deck_job()


def _make(cd, words):
    from audio import anki, transcribe
    from scanning import archives
    s, js = anki.get_settings(), get_settings()
    deck = js["prestudy_deck"]
    extra = ["OtomeCD::PRESTUDY::" + anki.tag_safe(cd["title"])]
    subs, base = {}, archives.effective(cd["audio_dir"])
    try:
        anki.call("createDeck", s, deck=deck)
        for w in words:
            u = w["use"]
            try:
                if u["transcript"] not in subs:
                    path = transcribe.resolve(cd["audio_dir"], u["transcript"])
                    if not path:
                        raise anki.AnkiError("its subtitles aren't in the CD's folder any more")
                    subs[u["transcript"]] = transcribe.read_subtitles(path)
                if w["spelling"] in in_anki([w["spelling"]]):
                    raise anki.AnkiError("already in Anki")
                card = anki.build_pick(cd, os.path.join(base, u["track"]), u["track"], subs[u["transcript"]],
                                       u["line"], u["start"], u["end"], None, u.get("track_no") or None, "web",
                                       headword=(w["spelling"], w.get("reading"), w.get("meanings")))
                have = anki.call("modelFieldNames", s, modelName=card["model"]) or []
                fields = {k: v for k, v in card["fields"].items() if k in have}
                if have and not fields.get(have[0]):
                    fields[have[0]] = card["expression"]
                anki.call("addNote", s, note={"deckName": deck, "modelName": card["model"], "fields": fields,
                                              "tags": card["tags"] + extra,
                                              "options": {"allowDuplicate": False, "duplicateScope": "collection"}})
                _deck["made"].append(w["spelling"])
            except anki.AnkiError as e:
                why = "already in Anki" if "duplicate" in str(e).lower() else str(e)
                _deck["skipped"].append({"word": w["spelling"], "why": why})
            _deck["done"] += 1
        _deck.update(state="done", deck=deck, finished=time.time())
        if _deck["made"]:
            from core import diary      # the Diary's learning log
            diary.log_learning("prestudy", cd["id"], data={"deck": deck, "cards": len(_deck["made"]),
                                                            "words": _deck["made"][:200]})
    except Exception as e:
        _deck.update(state="error", error=str(e), finished=time.time())


def activity_jobs():
    """The library job and the pre-study deck job, shaped for the Activity panel (core/activity.py)."""
    out = []
    j = dict(_job)
    if j.get("id"):
        j.pop("queued", None)
        j["kind"] = "jiten-" + (j.get("kind") or "rate")
        j["phase"] = j.get("step") or ""
        out.append(j)
    d = dict(_deck)
    if d.get("id"):
        d["kind"] = "prestudy"
        d["phase"] = f"{d.get('title', '')}" if d.get("state") == "running" else ""
        out.append(d)
    return out


# ---------------------------------------------------------------- Anki → Jiten

def anki_to_jiten(dry_run=False):
    """Mark the words of the user's reviewed Anki cards as known on Jiten. Returns {found, resolved, sent}."""
    from audio import anki
    s, js = anki.get_settings(), get_settings()
    ids = anki.call("findCards", s, query=js["sync_query"]) or []
    pairs = {}
    for i in range(0, len(ids), 500):
        for c in anki.call("cardsInfo", s, cards=ids[i:i + 500]) or []:
            f = c.get("fields") or {}
            word = anki.plain((f.get(js["sync_word_field"]) or {}).get("value", "")).strip()
            reading = anki.plain((f.get(js["sync_reading_field"]) or {}).get("value", "")).strip()
            reading = re.sub(r"\[[^\]]*\]|\s", "", reading) if "[" in reading else reading
            if word and len(word) <= 40:
                pairs.setdefault(word, reading or None)
    resolved = []
    items = list(pairs.items())
    for i in range(0, len(items), 500):
        body = {"pairs": [{"word": w, "reading": r} if r else {"word": w} for w, r in items[i:i + 500]]}
        resolved += (call("/api/user/vocabulary/resolve-words", body) or {}).get("resolved") or []
    cards = [{"wordId": r["wordId"], "spelling": r["word"], "state": "known"} for r in resolved if r.get("wordId")]
    if not dry_run:
        for i in range(0, len(cards), 1000):
            call("/api/user/vocabulary/import-from-ids", {"cards": cards[i:i + 1000]})
    return {"found": len(pairs), "resolved": len(cards), "sent": 0 if dry_run else len(cards)}
