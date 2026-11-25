"""Fix track names: UTF-8 / Shift-JIS file names read as cp437 come back, with their sidecar files and history."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
