"""Second-hand scanner: query building, matching, the four store parsers, caching."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import secondhand as sh

# --- query building
assert sh.split_query("DIABOLIK LOVERS ドS吸血CD Vol.4 逆巻ライト cv.平川大輔") == ("DIABOLIK LOVERS ドS吸血CD Vol.4 逆巻ライト", ["平川大輔"])
assert sh.split_query("逆巻ライト(CV：平川大輔) / DIABOLIK LOVERS ドS吸血CD Vol.4")[1] == ["平川大輔"]
assert "DIABOLIK" in sh.split_query("逆巻ライト(CV：平川大輔) / DIABOLIK LOVERS ドS吸血CD Vol.4")[0]
assert sh.build_query("Moonlit Butler Vol.2") == "Moonlit Butler Vol.2"
assert sh.volume_of("ドS吸血CD VOL．4") == 4 and sh.volume_of("第3巻") == 3 and sh.volume_of("no number") is None

# --- matching
Q = "DIABOLIK LOVERS ドS吸血CD Vol.4 逆巻ライト"
good, flags = sh.score(Q, "【中古】DIABOLIK　LOVERS　ドS吸血CD　VOL．4　逆巻ライト / 平川大輔", ["平川大輔"])
assert good >= 0.9 and flags == []
s, f = sh.score(Q, "DIABOLIK LOVERS ドS吸血CD BLOODY BOUQUET Vol.10 逆巻ライト")
assert s < 0.3 and "other volume" in f
assert "different series?" in sh.score(Q, "DIABOLIK LOVERS ドS吸血CD MORE BLOOD Vol.4 逆巻ライト")[1]
s, f = sh.score(Q, "【未使用】2枚セット 逆巻ライト ポラ風カード DIABOLIK LOVERS")
assert s < 0.3 and "set / lot" in f and "goods, not a CD" in f

s, f = sh.score(Q, "ディアラバ 逆巻ライト DIABOLIK LOVERS コレクションプレート")
assert s < 0.5 and "may not be the CD" in f
assert sh.score(Q, "DIABOLIK LOVERS ドS吸血CD Vol.4 ライト/平川大輔")[1] == []     # volume + CD in the title: fine
assert sh.score(Q, "DIABOLIK LOVERS Vol.4 ライト/平川大輔")[1] == []                # volume matches, no 'CD' word needed

# --- parsers
SURU = '''<div class="item_box first_item"><a href="https://www.suruga-ya.jp/product/detail/120054317">
<h3 class="product-name">逆巻ライト(CV：平川大輔) / DIABOLIK LOVERS ドS吸血CD Vol.4</h3></a>
<p class="price_teika">中古：<span class="text-red"><strong>￥450 </strong></span></p><p class="price_teika">定価：￥2,200</p></div>
<a href="https://www.suruga-ya.jp/product/detail/120099999">
<h3 class="product-name">逆巻ライト / DIABOLIK LOVERS ドS吸血CD Vol.4 sold out one</h3></a><p class="price_teika">定価：￥2,200</p>'''
a, b = sh.parse_surugaya(SURU)
assert (a["price"], a["list_price"], a["condition"], a["in_stock"]) == (450, 2200, "中古", 1)
assert a["url"].endswith("/120054317") and "shinaban=120054317" in a["image"]
assert (b["price"], b["in_stock"]) == (None, 0)

BOOK = '''<div class="productItem__inner"><a href="/used/0017387673" class="productItem__image"><img src="https://c/x.jpg" alt="x"></a>
<ul class="tagList"><li class="tag ">中古</li></ul><p class="productItem__title">プレミアム1000 「DIABOLIK LOVERS ドS吸血CD Vol.4 逆巻ライト」</p>
<p class="productItem__price">&yen;792<span class="productItem__moneyUnit">円</span><small>定価より308円（28%）おトク</small></p>
<p class="productItem__stock"><span class="productItem__stock--none">在庫なし</span></p></div>'''
(b,) = sh.parse_bookoff(BOOK)
assert (b["price"], b["list_price"], b["in_stock"], b["condition"]) == (792, 1100, 0, "中古")
assert b["url"] == "https://shopping.bookoff.co.jp/used/0017387673"

NEXT = {"props": {"items": [
    {"auctionId": "w1", "title": "Vol.4 ライト", "price": 605, "isFixedPrice": True, "itemCondition": "USED20",
     "hasShippingFee": True, "currentPriceShippingFee": 398, "bidCount": 0, "endTime": "2026-11-04T04:22:33+09:00",
     "seller": {"displayName": "shop"}, "imageUrl": "https://i/y.jpg"},
    {"auctionId": "w2", "title": "auction", "price": 100, "isFixedPrice": False, "itemCondition": "NEW", "isFreeShipping": True,
     "bidCount": 3}]}}
YAHOO = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(NEXT) + "</script>"
y1, y2 = sh.parse_yahoo(YAHOO)
assert (y1["price"], y1["shipping"], y1["total"], y1["kind"]) == (605, 398, 1003, "fixed")
assert y1["condition"] == "目立った傷や汚れなし" and y1["url"].endswith("/jp/auction/w1")
assert (y2["kind"], y2["bids"], y2["total"], y2["condition"]) == ("auction", 3, 100, "新品")
try:
    sh.parse_yahoo("<html></html>")
    assert False
except sh.SearchError:
    pass

LD = {"itemListElement": [
    {"item": {"name": "【中古】DIABOLIK LOVERS ドS吸血CD VOL．4 逆巻ライト", "image": ["https://i/r.jpg"],
              "offers": {"price": 330}, "url": "https://item.rakuten.co.jp/s/1/"}},
    {"item": {"name": "no price", "offers": {}, "url": "https://item.rakuten.co.jp/s/2/"}}]}
(r,) = sh.parse_rakuten('<script type="application/ld+json">' + json.dumps(LD) + "</script>")
assert (r["price"], r["condition"], r["image"]) == (330, "中古", "https://i/r.jpg")

# --- search: one reading per store, ranked, cached, forced re-read, one failing store
calls = []
PAGES = {"suruga-ya.jp": SURU, "bookoff.co.jp": BOOK, "auctions.yahoo": YAHOO}


def fake(url):
    calls.append(url)
    for k, page in PAGES.items():
        if k in url:
            return page
    raise sh.SearchError("HTTP 503")             # rakuten


out = sh.search(Q + " cv.平川大輔", fetch=fake)
assert out["query"] == Q and out["voice_actors"] == ["平川大輔"] and len(calls) == 4
assert [s["store"] for s in out["stores"]] == ["surugaya", "bookoff", "yahoo", "rakuten"]
assert out["stores"][3]["error"] == "HTTP 503" and out["stores"][0]["count"] == 2
assert out["links"][0]["store"] == "mercari" and "keyword=" in out["links"][0]["url"]
assert out["results"][0]["in_stock"] and out["results"][-1]["in_stock"] == 0        # sold-out last
assert out["best"]["store"] == "surugaya" and out["best"]["price"] == 450            # cheapest clean in-stock match

calls.clear()
again = sh.search(Q, fetch=fake)
assert calls == ["https://search.rakuten.co.jp/search/mall/" + sh.quote(Q) + "/"]   # only the failed store is retried
assert all(s["cached"] for s in again["stores"][:3])
calls.clear()
sh.search(Q, fetch=fake, force=True)
assert len(calls) == 4
try:
    sh.search(" ", fetch=fake)
    assert False
except ValueError:
    pass

# --- Mercari: parsed from browser-rendered HTML, only read when asked, rate limited
from core import mercari as mc
MERC = '''<ul><li data-testid="item-cell"><div><a href="/item/m16023087703" data-testid="thumbnail-link"><span>
<picture><img alt="DIABOLIK LOVERS ドS吸血CD Vol.4 逆巻ライト 平川大輔のサムネイル 売り切れ"></picture>
<svg data-testid="item-tile-sticker"><text>SOLD</text></svg><span data-testid="item-tile-price" id="x"><span><span>¥</span><span>2,000</span></span></span>
</span></a></div></li>
<li data-testid="item-cell"><div><a href="/item/m22222222222"><span><picture><img alt="DIABOLIK LOVERS ドS吸血CD Vol.4 逆巻ライト 平川大輔のサムネイル"></picture>
<span data-testid="item-tile-price"><span><span>¥</span><span>1,111</span></span></span></span></a></div></li>
<li data-testid="item-cell"><div>PR ad without an item link</div></li></ul>'''
sold, live = sh.parse_mercari(MERC)
assert (sold["price"], sold["in_stock"], sold["condition"]) == (2000, 0, "売り切れ")
assert sold["title"].endswith("平川大輔") and sold["url"] == "https://jp.mercari.com/item/m16023087703"
assert (live["price"], live["in_stock"]) == (1111, 1) and "m22222222222" in live["image"]
assert mc.looks_blocked("<html>Access Denied</html>") and not mc.looks_blocked("<html>no results</html>")
assert not mc.looks_blocked(MERC + "captcha")

merc_calls = []
sh.search(Q, fetch=fake)                                                   # default: Mercari is never loaded
assert all(s["store"] != "mercari" for s in sh.search(Q, fetch=fake)["stores"])
got = sh.search(Q, fetch=fake, with_mercari=True, render=lambda u: merc_calls.append(u) or MERC)
assert len(merc_calls) == 1 and "jp.mercari.com/search?keyword=" in merc_calls[0]
assert got["stores"][-1]["store"] == "mercari" and got["stores"][-1]["count"] == 2
assert any(r["store"] == "mercari" and r["price"] == 1111 for r in got["results"])
assert got["links"][0]["store"] == "mercari"                               # the open-it-yourself link stays
sh.search(Q, fetch=fake, with_mercari=True, render=lambda u: merc_calls.append(u) or MERC)
assert len(merc_calls) == 1                                                # cached: no second page load

fails = sh.search(Q + " other", fetch=fake, with_mercari=True,
                  render=lambda u: (_ for _ in ()).throw(sh.SearchError("Mercari blocked the request")))
assert fails["stores"][-1]["error"] == "Mercari blocked the request"

# the limiter: a blocked reply starts a cooldown during which nothing is loaded; loads are spaced by MIN_GAP
clock = [1000.0]
slept = []
_real_monotonic, _real_sleep = mc.time.monotonic, mc.time.sleep
mc.time.monotonic = lambda: clock[0]
mc.time.sleep = lambda s: (slept.append(s), clock.__setitem__(0, clock[0] + s))
mc._last = mc._blocked_until = 0.0
mc._render = lambda url, error: "<html>ok</html>"
mc.render_html("u1")
clock[0] += 3
mc.render_html("u2")
assert slept and 6.9 < slept[0] <= 7.0                                     # waited out the rest of MIN_GAP
def blocked(url, error):
    raise mc.Blocked("HTTP 429")
mc._render = blocked
try:
    mc.render_html("u3", sh.SearchError)
    assert False
except sh.SearchError as e:
    assert "429" in str(e)
mc._render = lambda url, error: (_ for _ in ()).throw(AssertionError("must not load during cooldown"))
try:
    mc.render_html("u4", sh.SearchError)
    assert False
except sh.SearchError as e:
    assert "paused" in str(e)
clock[0] += mc.COOLDOWN + 1
mc._render = lambda url, error: "<html>back</html>"
assert mc.render_html("u5") == "<html>back</html>"
mc.time.monotonic, mc.time.sleep = _real_monotonic, _real_sleep

# nothing here may touch the first-party price tables
con = db.db()
tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
for t in ("price_log", "shop_log", "wish_offers"):
    if t in tables:
        assert con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0
print("secondhand ok")
