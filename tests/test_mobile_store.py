"""The phone's own storage (mobile/android/app/src/main/python/phone/store.py)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "mobile", "android", "app", "src", "main", "python"))

import pytest  # noqa: E402

from core import db, pricewatch, shopping  # noqa: E402
from phone import store  # noqa: E402


def pc(pc_id, title, **kw):
    return {"pc_id": pc_id, "title": title, "source": "rukoji", "source_id": str(pc_id * 10),
            "catalog_no": f"KDSD-{pc_id:05d}", "owned": False, "rating": 0, "notes": "", "formats": [], **kw}


def record(source_id, title, catalog_no=None):
    return {"source": "dlsite-girls", "source_id": source_id, "title": title, "catalog_no": catalog_no,
            "source_url": f"https://www.dlsite.com/girls/work/=/product_id/{source_id}.html"}


@pytest.fixture(autouse=True)
def fresh():
    con = db.db()
    store._con()
    pricewatch._con()
    shopping._con()
    for table in ("outbox", "pc_ids", "phone_meta", "wish_offers", "wish_links", "wishlist", "price_log",
                  "shop_log", "shop_items", "cds"):
        con.execute(f"DELETE FROM {table}")
    con.commit()


def cd_for(pc_id):
    return db.db().execute("SELECT cd_id FROM pc_ids WHERE pc_id = ?", (pc_id,)).fetchone()[0]


def test_index_answers_already_in_library():
    assert store.load_index([pc(1, "Midnight Tea Party"), pc(2, "Clockwork Butler")]) == \
        {"added": 2, "updated": 0, "adopted": 0, "removed": 0}
    assert store.check({"title": "Clockwork Butler"})["status"] == "in_library"
    assert store.check({"catalog_no": "kdsd-00001", "title": "something else"})["status"] == "in_library"
    assert store.check(record("RJ01000001", "Snowfall Shrine"))["status"] == "new"


def test_index_keeps_the_pc_added_date_and_sort_fields():
    when = "2026-01-02T03:04:05+00:00"
    store.load_index([pc(1, "Midnight Tea Party", title_jp="夜会", title_romaji="Yakai", title_en="Midnight Tea",
                         series="Tea", series_order=2, label="Lune", added_at=when)])
    cd = db.get_cd(cd_for(1))
    assert (cd["title_romaji"], cd["title_en"], cd["series_order"], cd["label"], cd["added_at"]) == \
        ("Yakai", "Midnight Tea", 2, "Lune", when)
    store.load_index([pc(1, "Midnight Tea Party", added_at=when)])       # a later sync keeps it too
    assert db.get_cd(cd["id"])["added_at"] == when


def test_add_away_waits_for_review_and_is_not_added_twice():
    store.load_index([pc(1, "Midnight Tea Party")])
    res = store.add(record("RJ01000001", "Snowfall Shrine"))
    assert res["status"] == "added"
    assert store.add(record("RJ01000001", "Snowfall Shrine"))["status"] == "added_away"
    assert store.add({"title": "Midnight Tea Party"})["status"] == "in_library"
    p = store.pending()
    assert [a["record"]["title"] for a in p["adds"]] == ["Snowfall Shrine"]
    assert p["adds"][0]["ref"] == res["cd_id"] and p["adds"][0]["record"]["source_id"] == "RJ01000001"
    assert p["adds"][0]["user"]["owned"] is False


def test_edits_merge_per_field_and_survive_an_index_refresh():
    store.load_index([pc(1, "Midnight Tea Party")])
    cd_id = cd_for(1)
    store.edit(cd_id, {"rating": 4})
    store.edit(cd_id, {"notes": "lovely", "rating": 5})
    edits = store.pending()["edits"]
    assert len(edits) == 1 and edits[0]["pc_id"] == 1
    assert {f: v[0] for f, v in edits[0]["fields"].items()} == {"rating": 5, "notes": "lovely"}
    store.load_index([pc(1, "Midnight Tea Party", rating=2, notes="")])     # PC hasn't heard yet
    cd = db.get_cd(cd_id)
    assert (cd["rating"], cd["notes"]) == (5, "lovely")


def test_only_quick_edit_fields_change_on_the_phone():
    store.load_index([pc(1, "Midnight Tea Party")])
    with pytest.raises(ValueError):
        store.edit(cd_for(1), {"title": "Renamed", "glossary": "x"})


def test_pc_import_of_a_phone_add_is_adopted_with_its_wishlist():
    res = store.add(record("RJ01000001", "Snowfall Shrine"))
    pricewatch.add(res["cd_id"])
    store.ack(store.pending()["outbox_ids"])
    assert store.summary()["awaiting_review"] == 1
    counts = store.load_index([pc(7, "Snowfall Shrine", source="dlsite-girls", source_id="RJ01000001",
                                  catalog_no=None)])
    assert counts["adopted"] == 1 and counts["added"] == 0
    assert cd_for(7) == res["cd_id"]
    assert pricewatch.item(res["cd_id"])
    s = store.summary()
    assert (s["awaiting_review"], s["added_here"], s["wishlist"]) == (0, 0, 1)


def test_a_cd_back_under_a_new_pc_id_keeps_its_copy():
    """Paired to another PC (the demo one), or deleted and re-added on the PC: no UNIQUE error."""
    store.load_index([pc(1, "Demo CD", source="demo", source_id="1"), pc(3, "Midnight Tea Party")])
    tea = cd_for(3)
    pricewatch.add(tea)
    real = pc(700, "Midnight Tea Party", source_id="30", catalog_no="KDSD-00003")
    counts = store.load_index([real, pc(701, "Clockwork Butler")])
    assert (counts["adopted"], counts["added"], counts["removed"]) == (1, 1, 1)
    assert cd_for(700) == tea and pricewatch.item(tea)
    assert store.summary()["library_index"] == 2


def test_an_old_id_that_means_another_cd_now():
    """The new PC's id 3 is a different CD; the phone's own copy of that CD (old id 5) takes it."""
    store.load_index([pc(3, "Midnight Tea Party"), pc(5, "Clockwork Butler")])
    butler = cd_for(5)
    counts = store.load_index([pc(3, "Clockwork Butler", source_id="50", catalog_no="KDSD-00005")])
    assert counts["removed"] == 1 and cd_for(3) == butler
    assert [c["title"] for c in db.list_cds()] == ["Clockwork Butler"]


def test_cds_gone_from_the_pc_leave_the_phone():
    store.load_index([pc(1, "Midnight Tea Party"), pc(2, "Clockwork Butler")])
    pricewatch.add(cd_for(2))
    store.edit(cd_for(2), {"rating": 3})
    assert store.load_index([pc(1, "Midnight Tea Party")])["removed"] == 1
    s = store.summary()
    assert (s["library_index"], s["wishlist"], s["outbox"]) == (1, 0, 0)


def test_bought_marks_owned_and_tells_the_pc():
    store.load_index([pc(1, "Midnight Tea Party")])
    cd_id = cd_for(1)
    pricewatch.add(cd_id)
    store.bought(cd_id)
    assert db.get_cd(cd_id)["owned"] is True
    p = store.pending()
    assert p["wish_removes"] == [1] and p["wishlist"] == []
    assert p["edits"][0]["fields"]["owned"][0] is True


def test_wishlist_and_price_history_travel_with_pc_ids_or_refs():
    store.load_index([pc(1, "Midnight Tea Party")])
    added = store.add(record("RJ01000001", "Snowfall Shrine"))["cd_id"]
    pricewatch.add(cd_for(1), max_price=1500)
    pricewatch.add(added)
    pricewatch.record(cd_for(1), "dlsite-girls", pricewatch.offer(1320, 1650))
    p = store.pending()
    assert sorted((tuple(sorted(w)) for w in p["wishlist"])) == sorted([
        ("added_at", "links", "max_price", "pc_id"), ("added_at", "links", "max_price", "ref")])
    assert [(l["pc_id"], l["price"]) for l in p["price_log"]] == [(1, 1320)]


def test_ack_clears_the_outbox_and_moves_the_price_window():
    store.load_index([pc(1, "Midnight Tea Party")])
    store.edit(cd_for(1), {"owned": True})
    item_id = shopping.add("RJ01000002")["added"][0]["id"]
    store.shop_remove(item_id)
    p = store.pending()
    assert p["shop_removes"] and len(p["outbox_ids"]) == 2
    store.ack(p["outbox_ids"], synced_at="2999-01-01T00:00:00+00:00")
    p = store.pending()
    assert (p["outbox_ids"], p["edits"], p["shop_removes"], p["since"]) == \
        ([], [], [], "2999-01-01T00:00:00+00:00")


# ---------------------------------------------------------------- the PC's lists, mirrored after a sync

URL = "https://www.dlsite.com/girls/work/=/product_id/RJ0100000{}.html"


def pc_lists(wish=(), shop=()):
    return {"wishlist": [{"pc_id": p, "max_price": m, "added_at": "2026-11-01T00:00:00+00:00",
                          "checked_at": "2026-11-08T00:00:00+00:00"} for p, m in wish],
            "wish_links": [{"pc_id": p, "store": "dlsite-girls", "url": URL.format(p)} for p, _ in wish],
            "wish_offers": [{"pc_id": p, "store": "dlsite-girls", "price": 1400, "list_price": 2000, "pct": 30,
                             "ends": None, "in_stock": 1, "error": None, "checked_at": "2026-11-08T00:00:00+00:00"}
                            for p, _ in wish],
            "price_log": [{"pc_id": p, "store": "dlsite-girls", "price": 1400, "list_price": 2000, "pct": 30,
                           "seen_at": "2026-11-08T00:00:00+00:00"} for p, _ in wish],
            "shop_items": [{"store": "dlsite-girls", "url": URL.format(n), "title": t, "note": "", "max_price": 0,
                            "price": 990, "list_price": 1100, "pct": 10, "ends": None, "in_stock": 1, "error": None,
                            "cover_url": None, "maker": None, "added_at": "2026-11-01T00:00:00+00:00",
                            "checked_at": "2026-11-08T00:00:00+00:00"} for n, t in shop],
            "shop_log": [{"url": URL.format(n), "price": 990, "list_price": 1100, "pct": 10,
                          "seen_at": "2026-11-08T00:00:00+00:00"} for n, _ in shop]}


SENT = "2026-11-08T12:00:00+00:00"


def test_the_pcs_lists_come_to_the_phone():
    store.load_index([pc(1, "Midnight Tea Party"), pc(2, "Clockwork Butler")])
    counts = store.load_lists(pc_lists(wish=[(1, 1800)], shop=[(9, "Moonlit Tea")]), SENT)
    assert counts == {"wish_added": 1, "wish_removed": 0, "shop_added": 1, "shop_removed": 0, "prices": 2}
    w = pricewatch.listing()["items"]
    assert [(i["title"], i["max_price"], i["best"]["price"]) for i in w] == [("Midnight Tea Party", 1800, 1400)]
    assert len(pricewatch.item(cd_for(1))["history"]) == 1
    s = shopping.listing()["items"]
    assert [(i["title"], i["price"]) for i in s] == [("Moonlit Tea", 990)]
    again = store.load_lists(pc_lists(wish=[(1, 1500)], shop=[(9, "Moonlit Tea")]), SENT)
    assert again["prices"] == 0 and again["wish_added"] == 0                  # nothing twice
    assert pricewatch.item(cd_for(1))["max_price"] == 1500                      # the PC's target wins


def test_removed_on_the_pc_leaves_the_phone_but_new_and_unreviewed_stay():
    store.load_index([pc(1, "Midnight Tea Party"), pc(2, "Clockwork Butler")])
    store.load_lists(pc_lists(wish=[(1, 0), (2, 0)], shop=[(8, "Old Tea"), (9, "Moonlit Tea")]), SENT)
    mine = store.add(record("RJ01000005", "Snowfall Shrine"))["cd_id"]          # added here, not reviewed yet
    pricewatch.add(mine)
    counts = store.load_lists(pc_lists(wish=[(2, 0)], shop=[(9, "Moonlit Tea")]), SENT)
    assert counts["wish_removed"] == 1 and counts["shop_removed"] == 1
    titles = sorted(i["title"] for i in pricewatch.listing()["items"])
    assert titles == ["Clockwork Butler", "Snowfall Shrine"]
    assert [i["title"] for i in shopping.listing()["items"]] == ["Moonlit Tea"]
    sent = db.now()
    pricewatch.add(cd_for(1))                                                   # wished during the sync itself
    assert store.load_lists(pc_lists(wish=[(2, 0)], shop=[(9, "Moonlit Tea")]), sent)["wish_removed"] == 0


def test_the_newer_price_reading_wins():
    store.load_index([pc(1, "Midnight Tea Party")])
    store.load_lists(pc_lists(wish=[(1, 0)]), SENT)
    con = db.db()
    con.execute("UPDATE wish_offers SET price = 1200, checked_at = '2026-11-09T00:00:00+00:00'")
    con.commit()
    store.load_lists(pc_lists(wish=[(1, 0)]), SENT)                            # the PC's is older
    assert pricewatch.listing()["items"][0]["best"]["price"] == 1200
