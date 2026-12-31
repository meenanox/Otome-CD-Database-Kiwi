"""Suggest similar CDs: scoring, variety, owned filter and the runtime parser."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import suggest


def cd(title, **kw):
    kw.setdefault("owned", True)
    kw.setdefault("cd_type", "Situation CD")
    return db.insert_cd({"title": title, **kw})


BASE = cd("Midnight Whispers 2", series="Starlight Rooms", original_work="Original", runtime="62:00", dummy_head=1,
          genres=["Comfort", "Late night"], tags=["Whisper"],
          voice_actors=[{"name": "Aoi Kurosawa"}, {"name": "Ren Hayashi"}])
SAME_CV = cd("Moonlit Tea Room", series="Tea Room", original_work="Original", runtime="58:00", dummy_head=1,
             genres=["Comfort"], tags=["Whisper"], voice_actors=[{"name": "Aoi Kurosawa"}])
SERIES = cd("Starlight Rooms 3", series="Starlight Rooms", original_work="Original", runtime="70:00",
            genres=["Late night"], voice_actors=[{"name": "Ren Hayashi"}])
SERIES2 = cd("Starlight Rooms 1", series="Starlight Rooms", original_work="Original", runtime="55:00",
             genres=["Late night"], voice_actors=[{"name": "Ren Hayashi"}])
UNOWNED = cd("Lullaby for One", series="Lullaby", owned=False, runtime="45:00", genres=["Comfort", "Late night"],
             voice_actors=[{"name": "Ren Hayashi"}])
UNRELATED = cd("Courtroom Rivals", series="Rivals", cd_type="Drama CD", original_work="Novel", runtime="80:00",
               genres=["Mystery"], voice_actors=[{"name": "Sora Minami"}])


def cast_ids(title):
    return [v["id"] for v in next(c for c in db.list_cds() if c["title"] == title)["voice_actors"]]


def ids(res):
    return [r["id"] for r in res]


def test_minutes():
    assert suggest.minutes("64:12") == 64.2
    assert suggest.minutes("1:02:30") == 62.5
    assert suggest.minutes("about an hour") is None and suggest.minutes(None) is None and suggest.minutes("62 min") == 62


def test_options_come_from_the_cd():
    o = suggest.options(db.get_cd(BASE))
    assert [c["name"] for c in o["cast"]] == ["Aoi Kurosawa", "Ren Hayashi"]
    assert o["themes"] == ["Comfort", "Late night"]
    assert "Dummy head" in o["tags"] and "Whisper" in o["tags"] and o["minutes"] == 62


def test_cast_pick_ranks_that_cv_first():
    aoi = cast_ids("Midnight Whispers 2")[0]
    res = suggest.suggest(BASE, {"cast": [aoi]})
    assert ids(res) == [SAME_CV] and res[0]["why"] == ["Same CV: Aoi Kurosawa"]


def test_no_answers_means_no_suggestions_and_self_is_never_listed():
    assert suggest.suggest(BASE, {}) == []
    assert BASE not in ids(suggest.suggest(BASE, {"setting": ["series", "type"], "themes": ["Comfort"]}))


def test_theme_tag_and_length_reasons():
    res = suggest.suggest(BASE, {"themes": ["comfort"], "tags": ["Dummy head"], "length": "shorter"})
    top = res[0]
    assert top["id"] == SAME_CV
    assert top["why"] == ["Theme: Comfort", "Tag: Dummy head"]
    assert ids(suggest.suggest(BASE, {"length": "longer"})) == [UNRELATED]          # 80 min is over 62 × 1.25
    assert ids(suggest.suggest(BASE, {"length": "shorter"})) == [UNOWNED]           # 45 min is under 62 × 0.75
    assert set(ids(suggest.suggest(BASE, {"length": "similar"}))) == {SAME_CV, SERIES, SERIES2}


def test_owned_filter():
    ans = {"cast": [cast_ids("Midnight Whispers 2")[1]]}
    assert UNOWNED in ids(suggest.suggest(BASE, ans))
    assert UNOWNED not in ids(suggest.suggest(BASE, ans, include_unowned=False))


def test_variety_avoids_a_third_of_the_same_series():
    ans = {"setting": ["series", "source"], "themes": ["Late night"]}
    res = suggest.suggest(BASE, ans)
    series = [next(c for c in db.list_cds() if c["id"] == r["id"])["series"] for r in res]
    assert len(res) == 3 and series.count("Starlight Rooms") == 1, series
    assert res[0]["id"] in (SERIES, SERIES2)


def test_setting_answers():
    res = suggest.suggest(BASE, {"setting": ["type"]})
    assert UNRELATED not in ids(res) and all("Same type" in r["why"][0] for r in res)


def test_unknown_cd():
    assert suggest.suggest(999999, {"cast": [1]}) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
