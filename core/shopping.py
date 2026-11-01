"""Shopping tab: a price-watched list built from store links you paste, no library CD needed.

Each item is one store link (a DLsite page or RJ/BJ code, STELLA PLAYER, SKiT Dolce or one of the shop
parsers). Reading it fills in the title, cover, price, sale percentage, sale end and stock (the page
parsers are the ones the Wishlist uses, in pricewatch.py), and every price change is kept in
``shop_log`` so each item shows its price history, lowest seen and last sale.
"""
import re

from core import db
from core import pricewatch as pw

SCHEMA = """
CREATE TABLE IF NOT EXISTS shop_items (
    id         INTEGER PRIMARY KEY,
    store      TEXT NOT NULL,
    url        TEXT NOT NULL UNIQUE,
    title      TEXT,
    cover_url  TEXT,
    maker      TEXT,
    note       TEXT DEFAULT '',
    max_price  INTEGER NOT NULL DEFAULT 0,       -- yen you'd pay; 0 = no target
    price      INTEGER,
    list_price INTEGER,
    pct        INTEGER DEFAULT 0,
    ends       TEXT,
    in_stock   INTEGER,
    error      TEXT,
    added_at   TEXT,
    checked_at TEXT
);
CREATE TABLE IF NOT EXISTS shop_log (
    id         INTEGER PRIMARY KEY,
    item_id    INTEGER NOT NULL REFERENCES shop_items(id) ON DELETE CASCADE,
    price      INTEGER NOT NULL,
    list_price INTEGER,
    pct        INTEGER DEFAULT 0,
    seen_at    TEXT
);
CREATE INDEX IF NOT EXISTS ix_shop_log ON shop_log(item_id, id);
"""

CODE_RE = re.compile(r"^(RJ|BJ|VJ)\d{6,8}$", re.I)
URL_SPLIT = re.compile(r"[\s,、]+")


def _con():
    con = db.db()
    con.executescript(SCHEMA)
    return con


def normalise(token):
    """One pasted token -> (store, url) or None. A bare RJ/BJ/VJ code becomes its DLsite page."""
    token = token.strip().strip("<>\"'")
    if CODE_RE.match(token):
        code = token.upper()
        floor = "girls-drama" if code.startswith("BJ") else "girls"
        token = f"https://www.dlsite.com/{floor}/work/=/product_id/{code}.html"
    return pw.store_for_url(token)


def parse_links(text):
    """Pasted text (one or many links/codes) -> ([(store, url)], [tokens that aren't a readable store link])."""
    good, bad, seen = [], [], set()
    for token in URL_SPLIT.split(text or ""):
        if not token:
            continue
        hit = normalise(token)
        if not hit:
            if re.match(r"https?://", token, re.I) or re.match(r"^[A-Z]{2}\d{5,}$", token, re.I):   # plain words are just ignored
                bad.append(token)
        elif hit[1] not in seen:
            seen.add(hit[1])
            good.append(hit)
    return good, bad


# ---------------------------------------------------------------- writing

def add(text):
    """Add every readable link in `text` (no network). Returns the new items, links already on the list, and rejects."""
    good, bad = parse_links(text)
    new, dupes = [], []
    with db._lock:
        con = _con()
        for store, url in good:
            if con.execute("SELECT 1 FROM shop_items WHERE url = ?", (url,)).fetchone():
                dupes.append(url)
                continue
            cur = con.execute("INSERT INTO shop_items(store, url, title, added_at) VALUES (?, ?, ?, ?)",
                              (store, url, url.rstrip("/").rsplit("/", 1)[-1].replace(".html", ""), db.now()))
            new.append(cur.lastrowid)
        con.commit()
    return {"added": [item(i) for i in new], "duplicates": dupes, "rejected": bad}


def remove(item_id):
    with db._lock:
        con = _con()
        con.execute("DELETE FROM shop_log WHERE item_id = ?", (item_id,))
        con.execute("DELETE FROM shop_items WHERE id = ?", (item_id,))
        con.commit()


def update(item_id, max_price=None, note=None):
    with db._lock:
        con = _con()
        if not con.execute("SELECT 1 FROM shop_items WHERE id = ?", (item_id,)).fetchone():
            raise ValueError("No such item")
        if max_price is not None:
            con.execute("UPDATE shop_items SET max_price = ? WHERE id = ?", (max(0, pw._num(max_price)), item_id))
        if note is not None:
            con.execute("UPDATE shop_items SET note = ? WHERE id = ?", (str(note)[:2000], item_id))
        con.commit()
    return item(item_id)


def record(item_id, result=None, info=None, error=None):
    """Store one reading; a changed price is appended to the log. Failed reads keep the last price."""
    ts = db.now()
    with db._lock:
        con = _con()
        if info:
            con.execute("""UPDATE shop_items SET title = COALESCE(NULLIF(?, ''), title),
                           cover_url = COALESCE(NULLIF(?, ''), cover_url), maker = COALESCE(NULLIF(?, ''), maker)
                           WHERE id = ?""", (info.get("title"), info.get("cover_url"), info.get("maker"), item_id))
        if error or not result:
            con.execute("UPDATE shop_items SET error = ?, checked_at = ? WHERE id = ?", (error or "No price", ts, item_id))
        else:
            con.execute("""UPDATE shop_items SET price = ?, list_price = ?, pct = ?, ends = ?, in_stock = ?,
                           error = NULL, checked_at = ? WHERE id = ?""",
                        (result["price"], result["list_price"], result["pct"], result["ends"] or None,
                         result["in_stock"], ts, item_id))
            last = con.execute("SELECT price FROM shop_log WHERE item_id = ? ORDER BY id DESC LIMIT 1", (item_id,)).fetchone()
            if not last or last[0] != result["price"]:
                con.execute("INSERT INTO shop_log(item_id, price, list_price, pct, seen_at) VALUES (?,?,?,?,?)",
                            (item_id, result["price"], result["list_price"], result["pct"], ts))
        con.commit()


def refresh(item_id, fetch=pw.fetch_page):
    """Re-read one item's page; `fetch` is swapped out in tests. Returns the updated row."""
    with db._lock:
        row = _con().execute("SELECT store, url FROM shop_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise ValueError("No such item")
    try:
        result, info = fetch(row["store"], row["url"])
        record(item_id, result, info)
    except pw.WatchError as e:
        record(item_id, error=str(e))
    return item(item_id)


# ---------------------------------------------------------------- reading

def _row(con, r):
    log = [dict(x) for x in con.execute("SELECT price, list_price, pct, seen_at FROM shop_log WHERE item_id = ? ORDER BY id",
                                        (r["id"],))]
    sale = bool(r["price"] and (r["pct"] or 0) > 0)
    prices = {x["price"] for x in log}
    lowest = min(log, key=lambda x: x["price"], default=None)
    first = log[0] if log else None
    return {
        "id": r["id"], "store": r["store"], "url": r["url"], "title": r["title"], "cover_url": r["cover_url"],
        "maker": r["maker"], "note": r["note"] or "", "max_price": r["max_price"], "price": r["price"],
        "list_price": r["list_price"], "pct": r["pct"] or 0, "ends": r["ends"], "in_stock": r["in_stock"],
        "error": r["error"], "added_at": r["added_at"], "checked_at": r["checked_at"],
        "sale": sale, "ends_in": pw._days_left(r["ends"]) if sale else None,
        "lowest": lowest, "first": first, "history": log[-40:],
        # "lowest I've seen" only means something once the price has moved
        "at_low": bool(r["price"] and lowest and len(prices) > 1 and r["price"] <= lowest["price"]),
        "under_target": bool(r["price"] and r["max_price"] and r["price"] <= r["max_price"]),
        "last_sale": next((x for x in reversed(log) if x["pct"] > 0), None),
        "change": (r["price"] - first["price"]) if r["price"] and first and len(prices) > 1 else 0,
    }


def item(item_id):
    with db._lock:
        con = _con()
        r = con.execute("SELECT * FROM shop_items WHERE id = ?", (item_id,)).fetchone()
        return _row(con, r) if r else None


def listing():
    with db._lock:
        con = _con()
        rows = [_row(con, r) for r in con.execute("SELECT * FROM shop_items ORDER BY id DESC")]
    return {"items": rows, "stale_hours": pw.STALE_HOURS}
