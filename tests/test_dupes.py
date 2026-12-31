"""Scan for duplicates and merge with per-field picks."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from scanning import dupes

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
    assert set(conf) == {"title", "title_jp", "label", "cover", "tracks"}     # "Situation CD [R18]" is no other type
    assert conf["label"]["default"] == DL
    assert "Scenario" in g["filled"] and "Store bonuses" in g["filled"]
    assert "release_date" not in conf                                 # "2026-04" agrees with "2026-04-25"


def test_not_duplicates_is_remembered():
    assert len(dupes.scan()) == 1
    dupes.remember_not_duplicates([DL, RK])
    assert dupes.scan() == [] and dupes.decided() == {(min(DL, RK), max(DL, RK))}
    a, b = dupes.find_groups([db.get_cd(DL), db.get_cd(RK)], dupes.decided()), None
    assert a == []
    dupes.forget_decisions()
    assert len(dupes.scan()) == 1


def test_duplicate_folder_goes_to_the_recycle_bin():
    if os.name != "nt":
        return
    keep, dupe = os.path.join(d, "keep"), os.path.join(d, "dupe")
    for p in (keep, dupe):
        os.makedirs(p)
        with open(os.path.join(p, "a.mp3"), "wb") as f:
            f.write(b"x")
    a = db.insert_cd({"title": "Twice RJ09999999", "catalog_no": "RJ09999999", "audio_dir": keep, "synopsis": "s" * 50})
    b = db.insert_cd({"title": "Twice RJ09999999", "catalog_no": "RJ09999999", "audio_dir": dupe})
    p = dupes.plan([db.get_cd(a), db.get_cd(b)])
    assert p["keep"] == a and p["folders"][b]["files"] == 1
    assert dupes.deletable_folder(db.get_cd(a), db.get_cd(a), {a, b}) is None          # never the kept CD's folder
    cd, report = dupes.merge_ex([a, b], a, {}, [b])
    assert report == [{"path": dupe, "deleted": True}] and not os.path.exists(dupe) and os.path.exists(keep)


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
    assert cd["audience"] == "Adult" and cd["tags"] == [] and len(cd["voice_actors"]) == 1       # "Adult" and "R18"
    assert "https://rukoji.com/posts/43867" in [l["url"] for l in cd["links"]]
    assert dupes.scan() == [] and db.get_cd(OTHER)


SYN = "「しねぇよ。ガッカリなんて。どんなお前でも好きになる自信、俺はもう持ってるから」過保護な兄と一緒にルームシェアをしているあなた。"


def test_romaji_title_matches_on_other_fields():
    # no title in common, a pen name on one site: tracklist, synopsis, date and series carry it
    dl = {"id": 1, "title": "【CV.久喜大】Honey jam(ハニージャム)兄のトモダチ&ヒミツの恋", "release_date": "2025-12-18",
          "series": "Honey jam", "synopsis": SYN, "source": "dlsite-girls", "source_id": "RJ1", "catalog_no": "RJ1",
          "tracks": [{"title": "秘密のキス(5:52)- - - -"}, {"title": "求められて( 収録内容 : キス)"}, {"title": "初めてのセックス"}]}
    rk = {"id": 2, "title": "Honey jam Ani no Tomodashi & Himitsu no Koi", "release_date": "2025-12-18",
          "series": "Honey jam", "synopsis": SYN.replace("。", "。 "), "source": "rukoji", "source_id": "43865",
          "voice_actors": [{"name": "Takahashi Hidenori", "name_jp": "高橋英則"}],
          "tracks": [{"title": "秘密のキス 5:52"}, {"title": "求められて 4:30"}, {"title": "初めてのセックス 26:46"}]}
    pts, why = dupes.score(dl, rk)
    assert pts >= dupes.MATCH_AT and "Same tracklist" in why and "Same synopsis" in why
    assert dupes.score(dl, dict(rk, release_date="2025"))[0] >= dupes.MATCH_AT     # still clear without a full date
    # CV.名前 in the title counts as the cast
    assert "Same voice actor" in dupes.score(dl, dict(rk, voice_actors=[{"name": "Kuki Dai", "name_jp": "久喜大"}]))[1]
    assert [sorted(c["id"] for c in g) for g, _ in dupes.find_groups([dl, rk])] == [[1, 2]]


def test_series_volumes_stay_apart():
    # Kyuuketsu Darling case.1 / case.2: same day, series, synopsis and most track titles, still different CDs
    v1 = {"id": 1, "title": "Kyuuketsu Darling case.1 Kokunai Kekkon", "release_date": "2013-07-24",
          "series": "Kyuuketsu Darling", "synopsis": SYN, "catalog_no": "MMCC-4360", "source": "rukoji", "source_id": "1",
          "voice_actors": [{"name": "Ono Yuuki", "name_jp": "小野友樹"}],
          "tracks": [{"title": t} for t in ("始まりの物語", "職員室にて", "甘い痺れ", "運命の巡り合わせ")]}
    v2 = dict(v1, id=2, title="Kyuuketsu Darling case.2 Kokusai Kekkon", catalog_no="MMCC-4361", source_id="2",
              voice_actors=[{"name": "Yoshino Hiroyuki", "name_jp": "吉野裕行"}],
              tracks=[{"title": t} for t in ("始まりの物語", "予感", "甘い痺れ", "運命の巡り合わせ")])
    assert dupes.score(v1, v2)[0] < dupes.MATCH_AT
    v3 = dict(v2, id=3, catalog_no=None, source="dlsite-girls", title="吸血ダーリン case.2", voice_actors=[])
    assert dupes.score(v1, v3)[0] < dupes.MATCH_AT                   # other volume number
    # the two case.2 copies (rukoji + DLsite) are one CD; case.1 stays on its own
    assert [sorted(c["id"] for c in g) for g, _ in dupes.find_groups([v1, v2, v3])] == [[2, 3]]


def test_cover_fingerprint():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (300, 300), "white")
    ImageDraw.Draw(im).ellipse((40, 60, 200, 260), fill="purple")
    im.save(os.path.join(db.COVERS_DIR, "a.jpg"))
    im.resize((500, 500)).save(os.path.join(db.COVERS_DIR, "b.webp"))
    other = Image.new("RGB", (300, 300), "white")
    ImageDraw.Draw(other).rectangle((150, 10, 290, 120), fill="black")
    other.save(os.path.join(db.COVERS_DIR, "c.png"))
    h = dupes.cover_hash
    assert bin(h("a.jpg") ^ h("b.webp")).count("1") <= 6
    assert bin(h("a.jpg") ^ h("c.png")).count("1") > 12


def test_merged_folder_copy_stays_out_on_reimport():
    a = db.insert_cd({"title": "Miraculous Encounter ～Divine Lie～ シオン(CV：Ash)", "source": "folder",
                      "source_id": "Divine Lie (CV Ash)", "audio_dir": os.path.join(d, "lie-ash"), "catalog_no": "XX-1"})
    b = db.insert_cd({"title": "Miraculous Encounter ～Divine Lie～シオン", "source": "folder",
                      "source_id": "Divine Lie", "audio_dir": os.path.join(d, "lie"), "catalog_no": "XX-1"})
    dupes.merge([a, b], keep_id=a)
    # the folder import rebuilds the removed copy's record from its folder: it's skipped now
    assert db.is_ignored({"source": "folder", "source_id": "Divine Lie", "audio_dir": os.path.join(d, "lie")})
    assert not db.is_ignored({"source": "folder", "source_id": "Divine Lie (CV Ash)", "audio_dir": os.path.join(d, "lie-ash")})
    assert not db.is_ignored({"catalog_no": "XX-1"}), "the shared catalogue no. isn't blocked"
    assert {r["reason"] for r in db.list_ignored()} == {"merged"}


if __name__ == "__main__":
    test_scan_finds_the_pair()
    test_romaji_title_matches_on_other_fields()
    test_series_volumes_stay_apart()
    test_cover_fingerprint()
    test_not_duplicates_is_remembered()
    test_duplicate_folder_goes_to_the_recycle_bin()
    test_merge_uses_picks()
    test_merged_folder_copy_stays_out_on_reimport()
    print("ok")
