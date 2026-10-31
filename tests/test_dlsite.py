import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from importers.base import SourceError
from importers.dlsite import DLsiteSource, find_codes, parse_page, parse_work

FX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return json.load(f) if name.endswith(".json") else f.read()


def test_codes():
    assert find_codes("[RJ01000419] 心装【真相】譚 (WAV) / rj01000419") == ["RJ01000419"]
    assert find_codes("https://www.dlsite.com/bl/work/=/product_id/RJ054136.html") == ["RJ054136"]
    assert find_codes("BJ123456 and VJ01234567, RE123456") == ["BJ123456", "VJ01234567", "RE123456"]
    assert find_codes("ARJ0123456 RJ12345 RJ123456789 KDSD-00881") == []


def test_parse_bl():
    page = parse_page(load("dlsite_RJ01000419.html"))
    assert len(page["tracks"]) == 4 and page["tracks"][0] == {"no": 1, "title": "ニジョウ×ユニ『経験済』", "duration": "12:35"}
    assert page["cast"]["小林裕介"] == "ユニ" and page["cast"]["大河元気"] == "コノエ アキラ/近衛暁"
    assert page["synopsis"].startswith("『情緒が破壊されるBLゲーム』") and "\n" in page["synopsis"]
    r = parse_work(load("dlsite_RJ01000419.json"), page)
    assert r["source"] == "dlsite" and r["source_id"] == r["catalog_no"] == "RJ01000419"
    assert r["label"] == "B-cluster" and r["release_date"] == "2022-12-30"
    assert r["series"] == "Re;quartz" and r["series_id"] == "bl:SRI0000027931"
    assert r["tags"] == ["BL", "All-Ages"] and r["cd_type"] == "Drama CD"
    assert r["scenario"] == "ゆきみなべ" and r["illustrator"] == "鼻"
    assert [v["name"] for v in r["voice_actors"]] == ["小林裕介", "水中雅章", "酒井広大", "森川智之", "大河元気"]
    assert r["voice_actors"][0]["character"] == "ユニ" and r["voice_actors"][4]["character"] == "コノエ アキラ/近衛暁"
    assert r["cover_url"] == "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01001000/RJ01000419_img_main.jpg"
    assert r["source_url"].endswith("/bl/work/=/product_id/RJ01000419.html")
    assert r["links"][0]["note"] == "RJ01000419"
    return r


def test_parse_api_only():
    r = parse_work(load("dlsite_RJ01654343.json"))      # no page fetched: still a usable record
    assert r["tags"] == ["Otome", "All-Ages"] and r["label"] == "Cone and Dome"
    assert r["series"] == "UNDER:DOLL" and r["series_id"] == "girls:" + load("dlsite_RJ01654343.json")["title_id"]
    assert [v["name"] for v in r["voice_actors"]] == ["凛星凛", "六条銀"] and r["voice_actors"][0]["character"] is None
    assert r["release_date"] == "2026-07-10" and r["synopsis"].startswith("メン地下アイドル")
    assert "tracks" not in r


class Fake(DLsiteSource):
    """DLsite answering from the saved fixtures."""
    def __init__(self):
        super().__init__()
        self.urls = []

    def get(self, url, **kw):
        self.urls.append(url)
        class R:
            pass
        r = R()
        if "product.json" in url:
            code = url.rsplit("workno=", 1)[1]
            r.json = lambda: [load(f"dlsite_{code}.json")]
        elif "/work/=/product_id/RJ01000419" in url:
            r.text = load("dlsite_RJ01000419.html")
        elif "/fsr/" in url:
            r.text = '<li data-list_item_product_id="RJ01000419" class="x"></li><li data-list_item_product_id="RJ150892"></li>' \
                     '<li data-list_item_product_id="RJ01000419"></li>'
        else:
            raise SourceError("not found")
        return r


def test_source():
    s = Fake()
    assert s.handles_url("https://www.dlsite.com/bl/work/=/product_id/RJ01000419.html") and not s.handles_url("https://rukoji.com/x")
    got = s.fetch_url("https://www.dlsite.com/bl/work/=/product_id/RJ01000419.html")
    assert got["kind"] == "release" and got["releases"][0]["tracks"][1]["title"] == "マナ×ユニ『夜迷いごと』"
    try:
        s.fetch_url("https://www.dlsite.com/girls/work/=/product_id/RJ150892.html")
        assert False, "manga should be refused"
    except SourceError as e:
        assert "not an audio work" in str(e)
    try:
        s.fetch_url("https://www.dlsite.com/girls/")
        assert False
    except SourceError:
        pass
    res = s.search("Re;quartz 零度")           # space becomes '+', never '%20' (DLsite's firewall 403s it)
    keyword_urls = [u for u in s.urls if "/keyword/" in u]
    assert keyword_urls and all("%20" not in u and "Re%3Bquartz+%E9%9B%B6" in u for u in keyword_urls)
    assert [r["source_id"] for r in res["releases"]] == ["RJ01000419"]           # manga hit dropped, duplicate id merged
    assert res["series"][0]["id"] == "bl:SRI0000027931"
    before = len(s.urls)
    by_code = s.search("RJ01000419")                                              # a code skips the keyword search
    assert by_code["releases"][0]["title_jp"].startswith("心装")
    assert not [u for u in s.urls[before:] if "/keyword/" in u]
    info, recs = s.series_releases("bl:SRI0000027931")
    assert info["name"] == "Re;quartz" and info["count"] == 1
    for bad in ("SRI0000027931", "bl:../x", "evil:SRI1"):
        try:
            s.series_releases(bad)
            assert False
        except SourceError:
            pass


def test_library_matching():
    import db
    tmp = tempfile.mkdtemp()
    db.DB_PATH = os.path.join(tmp, "t.db")
    db.COVERS_DIR = os.path.join(tmp, "covers")
    db._con = None
    rec = test_parse_bl()
    a = db.insert_cd({"title": "Hibiki post", "links": [{"label": "DL", "url": "https://www.dlsite.com/bl/work/=/product_id/RJ01000419.html", "url_": 1}],
                      "source": "hibiki", "source_id": "77"})
    b = db.insert_cd({"title": "Other", "catalog_no": "RJ0100041", "source": "x", "source_id": "1"})
    c = db.insert_cd({"title": "Unrelated", "source": "x", "source_id": "2"})
    assert db.find_existing(rec) == a                                       # code inside another source's link
    assert db.find_existing({"title": "Folder", "catalog_no": "RJ0100041"}) == b       # RJ0100041 isn't RJ01000419
    other = {"title": "Different title", "links": [{"url": "https://www.dlsite.com/girls/work/=/product_id/RJ01000419.html"}]}
    assert db.find_existing(other) == a                                     # any storefront, any title
    assert db.find_existing({"title": "Nothing", "links": [{"url": "https://example.com/RJ99999999"}]}) is None
    db.update_cd(a, {"source": "dlsite", "source_id": "RJ01000419", "catalog_no": "RJ01000419"})
    assert db.find_existing({"source": "dlsite", "source_id": "RJ01000419", "title": "zzz"}) == a
    assert c


if __name__ == "__main__":
    test_codes(); test_parse_bl(); test_parse_api_only(); test_source(); test_library_matching()
    print("OK")
