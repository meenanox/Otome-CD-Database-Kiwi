import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
from core import catalogs
catalogs.CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")     # never the real catalogs.db
from importers.stellaplayer import parse_product, characters_from, release_date, convert, StellaPlayerSource

def load():
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "stellaplayer_products.json"), encoding="utf-8") as f:
        return {p["id"]: p for p in json.load(f)["products"]}

def test_situation_adult():
    r = parse_product(load()["2410"])
    assert r["source"] == "stellaplayer" and r["source_url"] == "https://www.stellaplayer.jp/product/2410"
    assert r["title"] == r["title_jp"] == "有森家の事情 ～三男・七星の場合～(CV：彩和矢)"
    assert r["release_date"] == "2025-08-22" and r["label"] == "バニラレシピ"
    assert r["cd_type"] == "Situation CD"
    assert r["series"] == "有森家の事情" and r["series_id"] == "307"
    assert r["tags"] == ["Adult"]           # is_adult is false; 18歳以上推奨 in the text
    assert r["voice_actors"] == [{"name": "彩和矢", "name_jp": "彩和矢", "character": "有森七星"}]
    assert r["scenario"] == "御門蓮" and r["illustrator"] == "蟹介"
    assert [t["title"] for t in r["tracks"]][:2] == ["有森家の食卓で", "末っ子の劣情"] and len(r["tracks"]) == 5
    assert r["synopsis"].startswith("可愛い弟みたいに") and "◆" not in r["synopsis"]
    assert r["characters"].startswith("有森七星（ありもりななせ）")
    assert r["dummy_head"] is True
    assert r["cover_url"].endswith("800x800_png.png")
    assert r["bonuses"] == []
    return r

def test_bonus_and_youtube():
    r = parse_product(load()["2421"])
    assert r["tags"] == ["All-Ages"]
    assert r["bonuses"] == [{"store": "ステラプレイヤー", "items": ["ステラワース特典「着替えもできないフリをして＜side 藤木＞」"]}]
    assert r["voice_actors"][0]["character"] == "藤木 礼央"      # 'CV 土門熱' under the name
    assert any(l["label"] == "YouTube" for l in r["links"])
    assert r["links"][0] == {"label": "ステラプレイヤー", "url": r["source_url"], "note": None}

def test_bl_drama_inline_cv():
    r = parse_product(load()["2389"])
    assert r["tags"] == ["All-Ages", "BL"] and r["cd_type"] == "Drama CD"
    assert r["voice_actors"][0] == {"name": "熊谷健太郎", "name_jp": "熊谷健太郎", "character": "ロキ"}
    assert len(r["tracks"]) == 9

def test_general_radio_drama():
    r = parse_product(load()["2835"])
    assert r["series"] == "幻想怪奇時代劇" and r["series_order"] == 1
    assert [v["name"] for v in r["voice_actors"]] == ["子安武人", "工藤文音", "子安光樹", "柴田あいばん"]
    assert r["scenario"] == "子安武人" and r["illustrator"] == "高村真耶"
    assert r["tags"] == ["All-Ages"] and "genres" not in r

def test_helpers():
    assert characters_from("ロキ　cv.熊谷健太郎\n説明") == {"熊谷健太郎": "ロキ"}
    assert characters_from("七星（CV：彩和矢）") == {"彩和矢": "七星"}
    assert release_date({"release_schedule": None, "publish_starts_at": "2026-10-14T15:00:00.000Z"}) == "2026-10-15"

def test_dump_resumes(monkeypatch=None):
    """dump() saves after every page and picks up at next_page."""
    fx = list(load().values())
    pages = {1: fx[:2], 2: fx[2:]}
    calls = []

    class Fake(StellaPlayerSource):
        def products(self, page=1, first=100, **f):
            calls.append(page)
            if page == 2 and len(calls) == 2:
                raise KeyboardInterrupt
            return {"data": pages[page], "paginatorInfo": {"total": 4, "lastPage": 2, "currentPage": page}}

    path = os.path.join(tempfile.mkdtemp(), "dump.json")
    src = Fake()
    try:
        src.dump(path, log=lambda m: None)
    except KeyboardInterrupt:
        pass
    saved = json.load(open(path, encoding="utf-8"))
    assert saved["next_page"] == 2 and not saved["complete"] and len(saved["products"]) == 2
    data = src.dump(path, log=lambda m: None)
    assert calls == [1, 2, 2] and data["complete"] and [p["id"] for p in data["products"]] == [p["id"] for p in fx]

def test_offline_catalog():
    """build_catalog converts the dump file; search, series and links then come from the catalog."""
    fx = list(load().values())
    path = os.path.join(tempfile.mkdtemp(), "stellaplayer_all_cds.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"complete": True, "scraped_at": "2026-10-28T12:00:00+09:00", "products": fx}, f, ensure_ascii=False)

    class Offline(StellaPlayerSource):
        dump_file = path
        def gql(self, query, **v):
            raise AssertionError("the web was asked")

    records, series = convert(json.load(open(path, encoding="utf-8")))
    assert len(records) == 4 and series["70"] == {"id": "70", "name": "深夜残業", "url": "https://www.stellaplayer.jp/archive", "count": 1}

    src = Offline()
    assert src.catalog() is None
    cat = catalogs.Catalog.open_for_build(src.key)
    src.build_catalog(cat, log=lambda *a: None)
    assert len(cat.records) == 4 and cat.data["complete"] and cat.progress["converted"].startswith("2026-10-28")

    res = src.search("彩和矢")
    assert [r["source_id"] for r in res["releases"]] == ["2410"]
    assert src.search("2835")["releases"][0]["series"] == "幻想怪奇時代劇"
    assert [s["id"] for s in src.search("深夜残業")["series"]] == ["70"]
    info, recs = src.series_releases("307")
    assert info["name"] == "有森家の事情" and [r["source_id"] for r in recs] == ["2410"]
    assert src.fetch_url("https://www.stellaplayer.jp/product/2389")["releases"][0]["tags"] == ["All-Ages", "BL"]

    # a newer dump file is converted again on the next lookup
    import time
    time.sleep(1.1)
    fx[0]["name"] = "改題"
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"complete": True, "scraped_at": "2026-10-29", "products": fx}, f, ensure_ascii=False)
    assert src.catalog().get("2410")["title"] == "改題"

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("OK")
