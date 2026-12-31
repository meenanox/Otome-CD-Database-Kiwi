"""Anki mining from the phone: the PC builds the card (core/mobile_sync.anki_card), the phone adds it to AnkiDroid
(mobile/.../phone/anki.py), and lines held away from home wait for the PC."""
import base64
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src", "mobile", "android", "app", "src", "main", "python"))

import pytest  # noqa: E402

from audio import anki as pc_anki  # noqa: E402
from core import db, mobile_sync as ms  # noqa: E402
from phone import anki, store  # noqa: E402

SEGS = [{"start": 1.0, "end": 2.5, "text": "おはよう"},
        {"start": 3.0, "end": 5.0, "text": "だけど、押し通らせてもらうわ！ 覚悟して。"}]
LAPIS = ["Expression", "ExpressionFurigana", "ExpressionReading", "MainDefinition", "Sentence", "SentenceAudio",
         "Picture", "MiscInfo"]


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(pc_anki, "SETTINGS_PATH", str(tmp_path / "anki.json"))
    con = db.db()
    store._con()
    con.execute("DELETE FROM phone_meta")
    con.commit()


# ---------------------------------------------------------------- the PC builds the card

@pytest.fixture
def pc_side(monkeypatch):
    from audio import dictionary, transcribe
    entry = {"expr": "押し通る", "reading": "おしとおる", "deftags": "", "dict": "Jitendex", "glossary": ["to force through"]}
    monkeypatch.setattr(db, "get_cd", lambda i: {"id": i, "title": "Test CD", "audio_dir": "D:/cds/test"})
    monkeypatch.setattr(transcribe, "resolve", lambda folder, rel: f"{folder}/{rel}" if rel else None)
    monkeypatch.setattr(transcribe, "read_subtitles", lambda path: SEGS)
    monkeypatch.setattr(dictionary, "installed", lambda pack: True)
    monkeypatch.setattr(dictionary, "entry_for", lambda line, a, b: {"start": 4, "end": 10, "entry": entry, "freq": 9})
    monkeypatch.setattr(pc_anki, "clip", lambda *a: b"mp3")
    monkeypatch.setattr(pc_anki, "cover_bytes", lambda cd: b"jpg")

    def no_anki(*a, **k):
        raise AssertionError("the phone's card must not go through AnkiConnect")
    monkeypatch.setattr(pc_anki, "call", no_anki)


def test_pc_builds_the_card_with_its_own_settings_and_hands_back_the_media(pc_side):
    pc_anki.save_settings({"engine": "builtin", "deck": "Mining::Drama"})
    card = ms.anki_card({"cd_id": 7, "path": "03 Track.mp3", "transcript": "03 Track.ja.srt", "line": 1,
                         "text": SEGS[1]["text"], "start": 4, "end": 8, "index": 3})
    assert card["model"] == "Lapis" and card["deck"] == "Mining::Drama" and card["expression"] == "押し通る"
    assert card["tags"] == ["CD::Test_CD", "Track03", "OtomeAudioApp"]
    f = card["fields"]
    assert f["Sentence"] == "だけど、<b>押し通らせて</b>もらうわ！ 覚悟して。"
    assert f["SentenceAudio"] == "[sound:otome_7_tr03_3000.mp3]" and f["Picture"] == '<img src="otome_cover_7.jpg">'
    media = {m["name"]: base64.b64decode(m["data"]) for m in card["media"]}
    assert media == {"otome_7_tr03_3000.mp3": b"mp3", "otome_cover_7.jpg": b"jpg"}
    assert set(card["line_keys"]) == {"Sentence", "SentenceAudio", "Picture", "MiscInfo"}


def test_pc_finds_the_line_by_its_text_when_the_subtitles_moved(pc_side):
    pc_anki.save_settings({"engine": "builtin"})
    card = ms.anki_card({"cd_id": 7, "path": "03.mp3", "transcript": "03.srt", "line": 0, "text": SEGS[1]["text"],
                         "start": 4, "end": 8})
    assert card["info"]["line_index"] == 1
    with pytest.raises(ValueError, match="isn't in the track"):
        ms.anki_card({"cd_id": 7, "path": "03.mp3", "transcript": "03.srt", "line": 1, "text": "違う行",
                      "start": 0, "end": 1})


# ---------------------------------------------------------------- the phone adds it to AnkiDroid

class FakeDroid:
    """Enough of MainActivity's AnkiDroid helper: one Lapis note type, notes by id, media renamed."""

    def __init__(self, notes=None):
        self.notes = notes or {}
        self.log = []

    def status(self):
        return json.dumps({"installed": True, "permission": True})

    def models(self):
        return json.dumps([{"id": 5, "name": "Basic", "fields": ["Front", "Back"]},
                           {"id": 11, "name": "Lapis", "fields": LAPIS}])

    def deckId(self, name):
        self.log.append(("deck", name))
        return 77

    def addMedia(self, path, preferred, mime):
        with open(path, "rb") as f:
            self.log.append(("media", preferred, mime, f.read()))
        return f"{preferred}_123{os.path.splitext(path)[1]}"

    def findNotes(self, query):
        self.log.append(("find", query))
        return json.dumps([{"id": i, **n} for i, n in self.notes.items()])

    def addNote(self, mid, did, fields, tags):
        self.log.append(("add", mid, did, json.loads(fields), json.loads(tags)))
        return 501

    def updateNote(self, nid, fields, tags):
        self.log.append(("update", nid, json.loads(fields), json.loads(tags)))

    def moveCards(self, nid, did):
        self.log.append(("move", nid, did))


CARD = {"model": "Lapis", "deck": "MiningGroups::OTOME-AUDIO", "expression": "押し通る",
        "tags": ["CD::Test_CD", "Track03", "OtomeAudioApp"], "line_keys": ["Sentence", "SentenceAudio", "Picture", "MiscInfo"],
        "fields": {"Expression": "押し通る", "MainDefinition": "to force through", "Sentence": "<b>押し通らせて</b>",
                   "SentenceAudio": "[sound:otome_7_tr03_3000.mp3]", "Picture": '<img src="otome_cover_7.jpg">',
                   "MiscInfo": "Test CD", "NotAField": "x"},
        "media": [{"name": "otome_7_tr03_3000.mp3", "data": base64.b64encode(b"mp3").decode()},
                  {"name": "otome_cover_7.jpg", "data": base64.b64encode(b"jpg").decode()}],
        "info": {"line": "だけど、押し通らせてもらうわ！"}}


def test_a_new_card_goes_into_ankidroid_with_its_media(tmp_path):
    d = FakeDroid()
    r = anki.add_card(CARD, d, str(tmp_path))
    assert r == {"note_id": 501, "updated": False, "expression": "押し通る", "deck": "MiningGroups::OTOME-AUDIO",
                 "tags": CARD["tags"], "line": "だけど、押し通らせてもらうわ！"}
    media = [x for x in d.log if x[0] == "media"]
    assert media == [("media", "otome_7_tr03_3000", "audio/mpeg", b"mp3"), ("media", "otome_cover_7", "image/jpeg", b"jpg")]
    assert not os.listdir(tmp_path)                    # the shared copies are gone once AnkiDroid has them
    add = next(x for x in d.log if x[0] == "add")
    assert add[1:3] == (11, 77)
    values = dict(zip(LAPIS, add[3]))
    assert values["SentenceAudio"] == "[sound:otome_7_tr03_3000_123.mp3]"     # AnkiDroid's own name for the file
    assert values["Picture"] == '<img src="otome_cover_7_123.jpg">'
    assert values["ExpressionReading"] == "" and len(add[3]) == len(LAPIS)
    assert add[4] == CARD["tags"]
    assert ("find", '"note:Lapis" "Expression:押し通る"') in d.log


def test_a_word_already_in_ankidroid_gets_this_line(tmp_path):
    old = ["押し通る", "", "おしとおる", "my own definition", "old sentence", "[sound:old.mp3]", "", "old"]
    d = FakeDroid({42: {"fields": old, "tags": ["yomitan", "Track03"]}})
    r = anki.add_card(CARD, d, str(tmp_path))
    assert r["updated"] and r["note_id"] == 42
    up = next(x for x in d.log if x[0] == "update")
    values = dict(zip(LAPIS, up[2]))
    assert values["MainDefinition"] == "my own definition"           # only the line's fields change
    assert values["Sentence"] == "<b>押し通らせて</b>" and values["SentenceAudio"].startswith("[sound:otome_7")
    assert up[3] == ["yomitan", "Track03", "CD::Test_CD", "OtomeAudioApp"]
    assert ("move", 42, 77) in d.log and not any(x[0] == "add" for x in d.log)


def test_a_missing_note_type_says_to_sync_ankidroid(tmp_path):
    with pytest.raises(anki.AnkiError, match="Sync AnkiDroid"):
        anki.add_card({**CARD, "model": "Migaku"}, FakeDroid(), str(tmp_path))


def test_no_permission_is_explained():
    class Locked(FakeDroid):
        def status(self):
            return json.dumps({"installed": True, "permission": False})
    anki.set_droid(Locked())
    try:
        with pytest.raises(anki.AnkiError, match="Allow Otome Lite"):
            anki._need()
    finally:
        anki.set_droid(None)


# ---------------------------------------------------------------- lines held away from home

def test_lines_saved_away_wait_for_home():
    item = {"cd_id": 3, "title": "T", "path": "01.mp3", "track": "01.mp3", "line": 4, "text": "覚悟して", "start": 9.0}
    assert anki.later_add(item) == {"saved": True, "count": 1}
    assert anki.later_add(item)["saved"] is False                     # the same line once
    anki.later_add({**item, "line": 5, "text": "おはよう"})
    items = anki.later_list()
    assert [x["text"] for x in items] == ["覚悟して", "おはよう"] and all(x["key"] for x in items)
    assert anki.later_remove(items[0]["key"]) == {"count": 1}
    with pytest.raises(anki.AnkiError):
        anki.later_add({**item, "text": " "})


def test_the_phone_api_lists_the_mining_calls():
    from phone import api
    for name in ("anki_status", "dict_line", "dict_lines", "anki_mine", "later_add", "later_list", "later_remove"):
        assert name in api.METHODS
