"""Game tokuten: entries, have/want, CD linking, and VNDB result parsing (no network)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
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

# adding the same tokuten twice: the entry already there comes back, instead of a twin the list shows twice
twin = tokuten.add({**game, "title": "夜のお茶会", "edition": "初回限定版", "store": "アニメイト", "cd_id": cd})
assert twin["id"] == a["id"] and twin["duplicate"] and tokuten.listing()["counts"]["total"] == 3
other_shop = tokuten.add({**game, "title": "夜のお茶会", "edition": "初回限定版", "store": "ステラワース"})
with_folder = tokuten.add({**game, "title": "夜のお茶会", "edition": "初回限定版", "store": "アニメイト", "folder": d})
assert not other_shop.get("duplicate") and not with_folder.get("duplicate")   # another shop's / a copy with a folder
tokuten.delete(other_shop["id"])
tokuten.delete(with_folder["id"])
assert "duplicate" not in next(e for e in tokuten.listing()["entries"] if e["id"] == a["id"])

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

# ---- add by folder: each sub-folder with audio is one tokuten
root = os.path.join(d, "Game X")
for sub, f in (("Drama A", "1.mp3"), ("Drama A", "2.mp3"), ("Drama B", "1.flac"), ("art", "a.jpg")):
    os.makedirs(os.path.join(root, sub), exist_ok=True)
    open(os.path.join(root, sub, f), "w").close()
sc = tokuten.scan_folder(root)
assert [(i["title"], i["tracks"]) for i in sc["items"]] == [("Drama A", 2), ("Drama B", 1)] and sc["game_guess"] == "Game X"
added = tokuten.add_folders({"game_title": "Game X", "items": sc["items"]})
assert added["added"] == 2 and len(added["ids"]) == 2
assert tokuten.add_folders({"game_title": "Game X", "items": sc["items"]}) == {"added": 0, "ids": []}   # not twice
es = [e for e in tokuten.listing()["entries"] if e["game_title"] == "Game X"]
assert {e["title"] for e in es} == {"Drama A", "Drama B"} and all(e["status"] == "have" and e["folder_ok"] for e in es)
assert all(i["imported"] for i in tokuten.scan_folder(root)["items"])
print("ok")
e = es[0]
assert tokuten.update(e["id"], {"folder": ""})["folder"] == "" and tokuten.update(e["id"], {"folder": e["folder"]})["folder"] == e["folder"]
try:
    tokuten.update(e["id"], {"folder": os.path.join(d, "nope")}); raise SystemExit("bad folder accepted")
except ValueError:
    pass

# ---- loose files and store bundles are read file by file; sub-folders stay one tokuten each
r2 = os.path.join(d, "Game Y")
for rel in ("「Game Y」アニメイト特典ドラマCD『一つ目』.wav", "「Game Y」ebten•WonderGOO 特典ドラマCD『二つ目』.wav", "「Game Y」ebten•WonderGOO 特典ドラマCD『二つ目』.srt",
            "Game Y アニメイト特典/三つ目.mp3", "Game Y アニメイト特典/四つ目.mp3", "Game Y 予約「五つ目」/01.wav", "Game Y 予約「五つ目」/02.wav",
            "Game Y アニメイト特典2/二つ目.mp3"):
    os.makedirs(os.path.dirname(os.path.join(r2, rel)), exist_ok=True)
    open(os.path.join(r2, rel), "w").close()
sc = tokuten.scan_folder(r2)
got = {(i["title"], i["store"], i["tracks"], i["dup"]) for i in sc["items"]}
assert sc["game_guess"] == "Game Y" and len(sc["items"]) == 6, sc
assert ("一つ目", "アニメイト", 1, False) in got and ("二つ目", "ebten•WonderGOO", 1, False) in got
assert ("三つ目", "アニメイト", 1, False) in got and ("四つ目", "アニメイト", 1, False) in got
assert ("五つ目", "", 2, False) in got and ("アニメイト特典2", "アニメイト", 1, False) in got
tokuten.add_folders({"game_title": "Game Y", "items": [i for i in sc["items"] if i["title"] in ("三つ目", "四つ目")]})
ys = {e["title"]: e for e in tokuten.listing()["entries"] if e["game_title"] == "Game Y"}
a, b = tokuten.transcription_cd(ys["三つ目"]["id"]), tokuten.transcription_cd(ys["四つ目"]["id"])
assert a["path"] == "三つ目.mp3" and a["cd"]["id"] == b["cd"]["id"] and a["cd"]["hidden"]      # neighbours share one hidden CD
tokuten.delete(ys["三つ目"]["id"])
assert db.get_cd(a["cd"]["id"])
tokuten.delete(ys["四つ目"]["id"])
assert not db.get_cd(a["cd"]["id"])
assert os.path.exists(os.path.join(r2, "Game Y アニメイト特典", "三つ目.mp3"))      # removing never touches the audio on disk
print("ok")
