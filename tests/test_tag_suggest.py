"""Tag suggestions: keyword matches, the model's reply, clean-up of new tags, accepting and rejecting."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = d, d + "/covers", d + "/c.db"
os.makedirs(db.COVERS_DIR)
from core import tag_suggest as ts

CD = db.insert_cd({"title": "Kiss me, Senpai", "series": "Night Shift", "label": "Moon Label", "cd_type": "Situation CD",
                   "synopsis": "幼馴染の彼は実はヤンデレで、君を監禁しようとする。A heartwarming fantasy story.",
                   "tracks": [{"no": 1, "title": "添い寝の夜"}], "tags": ["Whisper"],
                   "voice_actors": [{"name": "Aoi Kurosawa", "character": "Ren"}]})
db.update_cd(CD, {"genre_tags": [{"key": "dlsite:016", "name_jp": "ファンタジー", "name_en": "Fantasy"}]})


def cd():
    return db.get_cd(CD)


def custom():
    return [t for t in db.list_tags() if t["kind"] == "custom"]


def test_context_and_usable():
    ctx = ts.context(cd())
    assert set(ctx) == {"title", "story", "tracks", "cast"}
    assert ctx["cast"] == "Ren (CV Aoi Kurosawa)"
    assert ts.usable(ctx) and not ts.usable({"title": "x", "cast": "CV y"})
    assert "[cast]\nRen (CV Aoi Kurosawa)" in ts.build_prompt(cd(), ctx, [], [])


def test_sample_spreads_through_the_track():
    lines = [f"line{i:03}" for i in range(100)]      # 7 chars + newline each
    got = ts._sample(lines, 80)
    assert len(got) == 10 and got[0] == "line000" and got[-1] == "line090"
    assert ts._sample(lines[:3], 90) == lines[:3]


def test_transcripts_read_with_summaries():
    folder = tempfile.mkdtemp()
    for i in (1, 2):
        open(os.path.join(folder, f"0{i}.mp3"), "wb").close()
        with open(os.path.join(folder, f"0{i}.srt"), "w", encoding="utf-8") as f:
            f.write(f"1\n00:00:01,000 --> 00:00:02,000\nトラック{i}のセリフ\n")
    with open(os.path.join(folder, "01.summary.json"), "w", encoding="utf-8") as f:
        json.dump({"track": "01.mp3", "summary": "They meet."}, f)
    ctx = ts.context(dict(cd(), audio_dir=folder))
    assert ctx["summaries"] == "01.mp3: They meet."
    assert "トラック1のセリフ" in ctx["transcript"] and "トラック2のセリフ" in ctx["transcript"]


def test_keyword_pass_finds_genres_with_evidence():
    hits = {h["key"]: h for h in ts.keyword_pass(ts.context(cd()), custom()) if h["type"] == "genre"}
    assert {"dlsite:222", "dlsite:316", "dlsite:636", "dlsite:013"} <= set(hits)      # 幼馴染, ヤンデレ, 添い寝, Heartwarming
    assert hits["dlsite:316"]["evidence"].startswith("story: ") and "ヤンデレ" in hits["dlsite:316"]["evidence"]
    assert hits["dlsite:636"]["evidence"].startswith("tracks: ")


def test_keyword_pass_skips_short_english_words():
    hits = ts.keyword_pass({"story": "A boy in a suit rides the train."}, [])
    assert not hits


def test_keyword_pass_skips_names_and_everyday_words():
    ctx = {"title": "DIABOLIK LOVERS Vol.1", "story": "DIABOLIK LOVERS 第1弾。生命は燃える。バイトの帰り道。"}
    assert not ts.keyword_pass(ctx, [], ["Diabolik Lovers"])
    assert [h["key"] for h in ts.keyword_pass({"story": "Two lovers meet."}, [])] == ["dlsite:014"]
    assert not ts.keyword_pass({"story": "DIABOLIK LOVERSシリーズ最新作"}, [])        # capitals: a name
    assert not ts.keyword_pass({"title": "Midnight Lovers", "story": "Two lovers meet."}, [])


def test_keyword_pass_finds_your_tags():
    hits = ts.keyword_pass({"story": "Lots of whisper lines."}, [{"name": "Whisper"}])
    assert hits[0]["type"] == "tag" and hits[0]["name"] == "Whisper"


def test_parse_reply():
    reply = "<think>hm</think>```json\n" + json.dumps({
        "genres": [{"id": "316", "confidence": "HIGH", "evidence": "ヤンデレ"}, {"id": "dlsite:222"}, {"id": "9999"},
                   {"id": "073"}],
        "new_tags": [{"name_en": "Confinement", "name_jp": "監禁", "confidence": "medium", "evidence": "監禁しようとする"}]}) + "```"
    items = ts.parse(reply)
    assert [i.get("key") for i in items if i["type"] == "genre"] == ["dlsite:316", "dlsite:222"]   # unknown and skipped ids dropped
    assert items[0]["confidence"] == "high" and items[1]["confidence"] == "medium"
    assert items[-1] == {"type": "new", "name": "Confinement", "name_en": "Confinement", "name_jp": "監禁",
                         "confidence": "medium", "evidence": "監禁しようとする", "via": "llm"}


def test_parse_cut_off_reply_keeps_complete_entries():
    reply = '```json\n{"genres": [{"id": "316", "confidence": "high", "evidence": "x"}, {"id": "222", "confid'
    assert [i["key"] for i in ts.parse(reply)] == ["dlsite:316"]
    try:
        ts.parse("I think it's a romance.")
        assert False
    except ValueError:
        pass


def test_clean_maps_dedupes_and_caps():
    new = lambda en, jp=None: {"type": "new", "name": en, "name_en": en, "name_jp": jp, "confidence": "medium",
                               "evidence": "", "via": "llm"}
    items = [new("Yandere"),                       # really a DLsite genre
             new("whisper"),                       # really one of your tags, which this CD has already
             new("Ren"), new("Night Shift"),       # a character and the series
             new("Fantasy"),                       # a genre the CD has
             new("Confinement", "監禁"), new("Rain"), new("Tea"), new("Fourth one"),
             dict(ts.genre_tags.dlsite("316"), type="genre", confidence="high", evidence="story: ヤンデレ", via="keyword")]
    out = ts.clean(cd(), items, custom(), set())
    assert [o["id"] for o in out] == ["dlsite:316", "name:confinement", "name:rain", "name:tea"]
    assert out[0]["via"] == "keyword"              # the keyword hit wins over the model's copy


def test_clean_maps_to_existing_custom_tag():
    other = db.insert_cd({"title": "Other", "tags": ["Rainy day"]})
    item = {"type": "new", "name": "rainy day", "name_en": "rainy day", "name_jp": None, "confidence": "low",
            "evidence": "", "via": "llm"}
    out = ts.clean(cd(), [item], custom(), set())
    assert out[0]["type"] == "tag" and out[0]["name"] == "Rainy day"
    db.delete_cd(other)


def test_accept_reject_and_undo():
    db.add_suggested_tags(CD, [{"key": "dlsite:316", "name_jp": "ヤンデレ", "name_en": "Yandere"},
                               {"name": "Confinement", "name_en": "Confinement", "name_jp": "監禁"}])
    items = {t["name"]: t for t in cd()["tag_items"]}
    assert items["ヤンデレ"]["origin"] == "suggested" and items["Confinement"]["origin"] == "suggested"
    assert items["Confinement"]["name_jp"] == "監禁"
    # editing the tag list keeps an accepted suggestion marked as one
    db.update_cd(CD, {"tags": cd()["tags"] + ["Mine"]})
    items = {t["name"]: t for t in cd()["tag_items"]}
    assert items["Confinement"]["origin"] == "suggested" and items["Mine"]["origin"] == "user"
    # a re-import replaces source genres but leaves accepted ones
    db.update_cd(CD, {"genre_tags": [{"key": "dlsite:016", "name_jp": "ファンタジー", "name_en": "Fantasy"}]})
    assert "ヤンデレ" in {t["name"] for t in cd()["tag_items"]}
    db.reject_tags(CD, ["dlsite:222", "name:Rain"])
    assert db.tag_rejections(CD) == {"dlsite:222", "name:rain"}
    rain = {"type": "new", "name": "Rain", "name_en": "Rain", "name_jp": None, "confidence": "low", "evidence": "", "via": "llm"}
    assert ts.clean(cd(), [rain, dict(ts.genre_tags.dlsite("222"), type="genre", confidence="high", evidence="", via="keyword")],
                    custom(), db.tag_rejections(CD)) == []
    db.remove_suggested_tag(CD, items["ヤンデレ"]["id"])
    db.remove_suggested_tag(CD, items["Mine"]["id"])          # not a suggestion: stays
    names = {t["name"] for t in cd()["tag_items"]}
    assert "ヤンデレ" not in names and "Mine" in names


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
