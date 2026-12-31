"""Wishlist price watcher: price parsers, store links, readings, price log, summary."""
import os, sys, tempfile
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import pricewatch as pw

# --- pure parsers
assert pw.dlsite_end("10/31 23:59", date(2026, 10, 29)) == "2026-10-31"
assert pw.dlsite_end("01/05 23:59", date(2026, 12, 20)) == "2027-01-05"      # a January end seen in December
assert pw.dlsite_end("2026-11-02 23:59:00", date(2026, 10, 29)) == "2026-11-02"
assert pw.dlsite_end("", date(2026, 10, 29)) == ""

o = pw.dlsite_offer({"price": 770, "official_price": 1100, "discount_rate": 30, "discount_end_date": "11/02 23:59",
                     "is_sold_out": False}, date(2026, 10, 29))
assert (o["price"], o["list_price"], o["pct"], o["ends"], o["in_stock"]) == (770, 1100, 30, "2026-11-02", 1)
o = pw.dlsite_offer({"price": 1100, "official_price": 1100, "is_sold_out": True})
assert (o["pct"], o["ends"], o["in_stock"]) == (0, "", 0)
for bad in (None, {}, {"price": 0}):
    try:
        pw.dlsite_offer(bad)
        assert False
    except pw.WatchError:
        pass

o = pw.stella_offer({"current_price": {"price": "880", "original_price": "990"}, "is_sellable": True,
                     "publishedCampaigns": [{"ends_at": "2026-11-05T23:59:00"}]})
assert (o["price"], o["list_price"], o["pct"], o["ends"], o["in_stock"]) == (880, 990, 11, "2026-11-05", 1)
assert pw.stella_offer({"current_price": {"price": 500}, "sale_status": "SOLD_OUT"})["in_stock"] == 0

html = """<div class="itemDetail-prices"><del>3,850円</del><span class="itemDetail-price-amount">3,080</span></div>
<div class="itemDetail-cart">カートに入れる</div>"""
o = pw.skit_offer(html)
assert (o["price"], o["list_price"], o["pct"], o["in_stock"]) == (3080, 3850, 20, 1)
assert pw.skit_offer(html.replace("カートに入れる", "SOLD OUT"))["in_stock"] == 0

assert pw.shop_offer({"price": "1,320円"})["price"] == 1320
# Stellaworth puts both amounts in one string: take the tax-included one, never glue them.
assert pw.shop_offer({"price": "税抜￥2,200（税込￥2,420）"})["price"] == 2420
assert pw.shop_price("税抜￥4,000 (税込￥4,400)") == 4400
assert pw.shop_price("2,420円（税込）") == 2420
assert pw.shop_price("1,100円") == 1100
assert pw.shop_price("¥1,100") == 1100
assert pw.shop_price(None) == 0
try:
    pw.shop_offer({"price": None})
    assert False
except pw.WatchError:
    pass

# --- store links
assert pw.store_for_url("https://www.dlsite.com/girls/work/=/product_id/RJ01490772.html")[0] == "dlsite-girls"
assert pw.store_for_url("https://www.dlsite.com/girls-drama/work/=/product_id/BJ305763.html")[0] == "dlsite-garumani"
assert pw.store_for_url("https://www.stellaplayer.jp/product/1234")[0] == "stellaplayer"
assert pw.store_for_url("https://booth.pm/ja/items/123456")[0] == "booth"
assert pw.store_for_url("https://example.com/x") is None and pw.store_for_url("RJ01490772") is None

# --- wishlist flow
cd = db.insert_cd({"title": "Moonlit Butler Vol.2", "voice_actors": [{"name": "Hikaru Mizuno"}], "tags": [],
                   "source": "dlsite-girls", "source_id": "RJ01490772",
                   "source_url": "https://www.dlsite.com/girls/work/=/product_id/RJ01490772.html",
                   "links": [{"label": "Shop", "url": "https://booth.pm/ja/items/123456"}]})
other = db.insert_cd({"title": "No stores", "voice_actors": [], "tags": []})
try:
    pw.set_max(other, 500)
    assert False
except ValueError:
    pass

it = pw.add(cd, 700)
assert [l["store"] for l in it["links"]] == ["booth", "dlsite-girls"] and it["max_price"] == 700 and not it["best"]
assert pw.add(cd, 0)["max_price"] == 700                  # re-adding keeps the target
assert pw.add(other)["links"] == []

readings = {"dlsite-girls": [dict(price=1100, list_price=1100, pct=0, ends="", in_stock=1),
                             dict(price=770, list_price=1100, pct=30, ends="2099-01-01", in_stock=1),
                             dict(price=770, list_price=1100, pct=30, ends="2099-01-01", in_stock=1)],
            "booth": [dict(price=900, list_price=900, pct=0, ends="", in_stock=1)] * 3}


def fake(store, url):
    return readings[store].pop(0)


it = pw.refresh(cd, fake)
assert it["best"]["store"] == "booth" and it["best"]["price"] == 900 and not it["sale"] and not it["at_low"]
assert it["checked_at"] and it["last_sale"] is None

it = pw.refresh(cd, fake)                                  # DLsite drops to 770 on sale
assert it["best"]["store"] == "dlsite-girls" and it["sale"] and it["pct"] == 30
assert it["under_target"] is False or it["best"]["price"] <= 700
assert it["under_target"] is False                          # 770 > the 700 target
assert it["at_low"] and it["lowest"]["price"] == 770 and it["last_sale"]["price"] == 770

pw.refresh(cd, fake)                                       # same price again: no new log row
assert [r["price"] for r in pw.item(cd)["history"] if r["store"] == "dlsite-girls"] == [1100, 770]

pw.set_max(cd, 800)
assert pw.item(cd)["under_target"]

# an out-of-stock cheaper store is ignored while another one is in stock
pw.record(cd, "booth", dict(price=500, list_price=900, pct=44, ends="", in_stock=0))
assert pw.item(cd)["best"]["store"] == "dlsite-girls"

# a failed read keeps the last price and shows the error
def boom(store, url):
    raise pw.WatchError("HTTP 503")
it = pw.refresh(cd, boom)
booth = next(l for l in it["links"] if l["store"] == "booth")
assert booth["error"] == "HTTP 503" and booth["price"] == 500

tot = pw.listing()["totals"]
assert tot["count"] == 2 and tot["priced"] == 1 and tot["sale"] == 1 and tot["total"] == 770 and tot["full"] == 1100

# links
it = pw.add_link(cd, "https://www.stellaplayer.jp/product/999")
assert "stellaplayer" in [l["store"] for l in it["links"]]
assert "stellaplayer" not in [l["store"] for l in pw.remove_link(cd, "stellaplayer")["links"]]
try:
    pw.add_link(cd, "https://example.com/nope")
    assert False
except ValueError:
    pass

assert pw.is_stale(None) and pw.is_stale("2000-01-01T00:00:00+00:00") and not pw.is_stale(db.now())

pw.remove(cd)
assert [r["cd_id"] for r in pw.listing()["items"]] == [other]
print("pricewatch ok")
