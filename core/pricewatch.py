"""Wishlist price watcher behind the Wishlist tab.

A CD on the wishlist gets one link per store (DLsite, STELLA PLAYER, SKiT Dolce
or one of the shop parsers in importers/shops). Refreshing reads each link's
current price, sale percentage, sale end and stock, keeps the latest reading in
``wish_offers`` and appends to ``price_log`` whenever a price changes, so the
tab can show the cheapest store, "on sale", "lowest I've seen" and the last
sale. Prices and sales live only here; the library never shows them.

The page/JSON parsing is split into small pure functions (``dlsite_offer``,
``stella_offer``, ``skit_offer``, ``shop_offer``) so tests run on saved data.
"""
import re
from datetime import date, datetime, timedelta

from core import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS wishlist (
    cd_id     INTEGER PRIMARY KEY REFERENCES cds(id) ON DELETE CASCADE,
    max_price INTEGER NOT NULL DEFAULT 0,        -- yen you'd pay; 0 = no target
    added_at  TEXT,
    checked_at TEXT
);
CREATE TABLE IF NOT EXISTS wish_links (
    cd_id INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    store TEXT NOT NULL,
    url   TEXT NOT NULL,
    PRIMARY KEY (cd_id, store)
);
CREATE TABLE IF NOT EXISTS wish_offers (          -- the latest reading per linked store
    cd_id      INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    store      TEXT NOT NULL,
    price      INTEGER,
    list_price INTEGER,
    pct        INTEGER DEFAULT 0,
    ends       TEXT,                              -- YYYY-MM-DD, sale end
    in_stock   INTEGER,                           -- 1 / 0 / NULL = unknown
    error      TEXT,
    checked_at TEXT,
    PRIMARY KEY (cd_id, store)
);
CREATE TABLE IF NOT EXISTS price_log (            -- one row per price change seen
    id         INTEGER PRIMARY KEY,
    cd_id      INTEGER NOT NULL REFERENCES cds(id) ON DELETE CASCADE,
    store      TEXT NOT NULL,
    price      INTEGER NOT NULL,
    list_price INTEGER,
    pct        INTEGER DEFAULT 0,
    seen_at    TEXT
);
CREATE INDEX IF NOT EXISTS ix_price_log ON price_log(cd_id, store, id);
"""

STALE_HOURS = 12            # the tab refreshes items checked longer ago than this
SKIT_STORE = "skitdolce"
STELLA_STORE = "stellaplayer"
DLSITE_STORES = ("dlsite-girls", "dlsite-garumani")
SHOP_STORES = ("booth", "melonbooks", "animate", "gamers", "stellaworth", "digiket", "gyutto", "fanza")
STORES = (*DLSITE_STORES, STELLA_STORE, SKIT_STORE, *SHOP_STORES)


class WatchError(Exception):
    """A price couldn't be read; the message is shown next to that store."""


def _con():
    con = db.db()
    con.executescript(SCHEMA)
    return con


def _now():
    return db.now()


def _num(value):
    digits = re.sub(r"\D", "", str(value if value is not None else ""))
    return int(digits) if digits else 0


def pct_off(price, list_price):
    return round((1 - price / list_price) * 100) if list_price and list_price > price else 0


def offer(price, list_price=None, ends="", stock=None):
    """The shape every fetcher returns."""
    price = _num(price)
    if not price:
        raise WatchError("No price found on the page")
    list_price = _num(list_price) or price
    list_price = max(list_price, price)
    return {"price": price, "list_price": list_price, "pct": pct_off(price, list_price),
            "ends": ends if list_price > price else "", "in_stock": None if stock is None else int(bool(stock))}


# ---------------------------------------------------------------- parsers

def dlsite_end(text, today=None):
    """DLsite gives '10/31 23:59' with no year: this year, or next if that date is long gone."""
    m = re.search(r"(?:(\d{4})[/-])?(\d{1,2})[/-](\d{1,2})", str(text or ""))
    if not m:
        return ""
    today = today or date.today()
    year = int(m.group(1) or today.year)
    try:
        end = date(year, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return ""
    if not m.group(1) and end < today - timedelta(days=60):
        end = end.replace(year=year + 1)
    return end.isoformat()


def dlsite_offer(info, today=None):
    """One work's entry of DLsite's /product/info/ajax answer."""
    if not info:
        raise WatchError("DLsite doesn't list that work (wrong code, or it was delisted)")
    if not info.get("price"):
        raise WatchError("DLsite sent no price data")
    list_price = info.get("official_price") or info["price"]
    ends = dlsite_end(info.get("discount_end_date"), today) if info.get("discount_rate") else ""
    return offer(info["price"], list_price, ends, not info.get("is_sold_out"))


def stella_offer(product):
    """A STELLA PLAYER GraphQL product (see importers/stellaplayer.PRODUCT_FIELDS)."""
    cp = (product or {}).get("current_price") or {}
    list_price = cp.get("original_price") or cp.get("regular_price") or cp.get("base_price") or cp.get("list_price")
    camp = next((c.get("ends_at") or c.get("end_at") or c.get("finished_at") or c.get("end_date")
                 for c in product.get("publishedCampaigns") or [] if isinstance(c, dict)), None)
    o = offer(cp.get("price"), list_price, str(camp)[:10] if camp else "",
              product.get("is_sellable") is not False and product.get("sale_status") != "SOLD_OUT")
    return o


SOLD_OUT = re.compile(r"SOLD\s*OUT|品切|在庫切れ|在庫なし|販売終了|受付終了", re.I)


def skit_offer(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    amt = soup.select_one(".itemDetail-price-amount")
    price = _num(amt.get_text() if amt else (re.search(r"販売価格[^\d]{0,40}([\d,]+)\s*円", html) or [None, ""])[1])
    was = next((n for n in (_num(e.get_text()) for e in soup.select(
        ".itemDetail-prices del, .itemDetail-prices s, .itemDetail-prices [class*=before], .itemDetail-prices [class*=regular]"))
        if n > price), 0)
    cart = soup.select_one(".itemDetail-cart")
    return offer(price, was, "", not SOLD_OUT.search(cart.get_text() if cart else ""))


_AMOUNT = r"\d[\d,]*"


def shop_price(text):
    """The yen amount in a shop's price text. Some shops put two amounts in one string
    (Stellaworth: '税抜￥2,200（税込￥2,420）'), so take the tax-included one when it is
    marked, else the first amount ('1,100円' -> 1100). Stripping every non-digit would
    glue them together into 22002420."""
    text = str(text if text is not None else "")
    m = (re.search(rf"税込[^\d税]{{0,4}}({_AMOUNT})", text)           # 税込￥2,420 / 税込: 2,420円
         or re.search(rf"({_AMOUNT})\s*円?\s*[（(]\s*税込", text)    # 2,420円（税込）
         or re.search(_AMOUNT, text))
    if not m:
        return 0
    return _num(m.group(m.lastindex or 0))


def shop_offer(meta):
    """A shop parser's metadata dict (importers/shops): price is text like '1,100円'."""
    return offer(shop_price(meta.get("price")))


# ---------------------------------------------------------------- store links

def store_for_url(url):
    """(store key, normalised url) for a link the watcher can read, else None."""
    from importers import SOURCES
    from importers.dlsite import product_id
    url = (url or "").strip()
    if not re.match(r"https?://", url, re.I):
        return None
    for key in (*DLSITE_STORES, STELLA_STORE, SKIT_STORE, *SHOP_STORES):
        src = SOURCES.get(key)
        if not src or not src.handles_url(url):
            continue
        if key in DLSITE_STORES and not product_id(url):
            continue
        return key, url
    return None


def skit_info(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    h2, og = soup.select_one("h2.itemDetail-title"), soup.select_one('meta[property="og:image"]')
    return {"title": h2.get_text(" ", strip=True) if h2 else "", "cover_url": og.get("content") if og else "", "maker": ""}


def fetch_page(store, url):
    """(offer, info) for one store link (network); info = {title, cover_url, maker} for items with no library CD."""
    from importers import SOURCES, SourceError
    from importers.dlsite import product_id
    from importers.shops.base import SourceError as ShopError
    from importers.stellaplayer import PRODUCT_URL_RE, parse_product
    from urllib.parse import urlparse
    src = SOURCES.get(store)
    if not src:
        raise WatchError("Unknown store")
    try:
        if store in DLSITE_STORES:
            pid = product_id(url)
            info = src.product_info([pid]).get(pid)
            cover = (info or {}).get("work_image") or ""
            return dlsite_offer(info), {"title": (info or {}).get("work_name") or pid, "maker": "",
                                        "cover_url": ("https:" + cover) if cover.startswith("//") else cover}
        if store == STELLA_STORE:
            m = PRODUCT_URL_RE.search(urlparse(url).path)
            raw = src.products_by_id([m.group(1)]) if m else []
            if not raw:
                raise WatchError("Product not found on stellaplayer.jp")
            rec = parse_product(raw[0])
            return stella_offer(raw[0]), {"title": rec.get("title") or "", "cover_url": rec.get("cover_url") or "",
                                          "maker": rec.get("label") or ""}
        if store == SKIT_STORE:
            html = src.get(url).text
            return skit_offer(html), skit_info(html)
        meta = src.parser.fetch_by_url(url)
        return shop_offer(meta), {"title": meta.get("title") or meta.get("title_en") or "",
                                  "cover_url": meta.get("cover_url") or "", "maker": meta.get("maker") or ""}
    except (SourceError, ShopError) as e:
        raise WatchError(str(e)) from e


def fetch_offer(store, url):
    """Read the current price for one store link (network)."""
    return fetch_page(store, url)[0]


def auto_links(cd):
    """Store links a CD already carries: its source page and the links on its page."""
    out = {}
    for url in [cd.get("source_url"), *[l.get("url") for l in cd.get("links") or []]]:
        hit = store_for_url(url)
        if hit and hit[0] not in out:
            out[hit[0]] = hit[1]
    return out


# ---------------------------------------------------------------- writing

def _need(con, cd_id):
    if not con.execute("SELECT 1 FROM wishlist WHERE cd_id = ?", (cd_id,)).fetchone():
        raise ValueError("That CD isn't on the wishlist")


def add(cd_id, max_price=0):
    """Put a CD on the wishlist and link the stores it already points at. Re-adding keeps the target."""
    with db._lock:
        con = _con()
        cd = db.get_cd(cd_id)
        if not cd:
            raise ValueError("No such CD")
        con.execute("INSERT OR IGNORE INTO wishlist(cd_id, max_price, added_at) VALUES (?, ?, ?)",
                    (cd_id, max(0, _num(max_price)), _now()))
        for store, url in auto_links(cd).items():
            con.execute("INSERT OR IGNORE INTO wish_links(cd_id, store, url) VALUES (?, ?, ?)", (cd_id, store, url))
        con.commit()
    return item(cd_id)


def remove(cd_id):
    with db._lock:
        con = _con()
        for table in ("wish_offers", "wish_links", "wishlist"):
            con.execute(f"DELETE FROM {table} WHERE cd_id = ?", (cd_id,))
        con.commit()


def set_max(cd_id, max_price):
    with db._lock:
        con = _con()
        _need(con, cd_id)
        con.execute("UPDATE wishlist SET max_price = ? WHERE cd_id = ?", (max(0, _num(max_price)), cd_id))
        con.commit()
    return item(cd_id)


def add_link(cd_id, url):
    hit = store_for_url(url)
    if not hit:
        raise ValueError("That link isn't from a store the watcher can read (DLsite, STELLA PLAYER, SKiT Dolce, "
                         "BOOTH, Melonbooks, animate, Gamers, Stellaworth, DiGiket, Gyutto, FANZA).")
    store, norm = hit
    with db._lock:
        con = _con()
        _need(con, cd_id)
        con.execute("INSERT OR REPLACE INTO wish_links(cd_id, store, url) VALUES (?, ?, ?)", (cd_id, store, norm))
        con.execute("DELETE FROM wish_offers WHERE cd_id = ? AND store = ?", (cd_id, store))
        con.commit()
    return item(cd_id)


def remove_link(cd_id, store):
    with db._lock:
        con = _con()
        for table in ("wish_links", "wish_offers"):
            con.execute(f"DELETE FROM {table} WHERE cd_id = ? AND store = ?", (cd_id, store))
        con.commit()
    return item(cd_id)


def record(cd_id, store, result=None, error=None):
    """Store one store reading; a changed price also goes into the price log."""
    ts = _now()
    with db._lock:
        con = _con()
        if error or not result:
            con.execute("""INSERT INTO wish_offers(cd_id, store, error, checked_at) VALUES (?, ?, ?, ?)
                           ON CONFLICT(cd_id, store) DO UPDATE SET error = excluded.error, checked_at = excluded.checked_at""",
                        (cd_id, store, error or "No price", ts))
        else:
            con.execute("""INSERT OR REPLACE INTO wish_offers
                           (cd_id, store, price, list_price, pct, ends, in_stock, error, checked_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)""",
                        (cd_id, store, result["price"], result["list_price"], result["pct"],
                         result["ends"] or None, result["in_stock"], ts))
            last = con.execute("SELECT price FROM price_log WHERE cd_id = ? AND store = ? ORDER BY id DESC LIMIT 1",
                               (cd_id, store)).fetchone()
            if not last or last[0] != result["price"]:
                con.execute("INSERT INTO price_log(cd_id, store, price, list_price, pct, seen_at) VALUES (?,?,?,?,?,?)",
                            (cd_id, store, result["price"], result["list_price"], result["pct"], ts))
        con.commit()


def refresh(cd_id, fetch=fetch_offer):
    """Re-read every linked store of one CD; returns its updated row. `fetch` is swapped out in tests."""
    with db._lock:
        con = _con()
        _need(con, cd_id)
        cd = db.get_cd(cd_id)
        for store, url in auto_links(cd).items():       # picks up links added to the CD since
            con.execute("INSERT OR IGNORE INTO wish_links(cd_id, store, url) VALUES (?, ?, ?)", (cd_id, store, url))
        con.commit()
        links = [tuple(r) for r in con.execute("SELECT store, url FROM wish_links WHERE cd_id = ?", (cd_id,))]
    for store, url in links:
        try:
            record(cd_id, store, fetch(store, url))
        except WatchError as e:
            record(cd_id, store, error=str(e))
    with db._lock:
        con = _con()
        con.execute("UPDATE wishlist SET checked_at = ? WHERE cd_id = ?", (_now(), cd_id))
        con.commit()
    return item(cd_id)


# ---------------------------------------------------------------- reading

def _days_left(ends, today=None):
    if not ends:
        return None
    try:
        return (date.fromisoformat(ends) - (today or date.today())).days
    except ValueError:
        return None


def _summary(offers, log, max_price, today=None):
    """Cheapest in-stock offer and the facts the tab shows about it."""
    priced = [o for o in offers if o.get("price")]
    live = [o for o in priced if o["in_stock"] != 0]
    best = min(live or priced, key=lambda o: o["price"], default=None)
    sale = bool(best and best["pct"] > 0)
    own = [r for r in log if best and r["store"] == best["store"]]
    lowest = min(log, key=lambda r: r["price"], default=None)
    last_sale = next((r for r in reversed(log) if r["pct"] > 0), None)
    return {
        "best": best, "sale": sale, "pct": best["pct"] if sale else 0,
        "ends_in": _days_left(best["ends"], today) if sale and best else None,
        "lowest": lowest,
        # "lowest I've seen" only means something once that store's price has moved
        "at_low": bool(own and len({r["price"] for r in own}) > 1 and best["price"] <= min(r["price"] for r in own)),
        "under_target": bool(best and max_price and best["price"] <= max_price),
        "last_sale": last_sale,
    }


def _rows(con, cd_ids):
    out = []
    for cd_id in cd_ids:
        w = con.execute("SELECT * FROM wishlist WHERE cd_id = ?", (cd_id,)).fetchone()
        cd = db.get_cd(cd_id)
        if not w or not cd:
            continue
        offers = {r["store"]: dict(r) for r in con.execute("SELECT * FROM wish_offers WHERE cd_id = ?", (cd_id,))}
        links = [{"store": r["store"], "url": r["url"], **{k: v for k, v in (offers.get(r["store"]) or {}).items()
                                                           if k not in ("cd_id", "store")}}
                 for r in con.execute("SELECT * FROM wish_links WHERE cd_id = ? ORDER BY store", (cd_id,))]
        log = [dict(r) for r in con.execute("SELECT store, price, list_price, pct, seen_at FROM price_log "
                                            "WHERE cd_id = ? ORDER BY id", (cd_id,))]
        priced = [dict(l, in_stock=l.get("in_stock")) for l in links if l.get("price")]
        out.append({
            "cd_id": cd_id, "title": cd["title"], "title_jp": cd.get("title_jp"), "series": cd.get("series"),
            "cover_path": cd.get("cover_path"), "release_date": cd.get("release_date"), "owned": cd["owned"],
            "cast": [v["name"] for v in cd.get("voice_actors") or []],
            "max_price": w["max_price"], "added_at": w["added_at"], "checked_at": w["checked_at"],
            "links": links, "history": log[-30:], **_summary(priced, log, w["max_price"]),
        })
    return out


def item(cd_id):
    with db._lock:
        rows = _rows(_con(), [cd_id])
    return rows[0] if rows else None


def listing():
    """Every wishlist CD with its offers, plus the totals the overview tiles use."""
    with db._lock:
        con = _con()
        rows = _rows(con, [r[0] for r in con.execute("SELECT cd_id FROM wishlist ORDER BY added_at DESC, cd_id DESC")])
    priced = [r for r in rows if r["best"]]
    return {"items": rows, "stores": list(STORES), "stale_hours": STALE_HOURS,
            "totals": {"count": len(rows), "priced": len(priced), "sale": sum(r["sale"] for r in rows),
                       "total": sum(r["best"]["price"] for r in priced),
                       "full": sum(r["best"]["list_price"] for r in priced),
                       "checked_at": max((r["checked_at"] or "" for r in rows), default="")}}


def is_stale(checked_at, hours=STALE_HOURS):
    if not checked_at:
        return True
    try:
        then = datetime.fromisoformat(checked_at)
    except ValueError:
        return True
    now = datetime.now(then.tzinfo) if then.tzinfo else datetime.now()
    return now - then > timedelta(hours=hours)
