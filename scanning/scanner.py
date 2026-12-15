r"""Scan folder to add: match the audio on your PC against the catalogs, without importing any files.

A folder tree is read (nothing in it is changed or copied) and every release in it
is matched to a CD in your library or in a local catalog:

    PRINCE OF BRIDE\                 series folder: its name picks the series
      Vol.1 Kanade\01 ….mp3          release folder (audio directly inside)
      Vol.2\Disc 1\ Disc 2\          disc folders are part of their release
      Vol.3.rar                      loose item (archive or single audio file)

Inside a series folder only that series' CDs are candidates, so a volume number
("Vol.2", "2nd Night", "第二巻") plus a character or VA name is enough. Folders
with generic names (AUDIO, MP3, FLAC…) are skipped when looking for the series,
including up to two folders above the one you scanned.

Matched CDs are added (or, when already in the library, marked) as owned, the
folder is remembered in cds.local_path, and CD / WEB RIP is set from the audio
format. Embedded tags (album, catalogue number, track titles) are read with
mutagen when it's installed; a scan works without it, just with less to compare.
"""
import collections
import difflib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor, wait

from core import db, store_ids
from scanning import folderparts
from core import library

AUDIO_EXT = {".mp3", ".flac", ".wav", ".m4a", ".m4b", ".aac", ".ogg", ".opus", ".wma", ".ape", ".aiff",
             ".aif", ".wv", ".tta", ".dsf", ".alac"}
LOSSLESS_EXT = {".flac", ".wav", ".ape", ".aiff", ".aif", ".wv", ".tta", ".dsf", ".alac"}
ARCHIVE_EXT = {".rar", ".zip", ".7z"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
SUB_EXT = {".srt", ".lrc", ".ass", ".vtt"}
DISC = re.compile(r"^(?:disc|disk|cd|dvd)[\s_.\-]*(?:\d+|[a-d])(?![a-z])", re.I)
SKIP_DIRS = {"$recycle.bin", "system volume information", "@eadir", ".git"}
# folder names that say nothing about the series (compared after skey())
GENERIC = {"audio", "audios", "audiofiles", "mp3", "flac", "wav", "m4a", "aac", "alac", "lossless", "rip", "rips",
           "cd", "cds", "cdrip", "disc", "discs", "tracks", "music", "files", "drama", "dramacd", "dramacds",
           "audiodrama", "newfolder", "download", "downloads", "extracted", "unpacked", "mp3320", "320", "v0"}
# folders of extras (PVs, samples, songs, store bonuses): kept with their release, never matched by volume alone
EXTRAS = re.compile(r"(?i)sample|trailer|promotion|\bpv\b|\bmv\b|\bcm\b|soundtrack|\bost\b|songs?\b|music|bonus|tokuten|"
                    r"特典|おまけ|extra|preview|fan content|banner|icon|art\b|scan|booklet|official site|mirror")
COVER_NAMES = re.compile(r"^(?:cover|folder|front|jacket|jk|album ?art)", re.I)
CATNO = re.compile(r"(?<![A-Z0-9])([A-Z]{2,6}-\d{3,6})(?!\d)")
FORMAT_WORDS = re.compile(r"[\[(（【][^\])）】]*(?:flac|mp3|wav|aac|m4a|kbps|320|24bit|hi-?res|rip|web|lossless)[^\])）】]*[\])）】]", re.I)
JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")
KANJI_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
ORDINAL_SUFFIX = {1: "st", 2: "nd", 3: "rd"}
MAX_DEPTH = 14

_scans = {}
_lock = threading.Lock()


# ---------------------------------------------------------------- names

def skey(s):
    """Series key: letters, digits and kana/kanji only (Corpse†Heart = CORPSE HEART)."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[\W_]+", "", s)


def series_score(folder, name):
    """0–1: how well a folder name fits a series name (plural 's' and small typos allowed)."""
    return key_score(skey(folder), skey(name))


def key_score(a, b):
    if not a or not b:
        return 0
    if a == b or a.rstrip("s") == b.rstrip("s"):
        return 1.0
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 5 and short in long_ and len(short) / len(long_) >= 0.5:
        return 0.8      # DIABOLIK LOVERS → DIABOLIK LOVERS MORE,BLOOD
    if short == b and (len(b) >= 6 or (JAPANESE.search(b) and len(b) >= 3)) and b in a:
        return 0.75     # 1st Season 新撰組 黙秘録 勿忘草 (Shinsengumi…) → 勿忘草
    if len(short) / len(long_) < 0.7:
        return 0
    sm = difflib.SequenceMatcher(None, a, b)
    if sm.quick_ratio() < 0.85:
        return 0
    ratio = sm.ratio()
    return ratio if ratio >= 0.85 else 0


def is_generic(name):
    return skey(name) in GENERIC


def folder_label(name):
    """A folder name without a list number or date in front: "01 Criminale!" → "Criminale!"."""
    t = re.sub(r"^\s*[\[(（【]\s*\d{2,4}[./\-]\d{1,2}(?:[./\-]\d{1,2})?\s*[\])）】]\s*", "", name)
    return re.sub(r"^\s*\d{1,3}(?:\s*[.)\-_]\s*|\s+)(?=\D)", "", t).strip() or name


DESCRIPTIVE = {"drama", "dramas", "cd", "cds", "series", "complete", "collection", "sfw", "nsfw", "audio", "rip", "rips",
               "wav", "mp3", "flac", "vol", "vols", "volume", "season", "the", "of", "and", "all", "set", "full", "jp"}


def _words(s):
    return re.findall(r"[a-z]+|\d+", unicodedata.normalize("NFKC", s or "").lower())


def variant(folder, series):
    """The words a folder adds to its series' name, when it names a sub-series:
    "Dance with Devils -Charming Book-" → "charmingbook", "MOTTO LIP ON MY PRINCE" → "motto".
    None for descriptions ("BRIDE of PRINCE Drama CD"), Japanese names and folders that don't repeat the series."""
    label = folder_label(folder)
    if JAPANESE.search(label) or JAPANESE.search(series or ""):
        return None
    same = lambda a, b: a == b or a.rstrip("s") == b.rstrip("s")
    fw, sw = _words(label), _words(series)
    if not sw or not all(any(same(t, f) for f in fw) for t in sw):
        return None
    rest = [f for f in fw if not any(same(f, t) for t in sw) and f not in DESCRIPTIVE and not f.isdigit()]
    rest = "".join(rest)
    return rest if len(rest) >= 4 else None


def _kanji_number(s):
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        tens, _, ones = s.partition("十")
        return KANJI_NUM.get(tens, 1) * 10 + KANJI_NUM.get(ones, 0)
    return KANJI_NUM.get(s)


def _roman(s):
    vals = {"i": 1, "v": 5, "x": 10}
    total, prev = 0, 0
    for ch in reversed(s.lower()):
        v = vals[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


def volume(text, leading=True):
    """Volume number in a folder name or title: Vol.2, vol,2, 2nd Night, #02, No.3, Ch.1, 第二巻, 第5日目, Vol.Ⅲ. None if there's none.
    leading=False ignores a bare number in front ("01 Criminale!" is a list number, not volume 1)."""
    t = unicodedata.normalize("NFKC", text or "")
    m = re.search(r"(?i)(?<![a-z])(?:vol(?:ume)?|no|night|story|episode|ep|act|file|case|chapter|ch|#)\s*[.,]?\s*(\d{1,3})(?!\d)", t)
    if m:
        return int(m.group(1))
    m = re.search(r"(?i)vol(?:ume)?\s*\.?\s*([ivx]{1,5})(?![a-z])", t)
    if m:
        return _roman(m.group(1))
    for m in re.finditer(r"(?<!\d)(\d{1,2})\s?(st|nd|rd|th|ST|ND|RD|TH)(?![a-z])", t):
        n = int(m.group(1))
        if m.group(2).lower() == ("th" if 10 <= n % 100 <= 20 else ORDINAL_SUFFIX.get(n % 10, "th")):
            return n
    m = re.search(r"第\s*(\d{1,3}|[一二三四五六七八九十]{1,3})\s*(?:[巻話夜弾章幕号集]|日目)", t)
    if m:
        return _kanji_number(m.group(1))
    m = re.match(r"\s*(\d{1,2})(?:[\s._\-)]|$)", t) if leading else None
    return int(m.group(1)) if m else None


def clean_title(name):
    """A folder or file name without its extension, part number and [FLAC]-style format tags."""
    t = re.sub(r"(?i)\.part0*1$", "", os.path.splitext(name)[0]) if os.path.splitext(name)[1].lower() in \
        AUDIO_EXT | folderparts.VIDEO_EXTS | ARCHIVE_EXT else name
    t = FORMAT_WORDS.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip(" -_.") or name


def audio_format(exts):
    """CD for lossless rips, WEB RIP for lossy ones; None when the folder has no audio."""
    if not exts:
        return None
    return "CD" if all(e in LOSSLESS_EXT for e in exts) else "WEB RIP"


# ---------------------------------------------------------------- reading the tree

def _entries(path):
    try:
        with os.scandir(path) as it:
            ents = list(it)
    except OSError:
        return [], [], [], []
    files = [e for e in ents if e.is_file(follow_symlinks=False)]
    dirs = sorted((e for e in ents if e.is_dir(follow_symlinks=False)
                   and e.name.lower() not in SKIP_DIRS and not e.name.startswith(".")), key=lambda e: e.name.lower())
    ext = lambda e: os.path.splitext(e.name)[1].lower()
    tracks = set(folderparts.tracks_in(path, [e.name for e in files]))
    audio = sorted((e.path for e in files if e.name in tracks), key=str.lower)
    archives = sorted((e.path for e in files if ext(e) in ARCHIVE_EXT and not _later_part(e.name)), key=str.lower)
    other = [e.path for e in files if e.name not in tracks and ext(e) not in ARCHIVE_EXT]
    return audio, archives, dirs, other


def _later_part(name):
    """Second and later volumes of a split archive (x.part2.rar) are part of the first."""
    m = re.search(r"(?i)\.part0*(\d+)\.rar$", name)
    return bool(m and int(m.group(1)) > 1)


def _has_audio(path, depth=0):
    audio, _, dirs, _ = _entries(path)
    return bool(audio) or (depth < 3 and any(_has_audio(d.path, depth + 1) for d in dirs))


BONUS_PART = re.compile(r"voice\s*box|ボイスボックス|特典|おまけ|オマケ|omake|bonus|tokuten|extra|トーク|talk|コメント|comment|メッセージ", re.I)
NO_SE = re.compile(r"(?<![a-z])(?:no|non|without|w/?o)[\s_\-]*(?:se|sfx)(?![a-z])|(?:se|ＳＥ|効果音|水音)\s*(?:なし|無し?|抜き|off)", re.I)


def _main_part(parts):
    """Of a work's part folders (SE / no-SE versions, main story, bonus…), the one to take the track list from."""
    rank = lambda d: (bool(BONUS_PART.search(d.name)) and "本編" not in d.name, bool(NO_SE.search(d.name)),
                      "本編" not in d.name and "本篇" not in d.name, d.name.lower())
    return min(parts, key=rank)


def _audio_under(path):
    out = []
    for dp, dns, fns in os.walk(path):
        dns.sort()
        out += sorted((os.path.join(dp, f) for f in folderparts.tracks_in(dp, fns)), key=str.lower)
    return out


def walk(root, should_stop=lambda: False, log=lambda n: None):
    """Every release under root: [{path, kind, name, audio:[paths], extra:[paths], parent}]."""
    items, seen = [], [0]

    def visit(path, depth):
        if should_stop() or depth > MAX_DEPTH:
            return
        seen[0] += 1
        log(seen[0])
        audio, archives, dirs, other = _entries(path)
        discs = [d for d in dirs if DISC.match(d.name) and _entries(d.path)[0]]
        rest = [d for d in dirs if d not in discs]
        nested = [d for d in rest if _has_audio(d.path)]
        # SE / no-SE versions, main story, bonus, formats: parts of this release, not releases of their own
        parts = [d for d in nested if folderparts.is_part(d.name, numbered=False)]
        others = [d for d in nested if d not in parts]
        if others and folderparts.one_work([d.name for d in nested], numbered=False):
            parts, others = nested, []      # "X" and "X_Voice Box": one release
        if len(audio) >= 2 or discs or ((audio or parts) and not others):
            rest = [d for d in rest if not EXTRAS.search(d.name) and d not in parts
                    and not folderparts.is_part(d.name, numbered=False)]
            tracks = list(audio)
            for d in discs:
                tracks += _entries(d.path)[0]
            if not tracks and parts:
                tracks = _audio_under(_main_part(parts).path)
            items.append({"path": path, "kind": "folder", "name": os.path.basename(path) or path,
                          "audio": tracks, "extra": other + [p for d in discs for p in _entries(d.path)[3]],
                          "parent": os.path.dirname(path), "discs": len(discs)})
        else:
            for a in audio:     # one loose file among release folders, e.g. a bonus CD
                items.append({"path": a, "kind": "file", "name": os.path.basename(a), "audio": [a],
                              "extra": [o for o in other if os.path.splitext(o)[0] == os.path.splitext(a)[0]],
                              "parent": path, "discs": 0})
            for a in archives:
                items.append({"path": a, "kind": "archive", "name": os.path.basename(a), "audio": [],
                              "extra": [], "parent": path, "discs": 0})
        for d in rest:
            visit(d.path, depth + 1)

    visit(os.path.normpath(root), 0)
    return items


DATE_TAG = re.compile(r"^\d{4}(?:-\d{2}(?:-\d{2})?)?$")
SEASON_TAG = re.compile(r"(?:season|シーズン)\s*0*([0-9]{1,2})", re.I)


def tag_date(text):
    """A date tag as a date, or the season a tag names instead ("Under:Doll Season 2" -> "Season 2").
    Rippers sometimes put the season in the date tag; it must never be read as a release date."""
    text = (text or "").strip()
    if not text:
        return None, None
    if DATE_TAG.match(text):
        return text[:10], None
    m = SEASON_TAG.search(text)
    return None, (f"Season {m.group(1)}" if m else None)


def read_tags(paths, limit=300):
    """Album, catalogue no., date, track titles and total length from the files' own tags (needs mutagen)."""
    out = {"album": None, "catalog_no": None, "date": None, "season": None, "titles": [], "duration": 0, "read": False}
    try:
        import mutagen
    except ImportError:
        return out
    albums, catnos, dates, seasons = (collections.Counter() for _ in range(4))
    for p in paths[:limit]:
        try:
            f = mutagen.File(p, easy=True)
        except Exception:
            f = None
        if f is None:
            continue
        out["read"] = True
        if getattr(f, "info", None) and getattr(f.info, "length", None):
            out["duration"] += f.info.length
        tags = f.tags or {}
        get = lambda k: (tags.get(k) or [None])[0] if hasattr(tags, "get") else None
        try:
            if get("album"):
                albums[str(get("album")).strip()] += 1
            if get("catalognumber"):
                catnos[str(get("catalognumber")).strip()] += 1
            if get("date"):
                day, season = tag_date(str(get("date")))
                if day:
                    dates[day] += 1
                elif season:
                    seasons[season] += 1
            out["titles"].append(str(get("title")).strip() if get("title") else None)
        except (ValueError, KeyError, TypeError):
            out["titles"].append(None)
    out["album"] = albums.most_common(1)[0][0] if albums else None
    out["catalog_no"] = catnos.most_common(1)[0][0] if catnos else None
    out["date"] = dates.most_common(1)[0][0] if dates else None
    out["season"] = seasons.most_common(1)[0][0] if seasons else None
    if not any(out["titles"]):
        out["titles"] = []
    out["duration"] = int(out["duration"])
    return out


def describe(item):
    """What the scan knows about one release, from its name, files and tags."""
    files = item["audio"]
    exts = sorted({os.path.splitext(p)[1].lower() for p in files})
    tags = read_tags(files)
    title = clean_title(item["name"])
    texts = [item["name"], tags["album"] or "", tags["catalog_no"] or ""]
    catnos = sorted({m for t in texts for m in CATNO.findall(unicodedata.normalize("NFKC", t).upper())})
    subs = [p for p in item["extra"] if os.path.splitext(p)[1].lower() in SUB_EXT]
    images = [p for p in item["extra"] if os.path.splitext(p)[1].lower() in IMAGE_EXT]
    cover = next((p for p in images if COVER_NAMES.match(os.path.basename(p))), images[0] if len(images) == 1 else None)
    return {"title": title, "volume": volume(title),
            "catalog_nos": catnos, "ids": sorted(store_ids.from_text(" ".join(texts))), "tracks": len(files), "discs": item.get("discs", 0),
            "formats": [e.lstrip(".").upper() for e in exts], "format": audio_format(exts),
            "subtitles": len(subs), "tags": tags, "cover_file": cover,
            "size": sum(_size(p) for p in files) if files else _size(item["path"])}


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


# ---------------------------------------------------------------- what to match against

class Pool:
    """Library CDs and local catalog CDs, indexed by series, for one scan."""

    def __init__(self, only=None):
        """only: the source keys whose catalogs to match against (None = every catalog)."""
        from importers import SOURCES
        self.sources, self.skipped = [], set()
        for src in SOURCES.values():
            if src.status != "ready" or not hasattr(src, "catalog"):
                continue
            if only is not None and src.key not in only:
                self.skipped.add(src.key)
                continue
            try:
                cat = src.catalog()
            except Exception:
                cat = None
            if not cat:
                continue
            counts = collections.Counter(str(r.get("series_id")) for r in cat.records.values() if r.get("series_id"))
            series = [(sid, s.get("name") or "", skey(s.get("name")), skey(s.get("description") or s.get("name_jp")),
                       counts[str(sid)]) for sid, s in cat.series.items() if counts.get(str(sid))]
            self.sources.append((src, cat, series))
        self.library = db.list_cds()
        self.by_path = {os.path.normcase(os.path.normpath(c["local_path"])): c
                        for c in self.library if c.get("local_path")}
        self._series_cache = {}
        self._records = {}
        self._by_id = None

    def by_ids(self, ids):
        """Catalog records that carry one of these store ids ("dlsite:RJ223122", "pokedora:133091")."""
        if not ids:
            return []
        if self._by_id is None:
            self._by_id = collections.defaultdict(list)
            for src, cat, _ in self.sources:
                for r in cat.records.values():
                    for i in store_ids.of(r):
                        self._by_id[i].append((src, r))
        out = []
        for i in sorted(ids):
            out += [(src, r) for src, r in self._by_id.get(i, ()) if not any(r is o for _, o in out)]
        return out

    def find_series(self, name):
        """Series matching a folder name: [{source, id, name, score, count}], best first, one per source."""
        if name in self._series_cache:
            return self._series_cache[name]
        hits, k = [], skey(folder_label(name))
        for src, cat, series in self.sources:
            best = None
            for sid, sname, sk, alt, n in series:
                sc = max(key_score(k, sk), key_score(k, alt) if alt else 0)
                if sc and (not best or (sc, n) > (best["score"], best["count"])):
                    best = {"source": src.key, "source_name": src.name, "id": str(sid), "name": sname,
                            "score": round(sc, 2), "count": n}
            if best:
                hits.append(best)
        lib = collections.Counter(c["series"] for c in self.library if c.get("series")
                                  and max(key_score(k, skey(c["series"])), key_score(k, skey(c.get("series_jp")))))
        for sname, n in lib.most_common(1):
            hits.append({"source": "library", "source_name": "Your library", "id": sname, "name": sname,
                         "score": round(max(key_score(k, skey(sname)), 0.01), 2), "count": n})
        hits.sort(key=lambda h: (-h["score"], -h["count"]))
        self._series_cache[name] = hits
        return hits

    def series_candidates(self, hits):
        out = []
        for h in hits:
            if h["source"] == "library":
                out += [library_candidate(c) for c in self.library if c.get("series") == h["id"]]
                continue
            key = (h["source"], h["id"])
            if key not in self._records:
                src = next(s for s, _, _ in self.sources if s.key == h["source"])
                try:
                    self._records[key] = src.series_releases(h["id"])[1]
                except Exception:
                    self._records[key] = []
            out += [catalog_candidate(r) for r in self._records[key]]
        return out

    def search_candidates(self, info, limit=12):
        """No series folder: look the release up by catalogue number, then by title, everywhere."""
        out, queries = [], list(info["catalog_nos"])
        for src, r in self.by_ids(info_ids(info)):     # same DLsite / pokedora / Amazon id: the same CD
            try:
                out.append(catalog_candidate(_public(src, r)))
            except Exception:
                pass
        found_by_id = len(out)
        words = [w for w in re.split(r"\s+", info["title"]) if len(skey(w)) >= 2 and not CATNO.fullmatch(w)]
        if words:
            queries.append(" ".join(words[:6]))
        if info["tags"].get("album"):
            queries.append(info["tags"]["album"])
        for q in queries:
            for src, cat, _ in self.sources:
                try:
                    recs = cat.search_records(q, limit=limit)
                except Exception:
                    recs = []
                for r in recs:
                    try:
                        out.append(catalog_candidate(_public(src, r)))
                    except Exception:
                        pass
            if len(out) > found_by_id:
                break
        keys = [k for k in (db.norm(info["title"]), db.norm(info["tags"].get("album"))) if len(k) >= 4]
        cats = {db.norm_catalog(c) for c in info["catalog_nos"]}
        for c in self.library:
            names = [db.norm(c.get("title")), db.norm(c.get("title_jp"))]
            if (cats and db.norm_catalog(c.get("catalog_no")) in cats) or \
                    any(k and n and (k == n or (len(k) >= 6 and k in n)) for k in keys for n in names):
                out.append(library_candidate(c))
        return out


ONLINE_BUDGET = 25      # seconds a typed search waits for the online sources
_online_pool = ThreadPoolExecutor(max_workers=8)


def online_sources(pool):
    """Connected sources that look things up on their website (local catalogs are already in the pool)."""
    from importers import SOURCES
    local = {src.key for src, _, _ in pool.sources} | getattr(pool, "skipped", set())
    return [s for s in SOURCES.values() if s.status == "ready" and "search" in s.supports
            and s.key not in local and not getattr(s, "catalog_only", False)]


def _online_search(src, query):
    """Releases one site finds for a typed search; a site that only lists series gives its best series."""
    from importers.base import site_query
    res = src.search(site_query(query), src.quick_search)
    recs = list(res.get("releases") or [])
    if not recs and res.get("series") and "series" in src.supports:
        k = skey(query)
        fit = lambda s: max(key_score(k, skey(s.get("name"))), key_score(k, skey(s.get("name_jp"))))
        best = max(res["series"], key=fit)
        if fit(best):
            recs = src.series_releases(best["id"])[1]
    return recs


def online_candidates(sources, query, budget=ONLINE_BUDGET, label=None):
    """Ask every online source at once; returns (candidates, notes about sites that failed or were slow).
    With a label (the CD's title) the console shows what is being asked of whom, then what came back."""
    from importers.base import short_error
    if label:
        library.console(f"Checking {label[:50]} for \"{query[:40]}\" on {', '.join(s.name for s in sources)} ...")
    futures = {_online_pool.submit(_online_search, src, query): src for src in sources}
    done, pending = wait(futures, timeout=budget)
    out, notes, said = [], [], []
    for fut, src in futures.items():
        if fut in pending:
            notes.append(f"{src.name} didn't answer within {budget} s.")
            said.append(f"{src.name} timed out")
            continue
        try:
            found = [catalog_candidate(r) for r in fut.result()]
            out += found
            said.append(f"{src.name} {len(found)}")
        except Exception as e:
            notes.append(short_error(e, src.name))
            said.append(f"{src.name} failed")
    if label:
        library.console("  - complete: " + ", ".join(said))
    return out, notes


def _public(src, rec):
    for conv in ("_out", "_from_catalog"):
        if hasattr(src, conv):
            return getattr(src, conv)(rec)
    from core import catalogs
    return catalogs.public(rec)


def info_ids(info):
    """The store ids a scanned release or library CD is known by (its own, and DLsite codes in its catalogue nos.)."""
    ids = set(info.get("ids") or ())
    for c in info.get("catalog_nos") or ():
        ids |= store_ids.from_text(c)
    return ids


def library_candidate(cd):
    return {"key": f"cd:{cd['id']}", "kind": "library", "title": cd["title"], "title_jp": cd.get("title_jp"),
            "title_romaji": cd.get("title_romaji"),
            "series": cd.get("series"), "series_order": cd.get("series_order"), "catalog_no": cd.get("catalog_no"),
            "release_date": cd.get("release_date"), "runtime": cd.get("runtime"),
            "track_titles": [t.get("title") for t in cd.get("tracks") or []][:80],
            "voice_actors": [{k: v.get(k) for k in ("name", "name_jp", "character")} for v in cd.get("voice_actors") or []],
            "cover": f"/covers/{cd['cover_path']}" if cd.get("cover_path") else None,
            "existing_id": cd["id"], "owned": bool(cd.get("owned")), "local_path": cd.get("local_path"),
            "source": cd.get("source") or "library", "formats": cd.get("formats") or []}


def catalog_candidate(rec):
    return {"key": f"{rec.get('source')}:{rec.get('source_id')}", "kind": "catalog", "record": rec,
            "title": rec.get("title"), "title_jp": rec.get("title_jp"), "title_romaji": rec.get("title_romaji"),
            "series": rec.get("series"),
            "series_order": rec.get("series_order"), "catalog_no": rec.get("catalog_no"),
            "release_date": rec.get("release_date"), "runtime": rec.get("runtime"),
            "track_titles": [t.get("title") for t in rec.get("tracks") or []][:80],
            "voice_actors": [{k: v.get(k) for k in ("name", "name_jp", "character")} for v in rec.get("voice_actors") or []],
            "cover": rec.get("cover_url"), "source": rec.get("source")}


# ---------------------------------------------------------------- scoring

def cand_volume(c, series_name=None):
    if isinstance(c.get("series_order"), (int, float)) and c["series_order"] == int(c["series_order"]):
        return int(c["series_order"])
    t = c.get("title") or ""
    if series_name:     # "Requiem（2） Vol.3" — the series' own number isn't the volume
        t = re.sub(re.escape(series_name), " ", t, flags=re.I)
    return volume(t)


CV_IN_TITLE = re.compile(r"CV\s*[.:：]\s*([^\s,、/)）】&＆]+)", re.I)


def score(info, c, series_name=None):
    """(points, reasons) for how well candidate c fits a scanned release."""
    pts, why = 0, []
    ckeys = [skey(c.get("title")), skey(c.get("title_jp"))]
    for sub in info.get("subfolders") or ():     # "02 Criminale! F" between the series folder and Vol.01
        if any(sub in ck for ck in ckeys if ck):
            pts += 2
            why.append("sub-series")
            break
    for rest in info.get("variants") or ():
        if not any(rest in ck for ck in ckeys if ck):
            pts -= 10       # "Dance with Devils -Charming Book-" isn't an EverSweet volume
            why.append("other sub-series")
            break
    text = unicodedata.normalize("NFKC", " ".join(filter(None, [info["name"], info["tags"].get("album")]))).lower()
    if info["catalog_nos"] and c.get("catalog_no") and \
            db.norm_catalog(c["catalog_no"]) in {db.norm_catalog(x) for x in info["catalog_nos"]}:
        pts += 10
        why.append("catalogue no.")
    ours = info_ids(info)
    if ours and c.get("record"):
        theirs = c.setdefault("ids", sorted(store_ids.of(c["record"])))
        shared = ours & set(theirs)
        if shared:
            pts += 12
            why.append(store_ids.label(min(shared)))
        elif any(i.startswith("dlsite:") for i in ours) and any(i.startswith("dlsite:") for i in theirs):
            pts -= 4        # both are on DLsite, as different works
    keys = [k for k in (db.norm(info["title"]), db.norm(info["tags"].get("album"))) if len(k) >= 3]
    names = [db.norm(c.get("title")), db.norm(c.get("title_jp"))]
    if any(k == n for k in keys for n in names if n):
        pts += 8
        why.append("same title")
    elif any(len(k) >= 6 and k in n for k in keys for n in names if n):
        pts += 3
        why.append("title")
    cores = [db.norm(k) for k in info.get("cores") or ()]       # the title without shop decoration
    if "same title" not in why and "title" not in why and any(
            k in n for k in cores if len(k) >= 4 for n in names if n):
        pts += 3
        why.append("title")
    if info.get("date") and c.get("release_date") == info["date"]:
        pts += 3
        why.append("release date")
    if info.get("circle") and c.get("label") and db.norm(info["circle"]) == db.norm(c["label"]):
        pts += 2
        why.append("label")
    cand_cvs = {db.norm(x) for va in c.get("voice_actors") or [] for x in (va.get("name"), va.get("name_jp")) if x}
    cand_cvs |= {db.norm(x) for t in (c.get("title"), c.get("title_jp")) for x in CV_IN_TITLE.findall(t or "")}
    ours = {db.norm(x) for x in info.get("cvs") or ()}
    if ours and cand_cvs and not any(a in b or b in a for a in ours for b in cand_cvs if a and b):
        pts -= 4        # same series, but another character's volume
    v, cv = info["volume"], cand_volume(c, series_name)
    if v is not None and cv is not None:
        if v == cv:
            pts += 3
            why.append(f"vol. {v}")
        else:
            pts -= 4
    tokens = [t for t in re.split(r"[\s_\-・,.、()（）\[\]「」【】]+", text)
              if (JAPANESE.search(t) and len(t) >= 2) or len(t) >= 4]
    for va in c.get("voice_actors") or []:
        ch = unicodedata.normalize("NFKC", va.get("character") or "").replace(" ", "").lower()
        if ch and len(ch) >= 2 and (ch in text.replace(" ", "") or any(t in ch for t in tokens if JAPANESE.search(t))):
            pts += 3
            why.append(va["character"])
            break
    for va in c.get("voice_actors") or []:
        jp = (va.get("name_jp") or "").replace(" ", "")
        name = (va.get("name") or "").lower()
        if (jp and jp in text.replace(" ", "")) or (name and len(name) >= 5 and name in text):
            pts += 2
            why.append(va.get("name"))
            break
    if c.get("track_titles") and len(c["track_titles"]) == info["tracks"]:
        pts += 1
        why.append(f"{info['tracks']} tracks")
    return pts, why


def _same_cd(a, b, series_name):
    """Two catalogs' entries for one CD (otomex and REJET both list Corpse†Heart 1st Night)."""
    if a.get("catalog_no") and db.norm_catalog(a["catalog_no"]) == db.norm_catalog(b.get("catalog_no")):
        return True
    if db.norm(a.get("title_jp") or a.get("title")) == db.norm(b.get("title_jp") or b.get("title")):
        return True
    va, vb = cand_volume(a, series_name), cand_volume(b, series_name)
    chars = lambda c: {(v.get("character") or "").replace(" ", "") for v in c.get("voice_actors") or []} - {""}
    return va is not None and va == vb and bool(chars(a) & chars(b))


def match(info, cands, series_name=None, in_series=False):
    """Rank candidates: [(points, reasons, cand)], and how sure the best one is ("sure", "maybe" or None).
    Extras (PVs, samples, bonus CDs) need a title or catalogue no. match: a volume number alone isn't enough."""
    ranked = []
    if info.get("extra"):
        in_series = False
    for c in cands:
        pts, why = score(info, c, series_name)
        ranked.append([pts, why, c])
    if in_series and info["volume"] is not None:
        same_vol = [r for r in ranked if cand_volume(r[2], series_name) == info["volume"]]
        distinct = []
        for r in same_vol:
            if not any(_same_cd(r[2], d[2], series_name) for d in distinct):
                distinct.append(r)
        if len(distinct) == 1:
            for r in same_vol:
                r[0] += 2
    ranked.sort(key=lambda r: (-r[0], r[2]["kind"] != "library", r[2]["kind"] == "catalog" and not r[2].get("track_titles")))
    # a library CD and the catalog entry it came from are one CD: keep the library one
    lib_ids = {r[2]["existing_id"] for r in ranked if r[2]["kind"] == "library"}
    out = []
    for r in ranked:
        c = r[2]
        if c["kind"] == "catalog":
            if "existing_id" not in c:      # (setdefault would look it up again even when it's known)
                c["existing_id"] = db.find_existing(c["record"])
            if c["existing_id"] in lib_ids:
                continue
        if any(o[2]["key"] == c["key"] for o in out):
            continue
        out.append(r)
    if not out or out[0][0] <= 0:
        return out, None
    best = out[0]
    rival = next((r for r in out[1:] if not _same_cd(r[2], best[2], series_name)), None)
    clear = rival is None or best[0] - rival[0] >= 2
    strong = ({"catalogue no.", "same title", "title"} | set(store_ids.LABELS.values())) & set(best[1])
    # a volume number alone could be any series' Vol.3: a name, title or catalogue no. must agree too
    named = [w for w in best[1] if not w.startswith("vol. ") and not w.endswith(" tracks")]
    if info.get("extra"):
        return out, ("maybe" if best[0] >= 5 and strong else None)
    if best[0] >= 5 and clear and named and (in_series or strong):
        return out, "sure"
    if best[0] >= 3 and (in_series or strong):
        return out, "maybe"
    return out, None


# ---------------------------------------------------------------- one scan

def _ancestors(path, root, extra=2):
    """Folders from path's parent up to root, then up to `extra` folders above root."""
    root = os.path.normcase(os.path.normpath(root))
    out, p, above = [], os.path.normpath(path), None
    while True:
        parent = os.path.dirname(p)
        if parent == p:
            break
        if above is None and os.path.normcase(p) == root:
            above = 0
        if above is not None:
            if above >= extra:
                break
            above += 1
        out.append(parent)
        p = parent
    return out


def _series_folder(item, root, pool):
    """The nearest folder above a release whose name is a series, with its catalog matches."""
    for d in _ancestors(item["path"], root):
        name = os.path.basename(d)
        if not name or is_generic(name):
            continue
        hits = pool.find_series(name)
        if hits:
            return d, hits
    return None, []


def _between(path, top):
    """Folder names between top and path (exclusive of both), outermost first."""
    rel = os.path.relpath(os.path.dirname(path), top) if top else "."
    return [] if rel in (".", "") or rel.startswith("..") else rel.split(os.sep)


def _series_covers(folder):
    """Images named vol1.jpg / 01.png anywhere under a series folder (e.g. "Covers & Character Sheets\\Covers")."""
    out = {}
    for base, dirs, files in os.walk(folder):
        if base[len(folder):].count(os.sep) > 3:
            dirs[:] = []
            continue
        for f in files:
            stem, ext = os.path.splitext(f)
            m = re.fullmatch(r"(?i)(?:vol(?:ume)?[\s._-]*)?0*(\d{1,3})", stem)
            if m and ext.lower() in IMAGE_EXT:
                out.setdefault(int(m.group(1)), os.path.join(base, f))
    return out


def status_of(item):
    best = next((c for c in item["candidates"] if c["key"] == item["pick"]), None)
    if item.get("linked"):
        return "linked"
    if not best:
        return "none"
    if item["confidence"] != "sure":
        return "possible"
    if best.get("existing_id"):
        return "owned" if best.get("owned") else "mark_owned"
    return "add"


def _apply_match(scan, item, hits, series_name, folder):
    pool = scan["pool"]
    info = item["info"]
    cands = pool.series_candidates(hits) if hits else []
    if cands:
        ranked, conf = match(info, cands, series_name, in_series=True)
    else:       # no series folder: look it up everywhere by catalogue no. and title
        ranked, conf = match(info, pool.search_candidates(info), None, in_series=False)
    item["confidence"] = conf
    item["candidates"] = [_row(info, c, pts, why, series_name) for pts, why, c in ranked[:8]]
    item["pick"] = item["candidates"][0]["key"] if conf else None
    for pts, why, c in ranked[:8]:
        scan["records"][c["key"]] = c
    known = pool.by_path.get(os.path.normcase(os.path.normpath(item["path"])))
    item["linked"] = known["id"] if known else None
    if known:
        item["pick"] = f"cd:{known['id']}"
        if not any(c["key"] == item["pick"] for c in item["candidates"]):
            c = library_candidate(known)
            scan["records"][c["key"]] = c
            item["candidates"].insert(0, _row(info, c, 99, ["this folder"], series_name))
        item["confidence"] = "sure"
    if folder and info["volume"] is not None and not info["cover_file"]:
        info["cover_file"] = scan["covers"].setdefault(folder, _series_covers(folder)).get(info["volume"])
    item["status"] = status_of(item)


def agreement(info, c, series_name=None):
    """How much of what both sides know agrees, as a whole percent (None when there's nothing to compare):
    title, catalogue no., volume, voice actor, track count and release date."""
    checks = []
    keys = [k for k in (db.norm(info["title"]), db.norm(info["tags"].get("album")),
                        *(db.norm(x) for x in info.get("cores") or ())) if k and len(k) >= 3]
    names = [n for n in (db.norm(c.get("title")), db.norm(c.get("title_jp"))) if n]
    if keys and names:
        checks.append(any(k == n or (len(k) >= 4 and (k in n or n in k)) for k in keys for n in names))
    if info["catalog_nos"] and c.get("catalog_no"):
        checks.append(db.norm_catalog(c["catalog_no"]) in {db.norm_catalog(x) for x in info["catalog_nos"]})
    v, cv = info.get("volume"), cand_volume(c, series_name)
    if v is not None and cv is not None:
        checks.append(v == cv)
    ours = {db.norm(x) for x in info.get("cvs") or ()}
    theirs = {db.norm(x) for va in c.get("voice_actors") or [] for x in (va.get("name"), va.get("name_jp")) if x}
    theirs |= {db.norm(x) for t in (c.get("title"), c.get("title_jp")) for x in CV_IN_TITLE.findall(t or "")}
    if ours and theirs:
        checks.append(any(a in b or b in a for a in ours for b in theirs if a and b))
    n = len([t for t in c.get("track_titles") or [] if t])
    if info.get("tracks") and n:
        checks.append(abs(info["tracks"] - n) <= max(1, n // 10))
    if info.get("date") and c.get("release_date"):
        checks.append(c["release_date"] == info["date"])
    return round(100 * sum(checks) / len(checks)) if checks else None


def _row(info, c, pts, why, series_name=None):
    """A candidate as the page shows it: its points, the reasons, and how much of its data agrees."""
    return dict(_client(c), score=pts, why=why, match=agreement(info, c, series_name))


def _client(c):
    return {**{k: v for k, v in c.items() if k != "record"}, "volume": cand_volume(c, c.get("series"))}


def cover_file(scan_id, item_id):
    """The cover image found next to a scanned release (only files the scan itself found are served)."""
    it = get_scan(scan_id)["items"][int(item_id)]
    return it["info"].get("cover_file")


WEB_BUDGET = 20         # seconds one release waits for the websites during a scan
CONF_RANK = {None: 0, "maybe": 1, "sure": 2}


def web_queries(info):
    """What to type into a website's search for a scanned release: its catalogue no., then its title."""
    out = list(info["catalog_nos"][:1])
    album = (info["tags"].get("album") or "").strip()
    words = [w for w in re.split(r"\s+", info["title"]) if len(skey(w)) >= 2 and not CATNO.fullmatch(w)]
    for q in (album, " ".join(words[:6]), " ".join(words[:2]), words[0] if words and len(skey(words[0])) >= 3 else ""):
        if q and q not in out:
            out.append(q)
    return out


def _web_match(scan, item, srcs):
    """Ask the chosen websites about a release the local catalogs couldn't settle; keep their answer if it's better."""
    info, found = item["info"], []
    for q in web_queries(info):
        found, _ = online_candidates(srcs, q, budget=WEB_BUDGET, label=item["name"])
        if found:
            break
    if not found:
        return
    have = [scan["records"][c["key"]] for c in item["candidates"] if c["key"] in scan["records"]]
    ranked, conf = match(info, have + found, None, in_series=False)
    if not ranked or (CONF_RANK[conf] <= CONF_RANK[item["confidence"]] and item["candidates"]):
        return
    item["confidence"] = conf
    item["candidates"] = [_row(info, c, pts, why) for pts, why, c in ranked[:8]]
    item["pick"] = item["candidates"][0]["key"] if conf else None
    for pts, why, c in ranked[:8]:
        scan["records"][c["key"]] = c
    item["status"] = status_of(item)


def _web_pass(scan, job, web):
    from importers import SOURCES
    srcs = [SOURCES[k] for k in web if k in SOURCES and SOURCES[k].status == "ready"]
    todo = [it for it in scan["items"] if it["status"] in ("none", "possible")]
    if not srcs or not todo:
        return
    job.update(phase="Searching the web…", total=len(todo), done=0)
    with ThreadPoolExecutor(max_workers=3) as ex:
        futures = [ex.submit(lambda it=it: None if job["cancel"] else _web_match(scan, it, srcs)) for it in todo]
        for fut in futures:
            try:
                fut.result()
            except Exception as e:
                library.console(f"[scan    ] web lookup failed: {e}")
            job["done"] += 1


def run_scan(root, job, sources=None, web=None):
    pool = Pool(sources)
    job.update(phase="Reading folders…")
    items = walk(root, should_stop=lambda: job["cancel"],
                 log=lambda n: job.update(current=f"{n} folders read"))
    scan = {"id": job["scan_id"], "root": root, "pool": pool, "records": {}, "covers": {}, "items": [],
            "groups": {}, "created": time.time()}
    job.update(phase="Matching…", total=len(items), done=0)
    for n, it in enumerate(items):
        if job["cancel"]:
            break
        job["current"] = it["name"]
        info = describe(it)
        info["name"] = it["name"]
        folder, hits = _series_folder(it, root, pool)
        between = _between(it["path"], folder or root)
        info["extra"] = bool(EXTRAS.search(it["name"])) or any(EXTRAS.search(b) for b in _between(it["path"], root))
        series_key = skey(hits[0]["name"]) if hits else ""
        info["series_key"] = series_key
        named = ([os.path.basename(folder)] if folder else []) + between     # the series folder can name a sub-series too
        info["subfolders"] = [k for k in (skey(folder_label(b)) for b in named)
                              if len(k) >= 4 and k != series_key and not is_generic(k)]
        info["variants"] = [v for v in (variant(b, hits[0]["name"]) for b in named) if v] if hits else []
        if info["volume"] is None:      # Vol.04 ルチア\CRIMINALE… — the volume is on the folder above
            info["volume"] = next((v for v in (volume(b, leading=False) for b in reversed(between)) if v is not None), None)
        gkey = folder or it["parent"]
        if gkey not in scan["groups"]:
            options = hits or []
            scan["groups"][gkey] = {"key": gkey, "folder": os.path.basename(gkey) or gkey, "path": gkey,
                                    "series": options[0]["name"] if options else None,
                                    "matched": [h for h in options if h["score"] >= (options[0]["score"] if options else 0) - 0.1],
                                    "options": options, "items": []}
        g = scan["groups"][gkey]
        item = {"id": n, "path": it["path"], "kind": it["kind"], "name": it["name"],
                "rel": os.path.relpath(it["path"], root) if it["path"] != root else os.path.basename(root),
                "group": gkey, "info": info}
        _apply_match(scan, item, g["matched"], g["series"], folder)
        g["items"].append(n)
        scan["items"].append(item)
        job["done"] = n + 1
    if web and not job["cancel"]:
        _web_pass(scan, job, web)
    with _lock:
        _scans[scan["id"]] = scan
        for k in [k for k, v in _scans.items() if time.time() - v["created"] > 7200]:
            _scans.pop(k, None)
    return scan


def public_scan(scan):
    items = []
    for it in scan["items"]:
        info = dict(it["info"])
        info["cover_file"] = bool(info.get("cover_file"))
        items.append({**{k: v for k, v in it.items() if k != "info"}, "info": info})
    groups = [{k: v for k, v in g.items()} for g in scan["groups"].values()]
    counts = collections.Counter(it["status"] for it in scan["items"])
    return {"scan_id": scan["id"], "root": scan["root"], "groups": groups, "items": items, "counts": counts,
            "tags_read": any(it["info"]["tags"]["read"] for it in scan["items"]),
            "mutagen": _have_mutagen()}


def _have_mutagen():
    try:
        import mutagen  # noqa: F401
        return True
    except ImportError:
        return False


def start_scan(root, sources=None, web=None):
    """sources: the catalog source keys to match against (None = all of them);
    web: websites to search for releases the catalogs couldn't settle (slow, so off unless chosen)."""
    root = os.path.normpath(os.path.expanduser((root or "").strip().strip('"')))
    if not root or not os.path.isdir(root):
        raise ValueError("That folder doesn't exist — check the path.")
    job = {"id": uuid.uuid4().hex[:12], "kind": "scan", "scan_id": uuid.uuid4().hex[:12], "state": "running",
           "phase": "Loading catalogs…", "done": 0, "total": 0, "current": None, "cancel": False, "error": None}
    library._jobs[job["id"]] = job

    def run():
        try:
            scan = run_scan(root, job, set(sources) if sources is not None else None, web)
            job["result"] = public_scan(scan)
            job["state"] = "cancelled" if job["cancel"] else "done"
            library.console(f"[scan    ] {root}: {len(scan['items'])} releases")
        except Exception as e:
            job.update(state="error", error=f"{type(e).__name__}: {e}")
        finally:
            job["current"] = None

    threading.Thread(target=run, daemon=True).start()
    return job


def get_scan(scan_id):
    with _lock:
        scan = _scans.get(scan_id)
    if not scan:
        raise KeyError("That scan expired — scan the folder again.")
    return scan


def set_series(scan_id, group_key, choice):
    """Pick another series for a folder (choice: "source:id", or None for "no series")."""
    scan = get_scan(scan_id)
    g = scan["groups"].get(group_key)
    if not g:
        raise KeyError("Unknown folder.")
    if choice:
        hit = next((h for h in g["options"] if f"{h['source']}:{h['id']}" == choice), None)
        if not hit:
            raise KeyError("Unknown series.")
        g["matched"], g["series"] = [hit], hit["name"]
    else:
        g["matched"], g["series"] = [], None
    for n in g["items"]:
        it = scan["items"][n]
        _apply_match(scan, it, g["matched"], g["series"], g["path"] if g["matched"] else None)
    return public_scan(scan)


def search_item(scan_id, item_id, query, online=True):
    """Candidates for one release from a typed search (for "No match" items): local catalogs,
    the library and, unless online=False, every online source too."""
    scan = get_scan(scan_id)
    it = scan["items"][int(item_id)]
    if re.match(r"^https?://", query.strip(), re.I):     # a pasted page link: that page's CDs, ranked as usual
        from importers import source_for_url
        try:
            res = source_for_url(query.strip()).fetch_url(query.strip())
        except Exception as e:
            return {"item": it["id"], "candidates": [], "errors": [str(e)]}
        ranked, _ = match(it["info"], [catalog_candidate(r) for r in res["releases"]], None, in_series=False)
        for pts, why, c in ranked:
            scan["records"][c["key"]] = c
        found = [_row(it["info"], c, pts, why) for pts, why, c in ranked]
        have = {c["key"] for c in it["candidates"]}
        it["candidates"] += [c for c in found if c["key"] not in have]
        return {"item": it["id"], "candidates": found, "errors": []}
    info = dict(it["info"], title=query, catalog_nos=CATNO.findall(unicodedata.normalize("NFKC", query).upper()),
                tags=dict(it["info"]["tags"], album=None))
    cands, notes = scan["pool"].search_candidates(info, limit=30), []
    if online:
        found, notes = online_candidates(online_sources(scan["pool"]), query)
        cands += found
    ranked, _ = match(info, cands, None, in_series=False)
    for pts, why, c in ranked[:15]:
        scan["records"][c["key"]] = c
    found = [_row(info, c, pts, why) for pts, why, c in ranked[:15]]
    have = {c["key"] for c in it["candidates"]}
    it["candidates"] += [c for c in found if c["key"] not in have]
    return {"item": it["id"], "candidates": found, "errors": notes}


# ---------------------------------------------------------------- adding to the library

def _copy_cover(path, stem):
    if not path or not os.path.isfile(path) or os.path.getsize(path) < 1024:
        return None
    name = library._safe(stem) + os.path.splitext(path)[1].lower()
    shutil.copyfile(path, os.path.join(db.COVERS_DIR, name))
    return name


def _owned_patch(cd, it, set_format):
    patch = {"owned": True, "local_path": it["path"], "audio_dir": it["path"]}
    fmt = it["info"].get("format")
    if set_format and fmt and fmt not in (cd.get("formats") or []):
        patch["formats"] = (cd.get("formats") or []) + [fmt]
    if not cd.get("cover_path") and it["info"].get("cover_file"):
        patch["cover_path"] = _copy_cover(it["info"]["cover_file"], f"scan-{cd['id']}-{uuid.uuid4().hex[:6]}")
    return patch


def created_record(scan, it):
    """A new CD made from the files alone (for releases no catalog has, e.g. a store bonus)."""
    info, g = it["info"], scan["groups"].get(it["group"]) or {}
    titles = info["tags"].get("titles") or []
    rec = {"title": info["tags"].get("album") or info["title"], "series": g.get("series") or None,
           "catalog_no": (info["catalog_nos"] or [None])[0], "release_date": info["tags"].get("date"),
           "subseries": info["tags"].get("season"),
           "series_order": info["volume"], "voice_actors": [], "tags": [], "source": None,
           "tracks": [{"no": n + 1, "title": t, "duration": None} for n, t in enumerate(titles) if t] if titles else []}
    if info["tags"].get("duration"):
        s = info["tags"]["duration"]
        rec["runtime"] = f"{s // 60}:{s % 60:02d}"
    if JAPANESE.search(rec["title"]):
        rec["title_jp"] = rec["title"]
    if any(w in rec["title"] for w in ("特典", "購入特典")):
        rec["cd_type"] = "Tokuten (特典)"
    return {k: v for k, v in rec.items() if v not in (None, "")} | {"voice_actors": [], "tags": []}


def start_add(scan_id, picks, set_format=True):
    """picks: [{"id": item id, "key": candidate key | "create"}]. Everything added is marked owned."""
    scan = get_scan(scan_id)
    job = {"id": uuid.uuid4().hex[:12], "kind": "scan-add", "state": "running", "total": len(picks), "done": 0,
           "current": None, "results": [], "error": None}
    library._jobs[job["id"]] = job

    def run():
        for p in picks:
            it = scan["items"][int(p["id"])]
            job["current"] = it["name"]
            try:
                key = p.get("key")
                if key == "create":
                    rec = created_record(scan, it)
                    rec["owned"] = True
                    rec["local_path"] = it["path"]
                    rec["audio_dir"] = it["path"]
                    if set_format and it["info"].get("format"):
                        rec["formats"] = [it["info"]["format"]]
                    rec["cover_path"] = _copy_cover(it["info"].get("cover_file"), f"scan-{uuid.uuid4().hex[:10]}")
                    cd_id, action = db.insert_cd(rec), "added"
                else:
                    c = scan["records"].get(key)
                    if not c:
                        raise KeyError("Unknown match — scan again.")
                    cd_id = c.get("existing_id") or (db.find_existing(c["record"]) if c["kind"] == "catalog" else None)
                    action = "marked"
                    if not cd_id:
                        action, cd_id = library.save_record(c["record"], update_existing=False)
                        if action == "skipped":     # already in the library under another source: just mark it
                            action = "marked"
                    cd = db.get_cd(cd_id)
                    if not cd:
                        raise KeyError("That CD is no longer in the library — scan again.")
                    db.update_cd(cd_id, _owned_patch(cd, it, set_format))
                from meta import series_fill
                series_fill.fill(cd_id)
                job["results"].append({"title": it["name"], "action": action, "id": cd_id})
            except Exception as e:
                job["results"].append({"title": it["name"], "action": "error", "error": str(e)})
            job["done"] += 1
        # a catalog's cover can turn out to be a "no image" placeholder (removed once seen 3 times),
        # so CDs still without a cover get the one from their own folder
        for p, r in zip(picks, job["results"]):
            it = scan["items"][int(p["id"])]
            cd = db.get_cd(r["id"]) if r.get("id") else None
            if cd and it["info"].get("cover_file") and not (
                    cd.get("cover_path") and os.path.exists(os.path.join(db.COVERS_DIR, cd["cover_path"]))):
                try:
                    db.update_cd(cd["id"], {"cover_path": _copy_cover(it["info"]["cover_file"], f"scan-{cd['id']}-{uuid.uuid4().hex[:6]}")})
                except OSError:
                    pass
        job["current"] = None
        job["state"] = "done"
        library.console("[scan    ] added: " + ", ".join(
            f"{sum(1 for r in job['results'] if r['action'] == a)} {a}" for a in ("added", "marked", "error")
            if any(r["action"] == a for r in job["results"])))

    threading.Thread(target=run, daemon=True).start()
    return job


# ---------------------------------------------------------------- folder helpers

def pick_folder():
    """Windows folder picker (run in its own process so it can't hang the server). None if cancelled."""
    code = ("import tkinter, tkinter.filedialog as f; r = tkinter.Tk(); r.withdraw(); r.attributes('-topmost', True);"
            "p = f.askdirectory(title='Scan folder to add'); print(p or '', end='')")
    try:
        # -X utf8: the child's stdout otherwise uses the Windows code page and fails on Japanese folder names
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True,
                             encoding="utf-8", timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return os.path.normpath(out.stdout.strip()) if out.stdout.strip() else None


def _explorer_windows():
    """{hwnd: title} of every visible File Explorer window."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value == "CabinetWClass" and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            found[hwnd] = title.value
        return True

    user32.EnumWindows(visit, 0)
    return found


def _raise_explorer(before, folder):
    # The server isn't the foreground app, so Windows opens Explorer behind the browser and only flashes
    # its taskbar button. Borrowing the foreground app's input queue lets SetForegroundWindow through
    # (a synthetic Alt press would too, but browsers react to Alt and take focus back).
    import ctypes
    user32 = ctypes.windll.user32
    for _ in range(30):
        time.sleep(0.1)
        windows = _explorer_windows()
        fresh = [h for h in windows if h not in before]
        # Explorer may reuse an open window instead of making a new one; that one's title is the folder's
        # name, or its full path when "Display the full path in the title bar" is on
        reused = [h for h, t in windows.items()
                  if t.split(" - File Explorer")[0] in (folder, os.path.basename(folder))]
        hwnd = (fresh or reused or [None])[0]
        if hwnd:
            break
    else:
        return
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg_thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    me = ctypes.windll.kernel32.GetCurrentThreadId()
    attached = fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, fg_thread, False)


def open_folder(path):
    target = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.path.isdir(target):
        raise FileNotFoundError("That folder isn't there any more.")
    if os.name == "nt":
        before = set(_explorer_windows())
        if os.path.isfile(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(target)
        threading.Thread(target=_raise_explorer, args=(before, os.path.normpath(target)),
                         daemon=True).start()
    else:
        subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", target])
