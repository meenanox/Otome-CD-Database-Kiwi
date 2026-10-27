import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db
db.DATA_DIR = tempfile.mkdtemp()
import catalogs
catalogs.CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")
import importers.pokedora as pk
from importers.base import SourceError

FX = os.path.join(os.path.dirname(__file__), "fixtures")
PAGE = open(os.path.join(FX, "pokedora_90996.html"), encoding="utf-8").read()

def test_parse():
    r = pk.parse_product(PAGE, 90996)
    assert r["title"] == "ドラマCD「そんなに言うなら抱いてやる」", r["title"]
    assert r["genre"] == "BLCD" and r["tags"] == ["BL"] and r["cd_type"] == "Drama CD"
    assert r["series"] == "そんなに言うなら抱いてやる" and r["series_id"] == "10477"
    assert r["label"] == "Ginger Records"
    assert [(v["name"], v["character"]) for v in r["voice_actors"]] == [("佐藤拓也", "裏川忍"), ("寺島拓篤", "表屋ヒカル"), ("益山武明", None)]
    assert [t["title"] for t in r["tracks"]] == ["第1話 裏と表", "第2話 思惑", "第3話 抱いてやるよ"]
    assert r["_children"] == ["64271", "64273", "64275"]
    assert r["bonuses"] == [{"store": "アニメイト特典", "items": ["ミニドラマ&フリートークCD"]}]
    assert r["synopsis"].startswith("にやま史上一番") and "裏川忍" in r["characters"]
    assert r["cover_url"].endswith("product_id=90996&thumb=large")
    assert pk.is_wanted(r)
    return r

def test_build_skips_tracks_and_other_genres():
    other = PAGE.replace(" BLCD ", " 音楽 ")
    track = "<html><body><h1 class='item_detail_info_title'>T1 第1話</h1></body></html>"
    pages = {90996: PAGE, 64271: track, 64273: track, 80000: other, 70000: PAGE.replace("90996", "70000").replace("10477", "999")}
    fetched = []
    src = pk.PokedoraSource()
    src.live_up = lambda: False
    src.archived_product_ids = lambda log=None: [90996, 80000, 70000, 64275, 64273, 64271]
    def page(path, live, delay=None, patient=True):
        pid = int(path.split("=")[-1]); fetched.append(pid)
        if pid not in pages: raise SourceError("missing")
        return pages[pid]
    src.page = page
    cat = catalogs.Catalog("pokedora")
    src.build_catalog(cat, log=lambda *a: None)
    assert sorted(cat.records) == ["70000", "90996"], sorted(cat.records)
    assert 64271 not in fetched and 64273 not in fetched     # tracks skipped without a fetch
    assert set(cat.series) == {"10477", "999"}
    res = src.search("抱いてやる")
    assert res["series"] and res["releases"]
    assert src.fetch_url("https://pokedora.com/products/detail.php?product_id=90996")["releases"][0]["label"] == "Ginger Records"

if __name__ == "__main__":
    test_parse(); test_build_skips_tracks_and_other_genres(); print("OK")
