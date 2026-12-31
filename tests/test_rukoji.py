import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from importers.rukoji import parse_post

def load():
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "rukoji_kd4.json"), encoding="utf-8") as f:
        return json.load(f)

def test_parse():
    fx = load()
    tags = {t["id"]: t for t in fx["tags"]}
    cats = {c["id"]: c for c in fx["categories"]}
    r = parse_post(fx["post"], tags, cats)
    # the "Alt name" is the CD's title; the page heading is kept as its romaji
    assert r["title"].startswith("吸血ダーリン case.4") and r["title"] == r["title_jp"]
    assert r["title_romaji"] == "Kyuuketsu Darling case.4 Kokusai Kekkon・Patissier Hen"
    assert r["release_date"] == "2013-09-25"
    assert r["label"] == "Marine Entertainment"
    assert r["series"] == "Kyuuketsu Darling" and r["series_jp"] == "吸血ダーリン"
    assert r["series_order"] == 4
    assert r["cd_type"] == "Situation CD"
    assert r["tags"] == ["All-Ages"]
    assert r["scenario"] == "Yamazaki Asari" and r["illustrator"] == "Yamada Shiro"
    assert r["voice_actors"] == [{"name": "Nakai Kazuya", "name_jp": "中井和哉", "character": None}]
    assert len(r["tracks"]) == 8 and r["tracks"][0] == {"no": 1, "title": "始まりの物語", "duration": "1:28"}
    assert r["catalog_no"] == "MMCC-4363" and r["jan"] == "4996779020973"
    assert r["links"][1]["label"] == "Marine Shop"
    assert r["bonuses"][0]["items"] == ["キャストコメント"]
    assert r["synopsis"].startswith("彼と貴女")
    assert r["cover_url"].endswith("kyuuketsu-darling4.jpg")
    # without tag lookups the in-content tag line is used
    r2 = parse_post(fx["post"])
    assert r2["series"] == "Kyuuketsu Darling" and r2["voice_actors"][0]["name"] == "Nakai Kazuya"
    return r

if __name__ == "__main__":
    print(json.dumps(test_parse(), ensure_ascii=False, indent=1))
    print("OK")
