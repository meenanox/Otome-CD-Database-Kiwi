"""Tokuten tab: bonus rows from CDs' bonuses, have/want marks, linking a bonus CD."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
import tokuten

main = db.insert_cd({"title": "Kyuuketsu Darling case.1", "owned": True, "voice_actors": [], "tags": [],
                     "bonuses": [{"store": "Animate", "items": ["キャストトーク", " "]},
                                 {"store": None, "items": ["ポストカード"]}]})
bonus_cd = db.insert_cd({"title": "アニメイト特典CD キャストトーク", "voice_actors": [], "tags": [],
                         "audio_dir": d})
plain = db.insert_cd({"title": "Plain CD", "voice_actors": [], "tags": []})

out = tokuten.listing()
assert [(r["store"], r["item"]) for r in out["bonuses"]] == [("Animate", "キャストトーク"), ("", "ポストカード")]
assert [c["id"] for c in out["bonus_cds"]] == [bonus_cd] and not out["bonus_cds"][0]["linked"]
assert out["counts"] == {"total": 2, "have": 0, "want": 0}

tokuten.set_mark(main, "Animate", "キャストトーク", status="have", tokuten_cd_id=bonus_cd)
tokuten.set_mark(main, "", "ポストカード", status="want")
out = tokuten.listing()
row = out["bonuses"][0]
assert row["status"] == "have" and row["tokuten_cd_id"] == bonus_cd and row["tokuten_audio"]
assert out["counts"] == {"total": 2, "have": 1, "want": 1} and out["bonus_cds"][0]["linked"]

# leaving an argument out keeps it; None unlinks
tokuten.set_mark(main, "Animate", "キャストトーク", note="disc in box 3")
assert tokuten.listing()["bonuses"][0]["tokuten_cd_id"] == bonus_cd
tokuten.set_mark(main, "Animate", "キャストトーク", tokuten_cd_id=None)
assert tokuten.listing()["bonuses"][0]["tokuten_cd_id"] is None

# marks survive a re-import that rewrites the bonuses, and deleting the bonus CD just unlinks
tokuten.set_mark(main, "Animate", "キャストトーク", tokuten_cd_id=bonus_cd)
db.update_cd(main, {"bonuses": [{"store": "Animate", "items": ["キャストトーク"]}]})
assert tokuten.listing()["bonuses"][0]["status"] == "have"
db.delete_cd(bonus_cd)
assert tokuten.listing()["bonuses"][0]["tokuten_cd_id"] is None

for bad in ({"status": "maybe"}, {"tokuten_cd_id": 9999}):
    try:
        tokuten.set_mark(main, "Animate", "キャストトーク", **bad)
        raise SystemExit("accepted " + str(bad))
    except ValueError:
        pass
print("ok")
