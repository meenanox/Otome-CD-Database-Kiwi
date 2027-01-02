"""Maintenance tab: CV-name dedupe/pin/backfill, cover cleanup, mojibake, titles, backup."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from audio import transcribe
transcribe.TRANSCRIPTS_DIR = d + "/transcripts"
from meta import names as spellings
from scanning import maintenance as mt


def cd(title, vas, **kw):
    return db.insert_cd({"title": title, "voice_actors": vas, "tags": ["Otome"], **kw})


def names(cd_id):
    return [v["name"] for v in db.get_cd(cd_id)["voice_actors"]]


def test_cv_groups_merge_and_sticky():
    a = cd("A", [{"name": "Wasshoi Tarou", "name_jp": "ワッショイ太郎", "character": "X"}])
    b = cd("B", [{"name": "Wasshoi Taro"}])
    c = cd("C", [{"name": "Soma Saito"}, {"name": "Souma Saito"}])
    other = cd("D", [{"name": "Saito Soma"}])
    groups = mt.suggest_groups()
    flat = [sorted(m["name"] for m in g["members"]) for g in groups]
    assert ["Wasshoi Taro", "Wasshoi Tarou"] in flat
    assert any({"Soma Saito", "Souma Saito", "Saito Soma"} == set(f) for f in flat)
    pv = spellings.join("voice", "Wasshoi Tarou", ["Wasshoi Taro"], dry_run=True)
    assert pv["cds"] == 1 and names(b) == ["Wasshoi Taro"]          # preview writes nothing
    joined = spellings.join("voice", "Wasshoi Tarou", ["Wasshoi Taro"])
    assert names(b) == ["Wasshoi Tarou"] and names(a) == ["Wasshoi Tarou"]
    # a CD with both spellings collapses to one cast entry
    spellings.join("voice", "Soma Saito", ["Souma Saito", "Saito Soma"])
    assert names(c) == ["Soma Saito"] and names(other) == ["Soma Saito"]
    # later imports with the old spelling land on the kept one
    e = cd("E", [{"name": "Wasshoi Taro"}])
    assert names(e) == ["Wasshoi Tarou"]
    spellings.apart(joined["id"])
    assert names(b) == ["Wasshoi Taro"] and names(e) == ["Wasshoi Tarou"]
    # merges made before joining could be undone still count
    con = db.db()
    con.execute("INSERT INTO va_aliases(alias, canonical_en) VALUES ('Wasshoi Taro', 'Wasshoi Tarou')")
    assert names(cd("E2", [{"name": "Wasshoi Taro"}])) == ["Wasshoi Tarou"]
    assert any(a["alias"] == "Wasshoi Taro" for a in mt.aliases())
    assert mt.delete_alias("Wasshoi Taro") and not mt.delete_alias("Wasshoi Taro")
    # kept spelling keeps its Japanese name
    assert db.get_cd(a)["voice_actors"][0]["name_jp"] == "ワッショイ太郎"


def test_pin_and_backfill():
    f = cd("F", [{"name": "茶介", "name_jp": "茶介"}])            # DLsite import: JP only
    g = cd("G", [{"name": "Chasuke Original", "name_jp": "茶介"}])
    # imports already fold same-JP names together; split them as older libraries have them
    con = db.db()
    vid = con.execute("INSERT INTO voice_actors(name, name_jp) VALUES ('Chasuke Original', '茶介')").lastrowid
    con.execute("UPDATE cd_voice_actors SET va_id = ? WHERE cd_id = ?", (vid, g))
    con.commit()
    r = mt.backfill_romanizations(dry_run=True)
    assert r["names"] == 1 and names(f) == ["茶介"]
    mt.backfill_romanizations(dry_run=False)
    assert names(f) == ["Chasuke Original"]
    mt.pin("茶介", "Chasuke")
    assert names(f) == ["Chasuke"] and names(g) == ["Chasuke"]
    h = cd("H", [{"name": "Chasuke Other", "name_jp": "茶 介"}])    # pin overrides the source's spelling
    assert names(h) == ["Chasuke"]
    try:
        mt.pin("", "x")
        assert False
    except ValueError:
        pass


def test_covers_and_integrity():
    open(os.path.join(db.COVERS_DIR, "keep.jpg"), "w").close()
    open(os.path.join(db.COVERS_DIR, "stale.jpg"), "w").close()
    cd("Cov", [], cover_path="keep.jpg")
    cd("Gone", [], cover_path="missing.jpg")
    rep = mt.integrity()
    assert rep["stale_covers"]["count"] == 1 and rep["missing_covers"]["count"] == 1
    pv = mt.cleanup_covers(True)
    assert pv["stale_files"] == 1 and os.path.exists(os.path.join(db.COVERS_DIR, "stale.jpg"))
    mt.cleanup_covers(False)
    assert not os.path.exists(os.path.join(db.COVERS_DIR, "stale.jpg"))
    assert os.path.exists(os.path.join(db.COVERS_DIR, "keep.jpg"))
    assert mt.integrity()["missing_covers"]["count"] == 0


def test_titles_and_mojibake():
    orig = "夜の恋人"
    garbled = orig.encode("utf-8").decode("latin-1")
    t = cd("  Spaced   Title​ ", [], title_jp=garbled)
    pv = mt.fix_titles(True)
    assert pv["count"] >= 1
    mt.fix_titles(False)
    assert db.get_cd(t)["title"] == "Spaced Title"
    scan = mt.scan_mojibake()
    assert any(i["id"] == t and i["field"] == "title_jp" for i in scan["items"])
    mt.scan_mojibake(apply=True)
    assert db.get_cd(t)["title_jp"] == orig
    assert mt._demojibake("普通の日本語") is None


def test_mojibake_from_a_western_code_page_and_in_tracks():
    """A Windows zip hands back Shift-JIS names read as cp437 (Fallinüf …), and those can sit in tracks too."""
    good = "Fallin' -清き乙女は淫らな夢に堕とされる"
    win = good.encode("cp932").decode("cp437")
    a = cd(win, [], tracks=[{"no": 1, "title": "01_淫らな夢".encode("cp932").decode("cp437"), "duration": None},
                            {"no": 2, "title": "02 終わり", "duration": 12}])
    b = cd("Café Lumière", [])                     # an accent is not mojibake
    rule = cd("Ruled", [], synopsis="──────────\n本文\n──────────")   # a decorative rule is not mojibake
    scan = mt.scan_mojibake()
    mine = [i for i in scan["items"] if i["id"] == a]
    assert {i["field"] for i in mine} == {"title", "tracks"}
    assert any(i["after"] == good for i in mine)
    assert not [i for i in scan["items"] if i["id"] in (b, rule)]
    mt.scan_mojibake(apply=True)
    rec = db.get_cd(a)
    assert rec["title"] == good
    assert rec["tracks"] == [{"no": 1, "title": "01_淫らな夢", "duration": None},
                             {"no": 2, "title": "02 終わり", "duration": 12}]
    assert db.get_cd(b)["title"] == "Café Lumière"
    assert db.get_cd(rule)["synopsis"] == "──────────\n本文\n──────────"
    assert mt.scan_mojibake()["count"] == 0


def test_orphan_transcripts():
    os.makedirs(os.path.join(transcribe.TRANSCRIPTS_DIR, "deadbeef0000"))
    open(os.path.join(transcribe.TRANSCRIPTS_DIR, "deadbeef0000", "a.srt"), "w").close()
    audio = os.path.join(d, "audio")
    os.makedirs(audio)
    cd("WithAudio", [], audio_dir=audio)
    os.makedirs(os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(audio)))
    r = mt.orphan_transcripts(True)
    assert [f["key"] for f in r["folders"]] == ["deadbeef0000"]
    mt.orphan_transcripts(False)
    assert not os.path.exists(os.path.join(transcribe.TRANSCRIPTS_DIR, "deadbeef0000"))
    assert os.path.exists(os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(audio)))


def test_orphan_archives():
    from core import collection
    from scanning import archives
    import zipfile
    collection.set_options(archive_mode="unzip")
    archives.ARCHIVES_DIR = d + "/arch"
    z = os.path.join(d, "kept.zip")
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("01.mp3", b"x")
    archives.extract(z)
    cd("Zipped", [], audio_dir=z)
    os.makedirs(os.path.join(archives.ARCHIVES_DIR, "stale-123"))
    r = mt.orphan_archives(True)
    assert [f["key"] for f in r["folders"]] == ["stale-123"]
    mt.orphan_archives(False)
    assert not os.path.exists(os.path.join(archives.ARCHIVES_DIR, "stale-123"))
    assert os.path.isdir(archives.effective(z))


def test_invalid_paths_skip_offline_drives():
    import zipfile
    here = os.path.join(d, "here")
    os.makedirs(here)
    z = os.path.join(d, "packed.zip")                       # an archive is a valid audio path, not a folder
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("01.mp3", b"x")
    ok = cd("Ok", [], audio_dir=z)
    gone = cd("Gone", [], audio_dir=os.path.join(d, "moved-away"), local_path=os.path.join(d, "moved-away"))
    fallback = cd("Fallback", [], audio_dir=os.path.join(d, "old-sub"), local_path=here)
    away = os.path.join("Q:" + os.sep, "Drama CDs", "X") if os.name == "nt" else "/media/usb/X"
    off = cd("Unplugged", [], audio_dir=away)
    real_online, real_root = mt._online, mt._root
    mt._root = lambda p: "OFF" if p == away else real_root(p)
    mt._online = lambda r: r != "OFF" and real_online(r)
    try:
        rep = mt.integrity()
        assert {(g["id"], g["field"]) for g in rep["missing_paths"]["sample"]} == {
            (gone, "audio_dir"), (gone, "local_path"), (fallback, "audio_dir")}
        assert rep["offline_drives"] == [{"root": "OFF", "cds": 1}]
        pv = mt.invalid_paths(True)
        assert pv["count"] == 3 and db.get_cd(gone)["audio_dir"]           # preview writes nothing
        mt.invalid_paths(False)
    finally:
        mt._online, mt._root = real_online, real_root
    assert not db.get_cd(gone)["audio_dir"] and not db.get_cd(gone)["local_path"]
    assert db.get_cd(fallback)["audio_dir"] == here
    assert db.get_cd(off)["audio_dir"] == away and db.get_cd(ok)["audio_dir"] == z


def test_backup_roundtrip():
    snap = mt.export_library()
    n = len(snap["cds"])
    assert n and snap["app"] == "otome-cd"
    first = snap["cds"][0]
    db.delete_cd(first["id"])
    r = mt.import_library(snap)
    assert r["added"] == 1 and r["skipped"] == n - 1
    back = [c for c in db.list_cds() if c["title"] == first["title"]][0]
    assert [v["name"] for v in back["voice_actors"]] == [v["name"] for v in first["voice_actors"]]
    assert mt.import_library(snap, replace=True)["updated"] == n
    try:
        mt.import_library({"nope": 1})
        assert False
    except ValueError:
        pass
    assert mt.rebuild_indexes()["removed_tags"] >= 0


def test_ignored_codes():
    from core import library
    rec = {"title": "Gone CD", "source": "otomex", "source_id": "77", "catalog_no": "KDSD-001", "voice_actors": []}
    cd_id = db.insert_cd(dict(rec))
    db.delete_cd(cd_id, ignore=True)
    codes = {r["code"] for r in db.list_ignored()}
    assert {"src:otomex:77", "cat:KDSD001"} <= codes
    # the same CD from another source, matched by catalogue number, is still recognised
    assert db.is_ignored({"source": "rukoji", "source_id": "x", "catalog_no": "kdsd 001"})
    assert library.compare(rec)["status"] == "ignored"
    plain = db.insert_cd({"title": "Plain", "voice_actors": [], "source": "otomex", "source_id": "78"})
    db.delete_cd(plain)                                     # a normal delete remembers nothing
    assert not db.is_ignored({"source": "otomex", "source_id": "78"})
    for c in list(codes):
        db.unignore(c)
    assert library.compare(rec)["status"] == "new"


if __name__ == "__main__":
    test_cv_groups_merge_and_sticky(); test_pin_and_backfill(); test_covers_and_integrity()
    test_titles_and_mojibake(); test_orphan_transcripts(); test_orphan_archives(); test_backup_roundtrip(); test_ignored_codes()
    print("ok")
