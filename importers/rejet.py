"""REJET (rejet.jp/works) — official works list, CD releases only.

rejet.jp/works has been down for months, so the catalog is built from two offline copies
and never from the web (no rejet.jp, no Wayback Machine):

    JSONS/rejet_works_catalog.json    a friend's REJET DRAMA CD TRACKER — her scrape of every
                                      rejet.jp/works series (title, type, date, price, cover link,
                                      official site, blurb). Refresh it with
                                      tools/rejet_works_import.py <catalog_data.js | tracker .html>
    JSONS/rejet_unshared_catalog.json the friend's search scrape (title, date, type, series — fills
                                      in the few CDs the tracker lacks)

Kept: type CD or 配信. Tags: "Otome" (REJET is a women's label), "Adult" when
the title/blurb says R18. Covers are the tracker's rejet.jp image links; while rejet.jp
is down they won't load, and the CD simply has no cover (search for one by hand).
"""
import hashlib
import json
import os
import re
from urllib.parse import urlparse, parse_qs

from .base import Source, SourceError
from .rukoji import clean
from .team_e import kanji_order

SITE = "https://rejet.jp"
# A friend's scrape of rejet.jp's search (title, date, type, series — no covers or blurbs)
SCRAPE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "JSONS", "rejet_unshared_catalog.json")
# The friend's REJET DRAMA CD TRACKER copy of rejet.jp/works (covers, blurbs, prices, official
# sites), converted from its catalog_data.js by tools/rejet_works_import.py
WORKS_FILE = os.path.join(os.path.dirname(SCRAPE_FILE), "rejet_works_catalog.json")
KEEP_TYPES = re.compile(r"^\s*(CD|配信)", re.I)
ADULT_RE = re.compile(r"R-?18|18禁|成人向け|18歳以上")
CV_RE = re.compile(r"(?:CV|ＣＶ|cv)\s*[.:：．]?\s*([^\s、,／/）)」』【】]+(?:\s[^\s、,／/）)」』【】A-Za-z]+)?)")   # used by skitdolce


def work_id(series_id, title):
    return hashlib.md5(f"{series_id}|{title}".encode("utf-8")).hexdigest()[:12]


def unwrap(url):
    """Strip a web.archive.org/web/<ts>/ prefix (old links pasted into the app)."""
    return re.sub(r"^https?://web\.archive\.org/web/\d+[a-z_]*/", "", url or "")


def same_key(rec):
    """Series + date + title with punctuation ignored: the same CD read from two pages."""
    from tools.rejet_validate import norm
    return rec.get("series_id"), rec.get("release_date"), norm(rec.get("title"))


def works_series_id(name, info):
    from tools.rejet_validate import norm
    return str(info["catId"]) if info.get("catId") else "name:" + norm(name)


def works_records(raw):
    """The tracker's copy of rejet.jp/works → catalog records (CD / 配信 only), the same
    shape and ids as records read from the site itself."""
    from tools import rejet_validate as rv
    out = []
    for sname, info in (raw.get("series") or {}).items():
        sid = works_series_id(sname, info)
        for it in info.get("items") or []:
            typ = clean(it.get("type") or "")
            title = clean(it.get("title") or "")
            if not title or not KEEP_TYPES.match(typ):
                continue
            blurb = (it.get("summary") or "").strip() or None
            cast = rv.parse_cv(title) or rv.parse_cv((blurb or "")[:400])
            rec = {"source": "rejet", "source_id": work_id(sid, title), "title": title, "title_jp": title,
                   "label": "Rejet", "series": sname, "series_id": sid, "tags": ["Otome"],
                   "voice_actors": [{"name": n, "name_jp": n, "character": None} for n in cast],
                   "tracks": [], "bonuses": [], "links": [], "synopsis": blurb, "format": typ,
                   "release_date": it.get("iso") or rv.jp_date(it.get("release")),
                   "price": clean(it.get("price") or "") or None,
                   "cd_type": rv.cd_type_of(title, rv.kind_of(title)),
                   "source_url": info.get("url") or f"{SITE}/works/", "series_order": kanji_order(title)}
            if (it.get("site") or "").startswith("http"):
                rec["links"].append({"label": "Official Site", "url": it["site"], "note": None})
            if it.get("image"):
                src = it["image"].replace("http://", "https://", 1)
                rec["cover_url"] = src
            if ADULT_RE.search(title + " " + (blurb or "")):
                rec["tags"].append("Adult")
            out.append({k: v for k, v in rec.items() if v not in (None, "")})
    return out


def seed_from_works(cat, path=None, log=None):
    """Add the tracker's copy of rejet.jp/works to the catalog. It is the official list, so its
    details replace what the search scrape gave a CD (a cover already found is kept), and its
    series join the series list. A series it has complete is not read from the web again.
    → number of CDs added."""
    from tools.rejet_validate import norm
    path = path or WORKS_FILE
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8-sig") as f:
        raw = json.load(f)
    prog = cat.progress
    series_list = prog.setdefault("series_list", {})
    done = prog.setdefault("series_done", {})
    # the same CD may already be here from the scrape, filed under a name: id
    have = {(r.get("release_date"), norm(r.get("title"))): rid for rid, r in cat.records.items()}
    added = 0
    for rec in works_records(raw):
        rid = have.get((rec.get("release_date"), norm(rec["title"])), rec["source_id"])
        if not cat.get(rid):
            added += 1
        cat.put(rid, rec)
    for sname, info in (raw.get("series") or {}).items():
        sid = works_series_id(sname, info)
        cat.series[sid] = {"id": sid, "name": sname, "url": info.get("url")}
        if sid.isdigit():
            series_list.setdefault(sid, sname)
            items = info.get("items") or []
            if items and info.get("expected") == len(items) and not done.get(sid):
                done[sid] = sum(1 for it in items if KEEP_TYPES.match(it.get("type") or ""))
    prog["series_alias"] = dict(raw.get("alias") or {})
    prog["works_scraped"] = raw.get("scraped")
    cat.save()
    if log:
        log("works", 1, 1, f"{added} CDs added from {os.path.basename(path)} (rejet.jp/works, {raw.get('scraped')})")
    return added


def scrape_records(raw, series_list, aliases=None):
    """The friend's search scrape → catalog records. series_list ({cat id: name}) gives each
    official series its rejet.jp id, so the records line up with the ones read from the site.
    aliases ({scrape's name: official name}) covers series the two spell differently."""
    from tools import rejet_validate as rv
    ids = {rv.norm(name): sid for sid, name in (series_list or {}).items()}
    official = {rv.norm(a): o for a, o in (aliases or {}).items()}
    out = []
    for m in rv.merge_listings(raw):        # one record per CD, in its official series
        e, sname = m["entry"], m["series"]
        sname = official.get(rv.norm(sname), sname)
        sid = ids.get(rv.norm(sname)) or "name:" + rv.norm(sname)
        title = clean(e.get("title") or "")
        kind = rv.kind_of(title)
        rec = {"source": "rejet", "source_id": work_id(sid, title), "title": title, "title_jp": title,
               "label": "Rejet", "series": sname, "series_id": sid, "tags": ["Otome"],
               "voice_actors": [{"name": n, "name_jp": n, "character": None} for n in rv.parse_cv(title)],
               "tracks": [], "bonuses": [], "links": [], "format": clean(e.get("productType") or "") or None,
               "release_date": rv.jp_date(e.get("release")), "cd_type": rv.cd_type_of(title, kind),
               "source_url": f"{SITE}/works/?cat={sid}" if sid.isdigit() else e.get("source"),
               "series_order": kanji_order(title)}
        if ADULT_RE.search(title):
            rec["tags"].append("Adult")
        out.append({k: v for k, v in rec.items() if v not in (None, "")})
    return out


def seed_from_scrape(cat, path=None, log=None):
    """Add the friend's scrape to the catalog. A CD already read from the site keeps its
    record (and cover); the scrape only fills in what it has. → number of CDs added."""
    path = path or SCRAPE_FILE
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8-sig") as f:
        raw = json.load(f)
    have = {same_key(r): rid for rid, r in cat.records.items()}
    added = 0
    for rec in scrape_records(raw, cat.progress.get("series_list"), cat.progress.get("series_alias")):
        rid = have.get(same_key(rec), rec["source_id"])
        old = cat.get(rid)
        if old:
            for k, v in rec.items():
                old.setdefault(k, v)
        else:
            cat.put(rid, rec)
            added += 1
        sid = rec["series_id"]
        cat.series.setdefault(sid, {"id": sid, "name": rec["series"],
                                    "url": f"{SITE}/works/?cat={sid}" if sid.isdigit() else None})
    cat.save()
    if log:
        log("scrape", 1, 1, f"{added} CDs added from {os.path.basename(path)}")
    return added


class RejetSource(Source):
    key = "rejet"
    name = "REJET"
    homepage = SITE + "/works/"
    description = "REJET official works list (CD and download releases), from a friend's "                   "REJET DRAMA CD TRACKER scrape — read offline, no website needed."
    supports = ("search", "series", "url", "catalog")
    quick_search = True
    catalog_only = True     # searches and imports read the local catalog only — never the website

    # --- catalog --------------------------------------------------------------
    @staticmethod
    def catalog():
        from core import catalogs
        cat = catalogs.Catalog.load("rejet")
        return cat if cat and cat.records else None

    @staticmethod
    def _out(rec):
        from core import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False, offline=True):
        """Load the tracker (JSONS/rejet_works_catalog.json), then the search scrape
        (JSONS/rejet_unshared_catalog.json) for what it lacks. Nothing is read from the web."""
        if not os.path.exists(WORKS_FILE) and not os.path.exists(SCRAPE_FILE):
            raise SourceError("No REJET tracker found — run tools/rejet_works_import.py on the "
                              "REJET DRAMA CD TRACKER's catalog_data.js first.")
        seed_from_works(cat, log=log)
        seed_from_scrape(cat, log=log)
        for rec in cat.records.values():        # Wayback cover copies left by older builds
            alts = [u for u in rec.get("cover_alt_urls") or [] if "web.archive.org" not in u]
            if alts:
                rec["cover_alt_urls"] = alts
            else:
                rec.pop("cover_alt_urls", None)
        cat.data["complete"] = True
        cat.save()
        covers = sum(1 for r in cat.records.values() if r.get("cover_url"))
        log("done", 1, 1, f"{len(cat.records)} CD works in {len(cat.series)} series, "
                          f"{covers} with a cover link (from the tracker, no web)")

    # --- source API ------------------------------------------------------------
    def handles_url(self, url):
        return "rejet.jp" in url

    def check(self):
        cat = self.catalog()
        return f"Local catalog has {len(cat.records)} CDs (from the REJET DRAMA CD TRACKER)" if cat             else "No local catalog yet — build it under Maintenance → Tools & catalogs."

    def search(self, query, releases=True):
        cat = self.catalog()
        if not cat:
            raise SourceError("REJET has no local catalog yet — build it under Maintenance → Tools & catalogs.")
        series = []
        for s in cat.search_series(query):
            recs = cat.series_records(s["id"])
            if recs:
                series.append({"id": s["id"], "name": s["name"], "name_jp": None, "count": len(recs),
                               "url": s.get("url"), "source": self.key})
        recs = [self._out(r) for r in cat.search_records(query, limit=40)] if releases else []
        return {"series": series, "releases": recs}

    def series_releases(self, series_id):
        cat = self.catalog()
        if not cat or str(series_id) not in cat.series:
            raise SourceError("That REJET series isn't in the local catalog.")
        s = cat.series[str(series_id)]
        recs = [self._out(r) for r in cat.series_records(series_id)]
        return {"id": s["id"], "name": s["name"], "count": len(recs), "url": s.get("url"), "source": self.key}, recs

    def fetch_url(self, url):
        q = parse_qs(urlparse(unwrap(url)).query)
        sid = (q.get("cat") or [None])[0]
        if not sid:
            raise SourceError("Paste a REJET series link (rejet.jp/works/?cat=…).")
        # offline only: everything comes from the local catalog, never the website
        info, recs = self.series_releases(sid)
        return {"kind": "series", "series": info, "releases": recs}
