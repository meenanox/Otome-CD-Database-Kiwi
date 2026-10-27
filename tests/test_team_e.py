import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from importers.team_e import parse_release, kanji_number

FX = os.path.join(os.path.dirname(__file__), "fixtures")

def read(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return f.read()

def test_bop():
    r = parse_release(read("teame_kdsd-00881.html"), "https://www.team-e.co.jp/kdsd-00881/", ("bop", "BRIDE of PRINCE"))
    assert r["title"] == "BRIDE of PRINCE 第四巻 バルト"
    assert r["series"] == "BRIDE of PRINCE" and r["series_order"] == 4
    assert r["release_date"] == "2016-07-20" and r["catalog_no"] == "KDSD-00881"
    assert r["label"] == "TEAM Entertainment" and r["cd_type"] == "Drama CD"
    assert r["voice_actors"] == [{"name": "Ono Yuki", "name_jp": "小野友樹", "character": "バルト"}]
    assert r["illustrator"] == "緋いろ" and r["scenario"].startswith("砂守岳央")
    assert len(r["tracks"]) == 8 and r["tracks"][0]["title"] == "SCENA I:機械の国のプリンス"
    assert r["synopsis"].startswith("４人目に")
    stores = [b["store"] for b in r["bonuses"]]
    assert stores == ["アニメイト", "TOWER RECORDS", "ステラワース"], stores
    assert "各巻購入特典：フリートークCD" in r["bonuses"][0]["items"]
    assert r["cover_url"].endswith("KDSD-00881.jpg")
    assert [l["label"] for l in r["links"]][:2] == ["Amazon", "Animate"]
    return r

def test_charaCD():
    r = parse_release(read("teame_amnesia_tracks.html"), "https://www.team-e.co.jp/gnca-7226/")
    assert r["cd_type"] == "Character CD"
    assert [v["name"] for v in r["voice_actors"]] == ["Hosoya Yoshimasa", "Hanae Natsuki"]
    assert [v["character"] for v in r["voice_actors"]] == ["ルカ", "ノヴァ"]
    assert len(r["tracks"]) == 4 and r["tracks"][2]["title"].startswith("ミニドラマ")
    return r

def test_kanji():
    assert [kanji_number(x) for x in ("一", "十", "十二", "二十三", "６")] == [1, 10, 12, 23, 6]

if __name__ == "__main__":
    print(json.dumps(test_bop(), ensure_ascii=False, indent=1))
    test_charaCD(); test_kanji(); print("OK")
