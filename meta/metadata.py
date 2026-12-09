"""Search for metadata: fill in library CDs that never matched a source (manual entries,
import-file rows, CDs made from a scanned folder).

Each chosen CD is looked up the way "Scan folder to add" looks up a folder — its
series' releases in the local catalogs, the catalogs by catalogue no. and title,
and (optionally) every online source — and ranked with the scanner's scoring
(catalogue no., title, volume, character and VA names). The user reviews the best
match per CD; applying one only fills fields that are still empty, so nothing
typed by hand is replaced.
"""
import os
import re
import threading
import time
import unicodedata
import uuid

from core import db
from scanning import dupes
from core import library, store_ids
from scanning import scanner
from importers import SOURCES, source_for_url
from meta import series_fill

FILL_FIELDS = ("title_jp", "release_date", "catalog_no", "jan", "label", "series", "series_jp", "series_order",
               "cd_type", "scenario", "illustrator", "synopsis", "characters", "tracks", "bonuses", "runtime",
               "genres", "original_work", "original_author", "dummy_head", "credits")
FILL_LABELS = dict(library.FIELD_LABELS, jan="JAN", series_jp="Japanese series", series_order="Series no.",
                   synopsis="Story", characters="Characters", bonuses="Bonuses")
MAX_CANDIDATES = 6
MAX_TERMS = 4       # online search terms tried per CD
# fields shown side by side when the CD and the match both have a value and they differ;
# the CD's own value stays unless the user picks the found one
PICKABLE = tuple(f for f in dupes.LABELS if f not in ("title_en",))

_records = {}       # job id -> {cd_id: [full candidate records]}; kept out of the polled job
_pools = {}         # job id -> the loaded catalogs, reused by typed searches


def _empty(v):
    return v in (None, "", [], {})


def source_name(key):
    return SOURCES[key].name if key in SOURCES else library.SOURCE_NAMES.get(key, key)


def info_for(cd):
    """A library CD described like a scanned folder, so scanner.match() can rank candidates for it."""
    title = dupes.clean_title(cd.get("title")) or cd.get("title") or ""
    title_jp = dupes.clean_title(cd.get("title_jp")) if cd.get("title_jp") else None
    texts = [cd.get("title") or "", cd.get("title_jp") or "", cd.get("catalog_no") or ""]
    catnos = {m for t in texts for m in scanner.CATNO.findall(unicodedata.normalize("NFKC", t).upper())}
    own = (cd.get("catalog_no") or "").strip().upper()     # a DLsite id (RJ01666112) has no hyphen, so CATNO misses it
    if re.fullmatch(r"[A-Z]{2}\d{6,8}", own):
        catnos.add(own)
    catnos = sorted(catnos)
    vol = cd.get("series_order")
    vol = int(vol) if isinstance(vol, (int, float)) and vol == int(vol) else \
        scanner.volume(title, leading=False) or scanner.volume(title_jp or "", leading=False)
    # name: everything the CD says about itself, searched for character and VA names
    name = " ".join(filter(None, [cd.get("title"), cd.get("title_jp"),
                                  *[v.get("name_jp") or v.get("name") for v in cd.get("voice_actors") or []],
                                  *[v.get("character") for v in cd.get("voice_actors") or []]]))
    # "Dance with Devils -Charming Book- Vol.1" names a sub-series: EverSweet's Vol.1 isn't it
    latin = re.sub(r"\s+", " ", scanner.JAPANESE.sub(" ", title)).strip()     # without "レム" etc.
    sub = scanner.variant(latin, cd["series"]) if cd.get("series") and latin else None
    circle, date = shop_tags(cd.get("title"))
    cvs = [n for t in texts[:2] for n in dupes.CV_NAME.findall(unicodedata.normalize("NFKC", t))]
    return {"name": name, "title": title, "volume": vol, "catalog_nos": catnos, "ids": sorted(store_ids.of(cd)),
            "cores": [c for c in (core_title(cd.get("title_jp")), core_title(cd.get("title"))) if len(c) >= 4],
            "circle": circle, "date": date, "cvs": cvs,
            "tracks": len(cd.get("tracks") or []), "subfolders": [], "variants": [sub] if sub else [], "extra": False,
            "tags": {"album": title_jp if title_jp and title_jp != title else None, "titles": [],
                     "catalog_no": cd.get("catalog_no"), "date": cd.get("release_date")}}


def shop_tags(title):
    """(circle, release date) from a "[circle][YYMMDD] title" prefix; either may be None."""
    circle = date = None
    prefix = re.match(r"^(\s*\[[^\]]*\])+", unicodedata.normalize("NFKC", title or ""))
    for tag in re.findall(r"\[([^\]]*)\]", prefix.group(0)) if prefix else []:
        m = re.fullmatch(r"(\d\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", tag.strip())
        if m:
            date = f"20{m[1]}-{m[2]}-{m[3]}"
        elif not circle and not tag.strip().isdigit():
            circle = tag.strip()
    return circle, date


_DASHES = "-–—−~〜～"
_SUBTITLE = re.compile(rf"\s[{_DASHES}][^{_DASHES}]+[{_DASHES}]\s*$")


_WAVE_SUBTITLE = re.compile(r"[~〜～][^~〜～]+[~〜～]\s*$")      # 本題〜サブタイトル〜 needs no space
_DECOR = re.compile(r"[~〜～★☆♪♫♡♥♦◆◇●○■□▲△▽▼※]")      # marks shops put in titles that catalogs don't


def core_title(title):
    """The part of a shop-style title that names the work:
    "[01619909]〈配信限定・共通特典付き〉甘く熟した発情 -婚約者×上司-【出演：土門熱】" -> "甘く熟した発情"."""
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(r"^(\s*\[[^\]]*\])+", " ", t)       # [circle][date] prefixes
    t = re.sub(r"【[^】]*】|〈[^〉]*〉|《[^》]*》", " ", t)
    t = re.sub(r"\([^)]*\)", " ", t)        # a series nickname like "(ラスパレ)" isn't the main title
    t = re.sub(r"\s+", " ", t).strip()
    t = _SUBTITLE.sub("", t)
    t = _WAVE_SUBTITLE.sub("", t)
    t = " ".join(w for w in t.split() if "×" not in w)      # taglines like 元教え子×一途×執着
    t = t.replace("○", "").replace("●", "")                 # censoring marks inside a word
    return re.sub(r"\s+", " ", _DECOR.sub(" ", t)).strip()


def nicknames(title):
    """Bracketed short names, e.g. "Lúst pəˈrād (ラスパレ)" -> ["ラスパレ"]; only tried after the main title."""
    found = re.findall(r"\(([^)]+)\)", unicodedata.normalize("NFKC", title or ""))
    return [n.strip() for n in found if not re.match(r"\s*CV\b", n, re.I)]


def online_queries(cd, info):
    """Online search terms, main title first: the core title and shorter forms of it, then catalogue no.,
    the full title, and last any bracketed nickname."""
    cores = [core_title(cd.get("title_jp")), core_title(cd.get("title"))]
    # a trailing character name ("その距離、10歳 日下部凛也") can make a site find nothing: drop up to two words
    shorter = [" ".join(c.split()[:-n]) for c in cores for n in (1, 2) if len(c.split()) > n]
    own = (cd.get("catalog_no") or "").strip().upper()      # the CD's own code is the most precise query
    exact = own if re.fullmatch(r"[A-Z]{2}\d{6,8}", own) else None
    raw = [exact, *cores, *shorter, (info["catalog_nos"] or [None])[0],
           info["tags"]["album"], info["title"],
           *[core_title(n) for n in nicknames(cd.get("title_jp")) + nicknames(cd.get("title"))],
           info["circle"]]         # last: it lists the circle's other works, but date and label then pick the right one
    out = []
    for q in raw:
        if q and len(q) >= 2 and q not in out:
            out.append(q)
    return out


def _taken_elsewhere(cd, existing_id):
    """True when the catalogue entry already belongs to a different library CD. Two folder imports may share
    one DLsite code (RJ01048209 and RJ01048209-HL-02), so both can take it; "Scan for duplicates" then
    offers to merge them."""
    if existing_id in (None, cd["id"]):
        return False
    other = db.get_cd(existing_id)
    return not (other and cd.get("source") == "folder" == other.get("source"))


def candidates_for(cd, pool, online, notes, taken=None):
    """[(points, reasons, candidate)] best first, and the scanner's confidence ("sure" / "maybe" / None).
    `taken` (a set) collects the ids of other library CDs that already are a found entry."""
    info = info_for(cd)
    cands, series_name = [], None
    if cd.get("series"):
        hits = [h for h in pool.find_series(cd["series"]) if h["source"] != "library" and h["score"] >= 0.8]
        if hits:
            series_name = hits[0]["name"]
            cands += pool.series_candidates(hits)
    cands += [c for c in pool.search_candidates(info, limit=20) if c["kind"] == "catalog"]
    if online:
        sites = set()
        for q in online_queries(cd, info)[:MAX_TERMS]:      # until two sites have answered, so one site's gaps get filled
            found, errs = scanner.online_candidates(scanner.online_sources(pool), q, label=cd.get("title") or q)
            for e in errs:
                notes[e.split(":")[0]] = e
            cands += found
            sites |= {c.get("source") for c in found}
            if len(sites) >= 2:
                break
    # dropped before ranking, so the scanner's "sure" is about what's left
    links = {cd.get("source_url"), *[l.get("url") for l in cd.get("links") or []]} - {None}
    keep = []
    for c in cands:
        rec = c.get("record")
        if c["kind"] != "catalog" or not rec:
            continue        # other library CDs are duplicates, not metadata (see Scan for duplicates)
        if (rec.get("source"), str(rec.get("source_id"))) == (cd.get("source"), str(cd.get("source_id"))):
            continue        # the CD's own entry (e.g. its import-file row)
        if rec.get("source_url") in links:
            continue        # already linked to this one
        c["existing_id"] = db.find_existing(rec)
        if _taken_elsewhere(cd, c["existing_id"]):
            if taken is not None:
                taken.add(c["existing_id"])
            continue        # another library CD already is this entry
        keep.append(c)
    ranked, conf = scanner.match(info, keep, series_name, in_series=bool(series_name))
    ranked = [r for r in ranked if r[0] > 0][:MAX_CANDIDATES]
    return ranked, conf if ranked else None


def in_library(ids):
    """[{id, title}] for the library CDs that already are what a search found: shown on a row with no
    match, so "nothing found" doesn't hide that the CD is a duplicate (and can be merged into one of them)."""
    out = []
    for i in sorted(ids):
        other = db.get_cd(i)
        if other:
            out.append({"id": other["id"], "title": other.get("title_jp") or other["title"]})
    return out


def manual_info(cd, query):
    """info_for(cd), but searching for what the user typed instead of what the CD says about itself."""
    info = info_for(cd)
    q = unicodedata.normalize("NFKC", query).upper()
    catnos = scanner.CATNO.findall(q) + re.findall(r"(?<![A-Z0-9])[RBV]J\d{6,8}(?!\d)", q)     # incl. DLsite ids / links
    return dict(info, title=query, catalog_nos=catnos, variants=[], name=f"{query} {info['name']}",
                tags=dict(info["tags"], album=None, catalog_no=None))


def search_manual(job_id, cd_id, query, online=True):
    """Candidates for one CD from a typed search, for when the automatic match found nothing
    or the wrong thing. Replaces that CD's row in the search job."""
    store = _records.get(job_id)
    job = library._jobs.get(job_id)
    if store is None or job is None:
        raise KeyError("Those search results expired — search again.")
    query = (query or "").strip()
    if not query:
        raise ValueError("Type a title, series or catalogue no. to search for.")
    cd = db.get_cd(int(cd_id))
    if not cd:
        raise KeyError("That CD was deleted.")
    pool = _pools.get(job_id) or _pools.setdefault(job_id, scanner.Pool())
    info = manual_info(cd, query)
    by_link = re.match(r"https?://", query, re.I) is not None
    notes = {}
    if by_link:     # a pasted page link: read that page instead of searching
        try:
            cands = [scanner.catalog_candidate(r) for r in source_for_url(query).fetch_url(query).get("releases") or []]
        except Exception as e:
            raise ValueError(str(e))
    else:
        cands = [c for c in pool.search_candidates(info, limit=30) if c["kind"] == "catalog"]
    if online and not by_link:
        found, errs = scanner.online_candidates(scanner.online_sources(pool), query, label=cd.get("title") or query)
        cands += found
        for e in errs:
            notes[e.split(":")[0]] = e
    links = {cd.get("source_url"), *[l.get("url") for l in cd.get("links") or []]} - {None}
    keep, taken = [], set()
    for c in cands:
        rec = c.get("record")
        if not rec or (rec.get("source"), str(rec.get("source_id"))) == (cd.get("source"), str(cd.get("source_id"))):
            continue
        if rec.get("source_url") in links and not by_link:
            continue
        c["existing_id"] = db.find_existing(rec)
        if _taken_elsewhere(cd, c["existing_id"]):
            taken.add(c["existing_id"])
            continue
        keep.append(c)
    ranked, _ = scanner.match(info, keep, None, in_series=False)
    if by_link:     # the user named the page, so it is a candidate whatever the title says
        ranked = [r if r[0] > 0 else [1, ["link you gave"], r[2]] for r in ranked]
    ranked = [r for r in ranked if r[0] > 0][:MAX_CANDIDATES]
    records = _filled_records(ranked)
    store[cd["id"]] = records
    # the user picked these by hand: show them as possible matches, never pre-ticked as "sure"
    row = {"cd_id": cd["id"], "title": cd["title"], "title_jp": cd.get("title_jp"), "cover_path": cd.get("cover_path"),
           "confidence": "maybe" if ranked else None, "manual": query, "in_library": in_library(taken),
           "candidates": [_summary(cd, pts, why, dict(c, record=r), False)
                          for (pts, why, c), r in zip(ranked, records)]}
    job["results"] = [row if r["cd_id"] == cd["id"] else r for r in job["results"]]
    if not any(r["cd_id"] == cd["id"] for r in job["results"]):
        job["results"].append(row)
    return {"row": row, "errors": list(notes.values())}


def conflicts(cd, rec):
    """[{field, label, ours, theirs}] where both have a value and they differ."""
    out = []
    for f in PICKABLE:
        if f == "cover":
            ours = cd.get("cover_path") if cd.get("cover_path") and                 os.path.exists(os.path.join(db.COVERS_DIR, cd["cover_path"])) else None
            theirs = rec.get("cover_url") if rec.get("cover_url") and re.match(r"^https?://", rec["cover_url"]) else None
            same = False        # a downloaded copy can't be compared without fetching it
        else:
            ours = dupes._value(cd, f)
            theirs = [{k: v.get(k) for k in ("name", "name_jp", "character")} for v in rec.get(f) or []]                 if f == "voice_actors" else rec.get(f)
            same = not _empty(ours) and not _empty(theirs) and dupes._same(f, ours, theirs)
        if not _empty(ours) and not _empty(theirs) and not same:
            out.append({"field": f, "label": dupes.LABELS[f], "ours": ours, "theirs": theirs})
    return out


def plan(cd, rec, picks=None):
    """What applying rec to cd would change: (update dict, [human-readable change]).
    Empty fields are filled; a field that already has a value only changes when picks[field] == "theirs"."""
    data, changes = {}, []
    picks = {f: v for f, v in (picks or {}).items() if v == "theirs"}
    for f in FILL_FIELDS:
        if _empty(cd.get(f)) and not _empty(rec.get(f)):
            data[f] = v = rec[f]
            label = FILL_LABELS.get(f, f)
            if f == "tracks":
                changes.append(f"{len(v)} tracks")
            elif isinstance(v, bool):
                changes.append(label)
            elif isinstance(v, list):
                changes.append(f"{label} ({len(v)})")
            elif f in ("synopsis", "characters"):
                changes.append(label)
            else:
                changes.append(f"{label}: {str(v)[:50]}")
    if rec.get("voice_actors"):
        if not cd.get("voice_actors"):
            data["voice_actors"] = rec["voice_actors"]
            changes.append("Cast: " + ", ".join(v.get("name") or "" for v in rec["voice_actors"])[:70])
        elif "voice_actors" not in picks:   # keep our cast, add Japanese names / characters the source knows
            by_key = {db.norm(k): v for v in rec["voice_actors"] for k in (v.get("name"), v.get("name_jp")) if k}
            merged, added = [], 0
            for v in cd["voice_actors"]:
                hit = by_key.get(db.norm(v.get("name"))) or by_key.get(db.norm(v.get("name_jp")))
                nv = {"name": v["name"], "name_jp": v.get("name_jp"), "character": v.get("character")}
                for k in ("name_jp", "character"):
                    if hit and not nv.get(k) and hit.get(k):
                        nv[k] = hit[k]
                        added += 1
                merged.append(nv)
            if added:
                data["voice_actors"] = merged
                changes.append(f"{added} cast detail{'s' if added != 1 else ''} (Japanese names / characters)")
    new_tags = [t for t in rec.get("tags") or [] if t.lower() not in {x.lower() for x in cd.get("tags") or []}]
    if new_tags:
        data["tags"] = (cd.get("tags") or []) + new_tags
        changes.append("Tags: + " + ", ".join(new_tags))
    have = {t["key"] for t in cd.get("tag_items") or [] if t.get("key")}
    new_genres = [t for t in rec.get("genre_tags") or [] if t["key"] not in have]
    if new_genres:
        data["genre_tags"] = [t for t in cd.get("tag_items") or [] if t.get("origin") == "source" and t.get("key")] + new_genres
        changes.append(f"Genre tags: + {len(new_genres)}")
    cover_missing = not cd.get("cover_path") or not os.path.exists(os.path.join(db.COVERS_DIR, cd["cover_path"]))
    if (cover_missing or picks.get("cover")) and (rec.get("cover_url") or rec.get("cover_file")):
        changes.append("Cover")
    for c in conflicts(cd, rec):
        f = c["field"]
        if f in picks and f != "cover":
            data[f] = rec[f]
            changes.append(f"{c['label']} → found version")
    return data, changes


def _summary(cd, pts, why, c, sure):
    rec = c["record"]
    return {"source": rec.get("source"), "source_name": source_name(rec.get("source")),
            "source_url": rec.get("source_url"), "title": rec.get("title"), "title_jp": rec.get("title_jp"),
            "series": rec.get("series"), "release_date": rec.get("release_date"), "catalog_no": rec.get("catalog_no"),
            "label": rec.get("label"), "cover_url": rec.get("cover_url"),
            "voice_actors": [v.get("name") for v in rec.get("voice_actors") or []],
            "points": pts, "why": why, "sure": sure, "changes": plan(cd, rec)[1], "conflicts": conflicts(cd, rec)}


def _filled_records(ranked):
    """Each candidate's record, with the best one read in full when it is a shop hit: a shop's
    search answers with titles and prices only, which would show as "nothing to add"."""
    recs = [c["record"] for _, _, c in ranked]
    if recs:
        recs[0] = library.refresh_record(recs[0])
    return recs


def start_search(cd_ids, online=True):
    cd_ids = [int(i) for i in cd_ids]
    job = {"id": uuid.uuid4().hex[:12], "kind": "metadata", "state": "running", "total": len(cd_ids), "done": 0,
           "phase": "Loading the catalogs…", "current": None, "results": [], "notes": {}, "cancel": False,
           "started": time.time(), "online": online, "sources": []}
    library._jobs[job["id"]] = job
    for old in [k for k in _records if time.time() - library._jobs.get(k, {}).get("started", 0) > 6 * 3600]:
        _records.pop(old, None)
        _pools.pop(old, None)
    store = _records[job["id"]] = {}

    def run():
        try:
            pool = _pools[job["id"]] = scanner.Pool()
            job["sources"] = [s.name for s, _, _ in pool.sources] + \
                ([s.name for s in scanner.online_sources(pool)] if online else [])
            job["phase"] = None
            for cd_id in cd_ids:
                if job["cancel"]:
                    job["state"] = "cancelled"
                    return
                cd = db.get_cd(cd_id)
                if not cd:
                    job["done"] += 1
                    continue
                job["current"] = cd["title"]
                row = {"cd_id": cd_id, "title": cd["title"], "title_jp": cd.get("title_jp"),
                       "cover_path": cd.get("cover_path"), "candidates": []}
                try:
                    taken = set()
                    ranked, conf = candidates_for(cd, pool, online, job["notes"], taken)
                    row["in_library"] = in_library(taken)
                    records = _filled_records(ranked)
                    store[cd_id] = records
                    row["confidence"] = conf
                    row["candidates"] = [_summary(cd, pts, why, dict(c, record=r), conf == "sure" and n == 0)
                                         for n, ((pts, why, c), r) in enumerate(zip(ranked, records))]
                except Exception as e:      # keep going; report per CD
                    row["error"] = str(e)
                job["results"].append(row)
                job["done"] += 1
            job["state"] = "done"
        except Exception as e:
            job.update(state="error", error=str(e))
        finally:
            job["current"] = None
            library.console(f"[metadata] searched {job['done']} CD(s): "
                            f"{sum(1 for r in job['results'] if r['candidates'])} with a match")

    threading.Thread(target=run, daemon=True).start()
    return job


def _owner(rec):
    """Library CD that already is this record (same source + id), if any."""
    if not (rec.get("source") and rec.get("source_id")):
        return None
    row = db.db().execute("SELECT id FROM cds WHERE source = ? AND source_id = ?",
                          (rec["source"], str(rec["source_id"]))).fetchone()
    return row[0] if row else None


def apply_record(cd_id, rec, picks=None):
    """Fill the CD's empty fields from rec, and replace the fields picked as "theirs".
    Returns the list of changes made."""
    cd = db.get_cd(cd_id)
    if not cd:
        raise KeyError("That CD was deleted.")
    rec = library.refresh_record(rec)     # a shop's search hit is a title and a price: read its page
    data, changes = plan(cd, rec, picks)
    if cd.get("source") == "folder":        # a folder import is named after its folder: the official title replaces it
        for f in ("title", "title_jp"):
            if rec.get(f) and rec[f] != cd.get(f):
                data[f] = rec[f]
                changes.append(f"{'Title' if f == 'title' else 'Japanese title'}: {rec[f][:50]}")
    owner = _owner(rec)
    links = {cd.get("source_url"), *[l.get("url") for l in cd.get("links") or []]}
    if not cd.get("source") and owner in (None, cd_id):
        # the CD becomes this source's entry, so "Compare with source" works from now on
        data.update(source=rec.get("source"), source_id=str(rec.get("source_id")),
                    source_url=rec.get("source_url"), source_checked=db.now())
        changes.append(f"Linked to {source_name(rec.get('source'))}")
    elif rec.get("source_url") and rec["source_url"] not in links:
        data["links"] = (cd.get("links") or []) + [
            {"label": f"{source_name(rec.get('source'))} entry", "url": rec["source_url"], "note": None}]
        changes.append(f"Link to {source_name(rec.get('source'))}")
    if "Cover" in changes:
        stem = f"{rec.get('source') or 'match'}-{rec.get('source_id') or uuid.uuid4().hex[:8]}"
        name = library.copy_local_cover(rec.get("cover_file"), stem) or \
            library.download_cover(rec.get("cover_url"), stem, rec.get("cover_alt_urls") or ())
        if name:
            data["cover_path"] = name
            if _empty(cd.get("cover_url")) and rec.get("cover_url"):
                data["cover_url"] = rec["cover_url"]
        else:
            changes.remove("Cover")
    if data:
        db.update_cd(cd_id, data)
    # fields you chose the found version for: a re-import from the CD's own source keeps them
    if cd.get("source") and cd.get("source") != rec.get("source"):
        db.mark_edited(cd_id, [f for f, v in (picks or {}).items() if v == "theirs"])
    return changes


def start_apply(search_job_id, choices, merge_same=True):
    """choices: [{"cd_id", "index", "fields"}] — index into that CD's candidates; fields maps a field that
    differs to "ours" (default) or "theirs". With merge_same, other sites'
    entries for the same CD (same catalogue no., or same title and volume) fill whatever is still empty."""
    store = _records.get(search_job_id)
    if store is None:
        raise KeyError("Those search results expired — search again.")
    picks = []
    for c in choices:
        recs = store.get(int(c["cd_id"])) or []
        i = int(c.get("index", 0))
        if 0 <= i < len(recs):
            same = [r for n, r in enumerate(recs) if n != i and merge_same and r.get("source") != recs[i].get("source")
                    and scanner._same_cd(r, recs[i], recs[i].get("series"))]
            picks.append((int(c["cd_id"]), recs[i], same, c.get("fields") or {}))
    job = {"id": uuid.uuid4().hex[:12], "kind": "metadata-apply", "state": "running", "total": len(picks),
           "done": 0, "current": None, "results": []}
    library._jobs[job["id"]] = job

    def run():
        for cd_id, rec, same, fields in picks:
            job["current"] = rec.get("title")
            try:
                changes = apply_record(cd_id, rec, fields)
                for other in same:
                    changes += [c for c in apply_record(cd_id, other) if c not in changes]
                changes += series_fill.fill(cd_id)     # the match named no series: another site or the folder may
                job["results"].append({"cd_id": cd_id, "action": "updated" if changes else "skipped",
                                       "changes": changes})
            except Exception as e:
                job["results"].append({"cd_id": cd_id, "action": "error", "error": str(e)})
            job["done"] += 1
        job["current"] = None
        job["state"] = "done"
        library.console(f"[metadata] filled in {sum(1 for r in job['results'] if r['action'] == 'updated')} CD(s)")

    threading.Thread(target=run, daemon=True).start()
    return job
