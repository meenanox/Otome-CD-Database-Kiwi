"""Scan for duplicates and merge with per-field picks."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
import dupes

for name, data in (("dl.jpg", b"a"), ("rk.webp", b"b")):
    with open(os.path.join(db.COVERS_DIR, name), "wb") as f:
        f.write(data)

DL = db.insert_cd({
    "title": "【CV.彩和矢】Honey jam(ハニジャム)結婚記念日&溺愛される夜",
    "title_jp": "【CV.彩和矢】Honey jam(ハニジャム)結婚記念日&溺愛される夜",
    "catalog_no": "RJ01438413", "release_date": "2026-04-25", "label": "ラミナプラネット", "series": "Honey jam",
    "cd_type": "Situation CD", "illustrator": "kz", "synopsis": "S" * 300, "cover_path": "dl.jpg",
    "tracks": [{"no": 1, "title": "愛おしい妻へ", "duration": "9:08"}], "source": "dlsite-girls", "source_id": "RJ01438413",
    "source_url": "https://www.dlsite.com/girls/work/=/product_id/RJ01438413.html", "owned": True,
    "links": [{"label": "DLsite", "url": "https://www.dlsite.com/girls/work/=/product_id/RJ01438413.html", "note": None}],
    "voice_actors": [{"name": "Ono Tomohiro", "name_jp": "大野智敬"}], "tags": ["Adult"]})
RK = db.insert_cd({
    "title": "Honey jam Kekkon Kinenbi & Dekiai Sareru Yoru", "title_jp": "Honey jam(ハニジャム)結婚記念日&溺愛される夜",
    "release_date": "2026-04", "label": "lamina planet", "series": "Honey jam", "cd_type": "Situation CD [R18]",
    "scenario": "ハヤカワ蒔栗", "cover_path": "rk.webp", "tracks": [{"no": 1, "title": "愛おしい妻へ 9:08"}],
    "source": "rukoji", "source_id": "43867", "source_url": "https://rukoji.com/posts/43867", "rating": 4, "notes": "from rukoji",
    "bonuses": [{"store": "animate", "items": ["x"]}], "voice_actors": [{"name": "Ono Tomohiro", "name_jp": "大野智敬"}],
    "tags": ["R18"]})
OTHER = db.insert_cd({"title": "Honey jam(ハニジャム)年下セフレ&オトナの関係", "series": "Honey jam", "catalog_no": "RJ362364"})


def test_scan_finds_the_pair():
    groups = dupes.scan()
    assert len(groups) == 1
    g = groups[0]
    assert sorted(g["ids"]) == [DL, RK] and g["keep"] == DL          # the fuller copy is kept
    conf = {c["field"]: c for c in g["conflicts"]}
    assert set(conf) == {"title", "title_jp", "label", "cd_type", "cover", "tracks"}
    assert conf["label"]["default"] == DL
    assert "Scenario" in g["filled"] and "Store bonuses" in g["filled"]
    assert "release_date" not in conf                                 # "2026-04" agrees with "2026-04-25"


def test_merge_uses_picks():
    cd = dupes.merge([DL, RK], DL, {"title": RK, "label": RK, "cover": RK, "tracks": DL})
    assert cd["id"] == DL and db.get_cd(RK) is None
    assert cd["title"] == "Honey jam Kekkon Kinenbi & Dekiai Sareru Yoru"
    assert cd["title_jp"].startswith("【CV.")                          # unpicked conflict: kept CD's value
    assert cd["label"] == "lamina planet" and cd["cd_type"] == "Situation CD"
    assert cd["release_date"] == "2026-04-25" and cd["scenario"] == "ハヤカワ蒔栗"
    assert cd["tracks"][0]["duration"] == "9:08" and cd["bonuses"]
    assert cd["cover_path"] == "rk.webp"
    assert os.path.exists(os.path.join(db.COVERS_DIR, "rk.webp"))
    assert not os.path.exists(os.path.join(db.COVERS_DIR, "dl.jpg"))  # nobody uses it any more
    assert cd["owned"] and cd["rating"] == 4 and cd["notes"] == "from rukoji"
    assert sorted(cd["tags"]) == ["Adult", "R18"] and len(cd["voice_actors"]) == 1
    assert "https://rukoji.com/posts/43867" in [l["url"] for l in cd["links"]]
    assert dupes.scan() == [] and db.get_cd(OTHER)


def test_romaji_only_title_still_matches():
    dl = {"title": "【CV.彩和矢】Honey jam(ハニジャム)結婚記念日&溺愛される夜", "release_date": "2026-04-25",
          "series": "Honey jam", "voice_actors": []}
    rk = {"title": "Honey jam Kekkon Kinenbi & Dekiai Sareru Yoru", "release_date": "2026-04-25",
          "series": None, "voice_actors": [{"name": "Aya Kazuya", "name_jp": "彩和矢"}]}
    assert dupes.same_release(dl, rk)                                 # CV.名前 in the title = the cast
    assert dupes.same_release(dl, dict(rk, release_date="2026-04-24"))
    assert not dupes.same_release(dl, dict(rk, release_date="2026-05-25"))
    assert not dupes.same_release(dl, dict(rk, voice_actors=[{"name": "Ishiya Haruki", "name_jp": "石谷春貴"}]))
    # same day, same series and voice actor, but different volumes / different Japanese titles
    v1 = {"title": "Kyuuketsu Darling case.1", "release_date": "2013-07-24", "series": "Kyuuketsu Darling",
          "voice_actors": [{"name": "Ono Yuuki", "name_jp": "小野友樹"}]}
    assert not dupes.same_release(v1, dict(v1, title="Kyuuketsu Darling case.2"))
    assert not dupes.same_release(dict(v1, title="吸血ダーリン 上巻"), dict(v1, title="吸血ダーリン 下巻"))
    # pen name on one site, real name on the other: only when they're the series' only CDs that day
    pen = dict(rk, voice_actors=[{"name": "Takahashi Hidenori", "name_jp": "高橋英則"}], series="Honey jam")
    dl2 = dict(dl, title="【CV.久喜大】Honey jam(ハニージャム)兄のトモダチ&ヒミツの恋")
    pen = dict(pen, title="Honey jam Ani no Tomodachi & Himitsu no Koi")
    assert not dupes.same_release(dl2, pen) and dupes.same_release(dl2, pen, only_pair=True)
    assert not dupes.same_release(v1, dict(v1, title="Kyuuketsu Darling case.2"), only_pair=True)


if __name__ == "__main__":
    test_scan_finds_the_pair()
    test_romaji_only_title_still_matches()
    test_merge_uses_picks()
    print("ok")
