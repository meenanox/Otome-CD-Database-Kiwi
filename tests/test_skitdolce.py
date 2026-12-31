import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import importers.skitdolce as sd

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
LIST = open(os.path.join(FIX, "skitdolce_list.html"), encoding="utf-8").read()
ITEM = open(os.path.join(FIX, "skitdolce_item.html"), encoding="utf-8").read()


def test_parse_list():
    total, items = sd.parse_list(LIST)
    assert total == 180 and len(items) == 3
    code, title, cover = items[0]
    assert code == "REC_994" and title.startswith("DIABOLIK LOVERS「SONG OF EMBLEM」Vol.1")
    assert cover == "https://skitdolce.jp/client_info/REJET/itemimage/REC_994.jpg"
    nav = sd.parse_series_nav(LIST)
    assert nav["B002"] == "DIABOLIK LOVERS" and nav["B024"] == "クリミナーレ！"


def test_parse_item():
    r = sd.parse_item(ITEM, "REC_937")
    assert r["source"] == "skitdolce" and r["source_url"] == "https://skitdolce.jp/item/REC_937.html"
    assert r["title"] == "DIABOLIK LOVERS DAYLIGHT Vol.1 逆巻アヤト CV.緑川 光"
    assert r["catalog_no"] == "REC-937" and r["label"] == "Rejet" and r["release_date"] == "2021-03-24"
    assert r["voice_actors"] == [{"name": "緑川 光", "name_jp": "緑川 光", "character": None}]
    assert r["series_order"] == 1.0 and r["tags"] == ["Otome"]
    # the shop's only bonus is an illustration card: a shop bonus, but not one you can listen to
    assert r["bonuses"] == []
    assert r["links"][0]["note"] == "sold out" and r["links"][1]["url"] == "http://dialover.net/"
    assert r["cover_url"].endswith("REC_937_600.jpg")
    assert r["synopsis"].startswith("ドＳなヴァンパイア") and "公式HP" not in r["synopsis"]
    assert "13枚連続リリース" in r["synopsis"] and "発送" not in r["synopsis"]


def test_search_leaves_stock_filter_off():
    src = sd.SkitDolceSource()
    seen = []

    def page(path, **params):
        seen.append((path, params))
        return ITEM if path.startswith("/item/") else LIST
    src.page = page
    res = src.search("diabolik")
    assert [s["id"] for s in res["series"]] == ["B002"]
    assert len(res["releases"]) == 3 and res["releases"][0]["release_date"] == "2021-03-24"
    path, params = next(s for s in seen if s[0] == "/category/A001/")
    assert params["keyword"] == "diabolik" and "keyword_condition" not in params


def test_catalog_no():
    assert sd.catalog_no("REC_937") == "REC-937" and sd.catalog_no("MJSS_09311") == "MJSS-09311"
    assert sd.catalog_no("REC_956_959") is None and sd.catalog_no("DECB3") is None
