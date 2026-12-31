"""HIBIKIFORUM (hibikiforum.net) — from a scraped JSON file.

hibikiforum.net is a MediaWiki of BLCDs, situation CDs and drama CDs. Instead of
scraping it live, the app reads a scrape saved as JSON
(`hibikiforum_all_cds.json`, shape: {"source", "scraped_at", "cds": [...]})
and converts it once into the normal catalog file data/catalogs/hibiki.json.

The raw file is picked up from data/catalogs/ or the app folder; when it is
newer than hibiki.json the catalog is rebuilt automatically.

Categorisation: BLCD → "BL"; Situation CD (non-BL) → "Otome"; R-18 → "Adult".
Series are rebuilt from the wiki's Prev CD / Next CD links.
"""
import glob
from collections import Counter
import os
import re
import unicodedata
from urllib.parse import urlparse, parse_qs, unquote

from .base import Source, SourceError, audio_bonus_groups
from .rukoji import clean
from .team_e import kanji_order

KEY_FIELD = re.compile(r"^\*\s*'''([^:']+):?'''\s*(.*)$")
FIELD_FOR = {"company": "company", "illustrator": "illustrator", "scenario writer": "scenario_writer",
             "scenario": "scenario_writer", "dummy-head mic": "dummy_head_mic", "producer": "producer",
             "genre": "genre", "release date": "release_date", "theme song": "theme_song"}
JUNK_IMAGE = re.compile(r"no[_-]?image|noimage|placeholder|now[_-]?printing|coming[_-]?soon", re.I)


def page_key(url):
    """'…index.php?title=1_yen_no_Otoko' → '1_yen_no_Otoko'"""
    q = parse_qs(urlparse(url or "").query)
    t = (q.get("title") or [None])[0]
    if not t:
        t = unquote((url or "").rstrip("/").split("/")[-1])
    return t.replace(" ", "_")


def _date(s):
    s = (s or "").strip()
    m = re.match(r"(\d{4})(?:[/.\-年](\d{1,3}))?(?:[/.\-月](\d{1,2}))?", s)
    if not m:
        return None
    y, mo, d = m.group(1), m.group(2), m.group(3)
    if mo and 1 <= int(mo) <= 12:
        if d and 1 <= int(d) <= 31:
            return f"{y}-{int(mo):02d}-{int(d):02d}"
        return f"{y}-{int(mo):02d}"
    return y


def _first(s, latin_only=False):
    """'MOVIC / Movic / ムービック' → 'MOVIC'; drops wiki leftovers."""
    s = re.sub(r"\s*/\s*br\s*=\s*\w+", "", s or "")
    s = re.sub(r"\[\[|\]\]|'''|''", "", s).strip(" /")
    s = s.split(" / ")[0].strip()
    if latin_only:      # 'Team Entertainment ティームエンタテインメント' → 'Team Entertainment'
        m = re.match(r"^([A-Za-z0-9][\w&.,'’!+\- ]*?)\s+[぀-ヿ㐀-鿿]", s)
        if m:
            s = m.group(1).strip()
    return s or None


def _fix_shifted(cd):
    """Some rows have fields shifted by one ("* '''Company:''' X" in dummy_head_mic)."""
    fixed = dict(cd)
    for k, v in cd.items():
        if isinstance(v, str) and v.startswith("*"):
            fixed[k] = ""
    for k, v in cd.items():
        if isinstance(v, str):
            m = KEY_FIELD.match(v.strip())
            if m:
                field = FIELD_FOR.get(m.group(1).strip().lower())
                if field and m.group(2).strip() and not fixed.get(field):
                    fixed[field] = m.group(2).strip()
    return fixed


def _val(s):
    """Field text, or None for wiki leftovers ('* Company: …', '==Synopsis==', templates)."""
    s = clean(re.sub(r"\[\[|\]\]|'''|''", "", s)) if isinstance(s, str) else ""
    return None if not s or s.startswith(("*", "=", "{{", "|", "}}")) else s


# Extra wiki fields → credit role. "Scenarist 2" etc. are second/third staff of the same kind.
EXTRA_ROLES = (("Illustrator", "Illustrator"), ("Scenarist", "Scenario"), ("Mangaka", "Original author"),
               ("Author", "Original author"), ("Based On", "Based on"))


def _credits(cd, extra, rec):
    """Staff beyond the main scenario / illustrator / original author fields."""
    out = []

    def add(role, name):
        if name and not any(c["role"] == role and c["name"] == name for c in out):
            out.append({"role": role, "name": name})

    add("Producer", _val(cd.get("producer")) or _val(extra.get("Producer")))
    add("Theme song", _val(cd.get("theme_song")))
    if _val(cd.get("mangaka")) and _val(cd.get("author")):     # both given: author goes here
        add("Original author", _first(_val(cd.get("author"))))
    for prefix, role in EXTRA_ROLES:
        for n in range(2, 6):
            v = _val(extra.get(f"{prefix} {n}"))
            name = v if role == "Based on" else _first(v)
            if name and name != rec.get({"Illustrator": "illustrator", "Scenario": "scenario"}.get(role, "")):
                add(role, name)
    return out


def _tracks(lines):
    out = []
    for line in lines or []:
        if not isinstance(line, str):
            continue
        t = line.strip()
        if not t or t.startswith(("{{", "}}", "|", "Disc:", "Disc ", "Type =")) or "Romaji title =" in t:
            continue
        t = re.sub(r"^\d{1,2}[.:)]\s*", "", t)
        m = re.search(r"[（(](\d{1,3}:\d{2}(?::\d{2})?)[)）]\s*$", t)
        out.append({"no": len(out) + 1, "title": t[:m.start()].strip() if m else t,
                    "duration": m.group(1) if m else None})
    return out


def _bonuses(tok):
    out = []
    if isinstance(tok, list):
        for b in tok:
            if not isinstance(b, dict):
                continue
            store = b.get("kanji") or b.get("source") or None
            bits = [b.get("type"), b.get("title") or b.get("kanji_title"), b.get("cast") and f"({b['cast']})",
                    b.get("runtime")]
            item = " ".join(x for x in bits if x and str(x).strip(" ()「」"))
            if not item:
                continue        # empty wiki template — nothing to record
            grp = next((g for g in out if g["store"] == store), None)
            if not grp:
                grp = {"store": store, "items": []}
                out.append(grp)
            grp["items"].append(item)
    elif isinstance(tok, str) and tok.strip():
        grp = None
        for line in tok.split("\n"):
            line = line.strip()
            m = re.match(r"^([^*][^:：]{1,60}?)\s*[:：]\s*(.*)$", line)
            if m and not line.startswith("*"):
                grp = {"store": m.group(1).strip(), "items": []}
                out.append(grp)
                rest = m.group(2).strip().strip("「」() ")
                if rest:
                    grp["items"].append(m.group(2).strip())
            elif line.startswith("*") and grp is not None:
                v = re.sub(r"^\*\s*", "", line)
                k, _, val = v.partition(":")
                if val.strip():
                    grp["items"].append(f"{k.strip()}: {val.strip()}")
        out = [g for g in out if g["items"]]
    return out


def _squash(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[\s_]+", " ", s).strip()


def _base_title(t):
    """'Danshi Koukousei, Hajimete no Vol.1 ～Osananajimi～' → 'Danshi Koukousei, Hajimete no'"""
    t = re.split(r"\s*(?:[～~〜(（\[【「『]|\bvol\.?\s*\d|\bcase\.?\s*\d|\bact\.?\s*\d|\bdisc\s*\d|第.+?[巻話弾夜])",
                 t or "", maxsplit=1, flags=re.I)[0]
    return re.sub(r"[\s\-:：・,.]*\d+\s*$", "", t).strip(" -:：・,.") or (t or "")


def _same_series(a, b):
    """Prev/Next links sometimes jump to another series; only join titles that start alike."""
    x, y = _squash(_base_title(a)), _squash(_base_title(b))
    n = min(len(x), len(y), 6)
    return n >= 3 and x[:n] == y[:n]


def _series_name(titles):
    """Name shared by most titles in a chain."""
    titles = [t for t in titles if t]
    if not titles:
        return None
    bases = [_base_title(t) for t in titles]
    best, n = max(((b, bases.count(b)) for b in set(bases)), key=lambda x: (x[1], -len(x[0])))
    if n >= max(2, len(titles) // 3):
        return best.rstrip(" /,%")
    words = [b.split() for b in bases]
    for k in range(max(len(w) for w in words), 0, -1):
        pref = {}
        for w in words:
            if len(w) >= k:
                key = " ".join(w[:k])
                pref[key] = pref.get(key, 0) + 1
        top = max(pref.items(), key=lambda x: x[1], default=(None, 0))
        if top[0] and top[1] >= 0.6 * len(titles) and len(top[0]) >= 3:
            return top[0].rstrip(" /,%")
    return bases[0]


TITLE_SERIES = 3     # bump when title_series() changes, so saved catalogs are grouped again
# names shared by unrelated CDs: never a series on their own
_NOT_SERIES = {"drama cd", "situation cd", "cd", "bonus cd", "tokuten", "special", "radio cd", "reading cd"}


def _title_base(t):
    """The name before the volume or subtitle: 'Pandemonium volume 1 Akuma ni…' → 'Pandemonium',
    '花の嫁入り ―清酒奇譚 妖狐録―' → '花の嫁入り'. The whole title when it has neither."""
    t = unicodedata.normalize("NFKC", t or "").strip()
    base = re.split(r"(?i)\s+(?:vol(?:ume)?\.?\s*\d|#\s*\d|no\.\s*\d|第\S*?[巻話弾夜])|\s*[―─〜~～「『【(]|\s+-",
                    t, maxsplit=1)[0]
    return re.sub(r"[\s\-:・,.]*\d+\s*$", "", base).strip(" -:・,.")


def title_series(records, series):
    """Series for entries no Prev/Next chain joined: titles with the same name before their volume or
    subtitle, from the same label (Pandemonium volume 1–3, 花の嫁入り ―…―). Returns how many were grouped."""
    groups = {}
    for k, r in records.items():
        base = _title_base(r.get("title"))
        key = _squash(base)
        if r.get("series") or len(key) < 3 or key in _NOT_SERIES or key == _squash(r.get("title")):
            continue        # already in a series, too short, generic, or nothing after the name
        groups.setdefault((key, (r.get("label") or "").lower()), []).append(k)
    grouped = 0
    for (key, _), members in groups.items():
        if len(members) < 2:
            continue
        recs = [records[m] for m in members]
        name = _title_base(recs[0]["title"])
        jp = {_title_base(r["title_jp"]) for r in recs if r.get("title_jp")}
        name_jp = jp.pop() if len(jp) == 1 and jp != {name} else None
        sid = "t-" + (re.sub(r"\W+", "-", name.lower()).strip("-")[:56] or key[:56])
        while sid in series:
            sid += "-2"
        series[sid] = {"id": sid, "name": name, "name_jp": name_jp, "count": len(members), "from": "titles"}
        recs.sort(key=lambda r: (r.get("series_order") or 999, r.get("release_date") or "", r.get("title") or ""))
        for r in recs:
            r.update(series=name, series_id=sid)
            if name_jp:
                r["series_jp"] = name_jp
        grouped += len(members)
    return grouped


def ensure_title_series():
    """Group the saved catalog's entries by title once (catalogs built before title_series existed)."""
    from core.catalogs import Catalog
    cat = Catalog.load("hibiki")
    if not cat or cat.progress.get("title_series") == TITLE_SERIES:
        return 0
    for r in cat.records.values():      # an older grouping is redone, not added to
        if str(r.get("series_id") or "").startswith("t-"):
            for k in ("series", "series_id", "series_jp"):
                r.pop(k, None)
    cat.forget_series([sid for sid in cat.series if str(sid).startswith("t-")])
    n = title_series(cat.records, cat.series)
    cat.progress["title_series"] = TITLE_SERIES
    cat.save(keep_built=True)
    return n


def _kanji_fixer(cds):
    """The wiki sometimes pairs a romaji name with someone else's kanji (Satou Takuya / 堀内賢雄).

    Across the whole scrape each person has a usual kanji. A row whose kanji is another
    person's usual one gets this person's usual kanji instead (or none if they have none);
    rarer spellings of the person's own name (岸尾だいすけ / 岸尾大輔) are left alone.
    """
    from core.db import romaji_key, JAPANESE
    seen = {}       # romaji key → Counter(kanji)
    for cd in cds:
        for c in cd.get("cast") or []:
            if isinstance(c, dict) and c.get("seiyuu_romaji") and c.get("seiyuu_kanji"):
                seen.setdefault(romaji_key(c["seiyuu_romaji"]), Counter())[c["seiyuu_kanji"].strip()] += 1
    usual = {k: n.most_common(1)[0] for k, n in seen.items()}
    owner = {}      # kanji → (romaji key, count) of whoever uses it most
    for k, n in seen.items():
        for kanji, cnt in n.items():
            if cnt > owner.get(kanji, (None, 0))[1]:
                owner[kanji] = (k, cnt)

    def fix(romaji, kanji):
        if not kanji or JAPANESE.search(romaji) or not JAPANESE.search(kanji):
            return kanji        # not a romaji / Japanese pair (e.g. '他' = "and others")
        key = romaji_key(romaji)
        if not key or key not in usual or usual[key][0] == kanji:
            return kanji
        other = owner.get(kanji)
        if other and other[0] != key and usual.get(other[0], (None,))[0] == kanji:
            return usual[key][0] if usual[key][1] >= 2 else None
        return kanji
    return fix


def convert(raw):
    """Raw HIBIKIFORUM JSON → catalog data dict (see catalogs.py)."""
    cds = raw.get("cds") if isinstance(raw, dict) else raw
    if not isinstance(cds, list):
        raise SourceError("That file doesn't look like a HIBIKIFORUM scrape (no 'cds' list).")
    fix_kanji = _kanji_fixer(cds)
    records, by_title = {}, {}
    for cd in cds:
        cd = _fix_shifted(cd)
        key = page_key(cd.get("url"))
        if not key:
            continue
        cats = [c.strip() for c in cd.get("categories") or []]
        typ = " ".join(cats + [cd.get("cd_type") or ""])
        tags = []
        if re.search(r"\bBL", typ):
            tags.append("BL")
        elif re.search(r"Situation", typ):
            tags.append("Otome")
        if re.search(r"R-?18", typ):
            tags.append("Adult")
        cd_type = ("Situation CD" if "Situation" in typ else "Reading CD" if "Reading" in typ
                   else "Radio CD" if "Radio" in typ else "Drama CD")
        title = clean(cd.get("title_romaji") or cd.get("title") or key.replace("_", " "))
        rec = {"source": "hibiki", "source_id": key, "source_url": cd.get("url"),
               "title": title, "title_jp": clean(cd.get("title_kanji")) or None,
               "title_en": clean(cd.get("official_english") or cd.get("english_translation")) or None,
               "release_date": _date(cd.get("release_date")),
               "catalog_no": (cd.get("catalog_number") or "").strip() or None,
               "label": _first(cd.get("company"), latin_only=True), "cd_type": cd_type, "tags": tags,
               "scenario": _first(cd.get("scenario_writer")), "illustrator": _first(cd.get("illustrator")),
               "synopsis": (cd.get("synopsis") or "").strip() or None,
               "voice_actors": [], "tracks": _tracks(cd.get("tracklist")),
               "bonuses": audio_bonus_groups(_bonuses(cd.get("tokuten"))),
               "links": [{"label": "HIBIKIFORUM", "url": cd.get("url"), "note": None}]}
        for c in cd.get("cast") or []:
            if isinstance(c, dict):
                name = (c.get("seiyuu_romaji") or c.get("seiyuu_kanji") or "").strip()
                kanji = (c.get("seiyuu_kanji") or "").strip() or None
                if c.get("seiyuu_romaji"):
                    kanji = fix_kanji(c["seiyuu_romaji"], kanji)
                if name and not any(v["name"] == name for v in rec["voice_actors"]):
                    rec["voice_actors"].append({"name": name, "name_jp": kanji,
                                                "character": (c.get("character") or "").strip() or None})
            elif isinstance(c, str) and c.strip() and not c.startswith(("{{", "|", "}}")):
                m = re.match(r"^(.*?)\s+([぀-ヿ㐀-鿿].*)$", c.strip())
                rec["voice_actors"].append({"name": (m.group(1) if m else c).strip(),
                                            "name_jp": m.group(2).strip() if m else None, "character": None})
        img = cd.get("image_url")
        w, h = cd.get("image_width") or 0, cd.get("image_height") or 0
        if img and not JUNK_IMAGE.search(img) and not (w and h and (w < 80 or h < 80)):
            rec["cover_url"] = img
        extra = cd.get("extra") or {}
        if _val(cd.get("genre")):
            rec["genres"] = [g.strip() for g in str(cd["genre"]).split(",") if g.strip()][:12]
        # "64:12", "~71:00", or per disc "2 / 63:52 / 62:00" (leading disc count dropped)
        rec["runtime"] = " / ".join(re.findall(r"~?\d{1,3}:\d{2}(?::\d{2})?", cd.get("runtime") or "")) or None
        rec["original_work"] = _val(cd.get("based_on"))
        rec["original_author"] = _first(_val(cd.get("mangaka")) or _val(cd.get("author")))
        if re.match(r"yes", _val(cd.get("dummy_head_mic")) or _val(extra.get("Dummy Head")) or "", re.I):
            rec["dummy_head"] = True
        rec["credits"] = _credits(cd, extra, rec)
        rec["_prev"] = extra.get("Prev CD")
        rec["_next"] = extra.get("Next CD")
        records[key] = {k: v for k, v in rec.items() if v not in (None, "", [])}
        by_title[_squash(title)] = key
        by_title[_squash(key.replace("_", " "))] = key
        if cd.get("title"):
            by_title[_squash(cd["title"])] = key

    # --- series from Prev/Next chains (union-find)
    parent = {k: k for k in records}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    links = {}
    for k, r in records.items():
        for rel in ("_prev", "_next"):
            other = by_title.get(_squash(r.get(rel)))
            if other and other != k and _same_series(r["title"], records[other]["title"]):
                parent[find(k)] = find(other)
                links.setdefault(k, {})[rel] = other
    groups = {}
    for k in records:
        groups.setdefault(find(k), []).append(k)
    series = {}
    for root, members in groups.items():
        if len(members) < 2:
            continue
        # order: start from an entry with no prev inside the group, follow next
        member_set = set(members)
        heads = [m for m in members if links.get(m, {}).get("_prev") not in member_set]
        order, seen = [], set()
        for h in heads or members[:1]:
            cur = h
            while cur and cur not in seen and cur in member_set:
                seen.add(cur)
                order.append(cur)
                cur = links.get(cur, {}).get("_next")
        order += [m for m in members if m not in seen]
        name = _series_name([records[m]["title"] for m in order])
        sid = re.sub(r"\W+", "-", name.lower()).strip("-")[:60] or root.lower()
        while sid in series:
            sid += "-2"
        series[sid] = {"id": sid, "name": name, "count": len(order)}
        for i, m in enumerate(order, 1):
            records[m]["series"], records[m]["series_id"] = name, sid
            records[m]["series_order"] = i
    for r in records.values():
        r.pop("_prev", None)
        r.pop("_next", None)
        r.setdefault("series_order", kanji_order(r["title"]))
    title_series(records, series)       # entries without Prev/Next links: grouped by their shared name
    return {"source": "hibiki", "built": None, "complete": True,
            "progress": {"converted_from": raw.get("source") if isinstance(raw, dict) else None,
                         "scraped_at": raw.get("scraped_at") if isinstance(raw, dict) else None,
                         "title_series": TITLE_SERIES},
            "series": series, "records": records}


def raw_files():
    """Raw scrapes the app knows how to read, largest first."""
    from core import db
    pats = [os.path.join(db.DATA_DIR, "catalogs", "hibikiforum*.json"),
            os.path.join(db.DATA_DIR, "imports", "hibikiforum*.json"),
            os.path.join(db.JSON_DIR, "hibikiforum*.json"),
            os.path.join(db.ROOT, "hibikiforum*.json")]
    files = {f for p in pats for f in glob.glob(p)}
    return sorted(files, key=lambda f: os.path.getsize(f), reverse=True)


class HibikiForumSource(Source):
    key = "hibiki"
    name = "HIBIKIFORUM"
    homepage = "https://hibikiforum.net/"
    description = "BLCD / situation / drama CD wiki — read from your scraped hibikiforum_all_cds.json."
    supports = ("search", "series", "url", "catalog")
    quick_search = True
    catalog_only = True

    def catalog(self):
        import json
        from core import catalogs
        files = raw_files()
        if files:
            newest_raw = max(os.path.getmtime(f) for f in files)
            if (catalogs.saved_at(self.key) or 0) < newest_raw:
                with open(files[0], encoding="utf-8") as f:
                    data = convert(json.load(f))
                cat = catalogs.Catalog.open_for_build(self.key)     # adds to / updates the saved CDs
                cat.series.update(data["series"])
                for rid, rec in data["records"].items():
                    cat.put(rid, rec, merge=False)
                cat.data["complete"] = data.get("complete", True)
                cat.save()
        cat = catalogs.Catalog.load(self.key)
        return cat if cat and cat.records else None

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False):
        files = raw_files()
        if not files:
            raise SourceError("Put hibikiforum_all_cds.json in the data/JSONS folder (or data/catalogs/) first.")
        import json
        log("convert", 0, 1, f"reading {os.path.basename(files[0])}")
        with open(files[0], encoding="utf-8") as f:
            cat.data = convert(json.load(f))
        cat.save()
        log("done", 1, 1, f"{len(cat.records)} CDs, {len(cat.series)} series")

    def check(self):
        files = raw_files()
        return f"Using {os.path.basename(files[0])}" if files else "No hibikiforum*.json file found"

    @staticmethod
    def _out(rec):
        from core import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    def handles_url(self, url):
        return "hibikiforum.net" in url

    def search(self, query, releases=True):
        cat = self.catalog()
        if not cat:
            raise SourceError("No HIBIKIFORUM file found — put hibikiforum_all_cds.json in the data/JSONS folder.")
        series = [{"id": s["id"], "name": s["name"], "name_jp": None, "count": s.get("count"),
                   "url": None, "source": self.key} for s in cat.search_series(query)]
        recs = [self._out(r) for r in cat.search_records(query, limit=40)] if releases else []
        return {"series": series, "releases": recs}

    def series_releases(self, series_id):
        cat = self.catalog()
        if not cat or series_id not in cat.series:
            raise SourceError("That HIBIKIFORUM series isn't in the catalog.")
        s = cat.series[series_id]
        recs = [self._out(r) for r in cat.series_records(series_id)]
        return {"id": s["id"], "name": s["name"], "count": len(recs), "source": self.key}, recs

    def fetch_url(self, url):
        cat = self.catalog()
        rec = cat.get(page_key(url)) if cat else None
        if not rec:
            raise SourceError("That HIBIKIFORUM page isn't in your scraped file.")
        return {"kind": "release", "series": None, "releases": [self._out(rec)]}
