"""Shopping tab: pasting links/codes, readings, price history, summary flags."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import pricewatch as pw
from core import shopping as sh

# --- parsing pasted text
good, bad = sh.parse_links("""https://www.dlsite.com/girls/work/=/product_id/RJ01490772.html
RJ01490773, bj305763
https://booth.pm/ja/items/123456 https://example.com/nope
https://www.dlsite.com/girls/work/=/product_id/RJ01490772.html""")
assert [g[0] for g in good] == ["dlsite-girls", "dlsite-girls", "dlsite-garumani", "booth"]
assert good[1][1].endswith("/girls/work/=/product_id/RJ01490773.html")
assert good[2][1].endswith("/girls-drama/work/=/product_id/BJ305763.html")
assert bad == ["https://example.com/nope"]

out = sh.add("RJ01490772 https://booth.pm/ja/items/123456 just some words https://example.com/x")
assert len(out["added"]) == 2 and out["rejected"] == ["https://example.com/x"] and out["duplicates"] == []
dl, booth = out["added"]
assert dl["title"] == "RJ01490772" and dl["price"] is None and not dl["sale"]
assert sh.add("RJ01490772")["duplicates"] and not sh.add("RJ01490772")["added"]

# --- readings
seq = iter([
    (dict(price=1980, list_price=1980, pct=0, ends="", in_stock=1), dict(title="Melo Swamp", cover_url="https://x/c.jpg", maker="BEDROOM")),
    (dict(price=990, list_price=1980, pct=50, ends="2099-01-01", in_stock=1), dict(title="", cover_url="", maker="")),
    (dict(price=990, list_price=1980, pct=50, ends="2099-01-01", in_stock=1), dict(title="Renamed?", cover_url="", maker="")),
])
fake = lambda store, url: next(seq)

it = sh.refresh(dl["id"], fake)
assert (it["title"], it["cover_url"], it["maker"], it["price"]) == ("Melo Swamp", "https://x/c.jpg", "BEDROOM", 1980)
assert not it["sale"] and not it["at_low"] and it["change"] == 0 and it["checked_at"]

it = sh.refresh(dl["id"], fake)                       # sale starts; empty info keeps the title and cover
assert it["title"] == "Melo Swamp" and it["cover_url"] == "https://x/c.jpg"
assert it["sale"] and it["pct"] == 50 and it["ends_in"] > 0 and it["at_low"]
assert it["lowest"]["price"] == 990 and it["last_sale"]["price"] == 990 and it["change"] == -990

it = sh.refresh(dl["id"], fake)                       # same price again: no new log row
assert [h["price"] for h in it["history"]] == [1980, 990]

it = sh.update(dl["id"], max_price="1,000", note="wait for the next sale")
assert it["max_price"] == 1000 and it["under_target"] and it["note"] == "wait for the next sale"
assert sh.update(dl["id"], max_price=0)["under_target"] is False

def boom(store, url):
    raise pw.WatchError("HTTP 503")
it = sh.refresh(dl["id"], boom)                       # a failed read keeps the last price
assert it["error"] == "HTTP 503" and it["price"] == 990

it = sh.refresh(booth["id"], boom)
assert it["price"] is None and it["error"] == "HTTP 503"

assert [i["id"] for i in sh.listing()["items"]] == [booth["id"], dl["id"]]
try:
    sh.update(9999, 1)
    assert False
except ValueError:
    pass
try:
    sh.refresh(9999, fake)
    assert False
except ValueError:
    pass

sh.remove(dl["id"])
assert [i["id"] for i in sh.listing()["items"]] == [booth["id"]]
assert not db.db().execute("SELECT 1 FROM shop_log").fetchone()
print("shopping ok")
