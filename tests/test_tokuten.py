"""Game tokuten: entries, have/want, CD linking, and VNDB result parsing (no network)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from meta import tokuten
from meta import vndb

# ---- VNDB parsing
assert vndb.ID_RE.match("https://vndb.org/v17/") .group(1) == "v17" and vndb.ID_RE.match(" V9 ")
assert not vndb.ID_RE.match("Code v2")
notes = "[b]初回限定版[/b]\nアニメイト特典: ドラマCD「夜のお茶会」\nPlain line\n[url=https://x.test]Store bonus[/url] drama CD\nアニメイト特典: ドラマCD「夜のお茶会」"
hints = vndb.bonus_hints(notes)
assert hints == ["初回限定版", "アニメイト特典: ドラマCD「夜のお茶会」", "Store bonus drama CD"], hints
links = [{"name": "steam", "url": "https://s.test"}, {"name": "website", "url": "https://game.test/", "label": "Official website"}]
assert vndb.website(links) == "https://game.test/" and vndb.website(None) == ""
s = vndb.summary({"id": "v1", "title": "Game", "alttitle": "ゲーム", "released": "2020-01-02", "extlinks": links,
                  "image": {"thumbnail": "https://t.test/a.jpg", "sexual": 1.2}, "developers": [{"name": "Brand"}]})
assert s["image"] == "https://t.test/a.jpg" and s["nsfw"] and s["developer"] == "Brand" and s["official_url"] == "https://game.test/"
assert vndb.summary({"id": "v2", "released": "tba"})["released"] == ""
r = vndb._release({"id": "r1", "title": "R", "languages": [{"lang": "ja", "main": True}], "official": True, "notes": notes})
assert r["japanese"] and len(r["hints"]) == 3

# ---- entries
cd = db.insert_cd({"title": "Night Tea Party", "voice_actors": [], "tags": [], "cd_type": "Tokuten (特典)", "audio_dir": d})
db.insert_cd({"title": "Plain CD", "voice_actors": [], "tags": []})
game = {"vndb_id": "v1", "game_title": "Game", "game_title_jp": "ゲーム", "official_url": "https://game.test/", "game_nsfw": True}
a = tokuten.add({**game, "title": "夜のお茶会", "edition": "初回限定版", "store": "アニメイト", "cd_id": cd})
b = tokuten.add({**game, "title": "別のドラマ", "status": "have"})
c = tokuten.add({"game_title": "Offline game", "title": "ドラマ"})
out = tokuten.listing()
assert out["counts"] == {"total": 3, "games": 2, "have": 1, "want": 2}
assert [l["id"] for l in out["library_cds"]] == [cd] and out["library_cds"][0]["linked"]
row = next(e for e in out["entries"] if e["id"] == a["id"])
assert row["cd_title"] == "Night Tea Party" and row["cd_audio"] and row["game_nsfw"] and row["status"] == "want"

tokuten.update(a["id"], {"status": "have"})
assert tokuten.update(a["id"], {"note": "box 3"})["cd_id"] == cd          # a field left out keeps its value
assert tokuten.update(a["id"], {"cd_id": None})["cd_id"] is None          # null unlinks
assert tokuten.update(a["id"], {"cd_id": cd})["status"] == "have"
db.delete_cd(cd)                                                          # deleting the CD unlinks it
assert tokuten.update(b["id"], {"edition": "DL版"})["edition"] == "DL版"
assert next(e for e in tokuten.listing()["entries"] if e["id"] == a["id"])["cd_id"] is None

for bad in ({"status": "maybe"}, {"cd_id": 9999}, {"official_url": "game.test"}, {"vndb_id": "x1"}, {"title": " "}):
    try:
        tokuten.update(a["id"], bad)
        raise SystemExit("accepted " + str(bad))
    except ValueError:
        pass
for bad in ({"title": "no game"}, {"game_title": "no title"}):
    try:
        tokuten.add(bad)
        raise SystemExit("accepted " + str(bad))
    except ValueError:
        pass
# ---- obtained ticks on a CD's own bonuses
own = db.insert_cd({"title": "DLsite CD", "voice_actors": [], "tags": [], "bonuses": [{"store": "DLsite", "items": ["おまけ"]}]})
assert tokuten.obtained(own) == []
tokuten.set_obtained(own, "DLsite", "おまけ", True)
assert tokuten.obtained(own) == [["DLsite", "おまけ"]]
tokuten.set_obtained(own, "DLsite", "おまけ", False)
assert tokuten.obtained(own) == []
try:
    tokuten.set_obtained(9999, "", "x", True); raise SystemExit("accepted missing CD")
except ValueError:
    pass
tokuten.delete(c["id"])
assert tokuten.listing()["counts"]["total"] == 2
print("ok")
