"""Adding a CD from a shop's search results reads the product page first.

An all-source search asks the shops for names only (a page fetch per hit would make it crawl), so the
record it hands to the import can be no more than a title, a price and a picture. Importing used to save
exactly that, which is how a CD ends up with no story, cast or tracklist while its shop page has them all.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from core import db

_d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = _d, os.path.join(_d, "covers"), os.path.join(_d, "c.db")
os.makedirs(db.COVERS_DIR)

import importers                     # noqa: E402  (after the database is pointed at the temp folder)
from core import library             # noqa: E402

URL = "https://www.stellaworth.co.jp/shop/item.php?item_id=zsKBDLusuLB"
THIN = {"source": "stellaworth", "source_id": "zsKBDLusuLB", "source_url": URL,
        "title": "おとどけカレシ Cherish Vol.3 真田一虎(CV：寺島拓篤)★特典付",
        "title_jp": "おとどけカレシ Cherish Vol.3 真田一虎(CV：寺島拓篤)★特典付",
        "voice_actors": [], "tags": [], "links": [{"label": "Stellaworth", "url": URL, "note": "税込￥2,640"}],
        "release_date": None, "synopsis": None, "tracks": []}
FULL = dict(THIN, synopsis="大手の企業でキャリアウーマンとして日々忙しく働くアナタは、",
            release_date="2019-10-23", scenario="晴日 青", illustrator="小島ちな",
            tracks=[{"no": 1, "title": "First day", "duration": None}],
            voice_actors=[{"name": "寺島拓篤", "name_jp": "寺島拓篤", "character": "真田一虎"}])


class StubSource:
    """A shop source whose product page is FULL and whose search hit is THIN."""
    key, name, status = "stellaworth", "Stellaworth", "ready"

    def __init__(self):
        self.calls = []

    def refresh(self, record):
        if record.get("synopsis"):          # already a full record: nothing to read
            return record
        self.calls.append(record.get("source_url"))
        return dict(FULL)


def import_one(record):
    prev = library.make_preview(None, [dict(record)], kind="search")
    job = library.start_import(prev["preview_id"])
    while job["state"] == "running":
        time.sleep(0.02)
    assert job["state"] == "done", job
    return job


def test_import_reads_the_page_behind_a_search_hit():
    stub = StubSource()
    real = importers.SOURCES.get("stellaworth")
    importers.SOURCES["stellaworth"] = stub
    try:
        job = import_one(THIN)
        assert stub.calls == [URL], stub.calls          # the hit's own page was read
        cd = db.get_cd(job["results"][0]["id"])
        assert cd["synopsis"].startswith("大手の企業で"), cd["synopsis"]
        assert cd["release_date"] == "2019-10-23"
        assert [(v["name"], v["character"]) for v in cd["voice_actors"]] == [("寺島拓篤", "真田一虎")]
        assert [t["title"] for t in cd["tracks"]] == ["First day"]
        assert (cd["scenario"], cd["illustrator"]) == ("晴日 青", "小島ちな")

        # a record that already has its details is not fetched a second time
        stub.calls.clear()
        import_one(FULL)
        assert stub.calls == [], stub.calls
    finally:
        if real is None:
            importers.SOURCES.pop("stellaworth", None)
        else:
            importers.SOURCES["stellaworth"] = real


def test_a_source_that_does_not_answer_still_imports():
    class Dead(StubSource):
        def refresh(self, record):
            raise RuntimeError("site is down")

    real = importers.SOURCES.get("stellaworth")
    importers.SOURCES["stellaworth"] = Dead()
    try:
        job = import_one(THIN)
        cd = db.get_cd(job["results"][0]["id"])
        assert cd["title"].startswith("おとどけカレシ Cherish Vol.3")   # the thin hit is kept
    finally:
        if real is None:
            importers.SOURCES.pop("stellaworth", None)
        else:
            importers.SOURCES["stellaworth"] = real
