"""Automatic backups (core/backup.py): snapshots, mirrors, pruning, the missing-drive case and restore."""
import json
import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import backup, db  # noqa: E402


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_same_drive", lambda a, b: False)   # tests run on one drive
    for t in ("cds",):
        db.db().execute(f"DELETE FROM {t}")
    db.db().commit()
    os.makedirs(os.path.join(db.DATA_DIR, "covers"), exist_ok=True)
    folder = tmp_path / "backups"
    backup.configure(folder=str(folder))
    s = backup.settings()                    # the settings file outlives a test: forget the last one's backup
    for k in ("last_before_at", "last_error", "same_drive_ok"):
        s.pop(k, None)
    backup._save_settings(s)
    return folder


def add(title):
    con = db.db()
    cur = con.execute("INSERT INTO cds(title, added_at) VALUES (?, ?)", (title, db.now()))
    con.commit()
    return cur.lastrowid


def test_snapshot_has_the_library_and_mirrors_covers_once(setup):
    add("Vol. 1")
    with open(os.path.join(db.DATA_DIR, "covers", "a.jpg"), "wb") as f:
        f.write(b"x" * 10)
    m = backup.make("daily")
    snap = setup / m["name"]
    assert m["cds"] == 1 and (snap / "collection.db").is_file() and (snap / "manifest.json").is_file()
    assert (setup / "covers" / "a.jpg").is_file() and m["mirrored"]["covers"] == 1
    assert backup.make("manual")["mirrored"]["covers"] == 0           # already there
    assert backup.status()["last_ok"] and not backup.status()["due"]


def test_a_backup_that_stopped_halfway_is_not_one(setup, monkeypatch):
    add("Vol. 1")
    real = backup._mirror

    def full(*a):
        raise OSError("disk full")
    monkeypatch.setattr(backup, "_mirror", full)
    assert backup.safe_make("manual") is None and not backup.listing() and not os.listdir(setup)
    monkeypatch.setattr(backup, "_mirror", real)
    m = backup.make("manual")
    os.remove(setup / m["name"] / "manifest.json")                    # as if the PC went off before the end
    assert not backup.listing()
    with pytest.raises(ValueError):
        backup.restore(m["name"])


def test_missing_drive_is_skipped_not_moved(setup, monkeypatch):
    backup.configure(folder="Q:\nowhere\backups") if os.name == "nt" else None
    if os.name != "nt":
        pytest.skip("drive letters are Windows-only")
    assert backup.safe_make("daily") is None
    st = backup.status()
    assert "isn't connected" in st["last_error"]["message"] and not st["drive_ok"]


def test_same_drive_folder_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_same_drive", lambda a, b: True)
    with pytest.raises(ValueError):
        backup.configure(folder=str(tmp_path / "b"))


def test_pruning_keeps_daily_weekly_and_before_and_nothing_foreign(setup):
    setup.mkdir(exist_ok=True)
    (setup / "my own notes").mkdir()                                  # not ours: never touched
    start = datetime(2026, 9, 1, 9, 0)
    for d in range(40):
        at = start + timedelta(days=d)
        name = f"{at:%Y-%m-%d_%H%M} daily"
        (setup / name).mkdir()
        (setup / name / "manifest.json").write_text(json.dumps(
            {"app": "otome-cd-backup", "name": name, "reason": "daily", "made_at": at.isoformat()}))
    for k in range(12):
        name = f"2026-10-01_10{k:02d} before-merge"
        (setup / name).mkdir()
        (setup / name / "manifest.json").write_text(json.dumps(
            {"app": "otome-cd-backup", "name": name, "reason": "before-merge", "made_at": f"2026-10-01T10:{k:02d}:00"}))
    backup._prune(str(setup))
    left = backup.listing(str(setup))
    daily = [m for m in left if m["reason"] == "daily"]
    assert len([m for m in left if m["reason"].startswith("before-")]) == 10
    assert 7 <= len(daily) <= 7 + 4 and daily[0]["made_at"].startswith("2026-10-10")
    assert (setup / "my own notes").is_dir()


def test_before_actions_are_not_doubled(setup):
    assert backup.before("fix series")["reason"] == "before-fix-series"
    assert backup.before("merge") is None                            # minutes later: the first one covers it


def test_a_recent_backup_counts_only_while_it_holds_the_cds(setup):
    from core import listening
    old, other = add("Old"), add("Other")
    assert backup.before("delete", [old])
    assert backup.before_status("delete", [old])["state"] == "recent"
    new = add("Added since")                                          # with notes nobody has a copy of
    assert backup.before_status("delete", [old])["state"] == "recent"
    listening.record(other, "01.mp3", "bk-1", heard_s=5)
    snap = lambda ids=None: backup._holds(setup / backup.settings()["last_before"] / "collection.db", ids)
    assert snap([old]) and not snap([new]) and not snap([other]) and not snap()
    assert backup.before_status("delete", [new]) == {"made": True, "state": "made"}
    assert snap([new, other]) and snap()
    db.update_cd(old, {"notes": "changed"})
    assert not snap([old]) and snap([new])


def test_before_status_tells_a_failure_from_a_recent_backup(setup, monkeypatch):
    assert backup.before_status("delete") == {"made": True, "state": "made"}
    assert backup.before_status("delete")["state"] == "recent"
    s = backup.settings()
    s.pop("last_before_at")
    backup._save_settings(s)
    monkeypatch.setattr(backup, "_same_drive", lambda a, b: True)
    r = backup.before_status("delete")
    assert r["state"] == "failed" and "same drive" in r["message"]
    assert backup.health()["failing"] and "same drive" in backup.health()["message"]
    backup.configure(enabled=False)
    assert backup.before_status("delete")["state"] == "off" and not backup.health()["failing"]
    backup.configure(enabled=True)
    monkeypatch.setattr(backup, "_same_drive", lambda a, b: False)
    assert backup.before_status("delete")["state"] == "made" and not backup.health()["failing"]


def test_restore_puts_the_library_back_and_can_be_undone(setup):
    add("Kept")
    m = backup.make("manual")
    add("Added after")
    out = backup.restore(m["name"])
    titles = [r[0] for r in db.db().execute("SELECT title FROM cds")]
    assert titles == ["Kept"] and out["cds"] == 1
    undo = [b for b in backup.listing() if b["reason"] == "before-restore"]
    assert undo and undo[0]["cds"] == 2


def test_same_drive_folder_can_be_chosen_on_purpose(setup, tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_same_drive", lambda a, b: True)
    folder = str(tmp_path / "same drive")
    with pytest.raises(ValueError, match="same drive"):
        backup.configure(folder=folder)
    st = backup.configure(folder=folder, same_drive_ok=True)
    assert st["same_drive"] and backup.make("manual")["reason"] == "manual"
    backup.configure(folder=folder)                     # saving it again needs no second yes
    with pytest.raises(ValueError, match="same drive"):
        backup.configure(folder=str(tmp_path / "another"))
    with pytest.raises(ValueError, match="data folder"):
        backup.configure(folder=os.path.join(backup.db.DATA_DIR, "backups"), same_drive_ok=True)
