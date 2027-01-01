import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from importers.dlsite import (parse_work, parse_tracks, product_id, keyword, _dur,
                              DLsiteSource, DLsiteGarumaniSource, DLsiteManiaxSource, DLsiteBlSource)

FX = os.path.join(os.path.dirname(__file__), "fixtures")
GIRLS = "https://www.dlsite.com/girls/work/=/product_id/{}.html"
DRAMA = "https://www.dlsite.com/girls-drama/work/=/product_id/{}.html"
MANIAX = "https://www.dlsite.com/maniax/work/=/product_id/{}.html"
HOME = "https://www.dlsite.com/home/work/=/product_id/{}.html"
BL = "https://www.dlsite.com/bl-drama/work/=/product_id/{}.html"

def read(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return f.read()

def test_garumani_drama():
    info = {"title_id": "TITLE00670243", "title_name": "Rule Over", "title_volumn": 1,
            "age_category": 3, "options": "OTM#JPN#DLP#REV#SEXUAL"}
    r = parse_work(read("dlsite_BJ02225290.html"), DRAMA.format("BJ02225290"), info)
    assert r["source"] == "dlsite-garumani" and r["catalog_no"] == "BJ02225290"
    assert r["title"] == "【がるまに限定特典付】Rule Over ―溺愛系Dom 五十嵐 渚―"
    assert r["label"] == "ステラワース" and r["release_date"] == "2025-11-21"
    assert r["series"] == "Rule Over" and r["series_order"] == 1
    assert r["scenario"] == "七原みさ" and r["illustrator"] == "篁ふみ"
    assert r["voice_actors"][0]["name_jp"] == "冬ノ熊肉"
    assert r["tags"] == ["Adult"] and r["cd_type"] == "Situation CD" and r["dummy_head"] is True
    assert [t["title"] for t in r["tracks"]][:2] == ["差し伸べられた手", "初めてのプレイ"] and len(r["tracks"]) == 6
    assert r["synopsis"].startswith("ある日突然") and r["characters"].startswith("五十嵐 渚")
    assert r["cover_url"].endswith("BJ02225290_img_main.jpg")
    assert r["genres"] == ["警察/刑事", "Dom/Subユニバース", "ラブラブ/あまあま"]     # award banner dropped
    return r

def test_girls_doujin():
    r = parse_work(read("dlsite_RJ01490772.html"), GIRLS.format("RJ01490772"))
    assert r["source"] == "dlsite-girls" and r["label"] == "BEDROOM"
    assert r["release_date"] == "2025-11-15" and r["tags"] == ["Adult"]
    assert r["scenario"] == "ぺんぎぬ" and r["illustrator"] == "しお"
    assert [v["name_jp"] for v in r["voice_actors"]] == ["恋津田蓮也"]
    # "⚠︎Track1(08:14)" with the title on the next line in 【】
    assert r["tracks"][0] == {"no": 1, "title": "ねぇ、オナニー見せてほしいかも", "duration": "8:14"}
    assert len(r["tracks"]) == 7
    assert r["credits"] == [{"role": "音楽", "name": "うらうら"}]
    return r

def test_tracklist_block():
    r = parse_work(read("dlsite_BJ03050816.html"), DRAMA.format("BJ03050816"))
    assert [t["duration"] for t in r["tracks"]] == ["3:46", "5:56", "4:34", "4:44"]
    assert r["tracks"][1]["title"] == "After Getting Home"
    assert r["tags"] == ["All-Ages"]

def test_no_tracklist():
    # BJ305763: one plain description block, no tracklist or illustrator on the page
    r = parse_work(read("dlsite_BJ305763.html"), DRAMA.format("BJ305763"))
    assert r["title"] == "Jacks or Better～Rouge et Noir Side Bet～ディーラー ジル・ラグレーン"
    assert r["label"] == "花鏡" and r["release_date"] == "2021-07-21" and r["series"] == "Jacks or Better"
    assert r["scenario"] == "御門蓮" and r["voice_actors"][0]["name_jp"] == "土門熱"
    assert r["tracks"] == [] and "illustrator" not in r and r["genres"] == ["ヤクザ/裏社会"]
    assert r["synopsis"].startswith("シチュエーションドラマCD「Rouge et Noir」より")

def test_2026_layout():
    # DLsite's redesigned work page (<dl> rows, section.c-productContent): the same four works read the same
    global read
    old = read
    read = lambda name: old(name.replace(".html", "_2026.html"))
    try:
        test_garumani_drama()
        test_girls_doujin()
        test_tracklist_block()
        test_no_tracklist()
    finally:
        read = old

def test_tracks_and_helpers():
    t = parse_tracks(["01. 出会い (12:34)", "02．告白", "1.58GB"], numbered=True)
    assert t == [{"no": 1, "title": "出会い", "duration": "12:34"}, {"no": 2, "title": "告白", "duration": None}]
    assert parse_tracks(["1.58GB", "2. note"]) == []        # bare numbers only count in a track section
    assert [_dur(x) for x in ("08:14", "約146分", "x")] == ["8:14", "146:00", None]
    assert product_id("https://www.dlsite.com/girls/work/=/product_id/rj01490772.html") == "RJ01490772"
    assert keyword("Rule Over") == "Rule+Over"

def test_url_routing():
    g, d, m, b = DLsiteSource(), DLsiteGarumaniSource(), DLsiteManiaxSource(), DLsiteBlSource()
    assert g.handles_url(GIRLS.format("RJ01490772")) and not d.handles_url(GIRLS.format("RJ01490772"))
    assert d.handles_url(DRAMA.format("BJ02225290")) and not g.handles_url(DRAMA.format("BJ02225290"))
    assert d.handles_url("https://www.dlsite.com/girls-drama/fsr/=/title_id/TITLE00670243/")
    assert m.handles_url(MANIAX.format("RJ01799631")) and not g.handles_url(MANIAX.format("RJ01799631"))
    assert m.handles_url(HOME.format("RJ243448")) and not g.handles_url(HOME.format("RJ243448"))
    assert b.handles_url(BL.format("BJ03128021")) and not d.handles_url(BL.format("BJ03128021"))


def test_site_ownership():
    g, d, m, b = DLsiteSource(), DLsiteGarumaniSource(), DLsiteManiaxSource(), DLsiteBlSource()
    infos = {"RJ1": {"site_id": "home"}, "RJ2": {"site_id": "maniax"}, "RJ3": {"site_id": "girls"},
             "BJ1": {"site_id": "girlsdrama"}, "BJ2": {"site_id": "bldrama"}, "RJ4": {}}
    assert m.owned(["RJ1", "RJ2", "RJ3", "RJ4"], infos) == ["RJ1", "RJ2", "RJ4"]
    assert g.owned(["RJ1", "RJ2", "RJ3"], infos) == ["RJ3"]
    assert d.owned(["BJ1", "BJ2"], infos) == ["BJ1"]
    assert b.owned(["BJ1", "BJ2"], infos) == ["BJ2"]


def test_floor_source_from_url():
    assert parse_work(read("dlsite_RJ01490772.html"), MANIAX.format("RJ01490772"))["source"] == "dlsite-maniax"
    assert parse_work(read("dlsite_RJ01490772.html"), HOME.format("RJ01490772"))["source"] == "dlsite-maniax"
    assert parse_work(read("dlsite_BJ02225290.html"), BL.format("BJ02225290"))["source"] == "dlsite-bl"

if __name__ == "__main__":
    print(json.dumps(test_garumani_drama(), ensure_ascii=False, indent=1))
