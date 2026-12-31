"""Re-imports keep what you did: renamed folders, merges, added links, hand edits and per-CD memories."""
import os, shutil, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import collection, jobs, library
from scanning import dupes
from meta import bulkmeta

ROOT = os.path.join(d, "lib")


def work(name, tracks=("01 不思議な雑貨屋", "02 過去の過ちと今")):
    path = os.path.join(ROOT, name)
    os.makedirs(path, exist_ok=True)
    for t in tracks:
        with open(os.path.join(path, t + ".mp3"), "wb") as f:
            f.write(b"x")
    return path


def scan():
    jobs._all.clear()
    job = collection.start_scan()
    while job["state"] == "running":
        time.sleep(0.05)
    assert job["state"] == "done", job
    return job


def folder_cds():
    return {c["id"]: c for c in db.list_cds() if c.get("source") == "folder"}


def test_renamed_folder_moves_its_cd():
    lie = work("Miraculous Encounter ～Divine Lie～")
    love = work("Miraculous Encounter ～Divine Love～", ("01 a", "02 b"))
    vol1 = work("Enemy Coupling Vol.1", ("01 x", "02 y"))
    collection.set_directories([ROOT])
    scan()
    before = folder_cds()
    by_dir = {os.path.basename(c["audio_dir"]): i for i, c in before.items()}
    db.update_cd(by_dir["Miraculous Encounter ～Divine Lie～"], {"rating": 5, "title": "Divine Lie (official)"})
    # renamed in place, renamed with the same tracks, and a different volume that only shares a prefix
    os.rename(lie, lie + "シオン＋O＋S")
    os.rename(love, os.path.join(ROOT, "Divine Love イツキ CV 茶介"))
    shutil.rmtree(vol1)                                       # Vol.1 moved off the drive; a new Vol.10 arrives
    work("Enemy Coupling Vol.10", ("01 z", "02 w"))
    job = scan()
    after = folder_cds()
    assert job.get("moved") == 2, job
    assert set(after) == set(before) | {max(after)}, "only Vol.10 is new"
    cd = after[by_dir["Miraculous Encounter ～Divine Lie～"]]
    assert cd["audio_dir"] == lie + "シオン＋O＋S" and cd["rating"] == 5 and cd["title"] == "Divine Lie (official)"
    assert after[by_dir["Miraculous Encounter ～Divine Love～"]]["audio_dir"].endswith("Divine Love イツキ CV 茶介")
    assert not os.path.exists(after[by_dir["Enemy Coupling Vol.1"]]["audio_dir"]), "Vol.1 isn't taken by Vol.10"
    assert scan()["added"] == 0, "a second scan adds nothing"


def test_merge_keeps_the_folder_on_disk_and_a_rescan_repairs_old_merges():
    live = work("Divine Pledge アサギ＋O＋S", ("01 p", "02 q"))
    gone = os.path.join(ROOT, "Divine Pledge")
    dead = db.insert_cd({"title": "Divine Pledge", "source": "folder", "source_id": "Divine Pledge", "audio_dir": gone,
                         "tracks": [{"no": 1, "title": "01 p"}, {"no": 2, "title": "02 q"}], "rating": 4})
    new = db.insert_cd({"title": "Divine Pledge アサギ＋O＋S", "source": "folder", "source_id": "Divine Pledge アサギ＋O＋S",
                        "audio_dir": live})
    dupes.merge([dead, new], keep_id=dead)
    cd = db.get_cd(dead)
    assert cd["audio_dir"] == live and cd["source_id"] == "Divine Pledge アサギ＋O＋S", cd
    assert not db.is_ignored({"audio_dir": live}), "the live folder isn't blocked"
    assert db.is_ignored({"audio_dir": gone}) is False      # the dead path was the kept CD's own
    # a merge made before this fix: the live folder got blocked and the CD points at a dead path
    other = work("Divine Lie 2", ("01 m", "02 n"))
    old = db.insert_cd({"title": "Divine Lie 2 old", "source": "folder", "source_id": "Divine Lie 2 old",
                        "audio_dir": os.path.join(ROOT, "gone-mojibake"),
                        "tracks": [{"no": 1, "title": "01 m "}, {"no": 2, "title": "02 n"}]})
    with db._lock:
        db.db().executemany("INSERT INTO ignored_codes(code, title, reason, created_at) VALUES (?,?,?,?)",
                            [(k, "x", "merged", db.now()) for k in db.ignore_keys({"audio_dir": other})])
        db.db().commit()
    collection.set_directories([ROOT])
    scan()
    assert db.get_cd(old)["audio_dir"] == other and not db.is_ignored({"audio_dir": other})


def test_same_source_reimport_keeps_added_links_and_your_edits():
    rec = {"source": "otomex", "source_id": "2067", "title": "Onmyouji Vol.2", "series": "Onmyouji",
           "label": "Rejet", "source_url": "https://otomex.net/cd/2067", "cover_url": None,
           "links": [{"label": "Official Site", "url": "https://rejet.jp/x", "note": None}],
           "voice_actors": [{"name": "Kimura Ryouhei"}]}
    _, cid = library.save_record(dict(rec))
    cd = db.get_cd(cid)
    db.update_cd(cid, {"links": cd["links"] + [{"label": "SKiT Dolce entry", "url": "https://skitdolce.jp/item/REC_384.html", "note": None}]})
    db.update_cd(cid, {"series": "My series name"})
    db.mark_edited(cid, ["series"])
    again = dict(rec, label="REJET", series="Onmyouji Genyaroku",
                 links=[{"label": "Official Site", "url": "https://rejet.jp/x", "note": None},
                        {"label": "Shop", "url": "https://shop/y", "note": None}])
    assert library.compare(again)["status"] == "changed"
    assert [x["field"] for x in library.compare(again)["diff"]] == ["label"], "your series isn't offered as an update"
    library.save_record(again)
    cd = db.get_cd(cid)
    assert [l["url"] for l in cd["links"]] == ["https://rejet.jp/x", "https://skitdolce.jp/item/REC_384.html", "https://shop/y"]
    assert cd["series"] == "My series name" and cd["label"] == "REJET"


def test_merge_picks_count_as_your_edits():
    a = db.insert_cd({"title": "Brother Lover 1", "source": "stellaworth", "source_id": "s1", "label": "Stellaworth"})
    b = db.insert_cd({"title": "「Brother lover」〜Vol.1 兄：ルイス編〜", "source": "otomex", "source_id": "o1"})
    dupes.merge([a, b], keep_id=a, choices={"title": b, "label": a})
    assert db.get_cd(a)["edited"] == ["title"]


def test_removed_cds_take_their_memories_with_them():
    a = db.insert_cd({"title": "Mem A", "source": "folder", "source_id": "mem-a"})
    b = db.insert_cd({"title": "Mem B", "source": "folder", "source_id": "mem-b"})
    c = db.insert_cd({"title": "Mem C", "source": "folder", "source_id": "mem-c"})
    dupes.remember_not_duplicates([a, b, c])
    collection.save_settings(meta_done={str(i): {"how": "none"} for i in (a, b, c)})
    db.delete_cd(b)
    assert set(collection.get_settings()["meta_done"]) == {str(a), str(c)}
    assert dupes.decided() == {(a, c)}
    dupes.merge([a, c], keep_id=a)
    assert set(collection.get_settings()["meta_done"]) == {str(a)} and dupes.decided() == set()


if __name__ == "__main__":
    test_renamed_folder_moves_its_cd()
    test_merge_keeps_the_folder_on_disk_and_a_rescan_repairs_old_merges()
    test_same_source_reimport_keeps_added_links_and_your_edits()
    test_merge_picks_count_as_your_edits()
    test_removed_cds_take_their_memories_with_them()
    test_same_title_other_catalogue_no_is_another_cd()
    test_a_shop_title_and_the_official_title_are_one_cd()
    print("ok")


def test_same_title_other_catalogue_no_is_another_cd():
    first = db.insert_cd({"title": "Edition Test ～通常盤～", "catalog_no": "KDSD-00881"})
    rec = {"title": "Edition Test ～通常盤～", "catalog_no": "KDSD-00882", "source": "rukoji", "source_id": "ed2"}
    assert db.find_existing(rec) is None            # another volume/edition, not an update of the first
    assert db.find_existing(dict(rec, catalog_no="KDSD-00881~2")) == first     # the set's range is still one CD
    assert db.find_existing(dict(rec, catalog_no=None)) == first


def test_a_shop_title_and_the_official_title_are_one_cd():
    """Shops add "(CV：…)" and "★特典付" to the name. Pasting the label's own page must find the CD
    the shop added, so its cast, story and catalogue no. fill it in instead of a duplicate appearing."""
    shop = db.insert_cd({"title": "おとどけカレシ Cherish Vol.3 真田一虎(CV：寺島拓篤)★特典付",
                         "source": "stellaworth", "source_id": "zsKBDLusuLB"})
    official = {"source": "team-e", "source_id": "xfcd-0111", "catalog_no": "XFCD-0111",
                "title": "おとどけカレシ Cherish Vol.3 真田一虎"}
    assert db.find_existing(official) == shop
    assert db.find_existing({"source": "team-e", "source_id": "xfcd-0112", "catalog_no": "XFCD-0112",
                             "title": "おとどけカレシ Cherish Vol.4 成瀬 律"}) is None    # another volume


def test_preview_keys_stay_unique():
    recs = [{"title": f"No id {n}", "source": "rukoji", "source_id": None} for n in range(2)]
    keys = [i["key"] for i in library.make_preview(None, recs)["items"]]
    assert len(set(keys)) == 2


def test_site_query_drops_wave_and_edge_dashes():
    from importers.base import site_query
    assert site_query("Dance with Devils -Charming Book-") == "Dance with Devils Charming Book"
    assert site_query("BODY ESCAPE～紺碧のDIVA～") == "BODY ESCAPE 紺碧のDIVA"
    assert site_query("ニル・アドミラリの天秤 〜帝都幻惑綺譚〜") == "ニル・アドミラリの天秤 帝都幻惑綺譚"
    assert site_query("DIG-ROCK KDSD-00881") == "DIG-ROCK KDSD-00881"     # dashes inside a word stay
    assert site_query("～") == "～"


def test_wave_dash_spellings_match():
    assert db.norm("A～B～") == db.norm("A~B~") == db.norm("A〜B〜") == db.norm("A∼B∼")
    from core import catalogs
    assert catalogs.squash("–Charming Book–") == catalogs.squash("-Charming Book-")
