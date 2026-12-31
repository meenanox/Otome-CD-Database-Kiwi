"""Price alerts on the phone (mobile/.../phone/alerts.py): what the daily job tells, and only once."""
import json
import os
import sys
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "mobile", "android", "app", "src", "main", "python"))

import pytest  # noqa: E402

from core import db, pricewatch, shopping  # noqa: E402
from phone import alerts, api, store  # noqa: E402


def call(method, **args):
    r = json.loads(api.call(method, json.dumps(args)))
    assert r["ok"], r.get("error")
    return r["data"]


@pytest.fixture
def lists(monkeypatch):
    con = db.db()
    store._con()
    alerts._con()
    pricewatch._con()
    shopping._con()
    for t in ("phone_alerts", "phone_meta", "wishlist", "wish_links", "wish_offers", "price_log",
              "shop_items", "shop_log", "cds"):
        con.execute(f"DELETE FROM {t}")
    con.commit()
    cd_id = db.insert_cd({"title": "Snowfall Shrine"})
    pricewatch.add(cd_id, max_price=1800)
    pricewatch.add_link(cd_id, "https://www.dlsite.com/girls/work/=/product_id/RJ01000001.html")
    item = shopping.add("RJ01000002")["added"][0]["id"]
    # the daily run checks stale prices; here nothing goes to the web
    monkeypatch.setattr(pricewatch, "refresh", lambda i: None)
    monkeypatch.setattr(shopping, "refresh", lambda i: None)
    return cd_id, item


def price(cd_id, n, list_price=2000, days=None):
    ends = (date.today() + timedelta(days=days)).isoformat() if days is not None else ""
    pricewatch.record(cd_id, "dlsite-girls", pricewatch.offer(n, list_price, ends))


def test_off_until_turned_on(lists):
    cd_id, _ = lists
    price(cd_id, 1400, days=10)
    assert call("alerts_status") == {"on": False}
    assert call("alerts_run")["alerts"] == []


def test_tells_what_changed_once(lists):
    cd_id, item = lists
    price(cd_id, 2000)
    call("alerts_set", on=True)
    assert call("alerts_run")["alerts"] == []                             # full price: nothing to say

    price(cd_id, 1400, days=10)                                           # −30%, under the ¥1,800 target
    told = call("alerts_run")["alerts"]
    assert len(told) == 1 and told[0]["kind"] == "wish" and told[0]["id"] == cd_id
    assert told[0]["title"] == "Snowfall Shrine"
    assert "¥1,400" in told[0]["text"] and "−30%" in told[0]["text"] and "≤ your ¥1,800" in told[0]["text"]
    assert call("alerts_run")["alerts"] == []                             # told once

    price(cd_id, 1400, days=2)                                            # same sale, now ending soon
    again = call("alerts_run")["alerts"]
    assert len(again) == 1 and "ends in 2 days" in again[0]["text"]

    shopping.record(item, pricewatch.offer(990, 1100, (date.today() + timedelta(days=1)).isoformat()),
                    info={"title": "Moonlit Tea"})
    shop = call("alerts_run")["alerts"]
    assert [(a["kind"], a["title"]) for a in shop] == [("shop", "Moonlit Tea")] and "ends tomorrow" in shop[0]["text"]


def test_what_the_shop_tab_showed_is_not_told(lists):
    cd_id, _ = lists
    call("alerts_set", on=True)
    price(cd_id, 1500, days=10)
    call("alerts_seen")                                                   # you saw it in the app
    assert call("alerts_run")["alerts"] == []
    price(cd_id, 1200, days=10)                                           # a deeper sale is news again
    assert len(call("alerts_run")["alerts"]) == 1


def test_owned_cds_and_turning_on_say_nothing(lists):
    cd_id, _ = lists
    price(cd_id, 1400, days=10)
    call("alerts_set", on=True)                                           # what's true now counts as seen
    assert call("alerts_run")["alerts"] == []
    db.update_cd(cd_id, {"owned": 1})
    price(cd_id, 1000, days=10)
    assert call("alerts_run")["alerts"] == []
