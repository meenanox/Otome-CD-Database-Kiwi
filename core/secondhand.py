"""Second-hand scanner: search resale marketplaces for one item, only when asked.

Nothing here touches the price watcher: results are a snapshot kept in their own cache table, never
written to price_log / wish_offers / shop_log, so first-party price metrics stay clean.

Surugaya, Book-Off, Yahoo Auctions and Rakuten are read from their search pages. Mercari renders its
results in the browser, so it is read through a real browser (core.mercari) only when asked, and always
gets a prefilled search link as well.
"""
import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import requests

from core import db, mercari

SCHEMA = """
CREATE TABLE IF NOT EXISTS secondhand_cache(
    query TEXT NOT NULL, store TEXT NOT NULL, fetched_at TEXT NOT NULL, results TEXT NOT NULL, error TEXT,
    PRIMARY KEY(query, store));
"""
CACHE_HOURS = 3             # pressing the button again within this window re-uses the last reading
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36")

STORES = {
    "surugaya": "Surugaya",
    "bookoff": "Book-Off",
    "yahoo": "Yahoo Auctions",
    "rakuten": "Rakuten",
}
BROWSER_STORES = {"mercari": "Mercari"}         # read through a real browser, one rate-limited load, only when asked
LINK_ONLY = {"mercari": "Mercari", "fromjapan": "FromJapan (Mercari)"}      # also shown as a search link


class SearchError(Exception):
    pass


def _con():
    con = db.db()
    con.executescript(SCHEMA)
    return con


def _int(text):
    m = re.search(r"\d[\d,]*", str(text or ""))
    return int(m.group(0).replace(",", "")) if m else None


def _text(fragment):
    from html import unescape
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", " ", fragment or ""))).strip()


def norm(text):
    return unicodedata.normalize("NFKC", str(text or "")).lower()


# --- query + matching ---------------------------------------------------------------------------
VA_BRACKET = re.compile(r"[(\[]\s*cv\s*[.:]?\s*([^)\]]*)[)\]]", re.I)
VA_TAIL = re.compile(r"\bcv\s*[.:]?\s*(\S+.*)$", re.I)
VOLUME = re.compile(r"(?:vol(?:ume)?\.?\s*|case\.?\s*|ケース\s*|第\s*|#)(\d{1,3})|(\d{1,3})\s*巻", re.I)
SET_WORDS = re.compile(r"セット|まとめ|大量|\d+\s*(?:枚|点|冊|本)|全\s*\d+\s*巻|全巻|bundle", re.I)
GOODS_WORDS = re.compile(r"カード|チェキ|ポラ|ブロマイド|缶バッジ|ポスター|タペストリー|小説|ぬいぐるみ|ラバスト|アクスタ|"
                         r"ステッカー|クリアファイル|ストラップ|フィギュア|プレート|チャーム|クッション|バンド|キーホルダー|"
                         r"アクリル|タオル|マグ|コースター|ミラー|Tシャツ|バッグ|ブランケット", re.I)
IGNORED_LATIN = {"cd", "dvd", "vol", "volume", "cv", "japan", "rejet", "obi", "limited", "edition", "drama", "re"}


def split_query(text):
    """(search words, voice actors) from a title: the 'cv.' tail is dropped from the search and only scores matches."""
    q = unicodedata.normalize("NFKC", str(text or ""))
    names = [m.group(1) for m in VA_BRACKET.finditer(q)]
    q = VA_BRACKET.sub(" ", q)                  # "(CV:name)" sits mid-title on some shops
    m = VA_TAIL.search(q)
    if m:
        names.append(m.group(1))
        q = VA_TAIL.sub("", q)
    vas = [v.strip() for n in names for v in re.split(r"[,、/&＆]", n) if v.strip()]
    q = re.sub(r"[【】\[\]「」『』()（）]", " ", q)
    return re.sub(r"\s+", " ", q).strip(), vas


def build_query(title):
    return split_query(title)[0]


def volume_of(text):
    m = VOLUME.search(norm(text))
    return int(m.group(1) or m.group(2)) if m else None


def query_variants(query, voice_actors=()):
    """(label, search text) alternatives for the link-only stores: the exact title, plus wider and narrower wordings."""
    out = [("Exact title", query)]
    if voice_actors:
        out.append(("With voice actor", f"{query} {voice_actors[0]}"))
    bare = re.sub(r"\s+", " ", VOLUME.sub(" ", query)).strip()
    if bare and bare != query:
        out.append(("Without volume", bare))
    words = query.split()
    if len(words) > 3:
        out.append(("Title only", " ".join(words[:2])))
    return out


def _words(text):
    return [w for w in re.split(r"[\s/／・,、:：\-]+", norm(text)) if w]


def score(query, title, voice_actors=()):
    """(0..1 match score, flags) of a listing title against what was searched for."""
    q, t = norm(query), norm(title)
    tokens = [w for w in _words(VOLUME.sub(" ", q)) if w not in IGNORED_LATIN]
    if not tokens:
        return 0.0, []
    hit = sum(1 for w in tokens if w in t.replace(" ", "") or w in t)
    s = hit / len(tokens)
    flags = []
    qv, tv = volume_of(q), volume_of(t)
    if qv and tv and qv != tv:
        flags.append("other volume")
        s *= 0.2
    elif qv and not tv:
        s *= 0.8
        if "cd" in q and "cd" not in t and "ドラマ" not in t:
            flags.append("may not be the CD")
            s *= 0.6
    elif qv and tv:
        s = min(1.0, s + 0.1)
    extra = [w for w in re.findall(r"[a-z]{5,}", t) if w not in q and w not in IGNORED_LATIN]
    if extra:
        flags.append("different series?")
        s *= 0.5
    side = re.search(r"fan\s*disc|ファンディスク|特典|キャストコメント|サントラ|ドラマ?cd(?:集|box)|ボックス", t)
    if side and not re.search(side.group(0), q):
        flags.append("fan disc / bonus")
        s *= 0.5
    if SET_WORDS.search(t):
        flags.append("set / lot")
        s *= 0.7
    if GOODS_WORDS.search(t) and not re.search(r"cd|ドラマ", t):
        flags.append("goods, not a CD")
        s *= 0.3
    for va in voice_actors:
        if va and norm(va) in t:
            s = min(1.0, s + 0.05)
    return round(min(s, 1.0), 2), flags


# --- parsers (pure: html / json in, listing dicts out) ------------------------------------------
def listing(store, title, url, price, image="", list_price=None, condition="", in_stock=1, shipping=None,
            kind="fixed", bids=0, ends="", seller=""):
    return {"store": store, "title": _text(title), "url": url, "image": image or "", "price": price,
            "list_price": list_price, "condition": condition, "in_stock": 1 if in_stock else 0,
            "shipping": shipping, "kind": kind, "bids": bids, "ends": ends, "seller": seller,
            "total": (price + shipping) if price is not None and shipping else price}


def parse_surugaya(html):
    out = []
    pieces = re.split(r'(?=<a href="[^"]*/product/(?:detail|other)/[^"]*">\s*<h3 class="product-name")', html)
    for piece in pieces:
        m = re.match(r'<a href="([^"]+)">\s*<h3 class="product-name">(.*?)</h3>', piece, re.S)
        if not m:
            continue
        piece = piece[:3000]
        price = re.search(r'text-red"><strong>\s*[￥¥]\s*([\d,]+)', piece)
        was = re.search(r"定価：[￥¥]\s*([\d,]+)", piece)
        cond = re.search(r"(中古|新品)\s*：", piece)
        out.append(listing("surugaya", m.group(2), m.group(1), _int(price.group(1)) if price else None,
                           image=_surugaya_image(m.group(1)), list_price=_int(was.group(1)) if was else None,
                           condition=cond.group(1) if cond else ("" if price else "品切れ"),
                           in_stock=bool(price)))
    return out


def _surugaya_image(url):
    m = re.search(r"/product/(?:detail|other)/(\d+)", url)
    return f"https://www.suruga-ya.jp/database/photo.php?shinaban={m.group(1)}&size=m" if m else ""


def parse_bookoff(html):
    out = []
    for part in html.split('<div class="productItem__inner">')[1:]:
        href = re.search(r'href="(/(?:used|new)/\d+)"', part)
        title = re.search(r'<p class="productItem__title">(.*?)</p>', part, re.S)
        price = re.search(r'productItem__price">\s*&yen;\s*([\d,]+)', part)
        if not (href and title and price):
            continue
        off = re.search(r"定価より\s*([\d,]+)円", part)
        img = re.search(r'<img src="([^"]+)"', part)
        tag = re.search(r'<li class="tag[^"]*">([^<]+)</li>', part)
        p = _int(price.group(1))
        out.append(listing("bookoff", title.group(1), "https://shopping.bookoff.co.jp" + href.group(1), p,
                           image=img.group(1) if img else "", list_price=p + _int(off.group(1)) if off else None,
                           condition=_text(tag.group(1)) if tag else "", in_stock="productItem__stock--none" not in part))
    return out


YAHOO_CONDITION = {"NEW": "新品", "USED10": "未使用に近い", "USED20": "目立った傷や汚れなし",
                   "USED40": "やや傷や汚れあり", "USED60": "傷や汚れあり"}


def parse_yahoo(html):
    m = re.search(r'__NEXT_DATA__[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise SearchError("Yahoo Auctions page had no listing data")
    found = []

    def walk(o):
        if isinstance(o, dict):
            if "auctionId" in o and "title" in o:
                found.append(o)
                return
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(json.loads(m.group(1)))
    out, seen = [], set()
    for o in found:
        if o["auctionId"] in seen:
            continue
        seen.add(o["auctionId"])
        fixed = bool(o.get("isFixedPrice"))
        ship = 0 if o.get("isFreeShipping") else (o.get("currentPriceShippingFee") if o.get("hasShippingFee") else None)
        out.append(listing("yahoo", o["title"], "https://auctions.yahoo.co.jp/jp/auction/" + o["auctionId"],
                           o.get("price"), image=o.get("imageUrl") or "",
                           condition=YAHOO_CONDITION.get(o.get("itemCondition"), ""), shipping=ship or None,
                           kind="fixed" if fixed else "auction", bids=o.get("bidCount") or 0,
                           ends=o.get("endTime") or "", seller=(o.get("seller") or {}).get("displayName") or ""))
    return out


def parse_rakuten(html):
    m = re.search(r'application/ld\+json[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise SearchError("Rakuten page had no listing data")
    out = []
    for el in (json.loads(m.group(1)).get("itemListElement") or []):
        it = el.get("item") or {}
        price = (it.get("offers") or {}).get("price")
        if not it.get("url") or price is None:
            continue
        name = it.get("name") or ""
        img = it.get("image") or [""]
        out.append(listing("rakuten", name, it["url"], int(price), image=img[0] if isinstance(img, list) else img,
                           condition="中古" if "【中古】" in name or "中古" in name[:8] else "新品"))
    return out


def parse_mercari(html):
    return mercari.parse_cells(html, listing, _text, _int)


def render_mercari(url):
    return mercari.render_html(url, SearchError)


PARSERS = {"surugaya": parse_surugaya, "bookoff": parse_bookoff, "yahoo": parse_yahoo, "rakuten": parse_rakuten,
           "mercari": parse_mercari}


def search_url(store, query):
    q = quote(query)
    return {
        "surugaya": f"https://www.suruga-ya.jp/search?category=&search_word={q}",
        "bookoff": f"https://shopping.bookoff.co.jp/search/keyword/{q}",
        "yahoo": f"https://auctions.yahoo.co.jp/search/search?p={q}&va={q}&n=50",
        "rakuten": f"https://search.rakuten.co.jp/search/mall/{q}/",
        "mercari": f"https://jp.mercari.com/search?keyword={q}",
        "fromjapan": f"https://www.fromjapan.co.jp/japan/en/mercari/search/{q}",
    }[store]


def fetch_html(url):
    for attempt in (1, 2):                      # a 503 is usually the shop being busy: one more try
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "ja"}, timeout=25)
        except requests.RequestException:
            raise SearchError("unreachable")    # one word: the chips are a row of shops, not a log
        if r.status_code != 503 or attempt == 2:
            break
        time.sleep(2)
    if r.status_code >= 400:
        raise SearchError("unreachable")
    return r.text


def _read(store, query, fetch, render):
    try:
        return PARSERS[store]((render if store in BROWSER_STORES else fetch)(search_url(store, query))), None
    except SearchError as e:
        return [], str(e)
    except (ValueError, KeyError, TypeError) as e:
        return [], f"Couldn't read the results ({e.__class__.__name__})"


def _fresh(fetched_at, hours=CACHE_HOURS):
    from datetime import datetime, timedelta, timezone
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(fetched_at) < timedelta(hours=hours)
    except (TypeError, ValueError):
        return False


def search(query, voice_actors=(), force=False, fetch=fetch_html, with_mercari=False, render=render_mercari):
    """Look the query up on every store (re-using a reading under CACHE_HOURS old unless force).
    Mercari needs a real browser and is rate limited, so it is only read when with_mercari is set."""
    query, typed_vas = split_query(query)
    voice_actors = [*voice_actors, *typed_vas]
    if len(query) < 2:
        raise ValueError("Type something to search for")
    con = _con()
    active = {**STORES, **BROWSER_STORES} if with_mercari else STORES
    cached, todo = {}, []
    for store in active:
        row = None if force else con.execute(
            "SELECT * FROM secondhand_cache WHERE query=? AND store=?", (query, store)).fetchone()
        if row and _fresh(row["fetched_at"]) and not row["error"]:
            cached[store] = (json.loads(row["results"]), None, row["fetched_at"])
        else:
            todo.append(store)
    if todo:                                    # one request per store, side by side
        with ThreadPoolExecutor(len(todo)) as pool:
            reads = dict(zip(todo, pool.map(lambda st: _read(st, query, fetch, render), todo)))
        at = db.now()
        with db._lock:
            for store, (items, error) in reads.items():
                con.execute("INSERT OR REPLACE INTO secondhand_cache VALUES(?,?,?,?,?)",
                            (query, store, at, json.dumps(items, ensure_ascii=False), error))
            con.commit()
        cached.update({st: (items, error, at) for st, (items, error) in reads.items()})
    stores, results = [], []
    for store, label in active.items():
        items, error, at = cached[store]
        stores.append({"store": store, "name": label, "count": len(items), "error": error, "fetched_at": at,
                       "cached": store not in todo, "url": search_url(store, query)})
        results.extend(items)
    for r in results:
        r["score"], r["flags"] = score(query, r["title"], voice_actors)
    # best matches first; among equals the cheapest all-in price, with sold-out ones last
    results.sort(key=lambda r: (-r["in_stock"], -int(r["score"] * 5), r["total"] if r["total"] is not None else 10**9))
    good = [r for r in results if r["in_stock"] and r["score"] >= 0.6 and not r["flags"] and r["total"] is not None]
    variants = query_variants(query, voice_actors)
    links = [{"store": k, "name": v, "url": search_url(k, query),
              "variants": [{"label": lb, "url": search_url(k, q)} for lb, q in variants]} for k, v in LINK_ONLY.items()]
    return {"query": query, "voice_actors": voice_actors, "stores": stores, "links": links, "results": results,
            "best": min(good, key=lambda r: r["total"], default=None)}
