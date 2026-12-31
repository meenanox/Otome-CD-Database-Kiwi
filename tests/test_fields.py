"""What a CD's fields may hold (core/fields.py), and numbers that are never given to another CD."""
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if not os.environ.get("OTOME_DATA_DIR"):
    os.environ["OTOME_DATA_DIR"] = tempfile.mkdtemp(prefix="otome-fields-")

import pytest  # noqa: E402

import app  # noqa: E402
from core import db, fields, library  # noqa: E402
from scanning import maintenance  # noqa: E402


def add(title, **kw):
    return db.insert_cd({"title": title, **kw})


def got(cd_id, *names):
    cd = db.get_cd(cd_id)
    return tuple(cd[n] for n in names)


def test_the_list_and_the_table_name_the_same_fields():
    columns = {r[1] for r in db.db().execute("PRAGMA table_info(cds)")}
    assert columns == set(fields.FIELDS) | set(fields.KEPT_BY_DB)
    given = db.get_cd(add("As it is read"))
    assert set(given) <= columns | set(fields.RELATIONS) | set(fields.MADE_ON_READING)
    assert set(library.COMPARE_FIELDS) | set(library.PROSE_FIELDS) <= set(db.SOURCE_FIELDS)


@pytest.mark.parametrize("name, given, kept", [
    ("rating", 4, 4), ("rating", "4", 4), ("rating", 4.0, 4), ("rating", None, 0), ("rating", "", 0),
    ("owned", True, True), ("owned", 1, True), ("owned", None, False), ("dummy_head", False, None), ("dummy_head", 1, True),
    ("release_date", "2019-05-22", "2019-05-22"), ("release_date", "2019/5/2", "2019-05-02"),
    ("release_date", "2019年5月22日(水)", "2019-05-22"), ("release_date", "2019-05-22T10:00:00", "2019-05-22"),
    ("release_date", "2019.5", "2019-05"), ("release_date", "2019年5月", "2019-05"), ("release_date", "2019", "2019"), ("release_date", " ", None),
    ("series_order", "1.5", 1.5), ("series_order", 0, 0.0), ("series_order", "", None),
    ("jan", 4988001, "4988001"), ("label", "  Moon Label ", "Moon Label"), ("label", " ", None),
    ("notes", " two\n\nlines \n", " two\n\nlines \n"), ("notes", None, ""), ("audio_dir", "D:/CDs/ first", "D:/CDs/ first"),
    ("genres", ["Comedy", " ", None, "Comedy ", "Romance"], ["Comedy", "Romance"]), ("tracks", None, []), ("translations", None, {}),
    ("audience", "R-18", "Adult"),
])
def test_a_value_that_can_be_true_is_stored_the_one_way(name, given, kept):
    assert fields.check({name: given}) == {name: kept} == fields.clean({name: given})
    assert type(fields.check({name: given})[name]) is type(kept)


@pytest.mark.parametrize("name, given, says", [
    ("rating", 99, "1 to 5 stars"), ("rating", -1, "1 to 5 stars"), ("rating", 4.5, "1 to 5 stars"), ("rating", "good", "Rating: “good” isn't a number"),
    ("owned", "false", "In my collection: must be yes or no"), ("favorite", 7, "yes or no"),
    ("release_date", "2019-13-01", "Release date: “2019-13-01” isn't a day that exists"), ("release_date", "2019-02-30", "isn't a day"),
    ("release_date", "2019-05-221", "isn't a date"), ("release_date", "next spring", "isn't a date"), ("release_date", "2019 or 2020", "isn't a date"),
    ("series_order", "first", "isn't a number"), ("series_order", float("nan"), "isn't a number"), ("series_order", float("inf"), "isn't a number"),
    ("title", "  ", "A title is required."), ("title", None, "A title is required."), ("audience", "Toddlers", "The audience is All-Ages or Adult."),
])
def test_a_value_that_cant_be_true_is_refused_when_typed_and_left_out_otherwise(name, given, says, capsys):
    with pytest.raises(ValueError, match=re.escape(says)):
        fields.check({name: given, "label": "x"})
    assert fields.clean({name: given, "label": "x"}) == {"label": "x"}
    assert f"{fields.LABELS[name]} not saved" in capsys.readouterr().out


@pytest.mark.parametrize("wrong", [{"ratign": 3}, {"tracks": "one, two"}, {"tracks": ["one"]}, {"translations": []},
                                   {"title": ["a"]}, {"voice_actors": ["Midorikawa"]}, {"tags": "BL"}])
def test_a_mistake_in_the_code_is_an_error_and_saves_nothing(wrong):
    i = add("Unharmed", notes="mine")
    for save in (lambda: db.update_cd(i, {"notes": "lost", **wrong}), lambda: db.insert_cd({"title": "Never there", **wrong})):
        with pytest.raises(TypeError):
            save()
    assert got(i, "notes") == ("mine",)
    assert not db.db().execute("SELECT 1 FROM cds WHERE title = 'Never there'").fetchone()


def test_a_cd_that_was_read_can_be_saved_again():
    i = add("Round trip", rating=3, release_date="2019", tags=["Cosy"], genres=["Comedy"], runtime="64:12", dummy_head=True,
            voice_actors=[{"name": "Somebody", "character": "A"}], tracks=[{"no": 1, "title": "One", "duration": None}])
    before = db.get_cd(i)
    db.update_cd(i, before)
    after = db.get_cd(i)
    assert {k: v for k, v in after.items() if k != "updated_at"} == {k: v for k, v in before.items() if k != "updated_at"}


def test_leaving_a_relation_out_or_none_keeps_it():
    i = add("Kept cast", voice_actors=[{"name": "Somebody"}], tags=["Cosy"])
    db.update_cd(i, {"voice_actors": None, "tags": None, "rating": 2})
    assert [v["name"] for v in got(i, "voice_actors")[0]] == ["Somebody"] and got(i, "tags", "rating") == (["Cosy"], 2)
    db.update_cd(i, {"voice_actors": [], "tags": []})
    assert got(i, "voice_actors", "tags") == ([], [])


def test_a_sources_mistake_costs_only_that_field():
    rec = {"source": "dlsite-girls", "source_id": "bad1", "title": "Odd entry", "release_date": "2019-02-31", "tracks": "Track 1",
           "label": "Moon", "tags": ["R-18"], "price": 990, "cover_alt_urls": []}
    shown = fields.record(rec)
    assert "release_date" not in shown and "tracks" not in shown and shown["price"] == 990 and shown["audience"] == "Adult"
    assert library.make_preview(None, [rec])["counts"]["new"] == 1
    _, i = library.save_record(rec)
    assert got(i, "label", "release_date", "tracks", "audience") == ("Moon", None, [], "Adult")
    library.save_record({**rec, "release_date": "2019/3/1"})
    assert got(i, "release_date") == ("2019-03-01",)


def test_a_backup_file_keeps_the_name_on_the_cover():
    i = add("Pen names", voice_actors=[{"name": "Somebody", "credited_as": "Nobody"}], rating=4)
    out = json.loads(json.dumps(next(cd for cd in maintenance.export_library()["cds"] if cd["id"] == i)))
    db.delete_cd(i)
    maintenance.import_library({"cds": [{**out, "rating": 99, "made_up": 1}]})
    j = db.find_existing({"title": "Pen names"})
    assert got(j, "voice_actors")[0][0]["credited_as"] == "Nobody" and got(j, "rating") == (0,)


def test_a_cast_that_doesnt_mention_the_characters_keeps_them():
    i = add("Cast", voice_actors=[{"name": "One", "character": "Left", "credited_as": "Uno"}, {"name": "Two", "character": "Right"}])
    cast = lambda: [(v["name"], v["character"], v["credited_as"]) for v in db.get_cd(i)["voice_actors"]]
    db.update_cd(i, {"voice_actors": [{"name": "Two"}, {"name": "One"}, {"name": "Three"}]})
    assert cast() == [("Two", "Right", None), ("One", "Left", "Uno"), ("Three", None, None)]
    db.update_cd(i, {"voice_actors": [{"name": "One", "character": None, "credited_as": None}, {"name": "Two", "character": "Middle"}]})
    assert cast() == [("One", None, None), ("Two", "Middle", None)]


def test_importing_again_from_a_source_without_characters_keeps_them():
    rec = {"source": "dlsite-girls", "source_id": "cast1", "title": "Imported cast", "voice_actors": [{"name": "Somebody", "character": None}]}
    _, i = library.save_record(rec)
    db.update_cd(i, {"voice_actors": [{"name": "Somebody", "character": "Filled in"}]})       # from another source
    library.save_record({**rec, "voice_actors": [{"name": "Somebody", "character": None}, {"name": "New One", "character": "X"}]})
    assert [(v["name"], v["character"]) for v in db.get_cd(i)["voice_actors"]] == [("Somebody", "Filled in"), ("New One", "X")]


# ---------------------------------------------------------------- the page

@pytest.fixture(scope="module")
def call():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def send(method, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)["error"]
    yield send
    srv.shutdown()
    srv.server_close()


def test_the_page_hears_what_is_wrong_and_nothing_is_saved(call):
    i = add("Typed", notes="mine", rating=2)
    for body, says in [({"rating": 99}, "A rating is 1 to 5 stars"), ({"release_date": "2019-02-30"}, "isn't a day that exists"),
                       ({"title": ""}, "A title is required."), ({"ratign": 3}, "no field “ratign”"), ({"source": "x"}, "no field “source”"),
                       ({"id": 5}, "no field “id”"), ({"tracks": "x"}, "Tracklist"), ({"audience": "Toddlers"}, "All-Ages or Adult")]:
        status, why = call("PATCH", f"/api/cds/{i}", {"notes": "lost", **body})
        assert status == 400 and says in why, (body, status, why)
        if "id" not in body:
            status, why = call("POST", "/api/cds", {"title": "Not added", "notes": "x", **body})
            assert status == 400 and says in why, (body, status, why)
    assert got(i, "notes", "rating", "source") == ("mine", 2, None)
    assert not db.db().execute("SELECT 1 FROM cds WHERE title = 'Not added'").fetchone()
    status, cd = call("PATCH", f"/api/cds/{i}", {"release_date": "2019", "rating": 5, "tags": ["Cosy"]})
    assert status == 200 and (cd["release_date"], cd["rating"], cd["tags"]) == ("2019", 5, ["Cosy"])
    status, cd = call("POST", "/api/cds", {"title": "Added by hand", "release_date": "2019-05"})
    assert status == 200 and cd["release_date"] == "2019-05"


def test_a_character_you_typed_counts_as_yours(call):
    i = add("Typed cast", voice_actors=[{"name": "One", "character": "Left"}])
    _, cd = call("PATCH", f"/api/cds/{i}", {"voice_actors": [{"name": "One"}]})
    assert "voice_actors" not in cd["edited"] and cd["voice_actors"][0]["character"] == "Left"
    _, cd = call("PATCH", f"/api/cds/{i}", {"voice_actors": [{"name": "One", "character": "Right"}]})
    assert "voice_actors" in cd["edited"] and cd["voice_actors"][0]["character"] == "Right"


def test_the_page_sends_only_fields_there_are():
    """Every name the form and the bulk edit send is one the server knows."""
    with open(os.path.join(ROOT, "src", "static", "app.js"), encoding="utf-8") as f:
        src = f.read()
    form = src[src.index("async function saveManual"):src.index("// ------------------------------------------------------------ filters wiring")]
    names = set(re.findall(r'"(\w+)"', form[form.index("for (const k of ["):form.index("body[k] =")])) | set(re.findall(r"\bbody\.(\w+) =", form))
    assert len(names) > 20 and names - {"cover_data"} <= set(library.TYPED_FIELDS)


# ---------------------------------------------------------------- numbers

def test_a_number_is_never_given_to_another_cd():
    gone = add("Gone for good")
    db.delete_cd(gone)
    assert add("After a deletion") == gone + 1
    late = add("Deleted, then forgotten")
    db.delete_cds([late])
    db.purge_deleted(older_than_h=-1)                       # its day is over: it can't come back
    assert not db.db().execute("SELECT 1 FROM deleted_cds WHERE cd_id = ?", (late,)).fetchone()
    a, b = add("Merged A"), add("Merged B")
    assert (a, b) == (late + 1, late + 2)
    db.merge_cds(a, [b], {"title": "Merged"})
    assert add("After a merge") == b + 1
    with pytest.raises(TypeError):
        db.insert_cd({"title": "Failed", "nonsense": 1})
    assert add("After a failure") == b + 2                  # nothing was used up


def test_a_restored_backup_doesnt_bring_numbers_back(tmp_path, monkeypatch):
    from core import backup
    monkeypatch.setattr(backup, "_same_drive", lambda a, b: False)
    backup.configure(folder=str(tmp_path / "copies"), enabled=True)
    name = backup.make("manual")["name"]
    known_by_the_phone = add("Added after the backup")
    backup.restore(name)
    assert db.get_cd(known_by_the_phone) is None
    assert add("Added after going back") == known_by_the_phone + 1


def test_an_older_library_starts_from_the_highest_number_it_still_names():
    from core import listening
    listening._con()
    top = add("Newest")
    with db.transaction() as con:
        con.execute("DELETE FROM library_marks")
        con.execute("INSERT INTO deleted_cds(cd_id, title, deleted_at, data) VALUES (?, 'x', '2999-01-01', '{}')", (top + 7,))
    db.replaced()
    assert db.last_cd_id() == top + 7
    with db.transaction() as con:
        con.execute("DELETE FROM deleted_cds WHERE cd_id = ?", (top + 7,))
    assert add("Next") == top + 8


def test_older_libraries_are_put_right_where_it_is_clear():
    odd = {"rating": [99, -2, 3.0, "4", None], "release_date": ["2019/5/2", "2019年5月", "2019-05-22", "2019", "soon"]}
    ids = [add(f"Odd {n}") for n in range(5)]
    with db.transaction() as con:
        for n, i in enumerate(ids):
            con.execute("UPDATE cds SET rating = ?, release_date = ? WHERE id = ?", (odd["rating"][n], odd["release_date"][n], i))
    before = [got(i, "updated_at") for i in ids]
    db.replaced()
    assert [got(i, "rating", "release_date") for i in ids] == [
        (5, "2019-05-02"), (0, "2019-05"), (3, "2019-05-22"), (4, "2019"), (0, "soon")]
    assert [got(i, "updated_at") for i in ids] == before
