"""Price alerts: once a day (PriceAlerts.java, a JobScheduler job) the phone re-checks the Wishlist
and Shopping list prices that are older than the usual 12 hours and says what's new:

- a sale started (or got deeper),
- the price is at or under the price you said you'd pay (≤ your ¥…),
- a sale ends within two days.

Each of those is told once: what was told (or what you already saw on the Shop tab) is kept in
phone_alerts by a key made of the facts, so a deeper sale, a lower price or a new end date counts
as new again. One notification per item, listing everything true of it now.
"""
import time

from core import db, pricewatch, shopping
from phone import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_alerts (
    key   TEXT PRIMARY KEY,                  -- e.g. w12:sale:dlsite:30:2026-11-20
    seen  TEXT NOT NULL                      -- when it was told or seen
);
"""
ENDS_SOON_DAYS = 2
KEEP_DAYS = 60                               # forget old keys, so the table stays small
MAX_SECONDS = 7 * 60                         # Android gives a job about ten minutes


def _con():
    con = store._con()
    con.executescript(SCHEMA)
    return con


def enabled():
    return store.meta("alerts") == "on"


def set_enabled(on):
    """Turn alerts on or off. Turning them on counts what's true now as seen: the first
    notification is about something that changes after this."""
    with db._lock:
        con = _con()
        store._set_meta(con, "alerts", "on" if on else "off")
        con.commit()
    if on:
        seen()
    return {"on": bool(on)}


# ---------------------------------------------------------------- what's worth telling

def _yen(n):
    return f"¥{int(n):,}"


def _facts(kind, item):
    """(keys, title, text) for one Wishlist or Shopping item, or None when nothing's worth telling."""
    if kind == "wish":
        best = item.get("best") or {}
        price, store_name, ends, ref = best.get("price"), best.get("store") or "", best.get("ends") or "", f"w{item['cd_id']}"
    else:
        price, store_name, ends, ref = item.get("price"), item.get("store") or "", item.get("ends") or "", f"s{item['id']}"
    if not price:
        return None
    keys, bits = [], []
    if item.get("sale") and item.get("pct"):
        keys.append(f"{ref}:sale:{store_name}:{item['pct']}:{ends}")
        bits.append(f"−{item['pct']}%")
    if item.get("under_target"):
        keys.append(f"{ref}:under:{price}")
        bits.append(f"≤ your {_yen(item['max_price'])}")
    days = item.get("ends_in")
    if item.get("sale") and days is not None and 0 <= days <= ENDS_SOON_DAYS:
        keys.append(f"{ref}:ends:{store_name}:{ends}")
        bits.append("ends today" if days == 0 else "ends tomorrow" if days == 1 else f"ends in {days} days")
    if not keys:
        return None
    if item.get("at_low"):
        bits.append("lowest I've seen")
    where = f" at {store_name}" if store_name else ""
    title = item.get("title") or "An item on your list"
    return keys, title, f"{_yen(price)}{where} · " + " · ".join(bits)


def _current():
    """Everything on both lists that's worth telling right now."""
    out = []
    for i in pricewatch.listing()["items"]:
        if not i.get("owned"):
            f = _facts("wish", i)
            if f:
                out.append(("wish", i["cd_id"], *f))
    for i in shopping.listing()["items"]:
        f = _facts("shop", i)
        if f:
            out.append(("shop", i["id"], *f))
    return out


def _told(con):
    return {r[0] for r in con.execute("SELECT key FROM phone_alerts")}


def seen():
    """The Shop tab showed the lists: what's on them now needs no notification."""
    keys = [k for item in _current() for k in item[2]]
    with db._lock:
        con = _con()
        con.executemany("INSERT OR IGNORE INTO phone_alerts(key, seen) VALUES (?, ?)", [(k, db.now()) for k in keys])
        con.commit()
    return {"seen": len(keys)}


# ---------------------------------------------------------------- the daily run

def _refresh_stale(budget):
    """Re-check stale prices, oldest first, until the time is up. Errors keep the last reading."""
    todo = [("wish", i["cd_id"], i["checked_at"]) for i in pricewatch.listing()["items"]
            if not i.get("owned") and pricewatch.is_stale(i["checked_at"])]
    todo += [("shop", i["id"], i["checked_at"]) for i in shopping.listing()["items"]
             if pricewatch.is_stale(i["checked_at"])]
    todo.sort(key=lambda t: t[2] or "")
    checked = 0
    for kind, id, _ in todo:
        if time.time() > budget:
            break
        try:
            (pricewatch.refresh if kind == "wish" else shopping.refresh)(id)
        except Exception:
            pass
        checked += 1
    return checked


def run(refresh=True):
    """The job's work: check prices, then the notifications to show (newest facts only)."""
    if not enabled():
        return {"checked": 0, "alerts": []}
    checked = _refresh_stale(time.time() + MAX_SECONDS) if refresh else 0
    with db._lock:
        con = _con()
        told = _told(con)
    alerts = []
    for kind, id, keys, title, text in _current():
        if any(k not in told for k in keys):
            alerts.append({"kind": kind, "id": id, "title": title, "text": text, "keys": keys})
    with db._lock:
        con = _con()
        now = db.now()
        con.executemany("INSERT OR IGNORE INTO phone_alerts(key, seen) VALUES (?, ?)",
                        [(k, now) for a in alerts for k in a["keys"]])
        con.execute("DELETE FROM phone_alerts WHERE seen < strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)", (f"-{KEEP_DAYS} days",))
        con.commit()
    return {"checked": checked, "alerts": [{k: a[k] for k in ("kind", "id", "title", "text")} for a in alerts]}
