"""Check rukoji for updates: grouping, unticking new series, and when the checkpoint moves."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import library, rukoji_updates as ru
from importers.rukoji import NAV_LINK

HAVE = db.insert_cd({"title": "Kyuuketsu Darling case.1", "series": "Kyuuketsu Darling", "catalog_no": "MMCC-4360",
                     "source": "rukoji", "source_id": "1", "source_url": "https://rukoji.com/posts/kd1/"})


def rec(sid, title, series=None, **kw):
    return {"title": title, "series": series, "cd_type": "Situation CD", "source": "rukoji", "source_id": sid,
            "source_url": f"https://rukoji.com/posts/{sid}/", **kw}


class Fake:
    def __init__(self, records, posted, newest="2026-11-02T16:41:16", truncated=False):
        self.res = {"records": records, "posted": posted, "newest": newest, "total": len(records) + 2,
                    "truncated": truncated}
        self.since = None

    def changed_since(self, since):
        self.since = since
        return self.res


def test_groups_and_checkpoint():
    src = Fake([rec("9", "Brand New Series 1", "Brand New"),
                rec("8", "Old Post Just Edited", "Someone Else"),
                rec("2", "Kyuuketsu Darling case.2", "kyuuketsu  darling"),
                rec("1", "Kyuuketsu Darling case.1", "Kyuuketsu Darling", catalog_no="MMCC-4360", label="Marine")],
               {"9": True, "8": False, "2": True, "1": False})
    assert ru.status()["first"]
    p = ru.check(src, "2026-10-20")
    assert src.since == "2026-10-20T00:00:00"
    assert [it["group"] for it in p["items"]] == ["in_your_series", "updated", "new_series", "new_series"]
    assert [it.get("untick", False) for it in p["items"]] == [False, False, True, True]
    assert p["groups"]["new_series"] == 2 and p["skipped_posts"] == 2
    assert ru.status()["first"]                     # not imported yet, so the window stays open
    job = library.start_import(p["preview_id"], keys=[p["items"][0]["key"]])
    for _ in range(100):
        if job["state"] == "done":
            break
        time.sleep(0.05)
    st = ru.status()
    assert not st["first"] and st["since"] == "2026-11-02T16:41:16"


def test_nothing_to_import_moves_on():
    p = ru.check(Fake([], {}, newest="2026-11-04T09:00:00"), None)
    assert p["checkpoint_saved"] and ru.status()["since"] == "2026-11-04T09:00:00"


def test_series_nav_links_are_not_series():
    assert NAV_LINK.search("<< Previous") and NAV_LINK.search("Next >>")
    assert not NAV_LINK.search("Kyuuketsu Darling") and not NAV_LINK.search("Nextage")
