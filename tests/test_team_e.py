import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from importers.team_e import (TeamEntertainmentSource, kanji_number, parse_list_items,
                              parse_release, record_from_item)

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
    # the goods are dropped (a phone wallpaper, an illustrated postcard, a badge) and ステラワース is left with
    # no bonus at all, so only the drama CDs and the talk CDs it also lists are kept
    assert stores == ["アニメイト", "TOWER RECORDS"], stores
    assert r["bonuses"][0]["items"] == ["連動購入特典：ドラマCD『男子会 of Prince フェル、ニコ、ヴィーノ編』",
                                        "各巻購入特典：フリートークCD"]
    assert r["bonuses"][1]["items"] == ["連動購入特典：ドラマCD『男子会 of Prince ジュリオ、バルト、リオ編』"]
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


def test_cherish_vol1_pulls_every_field():
    """A real release page: cover, cast with characters, publisher, tracklist (numbered in the text),
    story, scenario and illustrator all come off the page."""
    r = parse_release(read("teame_cherish_vol1.html"), "https://www.team-e.co.jp/xfcd-0109/")
    assert r["title"] == "おとどけカレシ Cherish Vol.1 安良城大牙"
    assert r["series"] == "おとどけカレシ" and r["series_slug"] == "otodokekareshi" and r["series_order"] == 1
    assert r["release_date"] == "2019-08-28" and r["catalog_no"] == "XFCD-0109"
    assert r["cd_type"] == "Drama CD" and r["label"] == "TEAM Entertainment"
    assert r["cover_url"] == "https://www.team-e.co.jp/team-e/wp-content/uploads/2019/05/XFCD-0109.jpg"
    assert r["voice_actors"] == [{"name": "Kondo Takashi", "name_jp": "近藤 隆", "character": "安良城大牙"}]
    assert [t["title"] for t in r["tracks"]] == [
        "First day", "Second day", "Third day", "Fourth day", "Fifth day", "Sixth day",
        "Seventh day", "True lovers day", "Brand New Days（short ver.）/歌：織田かおり"]
    assert r["synopsis"].startswith("――土曜日の昼下がり。")
    assert "安良城大牙と申します" in r["synopsis"] and "一週間限定の恋人関係" in r["synopsis"]
    assert "【第2弾】" not in r["synopsis"]      # the 【Story】 block, not the press blurb
    assert r["illustrator"] == "小島ちな" and r["scenario"] == "晴日 青"
    assert any(l["label"].startswith("■『おとどけカレシ Cherish』") for l in r["links"])

def test_search_items_carry_date_cover_and_cast():
    """A hit in the site's search list is only a title, but the list itself also gives the date,
    the thumbnail and the "役名（CV：声優）" line — enough to recognise a CD without opening it."""
    items = parse_list_items(read("teame_search_otodoke.html"))
    assert [i["slug"] for i in items] == ["kddl-00115", "xfcd-0147", "xfcd-0110", "xfcd-0112", "xfcd-0109"]
    vol2 = next(i for i in items if i["slug"] == "xfcd-0110")
    assert vol2["title"] == "おとどけカレシ Cherish Vol.2 北条玉貴"
    assert vol2["kind"] == "Drama CD" and vol2["release_date"] == "2019-09-25"
    assert vol2["cast"] == {"character": "北条玉貴", "name_jp": "西山宏太朗"}
    assert vol2["cover_url"].endswith("/XFCD-0110.jpg")
    theme = items[0]
    assert theme["kind"] == "Music" and theme["cast"] is None


def test_search_answers_thin_hits_even_when_release_pages_are_not_read():
    """An all-source search asks for releases without letting a site open every product page
    (releases=False). TEAM used to answer that with nothing at all, so no TEAM hit could ever be
    offered for a CD; now the search list itself is the answer."""
    src = TeamEntertainmentSource()
    src.all_series = lambda: []
    src.page = lambda path: read("teame_search_otodoke.html")
    res = src.search("おとどけカレシ", releases=False)
    assert len(res["releases"]) == 4                       # the theme song is not a drama CD
    rec = next(r for r in res["releases"] if r["source_id"] == "xfcd-0110")
    assert rec["catalog_no"] == "XFCD-0110"                # the catalogue no. is the URL slug
    assert rec["release_date"] == "2019-09-25" and rec["cd_type"] == "Drama CD"
    assert rec["voice_actors"] == [{"name": "西山宏太朗", "name_jp": "西山宏太朗", "character": "北条玉貴"}]
    assert rec["links"][0]["url"] == "https://www.team-e.co.jp/xfcd-0110/"


def test_a_thin_hit_is_filled_in_from_its_own_page():
    """The hit only knows title/date/cast/cover; refresh() reads the release page so the story,
    tracklist and staff are there when the record is saved."""
    src = TeamEntertainmentSource()
    src.delay = 0
    src.page = lambda url: read("teame_cherish_vol1.html")
    thin = record_from_item(next(i for i in parse_list_items(read("teame_search_otodoke.html"))
                                 if i["slug"] == "xfcd-0109"))
    full = src.refresh(thin)
    assert full["title"] == "おとどけカレシ Cherish Vol.1 安良城大牙" and full["series_order"] == 1
    assert len(full["tracks"]) == 9 and full["synopsis"].startswith("――土曜日の昼下がり。")
    assert full["scenario"] == "晴日 青" and full["illustrator"] == "小島ちな"
    assert full["voice_actors"] == [{"name": "Kondo Takashi", "name_jp": "近藤 隆", "character": "安良城大牙"}]
    whole = parse_release(read("teame_cherish_vol1.html"), "https://www.team-e.co.jp/xfcd-0109/")
    assert src.refresh(whole) is whole      # already read in full: left alone


if __name__ == "__main__":
    print(json.dumps(test_bop(), ensure_ascii=False, indent=1))
    test_charaCD(); test_kanji(); test_cherish_vol1_pulls_every_field()
    test_search_items_carry_date_cover_and_cast()
    test_search_answers_thin_hits_even_when_release_pages_are_not_read()
    test_a_thin_hit_is_filled_in_from_its_own_page()
    print("OK")
