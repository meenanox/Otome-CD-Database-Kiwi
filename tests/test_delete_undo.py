"""Deleting a CD and putting it back (db.delete_cds / restore_cds): everything about it returns, and an import in
between can't be lost."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from audio import jiten  # noqa: E402
from core import db, diary, library, listening, mobile_sync, pricewatch, secondhand, shopping  # noqa: E402
from meta import tokuten  # noqa: E402

IGNORE = ("deleted_cds",)


@pytest.fixture(autouse=True)
def tables():
    for m in (listening, diary, pricewatch, shopping, secondhand, mobile_sync, tokuten, jiten):
        m._con()
    with db.transaction() as con:
        for t in ("cds", "voice_actors", "tags", "ignored_codes", "deleted_cds", "diary_items", "diary_sessions", "learning_log",
                  "game_tokuten"):
            con.execute(f"DELETE FROM {t}")


def everything():
    """The whole library, table by table, in an order that doesn't depend on row numbers."""
    con = db.db()
    out = {}
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        if t not in IGNORE:
            out[t] = sorted(json.dumps(dict(r), sort_keys=True, ensure_ascii=False) for r in con.execute(f"SELECT * FROM {t}"))
    return out


def rich_cd(title="Rose Tea", **more):
    """A CD with a row in every table that can point at one."""
    i = db.insert_cd({"title": title, "source": "rukoji", "source_id": title, "catalog_no": title[:4] + "-1", "rating": 4,
                      "notes": "mine", "tags": ["Adult", "Cosy"], "genres": ["Romance"],
                      "voice_actors": [{"name": f"Actor of {title}", "character": "Lord"}], **more})
    listening.record(i, "01.mp3", f"{title}-a", heard_s=50, length_s=50, resume_t=3)
    listening.record(i, "02.mp3", f"{title}-b", heard_s=5, length_s=50)
    diary.save_session({"day": "2026-12-20", "items": [{"kind": "cd", "cd_id": i, "stars": 4, "notes": "lovely"}]})
    diary.log_learning("mined", i, "01.mp3", "言葉")
    diary.set_learning_notes(i, "keigo")
    con = db.db()
    con.execute("INSERT INTO wishlist(cd_id, max_price, added_at) VALUES (?, 5, 't')", (i,))
    con.execute("INSERT INTO price_log(cd_id, store, price, list_price, pct, seen_at) VALUES (?, 's', 1, 2, 3, 't')", (i,))
    con.execute("INSERT INTO jiten_rating(cd_id, data, updated) VALUES (?, '{}', 1)", (i,))
    con.execute("INSERT INTO tag_rejections(cd_id, tag) VALUES (?, 'x')", (i,))
    tokuten.add({"game_title": "Game", "store": "Shop", "title": f"Bonus {title}", "cd_id": i})
    return i


def test_everything_about_a_cd_comes_back():
    i, other = rich_cd(), rich_cd("Neighbour")
    before = everything()
    assert db.delete_cds([i]) == [{"id": i, "title": "Rose Tea"}]
    assert db.get_cd(i) is None and [c["id"] for c in db.list_cds()] == [other]
    assert db.db().execute("SELECT cd_id, title FROM diary_items WHERE title = 'Rose Tea'").fetchone()["cd_id"] is None
    assert db.restore_cds([i]) == [{"id": i, "title": "Rose Tea", "again": False}]
    after = everything()
    for t in before:        # (a diary entry keeps the title it was given in case the CD goes away)
        mine = [r.replace('"title": "Rose Tea"', '"title": null') if t == "diary_items" else r for r in after[t]]
        assert mine == before[t] or after[t] == before[t], t
    cd = db.get_cd(i)
    assert cd["voice_actors"][0]["name"] == "Actor of Rose Tea" and cd["voice_actors"][0]["character"] == "Lord"
    assert cd["audience"] == "Adult" and cd["tags"] == ["Cosy"] and [t["name"] for t in cd["tag_items"] if t["kind"] == "genre"]
    assert not db.db().execute("SELECT * FROM deleted_cds").fetchall()


def test_every_table_that_names_a_cd_is_known():
    tables = {t for t, _ in db.cd_links(db.db())}
    assert {"listens", "listen_state", "wishlist", "price_log", "game_tokuten", "diary_items", "learning_log", "diary_cd_notes",
            "jiten_rating", "cd_tags", "cd_voice_actors", "tag_rejections"} <= tables
    for t in tables:
        assert any(r[5] for r in db.db().execute(f"PRAGMA table_info({t})")), f"{t} needs a primary key to be put back"


def test_a_cd_imported_during_undo_stays():
    record = {"source": "rukoji", "source_id": "77", "title": "Twice", "catalog_no": "TWI-1"}
    old = library.save_record(record)[1]
    db.update_cd(old, {"notes": "typed by me"})
    db.delete_cds([old])
    action, new = library.save_record(record)
    assert action == "added" and new != old
    db.purge_deleted(0)                 # the Undo time is over
    assert db.get_cd(new)["title"] == "Twice" and db.get_cd(old) is None


def test_undo_after_importing_again_keeps_both():
    record = {"source": "rukoji", "source_id": "78", "title": "Both", "catalog_no": "BOT-1"}
    old = library.save_record(record)[1]
    db.update_cd(old, {"notes": "typed by me"})
    db.delete_cds([old])
    new = library.save_record(record)[1]
    assert db.restore_cds([old])[0]["again"] is True
    assert db.get_cd(old)["notes"] == "typed by me" and db.get_cd(old)["source"] is None
    assert db.get_cd(new)["source_id"] == "78"


def test_new_listens_and_new_cds_dont_take_a_deleted_ones_place():
    i = rich_cd()
    db.delete_cds([i])
    new = db.insert_cd({"title": "Later", "voice_actors": [{"name": "Somebody else"}], "tags": ["Other"]})
    assert new > i
    listening.record(new, "01.mp3", "later", heard_s=9)
    db.restore_cds([i])
    count = lambda c: db.db().execute("SELECT COUNT(*) FROM listens WHERE cd_id = ?", (c,)).fetchone()[0]
    assert count(i) == 2 and count(new) == 1
    assert db.get_cd(i)["voice_actors"][0]["name"] == "Actor of Rose Tea"
    assert db.get_cd(new)["voice_actors"][0]["name"] == "Somebody else" and db.get_cd(new)["tags"] == ["Other"]


def test_several_cds_that_point_at_each_other():
    a, b = rich_cd("A side"), rich_cd("B side")
    table = next(t for t, c in db.cd_links(db.db()) if c == "tokuten_cd_id")
    cols = {r[1]: r for r in db.db().execute(f"PRAGMA table_info({table})")}
    row = {"cd_id": a, "tokuten_cd_id": b}
    for name, r in cols.items():        # whatever else the table insists on
        if name not in row and r[3] and r[4] is None and not (r[5] and name == "id"):
            row[name] = 1 if "INT" in r[2].upper() else "x"
    for order in ((a, b), (b, a)):
        db.db().execute(f"DELETE FROM {table}")
        db.db().execute(f"INSERT INTO {table}({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        db.delete_cds(order)
        assert {r["id"] for r in db.restore_cds(order)} == {a, b}
        got = db.db().execute(f"SELECT cd_id, tokuten_cd_id FROM {table}").fetchall()
        assert [tuple(r) for r in got] == [(a, b)]


def test_ignore_is_taken_back_with_the_delete():
    i = db.insert_cd({"title": "Ignored", "catalog_no": "IGN-1"})
    db.delete_cds([i], ignore=True)
    assert db.is_ignored({"catalog_no": "IGN-1"})
    db.restore_cds([i])
    assert not db.is_ignored({"catalog_no": "IGN-1"})


def test_cover_and_memories_go_only_when_it_cant_come_back():
    os.makedirs(db.COVERS_DIR, exist_ok=True)
    cover = os.path.join(db.COVERS_DIR, "undo.jpg")
    open(cover, "wb").close()
    seen = []
    db.on_removed(seen.append)
    try:
        i = db.insert_cd({"title": "Pictured", "cover_path": "undo.jpg"})
        db.delete_cds([i])
        old = (datetime.now(timezone.utc) - timedelta(hours=23)).replace(microsecond=0).isoformat()
        db.db().execute("UPDATE deleted_cds SET deleted_at = ?", (old,))
        db.purge_deleted()
        assert os.path.exists(cover) and not seen
        db.purge_deleted(0)
        assert not os.path.exists(cover) and seen == [{i}] and db.restore_cds([i]) == []
    finally:
        db._on_removed.remove(seen.append)
