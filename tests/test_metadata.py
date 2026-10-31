"""Search for metadata: describing library CDs for the scanner and filling only empty fields."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
import metadata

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
assert data["voice_actors"] == [{"name": "Saitou Souma", "name_jp": "斉藤壮馬", "character": "レム"}], data["voice_actors"]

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
print("ok")
