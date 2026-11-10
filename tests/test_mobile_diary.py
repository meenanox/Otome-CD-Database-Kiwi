"""The phone's Diary (phone/diary.py): sessions written here, what goes to the PC, what comes back."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mobile", "android", "app", "src", "main", "python"))

from core import db  # noqa: E402
from phone import api, diary, store  # noqa: E402


def call(method, **args):
    r = json.loads(api.call(method, json.dumps(args)))
    assert r["ok"], r.get("error")
    return r["data"]


def test_phone_diary_round_trip():
    store.load_index([{"pc_id": 7, "title": "Night Bus", "source": "rukoji", "source_id": "7", "adult": True},
                      {"pc_id": 8, "title": "Morning Tea", "source": "rukoji", "source_id": "8"}])
    ids = {c["title"]: c["id"] for c in call("library")}
    night, tea = ids["Night Bus"], ids["Morning Tea"]

    # written on the phone: rated, ticked; the CD's rating follows straight away
    s = call("diary_save", session={"day": "2026-11-08", "notes": "on the train",
                                    "items": [{"kind": "cd", "cd_id": night, "stars": 5, "listened": True}]})["session"]
    assert db.get_cd(night)["rating"] == 5
    m = call("diary_month", start="2026-11-01", end="2026-11-30")
    assert m["days"]["2026-11-08"]["sessions"][0]["notes"] == "on the train" and m["cds"][str(night)]["adult"]

    # it goes to the PC with the PC's id, and is clean once acked
    p = store.pending()
    assert [x["uid"] for x in p["diary"]] == [s["uid"]] and p["diary"][0]["items"][0]["pc_id"] == 7
    store.ack([], db.now(), None, p["diary"])
    assert store.pending()["diary"] == []

    # the PC's copy: an older one doesn't win, a newer one does; its items' PC ids become the phone's
    older = dict(p["diary"][0], notes="stale", updated_at="2000-01-01T00:00:00+00:00",
                 items=[{"uid": "x", "kind": "cd", "cd_id": 8}])
    assert diary.load([older]) == 0
    newer = dict(older, notes="edited on the PC", updated_at="2999-01-01T00:00:00+00:00")
    assert diary.load([newer], {"2026-11-08": {"cds": [{"cd_id": 8, "tracks": [], "logged": False}],
                                               "finished": [8], "learning": []}}) == 1
    day = call("diary_month", start="2026-11-08", end="2026-11-08")["days"]["2026-11-08"]
    assert day["sessions"][0]["notes"] == "edited on the PC" and day["sessions"][0]["items"][0]["cd_id"] == tea
    assert day["finished"] == [tea] and [c["cd_id"] for c in day["cds"]] == [tea]
    assert store.pending()["diary"] == []          # what came from the PC doesn't go back

    # deleting travels as a tombstone and leaves the calendar
    call("diary_delete", uid=s["uid"])
    assert store.pending()["diary"][0]["deleted"]
    assert not call("diary_month", start="2026-11-08", end="2026-11-08")["days"]["2026-11-08"]["sessions"]
    assert call("diary_cd", id=tea)["entries"] == []
