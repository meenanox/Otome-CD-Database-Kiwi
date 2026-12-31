import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
from core import catalogs
catalogs.CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")
import importers.rejet as rj
from importers.base import SourceError
rj.SCRAPE_FILE = os.path.join(db.DATA_DIR, "no_scrape.json")      # tests use their own scrape
rj.WORKS_FILE = os.path.join(db.DATA_DIR, "no_works.json")

def test_build_is_offline():
    """The build loads only the tracker and the scrape — it never touches the web."""
    import json
    import requests
    works = {"scraped": "2026-09-19", "series": {"ディア♥ヴォーカリスト": {"catId": 51, "url": "https://rejet.jp/works/?cat=51",
        "expected": 1, "items": [{"type": "CD", "title": "ディア♥ヴォーカリスト ENTRY No.99 CV.KENN＆CV.鈴木裕斗",
                                  "release": "2013年1月23日", "iso": "2013-01-23", "image": "http://rejet.jp/x.jpg"}]}}}
    path = os.path.join(db.DATA_DIR, "works_offline.json")
    json.dump(works, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    old, real_get = rj.WORKS_FILE, requests.Session.request
    rj.WORKS_FILE = path
    requests.Session.request = lambda *a, **k: (_ for _ in ()).throw(AssertionError("went online"))
    try:
        cat = catalogs.Catalog("rejet")
        cat.put("w", {"source": "rejet", "source_id": "w", "title": "x", "series_id": "1",
                      "cover_alt_urls": ["https://web.archive.org/web/2026im_/https://rejet.jp/y.jpg"]})
        src = rj.RejetSource()
        src.build_catalog(cat, log=lambda *a: None)
        assert cat.data["complete"] and len(cat.series_records("51")) == 1
        r = cat.series_records("51")[0]
        assert r["cover_url"] == "https://rejet.jp/x.jpg" and "cover_alt_urls" not in r
        assert "cover_alt_urls" not in cat.get("w")                     # old Wayback copies dropped
        assert src.search("鈴木裕斗")["releases"]
    finally:
        rj.WORKS_FILE, requests.Session.request = old, real_get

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
    site = rj.works_records({"series": {"ディア♥ヴォーカリスト": {"catId": 51, "items": [
        {"type": "CD", "title": "ディア♥ヴォーカリスト Evolve ENTRY No.1 CV.斉藤壮馬", "iso": "2024-08-28",
         "image": "https://rejet.jp/works/wp-content/uploads/a.jpg"}]}}})[0]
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
        src.build_catalog(cat2, log=lambda *a: None)
        assert len(cat2.records) == 2 and src.search("鈴木裕斗")["releases"]
    finally:
        rj.SCRAPE_FILE = old

def test_seed_from_works():
    """The tracker's rejet.jp/works copy: CDs only, with covers and blurbs; it upgrades the scrape's
    copy of the same CD (even under a name: id), and a series it has complete isn't read again."""
    import json
    works = {"scraped": "2026-09-19", "alias": {"ディア♥ヴォーカリストX": "ディア♥ヴォーカリスト"}, "series": {
        "ディア♥ヴォーカリスト": {"catId": 51, "url": "https://rejet.jp/works/?cat=51", "expected": 2, "items": [
            {"key": "a", "type": "CD", "title": "ディア♥ヴォーカリスト ENTRY No.99 CV.KENN＆CV.鈴木裕斗",
             "release": "2013年1月23日", "iso": "2013-01-23", "price": "1,500（＋税）",
             "image": "http://rejet.jp/works/wp-content/uploads/x.jpg", "site": "http://rejetweb.jp/dv/",
             "summary": "R18 ではない普通の紹介文"},
            {"key": "b", "type": "PSVita", "title": "ディア♥ヴォーカリスト ゲーム", "release": "", "iso": "",
             "price": "", "image": "", "site": "", "summary": ""}]},
        "Overnightz": {"catId": None, "url": "https://rejetweb.jp/overnightz/", "expected": 3, "items": [
            {"key": "c", "type": "CD", "title": "BLACKBOXCD「OVERNIGHTZ」case.I 鷹司アオ（CV.小野友樹）",
             "release": "2025年10月22日", "iso": "2025-10-22", "price": "", "image": "", "site": "", "summary": ""}]}}}
    path = os.path.join(db.DATA_DIR, "works.json")
    json.dump(works, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    cat = catalogs.Catalog("rejet")
    cat.put("old", {"source": "rejet", "source_id": "old", "series_id": "name:x", "series": "x",
                    "title": "ディア♥ヴォーカリスト ENTRY No.99 CV.KENN&CV.鈴木裕斗", "release_date": "2013-01-23"})
    assert rj.seed_from_works(cat, path) == 1 and len(cat.records) == 2
    r = cat.get("old")                                                  # upgraded in place
    assert r["series_id"] == "51" and r["cover_url"] == "https://rejet.jp/works/wp-content/uploads/x.jpg"
    assert r["synopsis"] and r["price"] and r["links"][0]["url"] == "http://rejetweb.jp/dv/"
    assert [v["name"] for v in r["voice_actors"]] == ["KENN", "鈴木裕斗"]
    o = next(x for x in cat.records.values() if x["series"] == "Overnightz")
    assert o["series_id"] == "name:overnightz" and "cover_url" not in o
    p = cat.progress
    assert p["series_list"]["51"] == "ディア♥ヴォーカリスト" and p["series_done"] == {"51": 1}
    assert p["series_alias"] and "name:overnightz" not in p["series_list"]
    assert rj.seed_from_works(cat, path) == 0                           # loading again adds nothing
    raw = [{"series": "ディア♥ヴォーカリストX", "status": "Need collection", "category": "Drama CD series", "entries": [
        {"title": "ディア♥ヴォーカリスト Evolve ENTRY No.1 CV.斉藤 壮馬", "release": "2024年08月28日",
         "productType": "CD", "officialSeries": "ディア♥ヴォーカリストX", "source": "https://rejet.jp/works/?s=x"}]}]
    spath = os.path.join(db.DATA_DIR, "scrape2.json")
    json.dump(raw, open(spath, "w", encoding="utf-8"), ensure_ascii=False)
    assert rj.seed_from_scrape(cat, spath) == 1                         # alias puts it in series 51
    assert next(x for x in cat.records.values() if "Evolve" in x["title"])["series_id"] == "51"

if __name__ == "__main__":
    test_build_is_offline(); test_seed_from_scrape(); test_seed_from_works(); print("OK")
