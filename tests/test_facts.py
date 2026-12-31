"""Audience, kind and running time as real values (core/facts.py): reading them, saving them, and older libraries."""
import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
if not os.environ.get("OTOME_DATA_DIR"):
    os.environ["OTOME_DATA_DIR"] = tempfile.mkdtemp(prefix="otome-facts-")

import pytest  # noqa: E402

from core import db, facts, library, mobile_sync, suggest  # noqa: E402
from meta import metadata  # noqa: E402
from scanning import dupes, maintenance  # noqa: E402


def add(title, **kw):
    return db.insert_cd({"title": title, **kw})


def got(cd_id, *fields):
    cd = db.get_cd(cd_id)
    return tuple(cd[f] for f in fields)


# ---------------------------------------------------------------- reading what people write

@pytest.mark.parametrize("text, want", [
    ("Situation CD", ("Situation CD", None, [])), ("situation cd", ("Situation CD", None, [])),
    ("Situation CD [R18]", ("Situation CD", "Adult", [])), ("シチュエーションCD", ("Situation CD", None, [])),
    ("Bonus CD", ("Tokuten (特典)", None, [])), ("ドラマCD (特典)", ("Tokuten (特典)", None, [])),
    ("Talk CD", ("Radio / Talk CD", None, [])), ("Radio CD", ("Radio / Talk CD", None, [])),
    ("BLCD", ("Drama CD", None, ["BL"])), ("Drama CD (All Ages)", ("Drama CD", "All-Ages", [])),
    ("Otome 18+", (None, "Adult", ["Otome"])), ("ASMR", (None, None, ["ASMR"])),
    ("", (None, None, [])), (None, (None, None, []))])
def test_kinds(text, want):
    assert facts.kind_of(text) == want


def test_every_kind_reads_back_as_itself_and_the_page_has_the_same_list():
    for kind in facts.KINDS:
        assert facts.kind_of(kind) == (kind, None, [])
    with open(os.path.join(ROOT, "src", "static", "app.js"), encoding="utf-8") as f:
        page = f.read()
    lists = {n: tuple(json.loads(re.search(rf"const {n} = (\[[^\]]*\]);", page).group(1))) for n in ("CD_TYPES", "AUDIENCES")}
    assert lists == {"CD_TYPES": facts.KINDS, "AUDIENCES": facts.AUDIENCES}


def test_every_kind_the_importers_write_is_known():
    for word in ("Situation CD", "Drama CD", "Bonus CD", "Talk CD", "Reading CD", "Radio CD", "Character CD", "Music", "Tokuten (特典)"):
        assert facts.kind_of(word)[0] in facts.KINDS and not facts.kind_of(word)[2], word


@pytest.mark.parametrize("text, want", [
    ("64:12", 3852), ("1:04:12", 3852), ("１:０４:１２", 3852), ("64分12秒", 3852), ("64 min", 3840), ("約64分", 3840),
    ("1時間4分", 3840), ("1 h 4 min", 3840), ("64", 3840), ("63:52 / ~62:00", 7552), ("2 / 63:52 / 62:00", 7552),
    ("Total 125:52 (63:52 + 62:00)", 7552), ("全2枚 約140分", 8400), ("4:30", 270),
    ("about an hour", None), ("2 discs", None), ("3 months", None), ("00:00", None), ("", None), (None, None)])
def test_lengths(text, want):
    assert facts.seconds(text) == want


def test_length_falls_back_to_a_complete_tracklist():
    timed = [{"title": "a", "duration": "10:00"}, {"title": "b", "duration": "5:30"}]
    assert facts.length({"tracks": timed}) == 930
    assert facts.length({"tracks": timed + [{"title": "c", "duration": None}]}) is None     # half a sum would be wrong
    assert facts.length({"runtime": "64:12", "tracks": timed}) == 3852
    assert facts.length({}) is None


def test_tidy_twice_changes_nothing_more():
    once = facts.tidy({"cd_type": "BLCD [R18]", "tags": ["18+", "Cosy"], "runtime": " 64 min "})
    assert once == {"cd_type": "Drama CD", "audience": "Adult", "tags": ["Cosy", "BL"], "runtime": "64 min", "runtime_s": 3840}
    assert facts.tidy(once) == once


# ---------------------------------------------------------------- saving

def test_a_new_cd_gets_real_values():
    i = add("New one", cd_type="Situation CD [R18]", tags=["Adult", "All-Ages", "Cosy"], runtime="1:04:12")
    assert got(i, "cd_type", "audience", "tags", "runtime", "runtime_s", "length_s") == \
        ("Situation CD", "Adult", ["Cosy"], "1:04:12", 3852, 3852)
    assert got(add("Bare one"), "cd_type", "audience", "runtime_s", "length_s") == (None, None, None, None)


def test_an_edit_changes_only_what_it_names():
    i = add("Edited", cd_type="Drama CD", audience="Adult", runtime="64:12", tags=["Cosy"])
    db.update_cd(i, {"notes": "x", "tags": ["Rainy"]})
    assert got(i, "cd_type", "audience", "runtime_s", "tags") == ("Drama CD", "Adult", 3852, ["Rainy"])
    db.update_cd(i, {"runtime": None, "audience": None})
    assert got(i, "runtime", "runtime_s", "audience") == (None, None, None)
    db.update_cd(i, {"runtime": "64:12", "runtime_s": 5})               # never set by hand
    assert got(i, "runtime_s") == (3852,)
    db.update_cd(i, {"cd_type": "ASMR"})                                # no kind: kept as a tag beside the others
    assert got(i, "cd_type", "tags") == (None, ["ASMR", "Rainy"])
    db.update_cd(i, {"audience": "Toddlers", "notes": "y"})             # from a source: only that field is left out
    assert got(i, "notes", "audience") == ("y", None)


def test_music_typed_as_a_tag_is_the_kind_unless_there_is_another():
    assert got(add("Song", cd_type=None, tags=["Music"]), "cd_type", "tags") == ("Music", [])
    assert got(add("Drama with songs", cd_type="Drama CD", tags=["Music"]), "cd_type", "tags") == ("Drama CD", ["Music"])


def test_an_accepted_suggestion_can_be_the_audience():
    i = add("Suggested", audience="All-Ages")
    db.add_suggested_tags(i, [{"name": "R18"}, {"name": "Rainy night"}])
    assert got(i, "audience", "tags", "edited") == ("Adult", ["Rainy night"], ["audience"])


# ---------------------------------------------------------------- imports

def record(source="dlsite-girls", **kw):
    return {"source": source, "source_id": kw.pop("sid"), "title": kw.pop("title"), "voice_actors": [], "tags": [], **kw}


def test_an_import_may_make_a_cd_adult_but_never_all_ages():
    _, i = library.save_record(record(sid="a1", title="Aud one", catalog_no="AUD-1", tags=["All-Ages"]))
    assert got(i, "audience") == ("All-Ages",)
    other = record("hibiki", sid="h1", title="Aud one", catalog_no="AUD-1", tags=["Otome", "Adult"])
    assert [d["field"] for d in library.compare(other)["diff"]] == ["audience", "tags"]
    library.save_record(other)
    assert got(i, "audience", "tags") == ("Adult", ["Otome"])
    again = record(sid="a1", title="Aud one", catalog_no="AUD-1", tags=["All-Ages"])
    assert library.compare(again)["diff"] == []
    library.save_record(again)
    assert got(i, "audience") == ("Adult",)
    db.update_cd(i, {"audience": "All-Ages"})                           # you say so: no source changes it back
    db.mark_edited(i, ["audience"])
    library.save_record(other)
    assert got(i, "audience") == ("All-Ages",) and "audience" not in [d["field"] for d in library.compare(other)["diff"]]


def test_the_same_length_written_another_way_is_no_change():
    library.save_record(record(sid="l1", title="Length one", runtime="64:12", cd_type="Talk CD"))
    same = record(sid="l1", title="Length one", runtime="1:04:12", cd_type="Radio CD")
    assert library.compare(same)["diff"] == []
    assert [d["field"] for d in library.compare({**same, "runtime": "70:00"})["diff"]] == ["runtime"]


def test_a_match_fills_in_the_audience():
    cd = db.get_cd(add("Match me", runtime="64 min"))
    rec = {"source": "hibiki", "source_id": "m1", "title": "Match me", "cd_type": "Reading CD", "tags": ["R-18"], "runtime": "64:12"}
    data, changes = metadata.plan(cd, rec)
    assert data["audience"] == "Adult" and data["cd_type"] == "Reading CD" and "tags" not in data
    assert "Audience: Adult" in changes and metadata.conflicts(cd, rec) == []           # 64 min agrees with 64:12


def test_merging_asks_when_two_copies_disagree():
    a, b = add("Twin tea party", catalog_no="TWN-1", audience="All-Ages"), add("Twin tea party", catalog_no="TWN-1", audience="Adult")
    plan = dupes.plan([db.get_cd(a), db.get_cd(b)])
    assert [c["field"] for c in plan["conflicts"]] == ["audience"]
    assert dupes.merge([a, b], a, {"audience": b})["audience"] == "Adult"


# ---------------------------------------------------------------- the phone, suggestions, and older libraries

def test_the_phone_still_hears_which_cds_are_adult():
    a, b = add("Phone adult", audience="Adult"), add("Phone other", audience="All-Ages")
    flags = {r["pc_id"]: r["adult"] for r in mobile_sync.index()}
    assert flags[a] is True and flags[b] is False
    with open(os.path.join(ROOT, "src", "mobile", "shared_python.txt"), encoding="utf-8") as f:
        assert "core/facts.py" in f.read().split()                      # core/db.py needs it there too


def test_suggestions_use_the_real_length():
    base = db.get_cd(add("Base", runtime="1 h 2 min", audience="Adult"))
    assert suggest.options(base)["minutes"] == 62 and "Adult" in suggest.options(base)["tags"]
    tracks = [{"title": "a", "duration": "30:00"}, {"title": "b", "duration": "31:00"}]
    pts, why = suggest.score(base, db.get_cd(add("Near", tracks=tracks)), {"length": "similar"})
    assert pts == 1 and why == ["Similar length (61 min)"]


def make_old(cd_id, cd_type, runtime, tags):
    """The CD as a version from before core/facts.py saved it."""
    with db.transaction() as con:
        con.execute("UPDATE cds SET cd_type = ?, runtime = ?, runtime_s = NULL, audience = NULL WHERE id = ?", (cd_type, runtime, cd_id))
        con.execute("DELETE FROM cd_tags WHERE cd_id = ?", (cd_id,))
        for t, origin in tags:
            con.execute("INSERT OR IGNORE INTO tags(name, kind) VALUES (?, 'system')", (t,))
            con.execute("INSERT INTO cd_tags(cd_id, tag_id, origin) SELECT ?, id, ? FROM tags WHERE name = ?", (cd_id, origin, t))


def test_an_older_library_is_brought_up_to_date_once():
    a, b, c = add("Old one"), add("Old two"), add("Old three")
    make_old(a, "BLCD", "約64分", [("Adult", "user"), ("All-Ages", "user"), ("Cosy", "suggested")])
    make_old(b, "Vocal drama something", "about an hour", [])
    make_old(c, "Hypnosis", None, [("Music", "user")])
    before = {i: got(i, "updated_at") for i in (a, b, c)}
    db.replaced()                       # what a start, or a restored backup, does
    assert got(a, "cd_type", "audience", "runtime", "runtime_s", "tags") == ("Drama CD", "Adult", "約64分", 3840, ["BL", "Cosy"])
    assert {t["name"]: t["origin"] for t in db.get_cd(a)["tag_items"]} == {"BL": "user", "Cosy": "suggested"}
    assert got(b, "cd_type", "runtime", "runtime_s") == ("Drama CD", "about an hour", None)         # the words stay
    assert got(c, "cd_type", "tags") == ("Music", ["Hypnosis"])
    assert {i: got(i, "updated_at") for i in (a, b, c)} == before       # not an edit: the phone's changes still count
    con = db.db()
    changes = con.total_changes
    with db.transaction():
        db._settle_facts(con)
    assert con.total_changes == changes                                 # nothing left to do


def test_a_library_without_the_columns_gets_them():
    con = db.db()
    i = add("Older still")
    with db.transaction():
        con.execute("ALTER TABLE cds DROP COLUMN audience")
        con.execute("ALTER TABLE cds DROP COLUMN runtime_s")
        con.execute("UPDATE cds SET runtime = '64:12', cd_type = 'Situation CD [R18]' WHERE id = ?", (i,))
    db.replaced()
    assert got(i, "cd_type", "audience", "runtime_s") == ("Situation CD", "Adult", 3852)


def test_undo_of_a_cd_deleted_before_the_update():
    i = add("Deleted long ago")
    make_old(i, "Bonus CD", "12:00", [("Adult", "user")])
    db.delete_cds([i])
    db.restore_cds([i])
    assert got(i, "cd_type", "audience", "runtime_s", "tags") == ("Tokuten (特典)", "Adult", 720, [])


def test_a_backup_file_from_before_the_update():
    old = {"title": "From a file", "cd_type": "Talk CD", "runtime": "1:00:00", "tags": ["Adult", "Cosy"], "voice_actors": []}
    maintenance.import_library({"cds": [old]})
    i = db.find_existing({"title": "From a file"})
    assert got(i, "cd_type", "audience", "runtime_s", "tags") == ("Radio / Talk CD", "Adult", 3600, ["Cosy"])
    new = next(cd for cd in maintenance.export_library()["cds"] if cd["id"] == i)
    db.delete_cd(i)
    maintenance.import_library({"cds": [new]})
    assert got(db.find_existing({"title": "From a file"}), "cd_type", "audience", "runtime_s") == ("Radio / Talk CD", "Adult", 3600)
