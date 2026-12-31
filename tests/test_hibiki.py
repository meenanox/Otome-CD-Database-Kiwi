"""HIBIKIFORUM converter, with entries shaped like the real scrape."""
import os, sys, tempfile, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
db.DATA_DIR = tempfile.mkdtemp()
db.ROOT = db.JSON_DIR = db.DATA_DIR                      # don't pick up the real hibikiforum*.json in the app folder
db.COVERS_DIR = os.path.join(db.DATA_DIR, "covers")
from core import catalogs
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
    cd("Kareshi Extras", english_translation="Boyfriend Extras", runtime="2 / 63:52 / ~62:00", genre="Comedy, Romance",
       based_on="Manga", mangaka="Monden Akiko / モンデンアキコ", author="Eniwa / 恵庭", dummy_head_mic="",
       producer="Okamoto Makiko 岡本真梨子（PONYCANYON）", theme_song="==Synopsis==", scenario_writer="Kuze",
       image_url="", catalog_number="EXTR-1",
       extra={"Dummy Head": "Yes/Part", "Scenarist 2": "Kuze", "Scenarist 3": "Kurono Hajika / 久礼野ハジカ"}),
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

def test_extra_fields():
    x = convert(RAW)["records"]["Kareshi_Extras"]
    assert x["title_en"] == "Boyfriend Extras" and x["runtime"] == "63:52 / ~62:00"
    assert x["genres"] == ["Comedy", "Romance"] and x["dummy_head"] is True
    assert x["original_work"] == "Manga" and x["original_author"] == "Monden Akiko"
    assert x["credits"] == [{"role": "Producer", "name": "Okamoto Makiko 岡本真梨子（PONYCANYON）"},
                            {"role": "Original author", "name": "Eniwa"},
                            {"role": "Scenario", "name": "Kurono Hajika"}]     # junk theme song, repeat scenarist dropped

def test_import_keeps_extra_fields():
    import sqlite3
    from core import library
    # a library made before these columns existed gets them added on start-up
    db.DB_PATH = os.path.join(db.DATA_DIR, "old.db")
    con = sqlite3.connect(db.DB_PATH)
    con.execute("CREATE TABLE cds (id INTEGER PRIMARY KEY, title TEXT NOT NULL, title_jp TEXT, title_en TEXT,"
                " release_date TEXT, catalog_no TEXT, jan TEXT, label TEXT, series TEXT, series_jp TEXT,"
                " series_order REAL, cd_type TEXT, scenario TEXT, illustrator TEXT, synopsis TEXT, characters TEXT,"
                " tracks TEXT DEFAULT '[]', bonuses TEXT DEFAULT '[]', links TEXT DEFAULT '[]', cover_url TEXT,"
                " cover_path TEXT, owned INTEGER DEFAULT 0, formats TEXT DEFAULT '[]', rating INTEGER DEFAULT 0,"
                " notes TEXT DEFAULT '', translations TEXT DEFAULT '{}', source TEXT, source_id TEXT, source_url TEXT,"
                " source_checked TEXT, added_at TEXT, updated_at TEXT, UNIQUE (source, source_id))")
    con.execute("INSERT INTO cds(title, catalog_no) VALUES ('Old CD', 'OLD-1')")
    con.commit(); con.close()
    db._con = None
    rec = HibikiForumSource._out(convert(RAW)["records"]["Kareshi_Extras"])
    action, cd_id = library.save_record(rec)
    got = db.get_cd(cd_id)
    assert action == "added" and got["title_en"] == "Boyfriend Extras" and got["runtime"] == "63:52 / ~62:00"
    assert got["genres"] == ["Comedy", "Romance"] and got["dummy_head"] == 1 and len(got["credits"]) == 3
    assert got["original_work"] == "Manga" and got["original_author"] == "Monden Akiko"
    assert db.get_cd(1)["title"] == "Old CD" and db.get_cd(1)["genres"] == []
    # your own English title is never replaced by a re-import
    db.update_cd(cd_id, {"title_en": "My title", "runtime": None})
    assert [d["field"] for d in library.compare(rec)["diff"]] == ["runtime"]
    library.save_record(rec)
    assert db.get_cd(cd_id)["title_en"] == "My title" and db.get_cd(cd_id)["runtime"] == "63:52 / ~62:00"

def test_wrong_kanji_fixed():
    va = lambda r, k: {"role_type": None, "character": None, "seiyuu_romaji": r, "seiyuu_kanji": k}
    raw = {"cds": [cd(f"Sato {i}", cast=[va("Satou Takuya", "佐藤拓也"), va("Horiuchi Kenyuu", "堀内賢雄")]) for i in range(3)]
           + [cd("Typo", cast=[va("Satou Takuya", "堀内賢雄"), va("Kishio Daisuke", "岸尾だいすけ"), va("他", "Tsukuda")])]}
    vas = {v["name"]: v["name_jp"] for v in convert(raw)["records"]["Typo"]["voice_actors"]}
    assert vas == {"Satou Takuya": "佐藤拓也", "Kishio Daisuke": "岸尾だいすけ", "他": "Tsukuda"}

def test_mismatched_pair_never_merges():
    db.DB_PATH = os.path.join(db.DATA_DIR, "va.db"); db._con = None
    a = db.insert_cd({"title": "A", "voice_actors": [{"name": "Horiuchi Kenyuu", "name_jp": "堀内賢雄"}]})
    b = db.insert_cd({"title": "B", "voice_actors": [{"name": "Satou Takuya", "name_jp": "堀内賢雄"}]})   # wiki typo
    c = db.insert_cd({"title": "C", "voice_actors": [{"name": "Kimura Ryouhei", "name_jp": "木村良平"}]})
    d = db.insert_cd({"title": "D", "voice_actors": [{"name": "Ryohei Kimura", "name_jp": "木村良平"},   # spelling
                                                      {"name": "堀内賢雄", "name_jp": "堀内賢雄"}]})    # Japanese-only site
    get = lambda i: [(v["name"], v["name_jp"]) for v in db.get_cd(i)["voice_actors"]]
    assert get(b) == [("Satou Takuya", None)]
    assert get(d) == [("Kimura Ryouhei", "木村良平"), ("Horiuchi Kenyuu", "堀内賢雄")]
    assert db.same_person("Ono Yuki", "Yuuki Ono") and not db.same_person("Satou Takuya", "Horiuchi Kenyuu")

def test_source_reads_raw_file():
    os.makedirs(os.path.join(db.DATA_DIR, "catalogs"), exist_ok=True)
    with open(os.path.join(db.DATA_DIR, "catalogs", "hibikiforum_all_cds.json"), "w", encoding="utf-8") as f:
        json.dump(RAW, f)
    src = HibikiForumSource()
    res = src.search("Leopard")
    assert res["series"][0]["name"] == "Leopard Hakusho" and len(res["releases"]) == 2
    assert src.fetch_url("https://hibikiforum.net/index.php?title=BL_Karuta")["releases"][0]["title"] == "BL Karuta"
    assert catalogs.saved_at("hibiki") and catalogs.Catalog.load("hibiki").records

if __name__ == "__main__":
    test_convert(); test_extra_fields(); test_import_keeps_extra_fields(); test_wrong_kanji_fixed(); test_mismatched_pair_never_merges()
    test_source_reads_raw_file(); print("OK")
