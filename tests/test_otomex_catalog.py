"""Catalog builder against a fake Wayback Machine built from real page markup."""
import os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
from core import catalogs
catalogs.CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")
import importers.otomex as ox
from importers.base import SourceError

FX = os.path.join(os.path.dirname(__file__), "fixtures")
read = lambda n: open(os.path.join(FX, n), encoding="utf-8").read()
LIST1, INDEX, CD = read("otomex_list_type1.html"), read("otomex_series_index.html"), read("otomex_cd_1050.html")
calls = []

def fake(self, path, delay=None, patient=False):
    calls.append(path)
    if path == "/cd/list/all/type1":
        return LIST1
    if path == "/cd/list/all/type1?pageID=2":
        raise SourceError("The Wayback Machine has no copy")          # an unarchived page
    if path == "/cd/list/all/type2":
        return LIST1.replace("全23件", "全1件").replace("type-otome", "type-bl").split('<div class="datail"> <div class="image"><a href="http://otomex.net/cd/3112">')[0] \
            .replace("/cd/769", "/cd/5000").replace("肉食男子に恋をする", "BLテスト") + "</div></body></html>"
    if path == "/cd/list/all/type3":
        raise SourceError("none")
    if path == "/cd/series":
        return INDEX
    if path == "/cd/series/176":
        return '<div class="pager">全2件</div>' + LIST1.split('<div class="game-list-box">')[1].split('<div class="datail"> <div class="image"><a href="http://otomex.net/cd/769">')[0] \
            + '<div class="datail"><div class="image"><a href="http://otomex.net/cd/1051"><img src="http://otomex.net/images/no-image-m.gif"></a></div><div class="text"><div class="datail-category"><span class="type-otome">乙女向けドラマCD</span></div><h4><a href="http://otomex.net/cd/1051">男遊郭の秘めたる遊戯 第三弾 銀朱の交</a></h4><p>メーカー：D3 PUBLISHER<br>発売日：2013年11月13日</p></div></div>' \
            + LIST1.split('<div class="game-list-box">')[1].split('<a href="http://otomex.net/cd/1050">')[0][-0:] [:0] \
            + '<div class="datail"><div class="image"><a href="http://otomex.net/cd/1050"><img src="x"></a></div><div class="text"><h4><a href="http://otomex.net/cd/1050">男遊郭の秘めたる遊戯 第二弾 黒曜の情（こくようのじょう）</a></h4></div></div>'
    if path.startswith("/cd/series/"):
        return "<div></div>"
    if path == "/cd/7777":
        return CD.replace("1050", "7777").replace("第二弾 黒曜の情（こくようのじょう）", "第九弾 テスト")
    if path == "/cd/1050":
        return CD
    raise SourceError("none")

ox.OtomexArchiveSource.wayback = fake
src = ox.OtomexArchiveSource()
src.archived_ids = lambda live=False: [769, 1050, 3112, 7777] if live else ox.OtomexArchiveSource.archived_ids(src)

def test_build():
    cat = catalogs.Catalog("otomex")
    log = []
    src.build_catalog(cat, details=False, log=lambda *a: log.append(a))
    r = cat.get("1050")
    assert r["series"] == "男遊郭" and r["series_id"] == "176" and r["series_order"] == 2
    assert r["cover_url"].endswith("611UqKrhMpL.jpg") and r["release_date"] == "2013-11-13"
    assert r["cd_type"] == "Situation CD" and [v["name"] for v in r["voice_actors"]] == ["置鮎龍太郎", "野島健児"]
    assert "cover_url" not in cat.get("769")                    # no image → skipped, rest kept
    assert cat.get("769")["label"] == "epicaria（エピカリア）" and "release_date" not in cat.get("769")
    assert cat.get("3112")["tags"] == ["Otome", "Adult"]
    assert cat.get("5000")["tags"] == ["BL"]
    assert cat.get("1051")["series_id"] == "176"                 # only known from the series page
    assert cat.get("7777")["_detailed"]                          # gap filled from its CD page
    assert cat.progress["pages"]["type1:2"] == "missing"
    assert cat.data["complete"]
    # resume: nothing fetched again
    calls.clear()
    cat2 = catalogs.Catalog.load("otomex")
    src.build_catalog(cat2, details=False, log=lambda *a: None)
    assert calls == ["/cd/list/all/type3"], calls               # only the failed list is retried
    # details phase adds characters
    src.build_catalog(cat2, details=True, log=lambda *a: None)
    assert catalogs.Catalog.load("otomex").get("1050")["voice_actors"][0]["character"] == "神楽"

def test_source_uses_catalog():
    calls.clear()
    res = src.search("男遊郭")
    assert [s["name"] for s in res["series"]] == ["男遊郭"] and res["series"][0]["count"] == 3
    assert any(r["source_id"] == "1050" for r in res["releases"])
    assert src.search("黒井勇")["releases"][0]["source_id"] == "3112"
    info, recs = src.series_releases("176")
    assert [r["series_order"] for r in recs] == [2, 3, 9] or [r["series_order"] for r in recs][:2] == [2, 3]
    assert src.fetch_url("http://otomex.net/cd/769")["releases"][0]["title"] == "肉食男子に恋をする"
    assert calls == [], calls                                    # all served locally

if __name__ == "__main__":
    test_build(); test_source_uses_catalog(); print("OK")
