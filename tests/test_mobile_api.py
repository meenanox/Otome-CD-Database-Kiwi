"""The calls the phone screens make (mobile/android/app/src/main/python/phone/api.py), minus live search."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mobile", "android", "app", "src", "main", "python"))

from core import db  # noqa: E402
from phone import api, store  # noqa: E402


def call(method, **args):
    r = json.loads(api.call(method, json.dumps(args)))
    assert r["ok"], r.get("error")
    return r["data"]


def test_screens_round_trip():
    store.load_index([{"pc_id": 1, "title": "Midnight Tea Party", "series": "Tea", "catalog_no": "KDSD-00001",
                       "source": "rukoji", "source_id": "10", "cover_url": "https://example.org/c.jpg",
                       "source_url": "https://www.dlsite.com/girls/work/=/product_id/RJ01000001.html"}])
    rows = call("library")
    assert [r["title"] for r in rows] == ["Midnight Tea Party"] and rows[0]["added_here"] is False
    assert call("library", query="tea") and not call("library", query="nothing like it")
    cd_id = rows[0]["id"]

    assert call("edit", id=cd_id, fields={"rating": 4, "notes": "lovely"})["rating"] == 4
    assert call("wish", id=cd_id, on=True)["wished"] is True
    w = call("wishlist")
    assert w["items"][0]["cover_url"] == "https://example.org/c.jpg"
    assert [l["store"] for l in w["items"][0]["links"]] == ["dlsite-girls"]      # picked up from the CD's link
    assert call("library", show="wanted") and not call("library", show="owned")
    assert call("bought", id=cd_id)["owned"] is True
    assert call("wishlist")["items"] == []

    assert call("shop_add", text="RJ01000002")["added"]
    item = call("shopping_list")["items"][0]
    assert call("shop_remove", id=item["id"])["items"] == []

    p = store.pending()
    assert p["edits"][0]["fields"]["owned"][0] is True and p["wish_removes"] == [1] and p["shop_removes"]


def test_errors_come_back_as_messages():
    r = json.loads(api.call("cd", json.dumps({"id": 999999})))
    assert r == {"ok": False, "error": "That CD isn't on the phone any more", "kind": "ValueError", "ms": r["ms"]}
    assert json.loads(api.call("no_such_call"))["error"] == "Unknown call no_such_call"
    assert db.get_cd(999999) is None
