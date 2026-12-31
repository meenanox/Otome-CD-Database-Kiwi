"""Search for metadata: describing library CDs for the scanner and filling only empty fields."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from meta import metadata

# a manual CD: title with a CV tag, series and a sub-series, a hand-typed label
CD = db.insert_cd({"title": "Dance with Devils -Charming Book- Vol.1 レム CV.斉藤壮馬", "series": "Dance with Devils",
                   "label": "my label", "voice_actors": [{"name": "Saitou Souma"}], "notes": "mine"})
cd = db.get_cd(CD)

info = metadata.info_for(cd)
assert info["volume"] == 1, info
assert "CV" not in info["title"], info["title"]
assert info["variants"] == ["charmingbook"], info["variants"]
assert "Saitou Souma" in info["name"]

REC = {"source": "skitdolce", "source_id": "REC_693", "source_url": "https://skitdolce.jp/item/REC-693",
       "title": "Dance with Devils -Charming Book- Vol.1", "catalog_no": "REC-693", "label": "Rejet",
       "synopsis": "S", "dummy_head": True, "tags": ["Otome"],
       "voice_actors": [{"name": "斉藤壮馬", "name_jp": "斉藤壮馬", "character": "レム"},
                        {"name": "Saitou Souma", "name_jp": "斉藤壮馬", "character": "レム"}]}
data, changes = metadata.plan(cd, REC)
assert data["catalog_no"] == "REC-693" and data["synopsis"] == "S" and data["dummy_head"] is True
assert "label" not in data, "a hand-typed label is never replaced"
assert data["tags"] == ["Otome"]
assert data["voice_actors"] == [{"name": "Saitou Souma", "name_jp": "斉藤壮馬", "character": "レム", "credited_as": None}], data["voice_actors"]
other_name = {**cd, "voice_actors": [{"name": "Saitou Souma", "name_jp": None, "character": None, "credited_as": "Pen Name"}]}
assert metadata.plan(other_name, REC)[0]["voice_actors"][0]["credited_as"] == "Pen Name", "the name on the sleeve stays"

changes = metadata.apply_record(CD, REC)
after = db.get_cd(CD)
assert after["source"] == "skitdolce" and after["source_id"] == "REC_693", "a manual CD becomes the matched entry"
assert after["label"] == "my label" and after["notes"] == "mine" and after["title"] == cd["title"]
assert after["catalog_no"] == "REC-693"
assert any(c.startswith("Linked to") for c in changes), changes

# a second site's entry for the same CD only fills gaps and is kept as a link
OTHER = {"source": "otomex", "source_id": "999", "source_url": "https://otomex.net/cd/999", "illustrator": "kz",
         "catalog_no": "XXXX-1", "title": "x"}
metadata.apply_record(CD, OTHER)
after = db.get_cd(CD)
assert after["illustrator"] == "kz" and after["catalog_no"] == "REC-693" and after["source"] == "skitdolce"
assert [l["url"] for l in after["links"]] == ["https://otomex.net/cd/999"], after["links"]

# applying again adds nothing new
assert metadata.apply_record(CD, OTHER) == []

# fields both sides have but that differ are offered side by side; the CD's own value is the default
diffs = {d["field"]: d for d in metadata.conflicts(db.get_cd(CD), OTHER)}
assert set(diffs) >= {"title", "catalog_no"} and "illustrator" not in diffs, diffs.keys()
assert diffs["catalog_no"]["ours"] == "REC-693" and diffs["catalog_no"]["theirs"] == "XXXX-1"
assert metadata.apply_record(CD, OTHER, {"catalog_no": "ours", "title": "ours"}) == []
assert db.get_cd(CD)["catalog_no"] == "REC-693"
changes = metadata.apply_record(CD, OTHER, {"catalog_no": "theirs"})
after = db.get_cd(CD)
assert after["catalog_no"] == "XXXX-1" and after["title"] == cd["title"], "only the picked field is replaced"
assert changes == ["Catalogue no. → found version"], changes
# typed search: searches for the typed words (not the CD's own title), replaces that CD's row, never pre-ticks "sure"
from core import library
from scanning import scanner
from core import jobs
mi = metadata.manual_info(db.get_cd(CD), "REC-693 Charming")
assert mi["title"] == "REC-693 Charming" and mi["catalog_nos"] == ["REC-693"] and mi["tags"]["album"] is None, mi
seen = []
class StubPool:
    def search_candidates(self, info, limit=12):
        seen.append(info["title"])
        return [scanner.catalog_candidate(dict(REC, source="skitdolce", source_id="NEW_1", source_url="https://x/1"))]
metadata._pools["j1"], metadata._records["j1"] = StubPool(), {}
jobs._all["j1"] = {"id": "j1", "kind": "metadata", "results": [{"cd_id": CD, "title": "t", "candidates": []}], "started": 0}
res = metadata.search_manual("j1", CD, "  REC-693 Charming ", online=False)
assert seen == ["REC-693 Charming"], seen
assert res["row"]["manual"] == "REC-693 Charming" and res["row"]["candidates"], res
assert not res["row"]["candidates"][0]["sure"]
assert jobs._all["j1"]["results"] == [res["row"]] and len(metadata._records["j1"][CD]) == len(res["row"]["candidates"])
for bad in ("", "   "):
    try:
        metadata.search_manual("j1", CD, bad)
        raise SystemExit("empty query accepted")
    except ValueError:
        pass
try:
    metadata.search_manual("gone", CD, "x")
    raise SystemExit("expired job accepted")
except KeyError:
    pass

# batch matching: shop decoration is ignored but a different subtitle is a different work
from meta import bulkmeta
fake = lambda t: {"title": t, "catalog_no": None, "release_date": None, "voice_actors": []}
folder = db.get_cd(db.insert_cd({"title": "BODY ESCAPE～紺碧のDIVA～"}))
finfo = metadata.info_for(folder)
assert bulkmeta.percent(finfo, fake("【特典付き】BODY ESCAPE～紺碧のDIVA～(CV：誰か)"), folder) > bulkmeta.AUTO_PERCENT
assert bulkmeta.percent(finfo, fake("BODY ESCAPE～ゴーストバタフライ～"), folder) <= bulkmeta.AUTO_PERCENT
# a Retry unmatched round skips folders matched by hand since their last automatic try
import time
from core import collection
done_by_hand = db.insert_cd({"title": "Enemy Coupling Vol. 01", "source": "folder", "source_id": "ec1",
                             "links": [{"label": "rukoji.com entry", "url": "https://rukoji.com/posts/enekapu1/", "note": None}]})
still_open = db.insert_cd({"title": "Unknown Vol. 01", "source": "folder", "source_id": "u1"})
collection.save_settings(meta_done={str(i): {"how": "none", "pct": 0, "at": "2026-11-03T00:00:00+00:00"}
                                    for i in (done_by_hand, still_open)})
real_pool, real_title_match = bulkmeta.scanner.Pool, bulkmeta.title_match
bulkmeta.scanner.Pool = lambda: None
bulkmeta.title_match = lambda cd, pool, notes: ("none", 0, [])
try:
    job = bulkmeta.start(retry=True, limit=10)
    while job["state"] == "running":
        time.sleep(0.05)
finally:    # scanner.Pool is shared: later test files scan for real
    bulkmeta.scanner.Pool, bulkmeta.title_match = real_pool, real_title_match
assert [it["id"] for it in job["items"]] == [still_open], job["items"]
print("ok")
