"""Continue listening on the phone (phone/api.py continue_list, phone/store.py cont_hide)."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "mobile", "android", "app", "src", "main", "python"))

from phone import api, store  # noqa: E402


def call(method, **args):
    r = json.loads(api.call(method, json.dumps(args)))
    assert r["ok"], r.get("error")
    return r["data"]


def st(status, last, resume=None, hidden=None):
    return {"status": status, "heard": 1, "total": 4, "last_at": last, "cont_hidden": hidden,
            "resume": {"track": resume[0], "t": resume[1], "at": last} if resume else None}


def test_the_row_from_the_index_and_the_phone():
    store.load_index([
        {"pc_id": 1, "title": "Older", "listen": st("progress", "2026-11-20T10:00:00+00:00", ("CD1\01 Prologue.flac", 95))},
        {"pc_id": 2, "title": "Newer", "listen": st("progress", "2026-11-22T10:00:00+00:00", ("02.mp3", 30))},
        {"pc_id": 3, "title": "Done", "listen": st("finished", "2026-11-23T10:00:00+00:00")},
        {"pc_id": 4, "title": "Never", "listen": None},
        {"pc_id": 5, "title": "Removed on the PC",
         "listen": st("progress", "2026-11-19T10:00:00+00:00", hidden="2026-11-21T10:00:00+00:00")},
    ])
    rows = call("continue_list")
    assert [r["title"] for r in rows] == ["Newer", "Older"]
    assert rows[1]["resume"] == {"track": "CD1\01 Prologue.flac", "t": 95, "at": "2026-11-20T10:00:00+00:00"}
    assert rows[0]["on_phone"] is False
    ids = {r["title"]: r["id"] for r in call("library")}

    # started on the phone since the last sync: on the row straight away, at the phone's spot
    store.listen(ids["Never"], "01.mp3", "ph-1", 12, 100, resume_t=12)
    rows = call("continue_list")
    assert rows[0]["title"] == "Never" and rows[0]["resume"]["t"] == 12
    # playing the PC-removed one again on the phone brings it back
    store.listen(ids["Removed on the PC"], "01.mp3", "ph-2", 12, 100, resume_t=20)
    assert "Removed on the PC" in [r["title"] for r in call("continue_list")]


def test_removing_on_the_phone(monkeypatch):
    store.load_index([{"pc_id": 7, "title": "Halfway", "listen": st("progress", "2026-11-20T10:00:00+00:00", ("01.mp3", 5))}])
    cd = next(r["id"] for r in call("library") if r["title"] == "Halfway")
    assert "Halfway" in [r["title"] for r in call("continue_list")]
    call("cont_hide", id=cd)
    assert "Halfway" not in [r["title"] for r in call("continue_list")]
    p = store.pending()
    assert [h["pc_id"] for h in p["cont_hides"]] == [7] and p["cont_hides"][0]["at"]
    store.ack(p["outbox_ids"], None)
    assert store.pending()["cont_hides"] == []
    assert "Halfway" not in [r["title"] for r in call("continue_list")]       # still off until played again
    monkeypatch.setattr(store.db, "now", lambda: "2099-01-01T00:00:00+00:00")      # played again, later
    store.listen(cd, "01.mp3", "ph-h", 30, 100, resume_t=35)
    assert "Halfway" in [r["title"] for r in call("continue_list")]
