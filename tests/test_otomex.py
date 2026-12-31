import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from importers.otomex import parse_cd, parse_series_index, parse_list_ids, otomex_path

FX = os.path.join(os.path.dirname(__file__), "fixtures")
read = lambda n: open(os.path.join(FX, n), encoding="utf-8").read()

def test_cd():
    r = parse_cd(read("otomex_cd_1050.html"), 1050)
    assert r["title"].startswith("男遊郭の秘めたる遊戯 第二弾") and r["series_order"] == 2
    assert r["tags"] == ["Otome"], r["tags"]
    assert r["series"] == "男遊郭" and r["series_id"] == "176"
    assert r["release_date"] == "2013-11-13" and r["label"] == "D3 PUBLISHER"
    assert r["cd_type"] == "Situation CD" and r["illustrator"] == "Hs"
    assert r["voice_actors"] == [{"name": "置鮎龍太郎", "name_jp": "置鮎龍太郎", "character": "神楽"},
                                 {"name": "野島健児", "name_jp": "野島健児", "character": "かげろう"}]
    assert r["cover_url"] == "https://m.media-amazon.com/images/I/611UqKrhMpL.jpg"
    assert any(l["label"] == "Amazon" and l["url"].endswith("B00FIWL2DE") for l in r["links"])
    assert r["source_url"] == "https://web.archive.org/web/2015/http://otomex.net/cd/1050"
    return r

def test_index():
    s = parse_series_index(read("otomex_series_index.html"))
    assert [(x["id"], x["name"], x["count"], x["category"]) for x in s] == [
        ("226", "流星☆ハレーション", 2, ["Otome"]), ("110", "ミラクル☆トレイン", 23, ["Otome"]),
        ("176", "男遊郭", 9, ["Otome"]), ("300", "テストBL", 4, ["BL"])], s
    assert s[1]["name_jp"] == "エスコートボイスCD"

def test_misc():
    assert parse_list_ids('<a href="http://otomex.net/cd/1050">x</a><a href="http://otomex.net/cd/1051">y</a><a href="http://otomex.net/cd/1050">') == ["1050", "1051"]
    assert otomex_path("https://web.archive.org/web/20141027205712/http://otomex.net/cd/1050") == "/cd/1050"
    assert otomex_path("http://otomex.net:80/cd/series/176/") == "/cd/series/176"

if __name__ == "__main__":
    print(json.dumps(test_cd(), ensure_ascii=False, indent=1)); test_index(); test_misc(); print("OK")
