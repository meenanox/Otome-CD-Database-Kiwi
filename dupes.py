"""Scan the library for the same CD added twice, and merge them into one.

Two CDs are the same when they share a title (romaji or Japanese, ignoring
【CV.…】 / "CV.…" tags), a catalogue number, a JAN or a source page.

A merge keeps the most complete CD. Fields only one copy has are filled in,
lists (links, bonuses, genres, tags, staff) are combined, and fields where the
copies disagree are conflicts: the user picks whose value to keep.
"""
import json
import os
import re
import unicodedata

import db

CV_TAG = re.compile(r"[(（]?\bCV\s*[.:．：]\s*[^\s,、/)）]+[)）]?", re.I)

# (field, label) — single values; when two copies disagree the user picks one
SCALARS = (
    ("title", "Title"), ("title_jp", "Japanese title"), ("title_en", "English title"),
    ("release_date", "Release date"), ("catalog_no", "Catalogue no."), ("jan", "JAN"),
    ("label", "Label"), ("series", "Series"), ("series_jp", "Series (Japanese)"),
    ("series_order", "Series order"), ("cd_type", "Type"), ("scenario", "Scenario"),
    ("illustrator", "Illustrator"), ("synopsis", "Synopsis"), ("characters", "Characters"),
    ("runtime", "Runtime"), ("original_work", "Based on"), ("original_author", "Original author"),
    ("dummy_head", "Dummy-head mic"),
)
# picked as a whole too, never interleaved
PICKED = (("cover", "Cover"), ("tracks", "Tracklist"), ("voice_actors", "Cast"))
LABELS = dict(SCALARS + PICKED)


def clean_title(t):
    t = unicodedata.normalize("NFKC", t or "")
    t = re.sub(r"【[^】]*】", " ", t)
    return re.sub(r"\s+", " ", CV_TAG.sub(" ", t)).strip()


def keys(cd):
    out = {"t:" + k for k in (db.norm(clean_title(cd.get(f))) for f in ("title", "title_jp")) if len(k) >= 6}
    cat = db.norm_catalog(cd.get("catalog_no"))
    if len(cat) >= 4:
        out.add("c:" + cat)
    if re.fullmatch(r"\d{8,14}", cd.get("jan") or ""):
        out.add("j:" + cd["jan"])
    for url in [cd.get("source_url")]:
        if url:
            out.add("u:" + url.split("://")[-1].rstrip("/").lower())
    return out


CV_NAME = re.compile(r"\bCV\s*[.:．：]\s*([^\s,、/)）】&＆]+)", re.I)
LATIN_STOP = {"cv", "vol", "the", "and", "no", "wo", "ni", "to", "de", "ga", "wa", "ver", "disc", "cd", "drama"}


def _cast_keys(cd):
    """Voice actors as comparable keys: Japanese name and romaji key, plus "CV.名前" written in the title."""
    out = set()
    for v in cd.get("voice_actors") or []:
        if v.get("name_jp"):
            out.add((v["name_jp"] or "").replace(" ", ""))
        if v.get("name"):
            out.add(v["name"].replace(" ", "") if db.JAPANESE.search(v["name"]) else db.romaji_key(v["name"]))
    for f in ("title", "title_jp"):
        for name in CV_NAME.findall(unicodedata.normalize("NFKC", cd.get(f) or "")):
            out.add(name.replace(" ", "") if db.JAPANESE.search(name) else db.romaji_key(name))
    return out - {""}


def _latin_words(cd):
    text = unicodedata.normalize("NFKC", " ".join(clean_title(cd.get(f)) for f in ("title", "title_jp"))).lower()
    return {w for w in re.findall(r"[a-z]{3,}", text) if w not in LATIN_STOP}


def _numbers(cd):
    return set(re.findall(r"\d+", " ".join(clean_title(cd.get(f)) for f in ("title", "title_jp"))))


def _japanese_title(cd):
    return next((db.norm(clean_title(cd.get(f))) for f in ("title_jp", "title")
                 if db.JAPANESE.search(clean_title(cd.get(f)))), "")


def _day(cd):
    from datetime import date
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", cd.get("release_date") or "")
    try:
        return date(*map(int, m.groups())).toordinal() if m else None
    except ValueError:
        return None


def same_release(a, b, only_pair=False):
    """For titles that can't be compared (romaji vs Japanese): released within a day of each other,
    sharing a voice actor, in the same series or with the same English words in the title
    ("Honey jam"), and nothing that says otherwise (two different Japanese titles, other volume numbers).
    `only_pair`: the two are the series' only CDs that day, from different sites — then the cast may
    differ (R18 releases often credit a pen name: CV.久喜大 on DLsite, 高橋英則 on rukoji)."""
    da, dbb = _day(a), _day(b)
    if da is None or dbb is None or abs(da - dbb) > 1:
        return False
    if not only_pair and not (_cast_keys(a) & _cast_keys(b)):
        return False
    ja, jb = _japanese_title(a), _japanese_title(b)
    if ja and jb and ja != jb:
        return False
    na, nb = _numbers(a), _numbers(b)
    if na and nb and not (na & nb):
        return False
    same_series = db.norm(a.get("series")) and db.norm(a.get("series")) == db.norm(b.get("series"))
    return bool(same_series or (_latin_words(a) & _latin_words(b)))


def find_groups(cds):
    """Groups (lists of CDs, 2+) that share any key; union-find so A~B~C becomes one group."""
    parent = list(range(len(cds)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen = {}
    for i, cd in enumerate(cds):
        for k in keys(cd):
            if k in seen:
                parent[root(i)] = root(seen[k])
            else:
                seen[k] = i
    by_day = {}
    for i, cd in enumerate(cds):
        if _day(cd) is not None:
            by_day.setdefault(_day(cd), []).append(i)
    for day, idx in by_day.items():
        for i in idx:
            for j in by_day.get(day, []) + by_day.get(day + 1, []):
                if i < j or day + 1 == _day(cds[j]):
                    if root(i) != root(j) and same_release(cds[i], cds[j]):
                        parent[root(i)] = root(j)
    by_series_day = {}
    for i, cd in enumerate(cds):
        if db.norm(cd.get("series")) and _day(cd) is not None:
            by_series_day.setdefault((db.norm(cd["series"]), _day(cd)), []).append(i)
    for (i, j) in (v for v in by_series_day.values() if len(v) == 2):
        a, b = cds[i], cds[j]
        if a.get("source") != b.get("source") and root(i) != root(j) and same_release(a, b, only_pair=True):
            parent[root(i)] = root(j)
    groups = {}
    for i, cd in enumerate(cds):
        groups.setdefault(root(i), []).append(cd)
    return [g for g in groups.values() if len(g) > 1]


def _empty(v):
    return v in (None, "", [], {})


def _value(cd, field):
    if field == "cover":
        return cd.get("cover_path") or None
    if field == "voice_actors":
        return [{k: v.get(k) for k in ("name", "name_jp", "character", "credited_as")}
                for v in cd.get("voice_actors") or []] or None
    return cd.get(field)


def _same(field, a, b):
    if field == "cover":
        return a == b or _file_hash(a) == _file_hash(b)
    if field == "tracks":
        return [db.norm(t.get("title")) for t in a] == [db.norm(t.get("title")) for t in b]
    if field == "voice_actors":
        key = lambda vs: sorted((v.get("name_jp") or db.romaji_key(v.get("name"))) for v in vs)
        return key(a) == key(b)
    if field == "release_date":     # "2025" and "2025-04-24" agree; the fuller one is used
        return str(a).startswith(str(b)) or str(b).startswith(str(a))
    if isinstance(a, str) and isinstance(b, str):
        return db.norm(a) == db.norm(b)
    return a == b


def _file_hash(name):
    p = os.path.join(db.COVERS_DIR, name or "")
    if not name or not os.path.isfile(p):
        return None
    import hashlib
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def richness(cd):
    filled = sum(not _empty(_value(cd, f)) for f in LABELS)
    return filled * 1000 + len(cd.get("tracks") or []) * 10 + len(cd.get("synopsis") or "") / 100


def _union(lists, key):
    out, have = [], set()
    for lst in lists:
        for x in lst or []:
            k = key(x)
            if k not in have:
                have.add(k)
                out.append(x)
    return out


def plan(group):
    """What merging a group does: which CD is kept, what's filled in, and the conflicts."""
    group = sorted(group, key=richness, reverse=True)
    keep = group[0]
    filled, conflicts = [], []
    for field in LABELS:
        options, distinct = [], []
        for cd in group:
            v = _value(cd, field)
            if _empty(v):
                continue
            options.append({"cd_id": cd["id"], "value": v})
            if not any(_same(field, v, d) for d in distinct):
                distinct.append(v)
        if len(distinct) > 1:
            # one option per distinct value; the kept CD's own value comes first and is the default
            opts = []
            for o in options:
                if not any(_same(field, o["value"], p["value"]) for p in opts):
                    opts.append(o)
            if field == "voice_actors":
                opts.append({"cd_id": "both", "value": _combine_cast(group)})
            conflicts.append({"field": field, "label": LABELS[field], "options": opts,
                              "default": opts[0]["cd_id"]})
        elif options and (_empty(_value(keep, field)) or
                          (field == "release_date" and max(len(str(o["value"])) for o in options)
                           > len(str(keep[field])))):
            filled.append(LABELS[field])
    gained = [lbl for f, lbl in (("links", "Links"), ("bonuses", "Store bonuses"), ("genres", "Genres"),
                                 ("tags", "Tags"), ("credits", "Staff"), ("formats", "Formats"))
              if len(_merged_list(group, f)) > len(keep.get(f) or [])]
    return {"keep": keep["id"], "ids": [c["id"] for c in group], "filled": filled + gained,
            "conflicts": conflicts}


def _combine_cast(group):
    out = []
    for cd in group:
        for v in _value(cd, "voice_actors") or []:
            same = next((o for o in out if (v["name_jp"] and o["name_jp"] == v["name_jp"])
                         or db.romaji_key(o["name"]) == db.romaji_key(v["name"])), None)
            if same:
                for k in ("name_jp", "character", "credited_as"):
                    same[k] = same[k] or v[k]
            else:
                out.append(dict(v))
    return out


def _merged_list(group, field):
    lists = [cd.get(field) for cd in group]
    if field == "links":
        from library import SOURCE_NAMES
        lists.append([{"label": f"{SOURCE_NAMES.get(cd.get('source'), cd.get('source') or 'Source')} entry",
                       "url": cd["source_url"], "note": None}
                      for cd in group[1:] if cd.get("source_url")])
        return _union(lists, lambda l: (l.get("url") or "").rstrip("/").lower())
    if field in ("tags", "genres", "formats"):
        return _union(lists, lambda t: str(t).lower())
    return _union(lists, lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True))


def scan():
    return [plan(g) for g in find_groups(db.list_cds())]


def merge(ids, keep_id=None, choices=None):
    """Merge the CDs `ids` into one. `choices` maps a conflicting field to the cd_id
    whose value wins ("both" for a combined cast); unpicked conflicts keep the kept CD's value."""
    group = [db.get_cd(i) for i in ids]
    if any(cd is None for cd in group) or len(group) < 2:
        raise ValueError("Those CDs aren't in the library any more — scan again.")
    keep_id = keep_id or plan(group)["keep"]
    group.sort(key=lambda cd: (cd["id"] != keep_id, -richness(cd)))
    keep, rest = group[0], group[1:]
    by_id = {str(cd["id"]): cd for cd in group}
    choices = {k: str(v) for k, v in (choices or {}).items() if k in LABELS}
    data = {}
    for field in LABELS:
        pick = choices.get(field)
        if field == "voice_actors" and pick == "both":
            data[field] = _combine_cast(group)
            continue
        # the picked CD, else the kept CD, else the first copy that has a value
        have = [cd for cd in group if not _empty(_value(cd, field))]
        if field == "release_date":
            have.sort(key=lambda cd: -len(str(cd[field])))
        src = by_id.get(pick) or next(iter(have), None)
        if src is None:
            continue
        if field == "cover":
            data["cover_path"] = src.get("cover_path")
            data["cover_url"] = src.get("cover_url") or keep.get("cover_url")
        else:
            data[field] = _value(src, field) if field != "voice_actors" else src["voice_actors"]
    for field in ("links", "bonuses", "genres", "tags", "credits", "formats"):
        data[field] = _merged_list(group, field)
    data["owned"] = any(cd.get("owned") for cd in group)
    data["rating"] = max(cd.get("rating") or 0 for cd in group)
    notes = []
    for cd in group:
        n = (cd.get("notes") or "").strip()
        if n and not any(n in x for x in notes):
            notes.append(n)
    data["notes"] = "\n\n".join(notes)
    data["translations"] = next((cd["translations"] for cd in group if cd.get("translations")), {})
    if not keep.get("source"):
        donor = next((cd for cd in rest if cd.get("source")), None)
        if donor:   # the removed copy's source moves over, so a re-import still finds this CD
            data.update(source=donor["source"], source_id=donor["source_id"], source_url=donor["source_url"])
    db.merge_cds(keep["id"], [cd["id"] for cd in rest], data)
    return db.get_cd(keep["id"])
