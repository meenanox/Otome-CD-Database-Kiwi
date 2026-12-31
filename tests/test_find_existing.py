"""db.find_existing keeps its view of the library and refreshes only what changed: it must never answer from an old one."""
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
from core import db  # noqa: E402

ASK = [{"catalog_no": "FND-1"}, {"catalog_no": "fnd 1"}, {"catalog_no": "FND-2"}, {"title": "Find Me Vol.1"},
       {"title": "Find Me Vol.2"}, {"title_jp": "さがしてカレシ"}, {"title": "さがしてカレシ(CV：寺島拓篤)★特典付"},
       {"title": "Find Me Vol.1", "catalog_no": "FND-9"}, {"title": "Somebody else"}]


def answers():
    """What find_existing says now; checked against a view built from nothing."""
    kept = [db.find_existing(r) for r in ASK]
    db._existing["con"] = None
    assert kept == [db.find_existing(r) for r in ASK]
    return kept


def test_every_kind_of_change_is_noticed():
    assert set(answers()) == {None}
    a = db.insert_cd({"title": "Find Me Vol.1", "catalog_no": "FND-1"})
    assert answers() == [a, a, None, a, None, None, None, None, None]
    b = db.insert_cd({"title": "Find Me Vol.1", "title_jp": "さがしてカレシ", "catalog_no": "FND 1"})
    assert db.get_cd(b)["catalog_no"] == "FND 1"        # noting the change doesn't disturb the new CD's id
    assert answers()[3:7] == [a, None, b, b]
    db.update_cd(a, {"title": "Find Me Vol.2", "catalog_no": "FND-2"})
    assert answers() == [b, b, a, b, a, b, b, None, None]
    db.delete_cds([b])
    assert answers() == [None, None, a, None, a, None, None, None, None]
    db.restore_cds([b])
    assert answers() == [b, b, a, b, a, b, b, None, None]
    with db.transaction() as con:                       # a module that writes to the table itself
        con.execute("UPDATE cds SET title = 'Somebody else', title_jp = NULL WHERE id = ?", (b,))
    assert answers() == [b, b, a, None, a, None, None, None, b]
    db.merge_cds(a, [b], {"title": "Find Me Vol.1"})
    assert answers() == [None, None, a, a, None, None, None, None, None]
    db.delete_cd(a)
    assert set(answers()) == {None}


def test_another_program_changing_the_library_is_noticed():
    i = db.insert_cd({"title": "Seen from outside"})
    assert db.find_existing({"title": "Seen from outside"}) == i
    con = sqlite3.connect(db.DB_PATH)
    con.execute("UPDATE cds SET title = 'Renamed outside' WHERE id = ?", (i,))
    con.commit()
    con.close()
    assert db.find_existing({"title": "Seen from outside"}) is None
    assert db.find_existing({"title": "Renamed outside"}) == i


def test_a_save_reads_only_the_changed_cds_again(monkeypatch):
    for n in range(40):
        db.insert_cd({"title": f"Many of them {n}", "catalog_no": f"MNY-{n}"})
    db.find_existing({"catalog_no": "MNY-0"})
    read, real = [], db.shop_title_key
    monkeypatch.setattr(db, "shop_title_key", lambda t: (read.append(t), real(t))[1])
    i = db.insert_cd({"title": "One more", "catalog_no": "MNY-40"})
    assert db.find_existing({"catalog_no": "MNY-40"}) == i and set(read) == {"One more", None}
    read.clear()
    db.update_cd(i, {"rating": 5, "notes": "nothing to match by"})
    assert db.find_existing({"catalog_no": "MNY-40"}) == i and not read


def test_a_restored_older_library_is_read_afresh(tmp_path):
    """backup.restore copies another database into the open connection; an older one still lacks columns."""
    old = sqlite3.connect(tmp_path / "old.db")
    old.executescript(db.SCHEMA)
    old.execute("ALTER TABLE cds DROP COLUMN subseries")
    old.execute("INSERT INTO cds(id, title, catalog_no) VALUES (7, 'From the backup', 'OLD-7')")
    old.commit()
    now = db.insert_cd({"title": "Only in the new one", "catalog_no": "NEW-1"})
    assert db.find_existing({"catalog_no": "NEW-1"}) == now
    with db._lock:
        old.backup(db.db())
        db.replaced()
    old.close()
    assert db.find_existing({"catalog_no": "NEW-1"}) is None and db.find_existing({"catalog_no": "OLD-7"}) == 7
    i = db.insert_cd({"title": "Added later", "catalog_no": "NEW-2", "subseries": "2"})
    assert db.find_existing({"catalog_no": "NEW-2"}) == i


def test_nothing_of_it_is_stored_in_the_library():
    db.insert_cd({"title": "Any"})
    db.find_existing({"title": "Any"})
    con = sqlite3.connect(db.DB_PATH)
    assert not con.execute("SELECT name FROM sqlite_master WHERE name LIKE 'changed_cds%' OR type = 'trigger'").fetchall()
    con.close()
