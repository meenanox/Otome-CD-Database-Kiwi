"""Diary (core/diary.py): sessions, Count as listened, the linked rating, sync rules, CDs going away, summary."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db, diary, listening  # noqa: E402
from scanning import maintenance  # noqa: E402


def add_cd(title="CD", rating=None):
    con = db.db()
    cur = con.execute("INSERT INTO cds(title, rating, added_at) VALUES (?,?,?)", (title, rating, db.now()))
    con.commit()
    return cur.lastrowid


def session(day, items, **kw):
    return diary.save_session({"day": day, "items": items, **kw})


def test_session_round_trip_and_calendar():
    cd = add_cd("Round trip")
    s = session("2026-11-07", [{"kind": "cd", "cd_id": cd, "title": "Round trip", "stars": 4, "notes": "good"}],
                notes="evening", time="21:30")
    assert s["uid"] and s["items"][0]["stars"] == 4 and s["notes"] == "evening"
    cal = diary.calendar("2026-11-01", "2026-11-30")
    assert [x["uid"] for x in cal["2026-11-07"]["sessions"]] == [s["uid"]]
    assert diary.for_cd(cd)[0]["notes"] == "good"


def test_count_as_listened_is_editable():
    cd = add_cd("Historic")
    s = session("2023-04-02", [{"kind": "cd", "cd_id": cd, "listened": True}])
    assert listening.summary(cd)["status"] == "finished"
    rows = db.db().execute("SELECT started_at FROM listens WHERE cd_id = ? AND device = 'diary'", (cd,)).fetchall()
    assert len(rows) == 1 and diary.local_day(rows[0][0]) == "2023-04-02"
    assert s["items"][0]["listened"]
    # saving again doesn't add a second listen; moving the day moves it; unticking takes it back
    s = diary.save_session(dict(s, day="2023-04-05"))
    rows = db.db().execute("SELECT started_at FROM listens WHERE cd_id = ? AND device = 'diary'", (cd,)).fetchall()
    assert len(rows) == 1 and diary.local_day(rows[0][0]) == "2023-04-05"
    s["items"][0]["listened"] = False
    diary.save_session(s)
    assert not db.db().execute("SELECT 1 FROM listens WHERE cd_id = ? AND device = 'diary'", (cd,)).fetchone()
    assert "2023-04-05" not in diary.calendar("2023-04-01", "2023-04-30") or \
        not diary.calendar("2023-04-01", "2023-04-30")["2023-04-05"]["cds"]


def test_deleting_a_session_takes_back_its_listens():
    cd = add_cd("Gone")
    s = session("2024-01-01", [{"kind": "cd", "cd_id": cd, "listened": True}])
    diary.delete_session(s["uid"])
    assert diary.get_session(s["uid"])["deleted"]
    assert not db.db().execute("SELECT 1 FROM listens WHERE cd_id = ? AND device = 'diary'", (cd,)).fetchone()


def test_linked_rating_newest_entry_only():
    cd = add_cd("Rated")
    session("2025-06-01", [{"kind": "cd", "cd_id": cd, "stars": 5}])
    assert db.get_cd(cd)["rating"] == 5
    session("2023-01-01", [{"kind": "cd", "cd_id": cd, "stars": 2}])      # an older review doesn't win
    assert db.get_cd(cd)["rating"] == 5
    # changed in the CD panel: diary entries keep their stars, and re-saving an old session doesn't undo it
    db.update_cd(cd, {"rating": 3})
    old = [e for e in diary.for_cd(cd) if e["day"] == "2025-06-01"][0]
    assert old["stars"] == 5
    s = diary.get_session(old["session"])
    diary.save_session(dict(s, notes="edited"))
    assert db.get_cd(cd)["rating"] == 3
    session("2026-02-01", [{"kind": "cd", "cd_id": cd, "stars": 4}])
    assert db.get_cd(cd)["rating"] == 4


def test_synced_copy_newer_wins():
    s = session("2026-03-03", [], notes="pc")
    assert diary.save_session(dict(s, notes="older phone"), "phone", "2000-01-01T00:00:00+00:00") is None
    assert diary.get_session(s["uid"])["notes"] == "pc"
    assert diary.save_session(dict(s, notes="newer phone"), "phone", "2999-01-01T00:00:00+00:00")["notes"] == "newer phone"


def test_deleted_cd_keeps_its_entries():
    cd = add_cd("Doomed title")
    s = session("2026-05-05", [{"kind": "cd", "cd_id": cd, "notes": "loved it"}])
    db.delete_cd(cd)
    it = diary.get_session(s["uid"])["items"][0]
    assert it["cd_id"] is None and it["title"] == "Doomed title" and it["notes"] == "loved it"


def test_learning_log_on_calendar():
    cd = add_cd("Words")
    diary.log_learning("mined", cd, "01.mp3", "恋煩い", ext_id="anki-1")
    diary.log_learning("mined", cd, "01.mp3", "恋煩い", ext_id="anki-1")      # the same note again: one row
    diary.log_learning("mined", cd, "01.mp3", "約束", ext_id="anki-2")
    today = date.today().isoformat()
    chips = diary.calendar(today, today)[today]["learning"]
    assert chips == [{"kind": "words", "cd_id": cd, "words": ["恋煩い", "約束"]}]


def test_summary_numbers():
    cd, cd2 = add_cd("Sum A"), add_cd("Sum B")
    session("2022-03-10", [{"kind": "cd", "cd_id": cd, "listened": True, "stars": 4, "notes": "x"}])
    session("2022-07-01", [{"kind": "cd", "cd_id": cd2, "listened": True}])
    y = diary.summary("year", 2022)
    assert set(y["finished"]) == {cd, cd2} and y["by_bucket"]["finished"][2] == 1 and y["by_bucket"]["finished"][6] == 1
    assert y["stars"] == {str(cd): 4} and y["reviews"] == 1 and y["hours"] == 0      # diary listens aren't timed
    m = diary.summary("month", 2022, 3)
    assert m["finished"] == [cd] and len(m["by_bucket"]["finished"]) == 31
    assert 2022 in diary.periods()


def test_backup_round_trip():
    cd = add_cd("Backed up")
    s = session("2021-09-09", [{"kind": "cd", "cd_id": cd, "stars": 3, "notes": "keep me"}])
    dump = maintenance.export_library()
    assert any(x["uid"] == s["uid"] for x in dump["diary"]["sessions"])
    con = db.db()
    con.execute("DELETE FROM diary_items")
    con.execute("DELETE FROM diary_sessions")
    con.commit()
    maintenance.import_library(dump)
    back = diary.get_session(s["uid"])
    assert back and back["items"][0]["notes"] == "keep me" and back["items"][0]["cd_id"] == cd


def test_phone_sessions_arrive_and_the_answer_carries_the_diary():
    from core import mobile_sync
    cd = add_cd("From the phone")
    payload = {"since": "", "outbox_ids": [], "diary": [
        {"uid": "phone-1", "day": "2026-10-01", "notes": "bus ride", "updated_at": "2026-10-01T10:00:00+00:00",
         "created_at": "2026-10-01T10:00:00+00:00", "deleted": False,
         "items": [{"uid": "pi-1", "kind": "cd", "pc_id": cd, "stars": 3, "listened": True},
                   {"uid": "pi-2", "kind": "cd", "pc_id": 999999}]}]}
    out = mobile_sync.apply("phone-a", payload)
    s = diary.get_session("phone-1")
    assert out["counts"]["diary"] == 1 and s["items"][0]["cd_id"] == cd and s["items"][1]["cd_id"] is None
    assert listening.summary(cd)["status"] == "finished" and db.get_cd(cd)["rating"] == 3
    assert any(x["uid"] == "phone-1" for x in out["diary"]) and out["diary_ok"]
    assert isinstance(out["diary_days"], dict)
    # the same copy again changes nothing
    assert mobile_sync.apply("phone-a", payload)["counts"]["diary"] == 0


def test_entry_spans_from_to_and_keeps_scales():
    cd = add_cd("Long listen")
    s = session("2026-02-03", [{"kind": "cd", "cd_id": cd, "listened": True, "data": {"scales": {"spice": 4, "comedy": 2}}}],
                end_day="2026-02-05")
    cal = diary.calendar("2026-02-01", "2026-02-28")
    assert [d for d in sorted(cal) if any(x["uid"] == s["uid"] for x in cal[d]["sessions"])] ==         ["2026-02-03", "2026-02-04", "2026-02-05"]
    rows = db.db().execute("SELECT started_at FROM listens WHERE cd_id = ? AND device = 'diary'", (cd,)).fetchall()
    assert diary.local_day(rows[0][0]) == "2026-02-05"            # counted on To
    assert diary.get_session(s["uid"])["items"][0]["data"]["scales"] == {"spice": 4, "comedy": 2}
    # a copy without end_day (an older phone) keeps To; an explicit empty one clears it
    no_end = {k: v for k, v in s.items() if k != "end_day"}
    assert diary.save_session(dict(no_end, notes="x"))["end_day"] == "2026-02-05"
    assert diary.save_session(dict(s, end_day=None))["end_day"] is None


def test_cd_page_words_and_learning_notes():
    cd = add_cd("Page")
    diary.log_learning("mined", cd, "01.mp3", "囁く", ext_id="page-1")
    diary.set_learning_notes(cd, "〜てみろ")
    p = diary.cd_page(cd)
    assert [w["word"] for w in p["words"]] == ["囁く"] and p["learning_notes"] == "〜てみろ"


def test_phone_learning_notes_newer_wins():
    cd = add_cd("Notes sync")
    assert diary.learning_notes_synced(cd, "phone", "2026-01-02T00:00:00+00:00")
    assert not diary.learning_notes_synced(cd, "older", "2026-01-01T00:00:00+00:00")
    assert diary.cd_page(cd)["learning_notes"] == "phone"
