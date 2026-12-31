"""Scan folder to add: name parsing, reading the tree, matching and adding as owned."""
import os, sys, tempfile, time
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
from core import catalogs
from scanning import scanner

TREE = tempfile.mkdtemp()


def touch(*parts, size=10):
    p = os.path.join(TREE, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b"\0" * size)
    return p


def test_volume_numbers():
    for text, n in [("1stNight NIGHT PRINCE リジィ", 1), ("4th Night LAST DINNER キルミ", 4), ("Vol.02 Giulio", 2),
                    ("vol 4帽子屋", 4), ("Ch.01 メパチ", 1), ("第三夜", 3), ("第十二巻", 12), ("Vol.Ⅲ カルラ", 3),
                    ("#05 ネス", 5), ("Season 1", None), ("Requiem（2）", None), ("2nd", 2), ("3th", None)]:
        assert scanner.volume(text) == n, text
    assert scanner.volume("07 Promotional Video") == 7
    assert scanner.volume("07 Promotional Video", leading=False) is None


def test_series_names():
    assert scanner.series_score("Corpse Hearts", "Corpse†Heart") == 1.0
    assert scanner.series_score("PRINCE OF BRIDE", "BRIDE of PRINCE") == 0
    assert scanner.folder_label("01 Criminale!") == "Criminale!"
    assert scanner.folder_label("[2019.09.25] DIG-ROCK RUBIA") == "DIG-ROCK RUBIA"
    long_ = scanner.skey("1st Season 新撰組 黙秘録 勿忘草 (Shinsengumi Mokuhiroku Wasurenagusa)")
    assert scanner.key_score(long_, scanner.skey("勿忘草")) == 0.75
    assert scanner.is_generic("AUDIO") and scanner.is_generic("MP3") and not scanner.is_generic("Corpse Hearts")


def test_sub_series_words():
    assert scanner.variant("02 Dance with Devils -Charming Book-", "Dance with Devils") == "charmingbook"
    assert scanner.variant("02 MOTTO LIP ON MY PRINCE", "LIP ON MY PRINCE") == "motto"
    assert scanner.variant("BRIDE of PRINCE Drama CD", "BRIDE of PRINCE") is None
    assert scanner.variant("Corpse Hearts", "Corpse†Heart") is None
    assert scanner.variant("Season 1", "CRIMINALE!") is None


def test_a_date_tag_that_names_a_season_is_not_a_date():
    assert scanner.tag_date("2025-04-24") == ("2025-04-24", None)
    assert scanner.tag_date("2025-04") == ("2025-04", None)
    assert scanner.tag_date("20250424") == (None, None)
    assert scanner.tag_date("Under:Doll Season 1") == (None, "Season 1")      # rippers put the season here
    assert scanner.tag_date("シーズン2") == (None, "Season 2")
    assert scanner.tag_date("【UNDER：DOLL S2】アオイ") == (None, None)       # "S2" beside the name isn't a date tag
    assert scanner.tag_date("") == (None, None)


def test_created_record_keeps_a_tagged_season_and_drops_a_fake_date():
    tags = {"album": "UNDER:DOLL S2", "date": None, "season": "Season 2", "titles": [], "duration": 0}
    info = {"title": "RJ01666152 アオイ編", "volume": None, "catalog_nos": ["RJ01666152"], "tags": tags}
    rec = scanner.created_record({"groups": {"g": {"series": "UNDER:DOLL"}}}, {"info": info, "group": "g"})
    assert rec["subseries"] == "Season 2" and "release_date" not in rec


def test_formats():
    assert scanner.audio_format([".wav"]) == "CD"
    assert scanner.audio_format([".flac", ".mp3"]) == "WEB RIP"
    assert scanner.audio_format([]) is None


# Corpse Hearts\AUDIO\1stNight…\01.wav, 2ndNight…, a loose bonus .wav, covers beside AUDIO
for n, name in ((1, "1stNight NIGHT PRINCE リジィ"), (2, "2ndNight Black Tragedy ヴァレリー")):
    for t in (1, 2):
        touch("Corpse Hearts", "AUDIO", name, f"0{t} Stopa {t}.wav")
    touch("Corpse Hearts", "Covers & Character Sheets", "Covers", f"vol{n}.jpg", size=2048)
touch("Corpse Hearts", "AUDIO", "1stNight NIGHT PRINCE リジィ", "Sample Voice", "sample.mp3")
touch("Corpse Hearts", "AUDIO", "アニメイト全巻購入特典CD「アンデッドクエスト〜幻の花〜」.wav")
touch("Corpse Hearts", "Packed", "Corpse Heart Vol.3.part1.rar")
touch("Corpse Hearts", "Packed", "Corpse Heart Vol.3.part2.rar")
touch("Box", "Vol.1", "Disc 1", "01.flac")
touch("Box", "Vol.1", "Disc 2", "01.flac")
# a sub-series the library doesn't have: must not be matched to the other one's volume
touch("Dance with Devils", "02 Dance with Devils -Charming Book-", "Vol.01 レム", "01.mp3")
touch("Dance with Devils", "02 Dance with Devils -Charming Book-", "Vol.01 レム", "02.mp3")


@pytest.fixture(scope="module")
def lib():
    """A fresh library of its own (other test files point db at their own temp folders)."""
    d = tempfile.mkdtemp()
    db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
    os.makedirs(db.COVERS_DIR)
    db._con = None
    catalogs.CATALOG_DIR = os.path.join(d, "catalogs")      # no local catalogs: only the library is matched
    return {"lizzy": _cds()}


def _cds():
    LIZZY = db.insert_cd({"title": "Corpse†Heart 1st Night リジィ CV.木村良平", "series": "Corpse†Heart",
                          "voice_actors": [{"name": "Kimura Ryohei", "name_jp": "木村良平", "character": "リジィ"}]})
    db.insert_cd({"title": "Corpse†Heart 2nd Night ヴァレリー CV.増田俊樹", "series": "Corpse†Heart", "owned": True,
                  "formats": ["WEB RIP"],
                  "voice_actors": [{"name": "Masuda Toshiki", "name_jp": "増田俊樹", "character": "ヴァレリー"}]})
    db.insert_cd({"title": "アクマに囁かれ魅了されるCD 「Dance with Devils-EverSweet- 」 Vol.1 レム", "series": "Dance with Devils",
                  "voice_actors": [{"name": "Saito Soma", "name_jp": "斉藤壮馬", "character": "鉤貫レム"}]})
    return LIZZY


def test_walk_finds_releases():
    items = {os.path.relpath(i["path"], TREE): i for i in scanner.walk(TREE)}
    lizzy = items[os.path.join("Corpse Hearts", "AUDIO", "1stNight NIGHT PRINCE リジィ")]
    assert lizzy["kind"] == "folder" and len(lizzy["audio"]) == 2        # the Sample Voice folder stays with it
    assert not any("Sample Voice" in k for k in items)
    assert items[os.path.join("Corpse Hearts", "AUDIO", "アニメイト全巻購入特典CD「アンデッドクエスト〜幻の花〜」.wav")]["kind"] == "file"
    packed = [k for k in items if k.endswith(".rar")]
    assert packed == [os.path.join("Corpse Hearts", "Packed", "Corpse Heart Vol.3.part1.rar")]    # part2 belongs to part1
    box = items[os.path.join("Box", "Vol.1")]
    assert box["discs"] == 2 and len(box["audio"]) == 2


def _scan(root):
    job = {"id": "t", "scan_id": f"s{time.time_ns()}", "cancel": False}
    return scanner.run_scan(root, job)


def _by_name(scan):
    return {it["name"]: it for it in scan["items"]}


def test_scan_matches_by_series_folder(lib):
    LIZZY = lib["lizzy"]
    items = _by_name(_scan(os.path.join(TREE, "Corpse Hearts", "AUDIO")))    # AUDIO is skipped for the series name
    lizzy = items["1stNight NIGHT PRINCE リジィ"]
    assert lizzy["pick"] == f"cd:{LIZZY}" and lizzy["status"] == "mark_owned"
    assert lizzy["info"]["format"] == "CD" and lizzy["info"]["cover_file"].endswith("vol1.jpg")
    assert items["2ndNight Black Tragedy ヴァレリー"]["status"] == "owned"
    assert items["アニメイト全巻購入特典CD「アンデッドクエスト〜幻の花〜」.wav"]["status"] == "none"


def test_other_sub_series_is_not_matched(lib):
    rem = _by_name(_scan(os.path.join(TREE, "Dance with Devils")))["Vol.01 レム"]
    assert rem["status"] in ("none", "possible") and rem["pick"] is None


def test_add_marks_owned_and_links_the_folder(lib):
    LIZZY = lib["lizzy"]
    scan = _scan(os.path.join(TREE, "Corpse Hearts"))
    items = _by_name(scan)
    lizzy, bonus = items["1stNight NIGHT PRINCE リジィ"], items["アニメイト全巻購入特典CD「アンデッドクエスト〜幻の花〜」.wav"]
    job = scanner.start_add(scan["id"], [{"id": lizzy["id"], "key": lizzy["pick"]}, {"id": bonus["id"], "key": "create"}])
    while job["state"] == "running":
        time.sleep(0.05)
    assert [r["action"] for r in job["results"]] == ["marked", "added"]
    cd = db.get_cd(LIZZY)
    assert cd["owned"] and cd["formats"] == ["CD"] and cd["local_path"] == lizzy["path"] and cd["cover_path"]
    new = db.get_cd(job["results"][1]["id"])
    assert new["owned"] and new["series"] == "Corpse†Heart" and new["cd_type"] == "Tokuten (特典)"
    assert new["local_path"] == bonus["path"]
    again = _by_name(_scan(os.path.join(TREE, "Corpse Hearts")))       # a rescan knows both folders
    assert again["1stNight NIGHT PRINCE リジィ"]["status"] == "linked"
    assert again[bonus["name"]]["status"] == "linked"


def test_typed_search_asks_online_sources(lib, monkeypatch):
    class Fake:
        status, supports, quick_search = "ready", ("search", "series"), True

        def __init__(self, key, releases=(), series=(), fail=False):
            self.key, self.name, self._rel, self._ser, self._fail = key, key.upper(), list(releases), list(series), fail

        def search(self, query, releases=True):
            if self._fail:
                raise RuntimeError("offline")
            return {"series": self._ser, "releases": self._rel}

        def series_releases(self, sid):
            return {}, [{"title": "Dance with Devils -Twin Lead- Vol.1 ローエン", "source": self.key, "source_id": "s1",
                         "series": "Dance with Devils -Twin Lead-", "tracks": [], "voice_actors": []}]

    shop = Fake("shop", releases=[{"title": "Dance with Devils -Twin Lead- Vol.2 シキ", "source": "shop",
                                   "source_id": "r2", "tracks": [], "voice_actors": []}])
    wiki = Fake("wiki", series=[{"id": "9", "name": "Dance with Devils -Twin Lead-"}, {"id": "8", "name": "Unrelated"}])
    down = Fake("down", fail=True)
    monkeypatch.setattr(scanner, "online_sources", lambda pool: [shop, wiki, down])
    scan = _scan(os.path.join(TREE, "Dance with Devils"))
    rem = _by_name(scan)["Vol.01 レム"]
    r = scanner.search_item(scan["id"], rem["id"], "Dance with Devils -Twin Lead-")
    keys = {c["key"] for c in r["candidates"]}
    assert {"shop:r2", "wiki:s1"} <= keys
    # a site that failed is one short line, whatever it failed with: the results list is not a log
    assert r["errors"] == ["DOWN: unreachable"]
    assert scanner.search_item(scan["id"], rem["id"], "Dance with Devils -Twin Lead-", online=False)["errors"] == []


def test_pick_folder_keeps_japanese_folder_names(monkeypatch):
    """The picker child prints the path; it must run in UTF-8 mode or kanji names come back empty on Windows."""
    seen = {}
    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        class R: stdout = "E:\AUDIO-CD\我が掌で眠れ\n"
        return R()
    monkeypatch.setattr(scanner.subprocess, "run", fake_run)
    assert scanner.pick_folder() == os.path.normpath("E:\AUDIO-CD\我が掌で眠れ")
    assert seen["cmd"][1:3] == ["-X", "utf8"]


def test_find_accepts_a_page_link(lib, monkeypatch):
    import importers

    class Page:
        def fetch_url(self, url):
            return {"kind": "release", "series": None, "releases": [
                {"title": "Dance with Devils -Charming Book- Vol.1 レム", "source": "shop", "source_id": "p1",
                 "tracks": [], "voice_actors": []}]}
    monkeypatch.setattr(importers, "source_for_url", lambda url: Page())
    scan = _scan(os.path.join(TREE, "Dance with Devils"))
    rem = _by_name(scan)["Vol.01 レム"]
    r = scanner.search_item(scan["id"], rem["id"], "https://shop.example/p1")
    assert [c["key"] for c in r["candidates"]] == ["shop:p1"] and r["errors"] == []
    assert "shop:p1" in scan["records"]


def test_catalog_search_ignores_symbol_only_queries():
    cat = catalogs.Catalog("t")
    cat.series["1"] = {"id": "1", "name": "Corpse†Heart"}
    cat.put("a", {"title": "Corpse†Heart 1st Night", "series_id": "1"})
    assert cat.search_records("☆") == [] and cat.search_series("☆") == []
    assert len(cat.search_records("corpse ☆ night")) == 1
