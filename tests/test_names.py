"""Joining the spellings of one name, and taking them apart again (meta/names.py)."""
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if not os.environ.get("OTOME_DATA_DIR"):
    os.environ["OTOME_DATA_DIR"] = tempfile.mkdtemp(prefix="otome-names-")

import pytest  # noqa: E402

from core import db, library  # noqa: E402
from meta import metadata, names, series_fill  # noqa: E402
from scanning import maintenance  # noqa: E402


@pytest.fixture(autouse=True)
def empty():
    """A library of its own for every test: the names in it are what is tested."""
    with db.transaction() as con:
        for table in ("cds", "voice_actors", "va_aliases", "name_joins", "names_apart", "deleted_cds"):
            con.execute(f"DELETE FROM {table}")


def add(title, **kw):
    return db.insert_cd({"title": title, **kw})


def got(cd_id, *fields):
    cd = db.get_cd(cd_id)
    return tuple(cd[f] for f in fields)


def cast(cd_id):
    return [(v["name"], v["character"]) for v in db.get_cd(cd_id)["voice_actors"]]


def everything():
    """All that a join may touch, to compare before and after."""
    con = db.db()
    rows = lambda sql: [tuple(r) for r in con.execute(sql)]
    return (rows("SELECT id, label, series, series_jp, scenario, illustrator, original_author, credits FROM cds ORDER BY id"),
            rows("""SELECT cva.cd_id, va.name, va.name_jp, cva.character, cva.credited_as, cva.position FROM cd_voice_actors cva
                    JOIN voice_actors va ON va.id = cva.va_id ORDER BY cva.cd_id, cva.position, va.name"""),
            rows("SELECT name, name_jp FROM voice_actors ORDER BY name"))


def groups(kind):
    return [sorted(m["name"] for m in g["members"]) for g in names.suggestions(kind)]


def test_a_label_is_written_one_way_from_then_on():
    a, b, c = add("A", label="REJET"), add("B", label="Rejet"), add("C", label="Other")
    before = everything()
    assert groups("label") == [["REJET", "Rejet"]]
    seen = names.join("label", "Rejet", ["REJET"], dry_run=True)
    assert seen["cds"] == 1 and seen["preview"] == [{"cd_id": a, "title": "A"}] and everything() == before and not names.joins()
    j = names.join("label", "Rejet", ["REJET", "Rejet", " "])
    assert [got(i, "label")[0] for i in (a, b, c)] == ["Rejet", "Rejet", "Other"] and groups("label") == []
    late = add("Late", label="REJET")
    db.update_cd(c, {"label": "REJET"})
    assert got(late, "label") == got(c, "label") == ("Rejet",)
    assert names.joins() == [{"id": j["id"], "kind": "label", "scope": "", "canonical": "Rejet", "aliases": ["REJET"], "cds": 1}]
    assert names.apart(j["id"]) == {"canonical": "Rejet", "aliases": ["REJET"], "cds": 1, "kept": 0}
    assert [got(i, "label")[0] for i in (a, b, late)] == ["REJET", "Rejet", "Rejet"]
    assert got(add("Later still", label="REJET"), "label") == ("REJET",)
    with pytest.raises(ValueError, match="aren't joined"):
        names.apart(j["id"])


def test_a_series_keeps_its_japanese_name():
    a, b, c = add("A", series="剣が君"), add("B", series="Ken ga Kimi", series_jp="剣が君 百夜綴り"), add("C", series="KENGAKIMI", series_jp="けんがきみ")
    before = everything()
    one = names.join("series", "Ken ga Kimi", ["剣が君", "KENGAKIMI"])
    assert [got(i, "series", "series_jp") for i in (a, b, c)] == [("Ken ga Kimi", "剣が君 百夜綴り")] * 3
    names.apart(one["id"])
    assert everything() == before
    names.join("series", "Sword and You", ["剣が君"])            # a spelling no CD has yet
    assert got(a, "series", "series_jp") == ("Sword and You", "剣が君")
    assert got(add("D", series="剣が君"), "series", "series_jp") == ("Sword and You", "剣が君")


def test_people_are_joined_inside_a_list_of_names():
    a = add("A", scenario="山田 太郎、佐藤花子（青空、夜空）", illustrator="山田太郎、山田 太郎", original_author="山田 太郎",
            credits=[{"role": "Producer", "name": "山田 太郎"}, {"role": "Music", "name": "鈴木"}])
    b = add("B", scenario="山田太郎（青空）")
    before = everything()
    assert groups("staff") == [["山田 太郎", "山田太郎", "山田太郎（青空）"]]
    one = names.join("staff", "山田太郎", ["山田 太郎", "山田太郎（青空）"])
    assert got(a, "scenario", "illustrator", "original_author") == ("山田太郎、佐藤花子（青空、夜空）", "山田太郎", "山田太郎") and got(b, "scenario") == ("山田太郎",)
    assert got(a, "credits")[0] == [{"role": "Producer", "name": "山田太郎"}, {"role": "Music", "name": "鈴木"}]
    names.apart(one["id"])
    assert everything() == before


def test_voice_actors_and_everything_about_them_come_back():
    a = add("A", voice_actors=[{"name": "Wasshoi Tarou", "name_jp": "ワッショイ太郎", "character": "X"}, {"name": "Someone"}])
    b = add("B", voice_actors=[{"name": "Someone", "character": "S"}, {"name": "Wasshoi Taro", "character": "Y", "credited_as": "Pen Name"}])
    both = add("Both", voice_actors=[{"name": "Wasshoi Taro", "character": "Y"}, {"name": "Wasshoi Tarou", "character": "X"}])
    before = everything()
    assert groups("voice") == [["Wasshoi Taro", "Wasshoi Tarou"]]
    one = names.join("voice", "Wasshoi Taro", ["Wasshoi Tarou"])
    assert one["cds"] == 2 and cast(a) == [("Wasshoi Taro", "X"), ("Someone", None)] and cast(both) == [("Wasshoi Taro", "Y、X")]
    assert db.get_cd(b)["voice_actors"][1]["name_jp"] == "ワッショイ太郎"      # the one that stays gets the Japanese name
    assert db.get_cd(b)["voice_actors"][1]["credited_as"] == "Pen Name"
    assert cast(add("Late", voice_actors=[{"name": "Wasshoi Tarou"}])) == [("Wasshoi Taro", None)]
    db.delete_cd(db.last_cd_id())
    names.apart(one["id"])
    assert everything() == before


def test_a_renamed_voice_actor_keeps_their_page():
    a = add("A", voice_actors=[{"name": "Old Name", "name_jp": "古い名", "character": "X"}])
    before, number = everything(), db.get_cd(a)["voice_actors"][0]["id"]
    one = names.join("voice", "New Name", ["Old Name"])
    now = db.get_cd(a)["voice_actors"][0]
    assert (now["id"], now["name"], now["name_jp"]) == (number, "New Name", "古い名")
    late = add("Late", voice_actors=[{"name": "Old Name"}])
    names.apart(one["id"])
    assert cast(late) == [("New Name", None)]
    db.delete_cd(late)
    assert everything() == before


def test_your_spelling_wins_from_the_directorys(monkeypatch):
    a = add("A", voice_actors=[{"name": "Soma Saito"}])
    names.join("voice", "Souma Saitou", ["Soma Saito"])
    known = lambda va: {**va, "name": "Saito Soma"} if db.romaji_key(va["name"]) == "saito soma" else va
    monkeypatch.setattr(db.va_names, "resolve", known)
    db.update_cd(a, {"voice_actors": db.get_cd(a)["voice_actors"]})
    b = add("B", voice_actors=[{"name": "Soma Saito"}])
    assert cast(a) == cast(b) == [("Souma Saitou", None)]


def test_only_the_capitals_of_a_voice_actor():
    a = add("A", voice_actors=[{"name": "ono yuuki", "name_jp": "小野友樹", "character": "X"}])
    before = everything()
    one = names.join("voice", "Ono Yuuki", ["ono yuuki"])
    assert cast(a) == [("Ono Yuuki", "X")]
    names.apart(one["id"])
    assert everything() == before


def test_a_character_is_joined_within_its_series():
    one = {"name": "Voice One"}
    a = add("A", series="DIABOLIK LOVERS", voice_actors=[{**one, "character": "逆巻アヤト"}])
    b = add("B", series="DIABOLIK LOVERS MORE,BLOOD", voice_actors=[{**one, "character": "アヤト、レイジ"}])
    c = add("C", series="Another", voice_actors=[{**one, "character": "アヤト"}])
    d = add("D", series="DIABOLIK LOVERS", voice_actors=[{"name": "Voice Two", "character": "逆巻 ライト"}])
    e = add("E", series="DIABOLIK LOVERS", voice_actors=[{"name": "Voice Two", "character": "逆巻ライト"}])
    before = everything()
    found = names.suggestions("character")
    assert {g["scope"] for g in found} == {"DIABOLIK LOVERS"}
    assert groups("character") == [["アヤト", "逆巻アヤト"]]               # Browse shows the two ライト as one already
    j = names.join("character", "逆巻アヤト", ["アヤト"], "DIABOLIK LOVERS")
    assert cast(b) == [("Voice One", "逆巻アヤト、レイジ")] and cast(c) == [("Voice One", "アヤト")]
    late = add("F", series="Diabolik Lovers VERSUS", voice_actors=[{**one, "character": "アヤト"}])
    assert cast(late) == [("Voice One", "逆巻アヤト")]
    db.delete_cd(late)
    names.apart(j["id"])
    assert everything() == before and (a, d, e)


def test_the_same_character_in_romaji_is_suggested_for_the_same_voice():
    for n, c in enumerate(["逆巻アヤト", "Ayato", "カナト"]):
        add(f"R{n}", series="Some Series", voice_actors=[{"name": "Voice", "character": c}])
    add("R9", series="Some Series", voice_actors=[{"name": "Another voice", "character": "Ayato Junior"}])
    assert groups("character") == [["Ayato", "逆巻アヤト"]]


def test_joins_on_top_of_joins():
    a, b, c = add("A", label="A"), add("B", label="B"), add("C", label="C")
    labels = lambda: "".join(got(i, "label")[0] for i in (a, b, c))
    one, two = names.join("label", "B", ["A"]), names.join("label", "C", ["B"])
    assert labels() == "CCC" and got(add("D", label="A"), "label") == ("C",)
    names.apart(two["id"])                                  # the last one first: as it was in between
    assert labels() == "BBC"
    two = names.join("label", "C", ["B"])
    names.apart(one["id"])                                  # the first one first: only its own CDs
    assert labels() == "ACC"
    names.apart(two["id"])
    assert labels() == "ABC"
    one = names.join("label", "B", ["A"])
    back = names.join("label", "A", ["B"])                  # you changed your mind about which spelling to keep
    assert labels() == "AAC" and got(add("E", label="B"), "label") == ("A",)
    names.apart(back["id"])
    names.apart(one["id"])
    assert labels() == "ABC"


def test_what_you_changed_since_is_yours():
    a, b, c = add("A", label="REJET"), add("B", label="REJET"), add("C", voice_actors=[{"name": "One", "character": "X"}])
    one = names.join("label", "Rejet", ["REJET"])
    db.update_cd(a, {"label": "Another"})
    assert names.apart(one["id"])["kept"] == 1
    assert got(a, "label") == ("Another",) and got(b, "label") == ("REJET",)
    one = names.join("voice", "Two", ["One"])
    db.update_cd(c, {"voice_actors": [{"name": "Two", "character": "Mine"}]})
    names.apart(one["id"])
    assert cast(c) == [("Two", "Mine")]


def test_a_deleted_cd_comes_back_in_the_joined_spelling_and_can_still_be_taken_apart():
    a = add("A", label="REJET", voice_actors=[{"name": "Old Name", "character": "X"}])
    b = add("B", label="REJET")
    db.delete_cds([a])
    one, two = names.join("label", "Rejet", ["REJET"]), names.join("voice", "New Name", ["Old Name"])
    db.restore_cds([a])
    assert got(a, "label") == ("Rejet",) and cast(a) == [("New Name", "X")]
    db.delete_cds([b])
    db.restore_cds([b])
    names.apart(one["id"])
    assert got(b, "label") == ("REJET",) and names.apart(two["id"])["cds"] == 0


def test_series_families_are_found_as_comparing_every_two_would():
    all_names = ["DIABOLIK LOVERS", "Diabolik  Lovers MORE,BLOOD", "DIABOLIK LOVERS MORE,BLOOD LUNATIC PARADE", "DIABOLIK LOVERSHIP", "Love", "Love Tranquilizer",
                 "剣が君", "剣が君 百夜綴り", "剣が", "剣が峰", "君と", "君と僕", "ＡＢＣＤＥ", "ABCDE 2", "ABCDE2", "ABCDE-", "ABCDE-x", "!!!!!", "!!!!!a", " "]
    slow, homes = {}, []
    for n in sorted(all_names, key=lambda n: (len(n), n)):
        slow[n] = next((f for f in homes if db.in_series(n, f)), n)
        if slow[n] == n:
            homes.append(n)
    assert db.series_families(all_names) == slow
    assert slow["DIABOLIK LOVERS MORE,BLOOD LUNATIC PARADE"] == "DIABOLIK LOVERS" and slow["Love Tranquilizer"] == "Love Tranquilizer"


def test_a_cd_that_was_deleted_while_its_names_were_taken_apart():
    a = add("A", label="REJET", voice_actors=[{"name": "One", "character": "X"}])
    one, two = names.join("label", "Rejet", ["REJET"]), names.join("voice", "Two", ["One"])
    db.delete_cds([a])
    names.apart(one["id"])
    names.apart(two["id"])
    assert db.restore_cds([a]) and got(a, "label") == ("Rejet",) and cast(a) == [("Two", "X")]


def test_the_page_and_the_server_agree_on_which_credits_are_people():
    with open(os.path.join(ROOT, "src", "static", "app.js"), encoding="utf-8") as f:
        src = f.read()
    part = src[src.index("const STAFF_ROLES = ["):src.index("const staffRole = ")]
    page = {w.strip("^()") for alternatives in re.findall(r"\[/(.+?)/i, ", part) for w in alternatives.split("|")}
    server = {w.replace("?:", "").strip("^()") for w in names.PERSON.pattern.split("|")}
    assert page == server and len(page) > 20
    add("A", credits=[{"role": "Theme song", "name": "Red Moon"}, {"role": "Producer", "name": "Mori Jun"}])
    add("B", credits=[{"role": "主題歌", "name": "RED MOON"}, {"role": "音響監督", "name": "MORI JUN"}])
    assert groups("staff") == [["MORI JUN", "Mori Jun"]]


def test_an_import_with_the_other_spelling_is_no_change():
    rec = {"source": "dlsite-girls", "source_id": "n1", "title": "Imported", "label": "REJET", "series": "剣が君", "scenario": "山田 太郎",
           "voice_actors": [{"name": "Wasshoi Tarou"}], "tags": []}
    _, i = library.save_record(rec)
    names.join("label", "Rejet", ["REJET"])
    names.join("series", "Ken ga Kimi", ["剣が君"])
    names.join("staff", "山田太郎", ["山田 太郎"])
    names.join("voice", "Wasshoi Taro", ["Wasshoi Tarou"])
    assert library.compare(rec)["diff"] == [] and rec["label"] == "REJET"
    library.save_record(rec)
    assert got(i, "label", "series", "scenario") == ("Rejet", "Ken ga Kimi", "山田太郎") and cast(i) == [("Wasshoi Taro", None)]
    assert metadata.conflicts(db.get_cd(i), rec) == []


def test_two_names_you_said_are_two():
    for n in ("Moon", "MOON", "Moon "):
        add(n, label=n)
    add("S1", series="やさしい楽園"), add("S2", series="『やさしい楽園』")
    add("V1", voice_actors=[{"name": "Soma Saito"}]), add("V2", voice_actors=[{"name": "Souma Saito"}])
    for kind, pair in [("label", ["MOON", "Moon"]), ("series", ["『やさしい楽園』", "やさしい楽園"]), ("voice", ["Soma Saito", "Souma Saito"])]:
        assert groups(kind) == [pair]
        names.keep_apart(kind, pair)
        assert groups(kind) == []
        names.keep_apart(kind, pair, undo=True)
        assert groups(kind) == [pair]
    names.keep_apart("series", ["やさしい楽園", "『やさしい楽園』"])
    assert series_fill.fix_series_plan()["merge"] == []


def test_a_part_of_a_series_is_not_another_spelling_of_it():
    add("A", series="DIABOLIK LOVERS", series_jp="ディアボリックラヴァーズ")
    add("B", series="DIABOLIK LOVERS MORE,BLOOD", series_jp="ディアボリックラヴァーズ")
    assert groups("series") == []
    add("C", series="Dialovers", series_jp="ディアボリックラヴァーズ")
    assert ["DIABOLIK LOVERS", "Dialovers"] in [[n for n in g if "MORE" not in n] for g in groups("series")]


def test_fix_series_joins_for_good():
    a = add("A", series="『やさしい楽園』")
    add("B", series="やさしい楽園")
    plan = series_fill.fix_series_plan()["merge"]
    assert plan == [{"into": "やさしい楽園", "names": plan[0]["names"], "cds": 2}]
    assert series_fill.fix_series_apply(merge=plan)["merged"] == 1
    assert got(a, "series") == ("やさしい楽園",) and got(add("C", series="『やさしい楽園』"), "series") == ("やさしい楽園",)


def test_the_export_file_remembers_what_was_joined():
    add("A", label="REJET")
    names.join("label", "Rejet", ["REJET"])
    out = maintenance.export_library()
    with db.transaction() as con:
        con.execute("DELETE FROM cds")
        con.execute("DELETE FROM name_joins")
    maintenance.import_library({**out, "joined_names": out["joined_names"] + [{"kind": "nonsense", "canonical": "x", "aliases": ["y"]}, {}]})
    assert got(add("B", label="REJET"), "label") == ("Rejet",)
    maintenance.import_library(out)
    assert len(names.joins()) == 1                          # not a second time
    names.apart(names.joins()[0]["id"])
    names.join("label", "REJET", ["Rejet"])
    maintenance.import_library(out)
    assert got(add("C", label="Rejet"), "label") == ("REJET",)      # what you decided here stays


@pytest.mark.parametrize("args, says", [
    (("label", "", ["a"]), "spelling to keep"), (("label", "a", ["a", ""]), "at least one other"), (("colour", "a", ["b"]), "No such kind"),
    (("character", "a", ["b"]), "which series"), (("label", "a", ["b"], "Series"), "Only a character"), (("staff", "a、b", ["c"]), "One name at a time")])
def test_what_cant_be_joined(args, says):
    add("A", label="b")
    with pytest.raises(ValueError, match=says):
        names.join(*args)
    assert not names.joins()


def test_one_voice_with_two_characters():
    i = add("Twins", voice_actors=[{"name": "One", "character": "Left"}, {"name": "One", "character": "Right"}, {"name": "Two"}])
    assert cast(i) == [("One", "Left、Right"), ("Two", None)]
    db.update_cd(i, {"voice_actors": db.get_cd(i)["voice_actors"]})
    assert cast(i) == [("One", "Left、Right"), ("Two", None)]
