"""ポケットドラマCD / pokedora.com (download store, EC-CUBE).

pokedora.com has been in maintenance since Oct 2026, so the catalog builder
reads the Wayback Machine copy and switches to the live site automatically if
it comes back. Product pages: /products/detail.php?product_id=<n>

    h1.item_detail_info_title            title (often with 【出演声優：…】)
    .product_categories                  genre: BLCD / シチュエーションCD /
                                         配信限定シチュエーション / 女性向けドラマCD / …
    #set .item_records .record_title_char  tracks (each track is also its own
                                         product — those are skipped)
    .item_privilege_content              store bonuses (特典)
    h2 内容紹介 / ストーリー・キャラクター紹介   synopsis / characters
    h2 作品情報 .item_detail_extra       出演声優, シリーズ (tag_type=2), レーベル,
                                         関連ワード
    /get_image.php?product_id=<n>&thumb=large   cover

Categorisation: BLCD → "BL"; シチュエーションCD / 配信限定シチュエーション /
女性向けドラマCD → "Otome" or "Women's"; R18 markers → "Adult".
"""
import re
import time
from urllib.parse import urlparse, parse_qs, unquote

import requests
from bs4 import BeautifulSoup

from .base import Source, SourceError
from .rukoji import clean
from .team_e import kanji_order

SITE = "https://pokedora.com"
WAYBACK = "https://web.archive.org"

# genre → (cd_type, audience tag); genres not listed are skipped by the catalog
GENRES = {
    "BLCD": ("Drama CD", "BL"),
    "シチュエーションCD": ("Situation CD", "Otome"),
    "配信限定シチュエーション": ("Situation CD", "Otome"),
    "女性向けドラマCD": ("Drama CD", "Women's"),
}
OTHER_GENRES = {"一般ドラマCD", "オーディオブック", "音楽", "ASMR"}
ADULT_RE = re.compile(r"R-?18|18禁|成人向け|18歳以上")


def product_id(url):
    q = parse_qs(urlparse(unquote(url)).query)
    pid = (q.get("product_id") or [None])[0]
    if not pid:
        m = re.search(r"product_id=(\d+)", url)
        pid = m.group(1) if m else None
    return pid


def clean_title(t):
    t = clean(t)
    t = re.sub(r"\s*【出演(?:声優)?[:：][^】]*】\s*$", "", t)
    return t.strip()


def _section(soup, heading):
    h = soup.find(lambda el: el.name in ("h2", "h3") and clean(el.get_text()) == heading)
    return h.find_parent(class_="item_detail_content") if h else None


def _text_block(sec):
    if not sec:
        return None
    inner = sec.select_one(".item_detail_content_inner") or sec
    for br in inner.find_all("br"):
        br.replace_with("\n")
    lines = [clean(l) for l in inner.get_text().split("\n")]
    text = "\n".join(lines).strip()
    return re.sub(r"\n{3,}", "\n\n", text) or None


def parse_product(html_text, pid, source_url=None):
    """Product page → record, or None when it isn't a whole work (a single track, music, …)."""
    soup = BeautifulSoup(html_text, "html.parser")
    h1 = soup.select_one("h1.item_detail_info_title") or soup.select_one(".item_detail h1")
    if not h1:
        return None
    raw_title = clean(h1.get_text())
    cats = [clean(s.get_text()) for s in soup.select(".product_categories .product_catgory_el")
            if "bonus" not in " ".join(s.get("class", []))]
    genre = next((c for c in cats if c in GENRES or c in OTHER_GENRES), cats[0] if cats else None)
    crumbs = [clean(li.get_text()) for li in soup.select("#breadcrumb li")]

    rec = {"source": "pokedora", "source_id": str(pid),
           "source_url": source_url or f"{SITE}/products/detail.php?product_id={pid}",
           "title": clean_title(raw_title), "title_jp": clean_title(raw_title), "label": None,
           "voice_actors": [], "tags": [], "tracks": [], "bonuses": [], "links": [],
           "genre": genre, "store": crumbs[1] if len(crumbs) > 2 else None}

    # whole works list their tracks; single-track products don't
    child_ids = []
    for n, a in enumerate(soup.select("#set .item_records .record_title_char"), 1):
        t = clean(a.get_text())
        m = re.match(r"^(?:T?\d{1,3})[\s_.．:：]+(.*)$", t)
        rec["tracks"].append({"no": n, "title": (m.group(1) if m else t).strip(), "duration": None})
        if a.get("href"):
            cid = product_id(a["href"])
            if cid and cid != str(pid):
                child_ids.append(cid)
    rec["_children"] = child_ids

    extra = {}
    for row in soup.select(".item_detail_extra"):
        head = row.select_one(".item_detail_extra_header")
        if head:
            extra[clean(head.get_text())] = row.select(".item_detail_extra_content a") or \
                [row.select_one(".item_detail_extra_content")]
    for a in extra.get("出演声優", []) or soup.select(".item_detail_info_desc_content a"):
        if a is None:
            continue
        name = clean(a.get_text())
        if name and not any(v["name"] == name for v in rec["voice_actors"]):
            rec["voice_actors"].append({"name": name, "name_jp": name, "character": None})
    if extra.get("シリーズ") and extra["シリーズ"][0] is not None:
        a = extra["シリーズ"][0]
        rec["series"] = clean(a.get_text())
        m = re.search(r"tag_id=(\d+)", a.get("href") or "")
        if m:
            rec["series_id"] = m.group(1)
    if extra.get("レーベル") and extra["レーベル"][0] is not None:
        rec["label"] = clean(extra["レーベル"][0].get_text())
    keywords = [clean(a.get_text()) for a in extra.get("関連ワード", []) if a is not None]
    if keywords:
        rec["keywords"] = keywords

    # characters "名前(CV:声優)" → fill character names
    chars = _text_block(_section(soup, "ストーリー・キャラクター紹介"))
    if chars:
        rec["characters"] = chars
        for m in re.finditer(r"^(.+?)[（(]\s*CV[.:：]?\s*([^)）]+)[)）]", chars, re.M):
            for va in rec["voice_actors"]:
                if va["name"] == m.group(2).strip() and not va["character"]:
                    va["character"] = m.group(1).strip()
    rec["synopsis"] = _text_block(_section(soup, "内容紹介"))

    for box in soup.select(".item_privilege_content"):
        store = clean((box.select_one(".privilege_type_label") or box).get_text()) if box.select_one(".privilege_type_label") else None
        title = clean(box.select_one(".privilege_title").get_text()) if box.select_one(".privilege_title") else None
        if title:
            grp = next((b for b in rec["bonuses"] if b["store"] == store), None)
            if not grp:
                grp = {"store": store, "items": []}
                rec["bonuses"].append(grp)
            if title not in grp["items"]:
                grp["items"].append(title)

    cd_type, audience = GENRES.get(genre, (None, None))
    rec["cd_type"] = cd_type
    if audience:
        rec["tags"].append(audience)
    if ADULT_RE.search(" ".join([raw_title, *cats, *keywords])):
        rec["tags"].append("Adult")
    rec["cover_url"] = f"{SITE}/get_image.php?product_id={pid}&thumb=large"
    rec["cover_alt_urls"] = [f"{WAYBACK}/web/2026im_/{SITE}/get_image.php?product_id={pid}&thumb=large"]
    rec["links"].append({"label": "pokedora", "url": f"{SITE}/products/detail.php?product_id={pid}", "note": None})
    rec["series_order"] = kanji_order(rec["title"]) or _trailing_number(rec["title"])
    return {k: v for k, v in rec.items() if v not in (None, "")}


def _trailing_number(title):
    m = re.search(r"[「『]?[^」』]*?(\d+|[０-９]+)[」』]", title or "")
    if m:
        s = m.group(1).translate(str.maketrans("０１２３４５６７８９", "0123456789"))
        return float(s)
    return None


def is_wanted(rec, genres=None):
    """Default catalog filter: women's genres only."""
    genres = genres or set(GENRES)
    return bool(rec) and rec.get("genre") in genres and len(rec.get("tracks", [])) > 0


class PokedoraSource(Source):
    key = "pokedora"
    name = "pokedora (ポケドラ)"
    homepage = SITE
    description = "ポケットドラマCD download store. Read from a local catalog built from the live site " \
                  "or, while it's down, the Wayback Machine."
    supports = ("search", "url", "series", "catalog")
    quick_search = True
    catalog_only = True     # searches need the local catalog
    delay = 1.2

    def __init__(self):
        super().__init__()
        self._last = 0.0

    # --- fetching ------------------------------------------------------------
    def _pause(self, delay):
        wait = (self.delay if delay is None else delay) - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()

    def live_up(self):
        try:
            r = self.http.get(SITE + "/", timeout=(8, 15))
            return r.status_code == 200 and "maitenance" not in r.text[:5000] and "メンテナンス" not in r.text[:3000]
        except requests.RequestException:
            return False

    def page(self, path, live, delay=None, patient=True):
        """Fetch a pokedora page from the live site or the Wayback Machine."""
        url = SITE + path if live else f"{WAYBACK}/web/2026id_/{SITE}{path}"
        backoff = [10, 30, 90] if patient else [4]
        for attempt in range(len(backoff) + 1):
            self._pause(delay)
            try:
                r = self.http.get(url, timeout=(12, 60))
            except requests.RequestException as e:
                if attempt == len(backoff):
                    raise SourceError(f"Couldn't reach {'pokedora' if live else 'the Wayback Machine'}: {e}") from e
                time.sleep(backoff[attempt])
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < len(backoff):
                time.sleep(int(r.headers.get("Retry-After") or backoff[attempt]))
                continue
            if r.status_code == 404:
                raise SourceError(f"No copy of pokedora{path}")
            if r.status_code >= 400:
                raise SourceError(f"{'pokedora' if live else 'Wayback'} answered {r.status_code} for {path}")
            r.encoding = "utf-8"
            return r.text
        raise SourceError("Rate-limited — try again later.")

    # --- catalog --------------------------------------------------------------
    @staticmethod
    def catalog():
        import catalogs
        cat = catalogs.Catalog.load("pokedora")
        return cat if cat and cat.records else None

    @staticmethod
    def _out(rec):
        import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    def archived_product_ids(self, log=print):
        """Every product page the Wayback Machine holds (CDX index, paged)."""
        ids, page, pages = set(), 0, None
        base = {"url": "pokedora.com/products/detail.php", "matchType": "prefix", "fl": "original",
                "collapse": "urlkey", "filter": "statuscode:200"}
        for attempt in range(6):
            try:
                r = self.http.get(f"{WAYBACK}/cdx/search/cdx", params=dict(base, showNumPages="true"), timeout=90)
                r.raise_for_status()
                pages = int(r.text.strip() or 0)
                break
            except (requests.RequestException, ValueError):
                time.sleep(20 * (attempt + 1))
        if pages is None:
            raise SourceError("The Wayback Machine's index is offline right now — try again later.")
        while page < pages:
            log("index", page + 1, pages, f"archive index page {page + 1} of {pages}")
            for attempt in range(5):
                try:
                    r = self.http.get(f"{WAYBACK}/cdx/search/cdx", params=dict(base, page=page), timeout=120)
                    r.raise_for_status()
                    break
                except requests.RequestException:
                    time.sleep(20 * (attempt + 1))
            else:
                raise SourceError("The Wayback Machine's index stopped answering — run again to resume.")
            for line in r.text.split("\n"):
                pid = product_id(line.strip())
                if pid and pid.isdigit():
                    ids.add(int(pid))
            page += 1
            time.sleep(2)
        return sorted(ids, reverse=True)

    def live_product_ids(self, log=print):
        """Enumerate products from the live site's genre listings."""
        ids = set()
        for gid in (1, 2, 3, 4):
            seen_before = -1
            for pageno in range(1, 1000):
                log("index", pageno, 0, f"live list genre {gid}, page {pageno}")
                html = self.page(f"/products/list.php?mode=search&genre_tag_id={gid}&disp_number=100&pageno={pageno}",
                                 live=True)
                found = {int(p) for p in re.findall(r"detail\.php\?product_id=(\d+)", html)}
                ids |= found
                if len(ids) == seen_before or not found:
                    break
                seen_before = len(ids)
        return sorted(ids, reverse=True)

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False):
        prog = cat.progress
        live = self.live_up()
        log("start", 0, 0, "pokedora is online — reading the live site" if live
            else "pokedora is offline — reading the Wayback Machine copy")
        if not prog.get("ids") or (live and not prog.get("ids_live")):
            ids = self.live_product_ids(log) if live else self.archived_product_ids(log)
            prog["ids"], prog["ids_live"] = ids, live
            cat.save()
        ids = prog["ids"]
        done = set(prog.setdefault("done", []))
        children = set(prog.setdefault("children", []))
        skipped = prog.setdefault("skipped", 0)
        for n, pid in enumerate(ids, 1):
            if str(pid) in done or str(pid) in children or str(pid) in cat.records:
                continue
            if should_stop():
                prog["done"], prog["children"], prog["skipped"] = sorted(done), sorted(children), skipped
                cat.save()
                raise KeyboardInterrupt
            log("products", n, len(ids), f"product {pid} · {len(cat.records)} kept, {skipped} skipped")
            try:
                rec = parse_product(self.page(f"/products/detail.php?product_id={pid}", live=live), pid)
            except SourceError:
                rec = None
            done.add(str(pid))
            if rec:
                children.update(rec.pop("_children", []))
                if is_wanted(rec):
                    if rec.get("series_id"):
                        cat.series.setdefault(rec["series_id"], {"id": rec["series_id"], "name": rec["series"],
                                                                 "url": f"{SITE}/tags/?tag_type=2&tag_id={rec['series_id']}"})
                    cat.put(pid, rec)
                else:
                    skipped += 1
            else:
                skipped += 1
            if n % 15 == 0:
                prog["done"], prog["children"], prog["skipped"] = sorted(done), sorted(children), skipped
                cat.save()
        prog["done"], prog["children"], prog["skipped"] = sorted(done), sorted(children), skipped
        cat.data["complete"] = True
        cat.save()
        log("done", 1, 1, f"{len(cat.records)} works kept, {skipped} skipped (tracks, music, other genres)")

    # --- source API ------------------------------------------------------------
    def handles_url(self, url):
        return "pokedora.com" in url

    def check(self):
        return "Live site is up" if self.live_up() else "Live site is down (maintenance) — the catalog uses the archive"

    def search(self, query, releases=True):
        cat = self.catalog()
        if not cat:
            raise SourceError("pokedora has no local catalog yet — build it under Add CD → Sources.")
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
            raise SourceError("That pokedora series isn't in the local catalog.")
        s = cat.series[str(series_id)]
        recs = [self._out(r) for r in cat.series_records(series_id)]
        return {"id": s["id"], "name": s["name"], "count": len(recs), "url": s.get("url"), "source": self.key}, recs

    def fetch_url(self, url):
        pid = product_id(url)
        if not pid:
            raise SourceError("Paste a pokedora product link (…/products/detail.php?product_id=…).")
        cat = self.catalog()
        if cat and cat.get(pid):
            return {"kind": "release", "series": None, "releases": [self._out(cat.get(pid))]}
        live = self.live_up()
        rec = parse_product(self.page(f"/products/detail.php?product_id={pid}", live=live, delay=0, patient=False), pid)
        if not rec:
            raise SourceError("That pokedora page isn't a drama CD (it may be a single track).")
        rec.pop("_children", None)
        return {"kind": "release", "series": None, "releases": [rec]}
