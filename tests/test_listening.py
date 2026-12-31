"""Listening history (core/listening.py): the played rule, copies and cast talks, status and overrides."""
import math
import os
import struct
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db, listening  # noqa: E402


def tone(path, seconds=2):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(n / 9))) for n in range(8000 * seconds)))


def add_cd(tmp_path, names):
    for n in names:
        tone(tmp_path / n)
    con = db.db()
    cur = con.execute("INSERT INTO cds(title, audio_dir, added_at) VALUES (?,?,?)",
                      (f"CD {tmp_path.name}", str(tmp_path), db.now()))
    con.commit()
    return cur.lastrowid


def test_played_rule():
    assert listening.counts_as_played(90, 100)
    assert not listening.counts_as_played(70, 100)
    assert listening.counts_as_played(70, 100, reached_end=True)        # stopped in the closing music
    assert not listening.counts_as_played(20, 100, reached_end=True)    # seeked to the end
    assert listening.counts_as_played(0, None, reached_end=True)
    assert not listening.counts_as_played(500, None)


def test_extras_and_copies():
    assert listening.is_extra("05 キャストトーク.mp3") and listening.is_extra("Bonus/Free Talk.mp3")
    assert listening.is_extra("06_cast_comment.flac") and not listening.is_extra("03 特典ドラマ.mp3")
    assert listening.unit("WAV/01 本編.wav") == listening.unit("MP3/01 本編.mp3")
    assert listening.unit("SEあり/01 本編.mp3") == listening.unit("SEなし/01 本編.mp3")
    assert listening.unit("01 Track noSE.mp3") == listening.unit("01 Track.mp3")
    assert listening.unit("Disc1/01.mp3") != listening.unit("Disc2/01.mp3")
    assert listening.unit("Disc1\\01.wav") == listening.unit("Disc1/01.flac")


def test_status_from_folder(tmp_path):
    cd = add_cd(tmp_path, ["01 本編.wav", "02 本編.wav", "03 キャストトーク.wav", "MP3/01 本編.mp3"])
    assert listening.summary(cd)["status"] == "unheard"
    s = listening.record(cd, "01 本編.wav", "a", heard_s=2, length_s=2)
    assert (s["status"], s["heard"], s["total"]) == ("progress", 1, 2)
    # the MP3 copy of track 1 doesn't add a track; track 2 finishes it and the cast talk is not needed
    s = listening.record(cd, "02 本編.wav", "b", heard_s=1.95, length_s=2)
    assert (s["status"], s["heard"], s["total"], s["passes"]) == ("finished", 2, 2, 1)
    assert s["first_done"]
    marks = listening.track_marks(cd, listening._folder_tracks(db.get_cd(cd)))
    assert marks[os.path.join("MP3", "01 本編.mp3")]["played"] == 1 and marks["03 キャストトーク.wav"]["extra"]


def test_resent_and_growing_stretch_is_one_row(tmp_path):
    cd = add_cd(tmp_path, ["01.wav", "02.wav"])
    listening.record(cd, "01.wav", "s1", heard_s=0.5, length_s=2)
    listening.record(cd, "01.wav", "s1", heard_s=1.0, length_s=2)
    listening.record(cd, "01.wav", "s1", heard_s=0.7, length_s=2)       # an older copy arriving late
    rows = db.db().execute("SELECT heard_s, played FROM listens WHERE cd_id = ?", (cd,)).fetchall()
    assert [tuple(r) for r in rows] == [(1.0, 0)]


def test_a_track_finished_over_two_stretches(tmp_path):
    cd = add_cd(tmp_path, ["01.wav"])
    listening.record(cd, "01.wav", "x1", heard_s=1.0, length_s=2)
    s = listening.record(cd, "01.wav", "x2", heard_s=0.9, length_s=2)
    assert s["status"] == "finished"


def test_overrides(tmp_path):
    cd = add_cd(tmp_path, ["01.wav", "02.wav"])
    listening.record(cd, "01.wav", "o1", heard_s=2, length_s=2)
    assert listening.set_override([cd], "finished")[cd]["status"] == "finished"
    assert listening.summary(cd)["passes"] == 1
    assert listening.set_override([cd], "finished")[cd]["passes"] == 1        # marking it again isn't a listen
    assert listening.set_override([cd], "auto")[cd]["status"] == "progress"   # back to the real listens
    assert listening.set_override([cd], "unheard")[cd]["status"] == "unheard"
    assert listening.track_marks(cd, listening._folder_tracks(db.get_cd(cd)))["01.wav"]["played"] == 0


def test_resume_newest_wins_and_continue_listening(tmp_path):
    cd = add_cd(tmp_path, ["01.wav", "02.wav"])
    listening.record(cd, "01.wav", "r1", heard_s=1, length_s=2, resume_t=1.0, ended_at="2026-11-07T10:00:00+00:00")
    listening.set_resume(cd, "02.wav", 0.5, at="2026-11-07T09:00:00+00:00")      # older, from a phone
    assert listening.summary(cd)["resume"]["track"] == "01.wav"
    assert cd in listening.continue_listening()
    assert listening.last_played()["cd"] == cd


def test_deleting_a_cd_removes_its_history(tmp_path):
    cd = add_cd(tmp_path, ["01.wav"])
    listening.record(cd, "01.wav", "d1", heard_s=2, length_s=2)
    db.delete_cd(cd)
    assert not db.db().execute("SELECT 1 FROM listens WHERE cd_id = ?", (cd,)).fetchone()
    assert not db.db().execute("SELECT 1 FROM listen_state WHERE cd_id = ?", (cd,)).fetchone()


# ------------------------------------------------------------------ the phone
def test_phone_listens_reach_the_pc_once(tmp_path):
    from core import mobile_sync as ms
    cd = add_cd(tmp_path, ["01.wav", "02.wav"])
    row = {"pc_id": cd, "ext_id": "ph-1", "track": "01.wav", "heard_s": 2, "length_s": 2, "reached_end": 1,
           "started_at": "2026-11-07T08:00:00+00:00", "ended_at": "2026-11-07T08:00:02+00:00", "resume_t": 2}
    out = ms.apply("phone-a", {"listens": [row]})
    assert out["listens_ok"] and out["counts"]["listens"] == 1
    ms.apply("phone-a", {"listens": [row]})                       # resent: still one row
    assert db.db().execute("SELECT COUNT(*) FROM listens WHERE cd_id = ?", (cd,)).fetchone()[0] == 1
    assert listening.summary(cd)["heard"] == 1
    # the index the phone takes back carries the status
    assert next(r for r in ms.index() if r["pc_id"] == cd)["listen"]["status"] == "progress"


def test_phone_store_queues_and_acks(monkeypatch):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                    "src", "mobile", "android", "app", "src", "main", "python"))
    from phone import store
    con = store._con()
    cur = con.execute("INSERT INTO cds(title, added_at) VALUES ('Phone copy', ?)", (db.now(),))
    con.execute("INSERT INTO pc_ids(cd_id, pc_id) VALUES (?, 4242)", (cur.lastrowid,))
    con.commit()
    store.listen(cur.lastrowid, "01.mp3", "ph-x", 40, 100)
    sent = store.pending()["listens"]
    assert [(r["pc_id"], r["heard_s"]) for r in sent] == [(4242, 40)]
    store.ack([], None, sent)
    assert store.pending()["listens"] == []
    store.listen(cur.lastrowid, "01.mp3", "ph-x", 95, 100, reached_end=True)   # the stretch went on
    assert [r["heard_s"] for r in store.pending()["listens"]] == [95]


# ------------------------------------------------------------------ Continue listening: removing a CD from the row
def test_removing_from_continue_listening(tmp_path):
    cd = add_cd(tmp_path, ["01.wav", "02.wav"])
    listening.record(cd, "01.wav", "c1", heard_s=1, length_s=2, resume_t=1.0, ended_at="2026-11-20T10:00:00+00:00")
    assert cd in listening.continue_listening()
    before = listening.summary(cd)
    out = listening.hide_continue(cd, at="2026-11-21T10:00:00+00:00")
    assert out["cont_hidden"] == "2026-11-21T10:00:00+00:00"
    assert cd not in listening.continue_listening()
    # status and the saved spot stay as they were
    assert (out["status"], out["resume"]) == (before["status"], before["resume"])
    # an older listen arriving late (a phone syncing) doesn't bring it back...
    listening.record(cd, "01.wav", "c2", heard_s=1, length_s=2, ended_at="2026-11-20T12:00:00+00:00")
    assert cd not in listening.continue_listening()
    # ...playing it again does
    listening.record(cd, "02.wav", "c3", heard_s=1, length_s=2, ended_at="2026-11-22T09:00:00+00:00")
    assert cd in listening.continue_listening() and listening.summary(cd)["cont_hidden"] is None


def test_a_removal_older_than_the_last_listen_is_ignored(tmp_path):
    cd = add_cd(tmp_path, ["01.wav", "02.wav"])
    listening.record(cd, "01.wav", "old1", heard_s=1, length_s=2, ended_at="2026-11-20T10:00:00+00:00")
    listening.hide_continue(cd, at="2026-11-19T10:00:00+00:00")       # removed on a phone before that listen
    assert cd in listening.continue_listening()


def test_continue_listening_has_no_cap(tmp_path):
    ids = []
    for k in range(10):
        d = tmp_path / f"cd{k}"
        ids.append(add_cd(d, ["01.wav", "02.wav"]))
        listening.record(ids[-1], "01.wav", f"n{k}", heard_s=1, length_s=2, ended_at=f"2026-11-2{k % 10}T10:00:00+00:00")
    assert set(ids) <= set(listening.continue_listening())


def test_a_phone_removal_reaches_the_pc(tmp_path):
    from core import mobile_sync as ms
    cd = add_cd(tmp_path, ["01.wav", "02.wav"])
    listening.record(cd, "01.wav", "p1", heard_s=1, length_s=2, ended_at="2026-11-20T10:00:00+00:00")
    ms.apply("phone-a", {"cont_hides": [{"pc_id": cd, "at": "2026-11-21T08:00:00+00:00"}]})
    assert cd not in listening.continue_listening()
    # the index the phone takes back says so
    assert next(r for r in ms.index() if r["pc_id"] == cd)["listen"]["cont_hidden"] == "2026-11-21T08:00:00+00:00"


def test_progress_survives_a_change_of_format(tmp_path):
    """Convert audio: the WAVs become FLACs, and the CD stays finished with its marks, passes and diary entries."""
    from core import diary
    cd = add_cd(tmp_path, ["Disc1/01 本編.wav", "Disc1/02 本編.wav"])
    one, two = (os.path.join("Disc1", f"0{n} 本編.wav") for n in (1, 2))
    listening.record(cd, one, "fmt-a", heard_s=2, length_s=2)
    listening.record(cd, two, "fmt-b", heard_s=2, length_s=2, resume_t=1.5)
    diary.log_learning("mined", cd, two, "言葉")
    before = listening.summary(cd)
    assert (before["status"], before["passes"]) == ("finished", 1)
    for old in (one, two):
        new = old[:-4] + ".flac"
        os.rename(tmp_path / old, tmp_path / new)
        listening.renamed_track(cd, old.replace(os.sep, "/"), new)
    after = listening.refresh(cd)
    assert after == {**before, "resume": {**before["resume"], "track": two[:-4] + ".flac"}}
    assert diary.cd_page(cd)["words"][0]["track"] == two[:-4] + ".flac"
    # a phone that still has the WAV: its next listen counts for the same track
    s = listening.record(cd, "Disc1/01 本編.wav", "fmt-c", heard_s=2, length_s=2, device="phone")
    s = listening.record(cd, two[:-4] + ".flac", "fmt-d", heard_s=2, length_s=2)
    assert s["passes"] == 2


def test_recheck_brings_back_progress_lost_in_an_earlier_conversion(tmp_path):
    cd = add_cd(tmp_path / "cd", ["01 本編.flac", "02 本編.flac"])
    other = add_cd(tmp_path / "other", ["01 本編.wav", "02 本編.wav"])
    listening.record(other, "01 本編.wav", "other-1", heard_s=2, length_s=2)
    for n in (1, 2):
        listening.record(cd, f"0{n} 本編.wav", f"lost-{n}", heard_s=2, length_s=2)
    db.db().execute("UPDATE listen_state SET status = 'progress', heard = 0, passes = 0 WHERE cd_id = ?", (cd,))
    assert listening.recheck() == [cd]
    s = listening.summary(cd)
    assert (s["status"], s["heard"], s["passes"]) == ("finished", 2, 1)
    assert listening.recheck() == []
