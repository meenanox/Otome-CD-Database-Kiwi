import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
from core import catalogs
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

def test_parse_situation_cd():
    page = open(os.path.join(FX, "pokedora_145475.html"), encoding="utf-8").read()
    r = pk.parse_product(page, 145475)
    assert r["title"] == "Sleepless Night Sheep~貴良といっしょにいいユメを~", r["title"]
    assert r["genre"] == "シチュエーションCD" and r["tags"] == ["Otome"] and r["cd_type"] == "Situation CD"
    assert r["series"] == "Sleepless Night Sheep" and r["series_id"] == "10491" and r["label"] == "あにまるぷらねっと"
    assert r["voice_actors"] == [{"name": "木村良平", "name_jp": "木村良平", "character": "貴良"}]
    assert len(r["tracks"]) == 9 and r["tracks"][0] == {"no": 1, "title": "ただいま～", "duration": "03:04"}
    assert r["tracks"][8]["duration"] == "09:10" and r["runtime"] == "59:20"
    assert r["illustrator"] == "カズアキ" and r["scenario"] == "ハヤカワ蒔栗"
    assert r["credits"] == [{"role": "BGM", "name": "浅野五朗"}] and r["price_jpy"] == 2420
    assert r["synopsis"].startswith("【ストーリー】\nヨルは ひつじで いいユメを") and "Track09" in r["synopsis"]
    assert "CV.木村良平" in r["characters"] and "-----" not in r["characters"]
    assert pk.is_wanted(r)

def test_build_skips_tracks_and_other_genres():
    other = PAGE.replace(" BLCD ", " 音楽 ")
    track = "<html><body><h1 class='item_detail_info_title'>T1 第1話</h1></body></html>"
    pages = {90996: PAGE, 64271: track, 64273: track, 80000: other, 70000: PAGE.replace("90996", "70000").replace("10477", "999")}
    fetched, series_pages = [], []
    src = pk.PokedoraSource()
    src.live_up = lambda: False
    src.cooldown = 0
    def archived(prog, log=None):
        prog["cdx_complete"] = True
        return {90996, 80000, 64275, 64273, 64271}
    src.archived_product_ids = archived
    src.seed_ids = lambda log=None: ({70000}, {"999"})
    limited = {90996: 1}       # first fetch is rate-limited: must be retried, not marked missing
    def page(path, live, delay=None, patient=True):
        if path.startswith("/tags/"):
            series_pages.append(path)
            return '<a href="/products/detail.php?product_id=55555">x</a>' if "tag_id=10477" in path else ""
        pid = int(path.split("=")[-1]); fetched.append(pid)
        if limited.get(pid):
            limited[pid] -= 1
            raise pk.RateLimited("busy")
        if pid not in pages: raise SourceError("missing")
        return pages[pid]
    src.page = page
    cat = catalogs.Catalog("pokedora")
    src.build_catalog(cat, log=lambda *a: None)
    assert sorted(cat.records) == ["70000", "90996"], sorted(cat.records)
    assert 64271 not in fetched and 64273 not in fetched     # tracks skipped without a fetch
    assert fetched.count(90996) == 2 and 55555 in fetched    # retried; found via its series page
    assert set(cat.series) == {"10477", "999"} and len(series_pages) == 2
    assert cat.data["complete"]
    assert os.path.exists(src._cache_path(90996)) and not os.path.exists(src._cache_path(55555))
    res = src.search("抱いてやる")
    assert res["series"] and res["releases"]
    assert src.fetch_url("https://pokedora.com/products/detail.php?product_id=90996")["releases"][0]["label"] == "Ginger Records"

def test_stop_ends_a_rate_limit_wait():
    import threading, time
    src = pk.PokedoraSource()
    src.live_up = lambda: False
    src.delay, src.cooldown = 0, 600
    src.archived_product_ids = lambda prog, log=None: (prog.update(cdx_complete=True), {1})[1]
    src.seed_ids = lambda log=None: (set(), set())
    def busy(path, live, delay=None, patient=True):
        raise pk.RateLimited("busy")
    src.page = busy
    stop = threading.Event()
    src.stop_check = stop.is_set
    threading.Timer(0.3, stop.set).start()
    t = time.time()
    try:
        src.build_catalog(catalogs.Catalog("pokedora_stop"), log=lambda *a: None)
        assert False, "should have stopped"
    except KeyboardInterrupt:
        pass
    assert time.time() - t < 3

def test_catalog_is_permanent():
    cat = catalogs.Catalog.open_for_build("perm")
    cat.put(1, {"title": "A"}); cat.put(2, {"title": "B"}); cat.save()
    # a "start over" build and a save of a catalog that no longer holds a CD must not delete it
    fresh = catalogs.Catalog.open_for_build("perm", fresh=True)
    assert sorted(fresh.records) == ["1", "2"] and fresh.progress == {}
    empty = catalogs.Catalog("perm"); empty.put(3, {"title": "C"}); empty.save()
    assert sorted(catalogs.Catalog.load("perm").records) == ["1", "2", "3"]
    assert os.path.exists(catalogs.db_path())

def test_describe():
    r = pk.parse_product(PAGE, 90996)
    assert pk.describe(r) == "#90996 「ドラマCD「そんなに言うなら抱いてやる」」 · BLCD · CV 佐藤拓也、寺島拓篤、益山武明 · 3 tracks"

if __name__ == "__main__":
    test_parse(); test_parse_situation_cd(); test_build_skips_tracks_and_other_genres(); test_stop_ends_a_rate_limit_wait(); test_catalog_is_permanent(); test_describe(); print("OK")
