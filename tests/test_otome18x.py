"""女性向けシチュエーションCD Wiki: page parsing, the catalog build, and matching CDs by store id."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import catalogs, store_ids
catalogs.CATALOG_DIR = os.path.join(d, "catalogs")
import importers.otome18x as wiki

FX = os.path.join(os.path.dirname(__file__), "fixtures")
read = lambda n: open(os.path.join(FX, n), encoding="utf-8").read()
STELLAR, AISHU, PET, SERIES, VA = (read(f"otome18x_{n}.txt") for n in ("stellar", "aishu", "pet", "series", "va"))
STELLAR_PAGE = "Stellar Calendar(ステカレ) ～Back cover Story～"


def test_parse_page():
    r = wiki.parse_page(STELLAR, STELLAR_PAGE)
    assert r["title"] == STELLAR_PAGE and r["release_date"] == "2026-03-31" and r["label"] == "ラミナプラネット"
    assert r["scenario"] == "卯木悠里" and r["illustrator"] == "kz" and r["runtime"] == "75:47"
    assert {"role": "Producer", "name": "なかむらさちよ"} in r["credits"]
    assert {"role": "Director", "name": "よろず"} in r["credits"]
    assert r["voice_actors"] == [{"name": "平井達矢", "name_jp": "平井達矢", "character": None}]
    assert [t["title"] for t in r["tracks"]][:2] == ["Confession Time - Syun -", "Date Time - Syun -"]
    assert len(r["tracks"]) == 7 and r["tracks"][6] == {"no": 7, "title": "After Episode", "duration": None}
    assert r["bonuses"] == [{"store": "ポケットドラマCD R(ポケドラR)", "items": ["ショートストーリー『俺だけの……』"]}]
    assert r["series"] == "Stellar Calendar(ステカレ)" and r["series_id"] == "Stellar Calendar(ステカレ) シリーズ"
    assert r["tags"] == ["Women's", "Adult"] and r["dummy_head"] is True
    assert r["ids"] == ["pokedora:133091"] and "cover_url" not in r      # pokedora covers aren't guessed
    assert r["synopsis"].startswith("日を刻む。") and "4年ぶりに帰国した旬" in r["synopsis"]
    assert r["characters"].startswith("旬（しゅん）") and "ヒロイン（あなた）" in r["characters"]
    assert "genres" not in r                                            # "-ジャンル：[[]]　[[]]" is empty

    r = wiki.parse_page(AISHU, "愛執の檻")
    assert r["release_date"] == "2017-07-21" and r["label"] == "chocolat blanc" and r["runtime"] == "69:53"
    assert r["ids"] == ["asin:B072BXT37M", "dlsite:RJ223122", "dlsite:RJ246384", "pokedora-r:1235"]
    assert r["cover_url"] == "https://img.dlsite.jp/modpub/images2/work/doujin/RJ224000/RJ223122_img_main.jpg"
    assert r["cover_alt_urls"][-1].startswith("https://m.media-amazon.com/images/P/B072BXT37M")
    assert "ヤンデレ" in r["genres"] and "大人のおもちゃ" in r["genres"]     # continuation lines count too
    assert any(t["key"] == "dlsite:316" for t in r["genre_tags"])        # matched to DLsite's genre list
    assert r["bonuses"][1] == {"store": "ステラワース", "items": ["特典CD「玩具」(18:48)"]}
    assert not any(c["role"] == "Director" for c in r.get("credits", []))   # "D：[[]]" is blank

    r = wiki.parse_page(PET, "愛玩ペットの発情期 ～ウサ彼・ハム彼～")
    assert [(v["name"], v["character"]) for v in r["voice_actors"]] == \
        [("どっこいしょーいち", "ウサギ/リク"), ("風見トーリ", "ハムスター/ソウスケ")]
    assert "scenario" not in r and r["illustrator"] == "桐都"            # "シナリオ：？" is unknown
    assert "runtime" not in r                                            # "00:00"
    assert r["label"] == "ポケットドラマCD R" and r["series"] == "ペット"

    assert wiki.parse_page(VA, "平井達矢") is None                       # a voice actor's page


def test_page_helpers():
    titles, desc = wiki.parse_series_page(SERIES)
    assert titles[0] == "Stellar Calendar(ステカレ) ～April Story～" and titles[-1] == STELLAR_PAGE
    assert len(titles) == 11 and not any("November" in t for t in titles)   # commented-out lines skipped
    assert desc and "カフェ" in desc
    assert wiki.page_name(wiki.page_url(STELLAR_PAGE)) == STELLAR_PAGE
    assert wiki.page_name("https://wikiwiki.jp/otome18x/::cmd/source?page=%E6%84%9B%E5%9F%B7%E3%81%AE%E6%AA%BB") == "愛執の檻"
    assert wiki.page_name("https://example.com/otome18x/x") is None
    assert wiki.page_links("-[[a]] [[b>c]] [[x>https://e.com]] [[#top]] [[検索:2025/]]") == ["a", "c"]
    lst = '<a href="/otome18x/::cmd/list">一覧</a><a href="/otome18x/%E6%84%9B%E5%9F%B7%E3%81%AE%E6%AA%BB">愛執の檻</a>' \
          '<a href="https://wikiwiki.jp/otome18x/FrontPage">top</a>'
    assert wiki.parse_page_list(lst) == ["愛執の檻", "FrontPage"]


def test_store_ids():
    assert store_ids.of({"source": "pokedora", "source_id": "133091"}) == {"pokedora:133091"}
    assert store_ids.of({"catalog_no": "rj223122"}) == {"dlsite:RJ223122"}
    assert store_ids.of({"links": [{"url": "https://www.dlsite.com/girls/work/=/product_id/RJ01490772.html"},
                                   {"url": "https://www.dmm.co.jp/dc/doujin/-/detail/=/cid=d_123456/"},
                                   {"url": "https://www.amazon.co.jp/dp/B072BXT37M"}]}) == \
        {"dlsite:RJ01490772", "fanza:d_123456", "asin:B072BXT37M"}
    assert store_ids.from_text("[RJ223122] 愛執の檻") == {"dlsite:RJ223122"}
    assert store_ids.from_text("KDSD-00881") == set()


PAGES = {"愛執の檻": AISHU, STELLAR_PAGE: STELLAR, "Stellar Calendar(ステカレ) シリーズ": SERIES, "平井達矢": VA,
         "声優　は行": "[[平井達矢]]\n[[ひ]]", "ブランド": "[[ラミナプラネット]]"}
LIST = "".join(f'<a href="/otome18x/{wiki.quote(p)}">{p}</a>' for p in
               ["FrontPage", "愛執の檻", "平井達矢", "ラミナプラネット", "Stellar Calendar(ステカレ) シリーズ",
                STELLAR_PAGE, "発売予定2026", "消えたページ"])
calls = []


def fake_source(self, page, delay=None, patient=False):
    calls.append(page)
    return PAGES.get(page, "" if page.startswith(("声優", "シナリオ", "プロデューサー", "ディレクター", "イラスト", "ジャンル"))
                     else None)


def fake_fetch(self, url, delay=None, patient=False):
    calls.append(url)
    assert url.endswith("::cmd/list"), url
    return LIST


wiki.Otome18xSource.source_of = fake_source
wiki.Otome18xSource.fetch = fake_fetch
src = wiki.Otome18xSource()


def test_build_and_search():
    db.insert_cd({"title": "愛執の檻", "voice_actors": [{"name": "黒井勇"}]})     # read first: it's in the library
    cat = catalogs.Catalog.open_for_build("otome18x")
    src.build_catalog(cat, log=lambda *a: None)
    pages = cat.progress["pages"]
    assert "平井達矢" not in pages and "ラミナプラネット" not in pages      # people and labels never read
    assert "FrontPage" not in pages and "発売予定2026" not in pages
    assert pages["愛執の檻"] == "cd" and pages[STELLAR_PAGE] == "cd" and pages["消えたページ"] == "missing"
    assert pages["Stellar Calendar(ステカレ) シリーズ"] == "series"
    read_pages = [c for c in calls if c in pages]
    assert read_pages[0] == "愛執の檻", read_pages           # the library's CD goes first, then the series
    r = cat.get(STELLAR_PAGE)
    assert r["series_id"] == "Stellar Calendar(ステカレ) シリーズ" and r["series_order"] == 11
    assert cat.data["complete"]

    calls.clear()
    res = src.search("ステカレ")
    assert [s["name"] for s in res["series"]] == ["Stellar Calendar(ステカレ)"]
    assert res["releases"][0]["source_id"] == STELLAR_PAGE
    assert src.search("RJ223122")["releases"][0]["source_id"] == "愛執の檻"    # by its DLsite code
    assert src.fetch_url(wiki.page_url("愛執の檻"))["releases"][0]["title"] == "愛執の檻"
    assert src.fetch_url(wiki.page_url("Stellar Calendar(ステカレ) シリーズ"))["kind"] == "series"
    assert calls == [], calls                                # all served from the catalog
    assert src.check() == "Local catalog has 2 CDs"


def test_match_by_pokedora_id():
    """A library CD bought on pokedora is matched by its product id, though its title is in English."""
    from scanning import scanner
    from meta import metadata
    cd_id = db.insert_cd({"title": "Back cover Story (Syun)", "source": "pokedora", "source_id": "133091",
                          "links": [{"label": "pokedora", "url": "https://pokedora.com/products/detail.php?product_id=133091"}]})
    cd = db.get_cd(cd_id)
    pool = scanner.Pool()
    ranked, conf = metadata.candidates_for(cd, pool, online=False, notes={})
    assert ranked and ranked[0][2]["record"]["source_id"] == STELLAR_PAGE, ranked
    assert "pokedora no." in ranked[0][1] and conf in ("sure", "maybe"), (ranked[0][1], conf)


if __name__ == "__main__":
    test_parse_page(); test_page_helpers(); test_store_ids(); test_build_and_search(); test_match_by_pokedora_id()
    print("OK")
