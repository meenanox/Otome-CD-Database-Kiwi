"""Saving is all or nothing (db.transaction): a failed save leaves nothing behind for the next one to store."""
import ast
import glob
import os
import re
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
from core import db, listening  # noqa: E402


def on_disk(sql, *args):
    """What another program would see: only what is really saved."""
    con = sqlite3.connect(db.DB_PATH)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def titles():
    return {r[0] for r in on_disk("SELECT title FROM cds")}


def test_a_failed_insert_is_not_saved_by_the_next_one():
    with pytest.raises(AttributeError):
        db.insert_cd({"title": "HALF WRITTEN", "voice_actors": [{"name": 5}]})     # a name must be text: fails after the CD itself
    assert not db.db().in_transaction
    db.insert_cd({"title": "Whole"})
    assert "Whole" in titles() and "HALF WRITTEN" not in titles()


def test_a_failed_update_changes_nothing():
    i = db.insert_cd({"title": "Before", "tags": ["Mine"]})
    with pytest.raises(AttributeError):
        db.update_cd(i, {"title": "After", "voice_actors": [{"name": 5}]})
    cd = db.get_cd(i)
    assert cd["title"] == "Before" and cd["tags"] == ["Mine"]


def test_nothing_is_stored_before_the_outermost_ends():
    with pytest.raises(ZeroDivisionError):
        with db.transaction():
            db.insert_cd({"title": "Inner", "tags": ["Adult"]})      # the tag's other name used to be saved early
            assert "Inner" not in titles()
            1 / 0
    assert "Inner" not in titles()


def test_a_caught_inner_failure_undoes_only_the_inner_part():
    with db.transaction():
        db.insert_cd({"title": "Kept part"})
        with pytest.raises(AttributeError):
            db.insert_cd({"title": "Lost part", "voice_actors": [{"name": 5}]})
    assert "Kept part" in titles() and "Lost part" not in titles()


def test_find_existing_forgets_a_cd_that_was_undone():
    with pytest.raises(ZeroDivisionError):
        with db.transaction():
            i = db.insert_cd({"title": "Undone", "catalog_no": "UND-1"})
            assert db.find_existing({"catalog_no": "UND-1"}) == i
            1 / 0
    assert db.find_existing({"catalog_no": "UND-1"}) is None


def test_after_commit_waits_for_the_save_and_is_dropped_with_it():
    seen = []
    with db.transaction():
        with db.transaction():
            db.after_commit(lambda: seen.append("saved"))
        assert not seen
    assert seen == ["saved"]
    with pytest.raises(ZeroDivisionError):
        with db.transaction():
            db.after_commit(lambda: seen.append("no"))
            1 / 0
    db.after_commit(lambda: seen.append("now"))
    assert seen == ["saved", "now"]


def test_a_modules_tables_survive_a_rollback_around_them():
    db._ready["con"] = None                         # as in a process that hasn't used listening yet
    db.db().execute("DROP TABLE IF EXISTS listens")
    with pytest.raises(ZeroDivisionError):
        with db.transaction():
            listening._con()
            1 / 0
    assert listening._con().execute("SELECT COUNT(*) FROM listens").fetchone()[0] == 0


@pytest.mark.parametrize("end", [lambda c: c.commit(), lambda c: c.rollback(), lambda c: c.executescript("SELECT 1;")])
def test_nothing_can_end_a_transaction_early(end):
    with pytest.raises(RuntimeError, match="transaction"):
        with db.transaction() as con:
            end(con)


def test_no_module_commits_by_itself():
    """Every write goes through db.transaction(); only the catalogs' own database is separate."""
    bad = []
    for path in glob.glob(os.path.join(ROOT, "**", "*.py"), recursive=True):
        rel = os.path.relpath(path, ROOT).replace("\\", "/")
        parts = rel.split("/")
        if (parts[0] in ("tests", "tools", "desktop", "docs", "pytmp", ".venv", "data") or rel == "src/core/db.py"
                or any(p in ("build", ".gradle", "node_modules", "__pycache__") for p in parts)):
            continue
        with open(path, encoding="utf-8") as f:
            src = f.read()
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.Attribute) and n.attr in ("commit", "rollback"):
                line = src.splitlines()[n.lineno - 1]
                if not re.search(r"catalogs\.conn\(\)", line):
                    bad.append(f"{rel}:{n.lineno}")
    assert not bad
