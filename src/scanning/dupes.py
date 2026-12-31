"""Scan the library for the same CD added twice, and merge them into one.

The same catalogue number, JAN or source page means the same CD. Otherwise
each pair of CDs gets a score from everything both copies have, so a romaji
title and a Japanese one still match: title, tracklist, synopsis, cover image,
release date, cast (including "CV.名前" in a title), series, staff. Things
that rule a match out count against it: other volume numbers, other catalogue
numbers, two different entries on the same site.

A merge keeps the most complete CD. Fields only one copy has are filled in,
lists (links, bonuses, genres, tags, staff) are combined, and fields where the
copies disagree are conflicts: the user picks whose value to keep.
"""
import difflib
import itertools
import json
import os
import re
import unicodedata

from core import db, facts

CV_TAG = re.compile(r"[(（]?\bCV\s*[.:．：]\s*[^\s,、/)）]+[)）]?", re.I)

# (field, label) — single values; when two copies disagree the user picks one
SCALARS = (
    ("title", "Title"), ("title_jp", "Japanese title"), ("title_romaji", "Romaji title"), ("title_en", "English title"),
    ("release_date", "Release date"), ("catalog_no", "Catalogue no."), ("jan", "JAN"),
    ("label", "Label"), ("series", "Series"), ("series_jp", "Series (Japanese)"),
    ("series_order", "Series order"), ("cd_type", "Type"), ("audience", "Audience"), ("scenario", "Scenario"),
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


CV_NAME = re.compile(r"\bCV\s*[.:．：]\s*([^\s,、/)）】&＆]+)", re.I)
LATIN_STOP = {"cv", "vol", "the", "and", "no", "wo", "ni", "to", "de", "ga", "wa", "ver", "disc", "cd", "drama"}
MATCH_AT = 6      # score from which two CDs are the same release


def _ids(cd):
    """Identifiers that mean the same CD outright."""
    out = {}
    cat = db.norm_catalog(cd.get("catalog_no"))
    if len(cat) >= 4:
        out["c:" + cat] = "Same catalogue no."
    if re.fullmatch(r"\d{8,14}", cd.get("jan") or ""):
        out["j:" + cd["jan"]] = "Same JAN"
    if cd.get("source_url"):
        out["u:" + cd["source_url"].split("://")[-1].rstrip("/").lower()] = "Same source page"
    return out


def _title_keys(cd):
    return {k for k in (db.norm(clean_title(cd.get(f))) for f in ("title", "title_jp")) if len(k) >= 6}


def _name_key(name):
    name = unicodedata.normalize("NFKC", name or "")
    return name.replace(" ", "") if db.JAPANESE.search(name) else db.romaji_key(name)


def _cast_keys(cd):
    """Voice actors as comparable keys: Japanese name and romaji key, plus "CV.名前" written in the title."""
    out = set()
    for v in cd.get("voice_actors") or []:
        out |= {_name_key(v.get("name_jp")), _name_key(v.get("name"))}
    for f in ("title", "title_jp"):
        out |= {_name_key(n) for n in CV_NAME.findall(unicodedata.normalize("NFKC", cd.get(f) or ""))}
    return out - {""}


def _latin_words(cd):
    text = unicodedata.normalize("NFKC", " ".join(clean_title(cd.get(f)) for f in ("title", "title_jp"))).lower()
    return {w for w in re.findall(r"[a-z]{3,}", text) if w not in LATIN_STOP}


def _numbers(cd):
    return set(re.findall(r"\d+", " ".join(clean_title(cd.get(f)) for f in ("title", "title_jp"))))


def _day(cd):
    from datetime import date
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", cd.get("release_date") or "")
    try:
        return date(*map(int, m.groups())).toordinal() if m else None
    except ValueError:
        return None


def _track_key(title):
    """"2度目の会話(11:33)- - - -", "2度目の会話 11:33" and "好きの確認( 収録内容 : キス)" → bare title."""
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(r"\(\s*収録内容[^)]*\)?|\d{1,3}:\d{2}(:\d{2})?|^\s*(track|tr\.?)\s*\d+\s*[.:]?", " ", t, flags=re.I)
    return re.sub(r"[\s\-_・·.,:;!?~〜「」『』()\[\]【】\"'/]+", "", t).lower()


def _same_track(x, y):
    return x in y or y in x or difflib.SequenceMatcher(None, x, y).ratio() >= .8


def _tracks_alike(a, b):
    """Share of the shorter tracklist found in the other (fuzzy titles), or None when too short to tell."""
    ta = [k for k in map(_track_key, (t.get("title") for t in a.get("tracks") or [])) if k]
    tb = [k for k in map(_track_key, (t.get("title") for t in b.get("tracks") or [])) if k]
    if len(ta) < 2 or len(tb) < 2:
        return None
    short, other = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return sum(any(_same_track(x, y) for y in other) for x in short) / len(short)


def _grams(text):
    t = db.norm(text)
    return {t[i:i + 3] for i in range(len(t) - 2)}


def _text_alike(a, b):
    ga, gb = _grams(a), _grams(b)
    if len(ga) < 20 or len(gb) < 20:
        return None
    return len(ga & gb) / len(ga | gb)


_hashes = {}


def cover_hash(name):
    """64-bit difference hash of a cover: the same picture saved by two sites (jpg / webp, other sizes) stays close."""
    p = os.path.join(db.COVERS_DIR, name or "")
    if not name or not os.path.isfile(p):
        return None
    key = (p, os.path.getmtime(p))
    if key not in _hashes:
        try:
            from PIL import Image
            with Image.open(p) as im:
                px = list(im.convert("L").resize((9, 8)).getdata())
            _hashes[key] = sum(1 << i for i in range(64) if px[i // 8 * 9 + i % 8] > px[i // 8 * 9 + i % 8 + 1])
        except Exception:
            _hashes[key] = None
    return _hashes[key]


def score(a, b):
    """How sure are we that a and b are the same release? Returns (points, reasons)."""
    pts, why = 0, []

    def add(n, reason):
        nonlocal pts
        pts += n
        why.append(reason)
    if _title_keys(a) & _title_keys(b):
        add(6, "Same title")
    tr = _tracks_alike(a, b)
    if tr is not None and tr >= .9:
        add(4, "Same tracklist")
    elif tr is not None and tr >= .6:
        add(2, "Similar tracklist")
    sim = _text_alike(a.get("synopsis"), b.get("synopsis"))
    if sim is not None and sim >= .6:
        add(3, "Same synopsis")
    elif sim is not None and sim >= .35:
        add(1, "Similar synopsis")
    sim = _text_alike(a.get("characters"), b.get("characters"))
    if sim is not None and sim >= .6:
        add(1, "Same character text")
    ha, hb = cover_hash(a.get("cover_path")), cover_hash(b.get("cover_path"))
    if ha is not None and hb is not None:
        dist = bin(ha ^ hb).count("1")
        if dist <= 6:
            add(4, "Same cover")
        elif dist <= 12:
            add(2, "Similar cover")
        elif dist >= 24:
            add(-2, "Different cover")
    da, dd = _day(a), _day(b)
    if da is not None and dd is not None:
        if da == dd:
            add(2, "Same release date")
        elif abs(da - dd) == 1:
            add(1, "Release dates a day apart")
        elif abs(da - dd) > 7:
            add(-4, "Different release date")
    ca, cb = _cast_keys(a), _cast_keys(b)
    if ca & cb:
        add(2, "Same voice actor")
    elif ca and cb:
        add(-1, "Different voice actor")   # mild: R18 releases often credit a pen name
    if db.norm(a.get("series")) and db.norm(a.get("series")) == db.norm(b.get("series")):
        add(1, "Same series")
    elif len(_latin_words(a) & _latin_words(b)) >= 2:
        add(1, "Shared title words")
    for field, label in (("scenario", "Same scenario writer"), ("illustrator", "Same illustrator")):
        if db.norm(a.get(field)) and db.norm(a.get(field)) == db.norm(b.get(field)):
            add(1, label)
    na, nb = _numbers(a), _numbers(b)
    if na and nb and not (na & nb):
        add(-6, "Different volume numbers")
    if db.norm_catalog(a.get("catalog_no")) and db.norm_catalog(b.get("catalog_no")):
        add(-8, "Different catalogue no.")   # equal ones are matched before scoring
    if re.fullmatch(r"\d{8,14}", a.get("jan") or "") and re.fullmatch(r"\d{8,14}", b.get("jan") or ""):
        add(-8, "Different JAN")
    if a.get("source") and a.get("source") == b.get("source") and a.get("source_id") != b.get("source_id"):
        add(-3, "Two entries on the same site")
    return pts, why


def _blocks(cd):
    """Cheap keys so only CDs with something in common are scored, not every pair in a big library."""
    out = {"t:" + k for k in _title_keys(cd)}
    out |= {"k:" + k for k in map(_track_key, (t.get("title") for t in (cd.get("tracks") or [])[:3])) if len(k) >= 3}
    if _day(cd) is not None:
        out |= {f"d:{_day(cd)}", f"d:{_day(cd) + 1}"}
    syn = db.norm(cd.get("synopsis"))
    if len(syn) >= 20:
        out.add("s:" + syn[:20])
    return out


def _memory_path():
    return os.path.join(db.DATA_DIR, "duplicate_decisions.json")


def decided():
    """The pairs of CD ids the user said are NOT duplicates, as a set of (low, high)."""
    try:
        with open(_memory_path(), encoding="utf-8") as f:
            return {tuple(sorted(p)) for p in json.load(f).get("not_duplicates", []) if len(p) == 2}
    except (OSError, ValueError, TypeError):
        return set()


def _save_decided(pairs):
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(_memory_path(), "w", encoding="utf-8") as f:
        json.dump({"not_duplicates": sorted(pairs)}, f)


def remember_not_duplicates(ids):
    """Remember that every CD in `ids` is a different release from the others, so scans stop offering them."""
    ids = sorted({int(i) for i in ids})
    _save_decided(decided() | set(itertools.combinations(ids, 2)))
    return len(decided())


@db.on_removed
def _forget_removed(ids):
    """A deleted or merged-away CD's "not duplicates" pairs go with it."""
    pairs = decided()
    left = {p for p in pairs if not ids & set(p)}
    if left != pairs:
        _save_decided(left)


def forget_decisions():
    _save_decided(set())


def find_groups(cds, blocked=()):
    """Groups (lists of CDs, 2+) of the same release, each with the reasons it matched;
    union-find so A~B and B~C become one group. A pair in `blocked` (ids the user ruled out) is never
    put in one group, not even through a third CD."""
    parent = list(range(len(cds)))
    reasons = {}
    members = {i: {cd["id"]} for i, cd in enumerate(cds)}
    blocked = set(blocked)

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i, j, why):
        ri, rj = root(i), root(j)
        if ri != rj and blocked and any(tuple(sorted((a, b))) in blocked for a in members[ri] for b in members[rj]):
            return
        if ri != rj:
            members[rj] |= members.pop(ri)
        carried = reasons.pop(ri, []) if ri != rj else []
        parent[ri] = rj
        have = reasons.setdefault(rj, [])
        have.extend(w for w in dict.fromkeys(carried + why) if w not in have)
    seen = {}
    for i, cd in enumerate(cds):
        for k, why in _ids(cd).items():
            if k in seen:
                join(i, seen[k], [why])
            else:
                seen[k] = i
    buckets = {}
    for i, cd in enumerate(cds):
        for k in _blocks(cd):
            buckets.setdefault(k, []).append(i)
    pairs = {(i, j) for idx in buckets.values() if len(idx) < 200 for x, i in enumerate(idx) for j in idx[x + 1:]}
    for i, j in sorted(pairs):
        if root(i) == root(j):
            continue
        pts, why = score(cds[i], cds[j])
        if pts >= MATCH_AT:
            join(i, j, [w for w in why if not w.startswith(("Different", "Two entries"))])
    groups = {}
    for i, cd in enumerate(cds):
        groups.setdefault(root(i), []).append(cd)
    return [(g, reasons.get(r, [])) for r, g in groups.items() if len(g) > 1]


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
    if field == "runtime" and facts.seconds(a) and facts.seconds(b):    # 64:12, 1:04:12 and 64 min agree
        return abs(facts.seconds(a) - facts.seconds(b)) < 60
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


def folder_info(path):
    """{path, files, bytes} for a CD's audio folder, or None when it isn't on disk."""
    if not path or not os.path.isdir(path):
        return None
    files = size = 0
    for root, _, names in os.walk(path):
        for n in names:
            files += 1
            try:
                size += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
    return {"path": path, "files": files, "bytes": size}


def _inside(a, b):
    a, b = os.path.normcase(os.path.realpath(a)), os.path.normcase(os.path.realpath(b))
    return a == b or a.startswith(b.rstrip("/\\") + os.sep)


def deletable_folder(cd, keep, others):
    """The folder of `cd` (a copy being merged away) that may be deleted, or None. Never the kept CD's own folder
    (or one holding or inside it), never a Main Collection root, never another library CD's folder."""
    path = cd.get("audio_dir")
    if not path or not os.path.isdir(path) or not keep.get("audio_dir") or not os.path.isdir(keep["audio_dir"]):
        return None     # without the kept copy's folder on disk, this one may be the only copy left
        return None
    path = os.path.abspath(path)
    if os.path.dirname(path) == path:       # a drive root
        return None
    if _inside(path, keep["audio_dir"]) or _inside(keep["audio_dir"], path):
        return None
    from core import collection
    if any(_inside(r, path) for r in collection.get_settings().get("directories") or []):
        return None                         # would take a whole collection folder with it
    for row in db.db().execute("SELECT id, audio_dir FROM cds WHERE audio_dir IS NOT NULL"):
        if row[0] not in others and (_inside(row[1], path) or _inside(path, row[1])):
            return None
    return path


def recycle(path):
    """Move a folder to the Windows Recycle Bin (so it can be restored); anywhere else, refuse."""
    if os.name != "nt":
        raise OSError("Deleting a folder is only supported on Windows (it goes to the Recycle Bin).")
    import ctypes
    from ctypes import wintypes

    class OP(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("src", wintypes.LPCWSTR),
                    ("dst", wintypes.LPCWSTR), ("flags", ctypes.c_ushort), ("aborted", wintypes.BOOL),
                    ("maps", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]
    # FO_DELETE; FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
    op = OP(None, 3, os.path.abspath(path) + "\0", None, 0x40 | 0x10 | 0x400 | 0x4, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc or op.aborted or os.path.exists(path):
        raise OSError(f"Windows couldn't move {path} to the Recycle Bin (code {rc}).")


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
    ids = {c["id"] for c in group}
    folders = {}
    for cd in group:
        if cd is not keep:
            path = deletable_folder(cd, keep, ids)
            if path:
                folders[cd["id"]] = folder_info(path)
    if folders:
        folders[keep["id"]] = folder_info(keep.get("audio_dir"))
    return {"keep": keep["id"], "ids": [c["id"] for c in group], "filled": filled + gained,
            "conflicts": conflicts, "folders": folders}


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
        from core.library import source_label
        lists.append([{"label": f"{source_label(cd['source']) if cd.get('source') else 'Source'} entry",
                       "url": cd["source_url"], "note": None}
                      for cd in group[1:] if cd.get("source_url")])
        return _union(lists, lambda l: (l.get("url") or "").rstrip("/").lower())
    if field in ("tags", "genres", "formats"):
        return _union(lists, lambda t: str(t).lower())
    return _union(lists, lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True))


def scan():
    return [dict(plan(g), why=why) for g, why in find_groups(db.list_cds(), decided())]


def merge(ids, keep_id=None, choices=None, delete_folders=()):
    """merge_ex() without the folder report."""
    return merge_ex(ids, keep_id, choices, delete_folders)[0]


def merge_ex(ids, keep_id=None, choices=None, delete_folders=()):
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
    data["favorite"] = any(cd.get("favorite") for cd in group)
    data["rating"] = max(cd.get("rating") or 0 for cd in group)
    notes = []
    for cd in group:
        n = (cd.get("notes") or "").strip()
        if n and not any(n in x for x in notes):
            notes.append(n)
    data["notes"] = "\n\n".join(notes)
    data["translations"] = next((cd["translations"] for cd in group if cd.get("translations")), {})
    # a folder that is still on disk beats one that was renamed or moved away (or none)
    live = lambda p: bool(p) and os.path.exists(p)
    data["local_path"] = (keep.get("local_path") if live(keep.get("local_path")) else None)         or next((cd["local_path"] for cd in rest if live(cd.get("local_path"))), None)         or keep.get("local_path") or next((cd["local_path"] for cd in rest if cd.get("local_path")), None)
    if not keep.get("source"):
        donor = next((cd for cd in rest if cd.get("source")), None)
        if donor:   # the removed copy's source moves over, so a re-import still finds this CD
            data.update(source=donor["source"], source_id=donor["source_id"], source_url=donor["source_url"])
    if not live(keep.get("audio_dir")):     # the copy's audio folder moves over rather than being forgotten
        donor = next((cd for cd in rest if live(cd.get("audio_dir"))), None)             or next((cd for cd in rest if cd.get("audio_dir") and not keep.get("audio_dir")), None)
        if donor:
            data["audio_dir"] = donor["audio_dir"]
            if keep.get("source") == "folder" == donor.get("source"):   # a rescan knows the CD by its folder's id
                data["source_id"] = donor["source_id"]
    kept = {**keep, "audio_dir": data.get("audio_dir") or keep.get("audio_dir")}
    wanted = {str(i) for i in delete_folders or ()}
    doomed = [(cd, deletable_folder(cd, kept, {c["id"] for c in group})) for cd in rest if str(cd["id"]) in wanted]
    db.merge_cds(keep["id"], [cd["id"] for cd in rest], data)
    # values picked from another copy are yours now: a re-import from the kept CD's source keeps them
    db.mark_edited(keep["id"], [f for f, pick in choices.items() if pick != str(keep["id"])])
    report = []
    for cd, path in doomed:         # after the merge, so a failed delete never undoes it
        try:
            if not path:
                raise OSError("that folder is shared with, or inside, another CD's folder")
            recycle(path)
            report.append({"path": path, "deleted": True})
        except OSError as e:
            report.append({"path": cd.get("audio_dir"), "deleted": False, "error": str(e)})
    return db.get_cd(keep["id"]), report
