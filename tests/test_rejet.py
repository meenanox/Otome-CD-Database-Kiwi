import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
from core import catalogs
catalogs.CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")
import importers.rejet as rj
from importers.base import SourceError
rj.SCRAPE_FILE = os.path.join(db.DATA_DIR, "no_scrape.json")      # tests use their own scrape

PAGE = open(os.path.join(os.path.dirname(__file__), "fixtures", "rejet_cat51.html"), encoding="utf-8").read()

def test_parse():
    assert rj.parse_series_options(PAGE) == {"6": "DIABOLIK LOVERS", "51": "ディア♥ヴォーカリスト", "25": "剣が君"}
    total, recs, n = rj.parse_works_page(PAGE, "51", "ディア♥ヴォーカリスト")
    assert total == 8 and n == 3 and len(recs) == 2            # the PSVita game is skipped
    a, b = recs
    assert a["release_date"] == "2024-08-28" and a["series"] == "ディア♥ヴォーカリスト" and a["series_id"] == "51"
    assert a["format"] == "CD" and a["label"] == "Rejet" and a["tags"] == ["Otome"]
    assert a["cover_url"].endswith("DV配信用ジャケット④.jpg") and a["links"][0]["url"] == "https://rejetweb.jp/dearvo_h/"
    assert a["synopsis"].startswith("カレらの誰もが")
    assert b["format"] == "配信" and b["voice_actors"][0]["name"] == "斉藤壮馬" and "Adult" in b["tags"]
    assert b["cover_url"].startswith("https://rejet.jp/")   # http upgraded
    assert a["source_id"] != b["source_id"] and len(a["source_id"]) == 12

def test_build():
    page2 = PAGE.replace("ENTRY No.4", "ENTRY No.3").replace("ENTRY No.6", "ENTRY No.5")
    pages = {"/works/?cat=51": PAGE, "/works/?cat=51&paged=2": page2, "/works/?cat=6": PAGE.replace("ENTRY", "DL ENTRY").replace("cat=51", "cat=6"),
             "/works/?cat=6&paged=3": page2.replace("ENTRY", "DL3 ENTRY").replace("cat=51", "cat=6")}     # cat=6 page 2 not archived
    src = rj.RejetSource()
    src.live_up = lambda: False
    def page(path, live, delay=None):
        if path not in pages: raise SourceError("missing")
        return pages[path]
    src.page = page
    cat = catalogs.Catalog("rejet")
    src.build_catalog(cat, log=lambda *a: None)
    assert len(cat.series_records("51")) == 4
    assert len(cat.series_records("6")) == 4                   # skipped the missing page 2, found page 3
    assert cat.series_records("25") == []
    assert src.search("斉藤壮馬")["releases"]
    assert src.search("ヴォーカリスト")["series"][0]["count"] == 4

def test_rate_limited_resume():
    """A refused fetch stops the build without marking the series done; the next run reads it.
    0s saved by older builds (failed fetches) are read again; real empty series are not."""
    src = rj.RejetSource()
    src.live_up = lambda: False
    calls, refuse = [], {"/works/?cat=25"}
    def page(path, live, delay=None):
        calls.append(path)
        if path in refuse:
            raise rj.RateLimited("the Wayback Machine keeps answering 429")
        if path == "/works/?cat=51":
            return PAGE
        raise SourceError("missing")
    src.page = page
    cat = catalogs.Catalog("rejet")
    cat.progress["series_list"] = {"6": "DIABOLIK LOVERS", "51": "ディア♥ヴォーカリスト", "25": "剣が君"}
    cat.progress["series_done"] = {"6": 0}                      # left by an old build: unknown
    try:
        src.build_catalog(cat, log=lambda *a: None)
        raise AssertionError("should have stopped")
    except SourceError as e:
        assert not isinstance(e, rj.RateLimited) and "1 series still to read" in str(e)
    p = cat.progress
    assert "25" not in p["series_done"] and not cat.data["complete"]
    assert p["series_done"]["51"] == 2 and p["series_empty"] == ["6"]      # 6 re-read: never archived
    calls.clear(); refuse.clear()
    src.build_catalog(cat, log=lambda *a: None)
    assert calls == ["/works/?cat=25"] and cat.data["complete"]           # 6 and 51 not read again
    assert p["series_empty"] == ["6", "25"]

def test_seed_from_scrape():
    """The friend's scrape fills the catalog offline; a CD already read from the site keeps its
    record and cover, and a later site read replaces the scrape's copy instead of adding a second."""
    import json
    raw = [{"series": "ディア♥ヴォーカリスト", "status": "Owned — unshared", "category": "Drama CD series", "entries": [
        {"title": "ディア♥ヴォーカリスト Evolve ENTRY No.1 CV.斉藤 壮馬", "release": "2024年08月28日",
         "productType": "CD", "officialSeries": "ディア♥ヴォーカリスト", "source": "https://rejet.jp/works/?s=x"},
        {"title": "ディア♥ヴォーカリスト ENTRY No.99 CV.KENN＆CV.鈴木裕斗", "release": "2013年01月23日",
         "productType": "CD", "officialSeries": "ディア♥ヴォーカリスト", "source": "https://rejet.jp/works/?s=x"}]},
           {"series": "剣が君", "status": "Need collection", "category": "Drama CD series", "entries": []}]
    path = os.path.join(db.DATA_DIR, "scrape.json")
    json.dump(raw, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    cat = catalogs.Catalog("rejet")
    cat.progress["series_list"] = {"51": "ディア♥ヴォーカリスト", "25": "剣が君"}
    site = rj.parse_works_page(PAGE, "51", "ディア♥ヴォーカリスト")[1][0]
    title = site["title"]
    raw[0]["entries"][0]["title"] = title.replace("♥", " ♥ ")          # same CD, spelled a little differently
    raw[0]["entries"][0]["release"] = "2024年8月28日"
    json.dump(raw, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    cat.put(site["source_id"], dict(site))
    assert rj.seed_from_scrape(cat, path) == 1 and len(cat.records) == 2
    assert cat.get(site["source_id"])["cover_url"] == site["cover_url"]
    assert cat.get(site["source_id"])["title"] == title
    new = next(r for r in cat.records.values() if "No.99" in r["title"])
    assert new["series_id"] == "51" and new["release_date"] == "2013-01-23" and "cover_url" not in new
    assert [v["name"] for v in new["voice_actors"]] == ["KENN", "鈴木裕斗"]
    assert rj.seed_from_scrape(cat, path) == 0                         # loading again adds nothing
    src = rj.RejetSource()
    rj.SCRAPE_FILE, old = path, rj.SCRAPE_FILE
    try:
        cat2 = catalogs.Catalog("rejet")
        cat2.progress["series_list"] = {"51": "ディア♥ヴォーカリスト"}
        src.live_up = lambda: (_ for _ in ()).throw(AssertionError("offline must not go online"))
        src.build_catalog(cat2, log=lambda *a: None, offline=True)
        assert len(cat2.records) == 2 and src.search("鈴木裕斗")["releases"]
    finally:
        rj.SCRAPE_FILE = old

if __name__ == "__main__":
    test_parse(); test_build(); test_rate_limited_resume(); test_seed_from_scrape(); print("OK")
