"""Built-in dictionaries for mining: Yomitan zips are read into SQLite, lines split into words and looked up."""
import json
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from audio import dictionary as d


def sc(*glosses):
    return [{"type": "structured-content", "content": [{"tag": "div", "data": {"content": "sense-group"}, "content": [
        {"tag": "span", "title": "noun", "data": {"class": "tag", "content": "part-of-speech-info"}, "content": "noun"},
        {"tag": "ul", "data": {"content": "glossary"}, "content": [{"tag": "li", "content": g} for g in glosses]},
        {"tag": "div", "data": {"content": "extra-info"}, "content": {"tag": "ruby", "content": ["例", {"tag": "rt", "content": "れい"}]}},
    ]}]}]


TERMS = [
    ["先週", "せんしゅう", "★", "", 200, sc("last week", "the week before"), 1, ""],
    ["週", "しゅう", "", "", 100, sc("week"), 2, ""],
    ["引っ越す", "ひっこす", "★", "v5", 200, sc("to move (house)"), 3, ""],
    ["引っ越し", "ひっこし", "★", "", 150, sc("moving"), 4, ""],
    ["内", "うち", "★", "", 200, sc("inside", "home"), 5, ""],
    ["打ち", "うち", "", "", 300, sc("emphasis prefix"), 6, ""],
    ["来る", "くる", "★", "vk", 200, sc("to come"), 7, ""],
    ["北", "きた", "★", "", 200, sc("north"), 8, ""],
    ["マンション", "", "★", "", 200, ["condominium", "apartment building"], 9, ""],
]
FREQ = [["先週", "freq", {"reading": "せんしゅう", "frequency": {"value": 6604, "displayValue": "6604"}}],
        ["先週", "freq", {"reading": "せんしゅう", "frequency": {"value": 128225, "displayValue": "128225㋕"}}],
        ["マンション", "freq", {"value": 4346, "displayValue": "4346"}]]


def make_zip(path, banks, title):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("index.json", json.dumps({"title": title, "revision": "test", "format": 3}))
        for name, rows in banks.items():
            z.writestr(name, json.dumps(rows, ensure_ascii=False))
    return str(path)


@pytest.fixture()
def dicts(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "DICT_DIR", str(tmp_path))
    monkeypatch.setattr(d, "DB_PATH", str(tmp_path / "dict.db"))
    d.import_zip("jitendex", make_zip(tmp_path / "j.zip", {"term_bank_1.json": TERMS,
                                                            "tag_bank_1.json": [["★", "popular", 2, "common", 2]]},
                                      "Jitendex.org [test]"), "terms")
    d.import_zip("jpdb", make_zip(tmp_path / "f.zip", {"term_meta_bank_1.json": FREQ}, "JPDB"), "freq")
    return d


def test_import_and_status(dicts):
    st = {p["key"]: p for p in dicts.status()["packs"]}
    assert st["jitendex"]["installed"] and st["jitendex"]["count"] == len(TERMS)
    assert st["jitendex"]["title"] == "Jitendex.org [test]"
    assert st["jpdb"]["installed"] and st["jpdb"]["count"] == len(FREQ)
    dicts.remove("jpdb")
    assert not dicts.installed("jpdb") and dicts.installed("jitendex")


def test_not_a_dictionary_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "DB_PATH", str(tmp_path / "dict.db"))
    with pytest.raises(RuntimeError, match="isn't a Yomitan"):
        d.import_zip("jitendex", make_zip(tmp_path / "x.zip", {"readme.json": []}, "x"), "terms")


def test_frequency_leaves_out_kana_writing_ranks(dicts):
    assert dicts.frequency("先週", "せんしゅう") == 6604
    assert dicts.frequency("マンション") == 4346
    assert dicts.frequency("北") is None


def test_glossaries_render_like_yomitan(dicts):
    e = dicts._entries(dicts._db(), "先週")[0]
    e["dict"] = "Jitendex.org [test]"
    full, plain = dicts.glossary_html(e), dicts.glossary_html(e, with_tags=False)
    assert 'class="yomitan-glossary"' in full and 'data-dictionary="Jitendex.org [test]"' in full
    assert '<ul data-sc-content="glossary">' in full and 'data-sc-class="tag"' in full
    assert "<i>(★, Jitendex.org [test])</i>" in full and "<i>(" not in plain
    assert dicts.short_glosses(e) == ["last week", "the week before"]
    assert dicts.short_glosses(dicts._entries(dicts._db(), "マンション")[0]) == ["condominium", "apartment building"]


def test_furigana():
    assert d.furigana_plain("引っ越す", "ひっこす") == "引[ひ]っ 越[こ]す"
    assert d.furigana_plain("先週", "せんしゅう") == "先週[せんしゅう]"
    assert d.furigana_plain("マンション", "マンション") == "マンション"
    assert d.furigana_plain("押し通る", "おしとおる") == "押[お]し 通[とお]る"


def fake_tokens(monkeypatch, toks):
    monkeypatch.setattr(d, "tokens", lambda text: [dict(t) for t in toks])
    monkeypatch.setattr(d, "installed", lambda pack: True)


def tok(start, text, base=None, pos="名詞", pos2="", reading="", lemma=None):
    return {"start": start, "end": start + len(text), "text": text, "base": base or text, "lemma": lemma or base or text,
            "reading": reading, "pos": pos, "pos2": pos2}


def test_line_picks_the_right_words(dicts, monkeypatch):
    text = "先週うちに引っ越してきた"
    fake_tokens(monkeypatch, [tok(0, "先週"), tok(2, "うち", lemma="内", reading="うち"), tok(4, "に", pos="助詞"),
                              tok(5, "引っ越し", "引っ越す", "動詞"), tok(9, "て", pos="助詞", pos2="接続助詞"),
                              tok(10, "き", "来る", "動詞"), tok(11, "た", pos="助動詞")])
    r = dicts.line(text)
    words = {t["text"]: t["match"] for t in r["tokens"]}
    assert words["先週"]["expr"] == "先週" and words["先週"]["freq"] == 6604
    assert words["うち"]["expr"] == "内"                              # the splitter's word, not 打ち
    m = words["引っ越し"]
    assert m["expr"] == "引っ越す" and text[m["start"]:m["end"]] == "引っ越して"    # verb + its ending
    assert words["き"]["expr"] == "来る"                              # not 北 (き+た)
    assert [t["kind"] for t in r["tokens"]][2] == "function"
    m = dicts.entry_for(text, 5, 10)
    assert m["entry"]["expr"] == "引っ越す" and m["entry"]["glossary"]


@pytest.mark.skipif(not d.installed("splitter"), reason="fugashi + unidic-lite aren't installed")
def test_real_splitter_finds_dictionary_forms(dicts):
    r = dicts.line("君、先週うちのマンションに引っ越してきた子でしょ")
    words = {t["text"]: t["match"] and t["match"]["expr"] for t in r["tokens"] if t["kind"] == "word"}
    assert words["先週"] == "先週" and words["マンション"] == "マンション" and words["引っ越し"] == "引っ越す"
