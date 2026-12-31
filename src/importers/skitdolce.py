"""SKiT Dolce (skitdolce.jp) — Rejet's online shop, CD category only.

The shop's own search box always sends keyword_condition=ITEM.ZAIKO_TOTAL
(在庫ありに絞り込み, in stock only). We leave it out, so sold-out and
long-finished CDs are found too: e.g. "DIABOLIK" gives 180 CDs, not 76.

    /category/A001/?keyword=…&SEARCH_MAX_ROW_LIST=200&next_page=n   CDs (A001), 200 a page
    /category/B0xx/                                                   a series (作品), every item type
    /item/<code>.html                                                 one item

List items (li.p-item): link, cover, full title in the img alt.
Item pages: h2.itemDetail-title, .itemDetail-explanation1 -large (blurb), a
spec table (商品名 / 説明 / 発売日 / SKiT特典), og:image, and "-soldout" when sold out.
No tracklists. Codes like REC_937 are Rejet catalogue numbers (REC-937).
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from .base import Source, SourceError, audio_bonuses
from .rejet import ADULT_RE, CV_RE
from .rukoji import clean, parse_date, series_order

SITE = "https://skitdolce.jp"
CD_CATEGORY = "A001"
PAGE_SIZE = 200
DETAIL_LIMIT = 30           # search results opened for their release date / bonus
CD_TTL = 3600
ITEM_RE = re.compile(r"/(?:item|category/[A-Z0-9]+)/([A-Za-z0-9_-]+)\.html")
SERIES_RE = re.compile(r"/category/(B\d+)/?$")
CATALOG_NO_RE = re.compile(r"^([A-Z]{2,6})[_-](\d{2,6})$")
SET_RE = re.compile(r"全\d+巻|セット|まとめ買い")


def norm(s):
    return re.sub(r"[\s　・\-‐–—―=＝!！?？~〜～∼⁓〰]+", "", clean(s)).casefold()


def catalog_no(code):
    m = CATALOG_NO_RE.match(code or "")
    return f"{m.group(1)}-{m.group(2)}" if m else None


def text_lines(node):
    """Element text with <br> as newlines, blank runs squashed."""
    if not node:
        return ""
    for br in node.find_all("br"):
        br.replace_with("\n")
    lines = [clean(l) for l in node.get_text().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def voice_actors(title):
    return [{"name": n, "name_jp": n, "character": None}
            for n in dict.fromkeys(clean(m.group(1)) for m in CV_RE.finditer(title or ""))]


def base_record(code, title, cover=None):
    """What a list entry alone tells us."""
    url = f"{SITE}/item/{code}.html"
    return {"source": "skitdolce", "source_id": code, "source_url": url,
            "title": title, "title_jp": title, "catalog_no": catalog_no(code),
            "label": "Rejet" if code.startswith("REC") else None,
            "cd_type": "Drama CD" if "ドラマ" in title else None,
            "series_order": series_order(None, title),
            "tags": ["Otome"] + (["Adult"] if ADULT_RE.search(title) else []),
            "voice_actors": voice_actors(title), "tracks": [], "bonuses": [],
            "links": [{"label": "SKiT Dolce", "url": url, "note": None}],
            "cover_url": cover}


def parse_list(html_text):
    """A list page -> (total hits, [(code, title, cover_url)])."""
    soup = BeautifulSoup(html_text, "html.parser")
    total = soup.select_one(".js-count-num")
    out = []
    for li in soup.select("ul.p-items li.p-item"):
        a = li.select_one(".p-item-image a[href]")
        m = ITEM_RE.search(a["href"]) if a else None
        if not m:
            continue
        img = a.find("img")
        title = clean(img.get("alt") if img else "") or clean(li.select_one(".p-item-title").get_text())
        src = img.get("src") if img else None
        out.append((m.group(1), title, SITE + src if src and src.startswith("/") else src))
    n = total.get_text().strip() if total else ""
    return (int(n) if n.isdigit() else len(out)), out


def parse_series_nav(html_text):
    """{"B002": "DIABOLIK LOVERS", ...} from the 作品から選ぶ menu."""
    soup = BeautifulSoup(html_text, "html.parser")
    out = {}
    for a in soup.select(".p-navCategory-item a[href]"):
        m = SERIES_RE.search(a["href"])
        if m:
            out.setdefault(m.group(1), clean(a.get_text()))
    return out


def parse_item(html_text, code):
    soup = BeautifulSoup(html_text, "html.parser")
    h2 = soup.select_one("h2.itemDetail-title")
    if not h2:
        raise SourceError(f"SKiT Dolce has no item {code}.")
    og = soup.find("meta", property="og:image")
    rec = base_record(code, clean(h2.get_text()), og.get("content") if og else None)
    spec = {clean(tr.th.get_text()): tr.td for tr in soup.select(".itemDetail-spec tr") if tr.th and tr.td}

    if spec.get("発売日"):
        m = re.search(r"\d{4}年\d{1,2}月\d{1,2}日|\d{4}年\d{1,2}月", spec["発売日"].get_text())
        if m:
            rec["release_date"] = parse_date(m.group(0))

    blurb = soup.select_one(".itemDetail-explanation1.-large")
    for a in blurb.find_all("a", href=True) if blurb else []:
        if "公式" in a.get_text() and a["href"].startswith("http"):
            rec["links"].append({"label": "Official site", "url": a["href"], "note": None})
    for f in blurb.find_all("font") if blurb else []:       # red shipping notes, the 公式HP link text
        f.decompose()
    story = text_lines(blurb)
    for f in spec["説明"].find_all("font") if spec.get("説明") else []:
        f.decompose()
    note = text_lines(spec.get("説明"))
    rec["synopsis"] = "\n\n".join(t for t in (story, note) if t) or None
    if ADULT_RE.search(rec["synopsis"] or "") and "Adult" not in rec["tags"]:
        rec["tags"].append("Adult")
    if re.search(r"ダミーヘッド|バイノーラル", rec["synopsis"] or ""):
        rec["dummy_head"] = True

    if spec.get("SKiT特典"):
        td = spec["SKiT特典"]
        ended = "終了" in td.get_text()
        items = audio_bonuses([l.strip("・ ") for l in text_lines(td).splitlines()
                               if l.strip() and not re.match(r"^【.*】$|.*終了", l.strip())])
        if items:
            rec["bonuses"] = [{"store": "SKiT Dolce" + (" (ended)" if ended else ""), "items": items}]

    if soup.select_one(".itemDetail-button.-soldout, .itemDetail-message.-soldout"):
        rec["links"][0]["note"] = "sold out"
    return rec


class SkitDolceSource(Source):
    key = "skitdolce"
    name = "SKiT Dolce"
    homepage = SITE
    description = "Rejet's online shop — CDs, including sold-out and older releases (the 在庫あり filter is left off)."
    supports = ("series", "url", "search")
    delay = 0.3

    def __init__(self):
        super().__init__()
        self._series = None     # {"B002": name}
        self._cds = None        # (fetched_at, {code: title})

    def page(self, path, **params):
        r = self.get(SITE + path, params=params or None)
        r.encoding = "utf-8"
        return r.text

    def listing(self, path, **params):
        """Every item on a paged list -> [(code, title, cover)]."""
        out, n = [], 1
        while True:
            total, items = parse_list(self.page(path, SEARCH_MAX_ROW_LIST=PAGE_SIZE, next_page=n, **params))
            out += items
            if not items or len(out) >= total:
                return out
            n += 1
            self.sleep(self.delay)

    def series_names(self):
        if self._series is None:
            self._series = parse_series_nav(self.page("/"))
        return self._series

    def cd_codes(self):
        """{code: title} for the whole CD category (cached for an hour)."""
        if not self._cds or time.time() - self._cds[0] > CD_TTL:
            self._cds = (time.time(), {c: t for c, t, _ in self.listing(f"/category/{CD_CATEGORY}/")})
        return self._cds[1]

    def item(self, code):
        return parse_item(self.page(f"/item/{code}.html"), code)

    def details(self, items):
        """Item pages for [(code, title, cover)], 4 at a time; a page that fails keeps the list data."""
        def one(it):
            try:
                return self.item(it[0])
            except SourceError:
                return base_record(*it)
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(one, items))

    def _series_info(self, sid, name, count=None):
        return {"id": sid, "name": name, "name_jp": name, "count": count,
                "url": f"{SITE}/category/{sid}/", "source": self.key}

    # --- public API ---------------------------------------------------------
    def check(self):
        total, _ = parse_list(self.page(f"/category/{CD_CATEGORY}/", SEARCH_MAX_ROW_LIST=1))
        return f"Shop answered ({total} CDs, sold-out ones included)"

    def handles_url(self, url):
        return "skitdolce.jp" in (urlparse(url).netloc or "")

    def search(self, query, releases=True):
        q = norm(query)
        series = [self._series_info(sid, name) for sid, name in self.series_names().items()
                  if q and norm(name) and (q in norm(name) or norm(name) in q)]
        recs = []
        if releases:
            # no keyword_condition=ITEM.ZAIKO_TOTAL (在庫ありに絞り込み): sold-out CDs are wanted too
            _, items = parse_list(self.page(f"/category/{CD_CATEGORY}/", keyword=query.strip(),
                                            SEARCH_MAX_ROW_LIST=PAGE_SIZE))
            recs = self.details(items[:DETAIL_LIMIT]) + [base_record(*it) for it in items[DETAIL_LIMIT:]]
        return {"series": series, "releases": recs}

    def series_releases(self, series_id):
        name = self.series_names().get(series_id)
        if not name:
            raise SourceError(f"SKiT Dolce has no series {series_id}.")
        cds = self.cd_codes()
        items = [it for it in self.listing(f"/category/{series_id}/")
                 if it[0] in cds and not SET_RE.search(it[1])]      # CDs only; skip bundle listings
        records = self.details(items)
        for r in records:
            r["series"], r["series_id"] = name, series_id
        records.sort(key=lambda r: (r.get("release_date") or "", r.get("series_order") or 0, r["title"]))
        return self._series_info(series_id, name, len(records)), records

    def fetch_url(self, url):
        path = urlparse(url).path
        m = SERIES_RE.search(path)
        if m:
            info, recs = self.series_releases(m.group(1))
            return {"kind": "series", "series": info, "releases": recs}
        m = ITEM_RE.search(path)
        if not m:
            raise SourceError("Paste a skitdolce.jp item link (…/item/REC_937.html) or a series link (…/category/B002/).")
        return {"kind": "release", "series": None, "releases": [self.item(m.group(1))]}
