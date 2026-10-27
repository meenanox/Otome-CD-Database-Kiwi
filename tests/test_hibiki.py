"""HIBIKIFORUM converter, with entries shaped like the real scrape."""
import os, sys, tempfile, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db
db.DATA_DIR = tempfile.mkdtemp()
import catalogs
catalogs.CATALOG_DIR = os.path.join(db.DATA_DIR, "catalogs")
from importers.hibiki import convert, HibikiForumSource

def cd(title, kanji="", prev="", nxt="", **kw):
    base = {"title": title, "url": "https://hibikiforum.net/index.php?title=" + title.replace(" ", "_"),
            "categories": ["BLCD"], "title_romaji": title, "title_kanji": kanji, "cd_type": "BLCD",
            "company": "MOVIC / Movic / ムービック", "release_date": "2011/04/06", "catalog_number": "MACY-2916",
            "synopsis": "story", "cast": [{"role_type": None, "character": "三条啓介", "seiyuu_romaji": "Takahashi Hiroki", "seiyuu_kanji": "高橋広樹"}],
            "tracklist": ["「1円の男」 人探しの依頼", "|-|wiki junk=", "Disc: 1"],
            "tokuten": [{"type": "Talk", "source": "Mail Order", "kanji": "通販特典", "cast": "Takahashi Hiroki", "runtime": "15:50"},
                        {"type": "", "source": "", "kanji": "", "cast": "", "runtime": ""}],
            "image_url": "https://hibikiforum.net/images/a/a8/x.jpg", "image_width": 400, "image_height": 400,
            "extra": {"Prev CD": prev, "Next CD": nxt}}
    base.update(kw)
    return base

RAW = {"source": "https://hibikiforum.net", "scraped_at": "2026-10-27", "cds": [
    cd("Ameiro Paradox", "飴色パラドックス", nxt="Ameiro Paradox 2"),
    cd("Ameiro Paradox 2", prev="Ameiro Paradox", nxt="Leopard Hakusho 1"),       # chain jumps series
    cd("Leopard Hakusho 1", prev="Ameiro Paradox 2", nxt="Leopard Hakusho 2"),
    cd("Leopard Hakusho 2", prev="Leopard Hakusho 1"),
    cd("BL Karuta", categories=["Situation CD", "R-18"], cd_type="Situation CD", genre="* '''Dummy-Head Mic:'''",
       dummy_head_mic="* '''Company:''' Bunendo Corporation 文苑堂", company="", image_url="", catalog_number="",
       release_date="2009/12", company_fixed=None),
    cd("Tiny", image_width=40, image_height=40, company="Team Entertainment ティームエンタテインメント"),
]}

def test_convert():
    d = convert(RAW); r = d["records"]
    a = r["Ameiro_Paradox"]
    assert a["title_jp"] == "飴色パラドックス" and a["label"] == "MOVIC" and a["tags"] == ["BL"]
    assert a["release_date"] == "2011-04-06" and a["catalog_no"] == "MACY-2916"
    assert a["voice_actors"] == [{"name": "Takahashi Hiroki", "name_jp": "高橋広樹", "character": "三条啓介"}]
    assert [t["title"] for t in a["tracks"]] == ["「1円の男」 人探しの依頼"]
    assert a["bonuses"] == [{"store": "通販特典", "items": ["Talk (Takahashi Hiroki) 15:50"]}]
    assert a["series"] == "Ameiro Paradox" and r["Ameiro_Paradox_2"]["series_order"] == 2
    assert r["Leopard_Hakusho_1"]["series"] == "Leopard Hakusho"            # not merged into Ameiro
    k = r["BL_Karuta"]
    assert k["label"] == "Bunendo Corporation" and k["tags"] == ["Otome", "Adult"] and k["cd_type"] == "Situation CD"
    assert k["release_date"] == "2009-12" and "cover_url" not in k
    assert "cover_url" not in r["Tiny"] and r["Tiny"]["label"] == "Team Entertainment"

def test_source_reads_raw_file():
    os.makedirs(os.path.join(db.DATA_DIR, "catalogs"), exist_ok=True)
    with open(os.path.join(db.DATA_DIR, "catalogs", "hibikiforum_all_cds.json"), "w", encoding="utf-8") as f:
        json.dump(RAW, f)
    src = HibikiForumSource()
    res = src.search("Leopard")
    assert res["series"][0]["name"] == "Leopard Hakusho" and len(res["releases"]) == 2
    assert src.fetch_url("https://hibikiforum.net/index.php?title=BL_Karuta")["releases"][0]["title"] == "BL Karuta"
    assert os.path.exists(catalogs.path_for("hibiki"))

if __name__ == "__main__":
    test_convert(); test_source_reads_raw_file(); print("OK")
