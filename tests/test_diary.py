"""Diary (core/diary.py): sessions, Count as listened, the linked rating, sync rules, CDs going away, summary."""
import os
import sys
from datetime import date
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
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


# ---------------------------------------------------------------- edits that meet, dates, notes that must not get lost
def note_of(cd):
    return diary.cd_page(cd)["learning_notes"]


def test_an_edit_made_from_an_old_copy_is_refused_and_shows_the_newer_one():
    cd = add_cd("Two windows")
    s = session("2026-04-01", [{"kind": "cd", "cd_id": cd, "notes": "first"}])
    there = diary.save_session(dict(s, notes="typed on the phone"), base=s["updated_at"])
    assert there["updated_at"] > s["updated_at"]                    # even within one second
    with pytest.raises(diary.Conflict) as c:
        diary.save_session(dict(s, notes="typed here"), base=s["updated_at"])
    assert c.value.current["notes"] == "typed on the phone" and c.value.current["updated_at"] == there["updated_at"]
    assert diary.get_session(s["uid"])["notes"] == "typed on the phone"
    assert diary.save_session(dict(there, notes="both"), base=there["updated_at"])["notes"] == "both"
    # no base: a script or an older page, which writes as before. A deleted entry someone still writes in comes back
    gone = diary.delete_session(s["uid"])
    assert diary.save_session(dict(s, notes="still writing"), base=gone["updated_at"])["deleted"] is False


def test_an_edit_here_beats_a_copy_from_a_clock_that_runs_ahead():
    s = session("2026-04-02", [])
    ahead = diary.save_session(dict(s, notes="phone"), "phone", "2031-01-01T00:00:00+00:00")
    mine = diary.save_session(dict(ahead, notes="here, later"), base=ahead["updated_at"])
    assert mine["updated_at"] > "2031-01-01T00:00:00+00:00"
    assert diary.save_session(dict(ahead), "phone", ahead["updated_at"]) is None        # the phone's old copy again
    assert diary.get_session(s["uid"])["notes"] == "here, later"


def test_learning_notes_edited_in_two_places():
    cd = add_cd("Notes twice")
    first = diary.set_learning_notes(cd, "grammar", base="")
    with pytest.raises(diary.Conflict) as c:
        diary.set_learning_notes(cd, "other", base="")
    assert c.value.current["notes"] == "grammar" and note_of(cd) == "grammar"
    second = diary.set_learning_notes(cd, "grammar and more", base=first)
    assert second > first and note_of(cd) == "grammar and more"
    db.db().execute("DELETE FROM diary_cd_notes WHERE cd_id = ?", (cd,))        # nothing stored any more: nothing to clash with
    db.db().commit()
    assert diary.set_learning_notes(cd, "typed on", base=second) and note_of(cd) == "typed on"
    with pytest.raises(ValueError):
        diary.set_learning_notes(987654, "no such CD")


def test_half_typed_years_are_refused_but_a_synced_copy_never_is():
    cd = add_cd("Old date")
    for bad in ("0002-08-15", "0202-08-15", "1979-12-31", "2999-01-01"):
        with pytest.raises(ValueError):
            session(bad, [{"kind": "cd", "cd_id": cd}])
    s = session("2024-08-15", [{"kind": "cd", "cd_id": cd}])
    with pytest.raises(ValueError):
        diary.save_session(dict(s, end_day="9999-01-01"))
    assert diary.get_session(s["uid"])["day"] == "2024-08-15"
    # one saved before this check existed (or on a phone) stays, can be edited, and breaks nothing
    old = diary.save_session({"uid": "old-year", "day": "0202-01-01", "items": [{"kind": "cd", "cd_id": cd, "listened": True}]},
                             "phone", "2026-01-01T00:00:00+00:00")
    assert old["day"] == "0202-01-01"
    assert diary.save_session(dict(old, notes="mine"), base=old["updated_at"])["notes"] == "mine"
    assert 202 not in diary.periods() and all(m >= "1980-01" for m in diary.months())
    assert diary.summary("year", 2026)["hours"] == 0 and diary.calendar("2024-08-01", "2024-08-31")
    diary.delete_session("old-year")


def test_a_sync_takes_edits_of_the_very_second_it_starts_from():
    s = session("2026-04-03", [], notes="just now")
    assert s["uid"] in [x["uid"] for x in diary.changed_since(s["updated_at"])]


def test_deleted_cds_learning_notes_stay_and_come_back():
    cd = add_cd("Notes stay")
    diary.set_learning_notes(cd, "〜ながら")
    db.delete_cds([cd])
    kept = [n for n in diary.entries()["learning"] if n["title"] == "Notes stay"]
    assert [(n["cd_id"], n["notes"], n["gone"]) for n in kept] == [(-cd, "〜ながら", True)]
    assert cd not in [n["cd_id"] for n in diary.all_learning_notes()] and -cd not in [n["cd_id"] for n in diary.all_learning_notes()]
    db.restore_cds([cd])
    assert note_of(cd) == "〜ながら"
    assert [(n["cd_id"], n["gone"]) for n in diary.entries()["learning"] if n["notes"] == "〜ながら"] == [(cd, False)]
    # clearing the notes of a deleted CD on the Entries tab removes them there
    db.delete_cds([cd])
    diary.set_learning_notes(-cd, "")
    assert not [n for n in diary.entries()["learning"] if n["cd_id"] == -cd]


def test_a_later_cd_with_a_deleted_ones_id_keeps_its_own_notes():
    con = db.db()
    for title, text in (("First owner", "about the first"), ("Second owner", "about the second")):
        con.execute("INSERT INTO cds(id, title, added_at) VALUES (99001, ?, ?)", (title, db.now()))
        con.commit()
        diary.set_learning_notes(99001, text)
        db.delete_cds([99001])
        con.execute("DELETE FROM deleted_cds")                      # a day later its id is free again
        con.commit()
    kept = {n["title"]: n["notes"] for n in diary.entries()["learning"] if n["gone"]}
    assert kept["First owner"] == "about the first" and kept["Second owner"] == "about the second"


def test_merging_duplicates_keeps_both_learning_notes():
    a, b, c = add_cd("Same"), add_cd("Same "), add_cd("Same  ")
    diary.set_learning_notes(a, "from a")
    diary.set_learning_notes(b, "from b")
    diary.set_learning_notes(c, "from a")                           # the same text isn't repeated
    with db.transaction() as con:
        diary.merge_into(con, a, [b, c])
    assert note_of(a) == "from a\n\nfrom b" and not note_of(b)


def test_entries_lists_everything_written():
    a, b = add_cd("Entry A"), add_cd("Entry B")
    s1 = session("2020-01-05", [{"kind": "cd", "cd_id": a, "title": "Entry A", "stars": 5, "notes": "lovely", "data": {"scales": {"fluff": 4}}},
                                {"kind": "cd", "cd_id": b, "title": "Entry B"}], end_day="2020-01-07")
    s2 = session("2020-01-06", [], notes="just an evening")
    s3 = session("2020-01-08", [])                                  # nothing in it: not listed
    s4 = session("2020-01-09", [{"kind": "cd", "cd_id": a, "notes": "gone"}])
    diary.delete_session(s4["uid"])
    rows = [r for r in diary.entries()["entries"] if r["day"].startswith("2020-01")]
    assert [(r["session"], r["cd_id"]) for r in rows] == [(s2["uid"], None), (s1["uid"], a), (s1["uid"], b)]
    assert rows[0]["session_notes"] == "just an evening" and s3["uid"] not in [r["session"] for r in rows]
    assert rows[1]["stars"] == 5 and rows[1]["scales"] == {"fluff": 4} and rows[1]["end_day"] == "2020-01-07"
    assert "2020-01" in diary.months() and 2020 in diary.periods()


def test_summary_tells_hours_per_cd_days_and_scales():
    a, b = add_cd("Sum C"), add_cd("Sum D")
    con = db.db()
    for cd, day, sec in ((a, "2019-05-01", 1800), (a, "2019-05-02", 1800), (b, "2019-05-02", 900)):
        con.execute("INSERT INTO listens(cd_id, track, heard_s, played, started_at, device, ext_id) VALUES (?,?,?,?,?,?,?)",
                    (cd, "01.mp3", sec, 0, f"{day}T12:00:00+00:00", "pc", f"{cd}-{day}"))
    con.commit()
    session("2019-05-03", [{"kind": "cd", "cd_id": a, "data": {"scales": {"spice": 5, "angst": 0}}}])
    m = diary.summary("month", 2019, 5)
    assert m["hours_by_cd"] == {str(a): 1.0, str(b): 0.25} and m["days_heard"] == 2 and m["hours"] == 1.25
    assert m["scales"] == {str(a): {"spice": 5}} and m["reviews"] == 0


def test_backup_brings_back_a_deleted_cds_learning_notes():
    cd, cd2 = add_cd("Backup notes"), add_cd("Backup notes gone")
    diary.set_learning_notes(cd, "kept")
    diary.set_learning_notes(cd2, "kept too")
    db.delete_cds([cd2])
    dump = maintenance.export_library()
    con = db.db()
    con.execute("DELETE FROM diary_cd_notes")
    con.commit()
    diary.set_learning_notes(cd, "newer than the backup")
    maintenance.import_library(dump)
    assert note_of(cd) == "newer than the backup"                   # what's here now isn't overwritten
    assert [n["title"] for n in diary.entries()["learning"] if n["notes"] == "kept too"] == ["Backup notes gone"]


def test_the_page_hears_about_a_conflict():
    import app
    post = lambda path, body: app.Handler.api_post(SimpleNamespace(body=lambda: body), path, {})
    cd = add_cd("Over HTTP")
    s = post("/api/diary/session", {"session": {"day": "2026-04-09", "items": [{"kind": "cd", "cd_id": cd}]}})["session"]
    newer = post("/api/diary/session", {"session": dict(s, notes="a"), "base": s["updated_at"]})["session"]
    r = post("/api/diary/session", {"session": dict(s, notes="b"), "base": s["updated_at"]})
    assert "session" not in r and r["conflict"]["notes"] == "a" and r["conflict"]["updated_at"] == newer["updated_at"]
    n = post("/api/diary/cd-notes", {"cd_id": cd, "notes": "x", "base": ""})
    assert n["ok"] and post("/api/diary/cd-notes", {"cd_id": cd, "notes": "y", "base": ""})["conflict"]["notes"] == "x"
    assert post("/api/diary/cd-notes", {"cd_id": cd, "notes": "y", "base": n["updated_at"]})["ok"]
