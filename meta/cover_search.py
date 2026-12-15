"""Find candidate cover images online for a CD that has none.

Shops and an image search, no API keys:
  amazon    Amazon JP product search
  bookoff   BOOKOFF Online (shopping.bookoff.co.jp)
  surugaya  Suruga-ya (suruga-ya.jp), CD category; keeps sold-out listings
  skitdolce SKITDOLCE (skitdolce.jp), Rejet's own shop
  yahoo     Yahoo! JAPAN image search (Google-backed): mostly other store pages
            (らしんばん, Stellaworth, NetOff, …) still listing the volume
Japanese titles work best. The user picks the right image; nothing is saved
until they do.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

from importers.base import USER_AGENT, short_error

YAHOO_URL = "https://search.yahoo.co.jp/image/search"
AMAZON_URL = "https://www.amazon.co.jp/s"
PER_PAGE = 20
SOURCES = {"amazon": "Amazon JP", "bookoff": "BOOKOFF", "surugaya": "Suruga-ya",
           "skitdolce": "SKITDOLCE", "yahoo": "Yahoo! JAPAN Images"}
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "ja-JP,ja;q=0.9,en;q=0.8",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


class CoverSearchError(Exception):
    pass


def _get(url, params, name):
    for attempt in (1, 2):      # shops sometimes drop a connection; one retry
        try:
            r = requests.get(url, params=params, timeout=20, headers=HEADERS)
            r.raise_for_status()
            return r.text
        except requests.ConnectionError as e:
            if attempt == 2:
                raise CoverSearchError(f"Couldn't reach {name}: {e}") from e
        except requests.RequestException as e:
            raise CoverSearchError(f"Couldn't reach {name}: {e}") from e


# ------------------------------------------------------------ Yahoo! JAPAN
def _items(obj):
    """Every image result dict (they carry an "original" image) in Yahoo's page data."""
    if isinstance(obj, dict):
        if isinstance(obj.get("original"), dict) and obj["original"].get("url"):
            yield obj
        for v in obj.values():
            yield from _items(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _items(v)


def parse_yahoo(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise CoverSearchError("Yahoo! JAPAN image search changed its page layout.")
    out = []
    for it in _items(json.loads(m.group(1))):
        image = it["original"]["url"]
        if not re.match(r"^https?://", image):
            continue
        out.append({
            "image": image,
            "thumb": (it.get("thumbnail") or {}).get("url") or image,
            "title": it.get("title") or "",
            "site": it.get("refererName") or it.get("refererDomain") or it.get("domain") or "",
            "page": it.get("refererUrl") or "",
            "width": it["original"].get("width"),
            "height": it["original"].get("height"),
        })
    return out


def search_yahoo(query, page=1):
    params = {"p": query}
    if page > 1:
        params["b"] = (page - 1) * PER_PAGE + 1
    return parse_yahoo(_get(YAHOO_URL, params, "Yahoo! JAPAN image search"))


# ------------------------------------------------------------ Amazon JP
AMAZON_SIZE = re.compile(r"\._[^/]*_(?=\.\w+$)")     # "61g7….__AC_UL320_.jpg" → "61g7….jpg"


def amazon_full(url):
    """Amazon serves the original upload when the size suffix is removed."""
    return AMAZON_SIZE.sub("", url)


def parse_amazon(html):
    if "captcha" in html.lower() and "s-search-result" not in html:
        raise CoverSearchError("Amazon JP asked for a CAPTCHA — try again in a few minutes, or use Yahoo! JAPAN.")
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for it in soup.select('div[data-component-type="s-search-result"]'):
        asin, img = it.get("data-asin"), it.select_one("img.s-image")
        if not asin or not img or not img.get("src"):
            continue
        h2 = it.select_one("h2")
        out.append({
            "image": amazon_full(img["src"]),
            "thumb": img["src"],
            "title": (h2.get_text(" ", strip=True) if h2 else "") or img.get("alt") or "",
            "site": "Amazon JP",
            "page": f"https://www.amazon.co.jp/dp/{asin}",
            "width": None,
            "height": None,
        })
    return out


def search_amazon(query, page=1):
    params = {"k": query}
    if page > 1:
        params["page"] = page
    return parse_amazon(_get(AMAZON_URL, params, "Amazon JP"))


# ------------------------------------------------------------ BOOKOFF Online
BOOKOFF = "https://shopping.bookoff.co.jp"


def parse_bookoff(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for it in soup.select("#items_field .productItem"):
        a, img = it.select_one("a.productItem__image"), it.select_one("a.productItem__image img")
        if not a or not img or "/goodsimages/" not in (img.get("src") or ""):
            continue
        title = it.select_one(".productItem__title")
        out.append({
            "image": img["src"],                                   # LL is the largest size
            "thumb": re.sub(r"/LL/(\d+/\d+)LL\.", r"/M/\1M.", img["src"]),
            "title": title.get_text(" ", strip=True) if title else img.get("alt") or "",
            "site": "BOOKOFF",
            "page": urljoin(BOOKOFF, a["href"]),
            "width": None,
            "height": None,
        })
    return out


def search_bookoff(query, page=1):
    # the keyword is part of the path, so a "/" in a title would split it
    path = "/search/keyword/" + quote(query.replace("/", " "), safe="")
    return parse_bookoff(_get(BOOKOFF + path, {"p": page} if page > 1 else {}, "BOOKOFF Online"))


# ------------------------------------------------------------ Suruga-ya
SURUGAYA = "https://www.suruga-ya.jp"


def parse_surugaya(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for it in soup.select("div.item"):
        img = it.select_one(".photo_box img")
        link = it.select_one(".title a") or it.select_one(".photo_box a")
        m = re.search(r"shinaban=(\w+)", (img.get("src") or "") if img else "")
        if not m or not link:
            continue
        name = it.select_one(".product-name")
        photo = f"{SURUGAYA}/database/photo.php?shinaban={m.group(1)}&size="
        out.append({
            "image": photo + "l",
            "thumb": photo + "m",
            "title": name.get_text(" ", strip=True) if name else "",
            "site": "駿河屋",
            "page": urljoin(SURUGAYA, link["href"]).split("?")[0],
            "width": None,
            "height": None,
        })
    return out


def search_surugaya(query, page=1):
    params = {"category": 4, "search_word": query, "searchbox": 1}     # 4 = CDs / music
    if page > 1:
        params["page"] = page
    return parse_surugaya(_get(SURUGAYA + "/search", params, "Suruga-ya"))


# ------------------------------------------------------------ SKITDOLCE (Rejet's own shop)
SKITDOLCE = "https://skitdolce.jp"


def skitdolce_words(query):
    """SKITDOLCE matches each word literally and writes ！ where titles often have !,
    so drop brackets and punctuation and let the words do the matching."""
    return " ".join(re.sub(r"[「」『』【】()（）\[\]!！?？・:：/]", " ", query).split())


def parse_skitdolce(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for it in soup.select("li.p-item"):
        a, img = it.select_one(".p-item-image a"), it.select_one(".p-item-image img")
        if not a or not img or "/itemimage/" not in (img.get("src") or ""):
            continue
        src = urljoin(SKITDOLCE, img["src"])
        out.append({
            "image": src,
            "thumb": src,
            "title": img.get("alt") or "",
            "site": "SKITDOLCE",
            "page": urljoin(SKITDOLCE, a["href"]),
            "width": None,
            "height": None,
        })
    return out


def search_skitdolce(query, page=1):
    # no keyword_condition: the site's default hides sold-out items, i.e. most old CDs
    params = {"keyword": skitdolce_words(query), "SEARCH_MAX_ROW_LIST": 50}
    if page > 1:
        params.update({"request": "page", "next_page": page})
    return parse_skitdolce(_get(SKITDOLCE + "/item_list.html", params, "SKITDOLCE"))


# ------------------------------------------------------------ all of them
SEARCHERS = {"amazon": search_amazon, "bookoff": search_bookoff, "surugaya": search_surugaya,
             "skitdolce": search_skitdolce, "yahoo": search_yahoo}
_pool = ThreadPoolExecutor(max_workers=8)


def _key(url):
    """Same picture at another size or host counts once (Amazon image ids)."""
    m = re.search(r"/images/I/([\w%+-]+?)(?:\.|%2B|$)", url)
    return "amz:" + m.group(1) if m else url


def search(query, page=1, source="all"):
    """Return (results, errors). With "all", the shops' own listings come first
    and a source that fails is reported in errors instead of failing the search."""
    query = (query or "").strip()
    if not query:
        raise CoverSearchError("Type something to search for.")
    keys = list(SEARCHERS) if source == "all" else [source]
    if any(k not in SEARCHERS for k in keys):
        raise CoverSearchError(f"Unknown cover source: {source}")
    futures = {k: _pool.submit(SEARCHERS[k], query, page) for k in keys}
    results, errors, seen = [], [], set()
    for k, fut in futures.items():
        try:
            found = fut.result(timeout=30)
        except Exception as e:
            errors.append(str(e) if isinstance(e, CoverSearchError) else short_error(e, SOURCES[k]))
            continue
        for r in found:
            key = _key(r["image"])
            if key not in seen:
                seen.add(key)
                results.append(r)
    if errors and not results:
        raise CoverSearchError(" ".join(errors))
    return results, errors
