"""REJET (rejet.jp/works) — official works list, CD releases only.

rejet.jp/works is a WordPress list filtered by series (?cat=<id>&paged=<n>).
The live /works/ pages currently fail (HTTP 500), so the catalog builder uses
the Wayback Machine copy and switches to the live site if it recovers.

Each work (article.item):
    img.worksimg            cover (wp-content/uploads/…)
    .links a                official site
    p.type                  CD / 配信 / PSVita / DVD / 書籍 …
    p.cate a[rel=category]  series (cat id)
    h2                      title (voice actors usually as "CV.○○")
    p.date                  発売日:2024年8月28日
    p.plice                 価格
    .text pre               blurb

Kept: type CD or 配信. Tags: "Otome" (REJET is a women's label), "Adult" when
the title/blurb says R18.
"""
import hashlib
import json
import os
import re
import time
from urllib.parse import urlparse, parse_qs, unquote

import requests
from bs4 import BeautifulSoup

from .base import Source, SourceError
from .rukoji import clean, parse_date
from .team_e import kanji_order

SITE = "https://rejet.jp"
WAYBACK = "https://web.archive.org"
# A friend's scrape of rejet.jp's search (title, date, type, series — no covers or blurbs)
SCRAPE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "JSONS", "rejet_unshared_catalog.json")
# A Rejet series tracker's copy of rejet.jp/works (covers, blurbs, prices, official sites),
# converted from its catalog_data.js by tools/rejet_works_import.py
WORKS_FILE = os.path.join(os.path.dirname(SCRAPE_FILE), "rejet_works_catalog.json")
KEEP_TYPES = re.compile(r"^\s*(CD|配信)", re.I)
ADULT_RE = re.compile(r"R-?18|18禁|成人向け|18歳以上")
CV_RE = re.compile(r"(?:CV|ＣＶ|cv)\s*[.:：．]?\s*([^\s、,／/）)」』【】]+(?:\s[^\s、,／/）)」』【】A-Za-z]+)?)")


class RateLimited(SourceError):
    """The site or archive keeps refusing (429 / 5xx / no connection) — stop and try again later."""


def work_id(series_id, title):
    return hashlib.md5(f"{series_id}|{title}".encode("utf-8")).hexdigest()[:12]


def unwrap(url):
    """Strip a web.archive.org/web/<ts>/ prefix."""
    return re.sub(r"^https?://web\.archive\.org/web/\d+[a-z_]*/", "", url or "")


def parse_series_options(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    out = {}
    for opt in soup.select("select#cat option"):
        v = (opt.get("value") or "").strip()
        if v and v != "0":
            out[v] = clean(opt.get_text())
    return out


def parse_works_page(html_text, series_id=None, series_name=None):
    """→ (total works in this series or None, [records] — CD/配信 only, number of works on the page)"""
    soup = BeautifulSoup(html_text, "html.parser")
    m = re.search(r"全\s*(\d+)", (soup.select_one(".pager .count") or soup).get_text(" "))
    total = int(m.group(1)) if m else None
    recs = []
    articles = soup.select("article.item")
    for item in articles:
        h2 = item.find("h2")
        if not h2:
            continue
        title = clean(h2.get_text())
        typ = clean((item.select_one("p.type") or item).get_text()) if item.select_one("p.type") else ""
        if not KEEP_TYPES.match(typ):
            continue
        cate = item.select_one("p.cate a[rel=category]") or item.select_one("p.cate a[href*='cat=']")
        sid, sname = series_id, series_name
        if cate:
            q = parse_qs(urlparse(unwrap(cate.get("href", ""))).query)
            sid = (q.get("cat") or [sid])[0]
            sname = clean(cate.get_text()) or sname
        blurb = None
        txt = item.select_one(".text")
        if txt:
            blurb = re.sub(r"[ \t]+", " ", txt.get_text("\n")).strip()
            blurb = re.sub(r"\n{3,}", "\n\n", blurb) or None
        rec = {"source": "rejet", "source_id": work_id(sid, title), "title": title, "title_jp": title,
               "label": "Rejet", "series": sname, "series_id": sid, "tags": ["Otome"],
               "voice_actors": [], "tracks": [], "bonuses": [], "links": [], "synopsis": blurb,
               "format": typ,
               "source_url": f"{SITE}/works/?cat={sid}" if sid else f"{SITE}/works/"}
        d = item.select_one("p.date")
        if d:
            rec["release_date"] = parse_date(re.sub(r"^.*?[:：]", "", clean(d.get_text())))
        for name in CV_RE.findall(title + " " + (blurb or "")[:300]):
            name = name.strip()
            if name and not any(v["name"] == name for v in rec["voice_actors"]):
                rec["voice_actors"].append({"name": name, "name_jp": name, "character": None})
        rec["cd_type"] = "Situation CD" if re.search(r"シチュエーション|シチュ|ドS|吸血CD|添い寝|ささやき|囁", title + (blurb or "")) \
            else "Drama CD"
        if ADULT_RE.search(title + " " + (blurb or "")):
            rec["tags"].append("Adult")
        img = item.select_one("img.worksimg") or item.select_one(".images img")
        if img and img.get("src") and "btn_" not in img["src"]:
            src = unwrap(img["src"]).replace("http://", "https://", 1)
            rec["cover_url"] = src
            rec["cover_alt_urls"] = [f"{WAYBACK}/web/2026im_/{src}"]
        for a in item.select(".links a[href]"):
            href = unwrap(a["href"])
            if href.startswith("http"):
                rec["links"].append({"label": "Official Site", "url": href, "note": None})
        rec["series_order"] = kanji_order(title)
        recs.append({k: v for k, v in rec.items() if v not in (None, "")})
    return total, recs, len(articles)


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
                rec["cover_alt_urls"] = [f"{WAYBACK}/web/2026im_/{src}"]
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


def series_pages(fetch, sid, name, log=None):
    """All CD works of one series, following ?paged= until the pages run out.
    An unarchived page in the middle is skipped; two missing pages in a row end the series."""
    out, seen, misses = [], set(), 0
    for page in range(1, 300):
        path = f"/works/?cat={sid}" + (f"&paged={page}" if page > 1 else "")
        try:
            _, recs, n = parse_works_page(fetch(path), sid, name)
        except RateLimited:
            raise           # not a missing page: the series isn't finished
        except SourceError:
            if page == 1:
                raise
            misses += 1
            if misses >= 2:
                break
            continue
        misses = 0
        new = [r for r in recs if r["source_id"] not in seen]
        if n == 0 or (recs and not new):
            break           # past the last page (WordPress repeats or returns nothing)
        for r in new:
            seen.add(r["source_id"])
            out.append(r)
        if log:
            log(page)
    return out


class RejetSource(Source):
    key = "rejet"
    name = "REJET"
    homepage = SITE + "/works/"
    description = "REJET official works list (CD and download releases). Read from a local catalog " \
                  "built from rejet.jp or its Wayback Machine copy."
    supports = ("search", "series", "url", "catalog")
    quick_search = True
    catalog_only = True     # searches need the local catalog
    delay = 1.2
    wayback_delay = 4.0     # archive.org allows ~15 requests a minute

    def __init__(self):
        super().__init__()
        self._last = 0.0

    def _pause(self, delay):
        wait = (self.delay if delay is None else delay) - (time.time() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = time.time()

    def live_up(self):
        try:
            r = self.http.get(SITE + "/works/?cat=51", timeout=(8, 15))
            return r.status_code == 200 and "article" in r.text
        except requests.RequestException:
            return False

    def page(self, path, live, delay=None):
        url = SITE + path if live else f"{WAYBACK}/web/2026id_/{SITE}{path}"
        where = "rejet.jp" if live else "the Wayback Machine"
        if delay is None and not live:
            delay = self.wayback_delay
        backoff = [10, 30, 90]
        for attempt in range(len(backoff) + 1):
            self._pause(delay)
            try:
                r = self.http.get(url, timeout=(12, 60))
            except requests.RequestException as e:
                if attempt == len(backoff):
                    raise RateLimited(f"Couldn't reach {where}: {e}") from e
                self.sleep(backoff[attempt])
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                if attempt == len(backoff):
                    raise RateLimited(f"{where} keeps answering {r.status_code} — try again later.")
                self.sleep(int(r.headers.get("Retry-After") or backoff[attempt]))
                continue
            if r.status_code >= 400:
                raise SourceError(f"No copy of rejet.jp{path} ({r.status_code})")
            r.encoding = "utf-8"
            return r.text
        raise RateLimited(f"{where} is rate-limiting — try again later.")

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

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False, offline=False):
        """offline=True only adds the offline copies (JSONS/rejet_works_catalog.json, then
        JSONS/rejet_unshared_catalog.json for what it lacks)."""
        prog = cat.progress
        seed_from_works(cat, log=log)
        seed_from_scrape(cat, log=log)
        if offline:
            covers = sum(1 for r in cat.records.values() if r.get("cover_url"))
            log("done", 1, 1, f"{len(cat.records)} CD works, {covers} with covers (offline copies only)")
            return
        live = self.live_up()
        log("start", 0, 0, "rejet.jp works is online" if live else "rejet.jp works is down — reading the Wayback Machine copy")
        if not prog.get("series_list"):
            prog["series_list"] = parse_series_options(self.page("/works/?cat=51", live))
            if not prog["series_list"]:
                raise SourceError("Couldn't read REJET's series list.")
            cat.save()
        done = prog.setdefault("series_done", {})
        empty = prog.setdefault("series_empty", [])     # read fine (or never archived) and had no CDs
        items = list(prog["series_list"].items())
        # A series counts as finished when it gave CDs or is known to have none. A 0 in
        # series_done without series_empty is from older builds that saved failed fetches
        # as empty, so it is read again.
        todo = [(n, sid, name) for n, (sid, name) in enumerate(items, 1)
                if not done.get(sid) and sid not in empty]
        for n, sid, name in todo:
            if should_stop():
                cat.save()
                raise KeyboardInterrupt
            log("series", n, len(items), name)
            cat.series[sid] = {"id": sid, "name": name, "url": f"{SITE}/works/?cat={sid}"}
            try:
                recs = series_pages(lambda path: self.page(path, live), sid, name,
                                    log=lambda pg: log("series", n, len(items), f"{name} — page {pg}"))
            except RateLimited as e:
                cat.save()
                left = sum(1 for _, s, _ in todo if not done.get(s) and s not in empty)
                raise SourceError(f"{e} Stopped at {name}; {left} series still to read — run again later.") from e
            except SourceError:
                recs = []       # page 1 was never archived
            have = {same_key(r): rid for rid, r in cat.records.items()}
            for r in recs:      # the site's copy wins over a scrape record of the same CD
                cat.put(have.get(same_key(r), r["source_id"]), r)
            done[sid] = len(recs)
            if not recs and sid not in empty:
                empty.append(sid)
            cat.save()
        cat.data["complete"] = True
        cat.save()
        log("done", 1, 1, f"{len(cat.records)} CD works from {len(items)} series")

    # --- source API ------------------------------------------------------------
    def handles_url(self, url):
        return "rejet.jp" in url

    def check(self):
        return "rejet.jp works is up" if self.live_up() else "rejet.jp works is down — the catalog uses the archive"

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
