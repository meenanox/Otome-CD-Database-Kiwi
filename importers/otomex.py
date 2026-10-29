"""otomex.net (closed) via the Internet Archive's Wayback Machine.

otomex.net catalogued ~2,000 女性向けオリジナルドラマCD (2011–2015). The site is
gone, but the Wayback Machine kept most pages:

    otomex.net/cd/series            series index, split into 乙女向け / BL / 女性向け
    otomex.net/cd/series/<n>        CDs in a series (.game-list-box .datail)
    otomex.net/cd/<n>               one CD: h1.cd-title, .subcategory type,
                                    table.item-datatable (タイプ, シリーズ, 発売日,
                                    ジャンル, メーカー, イラスト…), #incast cast list

Pages are fetched raw ("id_" snapshots) with a pause between requests and a
long back-off when archive.org says to slow down.

Categorisation (the site's own genre → our tags):
    乙女向けドラマCD (type-otome / type1) → "Otome"
    BLドラマCD       (type-bl    / type2) → "BL"
    女性向けドラマCD (type3)              → "Women's"
    18歳以上推奨 marker                   → "Adult"
"""
import json
import os
import re
import threading
import time
from urllib.parse import urlparse, unquote

import requests
from bs4 import BeautifulSoup

from .base import Source, SourceError
from .rukoji import clean, parse_date
from .team_e import kanji_order

WAYBACK = "https://web.archive.org"
SITE = "http://otomex.net"
SNAPSHOT_YEAR = "2015"          # Wayback picks the capture closest to this

TYPE_TAGS = [
    (re.compile(r"乙女|type-otome|type1"), "Otome"),
    (re.compile(r"BL|ボーイズ|type-bl|type2"), "BL"),
    (re.compile(r"女性向け|type-josei|type-female|type3"), "Women's"),
]
ADULT_RE = re.compile(r"18歳以上|18禁|R-?18|成人向け")


def archived(path):
    return f"{WAYBACK}/web/{SNAPSHOT_YEAR}/{SITE}{path}"


def otomex_path(url):
    """Accept otomex.net/... or web.archive.org/web/<ts>/http://otomex.net/... → '/cd/1050'."""
    url = unquote(url.strip())
    m = re.search(r"otomex\.net(?::80)?(/[^\s?#]*)", url)
    return (m.group(1).rstrip("/") or "/") if m else None


def audience_tags(text):
    tags = []
    for rx, tag in TYPE_TAGS:
        if rx.search(text or "") and tag not in tags:
            tags.append(tag)
    # "女性向けオリジナルドラマCD" is the site-wide heading, so only count
    # Women's when it's the single audience given.
    if len(tags) > 1 and "Women's" in tags:
        tags.remove("Women's")
    return tags


def amazon_covers(src):
    """Best cover URLs for an Amazon thumbnail: full size on today's CDN, then the archived copy."""
    if not src:
        return []
    m = re.search(r"/images/I/([^./]+)", src)
    out = []
    if m:
        out.append(f"https://m.media-amazon.com/images/I/{m.group(1)}.jpg")
        out.append(re.sub(r"\._[^/]*_(?=\.jpg)", "", src))
    out.append(f"{WAYBACK}/web/{SNAPSHOT_YEAR}im_/{src}")
    return out


# ---------------------------------------------------------------- parsing

def parse_cd(html_text, cd_id):
    soup = BeautifulSoup(html_text, "html.parser")
    content = soup.select_one("#content") or soup
    h1 = content.select_one("h1.cd-title") or content.find("h1")
    if not h1:
        raise SourceError(f"otomex CD {cd_id}: the archived page has no CD on it.")
    title = clean(h1.get_text())
    rec = {"source": "otomex", "source_id": str(cd_id), "source_url": archived(f"/cd/{cd_id}"),
           "title": title, "title_jp": title, "voice_actors": [], "tags": [], "tracks": [],
           "bonuses": [], "links": []}

    sub = content.select_one(".subcategory")
    type_text = " ".join([sub.get_text(" ")] + [" ".join(s.get("class", [])) for s in sub.find_all(True)]) if sub else ""

    table = {}
    for tr in content.select("table.item-datatable tr"):
        th, td = tr.find("th"), tr.find("td")
        if th and td:
            table[clean(th.get_text())] = td

    def txt(key):
        td = table.get(key)
        v = clean(td.get_text(" ")) if td else None
        return None if v in (None, "", "--", "-") else v

    type_text += " " + (txt("タイプ") or "")
    rec["tags"] = audience_tags(type_text)
    if ADULT_RE.search(content.get_text(" ")[:3000] + " " + type_text):
        rec["tags"].append("Adult")

    if "シリーズ" in table:
        a = table["シリーズ"].find("a")
        if a:
            rec["series"] = clean(a.get_text())
            m = re.search(r"/cd/series/(\d+)", a.get("href", ""))
            if m:
                rec["series_id"] = m.group(1)
    if txt("発売日"):
        rec["release_date"] = parse_date(txt("発売日"))
    genre = txt("ジャンル")
    if genre:
        rec["cd_type"] = "Situation CD" if "シチュエーション" in genre else "Drama CD"
        rec["synopsis"] = genre
    if txt("メーカー"):
        a = table["メーカー"].find("a")
        rec["label"] = clean(a.get_text()) if a else txt("メーカー")
    for key, field in (("イラスト", "illustrator"), ("シナリオ", "scenario"), ("脚本", "scenario")):
        if txt(key):
            rec[field] = txt(key)

    for key in ("ドラマCD公式サイト", "公式サイト"):
        td = table.get(key)
        if td:
            for a in td.find_all("a"):
                img = a.find("img")
                label = (img.get("alt") if img else None) or clean(a.get_text()) or "Official Site"
                rec["links"].append({"label": "Official Site" if label == "公式サイト" else
                                     "Portal" if label == "ポータルサイト" else label,
                                     "url": a["href"], "note": "may be offline"})
    amz = content.select_one(".amazon-sale a[href*='amazon']")
    if amz:
        m = re.search(r"ASIN/([A-Z0-9]{10})", amz["href"])
        rec["links"].append({"label": "Amazon", "url": f"https://www.amazon.co.jp/dp/{m.group(1)}" if m
                             else amz["href"], "note": None})

    cast = content.select_one("#incast .text") or content.select_one("#incast")
    if cast:
        for note in cast.select(".x-small, .alignRight"):
            note.extract()
        for br in cast.find_all("br"):
            br.replace_with("\n")
        for line in cast.get_text().split("\n"):
            line = clean(line)
            if not line:
                continue
            parts = re.split(r"\s*－\s*", line, maxsplit=1)
            if len(parts) == 1:
                parts = re.split(r"\s+[-—–]\s*", line, maxsplit=1)
            char, va = (parts[0], parts[1]) if len(parts) == 2 and parts[1] else (None, parts[0])
            va = re.sub(r"[（(].*?[）)]$", "", va).strip()
            if va and not any(v["name"] == va for v in rec["voice_actors"]):
                rec["voice_actors"].append({"name": va, "name_jp": va, "character": char or None})

    img = content.select_one(".item-imagebox img.item-image") or content.select_one(".item-imagebox img")
    covers = amazon_covers(img.get("src") if img else None)
    if covers:
        rec["cover_url"] = covers[0]
        rec["cover_alt_urls"] = covers[1:]

    rec["series_order"] = kanji_order(title)
    return {k: v for k, v in rec.items() if v not in (None, "")}


def parse_series_index(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    root = soup.select_one(".cdseries") or soup
    out, category = [], None
    for el in root.find_all(["h3", "li"]):
        if el.name == "h3":
            category = audience_tags(el.get_text())
            continue
        a = el.find("a", href=re.compile(r"/cd/series/\d+"))
        if not a:
            continue
        sid = re.search(r"/cd/series/(\d+)", a["href"]).group(1)
        text = el.get_text(" ")
        m = re.search(r"[（(]\s*(\d+)\s*[）)]", text)
        desc = clean(text.split(")")[-1].split("）")[-1])
        out.append({"id": sid, "name": clean(a.get_text()), "name_jp": desc or None,
                    "count": int(m.group(1)) if m else None, "category": category or [],
                    "url": archived(f"/cd/series/{sid}"), "source": "otomex"})
    return out


def parse_list_ids(html_text):
    """CD ids on a series / list page, in page order."""
    ids = []
    for m in re.finditer(r"otomex\.net(?::80)?/cd/(\d+)[\"'/]", html_text):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    return ids


# ---------------------------------------------------------------- source

NO_CATALOG = "otomex.net has no local catalog yet — build it under Add CD → Sources."

class OtomexArchiveSource(Source):
    key = "otomex"
    name = "otomex.net (archive)"
    homepage = archived("/cd")
    description = "Closed CD catalogue (2011–2015), read through the Wayback Machine. " \
                  "Sorted by its own genres: Otome / BL / Women's."
    supports = ("series", "url", "search", "crawl", "catalog")
    quick_search = True
    catalog_only = True     # searches and imports read the local catalog only — never the website
    delay = 1.5             # seconds between archive.org requests
    crawl_delay = 4.0       # slower for the whole-archive crawl (~15 pages/minute)

    def __init__(self):
        super().__init__()
        self._series = None
        self._last = 0.0
        self._series_lock = threading.Lock()
        self._series_error = None      # (time, message) of the last failed load

    def wayback(self, path, delay=None, patient=False):
        """Fetch an archived otomex page as raw HTML, politely.

        Interactive calls (search, previews) give up quickly; the background
        archive import (patient=True) waits out rate limits."""
        url = f"{WAYBACK}/web/{SNAPSHOT_YEAR}id_/{SITE}{path}"
        wait = (delay if delay is not None else self.delay) - (time.time() - self._last)
        if wait > 0:
            self.sleep(wait)
        backoff = [10, 30, 90] if patient else [4]
        timeout = (15, 60) if patient else (10, 25)
        for attempt in range(len(backoff) + 1):
            self._last = time.time()
            try:
                r = self.http.get(url, timeout=timeout)
            except requests.RequestException as e:
                if attempt == len(backoff):
                    raise SourceError(f"Couldn't reach the Wayback Machine: {e}") from e
                self.sleep(backoff[attempt])
                continue
            if r.status_code in (429, 503, 502, 504) and attempt < len(backoff):
                self.sleep(int(r.headers.get("Retry-After") or backoff[attempt]))
                continue
            if r.status_code == 404:
                raise SourceError(f"The Wayback Machine has no copy of otomex.net{path}.")
            if r.status_code >= 400:
                raise SourceError(f"The Wayback Machine answered {r.status_code} for otomex.net{path}.")
            r.encoding = "utf-8"
            return r.text
        raise SourceError("The Wayback Machine is rate-limiting; try again in a few minutes.")

    @staticmethod
    def _cache_path():
        import db   # local import keeps the importer usable on its own
        return os.path.join(db.DATA_DIR, "cache", "otomex_series.json")

    def all_series(self, wait=True):
        """otomex's series index — fetched once, then kept in data/cache/.

        With wait=False (searches) it never blocks: if the list is still being
        fetched, or archive.org failed in the last few minutes, it says so at once."""
        if self._series is not None:
            return self._series
        if not wait:
            if self._series_error and time.time() - self._series_error[0] < 300:
                raise SourceError(f"otomex.net archive unavailable right now ({self._series_error[1]}). "
                                  "It will be retried in a few minutes.")
            if self._series_lock.locked():
                raise SourceError("otomex.net series list is still loading from the Wayback Machine — "
                                  "search again in a moment.")
        with self._series_lock:
            if self._series is None:
                path = self._cache_path()
                try:
                    with open(path, encoding="utf-8") as f:
                        self._series = json.load(f)
                except (OSError, ValueError):
                    try:
                        series = parse_series_index(self.wayback("/cd/series"))
                    except SourceError as e:
                        self._series_error = (time.time(), str(e))
                        raise
                    if not series:
                        raise SourceError("The archived otomex series list came back empty.")
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump(series, f, ensure_ascii=False)
                    self._series = series
                    self._series_error = None
            return self._series

    # --- local catalog (data/catalogs/otomex.json) ---------------------------
    @staticmethod
    def catalog():
        import catalogs
        cat = catalogs.Catalog.load("otomex")
        return cat if cat and cat.records else None

    @staticmethod
    def _from_catalog(rec):
        import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    def fetch_cd(self, cd_id, delay=None, patient=False):
        cat = self.catalog()
        if not cat:
            raise SourceError(NO_CATALOG)
        if not cat.get(cd_id):
            raise SourceError(f"otomex #{cd_id} isn't in the local catalog (the archive has no copy of it).")
        return self._from_catalog(cat.get(cd_id))

    def check(self):
        # Searches and imports only read the local catalog, so that's what matters here.
        cat = self.catalog()
        if not cat:
            raise SourceError(NO_CATALOG)
        return f"Local catalog has {len(cat.records)} CDs (the site itself is closed)"

    # --- public API ---------------------------------------------------------
    def handles_url(self, url):
        return "otomex.net" in url

    def search(self, query, releases=True):
        cat = self.catalog()
        if cat:
            series = []
            for s in cat.search_series(query):
                n = len(cat.series_records(s["id"]))
                if n:
                    series.append({"id": s["id"], "name": s["name"], "name_jp": s.get("description"),
                                   "count": n, "url": s.get("url"), "source": self.key})
            recs = [self._from_catalog(r) for r in cat.search_records(query, limit=40)] if releases else []
            return {"series": series, "releases": recs}
        raise SourceError(NO_CATALOG)

    def series_releases(self, series_id):
        cat = self.catalog()
        if cat and str(series_id) in cat.series and cat.series_records(series_id):
            s = cat.series[str(series_id)]
            recs = [self._from_catalog(r) for r in cat.series_records(series_id)]
            return ({"id": s["id"], "name": s["name"], "name_jp": s.get("description"), "count": len(recs),
                     "url": s.get("url"), "source": self.key}, recs)
        raise SourceError(NO_CATALOG if not cat else "That otomex series isn't in the local catalog.")

    def _series_releases_online(self, series_id):
        info = next((s for s in self.all_series() if s["id"] == str(series_id)), None) or \
            {"id": str(series_id), "name": f"otomex series {series_id}", "source": self.key,
             "url": archived(f"/cd/series/{series_id}")}
        ids = parse_list_ids(self.wayback(f"/cd/series/{series_id}"))
        records = []
        for cd_id in ids:
            try:
                rec = self.fetch_cd(cd_id)
            except SourceError:
                continue        # not archived — skip
            rec.setdefault("series", info["name"])
            for t in info.get("category") or []:
                if t not in rec["tags"]:
                    rec["tags"].append(t)
            records.append(rec)
        records.sort(key=lambda r: (r.get("series_order") is None, r.get("series_order") or 0,
                                    r.get("release_date") or "", r["title"]))
        return dict(info, count=len(records)), records

    def fetch_url(self, url):
        path = otomex_path(url)
        if not path:
            raise SourceError("That isn't an otomex.net link.")
        m = re.fullmatch(r"/cd/series/(\d+)(?:/type\d)?", path)
        if m:
            info, records = self.series_releases(m.group(1))
            return {"kind": "series", "series": info, "releases": records}
        m = re.fullmatch(r"/cd/(\d+)", path)
        if m:
            return {"kind": "release", "series": None, "releases": [self.fetch_cd(m.group(1))]}
        raise SourceError("Paste an otomex.net CD link (otomex.net/cd/1050) or series link "
                          "(otomex.net/cd/series/176) — Wayback links work too.")

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False):
        # always read every CD page: the catalog must hold tracks, story and cast, not just the list summary
        build_catalog(self, cat, details=True, log=log, should_stop=should_stop)

    # --- whole-archive crawl ----------------------------------------------
    def archived_ids(self, live=False):
        """Every otomex.net/cd/<n> page the Wayback Machine holds (CDX index).
        Uses the local catalog when there is one, unless live=True."""
        cat = None if live else self.catalog()
        if cat:
            return sorted(int(i) for i in cat.records)
        if not live:
            raise SourceError(NO_CATALOG)
        ids, resume = set(), None
        for _ in range(50):
            params = {"url": "otomex.net/cd/", "matchType": "prefix", "fl": "original",
                      "collapse": "urlkey", "filter": "statuscode:200", "limit": 5000,
                      "showResumeKey": "true"}
            if resume:
                params["resumeKey"] = resume
            try:
                r = self.http.get(f"{WAYBACK}/cdx/search/cdx", params=params, timeout=120)
                r.raise_for_status()
            except requests.RequestException as e:
                if ids:
                    break
                raise SourceError(f"Couldn't read the Wayback index: {e}") from e
            lines = r.text.strip().split("\n")
            resume = None
            if len(lines) >= 2 and lines[-2] == "":
                resume = lines[-1].strip()
                lines = lines[:-2]
            for line in lines:
                m = re.search(r"otomex\.net(?::80)?/cd/(\d+)/?$", line.strip())
                if m:
                    ids.add(int(m.group(1)))
            if not resume:
                break
            self.sleep(2)
        return sorted(ids)


# ================================================================ catalog builder
#
# Builds data/catalogs/otomex.json from the archived list pages so the app never
# has to search the Wayback Machine live. Phases (each resumable):
#   1. lists   – /cd/list/all/type1|2|3?pageID=N  (20 CDs per page, most fields)
#   2. series  – series index + each series' pages (series name/order, fills
#                CDs whose list page wasn't archived)
#   3. gaps    – any other archived /cd/<n> page not seen yet (via the CDX index)
#   4. details – optional: every CD page, for character names, illustrator, links

LIST_TYPES = {1: "Otome", 2: "BL", 3: "Women's"}
NO_IMAGE_RE = re.compile(r"no-image|noimage|/images/P/\.09\.|nowprinting", re.I)


def list_item_record(item, list_tags=()):
    """One `.datail` block from a list/series page → record (or None)."""
    a = item.select_one("h4 a") or item.select_one(".image a")
    if not a or not a.get("href"):
        return None
    m = re.search(r"/cd/(\d+)", a["href"])
    if not m:
        return None
    cd_id = m.group(1)
    title = clean(a.get_text())
    cat = item.select_one(".datail-category")
    cat_text = " ".join([cat.get_text(" ")] + [" ".join(s.get("class", [])) for s in cat.find_all(True)]) if cat else ""
    tags = list(list_tags) or audience_tags(cat_text)
    if cat and (cat.select_one(".adult") or ADULT_RE.search(cat_text)):
        tags.append("Adult")
    rec = {"source": "otomex", "source_id": cd_id, "source_url": archived(f"/cd/{cd_id}"),
           "title": title, "title_jp": title, "tags": tags, "voice_actors": [], "tracks": [],
           "bonuses": [], "links": []}
    p = item.select_one(".text p") or item.find("p")
    if p:
        for br in p.find_all("br"):
            br.replace_with("\n")
        for line in p.get_text().split("\n"):
            line = clean(line)
            k, _, v = line.partition("：")
            v = v.strip()
            if not v or v in ("--", "-", "未定"):
                continue
            if k == "メーカー":
                rec["label"] = v
            elif k == "発売日":
                rec["release_date"] = parse_date(v)
            elif k == "ジャンル":
                rec["synopsis"] = v
                rec["cd_type"] = "Situation CD" if "シチュエーション" in v else "Drama CD"
            elif k == "出演声優":
                for name in re.split(r"\s*[／/、,]\s*", v):
                    name = name.strip()
                    if name and not any(x["name"] == name for x in rec["voice_actors"]):
                        rec["voice_actors"].append({"name": name, "name_jp": name, "character": None})
    img = item.select_one(".image img")
    src = img.get("src") if img else None
    if src and not NO_IMAGE_RE.search(src):
        covers = amazon_covers(src) if "amazon" in src else [src, f"{WAYBACK}/web/{SNAPSHOT_YEAR}im_/{src}"]
        rec["cover_url"], rec["cover_alt_urls"] = covers[0], covers[1:]
    rec["series_order"] = kanji_order(title)
    return {k: v for k, v in rec.items() if v not in (None, "")}


def parse_list_page(html_text, list_tags=()):
    """→ (total CDs in the whole list or None, [records on this page])"""
    soup = BeautifulSoup(html_text, "html.parser")
    m = re.search(r"全\s*(\d+)\s*件", soup.get_text(" "))
    total = int(m.group(1)) if m else None
    recs = [r for r in (list_item_record(it, list_tags) for it in soup.select(".datail")) if r]
    return total, recs


def build_catalog(src, cat, details=False, log=print, should_stop=lambda: False, delay=1.0):
    """Fill/refresh a Catalog for otomex. Yields nothing; reports through log(phase, done, total, msg)."""
    prog = cat.progress
    pages_done = prog.setdefault("pages", {})
    fetch = lambda path: src.wayback(path, delay=delay, patient=True)

    def stop():
        if should_stop():
            cat.save()
            raise KeyboardInterrupt

    # ---- 1. list pages
    for t, tag in LIST_TYPES.items():
        key1 = f"type{t}:1"
        total_key = f"type{t}:total"
        if total_key not in prog:
            try:
                total, recs = parse_list_page(fetch(f"/cd/list/all/type{t}"), [tag])
            except SourceError as e:
                log("lists", 0, 0, f"type{t} first page unavailable: {e}")
                continue
            prog[total_key] = total or len(recs)
            for r in recs:
                cat.put(r["source_id"], r)
            pages_done[key1] = len(recs)
            cat.save()
        pages = -(-int(prog[total_key]) // 20)
        for page in range(2, pages + 1):
            key = f"type{t}:{page}"
            if key in pages_done:
                continue
            stop()
            log("lists", page, pages, f"{tag} list, page {page} of {pages}")
            try:
                _, recs = parse_list_page(fetch(f"/cd/list/all/type{t}?pageID={page}"), [tag])
                for r in recs:
                    cat.put(r["source_id"], r)
                pages_done[key] = len(recs)
            except SourceError:
                pages_done[key] = "missing"
            cat.save()
    log("lists", 1, 1, f"{len(cat.records)} CDs from list pages")

    # ---- 2. series
    if not cat.series:
        try:
            for s in parse_series_index(fetch("/cd/series")):
                cat.series[s["id"]] = {"id": s["id"], "name": s["name"], "description": s.get("name_jp"),
                                       "count": s.get("count"), "category": s.get("category", []),
                                       "url": s["url"]}
            cat.save()
        except SourceError as e:
            log("series", 0, 0, f"series index unavailable: {e}")
    series_done = prog.setdefault("series_done", {})
    sids = list(cat.series)
    for n, sid in enumerate(sids, 1):
        if sid in series_done:
            continue
        stop()
        info = cat.series[sid]
        log("series", n, len(sids), f"series {info['name']}")
        found, page = 0, 1
        while True:
            try:
                html = fetch(f"/cd/series/{sid}" + (f"?pageID={page}" if page > 1 else ""))
            except SourceError:
                break
            total, recs = parse_list_page(html)
            ids = parse_list_ids(html) if not recs else [r["source_id"] for r in recs]
            for r in recs:
                cat.put(r["source_id"], r)          # fills CDs missing from list pages
            for cid in ids:
                rec = cat.get(cid)
                if rec:
                    rec["series"], rec["series_id"] = info["name"], sid
            found += len(ids)
            if not total or page * 20 >= total or not ids:
                break
            page += 1
        series_done[sid] = found
        cat.save()

    # ---- 3. gaps: archived CD pages we haven't seen
    if not prog.get("gaps_done"):
        try:
            ids = src.archived_ids(live=True)
        except SourceError as e:
            ids = []
            log("gaps", 0, 0, f"archive index unavailable: {e}")
        missing = [i for i in ids if str(i) not in cat.records]
        prog["gaps_total"] = len(missing)
        for n, cid in enumerate(missing, 1):
            stop()
            try:
                rec = parse_cd(fetch(f"/cd/{cid}"), cid)
                rec["_detailed"] = True
                cat.put(cid, rec)
                cast = "、".join(v.get("name") or "" for v in rec.get("voice_actors", [])[:4])
                log("gaps", n, len(missing), f"added #{cid} 「{rec.get('title')}」" + (f" · CV {cast}" if cast else ""))
            except SourceError as e:
                log("gaps", n, len(missing), f"skipped #{cid}: {e}")
            if n % 10 == 0:
                cat.save()
        if ids:
            prog["gaps_done"] = True
        cat.save()

    # ---- 4. details: every CD page (tracks, story, characters, illustrator)
    if details:
        todo = [rid for rid, r in cat.records.items() if not r.get("_detailed") and not r.get("_no_detail")]
        for n, rid in enumerate(todo, 1):
            stop()
            log("details", n, len(todo), cat.records[rid].get("title", rid))
            try:
                rec = parse_cd(fetch(f"/cd/{rid}"), rid)
                rec.pop("source_url", None)
                rec["_detailed"] = True
                cat.put(rid, rec)
            except SourceError:
                cat.records[rid]["_no_detail"] = True
            if n % 10 == 0:
                cat.save()
    cat.data["complete"] = True
    cat.save()
    log("done", 1, 1, f"{len(cat.records)} CDs, {len(cat.series)} series")
