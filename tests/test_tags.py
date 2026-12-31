"""Bilingual genre tags: DLsite ids, migration of old genre text, your own tags kept apart."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import genre_tags
from core import library
from importers.dlsite import parse_work

FX = os.path.join(os.path.dirname(__file__), "fixtures")
URL = "https://www.dlsite.com/girls/work/=/product_id/RJ01490772.html"


def work():
    with open(os.path.join(FX, "dlsite_RJ01490772.html"), encoding="utf-8") as f:
        return parse_work(f.read(), URL)


def test_parse_keeps_dlsite_ids_and_english():
    r = work()
    first = r["genre_tags"][0]
    assert first == {"key": "dlsite:070", "name_jp": "連続絶頂", "name_en": "Successive Orgasms"}
    assert [t["name_jp"] for t in r["genre_tags"]] == r["genres"]


def test_import_makes_tags_in_both_languages():
    action, cd_id = library.save_record(work())
    cd = db.get_cd(cd_id)
    assert cd["audience"] == "Adult" and cd["tags"] == []        # genres stay out of the edit form's list
    genres = [t for t in cd["tag_items"] if t["kind"] == "genre"]
    assert len(genres) == len(work()["genres"]) and all(t["origin"] == "source" for t in genres)
    assert {t["key"]: t["name_en"] for t in genres}["dlsite:144"] == "Verbal Humiliation"
    assert not any(t["name"] == "Adult" for t in cd["tag_items"])
    return cd_id


def test_your_tags_survive_reimport_and_edit():
    cd_id = test_import_makes_tags_in_both_languages()
    db.update_cd(cd_id, {"tags": ["BL", "favourite"]})
    assert {t["name"]: t["kind"] for t in db.get_cd(cd_id)["tag_items"] if t["kind"] != "genre"} == {"BL": "system", "favourite": "custom"}
    library.save_record(work())                           # re-import replaces source genres only
    cd = db.get_cd(cd_id)
    assert "favourite" in cd["tags"]
    mine = next(t for t in cd["tag_items"] if t["name"] == "favourite")
    assert mine["kind"] == "custom" and mine["origin"] == "user" and mine["key"] is None
    assert len([t for t in cd["tag_items"] if t["kind"] == "genre"]) == 7
    db.update_cd(cd_id, {"tags": []})                     # editing the plain list never touches genres
    assert len([t for t in db.get_cd(cd_id)["tag_items"] if t["kind"] == "genre"]) == 7


def test_old_genre_text_becomes_tags():
    cd_id = db.insert_cd({"title": "old", "genres": ["ギャグ", "Bespoke Genre"]})
    items = {t["key"]: t for t in db.get_cd(cd_id)["tag_items"]}
    assert items["dlsite:005"]["name_jp"] == "ギャグ" and items["dlsite:005"]["name_en"] == "Gag / Joke"
    assert items["genre:bespokegenre"]["name_en"] == "Bespoke Genre" and items["genre:bespokegenre"]["name_jp"] is None


def test_list_tags_counts():
    test_import_makes_tags_in_both_languages()
    by_key = {t["key"]: t for t in db.list_tags() if t["key"]}
    assert by_key["dlsite:070"]["count"] >= 1


def test_tags_get_their_other_language_name():
    """Adult <-> 大人, an English-only genre gets Japanese, a Japanese-only one gets English; set names are kept."""
    con = db.db()
    con.executemany("INSERT INTO tags(name, name_jp, name_en, kind) VALUES (?,?,?, 'genre')",
                    [("College Student", None, "College Student"), ("天使", "天使", None), ("Rape", "強姦", "Rape")])
    db._fill_tag_counterparts(con)
    rows = {r[0]: r[1:] for r in con.execute("SELECT name, name_jp, name_en FROM tags")}
    assert rows["College Student"] == ("大学生", "College Student")
    assert rows["天使"] == ("天使", "Angel")
    assert rows["Rape"] == ("強姦", "Rape")              # an existing Japanese name is never overwritten


def test_rukoji_monthly_release_lists_are_not_cds():
    from importers.rukoji import is_release_list
    assert is_release_list({"title": "Drama CDs – June 2025", "cd_type": "Drama CD"})
    assert is_release_list({"title": "Something", "cd_type": None})
    assert not is_release_list({"title": "Kiss of Roses Vol.1", "cd_type": "Drama CD"})
