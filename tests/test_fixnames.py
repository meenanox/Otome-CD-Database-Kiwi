"""Fix track names: UTF-8 / Shift-JIS file names read as cp437 come back, with their sidecar files and history."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db, listening
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from audio import transcribe
transcribe.TRANSCRIPTS_DIR = d + "/transcripts"
from scanning import fixnames as fn


def garble(s, enc="utf-8"):
    return s.encode(enc).decode("cp437")


def test_fix_name():
    assert fn.fix_name(garble("【ブン】01 涼 ―お兄ちゃんの秘密―.mp3")) == ("【ブン】01 涼 ―お兄ちゃんの秘密―.mp3", "utf-8")
    assert fn.fix_name(garble("01 トラック.mp3", "cp932"))[0] == "01 トラック.mp3"
    # a Shift-JIS name with no kana in it is still certain when cp437 graphics went in and kanji came out
    assert fn.fix_name("01 Sie gehen verloren -û└Äq-.mp3")[0] == "01 Sie gehen verloren -迷子-.mp3"
    # …but a decorative rule of ─ is not Japanese, however it decodes
    assert fn.fix_name("──────────────────") is None
    for fine in ("01 Track.mp3", "café.mp3", "01 トラック.mp3", "Ünïcode.wav", ""):
        assert fn.fix_name(fine) is None


def test_rename_on_disk_with_sidecars_and_history():
    good = "01 涼 ―お兄ちゃんの秘密―"
    audio = os.path.join(d, "RJ01654478")
    os.makedirs(audio)
    for ext in (".mp3", ".srt"):
        open(os.path.join(audio, garble(good) + ext), "w").close()
    key = transcribe._dir_key(audio)
    store = os.path.join(transcribe.TRANSCRIPTS_DIR, key)
    os.makedirs(store)
    open(os.path.join(store, garble(good) + ".sum.json"), "w").close()
    cid = db.insert_cd({"title": "涼", "audio_dir": audio, "tracks": [{"no": 1, "title": "涼 ―お兄ちゃんの秘密―"}]})
    with db._lock:
        con = listening._con()
        con.execute("INSERT INTO listens(cd_id, track, heard_s, length_s, played, started_at, ended_at, device, ext_id) "
                    "VALUES (?, ?, 5, 10, 1, 't', 't', 'pc', 'x1')", (cid, garble(good) + ".mp3"))
        con.commit()
    pre = fn.fix_track_names(dry_run=True)
    assert pre["found"] == 3 or pre["found"] == 2          # .mp3 + .srt (stored one has an unknown extension too)
    assert os.path.exists(os.path.join(audio, garble(good) + ".mp3"))      # a preview changes nothing
    assert all(i["confirmed"] for i in pre["items"] if i["kind"] == "file")
    done = fn.fix_track_names(dry_run=False)
    assert not done["errors"]
    assert sorted(os.listdir(audio)) == sorted([good + ".mp3", good + ".srt"])
    assert os.listdir(store) == [good + ".sum.json"]
    with db._lock:
        assert db.db().execute("SELECT track FROM listens WHERE cd_id = ?", (cid,)).fetchone()[0] == good + ".mp3"
    assert fn.fix_track_names(dry_run=True)["found"] == 0


def test_a_cd_folder_of_its_own_is_renamed_too():
    """A Windows zip folder name (cp437 over Shift-JIS) is a garbled name like any other, and the library,
    transcript store and source id have to follow it."""
    good = "Fallin' -清き乙女は淫らな夢に堕とされる"
    bad = garble(good, "cp932")
    parent = os.path.join(d, "cdroot")
    os.makedirs(parent)
    audio = os.path.join(parent, bad)
    os.makedirs(audio)
    open(os.path.join(audio, garble("01_淫らな夢", "cp932") + ".mp3"), "w").close()
    store = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(audio))
    os.makedirs(store)
    open(os.path.join(store, "01_淫らな夢.srt"), "w").close()
    cid = db.insert_cd({"title": bad, "audio_dir": audio, "local_path": audio, "source": "folder",
                        "source_id": bad, "tracks": [{"no": 1, "title": garble("01_淫らな夢", "cp932")}]})
    pre = fn.fix_track_names(dry_run=True, cd_id=cid)
    assert [(i["kind"], i["after"]) for i in pre["items"] if i["kind"] == "folder"] == [("folder", good)]
    assert not [i for i in pre["items"] if i["skip"]]       # the garbled catalogue still confirms the file
    done = fn.fix_track_names(dry_run=False, cd_id=cid)
    assert not done["errors"]
    new = os.path.join(parent, good)
    assert os.path.isdir(new) and not os.path.exists(audio)
    assert os.listdir(new) == ["01_淫らな夢.mp3"]
    rec = db.get_cd(cid)
    assert rec["audio_dir"] == new and rec["local_path"] == new and rec["source_id"] == good
    new_store = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(new))
    assert os.listdir(new_store) == ["01_淫らな夢.srt"] and not os.path.exists(store)
    assert fn.fix_track_names(dry_run=True, cd_id=cid)["found"] == 0


def test_a_garbled_folder_inside_the_cd_keeps_it_in_place():
    """Only the CD's own folder can move the CD: a garbled folder inside it is renamed where it is."""
    audio = os.path.join(d, "RJ01144144")
    os.makedirs(os.path.join(audio, "01.û{ò╥"))
    os.makedirs(os.path.join(audio, "02.ëµæ£"))
    cid = db.insert_cd({"title": "RJ01144144", "audio_dir": audio, "source": "folder", "source_id": "RJ01144144"})
    done = fn.fix_track_names(dry_run=False, cd_id=cid)
    assert not done["errors"]
    assert db.get_cd(cid)["audio_dir"] == audio
    assert os.path.isdir(audio)
    assert sorted(os.listdir(audio)) == ["01.本編", "02.画像"]
